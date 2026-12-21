# ============================================================
# YOUTUBE DOWNLOADER V1.2
# COMPONENT 6: RECOVERY MANAGER
# ============================================================

# Search error messages for network error codes
import errno
import re
import socket

# Schedule retries without blocking other downloads
from threading import Timer

# Retrieve the current time
from time import time


# ============================================================
# RECOVERY SETTINGS
# ============================================================

# Automatic retry delays in seconds
# First retry  = 5 seconds
# Second retry = 15 seconds
# Third retry  = 30 seconds

DELAYS = (5, 15, 30)


# ============================================================
# 1. IDENTIFY TEMPORARY NETWORK ERRORS
# ============================================================

def is_temporary(error):

    """Determine whether a download failure should be retried."""

    # Check HTTP status before ConnectionError (some clients use both).
    status = getattr(error, "status", None) or getattr(error, "code", None)
    message = str(error).lower()
    match = re.search(r"\bhttp(?: error| status)?[: ]+(\d{3})\b", message)
    if status is not None or match:
        return str(status or match.group(1)) in {
            "408", "500", "502", "503", "504"
        }

    if isinstance(error, socket.gaierror):
        return error.errno == socket.EAI_AGAIN
    if isinstance(error, (TimeoutError, ConnectionError)):
        return True
    if isinstance(error, OSError):
        return error.errno in {
            errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN,
            errno.ETIMEDOUT, errno.ECONNRESET, errno.ECONNREFUSED,
        }
    if not isinstance(error, RuntimeError):
        return False

    # yt-dlp often embeds the original network error in a message.
    if any(reason in message for reason in (
        "permission denied", "no space left", "invalid url",
        "video unavailable", "unsupported format", "format is not available",
    )):
        return False
    return any(reason in message for reason in (
        "timed out", "timeout", "connection reset", "connection refused",
        "connection aborted", "connection failed", "network is unreachable",
        "temporary failure in name resolution", "temporary dns failure",
        "remote end closed connection", "temporary server error",
    )) or (
        error.__cause__ is not None and is_temporary(error.__cause__)
    )


def arm_timer(queue, number, job):

    """Return a waiting download to the queue after its delay."""

    if "_timer" in job:
        return

    # This function runs when the timer finishes
    def wake_up():

        # Protect shared download information
        with queue.lock:

            # Check whether the download still exists
            if queue.jobs.get(number) is not job:

                return

            # Ignore old timers and cancelled downloads
            if (
                job.get("_timer") is not timer
                or job["state"] != "retry_wait"
            ):

                return

            # Remove the completed timer
            job.pop("_timer", None)

            # Return the download to the waiting queue
            job.update(

                state="queued",
                retry_at=None,

                detail="",

                retry=False

            )

            # Add the download to the end of the queue
            queue.waiting.append(number)

            # Start it when a download slot is available
            queue._start_next()

    # Calculate the remaining waiting time
    delay = max(0, job["retry_at"] - time())

    # Create a background timer
    timer = Timer(delay, wake_up)

    # Allow the application to close while a timer is waiting
    timer.daemon = True

    # Store the timer inside the download record
    job["_timer"] = timer

    # Start the countdown
    timer.start()


# ============================================================
# 3. RECOVER INTERRUPTED AND FAILED DOWNLOADS
# ============================================================

def recover(queue):

    """
    Inspect download records and recover eligible downloads.

    The download manager must already hold its lock
    before calling this function.
    """

    # Examine every download in the queue
    settings = getattr(queue, "settings", None)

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

    for number, job in queue.jobs.items():

        # Retrieve its current state
        state = job["state"]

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

            continue

        # ----------------------------------------------------
        # RECOVER DOWNLOADS AFTER AN APPLICATION RESTART
        # ----------------------------------------------------

        # Count a crash against the same budget to avoid restart loops.
        if state in ("recovering", "network_error"):

            # Retrieve the number of previous retry attempts
            attempts = job.get("attempts", 0)

            # Protect partially downloaded files
            if job["work"] is not None or job.get("partial"):

                job.update(

                    state="interrupted",

                    detail="Check partial files. Use retry."

                )

            # Stop after reaching the maximum retry limit
            elif attempts >= len(delays):

                job["state"] = "failed"

                job["detail"] = (
                    "Retry limit reached. "
                    + job["detail"]
                )

            else:

                # Retrieve the appropriate waiting duration
                delay = delays[attempts]

                # Prepare the next automatic retry
                job.update(

                    state="retry_wait",

                    attempts=attempts + 1,

                    retry_at=time() + delay,

                    detail=(
                        f"Retry {attempts + 1}/"
                        f"{len(delays)} after {delay}s"
                    )

                )

        # ----------------------------------------------------
        # START OR RESTORE A RETRY TIMER
        # ----------------------------------------------------

        # Prevent multiple timers for the same download
        if (
            job["state"] == "retry_wait"
            and "_timer" not in job
        ):

            arm_timer(queue, number, job)


# ============================================================
# 4. STOP A PENDING RETRY
# ============================================================

def stop_timer(job):

    """Cancel a scheduled retry when the user pauses or cancels."""

    # Retrieve and remove the timer
    timer = job.pop("_timer", None)

    # Stop the timer if it exists
    if timer:

        timer.cancel()

    # Clear the previous retry message
    job.update(detail="", retry_at=None)