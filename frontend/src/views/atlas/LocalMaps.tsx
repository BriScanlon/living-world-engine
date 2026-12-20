import { useEffect, useMemo, useRef, useState } from "react";
import maplibregl, { Map as MlMap } from "maplibre-gl";
import { api, Condition, LocalBrief, LocalMaps } from "../../api";
import { confirmWrite } from "../cardParts";
import { Button, cx, inputCls, Spinner } from "../../ui";
import { WriteBar } from "./CardParts";
import { ExternalLink, Icon, Play, Sparkles, X } from "../../icons";

export const LOCAL_ZOOM = 9; // close enough to pick a spot for a battle map

/** Zoomed in close: paint a battle map of the spot under the crosshair, described from the world around it. */
/** Battle maps of a whole area at once (#160): the tiles round the spot or the town's whole plan, sent across the
 * battle-map farm in waves so each is painted to match the ones made before it; followed in the job tray. */
function AreaMaps({ lon, lat, branch, day, town, cond, onStarted }: {
  lon: number; lat: number; branch: string; day: number | null; town: string | null; cond: Condition | "";
  onStarted: (message: string) => void;
}) {
  const [area, setArea] = useState<string>("");
  const [redo, setRedo] = useState(false);
  const [plan, setPlan] = useState<LocalMaps | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const body = useMemo(() => area ? {
    lon, lat, branch, day, redo, area: (area === "town" ? "town" : "around") as "town" | "around",
    radius: area === "town" ? 1 : Number(area), condition: cond || null,
  } : null, [area, lon, lat, branch, day, redo, cond]);
  useEffect(() => {
    setPlan(null); setErr(null);
    if (!body) return;
    let live = true;
    api.localMaps({ ...body, preview: true }).then((p) => { if (live) setPlan(p); })
      .catch((e) => { if (live) setErr((e as Error).message); });
    return () => { live = false; };
  }, [body]);
  const start = async () => {
    if (!body || !plan || !(await confirmWrite("Making the battle maps"))) return;
    setBusy(true); setErr(null);
    try {
      const r = await api.localMaps(body);
      onStarted(r.job ? `${r.tiles} battle maps queued in ${r.waves.length} waves: follow them in the job tray.`
        : "Every tile there already has a battle map.");
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="space-y-1 border-t border-ink-800 pt-1.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <select className={cx(inputCls, "w-auto py-1 text-xs")} value={area} onChange={(e) => setArea(e.target.value)}
          title="Battle maps that join up edge to edge, made across your battle-map machines">
          <option value="">Or a whole area at once…</option>
          <option value="1">This map and the 8 round it (3 × 3)</option>
          <option value="2">5 × 5 maps round here</option>
          <option value="3">7 × 7 maps round here</option>
          {town && <option value="town">All of {town}</option>}
        </select>
        {area && (
          <label className="flex items-center gap-1 text-xs text-ink-300" title="Make tiles that already have a map again">
            <input type="checkbox" checked={redo} onChange={(e) => setRedo(e.target.checked)} /> Redo existing
          </label>
        )}
      </div>
      {area && !plan && !err && <p className="text-xs text-ink-400"><Spinner className="h-3 w-3" /> Counting the maps…</p>}
      {plan && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-ink-300">
            {plan.tiles ? `${plan.tiles} battle maps in ${plan.waves.length} waves (neighbours never at once, so they join up)`
              : "Nothing to make"}
            {plan.existing ? `; ${plan.existing} already made, left as they are` : ""}
          </span>
          {plan.tiles > 0 && (
            <Button variant="primary" disabled={busy} onClick={start}
              title="Rendered across your battle-map machines; tiles with nothing to build are skipped">
              {busy ? <Spinner /> : <Icon of={Sparkles} />} Make {plan.tiles} battle maps
            </Button>
          )}
        </div>
      )}
      {err && <p className="text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** A local map of the spot chosen from the map's menu (right-click or long-press: "Local map here"): a town's plan,
 * a battle map built from the plan or the atlas, or a painting from the words. */
export function LocalPaint({ at, mapRef, branch, day, today, onToday, onClose, onLinked }: {
  at: { lon: number; lat: number; battle?: boolean }; mapRef: React.MutableRefObject<MlMap | null>; branch: string; day: number | null;
  today: number | null; onToday: () => void; onClose: () => void; onLinked: (place: string) => void;
}) {
  const [brief, setBrief] = useState<LocalBrief | null>(null);
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cond, setCond] = useState<Condition | "">("");
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  useEffect(() => {
    let live = true;
    setErr(null); setStatus(null); setBusy(true);
    api.localBrief(+at.lon.toFixed(6), +at.lat.toFixed(6), branch, day)
      .then((b) => {
        if (!live) return;
        setBrief(b); setName(b.name); setText(b.description);
        if (!at.battle) return;
        // "Battle map here": built from the town's plan or the atlas straight away, if it can be
        if (b.look.settlement?.plan ? b.look.settlement.on_globe : b.look.renderable) {
          setBusy(false);
          paint(true, b);
        } else {
          setErr(b.look.settlement?.plan
            ? `${b.look.settlement.name}'s plan isn't on the globe yet, so no battle map can be built from it: save its plan first, or paint one.`
            : b.look.on_land ? "No battle map can be built from the atlas here (it needs a road or river through it, in country with trees): paint one from the words instead."
            : "That's open water: no battle map here.");
        }
      })
      .catch((e) => live && setErr((e as Error).message))
      .finally(() => live && setBusy(false));
    return () => { live = false; };
  }, [at, branch, day]);
  useEffect(() => {  // where the map will be: a pin on the spot
    const map = mapRef.current;
    if (!map) return;
    const pin = new maplibregl.Marker({ color: "#e0913a" }).setLngLat([at.lon, at.lat]).addTo(map);
    return () => { pin.remove(); };
  }, [at, mapRef]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose, busy]);

  // A town or village under the crosshair: its Watabou plan is the local map (saved to the tabletop library, linked
  // to the place, and with `push` put on the table), polled like a painting.
  const savePlan = async (push: boolean) => {
    if (!brief) return;
    const s = brief.look.settlement!;
    if (!(await confirmWrite("Saving the plan"))) return;
    setErr(null); setBusy(true);
    try {
      const r = await api.planHere({ lon: brief.look.lon, lat: brief.look.lat, branch, day, push });
      setBrief(null); setStatus(`Drawing the plan of ${s.name}…`);
      for (;;) {
        await new Promise((res) => setTimeout(res, 2000));
        if (!alive.current) return;
        const st = await api.collectPaint(r.job);
        if (!alive.current) return;
        if (st.status === "error") { setErr(st.error ?? "The tabletop couldn't save the plan"); setStatus(null); return; }
        if (st.linked) {
          setStatus(push ? `${s.name}'s plan is saved and on the tabletop.` : `${s.name}'s plan is saved to your library.`);
          onLinked(r.place);
          return;
        }
        setStatus(`Drawing the plan of ${s.name}… ${st.progress != null ? Math.round(st.progress * 100) + "%" : ""}`);
      }
    } catch (e) { setErr((e as Error).message); setStatus(null); }
    finally { setBusy(false); }
  };

  // `fromPlan`: rendered from the town's own streets (Blender + the painter) rather than painted from the words
  const paint = async (fromPlan = false, from: LocalBrief | null = brief) => {
    const brief = from;
    if (!brief || !(await confirmWrite("Painting the map"))) return;
    setErr(null); setBusy(true);
    try {
      const r = await api.paintLocal({ lon: brief.look.lon, lat: brief.look.lat, branch, day,
        name: name !== brief.name ? name : undefined, description: text !== brief.description ? text : undefined,
        renderer: fromPlan ? "plan" : "paint", condition: fromPlan && cond ? cond : null });
      setBrief(null); setStatus(fromPlan ? "Queued: rendering from the town plan…" : "Queued on the tabletop…");
      for (;;) {
        await new Promise((res) => setTimeout(res, 2000));
        if (!alive.current) return;
        const s = await api.collectPaint(r.job);
        if (!alive.current) return;
        if (s.status === "error") { setErr(s.error ?? "The tabletop couldn't paint it"); setStatus(null); return; }
        if (s.linked) {
          setStatus(`Painted “${r.name}”. It's on the globe here at true scale; zooming in…`);
          onLinked(r.place);
          mapRef.current?.flyTo({ center: [brief.look.lon, brief.look.lat], zoom: 18.5, speed: 1.2 });
          return;
        }
        setStatus(`Painting on the tabletop… ${s.progress != null ? Math.round(s.progress * 100) + "%" : ""}`);
      }
    } catch (e) { setErr((e as Error).message); setStatus(null); }
    finally { setBusy(false); }
  };

  // how well kept a map rendered from the atlas looks (left unset: read from the descriptions)
  const condSelect = (
    <select className={cx(inputCls, "w-auto py-1 text-xs")} value={cond}
      onChange={(e) => setCond(e.target.value as Condition | "")}
      title="How well kept it looks: from the description unless you choose">
      <option value="">Condition: from its description</option>
      <option value="pristine">Pristine: clean dressed stone</option>
      <option value="kept">Kept: lived in</option>
      <option value="worn">Worn: grime and moss</option>
      <option value="overgrown">Overgrown: ivy and weeds</option>
    </select>
  );

  return (
    <>
      <div className="absolute bottom-10 left-1/2 w-[min(28rem,90%)] -translate-x-1/2 rounded-lg bg-ink-950/90 p-2.5 text-sm shadow-lg ring-1 ring-ink-700">
        {!brief ? (
          <div className="flex items-center gap-2">
            {busy && <Spinner />}
            <span className="flex-1 text-xs text-ink-300">{status ?? (busy ? "Looking at the spot…" : "")}</span>
            <button type="button" aria-label="Close" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onClose}><Icon of={X} /></button>
          </div>
        ) : null}
        {brief && <WriteBar branch={branch} day={day} today={today} onToday={onToday} compact />}
        {!brief ? null : brief.look.settlement?.plan ? (
          <div className="space-y-1.5">
            <div className="flex items-baseline gap-2">
              <span className="font-display text-base text-ink-100">{brief.look.settlement.name}</span>
              <span className="text-xs text-ink-400">{brief.look.settlement.kind}</span>
              <a className="ml-auto text-xs text-ember-300 hover:underline" href={brief.look.settlement.plan.link}
                target="_blank" rel="noreferrer">Open the plan <Icon of={ExternalLink} /></a>
            </div>
            <p className="text-xs text-ink-300">
              Its {["village", "hamlet"].includes(brief.look.settlement.kind) ? "village" : "town"} plan from Watabou's City Generator,
              saved to your tabletop's library{brief.look.settlement.id ? "" : " (the village is added to the world)"}.
            </p>
            <div className="flex flex-wrap items-center gap-1.5">
              <Button variant="primary" disabled={busy} onClick={() => savePlan(true)}>
                {busy ? <Spinner /> : <Icon of={Play} />} Show on the tabletop
              </Button>
              <Button variant="secondary" disabled={busy} onClick={() => savePlan(false)}>Save to library</Button>
              <Button variant="ghost" onClick={onClose}>Cancel</Button>
            </div>
            {brief.look.settlement.on_globe && (
              <div className="mt-1 space-y-1 border-t border-ink-800 pt-1.5">
                <p className="text-xs text-ink-300">
                  Or a battle map of this spot, built from the plan's own streets and houses (and the atlas's roads up to
                  them) and painted (a few minutes).
                </p>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button variant="primary" disabled={busy} onClick={() => paint(true)}
                    title="Rendered in 3D from the town plan, then painted in the illustrated style">
                    {busy ? <Spinner /> : <Icon of={Sparkles} />} Battle map here
                  </Button>
                  {condSelect}
                </div>
                <AreaMaps lon={brief.look.lon} lat={brief.look.lat} branch={branch} day={day} cond={cond}
                  town={brief.look.settlement.name}
                  onStarted={(m) => { setBrief(null); setStatus(m); }} />
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-1.5">
            <input className={cx(inputCls, "py-1 text-sm")} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
            <textarea className={cx(inputCls, "h-24 resize-y text-xs leading-snug")} maxLength={600} value={text}
              onChange={(e) => setText(e.target.value)} />
            {brief.look.renderable && (
              <div className="flex flex-wrap items-center gap-1.5">
                <Button variant="primary" disabled={busy} onClick={() => paint(true)}
                  title="Rendered in 3D from the atlas, its roads and rivers where the globe has them, then painted">
                  {busy ? <Spinner /> : <Icon of={Sparkles} />} Battle map from the atlas
                </Button>
                {condSelect}
              </div>
            )}
            {brief.look.renderable && (
              <AreaMaps lon={brief.look.lon} lat={brief.look.lat} branch={branch} day={day} cond={cond} town={null}
                onStarted={(m) => { setBrief(null); setStatus(m); }} />
            )}
            <div className="flex items-center gap-1.5">
              <Button variant={brief.look.renderable ? "secondary" : "primary"} disabled={busy || text.trim().length < 3}
                onClick={() => paint()} title="Painted from the description above">
                {brief.existing ? "Repaint" : "Paint"} on day {brief.day}
              </Button>
              <Button variant="ghost" onClick={onClose}>Cancel</Button>
              {!brief.look.on_land && <span className="text-xs text-amber-300">That's open water.</span>}
            </div>
          </div>
        )}
        {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
      </div>
    </>
  );
}
