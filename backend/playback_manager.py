"""Offline media preparation and external playback, independent of Qt."""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

from imageio_ffmpeg import get_ffmpeg_exe

from backend.video_info import select_quality


@dataclass(frozen=True)
class Media:
    """Durations and positions throughout the playback API use milliseconds."""

    number: int
    identity: str
    original: Path
    path: Path
    partial: bool
    available_ms: int
    duration_ms: int
    has_audio: bool


def launch(path):
    """Ask the desktop to open a file or directory without a shell."""
    path = path.resolve(strict=True)
    try:
        if sys.platform == "win32":
            os.startfile(str(path))
        else:
            command = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.run([command, str(path)], check=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError("Default app unavailable.") from error


def ffmpeg(inputs, options):
    """Restrict probing and remuxing to local media containers."""
    args = [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-nostats",
            "-loglevel", "error", "-abort_on", "empty_output",
            "-stats_period", "3600", "-progress", "pipe:1"]
    for path in inputs:
        args.extend(["-protocol_whitelist", "file", "-format_whitelist",
                     "mov,mp3,matroska,webm,aac,mpegts,ogg,flac",
                     "-threads", "2", "-i", str(path)])
    try:
        result = subprocess.run(
            args + options, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=300, check=True
        )
    except subprocess.SubprocessError as error:
        raise RuntimeError("Unable to read playable media.") from error
    times = re.findall(rb"out_time_us=(\d+)", result.stdout)
    if not times or int(times[-1]) < 1000:
        raise RuntimeError("No playable samples found.")
    return int(times[-1]) // 1000


def verify(path, video):
    """Require decoded samples, not just a container header."""
    stream = "v" if video else "a"
    ffmpeg([path], ["-map", f"0:{stream}:0", "-t", "0.5", "-f", "null", "-"])


def partial_sources(job):
    """Match yt-dlp's media.f<ID> tracks only in this selection's folder."""
    identifier, output, quality = job["key"]
    choice = select_quality(job["video"], output, quality,
                            confirm_lower=job["confirmed"])
    ids = choice["format_ids"]
    if not all(re.fullmatch(r"[\w.-]+", item) for item in [identifier, *ids]):
        raise ValueError("Invalid media identifier.")
    label = f"{quality}p" if output == "mp4" else f"{quality}kbps"
    root = Path.home() / "Downloads" / "YouTube Downloader"
    default = root / ("Videos" if output == "mp4" else "Music")
    folder = Path(job["folder"] or default).expanduser()
    work = folder / ".partial" / f"{identifier}_{label}_{'+'.join(ids)}"
    if work.is_symlink() or work.parent.is_symlink():
        raise ValueError("Unexpected partial directory link.")
    files = [p for p in work.iterdir() if not p.is_symlink() and p.is_file()]

    def find(stem, extensions):
        for ext in extensions:
            for suffix in ("", ".part"):
                path = work / f"{stem}.{ext}{suffix}"
                if path in files and path.stat().st_size:
                    return path
        return None

    formats = ("mp4",) if output == "mp4" else (
        "mp3", "m4a", "webm", "mp4", "opus", "ogg", "aac"
    )
    primary = find("media", formats) or find(f"media.f{ids[0]}", formats)
    if not primary:
        raise RuntimeError("No media yet. Download more data first.")
    paths = [primary]
    if len(ids) == 2 and primary.name.startswith("media.f"):
        audio = find(f"media.f{ids[1]}", ("m4a", "mp4", "webm"))
        if audio:
            paths.append(audio)
    return paths


def total_ms(video):
    """Use known video length only for display, never for preview seeking."""
    parts = str(video.get("duration", "")).split(":")
    if not all(part.isdecimal() for part in parts):
        return 0
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds * 1000


class PlaybackManager:
    """Prepare media outside the download lock. Stop players before closing."""

    def __init__(self, queue):
        self.queue = queue
        self.temp = TemporaryDirectory(prefix="youtube-preview-",
                                       ignore_cleanup_errors=True)
        self.cache = {}
        self.lock = Lock()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self.lock:
            self.cache.clear()
            self.temp.cleanup()

    def lookup(self, number):
        job = self.queue.playback_job(number)
        identity = ":".join(map(str, (job["playback_id"], *job["key"])))
        return job, identity

    def position(self, number):
        return self.queue.store.playback_position(self.lookup(number)[1])

    def prepare(self, number, *, preview=False):
        """Run on a worker for GUI callers. Only one remux runs at a time."""
        with self.lock:
            job, identity = self.lookup(number)
            video = job["key"][1] == "mp4"
            if job["state"] == "completed":
                if preview:
                    raise ValueError("Download complete. Use play instead.")
                path = Path(job["detail"]).resolve(strict=True)
                if path.suffix.lower() != "." + job["key"][1]:
                    raise ValueError("Unexpected media format.")
                verify(path, video)
                duration = ffmpeg([path], ["-c", "copy", "-f", "null", "-"])
                return Media(number, identity, path, path, False, duration,
                             duration, self.has_audio(path) if video else True)

            paths = partial_sources(job)
            stats = [path.stat() for path in paths]
            key = tuple((p, s.st_size, s.st_mtime_ns, s.st_ino)
                        for p, s in zip(paths, stats))
            previous = self.cache.get(identity)
            if previous and previous[0] == key and previous[1].path.exists():
                return previous[1]

            root = Path(self.temp.name)
            size = sum(s.st_size for s in stats)
            if shutil.disk_usage(root).free < size * 2.1 + 1024**2:
                raise OSError("Not enough temporary disk space for a preview.")
            target = root / (uuid4().hex + (".mkv" if video else ".mka"))
            try:
                with TemporaryDirectory(dir=root) as scratch:
                    # Copy only bytes present at inspection time. A growing
                    # download must never keep the preview reader running.
                    copies = []
                    for path, stat in zip(paths, stats):
                        copy = Path(scratch) / path.name
                        with path.open("rb") as src, copy.open("xb") as dst:
                            remaining = stat.st_size
                            while remaining:
                                block = src.read(min(remaining, 1024**2))
                                if not block:
                                    raise OSError("Media changed. Try again.")
                                dst.write(block)
                                remaining -= len(block)
                        copies.append(copy)
                    available, audio = self.remux(copies, target, video)
                media = Media(number, identity, paths[0], target, True,
                              available, total_ms(job["video"]), audio)
            except (RuntimeError, OSError) as error:
                target.unlink(missing_ok=True)
                if isinstance(error, OSError):
                    raise
                raise RuntimeError(
                    "Cannot build a playable preview. Download more data "
                    "for missing metadata or frames, and check free space."
                ) from error

            self.cache[identity] = key, media
            if previous:
                try:
                    previous[1].path.unlink(missing_ok=True)
                except PermissionError:
                    pass  # Windows may still have the previous preview open.
            return media

    @staticmethod
    def has_audio(path):
        try:
            verify(path, False)
            return True
        except RuntimeError:
            return False

    def remux(self, copies, target, video):
        """Preserve timestamps and codecs. Fall back to silent video."""
        if len(copies) == 2 and self.has_audio(copies[1]):
            try:
                duration = ffmpeg(copies, [
                    "-map", "0:v:0", "-map", "1:a:0", "-shortest",
                    "-c", "copy", str(target)
                ])
                verify(target, True)
                verify(target, False)
                return duration, True
            except RuntimeError:
                target.unlink(missing_ok=True)
        mapping = ["-map", "0:v:0", "-map", "0:a:0?"] if video else [
            "-map", "0:a:0"
        ]
        duration = ffmpeg(copies[:1], mapping + ["-c", "copy", str(target)])
        verify(target, video)
        return duration, self.has_audio(target) if video else True

    def play_prepared(self, media, qt_player=None, *, external=False):

        """Open prepared media using the preferred player."""

        # Use the built-in player when supplied by the frontend
        if not external and qt_player is not None:

            if self.queue.settings.get("preferred_player") == "built-in":

                qt_player.play(media)

                return

        # The terminal uses the operating system's media player
        launch(media.path)

    def command(self, action, number):
        """External programs do not expose position updates to this app."""
        try:
            if action == "position":
                return self.position(number) or "No built-in playback history."
            if action == "folder":
                job, _ = self.lookup(number)
                path = (Path(job["detail"]) if job["state"] == "completed"
                        else partial_sources(job)[0])
                launch(path.parent)
                return str(path.parent)
            media = self.prepare(number, preview=action == "preview")
            self.play_prepared(media, external=action == "open")
            return f"Opened {media.path} ({media.available_ms / 1000:.1f}s)"
        except sqlite3.Error as error:
            raise RuntimeError("Playback history unavailable.") from error
