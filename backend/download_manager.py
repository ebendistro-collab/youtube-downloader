# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 4 - DOWNLOAD MANAGER
# UPDATED FOR COMPONENT 9.5 - GRAPHICAL DOWNLOAD PROGRESS
# ============================================================

# Handle database errors
import sqlite3

# Store downloads in their waiting order
from collections import deque

# Create independent copies of video information
from copy import deepcopy

# Generate unique download identification numbers
from itertools import count

# Manage files and directories
from pathlib import Path

# Allow downloads to run in the background
from threading import Lock, Thread

# Import our download engine
from backend.downloader import (
    UnfinishedDownload,
    download_media
)

# Import our automatic recovery system
from backend.recovery_manager import (
    is_temporary,
    recover,
    stop_timer
)

# Import our video information functions
from backend.video_info import (
    describe,
    get_video_info,
    select_quality
)

# Import our settings manager
from config.settings import DEFAULTS, SettingsManager

# Import our SQLite database manager
from database.database import QueueStore


# ============================================================
# CUSTOM EXCEPTION
# ============================================================

class StopTransfer(Exception):

    """Stop a worker when the user requests pause or cancellation."""


# ============================================================
# DOWNLOAD MANAGER CLASS
# ============================================================

class DownloadManager:

    # ========================================================
    # 1. INITIALISE THE DOWNLOAD MANAGER
    # ========================================================

    def __init__(self, limit=None, *, database_path=None):

        # Protect shared download information
        # from simultaneous changes
        self.lock = Lock()

        # Connect to the SQLite database
        self.store = QueueStore(database_path)

        # Connect to the Settings Manager
        self.settings = SettingsManager(queue=self)

        # Restore previously saved downloads
        self.jobs, waiting, saved_limit = self.store.load()

        # Restore the waiting order
        self.waiting = deque(waiting)

        # Preserve destinations of older download records
        for job in self.jobs.values():

            if not job.get("folder"):

                # Determine whether the download is video or audio
                key = (
                    "video_directory"
                    if job["key"][1] == "mp4"
                    else "audio_directory"
                )

                # Retrieve the default destination
                job["folder"] = DEFAULTS[key]

        # Continue numbering after the highest saved job number
        self.numbers = count(
            max(self.jobs, default=0) + 1
        )

        # Number of currently running downloads
        self.running = 0

        # Track whether the manager has been closed
        self.closed = False

        # Restore or configure the simultaneous download limit
        self.set_limit(
            saved_limit if limit is None else limit
        )

    # ========================================================
    # 2. SET THE SIMULTANEOUS DOWNLOAD LIMIT
    # ========================================================

    def set_limit(self, limit):

        """Allow up to three simultaneous downloads."""

        # Only accept the integers 1, 2 or 3
        if type(limit) is not int or limit not in (1, 2, 3):

            raise ValueError(
                "Choose 1, 2 or 3 simultaneous downloads."
            )

        # Protect shared download information
        with self.lock:

            # Store the new limit
            self.limit = limit

            # Check whether another download can start
            self._start_next()

    # ========================================================
    # 3. ADD A NEW DOWNLOAD
    # ========================================================

    def add(
        self,
        video,
        output,
        quality,
        *,
        confirm_lower=False,
        folder=None
    ):

        # Create an independent copy of the video information
        # so changing the preview cannot affect this download
        video = deepcopy(video)

        # Validate the selected video or audio quality
        choice = select_quality(
            video,
            output,
            quality,
            confirm_lower=confirm_lower
        )

        # Create a unique identity for each download
        # Example: ("abcdefghijk", "mp4", 720)
        key = (
            choice["id"],
            output,
            quality
        )

        # Retrieve the configured download destination
        if folder is None:

            # Retrieve the estimated download size
            size = choice.get("estimated_bytes") or 0

            # Ask the Settings Manager for the correct folder
            folder = self.settings.destination(
                output,
                size
            )

        with self.lock:

            # ------------------------------------------------
            # PREVENT DUPLICATE DOWNLOADS
            # ------------------------------------------------

            for number, job in self.jobs.items():

                if (
                    job["key"] == key
                    and job["state"] != "cancelled"
                ):

                    raise ValueError(
                        f"Already in the queue as job {number}."
                    )

            # Generate a new download number
            number = next(self.numbers)

            # ------------------------------------------------
            # CREATE THE DOWNLOAD RECORD
            # ------------------------------------------------

            self.jobs[number] = {

                # Unique download identity
                "key": key,

                # Complete video information
                "video": video,

                # Download destination
                "folder": folder,

                # Lower-quality confirmation
                "confirmed": confirm_lower,

                # Permission to restart partial downloads
                "retry": False,

                # Number of automatic retry attempts
                "attempts": 0,

                # Scheduled retry time
                "retry_at": None,

                # Whether incomplete files exist
                "partial": False,

                # Current download status
                "state": "queued",

                # Progress messages or error information
                "detail": "",

                # Temporary working directory
                "work": None
            }

            # Add the download to the waiting queue
            self.waiting.append(number)

            # Start the download if a slot is available
            self._start_next()

            # Return the download identification number
            return number

    # ========================================================
    # 4. START THE NEXT AVAILABLE DOWNLOAD
    # ========================================================

    def _start_next(self):

        """Start waiting downloads when slots become available."""

        # This function is called while the manager holds its lock

        # Prevent new downloads when the application is closing
        if self.closed:

            # Save the current download information
            self.store.save(
                self.jobs,
                self.waiting,
                self.limit
            )

            return

        # ----------------------------------------------------
        # AUTOMATIC RECOVERY
        # ----------------------------------------------------

        # Handle interrupted downloads and retry timers
        recover(self)

        # Store jobs that are ready to start
        workers = []

        # Continue while there are waiting downloads
        # and available download slots
        while self.waiting and self.running < self.limit:

            # Retrieve the first download in the queue
            number = self.waiting.popleft()

            # Retrieve its download information
            job = self.jobs[number]

            # Change its current status
            job["state"] = "downloading"

            # Increase the active download counter
            self.running += 1

            # Prepare the download worker
            workers.append(job)

        # Save active jobs before workers create files
        self.store.save(
            self.jobs,
            self.waiting,
            self.limit
        )

        # Start each download in a background thread
        for job in workers:

            Thread(
                target=self._run,
                args=(job,),
                daemon=False
            ).start()

    # ========================================================
    # 5. EXECUTE THE DOWNLOAD
    # ========================================================

    def _run(self, job):

        """Execute one download in a background thread."""

        # Extract the output format and selected quality
        _, output, quality = job["key"]

        # ----------------------------------------------------
        # MONITOR DOWNLOAD PROGRESS
        # ----------------------------------------------------

        def progress(event):

            # Protect shared download information
            with self.lock:

                # Retrieve the temporary filename
                filename = event.get("filename")

                # Remember where incomplete files are stored
                if filename:

                    job["work"] = Path(filename).parent

                # --------------------------------------------
                # CHECK PAUSE AND CANCEL REQUESTS
                # --------------------------------------------

                if job["state"] in (
                    "pausing",
                    "cancelling"
                ):

                    raise StopTransfer()

                # --------------------------------------------
                # CALCULATE DOWNLOAD PROGRESS
                # --------------------------------------------

                # Retrieve the number of downloaded bytes
                done = event.get("downloaded_bytes") or 0

                # Retrieve the actual or estimated file size
                total = (
                    event.get("total_bytes")
                    or event.get("total_bytes_estimate")
                )

                # Calculate the current track percentage
                if total and total > 0:

                    detail = f"Track {done / total:.0%}"

                else:

                    # Display downloaded megabytes when
                    # the total file size is unknown
                    detail = (
                        f"{done / 1_000_000:.2f} MB"
                    )

                # --------------------------------------------
                # CALCULATE DOWNLOAD SPEED
                # --------------------------------------------

                # Retrieve download speed in bytes per second
                speed = event.get("speed")

                # Check whether speed information is available
                if speed and speed > 0:

                    # Convert bytes per second to MB/s
                    detail += (
                        f" · {speed / 1_000_000:.2f} MB/s"
                    )

                # --------------------------------------------
                # CALCULATE ESTIMATED REMAINING TIME
                # --------------------------------------------

                # Retrieve the remaining time in seconds
                eta = event.get("eta")

                # Check whether an estimate is available
                if eta is not None and eta >= 0:

                    # Convert seconds into minutes and seconds
                    # Example: 125 seconds becomes 2:05
                    minutes, seconds = divmod(
                        int(eta),
                        60
                    )

                    # Add remaining time to the message
                    detail += (
                        f" · {minutes}:{seconds:02d} left"
                    )

                # --------------------------------------------
                # UPDATE THE DOWNLOAD RECORD
                # --------------------------------------------

                # The graphical interface retrieves this
                # information through snapshot()
                job["detail"] = detail

        # ----------------------------------------------------
        # START THE ACTUAL DOWNLOAD
        # ----------------------------------------------------

        # Network operations run outside the lock so that
        # other downloads and controls can continue working

        try:

            # Call our existing download engine
            path = download_media(

                job["video"],

                output,

                quality,

                folder=job["folder"],

                confirm_lower=job["confirmed"],

                retry=job["retry"],

                on_progress=progress
            )

            # Mark the download as completed
            state = "completed"

            # Store the completed file location
            detail = str(path)

        # ----------------------------------------------------
        # HANDLE INTERRUPTED DOWNLOADS
        # ----------------------------------------------------

        except UnfinishedDownload as error:

            state = "interrupted"

            detail = str(error)

        # ----------------------------------------------------
        # HANDLE DUPLICATE DOWNLOADS
        # ----------------------------------------------------

        except FileExistsError as error:

            state = "duplicate"

            detail = str(error)

        # ----------------------------------------------------
        # HANDLE PAUSED OR CANCELLED DOWNLOADS
        # ----------------------------------------------------

        except StopTransfer:

            state = "paused"

            detail = ""

        # ----------------------------------------------------
        # HANDLE NETWORK AND OTHER ERRORS
        # ----------------------------------------------------

        except Exception as error:

            # Determine whether the failure is temporary
            state = (
                "network_error"
                if is_temporary(error)
                else "failed"
            )

            # Store the error message
            detail = str(error)

        # ----------------------------------------------------
        # UPDATE THE DOWNLOAD MANAGER
        # ----------------------------------------------------

        with self.lock:

            # Release the occupied download slot
            self.running -= 1

            # Clear the previous restart permission
            job["retry"] = False

            # Remember whether partial files may exist
            if (
                state == "interrupted"
                or job["work"] is not None
            ):

                job["partial"] = True

            # Process cancellation requests
            if (
                state != "completed"
                and job["state"] == "cancelling"
            ):

                self._cancel(job)

            # Process pause requests
            elif (
                state != "completed"
                and job["state"] == "pausing"
            ):

                # Keep "Track XX%" (drop stale speed/ETA)
                saved_progress = job["detail"].split(" · ", 1)[0]

                job.update(
                    state="paused",
                    detail=saved_progress
                )

            else:

                # Update the final download status
                job.update(
                    state=state,
                    detail=detail
                )

            # Start another waiting download if possible
            self._start_next()

    # ========================================================
    # 6. CANCEL WITHOUT DELETING PARTIAL MEDIA
    # ========================================================

    def _cancel(self, job):

        """Keep incomplete files for preview or future recovery."""

        job.update(
            state="cancelled",
            detail="",
            retry=False
        )

    # ========================================================
    # 7. CONTROL DOWNLOADS
    # ========================================================

    def control(
        self,
        action,
        number,
        *,
        confirm_restart=False
    ):

        """Handle commands from the desktop window and terminal."""

        with self.lock:

            # Check whether the download number exists
            if number not in self.jobs:

                raise ValueError(
                    "Unknown job number."
                )

            # Retrieve the selected download
            job = self.jobs[number]

            # Retrieve its current status
            state = job["state"]

            # ------------------------------------------------
            # PAUSE OR CANCEL A WAITING DOWNLOAD
            # ------------------------------------------------

            if (
                action in ("pause", "cancel")
                and state in ("queued", "retry_wait")
            ):

                # Stop an automatic retry timer
                if state == "retry_wait":

                    stop_timer(job)

                else:

                    # Remove it from the waiting queue
                    self.waiting.remove(number)

                # Process the requested action
                if action == "pause":

                    job["state"] = "paused"

                else:

                    self._cancel(job)

            # ------------------------------------------------
            # PAUSE OR CANCEL AN ACTIVE DOWNLOAD
            # ------------------------------------------------

            elif (
                action in ("pause", "cancel")
                and state == "downloading"
            ):

                # The worker will detect this request
                # during its next progress update

                if action == "pause":

                    job["state"] = "pausing"

                else:

                    job["state"] = "cancelling"

            # ------------------------------------------------
            # CANCEL A PAUSED OR FAILED DOWNLOAD
            # ------------------------------------------------

            elif (
                action == "cancel"
                and state in (
                    "paused",
                    "failed",
                    "pausing",
                    "interrupted"
                )
            ):

                if state == "pausing":

                    job["state"] = "cancelling"

                else:

                    self._cancel(job)

            # ------------------------------------------------
            # RESUME OR RETRY A DOWNLOAD
            # ------------------------------------------------

            elif (

                (
                    action == "resume"
                    and state == "paused"
                )

                or

                (
                    action == "retry"
                    and state in (
                        "failed",
                        "interrupted"
                    )
                )
            ):

                # Only prompt on manual retry; paused jobs resume via continuedl
                if (
                    action == "retry"
                    and job["partial"]
                    and confirm_restart is not True
                ):

                    raise ValueError(
                        "Confirm possible restart first."
                    )

                # Pass retry=True on resume so download_media reuses .partial files
                job["retry"] = (
                    action == "resume"
                    or confirm_restart is True
                )

                # Reset automatic retry attempts
                # when the user manually retries
                if action == "retry":

                    job["attempts"] = 0

                # Return the download to the waiting queue
                job.update(
                    state="queued",
                    detail=job["detail"] if action == "resume" else ""
                )

                self.waiting.append(number)

            # ------------------------------------------------
            # REMOVE A DOWNLOAD RECORD
            # ------------------------------------------------

            elif (

                action == "remove"

                and state in (
                    "completed",
                    "cancelled",
                    "duplicate",
                    "failed",
                    "interrupted"
                )
            ):

                # Remove the download record
                # Preserve the media file on the computer
                del self.jobs[number]

            # ------------------------------------------------
            # HANDLE INVALID COMMANDS
            # ------------------------------------------------

            else:

                raise ValueError(
                    f"Cannot {action} a {state} job."
                )

            # Check whether another download can start
            self._start_next()

    # ========================================================
    # 8. CLOSE THE DOWNLOAD MANAGER SAFELY
    # ========================================================

    def close(self, *, pause=False):

        """Stop retry timers and save the queue before exiting."""

        with self.lock:

            # Prevent normal shutdown while jobs are active
            if not pause and (
                self.running or self.waiting
            ):

                return False

            # Mark the Download Manager as closed
            self.closed = True

            # Process every download record
            for job in self.jobs.values():

                # Retrieve and remove any active retry timer
                timer = job.pop("_timer", None)

                # Cancel the timer if it exists
                if timer is not None:

                    timer.cancel()

                # Request a pause for active downloads
                if job["state"] == "downloading":

                    job["state"] = "pausing"

                # Pause waiting downloads
                elif job["state"] == "queued":

                    job["state"] = "paused"

            # Clear the active waiting list
            self.waiting.clear()

            # Save all download records to SQLite
            self.store.save(
                self.jobs,
                self.waiting,
                self.limit
            )

            return True

    # ========================================================
    # 9. RETRIEVE DOWNLOAD INFORMATION FOR PLAYBACK
    # ========================================================

    def playback_job(self, number):

        """Provide a separate copy of a job to the Playback Manager."""

        with self.lock:

            # Check whether the record exists
            if number not in self.jobs:

                raise ValueError(
                    "Unknown job number."
                )

            # Retrieve the download
            job = self.jobs[number]

            # Information required by the Playback Manager
            fields = (
                "playback_id",
                "video",
                "key",
                "folder",
                "confirmed",
                "state",
                "detail"
            )

            # Return independent copies of the requested fields
            return {

                key: deepcopy(job[key])

                for key in fields
            }

    # ========================================================
    # 10. RETRIEVE ALL DOWNLOAD RECORDS FOR THE FRONTEND
    # ========================================================

    def snapshot(self):

        """Return the six fields expected by the graphical queue."""

        with self.lock:

            return [

                (
                    # Download identification number
                    number,

                    # Video title
                    job["video"]["title"],

                    # Output format and selected quality
                    *job["key"][1:],

                    # Current download status
                    job["state"],

                    # Progress, speed, remaining time or error
                    job["detail"]
                )

                for number, job in self.jobs.items()
            ]


