"""The ZUGFeRD PDF of an EN 16931 invoice (REQ-002-PRS-F004): ERPNext's print, converted to
PDF/A-3 by Ghostscript run safely within its limit (REQ-002-PRS-F006), with the written CII
embedded; and without it, the XML as the e-invoice, with the step and its cause shown
(REQ-002-PRS-F005), also where the time limit is reached (REQ-002-PRS-NF001).

Where `HAFLINGER_SADDLE_PDFA_SAMPLES` names a folder, the ZUGFeRD PDFs of one page and of several
pages with a logo are written there for veraPDF (`scripts/check-pdfa.sh`)."""

import io
import os
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe import _
from haflinger import Finding, write_cii
from haflinger.pdf import embed
from pypdf import PdfReader
from rq.timeouts import JobTimeoutException

from haflinger_saddle import submit, zugferd
from haflinger_saddle.tests.test_gather import VAT_19
from haflinger_saddle.tests.test_submit import SubmitTestCase

SAMPLES = "HAFLINGER_SADDLE_PDFA_SAMPLES"


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A PNG of one colour, as a logo."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + bytes(rgb) * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def text(pdf: bytes) -> list[str]:
    """The text of each page, without white space: Ghostscript places the glyphs anew, which
    changes the spaces a reader puts between them, not the characters."""
    return ["".join(page.extract_text().split()) for page in PdfReader(io.BytesIO(pdf)).pages]


# The setting that refuses the submit without the ZUGFeRD PDF (REQ-002-PRS-F005).
REFUSE = "refuse_without_zugferd_pdf"


class ZugferdTestCase(SubmitTestCase):
    def setUp(self):
        super().setUp()
        self.programs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.programs, ignore_errors=True)

    def ghostscript(self, script: str) -> str:
        """A program in Ghostscript's place, running the shell script."""
        path = os.path.join(self.programs, f"gs-{len(os.listdir(self.programs))}")
        with open(path, "w") as program:
            program.write("#!/bin/sh\n" + script)
        os.chmod(path, 0o700)
        return path

    def assert_without_zugferd_pdf(self, invoice, *named: str, pop_up: bool = True) -> str:
        """Submitted with the CII as its e-invoice, and a message that there is no ZUGFeRD PDF,
        naming the step and its cause, kept as the last attempt's and, unless only a program is
        missing, shown in a pop-up; the messages shown, else the one kept."""
        invoice.submit()
        name, content = self.kept_file(invoice)
        self.assertEqual(name, f"{invoice.name}.xml")
        self.assertTrue(content.startswith(b"<?xml"))
        # Kept with the messages of this attempt.
        frappe.db.after_commit.run()
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        message = attempt["message"]
        self.assertIn("no ZUGFeRD PDF", message)
        for part in named:
            self.assertIn(part, message)
        shown = self.messages()
        self.assertEqual("no ZUGFeRD PDF" in shown, pop_up)
        return shown if pop_up else message


