import { MATERIALS } from "../MapKey";
import { useEffect, useRef, useState } from "react";
import { api, MapBrief, NamedDoc, PaintStatus, PartyKnows, PlaceDetail, VttMap } from "../../api";
import { confirmWrite, Follow, RefPicker } from "../cardParts";
import { Button, cx, ErrorBox, Field, inputCls, Spinner, TrustBar, AiBadge } from "../../ui";
import { Icon, Play, Send, Sparkles, Users, X } from "../../icons";

const ICON_OF: Record<string, string> = Object.fromEntries(MATERIALS.map(([m, i]) => [m, i]));
const madeText = (made: Record<string, number>, top = 6) => Object.entries(made).sort((a, b) => b[1] - a[1]).slice(0, top)
  .filter(([, v]) => v >= 1).map(([k, v]) => `${ICON_OF[k] ?? ""} ${k} ${gpText(v)}`).join(" · ");

/** A province's raw materials on its card: what its land yields a day as worked, and its holder's royalty. */
export function OutputLine({ output }: { output: import("../../api").Output }) {
  const deposits = Object.entries(output.deposits);
  return (
    <div className="mt-1 rounded-lg bg-ink-900/70 px-2.5 py-1.5 text-xs text-ink-300 ring-1 ring-ink-800"
      title="From the land: forests, farmland, hills and mountains, coast and rivers; worked by the province's people at its fortunes. Mines, quarries, lumber camps, fisheries and farms you mark add more.">
      <span className="text-ink-400">Produces a day</span> <span className="font-mono text-ink-100">{gpText(output.gp_day)}</span>
      {output.known_for && <span className="text-ink-500"> · known for its {output.known_for}</span>}
      {output.royalty_gp_day > 0 && <span className="text-emerald-300"> · holder's royalty +{gpText(output.royalty_gp_day)}</span>}
      <div className="mt-0.5">{madeText(output.made, 11) || "Nothing worked yet"}</div>
      {deposits.length > 0 && <div className="mt-0.5 text-ink-400">Deposits: {deposits.map(([k, n]) => `${ICON_OF[k] ?? ""} ${k} (${n})`).join(", ")}</div>}
    </div>
  );
}

const gpText = (gp: number) => {
  const a = Math.abs(gp);
  return `${a >= 1e6 ? `${(a / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M` : a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : Math.round(a)} gp`;
};

/** A faction's money on its card: what's in the treasury, what comes in and goes out a day, how long it lasts. */
export function PurseLine({ purse }: { purse: import("../../api").Purse }) {
  const net = purse.net_gp_day;
  const BURDEN: Record<string, string> = { light: "light taxes", heavy: "heavy taxes", war: "war-footing taxes" };
  return (
    <div className="mt-1 rounded-lg bg-ink-900/70 px-2.5 py-1.5 text-xs text-ink-300 ring-1 ring-ink-800"
      title="Taxes from the places it holds (by their people, fortunes and its tax burden), royalties on their raw materials and other income, less its troops' wages. Caravans' takings come by the trip.">
      <span className="text-ink-400">Treasury</span> <span className="font-mono text-ink-100">{gpText(purse.treasury_gp)}</span>
      {!purse.set && <span className="text-ink-500" title="No treasury set: worked out from its resources"> (estimated)</span>}
      <span className="text-ink-500"> · means {purse.means}</span>
      {BURDEN[purse.burden] && <span className={purse.burden === "light" ? "text-emerald-300" : "text-amber-300"}> · {BURDEN[purse.burden]}</span>}
      <div className="mt-0.5">
        <span className="text-ink-400">A day:</span>{" "}
        <span className="font-mono text-emerald-300">+{gpText(purse.taxes_gp_day)}</span> taxes ({purse.taxed_places} place{purse.taxed_places === 1 ? "" : "s"})
        {purse.royalties_gp_day > 0 && <>, <span className="font-mono text-emerald-300">+{gpText(purse.royalties_gp_day)}</span> royalties</>}
        {purse.other_gp_day > 0 && <>, <span className="font-mono text-emerald-300">+{gpText(purse.other_gp_day)}</span> other</>}
        {purse.wages_gp_day > 0 && <>, <span className="font-mono text-rose-300">−{gpText(purse.wages_gp_day)}</span> wages ({purse.troops.toLocaleString()} troops)</>}
        {" = "}<span className={cx("font-mono", net < 0 ? "text-rose-300" : "text-emerald-300")}>{net < 0 ? "−" : "+"}{gpText(net)}</span>
        {purse.caravans > 0 && <>, {purse.caravans} caravan{purse.caravans === 1 ? "" : "s"} trading</>}
      </div>
      {Object.keys(purse.output ?? {}).length > 0 && <div className="mt-0.5 text-ink-400">Its lands produce: {madeText(purse.output, 5)}</div>}
      {purse.days_left !== null && <div className={cx("mt-0.5", purse.days_left < 30 ? "text-rose-300" : "text-amber-300")}>
        Runs dry in about {purse.days_left.toLocaleString()} day{purse.days_left === 1 ? "" : "s"}; then troops desert.</div>}
    </div>
  );
}

export function days(n: number) {
  if (n < 0.5) return "under a day";
  const r = Math.round(n * 2) / 2;
  return `${r} day${r === 1 ? "" : "s"}`;
}

export function TravelInfo({ t }: { t: NonNullable<PlaceDetail["travel"]> }) {
  const legs = [t.road_km ? `${t.road_km.toLocaleString()} by road` : "", t.sea_km ? `${t.sea_km.toLocaleString()} by ship` : ""]
    .filter(Boolean);
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">Travel from {t.from}</div>
      <div className="text-sm text-ink-200">
        {days(t.days.foot)} on foot · {days(t.days.horse)} on horseback · {days(t.days.army)} for an army
      </div>
      <div className="text-xs text-ink-400">
        {t.km.toLocaleString()} km{legs.length ? ` (${legs.join(", ")})` : " across country"} · news takes {days(t.days.rumor)}
      </div>
    </div>
  );
}

/** DM control: what the party knows of this place, from the day on the slider (bi-temporal, per branch). */
export function PartyMark({ detail, branch, day, onChanged }: { detail: PlaceDetail; branch: string; day: number | null; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const p = detail.party!;
  const set = async (state: "visited" | "heard" | "unknown") => {
    if (!(await confirmWrite("Marking what the party knows"))) return;
    setBusy(true); setErr(null);
    try { await api.markParty({ place: detail.id, state, branch, day }); onChanged(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  const current: PartyKnows | "unknown" = p.state ?? "unknown";
  const derived = p.state && !p.marked; // known through events, members or a place inside it, not a DM mark
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-ink-400">
        Party knowledge {busy && <Spinner />}
      </div>
      <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
        {([["visited", "Been there"], ["heard", "Heard of"], ["unknown", "Unknown"]] as const).map(([v, label]) => (
          <button key={v} type="button" disabled={busy}
            className={cx("rounded-md px-2.5 py-1 text-xs font-medium", current === v ? "bg-ember-500/80 text-ink-950" : "text-ink-300 hover:text-ink-100")}
            onClick={() => set(v)}>{label}</button>
        ))}
      </div>
      <p className="mt-1 text-xs text-ink-400">
        {p.here ? "The party is here now. " : ""}
        {derived ? "Known from what the party did or learned; marking it records it from this day." : `Marks apply from day ${day ?? "now"} on this branch.`}
      </p>
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">{title}</div>
      <ul className="space-y-1 text-sm text-ink-200">{children}</ul>
    </div>
  );
}

/** Link a VTT battle map to this place and put it on the table (with the scene on the VTT's DM screen). */
export function TableLink({ detail, branch, day, onChanged }: { detail: PlaceDetail; branch: string; day: number | null; onChanged: () => void }) {
  const [status, setStatus] = useState<{ configured: boolean; reachable: boolean; error?: string } | null>(null);
  const [library, setLibrary] = useState<VttMap[] | null>(null);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.vttStatus().then(setStatus).catch(() => setStatus({ configured: false, reachable: false }));
  }, []);

  const run = async (label: string, fn: () => Promise<string | void>) => {
    setBusy(label); setErr(null); setNote(null);
    try {
      const msg = await fn();
      if (msg) setNote(msg);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const maps = detail.maps ?? [];
  if (status && !status.reachable) {
    return (
      <Section title="On the tabletop">
        <li className="text-xs text-ink-400">{status.configured ? `The tabletop isn't answering: ${status.error ?? ""}` : "No tabletop is linked to this engine."}</li>
      </Section>
    );
  }
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">On the tabletop</div>
      <ul className="space-y-2">
        {maps.map((m) => (
          <li key={m.id} className="flex items-center gap-2 rounded-lg border border-ink-800 p-1.5">
            {m.thumb ? <img src={m.thumb} alt="" className="h-10 w-16 rounded object-cover" /> : <div className="h-10 w-16 rounded bg-ink-800" />}
            <div className="min-w-0 flex-1 text-sm">
              <div className="flex items-center gap-1.5 text-ink-100"><span className="truncate">{m.name}</span>{m.painted && <AiBadge />}</div>
              <div className="text-xs text-ink-400">{m.kind} map · from day {m.from_day}</div>
            </div>
            <Button variant="primary" disabled={!!busy} onClick={() => run("show", async () => {
              const r = await api.toTable(detail.id, { branch, day, map_doc_id: m.id });
              return `On the table: ${r.map?.name ?? detail.name}. Scene sent (${plural(r.scene.people, "person", "people")}, ${plural(r.scene.rumors, "rumour")}).`;
            })}>{busy === "show" ? <Spinner /> : <Icon of={Play} />} Show</Button>
            <Button variant="ghost" disabled={!!busy} title="Unlink from this day on" onClick={async () => (await confirmWrite("Unlinking the map")) && run("unlink", async () => {
              await api.unlinkMap(m.id, branch, day); onChanged(); return "Unlinked.";
            })}><Icon of={X} /></Button>
          </li>
        ))}
      </ul>
      {!maps.length && (
        <Button className="mt-1" disabled={!!busy} onClick={() => run("scene", async () => {
          const r = await api.toTable(detail.id, { branch, day });
          return `Scene sent to your tabletop (${plural(r.scene.people, "person", "people")}, ${plural(r.scene.rumors, "rumour")}). Link a map to show it to the players too.`;
        })}>{busy === "scene" ? <Spinner /> : <Icon of={Send} />} Send the scene to your tabletop</Button>
      )}
      <div className="mt-2 flex gap-1.5">
        <select className={cx(inputCls, "py-1 text-xs")} value={pick}
          onFocus={() => !library && api.vttMaps().then(setLibrary).catch((e) => setErr(e.message))}
          onChange={(e) => setPick(e.target.value)}>
          <option value="">{library ? "Link a map from the tabletop library…" : "Loading the tabletop library…"}</option>
          {library?.map((m) => <option key={m.id} value={m.id}>{m.title}{m.source ? ` (${m.source})` : ""}</option>)}
        </select>
        <Button disabled={!pick || !!busy} onClick={async () => (await confirmWrite("Linking the map")) && run("link", async () => {
          await api.linkMap(detail.id, { vtt_map_id: pick, branch, day });
          setPick(""); onChanged();
          return `Linked from day ${day ?? "now"}.`;
        })}>{busy === "link" ? <Spinner /> : "Link"}</Button>
      </div>
      <PaintPlace detail={detail} branch={branch} day={day} onChanged={onChanged} busy={!!busy}
        onTokens={() => run("tokens", async () => {
          const r = await api.paintTokens(detail.id, { branch, day });
          if (!r.queued.length) return r.already.length ? "Everyone here already has a portrait." : "Nobody is here to paint.";
          return `Painting ${plural(r.queued.length, "portrait")} on the tabletop${r.already.length ? ` (${r.already.length} already done)` : ""}. If this place is on the table, they appear there when they are done.`;
        })} tokensBusy={busy === "tokens"} />
      {note && <p className="mt-1.5 text-xs text-emerald-300">{note}</p>}
      {err && <p className="mt-1.5 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** Paint this place on the VTT as it stands on this branch and day, then link the map from that day. */
function PaintPlace({ detail, branch, day, onChanged, busy, onTokens, tokensBusy }: {
  detail: PlaceDetail; branch: string; day: number | null; onChanged: () => void;
  busy: boolean; onTokens: () => void; tokensBusy: boolean;
}) {
  const [brief, setBrief] = useState<MapBrief | null>(null);
  const [text, setText] = useState("");
  const [job, setJob] = useState<PaintStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { setBrief(null); setJob(null); setErr(null); }, [detail.id, branch, day]);

  const open = async () => {
    setErr(null);
    try {
      const b = await api.mapBrief(detail.id, branch, day);
      setBrief(b); setText(b.description);
    } catch (e) { setErr((e as Error).message); }
  };

  const paint = async () => {
    if (!brief || !(await confirmWrite("Painting the map"))) return;
    setErr(null);
    try {
      const r = await api.paintMap(detail.id, { branch, day: brief.day, description: text !== brief.description ? text : undefined });
      setJob({ job: r.job, status: "queued", progress: 0, message: "Queued", error: null, linked: null });
      setBrief(null);
      for (;;) {
        await new Promise((res) => setTimeout(res, 2000));
        if (!alive.current) return;
        const s = await api.collectPaint(r.job);
        if (!alive.current) return;
        setJob(s);
        if (s.status === "error") { setErr(s.error ?? "The tabletop couldn't paint it"); return; }
        if (s.linked) { onChanged(); return; }
      }
    } catch (e) { setErr((e as Error).message); }
  };

  const running = job && !job.linked && job.status !== "error";
  return (
    <div className="mt-2 border-t border-ink-800 pt-2">
      {!brief && (
        <div className="flex flex-wrap gap-1.5">
          <Button disabled={busy || !!running} onClick={open} title="Paint a battle map of this place as it is now, from world state">
            <Icon of={Sparkles} /> Paint it as it is{day !== null ? ` on day ${day}` : ""}
          </Button>
          <Button variant="ghost" disabled={busy} onClick={onTokens} title="Portrait tokens for the people here">
            {tokensBusy ? <Spinner /> : <Icon of={Users} />} Portraits
          </Button>
        </div>
      )}
      {brief && (
        <div className="space-y-1.5">
          <div className="text-xs text-ink-400">
            The tabletop paints from this brief{brief.events.length ? `, after ${brief.events.join("; ")}` : ""}. Edit it if you like.
          </div>
          <textarea className={cx(inputCls, "h-28 resize-y text-xs leading-snug")} maxLength={600} value={text}
            onChange={(e) => setText(e.target.value)} />
          <div className="flex gap-1.5">
            <Button variant="primary" disabled={text.trim().length < 3} onClick={paint}>Paint “{brief.title}”</Button>
            <Button variant="ghost" onClick={() => setBrief(null)}>Cancel</Button>
          </div>
        </div>
      )}
      {job && (
        <p className={cx("mt-1.5 text-xs", job.linked ? "text-emerald-300" : "text-ink-300")}>
          {job.linked
            ? `Painted and linked from day ${job.linked.day}. Press Show to put it on the table.`
            : job.status === "error" ? null
            : <><Spinner /> Painting on the tabletop… {job.progress != null ? `${Math.round(job.progress * 100)}%` : ""} {job.message ?? ""}</>}
        </p>
      )}
      {err && <p className="mt-1.5 text-xs text-rose-300">{err}</p>}
    </div>
  );
}


export type CardTab = "about" | "motives" | "places" | "shops" | "ties" | "history" | "maps" | "tools";
export const DESIRE: Record<string, string> = { WANTS: "Wants", NEEDS: "Needs", FEARS: "Fears" };
const TOWNISH = ["capital", "city", "town", "village"];
const SETTLEMENT = [...TOWNISH, "hamlet"];  // places with shops (simulation/economy.py SETTLEMENTS)

/** A card tab; `off` = why it doesn't apply to this card (shown greyed with that reason, not removed). */
export interface CardTabInfo { id: CardTab; label: string; off?: string }

/** The card's tabs, always in the same places for a kind of card (#247): a person or faction has About, Motives,
 * Ties, History; a place About, Places, Shops, Who knows, History, Maps & tabletop, DM tools; anything else About,
 * Who knows, History. A tab with nothing under it, or only for the DM view, is greyed with the reason. */
export function cardTabs(d: PlaceDetail): CardTabInfo[] {
  const dm = d.view !== "party", place = d.type === "Location", agent = d.type === "Character" || d.type === "Faction";
  const dmOnly = dm ? undefined : "Only in the DM view";
  const history: CardTabInfo = { id: "history", label: "History",
    off: d.events.length || (!dm && d.goals?.length) ? undefined : "Nothing has happened here yet" };
  const ties: CardTabInfo = { id: "ties", label: agent ? "Ties" : "Who knows",
    off: d.type === "Event" ? "Events have no ties" : dmOnly ?? (d.known_by ? undefined : "Nothing to show") };
  if (agent) return [{ id: "about", label: "About" }, { id: "motives", label: "Motives", off: dmOnly }, ties, history];
  if (!place) return [{ id: "about", label: "About" }, ties, history];
  const settlement = SETTLEMENT.includes(d.kind ?? "");
  return [
    { id: "about", label: "About" },
    { id: "places", label: d.places.length ? `Places (${d.places.length})` : "Places",
      off: d.places.length || dm ? undefined : "No places inside that the party knows of" },
    { id: "shops", label: "Shops", off: dmOnly ?? (!settlement ? "Only towns and villages have shops"
      : d.fields?.parent ? "Its shops are on the town's own card" : undefined) },
    ties,
    history,
    { id: "maps", label: "Maps & tabletop", off: d.town_plan || dm ? undefined : "No maps the party has seen" },
    { id: "tools", label: "DM tools", off: dmOnly ?? (d.party || TOWNISH.includes(d.kind ?? "") ? undefined
      : "For towns, villages and where the party is") },
  ];
}

export function CardTabs({ tabs, tab, onTab }: { tabs: CardTabInfo[]; tab: CardTab; onTab: (t: CardTab) => void }) {
  if (tabs.length < 2) return null;
  return (
    <div role="tablist" aria-label="Card sections" className="-mx-1 mb-3 flex flex-wrap gap-x-1 border-b border-ink-800 px-1">
      {tabs.map((t) => (
        <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} aria-disabled={!!t.off}
          title={t.off} onClick={() => { if (!t.off) onTab(t.id); }}
          className={cx("whitespace-nowrap border-b-2 px-2 py-1.5 text-xs font-medium transition",
            t.off ? "cursor-default border-transparent text-ink-600"
              : tab === t.id ? "border-ember-400 text-ember-300" : "border-transparent text-ink-400 hover:text-ink-200")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** How someone feels about others and how others feel about them, strongest feelings first. */
export function Relationships({ rel, name, go }: { rel: NonNullable<PlaceDetail["relationships"]>; name: string; go: (id: string) => void }) {
  const row = (r: (typeof rel)[number], i: number) => (
    <li key={`${r.way}-${r.id}-${i}`} className="flex items-center gap-2">
      <span className="min-w-0 flex-1 truncate"><Follow id={r.id} name={r.name} go={go} />{r.label && <span className="text-ink-400"> · {r.label}</span>}</span>
      <span className="w-24 shrink-0"><TrustBar value={r.trust ?? 0} /></span>
      <span className={cx("w-9 shrink-0 text-right font-mono text-xs", (r.trust ?? 0) < 0 ? "text-rose-300" : "text-emerald-300")}
        title="Trust, from -100 (hatred) to +100 (devotion)">{(r.trust ?? 0) > 0 ? "+" : ""}{r.trust ?? 0}</span>
    </li>
  );
  const out = rel.filter((r) => r.way === "out"), inn = rel.filter((r) => r.way === "in");
  return <>
    {!!out.length && <Section title={`How ${name} feels`}>{out.map(row)}</Section>}
    {!!inn.length && <Section title={`How others feel about ${name}`}>{inn.map(row)}</Section>}
  </>;
}

/** The DM's last edit to this, with Undo (a new save that takes just that edit back). */
export function LastEdit({ edit, branch, onUndone }: { edit: NonNullable<PlaceDetail["last_edit"]>; branch: string; onUndone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const undo = async () => {
    setBusy(true); setErr(null);
    try { await api.undoEdit(edit.commit, branch); onUndone(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="mb-2 text-xs text-ink-400">
      You changed {edit.fields} on {new Date(edit.timestamp * 1000).toLocaleString()}.{" "}
      <button type="button" disabled={busy} onClick={undo} className="font-medium text-ember-300 underline-offset-2 hover:underline">
        {busy ? "Undoing…" : "Undo"}
      </button>
      {err && <span className="text-rose-300"> {err}</span>}
    </div>
  );
}

export function branchLabel(branch: string) {
  return branch === "main" ? "canon" : `the forecast ${branch.replace(/^forecast\//, "")}`;
}

/** Where a change made here lands: canon or a forecast, from which day. Amber, with a way back, when the day slider
 * isn't on today (a change then rewrites the world from that past day on). */
export const MARCHERS = ["Company", "Character"];
const PACE_LABEL: Record<string, string> = { army: "Army (slowest: baggage and foot)", foot: "On foot", horse: "Mounted" };

/** Send a company (its people go with it) or a person to a place: the road, the days, the arrival (POST /world/march). */
export function MarchTo({ detail, branch, day, onDone, onCancel }: {
  detail: PlaceDetail; branch: string; day: number | null; onDone: () => void; onCancel: () => void;
}) {
  const [places, setPlaces] = useState<NamedDoc[]>([]);
  const [to, setTo] = useState("");
  const [pace, setPace] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.names(["Location"], branch, day).then(setPlaces).catch(() => undefined); }, [branch, day]);
  const go = async () => {
    if (!to || !(await confirmWrite(`Sending ${detail.name} on the march`))) return;
    setBusy(true); setErr(null);
    try {
      await api.march({ id: detail.id, to, branch, day, pace: pace || null });
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="mb-3 space-y-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
      <Field label={detail.on_road ? "Turn about: march instead to" : "March to"}
        hint={detail.type === "Company" ? "Its people with it go too. Along the roads where there are any." : "Along the roads where there are any."}>
        <RefPicker value={to} choices={places.filter((p) => p.id !== detail.id)} onChange={setTo} placeholder="Pick a place" />
      </Field>
      <Field label="Pace">
        <select className={inputCls} value={pace} onChange={(e) => setPace(e.target.value)}>
          <option value="">{detail.type === "Company" ? "As suits it" : "On foot"}</option>
          {Object.entries(PACE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Field>
      <ErrorBox error={err} />
      <div className="flex gap-2">
        <Button variant="primary" disabled={!to || busy} onClick={go}>{busy ? "Setting out…" : "Set out"}</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

export function WriteBar({ branch, day, today, onToday, compact }: {
  branch: string; day: number | null; today: number | null; onToday: () => void; compact?: boolean;
}) {
  const past = day !== null && today !== null && day < today;
  const on = day ?? today;
  return (
    <div role="status" className={cx("flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md text-xs",
      compact ? "mb-1.5" : "mb-2", past ? "bg-amber-500/15 px-2 py-1.5 text-amber-200 ring-1 ring-amber-500/40" : "text-ink-400")}>
      <span>
        Changes here save to <b className={past ? "" : "text-ink-200"}>{branchLabel(branch)}</b>
        {on !== null && <>, from day {on}{past ? <>: {plural(today! - day!, "day")} before today</> : " (today)"}</>}.
      </span>
      {past && <button type="button" className="font-medium text-amber-100 underline underline-offset-2" onClick={onToday}>Jump to today</button>}
    </div>
  );
}

export function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}
