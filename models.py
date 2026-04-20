"""Data models shared across the KSeFDownloader app."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

DIRECTION_SELL = "SELL"
DIRECTION_BUY = "BUY"
DIRECTION_UNKNOWN = "—"

ROLE_SELLER = "Seller"
ROLE_BUYER = "Buyer"
ROLE_ALL = "All"


def role_to_subject_types(role: str) -> List[str]:
    """Map UI role to KSeF subjectType filter values.

    Seller -> Subject2 + SubjectAuthorized
    Buyer  -> Subject1 + SubjectAuthorized
    All    -> Subject1 + Subject2 + SubjectAuthorized
    """
    role_norm = (role or "").strip().lower()
    if role_norm == "seller":
        return ["Subject2", "SubjectAuthorized"]
    if role_norm == "buyer":
        return ["Subject1", "SubjectAuthorized"]
    return ["Subject1", "Subject2", "SubjectAuthorized"]


@dataclass
class InvoiceMetadata:
    """Row-level invoice metadata returned by KSeF /invoices/query/metadata."""

    ksef_number: str = ""
    invoice_number: str = ""
    issue_date: str = ""
    acquisition_date: str = ""
    invoicing_date: str = ""
    seller_name: str = ""
    seller_nip: str = ""
    buyer_name: str = ""
    buyer_nip: str = ""
    gross_amount: str = ""
    net_amount: str = ""
    vat_amount: str = ""
    currency: str = ""
    subject_type: str = ""
    invoice_type: str = ""
    status: str = ""
    direction: str = DIRECTION_UNKNOWN
    raw: dict = field(default_factory=dict)

    @property
    def delivery_date(self) -> str:
        return self.invoicing_date or self.acquisition_date or self.issue_date

    def search_haystack(self) -> str:
        return " ".join([
            self.invoice_number,
            self.ksef_number,
            self.seller_name,
            self.seller_nip,
            self.buyer_name,
            self.buyer_nip,
        ]).lower()


@dataclass
class Party:
    name: str = ""
    nip: str = ""
    address: str = ""
    country: str = ""


@dataclass
class InvoiceLine:
    no: str = ""
    name: str = ""
    quantity: str = ""
    unit: str = ""
    unit_price_net: str = ""
    net: str = ""
    vat_rate: str = ""
    vat_amount: str = ""
    gross: str = ""


@dataclass
class ParsedInvoice:
    invoice_number: str = ""
    issue_date: str = ""
    sale_date: str = ""
    currency: str = ""
    net_amount: str = ""
    vat_amount: str = ""
    gross_amount: str = ""
    payment_due_date: str = ""
    payment_method: str = ""
    bank_account: str = ""
    seller: Party = field(default_factory=Party)
    buyer: Party = field(default_factory=Party)
    lines: List[InvoiceLine] = field(default_factory=list)
    direction: str = DIRECTION_UNKNOWN
    notes: str = ""
