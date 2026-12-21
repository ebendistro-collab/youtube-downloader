# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 9.5 - DOWNLOAD AND PROGRESS MANAGER
# ============================================================

# Import regular expressions for reading download percentages
import re

# Handle database errors
import sqlite3

# Import Qt tools
from PySide6.QtCore import Qt, QTimer

# Import graphical components
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget
)

# Import our existing backend Download Manager
from backend.download_manager import DownloadManager

# Import our existing main application window
from frontend.main_window import MainWindow


# ============================================================
# SHARED HELPERS
# ============================================================

# Finished jobs are hidden from the inline list beneath Download
# (they remain visible in "View queue" and History).
FINISHED_STATES = ("completed", "cancelled", "canceled")

# Display order so actively downloading videos always appear first
STATE_ORDER = {
    "downloading": 0,
    "retry_wait": 1,
    "queued": 2,
    "paused": 3,
    "failed": 4,
    "interrupted": 5,
}


def parse_progress(state, detail):
    """Return (is_indeterminate, percent) from job state and detail text."""
    match = re.match(r"Track (\d+)%", detail or "")
    if state == "downloading" and not match:
        return True, 0
    percent = 100 if state == "completed" else 0
    if state == "downloading" and match:
        percent = min(100, int(match.group(1)))
    return False, percent


