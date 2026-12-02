import ast, json, pickle
from pathlib import Path
import networkx as nx
from langchain_core.documents import Document
from langchain_community.vectorstores import FAISS
from config import INDEXES_DIR, get_embeddings

SKIP_DIRS = {".git", "venv", ".venv", "node_modules", "__pycache__", "site-packages", "build", "dist", ".next"}
BATCH_SIZE = 200
MAX_COMMUNITIES = 15

def find_python_files(repo):
    return [p for p in sorted(repo.rglob("*.py")) if not SKIP_DIRS.intersection(p.relative_to(repo).parts)]

def chunk_file(path, repo):
    source = path.read_text(encoding="utf-8", errors="ignore")
    lines = source.splitlines()
    rel = str(path.relative_to(repo))
    chunks = [{"id": f"{rel}:(top of file):1", "file": rel, "name": "(top of file)", "kind": "module",
               "start": 1, "end": min(len(lines), 60), "text": "\n".join(lines[:60]), "calls": []}]
    imports = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return chunks, imports
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name.split(".")[-1] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[-1])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            is_class = isinstance(node, ast.ClassDef)
            end = min(node.end_lineno, node.lineno + 29) if is_class else node.end_lineno
            calls = set()
            if not is_class:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        f = sub.func
                        calls.add(f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else "")
            chunks.append({"id": f"{rel}:{node.name}:{node.lineno}", "file": rel, "name": node.name,
                "kind": "class" if is_class else "function", "start": node.lineno, "end": end,
                "text": "\n".join(lines[node.lineno - 1:end]), "calls": sorted(calls - {""})})
    return chunks, imports

def build_graph(chunks, imports):
    graph = nx.DiGraph()
    by_name = {}
    for c in chunks:
        if c["kind"] == "module":
            graph.add_node(c["file"], file=c["file"], name=c["file"], kind="file", start=0, end=0)
        else:
            graph.add_node(c["id"], file=c["file"], name=c["name"], kind=c["kind"], start=c["start"], end=c["end"])
            graph.add_edge(c["file"], c["id"], type="contains")
            by_name.setdefault(c["name"], []).append(c["id"])
    for c in chunks:
        for name in c["calls"]:
            for target in by_name.get(name, []):
                if target != c["id"]:
                    graph.add_edge(c["id"], target, type="calls")
    stems = {Path(f).stem: f for f in graph.nodes if graph.nodes[f]["kind"] == "file"}
    for file, modules in imports.items():
        for module in modules:
            if module in stems and stems[module] != file:
                graph.add_edge(file, stems[module], type="imports")
    return graph

def describe_communities(graph):
    if graph.number_of_nodes() < 3:
        return []
    groups = [g for g in nx.community.louvain_communities(graph.to_undirected(), seed=1) if len(g) >= 3]
    return [{"files": sorted({graph.nodes[n]["file"] for n in group}),
             "summary": "Connected code: " + ", ".join(graph.nodes[n]["name"] for n in group if graph.nodes[n]["kind"] != "file")[:400]}
            for group in sorted(groups, key=len, reverse=True)[:MAX_COMMUNITIES]]

def summarize_files(repo, files):
    summaries = {}
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        doc = (ast.get_docstring(tree) or "").split("\n")[0]
        names = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        summaries[str(path.relative_to(repo))] = f"{doc} Defines: {', '.join(names[:25])}".strip()
    readme = next(iter(repo.glob("README*")), None)
    if readme:
        summaries["README"] = readme.read_text(encoding="utf-8", errors="ignore")[:4000]
    return summaries

def index_repo(repo_path, repo_id, on_progress=lambda _: None):
    repo = Path(repo_path).resolve()
    if not repo.is_dir():
        raise ValueError(f"Repository folder not found: {repo}")
    files = find_python_files(repo)
    if not files:
        raise ValueError("No Python files found. This version indexes Python source files.")
    index_dir = INDEXES_DIR / repo_id
    index_dir.mkdir(parents=True, exist_ok=True)
    on_progress("Parsing Python files and building code graph")
    chunks, imports = [], {}
    for file in files:
        file_chunks, file_imports = chunk_file(file, repo)
        chunks.extend(file_chunks)
        imports[file_chunks[0]["file"]] = file_imports
    graph = build_graph(chunks, imports)
    (index_dir / "graph.pkl").write_bytes(pickle.dumps(graph))
    (index_dir / "summaries.json").write_text(json.dumps(summarize_files(repo, files), ensure_ascii=False), encoding="utf-8")
    (index_dir / "communities.json").write_text(json.dumps(describe_communities(graph), ensure_ascii=False), encoding="utf-8")
    (index_dir / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    docs = [Document(page_content=f"# {c['file']} - {c['name']} (lines {c['start']}-{c['end']})\n{c['text']}",
                     metadata={k: c[k] for k in ("id", "file", "name", "kind", "start", "end")}) for c in chunks]
    on_progress(f"Creating FAISS vectors for {len(docs)} code chunks")
    if not docs:
        raise ValueError("No code chunks were produced.")
    store = FAISS.from_documents(docs, get_embeddings())
    store.save_local(str(index_dir / "faiss"))
    on_progress("Index complete")
    return {"files": len(files), "chunks": len(chunks)}
