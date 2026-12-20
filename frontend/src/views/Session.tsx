import { useCallback, useEffect, useRef, useState } from "react";
import { api, AskAnswer, Health, NamedDoc, Tonight, WROTE_EVENT } from "../api";
import { navigate } from "../route";
import { DRAFT } from "./Assistant";
import { Day } from "../calendar";
import { Badge, Button, Card, cx, ErrorBox } from "../ui";
import { CardLink, RefPicker } from "./cardParts";
import ComingUp from "./ComingUp";
import { QuickCapture } from "./QuickCapture";
import { Icon, X } from "../icons";
import { withLook } from "../looks";

/** The Session screen (#245): one page to run a game night from. Where the party is today, who's there with a line
 * for the DM, what's said, the maps of the place to put on the table, and one box for what just happened. The table
 * sits in the middle (layout B of the mock-ups). */
export default function Session({ health, writable, onChanged }: { health: Health | null; writable: boolean; onChanged: () => void }) {
  const [data, setData] = useState<Tonight | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [answers, setAnswers] = useState<(AskAnswer & { key: number })[]>([]);
  // on a phone the page is a remote: one tab at a time (panels are hidden, not unmounted, so the table stays live)
  const [tab, setTabState] = useState<Tab>(() => (sessionStorage.getItem(TAB_KEY) as Tab) || "ask");
  const setTab = (t: Tab) => { setTabState(t); sessionStorage.setItem(TAB_KEY, t); };
  const on = (t: Tab) => cx(tab !== t && "max-lg:hidden");
  const onAnswer = (a: AskAnswer) => setAnswers((xs) => [{ ...a, key: Date.now() }, ...xs].slice(0, 8));
  // where the party is, if the DM said so here (else where the world says): kept for this tab and world
  const key = `lwe-session-place:${health?.campaign ?? ""}`;
  const [place, setPlace] = useState<string>(() => sessionStorage.getItem(key) ?? "");
  const choose = (id: string) => { setPlace(id); if (id) sessionStorage.setItem(key, id); else sessionStorage.removeItem(key); };
  const load = useCallback(() => {
    api.session(place || undefined).then((d) => { setData(d); setError(null); }, (e) => setError(String(e)));
  }, [place]);
  useEffect(() => {
    load();
    window.addEventListener(WROTE_EVENT, load);
    return () => window.removeEventListener(WROTE_EVENT, load);
  }, [load]);
  if (!data) return error ? <ErrorBox error={error} /> : <div className="text-sm text-ink-400">Opening tonight's session…</div>;
  const tabletop = health?.vtt_public_url ? withLook(`${health.vtt_public_url.replace(/\/$/, "")}/dm`) : null;

  const table = tabletop && data.table.configured ? <TableView base={health!.vtt_public_url!} /> : null;
  if (!data.place) {
    return (
      <div className="space-y-4">
        <Card title="Where is the party?">
          <p className="text-sm text-ink-300">The world doesn't say where the party is today. Pick the place to play in
            (putting a place on the table marks the party there, too).</p>
          <div className="mt-3 max-w-sm"><PlacePicker value={place} onChange={choose} /></div>
        </Card>
        {table}
      </div>
    );
  }
  const p = data.place;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-2">
        <div className="min-w-0">
          <div className="text-xs text-ink-400">The party is at</div>
          <h1 className="font-display text-2xl text-ink-100"><CardLink id={p.id} name={p.name} /></h1>
          <div className="text-sm text-ink-400">
            {[p.kind, p.within.length ? `in ${p.within.map((w) => w.name).join(", ")}` : null,
              p.controller ? `held by ${p.controller.name}` : null].filter(Boolean).join(" · ")}
            {" · "}<Day day={data.day} />
          </div>
        </div>
        <div className="w-56"><PlacePicker value={place} onChange={choose} placeholder="Somewhere else…" /></div>
        <TableStatus table={data.table} tabletop={tabletop} />
      </div>

      <RemoteTabs tab={tab} onTab={setTab} counts={{ ask: answers.length, here: data.here.length + data.creatures.length }} />

      <div className="grid gap-4 lg:grid-cols-[17rem_minmax(0,1fr)_22rem]">
        <div className={cx("space-y-4", on("here"))}>
          <Here data={data} />
        </div>
        <div className={cx("min-w-0 space-y-4", tab !== "table" && tab !== "ask" && "max-lg:hidden")}>
          <div className={on("table")}>{table ?? <p className="text-sm text-ink-400 lg:hidden">No tabletop is linked.</p>}</div>
          <div className={on("ask")}><AskBar place={p.id} onAnswer={onAnswer} /></div>
          <div className={on("table")}><TableMaps data={data} onShown={load} /></div>
        </div>
        <div className={cx("space-y-4", tab !== "ask" && tab !== "log" && "max-lg:hidden")}>
          {answers.map((a) => (
            <div key={a.key} className={on("ask")}>
              <AnswerCard a={a} onClose={() => setAnswers((xs) => xs.filter((x) => x.key !== a.key))}
                onAsk={(q) => { api.ask(q, p.id).then(onAnswer, () => undefined); }} />
            </div>
          ))}
          <div className={on("log")}><WhatHappened table={data.table} writable={writable} onChanged={onChanged} /></div>
          <div className={on("log")}><ComingUp writable={writable} /></div>
        </div>
      </div>
    </div>
  );
}

