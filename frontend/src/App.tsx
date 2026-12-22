import { lazy, Suspense, useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { api, Branch, Campaign, Health, Me } from "./api";
import { JobTray, StatusMenu } from "./JobTray";
import { QuickCapture } from "./views/QuickCapture";
import { Palette, PALETTE_KEY } from "./Palette";
import { Assistant } from "./views/Assistant";
import { LibraryTab, navigate, parse, Route } from "./route";
import { Button, cx } from "./ui";
import History from "./views/History";
import Machines from "./views/Machines";
import Codex from "./views/Codex";
import CardPage from "./views/CardPage";
import Homebrew from "./views/Homebrew";
import Ingest from "./views/Ingest";
import NewWorld from "./views/NewWorld";
import Play from "./views/Play";
import Session from "./views/Session";
import CalendarDialog from "./views/CalendarDialog";
import { CALENDAR_EVENT } from "./views/cardParts";
import { Dialog, Toaster, toast } from "./dialogs";
import { CalendarDays, Check, ChevronDown, GameIcon, Icon, Plus, Search, Sparkles, Users } from "./icons";

// MapLibre is large: load the atlas only when World opens
const Atlas = lazy(() => import("./views/Atlas"));

/** Line icons for the phone's tab bar (24 x 24, drawn with the current colour). */
const ICONS: Record<string, string> = {
  session: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 3v18M4 7.5l16 9M20 7.5l-16 9",
  play: "M4 5h16v11H4zM9 20h6M12 16v4",
  world: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  codex: "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM5 17a3 3 0 0 1 3-3h11",
  library: "M4 4h4v16H4zM10 4h4v16h-4zM16 5l3.5-1 2.5 15-3.5 1z",
  assistant: "M4 5h16v11H9l-5 4z",
};
const NAV: { page: "session" | "play" | "world" | "codex" | "library" | "assistant"; label: string; title: string; to: Route }[] = [
  { page: "session", label: "Session", title: "Run the game night: who's here, the table, what just happened", to: { page: "session" } },
  { page: "play", label: "Play", title: "Forecast a session, read the briefing, merge it into canon", to: { page: "play" } },
  { page: "world", label: "World", title: "The atlas: places, realms and people, on any day", to: { page: "world" } },
  { page: "codex", label: "Codex", title: "Everyone and everything as lists: people, factions, places, creatures and things", to: { page: "codex", tab: "people" } },
  { page: "library", label: "Library", title: "Ingest notes and files; your homebrew catalogue", to: { page: "library", tab: "ingest" } },
  { page: "assistant", label: "Assistant", title: "Ask about your world, or have changes proposed for you to review", to: { page: "assistant" } },
];
const LIBRARY: { tab: LibraryTab; label: string }[] = [
  { tab: "ingest", label: "Ingest notes and files" },
  { tab: "homebrew", label: "Homebrew catalogue" },
];

export default function App() {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash));
  const [health, setHealth] = useState<Health | null>(null);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [me, setMe] = useState<Me | null>(null);
  const [sharing, setSharing] = useState(false);
  const [dating, setDating] = useState(false);
  useEffect(() => {
    const open = () => setDating(true);
    window.addEventListener(CALENDAR_EVENT, open);
    return () => window.removeEventListener(CALENDAR_EVENT, open);
  }, []);
  const [copying, setCopying] = useState(false);
  const active = campaigns.find((c) => c.id === health?.campaign) ?? null;
  const navPage = route.page === "card" ? "codex" : route.page;  // a card's own page sits with the codex

  useEffect(() => {
    const on = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const refresh = useCallback(() => {
    api.branches().then(setBranches).catch(() => undefined);
  }, []);
  const refreshAll = useCallback(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    api.campaigns().then(setCampaigns).catch(() => undefined);
    api.me().then(setMe).catch(() => undefined);
    refresh();
  }, [refresh]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const switchCampaign = async (id: string) => {
    await api.activateCampaign(id);
    navigate(route.page === "play" ? { page: "play" } : { page: "world" });
    refreshAll();
  };
  const copyActive = async () => {
    if (!active) return;
    setCopying(true);
    try {
      await api.copyCampaign(active.id);
      refreshAll();
    } catch (e) {
      toast(`Couldn't copy the world: ${e instanceof Error ? e.message : e}`, { tone: "error" });
    } finally {
      setCopying(false);
    }
  };

  // ＋ New: jot something down (on a world you can change); Ctrl/⌘+K or the search box: the palette (any world)
  const [capturing, setCapturing] = useState<string | false>(false);
  const [palette, setPalette] = useState<string | false>(false);
  const canWrite = !!active?.writable;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (capturing === false) setPalette((p) => (p === false ? "" : false));
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [capturing]);

  // Poll while any forecast is running so lists stay live.
  useEffect(() => {
    if (!branches.some((b) => b.live?.status === "running" || b.live?.status === "queued")) return;
    const t = setInterval(refresh, 1500);
    return () => clearInterval(t);
  }, [branches, refresh]);

  return (
    <div className="min-h-full">
      {/* Phones: a compact header that scrolls away (the atlas needs the height); wide screens: sticky */}
      <header className="relative z-30 border-b border-ink-800 bg-ink-950/90 pt-[env(safe-area-inset-top)] backdrop-blur lg:sticky lg:top-0">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-x-3 gap-y-2 px-[max(0.75rem,env(safe-area-inset-left))] py-2 sm:gap-x-6 sm:px-5 sm:py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="text-xl text-ember-300" aria-hidden><GameIcon name="lantern-flame" /></span>
            <div className="min-w-0">
              <div className="hidden truncate font-display text-base leading-tight text-ink-100 sm:block sm:text-lg">Living World Engine</div>
              <div className="hidden text-[11px] uppercase tracking-[0.18em] text-ink-400 sm:block">DM Dashboard</div>
            </div>
          </div>
          <nav aria-label="Main" className="order-last hidden w-full gap-1 md:flex lg:order-none lg:w-auto lg:flex-1">
            {NAV.map((n) => (
              <button key={n.page} type="button" onClick={() => navigate(n.to)} title={n.title}
                aria-current={navPage === n.page ? "page" : undefined}
                className={cx("rounded-lg px-3 py-1.5 text-sm transition",
                  navPage === n.page ? "bg-ink-800 text-ember-300 ring-1 ring-ink-600" : "text-ink-300 hover:bg-ink-900 hover:text-ink-100")}>
                {n.label}
              </button>
            ))}
          </nav>
          <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2 text-xs lg:ml-0">
            <input type="search" value="" onChange={(e) => setPalette(e.target.value)} onClick={() => setPalette("")}
              aria-label={`Search or do something (${PALETTE_KEY})`} placeholder={`Search or do…  ${PALETTE_KEY}`}
              className="hidden w-44 rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-ink-100 placeholder:text-ink-400 focus:border-ember-500 focus:outline-none md:block xl:w-56" />
            <button type="button" onClick={() => setPalette("")} aria-label="Search or do something" title={`Search or do something (${PALETTE_KEY})`}
              className="tap rounded-md px-2 py-1 text-ink-300 hover:bg-ink-800 hover:text-ink-100 md:hidden"><Icon of={Search} className="size-4" /></button>
            {canWrite && (
              <button type="button" onClick={() => setCapturing("")} title="Jot down a person, place or happening in a sentence"
                className="rounded-md bg-ember-500/15 px-2 py-1 text-ember-300 ring-1 ring-ember-500/40 hover:bg-ember-500/25"><Icon of={Plus} /> New</button>
            )}
            {campaigns.length > 0 && health && (
              <CampaignMenu campaigns={campaigns} health={health} me={me} active={active} copying={copying}
                onSwitch={switchCampaign} onCopy={copyActive} onShare={() => setSharing(true)} onCalendar={() => setDating(true)} />
            )}
            {health?.vtt_public_url && (
              <a href={`${health.vtt_public_url.replace(/\/$/, "")}/dm`} target="_blank" rel="noreferrer"
                className="rounded-md px-2 py-1 text-ink-300 hover:bg-ink-800 hover:text-ink-100" title="Your virtual tabletop" aria-label="Open your tabletop">
                <GameIcon name="dice-twenty-faces-twenty" /><span className="hidden sm:inline"> Tabletop ↗</span>
              </a>
            )}
            <JobTray
              onOpenPlace={(place, branch) => navigate({ page: "world", place, forecast: branch !== "main" ? branch : undefined })}
              onOpenForecast={(branch) => { refresh(); navigate({ page: "play", forecast: branch }); }} />
            <StatusMenu health={health} me={me} />
          </div>
        </div>
      </header>
      {active && !active.writable && (
        <div className="border-b border-ember-600/40 bg-ember-600/15">
          <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-x-3 gap-y-1.5 px-3 py-2 text-xs text-ember-300 sm:px-5 sm:text-sm">
            <span>You can look around <b>{campaignName(active, health, me)}</b>, but not change it. Make your own copy to
              run forecasts, ingest notes and mark what the party knows.</span>
            <Button variant="primary" className="py-1" disabled={copying} onClick={copyActive}>
              {copying ? "Copying…" : <><Icon of={Sparkles} /> Make my own copy</>}
            </Button>
          </div>
        </div>
      )}
      {capturing !== false && <QuickCapture initial={capturing} onClose={() => setCapturing(false)} onChanged={refresh} />}
      {palette !== false && (
        <Palette initial={palette} onClose={() => setPalette(false)} branches={branches} worlds={campaigns} active={active}
          writable={canWrite} admin={!!me?.admin} tabletop={health?.vtt_public_url}
          onQuickNote={(text) => setCapturing(text)} onSwitchWorld={switchCampaign} />
      )}
      {sharing && active && <ShareDialog campaign={active} me={me} onClose={() => { setSharing(false); refreshAll(); }} />}
      {dating && <CalendarDialog onClose={() => setDating(false)} />}
      {/* remount every view when the campaign changes so nothing shows the previous world */}
      <main key={health?.campaign ?? "none"} className="mx-auto max-w-[1500px] px-3 pb-[calc(1rem+var(--tabbar))] pt-4 sm:px-5 sm:pt-6 md:pb-6">
        {route.page === "session" && <Session health={health} writable={canWrite} onChanged={refresh} />}
        {route.page === "play" && (
          <Play branches={branches} health={health} forecast={route.forecast} onChanged={refresh} writable={canWrite} />
        )}
        {route.page === "world" && (
          <Suspense fallback={<div className="text-sm text-ink-400">Loading the atlas…</div>}>
            <Atlas branches={branches} route={route} writable={canWrite} />
          </Suspense>
        )}
        {route.page === "library" && (
          <div className="space-y-4">
            <nav aria-label="Library" className="flex gap-1 border-b border-ink-800">
              {LIBRARY.map((l) => (
                <button key={l.tab} type="button" onClick={() => navigate({ page: "library", tab: l.tab })}
                  aria-current={route.tab === l.tab ? "page" : undefined}
                  className={cx("border-b-2 px-3 py-2 text-sm transition",
                    route.tab === l.tab ? "border-ember-400 text-ember-300" : "border-transparent text-ink-400 hover:text-ink-200")}>
                  {l.label}
                </button>
              ))}
            </nav>
            {route.tab === "ingest" ? <Ingest branches={branches} health={health} onChanged={refresh} /> : <Homebrew />}
          </div>
        )}
        {route.page === "codex" && <Codex tab={route.tab} branches={branches} writable={canWrite} />}
        {route.page === "card" && <CardPage route={route} writable={canWrite} />}
        {route.page === "history" && <History onChanged={refresh} />}
        {route.page === "machines" && <Machines me={me} />}
        {route.page === "assistant" && active && <Assistant world={active.id} writable={canWrite} onChanged={refresh} />}
        {route.page === "new" && <NewWorld onSwitched={() => { refreshAll(); navigate({ page: "world" }); }} />}
      </main>
      <Toaster />
      {/* Phones: the pages along the bottom, in reach of a thumb, above the home bar */}
      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 flex border-t border-ink-700 bg-ink-950/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden">
        {NAV.map((n) => (
          <button key={n.page} type="button" onClick={() => navigate(n.to)}
            aria-current={navPage === n.page ? "page" : undefined}
            className={cx("flex min-h-[3.75rem] flex-1 flex-col items-center justify-center gap-0.5 text-[11px]",
              navPage === n.page ? "text-ember-300" : "text-ink-400")}>
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
              <path d={ICONS[n.page]} />
            </svg>
            {n.label}
          </button>
        ))}
      </nav>
    </div>
  );
}

