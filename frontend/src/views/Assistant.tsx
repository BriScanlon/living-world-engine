import { useEffect, useRef, useState } from "react";
import type { AssistantProposal } from "../api";
import { api, ApiError, Conversation } from "../api";
import { AiBadge, Button, cx, ErrorBox, inputCls, Spinner } from "../ui";
import { CardLink } from "./cardParts";
import { Check, ChevronDown, ChevronUp, Icon, X } from "../icons";

const KEY = (world: string) => `lwe-assistant:${world}`;
export const DRAFT = "lwe-assistant-draft";
// a phone or tablet: no Enter-to-send (Enter is a new line; the Send button sends), no keyboard popping up unasked
const touch = () => window.matchMedia?.("(pointer: coarse)").matches ?? false;
const wide = () => window.matchMedia?.("(min-width: 1024px)").matches ?? true; // Tailwind lg: two columns

/** The DM assistant's page (#/assistant): a chat about the open world. It answers questions from the world and
 * proposes changes, which wait in the column beside the chat until the DM ticks and saves them (one [dm] commit each,
 * so the cards' Undo takes them back). The conversation is remembered for this browser tab and world. */
export function Assistant({ world, writable, onChanged }: { world: string; writable: boolean; onChanged: () => void }) {
  const [c, setC] = useState<Conversation | null>(null);
  // a question handed over from the Session page's Ask ("Ask the assistant")
  const [text, setText] = useState(() => { const t = sessionStorage.getItem(DRAFT) ?? ""; sessionStorage.removeItem(DRAFT); return t; });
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
      if (!touch()) box.current?.focus();
    } catch (e) { setErr((e as Error).message); }
  };
  useEffect(() => { // pick the chat up again, or start one
    if (!writable) return;
    const id = sessionStorage.getItem(KEY(world));
    if (!id) { fresh(); return; }
    api.assistant(id).then(setC).catch(() => fresh());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [world, writable]);
  useEffect(() => { if (!touch()) box.current?.focus(); }, []);
  const [showChanges, setShowChanges] = useState(false); // phones: the proposed changes, opened over the composer
  useEffect(() => { // follow it while it thinks
    if (c?.status !== "thinking") return;
    const t = setTimeout(() => api.assistant(c.id).then(setC).catch((e) => setErr((e as Error).message)), 1000);
    return () => clearTimeout(t);
  }, [c]);
  useEffect(() => { // new proposals start ticked (and, on a phone, show themselves)
    if (!c) return;
    // worked out here, not in the state updater: React may run an updater twice
    const unseen = c.proposals.filter((p) => p.status === "proposed" && !seen.current.has(p.n)).map((p) => p.n);
    c.proposals.forEach((p) => seen.current.add(p.n));
    setTicked((old) => {
      const next = new Set([...old].filter((n) => c.proposals.some((p) => p.n === n && p.status === "proposed")));
      unseen.forEach((n) => next.add(n));
      return next;
    });
    if (unseen.length && c.status !== "thinking") setShowChanges(true);
    // the newest message in view: the chat box scrolls on a wide screen, the page on a phone
    if (wide()) {
      const s = scroller.current;
      if (s) s.scrollTop = s.scrollHeight;
    } else {
      requestAnimationFrame(() => window.scrollTo({ top: document.documentElement.scrollHeight }));
    }
  }, [c]);
  const send = async () => {
    if (!c || !text.trim() || c.status === "thinking") return;
    setErr(null);
    try {
      setC(await api.assistantSend(c.id, text.trim()));
      setText("");
      if (box.current) box.current.style.height = "auto"; // the box grew with what was typed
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
      else setShowChanges(false);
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
  const changes = (
    <Proposals open={open} done={done} ticked={ticked} thinking={thinking} saving={saving} stale={stale}
      onTick={(n, on) => setTicked((t) => { const x = new Set(t); if (on) x.add(n); else x.delete(n); return x; })}
      onSave={save} />
  );
  return (
    // A phone: one column; the page scrolls and the composer stays at the bottom of the screen, with the proposed
    // changes opening above it. Wide: the chat and the changes side by side, each scrolling in its own box.
    <div className="-mx-3 -mb-4 sm:mx-0 sm:mb-0 lg:grid lg:h-[calc(100vh-8.5rem)] lg:grid-cols-[minmax(0,1fr)_22rem] lg:gap-4">
      <section aria-label="Chat" className="flex min-h-[calc(100dvh-9rem)] flex-col lg:min-h-0 lg:rounded-xl lg:border lg:border-ink-800 lg:bg-ink-950/40">
        <div className="flex items-center gap-2 border-b border-ink-800 px-3 py-2 sm:px-4 sm:py-3">
          <h1 className="font-display text-lg text-ink-100 sm:text-xl">Assistant</h1>
          <span className="hidden text-xs text-ink-500 sm:inline">Ask about your world, or say what to change. Changes are made on today.</span>
          <Button variant="ghost" className="ml-auto py-1 text-xs" disabled={thinking} onClick={fresh}>New chat</Button>
        </div>
        <div ref={scroller} className="flex-1 space-y-3 px-3 py-3 text-[15px] sm:px-4 sm:py-4 sm:text-sm lg:overflow-y-auto">
          {!c?.messages.length && (
            <div className="space-y-2 text-ink-400">
              <p>Ask about your world, or say what to change: changes wait for you to tick and save them. For example:</p>
              <ul className="space-y-1.5">
                {["What does Sela Marrow want, and who does she trust?",
                  "Add a smithy in Greywater run by a dwarf called Dorn.",
                  "Hollis now hates the Ashen Guild, and knows of their hideout."].map((x) => (
                  <li key={x}>
                    <button type="button" onClick={() => { setText(x); box.current?.focus(); }}
                      className="w-full rounded-lg px-3 py-2 text-left text-ink-300 ring-1 ring-ink-800 hover:bg-ink-900 active:bg-ink-900">
                      {x}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {c?.messages.map((m, i) => (
            <div key={i} className={cx("flex flex-col", m.role === "dm" ? "items-end" : "items-start")}>
              <div className={cx("max-w-[92%] whitespace-pre-wrap break-words rounded-2xl px-3 py-2 sm:max-w-[85%] sm:rounded-lg",
                m.role === "dm" ? "bg-ember-500/15 text-ink-100 ring-1 ring-ember-500/30" : "bg-ink-900 text-ink-200 ring-1 ring-ink-800")}>
                {m.text}
              </div>
              {!!m.steps?.length && (
                <ul className="mt-1 max-w-[92%] space-y-0.5 break-words text-xs text-ink-500 sm:max-w-[85%]">
                  {m.steps.map((s, j) => (
                    <li key={j} title={s.error} className={s.ok ? "" : "text-red-300/80"}>
                      {s.ok ? "·" : <Icon of={X} className="text-rose-300" label="Failed" />} {s.what}{s.error ? `: ${s.error}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
          {thinking && <div className="flex items-center gap-2 text-ink-400"><Spinner /> Thinking…</div>}
          <ErrorBox error={err ?? (c?.status === "error" ? `The assistant stopped: ${c.error}` : null)} />
        </div>

        <div className="sticky bottom-0 z-10 border-t border-ink-800 bg-ink-950/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:static lg:bg-transparent lg:pb-0 lg:backdrop-blur-none">
          {(open.length > 0 || done.length > 0) && (
            <div className="lg:hidden">
              <button type="button" onClick={() => setShowChanges((s) => !s)} aria-expanded={showChanges}
                className={cx("flex w-full items-center gap-2 px-3 py-2.5 text-left text-sm",
                  open.length ? "text-ember-300" : "text-ink-400")}>
                <span className="font-medium">
                  {open.length ? `${open.length} proposed ${open.length === 1 ? "change" : "changes"}` : "Changes"}
                </span>
                {!!open.length && <span className="text-xs text-ink-500">{ticked.size} ticked</span>}
                <span className="ml-auto text-ink-500"><Icon of={showChanges ? ChevronDown : ChevronUp} /></span>
              </button>
              {showChanges && <div className="max-h-[55dvh] overflow-y-auto border-t border-ink-800">{changes}</div>}
            </div>
          )}
          <div className="flex items-end gap-2 p-2 sm:p-3">
            <textarea ref={box} rows={touch() ? 1 : 2} className={cx(inputCls, "max-h-40 min-h-[2.75rem] flex-1 resize-none font-sans text-base sm:text-sm")}
              value={text} disabled={!c} enterKeyHint={touch() ? "enter" : "send"}
              placeholder={thinking ? "Thinking…" : touch() ? "Ask, or say what to change" : "Ask, or say what to change (Enter to send, Shift+Enter for a new line)"}
              onChange={(e) => { setText(e.target.value); e.target.style.height = "auto"; e.target.style.height = `${e.target.scrollHeight}px`; }}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !touch()) { e.preventDefault(); send(); } }} />
            <Button variant="primary" className="h-11 shrink-0 px-4" disabled={!c || thinking || !text.trim()} onClick={send} title="Send">
              {thinking ? <Spinner /> : "Send"}
            </Button>
          </div>
        </div>
      </section>

      <aside aria-label="Proposed changes" className="hidden flex-col rounded-xl border border-ink-800 bg-ink-950/40 lg:flex lg:min-h-0">
        <div className="border-b border-ink-800 px-4 py-3 text-sm font-medium text-ink-200">Proposed changes</div>
        {!open.length && !done.length
          ? <p className="px-4 py-3 text-sm text-ink-500">Nothing yet. Changes the assistant proposes wait here until you tick and save them.</p>
          : <div className="flex min-h-0 flex-1 flex-col">{changes}</div>}
      </aside>
    </div>
  );
}

/** Links to the cards of what a change touches (on canon: the assistant works on main). */
function Refs({ p }: { p: AssistantProposal }) {
  if (!p.refs?.length) return null;
  return (
    <span className="mt-0.5 block text-xs text-ink-400">
      {p.refs.map((r, i) => <span key={r.id}>{i > 0 && " · "}<CardLink id={r.id} name={r.name} /></span>)}
    </span>
  );
}

/** The proposed changes: tick boxes for the open ones, what became of the rest, and Save. Shared by the wide
 * column and the phone's sheet. */
function Proposals({ open, done, ticked, thinking, saving, stale, onTick, onSave }: {
  open: AssistantProposal[]; done: AssistantProposal[]; ticked: Set<number>; thinking: boolean; saving: boolean;
  stale: boolean; onTick: (n: number, on: boolean) => void; onSave: (force?: boolean) => void;
}) {
  return (
    <>
      <div className="flex-1 space-y-1 overflow-y-auto px-2 py-2 text-[15px] sm:text-sm lg:px-4 lg:py-3">
        {open.map((p) => (
          <label key={p.n} className="flex cursor-pointer items-start gap-3 rounded-lg px-2 py-2 text-ink-200 active:bg-ink-900 lg:px-0 lg:py-1">
            <input type="checkbox" className="mt-0.5 h-5 w-5 shrink-0 accent-amber-500 lg:h-4 lg:w-4" checked={ticked.has(p.n)} disabled={thinking}
              onChange={(e) => onTick(p.n, e.target.checked)} />
            <span className="break-words"><AiBadge className="mr-1.5 align-[1px] text-[10px]" />{p.summary}<Refs p={p} /></span>
          </label>
        ))}
        {done.map((p) => (
          <div key={p.n} className={cx("flex gap-2 px-2 py-1 text-xs lg:px-0", p.status === "failed" ? "text-red-300/80" : "text-ink-500")} title={p.error}>
            <span className="shrink-0">{{ saved: <><Icon of={Check} /> saved</>, skipped: "– dropped", failed: <><Icon of={X} /> failed</>, proposed: "" }[p.status]}</span>
            <span className={cx("break-words", p.status === "skipped" && "line-through")}>{p.summary}{p.error ? `: ${p.error}` : ""}{p.status === "saved" && <Refs p={p} />}</span>
          </div>
        ))}
      </div>
      {open.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-t border-ink-800 px-3 py-2.5 lg:px-4 lg:py-3">
          {stale ? (
            <>
              <span className="text-xs text-amber-300">The world changed since this chat began.</span>
              <Button variant="primary" className="ml-auto h-10 lg:h-auto lg:py-0.5" disabled={saving} onClick={() => onSave(true)}>Save anyway</Button>
            </>
          ) : (
            <>
              <span className="text-xs text-ink-500">Unticked ones are dropped.</span>
              <Button variant="primary" className="ml-auto h-10 lg:h-auto lg:py-0.5" disabled={saving || thinking || !ticked.size} onClick={() => onSave()}>
                {saving ? <Spinner /> : `Save ${ticked.size} ${ticked.size === 1 ? "change" : "changes"}`}
              </Button>
            </>
          )}
        </div>
      )}
    </>
  );
}
