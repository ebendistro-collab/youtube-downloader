"""Generate local media with the project's bundled FFmpeg."""

import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from imageio_ffmpeg import get_ffmpeg_exe

from backend.download_manager import DownloadManager
from backend.playback_manager import PlaybackManager, launch
from database.database import QueueStore


class PlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.video = cls.root / "test.mp4"
        cls.audio = cls.root / "test.mp3"
        cls.track = cls.root / "track.m4a"
        subprocess.run([
            get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc2=size=96x64:rate=12:duration=3", "-f", "lavfi", "-i",
            "sine=duration=3", "-map", "0:v", "-c:v", "mpeg4",
            "-movflags", "+faststart", str(cls.video),
            "-map", "1:a", str(cls.audio), "-map", "1:a", str(cls.track)
        ], check=True)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.db = self.folder / "queue.db"
        self.queue = DownloadManager(database_path=self.db)
        self.service = self.enterContext(PlaybackManager(self.queue))
        self.enterContext(patch("backend.download_manager.Thread"))

    def add(self, audio=False, separate=False):
        ids = ["136", "140"] if separate else ["22"]
        video = {
            "title": "Local", "id": "abcdefghijk", "duration": "0:03",
            "mp4": {720: {"format_ids": ids}},
            "mp3": {128: {"format_ids": ids}}, "lower_option": None,
        }
        fmt, quality = ("mp3", 128) if audio else ("mp4", 720)
        self.queue.add(video, fmt, quality, folder=self.folder)
        label = "128kbps" if audio else "720p"
        name = f"abcdefghijk_{label}_{'+'.join(ids)}"
        work = self.folder / ".partial" / name
        work.mkdir(parents=True, exist_ok=True)
        return work

    def complete(self, path):
        self.add(audio=path.suffix == ".mp3")
        engine = "backend.download_manager.download_media"
        with patch(engine, return_value=path):
            self.queue._run(self.queue.jobs[1])

    def test_mp4(self):
        self.complete(self.video)
        media = self.service.prepare(1)
        self.assertFalse(media.partial)
        self.assertGreater(media.available_ms, 2500)

    def test_mp3(self):
        self.complete(self.audio)
        self.assertTrue(self.service.prepare(1).has_audio)

    def test_missing(self):
        self.complete(self.folder / "absent.mp4")
        with self.assertRaises(FileNotFoundError):
            self.service.prepare(1)

    def test_corrupt(self):
        bad = self.folder / "bad.mp4"
        self.complete(bad)
        for data in (b"invalid", self.video.read_bytes()[:64]):
            bad.write_bytes(data)
            with self.assertRaises(RuntimeError):
                self.service.prepare(1)

    def test_active_video_cache_and_cleanup(self):
        source = self.add() / "media.mp4.part"
        data = self.video.read_bytes()
        source.write_bytes(data[:len(data) // 2])
        media = self.service.prepare(1)
        self.assertLess(media.available_ms, media.duration_ms)
        self.assertGreater(media.available_ms, 0)
        self.assertIs(media, self.service.prepare(1))
        self.assertEqual(self.queue.running, 1)
        self.service.close()
        self.assertFalse(media.path.exists())
        self.assertEqual(source.read_bytes(), data[:len(data) // 2])

    def test_partial_audio(self):
        source = self.add(audio=True) / "media.mp3.part"
        source.write_bytes(self.audio.read_bytes()[:12000])
        media = self.service.prepare(1)
        self.assertTrue(media.has_audio)
        self.assertLess(media.available_ms, 3000)

    def test_unplayable(self):
        work = self.add()
        (work / "media.mp4.part").write_bytes(b"missing header")
        shutil.copy(self.video, work / "media.f999.mp4")
        with self.assertRaisesRegex(RuntimeError, "Download more"):
            self.service.prepare(1)

    def test_separate_tracks(self):
        work = self.add(separate=True)
        shutil.copy(self.video, work / "media.f136.mp4")
        shutil.copy(self.track, work / "media.f140.m4a.part")
        self.assertTrue(self.service.prepare(1).has_audio)

    def test_low_space(self):
        shutil.copy(self.video, self.add() / "media.mp4.part")
        with patch("backend.playback_manager.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaisesRegex(OSError, "disk space"):
                self.service.prepare(1)

    def test_history_restart_and_id_reuse(self):
        self.complete(self.video)
        media = self.service.prepare(1)
        self.queue.store.save_position(media, 1100)
        restored = DownloadManager(database_path=self.db)
        with PlaybackManager(restored) as service:
            self.assertEqual(service.position(1)["position_ms"], 1100)
        restored.control("remove", 1)
        self.queue = DownloadManager(database_path=self.db)
        with PlaybackManager(self.queue) as service:
            self.add()
            self.assertIsNone(service.position(1))

    def test_launch(self):
        with patch("backend.playback_manager.subprocess.run") as run:
            commands = (("linux", "xdg-open"), ("darwin", "open"))
            for platform, command in commands:
                with patch("sys.platform", platform):
                    launch(self.audio)
                    self.assertEqual(run.call_args.args[0][0], command)
            run.side_effect = FileNotFoundError()
            with patch("sys.platform", "linux"), self.assertRaises(
                RuntimeError
            ):
                launch(self.root)
        with patch("sys.platform", "win32"), patch(
            "os.startfile", create=True
        ) as start:
            launch(self.audio)
            start.assert_called_once()

    def test_recovery_unchanged(self):
        work = self.add()
        shutil.copy(self.video, work / "media.mp4.part")
        with patch("backend.recovery_manager.Timer"), patch(
            "backend.download_manager.download_media", side_effect=TimeoutError
        ):
            self.queue._run(self.queue.jobs[1])
            self.service.prepare(1)
            jobs, waiting, _ = QueueStore(self.db).load()
            self.assertEqual(jobs[1]["state"], "retry_wait")
            self.assertEqual(waiting, [])

    def test_qt_controls_and_resume(self):
        from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
        from PySide6.QtMultimedia import QVideoSink
        from backend.qt_playback import QtPlayback

        app = QCoreApplication.instance() or QCoreApplication([])
        self.assertIsNotNone(app)
        self.complete(self.video)
        media = self.service.prepare(1)
        self.queue.store.save_position(media, 1200)
        # A silent video sink exercises Qt without a window or sound server.
        with patch("backend.qt_playback.QAudioOutput"), patch.object(
            QtPlayback, "_attach_audio"
        ):
            player = QtPlayback(self.queue.store)
        sink = QVideoSink()
        player.player.setVideoSink(sink)
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        errors = []
        player.failed.connect(errors.append)
        player.failed.connect(loop.quit)
        player.ended.connect(loop.quit)
        player.set_volume(25)
        player.set_muted(True)
        player.audio.setMuted.assert_called_with(True)
        player.set_muted(False)
        for rate in player.speeds:
            player.set_speed(rate)
        with self.assertRaises(ValueError):
            player.set_speed(3)
        positions = []
        player.player.positionChanged.connect(positions.append)
        seeks = []

        def exercise_controls(frame):
            if seeks or not frame.isValid():
                return
            player.pause()
            player.seek(-10000)
            seeks.append(player.position_ms)
            player.seek(1000)
            seeks.append(player.position_ms)
            player.resume()

        sink.videoFrameChanged.connect(exercise_controls)
        try:
            timer.start(30000)
            player.play(media)
            loop.exec()
            self.assertFalse(errors)
            self.assertEqual(seeks, [0, 1000])
            self.assertTrue(positions)
            self.assertTrue(any(1100 <= p <= 1400 for p in positions))
            self.assertTrue(self.service.position(1)["completed"])
        finally:
            player.stop()
            timer.stop()
        self.assertTrue(player.player.source().isEmpty())