def run_job_control(parent, manager, action, number):
    """Send a control command to the backend with restart confirmation."""
    try:
        try:
            manager.control(action, number)
        except ValueError as error:
            if str(error) != "Confirm possible restart first.":
                raise
            answer = QMessageBox.question(
                parent,
                "Partial download",
                f"Job #{number} may restart from the beginning. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                manager.control(action, number, confirm_restart=True)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        QMessageBox.warning(parent, "Queue", str(error))


# ============================================================
# CLASS 1 - INLINE DOWNLOAD JOB CARD
# ============================================================

class DownloadJobCard(QFrame):

    """Compact card displaying one active download inline."""

    def __init__(self, record, on_control):
        super().__init__()
        self.job_id = record[0]
        self.on_control = on_control
        self.setObjectName("downloadJobCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # Title + controls row
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        self.title_label = QLabel()
        self.title_label.setObjectName("jobTitle")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.title_label.setWordWrap(True)

        self.meta_label = QLabel()
        self.meta_label.setObjectName("jobMeta")
        self.meta_label.setTextFormat(Qt.TextFormat.PlainText)

        text_col.addWidget(self.title_label)
        text_col.addWidget(self.meta_label)
        top_row.addLayout(text_col, 1)

        # Compact per-job control buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.buttons = {}
        for action in ("pause", "resume", "retry", "cancel"):
            button = QPushButton(action.title())
            button.setAutoDefault(False)
            button.clicked.connect(
                lambda checked=False, a=action: self.on_control(a, self.job_id)
            )
            self.buttons[action] = button
            btn_row.addWidget(button)

        top_row.addLayout(btn_row)
        layout.addLayout(top_row)

        # Progress bar
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        layout.addWidget(self.bar)

        # Status detail text
        self.detail_label = QLabel()
        self.detail_label.setObjectName("jobDetail")
        self.detail_label.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.detail_label)

        self.update_record(record)

    def update_record(self, record):
        job_id, title, fmt, quality, state, detail = record
        self.job_id = job_id

        unit = "p" if fmt == "mp4" else " kbps"
        state_label = state.replace("_", " ").title()

        self.title_label.setText(title)
        self.meta_label.setText(
            f"#{job_id} · {fmt.upper()} {quality}{unit} · {state_label}"
        )
        self.detail_label.setText(detail or "")
        self.detail_label.setVisible(bool(detail))

        # Update progress bar without resetting animation every tick
        is_indeterminate, percent = parse_progress(state, detail)
        if is_indeterminate:
            if self.bar.minimum() != 0 or self.bar.maximum() != 0:
                self.bar.setRange(0, 0)
        else:
            if self.bar.minimum() != 0 or self.bar.maximum() != 100:
                self.bar.setRange(0, 100)
            self.bar.setValue(percent)

        # Show only the actions valid for this job's current state
        active = state in ("queued", "downloading", "retry_wait")
        retryable = state in ("failed", "interrupted")
        paused = state == "paused"

        visibility = {
            "pause": active,
            "resume": paused,
            "retry": retryable,
            "cancel": active or retryable or paused,
        }
        for action, show in visibility.items():
            self.buttons[action].setVisible(show)
            self.buttons[action].setEnabled(show)


# ============================================================
# CLASS 2 - INLINE ACTIVE DOWNLOADS PANEL
# ============================================================

class InlineDownloadsPanel(QWidget):

    """Scrollable list of all active downloads shown under Download."""

    def __init__(self, parent, manager):
        super().__init__(parent)
        self.manager = manager
        self.cards = {}
        self._last_height = 0
        self.setObjectName("inlineDownloadsPanel")

        self.setStyleSheet("""

            QLabel#inlineDownloadsHeader {
                color: #cfcbe6;
                font-size: 13px;
                font-weight: bold;
                background: transparent;
            }

            QScrollArea#inlineDownloadsScroll {
                background: transparent;
                border: none;
            }

            QScrollArea#inlineDownloadsScroll > QWidget > QWidget,
            QWidget#inlineDownloadsList {
                background: transparent;
            }

            QFrame#downloadJobCard {
                background: #191b26;
                border: 1px solid #39394e;
                border-radius: 8px;
            }

            QFrame#downloadJobCard QLabel {
                background: transparent;
                border: none;
            }

            QLabel#jobTitle {
                color: #ffffff;
                font-size: 13px;
                font-weight: bold;
            }

            QLabel#jobMeta {
                color: #b6b3cc;
                font-size: 12px;
            }

            QLabel#jobDetail {
                color: #9e9ab8;
                font-size: 11px;
            }

            QFrame#downloadJobCard QProgressBar {
                background: #292b40;
                border: none;
                border-radius: 4px;
            }

            QFrame#downloadJobCard QProgressBar::chunk {
                background: #9070ff;
                border-radius: 4px;
            }

            QFrame#downloadJobCard QPushButton {
                background: #292b40;
                color: #f2f0ff;
                border: 1px solid #39394e;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 12px;
            }

            QFrame#downloadJobCard QPushButton:hover {
                background: #493683;
                border-color: #9070ff;
            }

            QFrame#downloadJobCard QPushButton:disabled {
                color: #6b6880;
            }

        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(6)

        self.header = QLabel()
        self.header.setObjectName("inlineDownloadsHeader")
        outer.addWidget(self.header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("inlineDownloadsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        self.list_widget = QWidget()
        self.list_widget.setObjectName("inlineDownloadsList")
        self.list_layout = QVBoxLayout(self.list_widget)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.list_widget)
        outer.addWidget(self.scroll)

        # Keep progress bars live while the main window is open
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

        self.refresh()
        self.timer.start(500)

    def refresh(self):
        rows = self.manager.snapshot()
        active_rows = [row for row in rows if row[4] not in FINISHED_STATES]
        active_rows.sort(key=lambda row: (STATE_ORDER.get(row[4], 6), row[0]))

        active_set = {row[0] for row in active_rows}

        # Remove cards that finished or were cancelled
        for job_id in list(self.cards):
            if job_id not in active_set:
                card = self.cards.pop(job_id)
                self.list_layout.removeWidget(card)
                card.deleteLater()

        # Add, update, and order cards without recreating existing ones
        for index, record in enumerate(active_rows):
            job_id = record[0]
            card = self.cards.get(job_id)
            if card is None:
                card = DownloadJobCard(record, self.control)
                self.cards[job_id] = card
                self.list_layout.insertWidget(index, card)
            else:
                card.update_record(record)
                if self.list_layout.indexOf(card) != index:
                    self.list_layout.removeWidget(card)
                    self.list_layout.insertWidget(index, card)

        count = len(active_rows)
        if count == 0:
            self.setVisible(False)
            self._last_height = 0
            return

        self.header.setText(f"Active downloads ({count})")
        self.setVisible(True)
        self.list_layout.activate()
        needed = self.list_widget.sizeHint().height() + 4
        target = min(290, max(116, needed))
        if target != self._last_height:
            self.scroll.setFixedHeight(target)
            self._last_height = target

    def control(self, action, job_id):
        run_job_control(self, self.manager, action, job_id)
        self.refresh()

    def stop(self):
        self.timer.stop()


# ============================================================
# CLASS 3 - DOWNLOAD QUEUE WINDOW (FULL LIST)
# ============================================================

class QueueDialog(QDialog):

    """Display and control all downloads in a separate window."""

    def __init__(self, parent, manager):

        # Initialise the parent QDialog class
        super().__init__(parent)

        # Store the existing Download Manager
        self.manager = manager

        # Configure the queue window
        self.setWindowTitle("Download queue")
        self.resize(560, 360)

        # ----------------------------------------------------
        # APPLICATION STYLING
        # ----------------------------------------------------

        self.setStyleSheet("""

            QDialog {
                background: #101118;
            }

            QListWidget {
                background: #191b26;
                color: white;
                border: 1px solid #39394e;
                border-radius: 8px;
            }

            QListWidget::item {
                padding: 9px;
            }

            QListWidget::item:selected {
                background: #493683;
            }

            QProgressBar {
                background: #292b40;
                border: none;
            }

            QProgressBar::chunk {
                background: #9070ff;
            }

        """)

        # ----------------------------------------------------
        # CREATE THE MAIN LAYOUT
        # ----------------------------------------------------

        layout = QVBoxLayout(self)

        # Create a list to display download records
        self.jobs = QListWidget()

        # Create the download progress bar
        self.bar = QProgressBar()

        # Display progress information separately
        self.bar.setTextVisible(False)

        # Set the height of the progress bar
        self.bar.setFixedHeight(10)

        # Create a label for download information
        self.details = QLabel()

        # Display messages as ordinary text
        self.details.setTextFormat(
            Qt.TextFormat.PlainText
        )

        # Allow long messages to continue on another line
        self.details.setWordWrap(True)

        # Add components to the window
        layout.addWidget(self.jobs)
        layout.addWidget(self.bar)
        layout.addWidget(self.details)

        # ----------------------------------------------------
        # CREATE DOWNLOAD CONTROL BUTTONS
        # ----------------------------------------------------

        # Arrange buttons horizontally
        row = QHBoxLayout()

        layout.addLayout(row)

        # Store the buttons in a dictionary
        self.buttons = {}

        # Create all four buttons using a loop
        for action in ("pause", "resume", "retry", "cancel"):

            # Convert "pause" into "Pause", for example
            button = QPushButton(action.title())

            # Prevent automatic activation by pressing Enter
            button.setAutoDefault(False)

            # Connect each button to its corresponding action
            button.clicked.connect(
                lambda checked=False, a=action: self.control(a)
            )

            # Store the button using its action as the key
            self.buttons[action] = button

            # Display the button
            row.addWidget(button)

        # Store current download information
        self.records = {}

        # Update the progress display when a job is selected
        self.jobs.currentRowChanged.connect(
            self.show_status
        )

        # ----------------------------------------------------
        # AUTOMATIC PROGRESS REFRESH
        # ----------------------------------------------------

        # Create a timer
        self.timer = QTimer(self)

        # Run refresh whenever the timer expires
        self.timer.timeout.connect(self.refresh)

        # Stop refreshing when the queue window closes
        self.finished.connect(
            lambda *_: self.timer.stop()
        )

    # ========================================================
    # FUNCTION 1 - OPEN THE DOWNLOAD QUEUE
    # ========================================================

    def display(self, number=None):

        # Retrieve the latest download information
        self.refresh(number)

        # Display the window
        self.show()

        # Bring the window forward
        self.raise_()

        # Refresh every 500 milliseconds
        self.timer.start(500)

    # ========================================================
    # FUNCTION 2 - REFRESH THE DOWNLOAD QUEUE
    # ========================================================

    def refresh(self, number=None):

        # Remember the currently selected download
        current = self.jobs.currentItem()

        if number is None and current:

            number = current.data(
                Qt.ItemDataRole.UserRole
            )

        # Retrieve download information from our backend
        rows = self.manager.snapshot()

        # Store each download under its unique job number
        self.records = {

            row[0]: row for row in rows
        }

        # Prevent unnecessary selection events during updates
        self.jobs.blockSignals(True)

        # Remove extra rows if records have been removed
        while self.jobs.count() > len(rows):

            self.jobs.takeItem(
                self.jobs.count() - 1
            )

        # Process every download record
        for i, record in enumerate(rows):

            # Unpack the download information
            job_id, title, fmt, quality, state, detail = record

            # Determine whether to display p or kbps
            unit = "p" if fmt == "mp4" else " kbps"

            # Create a new row when necessary
            if i == self.jobs.count():

                QListWidgetItem(self.jobs)

            # Retrieve the graphical list item
            item = self.jobs.item(i)

            # Store the job number inside the list item
            item.setData(
                Qt.ItemDataRole.UserRole,
                job_id
            )

            # Display the download information
            item.setText(
                f"#{job_id} · {state} · "
                f"{fmt.upper()} {quality}{unit} · {title}"
            )

            # Restore the selected download
            if job_id == number:

                self.jobs.setCurrentRow(i)

        # Select the first download if nothing is selected
        if rows and self.jobs.currentRow() < 0:

            self.jobs.setCurrentRow(0)

        # Allow selection events again
        self.jobs.blockSignals(False)

        # Refresh the progress bar and buttons
        self.show_status()

    # ========================================================
    # FUNCTION 3 - DISPLAY DOWNLOAD PROGRESS
    # ========================================================

    def show_status(self):

        # Retrieve the selected download
        item = self.jobs.currentItem()

        # Begin with empty information
        state = ""
        detail = ""

        if item:

            # Retrieve the unique download number
            number = item.data(
                Qt.ItemDataRole.UserRole
            )

            # Retrieve the last two values from the record
            # These contain the state and progress information
            state, detail = self.records[number][-2:]

        # Display the current download status
        self.details.setText(
            f"{state}  {detail}"
            if state
            else "Queue is empty."
        )

        # ----------------------------------------------------
        # UPDATE THE PROGRESS BAR
        # ----------------------------------------------------

        is_indeterminate, percent = parse_progress(state, detail)

        # Show an animated progress bar when the size is unknown
        if is_indeterminate:

            if self.bar.minimum() != 0 or self.bar.maximum() != 0:
                self.bar.setRange(0, 0)

        else:

            # Set normal progress limits
            if self.bar.minimum() != 0 or self.bar.maximum() != 100:
                self.bar.setRange(0, 100)

            # Update the graphical progress bar
            self.bar.setValue(percent)

        # ----------------------------------------------------
        # ENABLE AND DISABLE CONTROL BUTTONS
        # ----------------------------------------------------

        # These states allow pausing
        active = state in (
            "queued",
            "downloading",
            "retry_wait"
        )

        # These states allow retrying
        retryable = state in (
            "failed",
            "interrupted"
        )

        # Enable pause for active downloads
        self.buttons["pause"].setEnabled(active)

        # Enable resume for paused downloads
        self.buttons["resume"].setEnabled(
            state == "paused"
        )

        # Enable retry for failed downloads
        self.buttons["retry"].setEnabled(retryable)

        # Enable cancellation where supported
        self.buttons["cancel"].setEnabled(
            active or retryable or state == "paused"
        )

    # ========================================================
    # FUNCTION 4 - CONTROL A DOWNLOAD
    # ========================================================

    def control(self, action):

        # Retrieve the selected download
        item = self.jobs.currentItem()

        # Stop if nothing is selected
        if not item:

            return

        # Retrieve the download number
        number = item.data(
            Qt.ItemDataRole.UserRole
        )

        run_job_control(self, self.manager, action, number)

        # Refresh the selected download
        self.refresh(number)


# ============================================================
# CLASS 4 - CONNECT THE QUEUE TO THE MAIN WINDOW
# ============================================================

class DownloadWindow(MainWindow):

    """Extend our existing window with download functionality."""

    def __init__(self):

        # Load all existing frontend components
        super().__init__()

        # Create one instance of our Download Manager
        self.manager = DownloadManager()

        # Create the graphical download queue (full window)
        self.queue = QueueDialog(
            self,
            self.manager
        )

        # ----------------------------------------------------
        # CREATE DOWNLOAD BUTTONS
        # ----------------------------------------------------

        row = QHBoxLayout()

        # Create the Download button
        self.download = QPushButton("Download")

        # Create the View Queue button
        self.view_queue = QPushButton("View queue")

        # Add the buttons to the horizontal layout
        row.addWidget(self.download, 1)
        row.addWidget(self.view_queue)

        # Insert the buttons below the quality selector
        self.page.insertLayout(
            self.page.count() - 1,
            row
        )

        # ----------------------------------------------------
        # INLINE ACTIVE DOWNLOADS LIST (BELOW DOWNLOAD BUTTON)
        # ----------------------------------------------------

        self.active_downloads = InlineDownloadsPanel(
            self,
            self.manager
        )

        self.page.insertWidget(
            self.page.count() - 1,
            self.active_downloads
        )

        # Connect the Download button
        self.download.clicked.connect(
            self.start_download
        )

        # Connect the View Queue button
        self.view_queue.clicked.connect(
            lambda: self.queue.display()
        )

    # ========================================================
    # FUNCTION 5 - START A DOWNLOAD
    # ========================================================

    def start_download(self):

        # Retrieve information from our video preview
        video = self.preview.video

        # Retrieve the user's selected quality
        choice = self.quality.choice

        # Make sure a video and quality have been selected
        # Also ensure the selection belongs to this video
        if (
            not video
            or not choice
            or choice["id"] != video["id"]
        ):

            self.result.setText(
                "Check a link and choose a quality first."
            )

            return

        try:

            # Send the selected video to the backend
            # The Download Manager handles the destination
            # folder and background download workers

            number = self.manager.add(

                video,

                choice["output"],

                choice["quality"],

                confirm_lower=choice["confirm_lower"]
            )

        # Handle duplicate downloads and other errors
        except (
            ValueError,
            RuntimeError,
            OSError,
            sqlite3.Error
        ) as error:

            self.result.setText(str(error))

            return

        # Inform the user that the download was added
        self.result.setText(
            f"Added job #{number}."
        )

        # Show the job immediately inline beneath the Download button
        self.active_downloads.refresh()

    # ========================================================
    # FUNCTION 6 - HANDLE APPLICATION SHUTDOWN
    # ========================================================

    def closeEvent(self, event):

        # Check whether the application can close safely
        try:

            if not self.manager.close():

                # Prevent closing while downloads are active
                event.ignore()

                # Refresh the inline list and show the queue window
                self.active_downloads.refresh()
                self.queue.display()

                # Inform the user
                self.result.setText(
                    "Pause or finish active and queued jobs "
                    "before closing."
                )

                return

        except (OSError, sqlite3.Error) as error:

            event.ignore()

            QMessageBox.warning(
                self,
                "Could not save queue",
                str(error)
            )

            return

        # Stop polling and close the queue window
        self.active_downloads.stop()
        self.queue.close()

        # Close the main application
        super().closeEvent(event)