/** The world you have open, and what you can do with worlds: switch, start a new one, copy, share, see canon's
 * history. */
function CampaignMenu({ campaigns, health, me, active, copying, onSwitch, onCopy, onShare, onCalendar }: {
  campaigns: Campaign[]; health: Health; me: Me | null; active: Campaign | null; copying: boolean;
  onSwitch: (id: string) => void; onCopy: () => void; onShare: () => void; onCalendar: () => void;
}) {
  const [open, setOpen] = useState(false);
  // phones: the menu spans the screen under the button. The header's blur makes it the box a fixed menu is placed
  // in, so the top is measured from the header; the room is what's left above the tab bar.
  const [place, setPlace] = useState({ below: 0, room: 0 });
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open]);
  const pick = (fn: () => void) => () => { setOpen(false); fn(); };
  const item = "block w-full rounded-md px-2.5 py-1.5 text-left text-sm text-ink-200 hover:bg-ink-800 hover:text-ink-100";
  return (
    <div ref={box} className="relative">
      <button type="button" aria-expanded={open} aria-haspopup="menu"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const top = e.currentTarget.closest("header")?.getBoundingClientRect().top ?? 0;
          setPlace({ below: r.bottom - top + 8, room: window.innerHeight - r.bottom - 88 });
          setOpen(!open);
        }}
        title="Your world: switch, start a new one, copy, share, canon's history"
        className="flex max-w-[16rem] items-center gap-1.5 rounded-md border border-ink-600 bg-ink-900 px-2.5 py-1 text-xs text-ink-100 hover:border-ink-500">
        <span className="truncate">{active ? campaignName(active, health, me) : "Choose a world"}</span>
        <Icon of={ChevronDown} className="text-ink-400" />
      </button>
      {open && (
        <div role="menu" style={{ "--below": `${place.below}px`, "--room": `${Math.max(place.room, 160)}px` } as CSSProperties}
          className="fixed inset-x-3 top-[var(--below)] z-40 max-h-[var(--room)] overflow-y-auto rounded-xl sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:max-h-none sm:w-[19rem] sm:overflow-visible border border-ink-700 bg-ink-900 p-1.5 shadow-2xl shadow-black/60">
          <div className="px-2.5 pb-1 pt-1 text-[11px] font-medium uppercase tracking-wide text-ink-400">Worlds</div>
          <div className="max-h-64 overflow-y-auto">
            {campaigns.map((c) => (
              <button key={c.id} type="button" role="menuitemradio" aria-checked={c.id === health.campaign}
                className={cx(item, "flex items-center gap-2")} onClick={pick(() => { if (c.id !== health.campaign) onSwitch(c.id); })}>
                <span aria-hidden className={cx("w-3 text-ember-300", c.id === health.campaign ? "" : "invisible")}><Icon of={Check} /></span>
                <span className="truncate">{campaignName(c, health, me)}</span>
                {c.demo && <span className="ml-auto text-[11px] text-ink-400">read-only</span>}
              </button>
            ))}
          </div>
          <div className="my-1 border-t border-ink-800" />
          <button type="button" role="menuitem" className={item} onClick={pick(() => navigate({ page: "new" }))}><Icon of={Plus} /> New world…</button>
          {active && (
            <button type="button" role="menuitem" className={item} disabled={copying} onClick={pick(onCopy)}>
              {copying ? "Copying…" : `Make my own copy of ${campaignName(active, health, me)}`}
            </button>
          )}
          {me?.multi_user && active?.manageable && (
            <button type="button" role="menuitem" className={item} onClick={pick(onShare)}>
              <Icon of={Users} /> Share with co-DMs{active.shared.length ? ` (${active.shared.length})` : ""}…
            </button>
          )}
          {active?.writable && (
            <button type="button" role="menuitem" className={item} onClick={pick(onCalendar)}><Icon of={CalendarDays} /> Calendar…</button>
          )}
          <button type="button" role="menuitem" className={item} onClick={pick(() => navigate({ page: "history" }))}>
            Canon history and undo
          </button>
        </div>
      )}
    </div>
  );
}

