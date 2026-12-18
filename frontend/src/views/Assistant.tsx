import { useEffect, useRef, useState } from "react";
import { api, ApiError, Conversation } from "../api";
import { Button, cx, ErrorBox, inputCls, Spinner } from "../ui";

const KEY = (world: string) => `lwe-assistant:${world}`;

/** The DM assistant's page (#/assistant): a chat about the open world. It answers questions from the world and
 * proposes changes, which wait in the column beside the chat until the DM ticks and saves them (one [dm] commit each,
 * so the cards' Undo takes them back). The conversation is remembered for this browser tab and world. */
export function Assistant({ world, writable, onChanged }: { world: string; writable: boolean; onChanged: () => void }) {
  const [c, setC] = useState<Conversation | null>(null);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [saving, setSaving] = useState(false);
  const [stale, setStale] = useState(false); // canon changed since the chat began: offer to save anyway
  const box = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const seen = useRef<Set<number>>(new Set()); // proposals already shown (only new ones start ticked)

  const fresh = async () => {
    setErr(null); setStale(false);
    try {
      const n = await api.assistantStart();
      sessionStorage.setItem(KEY(world), n.id);
      setC(n); setTicked(new Set()); seen.current = new Set();
      box.current?.focus();
    } catch (e) { setErr((e as Error).message); }
  };
  useEffect(() => { // pick the chat up again, or start one
    if (!writable) return;
    const id = sessionStorage.getItem(KEY(world));
    if (!id) { fresh(); return; }
    api.assistant(id).then(setC).catch(() => fresh());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [world, writable]);
  useEffect(() => { box.current?.focus(); }, []);
  useEffect(() => { // follow it while it thinks
    if (c?.status !== "thinking") return;
    const t = setTimeout(() => api.assistant(c.id).then(setC).catch((e) => setErr((e as Error).message)), 1000);
    return () => clearTimeout(t);
  }, [c]);
  useEffect(() => { // new proposals start ticked
    if (!c) return;
    setTicked((old) => {
      const next = new Set([...old].filter((n) => c.proposals.some((p) => p.n === n && p.status === "proposed")));
      for (const p of c.proposals) if (p.status === "proposed" && !seen.current.has(p.n)) next.add(p.n);
      c.proposals.forEach((p) => seen.current.add(p.n));
      return next;
    });
    const s = scroller.current; // the newest message in view (the chat scrolls, not the page)
    if (s) s.scrollTop = s.scrollHeight;
  }, [c]);
  const send = async () => {
    if (!c || !text.trim()) return;
    setErr(null);
    try {
      setC(await api.assistantSend(c.id, text.trim()));
      setText("");
    } catch (e) { setErr((e as Error).message); }
  };
  const save = async (force = false) => {
    if (!c) return;
    setSaving(true); setErr(null);
    try {
      const out = await api.assistantSave(c.id, [...ticked], force);
      setC(out.conversation); setStale(false);
      if (out.saved.length) onChanged();
      if (out.failed) setErr(`Change ${out.failed.n} couldn't be made: ${out.failed.error}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && /changed/.test(e.details)) setStale(true);
      else setErr((e as Error).message);
    } finally { setSaving(false); }
  };

  const thinking = c?.status === "thinking";
  const open = c?.proposals.filter((p) => p.status === "proposed") ?? [];
  const done = c?.proposals.filter((p) => p.status !== "proposed") ?? [];
  if (!writable) {
    return <p className="text-sm text-ink-400">The assistant works on worlds you can change: make your own copy of this one first.</p>;
  }
  return (
    <div className="grid gap-4 lg:h-[calc(100vh-8.5rem)] lg:grid-cols-[minmax(0,1fr)_22rem]">
      <section aria-label="Chat" className="flex min-h-[60vh] flex-col rounded-xl border border-ink-800 bg-ink-950/40 lg:min-h-0">
        <div className="flex items-center gap-2 border-b border-ink-800 px-4 py-3">
          <h1 className="font-display text-xl text-ink-100">Assistant</h1>
          <span className="text-xs text-ink-500">Ask about your world, or say what to change. Changes are made on today.</span>
          <Button variant="ghost" className="ml-auto py-0.5 text-xs" disabled={thinking} onClick={fresh}>New chat</Button>
        </div>
        <div ref={scroller} className="flex-1 space-y-3 overflow-y-auto px-4 py-4 text-sm">
          {!c?.messages.length && (
            <div className="space-y-2 text-ink-400">
              <p>For example:</p>
              <ul className="list-disc space-y-1 pl-5 text-ink-500">
                <li>What does Sela Marrow want, and who does she trust?</li>
                <li>Add a smithy in Greywater run by a dwarf called Dorn.</li>
                <li>Hollis now hates the Ashen Guild, and knows of their hideout.</li>
              </ul>
            </div>
          )}
          {c?.messages.map((m, i) => (
            <div key={i} className={cx("flex flex-col", m.role === "dm" ? "items-end" : "items-start")}>
              <div className={cx("max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2",
                m.role === "dm" ? "bg-ember-500/15 text-ink-100 ring-1 ring-ember-500/30" : "bg-ink-900 text-ink-200 ring-1 ring-ink-800")}>
                {m.text}
              </div>
              {!!m.steps?.length && (
                <ul className="mt-1 max-w-[85%] space-y-0.5 text-xs text-ink-500">
                  {m.steps.map((s, j) => (
                    <li key={j} title={s.error} className={s.ok ? "" : "text-red-300/80"}>
                      {s.ok ? "·" : "✗"} {s.what}{s.error ? `: ${s.error}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
          {thinking && <div className="flex items-center gap-2 text-ink-400"><Spinner /> Thinking…</div>}
          <ErrorBox error={err ?? (c?.status === "error" ? `The assistant stopped: ${c.error}` : null)} />
        </div>
        <div className="border-t border-ink-800 p-3">
          <textarea ref={box} rows={2} className={cx(inputCls, "font-sans")} value={text} disabled={!c}
            placeholder={thinking ? "Thinking…" : "Ask, or say what to change (Enter to send, Shift+Enter for a new line)"}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !thinking) { e.preventDefault(); send(); } }} />
        </div>
      </section>

      <aside aria-label="Proposed changes" className="flex flex-col rounded-xl border border-ink-800 bg-ink-950/40 lg:min-h-0">
        <div className="border-b border-ink-800 px-4 py-3 text-sm font-medium text-ink-200">Proposed changes</div>
        <div className="flex-1 space-y-2 overflow-y-auto px-4 py-3 text-sm">
          {!open.length && !done.length && (
            <p className="text-ink-500">Nothing yet. Changes the assistant proposes wait here until you tick and save them.</p>
          )}
          {open.map((p) => (
            <label key={p.n} className="flex items-start gap-2 text-ink-200">
              <input type="checkbox" className="mt-1 accent-amber-500" checked={ticked.has(p.n)} disabled={thinking}
                onChange={(e) => setTicked((t) => { const n = new Set(t); if (e.target.checked) n.add(p.n); else n.delete(p.n); return n; })} />
              <span>{p.summary}</span>
            </label>
          ))}
          {done.map((p) => (
            <div key={p.n} className={cx("flex gap-2 text-xs", p.status === "failed" ? "text-red-300/80" : "text-ink-500")} title={p.error}>
              <span className="shrink-0">{{ saved: "✓ saved", skipped: "– dropped", failed: "✗ failed", proposed: "" }[p.status]}</span>
              <span className={p.status === "skipped" ? "line-through" : ""}>{p.summary}{p.error ? `: ${p.error}` : ""}</span>
            </div>
          ))}
        </div>
        {open.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-t border-ink-800 px-4 py-3">
            {stale ? (
              <>
                <span className="text-xs text-amber-300">The world changed since this chat began.</span>
                <Button variant="primary" className="ml-auto py-0.5" disabled={saving} onClick={() => save(true)}>Save anyway</Button>
              </>
            ) : (
              <>
                <span className="text-xs text-ink-500">Unticked ones are dropped.</span>
                <Button variant="primary" className="ml-auto py-0.5" disabled={saving || thinking || !ticked.size} onClick={() => save()}>
                  {saving ? <Spinner /> : `Save ${ticked.size} ${ticked.size === 1 ? "change" : "changes"}`}
                </Button>
              </>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}
