"""The intake of a received e-invoice: uploaded (REQ-003-PRS-F003), read through Haflinger in a
background job (REQ-003-PRS-F005) within its size and time limits (REQ-003-PRS-F007,
REQ-003-PRS-F008), shown with its status, what was read and its findings (REQ-003-PRS-F001,
REQ-003-PRS-F006), closed or read again, and found where its reading stopped
(REQ-003-PRS-F002). These tests make no draft, and an e-invoice read waits, "no draft made
yet"."""

import json
import time
from datetime import date
from unittest.mock import patch

import frappe
from frappe.utils import formatdate

from haflinger_saddle import codes, intake, reading
from haflinger_saddle.intake import common as intake_common
from haflinger_saddle.intake import job as intake_job
from haflinger_saddle.intake import reasons as intake_reasons
from haflinger_saddle.intake import receiving as intake_receiving
from haflinger_saddle.tests.intake_case import (
    DOCTYPE,
    NO_DRAFT_YET,
    SECOND_BUYER,
    IntakeTestCase,
    second_company_and_users,
)
from haflinger_saddle.tests.received_files import plain_pdf, ubl_invoice
from haflinger_saddle.tests.test_codes import make_list

MB = 1_048_576


def padded(content: bytes, size: int) -> bytes:
    """An XML file of `size` bytes: `content` with white space before its root's end."""
    head, _, tail = content.rpartition(b"</")
    return head + b" " * (size - len(content)) + b"</" + tail


class TestUpload(IntakeTestCase):
    # REQ-003-D039
    def test_the_purchase_invoice_list_leads_to_the_intakes(self):
        listed = frappe.get_hooks("doctype_list_js").get("Purchase Invoice") or []
        self.assertIn("public/js/purchase_invoice_list.js", listed)

    # REQ-003-D036, REQ-003-D037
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
                # The app's own invoices are for a customer, not for a company of the site.
                self.assertEqual(doc.status, "Waiting")
                self.assertEqual(self.results(doc), {name: "E-invoice"})
        doc = self.read(self.received(("scan.pdf", plain_pdf())))
        self.assertEqual(doc.status, "Not an e-invoice")
        self.assertIn("scan.pdf", doc.reason)

    # REQ-003-D038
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

    # REQ-001-D080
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
    # REQ-003-D001, REQ-003-D058
    def test_reading(self):
        with patch("frappe.enqueue") as enqueue:
            doc = self.received(("rechnung.xml", ubl_invoice()))
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
        doc.reload()
        self.assertEqual(doc.status, "Received")
        self.assertEqual(self.read(doc).status, "Waiting")

    # REQ-003-D059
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

    # REQ-003-D060
    def test_files_the_job_has_no_time_left_for_are_named_unread(self):
        files = [(f"rechnung-{n}.xml", ubl_invoice(number=f"UBL-{n}")) for n in range(4)]
        doc = self.received(*files)
        with patch.object(intake_job, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        for name, _ in files:
            self.assertIn("not read in time", self.results(doc)[name])

    # REQ-003-D060
    def test_files_after_the_jobs_time_are_named_unread_beside_the_one_read(self):
        files = [(f"rechnung-{n}.xml", ubl_invoice(number=f"UBL-{n}")) for n in range(4)]
        doc = self.received(*files)
        read_file = reading.read_file

        def read_then_spend_the_time(content, *, timeout):
            read = read_file(content, timeout=timeout)
            time.sleep(10)
            return read

        with (
            patch.object(intake_job, "JOB_TIME_LIMIT", 10),
            patch.object(reading, "read_file", read_then_spend_the_time),
        ):
            doc = self.read(doc)
        results = self.results(doc)
        self.assertEqual((doc.status, results["rechnung-0.xml"]), ("Waiting", "E-invoice"))
        for name, _ in files[1:]:
            self.assertIn("not read in time", results[name])


class TestIntake(IntakeTestCase):
    # REQ-003-D002, REQ-003-D058
    def test_intake(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(period=True, prepaid="100.00"))))
        self.assertEqual(
            (doc.seller_name, doc.invoice_number, str(doc.invoice_date)),
            ("Example Lieferant GmbH", "UBL-2026-001", "2026-11-02"),
        )
        shown = intake.read_values_html(doc)
        for value in (
            "Zahlbar innerhalb von 30 Tagen",
            formatdate("2026-10-01"),
            formatdate("2026-10-31"),
            "100.00",
        ):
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

    def test_a_pdf_haflinger_can_not_read_fails_with_its_reason(self):
        # A name of its own, as Frappe refuses to store a broken PDF named so.
        doc = self.read(self.received(("kaputt.bin", b"%PDF-1.7\n broken")))
        self.assertEqual(doc.status, "Failed")
        self.assertIn("kaputt.bin", doc.reason)
        self.assertTrue(self.results(doc)["kaputt.bin"].startswith("refused: "))

    # REQ-003-D071
    def test_a_pdf_too_large_once_unpacked_fails_too_large(self):
        xml = ubl_invoice().replace(b"</Invoice>", b" " * 20_000 + b"</Invoice>")
        pdf = plain_pdf(attachment=("factur-x.xml", xml), compressed=True)
        with patch.object(reading, "MAX_SIZE", 8000):
            doc = self.read(self.received(("rechnung.pdf", pdf)))
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))
        result = self.results(doc)["rechnung.pdf"]
        self.assertTrue(result.startswith("too large: "), result)
        self.assertIn("factur-x.xml", result)

    def test_a_reading_that_stops_fails_with_the_reason(self):
        with (
            patch.object(reading, "CHILD", "haflinger_saddle.no_such_module"),
            patch("frappe.log_error"),
        ):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))


