import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { api, Branch, Campaign, Health, Me } from "./api";
import { Badge, Button, cx } from "./ui";
import Branches from "./views/Branches";
import Briefing from "./views/Briefing";
import Forecaster from "./views/Forecaster";
import Homebrew from "./views/Homebrew";
import Ingest from "./views/Ingest";
import NewWorld from "./views/NewWorld";
import TimeTravel from "./views/TimeTravel";

// MapLibre is large: load the atlas only when its tab opens
const Atlas = lazy(() => import("./views/Atlas"));

type View = "forecast" | "briefing" | "atlas" | "branches" | "time" | "ingest" | "homebrew" | "new";
const NAV: { id: View; label: string }[] = [
  { id: "forecast", label: "Session Forecaster" },
  { id: "briefing", label: "DM Briefing" },
  { id: "atlas", label: "World Atlas" },
  { id: "branches", label: "Branches" },
  { id: "time", label: "Time Travel" },
  { id: "ingest", label: "Ingest" },
  { id: "homebrew", label: "Homebrew" },
  { id: "new", label: "✦ New World" },
];

function initialView(): View {
  const h = window.location.hash.replace("#", "") as View;
  return NAV.some((n) => n.id === h) ? h : "forecast";
}

export default function App() {
  const [view, setView] = useState<View>(initialView);
  const [health, setHealth] = useState<Health | null>(null);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [me, setMe] = useState<Me | null>(null);
  const [sharing, setSharing] = useState(false);
  const [copying, setCopying] = useState(false);
  const active = campaigns.find((c) => c.id === health?.campaign) ?? null;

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
    setSelected(null);
    refreshAll();
  };
  const copyActive = async () => {
    if (!active) return;
    setCopying(true);
    try {
      await api.copyCampaign(active.id);
      setSelected(null);
      refreshAll();
    } catch (e) {
      window.alert(`Couldn't copy the world: ${e instanceof Error ? e.message : e}`);
    } finally {
      setCopying(false);
    }
  };

  // Poll while any forecast is running so lists stay live.
  useEffect(() => {
    if (!branches.some((b) => b.live?.status === "running" || b.live?.status === "queued")) return;
    const t = setInterval(refresh, 1500);
    return () => clearInterval(t);
  }, [branches, refresh]);

  const go = (v: View) => {
    setView(v);
    window.location.hash = v;
  };
  const openBriefing = (b: string) => {
    setSelected(b);
    refresh();
    go("briefing");
  };

  return (
    <div className="min-h-full">
      {/* Phones: a compact header that scrolls away (the atlas needs the height); wide screens: sticky */}
      <header className="z-10 border-b border-ink-800 bg-ink-950/90 backdrop-blur lg:sticky lg:top-0">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-x-6 gap-y-2 px-3 py-2 sm:px-5 sm:py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="text-xl">🕯️</span>
            <div className="min-w-0">
              <div className="truncate font-display text-base leading-tight text-ink-100 sm:text-lg">Living World Engine</div>
              <div className="hidden text-[11px] uppercase tracking-[0.18em] text-ink-400 sm:block">DM Forecast Dashboard</div>
            </div>
          </div>
          {/* below lg: its own full-width row that swipes sideways instead of wrapping onto several lines */}
          <nav className="scroll-thin order-last -mx-3 flex w-[calc(100%+1.5rem)] flex-nowrap gap-1 overflow-x-auto px-3 pb-0.5 sm:-mx-5 sm:w-[calc(100%+2.5rem)] sm:px-5 lg:order-none lg:mx-0 lg:w-auto lg:flex-1 lg:flex-wrap lg:overflow-visible lg:px-0 lg:pb-0">
            {NAV.map((n) => (
              <button
                key={n.id}
                onClick={() => go(n.id)}
                className={cx(
                  "shrink-0 whitespace-nowrap rounded-lg px-3 py-1.5 text-sm transition",
                  view === n.id ? "bg-ink-800 text-ember-300 ring-1 ring-ink-600" : "text-ink-300 hover:bg-ink-900 hover:text-ink-100",
                )}
              >
                {n.label}
              </button>
            ))}
          </nav>
          <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2 text-xs lg:ml-0">
            {campaigns.length > 0 && health && (
              <select
                title="Campaign (each world is its own database)"
                className="max-w-[11rem] truncate rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-ink-100 focus:border-ember-500 focus:outline-none sm:max-w-xs"
                value={health.campaign}
                onChange={(e) => switchCampaign(e.target.value)}
              >
                {campaigns.map((c) => <option key={c.id} value={c.id}>{campaignName(c, health, me)}</option>)}
              </select>
            )}
            {me?.multi_user && active?.manageable && (
              <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setSharing(true)}
                title="Let other people open and change this world (co-DMs)">
                👥 Share{active.shared.length ? ` (${active.shared.length})` : ""}
              </Button>
            )}
            {health?.vtt_public_url && (
              <a href={`${health.vtt_public_url.replace(/\/$/, "")}/dm`} target="_blank" rel="noreferrer"
                className="rounded-md px-2 py-1 text-ink-300 hover:bg-ink-800 hover:text-ink-100" title="Your virtual tabletop">
                🎲 Tabletop ↗
              </a>
            )}
            {me?.multi_user && <Badge tone={me.admin ? "violet" : "neutral"} title={me.name}>{me.display}</Badge>}
            {health ? (
              <span className="hidden items-center gap-2 md:flex">
                <Badge tone={health.terminusdb.ok ? "green" : "red"} title={health.terminusdb.error}>
                  TerminusDB {health.terminusdb.ok ? health.terminusdb.version : "down"}
                </Badge>
                <Badge tone={health.mock_llm ? "violet" : "blue"}>{health.mock_llm ? "MOCK_LLM" : health.llm_model}</Badge>
              </span>
            ) : (
              <Badge tone="red">backend unreachable</Badge>
            )}
          </div>
        </div>
      </header>
      {active && !active.writable && (
        <div className="border-b border-ember-600/40 bg-ember-600/15">
          <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-x-3 gap-y-1.5 px-3 py-2 text-xs text-ember-300 sm:px-5 sm:text-sm">
            <span>You can look around <b>{campaignName(active, health, me)}</b>, but not change it. Make your own copy to
              run forecasts, ingest notes and mark what the party knows.</span>
            <Button variant="primary" className="py-1" disabled={copying} onClick={copyActive}>
              {copying ? "Copying…" : "✦ Make my own copy"}
            </Button>
          </div>
        </div>
      )}
      {sharing && active && <ShareDialog campaign={active} me={me} onClose={() => { setSharing(false); refreshAll(); }} />}
      {/* remount every view when the campaign changes so nothing shows the previous world */}
      <main key={health?.campaign ?? "none"} className="mx-auto max-w-[1500px] px-3 py-4 sm:px-5 sm:py-6">
        {view === "forecast" && <Forecaster health={health} onOpenBriefing={openBriefing} onChanged={refresh} />}
        {view === "briefing" && <Briefing branches={branches} selected={selected} onSelect={setSelected} onChanged={refresh} />}
        {view === "atlas" && (
          <Suspense fallback={<div className="text-sm text-ink-400">Loading the atlas…</div>}>
            <Atlas branches={branches} />
          </Suspense>
        )}
        {view === "branches" && <Branches branches={branches} onChanged={refresh} onOpenBriefing={openBriefing} />}
        {view === "time" && <TimeTravel branches={branches} />}
        {view === "ingest" && <Ingest branches={branches} health={health} onChanged={refresh} />}
        {view === "homebrew" && <Homebrew />}
        {view === "new" && <NewWorld onSwitched={() => { refreshAll(); go("atlas"); }} />}
      </main>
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
    <div className="fixed inset-0 z-30 grid place-items-center bg-black/60 p-4" onClick={onClose}>
      <div className="w-full max-w-md rounded-xl border border-ink-700 bg-ink-900 p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="font-display text-lg text-ink-100">Share “{campaign.label}”</h2>
        <p className="mt-1 text-sm text-ink-300">
          People you share with can open this world and change it, like a co-DM. Each of them still has their own tabletop.
        </p>
        <div className="mt-4 max-h-64 space-y-1 overflow-auto">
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
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={save}>Save</Button>
        </div>
      </div>
    </div>
  );
}
