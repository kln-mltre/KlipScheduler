import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent

INPUT_FILE  = PROJECT_ROOT / "data" / "human_raw.json"
OUTPUT_FILE = PROJECT_ROOT / "data" / "human_library.json"

def process_movements(raw_data):
    """Parses raw recorder data and builds a structured gesture library for replay.

    Splits the continuous mouse movement timeline into discrete gestures using
    idle-time gaps, then normalizes each gesture to a relative origin of (0, 0).
    Scroll events are segmented into independent burst sequences and classified
    by scroll direction (down or up).

    The output library is serialized directly to OUTPUT_FILE as JSON.

    Args:
        raw_data: Dict loaded from the raw recorder JSON. Expected keys:
            'movements': list of [x, y, timestamp] triples.
            'scrolls': optional list of [dx, dy, timestamp] triples.

    Returns:
        None
    """
    movements = raw_data["movements"]
    scrolls = raw_data.get("scrolls", [])

    print(f"[INFO] Processing: slicing mouse gestures and sequencing scroll events...")

    library = {
        "gestures": [],
        "scrolls_down": [],
        "scrolls_up": []
    }

    # 1. MOUSE GESTURES (RAW MODE)
    current_gesture = []
    for i in range(len(movements)):
        x, y, t = movements[i]

        if i > 0:
            prev_t = movements[i-1][2]
            dt = t - prev_t

            # A pause longer than 0.5s is treated as a gesture boundary;
            # this threshold was tuned empirically to separate intentional moves
            # from idle cursor rests without over-segmenting fast trajectories.
            if dt > 0.5:
                if len(current_gesture) > 2:
                    # Normalize to a (0, 0) origin so gestures are position-independent
                    # and can be replayed at any screen location.
                    start_x, start_y, start_t = current_gesture[0]
                    normalized = []
                    for gx, gy, gt in current_gesture:
                        normalized.append([
                            gx - start_x,
                            gy - start_y,
                            gt - start_t
                        ])
                    library["gestures"].append(normalized)
                current_gesture = []

        current_gesture.append((x, y, t))

    # Flush the final gesture that was still accumulating when the loop ended.
    if len(current_gesture) > 2:
        start_x, start_y, start_t = current_gesture[0]
        normalized = []
        for gx, gy, gt in current_gesture:
            normalized.append([gx - start_x, gy - start_y, gt - start_t])
        library["gestures"].append(normalized)

    # 2. SCROLL EVENTS (BURST SEQUENCE MODE)
    if scrolls:
        current_seq = []
        last_t = scrolls[0][2]

        for i in range(len(scrolls)):
            dx, dy, t = scrolls[i]
            dt = t - last_t

            # Same 0.5s boundary rule as gestures: segment scroll bursts on idle gaps.
            if dt > 0.5 and current_seq:
                total_dy = sum(step[1] for step in current_seq)
                # Classify burst by net vertical displacement: positive = down, negative = up.
                if total_dy > 0: library["scrolls_down"].append(current_seq)
                elif total_dy < 0: library["scrolls_up"].append(current_seq)
                current_seq = []
                # Reset relative dt within the new burst so timing is self-contained.
                dt = 0.0

            current_seq.append([dx, dy, dt])
            last_t = t

        # Flush the final scroll burst.
        if current_seq:
            total_dy = sum(step[1] for step in current_seq)
            if total_dy > 0: library["scrolls_down"].append(current_seq)
            elif total_dy < 0: library["scrolls_up"].append(current_seq)

    print(f"[SUCCESS] Processing complete.")
    print(f"   Mouse gestures (raw):     {len(library['gestures'])}")
    print(f"   Scroll bursts  (down):    {len(library['scrolls_down'])}")

    with open(OUTPUT_FILE, "w") as f:
        json.dump(library, f)

if __name__ == "__main__":
    if not os.path.exists(INPUT_FILE):
        print(f"[ERROR] Input file '{INPUT_FILE}' not found.")
    else:
        with open(INPUT_FILE, "r") as f:
            raw = json.load(f)
        process_movements(raw)