class TestZugferdPdf(ZugferdTestCase):
    def written(self):
        """A patch of `write_cii` that keeps what it wrote."""
        written: list[bytes] = []

        def write(model, *, timeout):
            cii = write_cii(model, timeout=timeout)
            written.append(cii)
            return cii

        return patch("haflinger_saddle.submit.write_cii", write), written

    # REQ-002-D015, REQ-002-D016, REQ-002-D017
    def test_zugferd_pdf(self):
        writing, written = self.written()
        with writing:
            invoice = self.sales_invoice()
            invoice.submit()
        name, pdf = self.kept_file(invoice)
        self.assertEqual(name, f"{invoice.name}.pdf")
        # The written CII, byte for byte.
        self.assertEqual(self.kept_e_invoice(invoice), written[-1])
        # The pages are ERPNext's print of the invoice, with its default print format, named as
        # the desk names it.
        default = frappe.get_meta("Sales Invoice").default_print_format or "Standard"
        printed = frappe.get_print("Sales Invoice", invoice.name, print_format=default, as_pdf=True)
        self.assert_same_text(text(pdf), text(printed))
        self.assertNotIn("no ZUGFeRD PDF", self.messages())
        self.write_sample("one-page.pdf", pdf)

    def assert_same_text(self, converted: list[str], printed: list[str]) -> None:
        """The print's text, but where Chromium before 139 maps a character twice, the first
        time to none, which Ghostscript keeps (REQ-002 Assumptions): such a character may be
        missing, as U+0000 in its place, and nothing else."""
        self.assertEqual(len(converted), len(printed))
        for page, (got, expected) in enumerate(zip(converted, printed, strict=True), 1):
            same = len(got) == len(expected) and all(
                g in (e, "\x00") for g, e in zip(got, expected, strict=True)
            )
            self.assertTrue(same, f"page {page}: {got!r} isn't {expected!r}")

    # REQ-002-D015
    def test_several_pages_with_a_logo(self):
        logo = frappe.get_doc(
            {
                "doctype": "File",
                "file_name": "example-logo.png",
                "content": png(240, 60, (31, 78, 121)),
                "is_private": 0,
            }
        ).insert()
        letter_head = frappe.get_doc(
            {
                "doctype": "Letter Head",
                "letter_head_name": "Example Logo",
                "source": "Image",
                "image": logo.file_url,
            }
        ).insert()
        lines = [
            {"item_code": self.services, "qty": 1, "rate": 10 + n, "item_tax_template": VAT_19}
            for n in range(60)
        ]
        invoice = self.sales_invoice(items=lines, letter_head=letter_head.name)
        invoice.submit()
        name, pdf = self.kept_file(invoice)
        self.assertEqual(name, f"{invoice.name}.pdf")
        reader = PdfReader(io.BytesIO(pdf))
        self.assertGreater(len(reader.pages), 1)
        self.assertTrue(reader.pages[0].images, "the logo")
        self.write_sample("several-pages.pdf", pdf)

    # REQ-002-D020
    def test_printing_leaves_the_invoice_as_it_is(self):
        # ERPNext's printing merges the lines of an item where the invoice groups them, and marks
        # the document it prints, which then is saved no more.
        lines = [
            {"item_code": self.services, "qty": 1, "rate": 50, "item_tax_template": VAT_19}
            for _ in range(2)
        ]
        invoice = self.sales_invoice(items=lines, group_same_items=1)
        invoice.submit()
        self.assertEqual(self.kept_file(invoice)[0], f"{invoice.name}.pdf")
        self.assertEqual(frappe.db.count("Sales Invoice Item", {"parent": invoice.name}), 2)
        invoice.cancel()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 2)

    # REQ-002-D018
    def test_what_a_later_step_changed_is_printed(self):
        # As a Server Script or another app's handler that runs later before the submit, on a
        # field the e-invoice doesn't state.
        make = submit.before_submit

        def then_change(doc, method=None):
            make(doc, method)
            doc.terms = "Example terms set after the check"

        with patch("haflinger_saddle.submit.before_submit", then_change):
            invoice = self.sales_invoice()
            invoice.submit()
        _, pdf = self.kept_file(invoice)
        self.assertIn("Exampletermssetafterthecheck", "".join(text(pdf)))

    # REQ-002-D018
    def test_the_invoices_language(self):
        # As ERPNext prints it, not in the language of the user who submits.
        invoice = self.sales_invoice(language="de")
        invoice.submit()
        _, pdf = self.kept_file(invoice)
        self.assertIn("Ausgangsrechnung", "".join(text(pdf)))

    def test_the_default_print_format_by_its_name(self):
        # Named, as the desk does, so that its own PDF generator is used.
        with patch("haflinger_saddle.zugferd.frappe.get_print", wraps=frappe.get_print) as printing:
            invoice = self.sales_invoice()
            invoice.submit()
        default = frappe.get_meta("Sales Invoice").default_print_format or "Standard"
        self.assertEqual(printing.call_args.kwargs.get("print_format"), default)

    # REQ-002-D019
    def test_the_default_print_format_whoever_submits(self):
        # Also one restricted to a role the user lacks: the customer gets the same PDF.
        name = f"Example Rechnung {frappe.generate_hash(length=6)}"
        frappe.get_doc(
            {
                "doctype": "Print Format",
                "name": name,
                "doc_type": "Sales Invoice",
                "module": "Haflinger Saddle",
                "custom_format": 1,
                "print_format_type": "Jinja",
                "html": "<p>Example Rechnungsformat {{ doc.name }}</p>",
                "roles": [{"role": "Accounts Manager"}],
            }
        ).insert()
        frappe.make_property_setter(
            {
                "doctype": "Sales Invoice",
                "doctype_or_field": "DocType",
                "property": "default_print_format",
                "value": name,
            }
        )
        self.addCleanup(frappe.clear_cache, doctype="Sales Invoice")
        user = "example-buchhaltung@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Example",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Accounts User"}],
                }
            ).insert(ignore_permissions=True)
        invoice = self.sales_invoice()
        self.addCleanup(frappe.set_user, "Administrator")
        frappe.set_user(user)
        invoice.submit()
        frappe.set_user("Administrator")
        _, pdf = self.kept_file(invoice)
        # The PDF's text, as Ghostscript keeps it, without the spaces.
        self.assertIn(f"ExampleRechnungsformat{invoice.name}", "".join("".join(text(pdf)).split()))
        # The user's own prints are left to the format's roles.
        self.assertFalse(frappe.flags.ignore_print_format_roles)

    def test_xrechnung_stays_xml(self):
        self.profile("XRechnung", "04011000-12345-67")
        invoice = self.sales_invoice()
        invoice.submit()
        name, _ = self.kept_file(invoice)
        self.assertEqual(name, f"{invoice.name}.xml")
        self.assertNotIn("ZUGFeRD", self.messages())

    def write_sample(self, name: str, pdf: bytes) -> None:
        folder = os.environ.get(SAMPLES)
        if folder:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, name), "wb") as sample:
                sample.write(pdf)


