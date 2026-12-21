"""Download one video or audio track that you have permission to save."""

# ============================================================
# IMPORT REQUIRED LIBRARIES
# ============================================================

# Manage files and directories
from pathlib import Path
from config.settings import SettingsManager, check_folder

# Validate video IDs and stream IDs
from re import fullmatch

# Locate the FFmpeg executable
from imageio_ffmpeg import get_ffmpeg_exe

# Handle media downloading
from yt_dlp import YoutubeDL

# Handle download errors and clean filenames
from yt_dlp.utils import DownloadError, ExtractorError, sanitize_filename

# Import functions from our video information component
from backend.video_info import describe, get_video_info, select_quality


# ============================================================
# CUSTOM EXCEPTION FOR UNFINISHED DOWNLOADS
# ============================================================

class UnfinishedDownload(Exception):
    """Ask before retrying a job that left files on disk."""


# ============================================================
# MAIN DOWNLOAD FUNCTION
# ============================================================

def download_media(video, output, quality, *, confirm_lower=False,
                   folder=None, on_progress=None, retry=False):

    """Save one explicit selection and return its completed file path."""

    # --------------------------------------------------------
    # 1. VALIDATE THE SELECTED QUALITY
    # --------------------------------------------------------

    # Reuse our quality validation function from video_info.py
    choice = select_quality(
        video,
        output,
        quality,
        confirm_lower=confirm_lower
    )

    # Retrieve the video ID
    video_id = choice["id"]

    # Make sure the video ID contains valid characters
    if not fullmatch(r"[A-Za-z0-9_-]{11}", video_id or ""):
        raise ValueError("Invalid video ID. Check the link again.")

    # Construct a standard YouTube URL
    link = f"https://www.youtube.com/watch?v={video_id}"

    # --------------------------------------------------------
    # 2. PREPARE THE SELECTED STREAMS
    # --------------------------------------------------------

    # Retrieve the exact stream IDs from video_info.py
    ids = choice["format_ids"]

    # Validate the stream IDs
    if not ids or not all(
        fullmatch(r"[A-Za-z0-9_.-]+", code) for code in ids
    ):
        raise ValueError(
            "Invalid stream ID. Refresh the video information."
        )

    # Join video and audio stream IDs where necessary
    # Example: ["136", "140"] becomes "136+140"
    streams = "+".join(ids)

    # Prepare the quality label for the filename
    label = f"{quality}p" if output == "mp4" else f"{quality}kbps"

    # --------------------------------------------------------
    # 3. PREPARE DOWNLOAD DIRECTORIES
    # --------------------------------------------------------

    # Create our application's main download location
    root = Path.home() / "Downloads" / "YouTube Downloader"

    # Separate music and video downloads
    default = root / ("Videos" if output == "mp4" else "Music")

    # Use a custom location if the user provides one
    if folder is None:
        size = choice.get("estimated_bytes") or 0
        folder = SettingsManager().destination(output, size)

    destination = Path(folder).expanduser()

    # Create the directory if it does not already exist
    check_folder(destination, create=destination == default)

    # --------------------------------------------------------
    # 4. CHECK FOR DUPLICATE DOWNLOADS
    # --------------------------------------------------------

    # Create a unique filename suffix using the video ID,
    # selected quality and output format
    suffix = f" [{video_id}] {label}.{output}"

    # Check existing files in the download directory
    for path in destination.iterdir():

        # Prevent downloading the same video, format and quality
        if path.name.endswith(suffix) and path.is_file():

            raise FileExistsError(
                f"Already downloaded: {path}"
            )

    # Remove characters that could cause filename problems
    title = sanitize_filename(
        video["title"],
        restricted=True
    )[:80] or "Video"

    # Prepare the final destination filename
    target = destination / (title + suffix)

    # --------------------------------------------------------
    # 5. PREPARE INTERRUPTED DOWNLOAD STORAGE
    # --------------------------------------------------------

    # Store unfinished downloads in a hidden directory.
    # Each video and quality receives its own working directory.
    work = destination / ".partial" / f"{video_id}_{label}_{streams}"

    # Create the working directory
    work.mkdir(parents=True, exist_ok=True)

    # Check whether an unfinished download already exists
    if not retry and any(work.iterdir()):

        raise UnfinishedDownload(
            f"Unfinished download in {work}"
        )

    # --------------------------------------------------------
    # 6. CONFIGURE THE DOWNLOAD ENGINE
    # --------------------------------------------------------

    options = {

        # Download only the selected streams
        "format": streams,

        # Store unfinished files in the working directory
        "paths": {"home": str(work)},

        # Temporary filename with the appropriate extension
        "outtmpl": "media.%(ext)s",

        # Locate FFmpeg for merging and conversion
        "ffmpeg_location": get_ffmpeg_exe(),

        # Process one video at a time
        "noplaylist": True,

        # Reduce unnecessary terminal messages
        "quiet": True,

        # Allow our future GUI to handle progress
        "noprogress": on_progress is not None,

        # Send progress information to a callback function
        "progress_hooks": [on_progress] if on_progress else [],

        # Network timeout in seconds
        "socket_timeout": 20,

        # Force IPv4 to match video_info.py (--force-ipv4)
        # and avoid YouTube IPv6 bot checks
        "source_address": "0.0.0.0",

        # Let the queue schedule retries and check partial files first.
        "retries": 0,
        "fragment_retries": 0,
        "extractor_retries": 0,

        # Attempt to resume incomplete downloads
        "continuedl": True,

        # Keep incomplete files separate
        "nopart": False,

        # Avoid silently skipping missing video fragments
        "skip_unavailable_fragments": False,
    }

    # --------------------------------------------------------
    # 7. CONFIGURE VIDEO OR AUDIO PROCESSING
    # --------------------------------------------------------

    if output == "mp4":

        # Merge separate video and audio streams into MP4
        options["merge_output_format"] = "mp4"

    else:

        # Extract and convert audio into MP3
        options["postprocessors"] = [{

            # Use FFmpeg's audio extraction functionality
            "key": "FFmpegExtractAudio",

            # Set the output audio format
            "preferredcodec": "mp3",

            # Use the bitrate selected by the user
            "preferredquality": str(quality),

        }]

    # --------------------------------------------------------
    # 8. START THE DOWNLOAD
    # --------------------------------------------------------

    try:

        # Create the download engine using our configuration
        with YoutubeDL(options) as client:

            # True means download the actual media
            client.extract_info(link, download=True)

    # Handle network and extraction errors
    except (DownloadError, ExtractorError) as error:

        raise RuntimeError(
            f"Download failed. {error}"
        ) from error

    # --------------------------------------------------------
    # 9. VERIFY THE COMPLETED DOWNLOAD
    # --------------------------------------------------------

    # Locate the completed media file
    source = work / f"media.{output}"

    # Make sure the file exists and contains data
    if not source.is_file() or source.stat().st_size == 0:

        raise RuntimeError(
            "No finished media file was produced."
        )

    # --------------------------------------------------------
    # 10. MOVE THE COMPLETED FILE
    # --------------------------------------------------------

    # Reserve the final filename to prevent overwriting
    target.touch(exist_ok=False)

    try:

        # Move the completed file into Videos or Music
        source.replace(target)

    except OSError:

        # Remove the empty reserved file if moving fails
        target.unlink(missing_ok=True)

        raise

    # Remove the working directory if it is empty
    if not any(work.iterdir()):
        work.rmdir()

    # Return the completed file's location
    return target


