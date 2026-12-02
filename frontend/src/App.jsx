import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Bot, Github, MessageSquare, Plus, Trash2, Database, Send, RefreshCw, Code2, LoaderCircle, PanelLeftClose, PanelLeftOpen } from "lucide-react";

const API = import.meta.env.VITE_API_URL || "";
async function request(path, options = {}) {
  const response = await fetch(`${API}${path}`, { headers: { "Content-Type": "application/json", ...(options.headers || {}) }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data;
}
const cleanUrl = (url) => url.replace(/\.git$/i, "").replace(/\/$/, "");

export default function App() {
  const [repos, setRepos] = useState([]);
  const [activeId, setActiveId] = useState(localStorage.getItem("repolens.activeRepo") || "");
  const [url, setUrl] = useState("");
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [indexing, setIndexing] = useState(false);
  const [error, setError] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  const bottomRef = useRef(null);
  const activeRepo = useMemo(() => repos.find(r => r.id === activeId), [repos, activeId]);

  const refreshRepos = useCallback(async () => {
    try {
      const data = await request("/api/repositories");
      setRepos(data);
      setIndexing(data.some(r => r.status === "indexing"));
    } catch (e) { setError(e.message); }
  }, []);

  const refreshChat = useCallback(async (id) => {
    if (!id) { setMessages([]); return; }
    try { const data = await request(`/api/repositories/${id}/chat`); setMessages(data.messages || []); }
    catch (e) { setError(e.message); }
  }, []);

  useEffect(() => { refreshRepos(); }, [refreshRepos]);
  useEffect(() => {
    if (activeId) { localStorage.setItem("repolens.activeRepo", activeId); refreshChat(activeId); }
    else { localStorage.removeItem("repolens.activeRepo"); setMessages([]); }
  }, [activeId, refreshChat]);
  useEffect(() => {
    const timer = setInterval(() => { refreshRepos(); }, 2500);
    return () => clearInterval(timer);
  }, [refreshRepos]);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function addRepository(e) {
    e.preventDefault(); setError("");
    try {
      const result = await request("/api/repositories", { method: "POST", body: JSON.stringify({ repo_url: url.trim() }) });
      setUrl(""); setActiveId(result.id); await refreshRepos();
    } catch (e) { setError(e.message); }
  }
  async function sendQuestion(e) {
    e.preventDefault();
    if (!question.trim() || !activeId || busy || activeRepo?.status !== "ready") return;
    const q = question.trim(); setQuestion(""); setError(""); setBusy(true);
    setMessages(prev => [...prev, { role: "user", content: q }]);
    try {
      const result = await request(`/api/repositories/${activeId}/chat`, { method: "POST", body: JSON.stringify({ question: q }) });
      setMessages(result.messages || []);
    } catch (e) { setError(e.message); await refreshChat(activeId); }
    finally { setBusy(false); }
  }
  async function clearChat() {
    if (!activeId || !window.confirm("Delete all chat messages for this repository?")) return;
    try { await request(`/api/repositories/${activeId}/chat`, { method: "DELETE" }); setMessages([]); }
    catch (e) { setError(e.message); }
  }
  async function removeRepo(repo) {
    if (!window.confirm(`Remove ${repo.repo_url} and permanently delete its local clone, FAISS index, metadata and chat history?`)) return;
    try {
      await request(`/api/repositories/${repo.id}`, { method: "DELETE" });
      if (activeId === repo.id) setActiveId("");
      await refreshRepos();
    } catch (e) { setError(e.message); }
  }

  return <div className="app-shell">
    <aside className={`sidebar ${collapsed ? "collapsed" : ""}`}>
      <div className="brand"><div className="brand-icon"><Code2 size={21}/></div>{!collapsed && <div><strong>GitHubLens</strong><span>GITHUB REPOSITORY ASSISTANT</span></div>}<button className="icon-btn collapse-btn" onClick={() => setCollapsed(!collapsed)} title="Toggle sidebar">{collapsed ? <PanelLeftOpen/> : <PanelLeftClose/>}</button></div>
      {!collapsed && <>
        <form className="repo-form" onSubmit={addRepository}>
          <label>GITHUB REPOSITORY</label>
          <div className="url-input"><Github size={16}/><input value={url} onChange={e => setUrl(e.target.value)} placeholder="https://github.com/owner/repo" /></div>
          <button className="primary-btn" disabled={!url.trim() || indexing}><Plus size={16}/> Add & index repository</button>
          <p className="hint">Public GitHub repository URL only. Indexing runs locally.</p>
        </form>
        <div className="section-label"><span>YOUR REPOSITORIES</span><button className="icon-btn" onClick={refreshRepos} title="Refresh"><RefreshCw size={14}/></button></div>
        <div className="repo-list">
          {repos.length === 0 && <div className="empty-side">Your indexed repositories will appear here.</div>}
          {repos.map(repo => <div key={repo.id} className={`repo-item ${activeId === repo.id ? "active" : ""}`}>
            <button className="repo-select" onClick={() => setActiveId(repo.id)}>
              <span className={`status-dot ${repo.status}`}></span><span className="repo-name">{repo.repo_url.split("/").slice(-2).join("/")}</span>
            </button>
            <button className="icon-btn remove-btn" onClick={() => removeRepo(repo)} title="Remove repository, persistence and index"><Trash2 size={14}/></button>
            <span className="repo-status">{repo.status === "indexing" ? repo.message || "Indexing…" : repo.status}</span>
          </div>)}
        </div>
        <div className="sidebar-foot"><div className="foot-row"><Database size={15}/> FAISS · JSON persistence</div><div className="foot-row"><Bot size={15}/> Groq API · MiniLM embeddings</div></div>
      </>}
    </aside>

    <main className="main-panel">
      <header className="topbar"><div className="crumb"><span>WORKSPACE</span><b>/</b><strong>{activeRepo ? activeRepo.repo_url.split("/").slice(-2).join("/") : "Repository assistant"}</strong></div><div className="top-right"><span className="secure"><span/> LOCAL WORKSPACE</span></div></header>
      <section className="content">
        <div className="page-heading"><div><div className="eyebrow">REPOSITORY INTELLIGENCE</div><h1>GitHub Repository Assistant<span>.</span></h1><p>Understand architecture, trace execution flows, and explore your code through conversation.</p></div>
          {activeRepo && <div className="heading-actions"><button className="secondary-btn" onClick={clearChat} disabled={!messages.length}><Trash2 size={15}/> Clear chat</button><button className="danger-outline" onClick={() => removeRepo(activeRepo)}><Database size={15}/> Remove index</button></div>}
        </div>
        {error && <div className="error-banner">{error}<button onClick={() => setError("")}>×</button></div>}
        {!activeRepo ? <div className="welcome-card"><div className="welcome-icon"><Github size={27}/></div><h2>Start with a GitHub repository</h2><p>Paste a public GitHub URL in the sidebar to clone, analyze and index its Python codebase.</p><div className="steps"><div><b>01</b><span>Connect repository</span></div><div><b>02</b><span>Build FAISS index</span></div><div><b>03</b><span>Ask questions</span></div></div></div>
        : <div className="chat-area">
          <div className="repo-banner"><div className="repo-banner-icon"><Github size={17}/></div><div className="repo-banner-text"><strong>{activeRepo.repo_url}</strong><span>{activeRepo.status === "ready" ? `${activeRepo.files || "—"} Python files · ${activeRepo.chunks || "—"} code chunks indexed` : activeRepo.message}</span></div><span className={`pill ${activeRepo.status}`}>{activeRepo.status === "ready" ? "INDEX READY" : activeRepo.status.toUpperCase()}</span></div>
          {activeRepo.status === "indexing" && <div className="progress-card"><LoaderCircle className="spin"/><div><strong>Analyzing repository</strong><span>{activeRepo.message || "Preparing repository index…"}</span></div></div>}
          {activeRepo.status === "error" && <div className="error-banner">{activeRepo.message}</div>}
          <div className="messages">
            {messages.length === 0 && activeRepo.status === "ready" && <div className="chat-empty"><div className="bot-orb"><Bot size={25}/></div><h2>Ask anything about this codebase</h2><p>Your conversation is saved automatically for this repository.</p><div className="suggestions">{["Give me an overview of this project","Explain the application architecture","How does the main execution flow work?"].map(q => <button key={q} onClick={() => setQuestion(q)}>{q}<span>↗</span></button>)}</div></div>}
            {messages.map((m, i) => <div className={`message ${m.role}`} key={`${m.created_at || "local"}-${i}`}><div className="avatar">{m.role === "user" ? "YOU" : <Bot size={17}/>}</div><div className="message-body"><div className="message-label">{m.role === "user" ? "YOU" : "GITHUBLENS"} {m.mode && <span>{m.mode} mode</span>}</div><div className="markdown"><ReactMarkdown>{m.content}</ReactMarkdown></div>
              {m.sources?.length > 0 && <details className="sources"><summary>Referenced sources <span>{m.sources.length}</span></summary><div>{m.sources.map((s, j) => <div className="source" key={j}><code>{s.file}{s.lines ? `:${s.lines}` : ""}</code><small>{s.via}</small></div>)}</div></details>}
            </div></div>)}
            {busy && <div className="message assistant"><div className="avatar"><Bot size={17}/></div><div className="message-body"><div className="message-label">GITHUBLENS</div><div className="typing"><i/><i/><i/> Searching code and generating answer</div></div></div>}
            <div ref={bottomRef}/>
          </div>
          <form className="composer" onSubmit={sendQuestion}><textarea value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendQuestion(e); } }} placeholder={activeRepo.status === "ready" ? "Ask a question about the repository…" : "Questions are available after indexing completes"} disabled={activeRepo.status !== "ready" || busy} rows={2}/><button className="send-btn" disabled={!question.trim() || activeRepo.status !== "ready" || busy}><Send size={17}/></button><div className="composer-note">AI can make mistakes. Verify important implementation details in source files.</div></form>
        </div>}
      </section>
    </main>
  </div>;
}
