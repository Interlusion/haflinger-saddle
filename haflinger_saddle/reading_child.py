"""The child process that reads one received file through Haflinger (ADR-004).

Run as `python -I -m haflinger_saddle.reading_child <kind> <max_size> <seconds> <check_seconds>`,
`kind` being `xml` or `pdf` as `haflinger_saddle.reading.kind` tells, with the file's bytes on
standard input. Reads the e-invoice, the XML file or the one a PDF holds, then has the official
rules and, for a seller in Germany (REQ-001-PRS-F009), the German VAT check run on it, each
within `check_seconds` and all within `seconds` of the start (REQ-003-PRS-F008). Writes a line
of JSON to standard output as each is done, so that the parent keeps what was read where it
ends the child during a check: first `{"outcome": "read", "values": ..., "findings": [...],
"checks": [...], "held": [...], "xml_sha256": ...}`, the files the e-invoice holds (BT-125)
with their content as Base64 and the SHA-256 of the XML read, or the outcome `no e-invoice` for
a PDF that holds none, `too large` for a file or embedded invoice larger than `max_size`,
`time limit` where Haflinger stops looking for the invoice in a PDF for its own time limit, or
`refused` where Haflinger refuses the file otherwise, as a PDF it can't read, with the `reason`;
then `{"list": ..., "findings": [...]}` for each check, also one that found nothing.
The model goes as Haflinger's `invoice_to_data` writes it, without the contents of the files the
e-invoice holds, which go in `held` (ADR-005). Imports Haflinger and nothing of Frappe; its own
words are the app's texts (`haflinger_saddle.texts`), which the intake translates.
"""

import base64
import contextlib
import hashlib
import json
import math
import resource
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from haflinger import (
    Finding,
    InputTooLargeError,
    Invoice,
    InvoiceReadError,
    NoInvoiceError,
    TimeLimitError,
    check_german_vat,
    invoice_to_data,
    read_invoice,
    validate,
)
from haflinger.pdf import extract_xml

from haflinger_saddle import texts

# What the parent waits for beyond the checks: the JSON written and the process ended.
_MARGIN = 2.0
# The CPU time the child may take, as a backstop: its threads and Saxon's count together, so a
# multiple of its time, and some for starting (`main`).
_CPU_FACTOR = 4
_CPU_SPARE = 10
_GERMANY = "DE"


def _findings(listed: str, findings: Iterable[Finding]) -> list[dict[str, object]]:
    return [
        {
            "list": listed,
            "flag": finding.flag,
            "rule": finding.rule,
            "text": finding.text,
            "terms": list(finding.terms),
            "location": finding.location,
        }
        for finding in findings
    ]


def _checked(
    listed: str,
    check: Callable[..., tuple[Finding, ...]],
    xml: bytes,
    max_size: int,
    seconds: float,
) -> list[dict[str, object]]:
    """The check's findings, or its "no verdict" with Haflinger's reason (REQ-003-PRS-F006)."""
    if seconds <= 0:
        return [{"list": listed, "flag": "no verdict", "text": texts.NO_TIME_LEFT}]
    try:
        return _findings(listed, check(xml, max_size=max_size, timeout=seconds))
    except InvoiceReadError as error:
        return [{"list": listed, "flag": "no verdict", "text": str(error)}]


def _held(invoice: Invoice) -> list[dict[str, object]]:
    """The files the e-invoice holds (BT-125), each with its name (BT-125-2), media type
    (BT-125-1) and content as Base64."""
    return [
        {
            "file_name": attachment.filename,
            "mime_code": attachment.mime_code,
            "content": base64.b64encode(attachment.content).decode("ascii"),
        }
        for document in invoice.supporting_documents
        if (attachment := document.attachment) is not None and attachment.content is not None
    ]


def _is_pdf(data: bytes) -> bool:
    """Haflinger's rule for a PDF: its header within the first 1,024 bytes, before any `<`."""
    header = data.find(b"%PDF-", 0, 1024)
    return header >= 0 and b"<" not in data[:header]


def lines(
    data: bytes, kind: str, max_size: int, seconds: float, check_seconds: float
) -> Iterator[dict[str, object]]:
    """What Haflinger made of the file, as it is done: the outcome first, with what was read,
    its reading's findings and the lists of the `checks` to come; then each check's findings."""
    deadline = time.monotonic() + seconds - _MARGIN
    xml = data
    if kind == "pdf":
        try:
            xml = extract_xml(data, max_size=max_size)
        except NoInvoiceError as error:
            yield {"outcome": "no e-invoice", "reason": str(error)}
            return
        except InputTooLargeError as error:
            yield {"outcome": "too large", "reason": str(error)}
            return
        except TimeLimitError as error:
            yield {"outcome": "time limit", "reason": str(error)}
            return
        except InvoiceReadError as error:
            # Haflinger's reason names the PDF.
            yield {"outcome": "refused", "reason": str(error)}
            return
        if _is_pdf(xml):
            yield {"outcome": "refused", "reason": texts.EMBEDDED_PDF}
            return
    try:
        result = read_invoice(xml, max_size=max_size)
    except InputTooLargeError as error:
        yield {"outcome": "too large", "reason": str(error)}
        return
    except TimeLimitError as error:
        yield {"outcome": "time limit", "reason": str(error)}
        return
    except InvoiceReadError as error:
        reason = texts.EMBEDDED.format(str(error)) if kind == "pdf" else str(error)
        yield {"outcome": "refused", "reason": reason}
        return
    checks = [("Official rules", validate)]
    seller = result.invoice.seller
    if seller is not None and seller.country_code == _GERMANY:
        checks.append(("German VAT check", check_german_vat))
    yield {
        "outcome": "read",
        "values": invoice_to_data(result.invoice, contents="omit"),
        "findings": _findings("Reading", result.findings),
        "checks": [listed for listed, _ in checks],
        "held": _held(result.invoice),
        "xml_sha256": hashlib.sha256(xml).hexdigest(),
    }
    for listed, check in checks:
        seconds_left = min(check_seconds, deadline - time.monotonic())
        yield {"list": listed, "findings": _checked(listed, check, xml, max_size, seconds_left)}


def first_to_end() -> None:
    """The child, and Saxon's worker it starts, which inherits it, the first process the system
    ends where memory runs out, rather than the database or a web worker (ADR-004)."""
    with contextlib.suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("1000")


def main() -> None:
    first_to_end()
    kind, max_size = sys.argv[1], int(sys.argv[2])
    seconds, check_seconds = float(sys.argv[3]), float(sys.argv[4])
    # A backstop should the parent die before it ends the child: the CPU time it may take, which
    # Saxon's worker, started from here, inherits.
    cpu = math.ceil(seconds) * _CPU_FACTOR + _CPU_SPARE
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    data = sys.stdin.buffer.read()
    for line in lines(data, kind, max_size, seconds, check_seconds):
        sys.stdout.buffer.write(json.dumps(line, ensure_ascii=False).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
