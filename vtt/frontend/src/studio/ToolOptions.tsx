/** The painting tools' settings (#86 part 2): material and brush for the brush, fill and eraser; the object browser
 * for placing objects and for the clutter brush. */
import { useMemo, useState } from 'react'
import { inputCls } from '../dialogs'
import { Segmented, Slider, Toggle } from '../dm/ui'
import { Icon, Star } from '../icons'
import type { AssetChoice } from './assets'

export type PaintTool = 'brush' | 'erase' | 'fill' | 'object' | 'scatter' | 'path' | 'room' | 'door'
export type PathStyle = 'road' | 'trail' | 'path' | 'river' | 'stream' | 'wall'
export interface PathSet { style: PathStyle; width: number }
export interface RoomSet { shape: 'box' | 'shape'; floor: string; wall: string; thickness: number }
export interface DoorSet { kind: 'door' | 'double' | 'secret' | 'arch' | 'window'; width: number; open: boolean }
/** a path style's usual width, in squares */
export const PATH_WIDTH: Record<PathStyle, number> = { road: 2, trail: 1.25, path: 1, river: 4, stream: 1.5, wall: 0.5 }
export interface BrushSet { material: string; size: number; soft: number; edge: number }
export interface ObjectSet { asset: string; scale: number; randomTurn: boolean }
export interface ScatterSet { assets: string[]; size: number; density: number; clump: number }

export const TOOL_WORDS: Record<PaintTool, string> = {
  brush: 'Paint ground', erase: 'Rub out', fill: 'Fill a box', object: 'Place objects', scatter: 'Strew clutter',
  path: 'Roads, rivers and walls', room: 'Rooms', door: 'Doors and windows',
}
const HINTS: Record<PaintTool, string> = {
  brush: 'Drag to paint. Water and shallows go on a water layer, the rest on a ground layer (made for you if needed).',
  erase: 'Drag to rub out the ground or water of the chosen layer (or the top ground layer).',
  fill: 'Drag a box to cover it.',
  object: 'Click to place; R turns the selected one (Shift+R a quarter).',
  scatter: 'Drag over an area to strew the chosen things in clumps. Tick several to mix them.',
  path: 'Click along the way; double-click or Enter to finish, Esc to drop it. Corners are smoothed when drawn.',
  room: 'Drag a box, or click its corners (Shape) and double-click or Enter to close it. Rooms may share walls.',
  door: 'Click on a room\'s wall. A door on a wall two rooms share opens both.',
}
const PATH_STYLES: { value: PathStyle; label: string }[] = [
  { value: 'road', label: 'Road' }, { value: 'trail', label: 'Trail' }, { value: 'path', label: 'Path' },
  { value: 'river', label: 'River' }, { value: 'stream', label: 'Stream' }, { value: 'wall', label: 'Wall' },
]
const DOOR_KINDS: { value: DoorSet['kind']; label: string }[] = [
  { value: 'door', label: 'Door' }, { value: 'double', label: 'Double' }, { value: 'arch', label: 'Arch' },
  { value: 'window', label: 'Window' }, { value: 'secret', label: 'Secret' },
]

function Tiles({ items, chosen, onPick, fav, onFav }: {
  items: AssetChoice[]
  chosen: (name: string) => boolean
  onPick: (name: string) => void
  fav?: string[]
  onFav?: (name: string) => void
}) {
  return (
    <ul className="grid grid-cols-3 gap-1.5">
      {items.map((a) => (
        <li key={`${a.group}/${a.name}`} className="relative">
          <button type="button" onClick={() => onPick(a.name)} title={`${a.label} (${a.group})`} aria-pressed={chosen(a.name)}
            className={`block w-full overflow-hidden rounded-lg bg-ink-800 text-left ring-1 ${chosen(a.name) ? 'ring-2 ring-ember-400' : 'ring-ink-700 hover:ring-ink-500'}`}>
            <img src={a.thumb} alt="" loading="lazy" className="aspect-square w-full object-contain" />
            <span className="block truncate px-1 py-0.5 text-[11px] text-ink-200">{a.label}</span>
          </button>
          {onFav && (
            <button type="button" onClick={() => onFav(a.name)} aria-label={fav?.includes(a.name) ? `Unstar ${a.label}` : `Star ${a.label}`}
              className={`absolute top-0.5 right-0.5 rounded bg-ink-950/60 p-0.5 text-xs ${fav?.includes(a.name) ? 'text-ember-300' : 'text-ink-400 hover:text-ink-100'}`}>
              <Icon of={Star} className={fav?.includes(a.name) ? 'fill-current' : ''} />
            </button>
          )}
        </li>
      ))}
    </ul>
  )
}

