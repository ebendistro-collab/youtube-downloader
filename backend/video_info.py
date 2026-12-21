# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 2 - VIDEO INFORMATION MANAGER
# ============================================================

import json
import logging
import re
import subprocess
import sys

# Import our existing URL validation function
from backend.validator import extract_video_id


# ============================================================
# APPLICATION CONSTANTS
# ============================================================

# Video resolutions supported by our application
MP4_QUALITIES = (480, 720, 1080)

# Audio bitrates supported by our application
MP3_BITRATES = (128, 192, 320)


# ============================================================
# FUNCTION 1 - RETRIEVE VIDEO INFORMATION
# ============================================================

logger = logging.getLogger(__name__)
LOOKUP_FAILED = "Unable to retrieve video information."
TIMED_OUT = "The request timed out. Please try again."


class VideoLookupError(RuntimeError):
    """A lookup failure with a message safe to show in the preview."""


def lookup_message(stderr):
    """Translate yt-dlp diagnostics without exposing links or account details."""
    message = stderr.lower().replace("’", "'")
    # A verification error takes priority over earlier network warnings.
    if any(term in message for term in (
        "not a bot", "confirm you're human", "requires verification",
    )):
        return "YouTube requires verification. Please try again later."
    if any(term in message for term in (
        "video unavailable", "video is unavailable", "private video",
        "video has been removed", "not available in your country",
    )):
        return "This video is unavailable."
    if "timed out" in message or "timeout" in message:
        return TIMED_OUT
    if any(term in message for term in (
        "network is unreachable", "connection refused", "connection reset",
        "name resolution", "name or service not known", "unable to connect",
        "failed to establish a new connection", "remote end closed",
    )):
        return "Please check your internet connection."
    return LOOKUP_FAILED


def get_video_info(url):
    """Run one bounded metadata lookup using the application's interpreter."""
    video_id = extract_video_id(url)
    if video_id is None:
        raise ValueError("Enter a valid YouTube video link.")

    # Only pass the validated ID. Discard playlist and tracking parameters.
    link = f"https://www.youtube.com/watch?v={video_id}"
    command = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--force-ipv4",
        "--simulate", "--no-playlist", "-J", "--socket-timeout", "15",
        "--extractor-retries", "0", "--retries", "0", "--encoding", "utf-8",
        link,
    ]
    try:
        # A socket timeout applies to each read. This second limit covers
        # the whole extraction. run kills and waits for yt-dlp on timeout.
        result = subprocess.run(command, capture_output=True, timeout=45)
    except subprocess.TimeoutExpired:
        logger.debug("yt-dlp exceeded the 45 second deadline")
        raise VideoLookupError(TIMED_OUT) from None
    except OSError as error:
        logger.debug("Cannot launch yt-dlp: errno=%s", error.errno)
        raise VideoLookupError(LOOKUP_FAILED) from None

    # Keep stderr separate from JSON. It may contain private URLs.
    if result.returncode:
        message = lookup_message(result.stderr.decode("utf-8", errors="replace"))
        logger.debug("yt-dlp exit=%d: %s", result.returncode, message)
        raise VideoLookupError(message)

    if not result.stdout.strip():
        logger.debug("yt-dlp returned empty output")
        raise VideoLookupError(LOOKUP_FAILED)
    try:
        info = json.loads(result.stdout)
        if (not isinstance(info, dict) or info.get("id") != video_id
                or not isinstance(info.get("formats"), list)):
            raise ValueError("Unexpected metadata")
        return build_video_info(info)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        logger.debug("Invalid yt-dlp metadata: %s", type(error).__name__)
        raise VideoLookupError(LOOKUP_FAILED) from None


# ============================================================
# FUNCTION 2 - DETECT THE CORRECT VIDEO QUALITY
# ============================================================

def video_quality(item):

    """Identify the correct quality label for a video stream."""

    # Some widescreen videos have different pixel dimensions
    # from their advertised YouTube quality.
    #
    # Examples:
    # 854 x 450   = 480p
    # 1280 x 676  = 720p
    # 1920 x 1012 = 1080p

    # Retrieve the quality description supplied by YouTube
    note = item.get("format_note") or ""

    # Search for quality labels such as:
    # 480p
    # 720p
    # 1080p
    # 1080p60

    match = re.search(
        r"\b(\d{3,4})p",
        note,
        re.IGNORECASE
    )

    # Check whether a quality label was found
    if match:

        # Extract the number and convert it into an integer
        # Example: "720p" becomes 720
        return int(match.group(1))

    # If the quality label is missing,
    # calculate the quality using the video dimensions

    height = item["height"]

    # Support horizontal and vertical videos
    return min(
        item.get("width") or height,
        height
    )


# ============================================================
# FUNCTION 3 - PREPARE MP4 VIDEO AND AUDIO INFORMATION
# ============================================================

