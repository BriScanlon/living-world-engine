import { useEffect, useRef, useState } from "react";
import { api, PlanPins, TownPlan, WizardVersion } from "../../api";
import { confirmWrite } from "../cardParts";
import { Modal } from "../../dialogs";
import { Button, cx, inputCls, Spinner } from "../../ui";
import { ExternalLink, Icon, LayoutGrid, MapPin, Pencil, Play } from "../../icons";

/** A settlement's plan from Watabou's Medieval Fantasy City Generator (villages too, so their plans go on the globe
 * like a town's), linked the way Azgaar's map generator links it. Drawn on Watabou's site; nothing is stored. */
export function TownPlanView({ plan, name, placeId, branch, day, dm, onSaved }: {
  plan: TownPlan; name: string; placeId: string; branch: string; day: number | null; dm: boolean; onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [pinning, setPinning] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const what = plan.generator === "village" ? "Village plan" : "Town plan";
  // Render it into the tabletop's library (Chromium on the VTT draws Watabou's page), link it to this place, and
  // with `push` put it on the table: polled like a painting.
  const save = async (push: boolean) => {
    if (!(await confirmWrite("Saving the town plan"))) return;
    setBusy(true); setErr(null); setStatus("Asking the tabletop to draw it…");
    try {
      const { job } = await api.saveTownPlan(placeId, { branch, day, push });
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (!alive.current) return;
        const s = await api.collectPaint(job);
        if (s.status === "error") throw new Error(s.error ?? "The tabletop couldn't save the plan");
        if (s.status === "done" && s.linked) {
          setStatus(push ? `Saved to your tabletop library and shown on the tabletop.` : `Saved to your tabletop library.`);
          onSaved();
          return;
        }
        setStatus(`${s.message || "Drawing the plan"}… ${s.progress != null ? Math.round(s.progress * 100) + "%" : ""}`);
      }
    } catch (e) {
      if (alive.current) { setErr(e instanceof Error ? e.message : String(e)); setStatus(null); }
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-ink-400">
        {what}
        <a className="ml-auto normal-case tracking-normal text-ember-300 hover:underline" href={plan.link} target="_blank"
          rel="noreferrer" title={`Open ${name} full size on Watabou's ${plan.generator === "village" ? "Village" : "Medieval Fantasy City"} Generator`}>
          Open full size <Icon of={ExternalLink} />
        </a>
      </div>
      {open ? (
        <iframe src={plan.preview} title={`${what}: ${name}`} loading="lazy"
          className="h-56 w-full rounded-lg border border-ink-700 bg-[#f4efe1]" referrerPolicy="no-referrer" />
      ) : (
        <button type="button" onClick={() => setOpen(true)}
          className="flex h-14 w-full items-center justify-center gap-2 rounded-lg border border-dashed border-ink-600 text-sm text-ink-300 hover:border-ember-500 hover:text-ember-300">
          <Icon of={LayoutGrid} /> Show the {what.toLowerCase()} of {name}
        </button>
      )}
      {plan.from_lore && Object.keys(plan.from_lore).length > 0 && (
        <p className="mt-1 text-[11px] text-ink-400">
          Matches its lore: {Object.entries(plan.from_lore).map(([k, words]) =>
            `${{ plaza: "a market square", temple: "a temple", walls: "walls", citadel: "a castle", shanty: "a shanty town" }[k] ?? k} (${words.join(", ")})`).join("; ")}.
        </p>
      )}
      {dm && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Button variant="primary" disabled={busy} onClick={() => save(true)}
            title="Save this plan to your tabletop's library, link it to this place, and show it on the tabletop">
            {busy ? <Spinner /> : <Icon of={Play} />} Show on the tabletop
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => save(false)}
            title="Save it to your tabletop's library and link it to this place, without changing the table">
            Save to library
          </Button>
          {plan.generator !== "custom" && (
            <Button variant="secondary" disabled={busy} onClick={() => setPinning(true)}
              title="Show where this place's districts, buildings and hideouts are on its saved plan">
              <Icon of={MapPin} /> Pin places
            </Button>
          )}
        </div>
      )}
      {dm && (
        <OwnPlan placeId={placeId} name={name} branch={branch} day={day} onSaved={onSaved} />
      )}
      {pinning && (
        <PlanPinEditor placeId={placeId} branch={branch} day={day} onClose={() => setPinning(false)}
          onResave={() => save(false)} onSaved={onSaved} />
      )}
      {status && <p className="mt-1 text-xs text-emerald-300">{status}</p>}
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
      <p className="mt-1 text-[11px] text-ink-500">
        Drawn by Watabou's free generators, the same plan every time{dm ? "; saved plans stay in your tabletop's map library" : ""}.
      </p>
    </div>
  );
}

