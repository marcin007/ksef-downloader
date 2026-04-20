"""Main window for the KSeFDownloader desktop app.

Modern dark business UI built with PySide6. Contains:
- Top bar with environment, NIP, token, Authenticate button and connection indicator
- Controls bar with role, dates, search, action buttons
- Central invoice table
- Bottom splitter with log panel and invoice summary
"""
from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import (
    QAbstractTableModel,
    QDate,
    QModelIndex,
    QObject,
    QSortFilterProxyModel,
    Qt,
    QThread,
    Signal,
    Slot,
)
from PySide6.QtGui import QAction, QColor, QIcon, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTableView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config import SessionStore, SettingsStore, base_url_for, default_download_dir
from export import export_metadata
from ksef_client import KSeFClient
from models import (
    DIRECTION_BUY,
    DIRECTION_SELL,
    DIRECTION_UNKNOWN,
    InvoiceMetadata,
    ParsedInvoice,
)
from parser import parse_fa_xml
from preview import preview_from_xml
from ui.styles import COLORS, STYLE_SHEET
from ui.workers import AuthWorker, DownloadWorker, FetchMetadataWorker

log = logging.getLogger(__name__)


INVOICE_COLUMNS = [
    ("", 30),
    ("Direction", 80),
    ("Invoice number", 160),
    ("KSeF number", 260),
    ("Issue date", 100),
    ("Delivery date", 100),
    ("Seller name", 220),
    ("Seller NIP", 110),
    ("Buyer name", 220),
    ("Buyer NIP", 110),
    ("Gross", 110),
    ("Currency", 70),
    ("Status", 80),
]
COL_CHECK = 0
COL_DIRECTION = 1
COL_INVOICE_NO = 2
COL_KSEF = 3
COL_ISSUE = 4
COL_DELIVERY = 5
COL_SELLER_NAME = 6
COL_SELLER_NIP = 7
COL_BUYER_NAME = 8
COL_BUYER_NIP = 9
COL_GROSS = 10
COL_CURRENCY = 11
COL_STATUS = 12