class TestWithoutZugferdPdf(ZugferdTestCase):
    # REQ-002-D021, REQ-002-D024
    def test_without_ghostscript(self):
        with patch("haflinger_saddle.zugferd.GHOSTSCRIPT", "haflinger-saddle-no-such-program"):
            self.assert_without_zugferd_pdf(
                self.sales_invoice(), "Ghostscript", "installed", "administrator", pop_up=False
            )

    # REQ-002-D022
    def test_without_chromium(self):
        # A bench where `bench setup-chrome` never ran; the print format prints with Chrome.
        with (
            patch("haflinger_saddle.zugferd.get_bench_path", return_value=self.programs),
            patch(
                "frappe.utils.print_utils.download_chromium",
                side_effect=AssertionError("Chromium downloaded during the submit"),
            ),
        ):
            self.assert_without_zugferd_pdf(
                self.sales_invoice(), "Chromium", "bench setup-chrome", pop_up=False
            )

    # REQ-002-D025
    def test_the_setting_refuses_the_submit_without_the_zugferd_pdf(self):
        settings = "Haflinger Saddle Settings"
        meta = frappe.get_meta(settings)
        self.assertEqual(meta.get_field(REFUSE).default, "0")
        frappe.db.set_single_value(settings, REFUSE, 1)
        invoice = self.sales_invoice()
        warning = Finding(rule="BR-DE-TMP-32", flag="warning", location="/", text="Example")
        missing = patch("haflinger_saddle.zugferd.GHOSTSCRIPT", "haflinger-saddle-no-such-program")
        with missing, patch("haflinger_saddle.submit.check_german_vat", return_value=(warning,)):
            message = self.assert_refused(invoice, "ZUGFeRD PDF", "Ghostscript", "BR-DE-TMP-32")
        # Kept as the last attempt's, after the rollback.
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertIn("Ghostscript", attempt["message"])
        self.assertIn(_("Refuse the submit without the ZUGFeRD PDF"), message)
        # A missing program is refused before the submit, so that a caller that goes on, as
        # Auto Repeat does, keeps a draft.
        with missing, self.assertRaises(frappe.ValidationError):
            invoice.submit()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 0)
        self.assertEqual(self.kept_files(invoice), [])

    # REQ-002-D127
    def test_the_drafts_check_names_a_missing_program_the_setting_refuses(self):
        # REQ-002-PRS-F018: without printing, as the submit refuses before it prints.
        invoice = self.sales_invoice()
        missing = patch("haflinger_saddle.zugferd.GHOSTSCRIPT", "haflinger-saddle-no-such-program")
        with missing:
            checked = submit.check(invoice.name)
            self.assertIsNotNone(checked)
            self.assertEqual(checked["problems"], [])
            frappe.db.set_single_value("Haflinger Saddle Settings", REFUSE, 1)
            checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        (line,) = checked["problems"]
        self.assertIn("Ghostscript", line["message"])

    # REQ-002-D026
    def test_a_draft_the_setting_refuses_says_so_where_the_caller_goes_on(self):
        frappe.db.set_single_value("Haflinger Saddle Settings", REFUSE, 1)
        invoice = self.sales_invoice()
        missing = patch("haflinger_saddle.zugferd.GHOSTSCRIPT", "haflinger-saddle-no-such-program")
        # Refused before the submit writes anything; the caller commits what is there.
        with missing, self.assertRaises(frappe.ValidationError):
            invoice.submit()
        frappe.db.after_commit.run()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 0)
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertTrue(attempt["refused"])
        self.assertIn("isn't submitted", attempt["message"])

    # REQ-002-D026
    def test_the_setting_keeps_the_xml_where_the_caller_goes_on(self):
        frappe.db.set_single_value("Haflinger Saddle Settings", REFUSE, 1)
        failing = self.ghostscript('echo "Error: /undefined in --showpage--" >&2\nexit 1\n')
        with patch("haflinger_saddle.zugferd.GHOSTSCRIPT", failing):
            self.assert_refused(self.sales_invoice(), "ZUGFeRD PDF", "/undefined")
            # A failure once the invoice is submitted, where the caller doesn't roll back.
            invoice = self.sales_invoice()
            with self.assertRaises(frappe.ValidationError):
                invoice.submit()
        name, content = self.kept_file(invoice)
        self.assertEqual(name, f"{invoice.name}.xml")
        self.assertTrue(content.startswith(b"<?xml"))
        # Committed as the caller goes on: submitted, and the invoice says so.
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 1)
        frappe.db.after_commit.run()
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertFalse(attempt["refused"])
        self.assertIn("submitted with the XML", attempt["message"])
        self.assertIn("/undefined", attempt["message"])

    # REQ-002-D024
    def test_the_settings_show_the_programs_of_the_zugferd_pdf(self):
        settings = frappe.get_single("Haflinger Saddle Settings")
        self.assertIn("Ghostscript: installed", settings.zugferd_programs)
        self.assertIn("Chromium: installed", settings.zugferd_programs)
        with (
            patch("haflinger_saddle.zugferd.GHOSTSCRIPT", "haflinger-saddle-no-such-program"),
            patch("haflinger_saddle.zugferd.get_bench_path", return_value=self.programs),
        ):
            shown = settings.zugferd_programs
        self.assertIn("Ghostscript: not installed", shown)
        self.assertIn("bench setup-chrome", shown)

    def test_no_print_once_the_time_is_up(self):
        invoice = self.sales_invoice()
        with (
            patch("haflinger_saddle.zugferd.frappe.get_print") as get_print,
            self.assertRaisesRegex(zugferd.NoZugferdPdfError, "time limit"),
        ):
            zugferd.zugferd_pdf(invoice, b"<Invoice/>", lambda: 0.0)
        get_print.assert_not_called()

    # REQ-002-D023
    def test_a_ghostscript_that_exits_with_an_error(self):
        failing = self.ghostscript('echo "Error: /undefined in --showpage--" >&2\nexit 1\n')
        with patch("haflinger_saddle.zugferd.GHOSTSCRIPT", failing):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "Ghostscript", "/undefined")

    # REQ-002-D023
    def test_a_print_format_that_raises(self):
        with patch(
            "haflinger_saddle.zugferd.frappe.get_print",
            side_effect=frappe.ValidationError("Example print format failed"),
        ):
            self.assert_without_zugferd_pdf(
                self.sales_invoice(), "print", "Example print format failed"
            )

    # REQ-002-D027
    def test_a_deadlock_while_printing_stops_the_submit(self):
        invoice = self.sales_invoice()
        with (
            patch(
                "haflinger_saddle.zugferd.frappe.get_print",
                side_effect=frappe.QueryDeadlockError("Example"),
            ),
            self.assertRaises(frappe.QueryDeadlockError),
        ):
            invoice.submit()

    # REQ-002-D027
    def test_a_print_format_whose_query_fails(self):
        # As a query naming a column that was removed: MariaDB keeps the transaction.
        unknown = frappe.db.OperationalError(1054, "Unknown column 'custom_example'")
        with patch("haflinger_saddle.zugferd.frappe.get_print", side_effect=unknown):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "print", "custom_example")

    # REQ-002-D023
    def test_a_ghostscript_that_fails_without_saying_error(self):
        failing = self.ghostscript('echo "Example failure"\nexit 1\n')
        with patch("haflinger_saddle.zugferd.GHOSTSCRIPT", failing):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "Ghostscript", "Example failure")

    # REQ-002-D023
    def test_the_apps_files_missing(self):
        with patch("haflinger_saddle.zugferd._FILES", Path(self.programs) / "missing"):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "Ghostscript", "missing")

    # REQ-002-D023
    def test_a_print_error_without_text_is_named_by_its_kind(self):
        with patch("haflinger_saddle.zugferd.frappe.get_print", side_effect=TimeoutError()):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "print", "TimeoutError")

    # REQ-002-D023
    def test_a_print_error_in_html_is_shown_as_text(self):
        with patch(
            "haflinger_saddle.zugferd.frappe.get_print",
            side_effect=frappe.ValidationError("Example <b>print format</b> failed"),
        ):
            message = self.assert_without_zugferd_pdf(
                self.sales_invoice(), "Example print format failed"
            )
        self.assertNotIn("&lt;b&gt;", message)

    # REQ-002-D023
    def test_an_earlier_message_stays(self):
        # The last before printing, which raises without a message of its own.
        invoice = self.sales_invoice()
        frappe.msgprint("Example earlier warning")
        with patch(
            "haflinger_saddle.zugferd.frappe.get_print",
            side_effect=frappe.ValidationError("Example print format failed"),
        ):
            message = self.assert_without_zugferd_pdf(invoice, "print")
        self.assertIn("Example earlier warning", message)

    def test_the_prints_own_message_is_shown_once(self):
        def failing(*args, **kwargs):
            frappe.throw("Example print format failed", frappe.PermissionError)

        with patch("haflinger_saddle.zugferd.frappe.get_print", side_effect=failing):
            message = self.assert_without_zugferd_pdf(self.sales_invoice(), "print")
        self.assertEqual(message.count("Example print format failed"), 1)

    # REQ-002-D023
    def test_a_pdf_over_the_sites_file_size_limit(self):
        with patch("haflinger_saddle.zugferd.get_max_file_size", return_value=1000):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "file size")

    # REQ-002-D023
    def test_a_printed_pdf_embed_refuses(self):
        # A Ghostscript that copies the print as it is: no PDF/A.
        copying = self.ghostscript(
            "for argument; do case $argument in -sOutputFile=*) out=${argument#-sOutputFile=};;"
            ' esac; last=$argument; done\ncp "$last" "$out"\n'
        )
        with patch("haflinger_saddle.zugferd.GHOSTSCRIPT", copying):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "embed")

    # REQ-002-D023, REQ-002-D135
    def test_an_embed_past_the_time_limit(self):
        def slow_embed(pdf: bytes, xml: bytes, *, timeout: float) -> bytes:
            time.sleep(timeout + 0.1)
            return embed(pdf, xml, timeout=60)

        with (
            patch("haflinger_saddle.submit.TIME_LIMIT", 20.0),
            patch("haflinger_saddle.zugferd.embed", slow_embed),
        ):
            self.assert_without_zugferd_pdf(self.sales_invoice(), "time limit")


