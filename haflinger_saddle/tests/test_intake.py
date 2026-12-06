"""The intake of a received e-invoice: uploaded (REQ-003-PRS-F003), read through Haflinger in a
background job (REQ-003-PRS-F005) within its size and time limits (REQ-003-PRS-F007,
REQ-003-PRS-F008), shown with its status, what was read and its findings (REQ-003-PRS-F001,
REQ-003-PRS-F006), closed or read again, and found where its reading stopped
(REQ-003-PRS-F002); its files, and those its e-invoice holds, only for download
(REQ-003-PRS-F009). Until drafts are made, an e-invoice read waits, "no draft made yet"."""

import os
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils.response import as_raw
from rq.timeouts import JobTimeoutException

from haflinger_saddle import intake, reading
from haflinger_saddle.tests.received_files import plain_pdf, ubl_invoice
from haflinger_saddle.tests.test_submit import LEITWEG_ID, SubmitTestCase

DOCTYPE = "E-Invoice Intake"
NO_DRAFT_YET = "no draft made yet"
MB = 1_048_576


def padded(content: bytes, size: int) -> bytes:
    """An XML file of `size` bytes: `content` with white space before its root's end."""
    head, _, tail = content.rpartition(b"</")
    return head + b" " * (size - len(content)) + b"</" + tail


class IntakeTestCase(SubmitTestCase):
    def received(self, *files: tuple[str, bytes]):
        """A new intake of the files, not read yet."""
        return intake.create(list(files))

    def read(self, doc):
        """The intake once the background job read it; the job's commit of its reading mark is
        left out, so that the test's changes are rolled back."""
        with patch.object(frappe.db, "commit"):
            intake.read(doc.name)
        doc.reload()
        return doc

    def marked(self, doc, minutes_ago: float):
        """The intake, marked as being read since `minutes_ago`."""
        started = frappe.utils.now_datetime() - timedelta(minutes=minutes_ago)
        doc.db_set("reading_started", started)
        return doc

    def results(self, doc) -> dict[str, str]:
        """What became of each received file, by its name."""
        return {row.file_name: row.result for row in doc.files}

    def findings(self, doc, listed: str) -> list[str]:
        """The rules of the findings in one of the intake's lists."""
        return [row.rule for row in doc.findings if row.list == listed]

    def xrechnung_xml(self) -> bytes:
        """A CII invoice, as the app writes one in XRechnung."""
        self.profile("XRechnung", LEITWEG_ID)
        invoice = self.sales_invoice()
        invoice.submit()
        return self.kept_file(invoice)[1]

    def zugferd_pdf(self) -> bytes:
        """A ZUGFeRD PDF, as the app writes one in EN 16931."""
        self.profile("EN 16931")
        invoice = self.sales_invoice()
        invoice.submit()
        content = self.kept_file(invoice)[1]
        self.assertTrue(content.startswith(b"%PDF"))
        return content


class TestUpload(IntakeTestCase):
    def test_upload(self):
        for name, content in [
            ("rechnung.xml", self.xrechnung_xml()),
            ("rechnung.pdf", self.zugferd_pdf()),
            ("invoice-ubl.xml", ubl_invoice()),
        ]:
            with self.subTest(name):
                doc = self.received((name, content))
                self.assertEqual(doc.status, "Received")
                doc = self.read(doc)
                self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
                self.assertEqual(self.results(doc), {name: "E-invoice"})
        doc = self.read(self.received(("scan.pdf", plain_pdf())))
        self.assertEqual(doc.status, "Not an e-invoice")
        self.assertIn("scan.pdf", doc.reason)

    def test_an_uploaded_file_is_private_and_attached_to_its_intake(self):
        frappe.local.uploaded_file = ubl_invoice()
        frappe.local.uploaded_filename = "rechnung.xml"
        self.addCleanup(setattr, frappe.local, "uploaded_file", None)
        self.addCleanup(setattr, frappe.local, "uploaded_filename", None)
        name = intake.upload()
        (file,) = frappe.get_all(
            "File",
            filters={"attached_to_doctype": DOCTYPE, "attached_to_name": name},
            fields=["is_private", "file_name"],
        )
        self.assertEqual((file.is_private, file.file_name), (1, "rechnung.xml"))
        self.assertEqual(frappe.get_doc(DOCTYPE, name).status, "Received")

    def test_a_user_who_may_not_create_intakes_can_not_upload(self):
        frappe.local.uploaded_file = ubl_invoice()
        frappe.local.uploaded_filename = "rechnung.xml"
        self.addCleanup(setattr, frappe.local, "uploaded_file", None)
        self.addCleanup(setattr, frappe.local, "uploaded_filename", None)
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            intake.upload()


