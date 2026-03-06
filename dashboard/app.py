import streamlit as st
import sys
import os
import time
import zipfile 
import random 
import shutil
from pathlib import Path
from datetime import datetime, timedelta, time as dt_time
import streamlit.components.v1 as components
import signal 
import subprocess

root_dir = Path(__file__).parent.parent  
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from engine.db_manager import create_post, get_scheduled_posts, get_all_posts, delete_post
from engine.ai_tagger import generate_viral_metadata


def wake_up_worker():
    """Interrupts the background worker process to force an immediate schedule recalculation.

    Locates all running instances of worker.py via pgrep and sends SIGUSR1 to each.
    SIGUSR1 is used (rather than SIGTERM) to trigger a non-destructive wakeup, allowing
    the worker to recalculate its next sleep interval without restarting.
    Silent on failure: if the worker is not running, the error is swallowed intentionally.
    """
    try:
        # pgrep matches any process whose command line contains 'worker.py'
        output = subprocess.check_output(["pgrep", "-f", "worker.py"])
        pids = output.decode().strip().split('\n')
        for pid_str in pids:
            os.kill(int(pid_str), signal.SIGUSR1)
            print(f"[INFO] SIGUSR1 sent to worker (PID: {pid_str})")
    except Exception:
        # Worker is not running — no action needed.
        pass

def calculate_smart_slots(start_date, number_of_videos, existing_posts):
    """Computes the next available posting slots at target hours, respecting daily caps.

    Iterates day by day from start_date, assigning videos to available slots at TARGET_HOURS
    (12:00, 18:00, 22:00). Minutes within each hour are randomized to avoid platform-side
    pattern detection. Both manual and auto-scheduled posts count toward the daily cap.

    Args:
        start_date: The earliest date (date or datetime) from which to begin scheduling.
        number_of_videos: The total number of slots to find.
        existing_posts: List of post dicts already in the database, used to detect collisions.

    Returns:
        A list of datetime objects representing the assigned posting times, in ascending order.
    """
    # Maximum posts allowed per calendar day to respect platform rate-limit conventions.
    MAX_PER_DAY = 4
    # Target posting hours chosen to align with peak audience activity windows.
    TARGET_HOURS = [12, 18, 22]

    # --- 1. BUILD COLLISION MAPS FROM EXISTING POSTS ---
    # date objects are used as keys (not datetime) to guarantee consistent daily aggregation.
    daily_counts = {}
    occupied_slots = set()

    for p in existing_posts:
        # Strip sub-second precision that some DB drivers append to datetime strings.
        t_str = str(p['scheduled_time']).split('.')[0]
        try:
            t = datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

        # Count posts per day (date only, time is irrelevant for the cap check).
        d_key = t.date()
        daily_counts[d_key] = daily_counts.get(d_key, 0) + 1

        # Mark the exact hour-granularity slot as occupied to prevent time collisions.
        s_key = f"{t.year}-{t.month}-{t.day}-{t.hour}"
        occupied_slots.add(s_key)

    found_slots = []

    # Normalize start_date to a pure date object so timedelta arithmetic is consistent.
    current_cursor = start_date.date() if isinstance(start_date, datetime) else start_date

    # --- 2. MAIN SCHEDULING LOOP ---
    while len(found_slots) < number_of_videos:

        # A. DAILY CAP PRE-CHECK: skip the entire day early if it is already full.
        if daily_counts.get(current_cursor, 0) >= MAX_PER_DAY:
            current_cursor += timedelta(days=1)
            continue

        # B. ITERATE OVER TARGET HOURS for the current day.
        for hour in TARGET_HOURS:
            # Exit inner loop as soon as the required number of slots is reached.
            if len(found_slots) >= number_of_videos:
                break

            # C. INTRA-LOOP CAP RE-CHECK: re-evaluate after each slot is appended, because
            #    a slot filled earlier in this same iteration may have saturated the day cap.
            if daily_counts.get(current_cursor, 0) >= MAX_PER_DAY:
                break

            slot_key = f"{current_cursor.year}-{current_cursor.month}-{current_cursor.day}-{hour}"

            # D. AVAILABILITY CHECK: skip if another post already occupies this hour.
            if slot_key not in occupied_slots:
                # Randomize within the hour to reduce deterministic scheduling footprint.
                minute = random.randint(0, 55)
                final_dt = datetime.combine(current_cursor, dt_time(hour=hour, minute=minute))

                # Discard any slot that falls in the past (e.g., when start_date is today).
                if final_dt > datetime.now():
                    found_slots.append(final_dt)

                    # Update both structures immediately so the next iteration sees them.
                    occupied_slots.add(slot_key)
                    daily_counts[current_cursor] = daily_counts.get(current_cursor, 0) + 1

        # Advance cursor to the next calendar day.
        current_cursor += timedelta(days=1)

    return found_slots

