"""The ZUGFeRD PDF of a sales invoice (REQ-002-PRS-F004, REQ-002-PRS-F005,
REQ-002-PRS-F006).

ERPNext prints a copy of the invoice, as printing changes the document it prints, with its
default print format, named as the desk names it, its letter head, and in the language the desk
prints it in: the invoice's, else the format's, else the user's; not where the time is up, nor
where the format prints with Chrome and Frappe would download its Chromium first, which can take
the submit past the web request's time. Ghostscript converts the print
to PDF/A-3b in a folder of its own, which holds only the print and the files the app
ships in `pdfa/`: the PDF/A output intent and the ICC's sRGB colour profile. It runs with its
SAFER mode on, may read no file but those named to it and the profile, and is stopped after
`GHOSTSCRIPT_LIMIT` seconds or the time left, whichever is less. Haflinger's `embed` then embeds
the written CII, and refuses a PDF that doesn't declare PDF/A. Where a step fails, the PDF is
larger than the site lets a file be, or it is finished after the time limit, `NoZugferdPdfError`
names the step and its cause, and the XML stays the e-invoice, unless a setting refuses the
submit (REQ-002-PRS-F005).
"""

import contextlib
import os
import platform
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.model.document import Document
from frappe.translate import print_language
from frappe.utils import get_bench_path, strip_html
from frappe.utils.print_utils import EXECUTABLE_PATHS, resolve_pdf_generator
from haflinger import InvoiceWriteError
from haflinger.pdf import embed
from rq.timeouts import BaseTimeoutException

from haflinger_saddle.database import ends_the_transaction

# The program, as found on the PATH.
GHOSTSCRIPT = "gs"
# Seconds Ghostscript may take at most (REQ-002-PRS-F006).
GHOSTSCRIPT_LIMIT = 30.0
_FILES = Path(__file__).parent / "pdfa"
_DEFINITION, _PROFILE = "pdfa.ps", "sRGB2014.icc"
_PRINTED, _CONVERTED = "printed.pdf", "pdfa.pdf"


class NoZugferdPdfError(Exception):
    """The ZUGFeRD PDF can't be made: the step that failed, and its cause; `missing` where the
    cause is only a program that isn't installed."""

    def __init__(self, step: str, cause: str, *, missing: bool = False) -> None:
        super().__init__(f"{step}: {cause}")
        self.step = step
        self.cause = cause
        self.missing = missing


def zugferd_pdf(doc: Document, cii: bytes, remaining: Callable[[], float]) -> bytes:
    """The ZUGFeRD PDF of the sales invoice, holding `cii`; `remaining` gives the seconds left
    of the time limit."""
    if (missing := missing_program(doc.doctype)) is not None:
        raise missing
    program = shutil.which(GHOSTSCRIPT) or GHOSTSCRIPT
    print_format = _print_format(doc.doctype)
    _left(remaining)  # no print once the time is up
    printed = _print(doc, print_format)
    converted = _convert(program, printed, _left(remaining))
    try:
        pdf = embed(converted, cii, timeout=_left(remaining))
    except InvoiceWriteError as error:
        _left(remaining)  # where the time limit was the cause, it is named
        raise NoZugferdPdfError(_("embedding the XML (haflinger.pdf.embed)"), str(error)) from None
    _left(remaining)  # a ZUGFeRD PDF finished after the time limit isn't used
    if len(pdf) > (limit := get_max_file_size()):
        raise NoZugferdPdfError(
            _("keeping the PDF"),
            _("it has {0} MB, more than the site's file size limit of {1} MB").format(
                f"{len(pdf) / 2**20:.1f}", f"{limit / 2**20:g}"
            ),
        )
    return pdf


def missing_program(doctype: str) -> NoZugferdPdfError | None:
    """The program the ZUGFeRD PDF of an invoice of the doctype lacks, Ghostscript or the
    Chromium its default print format prints with, as known before the submit
    (REQ-002-PRS-F005); else None."""
    if shutil.which(GHOSTSCRIPT) is None:
        return NoZugferdPdfError(_("Ghostscript"), _("it isn't installed"), missing=True)
    if _without_chromium(_print_format(doctype)):
        return NoZugferdPdfError(
            _("Chromium"),
            _("it isn't installed: run `bench setup-chrome` in the bench"),
            missing=True,
        )
    return None


def programs() -> str:
    """Whether the programs the ZUGFeRD PDF needs are there, each on a line of its own, with how
    to install one that isn't (REQ-002-PRS-F005)."""
    if shutil.which(GHOSTSCRIPT):
        lines = [_("Ghostscript: installed")]
    else:
        lines = [_("Ghostscript: not installed; install the system package `ghostscript`")]
    if _without_chromium(_print_format("Sales Invoice")):
        lines.append(_("Chromium: not installed; run `bench setup-chrome` in the bench"))
    else:
        lines.append(_("Chromium: installed, or not needed by the default print format"))
    return "\n".join(lines)


def _print_format(doctype: str) -> str:
    return frappe.get_meta(doctype).default_print_format or "Standard"


