/** The dungeon wizard (Atlas right-click, "⛏ Dungeon here…"): what kind, who lives there, how big, its story, then a
 * preview of every level (rooms, ways, the DM's key) before one save. The backend plans it (dungeon/service.py): the
 * preview is exactly what is saved, the seed decides the layout and "Another layout" picks a new one.
 * (#252) Any step reached can be gone back to without losing what was chosen; the plan is redrawn as you choose (a
 * sketch and summary beside every step, each line a way back to its step), and a size knob sets levels and rooms. */
import { useEffect, useRef, useState } from "react";

import { api, type DungeonLevel, type DungeonPlan, type DungeonSpec, type DungeonSuggest } from "../api";
import { Button, ErrorBox, Field, Spinner, cx, inputCls } from "../ui";
import { confirmWrite } from "./cardParts";
import { ask, Modal } from "../dialogs";
import { ArrowLeft, ArrowRight, GameIcon, Icon, Play, RotateCcw } from "../icons";
import { Knob, Steps, SummaryRow } from "../wizard";

const STEPS = ["Kind", "Denizens", "Size", "Story", "Preview"];
/** The size knob: levels x rooms a level. */
const SIZES = [
  { id: "small", label: "Small", levels: 1, rooms: 5, hint: "One level of 5 rooms: a night's delve" },
  { id: "medium", label: "Medium", levels: 2, rooms: 7, hint: "Two levels of 7 rooms" },
  { id: "large", label: "Large", levels: 3, rooms: 10, hint: "Three levels of 10 rooms: a few sessions" },
  { id: "huge", label: "Huge", levels: 4, rooms: 14, hint: "Four levels of 14 rooms: a campaign's dungeon" },
] as const;

