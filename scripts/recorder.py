import time
import json
import threading
import sys
import os
from pathlib import Path
from pynput import mouse, keyboard


PROJECT_ROOT = Path(__file__).parent.parent
OUTPUT_FILE = PROJECT_ROOT / "data" / "human_raw.json"

OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

# Raw gesture data accumulated during the recording session.
# 'movements' is a flat linear list kept compatible with the process_data.py input contract.
# 'markers' stores frame indices where SPACE was pressed (reserved for future use).
raw_data = {
    "movements": [], # Flat linear list of (x, y, timestamp) triples.
    "markers": []    # Indices of manual cut points (SPACE key events).
}

print(f"[INFO] Mouse recorder started.")
print(f"[INFO] Record a gesture, then press SPACE to cut.")
print(f"[INFO] Repeat as needed. Press ESC to save and quit.")

start_time = time.time()

def get_relative_time():
    """Returns the elapsed time in seconds since the recording session started.

    Returns:
        Float rounded to 4 decimal places representing elapsed seconds.
    """
    return round(time.time() - start_time, 4)

def on_move(x, y):
    """pynput callback invoked on every mouse movement event.

    Appends the current cursor coordinates and a relative timestamp to the
    movements list as a continuous stream, with no segmentation applied here.
    Segmentation is deferred entirely to process_data.py.

    Args:
        x: Current horizontal cursor position in screen pixels.
        y: Current vertical cursor position in screen pixels.

    Returns:
        None
    """
    # Record every position unconditionally; process_data handles segmentation.
    raw_data["movements"].append((x, y, get_relative_time()))

def on_press(key):
    """pynput callback invoked on every keyboard key press event.

    Handles two control keys:
    - SPACE: inserts a synthetic time-gap point to force a gesture boundary
      in process_data.py without modifying that module's segmentation logic.
    - ESC: serializes the accumulated data to OUTPUT_FILE and terminates the listener.

    Args:
        key: A pynput Key or KeyCode object representing the pressed key.

    Returns:
        False when ESC is pressed, signaling pynput to stop the listener.
        None otherwise.
    """
    global start_time

    # MANUAL CUT (SPACE)
    if key == keyboard.Key.space:
        # Insert a ghost point 2 seconds ahead of the last recorded position.
        # process_data.py segments on dt > 0.5s, so this forces a clean cut
        # without requiring any changes to the processor's segmentation logic.
        last_pos = raw_data["movements"][-1] if raw_data["movements"] else (0, 0, 0)
        x, y, t = last_pos

        # The +2.0s offset guarantees dt >> 0.5s threshold in process_data.py.
        raw_data["movements"].append((x, y, t + 2.0))

        print(f"[OK] Gesture cut. Ready for next recording...", end="\r")

    # EXIT (ESC)
    if key == keyboard.Key.esc:
        print("\n[INFO] Saving gesture library...")
        # Wrap movements in the structure expected by process_data.py;
        # scrolls are left empty as this recorder captures mouse gestures only.
        final_structure = {
            "movements": raw_data["movements"],
            "scrolls": []
        }
        with open(OUTPUT_FILE, "w") as f:
            json.dump(final_structure, f)
        print(f"[SUCCESS] Gesture library saved to '{OUTPUT_FILE}'.")
        return False

# Start both listeners; block on the keyboard listener until ESC terminates it.
mouse_listener = mouse.Listener(on_move=on_move)
keyboard_listener = keyboard.Listener(on_press=on_press)

mouse_listener.start()
keyboard_listener.start()
keyboard_listener.join()