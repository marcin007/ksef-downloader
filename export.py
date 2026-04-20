"""Excel export using openpyxl.

Exports invoice metadata (and optionally line items) to an .xlsx workbook.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from models import InvoiceMetadata, ParsedInvoice

log = logging.getLogger(__name__)


HEADER_COLUMNS: List[Tuple[str, int]] = [
    ("Direction", 12),
    ("Issue date", 14),
    ("Delivery date", 14),
    ("Invoice number", 22),
    ("KSeF number", 40),
    ("Seller name", 30),
    ("Seller NIP", 14),
    ("Buyer name", 30),
    ("Buyer NIP", 14),
    ("Currency", 10),
    ("Net", 14),
    ("VAT", 14),
    ("Gross", 14),
    ("Status", 14),
    ("Local XML path", 60),
]

LINE_COLUMNS: List[Tuple[str, int]] = [
    ("KSeF number", 40),
    ("Invoice number", 22),
    ("Line no.", 8),
    ("Description", 40),
    ("Quantity", 12),
    ("Unit", 8),
    ("Unit price net", 14),
    ("Net", 14),
    ("VAT %", 10),
    ("VAT amount", 14),
    ("Gross", 14),
]


def export_metadata(
    rows: Sequence[InvoiceMetadata],
    output_path: Path,
    xml_paths: Optional[dict[str, Path]] = None,
    parsed_lines: Optional[dict[str, ParsedInvoice]] = None,
) -> Path:
    """Write invoice metadata (and optional lines) to an XLSX file."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    xml_paths = xml_paths or {}
    parsed_lines = parsed_lines or {}

    wb = Workbook()
    ws = wb.active
    ws.title = "Invoices"
    _write_header(ws, [c[0] for c in HEADER_COLUMNS])
    for idx, row in enumerate(rows, start=2):
        xml_path = xml_paths.get(row.ksef_number, "")
        values = [
            row.direction,
            row.issue_date,
            row.delivery_date,
            row.invoice_number,
            row.ksef_number,
            row.seller_name,
            row.seller_nip,
            row.buyer_name,
            row.buyer_nip,
            row.currency,
            _num(row.net_amount),
            _num(row.vat_amount),
            _num(row.gross_amount),
            row.status,
            str(xml_path) if xml_path else "",
        ]
        for col_idx, value in enumerate(values, start=1):
            ws.cell(row=idx, column=col_idx, value=value)
    _apply_column_widths(ws, HEADER_COLUMNS)
    ws.freeze_panes = "A2"

    if parsed_lines:
        ws2 = wb.create_sheet("Lines")
        _write_header(ws2, [c[0] for c in LINE_COLUMNS])
        r = 2
        for ksef_number, parsed in parsed_lines.items():
            for line in parsed.lines:
                values = [
                    ksef_number,
                    parsed.invoice_number,
                    line.no,
                    line.name,
                    _num(line.quantity),
                    line.unit,
                    _num(line.unit_price_net),
                    _num(line.net),
                    line.vat_rate,
                    _num(line.vat_amount),
                    _num(line.gross),
                ]
                for col_idx, value in enumerate(values, start=1):
                    ws2.cell(row=r, column=col_idx, value=value)
                r += 1
        _apply_column_widths(ws2, LINE_COLUMNS)
        ws2.freeze_panes = "A2"

    wb.save(output_path)
    log.info("Wrote %d invoices to %s", len(rows), output_path)
    return output_path


def _write_header(ws, columns: Sequence[str]) -> None:
    fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    font = Font(bold=True, color="FFFFFF")
    align = Alignment(horizontal="left", vertical="center")
    for idx, name in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=idx, value=name)
        cell.fill = fill
        cell.font = font
        cell.alignment = align


def _apply_column_widths(ws, columns: Sequence[Tuple[str, int]]) -> None:
    for idx, (_name, width) in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _num(value: str):
    if value is None or value == "":
        return ""
    text = str(value).replace(" ", "").replace(",", ".")
    try:
        return float(text)
    except Exception:
        return value
