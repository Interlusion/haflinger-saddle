"""The mapping's refusals and the code lists' are the app's texts (REQ-001-PRS-NF004): each is
raised with a text marked for translation, its values as placeholders, and is said in English or
translated with those of its values that are texts too."""

import ast
import copy
import dataclasses
import pickle
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from haflinger import Invoice, LogisticsCharge, PrecedingInvoice

from haflinger_saddle.mapping import purchase_invoice, sales_invoice
from haflinger_saddle.mapping.errors import MappingError, Said, Text
from haflinger_saddle.texts import N_
from tests.sales_records import VAT_19, records, tax
from tests.test_purchase_invoice import PRECISIONS, invoice, scheduled, term

PACKAGE = Path(__file__).parents[1] / "haflinger_saddle"
SOURCES = [
    *sorted(path for path in (PACKAGE / "mapping").rglob("*.py") if path.name != "errors.py"),
    PACKAGE / "codes.py",
]
# Texts of the app's, in a German of the test's.
GERMAN = {
    "{0} is zero": "{0} ist null",
    "Exchange Rate": "Wechselkurs",
    "{0} can't be stated: {1}": "{0} lässt sich nicht angeben: {1}",
    "Rate": "Einzelpreis",
    "The rate {0} is too large": "Der Einzelpreis {0} ist zu groß",
}


def _german(text: str) -> str:
    return GERMAN.get(text, text)


def _texts(path: Path) -> Iterator[tuple[int, ast.expr | None]]:
    """The line and first argument of each refusal or text the file makes."""
    for node in ast.walk(ast.parse(path.read_text())):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"MappingError", "Said"}
        ):
            yield node.lineno, node.args[0] if node.args else None


def _marked(argument: ast.expr | None) -> bool:
    """Whether the argument is a text marked by `N_()`, or one of two such texts."""
    if isinstance(argument, ast.IfExp):
        return _marked(argument.body) and _marked(argument.orelse)
    return (
        isinstance(argument, ast.Call)
        and isinstance(argument.func, ast.Name)
        and argument.func.id == "N_"
        and len(argument.args) == 1
        and isinstance(argument.args[0], ast.Constant)
        and isinstance(argument.args[0].value, str)
    )


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: str(path.relative_to(PACKAGE)))
def test_each_refusal_is_a_text_marked_for_translation(path: Path) -> None:
    unmarked = [line for line, argument in _texts(path) if not _marked(argument)]
    assert unmarked == [], f"{path.relative_to(PACKAGE)}: refusals without N_() at lines {unmarked}"


def test_the_mapping_refuses_with_texts():
    assert any(True for path in SOURCES for _ in _texts(path))


def test_a_refusal_is_said_in_english_and_translated_with_its_text_values():
    zero = MappingError(N_("{0} is zero"), Text("Exchange Rate"))
    error = MappingError(N_("{0} can't be stated: {1}"), Text("Rate"), zero, field="Rate", row=2)
    assert str(error) == error.reason == "Rate can't be stated: Exchange Rate is zero"
    assert error.said(_german) == "Einzelpreis lässt sich nicht angeben: Wechselkurs ist null"
    assert (error.field, error.row) == ("Rate", 2)
    moved = error.at(term="BT-131", field="Rate", row=3)
    assert (moved.said(_german), moved.term, moved.row) == (error.said(_german), "BT-131", 3)


def test_a_value_is_shown_as_it_stands():
    # Neither translated nor read as a placeholder: a value from an e-invoice or a record.
    error = MappingError(N_("The rate {0} is too large"), "Rate {1}")
    assert error.said(_german) == "Der Einzelpreis Rate {1} ist zu groß"


def test_a_text_without_a_refusal_is_said_alike():
    said = Said(N_("{0} is zero"), Text("Exchange Rate"))
    assert str(said) == "Exchange Rate is zero"
    assert said.said(_german) == "Wechselkurs ist null"


def test_the_fields_beside_a_finding_are_translated_with_their_table():
    german = {"{0} ({1})": "{0} ({1})", "Rate": "Einzelpreis", "Net Total": "Nettosumme"}
    german |= {"Purchase Invoice Item": "Eingangsrechnungsposition"}
    german |= {"Sales Invoice Item": "Ausgangsrechnungsposition"}

    def translate(text: str) -> str:
        return german.get(text, text)

    assert purchase_invoice.term_labels(["BT-109", "BT-146"], translate) == [
        "Nettosumme",
        "Einzelpreis (Eingangsrechnungsposition)",
    ]
    assert purchase_invoice.term_labels(["BT-146"]) == ["Rate (Purchase Invoice Item)"]
    labels = sales_invoice.term_labels(records(), translate)
    assert (labels["BT-109"], labels["BT-146"]) == (
        "Nettosumme",
        "Einzelpreis (Ausgangsrechnungsposition)",
    )
    assert sales_invoice.term_labels(records())["BT-146"] == "Rate (Sales Invoice Item)"


def test_a_refusal_is_copied_and_pickled_as_made():
    # A value with braces, which the English reason holds as they stand.
    error = MappingError(N_("{0} holds no date ({1})"), Text("Posting Date"), repr("{bad}"), row=2)
    pickled = pickle.loads(pickle.dumps(error))  # noqa: S301 - the test's own bytes
    for again in (copy.copy(error), copy.deepcopy(error), pickled):
        assert (str(again), again.message, again.row) == (str(error), error.message, 2)
        assert again.said(_german) == error.said(_german)


def test_a_draft_compares_by_its_texts():
    # Its remarks, and its warning on the payment terms.
    assert to_draft_twice(invoice(preceding_invoices=(PrecedingInvoice(number="RE-1001"),)))
    terms = (term(None, date(2099, 1, 15), Decimal("100.00")),) * 2
    assert to_draft_twice(scheduled(*terms))


def to_draft_twice(stated: Invoice) -> bool:
    first, second = (purchase_invoice.to_draft(stated, PRECISIONS) for _ in range(2))
    return first == second


def test_each_way_the_payment_terms_fail_is_a_text_of_its_own():
    # A partial amount of more places than the draft keeps.
    terms = (
        term(None, date(2099, 1, 15), Decimal("178.505")),
        term(None, date(2099, 2, 15), Decimal("178.495")),
    )
    warning = purchase_invoice.to_draft(scheduled(*terms), PRECISIONS).schedule_warning
    assert warning is not None
    assert warning.text.endswith("as a partial amount can't be stored ({0}): {1}")
    assert "Payment Amount holds more than 2 decimal places (178.505)" in str(warning)


def test_a_tax_row_without_a_type_is_refused_as_empty():
    taxes = [tax(VAT_19, 19.0, 41.8) | {"charge_type": None}]
    with pytest.raises(MappingError) as refused:
        sales_invoice.to_invoice(records(invoice={"taxes": taxes}))
    assert str(refused.value) == "Type is empty: the e-invoice states VAT On Net Total only"


def test_a_logistics_charge_without_a_description_is_named_by_the_intake():
    unnamed = LogisticsCharge(
        description=None, amount=Decimal("5.00"), vat_category_code="S", vat_rate=Decimal("19")
    )
    named = dataclasses.replace(unnamed, description="Fracht")
    lines = purchase_invoice.to_draft(invoice(logistics_charges=(unnamed, named)), PRECISIONS).lines
    assert [(line.item_name, line.named and line.named.text) for line in lines[-2:]] == [
        ("Logistics charge", "Logistics charge"),
        ("Fracht", None),
    ]
