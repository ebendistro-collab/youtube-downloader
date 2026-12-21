# ============================================================
# YOUTUBE DOWNLOADER V1.2
# APPLICATION ENTRY POINT
# ============================================================

# Access Python's system-related functions
import sys

# Import the Qt application manager
from PySide6.QtWidgets import QApplication

# Import our extended application window
# This includes all previous frontend components
# together with the new Download and Queue Manager
from frontend.download_panel import DownloadWindow


# ============================================================
# START THE APPLICATION
# ============================================================

if __name__ == "__main__":

    # Create the graphical application
    app = QApplication(sys.argv)

    # Create an instance of our extended application window
    window = DownloadWindow()

    # Make the application window visible
    window.show()

    # Keep the application running and listening for events
    sys.exit(app.exec())