/** Search, a group to look in (favourites first), and the pictures. */
export function ObjectBrowser({ objects, chosen, onPick, fav, onFav }: {
  objects: AssetChoice[]
  chosen: (name: string) => boolean
  onPick: (name: string) => void
  fav: string[]
  onFav: (name: string) => void
}) {
  const [q, setQ] = useState('')
  const groups = useMemo(() => ['All', ...(fav.length ? ['Starred'] : []), ...new Set(objects.map((o) => o.group))], [objects, fav.length])
  const [group, setGroup] = useState('All')
  const shown = objects.filter((o) => (group === 'All' || (group === 'Starred' ? fav.includes(o.name) : o.group === group))
    && (!q || `${o.label} ${o.name} ${o.group}`.toLowerCase().includes(q.toLowerCase())))
  return (
    <div className="space-y-2">
      <input className={inputCls} placeholder="Find an object…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find an object" />
      <div className="flex flex-wrap gap-1">
        {groups.map((g) => (
          <button key={g} type="button" onClick={() => setGroup(g)} aria-pressed={group === g}
            className={`rounded-full px-2 py-0.5 text-xs ${group === g ? 'bg-ember-500 text-ink-950' : 'bg-ink-800 text-ink-300 hover:bg-ink-700'}`}>{g}</button>
        ))}
      </div>
      {shown.length ? <Tiles items={shown} chosen={chosen} onPick={onPick} fav={fav} onFav={onFav} />
        : <p className="text-xs text-ink-400">Nothing by that name.</p>}
    </div>
  )
}

function MaterialSelect({ label, value, materials, onChange }: { label: string; value: string; materials: AssetChoice[]; onChange: (v: string) => void }) {
  const list = materials.some((m) => m.name === value) ? materials : [{ name: value, label: value.replace(/_/g, ' '), group: '', thumb: '' }, ...materials]
  return (
    <label className="block text-xs text-ink-300">{label}
      <select className={`${inputCls} mt-0.5`} value={value} onChange={(e) => onChange(e.target.value)}>
        {list.map((m) => <option key={m.name} value={m.name}>{m.label}</option>)}
      </select>
    </label>
  )
}