def _without_chromium(print_format: str) -> bool:
    """Whether the print format prints with Chrome, and Frappe would download its Chromium to
    print, as `bench setup-chrome` never ran: neither the one the common site config names nor
    the bench's own is there (REQ-002-PRS-F005)."""
    stored = frappe.db.exists("Print Format", print_format)
    format_doc = frappe.get_doc("Print Format", stored) if stored else None
    if resolve_pdf_generator(format_doc) != "chrome":
        return False
    if shutil.which(frappe.get_common_site_config().get("chromium_path") or ""):
        return False
    executable = EXECUTABLE_PATHS.get(platform.system().lower())
    return executable is not None and not Path(get_bench_path(), "chromium", *executable).exists()


def _print(doc: Document, print_format: str) -> bytes:
    """ERPNext's print of the invoice, as the desk makes it, with the default print format also
    where its roles leave out the user who submits, as Frappe would quietly print Standard for
    that user: every customer gets the same print, the one the Chromium check and the language
    are decided by (REQ-002-PRS-F004)."""
    language = doc.get("language") or (
        print_format != "Standard"
        and frappe.db.get_value("Print Format", print_format, "default_print_language")
    )
    shown = len(frappe.local.message_log)
    ignored = frappe.flags.ignore_print_format_roles
    try:
        # Frappe's own way past the roles, as for its preview of a print format.
        frappe.flags.ignore_print_format_roles = True
        with print_language(language or None):
            return frappe.get_print(
                doc.doctype,
                doc.name,
                print_format=print_format,
                # A copy: printing changes the document, and marks it so that it isn't saved.
                doc=frappe.get_doc(doc.as_dict()),
                as_pdf=True,
            )
    except Exception as error:
        # A print format may raise anything; the job's time up, or the database's end of the
        # transaction, stops the submit, as without the app.
        if isinstance(error, BaseTimeoutException) or ends_the_transaction(error):
            raise
        del frappe.local.message_log[shown:]  # shown here, with the step
        raise NoZugferdPdfError(_("printing the invoice"), _cause(error)) from None
    finally:
        frappe.flags.ignore_print_format_roles = ignored


def _cause(error: Exception) -> str:
    """The error's text, without HTML; its kind where it has none."""
    return " ".join(strip_html(str(error)).split()) or type(error).__name__


def _left(remaining: Callable[[], float]) -> float:
    left = remaining()
    if left <= 0:
        raise _time_limit()
    return left


def _time_limit() -> NoZugferdPdfError:
    return NoZugferdPdfError(
        _("the time limit"), _("making the e-invoice reached it before the ZUGFeRD PDF")
    )


def _convert(program: str, printed: bytes, left: float) -> bytes:
    """The print as PDF/A-3b, by Ghostscript."""
    try:
        return _run(program, printed, left)
    except OSError as error:  # the folder, its files, or the program
        raise NoZugferdPdfError(_("Ghostscript"), str(error)) from None


def _run(program: str, printed: bytes, left: float) -> bytes:
    limit = min(GHOSTSCRIPT_LIMIT, left)
    with tempfile.TemporaryDirectory(prefix="haflinger-saddle-") as folder:
        work = Path(folder)
        (work / _PRINTED).write_bytes(printed)
        for name in (_DEFINITION, _PROFILE):
            shutil.copyfile(_FILES / name, work / name)
        command = [
            program,
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-dPDFA=3",
            "-dPDFACompatibilityPolicy=2",
            "-sColorConversionStrategy=RGB",
            "-sDEVICE=pdfwrite",
            # The profile alone, by the name the output intent opens it with; the files named
            # here Ghostscript may read anyway.
            f"--permit-file-read={_PROFILE}",
            f"-sOutputFile={_CONVERTED}",
            _DEFINITION,
            _PRINTED,
        ]
        # A session of its own, so that a stop ends whatever it started too.
        process = subprocess.Popen(  # noqa: S603 - the program found, the app's arguments
            command,
            cwd=work,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            output, errors = process.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            if limit < GHOSTSCRIPT_LIMIT:  # stopped by the time limit, not its own
                raise _time_limit() from None
            raise NoZugferdPdfError(
                _("Ghostscript"), _("it took longer than {0} s").format(f"{limit:g}")
            ) from None
        except BaseException:
            # The submit stopped, as by RQ's own timeout: Ghostscript doesn't outlive it.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise
        if process.returncode != 0:
            # Ghostscript writes its errors to the output, its last words to the error stream;
            # where no line says error, its last lines.
            text = (output + errors).decode(errors="replace")
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            said = "; ".join([line for line in lines if "error" in line.lower()] or lines[-3:])
            raise NoZugferdPdfError(
                _("Ghostscript"),
                _("it ended with exit status {0}: {1}").format(process.returncode, said[-500:]),
            )
        output = work / _CONVERTED
        if not output.is_file():
            raise NoZugferdPdfError(_("Ghostscript"), _("it wrote no PDF"))
        return output.read_bytes()