export function DungeonWizard({ at, branch, day, onClose, onMade }: {
  at: { lon: number; lat: number }; branch: string; day: number | null;
  onClose: () => void; onMade: (id: string, job: string | null | undefined) => void;
}) {
  const [sug, setSug] = useState<DungeonSuggest | null>(null);
  const [step, setStepRaw] = useState(0);
  const [reached, setReached] = useState(0);
  const setStep = (i: number) => { setStepRaw(i); setReached((r) => Math.max(r, i)); };
  const [touched, setTouched] = useState(false);   // anything chosen: ask before closing
  const [kind, setKind] = useState("");
  const [name, setName] = useState("");
  const [named, setNamed] = useState(false);   // the DM typed a name: keep it when the kind changes
  const [denizens, setDenizens] = useState<string[]>([]);
  const [boss, setBoss] = useState("");
  const [lairOf, setLairOf] = useState("");
  const [levels, setLevels] = useState(2);
  const [rooms, setRooms] = useState(7);
  const [partyLevel, setPartyLevel] = useState(3);
  const [partySize, setPartySize] = useState(4);
  const [story, setStory] = useState("");
  const [style, setStyle] = useState("plain");
  const [maker, setMaker] = useState("monsters");
  const [age, setAge] = useState("old");
  const [seed, setSeed] = useState("");
  const [localsKnow, setLocalsKnow] = useState(true);
  const [party, setParty] = useState<"visited" | "heard" | null>(null);
  const [toVtt, setToVtt] = useState(true);
  const [plan, setPlan] = useState<DungeonPlan | null>(null);
  const [shown, setShown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.dungeonSuggest(at.lon, at.lat, branch, day).then((s) => {
      const k0 = s.kinds[0];
      setSug(s); setKind(k0?.id ?? "lair"); setName(k0?.name ?? "");
      setStory(k0?.hooks[0] ?? ""); setSeed(s.seed);
      setStyle(k0?.styles[0]?.id ?? "plain"); setMaker(k0?.maker ?? "monsters"); setAge(k0?.age ?? "old");
      setLevels(s.levels); setRooms(s.rooms); setPartyLevel(s.party.level); setPartySize(s.party.size);
    }).catch((e) => setErr(String(e?.message ?? e)));
  }, [at.lon, at.lat, branch, day]);

  const k = sug?.kinds.find((x) => x.id === kind);
  const offered = (h: string) => !h || !!sug?.kinds.some((x) => x.hooks.includes(h) || x.styles.some((f) => f.hooks.includes(h)));
  const chooseKind = (id: string) => {
    if (id === kind) return;   // the same kind again: keep its denizens and master
    const nk = sug?.kinds.find((x) => x.id === id);
    setKind(id); setDenizens([]); setBoss("");
    if (!nk) return;
    const f = nk.styles[0];
    setStyle(f?.id ?? "plain"); setMaker(f?.maker ?? nk.maker); setAge(nk.age);
    if (!named) setName(f?.name ?? nk.name);
    if (offered(story)) setStory((f?.hooks ?? nk.hooks)[0]);
  };
  const chooseStyle = (id: string) => {
    const f = k?.styles.find((x) => x.id === id);
    setStyle(id);
    if (!f) return;
    setMaker(f.maker);
    if (!named) setName(f.name);
    if (offered(story)) setStory(f.hooks[0]);
  };
  const flavour = k?.styles.find((x) => x.id === style);
  const spec = (): DungeonSpec => ({
    lon: at.lon, lat: at.lat, kind, name: name.trim() || null, levels, rooms, party_level: partyLevel,
    party_size: partySize, denizens, boss: lairOf ? null : boss || null, lair_of: lairOf || null,
    story: story.trim() || null, seed, town: sug?.town ?? null, locals_know: localsKnow, party, to_vtt: toVtt,
    style, maker, age, biome: sug?.biome?.index ?? null,
  });
  // the plan, redrawn as the choices change (a quarter-second after the last one); stale answers are dropped
  const asked = useRef(0);
  const [planning, setPlanning] = useState(false);
  const key = sug ? JSON.stringify(spec()) : "";
  useEffect(() => {
    if (!key) return;
    const n = ++asked.current;
    const t = setTimeout(() => {
      setPlanning(true);
      api.dungeonPlan({ ...(JSON.parse(key) as DungeonSpec), branch })
        .then((p) => {
          if (n !== asked.current) return;
          setPlan(p); setShown((s) => Math.min(s, p.levels.length - 1)); setErr(null);
        })
        .catch((e) => n === asked.current && setErr(String((e as Error)?.message ?? e)))
        .finally(() => n === asked.current && setPlanning(false));
    }, 250);
    return () => clearTimeout(t);
  }, [key, branch]);
  const another = () => { setSeed(`${sug?.seed ?? "d"}|${Math.random().toString(36).slice(2, 8)}`); setTouched(true); };
  const next = () => setStep(step + 1);
  const close = async () => {
    if (touched && !(await ask({ title: "Leave the dungeon wizard?", body: "What you chose here is lost.", yes: "Leave", no: "Keep going" }))) return;
    onClose();
  };
  const size = SIZES.find((s) => s.levels === levels && s.rooms === rooms)?.id ?? null;
  const done = (i: number) => (i === 1 ? !!(denizens.length || boss || lairOf) : i === 3 ? !!story.trim() : i < reached);
  const save = async () => {
    if (!(await confirmWrite("Making the dungeon"))) return;
    setBusy(true); setErr(null);
    try {
      const r = await api.dungeonSave({ ...spec(), branch, day });
      onMade(r.id, r.job);
    } catch (e) { setErr(String((e as Error)?.message ?? e)); setBusy(false); }
  };

  const chip = (on: boolean) => cx("rounded-full border px-2 py-0.5 text-xs",
    on ? "border-ember-400 bg-ember-500/20 text-ember-100" : "border-ink-600 text-ink-300 hover:border-ink-400");
  return (
    <Modal open sticky onClose={() => void close()} label="Make a dungeon" className="h-[min(92dvh,44rem)] max-w-4xl">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-ink-700 px-4 py-2">
          <span className="font-display text-lg text-ink-100"><GameIcon name="dungeon-gate" className="text-ember-300" /> A dungeon here</span>
          <span className="text-xs text-ink-400">
            {sug ? [sug.biome?.name, sug.nearest ? `${sug.nearest.km} km ${sug.nearest.direction} of ${sug.nearest.name}` : null]
              .filter(Boolean).join(" · ") : "Looking at the spot…"}
          </span>
          <Steps steps={STEPS} at={step} reached={sug ? reached : -1} onGo={setStep} done={done} className="w-full sm:ml-auto sm:w-auto" />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4" onChangeCapture={() => setTouched(true)} onClickCapture={(e) => {
          if ((e.target as Element).closest?.("button")) setTouched(true);
        }}>
          {!sug && !err && <Spinner />}
          <div className={cx(step < 4 && sug && "grid gap-4 md:grid-cols-[minmax(0,1fr)_15rem]")}>
          <div className="min-w-0">
          {sug && step === 0 && (
            <div className="space-y-3">
              <div className="grid gap-2 sm:grid-cols-2">
                {sug.kinds.map((x, i) => (
                  <button key={x.id} type="button" onClick={() => chooseKind(x.id)}
                    className={cx("rounded-lg border p-2 text-left", x.id === kind ? "border-ember-400 bg-ember-500/10" : "border-ink-700 hover:border-ink-500")}>
                    <div className="text-sm font-medium text-ink-100">{x.label}{i < 2 && <span className="ml-1 text-xs text-ember-300">suits this spot</span>}
                      {x.legendary && <span className="ml-1 text-xs text-amber-300">legendary</span>}</div>
                    <div className="text-xs text-ink-400">{x.blurb}</div>
                  </button>
                ))}
              </div>
              {k && k.styles.length > 1 && (
                <Field label="Flavour" hint={flavour?.blurb}>
                  <div className="flex flex-wrap gap-1">
                    {k.styles.map((f) => (
                      <button key={f.id} type="button" className={chip(style === f.id)} onClick={() => chooseStyle(f.id)}>{f.label}</button>
                    ))}
                  </div>
                </Field>
              )}
              <div className="grid gap-2 sm:grid-cols-2">
                <Field label="Made by" hint={sug.makers.find((m) => m.id === maker)?.blurb}>
                  <select className={inputCls} value={maker} onChange={(e) => setMaker(e.target.value)}>
                    {sug.makers.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                  </select>
                </Field>
                <Field label="Age" hint={`Its state: ${sug.ages.find((a) => a.id === age)?.condition ?? ""}. Older is more fallen in, its traps more often broken (a sealed tomb's only deadlier), its hoard richer.`}>
                  <select className={inputCls} value={age} onChange={(e) => setAge(e.target.value)}>
                    {sug.ages.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                  </select>
                </Field>
              </div>
              <Field label="Name">
                <input className={inputCls} value={name} maxLength={80} onChange={(e) => { setName(e.target.value); setNamed(true); }} />
              </Field>
            </div>
          )}
          {sug && k && step === 1 && (
            <div className="space-y-4">
              {!!sug.creatures.length && (
                <Field label="Whose lair is it?" hint="A creature of the world nearby can rule here: it moves into the deepest room.">
                  <div className="flex flex-wrap gap-1">
                    <button type="button" className={chip(!lairOf)} onClick={() => setLairOf("")}>A new master</button>
                    {sug.creatures.map((c) => (
                      <button key={c.id} type="button" className={chip(lairOf === c.id)} onClick={() => setLairOf(c.id)}
                        title={`${c.where}, ${c.km} km away`}>{c.name}{c.challenge ? ` (CR ${c.challenge})` : ""}</button>
                    ))}
                  </div>
                </Field>
              )}
              {!lairOf && !!k.bosses.length && (
                <Field label="Its master" hint="Picked to be a hard fight for the party, if you leave it.">
                  <div className="flex flex-wrap gap-1">
                    <button type="button" className={chip(!boss)} onClick={() => setBoss("")}>Any</button>
                    {k.bosses.map((b) => <button key={b} type="button" className={chip(boss === b)} onClick={() => setBoss(b)}>{b}</button>)}
                  </div>
                </Field>
              )}
              <Field label="Who else lives here" hint="None picked: the usual sort for this kind. Only creatures the party can face are offered.">
                <div className="flex flex-wrap gap-1">
                  {k.denizens.map((d) => (
                    <button key={d} type="button" className={chip(denizens.includes(d))}
                      onClick={() => setDenizens((ds) => (ds.includes(d) ? ds.filter((x) => x !== d) : [...ds, d]))}>{d}</button>
                  ))}
                </div>
              </Field>
            </div>
          )}
          {sug && step === 2 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <Knob label="Size" options={SIZES} value={size}
                  onChange={(id) => { const s = SIZES.find((x) => x.id === id)!; setLevels(s.levels); setRooms(s.rooms); }} />
              </div>
              <Field label={`Levels: ${levels}`} hint="Each level is its own battle map, linked by stairs.">
                <input type="range" min={1} max={4} value={levels} onChange={(e) => setLevels(+e.target.value)} className="w-full" />
              </Field>
              <Field label={`Rooms a level: ${rooms}`}>
                <input type="range" min={3} max={15} value={rooms} onChange={(e) => setRooms(+e.target.value)} className="w-full" />
              </Field>
              <Field label="Party level" hint={sug.party.name ? `From ${sug.party.name}` : "No party in the world: a guess"}>
                <input type="number" className={inputCls} min={1} max={20} value={partyLevel} onChange={(e) => setPartyLevel(Math.max(1, Math.min(20, +e.target.value || 1)))} />
              </Field>
              <Field label="Adventurers">
                <input type="number" className={inputCls} min={1} max={8} value={partySize} onChange={(e) => setPartySize(Math.max(1, Math.min(8, +e.target.value || 1)))} />
              </Field>
            </div>
          )}
          {sug && k && step === 3 && (
            <div className="space-y-3">
              <Field label="Why would anyone go there?" hint="Pick a hook or write your own; it goes in the dungeon's description.">
                <div className="mb-2 flex flex-col gap-1">
                  {(flavour?.hooks ?? k.hooks).map((h) => <button key={h} type="button" className={cx(chip(story === h), "text-left")} onClick={() => setStory(h)}>{h}</button>)}
                </div>
                <textarea className={inputCls} rows={3} value={story} maxLength={2000} onChange={(e) => setStory(e.target.value)} />
              </Field>
              <label className="flex items-center gap-2 text-sm text-ink-200">
                <input type="checkbox" checked={localsKnow} onChange={(e) => setLocalsKnow(e.target.checked)} />
                {sug.town ? `The people of ${sug.town} know where the way in is` : "Locals know where the way in is"}
              </label>
              <div className="flex flex-wrap items-center gap-1 text-sm text-ink-200">
                The party:
                {([[null, "doesn't know of it"], ["heard", "has heard of it"], ["visited", "has been there"]] as const).map(([v, l]) => (
                  <button key={l} type="button" className={chip(party === v)} onClick={() => setParty(v)}>{l}</button>
                ))}
              </div>
            </div>
          )}
          {step === 4 && (
            <div className="space-y-3">
              {!plan && planning && <Spinner />}
              {plan && <>
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="text-lg font-semibold text-ink-100">{plan.name}</span>
                  <span className="text-xs text-ink-400">{plan.rooms} rooms · {plan.xp.toLocaleString()} XP of denizens · for {plan.party_size} at level {plan.party_level}</span>
                  {planning && <Spinner />}
                  <Button variant="ghost" className="ml-auto" disabled={busy || planning} onClick={another}><Icon of={RotateCcw} /> Another layout</Button>
                </div>
                {plan.history && <p className="text-xs italic text-ink-300">{plan.history}{plan.legendary ? " A legendary lair: its name is known far and wide." : ""}</p>}
                {plan.levels.length > 1 && (
                  <div className="flex gap-1">
                    {plan.levels.map((l) => (
                      <button key={l.index} type="button" className={chip(shown === l.index)} onClick={() => setShown(l.index)}>Level {l.index + 1}</button>
                    ))}
                  </div>
                )}
                <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                  <LevelSketch level={plan.levels[shown]} />
                  <ol className="max-h-[50dvh] space-y-2 overflow-y-auto pr-1 text-xs">
                    {plan.levels[shown].rooms.map((r) => (
                      <li key={r.id} className="rounded border border-ink-700 p-2">
                        <div className="font-medium text-ink-100">{r.title}</div>
                        <div className="whitespace-pre-line text-ink-300">{r.key}</div>
                      </li>
                    ))}
                  </ol>
                </div>
                <label className="flex items-center gap-2 text-sm text-ink-200">
                  <input type="checkbox" checked={toVtt} onChange={(e) => setToVtt(e.target.checked)} />
                  Draw each level for your tabletop now (denizens as hidden tokens; secrets only on the DM's screen)
                </label>
              </>}
            </div>
          )}
          </div>
          {sug && step < 4 && (
            <aside aria-label="So far" className="space-y-2 rounded-lg border border-ink-700 bg-ink-950/40 p-2.5 md:self-start">
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium uppercase tracking-wide text-ink-400">So far</span>
                {planning && <Spinner className="h-3 w-3" />}
                <button type="button" className="ml-auto text-xs text-ember-300 hover:text-ember-200 disabled:opacity-40"
                  disabled={planning} onClick={another} title="The same choices, laid out another way"><Icon of={RotateCcw} /> Another layout</button>
              </div>
              {plan && <button type="button" className="block w-full" onClick={() => setStep(4)} title="See every level and its key">
                <LevelSketch level={plan.levels[0]} /></button>}
              <dl className="space-y-1">
                <SummaryRow k="Name" onEdit={() => setStep(0)}>{name.trim() || plan?.name || "—"}</SummaryRow>
                <SummaryRow k="Kind" onEdit={() => setStep(0)}>
                  {[k?.label, k && k.styles.length > 1 ? flavour?.label : null].filter(Boolean).join(", ")}</SummaryRow>
                <SummaryRow k="Made by" onEdit={() => setStep(0)}>
                  {[sug.makers.find((m) => m.id === maker)?.label, sug.ages.find((a) => a.id === age)?.label].filter(Boolean).join(", ")}</SummaryRow>
                <SummaryRow k="Master" onEdit={() => setStep(1)}>
                  {lairOf ? sug.creatures.find((c) => c.id === lairOf)?.name : boss || "Any"}</SummaryRow>
                <SummaryRow k="Others" onEdit={() => setStep(1)}>{denizens.join(", ") || "The usual sort"}</SummaryRow>
                <SummaryRow k="Size" onEdit={() => setStep(2)}>
                  {levels} level{levels > 1 ? "s" : ""} × {rooms} rooms · for {partySize} at level {partyLevel}</SummaryRow>
                {plan && <SummaryRow k="Denizens">{plan.xp.toLocaleString()} XP</SummaryRow>}
                <SummaryRow k="Hook" onEdit={() => setStep(3)}>
                  <span className="line-clamp-2">{story.trim() || "None yet"}</span></SummaryRow>
              </dl>
            </aside>
          )}
          </div>
          <ErrorBox error={err} />
        </div>
        <div className="flex items-center gap-2 border-t border-ink-700 px-4 py-2">
          <Button variant="ghost" disabled={busy} onClick={() => (step ? setStep(step - 1) : void close())}>{step ? <><Icon of={ArrowLeft} /> Back</> : "Cancel"}</Button>
          <div className="ml-auto" />
          {step < 4 && <Button disabled={!sug || busy} onClick={next}>Next <Icon of={ArrowRight} /></Button>}
          {step === 4 && <Button variant="primary" disabled={!plan || busy || planning} onClick={() => void save()}>Make it</Button>}
        </div>
    </Modal>
  );
}

