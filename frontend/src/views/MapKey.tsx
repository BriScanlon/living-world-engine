import { useState } from "react";
import { GameIcon, Icon, X } from "../icons";

/** The atlas's key: what the dots, lines, colours and pictures on the globe mean. A small button in the map's corner
 * opens it; it follows the look (data colours or parchment) and the view (DM or party), and remembers being open.
 * Colours here are the globe layers' own (Atlas.tsx): change them together. */

type Look = "data" | "colour" | "ink";

const BIOMES: [string, string][] = [
  ["Grassland", "#c8d68f"], ["Savanna", "#d2d082"], ["Hot desert", "#fbe79f"], ["Cold desert", "#b5b887"],
  ["Deciduous forest", "#29bc56"], ["Temperate rainforest", "#409c43"], ["Tropical forest", "#b6d95d"],
  ["Rainforest", "#7dcb35"], ["Taiga", "#4b6b32"], ["Tundra", "#96784b"], ["Wetland", "#0b9131"], ["Glacier", "#d5e7eb"],
];

const EVENTS: [string, string][] = [
  ["The party's doings", "#f0ad4e"], ["Fights and deaths", "#f43f5e"], ["Factions' moves", "#a78bfa"],
  ["Goals reached", "#34d399"], ["Goals advanced", "#7d8796"], ["Other events", "#e6eaf0"],
];

/** Pictures for places close in (zoom 13+), one line per picture. */
const ICONS: [string, string][] = [
  ["🍺", "tavern, brewery"], ["🛏️", "inn"], ["🏛️", "temple"], ["⛪", "chapel"], ["🕯️", "shrine"], ["🧺", "shop"],
  ["⚖️", "market"], ["⚒️", "smithy"], ["📜", "guildhall"], ["🏡", "manor"], ["👑", "palace"], ["🏰", "castle, keep"],
  ["🛡️", "fort"], ["🗼", "tower"], ["⚔️", "barracks"], ["⚓", "docks"], ["📦", "warehouse"], ["🗝️", "hideout"],
  ["🐉", "lair"], ["⛏", "dungeon, mine"], ["🕳️", "cave"], ["🏚️", "ruin"], ["⛺", "camp"], ["🗿", "landmark"],
  ["🌾", "mill, granary"], ["🐎", "stables"], ["📚", "library, school"], ["🪦", "graveyard"], ["🎭", "theatre"],
  ["🥊", "arena"], ["♨️", "bathhouse"], ["🔨", "workshop"], ["🌳", "park"], ["🌉", "bridge"], ["🐄", "farm"], ["🏠", "house"],
];

const PACES: [string, string][] = [
  ["Road", "full pace"], ["Meadow, grassland, savanna", "¾"], ["Woods, hills, desert", "½"],
  ["Rainforest, taiga", "⅓–⅖"], ["Marsh, fen", "⅓"], ["Mountains, ice", "¼"], ["Sea", "by ship, day and night"],
];

function Dot({ color, size = 10, ring, opacity = 1 }: { color: string; size?: number; ring?: string; opacity?: number }) {
  return (
    <span className="inline-flex w-5 shrink-0 justify-center">
      <span className="inline-block rounded-full"
        style={{ width: size, height: size, background: color, opacity, boxShadow: `0 0 0 ${ring ? 2 : 1}px ${ring ?? "#0d0f12"}` }} />
    </span>
  );
}

function Line({ color, width = 2, dash, opacity = 1 }: { color: string; width?: number; dash?: string; opacity?: number }) {
  return (
    <svg width="20" height="10" className="shrink-0" aria-hidden>
      <line x1="1" y1="5" x2="19" y2="5" stroke={color} strokeWidth={width} strokeDasharray={dash} strokeLinecap="round" opacity={opacity} />
    </svg>
  );
}

function Swatch({ color, opacity = 1 }: { color: string; opacity?: number }) {
  return (
    <span className="inline-flex w-5 shrink-0 justify-center">
      <span className="inline-block h-3 w-4 rounded-sm ring-1 ring-black/40" style={{ background: color, opacity }} />
    </span>
  );
}

function Row({ mark, children }: { mark: React.ReactNode; children: React.ReactNode }) {
  return <li className="flex items-center gap-2">{mark}<span>{children}</span></li>;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-ink-400">{title}</h4>
      <ul className="space-y-1">{children}</ul>
    </section>
  );
}

