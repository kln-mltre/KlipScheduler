import sqlite3
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).parent.parent 
DB_PATH = BASE_DIR / "assets" / "klip_scheduler.db"

def get_connection():
    """Establishes a connection to the SQLite database with row access as dictionaries.

    Returns:
        conn: sqlite3.Connection object with row_factory set to sqlite3.Row for dict-like access.
    """
    conn = sqlite3.connect(DB_PATH)
    # Set row_factory so columns are accessible by name (e.g., row['video_path']).
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Initializes the database structure and tables if they do not exist.

    Ensures the assets directory exists, creates 'accounts' and 'posts' tables,
    and inserts a default account if none are present.

    Returns:
        None
    """
    # Ensure assets directory exists for DB file placement.
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = get_connection()
    cursor = conn.cursor()

    # Create accounts table (stores Firefox profile paths and TikTok account info).
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            platform TEXT DEFAULT 'tiktok',
            profile_path TEXT,
            is_active BOOLEAN DEFAULT 1
        )
    ''')

    # Create posts table (queue of scheduled posts).
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER,
            video_path TEXT NOT NULL,
            subtitle_path TEXT,
            description TEXT,
            hashtags TEXT,
            final_caption TEXT,
            scheduled_time DATETIME,
            status TEXT DEFAULT 'draft',
            error_message TEXT,
            posted_at DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(account_id) REFERENCES accounts(id)
        )
    ''')

    # Insert a default account if none exist.
    cursor.execute("SELECT count(*) FROM accounts")
    if cursor.fetchone()[0] == 0:
        print("[INFO] Creating default account...")
        cursor.execute(
            "INSERT INTO accounts (username, profile_path) VALUES (?, ?)",
            ("Main Account", "")
        )

    conn.commit()
    conn.close()
    print(f"[SUCCESS] Database initialized: {DB_PATH}")


def create_post(video_path: str, subtitle_path: str, description: str, hashtags: str, scheduled_time, account_id=1):
    """Inserts a new post into the database queue.

    Args:
        video_path: Path to the video file.
        subtitle_path: Path to the subtitle file.
        description: AI generated or manually written
        hashtags: AI generated or manually written
        scheduled_time: Datetime for scheduled posting.
        account_id: Account ID to associate (default: 1).

    Returns:
        True if insertion succeeded, False otherwise.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Concatenate description and hashtags for final caption.
    final_caption = f"{description} {hashtags}".strip()

    try:
        cursor.execute('''
            INSERT INTO posts (
                account_id, video_path, subtitle_path,
                description, hashtags, final_caption,
                scheduled_time, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'scheduled')
        ''', (account_id, str(video_path), str(subtitle_path), description, hashtags, final_caption, scheduled_time))
        conn.commit()
        return True
    except Exception as e:
        print(f"[ERROR] DB insert failed: {e}")
        return False
    finally:
        conn.close()

def get_scheduled_posts():
    """Retrieves all posts with status 'scheduled', ordered by scheduled_time ascending.

    Returns:
        List of dicts representing scheduled posts.
    """
    conn = get_connection()
    c = conn.cursor()

    c.execute('''
        SELECT * FROM posts
        WHERE status = 'scheduled'
        ORDER BY scheduled_time ASC
    ''')
    posts = [dict(row) for row in c.fetchall()]
    conn.close()
    return posts

def get_all_posts():
    """Retrieves the complete post history, ordered from most recent to oldest.

    Returns:
        List of dicts representing all posts.
    """
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM posts ORDER BY scheduled_time DESC")
    posts = [dict(row) for row in c.fetchall()]
    conn.close()
    return posts

def delete_post(post_id):
    """Deletes a post from the queue by its ID.

    Args:
        post_id: The ID of the post to delete.

    Returns:
        None
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute("DELETE FROM posts WHERE id = ?", (post_id,))
    conn.commit()
    conn.close()
    

if __name__ == "__main__":
    init_db()