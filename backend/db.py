"""Akses SQLite. Satu koneksi per thread, WAL mode, foreign keys ON."""
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

from config import DATA, DB_PATH, SCHEMA

_local = threading.local()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id() -> str:
    return str(uuid.uuid4())


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        DATA.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        _local.conn = c
    return c


def init():
    c = conn()
    exists = c.execute("SELECT 1 FROM sqlite_master WHERE name='sessions'").fetchone()
    if not exists:
        c.executescript(SCHEMA.read_text(encoding="utf-8"))
    _migrate(c)
    c.executescript(SCHEMA.with_name("export_schema.sql").read_text(encoding="utf-8"))
    # sesi yang terputus karena app ditutup paksa: tandai error, jangan menggantung
    c.execute(
        "UPDATE sessions SET stage='error', error='App ditutup saat proses berjalan', updated_at=? "
        "WHERE stage IN ('queued','fetch','transcribe','detect','render')",
        (now(),),
    )
    c.execute("UPDATE clips SET status='failed', error='App ditutup saat render' WHERE status IN ('tracking','rendering')")
    c.commit()


_SESSION_MIGRATIONS = (
    ("opts", "ALTER TABLE sessions ADD COLUMN opts TEXT NOT NULL DEFAULT '{}'"),
    ("heatmap", "ALTER TABLE sessions ADD COLUMN heatmap TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(heatmap))"),
)

_CLIP_MIGRATIONS = (
    ("format_options", "ALTER TABLE clips ADD COLUMN format_options TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(format_options))"),
    ("title_overlay", "ALTER TABLE clips ADD COLUMN title_overlay INTEGER NOT NULL DEFAULT 0 CHECK (title_overlay IN (0,1))"),
    ("gaming_crop", "ALTER TABLE clips ADD COLUMN gaming_crop TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(gaming_crop))"),
    ("hook_clip_on", "ALTER TABLE clips ADD COLUMN hook_clip_on INTEGER NOT NULL DEFAULT 0 CHECK (hook_clip_on IN (0,1))"),
    ("peak_s", "ALTER TABLE clips ADD COLUMN peak_s REAL"),
    ("heat_score", "ALTER TABLE clips ADD COLUMN heat_score INTEGER NOT NULL DEFAULT 0 CHECK (heat_score BETWEEN 0 AND 100)"),
    ("segments", "ALTER TABLE clips ADD COLUMN segments TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(segments))"),
    ("word_styles", "ALTER TABLE clips ADD COLUMN word_styles TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(word_styles))"),
    ("subtitle_engine", "ALTER TABLE clips ADD COLUMN subtitle_engine TEXT"),
    ("subtitle_theme", "ALTER TABLE clips ADD COLUMN subtitle_theme TEXT"),
    ("subtitle_motion", "ALTER TABLE clips ADD COLUMN subtitle_motion TEXT"),
    ("vfx_peak_flash", "ALTER TABLE clips ADD COLUMN vfx_peak_flash INTEGER"),
    ("vfx_sfx_hits", "ALTER TABLE clips ADD COLUMN vfx_sfx_hits INTEGER"),
    ("word_timings", "ALTER TABLE clips ADD COLUMN word_timings TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(word_timings))"),
    ("sub_pos", "ALTER TABLE clips ADD COLUMN sub_pos TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(sub_pos))"),
    ("outro_on", "ALTER TABLE clips ADD COLUMN outro_on INTEGER"),
)


def _migrate(c):
    """Tambah kolom baru ke DB versi lama (ALTER TABLE ADD COLUMN aman dijalankan ulang)."""
    scols = {r[1] for r in c.execute("PRAGMA table_info(sessions)")}
    for col, ddl in _SESSION_MIGRATIONS:
        if col not in scols:
            c.execute(ddl)
    cols = {r[1] for r in c.execute("PRAGMA table_info(clips)")}
    for col, ddl in _CLIP_MIGRATIONS:
        if col not in cols:
            c.execute(ddl)
    c.commit()
    _migrate_sessions_duration_check(c)