class TestWhatWasRead(IntakeTestCase):
    # REQ-003-D018
    def test_a_long_list_is_shown_in_part(self):
        notes = [{"text": f"Example {number}"} for number in range(501)]
        doc = frappe._dict(read_values=json.dumps({"notes": notes}))
        shown = intake.read_values_html(doc)
        self.assertEqual(shown.count("<li>"), 500)
        self.assertIn("Example 499", shown)
        self.assertNotIn("Example 500", shown)
        self.assertIn("1 further", shown)

    # REQ-003-D007
    def test_what_was_read_is_readable(self):
        make_list(codes.PAYMENT_MEANS, "2026-12-01", {"58": []})
        make_list(codes.VAT_CATEGORIES, "2026-12-01", {"S": []})
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        shown = intake.read_values_html(doc)
        for said in ("VAT ID", "Payment means", "58 (Name of 58)", "S (Name of S)"):
            self.assertIn(said, shown)
        self.assertIn(formatdate("2026-11-02"), shown)
        self.assertNotIn("Vat id", shown)
        # A code a list doesn't hold, as its markup, stays as it came, escaped.
        doc.db_set("read_values", json.dumps({"type_code": "<b>9</b>"}))
        self.assertIn("&lt;b&gt;9&lt;/b&gt;", intake.read_values_html(doc))

    # REQ-003-D007
    def test_what_was_read_shows_each_value_as_stated(self):
        make_list(codes.UNITS, "2026-12-01", {"H87": [], "DAY": []})
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        unit = {"unit_code": "H87", "item_country_of_origin": "DE"}
        read = {
            "issue_date": "0001-01-01",
            "due_date": "2026-13-45",
            "lines": [unit] * 50,
            "payment_schedule": [{"discount": {"basis_period_unit": "DAY"}}],
        }
        doc.db_set("read_values", json.dumps(read))
        with patch.object(codes, "code_name", wraps=codes.code_name) as named:
            shown = intake.read_values_html(doc)
        # A date as stated, not today's for one Frappe takes for none; one that isn't a date as
        # it came.
        self.assertIn(formatdate(date(1, 1, 1)), shown)
        self.assertNotIn(formatdate(date.today()), shown)
        self.assertIn("2026-13-45", shown)
        for said in ("DAY (Name of DAY)", "DE (Germany)"):
            self.assertIn(said, shown)
        # Each code is named once, however many lines show it.
        self.assertEqual(named.call_count, 2)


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
        # Gone as only the database can lose it: Frappe deletes it only with the intake.
        frappe.db.delete("File", doc.files[0].file)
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
    # REQ-001-D029, REQ-001-D067
    # REQ-003-D058, REQ-003-D064
    def test_findings(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(dropped=True))))
        self.assertEqual(self.findings(doc, "Reading"), ["HAFL-DROPPED"])
        self.assertIn("BR-DE-TMP-32", self.findings(doc, "German VAT check"))
        (dropped,) = [row for row in doc.findings if row.list == "Reading"]
        self.assertEqual((dropped.flag, dropped.terms), ("warning", "BT-20"))
        self.assertIn("Zweite Bedingung", dropped.text)
        # Where in the e-invoice, as Haflinger gives it: the second payment terms' note.
        self.assertIn("PaymentTerms[2]", dropped.location)

    # REQ-001-D029
    # REQ-003-D068
    def test_a_finding_names_the_drafts_field(self):
        found = {"list": "Official rules", "flag": "error", "rule": "BR-CO-13", "text": "Example"}
        row = intake_job._finding({**found, "terms": ["BT-109", "BT-131"]})
        self.assertEqual(row["fields"], "Net Total, Amount (Purchase Invoice Item)")
        # As the draft's form labels them, a line's category in both templates that may hold it.
        fields = intake_job._finding({**found, "terms": ["BT-106", "BT-31", "BT-151"]})["fields"]
        self.assertEqual(
            fields,
            "Total, Tax Id, Item Tax Template (Purchase Invoice Item), "
            "Purchase Taxes and Charges Template",
        )
        # A term no field of the draft holds names none.
        self.assertFalse(intake_job._finding({**found, "terms": ["BT-24"]})["fields"])
        meta = frappe.get_meta("E-Invoice Intake Finding")
        self.assertTrue(meta.get_field("fields").in_list_view)

    # REQ-001-D034
    def test_an_xrechnung_invoice_has_br_de_tmp_32_in_both_lists(self):
        xrechnung = ubl_invoice().replace(
            b"urn:cen.eu:en16931:2017</cbc:CustomizationID>",
            b"urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
            b"</cbc:CustomizationID>",
            1,
        )
        doc = self.read(self.received(("rechnung.xml", xrechnung)))
        # Once in each: XRechnung's official rules and the German check both have the rule.
        for listed in ("Official rules", "German VAT check"):
            flags = [
                row.flag for row in doc.findings if (row.list, row.rule) == (listed, "BR-DE-TMP-32")
            ]
            self.assertEqual(flags, ["information"], listed)

    # REQ-001-D067
    def test_the_german_check_runs_only_for_a_seller_in_germany(self):
        french = ubl_invoice().replace(
            b"<cbc:IdentificationCode>DE</cbc:IdentificationCode>",
            b"<cbc:IdentificationCode>FR</cbc:IdentificationCode>",
            1,
        )
        doc = self.read(self.received(("facture.xml", french)))
        self.assertEqual(self.findings(doc, "German VAT check"), [])
        self.assertEqual(doc.status, "Waiting")

    # REQ-003-D067
    def test_a_list_shows_500_findings_and_counts_the_rest(self):
        findings = [
            {"list": "Official rules", "flag": flag, "rule": f"R-{n}", "text": "Example"}
            for n, flag in enumerate(["warning"] * 499 + ["error"] * 100)
        ]
        findings.append({"list": "German VAT check", "flag": "warning", "rule": "DE-1"})
        read = reading.Read({"number": "R-1"}, tuple(findings))
        with patch.object(reading, "read_file", return_value=read):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(len(doc.findings), 502)
        self.assertEqual(doc.findings[499].rule, "R-499")
        # The row that counts the rest follows its own list.
        further = doc.findings[500]
        self.assertEqual(
            (further.list, further.flag, further.text),
            ("Official rules", "error", "99 further findings"),
        )
        self.assertEqual(doc.findings[501].list, "German VAT check")
        self.assertIn("600 findings (100 blocking)", intake_job._findings_note(doc.name)[0])

    # REQ-003-D065
    def test_rules_without_a_verdict_say_so(self):
        with patch.object(reading, "CHECK_TIME_LIMIT", 0.001):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        for listed in ("Official rules", "German VAT check"):
            (row,) = [row for row in doc.findings if row.list == listed]
            self.assertEqual(row.flag, "no verdict")
        self.assertEqual(doc.status, "Waiting")


