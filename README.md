# Docs RAG

Ask questions about your own documents and see which passages each answer is based on.
It runs on your computer, and your documents are stored only there.

## Watch: how it works (1 minute)

https://github.com/user-attachments/assets/a0f654b9-1300-42b0-be48-729ee53dd241

The video explains RAG in general and shows search by meaning. By default this app searches by
keywords (BM25); search by meaning is added when you set `EMBED_MODEL`
(see [Search by meaning with a local model](#search-by-meaning-with-a-local-model-optional)).

## Start

You need Python 3.10 or newer.




    git clone <repo>
    cd docs-rag
    python start.py

The first run installs what it needs, then opens http://localhost:8000.
On Mac and Linux the command may be `python3 start.py`.
Upload PDF, Word, Markdown or text files, or try the ones in `examples/`.

## Use it from GitHub Copilot or Claude (no API key)

Upload your documents in the app, then run:

    python start.py --mcp

It prints the settings to paste for Copilot in VS Code, Claude Code or Claude Desktop.
After that, ask in the chat: "Search my documents: how do I roll back a release?"
The app does not need to stay open. Passages found are sent to the AI you are using.
A company may block MCP servers in Copilot; its admin decides that.

## Connect an AI model (optional)

Edit `.env`, which is created on the first run, then restart. Any OpenAI-compatible API works.
With a local model such as Ollama, nothing leaves your computer. With an online API,
document text is sent to that provider: matching passages when you ask, and full
documents when you upload if `EMBED_MODEL` is set.

## Search by meaning with a local model (optional)

By default the app finds passages by matching words. A small embedding model, running on your
computer with [Ollama](https://ollama.com), lets it also find passages that say the same thing in other words.

    ollama pull nomic-embed-text

Set this in `.env`:

    LLM_BASE_URL=http://localhost:11434/v1
    EMBED_MODEL=nomic-embed-text

Restart the app and **upload your documents again**, because embeddings are created during upload.
If Copilot or Claude is connected, restart it too.

**What changes**

| | Without the model | With the model |
|---|---|---|
| Search | matching words only | matching words and meaning, merged into one ranking |
| "How much holiday do employees get?" | misses a text that says "staff receive 27 days of paid leave" | can find it |
| Upload | fast | slower: every passage goes through the model |
| Needs | nothing extra | Ollama running; about 300 MB download and 300 to 600 MB of memory |
| Database | text only | text and one vector per passage (768 numbers) |
| Privacy | nothing leaves your computer to search | the same, because the model runs locally |

**What does not change**

- The model does not write answers. That is still done by Copilot, Claude or the model in `LLM_MODEL`.
- When you ask through Copilot or Claude, the passages found are still sent to that AI.
- Keyword search still runs on every question, so exact names and error codes are still found.

**Good to know**

- **If Ollama is not running,** uploads fail with an error, but searches still work by keywords.
- **If you change the model,** upload the documents again. Vectors from different models cannot be compared.
- **For other languages than English,** use `bge-m3`. It is larger: about 1.2 GB to download.
- **Labels:** `nomic-embed-text` expects `search_document:` or `search_query:` before each text.
  The app adds them for this model only; they are not stored or shown.
- **To check it,** run `ollama ps` right after an upload. The model should be in the list.

## Search the web too (optional)

Choose "My documents and the web" or "Web only" under the question. It needs no API key.
Your question goes to online search engines, but your documents do not. It uses the unofficial
`ddgs` package and reads result snippets, not full pages, so it can sometimes be limited or fail.

## Storage

Everything is in one SQLite file, `data/app.db`: document names, passages and their
embedding vectors. Similarity is computed with NumPy, so no separate vector database is needed.

### Use Postgres with pgvector instead (optional)

You need Docker. Start the database:

    docker compose up -d

Set this in `.env`, then restart the app:

    DATABASE_URL=postgresql://docsrag:docsrag@localhost:5433/docsrag

The tables are created on the first start. Documents already in SQLite are not copied, so upload
them again. To go back, empty `DATABASE_URL`. Any other Postgres server with pgvector works too.
pgvector compares vectors, so it only makes a difference when `EMBED_MODEL` is set.

## How it works

1. **Load** the text and split it at headings or pages
2. **Chunk** it into overlapping passages
3. **Retrieve** by keywords (BM25), plus by meaning when `EMBED_MODEL` is set
4. **Generate** an answer from only those passages, with citations

## Architecture

There are two ways in, the web page and an AI chat, and both use the same search and database.

```mermaid
flowchart TD
    Browser["Browser<br/>index.html"] --> App["Web API<br/>app.py"]
    Chat["Copilot or Claude"] -->|MCP| Server["MCP server<br/>mcp_server.py"]
    Server --> Search
    App --> Search["Search<br/>keywords + meaning"]
    Search --> DB[("SQLite or<br/>Postgres + pgvector")]
    App -.->|optional| Web["Web search"]
    App -.->|optional| Model["AI model<br/>writes the answer"]
    Search -.->|optional| Embed["Embedding model<br/>local with Ollama"]
```

**When you upload a document**

```mermaid
flowchart LR
    File --> Text["Extract text"] --> Chunks["Split into passages"] --> Vectors["Embed (optional)"] --> DB[("Database")]
```

**When you ask a question**

1. Keyword search ranks every passage with BM25.
2. If `EMBED_MODEL` is set, a second ranking compares meaning.
3. The two rankings are merged, and the best 5 passages are kept.
4. If you turned web search on, up to 5 web results are added.
5. The passages and the question become one prompt.
6. The AI model answers with citations. Without a model, you get the passages and the prompt.

Through MCP, only steps 1 to 3 run here. Copilot or Claude then writes the answer.

**Design decisions**

- **Local first:** no login, because the server accepts requests only from your own computer.
- **Text only:** the original files are not kept, only their passages.
- **Optional AI:** search works with no model, key or internet connection.
- **Main limit:** each question reads all passages into memory. This is fine for a personal
  collection. pgvector moves the meaning search into the database, but keyword search still works this way.

## Tech stack

| Part               | Technology                                 | Why                                       |
| ------------------ | ------------------------------------------ | ----------------------------------------- |
| Backend            | Python, FastAPI, Uvicorn                   | small, readable API                       |
| Frontend           | one HTML file, plain JavaScript            | no build step, no Node.js                 |
| Database           | SQLite, or Postgres with pgvector          | a single file by default; a server when you want one |
| Keyword search     | BM25, written from scratch in `rag.py`     | finds exact names and error codes         |
| Search by meaning  | embeddings, compared by NumPy or pgvector  | finds the same idea in other words        |
| Combining both     | reciprocal rank fusion                     | merges two rankings without tuning scores |
| File reading       | `pypdf` for PDF, standard library for Word | few dependencies                          |
| Web search         | `ddgs`                                     | no API key                                |
| Local embeddings   | Ollama with `nomic-embed-text` (optional)  | free, private, runs on a normal laptop    |
| AI answers         | any OpenAI-compatible API                  | not tied to one provider                  |
| Copilot and Claude | MCP over stdio, no SDK                     | uses the AI plan you already have         |

## Project files

| File            | Role                                                |
| --------------- | --------------------------------------------------- |
| `start.py`      | setup and start; `--mcp` prints connection settings |
| `rag.py`        | load, chunk, keyword search, prompt, evaluation     |
| `app.py`        | web API, embeddings, web search                     |
| `store.py`      | storage: SQLite or Postgres with pgvector           |
| `mcp_server.py` | tools for Copilot, Claude and other MCP clients     |
| `index.html`    | the web page                                        |
| `eval.json`     | test questions with the file that should be found   |

## Command line

`rag.py` works alone, with nothing to install except `pypdf` for PDFs:

    python rag.py index examples
    python rag.py ask "payment timeout"
    python rag.py eval eval.json

These commands use keyword search only, so `eval` does not measure the embedding model.

## Note

There is no login, so do not put this app on a public server as it is.
