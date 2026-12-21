# ============================================================
# YOUTUBE DOWNLOADER V1.2
# VIDEOS PAGE - SEARCHABLE COMPLETED MP4 LIBRARY
# ============================================================

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


FILTERS = (
    ("all", "All"),
    ("ready", "Ready"),
    ("in_progress", "In progress"),
    ("watched", "Watched"),
    ("missing", "Missing"),
)


def _format_size(num_bytes):
    if num_bytes <= 0:
        return "0 B"
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024**2:
        return f"{num_bytes / 1024:.1f} KiB"
    if num_bytes < 1024**3:
        return f"{num_bytes / 1024**2:.1f} MiB"
    return f"{num_bytes / 1024**3:.2f} GiB"


def _format_ms(ms):
    total_seconds = max(0, int(ms or 0) // 1000)
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def _format_duration(record):
    raw = str(record.get("duration") or "").strip()
    if raw:
        return raw
    if record.get("duration_ms"):
        return _format_ms(record["duration_ms"])
    return ""


# ============================================================
# CLASS 1 - SINGLE VIDEO CARD
# ============================================================

class VideoCard(QFrame):

    """Dark card displaying one completed MP4 download."""

    def __init__(self, record, on_play, on_folder, on_copy_path):
        super().__init__()
        self.setObjectName("videoCard")

        exists = record["exists"]
        quality_label = f"{record['quality']}p" if record["quality"] else "MP4"
        duration_text = _format_duration(record)

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 14, 12)
        root.setSpacing(14)

        # 16:9 offline poster tile
        poster = QFrame()
        poster.setObjectName("videoPoster" if exists else "videoPosterMissing")
        poster.setFixedSize(128, 72)

        poster_layout = QVBoxLayout(poster)
        poster_layout.setContentsMargins(6, 5, 6, 5)
        poster_layout.setSpacing(0)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        q_badge = QLabel(quality_label)
        q_badge.setObjectName("videoPosterChip")
        top_row.addWidget(q_badge)
        top_row.addStretch()
        poster_layout.addLayout(top_row)

        icon = QLabel("▷" if exists else "!")
        icon.setObjectName("videoPosterIcon" if exists else "videoPosterIconMissing")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        poster_layout.addWidget(icon, 1)

        if duration_text:
            bottom_row = QHBoxLayout()
            bottom_row.setContentsMargins(0, 0, 0, 0)
            bottom_row.addStretch()
            d_badge = QLabel(duration_text)
            d_badge.setObjectName("videoPosterChip")
            bottom_row.addWidget(d_badge)
            poster_layout.addLayout(bottom_row)

        root.addWidget(poster)

        # Middle column: title, metadata pills, optional watch progress bar
        info_col = QVBoxLayout()
        info_col.setSpacing(6)

        title_lbl = QLabel(record["title"])
        title_lbl.setObjectName("videoCardTitle")
        title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        title_lbl.setWordWrap(True)
        title_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        info_col.addWidget(title_lbl)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)

        if record["channel"]:
            ch_lbl = QLabel(record["channel"])
            ch_lbl.setObjectName("videoCardMeta")
            ch_lbl.setTextFormat(Qt.TextFormat.PlainText)
            meta_row.addWidget(ch_lbl)

        meta_row.addWidget(self._make_pill(f"{quality_label} MP4", "videoPillQuality"))

        if exists:
            meta_row.addWidget(
                self._make_pill(_format_size(record["size_bytes"]), "videoPillMuted")
            )
        else:
            meta_row.addWidget(self._make_pill("Missing file", "videoPillErr"))

        if record["completed"]:
            meta_row.addWidget(self._make_pill("Watched", "videoPillOk"))
        elif record["position_ms"] > 0:
            meta_row.addWidget(
                self._make_pill(
                    f"Resume · {_format_ms(record['position_ms'])}",
                    "videoPillWarn",
                )
            )

        meta_row.addStretch()
        info_col.addLayout(meta_row)

        # Progress bar only when partially watched or completed
        if record["completed"] or record["position_ms"] > 0:
            pct = 100
            if not record["completed"]:
                if record["duration_ms"] > 0:
                    pct = min(
                        99,
                        max(1, round(100 * record["position_ms"] / record["duration_ms"])),
                    )
                else:
                    pct = 0
            if pct > 0:
                bar = QProgressBar()
                bar.setObjectName("videoProgress")
                bar.setTextVisible(False)
                bar.setFixedHeight(4)
                bar.setRange(0, 100)
                bar.setValue(pct)
                info_col.addWidget(bar)

        root.addLayout(info_col, 1)

        # Right column: action buttons
        actions = QHBoxLayout()
        actions.setSpacing(6)

        play_btn = QPushButton("Play")
        play_btn.setObjectName("videoPrimaryBtn")
        play_btn.setAutoDefault(False)
        play_btn.setEnabled(exists)
        play_btn.setToolTip(
            "Open in default media player" if exists else "File not found on disk"
        )
        play_btn.clicked.connect(lambda checked=False, r=record: on_play(r))
        actions.addWidget(play_btn)

        folder_btn = QPushButton("Folder")
        folder_btn.setObjectName("videoBtn")
        folder_btn.setAutoDefault(False)
        folder_btn.setToolTip("Open containing folder")
        folder_btn.clicked.connect(lambda checked=False, r=record: on_folder(r))
        actions.addWidget(folder_btn)

        copy_btn = QPushButton("Copy path")
        copy_btn.setObjectName("videoBtn")
        copy_btn.setAutoDefault(False)
        copy_btn.setToolTip(str(record["path"]) if record["path"] else "No saved file path")
        copy_btn.setEnabled(bool(record["path"]))
        copy_btn.clicked.connect(lambda checked=False, r=record: on_copy_path(r))
        actions.addWidget(copy_btn)

        root.addLayout(actions)

    @staticmethod
    def _make_pill(text, obj_name):
        pill = QLabel(text)
        pill.setObjectName(obj_name)
        pill.setTextFormat(Qt.TextFormat.PlainText)
        return pill


