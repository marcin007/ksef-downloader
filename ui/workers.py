"""Background worker objects for long-running KSeF operations.

These are QObjects that live on a QThread so the UI never blocks.
"""
from __future__ import annotations

import logging
import traceback
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from PySide6.QtCore import QObject, Signal

from ksef_client import KSeFAuthError, KSeFClient, KSeFError
from models import InvoiceMetadata
from parser import parse_fa_xml

log = logging.getLogger(__name__)


class SignalEmitter(QObject):
    log = Signal(str)


class AuthWorker(QObject):
    status = Signal(str)
    finished = Signal(bool, str)  # success, message

    def __init__(self, client: KSeFClient, nip: str, token: str) -> None:
        super().__init__()
        self.client = client
        self.nip = nip
        self.token = token

    def run(self) -> None:
        try:
            self.client.authenticate_with_token(self.nip, self.token, status_cb=self._emit)
            self.finished.emit(True, "Authenticated successfully")
        except KSeFAuthError as e:
            log.exception("Authentication failed")
            self.finished.emit(False, f"Authentication failed: {e}")
        except KSeFError as e:
            log.exception("KSeF API error")
            self.finished.emit(False, f"KSeF error: {e}")
        except Exception as e:
            log.exception("Authentication crashed")
            self.finished.emit(False, f"Unexpected error: {e}")

    def _emit(self, msg: str) -> None:
        self.status.emit(msg)


class FetchMetadataWorker(QObject):
    status = Signal(str)
    finished = Signal(bool, str, list)  # success, message, rows

    def __init__(
        self,
        client: KSeFClient,
        company_nip: str,
        role: str,
        date_from: str,
        date_to: str,
    ) -> None:
        super().__init__()
        self.client = client
        self.company_nip = company_nip
        self.role = role
        self.date_from = date_from
        self.date_to = date_to

    def run(self) -> None:
        try:
            rows = self.client.fetch_invoice_metadata(
                company_nip=self.company_nip,
                role=self.role,
                date_from=self.date_from,
                date_to=self.date_to,
                status_cb=self._emit,
            )
            self.finished.emit(True, f"Fetched {len(rows)} invoices", rows)
        except KSeFError as e:
            log.exception("Metadata fetch failed")
            self.finished.emit(False, f"Fetch failed: {e}", [])
        except Exception as e:
            log.exception("Metadata fetch crashed")
            self.finished.emit(False, f"Unexpected error: {e}", [])

    def _emit(self, msg: str) -> None:
        self.status.emit(msg)


class DownloadWorker(QObject):
    status = Signal(str)
    progress = Signal(int, int)  # done, total
    finished = Signal(bool, str, dict)  # success, message, {ksef_number: path}

    def __init__(
        self,
        client: KSeFClient,
        rows: Sequence[InvoiceMetadata],
        download_dir: Path,
        company_nip: str = "",
        skip_existing: bool = True,
    ) -> None:
        super().__init__()
        self.client = client
        self.rows = list(rows)
        self.download_dir = Path(download_dir)
        self.company_nip = company_nip
        self.skip_existing = skip_existing
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        paths: Dict[str, Path] = {}
        errors: List[str] = []
        total = len(self.rows)
        for i, row in enumerate(self.rows):
            if self._cancel:
                self.status.emit("Cancelled")
                break
            try:
                target = self._target_path(row)
                if self.skip_existing and target.is_file() and target.stat().st_size > 0:
                    self.status.emit(f"[{i + 1}/{total}] Exists: {target.name}")
                    paths[row.ksef_number] = target
                    self.progress.emit(i + 1, total)
                    continue
                self.status.emit(f"[{i + 1}/{total}] Downloading {row.ksef_number or row.invoice_number}")
                data = self.client.download_invoice_xml(row.ksef_number)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                paths[row.ksef_number] = target
            except Exception as e:
                log.exception("Download failed for %s", row.ksef_number)
                errors.append(f"{row.ksef_number}: {e}")
                self.status.emit(f"[{i + 1}/{total}] Failed {row.ksef_number}: {e}")
            self.progress.emit(i + 1, total)
        if errors:
            self.finished.emit(
                False,
                f"Downloaded {len(paths)}/{total}; {len(errors)} errors",
                paths,
            )
        else:
            self.finished.emit(True, f"Downloaded {len(paths)} invoices", paths)

    def _target_path(self, row: InvoiceMetadata) -> Path:
        month = (row.delivery_date or row.issue_date or "")[:7] or "unsorted"
        folder = self.download_dir / month
        safe = _safe_name(row.ksef_number or row.invoice_number or "invoice")
        return folder / f"{safe}.xml"


def _safe_name(value: str) -> str:
    out = []
    for ch in value:
        if ch.isalnum() or ch in ("-", "_", "."):
            out.append(ch)
        else:
            out.append("_")
    return ("".join(out).strip("._") or "invoice")[:120]
