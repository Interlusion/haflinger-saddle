"""Received files for the intake's tests: a supplier's UBL invoice, from a German seller with
placeholders only, of one line of 300.00 EUR at 19 % and what a test asks for beside it; and a
PDF that holds no e-invoice."""

import base64
import io
import struct
import zlib
from decimal import Decimal
from xml.sax.saxutils import quoteattr

from pypdf import PdfWriter

_INVOICE = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
    xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
    xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:CustomizationID>urn:cen.eu:en16931:2017</cbc:CustomizationID>
  <cbc:ID>{number}</cbc:ID>
  <cbc:IssueDate>{issued}</cbc:IssueDate>{due_date}
  <cbc:InvoiceTypeCode>{type_code}</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>{currency}</cbc:DocumentCurrencyCode>{tax_currency}
  <cbc:BuyerReference>Einkauf</cbc:BuyerReference>{period}{corrects}{held}
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PostalAddress>{street}{city}
        <cbc:PostalZone>10115</cbc:PostalZone>
        <cac:Country><cbc:IdentificationCode>{country}</cbc:IdentificationCode></cac:Country>
      </cac:PostalAddress>
{seller_tax}
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>{seller}</cbc:RegistrationName>
      </cac:PartyLegalEntity>
    </cac:Party>
  </cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty>
    <cac:Party>
      <cac:PostalAddress>
        <cbc:StreetName>Musterstraße 1</cbc:StreetName>
        <cbc:CityName>Hamburg</cbc:CityName>
        <cbc:PostalZone>20095</cbc:PostalZone>
        <cac:Country><cbc:IdentificationCode>DE</cbc:IdentificationCode></cac:Country>
      </cac:PostalAddress>{buyer_tax}
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>{buyer}</cbc:RegistrationName>
      </cac:PartyLegalEntity>
    </cac:Party>
  </cac:AccountingCustomerParty>{payee}
  <cac:PaymentMeans>
    <cbc:PaymentMeansCode>{means}</cbc:PaymentMeansCode>
    <cac:PayeeFinancialAccount><cbc:ID>{iban}</cbc:ID></cac:PayeeFinancialAccount>
  </cac:PaymentMeans>
  <cac:PaymentTerms><cbc:Note>{terms}</cbc:Note></cac:PaymentTerms>{dropped}\
{charge}
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="EUR">57.00</cbc:TaxAmount>
    <cac:TaxSubtotal>
      <cbc:TaxableAmount currencyID="EUR">300.00</cbc:TaxableAmount>
      <cbc:TaxAmount currencyID="EUR">57.00</cbc:TaxAmount>
      <cac:TaxCategory>
        <cbc:ID>{category}</cbc:ID>
        <cbc:Percent>{rate}</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:TaxCategory>
    </cac:TaxSubtotal>{extra_subtotal}
  </cac:TaxTotal>{tax_in_tax_currency}
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="EUR">300.00</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="EUR">300.00</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="EUR">357.00</cbc:TaxInclusiveAmount>
    <cbc:PrepaidAmount currencyID="EUR">{prepaid}</cbc:PrepaidAmount>
    <cbc:PayableAmount currencyID="EUR">{payable}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:InvoiceLine>
    <cbc:ID>1</cbc:ID>
    <cbc:InvoicedQuantity unitCode={unit_code}>{quantity}</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">{line_amount}</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Name>Sattelpflege</cbc:Name>{buyer_item}
      <cac:SellersItemIdentification><cbc:ID>{part_no}</cbc:ID></cac:SellersItemIdentification>{gtin}
      <cac:ClassifiedTaxCategory>
        <cbc:ID>{category}</cbc:ID>
        <cbc:Percent>{rate}</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:ClassifiedTaxCategory>
    </cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="EUR">{price}</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>{extra_line}