/** Raw materials (atlas/resources.py): what a province is known for, on the map and in the key (Atlas.tsx
    colours provinces with these). */
export const MATERIALS: [string, string, string][] = [  // name, icon, colour
  ["grain", "🌾", "#e9d16b"], ["livestock", "🐄", "#b7d98b"], ["timber", "🪵", "#2f8f4e"], ["fish", "🐟", "#4aa3df"],
  ["stone", "🪨", "#9aa3ad"], ["iron", "⚒️", "#6b7280"], ["copper", "🟠", "#d97706"], ["tin", "🔘", "#cbd5e1"],
  ["silver", "🥈", "#e5e7eb"], ["gold", "🥇", "#facc15"], ["gems", "💎", "#c084fc"],
];

const OPEN_KEY = "lwe.atlasKeyOpen";

const FORTUNES: [string, string, string][] = [
  ["Thriving", "#34d399", "prices 10% under the book"], ["Steady", "#e6c07b", "prices as the book"],
  ["Poor", "#f97316", "prices +20%, thin stock"], ["Ruined", "#b91c1c", "prices +50%, little to buy"],
];

export function MapKey({ look, view, fortunes = false, resources = false, preset }: {
  look: Look; view: "dm" | "party"; fortunes?: boolean; resources?: boolean;
  /** the map preset on: [id, name, what it shows] */
  preset?: [string, string, string];
}) {
  const [open, setOpen] = useState(() => localStorage.getItem(OPEN_KEY) === "1");
  const toggle = (v: boolean) => { setOpen(v); localStorage.setItem(OPEN_KEY, v ? "1" : "0"); };
  const paper = look !== "data";

  if (!open) {
    return (
      <button type="button" onClick={() => toggle(true)} title="What the map's colours, lines and pictures mean"
        className="absolute bottom-8 left-2 z-10 rounded-lg bg-ink-950/85 px-2.5 py-1 text-xs font-medium text-ink-100 ring-1 ring-ink-700 hover:bg-ink-900">
        <GameIcon name="compass" /> Key{preset ? ` · ${preset[1]}` : ""}
      </button>
    );
  }
  return (
    <div className="absolute bottom-8 left-2 top-14 z-10 flex w-[min(19rem,calc(100%-1rem))] flex-col rounded-xl bg-ink-950/92 text-xs text-ink-200 shadow-xl ring-1 ring-ink-700">
      <div className="flex items-center justify-between border-b border-ink-800 px-3 py-2">
        <span className="font-semibold text-ink-100">Key</span>
        <span className="text-ink-400">{preset ? preset[1] : view === "party" ? "Party view" : "DM view"} · {paper ? (look === "ink" ? "Ink" : "Parchment") : "Data"}</span>
        <button type="button" onClick={() => toggle(false)} className="rounded px-1.5 text-ink-300 hover:text-ink-100" title="Close the key"><Icon of={X} /></button>
      </div>
      {preset && <p className="border-b border-ink-800 px-3 py-1.5 text-ink-300">{preset[2]}.</p>}
      <div className="space-y-3 overflow-y-auto px-3 py-2">
        {fortunes && (
          <Section title="Fortunes (towns and provinces)">
            {FORTUNES.map(([name, color, note]) => <Row key={name} mark={<Swatch color={color} opacity={0.8} />}>{name} <span className="text-ink-400">· {note}</span></Row>)}
            <li className="text-ink-400">Fights and conquest knock a place down; it recovers a little each day, and trade lifts it.</li>
          </Section>
        )}
        {resources && (
          <Section title="Resources (what a province is known for)">
            <li className="grid grid-cols-2 gap-x-2 gap-y-0.5">
              {MATERIALS.map(([name, icon, color]) => (
                <span key={name} className="flex items-center gap-1.5"><Swatch color={color} opacity={0.8} />{icon} {name}</span>
              ))}
            </li>
            <li className="text-ink-400">Its biggest trade beyond farming (metals count double), else its farms. Holders take a fifth of metals, a twentieth of timber, stone and fish.</li>
          </Section>
        )}
        <Section title="Places">
          <Row mark={<Dot color="#e6eaf0" size={10} />}>Capital (largest), city, town: bigger dot, bigger place</Row>
          <Row mark={<Dot color="#f0ad4e" size={8} />}>A place in the campaign (named in your world)</Row>
          <Row mark={<Dot color="#cfc6ae" size={5} />}>Village, hamlet (from regional zoom)</Row>
          {paper && <Row mark={<span className="w-5 text-center">⌂</span>}>Drawn towns and castles on the parchment</Row>}
          <li className="pt-1 text-ink-400">Close in, places you added show what they are:</li>
          <li className="grid grid-cols-2 gap-x-2 gap-y-0.5">
            {ICONS.map(([icon, what]) => (
              <span key={icon} className="flex items-center gap-1.5"><span className="w-5 text-center">{icon}</span>{what}</span>
            ))}
          </li>
        </Section>

        <Section title="Lines">
          {!paper && <>
            <Row mark={<Line color="#7a2d1e" width={2.4} dash="4 3" />}>Highway</Row>
            <Row mark={<Line color="#6b4f2a" width={1.6} dash="4 3" />}>Road</Row>
            <Row mark={<Line color="#8a6a3f" width={1} dash="4 3" />}>Trail</Row>
            <Row mark={<Line color="#cfe6ff" width={1.4} dash="1 3" />}>Sea lane</Row>
            <Row mark={<Line color="#5b9bd5" width={2} />}>River</Row>
          </>}
          {paper && <Row mark={<Line color="#6b4f2a" width={1.4} dash="3 2" />}>Roads, rivers and sea lanes are drawn in the parchment</Row>}
          <Row mark={<Line color="#8a9099" width={1} />}>Province border (a thin dark line)</Row>
          {view === "dm" && <Row mark={<Line color="#f5c77e" width={2.5} dash="3 2" />}>Province changed hands (comparing with canon)</Row>}
          <Row mark={<Line color="#f5c77e" width={2.5} dash="2 2" opacity={0.9} />}>A route you asked for (travel times)</Row>
        </Section>

        {!paper && (
          <Section title="Land">
            {BIOMES.map(([name, color]) => <Row key={name} mark={<Swatch color={color} opacity={0.85} />}>{name}</Row>)}
            <Row mark={<Swatch color="#c45a4e" opacity={0.5} />}>Province tinted in its holder's colour (realms)</Row>
          </Section>
        )}
        {paper && (
          <Section title="Land">
            <li className="text-ink-300">Mountains, hills, downs, woods, marsh and open ground are drawn as symbols; washes of
              colour show realms{look === "ink" ? " (in ink: none)" : ""}. From close in, villages and town plans appear.</li>
          </Section>
        )}

        {view === "dm" && (
          <Section title="Events and rumours">
            {EVENTS.map(([name, color]) => <Row key={name} mark={<Dot color={color} size={11} opacity={0.6} />}>{name}</Row>)}
            <Row mark={<Dot color="#e6eaf0" size={11} opacity={0.35} ring="#f5c77e" />}>Gold ring: new on this branch</Row>
            <li className="text-ink-400">Bigger circles are more recent; they shrink over a month.</li>
            <Row mark={<Dot color="#a78bfa" size={6} />}>Rumour of an event, where it has been heard</Row>
          </Section>
        )}

        <Section title="Companies">
          <Row mark={<Dot color="#4e79a7" size={11} />}>Army, caravan, spies or adventurers, in their faction's colour</Row>
          <Row mark={<Dot color="#4e79a7" size={11} ring="#f5c77e" />}>Gold ring: on the march</Row>
          <Row mark={<Line color="#4e79a7" width={2.5} dash="3 2" />}>The way still to go</Row>
          <Row mark={<Line color="#4e79a7" width={1.5} dash="3 2" opacity={0.4} />}>The way already marched</Row>
        </Section>

        {view === "party" && (
          <Section title="What the party knows">
            <Row mark={<Swatch color="#cdbf95" />}>Seen: visited, or where they acted</Row>
            <Row mark={<Swatch color="#1c2433" opacity={0.6} />}>Heard of only</Row>
            <Row mark={<Swatch color="#0b0f16" opacity={0.95} />}>Unknown (fog)</Row>
          </Section>
        )}

        <Section title="Going overland (share of road pace)">
          {PACES.map(([ground, pace]) => (
            <li key={ground} className="flex justify-between gap-2"><span>{ground}</span><span className="text-ink-400">{pace}</span></li>
          ))}
          <li className="text-ink-400">Marches go round mountains or through passes when that's quicker, and take roads where they can.</li>
        </Section>
      </div>
    </div>
  );
}
