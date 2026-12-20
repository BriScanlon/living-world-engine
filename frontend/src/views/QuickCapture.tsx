import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, IngestJob } from "../api";
import { navigate } from "../route";
import { Button, cx, ErrorBox, inputCls, Spinner } from "../ui";
import { Review } from "./Ingest";

/** Jot something down from anywhere (＋ New, or Ctrl/⌘+K): a sentence or two is read like a note, and what it would
 * add is shown as the ingest review's checklist to correct before saving to canon. Nothing is written until Save. */
export function QuickCapture({ onClose, onChanged, initial = "", isSession = false }: {
  onClose: () => void; onChanged: () => void; initial?: string; isSession?: boolean;
}) {
  const [text, setText] = useState(initial);
  const [happened, setHappened] = useState(isSession);
  const [job, setJob] = useState<IngestJob | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ written: number } | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { box.current?.focus(); }, []);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  useEffect(() => { // follow the preview until it's read
    if (!job || job.status === "complete" || job.status === "failed") return;
    const t = setTimeout(() => api.job(job.id).then(setJob).catch((e) => setErr((e as Error).message)), 500);
    return () => clearTimeout(t);
  }, [job]);
  const read = async () => {
    setErr(null); setSaved(null);
    try {
      setJob(await api.ingestText({ title: "Quick note.md", text, branch: "main", is_session: happened, in_world_day: null, dry_run: true }));
    } catch (e) { setErr((e as Error).message); }
  };
  const reading = !!job && job.status !== "complete" && job.status !== "failed";
  const rows = job?.results.flatMap((r) => r.preview ?? []) ?? [];
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 p-3 pt-[10vh]" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-label="Quick note" className="w-full max-w-2xl space-y-3 rounded-xl border border-ink-700 bg-ink-950 p-4 shadow-2xl">
        <div className="flex items-center gap-2">
          <h2 className="font-display text-lg text-ink-100">Jot it down</h2>
          <span className="text-xs text-ink-500">Ctrl+K</span>
          <button type="button" className="ml-auto text-ink-400 hover:text-ink-100" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <textarea ref={box} rows={3} className={cx(inputCls, "font-sans")} value={text}
          placeholder="Who or what, in a sentence or two: “Mother Hesk runs a soup kitchen on the Greywater docks and owes the Ashen Guild money.”"
          onChange={(e) => { setText(e.target.value); setJob(null); }}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim()) { e.preventDefault(); read(); } }} />
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2 text-ink-300" title="Dated today in the world, as an event; otherwise it's lore, true all along">
            <input type="checkbox" className="accent-amber-500" checked={happened} onChange={(e) => { setHappened(e.target.checked); setJob(null); }} />
            This just happened
          </label>
          <Button variant={job ? "ghost" : "primary"} className="ml-auto" disabled={!text.trim() || reading} onClick={read}>
            {reading ? <Spinner /> : job ? "Read again" : "Read it"}
          </Button>
        </div>
        <ErrorBox error={err ?? (job?.status === "failed" ? job.error : null)} />
        {job?.status === "complete" && !saved && (rows.length
          ? <Review job={job} onSaved={(r) => { setSaved(r); onChanged(); }} />
          : <p className="text-sm text-ink-400">Nothing new in that. Name who or what it's about, and what they do.</p>)}
        {saved && (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/5 px-3 py-2 text-sm text-emerald-200">
            Saved {saved.written} {saved.written === 1 ? "document" : "documents"} to canon.
            <span className="ml-auto flex gap-2">
              <Button variant="ghost" className="py-0.5" onClick={() => { setText(""); setJob(null); setSaved(null); box.current?.focus(); }}>Another</Button>
              <Button variant="ghost" className="py-0.5" onClick={() => { navigate({ page: "codex", tab: "people" }); onClose(); }}>Open the codex</Button>
            </span>
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