def mp4_option(video, audio=None):

    """Prepare an MP4 option containing video and sound."""

    # Some videos already contain audio.
    # Others require separate video and audio streams.

    streams = [video] if audio is None else [video, audio]

    # Store format IDs and file sizes
    ids = []
    sizes = []

    # Process each stream
    for stream in streams:

        # Save the format ID for the downloader
        ids.append(str(stream["format_id"]))

        # Use the actual file size when available.
        # Otherwise, use the estimated file size.

        sizes.append(
            stream.get("filesize")
            or stream.get("filesize_approx")
        )

    # Return the stream IDs and estimated total size
    return {

        "format_ids": ids,

        "estimated_bytes": sum(sizes) if all(sizes) else None,
    }


# ============================================================
# FUNCTION 4 - PROCESS AND ORGANISE VIDEO INFORMATION
# ============================================================

def build_video_info(info):

    """Organise video information into usable quality options."""

    # Create an empty list for usable streams
    streams = []

    # Examine preferred streams first
    for item in reversed(info.get("formats") or []):

        # Ignore entries without format IDs and protected streams
        if item.get("format_id") and not item.get("has_drm"):

            streams.append(item)

    # --------------------------------------------------------
    # FIND AVAILABLE AUDIO STREAMS
    # --------------------------------------------------------

    # These variables begin empty
    m4a = None
    audio_only = None
    combined = None

    for item in streams:

        # Skip streams that do not contain audio
        if item.get("acodec") in (None, "none"):

            continue

        # Check whether this stream contains audio only
        if item.get("vcodec") == "none":

            # Keep the first preferred audio-only stream
            if audio_only is None:

                audio_only = item

            # Find an M4A audio stream for MP4 merging
            if item.get("ext") == "m4a" and m4a is None:

                m4a = item

        # Check for a stream containing both video and audio
        elif item.get("vcodec") and combined is None:

            combined = item

    # --------------------------------------------------------
    # FIND AVAILABLE VIDEO RESOLUTIONS
    # --------------------------------------------------------

    # Sets prevent duplicate values
    formats = set()
    heights = set()

    # Store usable MP4 options by resolution
    playable = {}

    for item in streams:

        # Retrieve the video height
        height = item.get("height")

        # Skip entries without usable video information
        if (
            not height
            or height <= 0
            or item.get("vcodec") in (None, "none")
        ):

            continue

        # Keep track of original video dimensions
        heights.add(height)

        # Keep track of available video formats
        if item.get("ext"):

            formats.add(item["ext"])

        # Our application supports MP4 video output
        if item.get("ext") != "mp4":

            continue

        # Use our new function to identify the correct quality
        quality = video_quality(item)

        # Avoid invalid and duplicate quality options
        if quality <= 0 or quality in playable:

            continue

        # Check whether the video requires separate audio
        if item.get("acodec") == "none":

            # Only offer this quality if suitable audio exists
            if m4a is not None:

                playable[quality] = mp4_option(
                    item,
                    m4a
                )

        # The video already contains audio
        elif item.get("acodec"):

            playable[quality] = mp4_option(item)

    # --------------------------------------------------------
    # PREPARE MP4 VIDEO QUALITY BUTTONS
    # --------------------------------------------------------

    # Available qualities receive their stream information.
    # Unavailable qualities receive None.

    mp4 = {

        quality: playable.get(quality)

        for quality in MP4_QUALITIES
    }

    # No alternative quality is offered initially
    lower_option = None

    # Check whether all usable resolutions are below 480p
    if playable and max(playable) < min(MP4_QUALITIES):

        # Find the highest available lower resolution
        highest = max(playable)

        # Prepare it for user confirmation
        lower_option = {

            "quality": highest,

            **playable[highest]
        }

    # --------------------------------------------------------
    # PREPARE MP3 AUDIO QUALITY OPTIONS
    # --------------------------------------------------------

    # Prefer an audio-only stream.
    # A combined stream can also provide audio.
    source = audio_only or combined

    # Retrieve the video duration in seconds
    seconds = info.get("duration")

    # Dictionary for MP3 options
    mp3 = {}

    # Process each supported audio bitrate
    for bitrate in MP3_BITRATES:

        # Mark the bitrate unavailable initially
        mp3[bitrate] = None

        # Continue only if an audio source exists
        if source:

            size = None

            # Estimate the MP3 output file size
            if seconds and seconds > 0:

                # Convert kilobits per second into bytes
                size = round(
                    bitrate * 1000 * seconds / 8
                )

            # Store the audio information
            mp3[bitrate] = {

                "format_ids": [str(source["format_id"])],

                "estimated_bytes": size,
            }

    # --------------------------------------------------------
    # RETURN ALL PROCESSED VIDEO INFORMATION
    # --------------------------------------------------------

    return {

        "id": info.get("id"),

        "title": info.get("title") or "Unknown title",

        "channel": (
            info.get("channel")
            or info.get("uploader")
            or "Unknown"
        ),

        "duration": info.get("duration_string") or "Unknown",

        "thumbnail": info.get("thumbnail"),

        "formats": sorted(formats),

        "resolutions": sorted(heights, reverse=True),

        "mp4": mp4,

        "mp3": mp3,

        "lower_option": lower_option,
    }


