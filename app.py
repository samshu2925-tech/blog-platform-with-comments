#!/usr/bin/env python3
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "blog.sqlite3"
SESSION_SECONDS = 60 * 60 * 24 * 7


def connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    DATA_DIR.mkdir(exist_ok=True)
    with connect_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                content TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )


def now():
    return int(time.time())


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 160_000)
    return f"{salt}${base64.b64encode(digest).decode()}"


def verify_password(password, stored_hash):
    try:
        salt, encoded = stored_hash.split("$", 1)
    except ValueError:
        return False
    candidate = hash_password(password, salt).split("$", 1)[1]
    return hmac.compare_digest(candidate, encoded)


def row_to_dict(row):
    return dict(row) if row else None


def post_payload(row):
    data = dict(row)
    data["comments"] = []
    return data


class BlogHandler(SimpleHTTPRequestHandler):
    server_version = "CodexBlog/1.0"

    def translate_path(self, path):
        parsed = urlparse(path)
        clean = unquote(parsed.path).lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        static_root = STATIC_DIR.resolve()
        if target == static_root or static_root not in target.parents:
            return str(STATIC_DIR / "__missing__")
        return str(target)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.route_api("GET", parsed)
            return
        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self):
        self.route_api("POST", urlparse(self.path))

    def do_PUT(self):
        self.route_api("PUT", urlparse(self.path))

    def do_DELETE(self):
        self.route_api("DELETE", urlparse(self.path))

    def route_api(self, method, parsed):
        try:
            path = parsed.path.rstrip("/")
            if method == "POST" and path == "/api/register":
                self.register()
            elif method == "POST" and path == "/api/login":
                self.login()
            elif method == "POST" and path == "/api/logout":
                self.logout()
            elif method == "GET" and path == "/api/me":
                self.current_user()
            elif method == "GET" and path == "/api/posts":
                self.list_posts(parse_qs(parsed.query))
            elif method == "POST" and path == "/api/posts":
                self.create_post()
            elif method in {"PUT", "DELETE"} and path.startswith("/api/posts/"):
                post_id = self.path_id(path, "/api/posts/")
                self.update_or_delete_post(method, post_id)
            elif method == "POST" and path.startswith("/api/posts/") and path.endswith("/comments"):
                post_id = self.path_id(path[:-9], "/api/posts/")
                self.create_comment(post_id)
            else:
                self.json_response({"error": "Route not found"}, HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self.json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except PermissionError as exc:
            self.json_response({"error": str(exc)}, HTTPStatus.UNAUTHORIZED)
        except Exception:
            self.json_response({"error": "Something went wrong"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def path_id(self, path, prefix):
        raw_id = path[len(prefix):].split("/", 1)[0]
        if not raw_id.isdigit():
            raise ValueError("Invalid identifier")
        return int(raw_id)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode())
        except json.JSONDecodeError:
            raise ValueError("Invalid JSON body")

    def json_response(self, payload, status=HTTPStatus.OK):
        encoded = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def auth_user(self, required=True):
        header = self.headers.get("Authorization", "")
        token = header.removeprefix("Bearer ").strip()
        if not token:
            if required:
                raise PermissionError("Please log in first")
            return None
        with connect_db() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now(),))
            user = conn.execute(
                """
                SELECT users.id, users.username, users.created_at
                FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token = ? AND sessions.expires_at > ?
                """,
                (token, now()),
            ).fetchone()
        if not user and required:
            raise PermissionError("Your session expired. Please log in again")
        return row_to_dict(user)

    def register(self):
        body = self.read_json()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if len(username) < 3:
            raise ValueError("Username must be at least 3 characters")
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters")
        with connect_db() as conn:
            try:
                cursor = conn.execute(
                    "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (username, hash_password(password), now()),
                )
            except sqlite3.IntegrityError:
                self.json_response({"error": "That username is already taken"}, HTTPStatus.CONFLICT)
                return
            token = self.create_session(conn, cursor.lastrowid)
            user = conn.execute(
                "SELECT id, username, created_at FROM users WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        self.json_response({"token": token, "user": row_to_dict(user)}, HTTPStatus.CREATED)

    def login(self):
        body = self.read_json()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        with connect_db() as conn:
            user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if not user or not verify_password(password, user["password_hash"]):
                self.json_response({"error": "Invalid username or password"}, HTTPStatus.UNAUTHORIZED)
                return
            token = self.create_session(conn, user["id"])
        self.json_response({"token": token, "user": {"id": user["id"], "username": user["username"], "created_at": user["created_at"]}})

    def create_session(self, conn, user_id):
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user_id, now() + SESSION_SECONDS),
        )
        return token

    def logout(self):
        header = self.headers.get("Authorization", "")
        token = header.removeprefix("Bearer ").strip()
        if token:
            with connect_db() as conn:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        self.json_response({"ok": True})

    def current_user(self):
        self.json_response({"user": self.auth_user(required=False)})

    def list_posts(self, query):
        search = query.get("q", [""])[0].strip()
        params = []
        where = ""
        if search:
            where = "WHERE posts.title LIKE ? OR posts.content LIKE ? OR users.username LIKE ?"
            like = f"%{search}%"
            params.extend([like, like, like])
        with connect_db() as conn:
            rows = conn.execute(
                f"""
                SELECT posts.id, posts.title, posts.content, posts.created_at, posts.updated_at,
                       users.id AS author_id, users.username AS author
                FROM posts
                JOIN users ON users.id = posts.user_id
                {where}
                ORDER BY posts.updated_at DESC
                """,
                params,
            ).fetchall()
            posts = [post_payload(row) for row in rows]
            if posts:
                placeholders = ",".join("?" for _ in posts)
                comments = conn.execute(
                    f"""
                    SELECT comments.id, comments.post_id, comments.content, comments.created_at,
                           users.id AS author_id, users.username AS author
                    FROM comments
                    JOIN users ON users.id = comments.user_id
                    WHERE comments.post_id IN ({placeholders})
                    ORDER BY comments.created_at ASC
                    """,
                    [post["id"] for post in posts],
                ).fetchall()
                by_post = {post["id"]: post for post in posts}
                for comment in comments:
                    by_post[comment["post_id"]]["comments"].append(dict(comment))
        self.json_response({"posts": posts})

    def create_post(self):
        user = self.auth_user()
        body = self.read_json()
        title = str(body.get("title", "")).strip()
        content = str(body.get("content", "")).strip()
        if len(title) < 3:
            raise ValueError("Post title must be at least 3 characters")
        if len(content) < 10:
            raise ValueError("Post content must be at least 10 characters")
        timestamp = now()
        with connect_db() as conn:
            conn.execute(
                "INSERT INTO posts (user_id, title, content, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (user["id"], title, content, timestamp, timestamp),
            )
        self.json_response({"ok": True}, HTTPStatus.CREATED)

    def update_or_delete_post(self, method, post_id):
        user = self.auth_user()
        with connect_db() as conn:
            post = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
            if not post:
                self.json_response({"error": "Post not found"}, HTTPStatus.NOT_FOUND)
                return
            if post["user_id"] != user["id"]:
                self.json_response({"error": "You can only change your own posts"}, HTTPStatus.FORBIDDEN)
                return
            if method == "DELETE":
                conn.execute("DELETE FROM posts WHERE id = ?", (post_id,))
                self.json_response({"ok": True})
                return
            body = self.read_json()
            title = str(body.get("title", "")).strip()
            content = str(body.get("content", "")).strip()
            if len(title) < 3 or len(content) < 10:
                raise ValueError("Post title or content is too short")
            conn.execute(
                "UPDATE posts SET title = ?, content = ?, updated_at = ? WHERE id = ?",
                (title, content, now(), post_id),
            )
        self.json_response({"ok": True})

    def create_comment(self, post_id):
        user = self.auth_user()
        body = self.read_json()
        content = str(body.get("content", "")).strip()
        if len(content) < 2:
            raise ValueError("Comment cannot be empty")
        with connect_db() as conn:
            exists = conn.execute("SELECT id FROM posts WHERE id = ?", (post_id,)).fetchone()
            if not exists:
                self.json_response({"error": "Post not found"}, HTTPStatus.NOT_FOUND)
                return
            conn.execute(
                "INSERT INTO comments (post_id, user_id, content, created_at) VALUES (?, ?, ?, ?)",
                (post_id, user["id"], content, now()),
            )
        self.json_response({"ok": True}, HTTPStatus.CREATED)


def main():
    init_db()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), BlogHandler)
    print(f"Blog platform running at http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