const LAYOUT_CHOICES: [string, string, string][] = [
  ["", "Its people's own", "What its holder builds: rings of walls for a volcanic citadel's people, else a planned Roman colony"],
  ["citadel", "Ringed citadel", "A proud people's mountain hold: walled rings rising in rank, staggered gates, the citadel at the heart, a walled foreign quarter outside"],
  ["grown", "Grown", "Old Rome or London: streets that grew over centuries, winding from the gates to the centre"],
  ["planned", "Planned", "A founded Roman colony: a regular grid at the core, each newer quarter turned a little"],
  ["grid", "Grid", "Alexandria: one grid for the whole city, two great avenues crossing at the centre"],
];

/** Our own city generator (atlas/citygen): the town laid out where it is on the atlas, from what the world says about
 * it (its people, walls, port, great buildings and districts), saved as its plan and laid on the globe. */
function OwnPlan({ placeId, name, branch, day, onSaved }: {
  placeId: string; name: string; branch: string; day: number | null; onSaved: () => void;
}) {
  const [layout, setLayout] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const draw = async (push: boolean) => {
    if (!(await confirmWrite("Drawing the plan"))) return;
    setBusy(true); setErr(null); setStatus("Laying out the streets…");
    try {
      const { job } = await api.ownPlan(placeId, { branch, day, layout, push });
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (!alive.current) return;
        const s = await api.ownPlanJob(job);
        if (s.status === "failed") throw new Error(s.error ?? "The plan couldn't be drawn");
        if (s.status === "done") {
          const sp = s.spec;
          setStatus(`Drawn and saved${push ? " and put on the table" : ""}${sp ? `: ${sp.population.toLocaleString()} people, ${sp.layout === "citadel" ? "a ringed citadel, " : ""}${sp.walls === "boundary" ? "walled" : "unwalled"}${sp.wharves ? `, ${sp.wharves} wharves` : ""}, ${sp.landmarks.join(", ")}` : ""}. Zoom in on the globe to walk its streets.`);
          onSaved();
          return;
        }
        setStatus(s.message ?? "Working…");
      }
    } catch (e) {
      if (alive.current) { setErr(e instanceof Error ? e.message : String(e)); setStatus(null); }
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  return (
    <div className="mt-3 rounded-lg border border-ink-700 bg-ink-950/40 p-2.5">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">Draw our own plan</div>
      <p className="mb-2 text-[11px] text-ink-400">
        {name} laid out where it stands on the atlas, from its population, lore (walls, port, palace, baths…) and
        districts. Takes about a minute; it replaces the saved plan and the streets on the globe.
      </p>
      <div className="flex flex-wrap items-center gap-1.5">
        <select className={cx(inputCls, "w-auto")} value={layout} onChange={(e) => setLayout(e.target.value)} disabled={busy}
          title={LAYOUT_CHOICES.find((l) => l[0] === layout)?.[2]}>
          {LAYOUT_CHOICES.map(([v, label, hint]) => <option key={v} value={v} title={hint}>{label} streets</option>)}
        </select>
        <Button variant="primary" disabled={busy} onClick={() => draw(false)}
          title="Draw it, save it to your tabletop's library as this town's plan, and lay it on the globe">
          {busy ? <Spinner /> : <Icon of={Pencil} />} Draw
        </Button>
        <Button variant="secondary" disabled={busy} onClick={() => draw(true)} title="The same, and show it on the tabletop">
          Draw and show on the tabletop
        </Button>
      </div>
      <p className="mt-1 text-[11px] text-ink-500">{LAYOUT_CHOICES.find((l) => l[0] === layout)?.[2]}.</p>
      {status && <p className="mt-1 text-xs text-emerald-300">{status}</p>}
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** Pin a town's places on its saved plan: Watabou's plan doesn't say where its districts are, so the DM shows where
 * each place is. Pins are numbered like the key; saving redraws the library map (and the table, if it's showing). */
function PlanPinEditor({ placeId, branch, day, onClose, onResave, onSaved }: {
  placeId: string; branch: string; day: number | null; onClose: () => void; onResave: () => void; onSaved: () => void;
}) {
  const [info, setInfo] = useState<PlanPins | null>(null);
  const [pins, setPins] = useState<Record<string, [number, number] | null>>({});
  const [pick, setPick] = useState<string | null>(null);
  const [broken, setBroken] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.planPins(placeId, branch, day).then((i) => {
      setInfo(i);
      setPins(Object.fromEntries(i.places.map((p) => [p.id, p.pin])));
      setPick(i.places.find((p) => !p.pin)?.id ?? i.places[0]?.id ?? null);
    }).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [placeId, branch, day]);
  const places = info?.places ?? [];
  const place = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!pick) return;
    const r = e.currentTarget.getBoundingClientRect();
    const xy: [number, number] = [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height];
    const next = { ...pins, [pick]: xy };
    setPins(next);
    // then the next place still without a pin, so placing them all is click, click, click
    const after = places.slice(places.findIndex((p) => p.id === pick) + 1).concat(places);
    setPick(after.find((p) => !next[p.id])?.id ?? pick);
  };
  const changed = places.some((p) => JSON.stringify(p.pin) !== JSON.stringify(pins[p.id] ?? null));
  const save = async () => {
    setBusy(true); setErr(null); setStatus("Redrawing the plan…");
    try {
      const r = await api.setPlanPins(placeId, { branch, day, pins });
      if (r.job) {
        for (;;) {
          await new Promise((res) => setTimeout(res, 2000));
          const s = await api.collectPaint(r.job);
          if (s.status === "error") throw new Error(s.error ?? "The tabletop couldn't draw the plan");
          if (s.status === "done") break;
          setStatus(`${s.message || "Drawing the plan"}…`);
        }
      }
      setStatus(r.map ? "Saved: the plan in your library has its pins (and the table, if it's showing it)."
        : "Pins saved. Save the plan to your library to see them on it.");
      onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); setStatus(null); }
    finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} label={`Pin places on the plan of ${info?.name ?? "this town"}`} className="h-[92dvh] max-w-none">
    <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-auto p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold text-ink-100">Pin places on the plan of {info?.name ?? "…"}</h2>
        <span className="text-xs text-ink-400">Pick a place, then click where it is on the plan.</span>
        <div className="ml-auto flex gap-1.5">
          <Button variant="primary" disabled={busy || !changed} onClick={save}>{busy ? <Spinner /> : null} Save pins</Button>
          <Button variant="ghost" onClick={onClose}>Close</Button>
        </div>
      </div>
      {status && <p className="text-xs text-emerald-300">{status}</p>}
      {err && <p className="text-xs text-rose-300">{err}</p>}
      {info && !places.length && (
        <p className="text-sm text-ink-300">{info.name} has no places in it yet: add some (or ingest your notes), then pin them.</p>)}
      {info && places.length > 0 && (!info.bare || broken) && (
        <div className="space-y-2 text-sm text-ink-300">
          <p>{info.bare ? "This plan was saved before pins could be added." : "The plan isn't in your tabletop's library yet."}
            {" "}Save it there first, then pin its places.</p>
          <Button variant="secondary" onClick={() => { onResave(); onClose(); }}>Save the plan to the library</Button>
        </div>
      )}
      {info?.bare && !broken && places.length > 0 && (
        <div className="flex flex-col gap-3 lg:flex-row">
          <div className={`relative min-w-0 flex-1 self-start ${pick ? "cursor-crosshair" : ""}`} onClick={place}>
            <img src={info.bare} alt={`Plan of ${info.name}`} onError={() => setBroken(true)}
              className="block w-full select-none rounded border border-ink-700" draggable={false} />
            {places.map((p, i) => pins[p.id] && (
              <span key={p.id} title={p.name}
                className={`pointer-events-none absolute flex h-6 w-6 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 text-xs font-bold shadow ${p.id === pick ? "border-ember-400 bg-ember-200 text-ink-950" : "border-[#342822] bg-[#faf4e6] text-[#342822]"}`}
                style={{ left: `${pins[p.id]![0] * 100}%`, top: `${pins[p.id]![1] * 100}%` }}>{i + 1}</span>
            ))}
          </div>
          <ol className="space-y-1 lg:w-72">
            {places.map((p, i) => (
              <li key={p.id}>
                <button type="button" onClick={() => setPick(p.id)}
                  className={`flex w-full items-start gap-2 rounded px-2 py-1 text-left text-sm ${p.id === pick ? "bg-ember-900/40 text-ember-200 ring-1 ring-ember-600" : "text-ink-200 hover:bg-ink-800"}`}>
                  <span className="w-5 shrink-0 text-right font-semibold">{i + 1}.</span>
                  <span className="min-w-0 flex-1">
                    {p.name}
                    <span className="block text-[11px] text-ink-400">
                      {[p.kind, p.faction].filter(Boolean).join(", ")}{pins[p.id] ? " · pinned" : p.id === pick ? " · click the plan" : " · in the key only"}
                    </span>
                  </span>
                  {pins[p.id] && (
                    <span role="button" tabIndex={0} className="text-[11px] text-ink-400 hover:text-rose-300"
                      onClick={(e) => { e.stopPropagation(); setPins({ ...pins, [p.id]: null }); }}
                      onKeyDown={(e) => { if (e.key === "Enter") { e.stopPropagation(); setPins({ ...pins, [p.id]: null }); } }}>
                      unpin
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
    </Modal>
  );
}

/** End what the New World wizard invented at a town (its districts, notables, factions based there, their goals and
 * rumors) so the DM's own lore stands alone: lists it first, ends it on confirmation (kept in history). */
export function ReplaceWizardVersion({ placeId, name, branch, day, onDone }: {
  placeId: string; name: string; branch: string; day: number | null; onDone: () => void;
}) {
  const [found, setFound] = useState<WizardVersion | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async (dry_run: boolean) => {
    if (!dry_run && !(await confirmWrite("Replacing the wizard's version"))) return;
    setBusy(true); setErr(null);
    try {
      const r = await api.replaceGenerated(placeId, { branch, day, dry_run });
      if (dry_run) {
        setFound(r);
        if (!r.places.length && !r.people.length && !r.factions.length && !r.goals.length && !r.rumors.length) {
          setMsg(`Nothing the wizard invented is left in ${name}.`); setFound(null);
        }
      } else {
        setFound(null); setMsg(`Ended ${r.ended} invented facts in ${name} from day ${r.day}. They stay in its history.`);
        onDone();
      }
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const group = (label: string, refs: { id: string; name: string }[]) => refs.length > 0 && (
    <li><span className="text-ink-400">{label}:</span> {refs.map((r) => r.name).join(", ")}</li>
  );
  return (
    <div className="mt-4 rounded-lg border border-rose-500/30 p-2.5">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-rose-300">Careful</div>
      {!found ? (
        <button type="button" disabled={busy} onClick={() => run(true)} className="text-xs text-ink-300 hover:text-ember-300"
          title="Your own lore for this place replaces what the New World wizard made up">
          {busy ? "Looking…" : "Replace the wizard's version of this place…"}
        </button>
      ) : (
        <div className="space-y-1.5 text-xs text-ink-200">
          <p>The New World wizard invented these for {name}. End them from day {found.day}, so only your own lore is
            left here? They stay in history; your party, your own additions and past events are kept.</p>
          <ul className="space-y-0.5">
            {group("Places", found.places)}{group("People", found.people)}{group("Factions", found.factions)}
            {group("Goals", found.goals)}{group("Rumours", found.rumors)}
          </ul>
          <label className="block pt-1">
            <span className="text-ink-300">Type <b>{name}</b> to confirm:</span>
            <input className={cx(inputCls, "mt-1 py-1 text-sm")} value={typed} onChange={(e) => setTyped(e.target.value)} />
          </label>
          <div className="flex gap-1.5">
            <Button variant="danger" disabled={busy || typed.trim().toLowerCase() !== name.trim().toLowerCase()}
              onClick={() => run(false)}>{busy ? <Spinner /> : null} End them</Button>
            <Button variant="ghost" onClick={() => { setFound(null); setTyped(""); }}>Cancel</Button>
          </div>
        </div>
      )}
      {msg && <p className="mt-1 text-xs text-emerald-300">{msg}</p>}
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
    </div>
  );
}
