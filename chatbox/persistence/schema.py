"""Schema creation and additive migrations; preserves existing accounts/history."""

from contextlib import closing
import secrets
import sqlite3


def initialize_schema(self):
    with closing(self.connect()) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        with conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                iterations INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('private','room')),
                sender_id INTEGER NOT NULL REFERENCES users(id),
                receiver_id INTEGER REFERENCES users(id),
                room TEXT,
                content TEXT NOT NULL CHECK(length(content) BETWEEN 1 AND 500),
                created_at TEXT NOT NULL,
                CHECK((kind='private' AND receiver_id IS NOT NULL AND room IS NULL)
                   OR (kind='room' AND receiver_id IS NULL AND room IS NOT NULL))
            );
            CREATE INDEX IF NOT EXISTS idx_private ON messages(sender_id,receiver_id,id);
            CREATE INDEX IF NOT EXISTS idx_room ON messages(room,id);
            """)
    migrate_social(self)
    with closing(self.connect()) as conn, conn:
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_group_history ON messages(group_id,id)"
        )


def migrate_social(self):
    """Additive migration. Never guess membership for historical public rooms."""
    with self.write_lock, closing(self.connect()) as conn:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if (
            "tag" not in columns
            and conn.execute("SELECT count(*) FROM users").fetchone()[0]
        ):
            backup = self.path.with_name(
                self.path.name + ".before-social-" + secrets.token_hex(4) + ".bak"
            )
            with closing(sqlite3.connect(backup)) as dest:
                conn.backup(dest)
        with conn:
            if "tag" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN tag TEXT")
                conn.execute(
                    "ALTER TABLE users ADD COLUMN display_name TEXT NOT NULL DEFAULT ''"
                )
                conn.execute(
                    "ALTER TABLE users ADD COLUMN bio TEXT NOT NULL DEFAULT ''"
                )
            for row in conn.execute(
                "SELECT id,username FROM users WHERE tag IS NULL"
            ).fetchall():
                conn.execute(
                    "UPDATE users SET tag=?,display_name=? WHERE id=?",
                    (self.new_tag(conn), row["username"], row["id"]),
                )
            conn.executescript("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_user_tag ON users(tag);
            CREATE TABLE IF NOT EXISTS friendships (
                low_id INTEGER NOT NULL REFERENCES users(id),
                high_id INTEGER NOT NULL REFERENCES users(id),
                requester_id INTEGER NOT NULL REFERENCES users(id),
                status TEXT NOT NULL CHECK(status IN ('pending','accepted')),
                created_at TEXT NOT NULL,
                PRIMARY KEY(low_id,high_id), CHECK(low_id<high_id),
                CHECK(requester_id IN (low_id,high_id))
            );
            CREATE TABLE IF NOT EXISTS chat_groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner_id INTEGER NOT NULL REFERENCES users(id),
                created_at TEXT NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS group_members (
                group_id INTEGER NOT NULL REFERENCES chat_groups(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                joined_at TEXT NOT NULL,
                PRIMARY KEY(group_id,user_id)
            );
            CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            """)
            if "group_id" not in {
                r["name"] for r in conn.execute("PRAGMA table_info(messages)")
            }:
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN group_id INTEGER REFERENCES chat_groups(id)"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_group_messages ON messages(group_id,id)"
            )
            conn.execute(
                "INSERT OR IGNORE INTO app_meta VALUES('instance',?)",
                (secrets.token_hex(16),),
            )
