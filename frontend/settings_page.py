# ============================================================
# YOUTUBE DOWNLOADER V1.2
# SETTINGS PAGE - CARD-BASED PREFERENCES VIEW
# ============================================================

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.settings import DEFAULTS, SPEEDS


class SettingsPage(QWidget):

    """Card-based settings editor backed by SettingsManager."""

    def __init__(self, settings, on_saved=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.on_saved = on_saved
        self._loaded = None
        self._loading = False

        self.setObjectName("settingsPage")
        self.setStyleSheet("""
            QWidget#settingsPage { background: #101118; }
            QLabel#settingsTitle {
                color: #ffffff;
                font-size: 24px;
                font-weight: bold;
                background: transparent;
            }
            QLabel#settingsSubtitle {
                color: #9e9ab8;
                font-size: 12px;
                background: transparent;
            }
            QLabel#settingsError {
                color: #ff94a8;
                background: #3d1f28;
                border: 1px solid #733548;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 12px;
            }
            QLabel#settingsSuccess {
                color: #7be3a9;
                background: #1c382c;
                border: 1px solid #2e6149;
                border-radius: 8px;
                padding: 10px 12px;
                font-size: 12px;
            }
            QScrollArea#settingsScroll { background: transparent; border: none; }
            QScrollArea#settingsScroll > QWidget > QWidget,
            QWidget#settingsContent { background: transparent; }
            QFrame#settingsCard {
                background: #191b26;
                border: 1px solid #2e3045;
                border-radius: 10px;
            }
            QFrame#settingsCard QLabel { background: transparent; border: none; }
            QLabel#settingsCardTitle {
                color: #ffffff;
                font-size: 14px;
                font-weight: bold;
            }
            QLabel#settingsCardDesc { color: #9e9ab8; font-size: 11px; }
            QLabel#settingsFieldLabel { color: #eef0ff; font-size: 13px; }
            QLabel#settingsHint { color: #9e9ab8; font-size: 11px; }
            QLabel#settingsValue {
                color: #c8b5ff;
                font-size: 12px;
                font-weight: bold;
                min-width: 38px;
            }
            QLineEdit, QComboBox, QSpinBox {
                background: #12131c;
                color: #eef0ff;
                border: 1px solid #39394e;
                border-radius: 8px;
                padding: 7px 10px;
                font-size: 13px;
            }
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #9070ff; }
            QComboBox QAbstractItemView {
                background: #191b26;
                color: #eef0ff;
                border: 1px solid #39394e;
                selection-background-color: #493683;
                selection-color: #ffffff;
            }
            QCheckBox {
                color: #eef0ff;
                font-size: 13px;
                spacing: 8px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1px solid #4d4f6b;
                background: #12131c;
            }
            QCheckBox::indicator:hover { border-color: #9070ff; }
            QCheckBox::indicator:checked {
                background: #7c5cff;
                border-color: #a48aff;
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: #333447;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: #a48aff;
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                border: 2px solid #7c5cff;
                width: 14px;
                height: 14px;
                margin: -5px 0;
                border-radius: 8px;
            }
            QPushButton#settingsBtn {
                background: #292b40;
                color: #f2f0ff;
                border: 1px solid #39394e;
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
            }
            QPushButton#settingsBtn:hover {
                background: #493683;
                border-color: #9070ff;
            }
            QPushButton#settingsBtn:disabled {
                background: #202230;
                color: #6f6d85;
                border-color: #2e3045;
            }
            QPushButton#settingsPrimaryBtn {
                background: #493683;
                color: #ffffff;
                border: 1px solid #9070ff;
                border-radius: 6px;
                padding: 7px 16px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton#settingsPrimaryBtn:hover { background: #5c46a6; }
            QPushButton#settingsPrimaryBtn:disabled {
                background: #252736;
                color: #7c7a94;
                border-color: #39394e;
            }
            QPushButton#settingsDangerBtn {
                background: #2f1c24;
                color: #ff94a8;
                border: 1px solid #733548;
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
            }
            QPushButton#settingsDangerBtn:hover {
                background: #4d2634;
                border-color: #ff94a8;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        heading = QLabel("Settings")
        heading.setObjectName("settingsTitle")
        self.subtitle = QLabel("All changes saved")
        self.subtitle.setObjectName("settingsSubtitle")

        title_col.addWidget(heading)
        title_col.addWidget(self.subtitle)
        header.addLayout(title_col, 1)

        self.reset_btn = QPushButton("Reset defaults")
        self.reset_btn.setObjectName("settingsDangerBtn")
        self.reset_btn.setAutoDefault(False)
        self.reset_btn.clicked.connect(self._reset_defaults)
        header.addWidget(self.reset_btn)

        self.revert_btn = QPushButton("Revert")
        self.revert_btn.setObjectName("settingsBtn")
        self.revert_btn.setAutoDefault(False)
        self.revert_btn.clicked.connect(lambda: self.refresh(force=True))
        header.addWidget(self.revert_btn)

        self.save_btn = QPushButton("Save changes")
        self.save_btn.setObjectName("settingsPrimaryBtn")
        self.save_btn.setAutoDefault(False)
        self.save_btn.clicked.connect(self._save)
        header.addWidget(self.save_btn)

        root.addLayout(header)

        self.banner = QLabel()
        self.banner.setTextFormat(Qt.TextFormat.PlainText)
        self.banner.setWordWrap(True)
        self.banner.setVisible(False)
        root.addWidget(self.banner)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("settingsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        content = QWidget()
        content.setObjectName("settingsContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 2, 6, 8)
        body.setSpacing(12)

        body.addWidget(self._build_downloads_card())
        body.addWidget(self._build_recovery_card())
        body.addWidget(self._build_playback_card())
        body.addWidget(self._build_appearance_card())
        body.addWidget(self._build_app_card())
        body.addStretch()

        self.scroll.setWidget(content)
        root.addWidget(self.scroll, 1)

        self._wire_dirty_signals()
        self.refresh(force=True)

    def _make_card(self, title, description=""):
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("settingsCardTitle")
        layout.addWidget(title_lbl)

        if description:
            desc_lbl = QLabel(description)
            desc_lbl.setObjectName("settingsCardDesc")
            desc_lbl.setWordWrap(True)
            layout.addWidget(desc_lbl)

        return card, layout

    def _make_field_row(self, label_text, widget, hint=""):
        wrap = QVBoxLayout()
        wrap.setSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(12)

        label = QLabel(label_text)
        label.setObjectName("settingsFieldLabel")
        label.setMinimumWidth(170)
        row.addWidget(label)
        row.addWidget(widget, 1)
        wrap.addLayout(row)

        if hint:
            hint_lbl = QLabel(hint)
            hint_lbl.setObjectName("settingsHint")
            hint_lbl.setWordWrap(True)
            wrap.addWidget(hint_lbl)

        return wrap

    def _make_folder_row(self, label_text, line_edit, default_dir):
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        line_edit.setPlaceholderText(default_dir)
        row.addWidget(line_edit, 1)

        browse_btn = QPushButton("Browse...")
        browse_btn.setObjectName("settingsBtn")
        browse_btn.setAutoDefault(False)
        browse_btn.clicked.connect(
            lambda checked=False, edit=line_edit, title=label_text: self._browse_folder(edit, title)
        )
        row.addWidget(browse_btn)

        open_btn = QPushButton("Open")
        open_btn.setObjectName("settingsBtn")
        open_btn.setAutoDefault(False)
        open_btn.clicked.connect(
            lambda checked=False, edit=line_edit: self._open_folder(edit.text())
        )
        row.addWidget(open_btn)

        return self._make_field_row(label_text, container)

    def _build_downloads_card(self):
        card, layout = self._make_card(
            "Downloads",
            "Choose how many jobs run at once and where finished files are saved.",
        )

        self.max_active_box = QComboBox()
        for count in (1, 2, 3):
            noun = "download" if count == 1 else "downloads"
            self.max_active_box.addItem(f"{count} {noun} at a time", count)
        layout.addLayout(
            self._make_field_row("Simultaneous downloads", self.max_active_box)
        )

        self.video_dir_input = QLineEdit()
        layout.addLayout(
            self._make_folder_row(
                "Video folder (MP4)",
                self.video_dir_input,
                DEFAULTS["video_directory"],
            )
        )

        self.audio_dir_input = QLineEdit()
        layout.addLayout(
            self._make_folder_row(
                "Audio folder (MP3)",
                self.audio_dir_input,
                DEFAULTS["audio_directory"],
            )
        )

        return card

    def _build_recovery_card(self):
        card, layout = self._make_card(
            "Recovery & Retries",
            "Control automatic retries after temporary network errors.",
        )

        self.auto_recovery_check = QCheckBox("Enable automatic recovery")
        layout.addWidget(self.auto_recovery_check)

        self.max_retries_spin = QSpinBox()
        self.max_retries_spin.setRange(0, 20)
        layout.addLayout(
            self._make_field_row("Maximum retries", self.max_retries_spin)
        )

        self.retry_delays_input = QLineEdit()
        self.retry_delays_input.setPlaceholderText("e.g. 5, 15, 30")
        layout.addLayout(
            self._make_field_row(
                "Retry delays (seconds)",
                self.retry_delays_input,
                "Comma-separated positive whole numbers. Supply at least one delay per retry.",
            )
        )

        return card

    def _build_playback_card(self):
        card, layout = self._make_card(
            "Playback",
            "Defaults for opening completed videos and audio tracks.",
        )

        self.player_box = QComboBox()
        self.player_box.addItem("Built-in player", "built-in")
        self.player_box.addItem("External system player", "external")
        layout.addLayout(
            self._make_field_row("Preferred player", self.player_box)
        )

        self.speed_box = QComboBox()
        for speed in SPEEDS:
            self.speed_box.addItem(f"{speed:g}x", float(speed))
        layout.addLayout(
            self._make_field_row("Playback speed", self.speed_box)
        )

        vol_wrap = QWidget()
        vol_row = QHBoxLayout(vol_wrap)
        vol_row.setContentsMargins(0, 0, 0, 0)
        vol_row.setSpacing(10)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_value = QLabel("80%")
        self.volume_value.setObjectName("settingsValue")
        self.volume_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.volume_slider.valueChanged.connect(
            lambda val: self.volume_value.setText(f"{val}%")
        )

        vol_row.addWidget(self.volume_slider, 1)
        vol_row.addWidget(self.volume_value)
        layout.addLayout(self._make_field_row("Default volume", vol_wrap))

        self.remember_pos_check = QCheckBox("Remember last playback position")
        layout.addWidget(self.remember_pos_check)

        self.muted_check = QCheckBox("Start playback muted")
        layout.addWidget(self.muted_check)

        return card

    def _build_appearance_card(self):
        card, layout = self._make_card(
            "Appearance",
            "Theme preference saved to your database.",
        )

        self.theme_box = QComboBox()
        self.theme_box.addItem("System default", "system")
        self.theme_box.addItem("Dark", "dark")
        self.theme_box.addItem("Light", "light")
        layout.addLayout(self._make_field_row("Theme", self.theme_box))

        return card

    def _build_app_card(self):
        card, layout = self._make_card(
            "Clipboard, Notifications & Startup",
            "Preferences stored in your settings database.",
        )

        self.clipboard_check = QCheckBox("Monitor clipboard for YouTube links")
        layout.addWidget(self.clipboard_check)

        self.notifications_check = QCheckBox("Show desktop notifications")
        layout.addWidget(self.notifications_check)

        self.notification_sound_check = QCheckBox("Play notification sound")
        layout.addWidget(self.notification_sound_check)

        self.start_with_os_check = QCheckBox("Start automatically when signing in")
        layout.addWidget(self.start_with_os_check)

        self.minimise_to_tray_check = QCheckBox("Minimise to system tray")
        layout.addWidget(self.minimise_to_tray_check)

        return card

    def _wire_dirty_signals(self):
        for combo in (self.max_active_box, self.player_box, self.speed_box, self.theme_box):
            combo.currentIndexChanged.connect(self._update_dirty_state)

        for edit in (self.video_dir_input, self.audio_dir_input, self.retry_delays_input):
            edit.textChanged.connect(self._update_dirty_state)

        self.max_retries_spin.valueChanged.connect(self._update_dirty_state)
        self.volume_slider.valueChanged.connect(self._update_dirty_state)

        for box in (
            self.auto_recovery_check,
            self.remember_pos_check,
            self.muted_check,
            self.clipboard_check,
            self.notifications_check,
            self.notification_sound_check,
            self.start_with_os_check,
            self.minimise_to_tray_check,
        ):
            box.toggled.connect(self._update_dirty_state)

    def _show_banner(self, text, *, is_error=False):
        self.banner.setObjectName("settingsError" if is_error else "settingsSuccess")
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.setText(text)
        self.banner.setVisible(True)

    def _hide_banner(self):
        self.banner.setVisible(False)

    def _browse_folder(self, line_edit, title):
        start = line_edit.text().strip() or str(Path.home())
        if not Path(start).is_dir():
            start = str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, f"Select {title}", start)
        if chosen:
            line_edit.setText(chosen)

    def _open_folder(self, raw_path):
        text = raw_path.strip()
        if not text:
            self._show_banner("Enter a folder path first.", is_error=True)
            return
        folder = Path(text).expanduser()
        if not folder.is_dir():
            self._show_banner(f"Folder does not exist: {folder}", is_error=True)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _parse_delays(self, text):
        cleaned = text.strip()
        if not cleaned:
            return []
        delays = []
        for part in cleaned.split(","):
            token = part.strip()
            if not token or not (token.isascii() and token.isdigit()) or int(token) <= 0:
                raise ValueError(
                    "Retry delays must be positive whole numbers separated by commas (e.g. 5, 15, 30)."
                )
            delays.append(int(token))
        return delays

    def _select_combo_data(self, combo, value):
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _apply_values(self, prefs):
        self._loading = True
        try:
            self._select_combo_data(self.max_active_box, prefs["max_active"])
            self.video_dir_input.setText(prefs["video_directory"] or "")
            self.audio_dir_input.setText(prefs["audio_directory"] or "")

            self.auto_recovery_check.setChecked(bool(prefs["auto_recovery"]))
            self.max_retries_spin.setValue(int(prefs["max_retries"]))
            self.retry_delays_input.setText(
                ", ".join(str(n) for n in prefs["retry_delays"])
            )

            self._select_combo_data(self.player_box, prefs["preferred_player"])
            self._select_combo_data(self.speed_box, float(prefs["playback_speed"]))
            self.volume_slider.setValue(int(prefs["volume"]))
            self.volume_value.setText(f"{int(prefs['volume'])}%")
            self.remember_pos_check.setChecked(bool(prefs["remember_position"]))
            self.muted_check.setChecked(bool(prefs["muted"]))

            self._select_combo_data(self.theme_box, prefs["theme"])

            self.clipboard_check.setChecked(bool(prefs["clipboard_monitoring"]))
            self.notifications_check.setChecked(bool(prefs["notifications"]))
            self.notification_sound_check.setChecked(bool(prefs["notification_sound"]))
            self.start_with_os_check.setChecked(bool(prefs["start_with_os"]))
            self.minimise_to_tray_check.setChecked(bool(prefs["minimise_to_tray"]))
        finally:
            self._loading = False

    def _raw_form_state(self):
        return {
            "max_active": self.max_active_box.currentData(),
            "video_directory": self.video_dir_input.text().strip(),
            "audio_directory": self.audio_dir_input.text().strip(),
            "auto_recovery": self.auto_recovery_check.isChecked(),
            "max_retries": self.max_retries_spin.value(),
            "retry_delays": self.retry_delays_input.text().strip(),
            "preferred_player": self.player_box.currentData(),
            "remember_position": self.remember_pos_check.isChecked(),
            "playback_speed": self.speed_box.currentData(),
            "volume": self.volume_slider.value(),
            "muted": self.muted_check.isChecked(),
            "theme": self.theme_box.currentData(),
            "clipboard_monitoring": self.clipboard_check.isChecked(),
            "notifications": self.notifications_check.isChecked(),
            "notification_sound": self.notification_sound_check.isChecked(),
            "start_with_os": self.start_with_os_check.isChecked(),
            "minimise_to_tray": self.minimise_to_tray_check.isChecked(),
        }

    def _is_dirty(self):
        if self._loaded is None:
            return False
        raw = self._raw_form_state()
        for key, value in raw.items():
            saved = self._loaded.get(key)
            if key == "retry_delays":
                expected = ", ".join(str(n) for n in (saved or []))
                if value != expected:
                    return True
            elif key in ("video_directory", "audio_directory"):
                if value != (saved or ""):
                    return True
            elif value != saved:
                return True
        return False

    def _update_dirty_state(self):
        if self._loading:
            return
        dirty = self._is_dirty()
        self.save_btn.setEnabled(dirty)
        self.revert_btn.setEnabled(dirty)
        self.subtitle.setText("Unsaved changes" if dirty else "All changes saved")

    def refresh(self, force=False):
        if not force and self._loaded is not None and self._is_dirty():
            return

        try:
            prefs = self.settings.all()
        except (OSError, sqlite3.Error, ValueError, TypeError) as error:
            self._show_banner(f"Could not load settings: {error}", is_error=True)
            return

        self._loaded = prefs
        self._apply_values(prefs)
        self._hide_banner()
        self._update_dirty_state()

        missing = [
            label
            for key, label in (
                ("video_directory", "Video folder"),
                ("audio_directory", "Audio folder"),
            )
            if not prefs.get(key)
        ]
        if missing:
            self._show_banner(
                f"Invalid saved path for {', '.join(missing)}. Choose a valid folder and save.",
                is_error=True,
            )

    def _save(self):
        if self._loaded is None:
            return

        raw = self._raw_form_state()
        try:
            delays = self._parse_delays(raw["retry_delays"])
            if raw["max_retries"] > len(delays):
                raise ValueError(
                    "Supply at least one delay in 'Retry delays' for each retry."
                )

            changes = {}
            for key, value in raw.items():
                saved = self._loaded.get(key)
                if key == "retry_delays":
                    if delays != saved:
                        changes[key] = delays
                elif key in ("video_directory", "audio_directory"):
                    if value != (saved or ""):
                        if not value:
                            raise ValueError("Choose an absolute directory path.")
                        changes[key] = value
                elif value != saved:
                    changes[key] = value

            if not changes:
                self._update_dirty_state()
                return

            self.settings.update(changes)
        except (ValueError, OSError, sqlite3.Error) as error:
            self._show_banner(f"Could not save settings: {error}", is_error=True)
            return

        self.refresh(force=True)
        self._show_banner("Settings saved.")
        if self.on_saved is not None:
            self.on_saved()

    def _reset_defaults(self):
        answer = QMessageBox.question(
            self,
            "Reset settings",
            "Restore all preferences to their defaults?\nYour download history and files will be kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self.settings.reset(confirm=True)
        except (ValueError, OSError, sqlite3.Error) as error:
            self._show_banner(f"Could not reset settings: {error}", is_error=True)
            return

        self.refresh(force=True)
        self._show_banner("Settings restored to defaults.")
        if self.on_saved is not None:
            self.on_saved()
