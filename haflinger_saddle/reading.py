"""Received files read through Haflinger, each in a child process with a time limit (ADR-004):
what is an XML file or a PDF (REQ-003, Terms), and the reading within 20 MB and 2 minutes, its
official rules and German VAT check within 45 seconds each (REQ-003-PRS-F007,
REQ-003-PRS-F008), which `haflinger_saddle.reading_child` does. Imports nothing of Frappe and
nothing of Haflinger; the intake's job calls it (`haflinger_saddle.intake`).
"""

import base64
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Literal

from haflinger_saddle import texts

# The largest XML file or PDF passed to Haflinger (REQ-003-PRS-F007): 20 MB, as Frappe counts.
MAX_SIZE = 20 * 1_048_576
# The most of what was read the intake keeps, as JSON (REQ-003-PRS-F007): 6 MB, which stays
# below MariaDB's 16 MB for a statement also where escaping doubles every character.
MAX_VALUES = 6 * 1_048_576
# The time for reading one file, its rules and check included, and for each of those
# (REQ-003-PRS-F008), in seconds.
FILE_TIME_LIMIT = 120.0
CHECK_TIME_LIMIT = 45.0
# The module the child runs.
CHILD = "haflinger_saddle.reading_child"

type Kind = Literal["xml", "pdf"]

_BOMS = (
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
# The start of an XML document, after white space: a declaration, or a tag that isn't HTML's.
_XML_START = re.compile(r"[ \t\r\n]*(<\?xml|<[A-Za-z])")
_HTML = re.compile(r"[ \t\r\n]*<html", re.IGNORECASE)
# How much of a stopped child's error output is kept.
_STDERR_KEPT = 4000


class Refused(Exception):  # noqa: N818 - Haflinger's verdict on the file
    """An XML file, or the XML a PDF holds, that Haflinger refuses, or a PDF it can't read or
    take the invoice out of, which may hold one, with Haflinger's reason."""


class NotAnEInvoice(Exception):  # noqa: N818 - what the PDF is, not an error of the reading
    """A PDF that holds no e-invoice, with Haflinger's reason."""


class TooLarge(Exception):  # noqa: N818 - Haflinger's verdict on the file
    """A file, or the invoice a PDF holds, larger than Haflinger is to read (REQ-003-PRS-F007),
    with Haflinger's reason."""


class OutOfTime(Exception):  # noqa: N818 - the reading's outcome
    """The reading didn't end within its time, or Haflinger stopped looking for the invoice in a
    PDF for its own time limit, with Haflinger's reason then."""


class Stopped(Exception):  # noqa: N818 - the reading's outcome
    """The child ended without a result, as when it crashed or the system ended it; with its
    exit code and the end of its error output."""


@dataclass(frozen=True)
class Held:
    """A file the e-invoice holds (BT-125), with its name (BT-125-2) and media type (BT-125-1)
    as the e-invoice gives them."""

    file_name: str | None
    mime_code: str | None
    content: bytes


@dataclass(frozen=True)
class Read:
    """An e-invoice read: its terms as `values`, as JSON's data with the model's names, the
    findings of reading, of the official rules and of the German VAT check, each with its `list`,
    `flag`, `rule`, `text`, `terms` and `location`, the files it holds, and the SHA-256 of the
    XML read, the XML file's or the one the PDF holds."""

    values: dict[str, Any]
    findings: tuple[dict[str, Any], ...]
    held: tuple[Held, ...] = ()
    xml_sha256: str = ""


def kind(content: bytes) -> Kind | None:
    """`"xml"` for an XML file, `"pdf"` for a PDF, as REQ-003's Terms tell them by their content;
    `None` for any other file."""
    head = content[:1024]
    text = head.decode("latin-1")
    for bom, encoding in _BOMS:
        if head.startswith(bom):
            text = head[len(bom) :].decode(encoding, errors="replace")
            break
    if _XML_START.match(text) and not _HTML.match(text):
        return "xml"
    if b"%PDF-" in head:
        return "pdf"
    return None


def read_file(content: bytes, *, timeout: float) -> Read:
    """The e-invoice an XML file or a PDF holds, with its findings, read in a child process in a
    process group of its own, which is ended after `timeout` seconds with all it started. Where
    that happens during a check, what was read is kept and each check not done gives "no
    verdict" (REQ-003-PRS-F008). Raises `Refused`, `NotAnEInvoice`, `TooLarge`, `OutOfTime` and
    `Stopped`."""
    if (file_kind := kind(content)) is None:
        raise NotAnEInvoice("neither an XML file nor a PDF")
    timeout = max(timeout, 0.0)
    command = [sys.executable, "-I", "-m", CHILD, file_kind, str(MAX_SIZE)]
    command += [str(timeout), str(CHECK_TIME_LIMIT)]
    child = subprocess.Popen(  # noqa: S603 - the app's own module, run by the same Python
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = child.communicate(content, timeout=timeout)
        ended = False
    except subprocess.TimeoutExpired:
        _end(child)
        stdout, stderr = child.communicate()
        ended = True
    except BaseException:
        # As when RQ's own timeout ends the job: the child doesn't outlive the wait.
        _end(child)
        child.wait()
        raise
    error = stderr.decode(errors="replace")[-_STDERR_KEPT:]
    if not ended and child.returncode != 0:
        raise Stopped(f"exit code {child.returncode}: {error}")
    return outcome(stdout, ended=ended, error=error)


def _end(child: subprocess.Popen[bytes]) -> None:
    """The child ended with its process group, Saxon's worker included. Before the child is
    waited for, its process ID, and so its group's, stays its own."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)


def outcome(stdout: bytes, *, ended: bool, error: str) -> Read:
    """What the child's lines say; a line it was writing as it was ended is left out."""
    lines = []
    for line in stdout.splitlines():
        try:
            lines.append(json.loads(line))
        except ValueError:
            break
    if not lines:
        if ended:
            raise OutOfTime
        raise Stopped(f"no result; {error}")
    try:
        first, *checks = lines
        match first["outcome"]:
            case "read":
                findings = list(first["findings"])
                for line in checks:
                    findings += line["findings"]
                # Each check's line names its list, also where it found nothing.
                done = {line.get("list") for line in checks} | {
                    finding["list"] for line in checks for finding in line["findings"]
                }
                findings += [
                    {"list": listed, "flag": "no verdict", "text": texts.TIME_ENDED}
                    for listed in first["checks"]
                    if listed not in done
                ]
                held = tuple(
                    Held(
                        item["file_name"],
                        item["mime_code"],
                        base64.b64decode(item["content"], validate=True),
                    )
                    for item in first["held"]
                )
                values = dict(first["values"])
                if len(json.dumps(values, ensure_ascii=False).encode()) > MAX_VALUES:
                    raise TooLarge(texts.VALUES_TOO_LARGE.format(MAX_VALUES // 1_048_576))
                return Read(values, tuple(findings), held, str(first["xml_sha256"]))
            case "no e-invoice":
                raise NotAnEInvoice(str(first["reason"]))
            case "refused":
                raise Refused(str(first["reason"]))
            case "too large":
                raise TooLarge(str(first["reason"]))
            case "time limit":
                # Haflinger stopped for its own time, as the job would have (REQ-003-PRS-F008).
                raise OutOfTime(str(first["reason"]))
    except (KeyError, TypeError, ValueError) as wrong:
        raise Stopped(f"no result: {wrong!r}; {error}") from None
    raise Stopped(f"no result: {first!r}")
