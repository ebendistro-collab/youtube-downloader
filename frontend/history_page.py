# ============================================================
# YOUTUBE DOWNLOADER V1.2
# HISTORY PAGE - SEARCHABLE CARD VIEW
# ============================================================

import sqlite3
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


# ============================================================
# FILTER GROUPS AND STATE BADGE STYLES
# ============================================================

FILTER_STATES = {
    "all": None,
    "completed": {"completed"},
    "active": {"downloading", "queued", "retry_wait", "paused"},
    "failed": {"failed", "interrupted"},
    "cancelled": {"cancelled", "canceled"},
}

FILTERS = (
    ("all", "All"),
    ("completed", "Completed"),
    ("active", "Active"),
    ("failed", "Failed"),
    ("cancelled", "Cancelled"),
)

# Maps raw database state -> (display label, bg, text, border)
STATE_STYLES = {
    "completed": ("Completed", "#1c382c", "#7be3a9", "#2e6149"),
    "downloading": ("Downloading", "#2d244d", "#c8b5ff", "#5c46a6"),
    "queued": ("Queued", "#26283b", "#c5c8e6", "#424666"),
    "retry_wait": ("Retry wait", "#2d244d", "#c8b5ff", "#5c46a6"),
    "paused": ("Paused", "#3a3019", "#f3c969", "#6e5826"),
    "failed": ("Failed", "#3d1f28", "#ff94a8", "#733548"),
    "interrupted": ("Interrupted", "#3d1f28", "#ff94a8", "#733548"),
    "cancelled": ("Cancelled", "#252736", "#9e9ab8", "#39394e"),
    "canceled": ("Cancelled", "#252736", "#9e9ab8", "#39394e"),
}

DEFAULT_BADGE = ("#252736", "#b6b3cc", "#39394e")


# ============================================================
# CLASS 1 - SINGLE HISTORY RECORD CARD
# ============================================================

class HistoryCard(QFrame):

    """Dark card displaying one saved download record."""

    def __init__(self, job_id, title, state, fmt):
        super().__init__()
        self.title_text = title or "Unknown title"
        self.setObjectName("historyCard")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        # Left column: title + metadata line
        text_col = QVBoxLayout()
        text_col.setSpacing(5)

        title_label = QLabel(self.title_text)
        title_label.setObjectName("historyCardTitle")
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_label.setWordWrap(True)
        text_col.addWidget(title_label)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)

        number_label = QLabel(f"#{job_id}")
        number_label.setObjectName("historyJobNumber")
        number_label.setTextFormat(Qt.TextFormat.PlainText)
        meta_row.addWidget(number_label)

        if fmt in ("mp4", "mp3"):
            fmt_label = QLabel(fmt.upper())
            fmt_label.setObjectName("historyFormatPill")
            fmt_label.setTextFormat(Qt.TextFormat.PlainText)
            meta_row.addWidget(fmt_label)

        meta_row.addStretch()
        text_col.addLayout(meta_row)

        layout.addLayout(text_col, 1)

        # Right column: state pill + copy button
        right_col = QHBoxLayout()
        right_col.setSpacing(8)

        raw_state = (state or "unknown").lower()
        if raw_state in STATE_STYLES:
            label, bg, fg, border = STATE_STYLES[raw_state]
        else:
            label = raw_state.replace("_", " ").title()
            bg, fg, border = DEFAULT_BADGE

        badge = QLabel(label)
        badge.setTextFormat(Qt.TextFormat.PlainText)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"background: {bg}; color: {fg}; border: 1px solid {border};"
            " border-radius: 10px; padding: 3px 10px;"
            " font-size: 11px; font-weight: bold;"
        )
        right_col.addWidget(badge)

        copy_btn = QPushButton("Copy")
        copy_btn.setObjectName("historyActionBtn")
        copy_btn.setToolTip("Copy video title")
        copy_btn.setAutoDefault(False)
        copy_btn.clicked.connect(
            lambda checked=False: QApplication.clipboard().setText(self.title_text)
        )
        right_col.addWidget(copy_btn)

        layout.addLayout(right_col)


# ============================================================
# CLASS 2 - HISTORY PAGE
# ============================================================