class TestReading(IntakeTestCase):
    def test_reading(self):
        with patch("frappe.enqueue") as enqueue:
            doc = self.received(("rechnung.xml", ubl_invoice()))
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
        doc.reload()
        self.assertEqual(doc.status, "Received")
        self.assertEqual(self.read(doc).status, "Waiting")

    def test_a_file_neither_xml_nor_pdf_stays_unread(self):
        with patch("haflinger_saddle.reading.read_file", wraps=reading.read_file) as read_file:
            doc = self.read(
                self.received(("rechnung.xml", ubl_invoice()), ("agb.docx", b"PK\x03\x04 Word"))
            )
        read_file.assert_called_once()
        self.assertEqual(doc.status, "Waiting")
        results = self.results(doc)
        self.assertEqual(results["rechnung.xml"], "E-invoice")
        self.assertIn("not read", results["agb.docx"])

    def test_files_the_job_has_no_time_left_for_are_named_unread(self):
        files = [(f"rechnung-{n}.xml", ubl_invoice(number=f"UBL-{n}")) for n in range(4)]
        doc = self.received(*files)
        with patch.object(intake, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        for name, _ in files:
            self.assertIn("not read in time", self.results(doc)[name])


class TestIntake(IntakeTestCase):
    def test_intake(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(period=True, prepaid="100.00"))))
        self.assertEqual(
            (doc.seller_name, doc.invoice_number, str(doc.invoice_date)),
            ("Example Lieferant GmbH", "UBL-2026-001", "2026-11-02"),
        )
        shown = intake.read_values_html(doc)
        for value in ("Zahlbar innerhalb von 30 Tagen", "2026-10-01", "2026-10-31", "100.00"):
            self.assertIn(value, shown)

    def test_what_was_read_is_shown_as_text(self):
        doc = self.read(
            self.received(("rechnung.xml", ubl_invoice(number="&lt;b&gt;R-1&lt;/b&gt;")))
        )
        shown = intake.read_values_html(doc)
        self.assertIn("&lt;b&gt;R-1&lt;/b&gt;", shown)
        self.assertNotIn("<b>R-1", shown)

    def test_an_xml_file_haflinger_refuses_fails_with_its_reason(self):
        doc = self.read(self.received(("rechnung.xml", b"<Rechnung/>")))
        self.assertEqual(doc.status, "Failed")
        self.assertIn("rechnung.xml", doc.reason)
        self.assertFalse(doc.read_values)

    def test_a_pdf_without_an_e_invoice_names_haflingers_reason(self):
        doc = self.read(self.received(("scan.pdf", plain_pdf())))
        self.assertEqual(doc.status, "Not an e-invoice")
        self.assertIn("scan.pdf", self.results(doc))
        self.assertTrue(self.results(doc)["scan.pdf"])

    def test_a_reading_that_stops_fails_with_the_reason(self):
        with (
            patch.object(reading, "CHILD", "haflinger_saddle.no_such_module"),
            patch("frappe.log_error"),
        ):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))


class TestWhatTheFileSays(IntakeTestCase):
    def test_html_in_a_value_is_stored_as_text(self):
        name = "&lt;a href='https://example.invalid'&gt;Example&lt;/a&gt; &amp; Co"
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(seller=name))))
        self.assertEqual(
            doc.seller_name,
            "&lt;a href=&#39;https://example.invalid&#39;&gt;Example&lt;/a&gt; & Co",
        )

    def test_a_seller_with_an_ampersand_is_found_by_it(self):
        name = "Example Lieferant GmbH &amp; Co. KG"
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(seller=name))))
        found = frappe.get_all(DOCTYPE, filters={"seller_name": ["like", "%GmbH & Co%"]})
        self.assertEqual([row.name for row in found], [doc.name])

    def test_a_long_finding_is_cut_and_the_intake_still_read(self):
        long_terms = "Zweite Bedingung " + "&amp;" * 20000
        content = ubl_invoice(dropped=True).replace(b"Zweite Bedingung", long_terms.encode())
        doc = self.read(self.received(("rechnung.xml", content)))
        self.assertEqual(doc.status, "Waiting")
        (dropped,) = [row for row in doc.findings if row.list == "Reading"]
        # Cut before its markup is escaped, it stays well within the column's 64 KB.
        self.assertLess(len(dropped.text.encode()), 16000)
        self.assertTrue(dropped.text.endswith("…"))

    def test_a_long_invoice_number_is_cut_where_the_intake_shows_it(self):
        number = "R" * 200
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(number=number))))
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(doc.invoice_number, "R" * 139 + "…")
        self.assertIn(number, intake.read_values_html(doc))

    def test_an_error_the_job_does_not_expect_fails_the_intake(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        frappe.delete_doc("File", doc.files[0].file, force=True)
        with patch("frappe.log_error") as log_error:
            doc = self.read(doc)
        log_error.assert_called_once()
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.results(doc), {"rechnung.xml": "not read: reading stopped"})

    def test_a_reading_that_stops_is_logged_with_the_childs_error(self):
        with (
            patch.object(reading, "CHILD", "haflinger_saddle.no_such_module"),
            patch("frappe.log_error") as log_error,
        ):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        log_error.assert_called_once()
        self.assertIn(doc.name, log_error.call_args.kwargs["title"])
        self.assertIn("no_such_module", log_error.call_args.kwargs["message"])


