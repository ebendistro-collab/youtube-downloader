import re
from urllib.parse import urlsplit, parse_qs


# These domains use /watch, /shorts/ or /embed/ links.
YOUTUBE_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
}


def extract_video_id(url):
    """Return the video ID, or None if the URL is unsupported."""

    # Remove spaces around the input and reject empty or broken links.
    url = url.strip()
    if not url or any(char.isspace() for char in url):
        return None

    # Split the URL into its parts without connecting to the internet.
    try:
        parts = urlsplit(url)
    except ValueError:
        return None

    # Accept only web links.
    if parts.scheme not in ("http", "https"):
        return None

    # Domains ignore case, but video IDs are case-sensitive.
    domain = parts.netloc.lower()
    path = parts.path.removesuffix("/")

    # Short link: https://youtu.be/abcdefghijk
    if domain == "youtu.be":
        video_id = path.removeprefix("/")

    # Reject unrelated websites before checking the remaining formats.
    elif domain not in YOUTUBE_DOMAINS:
        return None

    # Standard link: https://www.youtube.com/watch?v=abcdefghijk
    elif path == "/watch":
        query = parse_qs(parts.query, keep_blank_values=True)
        values = query.get("v", [])

        # Require exactly one video ID.
        if len(values) != 1:
            return None

        video_id = values[0]

    # Shorts and embedded links store the ID in the path.
    elif path.startswith("/shorts/"):
        video_id = path.removeprefix("/shorts/")
    elif path.startswith("/embed/"):
        video_id = path.removeprefix("/embed/")
    else:
        return None

    # Check all 11 characters of the ID.
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return video_id

    return None


def is_youtube_url(url):
    """Return True only when we can extract a valid-looking video ID."""
    return extract_video_id(url) is not None


# Only ask for input when this file runs directly.
if __name__ == "__main__":
    link = input("Enter YouTube URL: ")
    result = extract_video_id(link)

    if result is None:
        print("Invalid or unsupported YouTube video link.")
    else:
        print("Video ID:", result)
        print(f"Standard link: https://www.youtube.com/watch?v={result}")