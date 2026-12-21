# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 5: DATABASE MANAGEMENT
# ============================================================

# Convert Python dictionaries into text for database storage
import json
from uuid import uuid4

# Python's built-in SQLite database library
import sqlite3

# Automatically close database connections
from contextlib import closing

# Manage database file locations
from pathlib import Path


# ============================================================
# DATABASE MANAGEMENT CLASS
# ============================================================

class QueueStore:

    # --------------------------------------------------------
    # 1. INITIALISE THE DATABASE
    # --------------------------------------------------------

    def __init__(self, path=None):

        # Use a custom database location if one is provided.
        # Otherwise, create a hidden application directory
        # inside the user's home directory.

        self.path = Path(path) if path else (
            Path.home()
            / ".youtube-downloader"
            / "downloads.db"
        )

        # Create the database directory if it does not exist
        self.path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        # Remember previously saved records
        self.saved = {}

        # Connect to the database.
        # Changes are committed when successful.
        # The connection closes automatically.
        with closing(self.connect()) as db, db:

            # ------------------------------------------------
            # CREATE THE DOWNLOADS TABLE
            # ------------------------------------------------

            db.execute("""

                CREATE TABLE IF NOT EXISTS downloads (

                    number INTEGER PRIMARY KEY,

                    title TEXT NOT NULL,

                    state TEXT NOT NULL,

                    detail TEXT NOT NULL,

                    data TEXT NOT NULL

                )

            """)

            # ------------------------------------------------
            # CREATE THE QUEUE SETTINGS TABLE
            # ------------------------------------------------

            db.execute("""

                CREATE TABLE IF NOT EXISTS queue_settings (

                    id INTEGER PRIMARY KEY CHECK (id = 1),

                    max_active INTEGER NOT NULL
                    CHECK (max_active BETWEEN 1 AND 3),

                    waiting TEXT NOT NULL

                )

            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS playback (
                    identity TEXT PRIMARY KEY,
                    number INTEGER NOT NULL,
                    location TEXT NOT NULL,
                    position_ms INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    played_at TEXT NOT NULL,
                    completed INTEGER NOT NULL
                )
            """)

    def playback_position(self, identity):
        """Read the last checkpoint without touching the queue."""
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM playback WHERE identity = ?", (identity,)
            ).fetchone()
            return dict(row) if row else None

    def save_position(self, media, position, completed=False):
        """Store the original media location, never a disposable preview."""
        with closing(self.connect()) as db, db:
            db.execute("""
                INSERT OR REPLACE INTO playback
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)
            """, (media.identity, media.number, str(media.original),
                  position, media.duration_ms, completed and not media.partial))

    # --------------------------------------------------------
    # 2. CONNECT TO THE DATABASE
    # --------------------------------------------------------

    def connect(self):

        # Each database operation receives its own connection.
        # This allows our background workers to use SQLite.

        return sqlite3.connect(
            self.path,
            timeout=5
        )

    # --------------------------------------------------------
    # 3. LOAD PREVIOUS DOWNLOAD RECORDS
    # --------------------------------------------------------

    def load(self):

        """Restore previous downloads and queue settings."""

        # Create an empty dictionary for restored downloads
        jobs = {}

        # Open the database
        with closing(self.connect()) as db:

            # Read the settings and downloads together
            db.execute("BEGIN")

            # Retrieve the saved download limit and queue order
            settings = db.execute("""

                SELECT max_active, waiting

                FROM queue_settings

                WHERE id = 1

            """).fetchone()

            # Retrieve all previous download records
            rows = db.execute("""

                SELECT number, title, state, detail, data

                FROM downloads

                ORDER BY number

            """).fetchall()

        # ----------------------------------------------------
        # PROCESS EACH SAVED DOWNLOAD
        # ----------------------------------------------------

        for number, title, state, detail, data in rows:

            # Remember the original database record
            self.saved[number] = (
                title,
                state,
                detail,
                data
            )

            # Convert JSON text back into a Python dictionary
            job = json.loads(data)

            # Convert the download identity back into a tuple
            job["key"] = tuple(job["key"])

            # JSON converts numeric dictionary keys into strings.
            # Convert them back into integers for quality selection.

            for fmt in ("mp4", "mp3"):

                options = job["video"][fmt]

                job["video"][fmt] = {

                    int(k): v

                    for k, v in options.items()

                }

            # ------------------------------------------------
            # RECOVER PREVIOUS DOWNLOAD STATES
            # ------------------------------------------------

            # A download that was running when the application
            # closed is now considered interrupted.

            if state == "downloading":

                state = "recovering"
                detail = "Application closed during transfer."

            # Preserve the user's decision to pause
            elif state == "pausing":

                state = "paused"

                detail = ""

            # Handle an interrupted cancellation
            elif state == "cancelling":

                state = "cancelled"
                detail = ""

            # Older records used retry for both progress and permission.
            # Permission applies only to a single live manual request.
            job["partial"] = job.pop("retry", False) or job.get("partial", False)
            job["retry"] = False
            job.setdefault("playback_id", uuid4().hex)
            job.setdefault("attempts", 0)
            job.setdefault("retry_at", None)

            job.update(

                state=state,

                detail=detail,

                work=None

            )

            # Add the restored download to our dictionary
            jobs[number] = job

        # ----------------------------------------------------
        # RESTORE DOWNLOAD SETTINGS
        # ----------------------------------------------------

        # If this is the first time running the application,
        # use one simultaneous download and an empty queue.

        limit, waiting = settings or (1, "[]")

        # Return all restored information
        return jobs, json.loads(waiting), limit

    # --------------------------------------------------------
    # 4. SAVE DOWNLOAD RECORDS
    # --------------------------------------------------------

    def save(self, jobs, waiting, limit):

        """Save download records and queue settings together."""

        # Store the current database records
        current = {}

        # Process each download
        for number, job in jobs.items():

            # Convert the detailed download information
            # into JSON text for SQLite storage.

            data = json.dumps({

                "video": job["video"],
                "playback_id": job.setdefault("playback_id", uuid4().hex),

                "key": job["key"],

                "folder": (
                    str(job["folder"])
                    if job["folder"]
                    else None
                ),

                "confirmed": job["confirmed"],

                "attempts": job.get("attempts", 0),
                "retry_at": job.get("retry_at"),
                "partial": (
                    job.get("partial", False)
                    or job["work"] is not None
                )

            })

            # Prepare the database record
            current[number] = (

                job["video"]["title"],

                job["state"],

                job["detail"],

                data

            )

        # ----------------------------------------------------
        # SAVE CHANGES TO SQLITE
        # ----------------------------------------------------

        with closing(self.connect()) as db, db:

            # Remove records that the user removed
            # from the download manager.

            for number in self.saved.keys() - current.keys():

                db.execute(

                    "DELETE FROM downloads WHERE number = ?",

                    (number,)

                )

            # Process new and modified download records
            for number, record in current.items():

                # Only update records that have changed
                if self.saved.get(number) != record:

                    db.execute("""

                        INSERT INTO downloads (

                            number,

                            title,

                            state,

                            detail,

                            data

                        )

                        VALUES (?, ?, ?, ?, ?)

                        ON CONFLICT(number) DO UPDATE SET

                            title = excluded.title,

                            state = excluded.state,

                            detail = excluded.detail,

                            data = excluded.data

                    """, (number, *record))

            # ------------------------------------------------
            # SAVE DOWNLOAD SETTINGS
            # ------------------------------------------------

            db.execute("""

                INSERT OR REPLACE INTO queue_settings (

                    id,

                    max_active,

                    waiting

                )

                VALUES (1, ?, ?)

            """, (

                limit,

                json.dumps(list(waiting))

            ))

        # Remember the latest records after a successful save
        self.saved = current