# ============================================================
# TERMINAL TEST FUNCTION
# ============================================================

def main():

    # Ask the user to enter a YouTube URL
    video = get_video_info(input("Enter YouTube URL: "))

    # Display the video title
    print("Title:", video["title"])

    # Display video resolutions and audio bitrates
    for fmt, unit in [("mp4", "p"), ("mp3", " kbps")]:

        for number, option in video[fmt].items():

            print(
                f"{fmt.upper()} {number}{unit}:",
                describe(option)
            )

    # Check for lower-resolution alternatives
    lower = video["lower_option"]

    if lower:

        print(
            f"Lower MP4 option {lower['quality']}p:",
            describe(lower)
        )

    # Request the user's preferred format and quality
    parts = input(
        "Enter format and quality, e.g. mp4 720, or Enter to cancel: "
    ).split()

    # Cancel if the user presses Enter
    if not parts:
        return

    # Validate the input structure
    if len(parts) != 2 or not parts[1].isdecimal():

        raise ValueError(
            "Enter a format and a number, e.g. mp3 192."
        )

    # Separate the selected format and quality
    output, quality = parts[0].lower(), int(parts[1])

    # Lower quality requires explicit confirmation
    confirmed = False

    if output == "mp4" and lower and quality == lower["quality"]:

        if input(
            f"Download at {quality}p? [y/N] "
        ).strip().lower() not in ("y", "yes"):

            return

        confirmed = True

    # Attempt to download the selected media
    try:

        saved = download_media(
            video,
            output,
            quality,
            confirm_lower=confirmed
        )

    # Handle an existing unfinished download
    except UnfinishedDownload as error:

        print(error)

        answer = input(
            "Try to resume? The transfer may restart. [y/N] "
        )

        # Cancel if the user refuses
        if answer.strip().lower() not in ("y", "yes"):
            return

        # Retry the download with permission
        saved = download_media(
            video,
            output,
            quality,
            confirm_lower=confirmed,
            retry=True
        )

    # Display the completed file location
    print("Saved to:", saved)


# ============================================================
# PROGRAM ENTRY POINT
# ============================================================

# Run terminal prompts only when executing this module directly
if __name__ == "__main__":

    try:

        main()

    # Handle interruption using Ctrl + C
    except KeyboardInterrupt:

        print("\nStopped. Any partial files have been kept.")

    # Handle invalid input, duplicate files and download errors
    except (ValueError, RuntimeError, OSError) as error:

        print("Error:", error)