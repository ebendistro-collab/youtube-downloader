# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 8: SETTINGS MANAGER
# ============================================================

# Convert Python values into JSON for database storage
import json

# Check available disk space
import shutil

# Manage our SQLite database
import sqlite3

# Automatically close database connections
from contextlib import closing

# Manage files and directories
from pathlib import Path

# Create temporary files for permission testing
from tempfile import TemporaryFile

# Protect settings during simultaneous updates
from threading import Lock


# ============================================================
# 1. DEFAULT APPLICATION SETTINGS
# ============================================================

# Main download directory
ROOT = Path.home() / "Downloads" / "YouTube Downloader"


# Store all default preferences in a dictionary
DEFAULTS = {

    # Download settings
    "max_active": 1,

    "video_directory": str(ROOT / "Videos"),

    "audio_directory": str(ROOT / "Music"),

    # Recovery settings
    "auto_recovery": True,

    "max_retries": 3,

    "retry_delays": [5, 15, 30],

    # Playback settings
    "preferred_player": "built-in",

    "remember_position": True,

    "playback_speed": 1.0,

    "volume": 80,

    "muted": False,

    # Appearance settings
    "theme": "system",

    # Clipboard settings
    "clipboard_monitoring": False,

    # Notification settings
    "notifications": True,

    "notification_sound": True,

    # Application behaviour
    "start_with_os": False,

    "minimise_to_tray": False

}


# ============================================================
# 2. SUPPORTED SETTINGS
# ============================================================

# Settings that represent download directories
DIRECTORIES = (

    "video_directory",

    "audio_directory"

)


# Supported playback speeds
SPEEDS = (

    0.5,

    0.75,

    1.0,

    1.25,

    1.5,

    1.75,

    2.0

)


# ============================================================
# 3. CHECK DOWNLOAD DIRECTORIES
# ============================================================

def check_folder(value, *, create=False, required_bytes=0):

    """Check whether a download directory is usable."""

    # Make sure a directory was provided
    if (
        not isinstance(value, (str, Path))
        or not str(value).strip()
    ):

        raise ValueError("Choose a directory.")

    # Convert the directory into a Path object
    path = Path(value).expanduser()

    # Require a complete directory path
    if not path.is_absolute():

        raise ValueError(
            "Use an absolute directory path."
        )

    # Create the directory when explicitly requested
    if create:

        path.mkdir(
            parents=True,
            exist_ok=True
        )

    # Check that the directory exists
    if not path.is_dir():

        raise ValueError(
            f"Directory unavailable: {path}"
        )

    # Create a temporary file to test write permissions.
    # Python removes this temporary file automatically.

    with TemporaryFile(dir=path) as probe:

        probe.write(b"x")

        probe.flush()

    # Check whether sufficient disk space is available
    if shutil.disk_usage(path).free < required_bytes:

        raise ValueError(
            f"Insufficient free space in {path}"
        )

    # Return the validated directory
    return str(path)


# ============================================================
# 4. VALIDATE APPLICATION SETTINGS
# ============================================================

def validate(name, value):

    """Validate a setting before saving it."""

    # Reject unsupported settings
    if name not in DEFAULTS:

        raise ValueError(
            f"Unknown setting: {name}"
        )

    # --------------------------------------------------------
    # DIRECTORY VALIDATION
    # --------------------------------------------------------

    if name in DIRECTORIES:

        if (
            isinstance(value, (str, Path))
            and str(value).strip()
        ):

            path = Path(value).expanduser()

            if path.is_absolute():

                return str(path)

    # --------------------------------------------------------
    # BOOLEAN SETTINGS
    # --------------------------------------------------------

    elif type(DEFAULTS[name]) is bool:

        # Only accept True or False
        if type(value) is bool:

            return value

    # --------------------------------------------------------
    # SIMULTANEOUS DOWNLOAD LIMIT
    # --------------------------------------------------------

    elif name == "max_active":

        if type(value) is int and 1 <= value <= 3:

            return value

    # --------------------------------------------------------
    # VOLUME VALIDATION
    # --------------------------------------------------------

    elif name == "volume":

        if type(value) is int and 0 <= value <= 100:

            return value

    # --------------------------------------------------------
    # MAXIMUM RETRY VALIDATION
    # --------------------------------------------------------

    elif name == "max_retries":

        if type(value) is int and value >= 0:

            return value

    # --------------------------------------------------------
    # RETRY DELAY VALIDATION
    # --------------------------------------------------------

    elif name == "retry_delays":

        if isinstance(value, list) and all(

            type(n) is int and n > 0

            for n in value

        ):

            return value

    # --------------------------------------------------------
    # PLAYBACK SPEED VALIDATION
    # --------------------------------------------------------

    elif name == "playback_speed":

        if (
            type(value) in (int, float)
            and value in SPEEDS
        ):

            return float(value)

    # --------------------------------------------------------
    # THEME VALIDATION
    # --------------------------------------------------------

    elif name == "theme":

        if value in ("light", "dark", "system"):

            return value

    # --------------------------------------------------------
    # MEDIA PLAYER VALIDATION
    # --------------------------------------------------------

    elif name == "preferred_player":

        if value in ("built-in", "external"):

            return value

    # Reject incorrect values
    raise ValueError(

        f"Invalid value for {name}: {value!r}"

    )


