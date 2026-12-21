import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Day } from "../calendar";
import { api, ApiError, Branch, Briefing as BriefingT, EventBrief, PlaceRef } from "../api";
import { navigate } from "../route";
import { CardLink } from "./cardParts";
import {
  AiBadge,
  accuracyTone, Badge, Button, Card, Clock, cx, Empty, ErrorBox, inputCls, signed, Spinner, TrustBar, visibilityTone,
} from "../ui";
import { ask } from "../dialogs";
import { GameIcon, GitMerge, Icon, LayoutGrid, Lightbulb, Mail, MapIcon, RotateCcw, Route, Square, Undo2 } from "../icons";

type Tab = "ripples" | "offscreen" | "shifts" | "rumors" | "intents" | "raw";

/** The forecast branch being briefed, when a VTT is connected: "Open in VTT" buttons show only then. */
const VttBranch = createContext<string | null>(null);
/** The forecast branch the briefing is about: names open their cards on it. */
const ForecastBranch = createContext<string | null>(null);
/** A name that opens its card on this forecast (as of ``day`` if given). */
function L({ r, day, className }: { r: { id: string; name: string } | null | undefined; day?: number; className?: string }) {
  const branch = useContext(ForecastBranch);
  if (!r) return null;
  return <CardLink id={r.id} name={r.name} forecast={branch} day={day} className={className} />;
}
/** Who did it, to whom, where: each name a link. */
function Who({ ev }: { ev: EventBrief }) {
  if (!ev.actors.length && !ev.targets.length && !ev.location) return null;
  return (
    <p className="mt-0.5 text-xs text-ink-400">
      {ev.actors.map((a, i) => <span key={a.id}>{i > 0 && ", "}<L r={a} day={ev.day} className="text-ink-200" /></span>)}
      {!!ev.targets.length && <>{ev.actors.length ? " → " : ""}{ev.targets.map((t, i) => <span key={t.id}>{i > 0 && ", "}<L r={t} day={ev.day} className="text-ink-200" /></span>)}</>}
      {ev.location && <> @ <L r={ev.location} day={ev.day} className="text-ink-200" /></>}
    </p>
  );
}

/** Why it happened, inline: who chose it and why, the goal it served, what it answered, and what they knew that day
 * of the things they acted on (graph/briefing.py ``why_of``). Falls back to the bare reasoning. */
