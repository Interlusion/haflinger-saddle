"""The code lists fetched from the Commission at install (REQ-001-PRS-F008).

The app ships none of the lists: the United Nations' terms allow no redistribution of theirs
(ADR-003). It holds the address and SHA-256 of one release of the Commission's genericode files
and imports the four lists the codes are read from (`haflinger_saddle.codes`), each only where
ERPNext has no version of it yet, with ERPNext's own genericode import. Nothing is read from the
file before its SHA-256 is the one held here, so only the release the app was tested with comes
in. Where the file can't be fetched or isn't that one, the install completes; the settings say
which lists are missing and why, and import them later, fetched again or uploaded.

A new release is a change of `RELEASE`, `URL` and `SHA256`, after the app's tests pass with it.
"""

import hashlib
import io
import zipfile
from collections.abc import Callable
from time import monotonic

import frappe
import requests
import urllib3
from erpnext.edi.doctype.code_list.code_list_import import import_genericode_content
from erpnext.edi.doctype.common_code.common_code import import_genericode
from frappe import _

from haflinger_saddle.codes import (
    EXEMPTION_REASONS,
    LIST_NAMES,
    PAYMENT_MEANS,
    UNITS,
    VAT_CATEGORIES,
)

RELEASE = "2026-11-15"
URL = (
    "https://ec.europa.eu/digital-building-blocks/sites/download/attachments/467108974/"
    "digital-genericodes-2026-11-15.zip"
)
SHA256 = "679f7bd6b4656b0dc5da2566b79449e0269e7e4fd01394136d0fbd5c11f5d796"
# The release's file is about 70 kB; a response many times that is no such file.
MAX_BYTES = 10 * 1024 * 1024
# Seconds for the whole download, not only for each read of it.
TIMEOUT = 60
# The seconds a connection to each of the Commission's addresses may take (REQ-001-PRS-F008).
CONNECT_TIMEOUT = 10
# The most bytes taken in one read.
CHUNK = 65536
# The paths of files uploaded to the site; a link to elsewhere isn't read.
_UPLOADED = ("/files/", "/private/files/")
# The file in the release of each list the codes are read from.
FILES = {
    UNITS: "Unit.gc",
    VAT_CATEGORIES: "5305.gc",
    EXEMPTION_REASONS: "VATEX.gc",
    PAYMENT_MEANS: "Payment.gc",
}
# The columns of the Commission's genericode files.
COLUMNS = {"code": "Code", "title": "Name", "description": "Remark"}
SETTINGS = "Haflinger Saddle Settings"


class CodeListError(Exception):
    """The release's file couldn't be fetched, or isn't the release's file."""


def missing() -> list[str]:
    """The names of the lists ERPNext has no version of."""
    return [
        LIST_NAMES[uri]
        for uri in FILES
        if not frappe.db.exists("Code List", {"canonical_uri": uri})
    ]


def fetch() -> bytes:
    """The release's file from the Commission, read to `MAX_BYTES` at most and given up once
    `TIMEOUT` seconds have passed."""
    start = monotonic()
    data = bytearray()
    try:
        # The file as sent, not decoded on the way: its SHA-256 is that of the file.
        with requests.get(
            URL,
            timeout=(CONNECT_TIMEOUT, TIMEOUT),
            stream=True,
            headers={"Accept-Encoding": "identity"},
        ) as response:
            response.raise_for_status()
            # Each read returns what has come, so that the time is checked after every read
            # however slowly the file comes; a read waits `TIMEOUT` seconds at most.
            while chunk := response.raw.read1(CHUNK, decode_content=False):
                data += chunk
                if len(data) > MAX_BYTES:
                    raise CodeListError(
                        _("The Commission's file is larger than {0} bytes; no release is").format(
                            MAX_BYTES
                        )
                    )
                if monotonic() - start > TIMEOUT:
                    raise CodeListError(
                        _("Fetching the Commission's file took longer than {0} seconds").format(
                            TIMEOUT
                        )
                    )
    except (requests.RequestException, urllib3.exceptions.HTTPError) as error:
        raise CodeListError(
            _("The Commission's file couldn't be fetched: {0}").format(str(error))
        ) from error
    return bytes(data)


def import_release(data: bytes) -> None:
    """Import the lists ERPNext has no version of from the release's file, once its SHA-256
    is the release's."""
    checksum = hashlib.sha256(data).hexdigest()
    if checksum != SHA256:
        raise CodeListError(
            _("The file's SHA-256 is {0}, not that of the release {1} ({2})").format(
                checksum, RELEASE, SHA256
            )
        )
    with zipfile.ZipFile(io.BytesIO(data)) as release:
        for uri, file_name in FILES.items():
            if frappe.db.exists("Code List", {"canonical_uri": uri}):
                continue
            imported = import_genericode_content(
                doctype="Code List",
                docname=None,
                content=release.read(file_name),
                file_name=file_name,
            )
            import_genericode(imported["code_list"], imported["file"], COLUMNS)


def _record(problem: str | None) -> None:
    frappe.db.set_single_value(SETTINGS, "code_lists_problem", problem)


def _attempt(load: Callable[[], bytes]) -> str | None:
    """Import the missing lists from the file `load` gives, recording why where that fails;
    with no list missing, nothing is loaded and no cause is left. The cause, or `None`."""
    problem = None
    if missing():
        frappe.db.savepoint("haflinger_saddle_code_lists")
        try:
            import_release(load())
        except CodeListError as error:
            problem = str(error)
        except frappe.ValidationError as error:
            # Refused by Frappe, as a file type the site doesn't allow: none of the lists stays
            # half imported, and the cause is told once, below.
            frappe.db.rollback(save_point="haflinger_saddle_code_lists")
            frappe.clear_messages()
            problem = str(error)
    _record(problem)
    return problem


def after_install() -> None:
    """Fetch and import the lists; where that fails, the install completes with the cause
    recorded and told."""
    problem = _attempt(fetch)
    if problem:
        print(  # the install's output, read by whoever runs it
            f"Code lists not imported ({', '.join(missing())}): {problem}. "
            f"Import them from {SETTINGS}."
        )


def _show(problem: str | None) -> None:
    # A message, not an error: an error would undo the cause just recorded.
    if problem:
        frappe.msgprint(problem, title=_("Code lists not imported"), indicator="red")


def fetch_and_import() -> None:
    """From the settings: fetch and import the lists again."""
    _show(_attempt(fetch))


def import_uploaded(file_url: str | None) -> None:
    """From the settings: import the lists from the release's file the administrator uploaded,
    where they may read it."""
    if not file_url or not file_url.startswith(_UPLOADED):
        frappe.throw(_("Upload the Commission's file; a link isn't read"))
    file = frappe.get_doc("File", {"file_url": file_url})
    file.check_permission("read")
    _show(_attempt(lambda: file.get_content(encodings=())))
