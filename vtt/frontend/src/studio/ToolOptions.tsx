/** The painting tools' settings (#86 part 2): material and brush for the brush, fill and eraser; the object browser
 * for placing objects and for the clutter brush. */
import { useMemo, useState } from 'react'
import { inputCls } from '../dialogs'
import { Slider, Toggle } from '../dm/ui'
import { Icon, Star } from '../icons'
import type { AssetChoice } from './assets'

export type PaintTool = 'brush' | 'erase' | 'fill' | 'object' | 'scatter'
export interface BrushSet { material: string; size: number; soft: number; edge: number }
export interface ObjectSet { asset: string; scale: number; randomTurn: boolean }
export interface ScatterSet { assets: string[]; size: number; density: number; clump: number }

export const TOOL_WORDS: Record<PaintTool, string> = {
  brush: 'Paint ground', erase: 'Rub out', fill: 'Fill a box', object: 'Place objects', scatter: 'Strew clutter',
}
const HINTS: Record<PaintTool, string> = {
  brush: 'Drag to paint. Water and shallows go on a water layer, the rest on a ground layer (made for you if needed).',
  erase: 'Drag to rub out the ground or water of the chosen layer (or the top ground layer).',
  fill: 'Drag a box to cover it.',
  object: 'Click to place; R turns the selected one (Shift+R a quarter).',
  scatter: 'Drag over an area to strew the chosen things in clumps. Tick several to mix them.',
}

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

export function ToolOptions({ tool, materials, objects, brush, setBrush, obj, setObj, scatter, setScatter, fav, onFav }: {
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
          <Toggle checked={obj.randomTurn} onChange={(v) => setObj({ ...obj, randomTurn: v })} label="Turn each one a little differently" />
          <ObjectBrowser objects={objects} chosen={(n) => n === obj.asset} onPick={(n) => setObj({ ...obj, asset: n })} fav={fav} onFav={onFav} />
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
