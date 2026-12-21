"""Offline metadata and Qt regression checks. Never start a real download."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from backend.download_manager import DownloadManager
from backend.video_info import VideoLookupError, get_video_info
from frontend.download_panel import DownloadWindow

# Discovery imports all test modules before running playback tests. Share
# a widget-capable application so playback also uses this Qt event loop.
APP = QApplication.instance() or QApplication([])

URL = "https://youtu.be/abcdefghijk"
DATA = {
    "id": "abcdefghijk", "title": "Sample", "duration": 10,
    "formats": [
        {"format_id": str(q), "ext": "mp4", "vcodec": "h264",
         "acodec": "aac", "height": 800 if q == 1080 else q,
         "format_note": f"{q}p", "filesize": 500}
        for q in (480, 720, 1080)
    ],
}
OK = subprocess.CompletedProcess([], 0, json.dumps(DATA).encode(), b"")


class Extraction(unittest.TestCase):
    def setUp(self):
        self.run_cli = self.enterContext(patch("backend.video_info.subprocess.run"))
        self.run_cli.return_value = OK

    def test_success(self):
        video = get_video_info(URL)
        command = self.run_cli.call_args.args[0]
        self.assertEqual(command[:3], [sys.executable, "-m", "yt_dlp"])
        self.assertIn("--ignore-config", command)
        self.assertEqual(command[-1], "https://www.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(video["title"], "Sample")
        self.assertEqual(self.run_cli.call_args.kwargs["timeout"], 45)

    def test_mp4_widescreen(self):
        options = get_video_info(URL)["mp4"]
        for quality in (480, 720, 1080):
            self.assertEqual(options[quality]["format_ids"], [str(quality)])
            self.assertEqual(options[quality]["estimated_bytes"], 500)

    def test_mp3(self):
        options = get_video_info(URL)["mp3"]
        for rate in (128, 192, 320):
            self.assertEqual(options[rate]["estimated_bytes"], rate * 1250)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            get_video_info("https://example.invalid/watch?v=abcdefghijk")
        self.run_cli.assert_not_called()

    def test_errors(self):
        for detail, expected in [
            ("Video unavailable", "unavailable"),
            ("Connection refused", "internet connection"),
            ("Read timed out", "timed out"),
            ("WARNING timeout\nSign in to confirm you’re not a bot", "verification"),
        ]:
            with self.subTest(detail=detail):
                self.run_cli.reset_mock()
                self.run_cli.return_value = subprocess.CompletedProcess(
                    [], 1, b"", detail.encode())
                with self.assertRaisesRegex(VideoLookupError, expected):
                    get_video_info(URL)
                self.run_cli.assert_called_once()

    def test_empty_and_malformed(self):
        for data in (b"", b"{", b"null", b"{}", b"[]", b"\xff"):
            with self.subTest(data=data):
                self.run_cli.return_value = subprocess.CompletedProcess([], 0, data, b"")
                with self.assertRaisesRegex(VideoLookupError, "Unable"):
                    get_video_info(URL)


class Preview(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.manager = DownloadManager(database_path=Path(self.folder) / "test.db")
        self.addCleanup(self.manager.close, pause=True)
        with patch("frontend.download_panel.DownloadManager", return_value=self.manager):
            self.window = DownloadWindow()
        self.addCleanup(self.window.deleteLater)
        self.window.url.setText(URL)
        self.run_cli = self.enterContext(patch("backend.video_info.subprocess.run"))
        self.run_cli.return_value = OK

    def finish(self):
        # Wait only in tests. The queued slot needs the main event loop.
        self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
        APP.processEvents()
        self.assertTrue(self.window.check.isEnabled())
        self.assertEqual(self.window.check.text(), "Check link")

    def test_duplicate_and_edit(self):
        w = self.window
        w.check.click()
        self.assertFalse(w.check.isEnabled())
        w.url.returnPressed.emit()
        w.url.setText("https://youtu.be/12345678901")
        self.finish()
        self.run_cli.assert_called_once()
        self.assertIsNone(w.preview.video)
        self.assertIsNone(w.quality.video)
        self.assertIn("changed", w.result.text())

    def test_failure_clears_selection(self):
        w = self.window
        w.check.click()
        self.finish()
        self.assertIsNone(w.quality.choice)
        w.quality.buttons["mp4", 720].click()
        self.assertEqual(w.quality.choice["quality"], 720)
        self.run_cli.return_value = subprocess.CompletedProcess(
            [], 1, b"", b"private details: confirm you're not a bot")
        w.check.click()
        self.finish()
        self.assertIsNone(w.quality.choice)
        self.assertIsNone(w.preview.video)
        self.assertEqual(w.preview.image.text(), "")
        self.assertEqual(w.result.text(), "YouTube requires verification. Please try again later.")

    def test_timeout(self):
        self.run_cli.side_effect = subprocess.TimeoutExpired([], 45)
        self.window.check.click()
        self.finish()
        self.assertIn("timed out", self.window.result.text())

    def test_thumbnail(self):
        from PySide6.QtGui import QImage

        path = Path(self.folder) / "sample.png"
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(0)
        self.assertTrue(image.save(str(path)))
        data = dict(DATA, thumbnail="https://example.invalid/image.png")
        self.run_cli.return_value = subprocess.CompletedProcess(
            [], 0, json.dumps(data).encode(), b"")
        with patch("frontend.video_preview.urlopen") as request:
            request.return_value.__enter__.return_value.read.return_value = path.read_bytes()
            self.window.check.click()
            self.finish()
        label = self.window.preview.image
        self.assertFalse(label.pixmap().isNull())
        self.window.url.clear()
        self.assertTrue(label.pixmap().isNull())

    def test_queue(self):
        w = self.window
        w.check.click()
        self.finish()
        w.quality.buttons["mp3", 192].click()
        # Use the real queue insertion with a temporary folder and no worker.
        with patch.object(self.manager, "_start_next"), patch.object(
            self.manager.settings, "destination", return_value=self.folder
        ), patch.object(w.queue, "display"):
            w.download.click()
        job, = self.manager.jobs.values()
        self.assertEqual(job["key"], ("abcdefghijk", "mp3", 192))
        w.url.clear()
        self.assertIsNone(w.quality.choice)
        self.assertEqual(job["video"]["title"], "Sample")
