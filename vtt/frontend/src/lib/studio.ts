/** Map Studio documents (#77, the editor #86): the JSON shape of `backend/app/studio/document.py` and its API.
 * Positions are in squares from the map's top-left corner. */

export type Pt = [number, number]

export interface Shape { kind: 'poly' | 'circle' | 'rect' | 'stroke'; pts: Pt[]; r?: number; width?: number; erase?: boolean }
export interface Splat { material: string; shapes: Shape[]; mask?: string | null; soft?: number; edge?: number; opacity?: number; fringe?: number | null }
export interface PathItem { style: 'road' | 'trail' | 'river' | 'stream' | 'path'; pts: Pt[]; width?: number; material?: string | null }
export interface Door { at: Pt; width?: number; kind?: 'door' | 'double' | 'secret' | 'arch' | 'window'; open?: boolean }
export interface Room { pts: Pt[]; name?: string | null; floor?: string; wall?: string; thickness?: number; doors?: Door[] }
export interface Stamp { asset: string; x: number; y: number; rot?: number; scale?: number; flip?: boolean; tint?: string | null; shadow?: boolean; seed?: number }
export interface Scatter { scatter: string[]; shapes?: Shape[]; density?: number; clump?: number; edge?: number; near_objects?: number; avoid_rooms?: boolean; scale?: [number, number]; shadow?: boolean; seed?: number }
export interface Light { x: number; y: number; radius?: number; colour?: string; intensity?: number }
export interface Lighting { ambient?: string; lights?: Light[] }
export interface Note { x: number; y: number; text: string }

export type LayerKind = 'terrain' | 'water' | 'paths' | 'structures' | 'objects' | 'lighting' | 'notes'
export type Item = Splat | PathItem | Room | Stamp | Scatter | Lighting | Note

export interface Layer {
  id: string
  kind: LayerKind
  name?: string
  visible?: boolean
  dm_only?: boolean
  locked?: boolean
  items: Item[]
}

export interface StudioDoc {
  version?: number
  title: string
  squares_w: number
  squares_h: number
  px_per_square?: number
  seed?: number
  base?: string
  pack?: string | string[] | null
  layers: Layer[]
  tags?: string[]
}

export interface StudioRow { id: string; title: string; asset_id: string | null; created_at: number; updated_at: number }
export interface Catalogue {
  materials: string[]; stamps: string[]; layers: LayerKind[]; path_styles: string[]; door_kinds: string[]; ambient: string[]
}

