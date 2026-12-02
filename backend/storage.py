"""Small JSON persistence layer. Writes atomically to avoid partially-written files."""
import json
import threading
from datetime import datetime, timezone
from config import METADATA_FILE, CHATS_FILE

_lock = threading.RLock()

def _read(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default

def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def repositories():
    with _lock:
        return _read(METADATA_FILE, {})

def save_repository(repo_id, record):
    with _lock:
        data = _read(METADATA_FILE, {})
        data[repo_id] = {**data.get(repo_id, {}), **record, "updated_at": utc_now()}
        _write(METADATA_FILE, data)
        return data[repo_id]

def remove_repository(repo_id):
    with _lock:
        data = _read(METADATA_FILE, {})
        data.pop(repo_id, None)
        _write(METADATA_FILE, data)
        chats = _read(CHATS_FILE, {})
        chats.pop(repo_id, None)
        _write(CHATS_FILE, chats)

def list_messages(repo_id):
    with _lock:
        return _read(CHATS_FILE, {}).get(repo_id, [])

def append_exchange(repo_id, user_text, assistant_text, sources, mode):
    with _lock:
        data = _read(CHATS_FILE, {})
        history = data.setdefault(repo_id, [])
        history.extend([
            {"role": "user", "content": user_text, "created_at": utc_now()},
            {"role": "assistant", "content": assistant_text, "sources": sources, "mode": mode, "created_at": utc_now()},
        ])
        _write(CHATS_FILE, data)
        return history

def clear_messages(repo_id):
    with _lock:
        data = _read(CHATS_FILE, {})
        data[repo_id] = []
        _write(CHATS_FILE, data)