class InvoiceTableModel(QAbstractTableModel):
    """Table model backed by a list of InvoiceMetadata."""

    def __init__(self, rows: Optional[List[InvoiceMetadata]] = None) -> None:
        super().__init__()
        self._rows: List[InvoiceMetadata] = list(rows or [])
        self._checked: List[bool] = [False] * len(self._rows)

    # ---- Qt API ----
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(INVOICE_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return INVOICE_COLUMNS[section][0]
        return str(section + 1)

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.NoItemFlags
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == COL_CHECK:
            base |= Qt.ItemIsUserCheckable
        return base

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        if role == Qt.CheckStateRole and col == COL_CHECK:
            return Qt.Checked if self._checked[index.row()] else Qt.Unchecked
        if role in (Qt.DisplayRole, Qt.EditRole, Qt.ToolTipRole):
            if col == COL_DIRECTION:
                return row.direction
            if col == COL_INVOICE_NO:
                return row.invoice_number
            if col == COL_KSEF:
                return row.ksef_number
            if col == COL_ISSUE:
                return row.issue_date
            if col == COL_DELIVERY:
                return row.delivery_date
            if col == COL_SELLER_NAME:
                return row.seller_name
            if col == COL_SELLER_NIP:
                return row.seller_nip
            if col == COL_BUYER_NAME:
                return row.buyer_name
            if col == COL_BUYER_NIP:
                return row.buyer_nip
            if col == COL_GROSS:
                return row.gross_amount
            if col == COL_CURRENCY:
                return row.currency
            if col == COL_STATUS:
                return row.status
        if role == Qt.ForegroundRole:
            if col == COL_DIRECTION:
                if row.direction == DIRECTION_SELL:
                    return QColor(COLORS["success"])
                if row.direction == DIRECTION_BUY:
                    return QColor(COLORS["accent"])
        if role == Qt.TextAlignmentRole and col == COL_GROSS:
            return Qt.AlignRight | Qt.AlignVCenter
        return None

    def setData(self, index: QModelIndex, value, role: int = Qt.EditRole) -> bool:
        if role == Qt.CheckStateRole and index.column() == COL_CHECK:
            self._checked[index.row()] = bool(int(value) == int(Qt.Checked))
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False

    # ---- App-level helpers ----
    def set_rows(self, rows: List[InvoiceMetadata]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self._checked = [False] * len(self._rows)
        self.endResetModel()

    def rows(self) -> List[InvoiceMetadata]:
        return self._rows

    def row_at(self, source_row: int) -> InvoiceMetadata:
        return self._rows[source_row]

    def checked_rows(self) -> List[InvoiceMetadata]:
        return [r for r, c in zip(self._rows, self._checked) if c]

    def set_all_checked(self, checked: bool) -> None:
        self._checked = [checked] * len(self._rows)
        if self._rows:
            top = self.index(0, COL_CHECK)
            bot = self.index(len(self._rows) - 1, COL_CHECK)
            self.dataChanged.emit(top, bot, [Qt.CheckStateRole])


class InvoiceFilterProxy(QSortFilterProxyModel):
    """Proxy that filters on a free-text search box."""

    def __init__(self) -> None:
        super().__init__()
        self.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self._needle = ""

    def set_search(self, text: str) -> None:
        self._needle = (text or "").strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, parent: QModelIndex) -> bool:  # noqa: N802
        if not self._needle:
            return True
        source = self.sourceModel()
        if not isinstance(source, InvoiceTableModel):
            return True
        row = source.row_at(source_row)
        return self._needle in row.search_haystack()


class MainWindow(QMainWindow):
    log_signal = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("KSeFDownloader")
        self.resize(1400, 900)
        self.setStyleSheet(STYLE_SHEET)

        self.settings_store = SettingsStore()
        self.session_store = SessionStore()
        self.settings = self.settings_store.settings

        self.client = KSeFClient(environment=self.settings.environment)
        if self.session_store.tokens.access_token:
            self.client.set_tokens(
                access=self.session_store.tokens.access_token,
                refresh=self.session_store.tokens.refresh_token,
                exp=self.session_store.tokens.access_token_exp,
            )

        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[QObject] = None
        self._xml_paths: Dict[str, Path] = {}

        self._build_ui()
        self._apply_settings_to_ui()
        self._update_conn_status()
        self.log_signal.connect(self._append_log)
        self._log("KSeFDownloader started.")
        self._log(f"Working directory: {Path.cwd()}")
        self._log(f"Settings: {self.settings_store.path}")

    # -------------------- UI construction --------------------
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("Central")
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        root.addWidget(self._build_top_bar())
        root.addWidget(self._build_controls_bar())

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self._build_invoice_table())
        splitter.addWidget(self._build_bottom_panel())
        splitter.setSizes([620, 260])
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        self.setCentralWidget(central)

        status = QStatusBar(self)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(220)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("Idle")
        status.addPermanentWidget(self.progress)
        self.setStatusBar(status)

    def _build_top_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Card")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        brand = QLabel("KSeFDownloader")
        brand.setObjectName("BrandLabel")
        layout.addWidget(brand)

        layout.addSpacing(24)

        env_label = QLabel("Environment")
        env_label.setObjectName("SectionLabel")
        self.env_combo = QComboBox()
        self.env_combo.addItems(["Test", "Production"])
        self.env_combo.currentTextChanged.connect(self._on_environment_changed)
        self._stack_pair(layout, env_label, self.env_combo, 150)

        nip_label = QLabel("Company NIP")
        nip_label.setObjectName("SectionLabel")
        self.nip_input = QLineEdit()
        self.nip_input.setPlaceholderText("10 digits, no separators")
        self.nip_input.setMaxLength(14)
        self._stack_pair(layout, nip_label, self.nip_input, 170)

        token_label = QLabel("KSeF Token")
        token_label.setObjectName("SectionLabel")
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.Password)
        self.token_input.setPlaceholderText("Paste your KSeF token")
        self._stack_pair(layout, token_label, self.token_input, 320)

        layout.addStretch(1)

        self.conn_status = QLabel("Disconnected")
        self.conn_status.setObjectName("ConnStatusDisconnected")
        layout.addWidget(self.conn_status)

        self.auth_btn = QPushButton("Authenticate")
        self.auth_btn.setProperty("role", "primary")
        self.auth_btn.clicked.connect(self._on_authenticate)
        layout.addWidget(self.auth_btn)

        self.logout_btn = QPushButton("Sign out")
        self.logout_btn.clicked.connect(self._on_sign_out)
        layout.addWidget(self.logout_btn)

        return bar

    def _build_controls_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Card")
        grid = QGridLayout(bar)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        col = 0

        role_label = QLabel("Role")
        role_label.setObjectName("SectionLabel")
        self.role_combo = QComboBox()
        self.role_combo.addItems(["All", "Seller", "Buyer"])
        grid.addWidget(role_label, 0, col)
        grid.addWidget(self.role_combo, 1, col)
        col += 1

        from_label = QLabel("Date from")
        from_label.setObjectName("SectionLabel")
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("yyyy-MM-dd")
        grid.addWidget(from_label, 0, col)
        grid.addWidget(self.date_from, 1, col)
        col += 1

        to_label = QLabel("Date to")
        to_label.setObjectName("SectionLabel")
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("yyyy-MM-dd")
        grid.addWidget(to_label, 0, col)
        grid.addWidget(self.date_to, 1, col)
        col += 1

        search_label = QLabel("Search")
        search_label.setObjectName("SectionLabel")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Invoice / KSeF / NIP / name")
        self.search_input.textChanged.connect(self._on_search_changed)
        grid.addWidget(search_label, 0, col)
        grid.addWidget(self.search_input, 1, col)
        grid.setColumnStretch(col, 1)
        col += 1

        folder_label = QLabel("Download folder")
        folder_label.setObjectName("SectionLabel")
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.download_dir_input = QLineEdit()
        self.download_dir_input.setPlaceholderText(str(default_download_dir()))
        folder_row.addWidget(self.download_dir_input)
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._on_choose_folder)
        folder_row.addWidget(browse_btn)
        folder_wrap = QWidget()
        folder_wrap.setLayout(folder_row)
        grid.addWidget(folder_label, 0, col)
        grid.addWidget(folder_wrap, 1, col)
        grid.setColumnStretch(col, 1)

        # Action buttons row (row 2)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.load_btn = QPushButton("Load invoices")
        self.load_btn.setProperty("role", "primary")
        self.load_btn.clicked.connect(self._on_load_invoices)
        actions.addWidget(self.load_btn)

        self.select_all_btn = QPushButton("Select all")
        self.select_all_btn.clicked.connect(lambda: self._set_all_checks(True))
        actions.addWidget(self.select_all_btn)

        self.unselect_all_btn = QPushButton("Unselect all")
        self.unselect_all_btn.clicked.connect(lambda: self._set_all_checks(False))
        actions.addWidget(self.unselect_all_btn)

        self.preview_btn = QPushButton("Preview selected")
        self.preview_btn.clicked.connect(self._on_preview_selected)
        actions.addWidget(self.preview_btn)

        self.download_btn = QPushButton("Download selected")
        self.download_btn.clicked.connect(lambda: self._on_download(selected_only=True))
        actions.addWidget(self.download_btn)

        self.download_all_btn = QPushButton("Download all")
        self.download_all_btn.clicked.connect(lambda: self._on_download(selected_only=False))
        actions.addWidget(self.download_all_btn)

        self.export_sel_btn = QPushButton("Export selected to Excel")
        self.export_sel_btn.clicked.connect(lambda: self._on_export(selected_only=True))
        actions.addWidget(self.export_sel_btn)

        self.export_view_btn = QPushButton("Export current view to Excel")
        self.export_view_btn.clicked.connect(lambda: self._on_export(selected_only=False))
        actions.addWidget(self.export_view_btn)

        actions.addStretch(1)

        action_wrap = QWidget()
        action_wrap.setLayout(actions)
        grid.addWidget(action_wrap, 2, 0, 1, col + 1)

        return bar

    def _build_invoice_table(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("Card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 0, 0, 0)

        self.table_model = InvoiceTableModel()
        self.proxy = InvoiceFilterProxy()
        self.proxy.setSourceModel(self.table_model)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionsMovable(True)
        header.setStretchLastSection(False)
        for i, (_name, width) in enumerate(INVOICE_COLUMNS):
            header.resizeSection(i, width)
        header.setSectionResizeMode(COL_BUYER_NAME, QHeaderView.Stretch)

        self.table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        lay.addWidget(self.table)
        return frame

    def _build_bottom_panel(self) -> QWidget:
        splitter = QSplitter(Qt.Horizontal)

        log_card = QFrame()
        log_card.setObjectName("Card")
        lay = QVBoxLayout(log_card)
        lay.setContentsMargins(10, 8, 10, 10)
        title = QLabel("Log")
        title.setObjectName("SectionLabel")
        lay.addWidget(title)
        self.log_widget = QPlainTextEdit()
        self.log_widget.setObjectName("Log")
        self.log_widget.setReadOnly(True)
        lay.addWidget(self.log_widget, 1)

        summary_card = QFrame()
        summary_card.setObjectName("Card")
        lay2 = QVBoxLayout(summary_card)
        lay2.setContentsMargins(10, 8, 10, 10)
        title2 = QLabel("Selected invoice")
        title2.setObjectName("SectionLabel")
        lay2.addWidget(title2)
        self.summary_widget = QTextEdit()
        self.summary_widget.setReadOnly(True)
        self.summary_widget.setObjectName("Log")
        self.summary_widget.setPlaceholderText("Select an invoice to see its details here.")
        lay2.addWidget(self.summary_widget, 1)

        splitter.addWidget(log_card)
        splitter.addWidget(summary_card)
        splitter.setSizes([800, 540])
        return splitter

    @staticmethod
    def _stack_pair(parent_layout: QHBoxLayout, label: QWidget, field: QWidget, width: int) -> None:
        container = QWidget()
        v = QVBoxLayout(container)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        v.addWidget(label)
        v.addWidget(field)
        container.setFixedWidth(width)
        parent_layout.addWidget(container)

    # -------------------- Settings hydration --------------------
    def _apply_settings_to_ui(self) -> None:
        self.env_combo.setCurrentText(self.settings.environment if self.settings.environment in ("Test", "Production") else "Test")
        self.nip_input.setText(self.settings.company_nip)
        self.download_dir_input.setText(self.settings.download_folder)
        self.role_combo.setCurrentText(self.settings.role)
        today = QDate.currentDate()
        default_from = today.addDays(-30)
        self.date_from.setDate(self._parse_qdate(self.settings.last_date_from, default_from))
        self.date_to.setDate(self._parse_qdate(self.settings.last_date_to, today))

    @staticmethod
    def _parse_qdate(value: str, fallback: QDate) -> QDate:
        if not value:
            return fallback
        try:
            d = date.fromisoformat(value[:10])
            return QDate(d.year, d.month, d.day)
        except Exception:
            return fallback

    def _persist_settings(self) -> None:
        self.settings_store.update(
            environment=self.env_combo.currentText(),
            company_nip=self.nip_input.text().strip(),
            download_folder=self.download_dir_input.text().strip() or str(default_download_dir()),
            last_date_from=self.date_from.date().toString("yyyy-MM-dd"),
            last_date_to=self.date_to.date().toString("yyyy-MM-dd"),
            role=self.role_combo.currentText(),
        )

    def _update_conn_status(self) -> None:
        if self.client.auth.is_authenticated():
            self.conn_status.setText(f"Connected · {self.env_combo.currentText()}")
            self.conn_status.setObjectName("ConnStatusConnected")
        else:
            self.conn_status.setText("Disconnected")
            self.conn_status.setObjectName("ConnStatusDisconnected")
        self.conn_status.style().unpolish(self.conn_status)
        self.conn_status.style().polish(self.conn_status)

    # -------------------- Event handlers --------------------
    def _on_environment_changed(self, value: str) -> None:
        if not value:
            return
        self._log(f"Environment switched to: {value} ({base_url_for(value)})")
        self.client = KSeFClient(environment=value)
        self.session_store.clear()
        self._persist_settings()
        self._update_conn_status()

    def _on_choose_folder(self) -> None:
        current = self.download_dir_input.text().strip() or str(default_download_dir())
        picked = QFileDialog.getExistingDirectory(self, "Choose download folder", current)
        if picked:
            self.download_dir_input.setText(picked)
            self._persist_settings()

    def _on_search_changed(self, text: str) -> None:
        self.proxy.set_search(text)

    def _on_selection_changed(self, *_args) -> None:
        row = self._first_selected_row()
        if row is None:
            self.summary_widget.clear()
            return
        self.summary_widget.setHtml(self._render_summary(row))

    def _render_summary(self, row: InvoiceMetadata) -> str:
        def esc(s: str) -> str:
            return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        return f"""
        <div style="font-family: 'Segoe UI', Arial, sans-serif;">
            <div style="font-size:16px; font-weight:600; margin-bottom:6px;">
                {esc(row.invoice_number) or '—'}
            </div>
            <div style="color:#8a93a6; margin-bottom:10px;">
                {esc(row.ksef_number) or '—'}
            </div>
            <div style="display:flex; gap:24px;">
              <div>
                <div style="color:#8a93a6; font-size:11px; text-transform:uppercase;">Seller</div>
                <div>{esc(row.seller_name)}</div>
                <div style="color:#8a93a6;">NIP {esc(row.seller_nip)}</div>
              </div>
              <div>
                <div style="color:#8a93a6; font-size:11px; text-transform:uppercase;">Buyer</div>
                <div>{esc(row.buyer_name)}</div>
                <div style="color:#8a93a6;">NIP {esc(row.buyer_nip)}</div>
              </div>
            </div>
            <hr style="border-color:#272d38;"/>
            <div>Direction: <b>{esc(row.direction)}</b></div>
            <div>Issue: {esc(row.issue_date)} · Delivery: {esc(row.delivery_date)}</div>
            <div>Net: {esc(row.net_amount)} · VAT: {esc(row.vat_amount)} ·
                 <b>Gross: {esc(row.gross_amount)} {esc(row.currency)}</b></div>
            <div>Status: {esc(row.status)}</div>
        </div>
        """

    def _first_selected_row(self) -> Optional[InvoiceMetadata]:
        selection = self.table.selectionModel().selectedRows()
        if not selection:
            return None
        source_idx = self.proxy.mapToSource(selection[0])
        if not source_idx.isValid():
            return None
        return self.table_model.row_at(source_idx.row())

    def _selected_source_rows(self) -> List[InvoiceMetadata]:
        rows: List[InvoiceMetadata] = []
        for idx in self.table.selectionModel().selectedRows():
            src = self.proxy.mapToSource(idx)
            if src.isValid():
                rows.append(self.table_model.row_at(src.row()))
        return rows

    def _visible_rows(self) -> List[InvoiceMetadata]:
        rows: List[InvoiceMetadata] = []
        for row in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(row, 0))
            rows.append(self.table_model.row_at(src.row()))
        return rows

    def _set_all_checks(self, value: bool) -> None:
        self.table_model.set_all_checked(value)

    # -------------------- Auth flow --------------------
    def _on_authenticate(self) -> None:
        nip = self.nip_input.text().strip()
        token = self.token_input.text().strip()
        if not nip or not token:
            self._warn("Enter company NIP and KSeF token before authenticating.")
            return
        self._persist_settings()
        env = self.env_combo.currentText()
        self.client = KSeFClient(environment=env)
        self._start_worker(
            AuthWorker(self.client, nip, token),
            status_attr="status",
            finished_slot=self._on_auth_finished,
            busy_message="Authenticating…",
            disable=[self.auth_btn, self.load_btn],
        )

    @Slot(bool, str)
    def _on_auth_finished(self, success: bool, message: str) -> None:
        self._stop_progress(message)
        self.auth_btn.setEnabled(True)
        self.load_btn.setEnabled(True)
        if success:
            self._log(message)
            self.session_store.tokens.access_token = self.client.auth.access_token
            self.session_store.tokens.refresh_token = self.client.auth.refresh_token
            self.session_store.tokens.access_token_exp = self.client.auth.access_token_exp
            self.session_store.save()
            self.token_input.clear()
        else:
            self._error(message)
        self._update_conn_status()

    def _on_sign_out(self) -> None:
        self.client.auth.access_token = ""
        self.client.auth.refresh_token = ""
        self.session_store.clear()
        self._update_conn_status()
        self._log("Signed out.")

    # -------------------- Invoices --------------------
    def _on_load_invoices(self) -> None:
        if not self.client.auth.is_authenticated():
            if self.client.auth.refresh_token:
                try:
                    self._log("Refreshing access token…")
                    self.client.refresh_access_token()
                except Exception as exc:
                    self._error(f"Refresh failed: {exc}")
                    return
            else:
                self._warn("Authenticate first.")
                return
        self._persist_settings()
        date_from = self.date_from.date().toString("yyyy-MM-dd")
        date_to = self.date_to.date().toString("yyyy-MM-dd")
        self._start_worker(
            FetchMetadataWorker(
                client=self.client,
                company_nip=self.nip_input.text().strip(),
                role=self.role_combo.currentText(),
                date_from=date_from,
                date_to=date_to,
            ),
            status_attr="status",
            finished_slot=self._on_fetch_finished,
            busy_message="Loading invoices…",
            disable=[self.load_btn],
        )

    @Slot(bool, str, list)
    def _on_fetch_finished(self, success: bool, message: str, rows: list) -> None:
        self._stop_progress(message)
        self.load_btn.setEnabled(True)
        if success:
            self._log(message)
            self.table_model.set_rows(rows)
            self.table.resizeColumnToContents(COL_CHECK)
        else:
            self._error(message)

    # -------------------- Preview --------------------
    def _on_preview_selected(self) -> None:
        rows = self._selected_source_rows() or self._checked_rows_via_model()
        if not rows:
            self._warn("Select at least one invoice to preview.")
            return
        if not self.client.auth.is_authenticated():
            self._warn("Authenticate first.")
            return
        for row in rows[:3]:  # cap to avoid opening too many tabs
            try:
                self._log(f"Previewing {row.ksef_number or row.invoice_number}")
                xml = self._ensure_xml_downloaded(row)
                path = preview_from_xml(xml, company_nip=self.nip_input.text().strip())
                self._log(f"Preview rendered: {path}")
            except Exception as exc:
                log.exception("Preview failed")
                self._error(f"Preview failed: {exc}")

    def _ensure_xml_downloaded(self, row: InvoiceMetadata) -> bytes:
        existing = self._xml_paths.get(row.ksef_number)
        if existing and existing.is_file():
            return existing.read_bytes()
        xml = self.client.download_invoice_xml(row.ksef_number)
        target = self._target_for(row)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(xml)
        self._xml_paths[row.ksef_number] = target
        return xml

    def _target_for(self, row: InvoiceMetadata) -> Path:
        month = (row.delivery_date or row.issue_date or "")[:7] or "unsorted"
        folder = Path(self.download_dir_input.text().strip() or str(default_download_dir())) / month
        safe = (row.ksef_number or row.invoice_number or "invoice").replace("/", "_").replace("\\", "_")
        return folder / f"{safe}.xml"

    def _checked_rows_via_model(self) -> List[InvoiceMetadata]:
        return self.table_model.checked_rows()

    # -------------------- Download --------------------
    def _on_download(self, selected_only: bool) -> None:
        if not self.client.auth.is_authenticated():
            self._warn("Authenticate first.")
            return
        if selected_only:
            rows = self._checked_rows_via_model() or self._selected_source_rows()
        else:
            rows = self._visible_rows()
        if not rows:
            self._warn("No invoices to download.")
            return
        out_dir = Path(self.download_dir_input.text().strip() or str(default_download_dir()))
        worker = DownloadWorker(
            client=self.client,
            rows=rows,
            download_dir=out_dir,
            company_nip=self.nip_input.text().strip(),
            skip_existing=True,
        )
        worker.progress.connect(self._on_progress)
        self._start_worker(
            worker,
            status_attr="status",
            finished_slot=self._on_download_finished,
            busy_message=f"Downloading {len(rows)} invoice(s)…",
            disable=[self.download_btn, self.download_all_btn],
        )

    @Slot(int, int)
    def _on_progress(self, done: int, total: int) -> None:
        if total <= 0:
            return
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.progress.setFormat(f"{done}/{total}")

    @Slot(bool, str, dict)
    def _on_download_finished(self, success: bool, message: str, paths: dict) -> None:
        self._stop_progress(message)
        self.download_btn.setEnabled(True)
        self.download_all_btn.setEnabled(True)
        if paths:
            for ksef_number, path in paths.items():
                self._xml_paths[ksef_number] = Path(path)
        if success:
            self._log(message)
        else:
            self._error(message)

    # -------------------- Excel export --------------------
    def _on_export(self, selected_only: bool) -> None:
        if selected_only:
            rows = self._checked_rows_via_model() or self._selected_source_rows()
        else:
            rows = self._visible_rows()
        if not rows:
            self._warn("No invoices to export.")
            return
        default_name = f"ksef_invoices_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export to Excel", default_name, "Excel files (*.xlsx)"
        )
        if not path:
            return
        parsed_lines: Dict[str, ParsedInvoice] = {}
        for row in rows:
            xml_file = self._xml_paths.get(row.ksef_number)
            if xml_file and xml_file.is_file():
                try:
                    parsed_lines[row.ksef_number] = parse_fa_xml(
                        xml_file.read_bytes(), company_nip=self.nip_input.text().strip()
                    )
                except Exception as exc:
                    log.warning("Could not parse %s: %s", xml_file, exc)
        try:
            export_metadata(
                rows,
                Path(path),
                xml_paths={k: v for k, v in self._xml_paths.items() if k in {r.ksef_number for r in rows}},
                parsed_lines=parsed_lines or None,
            )
            self._log(f"Exported {len(rows)} invoices to {path}")
        except Exception as exc:
            log.exception("Export failed")
            self._error(f"Export failed: {exc}")

    # -------------------- Worker lifecycle --------------------
    def _start_worker(
        self,
        worker: QObject,
        *,
        status_attr: str,
        finished_slot,
        busy_message: str,
        disable: Optional[List[QPushButton]] = None,
    ) -> None:
        if self._worker_thread is not None and self._worker_thread.isRunning():
            self._warn("A task is already running.")
            return
        self._worker = worker
        thread = QThread(self)
        worker.moveToThread(thread)
        status_signal = getattr(worker, status_attr, None)
        if status_signal is not None:
            status_signal.connect(self._on_worker_status)
        finished = getattr(worker, "finished")
        finished.connect(finished_slot)
        finished.connect(self._cleanup_worker)
        thread.started.connect(worker.run)
        self._worker_thread = thread
        for btn in disable or []:
            btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.setFormat(busy_message)
        self._log(busy_message)
        thread.start()

    @Slot(str)
    def _on_worker_status(self, msg: str) -> None:
        self._log(msg)

    def _cleanup_worker(self, *args, **kwargs) -> None:
        if self._worker_thread is not None:
            self._worker_thread.quit()
            self._worker_thread.wait(3000)
            self._worker_thread.deleteLater()
            self._worker_thread = None
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None

    def _stop_progress(self, text: str) -> None:
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.progress.setFormat(text[:60])

    # -------------------- Logging helpers --------------------
    def _log(self, msg: str) -> None:
        log.info(msg)
        self.log_signal.emit(msg)

    @Slot(str)
    def _append_log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_widget.appendPlainText(f"[{stamp}] {msg}")

    def _warn(self, msg: str) -> None:
        self._log("WARN: " + msg)
        QMessageBox.warning(self, "KSeFDownloader", msg)

    def _error(self, msg: str) -> None:
        self._log("ERROR: " + msg)
        QMessageBox.critical(self, "KSeFDownloader", msg)

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self._persist_settings()
        finally:
            super().closeEvent(event)
