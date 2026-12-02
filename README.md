# GitHubLens — GitHub Codebase Intelligence (FAISS + React + Groq)

RepoLens clones a **public GitHub repository URL**, indexes Python source code, and lets you ask conversational questions about its architecture and implementation. It preserves chat history per repository in JSON and stores an independent FAISS index per repository.

## Stack

- Frontend: React 18, Vite, HTML, CSS
- API: FastAPI + Uvicorn
- Embeddings: `sentence-transformers/all-MiniLM-L6-v2` (same model as the supplied app)
- Vector search: FAISS (`faiss-cpu`)
- Retrieval: FAISS semantic search + BM25 keyword search + Python call/import graph
- LLM: Groq API through `langchain-groq`
- Persistence: `data/repositories.json`, `data/conversations.json`, and `data/indexes/<repository-id>/`

> Current ingestion indexes Python (`.py`) files, matching the original uploaded application. GitHub repositories must be public. Do not expose this local-development API publicly without adding authentication and rate limiting.

## System Architecture

The following diagram illustrates the complete architecture of this RAG.

![GitHubLens-Architecture-Diagram](assets/GitHubLens-Architecture-Diagram.png)


## Project layout

```text
repo-lens-faiss-react/
├── backend/
│   ├── app.py
│   ├── config.py
│   ├── storage.py
│   ├── ingestion_pipeline.py
│   └── retrieval_pipeline.py
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── App.jsx
│       ├── main.jsx
│       └── styles.css
├── data/                    # created automatically; do not commit
├── .env.example
├── .gitignore
└── requirements.txt
```

## Local setup (Windows PowerShell)

### 1. Prerequisites

- Python 3.10 or 3.11 recommended
- Node.js 20 LTS+
- Git installed and available on PATH
- A Groq API key

### 2. Backend

From the project root:

```powershell
py -3.11 -m venv .venv
Set-ExecutionPolicy Bypass -Scope Process
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `GROQ_API_KEY` to your own key. Never commit `.env` or expose the key in React/Vite variables.

Start the API:

```powershell
cd backend
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

API docs: http://127.0.0.1:8000/docs

The first embedding operation downloads the Hugging Face model. The model is cached locally afterward.

### 3. Frontend

Open a second PowerShell terminal from the project root:

```powershell
cd frontend
Set-ExecutionPolicy Bypass -Scope Process
npm install
npm run dev
```

Open http://localhost:5173

### 4. Use it

1. Paste a public repository URL such as `https://github.com/psf/requests`.
2. Click **Add & index repository**.
3. Wait for **INDEX READY**.
4. Ask questions. Conversation history is persisted by repository and restored after refresh.
5. **Clear chat** deletes only that repository's conversation.
6. **Remove index** deletes the local clone, FAISS index, repository metadata, and that repository's chat history.

## JSON and FAISS persistence

- `data/repositories.json`: repository URL, status, timestamps and index stats.
- `data/conversations.json`: chat messages grouped by repository ID.
- `data/repos/<repository-id>/`: cloned source repository.
- `data/indexes/<repository-id>/`: FAISS index plus chunks, graph, summaries and communities.

The repository ID is a SHA-256-derived key of the normalized GitHub URL, so each URL receives its own persistence and index directory. JSON writes use temporary files followed by atomic replacement.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| GET | `/api/repositories` | List repositories |
| POST | `/api/repositories` | Clone and index a GitHub URL |
| GET | `/api/repositories/{id}` | Read indexing status |
| GET | `/api/repositories/{id}/chat` | Load persisted conversation |
| POST | `/api/repositories/{id}/chat` | Ask a question and persist exchange |
| DELETE | `/api/repositories/{id}/chat` | Clear chat only |
| DELETE | `/api/repositories/{id}` | Delete clone, index, metadata and chat |

## Deploy to Render (single Web Service)

The recommended deployment is **one Render Web Service**. Render builds the Vite frontend into `frontend/dist`; FastAPI serves those static files and the `/api/*` endpoints from the same origin. You do not need a separate Render Static Site.

### 1. Push the project to GitHub

Push this project directory to a GitHub repository. Ensure `.env` and the `data/` contents are not committed.

### 2. Create a Render Web Service

In Render, select **New + → Web Service** and connect your GitHub repository. Use the project root as the Root Directory (leave it blank if this project is at the repository root).

- Runtime: Python 3
- Build command:

```bash
pip install -r requirements.txt && npm install --prefix frontend && npm run build --prefix frontend
```

- Start command:

```bash
cd backend && uvicorn app:app --host 0.0.0.0 --port $PORT
```

### 3. Configure environment variables

In the Render service's Environment tab, add:

```env
GROQ_API_KEY=your_real_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
DATA_DIR=/var/data
```

Use a Groq model that is currently available to your account. Do not commit the real API key to GitHub. `CORS_ORIGINS` is not required for the single-service same-origin setup.

### 4. Attach persistent storage

Add a Render persistent disk to the Web Service, with mount path `/var/data`. This is important: repository clones, JSON metadata/chat history, and FAISS indexes are stored under `DATA_DIR`. Without a persistent disk, these files can be lost when the service is redeployed or its instance is replaced. Start with one service instance; local JSON persistence is not designed for concurrent multi-instance writes.

### 5. Deploy and test

Deploy the service and open its `onrender.com` URL. Verify `/api/health`, add a public GitHub repository, ask questions, refresh the page, and confirm that the chat and repository index remain available.

### One service vs. two services

For this project, use **one Web Service** because FastAPI now serves both the API and the compiled React frontend. Two services (a Static Site for React plus a Web Service for FastAPI) are only necessary if you want independent frontend/backend deployments or separate scaling.

**Production note:** Before making the app public, add authentication and per-user authorization, rate limiting, repository size/time limits, and stronger isolation. The current JSON persistence setup is intended for a single-instance test deployment.

## Security notes

- Git clone is invoked with an argument list (not a shell command).
- The API accepts only HTTPS `github.com` repository URLs in `owner/repo` form.
- Groq credentials stay on the backend.
- CORS is restricted to the configured frontend origin.
- This starter is designed for a trusted local user. It does **not** include user authentication, authorization, CSRF protection, rate limiting, or resource quotas. Do not deploy it publicly until those controls are implemented.
