/** The command palette (#249): Ctrl/⌘+K or the header's search box. "Go to" any page, forecast or world, or any
 * place, realm, person, creature or thing by name (the atlas search, on canon); "Do" what the app already does from
 * elsewhere: a quick note, a new forecast, a new faction, the calendar, a new world, a look. Things that change the
 * world are offered only on a world you can write; going places works on read-only worlds too. Arrows move, Enter
 * runs, Escape closes. */
import { KeyboardEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import type { LucideIcon } from "lucide-react";
import { api, Branch, Campaign } from "./api";
import { Dialog } from "./dialogs";
import { CalendarDays, ExternalLink, Icon, Play, Plus, Search, Settings, Sparkles, Undo2, Users } from "./icons";
import { LOOKS, setLook } from "./looks";
import { navigate, Route } from "./route";
import { cx } from "./ui";
import { CALENDAR_EVENT } from "./views/cardParts";
import { askNewFaction } from "./views/NewFaction";

/** "Ctrl+K", or "⌘K" on a Mac */
export const PALETTE_KEY = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl+K";

type Item = {
  id: string;
  group: string;
  label: string;
  /** a second, quieter line: where it is, what it does */
  hint?: string;
  /** more words to match on */
  words?: string;
  icon?: LucideIcon;
  run: () => void;
};

type Hit = { id: string; name: string; type: string; kind: string | null; where: string | null };
const HIT_KIND: Record<string, string> = {
  Location: "place", Province: "province", Faction: "faction", Character: "person", Monster: "creature", Item: "thing",
};

const PAGES: { label: string; to: Route; words?: string; hint?: string }[] = [
  { label: "Session", to: { page: "session" }, words: "game night table run play", hint: "Run the game night" },
  { label: "Play", to: { page: "play" }, words: "forecasts briefing merge", hint: "Your forecasts and the newest briefing" },
  { label: "World", to: { page: "world" }, words: "atlas map globe", hint: "The atlas" },
  { label: "Codex: people", to: { page: "codex", tab: "people" }, words: "characters npcs list" },
  { label: "Codex: factions", to: { page: "codex", tab: "factions" }, words: "realms guilds list" },
  { label: "Codex: places", to: { page: "codex", tab: "places" }, words: "locations towns list" },
  { label: "Codex: things", to: { page: "codex", tab: "things" }, words: "items creatures monsters list" },
  { label: "Codex: companies", to: { page: "codex", tab: "companies" }, words: "armies caravans spies adventurers" },
  { label: "Library: ingest notes and files", to: { page: "library", tab: "ingest" }, words: "import upload pdf obsidian" },
  { label: "Library: homebrew catalogue", to: { page: "library", tab: "homebrew" }, words: "monsters creatures items" },
  { label: "Assistant", to: { page: "assistant" }, words: "chat ask help" },
  { label: "Canon history and undo", to: { page: "history" }, words: "undo revert commits changes" },
];

/** How well `q` matches `text`: 0 = not at all. Whole words and starts of words count most, then any run of the
 * letters in order (so "cdx pl" finds "Codex: places"). */
export function score(q: string, text: string): number {
  const t = text.toLowerCase();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return 1;
  let total = 0;
  for (const w of words) {
    const i = t.indexOf(w);
    if (i === 0) total += 4;
    else if (i > 0) total += /[\s:/(“"-]/.test(t[i - 1]) ? 3 : 2;
    else {
      let j = 0;
      for (const ch of t) if (ch === w[j]) j++;
      if (j < w.length) return 0;
      total += 1;
    }
  }
  return total;
}

/** Items kept in their order but each group together, where its best item stood, so a heading shows once. */
function grouped(items: Item[]): Item[] {
  const order: string[] = [];
  for (const i of items) if (!order.includes(i.group)) order.push(i.group);
  return order.flatMap((g) => items.filter((i) => i.group === g));
}

export function Palette({ initial, onClose, branches, worlds, active, writable, admin, tabletop, onQuickNote, onSwitchWorld }: {
  initial: string;
  onClose: () => void;
  branches: Branch[];
  worlds: Campaign[];
  active: Campaign | null;
  writable: boolean;
  admin: boolean;
  /** the tabletop's address, when there is one */
  tabletop?: string | null;
  /** open the quick note with this text */
  onQuickNote: (text: string) => void;
  onSwitchWorld: (id: string) => void;
}) {
  const [q, setQ] = useState(initial);
  const [at, setAt] = useState(0);
  const [hits, setHits] = useState<Hit[]>([]);
  const [searching, setSearching] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  useEffect(() => { // the caret after what was typed in the header box
    const el = input.current;
    if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
  }, []);

  useEffect(() => {
    const text = q.trim();
    if (text.length < 2) { setHits([]); setSearching(false); return; }
    setSearching(true);
    let live = true;
    const t = setTimeout(() => {
      api.searchAtlas(text, "main", null, "dm")
        .then((h) => { if (live) setHits(h.slice(0, 8)); })
        .catch(() => { if (live) setHits([]); })
        .finally(() => { if (live) setSearching(false); });
    }, 180);
    return () => { live = false; clearTimeout(t); };
  }, [q]);

  const done = (fn: () => void) => () => { onClose(); fn(); };

  const items = useMemo<Item[]>(() => {
    const text = q.trim();
    const out: Item[] = [];
    // what to do
    if (writable) {
      out.push({
        id: "do:note", group: "Do", icon: Plus,
        label: text ? `Jot down “${text}”` : "Jot down a note",
        hint: "A person, place or happening in a sentence, added to canon after you check it",
        words: "new quick note capture add write", run: done(() => onQuickNote(text)),
      });
      out.push({ id: "do:forecast", group: "Do", icon: Play, label: "Start a forecast",
        hint: "Let the world move on after a session", words: "new forecast simulate days run",
        run: done(() => navigate({ page: "play", forecast: "new" })) });
      out.push({ id: "do:faction", group: "Do", icon: Users, label: "New faction",
        hint: "A guild, house, cult or realm", words: "add create realm guild",
        run: done(() => {
          void askNewFaction("", "main", null).then((f) => { if (f) navigate({ page: "world", place: f.id }); });
        }) });
      out.push({ id: "do:calendar", group: "Do", icon: CalendarDays, label: "Calendar and today's date",
        hint: "Set the party's day, months and festivals", words: "date day today time",
        run: done(() => window.dispatchEvent(new Event(CALENDAR_EVENT))) });
    }
    out.push({ id: "do:new-world", group: "Do", icon: Sparkles, label: "Start a new world", words: "campaign create wizard",
      run: done(() => navigate({ page: "new" })) });
    if (tabletop) {
      out.push({ id: "do:tabletop", group: "Do", icon: ExternalLink, label: "Open your tabletop",
        hint: "The DM's screen, in a new tab", words: "table battle maps tokens",
        run: done(() => window.open(`${tabletop.replace(/\/$/, "")}/dm`, "_blank", "noreferrer")) });
    }
    for (const l of LOOKS) {
      out.push({ id: `look:${l.id}`, group: "Do", icon: Settings, label: `Look: ${l.name}`, hint: l.hint,
        words: "theme colours colors dark light switch", run: done(() => setLook(l.id)) });
    }
    // where to go
    for (const p of PAGES) {
      out.push({ id: `go:${p.label}`, group: "Go to", label: p.label, hint: p.hint, words: p.words,
        icon: p.to.page === "history" ? Undo2 : undefined, run: done(() => navigate(p.to)) });
    }
    if (admin) out.push({ id: "go:machines", group: "Go to", label: "Helper machines", words: "admin helpers farm",
      run: done(() => navigate({ page: "machines" })) });
    const forecasts = branches.filter((b) => b.is_forecast)
      .sort((a, b) => (b.run?.created_at ?? "").localeCompare(a.run?.created_at ?? ""));
    for (const b of forecasts) {
      const label = b.run ? `Forecast: session ${b.run.session_number}, days ${b.run.start_day}–${b.run.end_day}` : `Forecast: ${b.name}`;
      out.push({ id: `fc:${b.name}`, group: "Forecasts", label, hint: b.run?.summary || undefined,
        words: `briefing ${b.name} ${b.live?.status ?? ""}`, run: done(() => navigate({ page: "play", forecast: b.name })) });
    }
    for (const w of worlds) {
      if (w.id === active?.id) continue;
      out.push({ id: `world:${w.id}`, group: "Worlds", label: `Open world: ${w.label}`, words: "switch campaign",
        hint: w.writable ? undefined : "read-only", run: done(() => onSwitchWorld(w.id)) });
    }
    if (!text) { // a short list to start from: the pages, then the actions, the newest forecasts
      const firstForecasts = new Set(forecasts.slice(0, 3).map((b) => `fc:${b.name}`));
      return [
        ...out.filter((i) => i.group === "Go to"),
        ...out.filter((i) => i.group === "Do" && !i.id.startsWith("look:")),
        ...out.filter((i) => firstForecasts.has(i.id)),
      ];
    }
    const note = out.filter((i) => i.id === "do:note");
    const ranked = out.filter((i) => i.id !== "do:note")
      .map((i, n) => ({ i, n, s: Math.max(score(text, i.label) * 2, score(text, `${i.label} ${i.words ?? ""}`)) }))
      .filter((r) => r.s > 0)
      .sort((a, b) => b.s - a.s || a.n - b.n);
    const found: Item[] = hits.map((h) => ({
      id: `hit:${h.id}`, group: "In the world", label: h.name,
      hint: [h.kind || HIT_KIND[h.type] || h.type, h.where].filter(Boolean).join(" · "),
      run: done(() => navigate({ page: "world", place: h.id })),
    }));
    // a command that matches well (a page or action by its name) goes first; else the world's own things do
    const strong = ranked.filter((r) => r.s >= 6 * text.split(/\s+/).length).map((r) => r.i);
    const weak = ranked.filter((r) => r.s < 6 * text.split(/\s+/).length).map((r) => r.i);
    return grouped([...strong, ...found, ...weak, ...note]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, hits, branches, worlds, active, writable, admin, tabletop]);

  useEffect(() => { setAt(0); }, [q, hits]);
  useEffect(() => {
    list.current?.querySelector(`[data-i="${at}"]`)?.scrollIntoView({ block: "nearest" });
  }, [at]);

  const key = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setAt((i) => Math.min(i + 1, items.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAt((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Home" && e.ctrlKey) { e.preventDefault(); setAt(0); }
    else if (e.key === "End" && e.ctrlKey) { e.preventDefault(); setAt(items.length - 1); }
    else if (e.key === "Enter" && items[at]) { e.preventDefault(); items[at].run(); }
  };

  let lastGroup = "";
  const rows: ReactNode[] = [];
  items.forEach((it, i) => {
    if (it.group !== lastGroup) {
      lastGroup = it.group;
      rows.push(<li key={`g:${it.group}`} role="presentation"
        className="px-2 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-ink-400">{it.group}</li>);
    }
    rows.push(
      <li key={it.id} id={`palette-${i}`} data-i={i} role="option" aria-selected={i === at}>
        <button type="button" tabIndex={-1} onClick={it.run} onMouseMove={() => at !== i && setAt(i)}
          className={cx("tap flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left text-sm",
            i === at ? "bg-ink-800 text-ink-100" : "text-ink-200")}>
          <span className="w-4 shrink-0 text-ink-400">{it.icon && <Icon of={it.icon} />}</span>
          <span className="min-w-0 truncate">{it.label}</span>
          {it.hint && <span className="ml-auto min-w-0 shrink truncate pl-2 text-right text-xs text-ink-400">{it.hint}</span>}
        </button>
      </li>,
    );
  });

  return (
    <Dialog open onClose={onClose} top className="max-w-xl"
      title={<>Go to or do <span className="ml-1 font-sans text-xs text-ink-400">{PALETTE_KEY}</span></>}
      description={writable ? undefined : "This world is read-only: you can look anywhere, but not change it."}>
      <div className="relative">
        <Icon of={Search} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-400" />
        <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={key}
          role="combobox" aria-expanded aria-controls="palette-list" aria-autocomplete="list"
          aria-activedescendant={items[at] ? `palette-${at}` : undefined}
          aria-label="Search pages, forecasts, places, people and things, or what to do"
          placeholder="A page, a name, or what to do…"
          className="w-full rounded-lg border border-ink-600 bg-ink-950 py-2 pl-8 pr-3 text-base text-ink-100 placeholder:text-ink-400 focus:border-ember-500 focus:outline-none md:text-sm" />
      </div>
      <ul id="palette-list" ref={list} role="listbox" aria-label="Results"
        className="mt-2 max-h-[min(26rem,calc(80dvh-var(--tabbar)-8rem))] overflow-y-auto">
        {rows}
        {!items.length && !searching && <li className="px-2 py-3 text-sm text-ink-400">Nothing by that name.</li>}
        {searching && <li className="px-2 py-1 text-xs text-ink-400">Looking in the world…</li>}
      </ul>
      <div className="mt-2 hidden gap-3 border-t border-ink-800 pt-2 text-[11px] text-ink-400 md:flex">
        <span>↑ ↓ to move</span><span>Enter to open</span><span>Esc to close</span>
      </div>
    </Dialog>
  );
}