class TestGhostscriptLimit(ZugferdTestCase):
    # REQ-002-D029
    def test_ghostscript_limit(self):
        sleeping = self.ghostscript("sleep 60\n")
        with (
            patch("haflinger_saddle.zugferd.GHOSTSCRIPT", sleeping),
            patch("haflinger_saddle.zugferd.GHOSTSCRIPT_LIMIT", 1.0),
        ):
            started = time.monotonic()
            self.assert_without_zugferd_pdf(self.sales_invoice(), "Ghostscript", "1 s")
        self.assertLess(time.monotonic() - started, 30)

    # REQ-002-D030
    def test_a_stopped_submit_stops_ghostscript(self):
        # It marks that it runs, then becomes `sleep`, the one process of its group.
        marker = Path(self.programs) / "started"
        sleeping = self.ghostscript(f"touch {marker}\nexec sleep 60\n")
        started: list[subprocess.Popen] = []
        popen = subprocess.Popen

        def recording(*args, **kwargs):
            started.append(popen(*args, **kwargs))
            return started[-1]

        def stopped_once_running(*args, **kwargs):
            # As RQ's own timeout stops a job while Ghostscript runs.
            deadline = time.monotonic() + 10
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            raise JobTimeoutException("Example")

        with (
            patch.object(zugferd.subprocess, "Popen", side_effect=recording),
            patch.object(popen, "communicate", side_effect=stopped_once_running),
            self.assertRaises(JobTimeoutException),
        ):
            zugferd._run(sleeping, b"%PDF-1.7", 30.0)
        self.assertTrue(marker.exists())
        (process,) = started
        self.assertIsNotNone(process.poll())
        # Its group is gone.
        with self.assertRaises(ProcessLookupError):
            os.killpg(process.pid, 0)

    # REQ-002-D029
    def test_ghostscript_gets_only_the_time_left(self):
        sleeping = self.ghostscript("sleep 60\n")
        with (
            patch("haflinger_saddle.zugferd.GHOSTSCRIPT", sleeping),
            patch("haflinger_saddle.submit.TIME_LIMIT", 12.0),
        ):
            started = time.monotonic()
            message = self.assert_without_zugferd_pdf(self.sales_invoice(), "time limit")
        # Stopped when the time limit was reached, not after its own 30 seconds.
        self.assertLess(time.monotonic() - started, 20)
        self.assertNotIn("took longer than", message)

    # REQ-002-D136
    def test_one_time_limit_for_the_whole_submit(self):
        # The e-invoice made before the submit and again after a later step changed the
        # invoice: the ZUGFeRD PDF gets what both attempts left.
        def slow_check(content: bytes, *, timeout: float) -> tuple[Finding, ...]:
            time.sleep(1.5)
            return ()

        left: list[float] = []
        make_pdf = submit.zugferd_pdf

        def recording(doc, cii, remaining):
            left.append(remaining())
            return make_pdf(doc, cii, remaining)

        make = submit.before_submit

        def then_change(doc, method=None):
            make(doc, method)
            doc.po_no = "PO-CHANGED"

        with (
            patch("haflinger_saddle.submit.check_german_vat", slow_check),
            patch("haflinger_saddle.submit.zugferd_pdf", recording),
            patch("haflinger_saddle.submit.before_submit", then_change),
        ):
            invoice = self.sales_invoice(po_no="PO-4711")
            invoice.submit()
        self.assertEqual(len(left), 1)
        self.assertLess(left[0], submit.TIME_LIMIT - 3)