function Why({ ev }: { ev: EventBrief }) {
  const w = ev.why;
  if (!w) return ev.reasoning ? <p className="mt-1 text-xs italic text-ink-400">“{ev.reasoning}”</p> : null;
  return (
    <div className="mt-1 rounded-md border-l-2 border-ember-600/50 bg-ink-950/40 py-1 pl-2 pr-1 text-xs text-ink-400">
      <p>
        <Icon of={Lightbulb} className="mr-1 text-ember-300" />
        <span className="font-medium text-ink-300">Why: </span>
        {w.agent && <><L r={w.agent} day={ev.day} className="text-ink-200" /> </>}
        {w.action && <>chose to <span className="text-ink-200">{w.action.replace(/_/g, " ")}</span></>}
        {w.goal && <> for the goal <L r={w.goal} day={ev.day} className="text-ink-200" /></>}
        {w.answering && <>{w.action ? "," : ""} answering <span className="text-ink-200">{w.answering.title}</span></>}
        {w.reasoning && <span className="italic">: “{w.reasoning}”</span>}
      </p>
      {!!w.knew.length && (
        <p className="mt-0.5">
          <span className="text-ink-300">Knew then: </span>
          {w.knew.map((k, i) => (
            <span key={k.id + i}>{i > 0 && "; "}<L r={k} day={ev.day} className="text-ink-200" />{" "}
              <span title={k.since != null ? `Since day ${k.since}` : undefined}>
                ({k.kind === "KNOWS" ? "knew" : `believed${k.confidence != null ? ` ${Math.round(k.confidence * 100)}%` : ""}`}
                {k.since != null && <>, since <Day day={k.since} short /></>})
              </span>
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

/** Ticked off-screen events, kept per forecast across reloads (until the forecast is merged or discarded). */
const pickKey = (branch: string) => `lwe-briefing-picks:${branch}`;
/** Events left unticked when a forecast was re-run, kept per session and canon save so the re-run doesn't offer
 * them again (matched by title and actors, since a re-run makes new ids). */
const asideKey = (run: Record<string, any> | null | undefined) =>
  run ? `lwe-briefing-aside:${run.session_label ?? run.session_number}@${run.base_commit ?? ""}` : null;
const asideId = (e: EventBrief) => `${e.title}|${e.actors.map((a) => a.id).sort().join(",")}`;
function readJson<T>(key: string | null, fallback: T): T {
  if (!key) return fallback;
  try { return JSON.parse(localStorage.getItem(key) ?? "null") ?? fallback; } catch { return fallback; }
}
function writeJson(key: string | null, value: unknown) {
  if (!key) return;
  try { if (value == null) localStorage.removeItem(key); else localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode */ }
}

export default function Briefing({ branches, selected, onSelect, onChanged, onInCanon, onMerged }: {
  branches: Branch[];
  selected: string | null;
  onSelect: (b: string | null) => void;
  onChanged: () => void;
  /** how many of the open forecast's events are canon now (Play moves to its step 3 once any are) */
  onInCanon?: (branch: string, events: number) => void;
  /** the forecast was merged and its branch discarded: Play shows it done */
  onMerged?: (branch: string, text: string) => void;
}) {
  const forecasts = branches.filter((b) => b.is_forecast);
  const current = branches.find((b) => b.name === selected);
  const [data, setData] = useState<BriefingT | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("ripples");
  const [picked, setPickedState] = useState<Set<string>>(new Set());
  const setPicked = useCallback((s: Set<string>) => {
    setPickedState(s);
    if (selected) writeJson(pickKey(selected), s.size ? [...s] : null);
  }, [selected]);
  const [busy, setBusy] = useState<string | null>(null);
  const [vtt, setVtt] = useState(false);

  useEffect(() => {
    api.vttStatus().then((s) => setVtt(s.configured)).catch(() => setVtt(false));
  }, []);

  const running = current?.live?.status === "running" || current?.live?.status === "queued";

  const load = useCallback(async () => {
    if (!selected || running) return;
    setLoading(true);
    setError(null);
    try {
      const d = await api.diff("main", selected);
      setData(d);
      const ids = new Set(d.offscreen.map((e) => e.id));
      setPickedState(new Set(readJson<string[]>(pickKey(selected), []).filter((i) => ids.has(i))));
      onInCanon?.(selected, d.in_canon ?? 0);
    } catch (e) {
      setError((e as Error).message);
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [selected, running, onInCanon]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!selected && forecasts.length) onSelect(forecasts[forecasts.length - 1].name);
  }, [selected, forecasts, onSelect]);

  const act = async (label: string, fn: () => Promise<any>, after?: (r: any) => void) => {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      const r = await fn();
      after?.(r);
      onChanged();
    } catch (e) {
      // 410: the forecast is gone already. A long merge can outlast a phone's request, so the merge went through
      // while the page saw nothing: show it as done rather than as an error.
      if (e instanceof ApiError && e.status === 410 && selected) {
        writeJson(pickKey(selected), null);
        setData(null);
        if (/already merged/.test(e.message)) onMerged?.(selected, "This forecast is already in canon.");
        else { setNotice(e.message); onSelect(null); }
        onChanged();
        return;
      }
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  if (!forecasts.length) {
    return <Empty>No forecasts yet: start one with New forecast.</Empty>;
  }

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "ripples", label: "What the party caused", count: data?.ripples.length },
    { id: "offscreen", label: "Off-screen", count: data?.offscreen.length },
    { id: "shifts", label: "What changed", count: data?.shifts.relationships.length },
    { id: "rumors", label: "Rumours and hooks", count: data?.rumors.length },
    { id: "intents", label: "Why they did it", count: data?.intents.length },
    { id: "raw", label: "Technical diff" },
  ];

  return (
    <div className="space-y-5">
      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <div className="min-w-60 flex-1">
            <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Briefing: what the forecast changes in canon</div>
            <div className="font-display text-lg text-ink-100">
              {current?.run ? `Session ${current.run.session_number}, days ${current.run.start_day}–${current.run.end_day}` : selected}
              <AiBadge className="ml-2 align-middle font-sans text-[10px]" />
            </div>
            <div className="font-mono text-xs text-ink-400">{selected}</div>
            <button type="button" className="mt-1 text-xs text-ink-400 underline-offset-2 hover:text-ember-300 hover:underline"
              title="Every save to canon, merges included: undo any of them"
              onClick={() => navigate({ page: "history" })}><Icon of={Undo2} /> A merge can be undone from canon's history</button>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={!selected || running}
              title="Open the World on this forecast, with what differs from canon highlighted"
              onClick={() => navigate({ page: "world", forecast: selected! })}
            >
              <Icon of={MapIcon} /> Show on the map
            </Button>
            <Button
              variant="primary"
              disabled={!!busy || running || !data}
              title="Make the whole forecast canon (3-way apply if canon has moved since)"
              onClick={async () => await ask({ title: "Merge the whole forecast?", body: "Everything in it becomes canon, and the forecast is closed. A merge can be undone from canon's history.", yes: "Merge all" }) &&
                act("merge", () => api.merge(selected!, true), () => {
                  writeJson(pickKey(selected!), null);
                  setData(null);
                  onMerged?.(selected!, "The whole forecast was merged into canon.");
                })}
            >
              {busy === "merge" ? <Spinner /> : <Icon of={GitMerge} />} Merge all
            </Button>
            <Button
              disabled={!!busy || picked.size === 0}
              title="Copy only the ticked off-screen events (and their consequences) into canon; the rest is discarded"
              onClick={async () => await ask({ title: `Merge the ${picked.size} ticked event(s) into canon?`, body: "Everything not ticked is discarded with the forecast.", yes: "Merge ticked" }) &&
                act("pick", () => api.cherryPick(selected!, [...picked], true), (r) => {
                  writeJson(pickKey(selected!), null);
                  setData(null);
                  onMerged?.(selected!, `${picked.size} ticked event(s) were merged into canon (${r.count} documents); the rest of the forecast was discarded.`);
                })}
            >
              {busy === "pick" ? <Spinner /> : <Icon of={GitMerge} />} Merge ticked ({picked.size})
            </Button>
            <Button
              disabled={!!busy || running}
              onClick={async () => await ask({ title: "Discard this forecast and run it again?", body: picked.size ? `A fresh forecast runs from the same notes; this one is thrown away. The ${data ? data.offscreen.length - picked.size : ""} off-screen events you left unticked won't be offered again.` : "A fresh forecast runs from the same notes; this one is thrown away.", yes: "Discard and re-run", danger: true }) &&
                act("rerun", () => api.rerun(selected!), (r) => {
                  // what was left unticked isn't offered again (only once something was ticked: else nothing was chosen)
                  if (data && picked.size) {
                    const key = asideKey(data.run);
                    const before = readJson<string[]>(key, []);
                    writeJson(key, [...new Set([...before, ...data.offscreen.filter((e) => !picked.has(e.id)).map(asideId)])]);
                  }
                  writeJson(pickKey(selected!), null);
                  setNotice(`Re-running as ${r.branch}…`);
                  setData(null);
                  onSelect(r.branch);
                })}
            >
              {busy === "rerun" ? <Spinner /> : <Icon of={RotateCcw} />} Discard & Re-run
            </Button>
            <Button
              variant="danger"
              disabled={!!busy}
              onClick={async () => await ask({ title: "Discard this forecast?", body: "Nothing in it reaches canon. This cannot be undone.", yes: "Discard", danger: true }) &&
                act("discard", () => api.discard(selected!), () => {
                  writeJson(pickKey(selected!), null);
                  setNotice("Forecast discarded.");
                  setData(null);
                  onSelect(null);
                })}
            >
              Discard
            </Button>
          </div>
        </div>
        {data?.run && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-ink-400">
            <Badge tone="ember">session {data.run.session_number}</Badge>
            <Badge>days {data.run.start_day}–{data.run.end_day}</Badge>
            <Badge>{data.rounds.length} rounds</Badge>
            {data.run.mock_llm && <Badge tone="violet" title="Made without an AI model: the engine's own stand-in rules">AI off (mock)</Badge>}
            <Badge tone="green">+{data.stats.added} new</Badge>
            <Badge tone="blue">~{data.stats.changed} changed</Badge>
            <Badge>{data.stats.events} events</Badge>
            <Badge>{data.stats.rumors} rumours</Badge>
            {data.stats.violations > 0 && <Badge tone="red">{data.stats.violations} knowledge slips blocked</Badge>}
            <span className="font-mono" title="The save of canon this forecast started from">from {String(data.run.base_commit ?? "").slice(0, 8)}</span>
          </div>
        )}
        {(notice || error) && <div className="mt-3 space-y-2">{notice && <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-200">{notice}</div>}<ErrorBox error={error} /></div>}
      </Card>

      {running && (
        <Card><div className="flex items-center gap-3 text-sm text-ink-300"><Spinner /> Simulation running on this branch… the briefing will load when it finishes.</div></Card>
      )}
      {loading && <div className="flex items-center gap-2 text-sm text-ink-400"><Spinner /> Diffing branches…</div>}

      {data && !running && (
        <ForecastBranch.Provider value={data.compare}><VttBranch.Provider value={vtt ? data.compare : null}>
          <nav className="scroll-thin flex gap-1 overflow-x-auto border-b border-ink-800">
            {tabs.map((t) => (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={cx(
                  "whitespace-nowrap border-b-2 px-3 py-2 text-sm transition",
                  tab === t.id ? "border-ember-400 text-ember-300" : "border-transparent text-ink-400 hover:text-ink-200",
                )}
              >
                {t.label}{t.count !== undefined && <span className="ml-1.5 rounded bg-ink-800 px-1.5 text-xs text-ink-300">{t.count}</span>}
              </button>
            ))}
          </nav>
          {tab === "ripples" && <Ripples data={data} />}
          {tab === "offscreen" && <Offscreen data={data} picked={picked} setPicked={setPicked} />}
          {tab === "shifts" && <Shifts data={data} />}
          {tab === "rumors" && <Rumors data={data} />}
          {tab === "intents" && <Intents data={data} />}
          {tab === "raw" && <RawDiff compare={data.compare} />}
        </VttBranch.Provider></ForecastBranch.Provider>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------- open in VTT
/** Put the place where something happened on the VTT as it stands on the forecast branch that day: its battle map on
 * the table (if one is linked) and its scene on the DM screen. A preview: the place is not marked visited. */
function OpenInVtt({ place, day }: { place: PlaceRef | null | undefined; day: number }) {
  const branch = useContext(VttBranch);
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [msg, setMsg] = useState("");
  if (!branch || !place) return null;
  const send = async () => {
    setState("busy");
    try {
      const r = await api.toTable(place.id, { branch, day, mark_visited: false });
      setState("done");
      setMsg(r.map ? `${r.map.name} on the table, the scene on your tabletop` : "The scene on your tabletop (no battle map here)");
    } catch (e) {
      setState("error");
      setMsg((e as Error).message);
    }
  };
  const tip = `Show ${place.name} as of day ${day} on this branch: ` +
    (place.maps ? "its battle map on the table and its scene on your tabletop" : "no battle map is linked, so just its scene on your tabletop");
  return (
    <span className="inline-flex items-center gap-1.5 text-xs">
      <button
        onClick={send}
        disabled={state === "busy"}
        title={tip}
        className="inline-flex items-center gap-1 rounded-md border border-ink-700 px-1.5 py-0.5 text-ink-300 hover:border-ember-500/60 hover:text-ember-300 disabled:opacity-50"
      >
        {state === "busy" ? <Spinner /> : place.maps ? <Icon of={LayoutGrid} /> : <Icon of={Square} />} Show on the tabletop
      </button>
      {state === "done" && <span className="text-emerald-300">{msg}</span>}
      {state === "error" && <span className="text-rose-300">{msg}</span>}
    </span>
  );
}

// ---------------------------------------------------------------------------- 1. ripples
function EventLine({ ev, depth = 0 }: { ev: EventBrief; depth?: number }) {
  return (
    <div className={cx(depth > 0 && "ml-5 border-l border-ink-700 pl-4")}>
      <div className="relative py-2">
        {depth > 0 && <span className="absolute -left-4 top-4 h-px w-3 bg-ink-600" />}
        <div className="flex flex-wrap items-center gap-2">
          <Badge><Day day={ev.day} short /></Badge>
          <span className="text-sm font-medium text-ink-100">{ev.title}</span>
          <Badge tone={visibilityTone(ev.visibility)}>{ev.visibility}</Badge>
          <OpenInVtt place={ev.place} day={ev.day} />
        </div>
        <Who ev={ev} />
        {ev.summary && <p className="mt-1 text-sm text-ink-300">{ev.summary}</p>}
        <Why ev={ev} />
      </div>
      {ev.reactions?.map((r) => <EventLine key={r.id} ev={r} depth={depth + 1} />)}
    </div>
  );
}

function Ripples({ data }: { data: BriefingT }) {
  if (!data.ripples.length) return <Empty>No party actions were recorded for this forecast.</Empty>;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      {data.ripples.map((r) => (
        <Card key={r.id} className="border-ember-600/40">
          <div className="flex items-center gap-2">
            <div className="text-xs font-medium uppercase tracking-wide text-ember-300">Party action · <Day day={r.day} short /></div>
            <OpenInVtt place={r.place} day={r.day} />
          </div>
          <h3 className="mt-1 font-display text-lg text-ink-100">{r.title}</h3>
          <p className="mt-1 text-sm text-ink-300">{r.summary}</p>
          <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-ink-400">Affected →</span>
            {r.affected?.map((a) => <Badge key={a.id} tone="ember" title={a.type}><L r={a} day={r.day} /></Badge>)}
          </div>
          {!!r.woken?.length && (
            <div className="mt-2 text-xs text-ink-400">
              Woke: {r.woken.map((w) => <span key={w.id} className="mr-2 text-ink-200" title={w.path.join(" → ")}><L r={w} /> <span className="text-ink-400">({w.distance} hop{w.distance === 1 ? "" : "s"})</span></span>)}
            </div>
          )}
          <div className="mt-3 border-t border-ink-800 pt-2">
            {r.reactions?.length ? r.reactions.map((x) => <EventLine key={x.id} ev={x} depth={1} />) : (
              <p className="text-sm text-ink-400">No direct NPC reaction yet — but word may still be spreading.</p>
            )}
          </div>
        </Card>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------- 2. off-screen
function Offscreen({ data, picked, setPicked }: { data: BriefingT; picked: Set<string>; setPicked: (s: Set<string>) => void }) {
  const [hideClocks, setHideClocks] = useState(true);
  const aside = useMemo(() => new Set(readJson<string[]>(asideKey(data.run), [])), [data.run]);
  const [showAside, setShowAside] = useState(false);
  const setAside = data.offscreen.filter((e) => aside.has(asideId(e)));
  const evs = data.offscreen.filter((e) => !(hideClocks && e.event_type === "goal_progress")
    && (showAside || !aside.has(asideId(e))));
  const byDay = useMemo(() => {
    const m = new Map<number, EventBrief[]>();
    for (const e of evs) m.set(e.day, [...(m.get(e.day) ?? []), e]);
    return [...m.entries()].sort((a, b) => a[0] - b[0]);
  }, [evs]);
  const toggle = (id: string) => {
    const s = new Set(picked);
    s.has(id) ? s.delete(id) : s.add(id);
    setPicked(s);
  };
  /** tick (or untick) every one of ``list`` */
  const pickAll = (list: EventBrief[], on: boolean) => {
    const s = new Set(picked);
    for (const e of list) on ? s.add(e.id) : s.delete(e.id);
    setPicked(s);
  };
  const AllNone = ({ list, what }: { list: EventBrief[]; what: string }) => (
    <span className="inline-flex gap-1 text-xs">
      <button type="button" className="tap rounded px-1.5 text-ink-400 hover:text-ember-300 disabled:opacity-40" disabled={list.every((e) => picked.has(e.id))}
        onClick={() => pickAll(list, true)} title={`Tick ${what}`}>all</button>
      <span className="text-ink-600">/</span>
      <button type="button" className="tap rounded px-1.5 text-ink-400 hover:text-ember-300 disabled:opacity-40" disabled={!list.some((e) => picked.has(e.id))}
        onClick={() => pickAll(list, false)} title={`Untick ${what}`}>none</button>
    </span>
  );
  return (
    <Card
      title="Off-screen events & faction moves"
      subtitle="Tick events to cherry-pick them (with their consequences) into canon. Your ticks are kept if you leave and come back."
      actions={
        <div className="flex flex-wrap items-center gap-3">
          {!!evs.length && <span className="text-xs text-ink-400">Pick <AllNone list={evs} what="every event shown" /></span>}
          <label className="flex items-center gap-2 text-xs text-ink-300">
            <input type="checkbox" checked={hideClocks} onChange={(e) => setHideClocks(e.target.checked)} /> hide goal-clock ticks
          </label>
        </div>
      }
    >
      {!!setAside.length && (
        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-ink-800 bg-ink-950/40 px-3 py-2 text-xs text-ink-400">
          {setAside.length} event{setAside.length === 1 ? "" : "s"} like ones you left unticked last run {showAside ? "shown, marked" : "hidden"}.
          <button type="button" className="tap text-ember-300 hover:text-ember-400" onClick={() => setShowAside(!showAside)}>{showAside ? "Hide them" : "Show them"}</button>
        </div>
      )}
      {!evs.length && <Empty>Nothing happened off-screen.</Empty>}
      <div className="space-y-5">
        {byDay.map(([day, list]) => (
          <div key={day}>
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <span className="font-display text-sm text-ember-300"><Day day={day} capital /></span>
              {list.length > 1 && <AllNone list={list} what="this day's events" />}
            </div>
            <ul className="space-y-2">
              {list.map((e) => (
                <li key={e.id} className={cx("flex gap-3 rounded-lg border px-3 py-2", picked.has(e.id) ? "border-ember-500/60 bg-ember-500/5" : "border-ink-800 bg-ink-950/40")}>
                  <input type="checkbox" className="mt-1 accent-amber-500" checked={picked.has(e.id)} onChange={() => toggle(e.id)} aria-label={`Pick “${e.title}” for canon`} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-ink-100">{e.title}</span>
                      <Badge tone="slate">{e.event_type === "letter" ? <><Icon of={Mail} /> letter</> : e.event_type.replace("_", " ")}</Badge>
                      <Badge tone={visibilityTone(e.visibility)}>{e.visibility}</Badge>
                      {aside.has(asideId(e)) && <Badge tone="slate" title="Left unticked when the last run of this forecast was discarded">set aside last run</Badge>}
                      <OpenInVtt place={e.place} day={e.day} />
                    </div>
                    <Who ev={e} />
                    <p className="mt-0.5 text-sm text-ink-300">{e.summary}</p>
                    <Why ev={e} />
                    {e.caused_by && !e.why?.answering && <p className="mt-0.5 text-xs text-ink-400">↳ in response to <span className="text-ink-200">{e.caused_by.title}</span></p>}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------------------- 3. shifts
function Shifts({ data }: { data: BriefingT }) {
  const s = data.shifts;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card title="Relationships" subtitle="Trust −100 … +100, canon → forecast" className="xl:col-span-2">
        {!s.relationships.length ? <Empty>No relationship changes.</Empty> : (
          <div className="scroll-thin overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-ink-400">
                <tr><th className="py-1 pr-3">Who</th><th className="pr-3">Toward</th><th className="pr-3">Trust</th><th className="pr-3"></th><th className="pr-3">Label</th><th>Why</th></tr>
              </thead>
              <tbody className="divide-y divide-ink-800">
                {s.relationships.map((r, i) => (
                  <tr key={i} className="align-top">
                    <td className="py-2 pr-3 text-ink-100"><L r={r.from} /></td>
                    <td className="pr-3 py-2 text-ink-200"><L r={r.to} /></td>
                    <td className="whitespace-nowrap pr-3 py-2 font-mono">
                      <span className="text-ink-400">{r.before ?? "—"}</span> → <span className={(r.after ?? 0) < 0 ? "text-rose-300" : "text-emerald-300"}>{r.after ?? "—"}</span>
                      <span className={cx("ml-2 text-xs", r.delta < 0 ? "text-rose-400" : "text-emerald-400")}>({signed(r.delta)})</span>
                    </td>
                    <td className="pr-3 py-2"><TrustBar value={r.after} ghost={r.before} /></td>
                    <td className="pr-3 py-2 text-xs text-ink-300">{r.label_before !== r.label_after ? <>{r.label_before ?? "—"} → <span className="text-ember-300">{r.label_after}</span></> : r.label_after}</td>
                    <td className="py-2 text-xs text-ink-400">{r.history.map((h, j) => <div key={j}>d{h.day}: {h.event_title}</div>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Goals & clocks">
        {!s.goals.length ? <Empty>No goal movement.</Empty> : (
          <ul className="space-y-3">
            {s.goals.map((g) => (
              <li key={g.id} className="flex items-center gap-3">
                <Clock filled={g.clock_after} segments={g.segments} prev={g.clock_before} size={34} />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-medium text-ink-100">{g.name}</span>
                    {g.is_new && <Badge tone="ember">new goal</Badge>}
                    {g.status_after !== "active" && <Badge tone="green">{g.status_after}</Badge>}
                  </div>
                  <div className="text-xs text-ink-400">
                    <L r={g.owner} /> · clock {g.clock_before ?? 0} → {g.clock_after}/{g.segments}{g.target && <> · target: <L r={g.target} /></>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Control & ownership">
        {!s.controls.length ? <Empty>No territory or items changed hands.</Empty> : (
          <ul className="space-y-1.5 text-sm">
            {s.controls.map((c, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2">
                <Badge>d{c.day}</Badge>
                <Badge tone={c.change === "gained" ? "green" : "red"}>{c.change}</Badge>
                <span className="text-ink-100">{c.holder}</span>
                <span className="text-ink-400">{c.kind.toLowerCase()}</span>
                <span className="text-ink-100">{c.target}</span>
                {c.event && <span className="text-xs text-ink-400">— {c.event}</span>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Wants, needs and fears">
        {!s.desires.length ? <Empty>No new desires or fears.</Empty> : (
          <ul className="space-y-1.5 text-sm">
            {s.desires.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2">
                <Badge tone={d.change === "added" ? "ember" : "slate"}>{d.change}</Badge>
                <L r={d.agent} className="text-ink-100" />
                <Badge tone={d.kind === "FEARS" ? "red" : d.kind === "NEEDS" ? "violet" : "blue"}>{d.kind}</Badge>
                <span className="text-ink-100">{d.target}</span>
                <span className="text-xs text-ink-400">p={d.priority}</span>
                {d.note && <span className="text-xs italic text-ink-400">— {d.note}</span>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Resources & casualties">
        {!s.resources.length && !s.deaths.length ? <Empty>No treasury changes or deaths.</Empty> : (
          <ul className="space-y-1.5 text-sm">
            {s.resources.map((r) => (
              <li key={r.faction} className="flex items-center gap-2">
                <span className="text-ink-100">{r.faction}</span>
                {r.gp_before != null && r.gp_after != null ? (<>
                  <span className="font-mono text-ink-400">{r.gp_before.toLocaleString()} → {r.gp_after.toLocaleString()} gp</span>
                  <span className={cx("text-xs", r.gp_after < r.gp_before ? "text-rose-400" : "text-emerald-400")}>
                    ({r.gp_after < r.gp_before ? "−" : "+"}{Math.abs(r.gp_after - r.gp_before).toLocaleString()} gp)</span>
                  <span className="text-xs text-ink-500" title="Means: the treasury on the 0-100 scale prompts and battles read">means {r.before ?? "–"} → {r.after}</span>
                </>) : (<>
                  <span className="font-mono text-ink-400">{r.before} → {r.after}</span>
                  <span className={cx("text-xs", r.after < r.before ? "text-rose-400" : "text-emerald-400")}>({signed(r.after - r.before)})</span>
                </>)}
              </li>
            ))}
            {s.deaths.map((d) => (
              <li key={d.id} className="text-rose-300"><GameIcon name="death-skull" /> <L r={d} day={d.day} /> — <Day day={d.day} short /> ({d.event})</li>
            ))}
          </ul>
        )}
      </Card>

      {!!s.moves?.length && (
        <Card title="Who went where" subtitle="People, creatures and things somewhere else by the end, and the day they left.">
          <ul className="space-y-1.5 text-sm">
            {s.moves.map((m) => (
              <li key={m.id} className="flex flex-wrap items-baseline gap-x-2">
                {m.day != null && <span className="font-mono text-xs text-ink-400">d{m.day}</span>}
                <L r={m} className="text-ink-100" />
                <span className="text-ink-400">{m.from ? <L r={m.from} /> : "nowhere"} → </span>
                <span className="text-ember-300">{m.to ? <L r={m.to} /> : "gone"}</span>
                {m.event && <span className="text-xs italic text-ink-400">({m.event})</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {!!s.companies?.length && (
        <Card title="Companies" subtitle="Armies and bands that marched, fought, recruited or lost men.">
          <ul className="space-y-2 text-sm">
            {s.companies.map((c) => {
              const diff = (c.troops ?? 0) - (c.troops_before ?? 0);
              return (
                <li key={c.id}>
                  <L r={c} className="text-ink-100" />
                  {c.faction && <span className="text-xs text-ink-400"> · <L r={c.faction} /></span>}
                  {c.troops_before != null && diff !== 0 && (
                    <span className={diff < 0 ? "text-rose-300" : "text-emerald-300"}> · {c.troops_before} → {c.troops} troops</span>
                  )}
                  {c.marches.map((m, i) => (
                    <div key={i} className="ml-3 text-xs text-ink-300">
                      <span className="font-mono text-ink-400">d{m.set_out}–{m.arrives}</span> → <span className="text-ember-300"><L r={m.to} day={m.arrives} /></span>
                      {m.note && <span className="italic text-ink-400"> ({m.note})</span>}
                    </div>
                  ))}
                </li>
              );
            })}
          </ul>
        </Card>
      )}

      {(!!s.prosperity?.some((p) => p.band_before !== p.band_after) || !!s.trade?.length) && (
        <Card title="Trade & fortunes" subtitle="Towns that changed fortunes, and caravans that traded (and what they carried) or were plundered.">
          <ul className="space-y-1.5 text-sm">
            {(s.prosperity ?? []).filter((p) => p.band_before !== p.band_after).map((p) => (
              <li key={p.id} className="flex flex-wrap items-baseline gap-x-2">
                <L r={p} className="text-ink-100" />
                <span className="text-ink-400">{p.band_before} → </span>
                <span className={p.after < p.before ? "text-rose-300" : "text-emerald-300"}>{p.band_after}</span>
                <span className="font-mono text-xs text-ink-400">({p.before} → {p.after})</span>
              </li>
            ))}
            {(s.trade ?? []).map((t, i) => (
              <li key={`${t.caravan.id}-${i}`} className="flex flex-wrap items-baseline gap-x-2">
                {t.day != null && <span className="font-mono text-xs text-ink-400">d{t.set_out}–{t.day}</span>}
                <L r={t.caravan} className="text-ink-100" />
                <span className="text-ink-400">{t.from ? <L r={t.from} /> : "?"} → <L r={t.to} /></span>
                {t.cargo && <span className="text-ink-300">with {t.cargo} ({t.load} gp)</span>}
                {t.plundered
                  ? <span className="text-rose-300">plundered{t.event ? ` (${t.event})` : ""}, ~{t.gp} gp lost</span>
                  : <span className="text-emerald-300">~{t.gp} gp</span>}
              </li>
            ))}
          </ul>
          {!!s.prosperity?.length && (
            <p className="mt-2 text-xs text-ink-400">
              {s.prosperity.filter((p) => p.band_before === p.band_after).length} more places' fortunes moved within their band.
            </p>
          )}
        </Card>
      )}

      <Card title="What each one learned" subtitle="What they now know or only believe: they can act only on what they know of." className="xl:col-span-2">
        <div className="grid gap-3 md:grid-cols-2">
          {s.knowledge.map((k) => (
            <details key={k.agent.id} className="rounded-lg border border-ink-800 bg-ink-950/40 px-3 py-2">
              <summary className="cursor-pointer text-sm text-ink-100"><L r={k.agent} /> <span className="text-xs text-ink-400">({k.learned.length})</span></summary>
              <ul className="mt-2 space-y-1 text-xs text-ink-300">
                {k.learned.map((l, i) => (
                  <li key={i}><Badge tone={l.kind === "KNOWS" ? "green" : "ember"}>{l.kind === "KNOWS" ? "knows" : "believes"} {Math.round(l.confidence * 100)}%</Badge> <span className="ml-1">{l.fact}</span> <span className="text-ink-400">(d{l.day})</span></li>
                ))}
              </ul>
            </details>
          ))}
        </div>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------------------- 4. rumors
function Rumors({ data }: { data: BriefingT }) {
  const locations = [...new Map(data.rumors.map((r) => [r.location.id, r.location.name])).entries()];
  const [loc, setLoc] = useState("all");
  const [acc, setAcc] = useState<Set<string>>(new Set(["True", "Exaggerated", "False"]));
  const list = data.rumors.filter((r) => (loc === "all" || r.location.id === loc) && acc.has(r.accuracy));
  const toggle = (a: string) => {
    const s = new Set(acc);
    s.has(a) ? s.delete(a) : s.add(a);
    setAcc(s);
  };
  return (
    <Card
      title="Rumours and hooks"
      subtitle="Accuracy is for the DM's eyes only. Dialogue is ready to read aloud."
      actions={
        <>
          <select aria-label="Where the rumours are heard" className={cx(inputCls, "w-auto py-1")} value={loc} onChange={(e) => setLoc(e.target.value)}>
            <option value="all">All locations</option>
            {locations.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
          {(["True", "Exaggerated", "False"] as const).map((a) => (
            <button key={a} type="button" onClick={() => toggle(a)} aria-pressed={acc.has(a)} title={`Show ${a.toLowerCase()} rumours`} className={cx("rounded-md", !acc.has(a) && "opacity-35")}>
              <Badge tone={accuracyTone(a)}>{a}</Badge>
            </button>
          ))}
        </>
      }
    >
      {!list.length ? <Empty>No rumours match.</Empty> : (
        <div className="grid gap-3 md:grid-cols-2">
          {list.map((r) => (
            <figure key={r.id} className="rounded-lg border border-ink-800 bg-ink-950/50 p-4">
              <blockquote className="font-display text-[15px] leading-relaxed text-ink-100">{r.dialogue}</blockquote>
              <figcaption className="mt-3 flex flex-wrap items-center gap-2 text-xs text-ink-400">
                <span>— {r.speaker ?? "someone"}, <L r={r.location} day={r.day} />, <Day day={r.day} short /></span>
                <Badge tone={accuracyTone(r.accuracy)}>{r.accuracy}</Badge>
                {!!r.hops && !r.trail?.length && <span title="Carried here by travellers from a town that heard it first">passed on{r.hops > 1 ? ` ×${r.hops}` : ""}</span>}
                <span className="ml-auto flex items-center gap-2">
                  <OpenInVtt place={r.place} day={r.day} />
                  <button type="button" className="text-ember-300 hover:text-ember-400" aria-label="Copy the dialogue" onClick={() => navigator.clipboard?.writeText(r.dialogue)}>copy</button>
                </span>
              </figcaption>
              {!!r.trail?.length && (
                <div className="mt-1 text-xs text-ink-400" title="Carried here by travellers, town to town; words change a little at each telling">
                  <Icon of={Route} className="mr-1" />Heard first at{" "}
                  {r.trail.map((t, i) => (
                    <span key={t.id}>{i > 0 && " → "}{t.place ? <L r={t.place} day={t.day ?? undefined} className="text-ink-200" /> : "somewhere"}{t.day != null && <> (<Day day={t.day} short />)</>}</span>
                  ))}
                  {" → "}<span className="text-ink-200">{r.location.name}</span> ({r.trail.length} telling{r.trail.length === 1 ? "" : "s"} on)
                </div>
              )}
              {r.about_event && <div className="mt-1 text-xs text-ink-400">Truth: {r.about_event.title}</div>}
            </figure>
          ))}
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------- extras
function Intents({ data }: { data: BriefingT }) {
  return (
    <Card title="Why they did it" subtitle="What each person or faction that stirred meant to do, round by round, before the world decided what happened.">
      {data.violations.length > 0 && (
        <div className="mb-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-2 text-xs text-rose-200">
          {data.violations.map((v, i) => <div key={i}>Round {v.round + 1}: {v.message}</div>)}
        </div>
      )}
      <div className="scroll-thin overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-ink-400">
            <tr><th className="py-1 pr-3">Rnd</th><th className="pr-3">Agent</th><th className="pr-3">Action</th><th className="pr-3">Target</th><th className="pr-3">Spend</th><th className="pr-3">Vis.</th><th>Reasoning</th></tr>
          </thead>
          <tbody className="divide-y divide-ink-800">
            {data.intents.map((i, k) => (
              <tr key={k} className="align-top">
                <td className="py-2 pr-3 text-ink-400">{i.round + 1}</td>
                <td className="py-2 pr-3 text-ink-100"><L r={{ id: i.agent_id, name: i.agent_name }} /></td>
                <td className="py-2 pr-3"><Badge tone="ember">{i.action}</Badge></td>
                <td className="py-2 pr-3 text-ink-200">{i.target_id && i.target_name ? <L r={{ id: i.target_id, name: i.target_name }} /> : i.target_name ?? "—"}</td>
                <td className="py-2 pr-3 font-mono text-ink-300">{i.resources_spent}</td>
                <td className="py-2 pr-3"><Badge tone={visibilityTone(i.public_or_secret)}>{i.public_or_secret}</Badge></td>
                <td className="py-2 text-xs italic text-ink-400">{i.reasoning}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3 className="mt-5 mb-2 text-xs font-medium uppercase tracking-wide text-ink-400">Activation radius</h3>
      <ul className="space-y-1 text-xs text-ink-300">
        {data.activations.map((a, k) => (
          <li key={k}>
            <span className="text-ink-400">R{a.round + 1}</span> <L r={a} className="text-ink-100" /> —{" "}
            {a.path.length ? <>via {a.path.join(" → ")}</> : null}
            {Object.keys(a.goal_ticks).length ? <Badge tone="violet" className="ml-1">goal clock ticks</Badge> : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function RawDiff({ compare }: { compare: string }) {
  const [ops, setOps] = useState<any[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.rawDiff("main", compare).then(setOps).catch((e) => setError(e.message));
  }, [compare]);
  return (
    <Card title="Technical diff" subtitle="Every stored change between canon and this forecast, as the database records it.">
      <ErrorBox error={error} />
      {!ops ? <Spinner /> : (
        <>
          <div className="mb-2 text-xs text-ink-400">{ops.length} stored changes</div>
          <pre className="scroll-thin max-h-[60vh] overflow-auto rounded-lg bg-ink-950 p-3 text-xs text-ink-300">{JSON.stringify(ops, null, 2)}</pre>
        </>
      )}
    </Card>
  );
}
