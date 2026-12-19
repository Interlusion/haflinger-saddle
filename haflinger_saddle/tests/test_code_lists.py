"""The code lists fetched at install (REQ-001-PRS-F008). The Commission's file is served by the
test: a small zip of the four lists, with its own SHA-256 in place of the release's."""

import contextlib
import hashlib
import io
import itertools
import os
import time
import zipfile
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from haflinger_saddle import code_lists, codes
from haflinger_saddle.haflinger_saddle.doctype.haflinger_saddle_settings.haflinger_saddle_settings import (  # noqa: E501
    HaflingerSaddleSettings,
)
from haflinger_saddle.tests.test_codes import without_code_lists
from haflinger_saddle.tests.test_translations import in_language

SETTINGS = "Haflinger Saddle Settings"
VERSION = "2026-11-15"


def genericode(uri: str, rows: dict[str, str], version: str = VERSION) -> bytes:
    """A genericode file of the Commission's form, with these codes and names."""
    short = uri.rpartition(":")[2]
    values = "".join(
        f'<Row><Value ColumnRef="Code"><SimpleValue>{code}</SimpleValue></Value>'
        f'<Value ColumnRef="Name"><SimpleValue>{name}</SimpleValue></Value></Row>'
        for code, name in rows.items()
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gc:CodeList xmlns:gc="http://docs.oasis-open.org/codelist/ns/genericode/1.0/">'
        f"<Identification><ShortName>{short}</ShortName><Version>{version}</Version>"
        f"<CanonicalUri>{uri}</CanonicalUri>"
        f"<CanonicalVersionUri>{uri}-{version}</CanonicalVersionUri></Identification>"
        f"<SimpleCodeList>{values}</SimpleCodeList></gc:CodeList>"
    ).encode()


def release() -> bytes:
    """The release's zip: the four lists among others, as the Commission publishes them."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("Unit.gc", genericode(codes.UNITS, {"H87": "piece", "C62": "one"}))
        archive.writestr("5305.gc", genericode(codes.VAT_CATEGORIES, {"S": "Standard rate"}))
        archive.writestr(
            "VATEX.gc", genericode(codes.EXEMPTION_REASONS, {"VATEX-EU-IC": "Intra-Community"})
        )
        archive.writestr("Payment.gc", genericode(codes.PAYMENT_MEANS, {"58": "SEPA transfer"}))
        archive.writestr("EAS.gc", genericode("urn:cef.eu:names:identifier:EAS", {"EM": "Email"}))
    return data.getvalue()


RELEASE = release()


def served(data: bytes | Iterator[bytes] = RELEASE) -> MagicMock:
    """The Commission's response, its body read in chunks, then nothing; used as a context
    manager, as requests' responses are."""
    chunks = (
        iter([data[i : i + 1024] for i in range(0, len(data), 1024)])
        if isinstance(data, bytes)
        else data
    )
    response = MagicMock()
    response.__enter__.return_value = response
    response.raw.read1.side_effect = lambda *args, **kwargs: next(chunks, b"")
    return response


class Endless:
    """A body that never ends, in chunks of `size` bytes, counting the chunks taken."""

    def __init__(self, size: int = code_lists.CHUNK) -> None:
        self.size = size
        self.taken = 0

    def __iter__(self) -> Iterator[bytes]:
        while True:
            self.taken += 1
            yield b"\0" * self.size


def lists() -> dict[str, str]:
    """The four lists' canonical URIs, with their versions, as imported."""
    return dict(
        frappe.get_all(
            "Code List",
            filters={"canonical_uri": ["in", list(code_lists.FILES)]},
            fields=["canonical_uri", "version"],
            as_list=True,
        )
    )


def remove_files_written_since(start: float) -> None:
    named = {os.path.basename(url) for url in frappe.get_all("File", pluck="file_url") if url}
    for folder in [
        frappe.get_site_path("private", "files"),
        frappe.get_site_path("public", "files"),
    ]:
        for entry in os.scandir(folder):
            if entry.is_file() and entry.stat().st_mtime >= start and entry.name not in named:
                os.remove(entry.path)