class TestSizeLimit(IntakeTestCase):
    # REQ-003-D069
    def test_size_limit(self):
        with patch("haflinger_saddle.reading.read_file") as read_file:
            doc = self.read(self.received(("gross.xml", padded(ubl_invoice(), 20 * MB + 1))))
        read_file.assert_not_called()
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))

    # REQ-003-D069
    def test_a_file_of_the_limit_is_read(self):
        with patch(
            "haflinger_saddle.reading.read_file", side_effect=reading.Refused("refused")
        ) as read_file:
            self.read(self.received(("gross.xml", padded(ubl_invoice(), 20 * MB))))
        read_file.assert_called_once()
        self.assertEqual(len(read_file.call_args.args[0]), 20 * MB)

    # REQ-003-D070
    def test_a_pdf_too_large_beside_an_e_invoice_is_named(self):
        large = plain_pdf(21 * MB)
        doc = self.read(self.received(("rechnung.xml", ubl_invoice()), ("anlage.pdf", large)))
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("too large", self.results(doc)["anlage.pdf"])

    # REQ-003-D074
    def test_several_files_failing_give_the_first_ones_problem(self):
        refused = ("kaputt.xml", b"<Rechnung/>")
        large = ("gross.xml", padded(ubl_invoice(), 20 * MB + 1))
        doc = self.read(self.received(refused, large))
        self.assertEqual(doc.status, "Failed")
        self.assertTrue(doc.reason.startswith("kaputt.xml: "), doc.reason)
        results = self.results(doc)
        self.assertTrue(results["kaputt.xml"].startswith("refused: "), results)
        self.assertEqual(results["gross.xml"], "not read: too large")
        # The other order: the file too large fails first.
        doc = self.read(self.received(large, refused))
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))
        self.assertTrue(self.results(doc)["kaputt.xml"].startswith("refused: "))


