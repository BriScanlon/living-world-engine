// The codex: the world's people, factions, places and creatures/things as lists, without the map. Sort, filter, see
// who needs attention (nobody knows of them, nothing drives them), open one's card (in a side panel on wide screens,
// on its own page on narrow ones: views/CardPage.tsx), or make a new one.
import { ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { Day } from "../calendar";
import { api, Branch, CodexKind, CodexRow, COMPANY_KINDS, NamedDoc, WROTE_EVENT } from "../api";
import { CodexTab, navigate } from "../route";
import { Badge, Button, Card, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { confirmWrite, RefPicker, setConfirmWrite } from "./cardParts";
import { AtKind, NewAtPlace } from "./NewAtPlace";
import { askNewFaction } from "./NewFaction";
import { WorldDungeons } from "./WorldDungeons";
import { Dialog } from "../dialogs";
import { ChevronDown, ChevronUp, GameIcon, Icon, Plus } from "../icons";
import { CardView } from "./CardPage";

const TABS: { tab: CodexTab; label: string }[] = [
  { tab: "people", label: "People" }, { tab: "factions", label: "Factions" },
  { tab: "places", label: "Places" }, { tab: "things", label: "Creatures & things" }, { tab: "companies", label: "Companies" },
];
type Ref = { id: string; name: string } | null;
type Col = { key: string; label: string; get: (r: CodexRow) => string | number | null; show?: (r: CodexRow) => React.ReactNode;
  wide?: boolean; num?: boolean };

const refName = (r: unknown) => (r as Ref)?.name ?? null;
const COLS: Record<CodexKind, Col[]> = {
  people: [
    { key: "role", label: "Role", get: (r) => r.role ?? null },
    { key: "where", label: "Where", get: (r) => refName(r.where) },
    { key: "faction", label: "Faction", get: (r) => refName(r.faction) },
    { key: "motive", label: "Drives them", get: (r) => r.motive ?? null, wide: true },
    { key: "goals", label: "Goals", get: (r) => r.goals ?? 0, num: true },
    { key: "known_by", label: "Known by", get: (r) => r.known_by ?? 0, num: true },
  ],
  factions: [
    { key: "seat", label: "Seat", get: (r) => refName(r.seat) },
    { key: "members", label: "Members", get: (r) => r.members ?? 0, num: true },
    { key: "holds", label: "Holds", get: (r) => r.holds ?? 0, num: true },
    { key: "motive", label: "Drives them", get: (r) => r.motive ?? null, wide: true },
    { key: "goals", label: "Goals", get: (r) => r.goals ?? 0, num: true },
    { key: "treasury_gp", label: "Treasury gp", get: (r) => r.treasury_gp ?? null, num: true },
    { key: "net_gp_day", label: "gp a day", get: (r) => r.net_gp_day ?? null, num: true,
      show: (r) => r.net_gp_day == null ? null : (
        <span className={r.net_gp_day < 0 ? "text-rose-300" : "text-emerald-300"}
          title={`income +${r.income_gp_day} gp (royalties ${r.royalties_gp_day ?? 0}), wages −${r.wages_gp_day} gp a day${r.days_left != null ? `; runs dry in ~${r.days_left} days` : ""}`}>
          {r.net_gp_day > 0 ? "+" : ""}{r.net_gp_day}{r.days_left != null && <span className="text-ink-400"> ({r.days_left}d)</span>}
        </span>) },
    { key: "produces", label: "Its lands produce (gp a day)", get: (r) => r.produces ?? null, wide: true },
    { key: "known_by", label: "Known by", get: (r) => r.known_by ?? 0, num: true },
  ],
  places: [
    { key: "kind", label: "Kind", get: (r) => r.kind ?? null },
    { key: "inside", label: "In", get: (r) => refName(r.inside) },
    { key: "held_by", label: "Held by", get: (r) => refName(r.held_by) },
    { key: "population", label: "People", get: (r) => r.population ?? null, num: true },
    { key: "fortunes", label: "Fortunes", get: (r) => r.fortunes ?? null },
    { key: "tax_gp_day", label: "Taxes gp/day", get: (r) => r.tax_gp_day || null, num: true },
    { key: "people", label: "Named", get: (r) => r.people ?? 0, num: true },
    { key: "known_by", label: "Known by", get: (r) => r.known_by ?? 0, num: true },
  ],
  things: [
    { key: "type", label: "", get: (r) => (r.type === "Monster" ? "creature" : "thing") },
    { key: "kind", label: "Kind", get: (r) => r.kind ?? null },
    { key: "count", label: "How many", get: (r) => r.count ?? null, num: true },
    { key: "where", label: "Where", get: (r) => refName(r.where) },
    { key: "known_by", label: "Known by", get: (r) => r.known_by ?? 0, num: true },
  ],
  companies: [
    { key: "kind", label: "Kind", get: (r) => r.kind ?? null },
    { key: "faction", label: "Faction", get: (r) => refName(r.faction) },
    { key: "leader", label: "Led by", get: (r) => refName(r.leader) },
    { key: "troops", label: "Troops", get: (r) => r.troops ?? 0, num: true },
    { key: "members", label: "Named", get: (r) => r.members ?? 0, num: true },
    { key: "where", label: "Where", get: (r) => (r.bound_for ? `→ ${r.bound_for.name} (d${r.arrives})` : refName(r.where)) },
    { key: "strength", label: "Strength", get: (r) => r.strength ?? 0, num: true },
    { key: "known_by", label: "Known by", get: (r) => r.known_by ?? 0, num: true },
  ],
};
/** what a filter box offers per tab: a column whose values you pick from */
const FILTERS: Record<CodexKind, string[]> = { people: ["faction", "where"], factions: [], places: ["kind", "inside", "fortunes"], things: ["type", "where"],
  companies: ["kind", "faction"] };

function needs(kind: CodexKind, r: CodexRow): string | null {
  if (kind === "people" || kind === "factions") {
    if (r.party) return null;
    if (!r.known_by) return "Nobody knows of them";
    if (!r.motives && !r.goals) return "Nothing drives them";
  }
  return null;
}

/** Wide enough for the list and the card side by side; narrower screens open the card's own page. */
const SIDE_BY_SIDE = "(min-width: 1024px)";

export default function Codex({ tab, branches, writable = true }: { tab: CodexTab; branches: Branch[]; writable?: boolean }) {
  const [branch, setBranch] = useState("main");
  const [rows, setRows] = useState<CodexRow[] | null>(null);
  const [day, setDay] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [attention, setAttention] = useState(false);
  const [sort, setSort] = useState<{ key: string; down: boolean }>({ key: "name", down: false });
  const [making, setMaking] = useState(false);
  const [open_, setOpen] = useState<string | null>(null);  // the card in the side panel
  useEffect(() => setOpen(null), [tab, branch]);
  useEffect(() => setConfirmWrite(() => true), []);  // the codex writes on the latest day, whatever the atlas showed
  const load = useCallback(() => {
    setErr(null);
    api.codex(tab, branch).then((r) => { setRows(r.rows); setDay(r.day); }).catch((e) => setErr((e as Error).message));
  }, [tab, branch]);
  useEffect(() => { setRows(null); setFilters({}); load(); }, [load]);
  useEffect(() => { // anything written elsewhere (quick notes, the ingest page) shows here at once
    window.addEventListener(WROTE_EVENT, load);
    return () => window.removeEventListener(WROTE_EVENT, load);
  }, [load]);
  const cols = COLS[tab];
  const shown = useMemo(() => {
    if (!rows) return [];
    const needle = q.trim().toLowerCase();
    const col = (k: string) => (k === "name" ? (r: CodexRow) => r.name : cols.find((c) => c.key === k)?.get ?? (() => null));
    const out = rows.filter((r) => (!needle || [r.name, ...cols.map((c) => c.get(r))].some((v) => String(v ?? "").toLowerCase().includes(needle)))
      && Object.entries(filters).every(([k, v]) => !v || String(col(k)(r) ?? "—") === v)
      && (!attention || needs(tab, r)));
    const get = col(sort.key);
    return out.sort((a, b) => {
      const x = get(a), y = get(b);
      const c = x === null ? 1 : y === null ? -1 : typeof x === "number" && typeof y === "number" ? x - y
        : String(x).localeCompare(String(y), undefined, { sensitivity: "base" });
      return sort.down ? -c : c;
    });
  }, [rows, q, filters, attention, sort, cols, tab]);
  const options = (k: string) => {
    const get = cols.find((c) => c.key === k)!.get;
    return [...new Set((rows ?? []).map((r) => String(get(r) ?? "—")))].sort();
  };
  const [dungeons, setDungeons] = useState(false);
  const flagged = (rows ?? []).filter((r) => needs(tab, r)).length;
  const forecast = branch !== "main" ? branch : undefined;
  const open = (id: string) => {
    if (matchMedia(SIDE_BY_SIDE).matches) setOpen(id);
    else navigate({ page: "card", id, forecast });
  };
  const make = async () => {
    if (tab === "factions") {
      const f = await askNewFaction("", branch, null);
      if (f) load();
      return;
    }
    setMaking(true);
  };
  const th = "px-2 py-1.5 text-left text-[11px] font-medium uppercase tracking-wide text-ink-400";
  const sortBy = (key: string) => setSort((s) => ({ key, down: s.key === key ? !s.down : false }));
  return (
    <div className="space-y-4">
      <nav aria-label="Codex" className="flex flex-wrap items-end gap-1 border-b border-ink-800">
        {TABS.map((t) => (
          <button key={t.tab} type="button" onClick={() => navigate({ page: "codex", tab: t.tab })}
            aria-current={tab === t.tab ? "page" : undefined}
            className={cx("border-b-2 px-3 py-2 text-sm transition",
              tab === t.tab ? "border-ember-400 text-ember-300" : "border-transparent text-ink-400 hover:text-ink-200")}>
            {t.label}
          </button>
        ))}
        <div className="ml-auto flex min-w-0 max-w-full flex-wrap items-center gap-2 pb-1.5">
          {branches.some((b) => b.is_forecast) && (
            <select aria-label="Canon or a forecast" className={cx(inputCls, "!w-auto py-1 text-xs")} value={branch} onChange={(e) => setBranch(e.target.value)}
              title="Canon, or a forecast's version of the world">
              {branches.map((b) => <option key={b.id} value={b.name}>{b.name === "main" ? "Canon" : b.name}</option>)}
            </select>
          )}
          {tab === "places" && branch === "main" && (
            <Button className="py-1" onClick={() => setDungeons(true)} title="Tombs, ruins, lairs and more across the world, each suited to its land"><GameIcon name="mining" /> Dungeons across the world…</Button>
          )}
          <Button variant="primary" className="py-1" onClick={make}><Icon of={Plus} /> New {tab === "people" ? "person" : tab === "factions" ? "faction" : tab === "places" ? "place" : tab === "companies" ? "company" : "creature or thing"}</Button>
        </div>
      </nav>
      {dungeons && <WorldDungeons onClose={() => setDungeons(false)} onMade={load} />}
      <div className={cx(open_ && "lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(22rem,30rem)] lg:items-start lg:gap-4")}>
      <Card className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <input type="search" aria-label="Search names and columns" className={cx(inputCls, "w-full sm:!w-56")} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search names and columns…" />
          {FILTERS[tab].map((k) => (
            <select key={k} aria-label={`Filter by ${cols.find((c) => c.key === k)?.label || "kind"}`} className={cx(inputCls, "!w-auto")} value={filters[k] ?? ""}
              onChange={(e) => setFilters((f) => ({ ...f, [k]: e.target.value }))}>
              <option value="">{cols.find((c) => c.key === k)?.label || "Kind"}: all</option>
              {options(k).map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ))}
          {(tab === "people" || tab === "factions") && (
            <label className="flex items-center gap-1.5 text-sm text-ink-300" title="Nobody knows of them (forecasts can't use them), or nothing drives them">
              <input type="checkbox" className="accent-amber-500" checked={attention} onChange={(e) => setAttention(e.target.checked)} />
              Needs attention{flagged ? ` (${flagged})` : ""}
            </label>
          )}
          <span className="ml-auto text-xs text-ink-400">{rows ? `${shown.length} of ${rows.length}` : ""}{day !== null ? <> · <Day day={day} /></> : ""}</span>
        </div>
        <ErrorBox error={err} />
        {!rows && !err && <div className="mt-4 flex items-center gap-2 text-sm text-ink-400"><Spinner /> Reading the world…</div>}
        {rows && (
          <div className="scroll-thin mt-3 overflow-x-auto">
            {/* Phones: each row a small card (name, then its first columns), tapped to open */}
            <ul className="divide-y divide-ink-800 md:hidden">
              {shown.map((r) => {
                const flag = needs(tab, r);
                const facts = cols.slice(0, 4).map((c) => {
                  const v = c.get(r);
                  return v === null || v === undefined || v === "" ? null : { key: c.key, label: c.label, v: c.show ? c.show(r) : v };
                }).filter(Boolean) as { key: string; label: string; v: ReactNode }[];
                return (
                  <li key={r.id}>
                    <button type="button" onClick={() => open(r.id)} className="tap block w-full py-2.5 text-left">
                      <span className="flex flex-wrap items-center gap-1.5">
                        {tab === "factions" && <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: r.color ?? "#555" }} />}
                        <span className="text-ember-300">{r.name}</span>
                        {r.major && <Badge tone="slate">major</Badge>}
                        {r.party && <Badge tone="ember">party</Badge>}
                        {flag && <Badge tone="violet" title={flag}>{flag === "Nobody knows of them" ? "unknown" : "idle"}</Badge>}
                      </span>
                      {!!facts.length && (
                        <span className="mt-0.5 block text-xs text-ink-400">
                          {facts.map((f, i) => <span key={f.key}>{i ? " · " : ""}{f.label ? <>{f.label}: </> : null}<span className="text-ink-300">{f.v}</span></span>)}
                        </span>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
            <table className="hidden w-full min-w-[640px] text-sm md:table">
              <thead className="border-b border-ink-800">
                <tr>
                  <th className={th} aria-sort={sort.key === "name" ? (sort.down ? "descending" : "ascending") : undefined}><button type="button" onClick={() => sortBy("name")}>Name{sort.key === "name" ? (sort.down ? " ▾" : " ▴") : ""}</button></th>
                  {cols.map((c) => (
                    <th key={c.key} className={cx(th, c.num && "text-right")} aria-sort={sort.key === c.key ? (sort.down ? "descending" : "ascending") : undefined}>
                      <button type="button" onClick={() => sortBy(c.key)}>{c.label}{sort.key === c.key ? <Icon of={sort.down ? ChevronDown : ChevronUp} className="ml-0.5" /> : null}</button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => {
                  const flag = needs(tab, r);
                  return (
                    <tr key={r.id} onClick={() => open(r.id)} aria-selected={open_ === r.id}
                      className={cx("cursor-pointer border-b border-ink-900 hover:bg-ink-800/60 focus-within:bg-ink-800/60", open_ === r.id && "bg-ink-800/80")}>
                      <td className="px-2 py-1.5">
                        <span className="flex items-center gap-1.5">
                          {tab === "factions" && <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: r.color ?? "#555" }} />}
                          <button type="button" className="text-left text-ember-300 hover:underline"
                            onClick={(e) => { e.stopPropagation(); open(r.id); }}>{r.name}</button>
                          {r.major && <Badge tone="slate">major</Badge>}
                          {r.party && <Badge tone="ember">party</Badge>}
                          {flag && <Badge tone="violet" title={flag}>{flag === "Nobody knows of them" ? "unknown" : "idle"}</Badge>}
                        </span>
                      </td>
                      {cols.map((c) => {
                        const v = c.get(r);
                        return <td key={c.key} className={cx("px-2 py-1.5 text-ink-300", c.num && "text-right font-mono text-xs", c.wide && "max-w-[22rem] truncate")}
                          title={c.wide && v ? String(v) : undefined}>{(c.show && v !== null ? c.show(r) : v) ?? <span className="text-ink-600">—</span>}</td>;
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!shown.length && <p className="py-6 text-center text-sm text-ink-400">Nothing matches.</p>}
          </div>
        )}
      </Card>
      {open_ && (
        <aside aria-label="The open card" className="scroll-thin hidden lg:sticky lg:top-20 lg:block lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto lg:pr-1">
          <CardView key={`${branch}|${open_}`} id={open_} branch={branch} day={null} writable={writable} mode="panel"
            onClose={() => setOpen(null)} pageLink />
        </aside>
      )}
      </div>
      {making && <MakeAt tab={tab} branch={branch} onClose={() => setMaking(false)} onDone={() => { setMaking(false); load(); }} />}
    </div>
  );
}

/** A new person, place, creature or thing from the codex: first where (or inside what), then the usual form. */
function MakeAt({ tab, branch, onClose, onDone }: { tab: CodexTab; branch: string; onClose: () => void; onDone: () => void }) {
  const [places, setPlaces] = useState<NamedDoc[]>([]);
  const [at, setAt] = useState("");
  const [kind, setKind] = useState<AtKind>(tab === "things" ? "Monster" : "Character");
  useEffect(() => { api.names(["Location"], branch, null).then(setPlaces).catch(() => undefined); }, [branch]);
  const place = places.find((p) => p.id === at);
  return (
    <Dialog open onClose={onClose}
      title={tab === "people" ? "A new person" : tab === "places" ? "A new place" : tab === "companies" ? "A new company" : "A new creature or thing"}>
        {tab === "things" && (
          <div className="mb-2 inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
            {(["Monster", "Item"] as const).map((k) => (
              <button key={k} type="button" onClick={() => setKind(k)}
                className={cx("rounded-md px-2.5 py-1 text-xs font-medium", kind === k ? "bg-amber-500 text-ink-950" : "text-ink-300")}>
                {k === "Monster" ? "Creature" : "Thing"}</button>
            ))}
          </div>
        )}
        <Field label={tab === "places" ? "Inside" : "Where"} hint={tab === "places"
          ? "A district, building or spot inside a town or place. For somewhere with its own spot, right-click the map."
          : "The place they are"}>
          <RefPicker value={at} choices={places} onChange={setAt} placeholder="Pick a place" />
        </Field>
        {place && tab === "companies" && <NewCompany at={place} branch={branch} onDone={onDone} onCancel={onClose} />}
        {place && tab !== "places" && tab !== "companies" && (
          <NewAtPlace key={`${place.id}-${kind}`} kind={kind} place={place} name="" srd={null} branch={branch} day={null}
            onBack={onClose} onDone={onDone} />
        )}
        {place && tab === "places" && <NewInside parent={place} branch={branch} onDone={onDone} onCancel={onClose} />}
        {!place && <div className="mt-3"><Button variant="ghost" onClick={onClose}>Cancel</Button></div>}
    </Dialog>
  );
}

/** An army, war band, adventuring party, caravan or spy ring: who it serves, who leads it, how many, where it stands. */
function NewCompany({ at, branch, onDone, onCancel }: { at: NamedDoc; branch: string; onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<string>("army");
  const [faction, setFaction] = useState("");
  const [leader, setLeader] = useState("");
  const [troops, setTroops] = useState("100");
  const [description, setDescription] = useState("");
  const [factions, setFactions] = useState<NamedDoc[]>([]);
  const [people, setPeople] = useState<NamedDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.names(["Faction"], branch, null).then(setFactions).catch(() => undefined);
    api.names(["Character"], branch, null).then(setPeople).catch(() => undefined);
  }, [branch]);
  const save = async () => {
    if (!(await confirmWrite(`Adding ${name.trim()}`))) return;
    setBusy(true); setErr(null);
    try {
      const n = parseInt(troops, 10);
      // spies are a secret: nobody where they are knows of them (their own faction does)
      await api.addDoc({ type: "Company", branch, day: null, locals_know: kind !== "spies", fields: {
        name: name.trim(), company_kind: kind, location: at.id, ...(faction ? { faction } : {}), ...(leader ? { leader } : {}),
        ...(Number.isFinite(n) && n > 0 ? { troops: n } : {}), ...(description.trim() ? { description: description.trim() } : {}) } });
      onDone();
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  return (
    <div className="mt-2 space-y-2">
      <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Kind">
          <select className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)}>
            {COMPANY_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </Field>
        <Field label="Rank and file" hint="Unnamed troops (guards, by default)">
          <input className={inputCls} type="number" min={0} value={troops} onChange={(e) => setTroops(e.target.value)} />
        </Field>
      </div>
      <Field label="Serves"><RefPicker value={faction} choices={factions} onChange={setFaction} placeholder="No faction" /></Field>
      <Field label="Led by" hint="Joins the company"><RefPicker value={leader} choices={people} onChange={setLeader} placeholder="Nobody named" /></Field>
      <Field label="Description"><textarea className={inputCls} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <ErrorBox error={err} />
      <div className="flex gap-2">
        <Button variant="primary" disabled={!name.trim() || busy} onClick={save}>{busy ? "Adding…" : "Add"}</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

const INSIDE_KINDS = ["district", "tavern", "inn", "temple", "shrine", "shop", "smithy", "market", "guildhall", "manor",
  "barracks", "docks", "warehouse", "hideout", "landmark", "building"];

function NewInside({ parent, branch, onDone, onCancel }: { parent: NamedDoc; branch: string; onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState("tavern");
  const [description, setDescription] = useState("");
  const [known, setKnown] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    if (!(await confirmWrite(`Adding ${name.trim()}`))) return;
    setBusy(true); setErr(null);
    try {
      await api.addDoc({ type: "Location", fields: { name: name.trim(), location_type: kind, parent: parent.id,
        ...(description.trim() ? { description: description.trim() } : {}) }, branch, day: null, locals_know: known });
      onDone();
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  return (
    <div className="mt-2 space-y-2">
      <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
      <Field label="Kind">
        <select className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)}>
          {INSIDE_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
      </Field>
      <Field label="Description"><textarea className={cx(inputCls, "min-h-[3rem]")} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <label className="flex items-center gap-2 text-xs text-ink-300">
        <input type="checkbox" className="accent-amber-500" checked={known} onChange={(e) => setKnown(e.target.checked)} />
        The people and factions of {parent.name} know of it
      </label>
      <ErrorBox error={err} />
      <div className="flex items-center gap-2">
        <Button variant="primary" onClick={save} disabled={busy || !name.trim()}>Add</Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
    </div>
  );
}
