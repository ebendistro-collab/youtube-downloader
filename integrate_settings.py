# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 8: SETTINGS INTEGRATION
# ============================================================

import os
import shutil
import subprocess
import sys
import tempfile

from pathlib import Path


# Locate our project directory
root = Path(__file__).resolve().parent

# Store proposed changes before modifying any files
files = {}

# Keep the original source code for verification
originals = {}


# ============================================================
# 1. PREPARE SOURCE CODE CHANGES
# ============================================================

def change(name, old, new):

    """Prepare a change and verify the original code exists."""

    path = root / name

    # Read the original file once
    if path not in files:

        files[path] = originals[path] = path.read_text(
            encoding="utf-8"
        )

    # Stop when the expected code is missing or ambiguous
    if files[path].count(old) != 1:

        raise SystemExit(
            f"Stopped before editing. Check {name}: {old[:65]}"
        )

    # Prepare the replacement in memory
    files[path] = files[path].replace(old, new, 1)


# ============================================================
# 2. IDENTIFY PROJECT COMPONENTS
# ============================================================

manager = "backend/download_manager.py"

engine = "backend/downloader.py"

recovery = "backend/recovery_manager.py"

qt = "backend/qt_playback.py"

player = "backend/playback_manager.py"

config = "config/settings.py"


# ============================================================
# 3. CONNECT THE DOWNLOAD MANAGER
# ============================================================

# Import the Settings Manager into the Download Manager

change(
    manager,

    "from database.database import QueueStore",

    """import sqlite3
from database.database import QueueStore
from config.settings import SettingsManager, DEFAULTS"""
)


# Connect settings to the existing SQLite database

change(
    manager,

    "self.store = QueueStore(database_path)",

    """self.store = QueueStore(database_path)
        self.settings = SettingsManager(queue=self)"""
)


# Preserve the original destinations of older download records

change(
    manager,

    "self.waiting = deque(waiting)",

    """self.waiting = deque(waiting)

        # Preserve destinations of existing downloads
        for job in self.jobs.values():
            if not job.get("folder"):
                key = "video_directory" if job["key"][1] == "mp4" else "audio_directory"
                job["folder"] = DEFAULTS[key]"""
)


# Retrieve the configured destination for each new download

change(
    manager,

    'key = (choice["id"], output, quality)',

    '''key = (choice["id"], output, quality)

        # Use the configured destination for new downloads
        if folder is None:
            size = choice.get("estimated_bytes") or 0
            folder = self.settings.destination(output, size)'''
)


# ============================================================
# 4. ADD SETTINGS COMMANDS TO THE DOWNLOAD MANAGER
# ============================================================

# Preserve capital letters and spaces in directory names

change(
    manager,

    'parts = input("queue> ").lower().split()',

    '''line = input("queue> ").strip()

            parts = line.lower().split()

            # Process settings commands separately
            if parts and parts[0] == "settings":
                print(queue.settings.command(line))
                continue'''
)


# Include settings in the available terminal commands

change(
    manager,

    "Commands: add, list,",

    "Commands: settings, add, list,"
)


# Handle SQLite errors in the terminal

change(
    manager,

    "except (ValueError, RuntimeError, OSError) as error:",

    "except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:"
)


# ============================================================
# 5. CONNECT THE DOWNLOAD ENGINE
# ============================================================

change(
    engine,

    "from pathlib import Path",

    """from pathlib import Path
from config.settings import SettingsManager, check_folder"""
)


# Retrieve the user's download location

change(
    engine,

    "destination = Path(folder).expanduser() if folder else default",

    """if folder is None:
        size = choice.get("estimated_bytes") or 0
        folder = SettingsManager().destination(output, size)

    destination = Path(folder).expanduser()"""
)


# Verify that the destination is still available before downloading

change(
    engine,

    "destination.mkdir(parents=True, exist_ok=True)",

    "check_folder(destination, create=destination == default)"
)


# ============================================================
# 6. CONNECT THE RECOVERY MANAGER
# ============================================================

# Recheck recovery timers when preferences change

change(
    config,

    'self.queue.set_limit(clean["max_active"])',

    '''self.queue.set_limit(clean["max_active"])

        elif self.queue is not None and (
            {"auto_recovery", "max_retries", "retry_delays"} & clean.keys()
        ):
            # The database transaction has already completed
            with self.queue.lock:
                self.queue._start_next()'''
)


# Retrieve recovery settings from SQLite

change(
    recovery,

    "for number, job in queue.jobs.items():",

    """settings = getattr(queue, "settings", None)

    delays = DELAYS

    if settings is not None:

        prefs = settings.all()

        from config.settings import DEFAULTS

        # Retrieve the user's configured retry delays
        schedule = prefs["retry_delays"]

        # Use the Recovery Manager's original schedule
        # when the user is using default settings
        if schedule == DEFAULTS["retry_delays"]:
            schedule = DELAYS

        # Respect the maximum number of retries
        delays = schedule[:prefs["max_retries"]]    

        if not prefs["auto_recovery"]:

            delays = []

    for number, job in queue.jobs.items():"""
)


# Stop automatic retries when disabled by the user

change(
    recovery,

    'state = job["state"]',

    '''state = job["state"]

        attempts = job.get("attempts", 0)

        # Stop pending timers when recovery is disabled
        if state == "retry_wait" and (
            not delays or attempts > len(delays)
        ):

            stop_timer(job)

            job.update(
                state="interrupted",
                detail="Automatic retry stopped. Use retry."
            )

            continue

        # Preserve interrupted jobs for manual recovery
        if state in ("network_error", "recovering") and not delays:

            job.update(
                state="interrupted",
                detail="Automatic retry off. Use retry."
            )

            continue'''
)