class TestCodeLists(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        # Files the import writes stay on disk when the database is rolled back: removed after
        # the rollback (cleanups run last first), those that no File record names.
        self.addCleanup(remove_files_written_since, time.time())
        frappe.db.savepoint("code_lists")
        self.addCleanup(frappe.db.rollback, save_point="code_lists")
        without_code_lists()  # as before the install
        frappe.db.set_single_value(SETTINGS, "code_lists_problem", None)
        checksum = patch.object(code_lists, "SHA256", hashlib.sha256(RELEASE).hexdigest())
        checksum.start()
        self.addCleanup(checksum.stop)
        commission = patch.object(code_lists.requests, "get", return_value=served())
        self.get = commission.start()
        self.addCleanup(commission.stop)

    def settings(self):
        return frappe.get_doc(SETTINGS)

    # REQ-001-D060
    def test_installing_imports_the_four_lists_with_their_codes_and_names(self):
        code_lists.after_install()
        self.assertEqual(lists(), dict.fromkeys(code_lists.FILES, VERSION))
        self.assertEqual(
            frappe.db.get_value(
                "Common Code",
                {"code_list": f"{codes.VAT_CATEGORIES}-{VERSION}", "common_code": "S"},
                "title",
            ),
            "Standard rate",
        )
        self.assertEqual(
            frappe.db.count("Common Code", {"code_list": f"{codes.UNITS}-{VERSION}"}), 2
        )
        self.assertFalse(
            frappe.db.exists("Code List", {"canonical_uri": "urn:cef.eu:names:identifier:EAS"})
        )
        self.assertEqual(self.settings().missing_code_lists, "")
        self.assertFalse(self.settings().code_lists_problem)
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.args[0], code_lists.URL)

    # REQ-001-D061
    def test_a_list_already_there_keeps_its_version_and_links(self):
        frappe.get_doc(
            {
                "doctype": "Code List",
                "name": f"{codes.UNITS}-2026-05-15",
                "title": "Unit",
                "canonical_uri": codes.UNITS,
                "version": "2026-05-15",
            }
        ).insert()
        frappe.get_doc(
            {
                "doctype": "Common Code",
                "code_list": f"{codes.UNITS}-2026-05-15",
                "common_code": "H87",
                "title": "piece",
                "applies_to": [{"link_doctype": "UOM", "link_name": "Nos"}],
            }
        ).insert()
        code_lists.after_install()
        self.assertEqual(lists()[codes.UNITS], "2026-05-15")
        self.assertEqual(frappe.db.count("Code List", {"canonical_uri": codes.UNITS}), 1)
        self.assertEqual(codes.unit_code("Nos"), "H87")
        self.assertEqual(set(lists()), set(code_lists.FILES))

    # REQ-001-D062
    def test_without_the_commission_the_install_completes_and_the_settings_say_why(self):
        self.get.side_effect = requests.ConnectionError("no route to host")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code_lists.after_install()
        self.assertEqual(lists(), {})
        settings = self.settings()
        self.assertEqual(
            settings.missing_code_lists,
            "units, VAT categories, exemption reasons, payment means",
        )
        self.assertIn("no route to host", settings.code_lists_problem)
        # The install says so too, and where to import them.
        self.assertIn("no route to host", output.getvalue())
        self.assertIn(SETTINGS, output.getvalue())

    # REQ-001-D065
    def test_a_fetch_waits_10_seconds_for_a_connection(self):
        # Without access to the internet, each of the Commission's addresses is tried for as
        # long as the connection may take.
        code_lists.after_install()
        connect, read = self.get.call_args.kwargs["timeout"]
        self.assertEqual((connect, read), (10, code_lists.TIMEOUT))

    # REQ-001-D062
    def test_a_file_with_another_sha256_imports_nothing(self):
        self.get.return_value = served(RELEASE + b"\0")
        code_lists.after_install()
        self.assertEqual(lists(), {})
        settings = self.settings()
        self.assertIn("SHA-256", settings.code_lists_problem)
        self.assertIn("payment means", settings.missing_code_lists)

    def test_a_file_larger_than_the_limit_isnt_read_to_its_end(self):
        body = Endless()
        self.get.return_value = served(iter(body))
        code_lists.after_install()
        self.assertEqual(lists(), {})
        self.assertIn("larger", self.settings().code_lists_problem)
        self.assertLessEqual(body.taken, code_lists.MAX_BYTES // 65536 + 1)

    def test_a_download_that_comes_too_slowly_is_given_up(self):
        # A byte every 30 seconds: each read returns what has come, and the time is checked
        # after it.
        clock = patch.object(code_lists, "monotonic", side_effect=itertools.count(0, 30))
        clock.start()
        self.addCleanup(clock.stop)
        body = Endless(size=1)
        self.get.return_value = served(iter(body))
        code_lists.after_install()
        self.assertEqual(lists(), {})
        self.assertIn("longer", self.settings().code_lists_problem)
        self.assertLessEqual(body.taken, code_lists.TIMEOUT // 30 + 1)

    def test_an_import_frappe_refuses_leaves_no_list_and_the_settings_say_why(self):
        refused = patch.object(
            code_lists,
            "import_genericode",
            side_effect=frappe.ValidationError("File type of GC is not allowed"),
        )
        refused.start()
        self.addCleanup(refused.stop)
        code_lists.after_install()
        self.assertEqual(lists(), {})
        self.assertIn("File type of GC is not allowed", self.settings().code_lists_problem)

    def test_with_every_list_there_nothing_is_fetched_and_no_cause_shown(self):
        code_lists.after_install()
        frappe.db.set_single_value(SETTINGS, "code_lists_problem", "an old cause")
        self.get.reset_mock()
        self.get.side_effect = requests.ConnectionError("no route to host")
        code_lists.after_install()
        self.get.assert_not_called()
        self.assertFalse(self.settings().code_lists_problem)

    # REQ-001-D062
    def test_the_settings_fetch_the_lists_again(self):
        self.get.side_effect = requests.ConnectionError("no route to host")
        code_lists.after_install()
        self.get.side_effect = None
        settings = self.settings()
        settings.fetch_code_lists()
        self.assertEqual(set(lists()), set(code_lists.FILES))
        # The form shows the document the button returns.
        self.assertFalse(settings.code_lists_problem)
        self.assertEqual(settings.missing_code_lists, "")

    def test_a_failed_fetch_from_the_settings_shows_its_own_cause(self):
        self.get.return_value = served(RELEASE + b"\0")
        code_lists.after_install()
        self.get.side_effect = requests.ConnectionError("no route to host")
        settings = self.settings()
        settings.fetch_code_lists()
        self.assertIn("no route to host", settings.code_lists_problem)
        self.assertIn("no route to host", self.settings().code_lists_problem)

    # REQ-001-D062
    def test_the_settings_import_the_commissions_file_uploaded(self):
        self.get.side_effect = requests.ConnectionError("no route to host")
        code_lists.after_install()
        settings = self.settings()
        settings.code_list_file = self.upload(RELEASE)
        settings.import_code_list_file()
        self.assertEqual(set(lists()), set(code_lists.FILES))
        self.assertFalse(settings.code_lists_problem)

    # REQ-001-D062
    def test_an_uploaded_file_with_another_sha256_is_refused(self):
        settings = self.settings()
        settings.code_list_file = self.upload(RELEASE + b"\0")
        settings.import_code_list_file()
        self.assertEqual(lists(), {})
        self.assertIn("SHA-256", settings.code_lists_problem)

    def test_a_link_in_place_of_the_uploaded_file_is_refused(self):
        settings = self.settings()
        settings.code_list_file = (
            frappe.get_doc({"doctype": "File", "file_url": code_lists.URL, "is_private": 0})
            .insert()
            .file_url
        )
        with self.assertRaises(frappe.ValidationError):
            settings.import_code_list_file()
        self.assertEqual(lists(), {})

    def test_the_settings_name_the_release_they_import(self):
        self.assertIn(code_lists.URL, self.settings().code_list_source)

    def test_the_settings_say_why_in_the_users_language(self):
        # REQ-001-PRS-NF004
        in_language(self, "de")
        self.get.return_value = served(RELEASE + b"\0")
        code_lists.after_install()
        settings = self.settings()
        self.assertIn("nicht die des Release", settings.code_lists_problem)
        self.assertIn("von der Europäischen Kommission", settings.code_list_source)

    def test_the_settings_import_on_a_post_request_only(self):
        for method in (
            HaflingerSaddleSettings.fetch_code_lists,
            HaflingerSaddleSettings.import_code_list_file,
        ):
            allowed = frappe.allowed_http_methods_for_whitelisted_func[method]
            self.assertEqual(list(allowed), ["POST"])

    # REQ-001-D080
    def test_a_user_without_the_permission_is_refused_before_anything_is_fetched(self):
        settings = self.settings()
        settings.code_list_file = self.upload(RELEASE)
        self.addCleanup(frappe.set_user, frappe.session.user)
        frappe.set_user("Guest")
        for action in (settings.fetch_code_lists, settings.import_code_list_file):
            with self.assertRaises(frappe.PermissionError):
                action()
        self.get.assert_not_called()
        self.assertEqual(lists(), {})

    def upload(self, data: bytes) -> str:
        return (
            frappe.get_doc(
                {
                    "doctype": "File",
                    "file_name": "digital-genericodes.zip",
                    "content": data,
                    "is_private": 1,
                    "attached_to_doctype": SETTINGS,
                    "attached_to_name": SETTINGS,
                }
            )
            .insert()
            .file_url
        )