/** A level as a plan: rooms (hidden ones dashed), ways (secret ones dotted), numbers, stairs. */
export function LevelSketch({ level }: { level: DungeonLevel }) {
  const [w, h] = level.size;
  return (
    <svg viewBox={`-1 -1 ${w + 2} ${h + 2}`} className="w-full rounded-lg border border-ink-700 bg-ink-950">
      <defs>
        <pattern id="sq" width="1" height="1" patternUnits="userSpaceOnUse">
          <path d="M1 0H0V1" fill="none" stroke="#2a2622" strokeWidth="0.04" />
        </pattern>
      </defs>
      <rect x={0} y={0} width={w} height={h} fill="url(#sq)" />
      {level.ways.map((wy, i) => (
        <polyline key={i} points={wy.pts.map((p) => p.join(",")).join(" ")} fill="none"
          stroke={wy.secret ? "#e0a050" : "#8a7f70"} strokeWidth={wy.secret ? 0.35 : wy.width}
          strokeDasharray={wy.secret ? "0.5 0.5" : undefined} strokeLinejoin="round" />
      ))}
      {level.rooms.map((r) => (
        <g key={r.id}>
          <polygon points={r.pts.map((p) => p.join(",")).join(" ")} fill={r.monsters.length ? "#4a3a30" : "#3a3631"}
            stroke={r.hidden ? "#e0a050" : "#b8a890"} strokeWidth={0.18} strokeDasharray={r.hidden ? "0.6 0.4" : undefined} />
          <text x={r.cx} y={r.cy} fontSize={1.4} textAnchor="middle" dominantBaseline="central" fill="#f4e4c8">
            {r.n}{level.stairs.down === r.id ? " ▼" : level.stairs.up === r.id ? " ▲" : ""}{r.trap ? " ⚠" : ""}
          </text>
        </g>
      ))}
    </svg>
  );
}