</Invoice>
"""

_PERIOD = """
  <cac:InvoicePeriod>
    <cbc:StartDate>2026-10-01</cbc:StartDate>
    <cbc:EndDate>2026-10-31</cbc:EndDate>
  </cac:InvoicePeriod>"""

# A second BT-20, which Haflinger leaves out with a `HAFL-DROPPED` finding.
_DROPPED = """
  <cac:PaymentTerms><cbc:Note>Zweite Bedingung</cbc:Note></cac:PaymentTerms>"""


_TAX_SCHEME = """
      <cac:PartyTaxScheme>
        <cbc:CompanyID>{id}</cbc:CompanyID>
        <cac:TaxScheme><cbc:ID>{scheme}</cbc:ID></cac:TaxScheme>
      </cac:PartyTaxScheme>"""

_PAYEE = """
  <cac:PayeeParty>
    <cac:PartyName><cbc:Name>{name}</cbc:Name></cac:PartyName>
  </cac:PayeeParty>"""

_CORRECTS = """
  <cac:BillingReference>
    <cac:InvoiceDocumentReference><cbc:ID>{number}</cbc:ID></cac:InvoiceDocumentReference>
  </cac:BillingReference>"""

_CHARGE = """
  <cac:AllowanceCharge>
    <cbc:ChargeIndicator>true</cbc:ChargeIndicator>
    <cbc:AllowanceChargeReasonCode>FC</cbc:AllowanceChargeReasonCode>
    <cbc:AllowanceChargeReason>{reason}</cbc:AllowanceChargeReason>
    <cbc:Amount currencyID="EUR">{amount}</cbc:Amount>
    <cac:TaxCategory>
      <cbc:ID>S</cbc:ID>
      <cbc:Percent>{rate}</cbc:Percent>
      <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
    </cac:TaxCategory>
  </cac:AllowanceCharge>"""

_EXTRA_SUBTOTAL = """
    <cac:TaxSubtotal>
      <cbc:TaxableAmount currencyID="EUR">{amount}</cbc:TaxableAmount>
      <cbc:TaxAmount currencyID="EUR">0.00</cbc:TaxAmount>
      <cac:TaxCategory>
        <cbc:ID>{category}</cbc:ID>
        <cbc:Percent>{rate}</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:TaxCategory>
    </cac:TaxSubtotal>"""

_EXTRA_LINE = """
  <cac:InvoiceLine>
    <cbc:ID>2</cbc:ID>
    <cbc:InvoicedQuantity unitCode="H87">1</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">{amount}</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Name>Lederfett</cbc:Name>
      <cac:ClassifiedTaxCategory>
        <cbc:ID>{category}</cbc:ID>
        <cbc:Percent>{rate}</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:ClassifiedTaxCategory>
    </cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="EUR">{amount}</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>"""

_HELD = """
  <cac:AdditionalDocumentReference>
    <cbc:ID>{reference}</cbc:ID>
    <cac:Attachment>
      <cbc:EmbeddedDocumentBinaryObject mimeCode={mime_code} filename={file_name}>{content}\
