"""Parser for KSeF FA XML invoices (FA(2), FA(3), etc.).

Robust against namespace differences — uses local-name matching so the same
parser handles FA-1/FA-2/FA-3 schemas.
"""
from __future__ import annotations

import logging
import re
from typing import Iterable, List, Optional
from xml.etree import ElementTree as ET

from models import (
    DIRECTION_BUY,
    DIRECTION_SELL,
    DIRECTION_UNKNOWN,
    InvoiceLine,
    ParsedInvoice,
    Party,
)

log = logging.getLogger(__name__)


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_first(root: ET.Element, name: str) -> Optional[ET.Element]:
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


def _find_all(root: ET.Element, name: str) -> List[ET.Element]:
    return [el for el in root.iter() if _local(el.tag) == name]


def _child(element: Optional[ET.Element], name: str) -> Optional[ET.Element]:
    if element is None:
        return None
    for el in element:
        if _local(el.tag) == name:
            return el
    for el in element.iter():
        if _local(el.tag) == name:
            return el
    return None


def _text(element: Optional[ET.Element], name: Optional[str] = None) -> str:
    if element is None:
        return ""
    target = element if name is None else _child(element, name)
    if target is None:
        return ""
    return (target.text or "").strip()


def _collect_text(parent: Optional[ET.Element], *names: str) -> str:
    if parent is None:
        return ""
    parts: List[str] = []
    for name in names:
        value = _text(parent, name)
        if value:
            parts.append(value)
    return ", ".join(parts)


def parse_fa_xml(xml_bytes: bytes, company_nip: Optional[str] = None) -> ParsedInvoice:
    """Parse an FA XML into a ParsedInvoice.

    Extracts header, Podmiot1 (seller), Podmiot2 (buyer), and lines (FaWiersz).
    """
    if not xml_bytes:
        raise ValueError("Empty XML")
    # Defensive decoding: sometimes the BOM or whitespace breaks ET
    text = xml_bytes
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        text = re.sub(rb"^[^<]+", b"", text)
        root = ET.fromstring(text)

    fa = _find_first(root, "Fa") or root
    header = _parse_header(fa)
    seller = _parse_party(_find_first(root, "Podmiot1"))
    buyer = _parse_party(_find_first(root, "Podmiot2"))
    lines = _parse_lines(fa)

    header.seller = seller
    header.buyer = buyer
    header.lines = lines
    header.direction = _infer_direction(seller.nip, buyer.nip, company_nip)

    return header


def _parse_header(fa: ET.Element) -> ParsedInvoice:
    invoice = ParsedInvoice()
    invoice.invoice_number = _text(fa, "P_2")
    invoice.issue_date = _text(fa, "P_1")
    invoice.sale_date = _text(fa, "P_6") or _text(fa, "P_6M") or _text(fa, "P_6D")
    invoice.currency = _text(fa, "KodWaluty") or "PLN"
    invoice.net_amount = _text(fa, "P_13_1") or _text(fa, "P_13")
    invoice.vat_amount = _text(fa, "P_14_1") or _text(fa, "P_14")
    invoice.gross_amount = _text(fa, "P_15")
    # Payment info: Platnosc node typically contains payment method, bank acct, due date
    payment = _find_first(fa, "Platnosc")
    if payment is not None:
        invoice.payment_due_date = _text(payment, "TerminPlatnosci") or _text(payment, "Termin")
        invoice.payment_method = _text(payment, "FormaPlatnosci") or _text(payment, "Forma")
        rachunek = _child(payment, "RachunekBankowy") or _child(payment, "Rachunek")
        if rachunek is not None:
            invoice.bank_account = _text(rachunek, "NrRB") or _text(rachunek, "NumerRB") or _text(rachunek, "Numer")
    return invoice


def _parse_party(node: Optional[ET.Element]) -> Party:
    if node is None:
        return Party()
    dane = _child(node, "DaneIdentyfikacyjne") or node
    name = _text(dane, "Nazwa") or _text(dane, "ImiePierwsze") + " " + _text(dane, "Nazwisko")
    nip = _text(dane, "NIP") or _text(dane, "IdentyfikatorPodatkowy") or _text(dane, "KodKrajuNadaniaTIN")
    address_el = _child(node, "Adres") or _child(node, "AdresPodmiotu")
    address = _collect_text(
        address_el,
        "KodKraju",
        "Wojewodztwo",
        "Powiat",
        "Gmina",
        "Ulica",
        "NrDomu",
        "NrLokalu",
        "Miejscowosc",
        "KodPocztowy",
        "Poczta",
    )
    country = _text(address_el, "KodKraju") if address_el is not None else ""
    return Party(name=name.strip(), nip=nip.strip(), address=address.strip(), country=country.strip())


def _parse_lines(fa: ET.Element) -> List[InvoiceLine]:
    lines: List[InvoiceLine] = []
    for wiersz in _find_all(fa, "FaWiersz"):
        line = InvoiceLine(
            no=_text(wiersz, "NrWierszaFa"),
            name=_text(wiersz, "P_7"),
            quantity=_text(wiersz, "P_8B"),
            unit=_text(wiersz, "P_8A"),
            unit_price_net=_text(wiersz, "P_9A"),
            net=_text(wiersz, "P_11"),
            vat_rate=_text(wiersz, "P_12"),
        )
        # VAT amount not always present at line level. Try derivation.
        try:
            net = float((line.net or "0").replace(",", "."))
            rate_text = (line.vat_rate or "").replace("%", "").strip()
            if rate_text and rate_text.replace("-", "").replace(".", "").isdigit():
                rate = float(rate_text) / 100.0
                line.vat_amount = f"{net * rate:.2f}"
                line.gross = f"{net * (1.0 + rate):.2f}"
        except Exception:
            pass
        lines.append(line)
    return lines


def _infer_direction(seller_nip: str, buyer_nip: str, company_nip: Optional[str]) -> str:
    cn = (company_nip or "").strip()
    if not cn:
        return DIRECTION_UNKNOWN
    if seller_nip and seller_nip.strip() == cn:
        return DIRECTION_SELL
    if buyer_nip and buyer_nip.strip() == cn:
        return DIRECTION_BUY
    return DIRECTION_UNKNOWN
