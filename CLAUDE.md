# CLAUDE.md

Local-first RAG app: upload documents, search them, get cited answers through a web page or an MCP client.
See `README.md` for features, architecture diagrams and user-facing setup.

## Commands

Dependencies live in `.venv`, which `start.py` creates. Use its Python (`.venv/Scripts/python.exe` on Windows,
`.venv/bin/python` elsewhere) for anything except `start.py`.

```
python start.py            # set up if needed, open http://localhost:8000 (PORT overrides)
python start.py --mcp      # print MCP client settings
python rag.py index examples && python rag.py eval eval.json   # retrieval check
docker compose up -d       # optional Postgres + pgvector on port 5433
```

There is no test suite, linter or build step. The server does not auto-reload; restart it after Python changes.

**After changing retrieval** (`tokens`, `STOPWORDS`, `chunk`, `Searcher`), run the eval before and after. The baseline is
4/6 right file first and 5/6 in the top 4; "How long until I can connect from home?" is a known miss, because it needs
search by meaning. The eval covers BM25 only, not embeddings or rank fusion. `index` writes `index.json` to the
current folder (gitignored); the web app does not use that file.

**MCP smoke test:** pipe a JSON-RPC line into the server:

```
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | .venv/Scripts/python.exe mcp_server.py
```

To avoid touching the user's real documents in `data/app.db`, set `DATA_DIR` to a temporary folder and `DATABASE_URL`
to empty when testing. Real environment variables win over `.env`.

## How the code fits together

- `mcp_server.py` imports `app.py`, so both entry points share `app.retrieve()` and the same store. Importing `app`
  reads `.env` and opens the database as a side effect.
- `app.retrieve()` rebuilds a BM25 `Searcher` from all passages on every question, then merges it with the vector
  ranking by reciprocal rank fusion. If the embedding call fails, it falls back to keywords only.
- `rag.make_prompt()` is the single answer prompt, used by the web app and the command line.

## Rules to keep

- **`rag.py` stays standard library only**, apart from the lazy `pypdf` import. It must work without the venv.
- **`start.py` stays standard library only**; it runs before anything is installed.
- **`SQLiteStore` and `PostgresStore` must keep the same methods and behaviour.** Change both together. `psycopg` is
  imported lazily, so SQLite users never load it.
- **There are no schema migrations**, only `CREATE TABLE IF NOT EXISTS`. A changed column will not reach existing databases.
- **stdout in `mcp_server.py` is the protocol.** It is redirected to stderr before `import app`; keep that order and
  write replies only through `out`.
- **Do not weaken the access checks.** There is no login: safety comes from binding to 127.0.0.1, `TrustedHostMiddleware`
  and the `X-Docs-Rag: 1` header required on every `/api/` request. Send that header when testing with curl.
- **Privacy:** web search may send only the question, never document text.
- **AI features are optional.** Search must work with no model, key or internet connection.
- **`index.html` is one file of plain JavaScript**, with no framework or build step. Insert document, model and web
  text with `textContent`, never `innerHTML`.
- **Embeddings are created at upload.** Changing the model, the `nomic-embed-text` prefixes or the embedded text in
  `save_document` means documents must be uploaded again.

## Style

- Keep it small and readable: few dependencies, short functions, comments that explain why.
- Write README text, UI messages and errors in plain, simple English that says what to do next.
- When adding a setting, update `.env.example` and `README.md` too.
