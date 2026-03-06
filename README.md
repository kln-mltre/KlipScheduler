# KlipScheduler

An automated posting manager and scheduler, originally built as an extension for KlipMachine. 

The project solves a specific problem: automating video uploads to platforms like TikTok Studio without relying on official APIs (which often limit reach or features) and without triggering bot detection systems. 

It consists of a user-friendly Streamlit dashboard to manage the content queue, and a robust background Python worker that drives a stealth browser to perform the actual uploads using human-like interactions.

## Architecture & Core Features

### 1. Dashboard (Streamlit)
The interface allows for single-post scheduling or bulk processing via ZIP archives.

* **Single Post Mode:** Upload an MP4 video. You can manually write the description or use the AI Tagger.
* **AI Tagger:** Integrates with the Groq API (Llama-3) to auto-generate viral descriptions and hashtags based on the video filename.
* **Smart Scheduling:** An "Auto" button finds the next available optimal posting slot (12:00, 18:00, or 22:00), respecting a hard cap of 4 posts per day to avoid spam penalties.

![Classic Mode](assets/classic-mode.png)

* **Bulk Mode (Auto-Pilot):** Drop a ZIP file containing multiple videos. The system automatically extracts the files, generates AI metadata for each, and maps them across the week using the smart scheduling algorithm.

![Zip Mode](assets/zip-mode.png)

### 2. Queue Management
A comprehensive view of the SQLite database. Posts can be rescheduled or cancelled on the fly.

* **Calendar View:** Visual overview of the month using FullCalendar.

![Schedule Calendar](assets/schedule-calendar.png)

* **List View:** Detailed status of each post (Scheduled, Posted, Error).

![Schedule List](assets/schedule-list.png)

### 3. The Worker & Human Mimicry (Playwright)
Standard automation scripts are easily detected by modern web platforms. The worker process bypasses this using several custom implementations:

* **BioMouse:** Instead of moving the cursor in straight lines, the script uses a pre-recorded JSON library of actual human mouse movements (`human_library.json`). When the bot needs to click a button, it selects a gesture from the library, calculates the required distance and angle, and applies a geometric transformation to map the human trajectory to the target coordinates.
* **Typing Simulation:** Simulates variable keystroke delays, pauses between words, and even occasional typos followed by immediate backspace corrections.
* **Stealth Context:** Uses a persistent Chrome profile (`tiktok_profile/`) to retain cookies and session data, minimizing login prompts and captcha triggers.

### 4. Inter-Process Communication (IPC)
The worker process spends most of its time sleeping between scheduled posts. To avoid polling the database constantly, it uses OS-level signals.

When a new post is scheduled via the dashboard, Streamlit finds the worker's PID and sends a `SIGUSR1` signal. The worker catches this signal, interrupts its current sleep cycle, recalculates the next due date, and goes back to sleep. This ensures the schedule is always up to date without wasting CPU cycles or requiring manual restarts.

**Worker calculating initial sleep time:**
![Worker Before Signal](assets/worker-before-sigusr.png)

**Worker reacting to a schedule change via SIGUSR1:**
![Worker After Signal](assets/worker-after-sigusr.png)

## Installation

1. Clone the repository and navigate to the folder.
2. Create and activate a virtual environment.
```bash
python3 -m venv venv
source venv/bin/activate
```
3. Install the required Python packages.
```bash
pip install -r requirements.txt
```
4. Install Playwright browser binaries.
```bash
playwright install
```
5. Create a `.env` file in the root directory and add your Groq API key for the AI tagger.
```text
GROQ_API_KEY=your_api_key_here
```

## Setup & Usage

### Step 1: Initialize the Database
Before running any component, initialize the SQLite database structure. This creates the required folders and tables.
```bash
python3 engine/db_manager.py
```

### Step 2: Initialize the Browser Profile
You need to log in to your account manually to save the session cookies. Run the setup script:
```bash
python3 engine/setup_login.py
```
A browser will open. Log in, browse for a few seconds, and close the window. The session is now saved in `tiktok_profile/`.

### Step 3: Build the Human Gesture Library
The bot relies on a library of actual human mouse movements to evade detection. You need to record your own gestures before running the worker.

First, run the recorder:
```bash
python3 engine/recorder.py
```
Move your mouse naturally across the screen. Press the SPACE bar to mark the end of a gesture. Repeat this a few dozen times to create a diverse dataset. Press ESC to save the raw data.

Then, process the raw data into a normalized library:
```bash
python3 engine/process_data.py
```
This will generate the `data/human_library.json` file required by the BioMouse module.

### Step 4: Start the Engine
You need to run the dashboard and the worker in two separate terminals. Ensure your virtual environment is activated in both.

**Terminal 1 (Dashboard):**
```bash
streamlit run dashboard/app.py
```

**Terminal 2 (Worker):**
```bash
python3 engine/worker.py
```

The system is now fully operational. Drop your videos in the dashboard and let the worker handle the rest.