"""Accounts operations; composed into the single ChatStore facade."""

from contextlib import closing
import hashlib
import hmac
import re
import secrets
import sqlite3
from .common import DataError, ITERATIONS, validate_credentials, utc_now


class AccountsMixin:
    def register_user(self, username, password):
        validate_credentials(username, password)
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, ITERATIONS
        )
        try:
            with self.write_lock, closing(self.connect()) as conn, conn:
                tag = self.new_tag(conn)
                cur = conn.execute(
                    "INSERT INTO users(username,salt,password_hash,iterations,created_at,tag,display_name) VALUES(?,?,?,?,?,?,?)",
                    (username, salt, digest, ITERATIONS, utc_now(), tag, username),
                )
                return {
                    "id": cur.lastrowid,
                    "username": username,
                    "tag": tag,
                    "handle": username + "#" + tag,
                }
        except sqlite3.IntegrityError:
            raise DataError("USER_EXISTS", "Ten tai khoan da ton tai") from None

    def authenticate_user(self, username, password):
        base, sep, tag = (
            username.partition("#") if isinstance(username, str) else ("", "", "")
        )
        validate_credentials(base, password)
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username=?", (base,)
            ).fetchone()
        if sep and (not row or row["tag"] != tag):
            row = None
        # Do a full KDF even for unknown accounts; no password logging.
        salt = row["salt"] if row else b"\x00" * 16
        rounds = row["iterations"] if row else ITERATIONS
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
        expected = row["password_hash"] if row else b"\x00" * 32
        valid = hmac.compare_digest(actual, expected)
        if not row or not valid:
            raise DataError("AUTH_FAILED", "Sai ten dang nhap hoac mat khau")
        return {"id": row["id"], "username": row["username"]}

    def find_user(self, username):
        if not isinstance(username, str):
            return None
        base, sep, tag = username.partition("#")
        with closing(self.connect()) as conn:
            if not base and sep and re.fullmatch(r"[0-9]{5}", tag):
                row = conn.execute(
                    "SELECT id,username,tag FROM users WHERE tag=?", (tag,)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id,username,tag FROM users WHERE username=?", (base,)
                ).fetchone()
        if not row or (sep and row["tag"] != tag):
            return None
        return dict(row) | {"handle": row["username"] + "#" + row["tag"]}

    @staticmethod
    def new_tag(conn):
        for _ in range(200):
            tag = f"{secrets.randbelow(100000):05d}"
            if not conn.execute("SELECT 1 FROM users WHERE tag=?", (tag,)).fetchone():
                return tag
        raise DataError("TAG_FULL", "Không cấp được mã tài khoản. Thử lại sau.")

    @staticmethod
    def profile_row(row):
        if not row:
            raise DataError("USER_NOT_FOUND", "Không tìm thấy tài khoản.")
        return {
            k: row[k] for k in ("id", "tag", "display_name", "bio", "created_at")
        } | {"handle": row["display_name"] + " #" + row["tag"]}

    def profile(self, actor, peer):
        if type(peer) is not int:
            raise DataError("INVALID_USER", "ID tài khoản không hợp lệ.")
        with closing(self.connect()) as conn:
            p = self.profile_row(
                conn.execute("SELECT * FROM users WHERE id=?", (peer,)).fetchone()
            )
            p["relationship"] = self.relation(conn, actor, peer)
            return p
