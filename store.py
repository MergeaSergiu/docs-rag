"""Where documents live: SQLite by default, Postgres with pgvector when DATABASE_URL is set.

Both classes have the same methods, so the rest of the app does not care which one is used.
"""
import sqlite3
from contextlib import contextmanager

import numpy as np


class SQLiteStore:
    """One file, nothing to install. Vectors are compared with NumPy."""

    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, location TEXT, text TEXT, vector BLOB,
                document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE);
            CREATE INDEX IF NOT EXISTS chunk_document ON chunks(document_id);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def documents(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT id, name FROM documents ORDER BY name")]

    def save(self, name, pieces, vectors):
        with self.connect() as db:
            db.execute("DELETE FROM documents WHERE name = ?", (name,))
            document_id = db.execute("INSERT INTO documents(name) VALUES(?)", (name,)).lastrowid
            db.executemany("INSERT INTO chunks(location, text, vector, document_id) VALUES(?,?,?,?)",
                           [(a, b, None if v is None else v.tobytes(), document_id)
                            for (a, b), v in zip(pieces, vectors)])

    def delete(self, document_id):
        with self.connect() as db:
            db.execute("DELETE FROM documents WHERE id = ?", (document_id,))

    def passages(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("""SELECT c.id, name AS file, location, text
                FROM chunks c JOIN documents d ON d.id = document_id ORDER BY c.id""")]

    def nearest(self, query, k):
        """Ids of the k passages closest in meaning. Vectors from another model are skipped."""
        with self.connect() as db:
            rows = db.execute("SELECT id, vector FROM chunks WHERE length(vector) = ?",
                              (query.nbytes,)).fetchall()
        if not rows:
            return []
        matrix = np.frombuffer(b"".join(r["vector"] for r in rows), np.float32).reshape(len(rows), -1)
        return [rows[i]["id"] for i in np.argsort(-(matrix @ query))[:k]]


class PostgresStore:
    """Postgres with the pgvector extension, which compares the vectors inside the database."""

    def __init__(self, url):
        self.url = url
        with self.connect() as db:
            # The lock keeps the web app and the MCP server from creating the tables at the same time
            db.execute("SELECT pg_advisory_xact_lock(721)")
            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
            db.execute("""CREATE TABLE IF NOT EXISTS documents(
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, name TEXT UNIQUE NOT NULL)""")
            # "vector" without a size accepts any embedding model
            db.execute("""CREATE TABLE IF NOT EXISTS chunks(
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, location TEXT, text TEXT, vector vector,
                document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE)""")
            db.execute("CREATE INDEX IF NOT EXISTS chunk_document ON chunks(document_id)")

    def connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    @staticmethod
    def clean(text):
        """Some PDFs contain characters that Postgres does not accept."""
        return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")

    @staticmethod
    def literal(vector):
        return None if vector is None else "[" + ",".join(map(str, vector.tolist())) + "]"

    def documents(self):
        with self.connect() as db:
            return db.execute("SELECT id, name FROM documents ORDER BY name").fetchall()

    def save(self, name, pieces, vectors):
        with self.connect() as db, db.cursor() as cursor:
            cursor.execute("DELETE FROM documents WHERE name = %s", (name,))
            document_id = cursor.execute("INSERT INTO documents(name) VALUES(%s) RETURNING id",
                                         (name,)).fetchone()["id"]
            cursor.executemany(
                "INSERT INTO chunks(location, text, vector, document_id) VALUES(%s, %s, %s::vector, %s)",
                [(self.clean(a), self.clean(b), self.literal(v), document_id)
                 for (a, b), v in zip(pieces, vectors)])

    def delete(self, document_id):
        with self.connect() as db:
            db.execute("DELETE FROM documents WHERE id = %s", (document_id,))

    def passages(self):
        with self.connect() as db:
            return db.execute("""SELECT c.id, name AS file, location, text
                FROM chunks c JOIN documents d ON d.id = document_id ORDER BY c.id""").fetchall()

    def nearest(self, query, k):
        """Ids of the k passages closest in meaning. <=> is pgvector's cosine distance."""
        with self.connect() as db:
            rows = db.execute("""SELECT id FROM chunks WHERE vector_dims(vector) = %s
                ORDER BY vector <=> %s::vector LIMIT %s""", (len(query), self.literal(query), k)).fetchall()
        return [r["id"] for r in rows]


def open_store(url, path):
    if not url:
        return SQLiteStore(path)
    try:
        return PostgresStore(url)
    except Exception as error:
        raise SystemExit(f"Could not open the Postgres database from DATABASE_URL: {error}\n"
                         "Is it running? Try: docker compose up -d")
