import { LOOKS, LookId, currentLook, setLook } from "./looks";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, friendly, Health, Me, TrayJob, WROTE_EVENT } from "./api";
import { Button, cx, modelsText, Spinner } from "./ui";
import { navigate } from "./route";
import { Check, CircleAlert, Icon, Monitor, Undo2, X } from "./icons";

const SEEN_KEY = "lwe-jobs-seen";

function loadSeen(): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(SEEN_KEY) ?? "[]")); } catch { return new Set(); }
}

function saveSeen(seen: Set<string>) {
  try { localStorage.setItem(SEEN_KEY, JSON.stringify([...seen].slice(-200))); } catch { /* private window */ }
}

function ago(t: number | null) {
  if (!t) return "";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

/** The header's job tray: paintings, town plans, portraits and forecasts the DM started, wherever they were started,
 * kept by the server (so they survive closing a card or reloading the page). Jobs started on the tabletop itself
 * (`kind: "tabletop"`) are listed too: one job list for both apps (#251). */
export function JobTray({ onOpenPlace, onOpenForecast }: {
  onOpenPlace: (place: string, branch: string) => void;
  onOpenForecast: (branch: string, job: TrayJob) => void;
}) {
  const [jobs, setJobs] = useState<TrayJob[]>([]);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState<Set<string>>(loadSeen);
  const [details, setDetails] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    api.jobs().then((r) => setJobs(r.jobs)).catch(() => undefined);
  }, []);
  const running = jobs.filter((j) => j.status === "running");
  // quick while something runs, slow otherwise; at once after any write (a job may have started)
  useEffect(() => {
    load();
    const t = setInterval(load, running.length ? 3000 : 30000);
    return () => clearInterval(t);
  }, [load, running.length]);
  useEffect(() => {
    const again = () => setTimeout(load, 400);
    window.addEventListener(WROTE_EVENT, again);
    return () => window.removeEventListener(WROTE_EVENT, again);
  }, [load]);
  // close on a click outside, or Esc
  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open]);

  const finished = jobs.filter((j) => j.status !== "running");
  const unseen = finished.filter((j) => !seen.has(j.id));
  const failedUnseen = unseen.filter((j) => j.status === "failed");
  const markSeen = () => {
    const s = new Set(seen);
    finished.forEach((j) => s.add(j.id));
    setSeen(s);
    saveSeen(s);
  };
  const toggle = () => {
    if (open) markSeen();
    setOpen(!open);
  };
  const dismiss = async (j: TrayJob) => {
    setJobs((js) => js.filter((x) => x.id !== j.id));
    await api.dismissJob(j.id).catch(() => undefined);
  };
  const stop = async (j: TrayJob) => {
    setJobs((js) => js.map((x) => x.id === j.id ? { ...x, stop: true, message: "Stopping: the maps in hand will finish" } : x));
    await api.stopJob(j.id).catch(() => undefined);
  };
  const clearFinished = async () => {
    markSeen();
    setJobs((js) => js.filter((x) => x.status === "running" || x.kind === "forecast"));
    await api.dismissJob("finished").catch(() => undefined);
  };

  if (!jobs.length) return null;
  const label = running.length
    ? <><Spinner className="h-3 w-3" /> {running.length} running</>
    : failedUnseen.length
      ? <><span aria-hidden className="h-2 w-2 rounded-full bg-rose-400" /> {failedUnseen.length} failed</>
      : unseen.length
        ? <><span aria-hidden className="h-2 w-2 rounded-full bg-emerald-400" /> {unseen.length} done</>
        : <>Jobs</>;

  return (
    <div ref={box} className="relative">
      <button type="button" onClick={toggle} aria-expanded={open} aria-haspopup="dialog"
        title="Paintings, town plans, portraits and forecasts you started, here or on your tabletop"
        className={cx("flex items-center gap-1.5 rounded-md px-2 py-1 text-xs ring-1",
          running.length ? "text-ember-300 ring-ember-500/50" : failedUnseen.length ? "text-rose-300 ring-rose-500/50"
            : unseen.length ? "text-emerald-300 ring-emerald-500/50" : "text-ink-300 ring-ink-700 hover:text-ink-100")}>
        {label}
      </button>
      {open && (
        <div role="dialog" aria-label="Jobs"
          className="absolute right-0 top-full z-40 mt-2 w-[min(24rem,calc(100vw-1.5rem))] rounded-xl border border-ink-700 bg-ink-900 p-2 shadow-2xl shadow-black/60">
          <div className="flex items-center justify-between px-2 pb-1.5 pt-0.5">
            <span className="text-xs font-medium uppercase tracking-wide text-ink-400">Jobs</span>
            {finished.some((j) => j.kind !== "forecast") && (
              <button type="button" className="text-xs text-ink-400 hover:text-ink-100" onClick={clearFinished}>Clear finished</button>
            )}
          </div>
          <ul className="max-h-[60vh] space-y-1 overflow-y-auto">
            {jobs.map((j) => (
              <li key={j.id} className="rounded-lg px-2 py-1.5 hover:bg-ink-800/60">
                <div className="flex items-start gap-2">
                  <span className="mt-0.5 w-4 shrink-0 text-center text-xs" aria-label={j.status}>
                    {j.status === "running" ? <Spinner className="h-3 w-3" /> : j.status === "done"
                      ? <Icon of={Check} className="text-emerald-400" label="Done" /> : <Icon of={CircleAlert} className="text-rose-400" label="Failed" />}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm text-ink-100">{j.title}</div>
                    <div className="text-xs text-ink-400">
                      {j.status === "failed"
                        ? <span className="text-rose-300">{friendly(j.error ?? "It failed.")}</span>
                        : j.message ?? (j.status === "done" ? "Done" : "Working…")}
                      {" · "}{ago(j.finished_at ?? j.started_at)}
                      {j.branch !== "main" && j.kind !== "forecast" && <> · on forecast {j.branch.replace(/^forecast\//, "")}</>}
                      {j.kind === "tabletop" && <> · on your tabletop</>}
                    </div>
                    {j.status === "running" && j.progress != null && (
                      <div className="mt-1 h-1 overflow-hidden rounded-full bg-ink-800">
                        <div className="h-full bg-ember-400" style={{ width: `${Math.round(j.progress * 100)}%` }} />
                      </div>
                    )}
                    {j.status === "failed" && j.error && friendly(j.error) !== j.error && (
                      <button type="button" className="text-[11px] text-ink-400 underline-offset-2 hover:underline"
                        onClick={() => setDetails(details === j.id ? null : j.id)}>
                        {details === j.id ? "Hide details" : "Details"}
                      </button>
                    )}
                    {details === j.id && <pre className="mt-1 whitespace-pre-wrap break-words text-[11px] text-ink-400">{j.error}</pre>}
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    {j.kind === "forecast" ? (
                      <Button variant="ghost" className="px-2 py-0.5 text-xs" onClick={() => { setOpen(false); markSeen(); onOpenForecast(j.branch, j); }}>
                        {j.status === "done" ? "Briefing" : "Open"}
                      </Button>
                    ) : j.place && j.status === "done" ? (
                      <Button variant="ghost" className="px-2 py-0.5 text-xs" onClick={() => { setOpen(false); markSeen(); onOpenPlace(j.place!, j.branch); }}>
                        Open
                      </Button>
                    ) : null}
                    {j.status === "running" && j.stoppable && (
                      <Button variant="ghost" className="px-2 py-0.5 text-xs" disabled={j.stop}
                        title="The maps being made finish; no more are started" onClick={() => stop(j)}>
                        {j.stop ? "Stopping…" : "Stop"}
                      </Button>
                    )}
                    {j.status !== "running" && j.kind !== "forecast" && j.kind !== "world" && (
                      <button type="button" aria-label={`Remove ${j.title} from the list`} title="Remove from the list"
                        className="rounded px-1 text-ink-500 hover:text-ink-100" onClick={() => dismiss(j)}><Icon of={X} /></button>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** The engine's health, out of the way: a dot that turns red when the database or the engine is down. */
export function StatusMenu({ health, me }: { health: Health | null; me: Me | null }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open]);
  const down = !health || !health.terminusdb.ok;
  const rows: [string, string][] = health ? [
    ["Engine", "running"],
    ["World database", health.terminusdb.ok ? `TerminusDB ${health.terminusdb.version ?? ""}` : `down: ${health.terminusdb.error ?? "not answering"}`],
    ["AI model", health.mock_llm ? "AI off (mock mode): fixed stand-ins, no model" : modelsText(health.llm_model, health.llm_models)],
    ["Tabletop", health.vtt_public_url ?? "not linked"],
    ["Notes from documents", health.docling ? "on" : "off"],
    ["Notes from audio", health.whisper ? "on" : "off"],
  ] : [["Engine", "not answering"]];
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="dialog"
        aria-label={down ? "Status: something is down" : "Status: all running"}
        title={down ? "Something is down" : "Status"}
        className={cx("flex items-center gap-1.5 rounded-md px-2 py-1 text-xs",
          down ? "text-rose-300 ring-1 ring-rose-500/50" : "text-ink-300 hover:bg-ink-800 hover:text-ink-100")}>
        <span aria-hidden className={cx("h-2 w-2 rounded-full", down ? "bg-rose-400" : "bg-emerald-400")} />
        {down ? (health ? "Database down" : "Engine unreachable") : me?.multi_user ? me.display : "Status"}
      </button>
      {open && (
        <div role="dialog" aria-label="Status"
          className="absolute right-0 top-full z-40 mt-2 w-[min(22rem,calc(100vw-1.5rem))] rounded-xl border border-ink-700 bg-ink-900 p-3 text-xs shadow-2xl shadow-black/60">
          {me?.multi_user && <div className="mb-2 text-sm text-ink-100">Signed in as {me.display}{me.admin ? " (admin)" : ""}</div>}
          <button type="button" onClick={() => { setOpen(false); navigate({ page: "history" }); }}
            className="mb-2 w-full rounded-md px-2 py-1.5 text-left text-ink-200 ring-1 ring-ink-700 hover:bg-ink-800">
            <Icon of={Undo2} /> Canon history and undo…
          </button>
          {me?.admin && (
            <button type="button" onClick={() => { setOpen(false); navigate({ page: "machines" }); }}
              className="mb-2 w-full rounded-md px-2 py-1.5 text-left text-ink-200 ring-1 ring-ink-700 hover:bg-ink-800">
              <Icon of={Monitor} /> Helper machines…
            </button>
          )}
          <LookPicker />
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            {rows.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-ink-400">{k}</dt>
                <dd className="break-words text-ink-200">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </div>
  );
}

/** The Look setting: the app's colours and fonts, kept in this browser. */
function LookPicker() {
  const [look, pick] = useState<LookId>(currentLook);
  return (
    <fieldset className="mb-3 rounded-md p-2 ring-1 ring-ink-700">
      <legend className="px-1 text-ink-400">Look</legend>
      <div className="grid grid-cols-1 gap-1">
        {LOOKS.map((l) => (
          <label key={l.id} className={cx("flex cursor-pointer items-baseline gap-2 rounded px-1.5 py-1 hover:bg-ink-800",
            look === l.id && "bg-ink-800")}>
            <input type="radio" name="lwe-look" value={l.id} checked={look === l.id} className="accent-ember-500"
              onChange={() => { pick(l.id); setLook(l.id); }} />
            <span className="text-ink-100">{l.name}</span>
            <span className="text-ink-400">{l.hint}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