class TestFindings(IntakeTestCase):
    def test_findings(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(dropped=True))))
        self.assertEqual(self.findings(doc, "Reading"), ["HAFL-DROPPED"])
        self.assertIn("BR-DE-TMP-32", self.findings(doc, "German VAT check"))
        (dropped,) = [row for row in doc.findings if row.list == "Reading"]
        self.assertEqual((dropped.flag, dropped.terms), ("warning", "BT-20"))
        self.assertIn("Zweite Bedingung", dropped.text)

    def test_the_german_check_runs_only_for_a_seller_in_germany(self):
        french = ubl_invoice().replace(
            b"<cbc:IdentificationCode>DE</cbc:IdentificationCode>",
            b"<cbc:IdentificationCode>FR</cbc:IdentificationCode>",
            1,
        )
        doc = self.read(self.received(("facture.xml", french)))
        self.assertEqual(self.findings(doc, "German VAT check"), [])
        self.assertEqual(doc.status, "Waiting")

    def test_rules_without_a_verdict_say_so(self):
        with patch.object(reading, "CHECK_TIME_LIMIT", 0.001):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        for listed in ("Official rules", "German VAT check"):
            (row,) = [row for row in doc.findings if row.list == listed]
            self.assertEqual(row.flag, "no verdict")
        self.assertEqual(doc.status, "Waiting")


class TestSizeLimit(IntakeTestCase):
    def test_size_limit(self):
        with patch("haflinger_saddle.reading.read_file") as read_file:
            doc = self.read(self.received(("gross.xml", padded(ubl_invoice(), 20 * MB + 1))))
        read_file.assert_not_called()
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))

    def test_a_file_of_the_limit_is_read(self):
        with patch(
            "haflinger_saddle.reading.read_file", side_effect=reading.Refused("refused")
        ) as read_file:
            self.read(self.received(("gross.xml", padded(ubl_invoice(), 20 * MB))))
        read_file.assert_called_once()
        self.assertEqual(len(read_file.call_args.args[0]), 20 * MB)

    def test_a_pdf_too_large_beside_an_e_invoice_is_named(self):
        large = plain_pdf(21 * MB)
        doc = self.read(self.received(("rechnung.xml", ubl_invoice()), ("anlage.pdf", large)))
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("too large", self.results(doc)["anlage.pdf"])


class TestTimeLimit(IntakeTestCase):
    def test_reading_time_limit(self):
        with patch.object(reading, "FILE_TIME_LIMIT", 0.001):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        self.assertFalse(doc.read_values)
        self.assertFalse(doc.seller_name)
        self.assertEqual(list(doc.findings), [])