function campaignName(c: Campaign, health: Health | null, me: Me | null): string {
  const name = c.label === "Living World" ? `Greywater demo${health && c.id !== health.default_campaign ? ` (${c.id})` : ""}` : c.label;
  if (!me?.multi_user || c.demo || c.role === "owner") return name;
  return c.owner ? `${name} · ${c.owner}'s` : name;
}

/** Who else may open and change this world. */
function ShareDialog({ campaign, me, onClose }: { campaign: Campaign; me: Me | null; onClose: () => void }) {
  const [known, setKnown] = useState<{ name: string; display: string }[]>([]);
  const [chosen, setChosen] = useState<string[]>(campaign.shared);
  const [extra, setExtra] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.users().then(setKnown).catch(() => undefined);
  }, []);
  const people = [...known.filter((u) => u.name !== campaign.owner && u.name !== me?.name),
    ...chosen.filter((n) => !known.some((u) => u.name === n)).map((n) => ({ name: n, display: n }))];
  const toggle = (n: string) => setChosen((c) => (c.includes(n) ? c.filter((x) => x !== n) : [...c, n]));
  const save = async () => {
    const add = extra.split(/[,\s]+/).map((x) => x.trim()).filter(Boolean);
    try {
      await api.shareCampaign(campaign.id, [...new Set([...chosen, ...add])]);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <Dialog open onClose={onClose} title={`Share “${campaign.label}”`}
      description="People you share with can open this world and change it, like a co-DM. Each of them still has their own tabletop."
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" onClick={save}>Save</Button>
      </>}>
        <div className="max-h-64 space-y-1 overflow-auto">
          {people.length === 0 && <div className="text-sm text-ink-400">Nobody else has signed in yet: add them by username below.</div>}
          {people.map((u) => (
            <label key={u.name} className="flex items-center gap-2 rounded px-2 py-1 text-sm text-ink-100 hover:bg-ink-800">
              <input type="checkbox" checked={chosen.includes(u.name)} onChange={() => toggle(u.name)} />
              {u.display} {u.display !== u.name && <span className="text-xs text-ink-400">{u.name}</span>}
            </label>
          ))}
        </div>
        <input value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="Other usernames (comma separated)"
          className="mt-3 w-full rounded-md border border-ink-600 bg-ink-950 px-2 py-1.5 text-sm text-ink-100 focus:border-ember-500 focus:outline-none" />
        {error && <div className="mt-2 text-sm text-rose-300">{error}</div>}
    </Dialog>
  );
}