</cbc:EmbeddedDocumentBinaryObject>
    </cac:Attachment>
  </cac:AdditionalDocumentReference>"""


def ubl_invoice(
    *,
    number: str = "UBL-2026-001",
    seller: str = "Example Lieferant GmbH",
    period: bool = False,
    prepaid: str = "0.00",
    dropped: bool = False,
    held: tuple[tuple[str, str, bytes], ...] = (),
    seller_vat: str | None = "DE123456789",
    seller_tax_number: str | None = None,
    seller_city: str | None = "Berlin",
    seller_street: str | None = "Lieferweg 1",
    seller_country: str = "DE",
    buyer: str = "Example GmbH",
    buyer_vat: str | None = None,
    iban: str = "DE79000000001234567890",
    payee: str | None = None,
    due_date: str | None = "2026-12-02",
    type_code: str = "380",
    corrects: str | None = None,
    charge: tuple[str, str] | None = None,
    quantity: str = "3",
    price: str = "100.00",
    line_amount: str = "300.00",
    unit_code: str = "H87",
    currency: str = "EUR",
    part_no: str = "SP-1",
    buyer_item_id: str | None = None,
    gtin: str | None = None,
    vat: tuple[str, str] = ("S", "19"),
    extra_line: tuple[str, str, str] | None = None,
    charge_rate: str = "19",
    tax_currency: tuple[str, str] | None = None,
    means: str = "58",
    issued: str = "2026-11-02",
    terms: str = "Zahlbar innerhalb von 30 Tagen",
) -> bytes:
    """The invoice of `seller`, as XML text, numbered `number`, with a delivery period (BG-14) where
    `period`, `prepaid` paid already (BT-113), a second BT-20 that Haflinger drops where `dropped`,
    and the files it holds (BT-125), each a name, a media type and a content; the seller's VAT
    identifier (BT-31), tax number (BT-32), street (BT-35), city (BT-37) and country (BT-40), the
    buyer's name (BT-44) and VAT identifier (BT-48), the account to pay to (BT-84) and a payee
    (BG-10) as given; its due date (BT-9), type code (BT-3), the invoice it corrects (BT-25), a
    document charge (BG-21) as a reason and an amount, and its line's quantity, net price and net
    amount, its unit code (BT-130) and the invoice's currency (BT-5); its line's supplier's part
    number (BT-155), the buyer's item identifier (BT-156), a GTIN (BT-157), its line's and its VAT
    group's category and rate (BT-151, BT-152), a second line as a category, rate and amount, with a
    VAT group of its own, and the charge's rate (BT-103), as given, whatever its totals and amounts
    say; with `tax_currency`, a currency and the VAT in it, the VAT accounting currency (BT-6) and
    the VAT total in it (BT-111); its payment means code (BT-81); its date (BT-2), and its payment
    terms (BT-20), in which `\n` is a line feed."""
    payable = Decimal("357.00") - Decimal(prepaid)
    seller_tax = "".join(
        _TAX_SCHEME.format(id=value, scheme=scheme)
        for value, scheme in ((seller_vat, "VAT"), (seller_tax_number, "FC"))
        if value
    )
    text = _INVOICE.format(
        number=number,
        seller=seller,
        seller_tax=seller_tax,
        street=(
            f"\n        <cbc:StreetName>{seller_street}</cbc:StreetName>" if seller_street else ""
        ),
        city=f"\n        <cbc:CityName>{seller_city}</cbc:CityName>" if seller_city else "",
        country=seller_country,
        buyer=buyer,
        buyer_tax=_TAX_SCHEME.format(id=buyer_vat, scheme="VAT") if buyer_vat else "",
        iban=iban,
        payee=_PAYEE.format(name=payee) if payee else "",
        due_date=f"\n  <cbc:DueDate>{due_date}</cbc:DueDate>" if due_date else "",
        issued=issued,
        terms=terms.replace("\n", "&#10;"),
        type_code=type_code,
        corrects=_CORRECTS.format(number=corrects) if corrects else "",
        means=means,
        tax_currency=(
            f"\n  <cbc:TaxCurrencyCode>{tax_currency[0]}</cbc:TaxCurrencyCode>"
            if tax_currency
            else ""
        ),
        tax_in_tax_currency=(
            f'\n  <cac:TaxTotal><cbc:TaxAmount currencyID="@TAX@">{tax_currency[1]}'
            "</cbc:TaxAmount></cac:TaxTotal>"
            if tax_currency
            else ""
        ),
        charge=_CHARGE.format(reason=charge[0], amount=charge[1], rate=charge_rate)
        if charge
        else "",
        quantity=quantity,
        price=price,
        line_amount=line_amount,
        unit_code=quoteattr(unit_code),
        currency=currency,
        part_no=part_no,
        buyer_item=(
            f"\n      <cac:BuyersItemIdentification><cbc:ID>{buyer_item_id}</cbc:ID>"
            "</cac:BuyersItemIdentification>"
            if buyer_item_id
            else ""
        ),
        gtin=(
            f'\n      <cac:StandardItemIdentification><cbc:ID schemeID="0160">{gtin}</cbc:ID>'
            "</cac:StandardItemIdentification>"
            if gtin
            else ""
        ),
        category=vat[0],
        rate=vat[1],
        extra_subtotal=(
            _EXTRA_SUBTOTAL.format(category=extra_line[0], rate=extra_line[1], amount=extra_line[2])
            if extra_line
            else ""
        ),
        extra_line=(
            _EXTRA_LINE.format(category=extra_line[0], rate=extra_line[1], amount=extra_line[2])
            if extra_line
            else ""
        ),
        period=_PERIOD if period else "",
        held="".join(
            _HELD.format(
                reference=f"ANLAGE-{n}",
                file_name=quoteattr(file_name),
                mime_code=quoteattr(mime_code),
                content=base64.b64encode(content).decode(),
            )
            for n, (file_name, mime_code, content) in enumerate(held, start=1)
        ),
        prepaid=prepaid,
        payable=payable,
        dropped=_DROPPED if dropped else "",
    )
    # Every amount in the invoice's currency, and BT-111 in the VAT accounting currency.
    text = text.replace('currencyID="EUR"', f'currencyID="{currency}"')
    if tax_currency:
        text = text.replace('currencyID="@TAX@"', f'currencyID="{tax_currency[0]}"')
    return text.encode()


def plain_png() -> bytes:
    """A PNG of one white pixel."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\0\xff")
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


def plain_pdf(
    padding: int = 0,
    attachment: tuple[str, bytes] | None = None,
    *,
    script: bool = False,
    compressed: bool = False,
) -> bytes:
    """A PDF of one blank page that holds no e-invoice, made `padding` bytes larger by a file
    attached to it that isn't one; or holding `attachment`, a file's name and content, Flate
    compressed where `compressed`, as a ZUGFeRD PDF holds its XML; with JavaScript where
    `script`."""
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    if padding:
        writer.add_attachment("anlage.bin", b"\0" * padding)
    if attachment:
        writer.add_attachment(*attachment)
        if compressed:
            # pypdf stores an attachment as it is; its stream is replaced by a compressed one.
            names = writer._root_object["/Names"]["/EmbeddedFiles"]["/Names"]
            stream = names[-1].get_object()["/EF"].raw_get("/F")
            writer._replace_object(stream, stream.get_object().flate_encode())
    if script:
        writer.add_js("app.alert('Example');")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()
