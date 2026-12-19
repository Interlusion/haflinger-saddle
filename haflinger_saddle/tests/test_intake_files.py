"""The intake's files, and those its e-invoice holds, only for download (REQ-003-PRS-F009); and
the intakes of an e-mail, one for each e-invoice (REQ-003-PRS-F004). These tests make no draft,
and an e-invoice read waits, "no draft made yet"."""

import os
import sys
import time
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from unittest.mock import patch

import frappe
import redis.exceptions
from frappe.core.doctype.file.file import File
from frappe.email.receive import InboundMail
from frappe.utils import now_datetime
from frappe.utils.response import as_raw
from rq.timeouts import JobTimeoutException

from haflinger_saddle import intake, kept, reading
from haflinger_saddle.intake import files as intake_files
from haflinger_saddle.intake import job as intake_job
from haflinger_saddle.intake import receiving as intake_receiving
from haflinger_saddle.tests.intake_case import DOCTYPE, NO_DRAFT_YET, IntakeTestCase
from haflinger_saddle.tests.received_files import plain_pdf, plain_png, ubl_invoice

EVIL = "../../evil<script>.html"
HTML = b"<script>alert('Example')</script>"


class TestFiles(IntakeTestCase):
    def download(self, doc, file: str):
        """The response of the intake's link to one of its files."""
        frappe.local.response = frappe._dict()
        self.addCleanup(setattr, frappe.local, "response", frappe._dict())
        intake.download(doc.name, file)
        return as_raw()

    def secret(self, content: bytes = b"SECRET") -> str:
        """A private file of the site that isn't the intake's."""
        return (
            frappe.get_doc(
                {"doctype": "File", "file_name": "geheim.xml", "is_private": 1, "content": content}
            )
            .insert()
            .name
        )

    def private_files(self) -> set[str]:
        return set(os.listdir(frappe.get_site_path("private", "files")))

    def held(self, doc) -> dict[str, tuple[str | None, str | None]]:
        """The files the intake's e-invoice holds, by their name: their File and what became of
        them."""
        return {row.file_name: (row.file, row.result) for row in doc.held_files}

    # REQ-003-D078, REQ-003-D079
    def test_files(self):
        pdf = plain_pdf()
        invoice = ubl_invoice(
            held=((EVIL, "text/html", HTML), ("lieferschein.pdf", "application/pdf", pdf))
        )
        doc = self.read(self.received(("rechnung.xml", invoice), ("scan.pdf", pdf)))
        self.assertEqual(doc.status, "Waiting")
        held = self.held(doc)
        self.assertEqual(list(held), ["evil_script_.html.bin", "lieferschein.pdf"])
        for name, content in (("evil_script_.html.bin", HTML), ("lieferschein.pdf", pdf)):
            file = frappe.get_doc("File", held[name][0])
            self.assertEqual(held[name][1], "kept")
            self.assertEqual(
                (file.is_private, file.attached_to_doctype, file.attached_to_name),
                (1, DOCTYPE, doc.name),
            )
            self.assertEqual(file.get_content(encodings=()), content)
        received = {row.file_name: row.file for row in doc.files}
        for file, content in (
            (received["scan.pdf"], pdf),
            (held["evil_script_.html.bin"][0], HTML),
        ):
            response = self.download(doc, file)
            self.assertEqual(response.mimetype, "application/octet-stream")
            self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
            self.assertEqual(response.data, content)
        self.assertIn("filename=evil_script_.html.bin", response.headers["Content-Disposition"])

    # REQ-003-D079
    def test_a_file_frappe_would_show_as_a_page_is_stored_with_bin_added(self):
        held = (
            ("Scan.PNG", "image/png", plain_png()),
            ("bericht.atom", "application/atom+xml", b"<feed/>"),
        )
        doc = self.read(self.received(("invoice.rdf", ubl_invoice(held=held))))
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(list(self.held(doc)), ["Scan.PNG", "bericht.atom.bin"])
        (row,) = doc.files
        self.assertEqual(row.file_name, "invoice.rdf")
        stored = frappe.get_doc("File", row.file)
        self.assertEqual(stored.file_name, "invoice.rdf.bin")
        self.assertTrue(stored.file_url.endswith(".bin"), stored.file_url)
        held_file = self.held(doc)["bericht.atom.bin"][0]
        self.assertTrue(
            frappe.db.get_value("File", held_file, "file_url").endswith(".bin"), held_file
        )

    # REQ-003-D080
    def test_a_file_frappe_holds_already_is_stored_as_one_of_its_own(self):
        # As Frappe stores an e-mail's attachment with the e-mail, under the name sent.
        invoice = ubl_invoice(held=(("bericht.atom", "application/atom+xml", b"<feed/>"),))
        for name, content in (("invoice.rdf", invoice), ("bericht.atom", b"<feed/>")):
            frappe.get_doc(
                {"doctype": "File", "file_name": name, "is_private": 1, "content": content}
            ).insert()
        doc = self.read(self.received(("invoice.rdf", invoice)))
        for file in (doc.files[0].file, doc.held_files[0].file):
            stored = frappe.get_doc("File", file)
            self.assertTrue(stored.file_url.endswith(".bin"), stored.file_url)

    # REQ-003-D081
    def test_a_long_name_with_bin_added_is_cut_to_fit(self):
        name = "r" * 138 + ".xml_"
        doc = self.read(self.received((name, ubl_invoice())))
        self.assertEqual(doc.status, "Waiting")
        stored = frappe.db.get_value("File", doc.files[0].file, "file_name")
        self.assertTrue(stored.endswith(".bin") and len(stored) <= 134, stored)

    # REQ-003-D088
    def test_at_most_100_held_files_are_kept(self):
        held = tuple((f"anlage-{n}.csv", "text/csv", f"{n}".encode()) for n in range(101))
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(held=held))))
        self.assertEqual(doc.status, "Waiting")
        rows = list(self.held(doc).items())
        self.assertEqual(len(rows), 101)
        self.assertTrue(all(result == "kept" for _, (_, result) in rows[:100]))
        self.assertEqual(rows[100], ("Further files: 1", (None, "not kept: more than 100 files")))

    # REQ-003-D089
    def test_no_held_file_is_kept_once_the_jobs_time_is_up(self):
        # The job's clock runs on by its time limit while the file is read.
        clock = [0.0]
        read_file = reading.read_file

        def read_and_time_up(*args, **kwargs):
            read = read_file(*args, **kwargs)
            clock[0] += intake_job.JOB_TIME_LIMIT
            return read

        held = (("a.csv", "text/csv", b"a"), ("b.csv", "text/csv", b"b"))
        doc = self.received(("rechnung.xml", ubl_invoice(held=held)))
        with (
            patch.object(time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(reading, "read_file", side_effect=read_and_time_up),
        ):
            doc = self.read(doc)
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(
            self.held(doc), {"Further files: 2": (None, "not kept: the reading's time is up")}
        )

    # REQ-003-D004
    def test_the_intake_links_its_files_for_download(self):
        invoice = ubl_invoice(held=((EVIL, "text/html", HTML),))
        doc = self.read(self.received(("rechnung<b>.xml", invoice)))
        shown = intake.files_html(doc)
        self.assertIn("haflinger_saddle.intake.download", shown)
        self.assertIn("evil_script_.html", shown)
        self.assertIn("rechnung&lt;b&gt;.xml", shown)
        self.assertNotIn("rechnung<b>", shown)

    def test_a_received_file_named_with_markup_is_read_and_stored_without_it(self):
        doc = self.read(self.received(("rechnung<b>.xml", ubl_invoice())))
        self.assertEqual(doc.status, "Waiting")
        (row,) = doc.files
        self.assertEqual(row.file_name, "rechnung&lt;b&gt;.xml")
        self.assertEqual(frappe.db.get_value("File", row.file, "file_name"), "rechnung_b_.xml")

    # REQ-003-D086
    def test_a_held_pdf_frappe_refuses_is_listed_as_not_kept(self):
        invoice = ubl_invoice(held=(("anlage.pdf", "application/pdf", plain_pdf(script=True)),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        ((file, result),) = self.held(doc).values()
        self.assertIsNone(file)
        self.assertTrue(result.startswith("not kept: "), result)

    # REQ-003-D086
    def test_a_held_pdf_cut_off_is_listed_as_not_kept(self):
        invoice = ubl_invoice(held=(("anlage.pdf", "application/pdf", plain_pdf()[:100]),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        ((file, result),) = self.held(doc).values()
        self.assertIsNone(file)
        self.assertTrue(result.startswith("not kept: "), result)

    def test_reading_again_replaces_the_held_files(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        ((before, _),) = self.held(doc).values()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        doc = self.read(doc)
        ((after, _),) = self.held(doc).values()
        self.assertNotEqual(before, after)
        self.assertFalse(frappe.db.exists("File", before))

    def test_only_the_intakes_own_files_are_handed_out(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        other = self.read(self.received(("andere.xml", ubl_invoice(number="UBL-2"))))
        with self.assertRaises(frappe.ValidationError):
            self.download(doc, other.files[0].file)

    # REQ-001-D080
    def test_a_user_who_may_not_read_the_intake_gets_no_file(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            self.download(doc, doc.files[0].file)

    def test_a_file_not_the_intakes_is_neither_handed_out_nor_read(self):
        doc = self.read(
            self.received(("rechnung.xml", ubl_invoice(held=(("a.csv", "text/csv", b"a"),))))
        )
        secret = self.secret(ubl_invoice(seller="Geheime GmbH"))
        for row in (doc.files[0], doc.held_files[0]):
            with self.subTest(row.doctype):
                frappe.db.set_value(row.doctype, row.name, "file", secret)
                with self.assertRaises(frappe.ValidationError):
                    self.download(doc, secret)
        frappe.db.set_value(DOCTYPE, doc.name, "status", "Received")
        with patch("frappe.log_error"):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertNotIn("Geheime", doc.seller_name or "")

    def test_reading_again_deletes_only_the_intakes_own_files(self):
        doc = self.read(
            self.received(("rechnung.xml", ubl_invoice(held=(("a.csv", "text/csv", b"a"),))))
        )
        secret = self.secret()
        frappe.db.set_value("E-Invoice Intake Held File", doc.held_files[0].name, "file", secret)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertTrue(frappe.db.exists("File", secret))

    def test_an_empty_file_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            self.received(("geheim.xml", b""))
        # Haflinger leaves an empty held file out; one that came all the same isn't kept.
        read = reading.Read({"number": "R-1"}, (), (reading.Held("geheim.xml", "text/xml", b""),))
        with patch.object(reading, "read_file", return_value=read):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(doc.status, "Waiting")
        ((file, result),) = self.held(doc).values()
        self.assertIsNone(file)
        self.assertTrue(result.startswith("not kept: "), result)

    def test_a_long_media_type_with_markup_is_kept_whole(self):
        invoice = ubl_invoice(held=(("a.csv", '"' * 140, b"a"),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        self.assertEqual(doc.status, "Waiting")
        self.assertTrue(doc.held_files[0].media_type.startswith("&quot;"))

    def test_held_files_of_a_reading_that_fails_leave_nothing_on_disk(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.received(("rechnung.xml", invoice))
        before = self.private_files()
        with (
            patch.object(type(doc), "save", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.private_files() - before, set())

    # REQ-003-D087
    def test_a_database_error_while_a_held_file_is_stored_ends_the_reading(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        # Frappe's for a deadlock, and the driver's, whichever Frappe uses.
        driver = sys.modules[frappe.db.OperationalError.__module__]
        errors = (
            frappe.QueryDeadlockError("Example"),
            frappe.db.OperationalError(2013),
            driver.IntegrityError(1048),
        )
        for error in errors:
            with self.subTest(type(error).__name__):
                doc = self.received(("rechnung.xml", invoice))
                with (
                    patch.object(intake_files, "_own_file_of", side_effect=error),
                    patch("frappe.log_error"),
                ):
                    doc = self.read(doc)
                self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
                self.assertEqual(doc.held_files, [])

    # REQ-003-D057
    def test_records_are_found_by_an_index(self):
        # Each change of a File looks for the rows that name it, and Frappe for the Files of its
        # hash; taking an e-mail looks for its intake with a lock, which, without an index, holds
        # every intake.
        columns = (
            ("E-Invoice Intake File", "file"),
            ("E-Invoice Intake Held File", "file"),
            (kept.ROW, "file"),
            ("File", "content_hash"),
            (DOCTYPE, "communication"),
        )
        for doctype, column in columns:
            with self.subTest(doctype):
                self.assertTrue(frappe.db.get_column_index(f"tab{doctype}", column, unique=False))

    # REQ-003-D087
    def test_the_jobs_timeout_while_a_held_file_is_stored_ends_the_reading(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.received(("rechnung.xml", invoice))
        with (
            patch(
                "frappe.core.doctype.file.file.File.save_file",
                side_effect=JobTimeoutException("Example"),
            ),
            patch("frappe.log_error"),
        ):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))

    # REQ-003-D082
    def test_a_name_with_a_line_break_is_stored_without_it(self):
        # As an e-mail's encoded name, `%0D%0A`, gives it.
        doc = self.read(self.received(("rech\r\nnung.xml", ubl_invoice())))
        stored = frappe.get_doc("File", doc.files[0].file)
        self.assertEqual(stored.file_name, "rech__nung.xml")
        response = self.download(doc, stored.name)
        self.assertIn("rech__nung.xml", response.headers["Content-Disposition"])
        # As an earlier version stored it.
        stored.db_set("file_name", "rech\r\nnung.xml")
        response = self.download(doc, stored.name)
        self.assertIn("rech__nung.xml", response.headers["Content-Disposition"])

    def test_a_name_with_umlauts_is_downloaded_as_it_is(self):
        doc = self.read(self.received(("Lieferschein_Müller.xml", ubl_invoice())))
        response = self.download(doc, doc.files[0].file)
        self.assertIn("Lieferschein_M%C3%BCller.xml", response.headers["Content-Disposition"])

    def test_a_held_file_is_downloaded_under_the_name_the_intake_shows(self):
        for content in (b"erste", b"zweite"):
            invoice = ubl_invoice(held=(("zeiten.csv", "text/csv", content),))
            doc = self.read(self.received(("rechnung.xml", invoice)))
        response = self.download(doc, doc.held_files[0].file)
        self.assertEqual(response.data, b"zweite")
        self.assertIn("filename=zeiten.csv", response.headers["Content-Disposition"])

    def test_a_held_pdf_is_checked_whatever_its_name(self):
        script = plain_pdf(script=True)
        held = ((".pdf", "application/pdf", script), ("anlage", "application/octet-stream", script))
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(held=held))))
        held_files = self.held(doc)
        self.assertEqual(list(held_files), ["pdf.pdf", "anlage.pdf"])
        for file, result in held_files.values():
            self.assertIsNone(file)
            self.assertTrue(result.startswith("not kept: "), result)


ACCOUNT = "Example Rechnungen"
MAILBOX = "rechnungen@example.com"
SUPPLIER = "lieferant@example.com"


class TestEmail(IntakeTestCase):
    def setUp(self):
        super().setUp()
        if not frappe.db.exists("Email Account", ACCOUNT):
            frappe.get_doc(
                {
                    "doctype": "Email Account",
                    "email_account_name": ACCOUNT,
                    "email_id": MAILBOX,
                    "append_to": DOCTYPE,
                }
            ).insert()

    def message(
        self,
        *files: tuple[str, bytes],
        subject="Ihre Rechnung",
        reply_to=None,
        sender=SUPPLIER,
        account=ACCOUNT,
        append_to: str | None = DOCTYPE,
    ):
        """An e-mail from `sender` with `files` attached, as Frappe received it for `account`,
        in a folder that appends to `append_to`, before the app took it; and its Message-ID."""
        message = EmailMessage()
        message["From"] = f"Example Lieferant <{sender}>"
        message["To"] = MAILBOX
        message["Subject"] = subject
        message["Date"] = format_datetime(now_datetime().astimezone())
        message_id = f"<{frappe.generate_hash(length=12)}@example.com>"
        message["Message-ID"] = message_id
        if reply_to:
            message["In-Reply-To"] = reply_to
        message.set_content("Anbei die Rechnung.")
        for name, content in files:
            message.add_attachment(
                content, maintype="application", subtype="octet-stream", filename=name
            )
        email_account = frappe.get_doc("Email Account", account)
        with patch("frappe.enqueue") as enqueue:
            communication = InboundMail(
                message.as_bytes(), email_account, 1, 0, append_to
            ).process()
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["communication"], communication.name)
        return communication, message_id

    def take(self, communication: str, intake_name: str | None = None):
        """The intakes of the e-mail once the app took it and read them, in the order made."""
        with patch("frappe.enqueue") as enqueue, patch.object(frappe.db, "commit"):
            intake.receive(communication, intake_name)
        for doc in self.of(communication):
            if doc.status == "Received":
                self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
                self.read(doc)
        return self.of(communication)

    def emailed(self, *files: tuple[str, bytes], **message):
        """The intakes of an e-mail from the supplier with `files` attached, once Frappe received
        it and the app took and read it, in the order made; and the e-mail's Message-ID."""
        communication, message_id = self.message(*files, **message)
        return self.take(communication.name), message_id

    def of(self, communication: str):
        names = frappe.get_all(
            DOCTYPE,
            filters={"communication": communication},
            order_by="creation, name",
            pluck="name",
        )
        return [frappe.get_doc(DOCTYPE, name) for name in names]

    def names(self, doc) -> list[str]:
        return [row.file_name for row in doc.files]

    # REQ-003-D003, REQ-003-D040
    def test_email(self):
        (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()), subject="Rechnung <b>R-1</b>")
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        self.assertEqual(doc.email_sender, SUPPLIER)
        self.assertEqual(doc.email_subject, "Rechnung &lt;b&gt;R-1&lt;/b&gt;")
        self.assertIsNotNone(doc.email_date)
        file = frappe.get_doc("File", doc.files[0].file)
        self.assertEqual((file.is_private, file.attached_to_name), (1, doc.name))

    # REQ-003-D041
    def test_an_account_whose_imap_folder_appends_to_the_intake_gives_intakes(self):
        # Frappe records no folder on an e-mail: the account's folder that appends to the intake
        # makes each e-mail it receives an intake's, also one from a folder that appends to none.
        # An account of its own: the account's own Append To is empty, only a folder's is set.
        account = "Example Rechnungen IMAP"
        if not frappe.db.exists("Email Account", account):
            frappe.get_doc(
                {
                    "doctype": "Email Account",
                    "email_account_name": account,
                    "email_id": "rechnungen-imap@example.com",
                    "use_imap": 1,
                    "imap_folder": [
                        {"folder_name": "Rechnungen", "append_to": DOCTYPE},
                        {"folder_name": "INBOX"},
                    ],
                }
            ).insert()
        communication, _ = self.message(
            ("rechnung.xml", ubl_invoice()), account=account, append_to=None
        )
        # Frappe made no record of the e-mail: only the folder's Append To makes the intake.
        self.assertFalse(communication.reference_doctype)
        (doc,) = self.take(communication.name)
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))

    # REQ-003-D042
    def test_two_invoices_give_two_intakes(self):
        intakes, _ = self.emailed(
            ("eins.xml", ubl_invoice(number="R-1")), ("zwei.xml", ubl_invoice(number="R-2"))
        )
        self.assertEqual([doc.invoice_number for doc in intakes], ["R-1", "R-2"])
        self.assertEqual([self.names(doc) for doc in intakes], [["eins.xml"], ["zwei.xml"]])
        self.assertEqual({doc.status for doc in intakes}, {"Waiting"})
        second = intakes[1]
        file = frappe.get_doc("File", second.files[0].file)
        self.assertEqual(file.attached_to_name, second.name)
        with patch("frappe.enqueue"):
            intake.read_again(second.name)
        self.assertEqual(self.read(second).invoice_number, "R-2")

    # REQ-003-D043
    def test_a_zugferd_pdf_and_its_xml_give_one_intake(self):
        xml = ubl_invoice()
        (doc,), _ = self.emailed(
            ("rechnung.pdf", plain_pdf(attachment=("factur-x.xml", xml))), ("rechnung.xml", xml)
        )
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        self.assertEqual(self.names(doc), ["rechnung.pdf", "rechnung.xml"])

    # REQ-003-D014, REQ-003-D044
    def test_a_pdf_holding_another_xml_than_the_one_beside_it_waits(self):
        pdf = plain_pdf(attachment=("factur-x.xml", ubl_invoice(part_no="SP-PDF")))
        (doc,), _ = self.emailed(("rechnung.pdf", pdf), ("rechnung.xml", ubl_invoice()))
        self.assertEqual((doc.status, doc.reason), ("Waiting", "PDF and XML differ"))
        self.assertEqual(self.names(doc), ["rechnung.pdf", "rechnung.xml"])
        self.assertIn("Compare the PDF and the XML file", self.next_step(doc))
        # The operator compared them: the draft from the XML file.
        intake.create_draft(doc.name)
        doc.reload()
        self.assertEqual(doc.status, "Draft made")
        draft = frappe.get_doc("Purchase Invoice", doc.purchase_invoice)
        self.assertEqual(draft.items[0].haflinger_supplier_part_no, "SP-1")

    # REQ-003-D045
    def test_an_email_without_an_e_invoice_gives_one_intake(self):
        (doc,), _ = self.emailed(("scan.pdf", plain_pdf()))
        self.assertEqual(doc.status, "Not an e-invoice")

    # REQ-003-D046, REQ-003-D047, REQ-003-D048
    def test_other_attachments_stay_on_the_first_intake(self):
        intakes, _ = self.emailed(
            ("eins.xml", ubl_invoice(number="R-1")),
            ("agb.pdf", plain_pdf()),
            ("kaputt.xml", b"<Rechnung/>"),
            ("ATT00001.htm", b"<html><body>Signatur</body></html>"),
            ("zwei.xml", ubl_invoice(number="R-2")),
        )
        first, second = intakes
        self.assertEqual(first.status, "Waiting")
        self.assertEqual(self.names(first), ["eins.xml", "agb.pdf", "kaputt.xml", "ATT00001.htm"])
        self.assertEqual(self.names(second), ["zwei.xml"])
        results = self.results(first)
        self.assertTrue(results["kaputt.xml"].startswith("refused: "), results)
        self.assertIn("neither a CII invoice nor a UBL invoice", results["kaputt.xml"])
        self.assertIn("not read", results["ATT00001.htm"])

    # REQ-003-D049
    def test_a_reply_gives_intakes_of_its_own(self):
        (first,), message_id = self.emailed(("eins.xml", ubl_invoice(number="R-1")))
        replies, _ = self.emailed(
            ("zwei.xml", ubl_invoice(number="R-2")),
            subject="Re: Ihre Rechnung",
            reply_to=message_id,
        )
        (reply,) = replies
        self.assertNotEqual(reply.name, first.name)
        self.assertEqual(reply.invoice_number, "R-2")
        before = first.modified
        first.reload()
        self.assertEqual((first.invoice_number, first.modified), ("R-1", before))
        self.assertEqual(self.names(first), ["eins.xml"])
        self.assertEqual(
            frappe.db.get_value("Communication", reply.communication, "reference_name"), reply.name
        )

    def test_an_email_whose_subject_names_an_intake_gives_intakes_of_its_own(self):
        (first,), _ = self.emailed(("eins.xml", ubl_invoice(number="R-1")))
        (other,), _ = self.emailed(
            ("zwei.xml", ubl_invoice(number="R-2")), subject=f"Korrektur (#{first.name})"
        )
        self.assertNotEqual(other.name, first.name)
        self.assertEqual(other.invoice_number, "R-2")

    def test_an_empty_attachment_is_left_out(self):
        (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()), ("leer.pdf", b""))
        self.assertEqual(self.names(doc), ["rechnung.xml"])

    # REQ-003-D052
    def test_a_taking_that_fails_leaves_no_file(self):
        written: list[str] = []
        write_own = kept.write_own

        def write_then_fail(*args, **kwargs):
            # The first attachment written, the second refused.
            if written:
                raise RuntimeError("Example")
            file = write_own(*args, **kwargs)
            written.append(file.get_full_path())
            return file

        with (
            patch.object(kept, "write_own", side_effect=write_then_fail),
            patch("frappe.log_error"),
        ):
            (doc,), _ = self.emailed(("a.txt", b"Example a"), ("b.txt", b"Example b"))
        self.assertEqual((doc.status, self.names(doc)), ("Failed", []))
        self.assertEqual(len(written), 1)
        self.assertFalse(os.path.exists(written[0]))

    # REQ-003-D053
    def test_an_email_with_more_attachments_than_the_limit(self):
        files = [(f"{name}.txt", f"Example {name}".encode()) for name in ("leer", "a", "b", "c")]
        content = File.get_content

        def empty_first(file, *args, **kwargs):
            # Frappe drops an empty attachment of an e-mail; one it kept may read as empty.
            if file.file_name == "leer.txt" and file.attached_to_doctype == "Communication":
                return b""
            return content(file, *args, **kwargs)

        communication, _ = self.message(*files)
        # An empty one holds nothing to take, and doesn't count.
        with (
            patch.object(intake_receiving, "_ATTACHMENTS", 2),
            patch.object(File, "get_content", autospec=True, side_effect=empty_first),
        ):
            (doc,) = self.take(communication.name)
        self.assertEqual(self.names(doc), ["a.txt", "b.txt"])
        # The app's note, not a user's comment.
        comments = frappe.get_all(
            "Comment",
            filters={
                "reference_doctype": DOCTYPE,
                "reference_name": doc.name,
                "comment_type": "Info",
            },
            pluck="content",
        )
        self.assertTrue(any("c.txt" in (comment or "") for comment in comments))

    # REQ-003-D027
    def test_an_email_being_taken_is_neither_closed_nor_read_again(self):
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()))
        with patch.object(intake_receiving, "is_job_enqueued", return_value=True):
            for action, args in ((intake.read_again, ()), (intake.close, ("Example reason",))):
                with (
                    self.subTest(action.__name__),
                    patch("frappe.enqueue") as enqueue,
                    self.assertRaisesRegex(frappe.ValidationError, "being taken"),
                ):
                    action(doc.name, *args)
                enqueue.assert_not_called()
            self.assertEqual(self.offered(doc), set())
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Failed")
        self.assertEqual(self.offered(doc), {"close", "read_again"})
        # Without the queue, the form still opens, and leaves the check to the step.
        with patch.object(
            intake_receiving, "is_job_enqueued", side_effect=ConnectionError("Example")
        ):
            self.assertEqual(self.offered(doc), {"close", "read_again"})

    def test_several_intakes_are_closed_where_the_queue_does_not_answer(self):
        # The e-mail's intake, which asks the queue whether its e-mail is being taken, is named;
        # the others are closed (REQ-003-PRS-F002).
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            (emailed,), _ = self.emailed(("rechnung.xml", ubl_invoice()))
        uploaded = self.read(self.received(("rechnung.xml", ubl_invoice(number="R-2"))))
        with patch.object(
            intake_receiving,
            "is_job_enqueued",
            side_effect=redis.exceptions.ConnectionError("Example"),
        ):
            refused = intake.close_several([emailed.name, uploaded.name], "Werbung")
        self.assertEqual([name for name, _why in refused], [emailed.name])
        self.assertEqual(frappe.db.get_value(DOCTYPE, uploaded.name, "status"), "Closed")

    # REQ-003-D027
    def test_the_intake_frappe_made_for_an_email_is_not_closed_before_it_is_taken(self):
        # Closed, the taking would give the e-mail an intake of its own, and read it.
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        name = communication.reference_name
        with (
            patch.object(intake_receiving, "is_job_enqueued", return_value=True),
            self.assertRaisesRegex(frappe.ValidationError, "being taken"),
        ):
            intake.close(name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, name, "status"), "Received")

    # REQ-003-D052
    def test_an_email_the_app_can_not_take_fails_its_intake(self):
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error") as log_error,
        ):
            (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()))
        log_error.assert_called_once()
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.names(doc), [])
        # Read again takes the e-mail's attachments again.
        with patch("frappe.enqueue") as enqueue:
            intake.read_again(doc.name)
        kwargs = enqueue.call_args.kwargs
        self.assertEqual((kwargs["communication"], kwargs["intake"]), (doc.communication, doc.name))
        (doc,) = self.take(doc.communication, doc.name)
        self.assertEqual((doc.status, self.names(doc)), ("Waiting", ["rechnung.xml"]))

    # REQ-003-D029, REQ-003-D030
    def test_an_email_never_taken_is_taken_again_by_the_scheduler(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        changed = now_datetime() - timedelta(minutes=11)
        frappe.db.set_value(DOCTYPE, made, "modified", changed, update_modified=False)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        kwargs = enqueue.call_args.kwargs
        self.assertEqual((kwargs["communication"], kwargs["intake"]), (communication.name, made))
        # Taken then: its reading has its 10 minutes again before it fails.
        with patch("frappe.enqueue"), patch.object(frappe.db, "commit"):
            intake.receive(communication.name, made)
        self.assertIsNone(frappe.db.get_value(DOCTYPE, made, "reason"))

    # REQ-003-D056
    def test_a_taking_the_database_stops_is_retried(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        for error in (frappe.QueryDeadlockError("Example"), frappe.QueryTimeoutError("Example")):
            with (
                self.subTest(type(error).__name__),
                patch.object(intake_receiving, "_add_file", side_effect=error),
                patch("frappe.log_error"),
                self.assertRaises(type(error)),
            ):
                intake.receive(communication.name, made)
            doc = frappe.get_doc(DOCTYPE, made)
            self.assertEqual((doc.status, doc.communication), ("Received", None))

    # REQ-003-D029
    def test_an_email_taken_has_its_reading_queued_again_by_the_scheduler(self):
        # Without attachments, its intake has no files once taken.
        communication, _ = self.message()
        made = communication.reference_name
        with patch("frappe.enqueue"), patch.object(frappe.db, "commit"):
            intake.receive(communication.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, made, "communication"), communication.name)
        changed = now_datetime() - timedelta(minutes=11)
        frappe.db.set_value(DOCTYPE, made, "modified", changed, update_modified=False)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        kwargs = enqueue.call_args.kwargs
        self.assertEqual(kwargs["intake"], made)
        self.assertNotIn("communication", kwargs)

    # REQ-003-D055
    def test_an_email_taken_twice_gives_one_intake(self):
        for operator_first in (False, True):
            with self.subTest(operator_first=operator_first):
                communication, _ = self.message(("rechnung.xml", ubl_invoice()))
                made = communication.reference_name
                # The operator reads it again where Frappe's taking seemed lost; it runs after all.
                with patch("frappe.enqueue"):
                    intake.read_again(made)
                takings = [(communication.name, None), (communication.name, made)]
                if operator_first:
                    takings.reverse()
                before = frappe.db.count(DOCTYPE)
                with patch("frappe.enqueue"), patch.object(frappe.db, "commit"):
                    for taking in takings:
                        intake.receive(*taking)
                self.assertEqual(frappe.db.count(DOCTYPE), before)
                self.assertEqual([doc.name for doc in self.of(communication.name)], [made])

    # REQ-003-D055
    def test_an_email_never_taken_is_taken_by_read_again(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        self.assertEqual(frappe.db.get_value(DOCTYPE, made, "status"), "Received")
        with patch("frappe.enqueue") as enqueue:
            intake.read_again(made)
        self.assertEqual(enqueue.call_args.kwargs["intake"], made)
        (doc,) = self.take(communication.name, made)
        self.assertEqual((doc.name, doc.status), (made, "Waiting"))

    def test_a_reply_the_app_can_not_take_leaves_the_earlier_intake_as_it_was(self):
        (first,), message_id = self.emailed(("eins.xml", ubl_invoice(number="R-1")))
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            (reply,), _ = self.emailed(("zwei.xml", ubl_invoice(number="R-2")), reply_to=message_id)
        self.assertNotEqual(reply.name, first.name)
        self.assertEqual((reply.status, reply.reason), ("Failed", "reading stopped"))
        first.reload()
        self.assertEqual((first.status, first.invoice_number), ("Waiting", "R-1"))

    # REQ-003-D051
    def test_two_xml_files_with_one_number_give_two_intakes(self):
        intakes, _ = self.emailed(
            ("rechnung.xml", ubl_invoice()), ("korrektur.xml", ubl_invoice(prepaid="100.00"))
        )
        self.assertEqual(
            [self.names(doc) for doc in intakes], [["rechnung.xml"], ["korrektur.xml"]]
        )
        first, second = intakes
        self.assertEqual((first.status, first.reason), ("Waiting", NO_DRAFT_YET))
        # The second names the first, as a known invoice number (REQ-003-PRS-F014).
        self.assertEqual((second.status, second.earlier), ("Waiting", first.name))

    # REQ-003-D050
    def test_a_reply_frappe_files_under_another_document_gives_an_intake(self):
        todo = frappe.get_doc({"doctype": "ToDo", "description": "Bestellung"}).insert()
        frappe.get_doc(
            {
                "doctype": "Communication",
                "communication_type": "Communication",
                "sent_or_received": "Sent",
                "subject": "Bestellung",
                "reference_doctype": "ToDo",
                "reference_name": todo.name,
                "message_id": "bestellung@example.com",
            }
        ).insert(ignore_permissions=True)
        (doc,), _ = self.emailed(
            ("rechnung.xml", ubl_invoice()), reply_to="<bestellung@example.com>"
        )
        self.assertEqual(doc.status, "Waiting")
        email = frappe.db.get_value(
            "Communication", doc.communication, ["reference_doctype", "reference_name"]
        )
        self.assertEqual(tuple(email), ("ToDo", todo.name))

    def test_an_intake_closed_before_its_email_was_taken_stays_as_it_is(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        intake.close(made, "Example reason")
        (doc,) = self.take(communication.name)
        self.assertNotEqual(doc.name, made)
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(frappe.db.get_value(DOCTYPE, made, "status"), "Closed")
        self.assertEqual(frappe.get_doc(DOCTYPE, made).files, [])