# --- CONFIGURATION PAGE ---
st.set_page_config(
    page_title="KlipScheduler",
    page_icon="🗓",
    layout="wide",
    initial_sidebar_state="collapsed"
)


# =============================================================================
# CSS STYLING
# =============================================================================

st.markdown("""
<style>
    /* --- GLOBAL LAYOUT --- */
    .block-container {
        padding-top: 2rem;
        padding-bottom: 2rem;
        max-width: 1400px !important;
    }
    
    /* --- TABS --- */
    .stTabs [data-baseweb="tab-list"] {
        gap: 2rem;
        background-color: transparent;
    }
    .stTabs [data-baseweb="tab"] {
        height: 50px;
        white-space: pre-wrap;
        background-color: transparent;
        border-radius: 4px;
        color: #9ca3af;
        font-weight: 600;
        padding: 0 1rem;
    }
    .stTabs [aria-selected="true"] { color: #8b5cf6 !important; }
    .stTabs [data-baseweb="tab-highlight"] { background-color: #6366f1 !important; }

    /* --- BUTTONS --- */
    div.stButton > button[kind="primary"] {
        background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%) !important;
        color: white !important;
        border: none !important;
        box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        opacity: 1 !important;
    }
    div.stButton > button[kind="primary"]:hover {
        background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%) !important;
        box-shadow: 0 10px 15px -3px rgba(67, 56, 202, 0.3);
    }
    div.stButton > button:disabled {
        background: #374151 !important;
        color: #9ca3af !important;
        cursor: not-allowed;
        opacity: 0.6 !important;
    }

    /* --- INPUT & TEXTAREA OVERRIDES ---                           */
    /* Streamlit's default focus ring is red; these rules replace   */
    /* it with a purple halo consistent with the design system.     */
    
    /* 1. Override the outer wrapper background and border. */
    .stTextInput > div > div, 
    .stTextArea > div > div, 
    .stDateInput > div > div, 
    .stTimeInput > div > div,
    .stSelectbox > div > div {
        background-color: rgba(255, 255, 255, 0.03) !important;
        border: 1px solid rgba(255, 255, 255, 0.1) !important;
        border-radius: 8px !important;
        color: white !important;
        /* Suppress the default browser/Streamlit red shadow on focus. */
        box-shadow: none !important; 
    }

    /* 2. Apply purple ring on focus. */
    .stTextInput > div > div:focus-within, 
    .stTextArea > div > div:focus-within, 
    .stDateInput > div > div:focus-within, 
    .stTimeInput > div > div:focus-within,
    .stSelectbox > div > div:focus-within {
        border-color: #6366f1 !important; 
        box-shadow: 0 0 0 1px #6366f1 !important;
    }

    /* 3. Ensure text and caret colors are consistent. */
    .stTextInput input, .stTextArea textarea {
        color: white !important;
        caret-color: #6366f1 !important;
    }

    /* 4. Calendar widget theming. */
    [data-baseweb="calendar"] { background-color: #1f2937 !important; }
    [data-baseweb="calendar"] button:hover { background-color: rgba(99, 102, 241, 0.2) !important; }
    
    /* --- FILE UPLOADER --- */
    [data-testid="stFileUploader"] section {
        background-color: rgba(255, 255, 255, 0.02);
        border: 1px dashed rgba(255, 255, 255, 0.2);
    }
    [data-testid="stFileUploader"] section:hover {
        border-color: #6366f1 !important;
        background-color: rgba(99, 102, 241, 0.05);
    }
    [data-testid="stFileUploader"] button {
        border-color: rgba(255,255,255,0.1) !important;
        color: white !important;
    }

    /* --- POST CARDS & VIDEO PLAYER --- */
    [data-testid="column"] {
        background-color: rgba(255, 255, 255, 0.02);
        padding: 1.5rem;
        border-radius: 12px;
        border: 1px solid rgba(255, 255, 255, 0.05);
    }
    [data-testid="stVideo"] {
        max-height: 350px;
        overflow: hidden;
        border-radius: 8px;
        background-color: black;
        display: flex;
        justify-content: center;
    }
    video {
        max-height: 675px !important;
        width: auto !important;
        margin: 0 auto;
    }
</style>
""", unsafe_allow_html=True)


