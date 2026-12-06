"""Received files for the intake's tests: a supplier's UBL invoice, from a German seller with
placeholders only, of one line of 300.00 EUR at 19 % and what a test asks for beside it; and a
PDF that holds no e-invoice."""

import base64
import io
from decimal import Decimal
from xml.sax.saxutils import quoteattr

from pypdf import PdfWriter

_INVOICE = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
    xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
    xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:CustomizationID>urn:cen.eu:en16931:2017</cbc:CustomizationID>
  <cbc:ID>{number}</cbc:ID>
  <cbc:IssueDate>2026-11-02</cbc:IssueDate>
  <cbc:DueDate>2026-12-02</cbc:DueDate>
  <cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
  <cbc:BuyerReference>Einkauf</cbc:BuyerReference>{period}{held}
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PostalAddress>
        <cbc:StreetName>Lieferweg 1</cbc:StreetName>{city}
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
    <cbc:PaymentMeansCode>58</cbc:PaymentMeansCode>
    <cac:PayeeFinancialAccount><cbc:ID>{iban}</cbc:ID></cac:PayeeFinancialAccount>
  </cac:PaymentMeans>
  <cac:PaymentTerms><cbc:Note>Zahlbar innerhalb von 30 Tagen</cbc:Note></cac:PaymentTerms>{dropped}
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="EUR">57.00</cbc:TaxAmount>
    <cac:TaxSubtotal>
      <cbc:TaxableAmount currencyID="EUR">300.00</cbc:TaxableAmount>
      <cbc:TaxAmount currencyID="EUR">57.00</cbc:TaxAmount>
      <cac:TaxCategory>
        <cbc:ID>S</cbc:ID>
        <cbc:Percent>19</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:TaxCategory>
    </cac:TaxSubtotal>
  </cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="EUR">300.00</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="EUR">300.00</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="EUR">357.00</cbc:TaxInclusiveAmount>
    <cbc:PrepaidAmount currencyID="EUR">{prepaid}</cbc:PrepaidAmount>
    <cbc:PayableAmount currencyID="EUR">{payable}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:InvoiceLine>
    <cbc:ID>1</cbc:ID>
    <cbc:InvoicedQuantity unitCode="H87">3</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">300.00</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Name>Sattelpflege</cbc:Name>
      <cac:ClassifiedTaxCategory>
        <cbc:ID>S</cbc:ID>
        <cbc:Percent>19</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:ClassifiedTaxCategory>
    </cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="EUR">100.00</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>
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
    seller_country: str = "DE",
    buyer: str = "Example GmbH",
    buyer_vat: str | None = None,
    iban: str = "DE79000000001234567890",
    payee: str | None = None,
) -> bytes:
    """The invoice of `seller`, as XML text, numbered `number`, with a delivery period (BG-14)
    where `period`, `prepaid` paid already (BT-113), a second BT-20 that Haflinger drops where
    `dropped`, and the files it holds (BT-125), each a name, a media type and a content; the
    seller's VAT identifier (BT-31), tax number (BT-32), city (BT-37) and country (BT-40), the
    buyer's name
    (BT-44) and VAT identifier (BT-48), the account to pay to (BT-84) and a payee (BG-10) as
    given."""
    payable = Decimal("357.00") - Decimal(prepaid)
    seller_tax = "".join(
        _TAX_SCHEME.format(id=value, scheme=scheme)
        for value, scheme in ((seller_vat, "VAT"), (seller_tax_number, "FC"))
        if value
    )
    return _INVOICE.format(
        number=number,
        seller=seller,
        seller_tax=seller_tax,
        city=f"\n        <cbc:CityName>{seller_city}</cbc:CityName>" if seller_city else "",
        country=seller_country,
        buyer=buyer,
        buyer_tax=_TAX_SCHEME.format(id=buyer_vat, scheme="VAT") if buyer_vat else "",
        iban=iban,
        payee=_PAYEE.format(name=payee) if payee else "",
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
    ).encode()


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