# ============================================================
# FUNCTION 5 - VALIDATE THE USER'S QUALITY SELECTION
# ============================================================

def select_quality(video, output, quality, *, confirm_lower=False):

    """Validate the user's manually selected quality."""

    # Only MP4 and MP3 are supported.
    # The quality must be a whole number.

    if output not in ("mp4", "mp3") or type(quality) is not int:

        raise ValueError(
            "Choose MP4 or MP3 and a whole-number quality."
        )

    # Retrieve the quality selected by the user
    option = video[output].get(quality)

    # Retrieve any available lower-resolution alternative
    lower = video["lower_option"]

    # Check whether the user selected a lower resolution
    if output == "mp4" and lower and quality == lower["quality"]:

        # Require explicit confirmation
        if confirm_lower is not True:

            raise ValueError(
                "Confirm the lower quality first."
            )

        option = lower

    # Prevent unavailable qualities from being selected
    if option is None:

        raise ValueError(
            "That quality is unavailable for this format."
        )

    # Return the validated selection to the downloader
    return {

        "id": video["id"],

        "output": output,

        "quality": quality,

        **option
    }


# ============================================================
# FUNCTION 6 - FORMAT FILE SIZES FOR DISPLAY
# ============================================================

def describe(option):

    """Display quality availability and estimated file size."""

    # The selected quality does not exist
    if option is None:

        return "Unavailable"

    # Retrieve the estimated file size
    size = option["estimated_bytes"]

    # The quality exists but its size is unknown
    if size is None:

        return "Available (size unknown)"

    # Convert bytes into megabytes
    return f"Available (about {size / 1_000_000:.2f} MB)"


# ============================================================
# FUNCTION 7 - TEST THE COMPONENT IN THE TERMINAL
# ============================================================

def preview(video):

    """Preview video information and test manual selection."""

    # Display basic video information
    print("Title:", video["title"])
    print("Channel:", video["channel"])
    print("Duration:", video["duration"])

    # Display available video quality options
    for quality, option in video["mp4"].items():

        print(f"MP4 {quality}p:", describe(option))

    # Display available audio quality options
    for bitrate, option in video["mp3"].items():

        print(f"MP3 {bitrate} kbps:", describe(option))

    # Check for a lower-resolution alternative
    lower = video["lower_option"]

    if lower:

        print(
            f"Lower MP4 option {lower['quality']}p:",
            describe(lower)
        )

    # Stop if there are no usable video or audio options
    if (
        not lower
        and not any(video["mp4"].values())
        and not any(video["mp3"].values())
    ):

        print("No supported choices for this video.")

        return

    # Ask the user to select a format and quality manually
    choice = input(
        "Type a format and number, or press Enter to cancel: "
    )

    # Pressing Enter cancels the selection
    if not choice.strip():

        print("No quality selected.")

        return

    # Convert input into lowercase and separate the words
    # Example: "MP4 720" becomes ["mp4", "720"]

    parts = choice.lower().split()

    # Validate the input structure
    if len(parts) != 2 or not parts[1].isdecimal():

        raise ValueError(
            "Enter a format followed by a number, e.g. mp4 720."
        )

    # Extract the format and convert the quality into an integer
    output, quality = parts[0], int(parts[1])

    # Lower-resolution confirmation starts as False
    confirmed = False

    # Ask for confirmation if a lower resolution was selected
    if output == "mp4" and lower and quality == lower["quality"]:

        confirmed = input(
            f"Use {quality}p? [y/N] "
        ).strip().lower() in ("y", "yes")

        # Cancel if the user refuses
        if not confirmed:

            print("No quality selected.")

            return

    # Validate the selected quality
    selected = select_quality(
        video,
        output,
        quality,
        confirm_lower=confirmed
    )

    # Determine the appropriate measurement unit
    unit = "p" if output == "mp4" else " kbps"

    # Display the final selection
    print(
        f"Selected {selected['output'].upper()} "
        f"{quality}{unit}. Preview only."
    )


# ============================================================
# PROGRAM ENTRY POINT
# ============================================================

# Run this section only when we execute this module directly.
# Importing this module from the frontend will skip this section.

if __name__ == "__main__":

    try:

        # Request the YouTube URL and display its information
        preview(
            get_video_info(
                input("Enter YouTube URL: ")
            )
        )

    # Handle invalid input and video extraction errors
    except (ValueError, RuntimeError) as error:

        print(error)