# =============================================================================
# UTILITIES
# =============================================================================

QUEUE_DIR = root_dir / "queue"
QUEUE_DIR.mkdir(exist_ok=True)

def save_uploaded_file(uploaded_file):
    """Persists an in-memory Streamlit uploaded file to the QUEUE_DIR on disk.

    Sanitizes the filename by replacing spaces with underscores to avoid
    path-handling issues on all platforms.

    Args:
        uploaded_file: A Streamlit UploadedFile object (or None).

    Returns:
        A Path object pointing to the saved file, or None if no file was provided.
    """
    if uploaded_file is None:
        return None
    safe_name = uploaded_file.name.replace(" ", "_")
    save_path = QUEUE_DIR / safe_name
    with open(save_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return save_path


# =============================================================================
# HEADER
# =============================================================================

st.title("KlipScheduler")
st.caption("Automated Posting Manager • V1.0")
st.markdown("<br>", unsafe_allow_html=True)

# =============================================================================
# NAVIGATION TABS
# =============================================================================

tab_new, tab_queue, tab_settings = st.tabs(["New Post", "Queue", "Accounts"])

# JS INJECTION: AUTOMATIC TAB SWITCH
# Streamlit provides no native API to switch tabs programmatically; a JS click
# on the target tab button is the standard workaround for post-action redirects.
if st.session_state.get("switch_to_tab_new"):
    st.session_state.switch_to_tab_new = False  # Consume the signal immediately to prevent re-triggering.
    # Locate the first tab button (index 0 = "New Post") and simulate a click.
    components.html("""
        <script>
            var tabs = window.parent.document.querySelectorAll('button[data-baseweb="tab"]');
            if (tabs.length > 0) {
                tabs[0].click();
            }
        </script>
    """, height=0, width=0)

# =============================================================================
# TAB 1: NEW POST
# =============================================================================
with tab_new:
    
    if "reset_counter" not in st.session_state:
            st.session_state.reset_counter = 0

    # Session state for AI-generated metadata (description and hashtags).
    if "ia_desc" not in st.session_state: st.session_state.ia_desc = ""
    if "ia_tags" not in st.session_state: st.session_state.ia_tags = ""
    if "current_video_path" not in st.session_state: st.session_state.current_video_path = None

    # Edit mode state: populated when rescheduling an existing post from the queue.
    if "edit_date" not in st.session_state: st.session_state.edit_date = None
    if "edit_time" not in st.session_state: st.session_state.edit_time = None

    # Flag: True when a ZIP archive is detected, switching the UI to batch mode.
    is_batch_mode = False
    uploaded_zip = None

    col_upload, col_details = st.columns([1, 1], gap="large")

    # LEFT COLUMN: FILE UPLOAD & VIDEO PREVIEW
    with col_upload:
        st.markdown("### 1. Source Files")

        # UPLOAD WIDGET
        # The widget key is tied to reset_counter so it resets on schedule/cancel
        # without disrupting the displayed filename during normal interaction.
        universal_file = st.file_uploader(
            "Drop a video (MP4) or an archive (ZIP)", 
            type=["mp4", "mov", "zip"], 
            key=f"univ_uploader_{st.session_state.reset_counter}",
            help="Drag and drop a file here."


        )

        # FILE TYPE ROUTING
        if universal_file:
            # CASE A: ZIP archive triggers batch scheduling mode.
            if universal_file.name.endswith(".zip"):
                is_batch_mode = True
                uploaded_zip = universal_file
                st.success(f"Batch archive detected: {universal_file.name}")
                st.info("Configure the scheduling options on the right.")

            # CASE B: Single video file.
            else:
                # Persist the file to disk immediately to make it accessible to the worker.
                saved_path = save_uploaded_file(universal_file)

                # Store the path in session state for the form and video player below.
                st.session_state.current_video_path = str(saved_path)

                # reset_counter is NOT incremented here: keeping the widget key stable
                # preserves the displayed filename in the upload zone after saving.

        # VIDEO PREVIEW
        # Rendered beneath the uploader for both fresh uploads and edit-mode restores.
        if st.session_state.get("current_video_path"):
            # Safety check: the file may have been manually removed from disk.
            if os.path.exists(st.session_state.current_video_path):
                st.video(st.session_state.current_video_path)
            else:
                pass

    # RIGHT COLUMN: SUBTITLES, AI ANALYSIS & SCHEDULING FORM
    with col_details:

        # CASE 1: BATCH MODE (ZIP DETECTED)
        if is_batch_mode and uploaded_zip:
            st.markdown("### Bulk Scheduling (Auto-Pilot)")
            st.markdown("""
            This mode will automatically:
            1. Extract videos and subtitles from the archive
            2. Analyze each video with the AI tagger
            3. Schedule them across available slots: **12:00, 18:00, 22:00**

            (Requires a ZIP formatted to KlipMachine conventions:
            each video must include a subtitle file with the same stem,
            e.g. `video1.mp4` + `video1.srt`)
            """)
            
            st.markdown("---")
            start_date_batch = st.date_input("Start publishing from:", datetime.now() + timedelta(days=1))

            if st.button("Run analysis and schedule", type="primary", use_container_width=True):
                progress_bar = st.progress(0, text="Starting...")
                status_text = st.empty()

                # STEP 1: Extract archive contents to a temporary staging directory.
                status_text.text("Extracting archive...")
                temp_extract_dir = QUEUE_DIR / f"batch_{int(time.time())}"
                temp_extract_dir.mkdir(exist_ok=True)

                with zipfile.ZipFile(uploaded_zip, 'r') as z:
                    z.extractall(temp_extract_dir)

                # STEP 2: Inventory extracted files by type.
                video_files = []
                for ext in ["*.mp4", "*.MP4", "*.mov", "*.MOV"]:
                    video_files.extend(list(temp_extract_dir.rglob(ext)))

                srt_files = []
                for ext in ["*.srt", "*.SRT", "*.ass", "*.ASS", "*.txt"]:
                    srt_files.extend(list(temp_extract_dir.rglob(ext)))

                if not video_files:
                    st.error(f"No video files found in archive. (Scanned: {temp_extract_dir})")
                    st.stop()


                # STEP 3: Compute the posting schedule against existing DB entries.
                existing_posts = get_all_posts()
                smart_dates = calculate_smart_slots(start_date_batch, len(video_files), existing_posts)

                # STEP 4: Process each video sequentially.
                for i, vid_path in enumerate(video_files):
                    status_text.text(f"Processing video {i+1}/{len(video_files)}: {vid_path.name}")
                    progress_bar.progress((i) / len(video_files))

                    # A. Locate the matching subtitle file by stem (e.g., clip1.mp4 -> clip1.srt).
                    matching_srt = None
                    for srt in srt_files:
                        if srt.stem == vid_path.stem:
                            matching_srt = srt
                            break

                    # B. Generate AI metadata from the video filename.
                    desc, tags = "", ""
                    try:
                        meta = generate_viral_metadata(vid_path.name)
                        desc = meta.get("description", "")
                        tags = meta.get("hashtags", "")
                    except Exception as e:
                        print(f"[ERROR] AI tagging failed for {vid_path.name}: {e}")
                        desc = ""

                    # C. Move files out of the temporary directory into the permanent queue.
                    final_video_path = QUEUE_DIR / vid_path.name
                    shutil.move(str(vid_path), str(final_video_path))

                    final_srt_path = ""
                    if matching_srt:
                        final_srt_path = QUEUE_DIR / matching_srt.name
                        shutil.move(str(matching_srt), str(final_srt_path))

                    # D. Persist the scheduled post to the database.
                    assigned_date = smart_dates[i]
                    create_post(
                        video_path=str(final_video_path),
                        subtitle_path=str(final_srt_path),
                        description=desc,
                        hashtags=tags,
                        scheduled_time=assigned_date
                    )

                # Wake the worker so it recalculates its next sleep interval immediately.
                wake_up_worker()

                progress_bar.progress(100)
                status_text.text("Done!")
                st.success(f"{len(video_files)} videos scheduled successfully!")

                # Clean up temporary extraction directory.
                shutil.rmtree(temp_extract_dir)

                time.sleep(3)
                st.session_state.reset_counter += 1
                st.rerun()

        # CASE 2: SINGLE POST MODE
        else:
            st.markdown("### 2. AI Analysis")

            st.info("The AI tagger analyzes the video filename to automatically generate viral descriptions and hashtags.")

            st.markdown("<br>", unsafe_allow_html=True)

            # WIDGET KEY DEFINITION
            # Keys are defined before widget creation so their values can be pre-populated
            # programmatically (e.g., after an AI generation or an edit-mode restore).
            current_desc_key = f"desc_input_{st.session_state.reset_counter}"
            current_tags_key = f"tags_input_{st.session_state.reset_counter}"
            if current_desc_key not in st.session_state:
                st.session_state[current_desc_key] = st.session_state.ia_desc
            if current_tags_key not in st.session_state:
                st.session_state[current_tags_key] = st.session_state.ia_tags

            # AI METADATA BUTTON
            if st.session_state.current_video_path:
                if st.button("Generate Metadata (AI)", type="primary", use_container_width=True):
                    with st.spinner("Analyzing title..."):
                        # Extract only the filename; the AI tagger derives context from it.
                        video_filename = Path(st.session_state.current_video_path).name
                        metadata = generate_viral_metadata(video_filename)

                        st.session_state.ia_desc = metadata["description"]
                        st.session_state.ia_tags = metadata["hashtags"]
                        st.session_state[current_desc_key] = metadata["description"]
                        st.session_state[current_tags_key] = metadata["hashtags"]
                        st.success("Description generated successfully!")
            else:
                st.info("Upload a video on the left to enable AI title analysis.")

            st.markdown("---")
            st.markdown("### 3. Scheduling")

            st.markdown("""
            <style>
                /* 1. The outer baseweb "textarea" wrapper is a double-border artefact;
                      making it invisible prevents the visual duplication. */
                div[data-testid="stTextArea"] div[data-baseweb="textarea"] {
                    background-color: transparent !important;
                    border: none !important;
                    box-shadow: none !important;
                }

                /* 2. Apply design-system styling to the inner "base-input" container. */
                div[data-testid="stTextArea"] div[data-baseweb="base-input"] {
                    background-color: rgba(255, 255, 255, 0.03) !important;
                    border: 1px solid rgba(255, 255, 255, 0.1) !important;
                    border-radius: 8px !important;
                    box-shadow: none !important;
                }

                /* 3. Purple focus ring on the inner container. */
                div[data-testid="stTextArea"] div[data-baseweb="base-input"]:focus-within {
                    border-color: #6366f1 !important;
                    box-shadow: 0 0 0 1px #6366f1 !important;
                }

                /* 4. Ensure the raw textarea element itself is transparent (styles are on wrapper). */
                div[data-testid="stTextArea"] textarea {
                    background-color: transparent !important;
                    border: none !important;
                    box-shadow: none !important;
                    color: white !important;
                    caret-color: #6366f1 !important;
                }
            </style>
            """, unsafe_allow_html=True)

            # TEXT FIELDS (outside a st.form to allow independent state mutations)
            desc_input = st.text_area(
                "Description", 
                height=100,
                key=current_desc_key 
            )
            
            tags_input = st.text_area(
                "Hashtags", 
                height=60,
                key=current_tags_key 
            )
            
            # DATE & TIME SELECTORS
            # Default values: restored from edit_date/edit_time if in edit mode, otherwise now.
            default_d = st.session_state.edit_date if st.session_state.edit_date else datetime.now()
            default_t = st.session_state.edit_time if st.session_state.edit_time else (datetime.now() + timedelta(minutes=5)).time()

            # Three-column layout: Date | Time | Auto button.
            c_date, c_time, c_auto = st.columns([2, 2, 1])
            
            with c_date:
                d = st.date_input("Date", value=default_d)
            
            with c_time:
                t = st.time_input("Time", value=default_t, step=60)
            
            with c_auto:
                # Two empty st.write() calls vertically align the button with the adjacent inputs.
                st.write("")
                st.write("")
                if st.button("Auto", help="Find the next available slot (12:00, 18:00, 22:00)"):
                    existing = get_all_posts()
                    # Request a single slot starting from now.
                    smart_slots = calculate_smart_slots(datetime.now(), 1, existing)

                    if smart_slots:
                        best_dt = smart_slots[0]
                        # Update the edit state so the date/time widgets re-render with the new defaults.
                        st.session_state.edit_date = best_dt.date()
                        st.session_state.edit_time = best_dt.time()
                        st.toast(f"Slot found: {best_dt.strftime('%d/%m at %H:%M')}", icon="✅")
                        time.sleep(1)
                        st.rerun()
                    else:
                        st.warning("No available slot found.")
            
            st.markdown("<br>", unsafe_allow_html=True)
                
            # SCHEDULE BUTTON
            can_submit = st.session_state.current_video_path is not None
            submit_label = "Schedule post" if can_submit else "Upload a video on the left first"

            if st.button(submit_label, type="primary", use_container_width=True, disabled=not can_submit):
                final_video_path = st.session_state.current_video_path
                saved_sub_path = ""
                scheduled_datetime = datetime.combine(d, t)

                success = create_post(
                    video_path=final_video_path,
                    subtitle_path=saved_sub_path,
                    description=desc_input,
                    hashtags=tags_input,
                    scheduled_time=scheduled_datetime
                )

                if success:
                    # Wake the worker to recalculate its sleep interval immediately.
                    wake_up_worker()

                    st.success(f"Scheduled for {scheduled_datetime.strftime('%d/%m at %H:%M')}")
                    # Reset form state.
                    st.session_state.ia_desc = ""
                    st.session_state.ia_tags = ""
                    st.session_state.current_video_path = None
                    st.session_state.edit_date = None
                    st.session_state.edit_time = None
                    st.session_state.reset_counter += 1
                    time.sleep(1)
                    st.rerun()

            # RESET BUTTON
            if st.button("Reset", type="secondary", use_container_width=True):
                st.session_state.ia_desc = ""
                st.session_state.ia_tags = ""
                st.session_state.current_video_path = None
                st.session_state.edit_date = None
                st.session_state.edit_time = None
                st.session_state.reset_counter += 1
                st.rerun()

# =============================================================================
# TAB 2: QUEUE & CALENDAR
# =============================================================================
with tab_queue:
    try:
        from streamlit_calendar import calendar
    except ImportError:
        st.error("[ERROR] Missing dependency. Install it with: `pip install streamlit-calendar`")
        st.stop()

    # 1. INTERNAL CSS (injected into the FullCalendar iframe to apply the design-system palette)
    calendar_custom_css = """
    .fc-button-primary {
        background-color: #6366f1 !important;
        border-color: #6366f1 !important;
        opacity: 1 !important;
    }
    .fc-button-primary:hover {
        background-color: #4f46e5 !important;
        border-color: #4f46e5 !important;
    }
    .fc-button-active {
        background-color: #4338ca !important;
        border-color: #4338ca !important;
    }
    .fc-daygrid-day-frame {
        height: 110px !important;
        min-height: 110px !important;
    }
    /* Selection highlight color. */
    .fc-highlight {
        background: rgba(99, 102, 241, 0.2) !important;
        border: 1px solid #6366f1 !important;
    }
    """

    # 2. EXTERNAL CSS (adjusts the height of the Streamlit iframe wrapper)
    st.markdown("""
        <style>
        iframe[title="streamlit_calendar.calendar"] {
            height: 700px !important;
            min-height: 700px !important;
        }
        </style>
    """, unsafe_allow_html=True)

    # 3. DATA: Fetch all posts and map them to FullCalendar event objects.
    posts = get_all_posts()
    calendar_events = []
    now = datetime.now()
    
    if posts:
        for p in posts:
            t_str = str(p['scheduled_time']).split('.')[0]
            try:
                sched_dt = datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue 
            
            status = p.get('status', 'scheduled')
            if status == 'posted': color = "#22c55e"
            elif status == 'error': color = "#ef4444"
            elif status == 'scheduled' and sched_dt < now: color = "#eab308"
            else: color = "#3b82f6"
            
            calendar_events.append({
                "title": f"{Path(p['video_path']).name}",
                "start": sched_dt.isoformat(),
                "end": (sched_dt + timedelta(minutes=60)).isoformat(),
                "backgroundColor": color,
                "borderColor": color,
                "allDay": False,
                "extendedProps": {"original_id": p['id']}
            })

    # 4. CALENDAR OPTIONS
    calendar_options = {
        "editable": False,
        "navLinks": False,
        "locale": "fr",
        "timeZone": "local",
        "selectable": True,  # Enables native date-click highlighting.
        "headerToolbar": {
            "left": "prev,next today",
            "center": "title",
            "right": "dayGridMonth,listWeek"
        },
        "initialView": "dayGridMonth",
        "height": "700px",
        "dayMaxEvents": 3,
        "fixedWeekCount": False,
        "showNonCurrentDates": False,
    }
    
    # 5. RENDER CALENDAR (custom_css is passed directly to the FullCalendar instance)
    cal_state = calendar(
        events=calendar_events,
        options=calendar_options,
        custom_css=calendar_custom_css,
        key="cal_final_custom"
    )

    st.markdown("---")

    # 6. FILTERING LOGIC: resolve which posts to display in the list below the calendar.
    selected_posts = posts
    filter_label = "Overview"

    # A. Event click: show only the clicked post.
    if cal_state.get("eventClick"):
        event_id = cal_state["eventClick"]["event"]["extendedProps"]["original_id"]
        selected_posts = [p for p in posts if p['id'] == event_id]
        filter_label = "Selected post"

    # B. Date click: show all posts scheduled on that day.
    elif cal_state.get("dateClick"):
        raw_date = cal_state["dateClick"]["date"]  # e.g. 2026-02-09T00:00:00Z
        clean_date_str = raw_date.split("T")[0]

        # FullCalendar returns dateClick dates in UTC at midnight, which causes a -1 day
        # offset when the local timezone is UTC+N. Adding one day corrects this.
        clicked_date_obj = datetime.strptime(clean_date_str, "%Y-%m-%d").date()
        corrected_date = clicked_date_obj + timedelta(days=1)
        new_selection = corrected_date.isoformat()

        # Re-run immediately on date change; without this, the list only updates on the
        # second click because Streamlit does not detect the cal_state mutation alone.
        if "last_selected_date" not in st.session_state or st.session_state.last_selected_date != new_selection:
            st.session_state.last_selected_date = new_selection
            st.rerun()

        filter_label = f"Posts on {corrected_date.strftime('%d/%m/%Y')}"

        # Filter posts matching the corrected date.
        selected_posts = []
        for p in posts:
            t_str = str(p['scheduled_time']).split('.')[0]
            p_dt = datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
            if p_dt.date() == corrected_date:
                selected_posts.append(p)

    # 7. POST LIST
    st.markdown(f"#### {filter_label}")

    if not selected_posts:
        st.info("No posts for this selection.")

    for p in selected_posts:
        t_str = str(p['scheduled_time']).split('.')[0]
        sched_dt = datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
        status = p.get('status', 'scheduled')

        if status == 'posted': border, icon, txt = "#22c55e", "✅", "Posted"
        elif status == 'error': border, icon, txt = "#ef4444", "❌", "Error"
        elif status == 'scheduled' and sched_dt < now: border, icon, txt = "#eab308", "⚠️", "Overdue"
        else: border, icon, txt = "#3b82f6", "⏳", "Scheduled"

        with st.container():
            st.markdown(f"""
            <div style="
                background-color: rgba(255,255,255,0.03); 
                border: 1px solid {border}; 
                border-left: 5px solid {border};
                border-radius: 8px; 
                padding: 15px; 
                margin-bottom: 10px;
                display: flex; align-items: center; gap: 15px;
            ">
                <div style="font-size: 1.5rem;">{icon}</div>
                <div style="flex-grow: 1;">
                    <div style="font-weight: bold; color: white;">{Path(p['video_path']).name}</div>
                    <div style="font-size: 0.85em; color: #9ca3af;">{p['final_caption'][:60]}...</div>
                </div>
                <div style="text-align: right; min-width: 140px;">
                    <div style="font-weight: bold; color: white;">{sched_dt.strftime('%d/%m at %H:%M')}</div>
                    <div style="font-size: 0.8em; color: {border}; font-weight: 600;">{txt}</div>
                </div>
            </div>
            """, unsafe_allow_html=True)
            
            # ACTION BUTTONS: two-column layout (ReSchedule | Cancel)
            c_edit, c_del = st.columns([0.11, 1])

            # RESCHEDULE button: restores post data into the new-post form and removes
            # the current DB entry to prevent duplicates (it is recreated on form submit).
            with c_edit:
                if st.button("ReSchedule", key=f"edit_{p['id']}", help="Edit"):

                    orig_path = Path(p['video_path'])

                    st.session_state.current_video_path = str(orig_path)
                    st.session_state.ia_desc = p.get('description', '')
                    st.session_state.ia_tags = p.get('hashtags', '')

                    dt_obj = datetime.strptime(str(p['scheduled_time']).split('.')[0], "%Y-%m-%d %H:%M:%S")
                    st.session_state.edit_date = dt_obj.date()
                    st.session_state.edit_time = dt_obj.time()

                    delete_post(p['id'])
                    wake_up_worker()

                    # Signal the tab-switch JS injection and redirect.
                    st.session_state.switch_to_tab_new = True
                    st.toast("Edit ready! Redirecting...", icon="✏️")
                    time.sleep(1)
                    st.rerun()
            with c_del:
                if st.button("Cancel", key=f"del_{p['id']}", help="Delete"):
                    delete_post(p['id'])
                    wake_up_worker()
                    st.rerun()

# =============================================================================
# TAB 3: SETTINGS
# =============================================================================
with tab_settings:
    st.markdown("### Account Configuration")
    st.info("Multi-account management coming soon.")

# =============================================================================
# FOOTER
# =============================================================================
st.markdown("<br><br><hr style='border-color: #374151;'>", unsafe_allow_html=True)
st.caption("KlipScheduler v1.0 • A KlipMachine Extension by KLN")