type Tab = "ask" | "table" | "here" | "log";
const TAB_KEY = "lwe-session-tab";
const TABS: [Tab, string][] = [["ask", "Ask"], ["table", "Table"], ["here", "Here"], ["log", "Log"]];

/** The phone remote's tabs (below lg; the desktop shows every panel at once). */
function RemoteTabs({ tab, onTab, counts }: { tab: Tab; onTab: (t: Tab) => void; counts: Partial<Record<Tab, number>> }) {
  return (
    <div role="tablist" aria-label="Session"
      className="sticky top-0 z-20 -mx-1 flex gap-1 rounded-xl border border-ink-700/70 bg-ink-950/95 p-1 backdrop-blur lg:hidden">
      {TABS.map(([t, label]) => (
        <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => onTab(t)}
          className={cx("flex-1 rounded-lg px-2 py-2 text-sm font-medium",
            tab === t ? "bg-ember-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}>
          {label}
          {!!counts[t] && <span className={cx("ml-1 text-xs", tab === t ? "text-ink-900" : "text-ink-400")}>{counts[t]}</span>}
        </button>
      ))}
    </div>
  );
}

function TableStatus({ table, tabletop }: { table: Tonight["table"]; tabletop: string | null }) {
  const [tone, text] = !table.configured ? ["bg-ink-500", "No tabletop linked"]
    : table.reachable ? ["bg-emerald-400", "Tabletop connected"] : ["bg-rose-400", "Tabletop not answering"];
  return (
    <div className="ml-auto flex items-center gap-3 text-sm text-ink-300">
      <span className="flex items-center gap-2"><span aria-hidden className={cx("h-2.5 w-2.5 rounded-full", tone)} />{text}</span>
      {tabletop && <a href={tabletop} target="_blank" rel="noreferrer" className="tap inline-flex items-center rounded-md px-2 text-ember-300 hover:text-ember-200">Open the tabletop ↗</a>}
    </div>
  );
}

/** Who's here, each with the one line the DM keeps to themselves; creatures; what's said here. */
function Here({ data }: { data: Tonight }) {
  return (
    <>
      <Card title="Who's here">
        {!data.here.length && <p className="text-sm text-ink-400">Nobody the world knows of.</p>}
        <ul className="space-y-2">
          {data.here.map((c) => (
            <li key={c.id} className="rounded-lg border border-ink-700/70 bg-ink-950/40 p-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-2">
                <CardLink id={c.id} name={c.name} className="text-ink-100" />
                <span className="text-xs text-ink-400">{c.role ?? c.faction?.name ?? ""}</span>
              </div>
              {c.where && <div className="text-xs text-ink-400">in {c.where.name}</div>}
              {c.secret && (
                <div className="mt-1.5 rounded-md border border-dashed border-violet-400/70 px-2 py-1 text-xs text-violet-200"
                  title="Only you see this: their top goal, a secret they were part of lately, or what they most want">
                  {c.secret}
                </div>
              )}
            </li>
          ))}
        </ul>
      </Card>
      {data.creatures.length > 0 && (
        <Card title="Creatures">
          <ul className="space-y-1 text-sm">
            {data.creatures.map((m) => (
              <li key={m.id} className="flex flex-wrap items-baseline gap-x-2">
                <CardLink id={m.id} name={m.name} />
                {m.count && m.count > 1 && <span className="text-ink-400">×{m.count}</span>}
                {m.challenge !== null && <Badge tone="slate">CR {m.challenge}</Badge>}
                {m.where && <span className="text-xs text-ink-400">in {m.where.name}</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {data.rumours.length > 0 && (
        <Card title="Rumours here">
          <ul className="space-y-2 text-sm text-ink-200">
            {data.rumours.map((r) => (
              <li key={r.id}>{quoted(r.dialogue ?? "")}{r.speaker && <span className="text-ink-400"> · {r.speaker.name}</span>}
                {r.accuracy && r.accuracy !== "True" && <Badge tone="violet" className="ml-1.5">{r.accuracy === "False" ? "untrue" : "exaggerated"}</Badge>}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

/** The maps made of this place (and of the places holding it): one press puts one on the table. */
function TableMaps({ data, onShown }: { data: Tonight; onShown: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const show = async (m: Tonight["maps"][number]) => {
    setBusy(m.id); setError(null);
    try {
      await api.toTable(m.place?.id ?? data.place!.id, { branch: "main", day: null, map_doc_id: m.id, mark_visited: true });
      onShown();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  const ready = data.table.configured && data.table.reachable;
  return (
    <Card title="Maps of here">
      <ErrorBox error={error} />
      {!data.maps.length && (
        <p className="text-sm text-ink-400">No maps are made of {data.place?.name} yet. Open it on the map to make one.</p>
      )}
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {data.maps.map((m) => {
          const showing = data.table.showing === m.vtt_map_id;
          return (
            <li key={m.id} className={cx("overflow-hidden rounded-xl border bg-ink-950/40",
              showing ? "border-ember-400" : "border-ink-700/70")}>
              <div className="aspect-[4/3] bg-ink-800">
                {m.thumb && <img src={m.thumb} alt="" loading="lazy" className="h-full w-full object-cover" />}
              </div>
              <div className="flex items-center gap-2 p-2">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm text-ink-100">{m.name}</div>
                  {m.place && m.place.id !== data.place?.id && <div className="truncate text-xs text-ink-400">{m.place.name}</div>}
                </div>
                {showing ? <span className="text-xs text-ember-300">showing</span> : (
                  <Button disabled={!ready || busy !== null} onClick={() => show(m)}
                    title={ready ? "Put this map on the table" : "The tabletop isn't answering"}>
                    {busy === m.id ? "Showing…" : "Show"}
                  </Button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/** One box for what just happened at the table: always a line in tonight's log (which the next forecast reads); ticked,
 * it also goes through the quick-capture review into canon now. */
function WhatHappened({ table, writable, onChanged }: { table: Tonight["table"]; writable: boolean; onChanged: () => void }) {
  const [text, setText] = useState("");
  const [canon, setCanon] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [logged, setLogged] = useState<string | null>(null);
  const [capture, setCapture] = useState<string | null>(null);
  const logs = table.configured;
  const send = async () => {
    const line = text.trim();
    if (!line) return;
    setBusy(true); setError(null);
    try {
      if (logs) await api.sessionNote(line);
      setLogged(logs ? "In tonight's log." : null);
      if ((canon || !logs) && writable) setCapture(line);
      setText("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="What just happened?">
      <ErrorBox error={error} />
      <textarea value={text} onChange={(e) => { setText(e.target.value); setLogged(null); }} rows={3} aria-label="What just happened?"
        placeholder="Sela slipped out the back with the ledger…"
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); }}
        className="w-full resize-y rounded-md border border-ink-600 bg-ink-950 px-2.5 py-2 text-sm text-ink-100 focus:border-ember-500 focus:outline-none" />
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        {writable && (
          <label className="flex items-center gap-1.5 text-ink-300">
            <input type="checkbox" checked={canon || !logs} disabled={!logs} onChange={(e) => setCanon(e.target.checked)} />
            Also add it to canon now
          </label>
        )}
        <Button variant="primary" className="ml-auto" disabled={busy || !text.trim() || (!logs && !writable)} onClick={send}>
          {busy ? "Logging…" : logs ? "Log it" : "Add to canon…"}
        </Button>
      </div>
      <p className="mt-2 text-xs text-ink-400">
        {logs ? "Every line goes into tonight's log, which the next forecast reads." : "No tabletop is linked, so there's no session log: lines go to canon instead."}
        {logged && <span className="ml-1 text-emerald-300">{logged}</span>}
      </p>
      {capture !== null && (
        <QuickCapture initial={capture} isSession onClose={() => setCapture(null)} onChanged={onChanged} />
      )}
    </Card>
  );
}

/** Pick where the party is playing (any place in the world). */
function PlacePicker({ value, onChange, placeholder = "Choose a place…" }: { value: string; onChange: (id: string) => void; placeholder?: string }) {
  const [places, setPlaces] = useState<NamedDoc[]>([]);
  useEffect(() => { api.names(["Location"], "main", null).then(setPlaces).catch(() => undefined); }, []);
  return <RefPicker value={value} choices={places} onChange={onChange} placeholder={placeholder} />;
}

/** Speech in quote marks, unless it already has them. */
function quoted(t: string) {
  const s = t.trim();
  return /^["“'‘]/.test(s) ? s : `“${s}”`;
}

/** The table itself, from the tabletop (its /dm/embed page): what the players see, with fog to paint, tokens to move
 * and Blackout. The tabletop talks to its own server; the engine still only pushes to it. */
function TableView({ base }: { base: string }) {
  const src = withLook(`${base.replace(/\/$/, "")}/dm/embed`);
  const frame = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => { // the tabletop says how tall its page is
    const on = (e: MessageEvent) => {
      if (e.source !== frame.current?.contentWindow) return;
      const h = (e.data as { lweTableHeight?: unknown })?.lweTableHeight;
      if (typeof h === "number" && Number.isFinite(h)) setHeight(Math.min(3000, Math.max(160, h)));
    };
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []);
  return (
    <section aria-label="The table" className="overflow-hidden rounded-xl border border-ink-700/70 bg-ink-950">
      <iframe ref={frame} src={src} title="The table: fog, tokens and blackout" className="block w-full border-0"
        style={{ height: height ?? "min(72vh, 52rem)" }} allow="fullscreen" />
    </section>
  );
}

const PROMPTS = ["Who is ", "What does  know about ", "Stats for ", "Rules for ", "Price of ", "How far to "];

/** Ask the world (assistant.ask): who is, what someone knows, stats, prices, how far. Instant, no AI. */
function AskBar({ place, onAnswer }: { place: string; onAnswer: (a: AskAnswer) => void }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLInputElement>(null);
  const ask = async () => {
    const text = q.trim();
    if (!text) return;
    setBusy(true); setError(null);
    try {
      onAnswer(await api.ask(text, place));
      setQ("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const start = (p: string) => {
    setQ(p);
    const at = p.indexOf("  ") >= 0 ? p.indexOf("  ") + 1 : p.length;
    requestAnimationFrame(() => { box.current?.focus(); box.current?.setSelectionRange(at, at); });
  };
  return (
    <div>
      <form onSubmit={(e) => { e.preventDefault(); ask(); }}
        className="flex items-center gap-2 rounded-xl border-2 border-ember-500/70 bg-ink-900 px-3 focus-within:border-ember-400">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden className="shrink-0 text-ember-400">
          <circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" />
        </svg>
        <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Ask the world"
          placeholder="Ask: who is Sela, what does she know about the docks, ghoul stats, rules for grappling, fireball, how far to…"
          className="min-h-12 min-w-0 flex-1 border-0 bg-transparent text-base text-ink-100 shadow-none ring-0 placeholder:text-ink-400 focus:border-0 focus:outline-none focus:ring-0" />
        <Button variant="primary" type="submit" disabled={busy || !q.trim()}>{busy ? "…" : "Ask"}</Button>
      </form>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {PROMPTS.map((p) => (
          <button key={p} type="button" onClick={() => start(p)}
            className="tap rounded-full border border-ink-700 px-2.5 text-xs text-ink-300 hover:border-ink-500 hover:text-ink-100">
            {p.replace("  ", " … ").trim()}…
          </button>
        ))}
      </div>
      <ErrorBox error={error} />
    </div>
  );
}

/** One answer: lines with links to their cards, the DM's line dashed, beliefs set apart. */
function AnswerCard({ a, onClose, onAsk }: { a: AskAnswer; onClose: () => void; onAsk: (q: string) => void }) {
  const toAssistant = () => { sessionStorage.setItem(DRAFT, a.q); navigate({ page: "assistant" }); };
  const [all, setAll] = useState(false);
  if (a.kind === "rule" && a.rule) {
    const r = a.rule;
    const paras = all ? r.text.split(/\n\n+/).filter((x) => x.trim()) : a.lines.map((l) => l.text);
    return (
      <article className="rounded-xl border border-ink-700/70 bg-ink-900/80 p-3 text-sm">
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs text-ink-400">{a.q}</div>
            <h3 className="font-display text-base text-ink-100">{a.title}</h3>
            <div className="text-xs text-ink-400">{r.trail.split(" > ").slice(0, -1).join(" › ")}</div>
          </div>
          <button type="button" onClick={onClose} aria-label="Put this answer away" className="tap -mr-1 rounded px-2 text-ink-400 hover:text-ink-100"><Icon of={X} /></button>
        </div>
        <div className={cx("mt-1.5 space-y-1.5 text-ink-200", all && "max-h-[60vh] overflow-y-auto pr-1")}>
          {paras.map((t, i) => <p key={i}><Md text={t} /></p>)}
        </div>
        {r.more && (
          <button type="button" onClick={() => setAll(!all)} className="tap mt-1 text-xs text-ember-300 hover:text-ember-200">
            {all ? "Show less" : "Read it all"}
          </button>
        )}
        {r.also.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-ink-400">
            Also:
            {r.also.map((x) => (
              <button key={x.trail} type="button" title={x.trail.split(" > ").join(" › ")}
                onClick={() => onAsk(`rules for ${x.title}`)}
                className="tap rounded-full border border-ink-700 px-2 text-ink-300 hover:border-ink-500 hover:text-ink-100">
                {x.title}
              </button>
            ))}
          </div>
        )}
        <div className="mt-2 text-[11px] text-ink-400">{r.book}, CC-BY-4.0</div>
      </article>
    );
  }
  return (
    <article className="rounded-xl border border-ink-700/70 bg-ink-900/80 p-3 text-sm">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs text-ink-400">{a.q}</div>
          <h3 className="font-display text-base text-ink-100">
            {a.about && a.kind === "who" ? <CardLink id={a.about.id} name={a.title} /> : a.title}
          </h3>
        </div>
        <button type="button" onClick={onClose} aria-label="Put this answer away" className="tap -mr-1 rounded px-2 text-ink-400 hover:text-ink-100"><Icon of={X} /></button>
      </div>
      <ul className="mt-1.5 space-y-1">
        {a.lines.map((l, i) => (
          <li key={i} className={cx(
            l.tone === "secret" && "rounded-md border border-dashed border-violet-400/70 px-2 py-1 text-xs text-violet-200",
            l.tone === "belief" && "text-ink-400",
            l.tone === "fact" && "text-ink-200")}>
            {l.ref && l.tone !== "secret" && l.text.includes(l.ref.name)
              ? <>{l.text.slice(0, l.text.indexOf(l.ref.name))}<CardLink id={l.ref.id} name={l.ref.name} />{l.text.slice(l.text.indexOf(l.ref.name) + l.ref.name.length)}</>
              : l.text}
          </li>
        ))}
      </ul>
      {a.kind === "none" && <div className="mt-2"><Button onClick={toAssistant}>Ask the assistant</Button></div>}
    </article>
  );
}

/** Markdown's **bold** and *italic*, the only marks the rules use. */
function Md({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/g);
  return (
    <>
      {parts.map((x, i) =>
        x.startsWith("**") && x.endsWith("**") && x.length > 4 ? <strong key={i} className="text-ink-100">{x.slice(2, -2)}</strong>
          : x.startsWith("*") && x.endsWith("*") && x.length > 2 ? <em key={i}>{x.slice(1, -1)}</em>
            : x)}
    </>
  );
}
