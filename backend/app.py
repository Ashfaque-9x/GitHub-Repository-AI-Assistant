import hashlib, re, shutil, subprocess, threading
from pathlib import Path
from pathlib import Path
from urllib.parse import urlparse
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from config import REPOS_DIR, INDEXES_DIR
import ingestion_pipeline, retrieval_pipeline, storage

app = FastAPI(title="GitHubLens API", version="2.1.0")
allowed_origins = [x.strip() for x in __import__("os").getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_credentials=False,
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"])

class IndexRequest(BaseModel):
    repo_url: str = Field(min_length=12, max_length=500)

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)

def normalize_github_url(value):
    parsed = urlparse(value.strip())
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password:
        raise ValueError("Enter a public GitHub HTTPS URL, e.g. https://github.com/owner/repository")
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) != 2 or any(p in (".", "..") for p in parts):
        raise ValueError("Use a repository URL in the format https://github.com/owner/repository")
    owner, repo = parts
    repo = repo.removesuffix(".git")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        raise ValueError("The GitHub URL contains invalid characters.")
    return f"https://github.com/{owner}/{repo}.git", f"{owner}/{repo}"

def repo_key(canonical_url):
    return hashlib.sha256(canonical_url.lower().encode()).hexdigest()[:16]

def run_index(repo_id, clone_url, display_url):
    record = storage.save_repository(repo_id, {"repo_url": display_url, "status": "indexing", "message": "Cloning repository"})
    try:
        target = REPOS_DIR / repo_id
        if target.exists():
            shutil.rmtree(target)
        result = subprocess.run(["git", "clone", "--depth", "1", "--", clone_url, str(target)],
                                capture_output=True, text=True, timeout=600)
        if result.returncode:
            raise RuntimeError((result.stderr or "Git clone failed").strip()[-1200:])
        storage.save_repository(repo_id, {"status": "indexing", "message": "Parsing and embedding repository"})
        stats = ingestion_pipeline.index_repo(target, repo_id,
            on_progress=lambda msg: storage.save_repository(repo_id, {"status": "indexing", "message": msg}))
        storage.save_repository(repo_id, {"status": "ready", "message": "Repository indexed", **stats})
    except Exception as exc:
        storage.save_repository(repo_id, {"status": "error", "message": str(exc)[:1500]})

@app.get("/api/health")
def health():
    return {"ok": True, "service": "GitHubLens API"}

@app.get("/api/repositories")
def get_repositories():
    return [{"id": rid, **record} for rid, record in storage.repositories().items()]

@app.post("/api/repositories")
def index_repository(req: IndexRequest, background: BackgroundTasks):
    try:
        clone_url, display_url = normalize_github_url(req.repo_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    rid = repo_key(clone_url)
    existing = storage.repositories().get(rid)
    if existing and existing.get("status") == "indexing":
        raise HTTPException(409, "This repository is already being indexed.")
    storage.save_repository(rid, {"repo_url": display_url, "status": "indexing", "message": "Queued"})
    background.add_task(run_index, rid, clone_url, display_url)
    return {"id": rid, "repo_url": display_url, "status": "indexing"}

@app.get("/api/repositories/{repo_id}")
def repository_status(repo_id: str):
    record = storage.repositories().get(repo_id)
    if not record:
        raise HTTPException(404, "Repository not found.")
    return {"id": repo_id, **record}

@app.get("/api/repositories/{repo_id}/chat")
def get_chat(repo_id: str):
    record = storage.repositories().get(repo_id)
    if not record:
        raise HTTPException(404, "Repository not found.")
    return {"messages": storage.list_messages(repo_id)}

@app.post("/api/repositories/{repo_id}/chat")
def ask(repo_id: str, req: AskRequest):
    record = storage.repositories().get(repo_id)
    if not record:
        raise HTTPException(404, "Repository not found.")
    if record.get("status") != "ready":
        raise HTTPException(409, "This repository is not ready for questions yet.")
    question = req.question.strip()
    if not question:
        raise HTTPException(400, "Question cannot be empty.")
    history = storage.list_messages(repo_id)
    try:
        result = retrieval_pipeline.ask(repo_id, question, history)
        messages = storage.append_exchange(repo_id, question, result["answer"], result["sources"], result["mode"])
        return {**result, "messages": messages}
    except Exception as exc:
        raise HTTPException(500, f"Unable to answer question: {str(exc)[:1000]}")

@app.delete("/api/repositories/{repo_id}/chat")
def delete_chat(repo_id: str):
    if repo_id not in storage.repositories():
        raise HTTPException(404, "Repository not found.")
    storage.clear_messages(repo_id)
    return {"ok": True, "messages": []}

@app.delete("/api/repositories/{repo_id}")
def delete_repository(repo_id: str):
    if repo_id not in storage.repositories():
        raise HTTPException(404, "Repository not found.")
    # Remove only paths derived from the validated, fixed-length repository key.
    shutil.rmtree(INDEXES_DIR / repo_id, ignore_errors=True)
    shutil.rmtree(REPOS_DIR / repo_id, ignore_errors=True)
    storage.remove_repository(repo_id)
    return {"ok": True}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)


# Serve the compiled React application from the same origin in production.
# During local development, Vite serves the frontend and proxies /api to FastAPI.
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
