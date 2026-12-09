import { useEffect, useState } from "react";

type Suggestion = {
  decision_id: number; queue: string | null; urgency: string; summary: string;
  confidence: number; needs_human: number | boolean; reason: string;
};
type InboxItem = { id: number; text: string; received_at: number; queue: string | null; urgency: string | null; confidence: number | null };
type Opened = { id: number; text: string; mode: "manual" | "assisted"; open_token: number; suggestion?: Suggestion };
type ModeStats = { n: number; median_s: number | null; mean_s: number | null; queue_accuracy_vs_gold: number | null; suggestion_accept_rate: number | null };
type TimeStudy = { manual: ModeStats; assisted: ModeStats; median_time_saved_pct: number | null };

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "content-type": "application/json" }, ...init });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

const fmt = (x: number | null, d = 1) => (x === null || x === undefined ? "n/a" : x.toFixed(d));

export default function App() {
  const [tab, setTab] = useState<"inbox" | "intake" | "study" | "feedback">("inbox");
  const [queues, setQueues] = useState<Record<string, string>>({});
  const [reviewer, setReviewer] = useState(localStorage.getItem("reviewer") ?? "");
  const [mode, setMode] = useState<"manual" | "assisted">("assisted");
  const [err, setErr] = useState("");

  useEffect(() => { api<{ queues: Record<string, string> }>("/api/queues").then((d) => setQueues(d.queues)).catch((e) => setErr(String(e))); }, []);
  useEffect(() => { localStorage.setItem("reviewer", reviewer); }, [reviewer]);

  return (
    <div className="wrap">
      <header>
        <h1>Intake Triage</h1>
        <nav>
          {(["inbox", "intake", "study", "feedback"] as const).map((t) => (
            <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t}</button>
          ))}
        </nav>
        <div className="who">
          <input placeholder="your name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
          <select value={mode} onChange={(e) => setMode(e.target.value as "manual" | "assisted")} title="time-study arm">
            <option value="assisted">assisted (show suggestion)</option>
            <option value="manual">manual baseline (no suggestion)</option>
          </select>
        </div>
      </header>
      {err && <p className="err">{err}</p>}
      {tab === "inbox" && <Inbox queues={queues} reviewer={reviewer} mode={mode} onErr={setErr} />}
      {tab === "intake" && <Intake onErr={setErr} />}
      {tab === "study" && <Study />}
      {tab === "feedback" && <Feedback onErr={setErr} />}
    </div>
  );
}

function Inbox({ queues, reviewer, mode, onErr }: { queues: Record<string, string>; reviewer: string; mode: "manual" | "assisted"; onErr: (s: string) => void }) {
  const [items, setItems] = useState<InboxItem[]>([]);
  const [open, setOpen] = useState<Opened | null>(null);
  const [q, setQ] = useState("");
  const [u, setU] = useState("normal");
  const [note, setNote] = useState("");
  const load = () => api<{ items: InboxItem[] }>("/api/inbox").then((d) => setItems(d.items)).catch((e) => onErr(String(e)));
  useEffect(() => { load(); }, []);

  const openItem = async (id: number) => {
    const o = await api<Opened>(`/api/messages/${id}?mode=${mode}`);
    setOpen(o);
    setQ(o.suggestion?.queue ?? "");
    setU(o.suggestion?.urgency ?? "normal");
    setNote("");
  };
  const submit = async () => {
    if (!open || !q || !reviewer) { onErr("pick a queue and enter your name"); return; }
    await api("/api/reviews", { method: "POST", body: JSON.stringify({
      message_id: open.id, reviewer, mode: open.mode, final_queue: q, final_urgency: u, note,
      open_token: open.open_token, decision_id: open.suggestion?.decision_id ?? null }) });
    if (note && open.suggestion && (q !== open.suggestion.queue || u !== open.suggestion.urgency)) {
      await api("/api/feedback", { method: "POST", body: JSON.stringify({ kind: "model_failure", note, message_id: open.id }) });
    }
    setOpen(null); onErr(""); load();
  };

  return (
    <div className="cols">
      <ul className="list">
        {items.length === 0 && <li className="muted">inbox empty</li>}
        {items.map((i) => (
          <li key={i.id} onClick={() => openItem(i.id).catch((e) => onErr(String(e)))} className={open?.id === i.id ? "sel" : ""}>
            {mode === "assisted" && i.urgency === "urgent" && <span className="tag urgent">urgent</span>}
            <span className="txt">{i.text.slice(0, 90)}</span>
          </li>
        ))}
      </ul>
      <section className="panel">
        {!open ? <p className="muted">Open a message. The timer starts when it opens and stops on submit.</p> : (
          <>
            <p className="msg">{open.text}</p>
            {open.suggestion && (
              <div className={"sugg" + (open.suggestion.needs_human ? " warn" : "")}>
                suggested: <b>{open.suggestion.queue ?? "none"}</b> / {open.suggestion.urgency} · confidence {fmt(open.suggestion.confidence, 2)}
                {open.suggestion.summary && <div className="muted">{open.suggestion.summary}</div>}
                {open.suggestion.reason && <div className="muted">{open.suggestion.reason}</div>}
              </div>
            )}
            <label>queue
              <select value={q} onChange={(e) => setQ(e.target.value)}>
                <option value="">-- choose --</option>
                {Object.entries(queues).map(([k, v]) => <option key={k} value={k} title={v}>{k}</option>)}
              </select>
            </label>
            <label>urgency
              <select value={u} onChange={(e) => setU(e.target.value)}><option>normal</option><option>urgent</option></select>
            </label>
            <label>note (why you overrode the suggestion; logged as model feedback)
              <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} />
            </label>
            <button className="primary" onClick={() => submit().catch((e) => onErr(String(e)))}>submit ({open.mode})</button>
          </>
        )}
      </section>
    </div>
  );
}

