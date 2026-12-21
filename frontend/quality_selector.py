# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 9.4 - QUALITY SELECTOR
# ============================================================

# Import graphical components
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QMessageBox
)

# Import our existing backend quality selection function
from backend.video_info import select_quality


# ============================================================
# 1. CREATE THE QUALITY SELECTOR CLASS
# ============================================================

class QualitySelector(QFrame):

    def __init__(self):

        # Initialise the parent class
        super().__init__()

        # Store the current video information
        self.video = None

        # Store the customer's selected quality
        self.choice = None

        # Store all quality buttons in a dictionary
        self.buttons = {}

        # ====================================================
        # 2. CREATE THE GRID LAYOUT
        # ====================================================

        # Arrange buttons in rows and columns
        grid = QGridLayout(self)

        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)

        # Create the MP4 heading
        grid.addWidget(
            QLabel("MP4 video"),
            0, 0, 1, 3
        )

        # Create the MP3 heading
        grid.addWidget(
            QLabel("MP3 audio"),
            3, 0, 1, 3
        )

        # ====================================================
        # 3. CREATE VIDEO QUALITY BUTTONS
        # ====================================================

        for column, height in enumerate((480, 720, 1080)):

            self.add_option(
                grid,
                1,
                column,
                "mp4",
                height,
                f"{height}p"
            )

        # ====================================================
        # 4. CREATE AUDIO QUALITY BUTTONS
        # ====================================================

        for column, rate in enumerate((128, 192, 320)):

            self.add_option(
                grid,
                4,
                column,
                "mp3",
                rate,
                f"{rate} kbps"
            )

        # ====================================================
        # 5. CREATE LOWER QUALITY OPTION
        # ====================================================

        self.lower = QPushButton()

        self.lower.setCheckable(True)

        # Request confirmation before selecting lower quality
        self.lower.clicked.connect(self.confirm_lower)

        grid.addWidget(self.lower, 2, 0, 1, 3)

        # ====================================================
        # 6. DISPLAY SELECTION INFORMATION
        # ====================================================

        self.summary = QLabel()

        self.summary.setWordWrap(True)

        grid.addWidget(self.summary, 5, 0, 1, 3)

        # ====================================================
        # 7. STYLE THE QUALITY BUTTONS
        # ====================================================

        self.setStyleSheet("""

            QPushButton {
                background: #232536;
                color: #e6e2ff;
                font-size: 13px;
                padding: 9px 2px;
                border: 1px solid #444260;
            }

            QPushButton:hover {
                border-color: #ac91ff;
            }

            QPushButton:checked {
                background: #6845d9;
                color: white;
            }

            QPushButton:disabled {
                background: #181923;
                color: #85879c;
            }

        """)

        # Hide the component until video information arrives
        self.hide()

    # ========================================================
    # 8. CREATE INDIVIDUAL QUALITY BUTTONS
    # ========================================================

    def add_option(
        self,
        grid,
        row,
        column,
        fmt,
        quality,
        label
    ):

        # Create a button
        button = QPushButton(label)

        # Allow the button to remain selected
        button.setCheckable(True)

        # Store the button using its format and quality
        self.buttons[fmt, quality] = button

        # Place the button inside the grid
        grid.addWidget(button, row, column)

        # Remember the format and quality of this button
        def clicked():

            self.choose(fmt, quality)

        # Connect button clicks to the selection function
        button.clicked.connect(clicked)

    # ========================================================
    # 9. RECEIVE VIDEO INFORMATION
    # ========================================================

    def set_video(self, video):

        # Store the new video information
        self.video = video

        # Clear the previous selection
        self.choice = None

        # Reset the lower quality button
        self.lower.setChecked(False)
        self.lower.hide()

        # Reset all other quality buttons
        for button in self.buttons.values():

            button.setChecked(False)

        # Hide the component if there is no video
        if video is None:

            self.hide()
            return

        # ====================================================
        # CHECK AVAILABLE QUALITIES
        # ====================================================

        for (fmt, quality), button in self.buttons.items():

            # Check whether this quality is available
            available = video[fmt].get(quality) is not None

            # Enable or disable the button
            button.setEnabled(available)

            if available:

                button.setToolTip("")

            else:

                button.setToolTip(
                    "Unavailable for this video"
                )

        # ====================================================
        # CHECK LOWER QUALITY AVAILABILITY
        # ====================================================

        lower = video.get("lower_option")

        if lower:

            self.lower.setText(
                f'Lower MP4 option · {lower["quality"]}p'
            )

            self.lower.show()

        # Display selection instructions
        if lower or any(
            button.isEnabled()
            for button in self.buttons.values()
        ):

            self.summary.setText(
                "Choose one video or audio quality."
            )

        else:

            self.summary.setText(
                "No supported formats for this video."
            )

        # Display the quality selection interface
        self.show()

    # ========================================================
    # 10. CONFIRM LOWER VIDEO QUALITY
    # ========================================================

    def confirm_lower(self):

        # Preserve the customer's previous selection
        self.lower.setChecked(
            bool(
                self.choice
                and self.choice["confirm_lower"]
            )
        )

        # Retrieve the available lower resolution
        quality = self.video["lower_option"]["quality"]

        # Display a confirmation dialog
        answer = QMessageBox.question(

            self,

            "Lower video quality",

            f"Use {quality}p MP4 for this video?",

            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,

            QMessageBox.StandardButton.No
        )

        # Continue only when approved
        if answer == QMessageBox.StandardButton.Yes:

            self.choose("mp4", quality, True)

    # ========================================================
    # 11. PROCESS THE SELECTED QUALITY
    # ========================================================

    def choose(self, fmt, quality, confirmed=False):

        try:

            # Validate the selection using our backend
            choice = select_quality(
                self.video,
                fmt,
                quality,
                confirm_lower=confirmed
            )

        except ValueError as error:

            # Reset invalid selection
            self.set_video(self.video)

            # Display the error message
            self.summary.setText(str(error))

            return

        # Store the selected quality for the Download Manager
        self.choice = dict(
            choice,
            confirm_lower=confirmed
        )

        # Update the lower quality button
        self.lower.setChecked(confirmed)

        # Highlight only the selected button
        for key, button in self.buttons.items():

            button.setChecked(
                key == (fmt, quality)
            )

        # ====================================================
        # 12. DISPLAY ESTIMATED FILE SIZE
        # ====================================================

        size = choice["estimated_bytes"]

        # Handle unavailable file sizes
        if size is None:

            estimate = "Size unknown"

        else:

            # Convert bytes into megabytes
            estimate = f"About {size / 1_000_000:.2f} MB"

        # Determine the appropriate measurement unit
        if fmt == "mp4":

            unit = "p"

        else:

            unit = " kbps"

        # Display the customer's selection
        self.summary.setText(
            f"Selected {fmt.upper()} · "
            f"{quality}{unit} · "
            f"{estimate}"
        )