"""Nothing specific to one company in the repository (AGENTS.md): every host in a URL and every
e-mail address in a tracked file is a reserved example name, an address that isn't public, or a
public site on PUBLIC_HOSTS; and every IBAN or German VAT ID whose check digits are right is one
of the agreed placeholders. A new public site or placeholder goes on its list, where a review sees
it. Credentials are gitleaks' part, in CI."""

import ipaddress
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The public sites the repository links to, downloads from or names: no company's own.
PUBLIC_HOSTS = frozenset(
    {
        "arc42.org",
        "docs.astral.sh",
        "docs.frappe.io",
        "docs.oasis-open.org",
        "ec.europa.eu",
        "files.pythonhosted.org",
        "frappeframework.com",
        "fsf.org",
        "github.com",
        "lychee.cli.rs",
        "pypi.org",
        "raw.githubusercontent.com",
        "registry.color.org",
        "www.conventionalcommits.org",
        "www.gnu.org",
        "www.saxonica.com",
    }
)
# Reserved for examples and tests (RFC 2606, RFC 6761), and names that aren't public.
RESERVED = ("example.com", "example.net", "example.org", "example", "test", "invalid")
PRIVATE = ("localhost", "internal")
# The placeholders examples use, whose check digits are right (AGENTS.md).
PLACEHOLDERS = frozenset({"DE79000000001234567890", "DE16000000002345678901"})

URL = re.compile(r"[a-z][a-z0-9+.-]*://([^/\s\"'<>()`\\?#]+)", re.IGNORECASE)
EMAIL = re.compile(r"[a-z0-9._%+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.IGNORECASE)
NAME = re.compile(r"(?:[a-z0-9_-]+\.)+[a-z]{2,}")
HOST = re.compile(r"[a-z0-9._-]+")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
# The length of an IBAN in the countries invoices here come from most (ISO 13616's registry), so
# that a word right after one isn't read as part of it.
IBAN_LENGTHS = {
    "AT": 20, "BE": 16, "CH": 21, "CZ": 24, "DE": 22, "DK": 18, "ES": 24, "FI": 18, "FR": 27,
    "GB": 22, "IE": 22, "IT": 27, "LI": 21, "LU": 20, "NL": 18, "NO": 15, "PL": 28, "PT": 25,
    "SE": 24,
}  # fmt: skip
VAT_DE = re.compile(r"\bDE ?(\d{3} ?\d{3} ?\d{3})\b")


def _under(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in domains)


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _host(authority: str) -> str | None:
    """The host of a URL's authority, or None where it is no host name or address: a
    placeholder, a template, a single label such as a compose service. What follows the host,
    such as Markdown's `**` or a bracket, doesn't hide it."""
    authority = authority.rpartition("@")[2].lower()
    if authority.startswith("["):
        return authority[1:].partition("]")[0]
    match = HOST.match(authority)
    host = match.group(0).rstrip(".") if match else ""
    if _ip(host) is not None or NAME.fullmatch(host):
        return host
    return None


def url_host_allowed(host: str) -> bool:
    address = _ip(host)
    if address is not None:
        return not address.is_global
    return host in PUBLIC_HOSTS or _under(host, RESERVED + PRIVATE)


def email_domain_allowed(domain: str) -> bool:
    return _under(domain.lower(), RESERVED)


def iban_valid(iban: str) -> bool:
    """ISO 13616: the check digits make the number, its first four characters moved to the end
    and letters counted from 10, leave 1 when divided by 97."""
    text = iban.replace(" ", "")
    return int("".join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


def vat_de_valid(digits: str) -> bool:
    """A German VAT ID's ninth digit, by ISO 7064 MOD 11,10 over the first eight."""
    product = 10
    for digit in digits[:8]:
        total = (int(digit) + product) % 10 or 10
        product = (2 * total) % 11
    check = 11 - product
    return (0 if check == 10 else check) == int(digits[8])


def offending(text: str) -> Iterator[tuple[int, str]]:
    """Each host, e-mail address, IBAN and German VAT ID of `text` that isn't allowed, with its
    line."""
    for number, line in enumerate(text.splitlines(), 1):
        for match in URL.finditer(line):
            host = _host(match.group(1))
            if host is not None and not url_host_allowed(host):
                yield number, host
        for match in EMAIL.finditer(line):
            domain = match.group(1).rstrip(".")
            if NAME.fullmatch(domain.lower()) and not email_domain_allowed(domain):
                yield number, match.group(0)
        for match in IBAN.finditer(line):
            iban = match.group(0).replace(" ", "")
            iban = iban[: IBAN_LENGTHS.get(iban[:2], len(iban))]
            if iban_valid(iban) and iban not in PLACEHOLDERS:
                yield number, iban
        for match in VAT_DE.finditer(line):
            digits = match.group(1).replace(" ", "")
            if vat_de_valid(digits):
                yield number, f"DE{digits}"


def tracked() -> list[Path]:
    names = subprocess.run(
        ["git", "ls-files", "-z"],  # noqa: S607 - git from PATH, as in CI
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return [ROOT / name for name in names.split("\0") if name]


def test_no_tracked_file_holds_a_companys_host_address_or_identifier() -> None:
    found: list[str] = []
    for path in tracked():
        if path.name in ("uv.lock", "package-lock.json"):
            continue  # the packages' sources and hashes, read by uv and npm only
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError, FileNotFoundError:
            continue  # binary, or deleted but not yet committed
        found += [f"{path.relative_to(ROOT)}:{n}: {h}" for n, h in offending(text)]
    assert found == []


def made_up_iban(country: str, bban: str) -> str:
    """An IBAN with right check digits for a made-up account."""
    check = 98 - int("".join(str(int(c, 36)) for c in bban + country + "00")) % 97
    return f"{country}{check:02d}{bban}"


def made_up_vat_de(body: str) -> str:
    """A German VAT ID with the right ninth digit for made-up first eight."""
    return next(f"DE{body}{d}" for d in "0123456789" if vat_de_valid(f"{body}{d}"))


def test_a_companys_host_address_and_identifiers_are_found() -> None:
    # Made up here, with bank code 00000000 as the placeholders, so that this file holds none
    domain = "beispiel-handel" + ".de"
    iban = made_up_iban("DE", "000000009876543210")
    austrian = made_up_iban("AT", "0000098765432101")
    vat = made_up_vat_de("98765432")
    spaced = f"{vat[:2]} {vat[2:5]} {vat[5:8]} {vat[8:]}"
    text = (
        f"https://erp.{domain}\nbuchhaltung@{domain}\n{iban}\nUSt-IdNr. {vat}\n"
        f"**https://erp.{domain}**\nhttps://erp_x.{domain}/\n{spaced}\n{austrian} ABCD\n"
    )
    assert list(offending(text)) == [
        (1, f"erp.{domain}"),
        (2, f"buchhaltung@{domain}"),
        (3, iban),
        (4, vat),
        (5, f"erp.{domain}"),
        (6, f"erp_x.{domain}"),
        (7, vat),
        (8, austrian),
    ]


def test_placeholders_and_names_that_arent_public_pass() -> None:
    text = (
        "https://erp.example.com http://127.0.0.1:8000 redis://valkey:6379 "
        "dev@example.com DE79000000001234567890 DE79 0000 0000 1234 5678 90 DE123456789"
    )
    assert list(offending(text)) == []


def test_a_public_host_passes_only_from_the_list() -> None:
    assert url_host_allowed("github.com")
    assert not url_host_allowed("gitlab.com")
    assert not email_domain_allowed("github.com")
