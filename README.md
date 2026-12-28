# Docs RAG

Ask questions about your own documents and see which passages each answer is based on.
It runs on your computer, and your documents are stored only there.

## Watch: how it works (1 minute)

<a href="assets/how-rag-works.mp4"><img src="assets/how-rag-works-cover.jpg" width="300" alt="Watch the video: how RAG works"></a>

The video explains RAG in general and shows search by meaning. By default this app searches by
keywords (BM25); search by meaning is added when you set `EMBED_MODEL`.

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

## Search the web too (optional)

Choose "My documents and the web" or "Web only" under the question. It needs no API key.
Your question goes to online search engines, but your documents do not. It uses the unofficial
`ddgs` package and reads result snippets, not full pages, so it can sometimes be limited or fail.

## Storage

Everything is in one SQLite file, `data/app.db`: document names, passages and their
embedding vectors. Similarity is computed with NumPy, so no separate vector database is needed.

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
    Search --> DB[("SQLite<br/>data/app.db")]
    App -.->|optional| Web["Web search"]
    App -.->|optional| Model["AI model<br/>writes the answer"]
    Search -.->|optional| Embed["Embedding model"]
```

**When you upload a document**

```mermaid
flowchart LR
    File --> Text["Extract text"] --> Chunks["Split into passages"] --> Vectors["Embed (optional)"] --> DB[("SQLite")]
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
  collection; a much larger one needs a real search index or a vector database.

## Tech stack

| Part               | Technology                                 | Why                                       |
| ------------------ | ------------------------------------------ | ----------------------------------------- |
| Backend            | Python, FastAPI, Uvicorn                   | small, readable API                       |
| Frontend           | one HTML file, plain JavaScript            | no build step, no Node.js                 |
| Database           | SQLite                                     | a single file, nothing to install         |
| Keyword search     | BM25, written from scratch in `rag.py`     | finds exact names and error codes         |
| Search by meaning  | embeddings compared with NumPy             | finds the same idea in other words        |
| Combining both     | reciprocal rank fusion                     | merges two rankings without tuning scores |
| File reading       | `pypdf` for PDF, standard library for Word | few dependencies                          |
| Web search         | `ddgs`                                     | no API key                                |
| AI answers         | any OpenAI-compatible API                  | not tied to one provider                  |
| Copilot and Claude | MCP over stdio, no SDK                     | uses the AI plan you already have         |

## Project files

| File            | Role                                                |
| --------------- | --------------------------------------------------- |
| `start.py`      | setup and start; `--mcp` prints connection settings |
| `rag.py`        | load, chunk, keyword search, prompt, evaluation     |
| `app.py`        | web API, database, embeddings, web search           |
| `mcp_server.py` | tools for Copilot, Claude and other MCP clients     |
| `index.html`    | the web page                                        |
| `eval.json`     | test questions with the file that should be found   |

## Command line

`rag.py` works alone, with nothing to install except `pypdf` for PDFs:

    python rag.py index examples
    python rag.py ask "payment timeout"
    python rag.py eval eval.json

## Note

There is no login, so do not put this app on a public server as it is.
