# ============================================================
# YOUTUBE DOWNLOADER V1.2
# MAIN APPLICATION WINDOW
#
# Component 9.1 - Main Window
# Component 9.2 - Sidebar and Navigation
# Component 9.3 - Video Information and Thumbnail
# Component 9.4 - Manual Quality Selection
# ============================================================


# ============================================================
# 1. IMPORT REQUIRED LIBRARIES
# ============================================================

# Import Qt communication tools
from PySide6.QtCore import Qt, Signal, Slot

# Import graphical components
from PySide6.QtWidgets import (
    QMainWindow,
    QLabel,
    QLineEdit,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout
)

# Import our backend validator
from backend.validator import extract_video_id

# Import our existing frontend components
from frontend.sidebar import Navigation
from frontend.video_preview import VideoPreview
from frontend.quality_selector import QualitySelector


# ============================================================
# 2. CONNECT VIDEO PREVIEW TO QUALITY SELECTION
# ============================================================

class DownloadPreview(VideoPreview):

    # Create a signal to send video information
    # to the quality selector
    options_changed = Signal(object)

    def reset(self):

        # Run the original preview reset function
        super().reset()

        # Clear any previous quality selection
        self.options_changed.emit(None)

    @Slot(object, bytes, str)
    def show_result(self, video, image, error):

        # Let the original preview process the video,
        # thumbnail and any errors
        super().show_result(video, image, error)

        # Send the accepted video information
        # to our quality selector
        self.options_changed.emit(self.video)


# ============================================================
# 3. CREATE THE MAIN APPLICATION WINDOW
# ============================================================

class MainWindow(QMainWindow):

    def __init__(self):

        # Initialise the parent window
        super().__init__()

        # Set application title
        self.setWindowTitle("YouTube Downloader v1.2")

        # Set initial window dimensions
        self.resize(1100, 700)

        # ====================================================
        # 4. CREATE THE DOWNLOADS PAGE
        # ====================================================

        # Arrange components vertically
        self.page = QVBoxLayout()

        # Set margins around the page
        self.page.setContentsMargins(24, 28, 24, 24)

        # Set spacing between components
        self.page.setSpacing(16)

        # ====================================================
        # 5. CREATE THE PAGE TITLE
        # ====================================================

        title = QLabel("Downloads")

        title.setObjectName("title")

        self.page.addWidget(title)

        # ====================================================
        # 6. CREATE THE URL INPUT FIELD
        # ====================================================

        # Arrange the input and button horizontally
        row = QHBoxLayout()

        self.url = QLineEdit()

        self.url.setPlaceholderText(
            "Paste a YouTube link here"
        )

        # Allow the user to clear the input
        self.url.setClearButtonEnabled(True)

        # ====================================================
        # 7. CREATE THE CHECK LINK BUTTON
        # ====================================================

        self.check = QPushButton("Check link")

        # Allow the input field to occupy extra space
        row.addWidget(self.url, 1)

        # Add the button beside the input
        row.addWidget(self.check)

        # Add the complete row to the main page
        self.page.addLayout(row)

        # ====================================================
        # 8. CREATE THE FEEDBACK AREA
        # ====================================================

        self.result = QLabel(
            "Paste a link and press Enter to check it."
        )

        # Allow long messages to wrap
        self.result.setWordWrap(True)

        self.page.addWidget(self.result)

        # ====================================================
        # 9. CONNECT THE VIDEO PREVIEW
        # ====================================================

        self.preview = DownloadPreview(
            self.url,
            self.check,
            self.result
        )

        # Allow long video titles to use the space they need
        self.preview.row.itemAt(1).layout().setAlignment(
            Qt.AlignmentFlag(0)
        )

        # Display the video preview
        self.page.addWidget(self.preview)

        # ====================================================
        # 10. CONNECT THE QUALITY SELECTOR
        # ====================================================

        # Create our quality selection component
        self.quality = QualitySelector()

        # Send video information from the preview
        # to the quality selection component
        self.preview.options_changed.connect(
            self.quality.set_video
        )

        # Display quality buttons below the video preview
        self.page.addWidget(self.quality)

        # Keep components towards the top
        self.page.addStretch()

        # ====================================================
        # 11. CONNECT THE SIDEBAR
        # ====================================================

        # Give our Downloads page to the navigation system
        self.navigation = Navigation(self.page)

        # Display navigation and the main content
        self.setCentralWidget(self.navigation)

        # ====================================================
        # 12. CONNECT BUTTONS AND KEYBOARD EVENTS
        # ====================================================

        # Check the link when the button is clicked
        self.check.clicked.connect(self.check_link)

        # Check the link when Enter is pressed
        self.url.returnPressed.connect(self.check_link)

        # Clear old messages when the URL changes
        self.url.textChanged.connect(self.result.clear)

        # ====================================================
        # 13. APPLICATION STYLING
        # ====================================================

        self.setStyleSheet("""

            QMainWindow {
                background: #101118;
            }

            QLabel {
                color: #b7bbcf;
                font-size: 14px;
            }

            QLabel#title {
                color: #f4f5fd;
                font-size: 28px;
                font-weight: bold;
            }

            QLineEdit, QPushButton {
                color: white;
                font-size: 14px;
                padding: 12px;
                border: 1px solid #39394e;
                border-radius: 9px;
            }

            QLineEdit {
                background: #191b26;
            }

            QLineEdit:focus {
                border-color: #ac91ff;
            }

            QPushButton {
                background: #6845d9;
                font-weight: bold;
            }

            QPushButton:hover {
                background: #7957e8;
            }

            QPushButton:pressed {
                background: #5434b9;
            }

            QPushButton:disabled {
                background: #39394e;
                color: #b7bbcf;
            }

        """)

    # ========================================================
    # 14. VALIDATE AND RETRIEVE VIDEO INFORMATION
    # ========================================================

    def check_link(self):

        # Collect the customer's URL
        link = self.url.text().strip()

        # Check whether the input is empty
        if not link:

            self.result.setText(
                "Paste a YouTube link first."
            )

        # Validate the YouTube URL
        elif extract_video_id(link) is None:

            self.result.setText(
                "Please enter a valid YouTube video link."
            )

        # Retrieve the video information
        else:

            self.preview.fetch(link)


# ============================================================
# 15. OFFLINE TESTING MODE
# ============================================================

# This section only runs when we execute
# python -m frontend.main_window

if __name__ == "__main__":

    from PySide6.QtWidgets import QApplication

    from backend.video_info import build_video_info

    from unittest.mock import patch

    # Create simulated video information
    sample = build_video_info({

        "id": "abcdefghijk",

        "title": "Offline quality selection test",

        "channel": "Practice",

        "duration": 120,

        "duration_string": "2:00",

        "formats": [

            {
                "format_id": str(height),

                "height": height,

                "ext": "mp4",

                "vcodec": "h264",

                "acodec": "aac"
            }

            for height in (480, 720, 1080)
        ]
    })

    # Create the test application
    app = QApplication([])

    window = MainWindow()

    window.setWindowTitle(
        "Offline test — no downloads"
    )

    # Automatically provide a sample URL
    window.url.setText(
        "https://youtu.be/abcdefghijk"
    )

    window.show()

    # Temporarily replace the live internet lookup
    with patch(
        "frontend.video_preview.get_video_info",
        return_value=sample
    ):

        window.check_link()

        app.exec()