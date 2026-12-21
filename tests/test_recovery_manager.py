"""Offline recovery tests with real SQLite storage and controlled workers."""

import errno
import socket
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.download_manager import DownloadManager
from backend.downloader import download_media
from backend.recovery_manager import is_temporary
from database.database import QueueStore


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.path = self.folder / "test.db"
        self.clock = self.enterContext(
            patch("backend.recovery_manager.time", return_value=100)
        )
        self.timer = self.enterContext(patch("backend.recovery_manager.Timer"))
        self.worker = self.enterContext(patch("backend.download_manager.Thread"))
        self.engine = self.enterContext(
            patch("backend.download_manager.download_media")
        )
        self.queue = self.restart()

    def restart(self):
        return DownloadManager(database_path=self.path)

    def add(self, number=1):
        video = {
            "id": f"{number:011d}", "title": "Example",
            "mp4": {720: {"format_ids": ["22"]}},
            "mp3": {}, "lower_option": None,
        }
        return self.queue.add(video, "mp4", 720, folder=self.folder)

    def run_worker(self, outcome):
        # Run the exact worker selected by the scheduler outside its lock.
        self.engine.side_effect = [outcome]
        worker = self.worker.call_args.kwargs
        worker["target"](*worker["args"])

    def countdown(self):
        self.add()
        self.run_worker(TimeoutError())
        return self.timer.call_args.args[1]

    def test_recovery_and_queue_order(self):
        self.add()
        self.add(2)
        self.run_worker(ConnectionError())
        self.assertEqual(self.queue.jobs[2]["state"], "downloading")
        wake = self.timer.call_args.args[1]
        self.queue.set_limit(1)
        self.timer.assert_called_once()
        wake()
        wake()
        self.assertEqual(list(self.queue.waiting), [1])
        self.run_worker("second.mp4")
        self.run_worker("first.mp4")
        self.assertEqual(self.queue.jobs[1]["state"], "completed")
        self.assertFalse(self.engine.call_args.kwargs["retry"])
        self.assertEqual(self.restart().running, 0)

    def test_delays_limit_and_manual_retry(self):
        self.add()
        for attempt, delay in enumerate((5, 15, 30), 1):
            self.run_worker(RuntimeError("HTTP Error 503"))
            self.assertEqual(self.queue.running, 0)
            seconds, wake = self.timer.call_args.args
            self.assertEqual(seconds, delay)
            self.assertEqual(self.queue.jobs[1]["attempts"], attempt)
            wake()
        self.run_worker(TimeoutError())
        self.assertEqual(self.timer.call_count, 3)
        self.assertEqual(self.queue.jobs[1]["state"], "failed")
        self.queue.control("retry", 1)
        self.assertEqual(self.queue.jobs[1]["attempts"], 0)

    def test_temporary_errors(self):
        for code in (408, 500, 502, 503, 504):
            self.assertTrue(is_temporary(RuntimeError(f"HTTP Error {code}")))
        self.assertTrue(is_temporary(socket.gaierror(socket.EAI_AGAIN, "DNS")))
        self.assertTrue(is_temporary(OSError(errno.ENETUNREACH, "offline")))

    def test_permanent_errors(self):
        self.add()
        for error in (
            ValueError("Invalid URL"), RuntimeError("Video unavailable"),
            RuntimeError("Unsupported format"), PermissionError(),
            OSError(errno.ENOSPC, "Full"), RuntimeError("HTTP Error 403"),
        ):
            self.run_worker(error)
            self.assertEqual(self.queue.jobs[1]["state"], "failed")
            self.timer.assert_not_called()
            self.queue.control("retry", 1)

    def test_pause_countdown(self):
        wake = self.countdown()
        self.queue.control("pause", 1)
        self.timer.return_value.cancel.assert_called_once()
        wake()
        self.assertEqual(self.restart().jobs[1]["state"], "paused")
        self.queue.control("resume", 1)
        self.assertEqual(self.queue.running, 1)

    def test_cancel_countdown(self):
        wake = self.countdown()
        self.queue.control("cancel", 1)
        self.timer.return_value.cancel.assert_called_once()
        wake()
        self.assertEqual(self.restart().jobs[1]["state"], "cancelled")

    def test_database_and_remaining_delay(self):
        wake = self.countdown()
        self.queue.set_limit(2)
        self.assertTrue(self.queue.close())
        wake()
        self.assertEqual(self.queue.running, 0)
        self.clock.return_value = 103
        restored = self.restart()
        self.assertEqual(self.timer.call_args.args[0], 2)
        self.assertEqual(restored.limit, 2)
        job = restored.jobs[1]
        self.assertEqual(job["attempts"], 1)
        self.assertEqual(job["retry_at"], 105)
        self.assertEqual(job["key"][1:], ("mp4", 720))
        self.assertIn(720, job["video"]["mp4"])
        self.timer.call_args.args[1]()
        self.assertEqual(restored.running, 1)

    def test_crash_during_download(self):
        self.add()
        self.add(2)
        self.add(3)
        restored = self.restart()
        self.assertEqual(restored.jobs[1]["state"], "retry_wait")
        self.assertEqual(restored.jobs[2]["state"], "downloading")
        self.assertEqual(list(restored.waiting), [3])
        self.assertEqual(len(restored.jobs), 3)

    def test_partial_after_crash_requires_confirmation(self):
        self.add()
        work = self.folder / ".partial" / "00000000001_720p_22"
        work.mkdir(parents=True)
        partial = work / "media.mp4.part"
        partial.write_bytes(b"progress")
        restored = self.restart()
        self.timer.call_args.args[1]()
        self.engine.side_effect = download_media
        with patch("backend.downloader.YoutubeDL") as client:
            restored._run(restored.jobs[1])
            client.assert_not_called()
        self.assertEqual(restored.jobs[1]["state"], "interrupted")
        with self.assertRaises(ValueError):
            restored.control("retry", 1)
        restored.control("retry", 1, confirm_restart=True)
        self.assertTrue(restored.jobs[1]["retry"])
        self.assertFalse(QueueStore(self.path).load()[0][1]["retry"])
        self.assertEqual(partial.read_bytes(), b"progress")

    def test_cancel_keeps_files(self):
        self.add()
        work = self.folder / ".partial" / "track"
        work.mkdir(parents=True)
        partial = work / "media.mp4.part"
        partial.write_bytes(b"progress")

        def fail(*args, on_progress, **kwargs):
            on_progress({"filename": str(partial)})
            raise TimeoutError()

        self.engine.side_effect = fail
        self.queue._run(self.queue.jobs[1])
        self.timer.assert_not_called()
        self.queue.control("cancel", 1)
        self.assertEqual(partial.read_bytes(), b"progress")

    def test_real_timer_and_worker(self):
        finished = threading.Event()

        self.add()
        workers = []

        def make_worker(**kwargs):
            worker = threading.Thread(**kwargs)
            workers.append(worker)
            finished.set()
            return worker

        with patch("backend.recovery_manager.Timer", threading.Timer), \
                patch("backend.download_manager.Thread", make_worker), \
                patch("backend.recovery_manager.DELAYS", (0,)):
            self.engine.side_effect = [TimeoutError(), "done.mp4"]
            self.queue._run(self.queue.jobs[1])
            self.assertTrue(finished.wait(5))
            # The timer releases the lock after starting the worker.
            self.queue.snapshot()
            workers[0].join(5)
            self.assertEqual(self.queue.snapshot()[0][4], "completed")
