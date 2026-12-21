import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend.download_manager import DownloadManager
from backend.playback_manager import PlaybackManager
from backend.qt_playback import QtPlayback
from backend.recovery_manager import recover


class SettingsIntegrationTests(unittest.TestCase):

    def setUp(self):

        # Use a temporary database for every test
        temp = TemporaryDirectory()

        self.addCleanup(temp.cleanup)

        self.path = Path(temp.name) / "test.db"

        self.q = DownloadManager(database_path=self.path)

        self.addCleanup(self.q.close, pause=True)

        self.s = self.q.settings

    def test_limit_and_restart(self):

        self.s.command("settings set max_active 2")

        self.assertEqual(self.q.limit, 2)

        self.s.set("volume", 75)

        self.q.close()

        other = DownloadManager(database_path=self.path)

        self.addCleanup(other.close, pause=True)

        self.assertEqual(other.limit, 2)

        self.assertEqual(other.settings.get("volume"), 75)

    def test_folder(self):

        folder = self.path.parent / "My Videos"

        folder.mkdir()

        self.s.command(f"settings set video_directory {folder}")

        self.assertEqual(
            self.s.destination("mp4"),
            str(folder)
        )

        folder.rmdir()

        with self.assertRaises(ValueError):

            self.s.destination("mp4")

    def test_invalid_values(self):

        for key, value in [

            ("volume", 150),
            ("max_active", 4),
            ("muted", "false"),
            ("playback_speed", 1.7)

        ]:

            with self.assertRaises(ValueError):

                self.s.set(key, value)

    def test_recovery_off(self):

        self.s.set("auto_recovery", False)

        queue = Mock(

            settings=self.s,

            jobs={1: {"state": "network_error"}}

        )

        with self.q.lock:

            recover(queue)

        self.assertEqual(

            queue.jobs[1]["state"],

            "interrupted"

        )

    def test_player_choice(self):

        qt = Mock()

        with PlaybackManager(self.q) as player:

            player.play_prepared("sample", qt)

            qt.play.assert_called_once_with("sample")

            self.s.set("preferred_player", "external")

            with patch("backend.playback_manager.launch") as launch:

                player.play_prepared(Mock(), qt)

                launch.assert_called_once()
