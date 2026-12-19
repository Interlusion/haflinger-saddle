"""The indexes of the ADRs and the specs match the documents they list, every requirement and
every case of a Definition of Done the repository cites exists, and a test cites each case."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADRS = ROOT / "docs/arc42/adr"
SPECS = ROOT / "docs/specs"


def meta(path: Path) -> dict[str, str]:
    """A document's meta table: `| **Status** | Accepted |` and so on."""
    text = path.read_text(encoding="utf-8")
    return dict(re.findall(r"^\| \*\*(\w+)\*\* \| (.+?) \|$", text, re.M))


def rows(index: Path) -> list[list[str]]:
    """The index's rows that link a document, as their cells."""
    lines = index.read_text(encoding="utf-8").splitlines()
    return [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in lines
        if re.match(r"\| \[(ADR|REQ)-\d{3}\]", line)
    ]


def tracked_text() -> dict[str, str]:
    """The text of every tracked file that is text."""
    names = subprocess.run(
        ["git", "ls-files", "-z"],  # noqa: S607 - git from PATH, as in CI
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode()
    texts: dict[str, str] = {}
    for name in filter(None, names.split("\0")):
        try:
            texts[name] = (ROOT / name).read_text(encoding="utf-8")
        except UnicodeDecodeError, FileNotFoundError:
            continue  # binary, or deleted but not yet committed
    return texts


def spec_files() -> list[Path]:
    """The specs, without their decision logs (`req-NNN-name.history.md`)."""
    return [path for path in SPECS.glob("req-*.md") if not path.name.endswith(".history.md")]


def specs_cases() -> dict[str, tuple[int, list[str]]]:
    """Each spec by its ID (`REQ-003`): the number of the header's next case key, and the cases
    of its Definitions of Done, each as its line."""
    found: dict[str, tuple[int, list[str]]] = {}
    for spec in spec_files():
        text = spec.read_text(encoding="utf-8")
        following = re.search(r"^\| \*\*Next case key\*\* \| D(\d{3,}) \|$", text, re.M)
        assert following, f"{spec.name}: no Next case key"
        done = re.findall(r"^\*\*Definition of Done\*\*(.+?)(?=^#|^\*\*|\Z)", text, re.M | re.S)
        cases = [line for part in done for line in part.splitlines() if line.startswith("- ")]
        found[spec.name[:7].upper()] = (int(following[1]), cases)
    return found


def case_keys(cases: list[str]) -> list[str]:
    """The key each case starts with, or "" where it has none."""
    keys = [re.match(r"- (D\d{3,})(?=:? )", case) for case in cases]
    return [key[1] if key else "" for key in keys]


# The ID of a business term or group, an extension's too (`BT-110`, `BG-25`, `BT-X-275`).
TERM = r"B[TG]-(?:X-)?\d+\b"


def table_cases() -> dict[str, set[str]]:
    """The cases over a table, "for each row", by their key (`REQ-002-D046`): the terms and groups
    the rows of their requirement's table name, in any cell."""
    found: dict[str, set[str]] = {}
    for spec in spec_files():
        text = spec.read_text(encoding="utf-8")
        for requirement in re.split(r"^(?=#{2,4} )", text, flags=re.M):
            rows = "\n".join(line for line in requirement.splitlines() if line.startswith("|"))
            for key in re.findall(r"^- (D\d{3,}).*\bfor each row\b", requirement, re.M | re.I):
                found[f"{spec.name[:7].upper()}-{key}"] = set(re.findall(TERM, rows))
    return found


def comments_of_tests() -> str:
    """The comments of the tests, each block of them as one line."""
    blocks = [
        " ".join(line.strip().lstrip("# ") for line in block.splitlines())
        for name, text in tracked_text().items()
        if "tests/" in name and name.endswith(".py")
        for block in re.findall(r"(?:^ *#.*\n)+", text, re.M)
    ]
    return "\n".join(blocks)


def test_the_adr_index_lists_every_adr_with_its_title_status_and_last_change() -> None:
    listed: dict[str, list[str]] = {}
    found = rows(ADRS / "README.md")
    for cells in found:
        assert len(cells) == 4, cells
        link, title, status, changed = cells
        match = re.fullmatch(r"\[(ADR-\d{3})\]\((.+\.md)\)", link)
        assert match, link
        listed[match[2]] = [match[1], title, status, changed]
    assert len(listed) == len(found), "an ADR listed twice"
    assert sorted(listed) == sorted(path.name for path in ADRS.glob("ADR-*.md"))
    for name, (number, title, status, changed) in listed.items():
        heading = (ADRS / name).read_text(encoding="utf-8").splitlines()[0]
        assert heading == f"# {number}: {title}", name
        assert [status, changed] == [meta(ADRS / name)[key] for key in ("Status", "Date")], name


def test_the_specs_index_lists_every_spec_with_its_title_and_status() -> None:
    listed: dict[str, list[str]] = {}
    found = rows(SPECS / "README.md")
    for cells in found:
        assert len(cells) == 4, cells
        link, title, _, status = cells
        match = re.fullmatch(r"\[(REQ-\d{3})\]\((.+\.md)\)", link)
        assert match, link
        listed[match[2]] = [match[1], title, status]
    assert len(listed) == len(found), "a spec listed twice"
    assert sorted(listed) == sorted(path.name for path in spec_files())
    for name, (number, title, status) in listed.items():
        heading = (SPECS / name).read_text(encoding="utf-8").splitlines()[0]
        assert heading == f"# {number}: {title} — Requirement Specification", name
        assert status == meta(SPECS / name)["Status"], name


def test_every_requirement_the_repository_cites_exists() -> None:
    """This app's requirement IDs, not Haflinger's (`HAFL-REQ-…`), in any tracked file."""
    defined = {
        match
        for spec in SPECS.glob("req-*.md")
        for match in re.findall(
            r"^#### (REQ-\d{3}-(?:URS|PRS)-N?F\d{3}):", spec.read_text(encoding="utf-8"), re.M
        )
    }
    cited = {
        f"{name}: {match}"
        for name, text in tracked_text().items()
        for match in re.findall(r"(?<![\w-])REQ-\d{3}-(?:URS|PRS)-N?F\d{3}\b", text)
        if match not in defined
    }
    assert defined
    assert cited == set()


def test_each_case_has_a_key_of_its_own_and_names_no_test() -> None:
    specs = specs_cases()
    assert specs
    for spec, (following, cases) in specs.items():
        keys = case_keys(cases)
        assert [case for case, key in zip(cases, keys, strict=True) if not key] == [], spec
        assert len(set(keys)) == len(keys), f"{spec}: a key given twice"
        assert max(int(key[1:]) for key in keys) < following, f"{spec}: Next case key"
        assert [case for case in cases if re.search(r"`(?:test_|Test)\w+`", case)] == [], spec


def test_every_case_key_the_repository_cites_exists() -> None:
    """Keys as they are written outside their spec (`REQ-003-D001`), in any tracked file."""
    given = {
        f"{spec}-{key}" for spec, (_, cases) in specs_cases().items() for key in case_keys(cases)
    }
    cited = {
        f"{name}: {match}"
        for name, text in tracked_text().items()
        for match in re.findall(r"(?<![\w-])REQ-\d{3}-D\d{3,}\b", text)
        if match not in given
    }
    assert cited == set()


def test_a_test_cites_each_case() -> None:
    """In a comment above it, except a case marked "(inspection)"."""
    comments = "\n".join(
        line
        for name, text in tracked_text().items()
        if "tests/" in name and name.endswith(".py")
        for line in text.splitlines()
        if re.match(r"\s*# REQ-\d{3}-D\d", line)
    )
    cited = set(re.findall(r"REQ-\d{3}-D\d{3,}\b", comments))
    uncited = [
        f"{spec}: {case}"
        for spec, (_, cases) in specs_cases().items()
        for case, key in zip(cases, case_keys(cases), strict=True)
        if not case.endswith("(inspection)") and f"{spec}-{key}" not in cited
    ]
    assert uncited == []


def test_the_tests_claim_each_term_of_a_table() -> None:
    """A test that cites a case over a table names the terms it proves (`REQ-002-D046: BT-5,
    BT-6`): together all the table's, and none it doesn't have."""
    comments = comments_of_tests()
    cases = table_cases()
    assert cases
    for key, terms in cases.items():
        assert terms, f"{key}: no table"
        claims = re.findall(rf"\b{key}\b(: {TERM}(?:, {TERM})*)?", comments)
        assert "" not in claims, f"{key}: cited without the terms it proves"
        claimed = {term for claim in claims for term in re.findall(TERM, claim)}
        assert sorted(terms - claimed) == [], f"{key}: terms no test claims"
        assert sorted(claimed - terms) == [], f"{key}: terms its table doesn't have"