# ============================================================
# TERMINAL INTERFACE
# ============================================================

def terminal(queue, playback):

    """Provide terminal controls for testing the backend."""

    # Display all available commands
    print(

        "Commands: settings, add, list, limit N, "

        "pause N, resume N, cancel N, retry N, "

        "remove N, play N, preview N, open N, "

        "folder N, position N, quit"
    )

    # Keep the terminal application running
    while True:

        try:

            # Receive commands from the user
            line = input("queue> ").strip()

            # Convert the command into individual words
            parts = line.lower().split()

            # Ignore empty commands
            if not parts:

                continue

            # ------------------------------------------------
            # SETTINGS COMMANDS
            # ------------------------------------------------

            if parts[0] == "settings":

                print(
                    queue.settings.command(line)
                )

                continue

            # ------------------------------------------------
            # EXIT THE APPLICATION
            # ------------------------------------------------

            if parts == ["quit"]:

                if queue.close():

                    return

                print(
                    "Pause or finish active and queued jobs first."
                )

                continue

            # ------------------------------------------------
            # ADD A NEW DOWNLOAD
            # ------------------------------------------------

            if parts == ["add"]:

                # Retrieve video information
                video = get_video_info(

                    input("YouTube URL: ")
                )

                # Display the video title
                print(video["title"])

                # Display supported MP4 and MP3 qualities
                for fmt in ("mp4", "mp3"):

                    for number, option in video[fmt].items():

                        print(
                            fmt,
                            number,
                            describe(option)
                        )

                # Check for lower-resolution alternatives
                lower = video["lower_option"]

                if lower:

                    print(
                        "mp4",
                        lower["quality"],
                        describe(lower)
                    )

                # Request manual quality selection
                choice = input(

                    "Format and quality, or Enter to cancel: "

                ).split()

                # Cancel when nothing is entered
                if not choice:

                    continue

                # Validate the input structure
                if (
                    len(choice) != 2
                    or not choice[1].isdecimal()
                ):

                    raise ValueError(
                        "Enter a format and number, e.g. mp4 720."
                    )

                # Extract the output format
                fmt = choice[0].lower()

                # Convert the selected quality into an integer
                number = int(choice[1])

                # Check whether lower-quality confirmation
                # is required
                low = (

                    fmt == "mp4"

                    and lower is not None

                    and number == lower["quality"]
                )

                # Ask for confirmation
                if low and input(

                    f"Use {number}p? [y/N] "

                ).lower() != "y":

                    continue

                # Add the download to the manager
                print(

                    "Job",

                    queue.add(

                        video,

                        fmt,

                        number,

                        confirm_lower=low
                    )
                )

            # ------------------------------------------------
            # PROCESS COMMANDS WITH A DOWNLOAD NUMBER
            # ------------------------------------------------

            elif len(parts) == 2:

                # Retrieve the requested action
                action = parts[0]

                # Retrieve the download number
                number = int(parts[1])

                # --------------------------------------------
                # PLAYBACK COMMANDS
                # --------------------------------------------

                if action in (
                    "play",
                    "preview",
                    "open",
                    "folder",
                    "position"
                ):

                    print(
                        playback.command(
                            action,
                            number
                        )
                    )

                    continue

                # --------------------------------------------
                # CHANGE THE DOWNLOAD LIMIT
                # --------------------------------------------

                if action == "limit":

                    queue.set_limit(number)

                else:

                    # Check whether the download may restart
                    restart = action in (
                        "retry",
                        "resume"
                    )

                    # Ask for confirmation
                    if restart and input(

                        "Transfer may restart. Continue? [y/N] "

                    ).lower() != "y":

                        continue

                    # Send the control command to the manager
                    queue.control(

                        action,

                        number,

                        confirm_restart=restart
                    )

            # ------------------------------------------------
            # HANDLE UNKNOWN COMMANDS
            # ------------------------------------------------

            elif parts != ["list"]:

                print("Unknown command.")

            # ------------------------------------------------
            # DISPLAY THE DOWNLOAD QUEUE
            # ------------------------------------------------

            rows = queue.snapshot()

            # Display queue statistics
            print(
                f"Limit: {queue.limit} | Jobs: {len(rows)}"
            )

            # Display each download record
            for row in rows:

                print(*row)

        # ----------------------------------------------------
        # HANDLE ERRORS
        # ----------------------------------------------------

        except (
            ValueError,
            RuntimeError,
            OSError,
            sqlite3.Error
        ) as error:

            print("Error:", error)

        # Handle Ctrl+C and unexpected terminal closure
        except (EOFError, KeyboardInterrupt):

            print(
                "Pausing transfers. Partial files will be kept."
            )

            queue.close(pause=True)

            return


# ============================================================
# MAIN TERMINAL ENTRY POINT
# ============================================================

def main():

    # Import the Playback Manager when using the terminal
    from backend.playback_manager import PlaybackManager

    # Create a Download Manager instance
    queue = DownloadManager()

    # Create and manage the Playback Manager
    with PlaybackManager(queue) as playback:

        # Start the terminal interface
        terminal(queue, playback)


# ============================================================
# PROGRAM ENTRY POINT
# ============================================================

# Run the terminal interface only when this module
# is executed directly.
#
# Importing DownloadManager from the frontend will
# skip this section.

if __name__ == "__main__":

    main()