class TestTimeLimit(IntakeTestCase):
    # REQ-003-D075
    def test_reading_time_limit(self):
        with patch.object(reading, "FILE_TIME_LIMIT", 0.001):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        self.assertFalse(doc.read_values)
        self.assertFalse(doc.seller_name)
        self.assertEqual(list(doc.findings), [])

    # REQ-003-D076
    def test_a_pdf_haflinger_stops_looking_in_for_its_time_names_its_reason(self):
        reason = "the PDF takes more than 3 s to look for the invoice in"
        with patch.object(reading, "read_file", side_effect=reading.OutOfTime(reason)):
            doc = self.read(self.received(("rechnung.pdf", plain_pdf())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        self.assertEqual(self.results(doc), {"rechnung.pdf": f"not read: time limit: {reason}"})


class TestIntakeLifecycle(IntakeTestCase):
    # REQ-003-D001, REQ-003-D019
    def test_intake_lifecycle(self):
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        failed = self.read(self.received(("rechnung.xml", b"<Rechnung/>")))
        not_one = self.read(self.received(("scan.pdf", plain_pdf())))
        statuses = [doc.status for doc in (waiting, failed, not_one)]
        self.assertEqual(statuses, ["Waiting", "Failed", "Not an e-invoice"])
        for doc in (waiting, failed, not_one):
            with self.subTest(doc.status):
                intake.close(doc.name, "Example reason")
                doc.reload()
                self.assertEqual(doc.status, "Closed")
                self.assertIn("closed", doc.reason)
        self.assertIn("Example reason", waiting.reason)
        self.assertIn(frappe.session.user, waiting.reason)
        closed = frappe.get_all(DOCTYPE, filters={"status": "Closed"}, pluck="name")
        self.assertTrue({waiting.name, failed.name, not_one.name} <= set(closed))
        with self.assertRaises(frappe.ValidationError):
            intake.close(waiting.name, "Example reason")

    # REQ-003-D019
    def test_closing_needs_a_reason(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        for reason in (None, "", "  "):
            with self.subTest(reason=reason), self.assertRaises(frappe.ValidationError):
                intake.close(doc.name, reason)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Waiting")
        # A long one is cut before it is escaped, which splits no escape.
        intake.close(doc.name, "'" * 9000)
        self.assertTrue(frappe.db.get_value(DOCTYPE, doc.name, "reason").endswith("&#39;…"))

    # REQ-003-D020, REQ-003-D256
    def test_a_closed_intake_with_its_e_invoice_stays(self):
        read = self.read(self.received(("rechnung.xml", ubl_invoice())))
        none = self.read(self.received(("scan.pdf", plain_pdf())))
        for doc in (read, none):
            intake.close(doc.name, "Example rejected")
        # Read again after a close by mistake, it keeps the reason in its timeline, and stays.
        with patch("frappe.enqueue"):
            intake.read_again(read.name)
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc(DOCTYPE, read.name)
        self.assertTrue(frappe.db.exists(DOCTYPE, read.name))
        comments = frappe.get_all(
            "Comment",
            filters={"reference_doctype": DOCTYPE, "reference_name": read.name},
            pluck="content",
        )
        self.assertTrue(any("Example rejected" in (comment or "") for comment in comments))
        frappe.delete_doc(DOCTYPE, none.name)
        self.assertFalse(frappe.db.exists(DOCTYPE, none.name))

    # REQ-003-D257
    def test_an_intake_closed_before_stays(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        intake.close(doc.name, "Example rejected")
        # As version 0.1.0 closed it: without the mark.
        frappe.db.set_value(DOCTYPE, doc.name, "closed_with_e_invoice", 0)
        # As `bench migrate` runs the patch.
        frappe.get_attr("haflinger_saddle.patches.mark_closed_intakes.execute")()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        with self.assertRaisesRegex(frappe.ValidationError, "stays on record"):
            frappe.delete_doc(DOCTYPE, doc.name)

    # REQ-003-D001, REQ-003-D005, REQ-003-D011, REQ-003-D012, REQ-003-D013, REQ-003-D015
    def test_each_intake_says_what_to_do_next(self):
        next_step = self.next_step
        unknown = self.read(
            self.received(
                ("rechnung.xml", ubl_invoice(seller="Example Unbekannt", seller_vat=None))
            )
        )
        self.assertIn("supplier", next_step(unknown))
        scan = self.read(self.received(("scan.pdf", plain_pdf())))
        for step in ("by hand", "attach", "close the intake"):
            self.assertIn(step, next_step(scan))
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(next_step(waiting), "Click Create draft.")
        # A unit row left without a pick asks for none once the intake waits for no unit.
        waiting.append("units", {"unit_code": "H87"}).db_insert()
        self.assertEqual(next_step(waiting), "Click Create draft.")
        # Each after the reason the intake waits for.
        reasons = {
            "a unit to pick for H87: Nos, Unit": "Pick the unit",
            "a unit to pick for H87: no unit carries it": "code list",
            "draft deleted": "for a new draft",
            "the draft couldn't be made; an administrator finds why in the Error Log": "Error Log",
            "the draft can't take: The credit note 381 has a negative net total": "by hand",
        }
        for reason, step in reasons.items():
            # Escaped, as the intake holds it.
            waiting.db_set("draft_reason", intake_common._text(reason))
            with self.subTest(reason):
                self.assertIn(step, next_step(waiting))
        waiting.db_set("draft_reason", None)
        duplicate = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(duplicate.status, "Duplicate")
        self.assertIn("close this intake", next_step(duplicate))
        # Once the earlier intake is closed, this one is read on its own.
        intake.close(waiting.name, "Example reason")
        self.assertIn("Read again", next_step(duplicate))
        # What only an administrator resolves says so.
        for reason in (intake_reasons.READING_STOPPED, intake_reasons.NOT_STARTED):
            stopped = self.received(("rechnung.xml", ubl_invoice()))
            stopped.db_set({"status": "Failed", "reason": reason})
            with self.subTest(reason):
                self.assertIn("administrator", next_step(stopped))
        # A company not recognized: its VAT identifier, as the company's tax ID, recognizes it.
        unknown.db_set("company", None)
        self.assertIn("Tax ID", next_step(unknown))
        self.assertIn("Choose the company", next_step(unknown))

    # REQ-001-D090
    def test_the_next_step_is_the_same_in_any_of_the_apps_languages(self):
        # The reason stays in the language it was written in (REQ-001-PRS-NF004).
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        waiting.append("units", {"unit_code": "H87"}).db_insert()
        cases = {
            "en": {
                "Einheit zu wählen für H87: Stück, Einheit": "Pick the unit",
                "Einheit zu wählen für H87: keiner Einheit zugeordnet": "code list",
                "Entwurf gelöscht": "for a new draft",
                "die Zeit zum Lesen war abgelaufen, bevor der Entwurf erstellt war": (
                    "Click Create draft."
                ),
                "der Entwurf konnte nicht erstellt werden; ein Administrator findet den Grund im "
                "Fehlerprotokoll": "Error Log",
                "das kann der Entwurf nicht übernehmen: Der Typcode 389 ist keine Rechnung, von "
                "der die App sofort einen Entwurf erstellt; Entwurf erstellen macht eine Rechnung "
                "daraus (BT-3, Ist Rechnungskorrektur (Retoure))": "type code",
            },
            "de": {
                "a unit to pick for H87: Nos, Unit": "Maßeinheit für jeden Code",
                "a unit to pick for H87: no unit carries it": "Code-Liste",
                "draft deleted": "für einen neuen Entwurf",
                "the reading's time was up before the draft was made": (
                    "Klicken Sie auf Entwurf erstellen."
                ),
                "the draft couldn't be made; an administrator finds why in the Error Log": (
                    "Fehlerprotokoll"
                ),
                "the draft can't take: The type code 389 is no invoice the app makes a draft of at "
                "once; Create draft makes an invoice of it (BT-3, Is Return (Debit Note))": (
                    "Typcode"
                ),
            },
        }
        for lang, reasons in cases.items():
            self.in_language(lang)
            for reason, step in reasons.items():
                waiting.db_set("draft_reason", intake_common._text(reason))
                with self.subTest(lang=lang, reason=reason):
                    self.assertIn(step, self.next_step(waiting))

    # REQ-001-D090
    def test_what_was_read_is_labelled_in_german(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.in_language("de")
        shown = intake.read_values_html(doc)
        for said in ("Rechnungsdatum", "Positionen", "Umsatzsteueraufschlüsselung"):
            self.assertIn(said, shown)
        self.assertNotIn("Issue date", shown)

    # REQ-003-D022
    def test_several_intakes_are_closed_at_once(self):
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        failed = self.read(self.received(("scan.pdf", plain_pdf())))
        drafted = self.read(self.received(("rechnung.xml", ubl_invoice(number="R-2"))))
        drafted.db_set("status", "Draft made")
        refused = intake.close_several([waiting.name, failed.name, drafted.name], "Werbung")
        self.assertEqual([name for name, _why in refused], [drafted.name])
        statuses = [frappe.db.get_value(DOCTYPE, doc.name, "status") for doc in (waiting, failed)]
        self.assertEqual(statuses, ["Closed", "Closed"])
        self.assertIn("Werbung", frappe.db.get_value(DOCTYPE, waiting.name, "reason"))
        self.assertEqual(frappe.db.get_value(DOCTYPE, drafted.name, "status"), "Draft made")
        with self.assertRaises(frappe.ValidationError):
            intake.close_several([waiting.name], "")
        # One the user may not change, named with why.
        other = self.read(self.received(("rechnung.xml", ubl_invoice(number="R-3"))))
        second_company_and_users()
        frappe.set_user(SECOND_BUYER)
        self.addCleanup(frappe.set_user, "Administrator")
        ((name, why),) = intake.close_several([other.name], "Werbung")
        self.assertEqual(name, other.name)
        self.assertTrue(why.strip())

    # REQ-003-D021
    def test_an_intake_with_a_draft_can_not_be_closed_nor_read_again(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        doc.db_set("status", "Draft made")
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.ValidationError):
                action(doc.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Draft made")

    def test_reading_again_replaces_what_was_read(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        with patch.object(intake_job, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        intake.close(doc.name, "Example reason")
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

    # REQ-003-D027
    def test_an_intake_being_read_can_not_be_closed_nor_read_again(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        self.marked(doc, minutes_ago=1)
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.ValidationError):
                action(doc.name)
        doc.db_set("reading_started", None)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        intake.close(doc.name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")

    # REQ-003-D027
    def test_the_form_knows_an_intake_is_being_read(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=1)
        doc = frappe.get_doc(DOCTYPE, doc.name)
        doc.run_method("onload")
        self.assertTrue(doc.get_onload().get("being_read"))
        self.assertEqual(self.offered(doc), set())

    # REQ-003-D035
    def test_an_intake_whose_reading_stopped_can_be_closed_without_the_scheduler(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        intake.close(doc.name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertEqual(self.read(doc).status, "Waiting")

    # REQ-001-D080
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

    # REQ-003-D028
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

    # REQ-003-D029, REQ-003-D030
    def test_a_reading_never_started_is_queued_again(self):
        lost = self.received(("rechnung.xml", ubl_invoice()))
        recent = self.received(("rechnung.xml", ubl_invoice()))
        self.ago(lost, 11)
        self.ago(recent, 9)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        self.assertEqual([call.kwargs["intake"] for call in enqueue.call_args_list], [lost.name])
        lost.reload()
        self.assertEqual(lost.status, "Received")
        # Queued again, and still not started 11 minutes later.
        self.ago(lost, 11)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        enqueue.assert_not_called()
        lost.reload()
        self.assertEqual((lost.status, lost.reason), ("Failed", "reading not started"))
        self.assertEqual(self.results(lost), {"rechnung.xml": "not read: reading not started"})
        self.assertEqual(frappe.db.get_value(DOCTYPE, recent.name, "status"), "Received")

    # REQ-003-D030
    def test_a_job_still_queued_is_left_to_run(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        self.ago(doc, 11)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        # Queued by a job ID of its own, once.
        kwargs = enqueue.call_args.kwargs
        self.assertTrue(kwargs["deduplicate"])
        self.assertIn(doc.name, kwargs["job_id"])
        # The queue is busy, as at a month's end: 11 minutes later, the job still waits.
        self.ago(doc, 11)
        with (
            patch("frappe.enqueue") as enqueue,
            patch.object(intake_receiving, "is_job_enqueued", return_value=True),
        ):
            intake.find_stopped()
        enqueue.assert_not_called()
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Received")

    # REQ-003-D031
    def test_one_failing_check_leaves_the_others(self):
        failing = self.received(("rechnung.xml", ubl_invoice()))
        lost = self.received(("rechnung.xml", ubl_invoice()))
        stopped = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        self.ago(failing, 11)
        self.ago(lost, 11)
        queued = []

        def queue(name):
            if name == failing.name:
                raise RuntimeError("Example")
            queued.append(name)

        with (
            patch.object(intake_receiving, "_queue", queue),
            patch("frappe.log_error") as log_error,
        ):
            intake.find_stopped()
        log_error.assert_called_once()
        self.assertIn(lost.name, queued)
        self.assertIsNone(frappe.db.get_value(DOCTYPE, failing.name, "reason"))
        self.assertEqual(frappe.db.get_value(DOCTYPE, stopped.name, "status"), "Failed")

    def test_the_check_for_a_stopped_reading_is_scheduled(self):
        scheduled = frappe.get_hooks("scheduler_events")
        self.assertIn("haflinger_saddle.intake.find_stopped", scheduled.get("all", []))

    # REQ-003-D035
    def test_a_reading_counts_as_stopped_once_its_job_is_surely_ended(self):
        with patch.object(frappe, "enqueue") as enqueue:
            intake_job._queue("INTAKE-EXAMPLE")
        # RQ's timeout for the job, and the minute and a half its worker takes at most to end a
        # job past it.
        self.assertGreater(intake_job.STOPPED_AFTER, enqueue.call_args.kwargs["timeout"] + 90)
        # Found within 15 minutes of the start, with Frappe's scheduler looking every 4.
        self.assertLessEqual(intake_job.STOPPED_AFTER + 4 * 60, 15 * 60)
