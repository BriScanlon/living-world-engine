import { useEffect, useRef, useState } from "react";
import { api, SketchMade, SketchPlace, SketchReading, SketchRealm, SketchUpload } from "../api";
import { Badge, Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { ArrowLeft, Check, Icon, MapPin, Plus, Trash2, Undo2 } from "../icons";

/** The New World wizard's "From a picture of my map": upload a photo or scan of the DM's own map, drag the page's
 * corners, then fix the first guess at its ground with brushes, draw rivers, name places and realms, and make the
 * region (an Azgaar upload the wizard builds from, like an Azgaar export). */

const KIND_LABELS: Record<string, string> = {
  water: "Sea and lakes", ice: "Ice", desert: "Desert", scrub: "Scrub", hills: "Hills", grass: "Grassland",
  forest: "Forest", mountains: "Mountains", swamp: "Swamp", jungle: "Jungle", tundra: "Tundra",
};
const PLACE_KINDS: Record<string, string> = { capital: "Capital", city: "City", town: "Town", castle: "Castle", village: "Village" };
const REALM_COLOURS = ["#c0504d", "#4f81bd", "#9bbb59", "#8064a2", "#f79646", "#4bacc6", "#d4a017", "#7f6a5d"];
const RIVER_RGB = [20, 30, 140];
const MILES_KM = 1.609344;
const UNDO_STEPS = 30;

type Tool = { kind: "paint"; value: number } | { kind: "river"; on: boolean } | { kind: "place" };
type Layers = { grid: Uint8Array; rivers: Uint8Array };

const decode = (b64: string) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
const encode = (a: Uint8Array) => {
  let s = "";
  for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode(...a.subarray(i, i + 0x8000));
  return btoa(s);
};
const rgbOf = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

export interface SketchContext {
  name: string; seed: number | null; climate: string; n_states: number; n_cultures: number; culture_style: string | null;
}

export default function SketchMap({ context, onMade }: { context: SketchContext; onMade: (made: SketchMade | null) => void }) {
  const [upload, setUpload] = useState<SketchUpload | null>(null);
  const [corners, setCorners] = useState<number[][]>([]);
  const [reading, setReading] = useState<SketchReading | null>(null);
  const layers = useRef<Layers | null>(null);
  const undo = useRef<Layers[]>([]);
  const [, redraw] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>({ kind: "paint", value: 6 });
  const [brush, setBrush] = useState(8);
  const [show, setShow] = useState(0.55);
  const [places, setPlaces] = useState<SketchPlace[]>([]);
  const [realms, setRealms] = useState<SketchRealm[]>([]);
  const [picked, setPicked] = useState<number | null>(null);
  const [tall, setTall] = useState<number | null>(null);
  const [unit, setUnit] = useState<"mi" | "km">("mi");
  const [made, setMade] = useState<SketchMade | null>(null);
  const [version, setVersion] = useState(0);

  const run = async <T,>(what: string, fn: () => Promise<T>) => {
    setBusy(what);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return null;
    } finally {
      setBusy(null);
    }
  };

  const choose = async (file: File) => {
    const up = await run("Looking at your picture", () => api.sketchUpload(file));
    if (!up) return;
    setUpload(up);
    setCorners(up.corners);
    setReading(null);
    setMade(null);
    onMade(null);
  };

  const readIt = async () => {
    if (!upload) return;
    const r = await run("Reading your map (about ten seconds)", () => api.sketchRead(upload.id, corners));
    if (!r) return;
    layers.current = { grid: decode(r.grid), rivers: decode(r.rivers) };
    undo.current = [];
    setReading(r);
    setVersion((v) => v + 1);
  };

  const makeIt = async () => {
    if (!upload || !reading || !layers.current || !tall) return;
    const r = await run("Making your world's map", () => api.sketchBuild(upload.id, {
      width: reading.width, height: reading.height, grid: encode(layers.current!.grid), rivers: encode(layers.current!.rivers),
      km_tall: unit === "mi" ? tall * MILES_KM : tall,
      places: places.map((p) => ({ ...p, name: p.name.trim(), realm: p.realm || null })),
      realms: realms.map((r) => ({ ...r, name: r.name.trim() })), ...context,
    }));
    if (!r) return;
    setMade(r);
    setVersion((v) => v + 1);
    onMade(r);
  };

  const problems: string[] = [];
  if (!tall || tall <= 0) problems.push("how tall the map is");
  if (places.some((p) => !p.name.trim())) problems.push("a name for every place");
  if (new Set(places.map((p) => p.name.trim())).size !== places.length) problems.push("different names for each place");
  if (realms.some((r) => !r.name.trim() || !r.capital)) problems.push("a name and a capital for every realm");
  if (places.length && !realms.length) problems.push("at least one realm for your places");

  if (!upload) {
    return (
      <div className="space-y-2">
        <p>
          Upload a photo or scan of your map. Coloured pencil, paint or ink all work. The picture is only used to make this world.
        </p>
        <label className={cx("inline-flex cursor-pointer items-center gap-1.5 text-ember-300 hover:text-ember-400", busy && "pointer-events-none opacity-60")}>
          <Icon of={Plus} /> Choose a picture
          <input type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files?.[0] && choose(e.target.files[0])} />
        </label>
        {busy && <p className="flex items-center gap-2 text-xs text-ink-400"><Spinner /> {busy}…</p>}
        <ErrorBox error={error} />
      </div>
    );
  }

  if (!reading) {
    return (
      <div className="space-y-3">
        <p>Drag the four corners onto the corners of your map, leaving out the desk and any binding.</p>
        <Corners upload={upload} corners={corners} onChange={setCorners} />
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={readIt} disabled={!!busy}>{busy ? <Spinner /> : <Icon of={Check} />} Read the map</Button>
          <Button variant="ghost" onClick={() => setCorners(upload.corners)} disabled={!!busy}>Reset the corners</Button>
          <label className="cursor-pointer text-sm text-ember-300 hover:text-ember-400">
            Another picture
            <input type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files?.[0] && choose(e.target.files[0])} />
          </label>
        </div>
        {busy && <p className="flex items-center gap-2 text-xs text-ink-400"><Spinner /> {busy}…</p>}
        <ErrorBox error={error} />
      </div>
    );
  }

  const L = layers.current!;
  const remember = () => {
    undo.current.push({ grid: L.grid.slice(), rivers: L.rivers.slice() });
    if (undo.current.length > UNDO_STEPS) undo.current.shift();
  };
  const undoLast = () => {
    const last = undo.current.pop();
    if (!last) return;
    layers.current = last;
    redraw((n) => n + 1);
  };
  const addPlace = (x: number, y: number) => {
    setPlaces((ps) => [...ps, { name: "", x, y, kind: "town", realm: realms.length === 1 ? realms[0].name : null }]);
    setPicked(places.length);
  };
  const setPlace = (i: number, change: Partial<SketchPlace>) => {
    const old = places[i];
    setPlaces((ps) => ps.map((p, j) => (j === i ? { ...p, ...change } : p)));
    // a renamed place stays its realm's capital; a capital given a realm without one becomes it
    setRealms((rs) => rs.map((r) => {
      if (change.name !== undefined && r.capital === old.name) return { ...r, capital: change.name };
      const now = { ...old, ...change };
      if (!r.capital && now.kind === "capital" && now.realm === r.name && now.name) return { ...r, capital: now.name };
      return r;
    }));
  };
  const dropPlace = (i: number) => {
    const name = places[i].name;
    setPlaces((ps) => ps.filter((_, j) => j !== i));
    setRealms((rs) => rs.map((r) => (r.capital === name ? { ...r, capital: "" } : r)));
    setPicked(null);
  };
  const setRealm = (i: number, change: Partial<SketchRealm>) => {
    const old = realms[i];
    setRealms((rs) => rs.map((r, j) => (j === i ? { ...r, ...change } : r)));
    if (change.name !== undefined) setPlaces((ps) => ps.map((p) => (p.realm === old.name ? { ...p, realm: change.name! } : p)));
    if (change.capital) setPlaces((ps) => ps.map((p) => (p.name === change.capital ? { ...p, kind: "capital", realm: realms[i].name } : p)));
  };
  const addRealm = () => setRealms((rs) => [...rs, { name: "", capital: "", color: REALM_COLOURS[rs.length % REALM_COLOURS.length] }]);
  const dropRealm = (i: number) => {
    const name = realms[i].name;
    setRealms((rs) => rs.filter((_, j) => j !== i));
    setPlaces((ps) => ps.map((p) => (p.realm === name ? { ...p, realm: null } : p)));
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        {reading.kinds.map((k, i) => (
          <button key={k} onClick={() => setTool({ kind: "paint", value: i })}
            className={cx("flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs", tool.kind === "paint" && tool.value === i ? "border-ember-400 bg-ember-500/10 text-ink-100" : "border-ink-700 text-ink-300 hover:border-ink-500")}>
            <span className="inline-block size-3 rounded-sm ring-1 ring-ink-600" style={{ background: reading.palette[i] }} />
            {KIND_LABELS[k] ?? k}
          </button>
        ))}
        <button onClick={() => setTool({ kind: "river", on: true })}
          className={cx("rounded-md border px-2 py-1 text-xs", tool.kind === "river" && tool.on ? "border-ember-400 bg-ember-500/10 text-ink-100" : "border-ink-700 text-ink-300 hover:border-ink-500")}>
          Draw a river
        </button>
        <button onClick={() => setTool({ kind: "river", on: false })}
          className={cx("rounded-md border px-2 py-1 text-xs", tool.kind === "river" && !tool.on ? "border-ember-400 bg-ember-500/10 text-ink-100" : "border-ink-700 text-ink-300 hover:border-ink-500")}>
          Rub out a river
        </button>
        <button onClick={() => setTool({ kind: "place" })}
          className={cx("flex items-center gap-1 rounded-md border px-2 py-1 text-xs", tool.kind === "place" ? "border-ember-400 bg-ember-500/10 text-ink-100" : "border-ink-700 text-ink-300 hover:border-ink-500")}>
          <Icon of={MapPin} /> Add places
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-4 text-xs text-ink-400">
        <label className="flex items-center gap-2">Brush
          <input type="range" min={1} max={30} value={brush} onChange={(e) => setBrush(+e.target.value)} className="accent-amber-500" />
        </label>
        <label className="flex items-center gap-2">Your drawing
          <input type="range" min={0} max={1} step={0.05} value={1 - show} onChange={(e) => setShow(1 - +e.target.value)} className="accent-amber-500" />
          the reading
        </label>
        <Button variant="ghost" onClick={undoLast} disabled={!undo.current.length}><Icon of={Undo2} /> Undo</Button>
        <Button variant="ghost" onClick={() => { setReading(null); setMade(null); onMade(null); }}><Icon of={ArrowLeft} /> Corners</Button>
      </div>

      <Painter reading={reading} layers={L} tool={tool} brush={brush} show={show} flat={api.sketchFile(upload.id, "flat.jpg", version)}
        places={places} picked={picked} onPick={setPicked} onStroke={remember} onAddPlace={addPlace}
        onMovePlace={(i, x, y) => setPlace(i, { x, y })} />

      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-2">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Places</div>
          {!places.length && <p className="text-xs text-ink-400">Choose <b>Add places</b> and tap the map where each town, city or castle is. Each one is a town whose lands are its province.</p>}
          {places.map((p, i) => (
            <div key={i} className={cx("flex flex-wrap items-center gap-1.5 rounded-md p-1", picked === i && "bg-ember-500/10 ring-1 ring-ember-500/40")}>
              <input className={cx(inputCls, "w-36 flex-1")} placeholder="Name" value={p.name} autoFocus={picked === i && !p.name}
                onFocus={() => setPicked(i)} onChange={(e) => setPlace(i, { name: e.target.value })} />
              <select className={cx(inputCls, "w-28")} value={p.kind} onChange={(e) => setPlace(i, { kind: e.target.value })}>
                {Object.entries(PLACE_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <select className={cx(inputCls, "w-32")} value={p.realm ?? ""} onChange={(e) => setPlace(i, { realm: e.target.value || null })}>
                <option value="">No realm</option>
                {realms.filter((r) => r.name.trim()).map((r) => <option key={r.name} value={r.name}>{r.name}</option>)}
              </select>
              <button className="rounded p-1 text-ink-400 hover:text-rose-300" title="Remove this place" onClick={() => dropPlace(i)}><Icon of={Trash2} label="Remove" /></button>
            </div>
          ))}
        </div>
        <div className="space-y-2">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Realms</div>
          {!realms.length && <p className="text-xs text-ink-400">No realms: the generator makes its own. Add yours to give them names, capitals and towns.</p>}
          {realms.map((r, i) => (
            <div key={i} className="flex flex-wrap items-center gap-1.5">
              <input type="color" className="h-9 w-9 shrink-0 cursor-pointer rounded border border-ink-700 bg-transparent" value={r.color ?? "#888888"}
                onChange={(e) => setRealm(i, { color: e.target.value })} title="Its colour on the map" />
              <input className={cx(inputCls, "w-36 flex-1")} placeholder="Realm name" value={r.name} onChange={(e) => setRealm(i, { name: e.target.value })} />
              <select className={cx(inputCls, "w-36")} value={r.capital} onChange={(e) => setRealm(i, { capital: e.target.value })}>
                <option value="">Capital…</option>
                {places.filter((p) => p.name.trim()).map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
              </select>
              <button className="rounded p-1 text-ink-400 hover:text-rose-300" title="Remove this realm" onClick={() => dropRealm(i)}><Icon of={Trash2} label="Remove" /></button>
            </div>
          ))}
          <Button variant="ghost" onClick={addRealm}><Icon of={Plus} /> Add a realm</Button>
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <Field label="Top to bottom" hint="How far it is from the top of your map to the bottom">
          <div className="flex gap-1.5">
            <input className={cx(inputCls, "w-28")} type="number" min={1} value={tall ?? ""} placeholder="e.g. 600"
              onChange={(e) => setTall(e.target.value === "" ? null : +e.target.value)} />
            <select className={cx(inputCls, "w-24")} value={unit} onChange={(e) => setUnit(e.target.value as "mi" | "km")}>
              <option value="mi">miles</option>
              <option value="km">km</option>
            </select>
          </div>
        </Field>
        <Button variant="primary" onClick={makeIt} disabled={!!busy || problems.length > 0}>
          {busy ? <Spinner /> : <Icon of={Check} />} {made ? "Make it again" : "Make the map"}
        </Button>
      </div>
      {problems.length > 0 && <p className="text-xs text-ink-400">Still needed: {problems.join(", ")}.</p>}
      {busy && <p className="flex items-center gap-2 text-xs text-ink-400"><Spinner /> {busy}…</p>}
      <ErrorBox error={error} />
      {made && (
        <div className="space-y-2">
          <Badge tone="green">{made.name} · {made.states} realms · {made.towns} towns</Badge>
          <img src={api.sketchFile(upload.id, "preview.png", version)} alt="The world made from your map" className="w-full max-w-xl rounded-lg ring-1 ring-ink-700" />
          <p className="text-xs text-ink-400">This is the land the wizard builds your world on. Change anything above and make it again, or build the world.</p>
        </div>
      )}
    </div>
  );
}

/** The photo with the page's four corners to drag. */
function Corners({ upload, corners, onChange }: { upload: SketchUpload; corners: number[][]; onChange: (c: number[][]) => void }) {
  const svg = useRef<SVGSVGElement>(null);
  const dragging = useRef<number | null>(null);
  const at = (e: React.PointerEvent) => {
    const r = svg.current!.getBoundingClientRect();
    return [Math.max(0, Math.min(upload.width, ((e.clientX - r.left) / r.width) * upload.width)),
      Math.max(0, Math.min(upload.height, ((e.clientY - r.top) / r.height) * upload.height))];
  };
  const handle = Math.max(upload.width, upload.height) / 45;
  return (
    <div className="relative max-w-2xl touch-none select-none">
      <img src={api.sketchFile(upload.id, "photo.jpg")} alt="Your map" className="block w-full rounded-lg" draggable={false} />
      <svg ref={svg} viewBox={`0 0 ${upload.width} ${upload.height}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full"
        onPointerMove={(e) => { if (dragging.current !== null) onChange(corners.map((c, i) => (i === dragging.current ? at(e) : c))); }}
        onPointerUp={() => { dragging.current = null; }} onPointerLeave={() => { dragging.current = null; }}>
        <polygon points={corners.map((c) => c.join(",")).join(" ")} fill="rgba(245,158,11,0.12)" stroke="#f59e0b" strokeWidth={handle / 4} />
        {corners.map((c, i) => (
          <circle key={i} cx={c[0]} cy={c[1]} r={handle} fill="rgba(245,158,11,0.5)" stroke="#fff" strokeWidth={handle / 5}
            className="cursor-grab" onPointerDown={(e) => { dragging.current = i; (e.target as Element).setPointerCapture?.(e.pointerId); }} />
        ))}
      </svg>
    </div>
  );
}

/** The squared-up page with the reading over it, to paint on, and the places. */
function Painter({ reading, layers, tool, brush, show, flat, places, picked, onPick, onStroke, onAddPlace, onMovePlace }: {
  reading: SketchReading; layers: Layers; tool: Tool; brush: number; show: number; flat: string; places: SketchPlace[];
  picked: number | null; onPick: (i: number) => void; onStroke: () => void; onAddPlace: (x: number, y: number) => void;
  onMovePlace: (i: number, x: number, y: number) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const last = useRef<[number, number] | null>(null);
  const moving = useRef<number | null>(null);
  const { width: W, height: H } = reading;
  const colours = reading.palette.map(rgbOf);

  const paintAll = () => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    const img = ctx.createImageData(W, H);
    for (let i = 0; i < W * H; i++) {
      const c = layers.rivers[i] ? RIVER_RGB : colours[layers.grid[i]] ?? [128, 128, 128];
      img.data[i * 4] = c[0]; img.data[i * 4 + 1] = c[1]; img.data[i * 4 + 2] = c[2]; img.data[i * 4 + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  };
  useEffect(paintAll);

  const frac = (e: React.PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    return [Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))];
  };
  const dab = (gx: number, gy: number) => {
    const r = tool.kind === "river" ? Math.max(1, Math.round(brush / 4)) : brush;
    for (let dy = -r; dy <= r; dy++) {
      for (let dx = -r; dx <= r; dx++) {
        if (dx * dx + dy * dy > r * r) continue;
        const x = Math.round(gx) + dx, y = Math.round(gy) + dy;
        if (x < 0 || y < 0 || x >= W || y >= H) continue;
        if (tool.kind === "paint") layers.grid[y * W + x] = tool.value;
        else if (tool.kind === "river") layers.rivers[y * W + x] = tool.on ? 1 : 0;
      }
    }
  };
  const strokeTo = (e: React.PointerEvent) => {
    const [fx, fy] = frac(e);
    const p: [number, number] = [fx * (W - 1), fy * (H - 1)];
    const from = last.current ?? p;
    const steps = Math.max(1, Math.ceil(Math.hypot(p[0] - from[0], p[1] - from[1]) / Math.max(1, brush / 3)));
    for (let s = 1; s <= steps; s++) dab(from[0] + ((p[0] - from[0]) * s) / steps, from[1] + ((p[1] - from[1]) * s) / steps);
    last.current = p;
    paintAll();
  };

  return (
    <div ref={box} className="relative w-full max-w-3xl touch-none select-none overflow-hidden rounded-lg ring-1 ring-ink-700"
      style={{ aspectRatio: `${W} / ${H}`, cursor: tool.kind === "place" ? "copy" : "crosshair" }}
      onPointerDown={(e) => {
        if (tool.kind === "place") return onAddPlace(...(frac(e) as [number, number]));
        (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
        onStroke();
        last.current = null;
        strokeTo(e);
      }}
      onPointerMove={(e) => {
        if (moving.current !== null) return onMovePlace(moving.current, ...(frac(e) as [number, number]));
        if (last.current) strokeTo(e);
      }}
      onPointerUp={() => { last.current = null; moving.current = null; }}
      onPointerCancel={() => { last.current = null; moving.current = null; }}>
      <img src={flat} alt="Your map" className="absolute inset-0 h-full w-full" draggable={false} />
      <canvas ref={canvas} width={W} height={H} className="absolute inset-0 h-full w-full" style={{ opacity: show }} />
      {places.map((p, i) => (
        <div key={i} className="absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${p.x * 100}%`, top: `${p.y * 100}%` }}
          onPointerDown={(e) => {
            e.stopPropagation();
            onPick(i);
            moving.current = i;
            (box.current as Element).setPointerCapture?.(e.pointerId);
          }}>
          <div className={cx("size-3 cursor-move rounded-full ring-2 ring-white", p.kind === "capital" ? "bg-rose-600" : "bg-ink-950", picked === i && "scale-150")} />
          <div className="pointer-events-none absolute left-3 top-[-6px] whitespace-nowrap rounded bg-white/80 px-1 text-[11px] font-medium text-black">
            {p.name || "…"}
          </div>
        </div>
      ))}
    </div>
  );
}
