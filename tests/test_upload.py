"""Dry-run integration test for the upload_video_playwright pipeline.

Invokes the full Playwright automation flow with dry_run=True so every
step (browser launch, stealth injection, file input, caption entry) is
exercised without submitting the post to TikTok.

Usage:
    python -m tests.test_upload
"""
import os
import sys
from pathlib import Path

# Ensure the project root is on sys.path so 'engine' imports resolve.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.tiktok_driver import upload_video_playwright

# Place any .mp4 file in queue/ and update the filename here.
VIDEO_TEST = str(PROJECT_ROOT / "queue" / "clip_01_bourreau.mp4")
DESC_TEST = "Description de test #test #fyp"

if __name__ == "__main__":
    if not os.path.exists(VIDEO_TEST):
        print("[ERROR] Test video not found. Update VIDEO_TEST with a valid path.")
        exit()

    print("[INFO] Launching dry-run test (no post will be submitted)...")

    # dry_run=True exercises the full automation flow without the final publish step.
    success, msg = upload_video_playwright(VIDEO_TEST, DESC_TEST, dry_run=True)

    if success:
        print("\n[SUCCESS] Dry-run passed: all automation steps completed successfully.")
    else:
        print(f"\n[ERROR] Dry-run failed: {msg}")