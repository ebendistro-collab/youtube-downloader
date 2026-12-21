"""Widget-free Qt playback. Call from the application's event-loop thread."""

import sqlite3
from config.settings import SettingsManager
from time import monotonic

from PySide6.QtCore import QCoreApplication, QObject, QThread, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class QtPlayback(QObject):
    """Bind a prepared Media object to Qt. The frontend owns video output."""

    speeds = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
    ended = Signal()
    failed = Signal(str)
    fullscreen_requested = Signal(bool)

    def __init__(self, store):
        app = QCoreApplication.instance()
        if app is None or QThread.currentThread() != app.thread():
            raise RuntimeError("Use the Qt application thread.")
        super().__init__()
        self.store = store
        self.settings = SettingsManager(path=store.path)
        self.media = None
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self._attach_audio()
        self.player.positionChanged.connect(self._changed)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(self._error)
        app.aboutToQuit.connect(self.stop)

    def _attach_audio(self):
        self.player.setAudioOutput(self.audio)

    @property
    def position_ms(self):
        return self.player.position()

    @property
    def available_ms(self):
        if not self.media:
            return 0
        limit = self.media.available_ms
        return min(limit, self.player.duration() or limit)

    @property
    def duration_ms(self):
        return self.media.duration_ms if self.media else 0

    def play(self, media):
        """Restore only after Qt has loaded the source and can seek."""
        self.stop()
        prefs = self.settings.all()

        # Apply saved media preferences
        self.set_volume(prefs["volume"])

        self.set_muted(prefs["muted"])

        self.set_speed(prefs["playback_speed"])

        # Restore playback position only when enabled
        history = None

        if prefs["remember_position"]:

            history = self.store.playback_position(media.identity)
        self.pending = 0
        if history and not history["completed"]:
            self.pending = min(history["position_ms"], media.available_ms)
        self.last_write = monotonic()
        self.media = media
        self.player.setSource(QUrl.fromLocalFile(str(media.path.absolute())))
        self.player.play()

    def _status(self, status):
        if not self.media:
            return
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            if self.pending and self.player.isSeekable():
                self.player.setPosition(min(self.pending, self.available_ms))
            self.pending = None
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._save(self.available_ms, True)
            self.media = None
            self.player.setSource(QUrl())
            self.ended.emit()

    def _error(self, error, message):
        self.failed.emit(message)

    def _changed(self, position):
        if self.media and monotonic() - self.last_write >= 10:
            self._save(position)

    def _save(self, position, completed=False):
        if not self.media or self.pending is not None:
            return
        self.last_write = monotonic()
        try:
            if self.settings.get("remember_position"):

                self.store.save_position(self.media, position, completed)
        except sqlite3.Error as error:
            self.failed.emit(str(error))

    def pause(self):
        self.player.pause()
        self._save(self.position_ms)

    def resume(self):
        if self.media:
            self.player.play()

    def stop(self):
        self._save(self.position_ms)
        self.media = None
        self.player.stop()
        self.player.setSource(QUrl())

    def seek(self, delta_ms):
        """Positive offsets go forward, negative offsets go backward."""
        if not self.player.isSeekable():
            raise RuntimeError("This media is not seekable.")
        target = max(0, min(self.available_ms, self.position_ms + delta_ms))
        self.player.setPosition(target)

    def set_volume(self, percent):
        self.audio.setVolume(max(0, min(100, percent)) / 100)

    def set_muted(self, muted):
        self.audio.setMuted(muted)

    def set_speed(self, rate):
        if rate not in self.speeds:
            raise ValueError("Unsupported playback speed.")
        self.player.setPlaybackRate(rate)

    def set_video_output(self, output):
        self.player.setVideoOutput(output)

    def request_fullscreen(self, enabled):
        self.fullscreen_requested.emit(enabled)