# ============================================================
# CLASS 2 - VIDEOS PAGE
# ============================================================

class VideosPage(QWidget):

    """Searchable card library for completed MP4 downloads."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._records = []
        self._active_filter = "all"

        self.setObjectName("videosPage")
        self.setStyleSheet("""
            QWidget#videosPage {
                background: #101118;
            }
            QLabel#videosTitle {
                color: #ffffff;
                font-size: 24px;
                font-weight: bold;
                background: transparent;
            }
            QLabel#videosSubtitle {
                color: #9e9ab8;
                font-size: 12px;
                background: transparent;
            }
            QLabel#videosError {
                color: #ff94a8;
                background: #3d1f28;
                border: 1px solid #733548;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 12px;
            }
            QLabel#videosSuccess {
                color: #7be3a9;
                background: #1c382c;
                border: 1px solid #2e6149;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 12px;
            }
            QLineEdit#videosSearch, QComboBox#videosCombo {
                background: #12131c;
                color: #eef0ff;
                border: 1px solid #39394e;
                border-radius: 8px;
                padding: 7px 10px;
                font-size: 13px;
            }
            QLineEdit#videosSearch:focus, QComboBox#videosCombo:focus {
                border-color: #9070ff;
            }
            QComboBox#videosCombo QAbstractItemView {
                background: #191b26;
                color: #eef0ff;
                border: 1px solid #39394e;
                selection-background-color: #493683;
                selection-color: #ffffff;
            }
            QPushButton#videosFilterPill {
                background: #191b26;
                color: #bec2dc;
                border: 1px solid #2e3045;
                border-radius: 14px;
                padding: 5px 12px;
                font-size: 12px;
            }
            QPushButton#videosFilterPill:hover {
                background: #232535;
                border-color: #4d4f6b;
            }
            QPushButton#videosFilterPill:checked {
                background: #493683;
                color: #ffffff;
                border-color: #9070ff;
            }
            QScrollArea#videosScroll {
                background: transparent;
                border: none;
            }
            QScrollArea#videosScroll > QWidget > QWidget,
            QWidget#videosContent {
                background: transparent;
            }
            QFrame#videoCard {
                background: #191b26;
                border: 1px solid #2e3045;
                border-radius: 10px;
            }
            QFrame#videoCard:hover {
                border-color: #493683;
            }
            QFrame#videoPoster {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:1,
                    stop:0 #23203d, stop:1 #141622
                );
                border: 1px solid #353059;
                border-radius: 8px;
            }
            QFrame#videoPosterMissing {
                background: #231920;
                border: 1px solid #59303d;
                border-radius: 8px;
            }
            QLabel#videoPosterIcon {
                color: #c8b5ff;
                font-size: 20px;
                background: transparent;
                border: none;
            }
            QLabel#videoPosterIconMissing {
                color: #ff94a8;
                font-size: 20px;
                font-weight: bold;
                background: transparent;
                border: none;
            }
            QLabel#videoPosterChip {
                color: #eef0ff;
                background: rgba(16, 17, 24, 190);
                border-radius: 4px;
                padding: 1px 5px;
                font-size: 10px;
                font-weight: bold;
            }
            QLabel#videoCardTitle {
                color: #ffffff;
                font-size: 14px;
                font-weight: bold;
                background: transparent;
                border: none;
            }
            QLabel#videoCardMeta {
                color: #9e9ab8;
                font-size: 12px;
                background: transparent;
                border: none;
            }
            QLabel#videoPillQuality {
                background: #2d244d;
                color: #c8b5ff;
                border: 1px solid #5c46a6;
                border-radius: 10px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QLabel#videoPillMuted {
                background: #252736;
                color: #c5c8e6;
                border: 1px solid #39394e;
                border-radius: 10px;
                padding: 2px 8px;
                font-size: 11px;
            }
            QLabel#videoPillOk {
                background: #1c382c;
                color: #7be3a9;
                border: 1px solid #2e6149;
                border-radius: 10px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QLabel#videoPillWarn {
                background: #3a3019;
                color: #f3c969;
                border: 1px solid #6e5826;
                border-radius: 10px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QLabel#videoPillErr {
                background: #3d1f28;
                color: #ff94a8;
                border: 1px solid #733548;
                border-radius: 10px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QProgressBar#videoProgress {
                background: #2b2d40;
                border: none;
                border-radius: 2px;
            }
            QProgressBar#videoProgress::chunk {
                background: #a48aff;
                border-radius: 2px;
            }
            QPushButton#videoBtn {
                background: #292b40;
                color: #f2f0ff;
                border: 1px solid #39394e;
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
            }
            QPushButton#videoBtn:hover {
                background: #493683;
                border-color: #9070ff;
            }
            QPushButton#videoBtn:disabled {
                background: #202230;
                color: #6f6d85;
                border-color: #2e3045;
            }
            QPushButton#videoPrimaryBtn {
                background: #493683;
                color: #ffffff;
                border: 1px solid #9070ff;
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton#videoPrimaryBtn:hover {
                background: #5c46a6;
            }
            QPushButton#videoPrimaryBtn:disabled {
                background: #252736;
                color: #7c7a94;
                border-color: #39394e;
            }
            QFrame#videoEmptyCard {
                background: #191b26;
                border: 1px dashed #39394e;
                border-radius: 10px;
            }
            QLabel#videoEmptyTitle {
                color: #eef0ff;
                font-size: 15px;
                font-weight: bold;
                background: transparent;
                border: none;
            }
            QLabel#videoEmptyHint {
                color: #9e9ab8;
                font-size: 12px;
                background: transparent;
                border: none;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        heading = QLabel("Videos")
        heading.setObjectName("videosTitle")
        self.subtitle = QLabel("0 videos")
        self.subtitle.setObjectName("videosSubtitle")

        title_col.addWidget(heading)
        title_col.addWidget(self.subtitle)
        header.addLayout(title_col, 1)

        open_dir_btn = QPushButton("Open folder")
        open_dir_btn.setObjectName("videoBtn")
        open_dir_btn.setAutoDefault(False)
        open_dir_btn.clicked.connect(self._open_videos_folder)
        header.addWidget(open_dir_btn)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("videoBtn")
        refresh_btn.setAutoDefault(False)
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)

        root.addLayout(header)

        # Status banner
        self.banner = QLabel()
        self.banner.setTextFormat(Qt.TextFormat.PlainText)
        self.banner.setWordWrap(True)
        self.banner.setVisible(False)
        root.addWidget(self.banner)

        # Search + quality + sort row
        controls = QHBoxLayout()
        controls.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("videosSearch")
        self.search_input.setPlaceholderText("Search title, channel, or filename...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._render)
        controls.addWidget(self.search_input, 1)

        self.quality_box = QComboBox()
        self.quality_box.setObjectName("videosCombo")
        self.quality_box.addItem("All qualities", None)
        self.quality_box.currentIndexChanged.connect(self._render)
        controls.addWidget(self.quality_box)

        self.sort_box = QComboBox()
        self.sort_box.setObjectName("videosCombo")
        self.sort_box.addItem("Newest first", "newest")
        self.sort_box.addItem("Oldest first", "oldest")
        self.sort_box.addItem("Title A–Z", "title")
        self.sort_box.addItem("Largest first", "size")
        self.sort_box.currentIndexChanged.connect(self._render)
        controls.addWidget(self.sort_box)

        root.addLayout(controls)

        # Filter pills row
        pills_row = QHBoxLayout()
        pills_row.setSpacing(6)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)

        for key, label in FILTERS:
            btn = QPushButton(label)
            btn.setObjectName("videosFilterPill")
            btn.setCheckable(True)
            btn.setAutoDefault(False)
            btn.setProperty("filterKey", key)
            if key == "all":
                btn.setChecked(True)
            self.filter_group.addButton(btn)
            pills_row.addWidget(btn)

        pills_row.addStretch()
        self.filter_group.buttonClicked.connect(self._on_filter_clicked)
        root.addLayout(pills_row)

        # Scrollable cards list
        self.scroll = QScrollArea()
        self.scroll.setObjectName("videosScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        content = QWidget()
        content.setObjectName("videosContent")
        self.cards_layout = QVBoxLayout(content)
        self.cards_layout.setContentsMargins(0, 2, 6, 8)
        self.cards_layout.setSpacing(10)

        self.scroll.setWidget(content)
        root.addWidget(self.scroll, 1)

        self.refresh()

    # ========================================================
    # DATA LOADING
    # ========================================================

    def _load_records(self):
        db_path = Path(self.settings.path).resolve()
        if not db_path.is_file():
            return []

        uri = db_path.as_uri() + "?mode=ro"
        records = []

        with closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as db:
            # Optional playback table lookup
            playback_map = {}
            has_playback = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='playback'"
            ).fetchone()
            if has_playback:
                for identity, pos_ms, dur_ms, completed in db.execute(
                    "SELECT identity, position_ms, duration_ms, completed FROM playback"
                ):
                    playback_map[identity] = (
                        int(pos_ms or 0),
                        int(dur_ms or 0),
                        bool(completed),
                    )

            rows = db.execute(
                "SELECT number, title, detail, data FROM downloads "
                "WHERE state = 'completed' ORDER BY number DESC"
            ).fetchall()

        for number, title, detail, raw_data in rows:
            try:
                data = json.loads(raw_data) if raw_data else {}
            except (TypeError, ValueError):
                continue

            key = data.get("key")
            if not isinstance(key, list) or len(key) < 3 or key[1] != "mp4":
                continue

            video_id = str(key[0] or "")
            quality = key[2] if isinstance(key[2], int) else None
            video_meta = data.get("video") if isinstance(data.get("video"), dict) else {}

            path_str = str(detail or "").strip()
            file_path = Path(path_str).expanduser() if path_str else None
            exists = False
            size_bytes = 0
            if file_path is not None:
                try:
                    if file_path.is_file():
                        exists = True
                        size_bytes = file_path.stat().st_size
                except OSError:
                    exists = False
                    size_bytes = 0

            playback_id = data.get("playback_id")
            identity = (
                ":".join(map(str, (playback_id, *key)))
                if playback_id
                else ""
            )
            pos_ms, dur_ms, completed = playback_map.get(identity, (0, 0, False))

            records.append({
                "number": int(number),
                "title": (title or video_meta.get("title") or "Untitled video").strip(),
                "channel": str(video_meta.get("channel") or "").strip(),
                "duration": str(video_meta.get("duration") or "").strip(),
                "video_id": video_id,
                "quality": quality,
                "folder": str(data.get("folder") or "").strip(),
                "path": str(file_path) if file_path is not None else "",
                "filename": file_path.name if file_path is not None else "",
                "exists": exists,
                "size_bytes": size_bytes,
                "position_ms": pos_ms,
                "duration_ms": dur_ms,
                "completed": completed,
            })

        return records

    def refresh(self):
        self._hide_banner()
        try:
            self._records = self._load_records()
        except (OSError, sqlite3.Error, ValueError) as error:
            self._records = []
            self._show_banner(f"Could not load videos: {error}", is_error=True)

        self._update_quality_choices()
        self._render()

    def _update_quality_choices(self):
        previous = self.quality_box.currentData()
        qualities = sorted(
            {r["quality"] for r in self._records if r["quality"] is not None},
            reverse=True,
        )

        self.quality_box.blockSignals(True)
        try:
            self.quality_box.clear()
            self.quality_box.addItem("All qualities", None)
            for q in qualities:
                self.quality_box.addItem(f"{q}p", q)
            idx = self.quality_box.findData(previous)
            self.quality_box.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.quality_box.blockSignals(False)

    # ========================================================
    # FILTERING & RENDERING
    # ========================================================

    def _on_filter_clicked(self, button):
        self._active_filter = button.property("filterKey") or "all"
        self._render()

    def _filtered_records(self):
        query = self.search_input.text().strip().lower()
        quality_filter = self.quality_box.currentData()
        sort_key = self.sort_box.currentData()

        out = []
        for rec in self._records:
            if self._active_filter == "ready" and not rec["exists"]:
                continue
            if self._active_filter == "missing" and rec["exists"]:
                continue
            if self._active_filter == "watched" and not rec["completed"]:
                continue
            if self._active_filter == "in_progress" and not (
                rec["exists"] and rec["position_ms"] > 0 and not rec["completed"]
            ):
                continue

            if quality_filter is not None and rec["quality"] != quality_filter:
                continue

            if query:
                haystack = " ".join((
                    rec["title"],
                    rec["channel"],
                    rec["video_id"],
                    rec["filename"],
                    f"{rec['quality']}p" if rec["quality"] else "",
                )).lower()
                if query not in haystack:
                    continue

            out.append(rec)

        if sort_key == "oldest":
            out.sort(key=lambda r: r["number"])
        elif sort_key == "title":
            out.sort(key=lambda r: r["title"].lower())
        elif sort_key == "size":
            out.sort(key=lambda r: r["size_bytes"], reverse=True)
        else:
            out.sort(key=lambda r: r["number"], reverse=True)

        return out

    def _clear_cards(self):
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _render(self):
        self._clear_cards()
        shown = self._filtered_records()
        total = len(self._records)
        total_bytes = sum(r["size_bytes"] for r in shown if r["exists"])

        if len(shown) == total:
            noun = "video" if total == 1 else "videos"
            self.subtitle.setText(f"{total} {noun} · {_format_size(total_bytes)}")
        else:
            self.subtitle.setText(
                f"Showing {len(shown)} of {total} videos · {_format_size(total_bytes)}"
            )

        if not shown:
            empty = QFrame()
            empty.setObjectName("videoEmptyCard")
            box = QVBoxLayout(empty)
            box.setContentsMargins(20, 28, 20, 28)
            box.setSpacing(6)

            title = QLabel(
                "No completed videos yet."
                if total == 0
                else "No videos match your filters."
            )
            title.setObjectName("videoEmptyTitle")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)

            hint = QLabel(
                "Finished MP4 downloads will appear here automatically."
                if total == 0
                else "Try clearing your search or switching back to All."
            )
            hint.setObjectName("videoEmptyHint")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

            box.addWidget(title)
            box.addWidget(hint)
            self.cards_layout.addWidget(empty)
            self.cards_layout.addStretch()
            return

        for rec in shown:
            card = VideoCard(
                rec,
                on_play=self._play_video,
                on_folder=self._open_item_folder,
                on_copy_path=self._copy_path,
            )
            self.cards_layout.addWidget(card)

        self.cards_layout.addStretch()

    # ========================================================
    # ACTIONS & BANNER
    # ========================================================

    def _show_banner(self, text, *, is_error=False):
        self.banner.setObjectName("videosError" if is_error else "videosSuccess")
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.setText(text)
        self.banner.setVisible(True)

    def _hide_banner(self):
        self.banner.setVisible(False)

    def _play_video(self, record):
        raw_path = record["path"]
        if not raw_path:
            self._show_banner("No file path saved for this video.", is_error=True)
            return
        path = Path(raw_path)
        try:
            if not path.is_file():
                self._show_banner(f"File not found: {path}", is_error=True)
                self.refresh()
                return
        except OSError as error:
            self._show_banner(f"Cannot access file: {error}", is_error=True)
            return

        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._show_banner(f"Opened {path.name}")
        else:
            self._show_banner(f"Could not open default player for {path.name}", is_error=True)

    def _open_item_folder(self, record):
        candidates = []
        if record["path"]:
            candidates.append(Path(record["path"]).parent)
        if record["folder"]:
            candidates.append(Path(record["folder"]).expanduser())
        try:
            default_dir = self.settings.get("video_directory")
            if default_dir:
                candidates.append(Path(default_dir).expanduser())
        except (OSError, sqlite3.Error, ValueError):
            pass

        for folder in candidates:
            try:
                if folder.is_dir():
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
                    return
            except OSError:
                continue

        self._show_banner("No accessible folder found for this video.", is_error=True)

    def _open_videos_folder(self):
        try:
            target = self.settings.get("video_directory")
        except (OSError, sqlite3.Error, ValueError) as error:
            self._show_banner(f"Could not read video folder: {error}", is_error=True)
            return

        if not target:
            self._show_banner("Video folder is not configured in Settings.", is_error=True)
            return

        folder = Path(target).expanduser()
        if not folder.is_dir():
            self._show_banner(f"Folder does not exist: {folder}", is_error=True)
            return

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _copy_path(self, record):
        if not record["path"]:
            return
        QApplication.clipboard().setText(record["path"])
        self._show_banner("Copied file path to clipboard.")