export function ToolOptions({ tool, materials, objects, brush, setBrush, obj, setObj, scatter, setScatter, fav, onFav,
  path, setPath, room, setRoom, door, setDoor }: {
  path: PathSet
  setPath: (p: PathSet) => void
  room: RoomSet
  setRoom: (r: RoomSet) => void
  door: DoorSet
  setDoor: (d: DoorSet) => void
  tool: PaintTool
  materials: AssetChoice[]
  objects: AssetChoice[]
  brush: BrushSet
  setBrush: (b: BrushSet) => void
  obj: ObjectSet
  setObj: (o: ObjectSet) => void
  scatter: ScatterSet
  setScatter: (s: ScatterSet) => void
  fav: string[]
  onFav: (name: string) => void
}) {
  return (
    <section className="space-y-3">
      <h2 className="font-medium text-ink-200">{TOOL_WORDS[tool]}</h2>
      <p className="text-xs text-ink-400">{HINTS[tool]}</p>
      {(tool === 'brush' || tool === 'fill') && (
        <Tiles items={materials} chosen={(n) => n === brush.material} onPick={(n) => setBrush({ ...brush, material: n })} />
      )}
      {(tool === 'brush' || tool === 'erase') && (
        <Slider label="Brush size" value={brush.size} min={0.5} max={8} step={0.25} format={(v) => `${v} sq`} onChange={(v) => setBrush({ ...brush, size: v })} />
      )}
      {(tool === 'brush' || tool === 'fill') && (
        <>
          <Slider label="Soft edge" value={brush.soft} min={0} max={1} step={0.05} format={(v) => `${v.toFixed(2)} sq`} onChange={(v) => setBrush({ ...brush, soft: v })} />
          <Slider label="Ragged edge" value={brush.edge} min={0} max={1} step={0.05} onChange={(v) => setBrush({ ...brush, edge: v })} />
        </>
      )}
      {tool === 'object' && (
        <>
          <Slider label="Size" value={obj.scale} min={0.25} max={4} step={0.05} format={(v) => `×${v.toFixed(2)}`} onChange={(v) => setObj({ ...obj, scale: v })} />
          <Toggle checked={obj.randomTurn} onChange={(v) => setObj({ ...obj, randomTurn: v })} label="Turn trees, rocks and clutter each their own way" />
          <ObjectBrowser objects={objects} chosen={(n) => n === obj.asset} onPick={(n) => setObj({ ...obj, asset: n })} fav={fav} onFav={onFav} />
        </>
      )}
      {tool === 'path' && (
        <>
          <div className="grid grid-cols-3 gap-1">
            {PATH_STYLES.map((o) => (
              <button key={o.value} type="button" aria-pressed={path.style === o.value}
                onClick={() => setPath({ style: o.value, width: PATH_WIDTH[o.value] })}
                className={`rounded-md px-2 py-1.5 text-xs ${path.style === o.value ? 'bg-ember-500 text-ink-950' : 'bg-ink-800 text-ink-300 hover:bg-ink-700'}`}>{o.label}</button>
            ))}
          </div>
          <Slider label="Width" value={path.width} min={0.25} max={10} step={0.25} format={(v) => `${v} sq`} onChange={(v) => setPath({ ...path, width: v })} />
          {path.style === 'wall' && <p className="text-xs text-ink-400">A free-standing wall (a garden wall, a ruin) is drawn as stone on a ground layer.</p>}
        </>
      )}
      {tool === 'room' && (
        <>
          <Segmented value={room.shape} options={[{ value: 'box', label: 'Box' }, { value: 'shape', label: 'Shape' }]} onChange={(v) => setRoom({ ...room, shape: v })} />
          <MaterialSelect label="Floor" value={room.floor} materials={materials} onChange={(v) => setRoom({ ...room, floor: v })} />
          <MaterialSelect label="Walls" value={room.wall} materials={[{ name: 'stone_wall', label: 'stone wall', group: '', thumb: '' }, ...materials]} onChange={(v) => setRoom({ ...room, wall: v })} />
          <Slider label="Wall thickness" value={room.thickness} min={0.1} max={1.5} step={0.05} format={(v) => `${v.toFixed(2)} sq`} onChange={(v) => setRoom({ ...room, thickness: v })} />
        </>
      )}
      {tool === 'door' && (
        <>
          <div className="grid grid-cols-3 gap-1">
            {DOOR_KINDS.map((o) => (
              <button key={o.value} type="button" aria-pressed={door.kind === o.value}
                onClick={() => setDoor({ ...door, kind: o.value, width: o.value === 'double' ? 2 : door.width === 2 ? 1 : door.width })}
                className={`rounded-md px-2 py-1.5 text-xs ${door.kind === o.value ? 'bg-ember-500 text-ink-950' : 'bg-ink-800 text-ink-300 hover:bg-ink-700'}`}>{o.label}</button>
            ))}
          </div>
          <Slider label="Width" value={door.width} min={0.5} max={4} step={0.25} format={(v) => `${v} sq`} onChange={(v) => setDoor({ ...door, width: v })} />
          <Toggle checked={door.open} onChange={(v) => setDoor({ ...door, open: v })} label="Standing open" />
          {door.kind === 'secret' && <p className="text-xs text-ink-400">Secret doors are drawn only in your copy; the table sees wall.</p>}
        </>
      )}
      {tool === 'scatter' && (
        <>
          <Slider label="Brush size" value={scatter.size} min={1} max={12} step={0.5} format={(v) => `${v} sq`} onChange={(v) => setScatter({ ...scatter, size: v })} />
          <Slider label="How many (a square)" value={scatter.density} min={0.1} max={4} step={0.1} format={(v) => v.toFixed(1)} onChange={(v) => setScatter({ ...scatter, density: v })} />
          <Slider label="Clumped" value={scatter.clump} min={0} max={1} step={0.05} onChange={(v) => setScatter({ ...scatter, clump: v })} />
          <p className="text-xs text-ink-300">{scatter.assets.length ? `Strewing: ${scatter.assets.length} kind${scatter.assets.length === 1 ? '' : 's'}` : 'Tick what to strew.'}</p>
          <ObjectBrowser objects={objects} chosen={(n) => scatter.assets.includes(n)} fav={fav} onFav={onFav}
            onPick={(n) => setScatter({ ...scatter, assets: scatter.assets.includes(n) ? scatter.assets.filter((x) => x !== n) : [...scatter.assets, n].slice(0, 20) })} />
        </>
      )}
    </section>
  )
}