/** On a dungeon's card (DM view): each level's sketch and key, and putting a level on the table. */
export function DungeonCard({ id, branch }: { id: string; branch: string }) {
  const [plan, setPlan] = useState<DungeonPlan | null>(null);
  const [shown, setShown] = useState(0);
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.dungeon(id, branch).then(setPlan).catch(() => setPlan(null)); }, [id, branch]);
  if (!plan) return null;
  const level = plan.levels[shown];
  const drawn = (plan.maps ?? []).some((m) => m.level === shown);
  const table = async (redraw: boolean) => {
    setErr(null); setNote(null);
    try {
      const r = await api.dungeonTable(id, { level: shown, redraw, branch });
      setNote(r.job ? "Drawing the levels for your tabletop (see the job tray); this one goes on the table when done."
        : r.job === null ? "No tabletop is set up." : `Level ${shown + 1} is on the table, under fog.`);
    } catch (e) { setErr(String((e as Error)?.message ?? e)); }
  };
  return (
    <div className="mt-3 rounded-lg border border-ink-700 p-2">
      <div className="mb-1 flex flex-wrap items-center gap-1">
        <span className="text-xs font-medium uppercase tracking-wide text-ink-400">Dungeon</span>
        <span className="text-xs text-ink-400">{plan.levels.length} level{plan.levels.length > 1 ? "s" : ""} · {plan.rooms} rooms · level {plan.party_level} party</span>
        {plan.levels.length > 1 && plan.levels.map((l) => (
          <button key={l.index} type="button" onClick={() => setShown(l.index)}
            className={cx("rounded px-1.5 text-xs", shown === l.index ? "bg-ember-500/30 text-ember-100" : "text-ink-300 hover:text-ink-100")}>{l.index + 1}</button>
        ))}
      </div>
      <LevelSketch level={level} />
      <div className="mt-2 flex flex-wrap gap-1">
        <Button onClick={() => void table(false)} title="Fog hides it until you reveal it; denizens are hidden tokens">
          <Icon of={Play} /> {drawn ? `Level ${shown + 1} on the table` : "Draw and put on the table"}</Button>
        {drawn && <Button variant="ghost" onClick={() => void table(true)} title="Draw every level again, with whoever is in each room now"><Icon of={RotateCcw} /> Redraw</Button>}
        <Button variant="ghost" onClick={() => setOpen(!open)}>{open ? "Hide the key" : "The key"}</Button>
      </div>
      {note && <div className="mt-1 text-xs text-ink-300">{note}</div>}
      <ErrorBox error={err} />
      {open && (
        <ol className="mt-2 space-y-1 text-xs">
          {level.rooms.map((r) => (
            <li key={r.id}><span className="font-medium text-ink-100">{r.title}</span>
              <div className="whitespace-pre-line text-ink-300">{r.key}</div></li>
          ))}
        </ol>
      )}
    </div>
  );
}
