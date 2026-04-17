"""SQLite database layer for AiNotes."""

import sqlite3
import os
import json
from datetime import datetime
from typing import Optional, List, Dict, Any

_DB_PATH: Optional[str] = None


def get_db_path() -> str:
    if _DB_PATH:
        return _DB_PATH
    base = os.environ.get("AINOTES_DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data"))
    return os.path.join(base, "ainotes.db")


def init_db(db_path: Optional[str] = None) -> None:
    global _DB_PATH
    if db_path:
        _DB_PATH = db_path
    path = get_db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        cur = conn.cursor()
        cur.executescript("""
            CREATE TABLE IF NOT EXISTS meetings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'created'
            );

            CREATE TABLE IF NOT EXISTS recordings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meeting_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                started_at TEXT NOT NULL,
                stopped_at TEXT,
                duration_seconds REAL,
                FOREIGN KEY (meeting_id) REFERENCES meetings(id)
            );

            CREATE TABLE IF NOT EXISTS transcriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recording_id INTEGER NOT NULL,
                meeting_id INTEGER NOT NULL,
                model TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                content TEXT,
                segments TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (recording_id) REFERENCES recordings(id),
                FOREIGN KEY (meeting_id) REFERENCES meetings(id)
            );
        """)

        # ── Migrate: add segments column if missing (v1 → v2) ──
        cur.execute("PRAGMA table_info(transcriptions)")
        cols = {row[1] for row in cur.fetchall()}
        if "segments" not in cols:
            cur.execute("ALTER TABLE transcriptions ADD COLUMN segments TEXT")

        # ── FTS5 full-text index ──
        cur.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
                meeting_title,
                transcript_content,
                content='',
                tokenize='unicode61'
            )
        """)

        conn.commit()
    finally:
        conn.close()


def _get_conn() -> sqlite3.Connection:
    path = get_db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_dict(row) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return dict(row)


# ── Meetings ─────────────────────────────────────────────────────────────────

def create_meeting(title: str) -> Dict[str, Any]:
    init_db()
    conn = _get_conn()
    try:
        now = datetime.utcnow().isoformat()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO meetings (title, created_at, status) VALUES (?, ?, ?)",
            (title, now, "created"),
        )
        conn.commit()
        meeting_id = cur.lastrowid
        # Index meeting title
        _index_meeting(conn, meeting_id, title, "")
        return get_meeting(meeting_id)
    finally:
        conn.close()


def list_meetings() -> List[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM meetings ORDER BY created_at DESC")
        return [_row_to_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_meeting(meeting_id: int) -> Optional[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,))
        return _row_to_dict(cur.fetchone())
    finally:
        conn.close()


def delete_meeting(meeting_id: int) -> None:
    """Delete a meeting and all its recordings and transcriptions."""
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT file_path FROM recordings WHERE meeting_id = ?", (meeting_id,))
        file_paths = [row["file_path"] for row in cur.fetchall()]

        conn.execute("DELETE FROM transcriptions WHERE meeting_id = ?", (meeting_id,))
        conn.execute("DELETE FROM recordings WHERE meeting_id = ?", (meeting_id,))
        conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
        # Remove from FTS index
        conn.execute("DELETE FROM search_index WHERE rowid = ?", (meeting_id,))
        conn.commit()

        for fp in file_paths:
            try:
                if fp and os.path.exists(fp):
                    os.remove(fp)
            except OSError:
                pass
    finally:
        conn.close()


def update_meeting_status(meeting_id: int, status: str) -> None:
    init_db()
    conn = _get_conn()
    try:
        conn.execute(
            "UPDATE meetings SET status = ? WHERE id = ?",
            (status, meeting_id),
        )
        conn.commit()
    finally:
        conn.close()


# ── Recordings ───────────────────────────────────────────────────────────────

def create_recording(meeting_id: int, file_path: str) -> Dict[str, Any]:
    init_db()
    conn = _get_conn()
    try:
        now = datetime.utcnow().isoformat()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO recordings (meeting_id, file_path, started_at) VALUES (?, ?, ?)",
            (meeting_id, file_path, now),
        )
        conn.commit()
        rec_id = cur.lastrowid
        cur.execute("SELECT * FROM recordings WHERE id = ?", (rec_id,))
        return _row_to_dict(cur.fetchone())
    finally:
        conn.close()


def update_recording(rec_id: int, stopped_at: str, duration_seconds: float) -> None:
    init_db()
    conn = _get_conn()
    try:
        conn.execute(
            "UPDATE recordings SET stopped_at = ?, duration_seconds = ? WHERE id = ?",
            (stopped_at, duration_seconds, rec_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_active_recording() -> Optional[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM recordings WHERE stopped_at IS NULL ORDER BY started_at DESC LIMIT 1"
        )
        return _row_to_dict(cur.fetchone())
    finally:
        conn.close()


def get_recordings_for_meeting(meeting_id: int) -> List[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM recordings WHERE meeting_id = ? ORDER BY started_at DESC",
            (meeting_id,),
        )
        return [_row_to_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_recording(rec_id: int) -> Optional[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM recordings WHERE id = ?", (rec_id,))
        return _row_to_dict(cur.fetchone())
    finally:
        conn.close()


def delete_recording(rec_id: int) -> None:
    init_db()
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM recordings WHERE id = ?", (rec_id,))
        conn.commit()
    finally:
        conn.close()


# ── Transcriptions ───────────────────────────────────────────────────────────

def create_transcription(meeting_id: int, recording_id: int, model: str) -> Dict[str, Any]:
    init_db()
    conn = _get_conn()
    try:
        now = datetime.utcnow().isoformat()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO transcriptions (meeting_id, recording_id, model, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (meeting_id, recording_id, model, "pending", now),
        )
        conn.commit()
        t_id = cur.lastrowid
        cur.execute("SELECT * FROM transcriptions WHERE id = ?", (t_id,))
        return _row_to_dict(cur.fetchone())
    finally:
        conn.close()


def update_transcription(
    t_id: int,
    status: str,
    content: Optional[str] = None,
    segments: Optional[List[Dict]] = None,
) -> None:
    init_db()
    conn = _get_conn()
    try:
        segments_json = json.dumps(segments, ensure_ascii=False) if segments else None
        conn.execute(
            "UPDATE transcriptions SET status = ?, content = ?, segments = ? WHERE id = ?",
            (status, content, segments_json, t_id),
        )
        conn.commit()

        # Update FTS index
        if content and status == "completed":
            cur = conn.cursor()
            cur.execute("SELECT meeting_id FROM transcriptions WHERE id = ?", (t_id,))
            row = cur.fetchone()
            if row:
                mid = row["meeting_id"]
                cur.execute("SELECT title FROM meetings WHERE id = ?", (mid,))
                m = cur.fetchone()
                title = m["title"] if m else ""
                _index_meeting(conn, mid, title, content)
    finally:
        conn.close()


def list_transcriptions(meeting_id: int) -> List[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM transcriptions WHERE meeting_id = ? ORDER BY created_at DESC",
            (meeting_id,),
        )
        return [_row_to_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_transcription(t_id: int) -> Optional[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM transcriptions WHERE id = ?", (t_id,))
        return _row_to_dict(cur.fetchone())
    finally:
        conn.close()


def get_pending_transcriptions() -> List[Dict[str, Any]]:
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM transcriptions WHERE status = 'pending' OR status = 'running'")
        return [_row_to_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def delete_transcription(t_id: int) -> None:
    init_db()
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM transcriptions WHERE id = ?", (t_id,))
        conn.commit()
    finally:
        conn.close()


def update_transcription_content(t_id: int, content: str) -> None:
    """Update only the text content of a transcription (for manual edits)."""
    init_db()
    conn = _get_conn()
    try:
        conn.execute(
            "UPDATE transcriptions SET content = ? WHERE id = ?",
            (content, t_id),
        )
        conn.commit()
    finally:
        conn.close()


# ── Search ───────────────────────────────────────────────────────────────────

def _index_meeting(conn: sqlite3.Connection, meeting_id: int, title: str, content: str) -> None:
    """Upsert the FTS index for a meeting (rowid = meeting_id)."""
    try:
        conn.execute("DELETE FROM search_index WHERE rowid = ?", (meeting_id,))
        conn.execute(
            "INSERT INTO search_index (rowid, meeting_title, transcript_content) VALUES (?, ?, ?)",
            (meeting_id, title, content),
        )
        conn.commit()
    except Exception:
        pass  # FTS errors should never break core functionality


def search_meetings(query: str) -> List[Dict[str, Any]]:
    """Full-text search across meeting titles and transcription content.

    Returns matching meetings with highlight snippets.
    """
    init_db()
    conn = _get_conn()
    try:
        cur = conn.cursor()
        # FTS5 match query — prefix matching with *
        fts_query = " ".join(f'"{w}"*' for w in query.strip().split() if w)
        if not fts_query:
            return []

        cur.execute("""
            SELECT
                s.rowid AS meeting_id,
                m.title,
                m.created_at,
                m.status,
                snippet(search_index, 0, '<mark>', '</mark>', '...', 10) AS title_match,
                snippet(search_index, 1, '<mark>', '</mark>', '...', 30) AS content_match,
                rank
            FROM search_index s
            JOIN meetings m ON m.id = s.rowid
            WHERE search_index MATCH ?
            ORDER BY rank
            LIMIT 50
        """, (fts_query,))

        results = []
        for row in cur.fetchall():
            results.append({
                "meeting_id": row["meeting_id"],
                "title": row["title"],
                "created_at": row["created_at"],
                "status": row["status"],
                "title_match": row["title_match"],
                "content_match": row["content_match"],
            })
        return results
    except Exception:
        # Fallback: simple LIKE search if FTS fails
        return _search_fallback(conn, query)
    finally:
        conn.close()


def _search_fallback(conn: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    """Simple LIKE search fallback if FTS5 is unavailable."""
    cur = conn.cursor()
    like = f"%{query}%"
    cur.execute("""
        SELECT DISTINCT m.id AS meeting_id, m.title, m.created_at, m.status
        FROM meetings m
        LEFT JOIN transcriptions t ON t.meeting_id = m.id
        WHERE m.title LIKE ? OR t.content LIKE ?
        ORDER BY m.created_at DESC
        LIMIT 50
    """, (like, like))
    results = []
    for row in cur.fetchall():
        results.append({
            "meeting_id": row["meeting_id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "status": row["status"],
            "title_match": row["title"],
            "content_match": "",
        })
    return results


def rebuild_search_index() -> int:
    """Rebuild the FTS index from scratch. Returns number of meetings indexed."""
    init_db()
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM search_index")
        cur = conn.cursor()
        cur.execute("SELECT id, title FROM meetings")
        meetings = cur.fetchall()
        count = 0
        for m in meetings:
            mid = m["id"]
            # Aggregate all transcription content for this meeting
            cur.execute(
                "SELECT content FROM transcriptions WHERE meeting_id = ? AND content IS NOT NULL",
                (mid,),
            )
            all_content = " ".join(row["content"] for row in cur.fetchall() if row["content"])
            _index_meeting(conn, mid, m["title"], all_content)
            count += 1
        return count
    finally:
        conn.close()
