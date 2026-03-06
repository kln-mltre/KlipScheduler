import time
import sys
import random
import os
import signal
from threading import Event
from pathlib import Path
from datetime import datetime

# Append project root to sys.path so engine modules are resolvable regardless of working directory.
BASE_DIR = Path(__file__).parent.parent
sys.path.append(str(BASE_DIR))

from engine.db_manager import get_connection
from engine.tiktok_driver import upload_video_playwright

# Threading event used for inter-process wake-up signaling (IPC via SIGUSR1).
wake_up_event = Event()

def wake_up_handler(signum, frame):
    """Signal handler invoked when SIGUSR1 is received from the dashboard process.

    Sets the wake_up_event to interrupt a blocking wait and force an immediate
    schedule re-evaluation without restarting the worker loop.

    Args:
        signum: Signal number received.
        frame: Current stack frame at the time of the signal.

    Returns:
        None
    """
    print("\n[INFO] SIGUSR1 received from dashboard. Forcing schedule re-evaluation...")
    # Unblock any active wake_up_event.wait() call immediately.
    wake_up_event.set()

# Session-scoped variables for structured log accumulation.
session_start = None
session_logs = []
LOG_FILE = BASE_DIR / "data" / "worker_history.log"


def get_next_scheduled_time():
    """Retrieves the scheduled datetime of the next upcoming post.

    Returns:
        datetime of the next scheduled post, or None if no posts are queued.
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT scheduled_time FROM posts WHERE status = 'scheduled' ORDER BY scheduled_time ASC LIMIT 1")
    row = c.fetchone()
    conn.close()
    if row:
        # Strip any sub-second precision that SQLite may append to datetime strings.
        t_str = str(row['scheduled_time']).split('.')[0]
        try:
            return datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    return None


def get_due_post():
    """Retrieves the oldest scheduled post whose scheduled_time has passed.

    Returns:
        Dict representing the post row, or None if no post is currently due.
    """
    conn = get_connection()
    c = conn.cursor()
    now = datetime.now()
    c.execute("SELECT * FROM posts WHERE status = 'scheduled' AND scheduled_time <= ? ORDER BY scheduled_time ASC LIMIT 1", (now,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def update_post_status(post_id, status, error_msg=None):
    """Updates the status of a post in the database after a publish attempt.

    Args:
        post_id: The ID of the post to update.
        status: New status string (e.g., 'posted', 'error').
        error_msg: Optional error message to store on failure.

    Returns:
        None
    """
    conn = get_connection()
    c = conn.cursor()
    if error_msg:
        c.execute("UPDATE posts SET status=?, error_message=? WHERE id=?", (status, error_msg, post_id))
    else:
        # Record the actual posting timestamp for audit purposes.
        c.execute("UPDATE posts SET status=?, posted_at=? WHERE id=?", (status, datetime.now(), post_id))
    conn.commit()
    conn.close()

def write_session_logs():
    """Appends the accumulated session log entries to the persistent log file on disk.

    Opens the log file in append mode so historical sessions are preserved. Called
    once at worker shutdown to avoid excessive I/O during the main loop.

    Returns:
        None
    """
    if not session_start:
        return

    session_end = datetime.now()

    # Append mode preserves all prior sessions in a single cumulative log file.
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"\n==================================================\n")
        f.write(f"SESSION: {session_start.strftime('%Y-%m-%d %H:%M:%S')} to {session_end.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"==================================================\n")

        if not session_logs:
            f.write("  -> No uploads performed during this session.\n")
        else:
            for log in session_logs:
                f.write(f"  {log}\n")
        f.write("\n")

def main_loop():
    """Runs the main scheduling loop, dispatching due posts and sleeping until the next one.

    Registers a SIGUSR1 handler so the dashboard can interrupt deep sleep immediately
    when a new post is scheduled. Logs all activity to disk on exit.

    Returns:
        None
    """
    global session_start
    session_start = datetime.now()
    print(f"[INFO] KlipScheduler Worker started.")
    print(f"[INFO] Session logs will be written to 'worker_history.log' on exit.")

    # Register SIGUSR1 handler to allow the dashboard to interrupt worker sleep.
    pid = os.getpid()
    print(f"[INFO] Worker PID: {pid} (listening for signals)")
    signal.signal(signal.SIGUSR1, wake_up_handler)

    try:
        while True:
            post = get_due_post()

            # CASE 1: A post is due — upload it.
            if post:
                base_desc = post.get('description') or post.get('final_caption') or ""
                tags = post.get('hashtags') or ""
                full_desc = f"{base_desc} {tags}".strip()

                print(f"\n[INFO] Post due: {full_desc[:30]}...")
                # Random pre-action delay to simulate non-deterministic human behavior.
                delay = random.randint(1, 3)
                print(f"[BUSY] Natural pause before action: {delay}s...")
                time.sleep(delay)

                success, error = upload_video_playwright(post['video_path'], full_desc)

                video_name = Path(post['video_path']).name
                now_str = datetime.now().strftime('%H:%M:%S')

                if success:
                    update_post_status(post['id'], 'posted')
                    print(f"[SUCCESS] Post published successfully.")
                    session_logs.append(f"[OK] [{now_str}] Video: '{video_name}' | Caption: '{full_desc[:40]}...'")
                else:
                    update_post_status(post['id'], 'error', error)
                    print(f"[ERROR] Upload failed: {error}")
                    session_logs.append(f"[ERROR] [{now_str}] FAILED on '{video_name}' | Error: {error}")

                # Brief cooldown before recalculating the next post to allow DB to settle.
                wake_up_event.wait(5)
                wake_up_event.clear()

            # CASE 2: No post is currently due — sleep until the next one.
            else:
                next_time = get_next_scheduled_time()

                if next_time:
                    now = datetime.now()
                    diff_seconds = (next_time - now).total_seconds()

                    if diff_seconds > 0:
                        # Add a random human delay of 10–30s to avoid exactly-on-time posting patterns.
                        human_delay = random.randint(10, 30)
                        sleep_time = diff_seconds + human_delay

                        hours = int(sleep_time // 3600)
                        minutes = int((sleep_time % 3600) // 60)

                        print(f"[INFO] Next post scheduled at {next_time.strftime('%H:%M:%S')}.")
                        print(f"[BUSY] Sleeping for {hours}h {minutes}m (human delay included).")

                        # Block until sleep_time elapses OR a SIGUSR1 wakes the event early.
                        wake_up_event.wait(sleep_time)
                        wake_up_event.clear()
                    else:
                        wake_up_event.wait(5)
                        wake_up_event.clear()
                else:
                    print("[INFO] No posts scheduled. Waiting indefinitely for next signal...")
                    # No timeout: blocks until SIGUSR1 is received from the dashboard.
                    wake_up_event.wait()
                    wake_up_event.clear()

    except KeyboardInterrupt:
        print("\n[INFO] Manual shutdown detected (Ctrl+C).")
    except Exception as e:
        print(f"\n[ERROR] Unexpected crash in main loop: {e}")
        session_logs.append(f"[ERROR] CRASH: {e}")
    finally:
        print("[INFO] Writing session history to disk...")
        write_session_logs()
        print("[OK] Session log saved. Worker stopped.")

if __name__ == "__main__":
    main_loop()