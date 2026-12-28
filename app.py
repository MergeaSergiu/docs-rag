"""Local web app for asking questions about your own documents. Start with: python start.py"""
import json
import os
import sqlite3
import tempfile
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import numpy as np
from ddgs import DDGS
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import rag

HERE = Path(__file__).parent


def read_env(path):
    """Read KEY=value lines; real environment variables win."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


read_env(HERE / ".env")
DATA = Path(os.getenv("DATA_DIR") or HERE / "data")
DATA.mkdir(parents=True, exist_ok=True)
BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
API_KEY = os.getenv("LLM_API_KEY", "")
CHAT_MODEL = os.getenv("LLM_MODEL", "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "")
MAX_FILE = 50 * 1024 * 1024
TYPES = {".md", ".txt", ".pdf", ".docx"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


# There is no login, so only this computer's own page may use the app:
# other websites open in the browser cannot send this header or fake the host.
@app.middleware("http")
async def own_page_only(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.headers.get("x-docs-rag") != "1":
        return JSONResponse({"detail": "Open the app in your browser"}, 403)
    return await call_next(request)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@contextmanager
def database():
    db = sqlite3.connect(DATA / "app.db", timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


with database() as setup:
    setup.executescript("""
    CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, location TEXT, text TEXT, vector BLOB,
        document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE);
    CREATE INDEX IF NOT EXISTS chunk_document ON chunks(document_id);
    """)


# ---------- AI provider (any OpenAI-compatible API) ----------
def call_ai(path, body):
    request = urllib.request.Request(BASE_URL + path, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    with urllib.request.urlopen(request, timeout=300) as reply:
        return json.load(reply)


def embed(texts):
    vectors = []
    for i in range(0, len(texts), 64):
        data = call_ai("/embeddings", {"model": EMBED_MODEL, "input": texts[i:i + 64]})["data"]
        vectors += [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]
    matrix = np.array(vectors, dtype=np.float32)
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)


# ---------- documents ----------
@app.get("/api/documents")
def list_documents():
    with database() as db:
        rows = db.execute("SELECT id, name FROM documents ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def save_document(name, content):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / ("file" + Path(name).suffix.lower())
        path.write_bytes(content)
        try:
            pieces = [(place, piece) for place, text in rag.load(path) for piece in rag.chunk(text)]
        except Exception as error:
            raise HTTPException(422, f"This file could not be read ({error})")
    if not pieces:
        raise HTTPException(422, "No text found. A scanned PDF needs OCR first")
    vectors = [None] * len(pieces)
    if BASE_URL and EMBED_MODEL:
        try:
            vectors = [v.tobytes() for v in embed([f"{name} {a}\n{b}" for a, b in pieces])]
        except Exception as error:
            raise HTTPException(502, f"The embedding model failed ({error}). Check .env")
    with database() as db:
        db.execute("DELETE FROM documents WHERE name = ?", (name,))
        document_id = db.execute("INSERT INTO documents(name) VALUES(?)", (name,)).lastrowid
        db.executemany("INSERT INTO chunks(location, text, vector, document_id) VALUES(?,?,?,?)",
                       [(a, b, v, document_id) for (a, b), v in zip(pieces, vectors)])


@app.post("/api/documents")
async def upload(name: str, request: Request):
    name = name.replace("\\", "/").split("/")[-1]
    if Path(name).suffix.lower() not in TYPES:
        raise HTTPException(415, "Use a .pdf, .docx, .md or .txt file")
    content = bytearray()
    async for part in request.stream():
        content += part
        if len(content) > MAX_FILE:
            raise HTTPException(413, "The file is over 50 MB")
    await run_in_threadpool(save_document, name, bytes(content))
    return {"ok": True}


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int):
    with database() as db:
        db.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    return {"ok": True}


# ---------- questions ----------
class Question(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    where: Literal["documents", "both", "web"] = "documents"


def retrieve(question, k=5):
    with database() as db:
        rows = db.execute("""SELECT name AS file, location, text, vector FROM chunks
            JOIN documents d ON d.id = document_id""").fetchall()
    chunks = [{**dict(row), "n": n} for n, row in enumerate(rows)]
    ranks = [[c["n"] for _, c in rag.Searcher(chunks).search(question, 20)]]
    if BASE_URL and EMBED_MODEL:
        try:
            query = embed([question])[0]
            usable = [c for c in chunks if c["vector"] and len(c["vector"]) == query.nbytes]
            if usable:
                matrix = np.frombuffer(b"".join(c["vector"] for c in usable),
                                       np.float32).reshape(len(usable), -1)
                ranks.append([usable[i]["n"] for i in np.argsort(-(matrix @ query))[:20]])
        except Exception as error:
            print("Embedding failed, using keywords only:", error)
    # Merge the word ranking and the meaning ranking
    scores = {}
    for ranking in ranks:
        for position, n in enumerate(ranking):
            scores[n] = scores.get(n, 0) + 1 / (60 + position)
    best = sorted(scores, key=lambda n: -scores[n])[:k]
    return [{key: chunks[n][key] for key in ("file", "location", "text")} for n in best]


def search_web(question, k=5):
    """Free search without an API key. Only the question is sent, never your documents."""
    return [{"file": r.get("title", ""), "location": r["href"], "text": r.get("body", ""), "url": r["href"]}
            for r in DDGS().text(question, max_results=k)
            if r.get("href", "").startswith(("https://", "http://"))]


@app.post("/api/ask")
def ask(body: Question):
    sources, note = [], ""
    if body.where != "web":
        sources += retrieve(body.question)
    if body.where != "documents":
        try:
            sources += search_web(body.question)
        except Exception as error:
            print("Web search failed:", error)
            note = "Web search returned nothing or is unavailable right now."
    if not sources:
        return {"answer": "I could not find an answer.", "sources": [], "prompt": "", "note": note}
    prompt = rag.make_prompt(body.question, [(0, s) for s in sources])
    answer = None
    if BASE_URL and CHAT_MODEL:
        try:
            answer = call_ai("/chat/completions", {"model": CHAT_MODEL, "messages": [
                {"role": "user", "content": prompt}]})["choices"][0]["message"]["content"]
        except Exception as error:
            raise HTTPException(502, f"The AI model failed ({error}). Check .env")
    return {"answer": answer, "sources": sources, "prompt": prompt, "note": note}


@app.get("/")
def home():
    return FileResponse(HERE / "index.html")