class TestIntakeLifecycle(IntakeTestCase):
    def test_intake_lifecycle(self):
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        failed = self.read(self.received(("rechnung.xml", b"<Rechnung/>")))
        not_one = self.read(self.received(("scan.pdf", plain_pdf())))
        statuses = [doc.status for doc in (waiting, failed, not_one)]
        self.assertEqual(statuses, ["Waiting", "Failed", "Not an e-invoice"])
        for doc in (waiting, failed, not_one):
            with self.subTest(doc.status):
                intake.close(doc.name)
                doc.reload()
                self.assertEqual(doc.status, "Closed")
                self.assertIn("closed", doc.reason)
        closed = frappe.get_all(DOCTYPE, filters={"status": "Closed"}, pluck="name")
        self.assertTrue({waiting.name, failed.name, not_one.name} <= set(closed))
        with self.assertRaises(frappe.ValidationError):
            intake.close(waiting.name)

    def test_an_intake_with_a_draft_can_not_be_closed_nor_read_again(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        doc.db_set("status", "Draft made")
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.ValidationError):
                action(doc.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Draft made")

    def test_reading_again_replaces_what_was_read(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        with patch.object(intake, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        intake.close(doc.name)
        with patch("frappe.enqueue") as enqueue:
            intake.read_again(doc.name)
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
        doc.reload()
        self.assertEqual((doc.status, doc.reason), ("Received", None))
        self.assertEqual(self.results(doc), {"rechnung.xml": None})
        doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        self.assertEqual(doc.seller_name, "Example Lieferant GmbH")

    def test_an_intake_being_read_can_not_be_closed_nor_read_again(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        self.marked(doc, minutes_ago=1)
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.ValidationError):
                action(doc.name)
        doc.db_set("reading_started", None)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        intake.close(doc.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")

    def test_an_intake_whose_reading_stopped_can_be_closed_without_the_scheduler(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        intake.close(doc.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertEqual(self.read(doc).status, "Waiting")

    def test_a_user_who_may_not_change_intakes_can_not_close_nor_read_again(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.PermissionError):
                action(doc.name)

    def test_the_reading_is_marked_and_committed_while_it_runs(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        seen = []
        original = reading.read_file

        with patch.object(frappe.db, "commit") as commit:

            def read_file(content, *, timeout):
                marked = frappe.db.get_value(DOCTYPE, doc.name, "reading_started")
                seen.append((marked, commit.called))
                return original(content, timeout=timeout)

            with patch.object(reading, "read_file", read_file):
                intake.read(doc.name)
        ((marked, committed),) = seen
        self.assertIsNotNone(marked)
        self.assertTrue(committed)
        doc.reload()
        self.assertEqual(doc.status, "Waiting")
        self.assertIsNone(doc.reading_started)

    def test_a_reading_already_started_is_not_started_again(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=1)
        with patch.object(reading, "read_file") as read_file:
            doc = self.read(doc)
        read_file.assert_not_called()
        self.assertEqual(doc.status, "Received")

    def test_a_reading_that_stopped_is_found(self):
        stopped = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        running = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=1)
        intake.find_stopped()
        stopped.reload()
        running.reload()
        self.assertEqual((stopped.status, stopped.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.results(stopped), {"rechnung.xml": "not read: reading stopped"})
        self.assertIsNone(stopped.reading_started)
        self.assertEqual(running.status, "Received")
        self.assertIsNotNone(running.reading_started)

    def test_the_check_for_a_stopped_reading_is_scheduled(self):
        scheduled = frappe.get_hooks("scheduler_events")
        self.assertIn("haflinger_saddle.intake.find_stopped", scheduled.get("all", []))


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

    def test_files(self):
        pdf = plain_pdf()
        invoice = ubl_invoice(
            held=((EVIL, "text/html", HTML), ("lieferschein.pdf", "application/pdf", pdf))
        )
        doc = self.read(self.received(("rechnung.xml", invoice), ("scan.pdf", pdf)))
        self.assertEqual(doc.status, "Waiting")
        held = self.held(doc)
        self.assertEqual(list(held), ["evil_script_.html", "lieferschein.pdf"])
        for name, content in (("evil_script_.html", HTML), ("lieferschein.pdf", pdf)):
            file = frappe.get_doc("File", held[name][0])
            self.assertEqual(held[name][1], "kept")
            self.assertEqual(
                (file.is_private, file.attached_to_doctype, file.attached_to_name),
                (1, DOCTYPE, doc.name),
            )
            self.assertEqual(file.get_content(encodings=()), content)
        received = {row.file_name: row.file for row in doc.files}
        for file, content in ((received["scan.pdf"], pdf), (held["evil_script_.html"][0], HTML)):
            response = self.download(doc, file)
            self.assertEqual(response.mimetype, "application/octet-stream")
            self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
            self.assertEqual(response.data, content)
        self.assertIn("filename=evil_script_.html", response.headers["Content-Disposition"])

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

    def test_a_held_pdf_frappe_refuses_is_listed_as_not_kept(self):
        invoice = ubl_invoice(held=(("anlage.pdf", "application/pdf", plain_pdf(script=True)),))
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
