import json, pickle, re
from pathlib import Path
import networkx as nx
from langchain_core.prompts import ChatPromptTemplate
from langchain_community.vectorstores import FAISS
from rank_bm25 import BM25Okapi
from config import INDEXES_DIR, get_embeddings, get_llm

OVERVIEW_HINTS = ("overview", "overall", "architecture", "this project", "the project", "this repo",
                  "the repo", "codebase", "whole", "entire", "explain the project", "project explain")
PROMPT = ChatPromptTemplate.from_template("""
You are RepoLens, an expert codebase assistant.
Answer using ONLY the repository context below. Do not invent files, functions, behavior, or dependencies.
When referring to code, cite the file and line range, e.g. (backend/app.py:20-42).
If the answer is not supported by the context, say that you could not find it in the indexed repository.
Maintain conversational continuity, but ground every technical claim in the supplied repository context.

Repository context:
{context}

Conversation history:
{history}

Question: {question}

Answer:
""")

def tokenize(text):
    return re.findall(r"[a-z0-9_]+", text.lower())

def ask(repo_id, question, history=None):
    index_dir = INDEXES_DIR / repo_id
    required = ["chunks.json", "graph.pkl", "summaries.json", "communities.json"]
    if not all((index_dir / f).exists() for f in required) or not (index_dir / "faiss" / "index.faiss").exists():
        raise FileNotFoundError("This repository has no completed FAISS index.")
    chunks = json.loads((index_dir / "chunks.json").read_text(encoding="utf-8"))
    graph = pickle.loads((index_dir / "graph.pkl").read_bytes())
    summaries = json.loads((index_dir / "summaries.json").read_text(encoding="utf-8"))
    communities = json.loads((index_dir / "communities.json").read_text(encoding="utf-8"))
    store = FAISS.load_local(str(index_dir / "faiss"), get_embeddings(), allow_dangerous_deserialization=True)

    if any(hint in question.lower() for hint in OVERVIEW_HINTS):
        mode = "overview"
        cache_path = index_dir / "llm_summaries.json"
        cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        for file_name, summary in list(summaries.items()):
            if file_name == "README" or file_name in cache:
                continue
            code = "\n".join(c["text"] for c in chunks if c["file"] == file_name)[:4000]
            try:
                cache[file_name] = get_llm().invoke(
                    f"In two concise sentences, explain this Python file.\nFile: {file_name}\n\n{code}"
                ).content
            except Exception:
                cache[file_name] = summary
        cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        files_text = "\n".join(f"{f}: {cache.get(f, s)}" for f, s in summaries.items() if f != "README")
        groups_text = "\n".join(f"Group ({', '.join(g['files'])}): {g['summary']}" for g in communities)
        context = f"README:\n{summaries.get('README', '')}\n\nConnected groups:\n{groups_text}\n\nFiles:\n{files_text}"
        sources = [{"file": f, "name": None, "lines": None, "via": "file summary"} for f in summaries if f != "README"]
    else:
        mode = "specific"
        by_id = {c["id"]: c for c in chunks}
        vector_docs = store.similarity_search(question, k=min(6, len(chunks)))
        vector_ids = [d.metadata["id"] for d in vector_docs]
        bm25 = BM25Okapi([tokenize(c["name"] + " " + c["text"]) for c in chunks])
        scores = bm25.get_scores(tokenize(question))
        order = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:6]
        keyword_ids = [chunks[i]["id"] for i in order if scores[i] > 0]
        q = question.lower()
        exact_ids = [c["id"] for c in chunks if c["kind"] != "module" and len(c["name"]) >= 4 and c["name"].lower() in q]
        keyword_ids = exact_ids + [i for i in keyword_ids if i not in exact_ids]
        fused = {}
        for ranking in (vector_ids, keyword_ids):
            for rank, cid in enumerate(ranking):
                fused[cid] = fused.get(cid, 0) + 1 / (60 + rank)
        top = [by_id[cid] for cid, _ in sorted(fused.items(), key=lambda x: x[1], reverse=True)[:5] if cid in by_id]
        calls = nx.Graph([(u, v) for u, v, data in graph.edges(data=True) if data.get("type") == "calls"])
        top_ids, hops = {c["id"] for c in top}, {}
        for chunk in top:
            if chunk["id"] in calls:
                for cid, dist in nx.single_source_shortest_path_length(calls, chunk["id"], cutoff=2).items():
                    if cid not in top_ids:
                        hops[cid] = min(dist, hops.get(cid, dist))
        related = [(by_id[cid], dist) for cid, dist in sorted(hops.items(), key=lambda x: x[1])[:8] if cid in by_id]
        selected = top + [c for c, _ in related]
        context = "\n\n".join(f"[{c['file']}:{c['start']}-{c['end']}]\n{c['text']}" for c in selected)
        sources = [{"file": c["file"], "name": c["name"], "lines": f"{c['start']}-{c['end']}", "via": "hybrid search"} for c in top]
        sources += [{"file": c["file"], "name": c["name"], "lines": f"{c['start']}-{c['end']}", "via": f"code graph, {dist} hop"} for c, dist in related]

    history_text = "\n".join(f"{m['role']}: {m['content']}" for m in (history or [])[-8:])
    response = (PROMPT | get_llm()).invoke({"context": context, "history": history_text, "question": question})
    answer = response.content if hasattr(response, "content") else str(response)
    return {"mode": mode, "answer": answer, "sources": sources}
