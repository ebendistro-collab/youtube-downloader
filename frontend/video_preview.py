# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 9.3 - VIDEO INFORMATION AND THUMBNAIL
# ============================================================

# Retrieve thumbnail images from the internet
import logging
from urllib.request import urlopen

# Import Qt background processing and communication tools
from PySide6.QtCore import (
    QObject,
    Qt,
    QThreadPool,
    Signal,
    Slot
)

# Import the graphical image handler
from PySide6.QtGui import QPixmap

# Import graphical interface components
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QLabel,
    QVBoxLayout
)

# Import our existing backend video information function
from backend.video_info import LOOKUP_FAILED, VideoLookupError, get_video_info


# ============================================================
# 1. BACKGROUND VIDEO INFORMATION WORKER
# ============================================================

class Lookup(QObject):

    # Send three pieces of information back to the frontend
    # 1. Video information dictionary
    # 2. Thumbnail image bytes
    # 3. Error message
    done = Signal(object, bytes, str)

    def __init__(self, link):

        # Initialise the parent QObject class
        super().__init__()

        # Store the customer's YouTube link
        self.link = link

    def run(self):

        # This function runs in a background thread
        # It must not modify graphical widgets directly

        try:

            # Retrieve video information from our backend
            video = get_video_info(self.link)

        except VideoLookupError as error:
            self.done.emit(None, b"", str(error))
            return
        except Exception as error:
            # Unexpected exceptions may include private network details.
            logging.getLogger(__name__).debug("Lookup failed: %s", type(error).__name__)
            self.done.emit(None, b"", LOOKUP_FAILED)
            return

        # ====================================================
        # RETRIEVE THE VIDEO THUMBNAIL
        # ====================================================

        # Start with an empty image
        image = b""

        try:

            # Retrieve the thumbnail URL from the dictionary
            url = video.get("thumbnail")

            # Only request HTTPS thumbnail URLs
            if url and url.startswith("https://"):

                # Allow an eight-second network timeout
                with urlopen(url, timeout=8) as response:

                    # Limit the amount of image data we read
                    image = response.read(4_000_001)

                # Reject images larger than 4 MB
                if len(image) > 4_000_000:

                    image = b""

        except Exception:

            # Continue displaying video details even when
            # the thumbnail cannot be retrieved
            image = b""

        # Send the completed information to the frontend
        self.done.emit(video, image, "")


# ============================================================
# 2. VIDEO PREVIEW INTERFACE
# ============================================================