def _migrate_sessions_duration_check(c):
    """Perluas CHECK constraint sessions.clip_duration pada DB lama agar mendukung '90' dan '60-90'."""
    row_ = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone()
    if not row_ or not row_[0] or "'90'" in row_[0] or "clip_duration" not in row_[0]:
        return
    c.commit()
    c.execute("PRAGMA foreign_keys = OFF")
    try:
        c.execute("BEGIN")
        c.execute(
            """CREATE TABLE sessions_new (
              id            TEXT PRIMARY KEY,
              source_type   TEXT NOT NULL CHECK (source_type IN ('url','file')),
              source_url    TEXT,
              source_path   TEXT,
              title         TEXT,
              duration_s    REAL,
              width         INTEGER,
              height        INTEGER,
              fps           REAL,
              audio_track   INTEGER NOT NULL DEFAULT 0,
              language      TEXT,
              provider      TEXT NOT NULL,
              model         TEXT NOT NULL,
              transcribe_mode TEXT NOT NULL CHECK (transcribe_mode IN ('offline','online')),
              clip_count    INTEGER NOT NULL DEFAULT 5 CHECK (clip_count BETWEEN 1 AND 10),
              clip_duration TEXT NOT NULL DEFAULT '30-60' CHECK (clip_duration IN ('30','60','90','30-60','60-90')),
              stage         TEXT NOT NULL DEFAULT 'queued'
                CHECK (stage IN ('queued','fetch','transcribe','detect','render','done','error','cancelled')),
              error         TEXT,
              output_dir    TEXT NOT NULL,
              opts          TEXT NOT NULL DEFAULT '{}',
              heatmap       TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(heatmap)),
              created_at    TEXT NOT NULL,
              updated_at    TEXT NOT NULL,
              CHECK ((source_type = 'url' AND source_url IS NOT NULL) OR (source_type = 'file' AND source_path IS NOT NULL))
            )"""
        )
        old_cols = [r[1] for r in c.execute("PRAGMA table_info(sessions)")]
        col_list = ", ".join(old_cols)
        c.execute(f"INSERT INTO sessions_new ({col_list}) SELECT {col_list} FROM sessions")
        c.execute("DROP TABLE sessions")
        c.execute("ALTER TABLE sessions_new RENAME TO sessions")
        c.execute("CREATE INDEX IF NOT EXISTS sessions_created_idx ON sessions (created_at DESC)")
        c.execute("CREATE INDEX IF NOT EXISTS sessions_stage_idx ON sessions (stage)")
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.execute("PRAGMA foreign_keys = ON")


def row(r):
    return dict(r) if r is not None else None


def one(sql, args=()):
    return row(conn().execute(sql, args).fetchone())


def all_(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def exec_(sql, args=()):
    c = conn()
    c.execute(sql, args)
    c.commit()


def update(table: str, id_: str, fields: dict, key: str = "id", *, transaction=None):
    if not fields:
        return
    fields = {**fields}
    if table in ("sessions", "clips", "caption_styles"):
        fields["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    execute = exec_ if transaction is None else transaction.execute
    execute(f"UPDATE {table} SET {cols} WHERE {key}=?", (*fields.values(), id_))


# ---------- settings (key-value JSON) ----------

DEFAULT_SETTINGS = {
    "provider": "gemini",
    "model": "gemini-3.1-flash-lite",
    "transcribe_mode": "offline",
    "output_dir": None,  # None = Videos\Klipku
    "clip_count": 5,
    "clip_duration": "30-60",
    "resolution": "1080p",
    "caption_style_id": "builtin-tegas-kuning",
    "whisper_model": "turbo",
    "watermark": {"mode": "off", "text": "", "position": "tr", "x": 0.94, "y": 0.04, "opacity": 0.85, "size": 0.18},
    "outro": {
        "enabled": False,
        "mode": "auto_card",
        "transition": "fade",
        "duration_s": 2.5,
        "transition_s": 0.6,
        "title": "FOLLOW & SUBSCRIBE!",
        "subtitle": "",
        "bg_color": "#0B0F19",
        "accent_color": "#FFE100",
    },
    "cookies_mode": "off",
    "cookies_browser": "firefox",
    "welcome_seen": False,
    "auto_model": True,
    "fallback_enabled": True,
    "fallback_order": ["gemini", "openrouter", "offline_ai", "9router", "opencode", "openrouter_local", "groq", "custom"],
    "provider_bases": {},
    "subtitle_engine": "gloss_v2",
    "subtitle_theme": "kacaunk",
    "subtitle_motion": "kacaunk_duo_alt",
    "vfx_peak_flash": False,
    "vfx_sfx_hits": False,
    "gpu_encode": True,
    "audio_loudnorm": True,
    "censor_beep": True,
    "proxy_url": "",
    "whisper_gpu": True,
    "yt_vtt_fast": True,
}


def get_settings() -> dict:
    out = dict(DEFAULT_SETTINGS)
    for r in all_("SELECT key, value FROM settings"):
        out[r["key"]] = json.loads(r["value"])
    return out


def set_setting(key: str, value):
    exec_(
        "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, json.dumps(value), now()),
    )
