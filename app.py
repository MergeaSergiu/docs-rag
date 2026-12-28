"""Local web app for asking questions about your own documents. Start with: python start.py"""
import json
import os
import tempfile
import urllib.request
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
from store import open_store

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


store = open_store(os.getenv("DATABASE_URL", "").strip(), DATA / "app.db")


# ---------- AI provider (any OpenAI-compatible API) ----------
def call_ai(path, body):
    request = urllib.request.Request(BASE_URL + path, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    with urllib.request.urlopen(request, timeout=300) as reply:
        return json.load(reply)


def embed(texts, kind):
    """kind is "document" or "query": nomic models are trained to see it as a label before the text."""
    if "nomic-embed-text" in EMBED_MODEL.lower():
        texts = [f"search_{kind}: {text}" for text in texts]
    vectors = []
    for i in range(0, len(texts), 64):
        data = call_ai("/embeddings", {"model": EMBED_MODEL, "input": texts[i:i + 64]})["data"]
        vectors += [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]
    matrix = np.array(vectors, dtype=np.float32)
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)


# ---------- documents ----------
@app.get("/api/documents")
def list_documents():
    return store.documents()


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
            vectors = list(embed([f"{name} {a}\n{b}" for a, b in pieces], "document"))
        except Exception as error:
            raise HTTPException(502, f"The embedding model failed ({error}). Check .env")
    store.save(name, pieces, vectors)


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
    store.delete(document_id)
    return {"ok": True}


# ---------- questions ----------
class Question(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    where: Literal["documents", "both", "web"] = "documents"


def retrieve(question, k=5):
    chunks = {c["id"]: c for c in store.passages()}
    ranks = [[c["id"] for _, c in rag.Searcher(list(chunks.values())).search(question, 20)]]
    if BASE_URL and EMBED_MODEL:
        try:
            ranks.append([n for n in store.nearest(embed([question], "query")[0], 20) if n in chunks])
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