class VideoPreview(QFrame):

    def __init__(self, field, button, status):

        # Initialise the parent QFrame class
        super().__init__()

        # Store references to our existing graphical components
        self.button = button
        self.status = status

        # Display messages as ordinary text
        self.status.setTextFormat(
            Qt.TextFormat.PlainText
        )

        # No background job is currently running
        self.job = None

        # Store video information for future components
        self.video = None

        # Clear the previous preview when the URL changes
        field.textChanged.connect(self.reset)

        # ====================================================
        # 3. CREATE THE VIDEO PREVIEW CARD
        # ====================================================

        self.setObjectName("preview")

        self.setMinimumWidth(200)

        # Arrange the thumbnail and details horizontally
        self.row = QBoxLayout(
            QBoxLayout.Direction.LeftToRight,
            self
        )

        self.row.setContentsMargins(14, 14, 14, 14)

        self.row.setSpacing(16)

        # ====================================================
        # 4. CREATE THE THUMBNAIL AREA
        # ====================================================

        self.image = QLabel()

        # Set the thumbnail dimensions
        self.image.setFixedSize(160, 90)

        # Centre the image inside the label
        self.image.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.image.setStyleSheet("""
            background: #101118;
            border-radius: 6px;
        """)

        # Add the thumbnail to the preview card
        self.row.addWidget(self.image)

        # ====================================================
        # 5. CREATE THE VIDEO INFORMATION AREA
        # ====================================================

        text = QVBoxLayout()

        text.setSpacing(6)

        text.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
        )

        self.row.addLayout(text, 1)

        # Create the video title
        self.title = QLabel()

        # Create the channel and duration information
        self.details = QLabel()

        # Apply common settings to both labels
        for label in (self.title, self.details):

            # Treat video information as plain text
            label.setTextFormat(
                Qt.TextFormat.PlainText
            )

            # Allow long titles to continue on another line
            label.setWordWrap(True)

            # Add the label to the vertical layout
            text.addWidget(label)

        # ====================================================
        # 6. STYLE THE VIDEO PREVIEW CARD
        # ====================================================

        self.setStyleSheet("""

            QFrame#preview {
                background: #191b26;
                border: 1px solid #39394e;
                border-radius: 12px;
            }

        """)

        # Style the video title
        self.title.setStyleSheet("""
            color: white;
            font-size: 18px;
            font-weight: bold;
        """)

        # Style the channel name and duration
        self.details.setStyleSheet("""
            color: #bdaaff;
            font-size: 14px;
        """)

        # Hide the card until a video has been retrieved
        self.hide()

    # ========================================================
    # 7. RESET THE PREVIOUS VIDEO INFORMATION
    # ========================================================

    def reset(self):

        # Mark previous information as outdated
        self.stale = True
        # Hiding a label alone leaves the previous picture in memory.
        self.image.clear()
        self.title.clear()
        self.details.clear()

        # Remove the previous video dictionary
        self.video = None

        # Hide the preview card
        self.hide()

    # ========================================================
    # 8. START RETRIEVING VIDEO INFORMATION
    # ========================================================

    def fetch(self, link):

        # Prevent multiple lookups from running simultaneously
        if self.job is not None:

            self.status.setText(
                "Please wait for the current lookup to finish."
            )

            return

        # Clear previous video information
        self.reset()

        # This is now the current request
        self.stale = False

        # Disable the button while processing
        self.button.setEnabled(False)

        # Display loading information
        self.button.setText("Checking…")

        self.status.setText(
            "Getting video information…"
        )

        # Create a background worker
        self.job = Lookup(link)

        # Connect the worker's result to the frontend
        self.job.done.connect(
            self.show_result,
            Qt.ConnectionType.QueuedConnection
        )

        # Start the worker in a background thread
        QThreadPool.globalInstance().start(
            self.job.run
        )

    # ========================================================
    # 9. DISPLAY THE RETRIEVED VIDEO INFORMATION
    # ========================================================

    @Slot(object, bytes, str)
    def show_result(self, video, image, error):

        # The background job has finished
        self.job = None

        # Enable the button again
        self.button.setEnabled(True)

        self.button.setText("Check link")

        # Ignore the result if the user changed the URL
        # while the previous request was running
        if self.stale:

            self.status.setText(
                "Link changed. Press Enter to check it."
            )

            return

        # Handle unavailable videos and network errors
        if video is None:

            self.status.setText(
                error or "Video lookup failed. Please try again."
            )

            return

        # Store the complete video dictionary
        # Component 9.4 will use it for quality selection
        self.video = video

        # Display the video title
        self.title.setText(video["title"])

        # Display the channel and duration
        self.details.setText(
            f'{video["channel"]}  •  {video["duration"]}'
        )

        # ====================================================
        # 10. DISPLAY THE THUMBNAIL
        # ====================================================

        # Create an empty graphical image object
        picture = QPixmap()

        # Check whether the image contains valid data
        if image and picture.loadFromData(image):

            # Resize the image without stretching it
            self.image.setPixmap(

                picture.scaled(

                    self.image.size(),

                    Qt.AspectRatioMode.KeepAspectRatio,

                    Qt.TransformationMode.SmoothTransformation

                )

            )

        else:

            # Display a fallback when the image is unavailable
            self.image.setText("No thumbnail")

        # Inform the user that the lookup succeeded
        self.status.setText("Video found.")

        # Display the complete preview card
        self.show()

    # ========================================================
    # 11. RESPONSIVE VIDEO PREVIEW
    # ========================================================

    def resizeEvent(self, event):

        # Allow Qt to process the resizing event
        super().resizeEvent(event)

        direction = QBoxLayout.Direction

        # Detect whether the preview card is narrow
        compact = self.width() < 480

        # Display the thumbnail above the title on narrow screens
        # Display it beside the title on wider screens
        self.row.setDirection(

            direction.TopToBottom

            if compact

            else direction.LeftToRight

        )