# ============================================================
# 5. SETTINGS MANAGER CLASS
# ============================================================

class SettingsManager:

    # --------------------------------------------------------
    # INITIALISE THE SETTINGS MANAGER
    # --------------------------------------------------------

    def __init__(self, path=None, queue=None):

        # Use the existing queue database when provided
        if path is None and queue is not None:

            path = queue.store.path

        # Otherwise use our normal application database
        self.path = (

            Path(path)

            if path

            else Path.home()
            / ".youtube-downloader"
            / "downloads.db"

        )

        # Store a reference to the download manager
        self.queue = queue

        # Protect simultaneous settings updates
        self.lock = Lock()

        # Create the database directory if required
        self.path.parent.mkdir(

            parents=True,

            exist_ok=True

        )

        # Connect to SQLite
        with closing(self.connect()) as db, db:

            # Create a table for application preferences
            db.execute("""

                CREATE TABLE IF NOT EXISTS app_settings (

                    name TEXT PRIMARY KEY,

                    value TEXT NOT NULL

                )

            """)

            # Preserve the existing queue settings table
            db.execute("""

                CREATE TABLE IF NOT EXISTS queue_settings (

                    id INTEGER PRIMARY KEY CHECK (id = 1),

                    max_active INTEGER NOT NULL
                    CHECK (max_active BETWEEN 1 AND 3),

                    waiting TEXT NOT NULL

                )

            """)

    # --------------------------------------------------------
    # 6. CONNECT TO SQLITE
    # --------------------------------------------------------

    def connect(self):

        """Create a database connection."""

        return sqlite3.connect(

            self.path,

            timeout=5

        )

    # --------------------------------------------------------
    # 7. READ SAVED SETTINGS
    # --------------------------------------------------------

    def _read(self, db):

        """Load application preferences from SQLite."""

        # Start with an independent copy of default settings
        values = {

            **DEFAULTS,

            "retry_delays": DEFAULTS["retry_delays"].copy()

        }

        # Retrieve saved preferences
        for name, raw in db.execute(

            "SELECT name, value FROM app_settings"

        ):

            # Ignore unknown preferences.
            # Download limits have their own existing table.

            if name not in DEFAULTS or name == "max_active":

                continue

            try:

                # Convert JSON text back into Python values
                values[name] = validate(

                    name,

                    json.loads(raw)

                )

            except (ValueError, TypeError):

                # Do not silently redirect downloads when
                # an existing directory preference is invalid.

                if name in DIRECTORIES:

                    values[name] = None

        # Retrieve the existing simultaneous download limit
        row = db.execute("""

            SELECT max_active

            FROM queue_settings

            WHERE id = 1

        """).fetchone()

        # Preserve the user's existing download limit
        if row and row[0] in (1, 2, 3):

            values["max_active"] = validate(

                "max_active",

                row[0]

            )

        # Restore consistent recovery defaults if necessary
        if values["max_retries"] > len(values["retry_delays"]):

            values["max_retries"] = DEFAULTS["max_retries"]

            values["retry_delays"] = (
                DEFAULTS["retry_delays"].copy()
            )

        return values

    # --------------------------------------------------------
    # 8. RETRIEVE ALL SETTINGS
    # --------------------------------------------------------

    def all(self):

        """Return all application preferences."""

        with closing(self.connect()) as db:

            db.execute("BEGIN")

            return self._read(db)

    # --------------------------------------------------------
    # 9. RETRIEVE ONE SETTING
    # --------------------------------------------------------

    def get(self, name):

        """Retrieve an individual preference."""

        if name not in DEFAULTS:

            raise ValueError(
                f"Unknown setting: {name}"
            )

        return self.all()[name]

    # --------------------------------------------------------
    # 10. UPDATE ONE SETTING
    # --------------------------------------------------------

    def set(self, name, value):

        """Update one application preference."""

        self.update({

            name: value

        })

    # --------------------------------------------------------
    # 11. UPDATE MULTIPLE SETTINGS
    # --------------------------------------------------------

    def update(self, changes):

        """Update several preferences together."""

        with self.lock:

            self._write(changes)

    # --------------------------------------------------------
    # 12. SAVE SETTINGS TO SQLITE
    # --------------------------------------------------------

    def _write(self, changes, reset=False):

        # Validate every value before saving anything
        clean = {

            k: validate(k, v)

            for k, v in changes.items()

        }

        # Validate custom download directories
        for name in DIRECTORIES:

            if name in clean and not reset:

                check_folder(clean[name])

        # Open the database
        with closing(self.connect()) as db, db:

            # Start a transaction
            db.execute("BEGIN IMMEDIATE")

            # Combine existing settings with new settings
            combined = self._read(db) | clean

            # Every retry must have a corresponding delay
            if combined["max_retries"] > len(
                combined["retry_delays"]
            ):

                raise ValueError(
                    "Supply a delay for each retry."
                )

            # Save each validated preference
            for name, value in clean.items():

                # Update our existing download limit
                if name == "max_active":

                    # Preserve the waiting queue
                    db.execute("""

                        INSERT INTO queue_settings (

                            id,

                            max_active,

                            waiting

                        )

                        VALUES (1, ?, '[]')

                        ON CONFLICT(id) DO UPDATE SET

                            max_active = excluded.max_active

                    """, (value,))

                else:

                    # Insert or update application preferences
                    db.execute("""

                        INSERT INTO app_settings (

                            name,

                            value

                        )

                        VALUES (?, ?)

                        ON CONFLICT(name) DO UPDATE SET

                            value = excluded.value

                    """, (

                        name,

                        json.dumps(value)

                    ))

        # Apply the new limit to an attached download manager
        # after the database transaction completes.

        if self.queue is not None and "max_active" in clean:

            self.queue.set_limit(clean["max_active"])

        elif self.queue is not None and (
            {"auto_recovery", "max_retries", "retry_delays"} & clean.keys()
        ):
            # The database transaction has already completed
            with self.queue.lock:
                self.queue._start_next()

    # --------------------------------------------------------
    # 13. RESTORE DEFAULT SETTINGS
    # --------------------------------------------------------

    def reset(self, *, confirm=False):

        """Restore preferences without deleting media history."""

        # Require explicit user confirmation
        if confirm is not True:

            raise ValueError(
                "Confirm before resetting settings."
            )

        with self.lock:

            self._write(DEFAULTS, reset=True)

    # --------------------------------------------------------
    # 14. RETRIEVE A DOWNLOAD DESTINATION
    # --------------------------------------------------------

    def destination(self, output, required_bytes=0):

        """Determine the destination for a new download."""

        # Validate the selected output
        if output not in ("mp4", "mp3"):

            raise ValueError("Choose mp4 or mp3.")

        # Select the appropriate directory setting
        name = (

            "video_directory"

            if output == "mp4"

            else "audio_directory"

        )

        # Retrieve the configured destination
        value = self.get(name)

        # Automatically create default directories when needed.
        # Missing custom directories require user attention.

        return check_folder(

            value,

            create=value == DEFAULTS[name],

            required_bytes=required_bytes

        )

    # --------------------------------------------------------
    # 15. PROCESS TERMINAL SETTINGS COMMANDS
    # --------------------------------------------------------

    def command(self, line):

        """Interpret settings commands entered by the user."""

        # Preserve spaces and capital letters in directory paths
        parts = line.strip().split(maxsplit=2)

        # Display all settings
        if parts == ["settings"]:

            return self.all()

        # Reset all settings
        if parts == ["settings", "reset"]:

            self.reset(

                confirm=input(
                    "Reset settings? [y/N] "
                ).lower() == "y"

            )

            return "Settings restored."

        # Process individual settings
        if len(parts) == 3 and parts[0] == "settings":

            action, text = parts[1], parts[2]

            # Retrieve a setting
            if action == "get":

                return self.get(text)

            # Update a setting
            if action == "set":

                pair = text.split(maxsplit=1)

                if len(pair) != 2:

                    raise ValueError(
                        "Supply a setting name and a value."
                    )

                name, raw = pair

                # Keep paths, themes and player names as text
                if name in DIRECTORIES or name in (

                    "theme",

                    "preferred_player"

                ):

                    value = raw

                else:

                    # Convert numbers, lists and booleans
                    # into their appropriate Python types
                    value = json.loads(raw)

                self.set(name, value)

                return self.get(name)

        raise ValueError(

            "Use settings, settings get NAME, "
            "settings set NAME VALUE or settings reset."

        )


# ============================================================
# 16. TERMINAL TESTING
# ============================================================

if __name__ == "__main__":

    # Create our settings manager
    settings = SettingsManager()

    print("=" * 50)
    print("YOUTUBE DOWNLOADER V1.2 - SETTINGS MANAGER")
    print("=" * 50)

    print("Available commands:")
    print("settings")
    print("settings get NAME")
    print("settings set NAME VALUE")
    print("settings reset")
    print("quit")

    # Keep receiving commands
    while True:

        try:

            command = input("\nsettings> ").strip()

            # Exit the program
            if command.lower() == "quit":

                print("Settings manager closed.")

                break

            # Process the command
            result = settings.command(command)

            # Display all preferences neatly
            if isinstance(result, dict):

                print("\n" + "=" * 50)

                for name, value in result.items():

                    print(f"{name}: {value}")

                print("=" * 50)

            else:

                print(result)

        # Handle invalid settings and database errors
        except (ValueError, OSError, sqlite3.Error) as error:

            print("Error:", error)

        # Handle Ctrl + C
        except (KeyboardInterrupt, EOFError):

            print("\nSettings manager closed.")

            break