export const LAYER_WORDS: Record<LayerKind, string> = {
  terrain: 'Ground', water: 'Water', paths: 'Roads and rivers', structures: 'Rooms and walls',
  objects: 'Objects', lighting: 'Light', notes: 'DM notes',
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
    } catch {
      /* ignore */
    }
    throw new Error(detail || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

const send = (url: string, body: unknown, method = 'POST') =>
  fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const studioApi = {
  list: () => fetch('/api/studio').then((r) => json<StudioRow[]>(r)),
  catalogue: () => fetch('/api/studio/catalogue').then((r) => json<Catalogue>(r)),
  get: (id: string) => fetch(`/api/studio/${id}`).then((r) => json<StudioRow & { doc: StudioDoc }>(r)),
  create: (doc: Partial<StudioDoc>) => send('/api/studio', { doc }).then((r) => json<StudioRow & { doc: StudioDoc }>(r)),
  save: (id: string, doc: StudioDoc) => send(`/api/studio/${id}`, { doc }, 'PUT').then((r) => json<StudioRow & { doc: StudioDoc }>(r)),
  remove: (id: string) => fetch(`/api/studio/${id}`, { method: 'DELETE' }).then((r) => json(r)),
  exportIt: (id: string, push: boolean) =>
    send(`/api/studio/${id}/export`, { push }).then((r) => json<{ asset: { id: string } }>(r)),
  preview: (id: string, width: number, v: number | string, dm = true) =>
    `/api/studio/${id}/preview.webp?width=${Math.round(width)}&dm=${dm}&v=${v}`,
}

/** A new layer of a kind, with an id not used in the document. */
export function newLayer(doc: StudioDoc, kind: LayerKind): Layer {
  let n = 1
  while (doc.layers.some((l) => l.id === `${kind}-${n}`)) n++
  const layer: Layer = { id: `${kind}-${n}`, kind, name: LAYER_WORDS[kind], items: [] }
  if (kind === 'lighting') layer.items = [{ ambient: 'day', lights: [] }]
  if (kind === 'notes') layer.dm_only = true
  return layer
}

/** Every point of an item, for outlines, hit-testing and moving it. */
export function pointsOf(kind: LayerKind, item: Item): Pt[] {
  switch (kind) {
    case 'terrain':
    case 'water':
      return (item as Splat).shapes.flatMap((s) => s.pts)
    case 'paths':
      return (item as PathItem).pts
    case 'structures':
      return (item as Room).pts
    case 'objects':
      return 'scatter' in item ? (item.shapes ?? []).flatMap((s) => s.pts) : [[(item as Stamp).x, (item as Stamp).y]]
    case 'lighting':
      return ((item as Lighting).lights ?? []).map((l) => [l.x, l.y] as Pt)
    case 'notes':
      return [[(item as Note).x, (item as Note).y]]
  }
}

const mv = (p: Pt, dx: number, dy: number): Pt => [p[0] + dx, p[1] + dy]
const mvShapes = (shapes: Shape[] | undefined, dx: number, dy: number) =>
  shapes?.map((s) => ({ ...s, pts: s.pts.map((p) => mv(p, dx, dy)) }))

/** The item moved by (dx, dy) squares. */
export function moved(kind: LayerKind, item: Item, dx: number, dy: number): Item {
  switch (kind) {
    case 'terrain':
    case 'water':
      return { ...(item as Splat), shapes: mvShapes((item as Splat).shapes, dx, dy)! }
    case 'paths':
      return { ...(item as PathItem), pts: (item as PathItem).pts.map((p) => mv(p, dx, dy)) }
    case 'structures': {
      const r = item as Room
      return { ...r, pts: r.pts.map((p) => mv(p, dx, dy)), doors: r.doors?.map((d) => ({ ...d, at: mv(d.at, dx, dy) })) }
    }
    case 'objects':
      if ('scatter' in item) return { ...item, shapes: mvShapes(item.shapes, dx, dy) }
      return { ...(item as Stamp), x: (item as Stamp).x + dx, y: (item as Stamp).y + dy }
    case 'lighting':
      return { ...(item as Lighting), lights: (item as Lighting).lights?.map((l) => ({ ...l, x: l.x + dx, y: l.y + dy })) }
    case 'notes':
      return { ...(item as Note), x: (item as Note).x + dx, y: (item as Note).y + dy }
  }
}

/** The square-unit box round an item (padded for points and circles), or null when it has no points. */
export function boxOf(kind: LayerKind, item: Item): [number, number, number, number] | null {
  const pts = pointsOf(kind, item)
  if (!pts.length) return null
  let pad = kind === 'objects' && !('scatter' in item) ? 0.5 * ((item as Stamp).scale ?? 1) : 0.25
  if (kind === 'terrain' || kind === 'water') {
    for (const s of (item as Splat).shapes) pad = Math.max(pad, s.kind === 'circle' ? s.r ?? 0 : (s.width ?? 0) / 2)
  }
  if (kind === 'paths') pad = Math.max(pad, ((item as PathItem).width ?? 1.5) / 2)
  if (kind === 'lighting') pad = Math.max(pad, ...((item as Lighting).lights ?? []).map((l) => l.radius ?? 4))
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1])
  return [Math.min(...xs) - pad, Math.min(...ys) - pad, Math.max(...xs) + pad, Math.max(...ys) + pad]
}