# Replace fixed retry limits with configured limits

change(
    recovery,

    "attempts >= len(DELAYS)",

    "attempts >= len(delays)"
)


# Replace fixed retry delays with configured delays

change(
    recovery,

    "delay = DELAYS[attempts]",

    "delay = delays[attempts]"
)


# Update displayed retry information

change(
    recovery,

    "{len(DELAYS)}",

    "{len(delays)}"
)


# ============================================================
# 7. CONNECT THE BUILT-IN QT PLAYER
# ============================================================

# Import our Settings Manager

change(
    qt,

    "import sqlite3",

    """import sqlite3
from config.settings import SettingsManager"""
)


# Connect the player to the same database

change(
    qt,

    "self.store = store",

    """self.store = store
        self.settings = SettingsManager(path=store.path)"""
)


# Apply volume, mute and playback speed when playback begins

change(
    qt,

    "history = self.store.playback_position(media.identity)",

    """prefs = self.settings.all()

        # Apply saved media preferences
        self.set_volume(prefs["volume"])

        self.set_muted(prefs["muted"])

        self.set_speed(prefs["playback_speed"])

        # Restore playback position only when enabled
        history = None

        if prefs["remember_position"]:

            history = self.store.playback_position(media.identity)"""
)


# Respect the user's playback history preference

change(
    qt,

    "self.store.save_position(self.media, position, completed)",

    """if self.settings.get("remember_position"):

                self.store.save_position(self.media, position, completed)"""
)


# ============================================================
# 8. CONNECT THE PLAYBACK MANAGER
# ============================================================

# Prepare automatic selection between built-in and external
# media players when the graphical frontend becomes available.

change(
    player,

    "    def command(self, action, number):",

    '''    def play_prepared(self, media, qt_player=None, *, external=False):

        """Open prepared media using the preferred player."""

        # Use the built-in player when supplied by the frontend
        if not external and qt_player is not None:

            if self.queue.settings.get("preferred_player") == "built-in":

                qt_player.play(media)

                return

        # The terminal uses the operating system's media player
        launch(media.path)

    def command(self, action, number):'''
)


# Preserve existing terminal playback commands

change(
    player,

    "            launch(media.path)",

    '            self.play_prepared(media, external=action == "open")'
)


# ============================================================
# 9. CREATE SETTINGS INTEGRATION TESTS
# ============================================================

test = root / "tests/test_settings_integration.py"

# Avoid overwriting existing tests
if test.exists():

    raise SystemExit(
        "Settings tests already exist. No files changed."
    )


files[test] = '''import unittest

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
'''


# ============================================================
# 10. CHECK PYTHON SYNTAX
# ============================================================

print("Checking Python syntax...")

for path, code in files.items():

    compile(code, str(path), "exec")

print("Syntax checks passed.")


# ============================================================
# 11. RUN TESTS IN A TEMPORARY PROJECT COPY
# ============================================================

print("Preparing isolated testing environment...")

with tempfile.TemporaryDirectory() as temp:

    stage = Path(temp)

    # Copy the necessary project directories
    for name in (

        "backend",
        "config",
        "database",
        "tests"

    ):

        shutil.copytree(

            root / name,

            stage / name,

            ignore=shutil.ignore_patterns(

                "__pycache__",

                "*.db*"

            )

        )

    # Apply proposed changes to the temporary copy
    for path, code in files.items():

        temporary_file = stage / path.relative_to(root)

        temporary_file.write_text(

            code,

            encoding="utf-8"

        )

    # Create a separate home directory for testing
    home = stage / "home"

    home.mkdir()

    # Prepare the isolated environment
    env = dict(

        os.environ,

        HOME=str(home),

        PYTHONPATH=str(stage),

        QT_QPA_PLATFORM="offscreen"

    )

    print("Running automated tests...")

    # Stop automatically if any test fails
    subprocess.run(

        [

            sys.executable,

            "-m",

            "unittest",

            "discover",

            "-s",

            "tests",

            "-v"

        ],

        cwd=stage,

        env=env,

        check=True

    )


# ============================================================
# 12. CREATE A BACKUP OF THE ORIGINAL CODE
# ============================================================

print("Tests passed. Creating source code backup...")

backup = Path(

    tempfile.mkdtemp(

        prefix="settings-backup-",

        dir=root

    )

)


for path, old in originals.items():

    # Check that the user has not edited a file during testing
    if path.read_text(encoding="utf-8") != old:

        raise SystemExit(

            f"{path} changed during testing. Stopped."

        )

    # Prepare the backup location
    copy = backup / path.relative_to(root)

    copy.parent.mkdir(

        parents=True,

        exist_ok=True

    )

    # Back up the original file
    shutil.copy2(path, copy)


print("Backup location:", backup)


# ============================================================
# 13. INSTALL THE TESTED INTEGRATION
# ============================================================

try:

    # Save the modified source files
    for path in originals:

        path.write_text(

            files[path],

            encoding="utf-8"

        )

    # Create our new automated test file
    with test.open("x", encoding="utf-8") as out:

        out.write(files[test])

# Restore original source files if installation fails
except BaseException:

    for path in originals:

        shutil.copy2(

            backup / path.relative_to(root),

            path

        )

    raise


# ============================================================
# 14. DISPLAY COMPLETION MESSAGE
# ============================================================

print("=" * 55)

print("COMPONENT 8 - SETTINGS INTEGRATION SUCCESSFUL")

print("=" * 55)

print("Download Manager connected.")

print("Download Engine connected.")

print("Recovery Manager connected.")

print("Playback preferences connected.")

print("Original source files backed up.")

print("Automated tests completed.")

print("=" * 55)