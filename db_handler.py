"""
db_handler.py
Handles all MySQL database operations:
  - get_connection()
  - ensure_table()         -> creates both questions + duplicate_questions_log
  - save_questions()
  - fetch_all_questions()
  - delete_question()      -> also stamps deleted_at in the log
  - log_duplicate_pairs()  -> writes to duplicate_questions_log
  - fetch_duplicate_log()  -> reads duplicate_questions_log
  - clear_duplicate_log()
"""

import os
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))

try:
    import mysql.connector
    from mysql.connector import Error as MySQLError
    MYSQL_AVAILABLE = True
except ImportError:
    MYSQL_AVAILABLE = False
    MySQLError = Exception


def get_connection():
    """Return a new MySQL connection using .env credentials."""
    if not MYSQL_AVAILABLE:
        raise RuntimeError("mysql-connector-python is not installed.")
    conn = mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "questionsdb"),
    )
    return conn


def test_connection() -> tuple[bool, str]:
    """Test DB connection. Returns (success: bool, message: str)."""
    try:
        conn = get_connection()
        conn.close()
        return True, "Connection successful!"
    except Exception as e:
        return False, str(e)


def ensure_table():
    """Create questions and duplicate_questions_log tables if not yet present."""
    conn = get_connection()
    cursor = conn.cursor()

    # ── main questions table ──────────────────────────────────────────────────
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS questions (
            id               INT AUTO_INCREMENT PRIMARY KEY,
            question_number  VARCHAR(50),
            question         TEXT NOT NULL,
            option_a         TEXT,
            option_b         TEXT,
            option_c         TEXT,
            option_d         TEXT,
            created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── duplicate audit log ───────────────────────────────────────────────────
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS duplicate_questions_log (
            id                  INT AUTO_INCREMENT PRIMARY KEY,
            original_id         INT          NOT NULL,
            duplicate_id        INT          NOT NULL,
            original_question   TEXT         NOT NULL,
            duplicate_question  TEXT         NOT NULL,
            deleted_at          DATETIME     DEFAULT NULL,
            created_at          TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_pair (original_id, duplicate_id)
        )
    """)

    # ── Migration: ensure created_at exists (fixes 1054 error) ────────────────
    cursor.execute("SHOW COLUMNS FROM duplicate_questions_log LIKE 'created_at'")
    if not cursor.fetchone():
        print("[DB] Adding missing 'created_at' column to duplicate_questions_log...")
        cursor.execute("ALTER TABLE duplicate_questions_log ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")

    # ── Migration: ensure question_number exists ──────────────────────────────
    cursor.execute("SHOW COLUMNS FROM questions LIKE 'question_number'")
    if not cursor.fetchone():
        print("[DB] Adding missing 'question_number' column to questions...")
        cursor.execute("ALTER TABLE questions ADD COLUMN question_number VARCHAR(50) AFTER id")

    conn.commit()
    cursor.close()
    conn.close()


# ──────────────────────────────────────────────────────────────────────────────
#  questions helpers
# ──────────────────────────────────────────────────────────────────────────────

def save_questions(questions: list[dict]) -> int:
    """
    Insert a list of question dicts into the DB.
    Keys expected: question_number, question, option_a, option_b, option_c, option_d.
    Returns the number of rows inserted.
    """
    if not questions:
        return 0

    try:
        ensure_table()
        conn = get_connection()
        cursor = conn.cursor()

        sql = """
            INSERT INTO questions (question_number, question, option_a, option_b, option_c, option_d)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        rows = [
            (
                q.get("question_number", ""),
                q.get("question", ""),
                q.get("option_a", ""),
                q.get("option_b", ""),
                q.get("option_c", ""),
                q.get("option_d", ""),
            )
            for q in questions
        ]
        cursor.executemany(sql, rows)
        conn.commit()
        inserted = cursor.rowcount
        cursor.close()
        conn.close()
        return inserted
    except MySQLError as e:
        raise RuntimeError(f"Database error while saving questions: {e}")
    except Exception as e:
        raise RuntimeError(f"Unexpected error while saving questions: {e}")


def fetch_all_questions() -> list[dict]:
    """Fetch all questions, newest first."""
    try:
        ensure_table()
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, question_number, question, option_a, option_b, option_c, option_d "
            "FROM questions ORDER BY id DESC"
        )
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows
    except Exception as e:
        print(f"[DB] fetch_all_questions error: {e}")
        return []


def delete_question(question_id: int) -> bool:
    """
    Delete a question by ID.
    Also stamps deleted_at = NOW() on every duplicate_questions_log row
    where this question is recorded as the duplicate.
    Returns True on success.
    """
    try:
        conn = get_connection()
        cursor = conn.cursor()

        # Audit: mark this question as deleted in the log
        cursor.execute(
            """
            UPDATE duplicate_questions_log
               SET deleted_at = NOW()
             WHERE duplicate_id = %s AND deleted_at IS NULL
            """,
            (question_id,),
        )

        cursor.execute("DELETE FROM questions WHERE id = %s", (question_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"[DB] delete_question error: {e}")
        return False


# ──────────────────────────────────────────────────────────────────────────────
#  duplicate_questions_log helpers
# ──────────────────────────────────────────────────────────────────────────────

def log_duplicate_pairs(pairs: list[tuple[dict, dict]]) -> int:
    """
    Persist detected duplicate pairs into duplicate_questions_log.

    pairs: list of (original_dict, duplicate_dict)
           Each dict must contain 'id' and 'question' keys
           (the dicts returned by fetch_all_questions()).

    Uses ON DUPLICATE KEY UPDATE so re-running detection is idempotent —
    the same (original_id, duplicate_id) pair is never logged twice.

    Returns the number of net rows affected (inserts + updates).
    """
    if not pairs:
        return 0

    ensure_table()
    conn = get_connection()
    cursor = conn.cursor()

    sql = """
        INSERT INTO duplicate_questions_log
            (original_id, duplicate_id, original_question, duplicate_question)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            original_question  = VALUES(original_question),
            duplicate_question = VALUES(duplicate_question)
    """
    rows = [
        (
            orig.get("id"),
            dup.get("id"),
            orig.get("question", ""),
            dup.get("question", ""),
        )
        for orig, dup in pairs
        if orig.get("id") and dup.get("id") and orig.get("id") != dup.get("id")
    ]

    if not rows:
        cursor.close()
        conn.close()
        return 0

    cursor.executemany(sql, rows)
    conn.commit()
    affected = cursor.rowcount
    cursor.close()
    conn.close()
    return affected


def fetch_duplicate_log() -> list[dict]:
    """
    Return all rows from duplicate_questions_log (newest first).
    Each row is a dict with keys:
        id, original_id, duplicate_id,
        original_question, duplicate_question,
        deleted_at, created_at
    """
    try:
        ensure_table()
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT
                id,
                original_id,
                duplicate_id,
                original_question,
                duplicate_question,
                deleted_at,
                created_at
            FROM duplicate_questions_log
            ORDER BY created_at DESC
        """)
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows
    except Exception as e:
        print(f"[DB] fetch_duplicate_log error: {e}")
        return []


def clear_duplicate_log() -> bool:
    """Truncate the entire duplicate_questions_log table."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("TRUNCATE TABLE duplicate_questions_log")
        conn.commit()
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"[DB] clear_duplicate_log error: {e}")
        return False