class HistoryPage(QWidget):

    """Searchable, filterable card view for download history."""

    MAX_ROWS = 200

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.records = []
        self.error_text = ""
        self.active_filter = "all"
        self._cards = []

        self.setObjectName("historyPage")
        self.setStyleSheet("""

            QWidget#historyPage {
                background: #101118;
            }

            QLabel#historyTitle {
                color: #ffffff;
                font-size: 24px;
                font-weight: bold;
                background: transparent;
            }

            QLabel#historyCount {
                color: #9e9ab8;
                font-size: 12px;
                background: transparent;
            }

            QLabel#historyError {
                color: #ff94a8;
                background: #3d1f28;
                border: 1px solid #733548;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 12px;
            }

            QLabel#historyEmpty {
                color: #9e9ab8;
                font-size: 13px;
                background: transparent;
                padding: 28px 12px;
            }

            QLineEdit#historySearch {
                background: #191b26;
                color: #eef0ff;
                border: 1px solid #39394e;
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 13px;
            }

            QLineEdit#historySearch:focus {
                border-color: #9070ff;
            }

            QComboBox#historyFormat {
                background: #191b26;
                color: #eef0ff;
                border: 1px solid #39394e;
                border-radius: 8px;
                padding: 7px 10px;
                font-size: 12px;
                min-width: 112px;
            }

            QComboBox#historyFormat QAbstractItemView {
                background: #191b26;
                color: #eef0ff;
                border: 1px solid #39394e;
                selection-background-color: #493683;
                selection-color: #ffffff;
            }

            QPushButton#historyFilterChip {
                background: #191b26;
                color: #b6b3cc;
                border: 1px solid #39394e;
                border-radius: 14px;
                padding: 5px 12px;
                font-size: 12px;
            }

            QPushButton#historyFilterChip:hover {
                background: #232535;
                color: #eef0ff;
            }

            QPushButton#historyFilterChip:checked {
                background: #493683;
                color: #ffffff;
                border-color: #9070ff;
            }

            QPushButton#historyActionBtn {
                background: #292b40;
                color: #f2f0ff;
                border: 1px solid #39394e;
                border-radius: 6px;
                padding: 5px 10px;
                font-size: 12px;
            }

            QPushButton#historyActionBtn:hover {
                background: #493683;
                border-color: #9070ff;
            }

            QScrollArea#historyScroll {
                background: transparent;
                border: none;
            }

            QScrollArea#historyScroll > QWidget > QWidget,
            QWidget#historyList {
                background: transparent;
            }

            QFrame#historyCard {
                background: #191b26;
                border: 1px solid #2e3045;
                border-radius: 10px;
            }

            QFrame#historyCard:hover {
                border-color: #5c46a6;
            }

            QFrame#historyCard QLabel {
                background: transparent;
                border: none;
            }

            QLabel#historyCardTitle {
                color: #ffffff;
                font-size: 13px;
                font-weight: bold;
            }

            QLabel#historyJobNumber {
                color: #9e9ab8;
                font-size: 11px;
            }

            QLabel#historyFormatPill {
                color: #c8b5ff;
                background: #292b40;
                border: 1px solid #39394e;
                border-radius: 6px;
                padding: 1px 7px;
                font-size: 10px;
                font-weight: bold;
            }

        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # Header row
        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        self.heading = QLabel("History")
        self.heading.setObjectName("historyTitle")
        self.count_label = QLabel()
        self.count_label.setObjectName("historyCount")

        title_col.addWidget(self.heading)
        title_col.addWidget(self.count_label)
        header_row.addLayout(title_col, 1)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("historyActionBtn")
        refresh_btn.setAutoDefault(False)
        refresh_btn.clicked.connect(self.refresh)
        header_row.addWidget(refresh_btn)

        root.addLayout(header_row)

        # Search + format selector row
        controls_row = QHBoxLayout()
        controls_row.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("historySearch")
        self.search_input.setPlaceholderText("Search by title or #job number...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._render)
        controls_row.addWidget(self.search_input, 1)

        self.format_box = QComboBox()
        self.format_box.setObjectName("historyFormat")
        self.format_box.addItem("All formats", "all")
        self.format_box.addItem("MP4 video", "mp4")
        self.format_box.addItem("MP3 audio", "mp3")
        self.format_box.currentIndexChanged.connect(self._render)
        controls_row.addWidget(self.format_box)

        root.addLayout(controls_row)

        # State filter pills row
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)

        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)

        for idx, (key, label) in enumerate(FILTERS):
            chip = QPushButton(label)
            chip.setObjectName("historyFilterChip")
            chip.setCheckable(True)
            chip.setAutoDefault(False)
            if key == "all":
                chip.setChecked(True)
            self.filter_group.addButton(chip, idx)
            filter_row.addWidget(chip)

        filter_row.addStretch()
        self.filter_group.idClicked.connect(self._on_filter_changed)
        root.addLayout(filter_row)

        # Error banner (hidden unless database read fails)
        self.error_banner = QLabel()
        self.error_banner.setObjectName("historyError")
        self.error_banner.setTextFormat(Qt.TextFormat.PlainText)
        self.error_banner.setWordWrap(True)
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        # Scrollable cards area
        self.scroll = QScrollArea()
        self.scroll.setObjectName("historyScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        self.list_container = QWidget()
        self.list_container.setObjectName("historyList")
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 2, 6, 2)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.list_container)
        root.addWidget(self.scroll, 1)

    def _on_filter_changed(self, button_id):
        self.active_filter = FILTERS[button_id][0]
        self._render()

    def _clear_filters(self):
        self.search_input.clear()
        self.format_box.setCurrentIndex(0)
        self.filter_group.button(0).setChecked(True)
        self.active_filter = "all"
        self._render()

    def refresh(self):
        self.records = []
        self.error_text = ""

        db_path = Path(self.settings.path).resolve()
        if not db_path.exists():
            self._render()
            return

        sql = (
            "SELECT number, title, state, json_extract(data, '$.key[1]') "
            "FROM downloads ORDER BY number DESC LIMIT ?"
        )
        uri = db_path.as_uri() + "?mode=ro"

        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
                for number, title, state, fmt in db.execute(sql, (self.MAX_ROWS,)):
                    self.records.append((
                        number,
                        title or "Unknown title",
                        (state or "").lower(),
                        (fmt or "").lower() if isinstance(fmt, str) else "",
                    ))
        except (OSError, sqlite3.Error) as error:
            self.error_text = str(error)

        self._render()

    def _render(self):
        # Remove previously rendered widgets (keep trailing stretch)
        for widget in self._cards:
            self.list_layout.removeWidget(widget)
            widget.deleteLater()
        self._cards.clear()

        if self.error_text:
            self.error_banner.setText(f"Could not read download history: {self.error_text}")
            self.error_banner.setVisible(True)
        else:
            self.error_banner.setVisible(False)

        query = self.search_input.text().strip().lower().lstrip("#")
        fmt_filter = self.format_box.currentData()
        allowed_states = FILTER_STATES[self.active_filter]

        shown = []
        for record in self.records:
            job_id, title, state, fmt = record
            if allowed_states is not None and state not in allowed_states:
                continue
            if fmt_filter != "all" and fmt != fmt_filter:
                continue
            if query and query not in title.lower() and query != str(job_id) and query not in str(job_id):
                continue
            shown.append(record)

        total = len(self.records)
        if total == 0:
            self.count_label.setText("No records yet")
        elif len(shown) == total:
            word = "record" if total == 1 else "records"
            self.count_label.setText(f"{total} {word}")
        else:
            self.count_label.setText(f"Showing {len(shown)} of {total} records")

        if not shown:
            empty_wrap = QWidget()
            empty_layout = QVBoxLayout(empty_wrap)
            empty_layout.setContentsMargins(0, 12, 0, 12)
            empty_layout.setSpacing(10)
            empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

            has_filter = bool(
                query or fmt_filter != "all" or self.active_filter != "all"
            )
            msg = (
                "No items match your search or filters."
                if has_filter and total > 0
                else "No download history yet."
            )
            empty_label = QLabel(msg)
            empty_label.setObjectName("historyEmpty")
            empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_layout.addWidget(empty_label)

            if has_filter and total > 0:
                clear_btn = QPushButton("Clear filters")
                clear_btn.setObjectName("historyActionBtn")
                clear_btn.setAutoDefault(False)
                clear_btn.clicked.connect(self._clear_filters)
                empty_layout.addWidget(
                    clear_btn, alignment=Qt.AlignmentFlag.AlignCenter
                )

            self.list_layout.insertWidget(0, empty_wrap)
            self._cards.append(empty_wrap)
            return

        for idx, (job_id, title, state, fmt) in enumerate(shown):
            card = HistoryCard(job_id, title, state, fmt)
            self.list_layout.insertWidget(idx, card)
            self._cards.append(card)