function Intake({ onErr }: { onErr: (s: string) => void }) {
  const [text, setText] = useState("");
  const [last, setLast] = useState<string>("");
  const send = async () => {
    const r = await api<{ message_id: number; decision: Suggestion }>("/api/messages", { method: "POST", body: JSON.stringify({ text }) });
    setLast(`#${r.message_id} -> ${r.decision.queue ?? "needs human"} / ${r.decision.urgency}`);
    setText("");
  };
  return (
    <section className="panel">
      <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste an incoming customer message" />
      <button className="primary" disabled={!text.trim()} onClick={() => send().catch((e) => onErr(String(e)))}>add to inbox</button>
      {last && <p className="muted">{last}</p>}
    </section>
  );
}

function Study() {
  const [s, setS] = useState<TimeStudy | null>(null);
  useEffect(() => { api<TimeStudy>("/api/time-study").then(setS); }, []);
  if (!s) return <p className="muted">loading</p>;
  return (
    <section className="panel">
      <table>
        <thead><tr><th>arm</th><th>reviews</th><th>median s</th><th>mean s</th><th>accuracy vs gold</th><th>accepted suggestion</th></tr></thead>
        <tbody>
          {(["manual", "assisted"] as const).map((m) => (
            <tr key={m}><td>{m}</td><td>{s[m].n}</td><td>{fmt(s[m].median_s)}</td><td>{fmt(s[m].mean_s)}</td>
              <td>{fmt(s[m].queue_accuracy_vs_gold, 3)}</td><td>{fmt(s[m].suggestion_accept_rate, 3)}</td></tr>
          ))}
        </tbody>
      </table>
      <p>median time saved: <b>{s.median_time_saved_pct === null ? "not measured yet" : `${s.median_time_saved_pct.toFixed(1)}%`}</b></p>
      <p className="muted">Follow playbook/measurement-protocol.md: same reviewers, alternating arms, at least 30 reviews per arm.</p>
    </section>
  );
}

function Feedback({ onErr }: { onErr: (s: string) => void }) {
  const [items, setItems] = useState<{ id: number; kind: string; note: string; message_id: number | null }[]>([]);
  const [note, setNote] = useState("");
  const [kind, setKind] = useState("user_feedback");
  const load = () => api<{ items: typeof items }>("/api/feedback").then((d) => setItems(d.items));
  useEffect(() => { load(); }, []);
  const send = async () => { await api("/api/feedback", { method: "POST", body: JSON.stringify({ kind, note }) }); setNote(""); load(); };
  return (
    <section className="panel">
      <select value={kind} onChange={(e) => setKind(e.target.value)}>
        <option value="user_feedback">user feedback</option><option value="workflow_gap">workflow gap</option><option value="model_failure">model failure</option>
      </select>
      <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
      <button className="primary" disabled={!note.trim()} onClick={() => send().catch((e) => onErr(String(e)))}>log</button>
      <ul className="list">{items.map((f) => <li key={f.id}><span className="tag">{f.kind}</span> {f.note}{f.message_id ? ` (#${f.message_id})` : ""}</li>)}</ul>
    </section>
  );
}
