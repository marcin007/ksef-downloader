"""Render parsed FA invoices to HTML and open in the default browser."""
from __future__ import annotations

import logging
import os
import tempfile
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from models import ParsedInvoice
from parser import parse_fa_xml

log = logging.getLogger(__name__)


def _templates_dir() -> Path:
    base = Path(__file__).resolve().parent
    return base / "templates"


def _jinja_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(_templates_dir())),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return env


def render_invoice_html(invoice: ParsedInvoice) -> str:
    env = _jinja_env()
    tpl = env.get_template("invoice_preview.html")
    return tpl.render(
        invoice=invoice,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


def preview_from_xml(
    xml_bytes: bytes,
    company_nip: Optional[str] = None,
    save_to: Optional[Path] = None,
) -> Path:
    """Parse XML, render HTML, save to a file, and open it in the default browser.

    Returns the path to the generated HTML file.
    """
    invoice = parse_fa_xml(xml_bytes, company_nip=company_nip)
    html = render_invoice_html(invoice)
    if save_to is None:
        tmp = Path(tempfile.gettempdir()) / "KSeFDownloader"
        tmp.mkdir(parents=True, exist_ok=True)
        file_name = _safe_filename(invoice.invoice_number or "invoice") + ".html"
        save_to = tmp / file_name
    save_to.parent.mkdir(parents=True, exist_ok=True)
    save_to.write_text(html, encoding="utf-8")
    try:
        webbrowser.open(save_to.resolve().as_uri())
    except Exception:
        log.exception("Failed to open preview in browser")
    return save_to


def _safe_filename(value: str) -> str:
    keep = []
    for ch in value:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        else:
            keep.append("_")
    name = "".join(keep).strip("._") or "invoice"
    return name[:120]
