# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 9.2 - SIDEBAR AND NAVIGATION
# ============================================================

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QLabel,
    QPushButton,
    QButtonGroup,
    QHBoxLayout,
    QVBoxLayout,
    QStackedWidget,
    QListWidget,
    QProgressBar,
)

from config.settings import SettingsManager
from frontend.history_page import HistoryPage
from frontend.settings_page import SettingsPage
from frontend.videos_page import VideosPage


class Navigation(QWidget):

    names = ("Downloads", "History", "Videos", "Audio", "Settings")
    icons = ("↓", "↺", "▷", "♫", "⚙")

    def __init__(self, downloads_layout):
        super().__init__()

        self.settings = SettingsManager()

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self.bar = QFrame()
        self.bar.setObjectName("sidebar")
        self.bar.setMinimumWidth(62)
        row.addWidget(self.bar, 1)

        menu = QVBoxLayout(self.bar)
        self.brand = QLabel("YouTube\nDownloader v1.2")
        menu.addWidget(self.brand)
        menu.addSpacing(16)

        self.group = QButtonGroup(self)
        for i, name in enumerate(self.names):
            if name == "Settings":
                menu.addStretch()
            button = QPushButton(name)
            button.setCheckable(True)
            button.setToolTip(name)
            button.setAccessibleName(name)
            self.group.addButton(button, i)
            menu.addWidget(button)

        self.space = QLabel()
        self.meter = QProgressBar()
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(6)
        menu.addWidget(self.space)
        menu.addWidget(self.meter)

        self.stack = QStackedWidget()
        row.addWidget(self.stack, 2)

        # Downloads (stack index 0)
        downloads = QWidget()
        downloads.setLayout(downloads_layout)
        self.stack.addWidget(downloads)

        # Audio list (stack index 1)
        details = QWidget()
        column = QVBoxLayout(details)
        self.heading = QLabel()
        self.heading.setObjectName("title")
        self.items = QListWidget()
        self.items.setWordWrap(True)
        column.addWidget(self.heading)
        column.addWidget(self.items)
        self.stack.addWidget(details)

        # History (stack index 2)
        self.history_page = HistoryPage(self.settings)
        self.stack.addWidget(self.history_page)

        # Settings (stack index 3)
        self.settings_page = SettingsPage(
            self.settings,
            on_saved=self.update_space,
        )
        self.stack.addWidget(self.settings_page)

        # Videos (stack index 4)
        self.videos_page = VideosPage(self.settings)
        self.stack.addWidget(self.videos_page)

        self.bar.setStyleSheet("""
            #sidebar { background: #171821; }
            QLabel { color: #cbc5ef; padding: 6px; }
            QPushButton {
                background: transparent;
                color: #bec2dc;
                text-align: left;
                padding: 10px;
                border: none;
            }
            QPushButton:hover { background: #232535; }
            QPushButton:checked { background: #342950; color: #c8b5ff; }
            QProgressBar { background: #333447; border: none; }
            QProgressBar::chunk { background: #a48aff; }
        """)

        self.items.setStyleSheet("""
            QListWidget {
                background: #191b26;
                color: #eef0ff;
                border: none;
            }
            QListWidget::item { padding: 12px; }
        """)

        self.group.idClicked.connect(self.navigate)
        self.group.button(0).setChecked(True)
        self.navigate(0)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_space)
        self.timer.start(30000)

    def navigate(self, index):
        if index == 0:
            self.stack.setCurrentIndex(0)
            self.update_space()
            return

        if index == 1:
            self.stack.setCurrentIndex(2)
            self.update_space()
            self.history_page.refresh()
            return

        if index == 2:
            self.stack.setCurrentIndex(4)
            self.update_space()
            self.videos_page.refresh()
            return

        if index == 4:
            self.stack.setCurrentIndex(3)
            self.update_space()
            self.settings_page.refresh()
            return

        self.stack.setCurrentIndex(1)
        self.update_space()

        self.heading.setText(self.names[index])
        self.items.clear()

        try:
            fmt = {3: "mp3"}.get(index)
            sql = "SELECT title, state FROM downloads"
            args = ()
            if fmt:
                sql += (
                    " WHERE state='completed'"
                    " AND json_extract(data, '$.key[1]')=?"
                )
                args = (fmt,)
            sql += " ORDER BY number DESC LIMIT 100"

            uri = Path(self.settings.path).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
                for title, state in db.execute(sql, args):
                    self.items.addItem(f"{title}   ·   {state}")

            if not self.items.count():
                self.items.addItem("No matching downloads yet.")
        except (OSError, sqlite3.Error) as error:
            self.items.addItem(str(error))

    def update_space(self):
        key = "audio_directory" if self.group.checkedId() == 3 else "video_directory"
        try:
            folder = Path(self.settings.get(key)).expanduser()
            while not folder.exists() and folder != folder.parent:
                folder = folder.parent
            total, used, free = shutil.disk_usage(folder)
            self.space.setText(f"{free / 2**30:.1f} GiB free")
            self.meter.setValue(round(100 * used / total))
        except (OSError, sqlite3.Error, TypeError, ValueError, ZeroDivisionError):
            self.space.setText("Space unavailable")
            self.meter.reset()
        self.meter.setToolTip(self.space.text())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 680
        self.bar.setMaximumWidth(62 if compact else 200)
        self.brand.setVisible(not compact)
        self.space.setVisible(not compact)
        for i, name in enumerate(self.names):
            icon = self.icons[i]
            self.group.button(i).setText(icon if compact else f"{icon}    {name}")
