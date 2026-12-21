/** The Studio editor's frame (#86, part 1): the map from the server's renderer with the document's shapes drawn over
 * it, pan and zoom, grid and snapping, layers (show, lock, DM-only, order), select / move / nudge / duplicate /
 * delete, undo and redo, autosave, and saving to the library or the table. Painting tools come in the next parts;
 * until then any item can be edited as JSON. */
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { ask, askText, inputCls } from '../dialogs'
import { Button, Segmented, Toggle } from '../dm/ui'
import {
  ArrowLeft, Braces, ChevronDown, ChevronUp, CopyPlus, Eye, EyeOff, Grid3x3, Hand, Icon, Layers, Lock, LockOpen,
  Magnet, Maximize, MousePointer2, PaintBucket, Plus, Redo2, Send, Shuffle, Sprout, Stamp as StampIcon, Trash2, Undo2,
  ZoomIn, ZoomOut, Brush, Eraser, Route, BrickWall, DoorOpen,
} from '../icons'
import { packsApi, type PackSummary } from '../lib/api'
import { packIds, useAssets, useFavourites, words } from './assets'
import {
  PATH_WIDTH, ToolOptions, TOOL_WORDS, type BrushSet, type DoorSet, type ObjectSet, type PaintTool, type PathSet, type RoomSet,
  type ScatterSet,
} from './ToolOptions'
import {
  boxOf, LAYER_WORDS, moved, newLayer, pointsOf, studioApi, type Catalogue, type Item, type Layer, type LayerKind,
  type Door, type Lighting, type Note, type PathItem, type Pt, type Room, type Scatter, type Shape, type Splat, type Stamp,
  type StudioDoc,
} from '../lib/studio'

type Tool = 'select' | 'pan' | PaintTool
const PAINTING: Tool[] = ['brush', 'erase', 'fill', 'object', 'scatter', 'path', 'room', 'door']
const DOOR_REACH = 1 // squares from a wall a click may be to put a door in it
const WATERY = ['water', 'shallows']
/** a drawn stroke keeps a point every this share of the brush's width */
const STROKE_STEP = 0.25
const MAX_SHAPES = 480 // per splat (the document allows 500)
type Sel = { layer: number; item: number } | null
type View = { x: number; y: number; z: number } // screen px of the map's corner, px per square
const HISTORY = 100
const SAVE_MS = 700
const MIN_Z = 4
const MAX_Z = 160

/** Undo and redo over whole documents (they are small JSON); `set(next, false)` changes without a step, for drags. */
function useHistory(start: StudioDoc | null) {
  const [doc, setDoc] = useState<StudioDoc | null>(start)
  const past = useRef<StudioDoc[]>([])
  const future = useRef<StudioDoc[]>([])
  const [, bump] = useState(0)
  const set = useCallback((next: StudioDoc | ((d: StudioDoc) => StudioDoc), step = true) => {
    setDoc((cur) => {
      if (!cur) return cur
      const n = typeof next === 'function' ? next(cur) : next
      if (n === cur) return cur
      if (step) {
        past.current = [...past.current.slice(-HISTORY + 1), cur]
        future.current = []
        bump((v) => v + 1)
      }
      return n
    })
  }, [])
  const undo = useCallback(() => setDoc((cur) => {
    const prev = past.current.at(-1)
    if (!cur || !prev) return cur
    past.current = past.current.slice(0, -1)
    future.current = [cur, ...future.current]
    bump((v) => v + 1)
    return prev
  }), [])
  const redo = useCallback(() => setDoc((cur) => {
    const next = future.current[0]
    if (!cur || !next) return cur
    future.current = future.current.slice(1)
    past.current = [...past.current, cur]
    bump((v) => v + 1)
    return next
  }), [])
  const reset = useCallback((d: StudioDoc) => { past.current = []; future.current = []; setDoc(d) }, [])
  return { doc, set, undo, redo, reset, canUndo: past.current.length > 0, canRedo: future.current.length > 0 }
}

const typing = (t: EventTarget | null) =>
  t instanceof HTMLElement && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))

export function Editor({ id }: { id: string }) {
  const h = useHistory(null)
  const { doc, set } = h
  const [cat, setCat] = useState<Catalogue | null>(null)
  const [error, setError] = useState('')
  const [status, setStatus] = useState<'saved' | 'dirty' | 'saving' | 'error'>('saved')
  const [saveError, setSaveError] = useState('')
  const [layerIdx, setLayerIdx] = useState(0)
  const [sel, setSel] = useState<Sel>(null)
  const [tool, setTool] = useState<Tool>('select')
  const [grid, setGrid] = useState(true)
  const [snap, setSnap] = useState<'0' | '0.5' | '1'>('0.5')
  const [view, setView] = useState<View>({ x: 0, y: 0, z: 24 })
  const [shown, setShown] = useState('') // the preview picture on screen (kept until the next one has loaded)
  const [version, setVersion] = useState(0)
  const [drag, setDrag] = useState<{ dx: number; dy: number } | null>(null)
  const [json, setJson] = useState<string | null>(null)
  const [brush, setBrush] = useState<BrushSet>({ material: 'dirt', size: 2, soft: 0.2, edge: 0.4 })
  const [obj, setObj] = useState<ObjectSet>({ asset: 'tree.oak', scale: 1, randomTurn: true })
  const [scatter, setScatter] = useState<ScatterSet>({ assets: [], size: 4, density: 0.8, clump: 0.7 })
  const [live, setLive] = useState<{ pts: Pt[]; width: number; box?: boolean } | null>(null)
  const { fav, toggle: toggleFav } = useFavourites()
  const [path, setPath] = useState<PathSet>({ style: 'road', width: PATH_WIDTH.road })
  const [room, setRoom] = useState<RoomSet>({ shape: 'box', floor: 'wood_planks', wall: 'stone_wall', thickness: 0.35 })
  const [door, setDoor] = useState<DoorSet>({ kind: 'door', width: 1, open: false })
  const [draft, setDraft] = useState<Pt[] | null>(null) // a path or room being clicked out, corner by corner
  const [hover, setHover] = useState<Pt | null>(null)
  const [vdrag, setVdrag] = useState<{ i: number; door: boolean; p: Pt } | null>(null) // a corner or door being dragged
  const box = useRef<HTMLDivElement>(null)
  const loaded = useRef<StudioDoc | null>(null)
  const space = useRef(false)

  // load
  useEffect(() => {
    studioApi.get(id).then((row) => { loaded.current = row.doc; h.reset(row.doc); setVersion(row.updated_at) },
      (e: Error) => setError(e.message))
    studioApi.catalogue().then(setCat, () => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  // fit the map in the window once it has loaded
  const fit = useCallback(() => {
    const el = box.current
    if (!el || !doc) return
    const z = Math.max(MIN_Z, Math.min(MAX_Z, Math.min((el.clientWidth - 32) / doc.squares_w, (el.clientHeight - 32) / doc.squares_h)))
    setView({ z, x: (el.clientWidth - doc.squares_w * z) / 2, y: (el.clientHeight - doc.squares_h * z) / 2 })
  }, [doc])
  const fitted = useRef(false)
  useEffect(() => { if (doc && !fitted.current) { fitted.current = true; fit() } }, [doc, fit])

  // autosave: a quiet moment after the last change
  useEffect(() => {
    if (!doc || doc === loaded.current) return
    setStatus('dirty')
    const t = setTimeout(async () => {
      setStatus('saving')
      try {
        const row = await studioApi.save(id, doc)
        loaded.current = doc
        setStatus('saved')
        setSaveError('')
        setVersion(row.updated_at)
      } catch (e) {
        setStatus('error')
        setSaveError((e as Error).message)
      }
    }, SAVE_MS)
    return () => clearTimeout(t)
  }, [doc, id])

  // the server's picture: fetched after each save, swapped in once loaded so the map never blinks
  const width = doc ? Math.min(2048, doc.squares_w * 64) : 0
  const [drawing, setDrawing] = useState(false)
  const wanted = useRef('')
  useEffect(() => {
    if (!version || !width) return
    // fetched once into a blob: the server sends previews no-store, so an <img> given the URL would fetch (and draw)
    // it a second time and show the old picture meanwhile
    const url = studioApi.preview(id, width, version)
    wanted.current = url
    setDrawing(true)
    fetch(url).then((r) => (r.ok ? r.blob() : null)).catch(() => null).then((blob) => {
      if (wanted.current !== url) return // a newer picture was asked for meanwhile
      if (blob) setShown((old) => { if (old.startsWith('blob:')) URL.revokeObjectURL(old); return URL.createObjectURL(blob) })
      setDrawing(false)
    })
  }, [id, version, width])

  const layer: Layer | undefined = doc?.layers[layerIdx]
  const assets = useAssets(doc, cat)
  const step = Number(snap)
  const snapTo = (v: number) => (step ? Math.round(v / step) * step : Math.round(v * 100) / 100)

  const setLayer = (i: number, fn: (l: Layer) => Layer, history = true) =>
    set((d) => ({ ...d, layers: d.layers.map((l, j) => (j === i ? fn(l) : l)) }), history)
  const setItem = (s: NonNullable<Sel>, fn: (it: Item) => Item) =>
    setLayer(s.layer, (l) => ({ ...l, items: l.items.map((it, k) => (k === s.item ? fn(it) : it)) }))
  const removeSel = () => {
    if (!sel || !doc || doc.layers[sel.layer]?.locked) return
    setLayer(sel.layer, (l) => ({ ...l, items: l.items.filter((_, k) => k !== sel.item) }))
    setSel(null)
  }
  const duplicateSel = () => {
    if (!sel || !doc) return
    const l = doc.layers[sel.layer]
    if (!l || l.locked || l.kind === 'lighting') return
    const copy = moved(l.kind, structuredClone(l.items[sel.item]), 1, 1)
    setLayer(sel.layer, (x) => ({ ...x, items: [...x.items, copy] }))
    setSel({ layer: sel.layer, item: l.items.length })
  }
  const nudge = (dx: number, dy: number) => {
    if (!sel || !doc || doc.layers[sel.layer]?.locked) return
    const kind = doc.layers[sel.layer].kind
    setItem(sel, (it) => moved(kind, it, dx, dy))
  }

  // mouse and touch
  const toMap = (e: { clientX: number; clientY: number }) => {
    const r = box.current!.getBoundingClientRect()
    return [(e.clientX - r.left - view.x) / view.z, (e.clientY - r.top - view.y) / view.z] as [number, number]
  }
  const pointer = useRef<{ mode: 'pan' | 'move' | 'paint' | 'vertex'; sx: number; sy: number; vx: number; vy: number; mx: number; my: number } | null>(null)

  const hit = (p: [number, number]): Sel => {
    if (!doc || !layer || layer.locked || !(layer.visible ?? true)) return null
    let best: { k: number; area: number } | null = null
    layer.items.forEach((it, k) => {
      const b = boxOf(layer.kind, it)
      if (!b || p[0] < b[0] || p[0] > b[2] || p[1] < b[1] || p[1] > b[3]) return
      const area = (b[2] - b[0]) * (b[3] - b[1])
      if (!best || area <= best.area) best = { k, area } // the smallest (on top when equal) wins
    })
    return best ? { layer: layerIdx, item: (best as { k: number }).k } : null
  }

  /** The layer a tool paints on: the chosen one if it is of that kind and unlocked, else the topmost such layer,
   * else a new one on top. Returns the document (maybe with the new layer) and the layer's index. */
  const target = (d: StudioDoc, kind: LayerKind): [StudioDoc, number] => {
    const ok = (l: Layer | undefined) => !!l && l.kind === kind && !l.locked
    if (ok(d.layers[layerIdx])) return [d, layerIdx]
    // ground and water stack as painted: reuse the top layer of the kind only if no ground, water or road layer lies
    // over it, else gravel painted across a river would go under the water
    const flat = (l: Layer) => l.kind === 'terrain' || l.kind === 'water' || l.kind === 'paths'
    for (let i = d.layers.length - 1; i >= 0; i--) {
      if (ok(d.layers[i])) return [d, i]
      if ((kind === 'terrain' || kind === 'water') && flat(d.layers[i])) break
    }
    const layer = newLayer(d, kind)
    // a new ground, water or road layer goes under the objects and rooms, so it doesn't cover them
    let at = d.layers.length
    if (flat(layer)) while (at > 0 && !flat(d.layers[at - 1])) at--
    const layers = [...d.layers]
    layers.splice(at, 0, layer)
    return [{ ...d, layers }, at]
  }
  const addItem = (kind: LayerKind, item: Item, merge?: (l: Layer) => Layer | null) => {
    if (!doc) return
    const [d, i] = target(doc, kind)
    const l = d.layers[i]
    const next = merge?.(l) ?? { ...l, items: [...l.items, item] }
    set({ ...d, layers: d.layers.map((x, j) => (j === i ? next : x)) })
    setLayerIdx(i)
    return { layer: i, item: next.items.length - 1 }
  }
  const commitPaint = (pts: Pt[]) => {
    if (!doc || !pts.length) return
    const r = () => Math.floor(Math.random() * 1e6)
    if (tool === 'brush' || tool === 'fill') {
      const shape: Shape = tool === 'fill'
        ? { kind: 'rect', pts: [pts[0], pts[pts.length - 1]] }
        : pts.length === 1 ? { kind: 'circle', pts, r: brush.size / 2 } : { kind: 'stroke', pts, width: brush.size }
      if (shape.kind === 'rect' && (Math.abs(pts[0][0] - pts.at(-1)![0]) < 0.25 || Math.abs(pts[0][1] - pts.at(-1)![1]) < 0.25)) return
      const kind: LayerKind = WATERY.includes(brush.material) ? 'water' : 'terrain'
      // strokes of one material, edge and softness go into the same splat, so a map isn't hundreds of them
      addItem(kind, { material: brush.material, shapes: [shape], soft: brush.soft, edge: brush.edge }, (l) => {
        const last = l.items.at(-1) as Splat | undefined
        if (!last || last.material !== brush.material || (last.soft ?? 0.15) !== brush.soft || (last.edge ?? 0.35) !== brush.edge
          || last.mask || last.shapes.length >= MAX_SHAPES) return null
        return { ...l, items: [...l.items.slice(0, -1), { ...last, shapes: [...last.shapes, shape] }] }
      })
    } else if (tool === 'room') {
      const [[x0, y0], [x1, y1]] = [pts[0], pts.at(-1)!]
      if (Math.abs(x1 - x0) < 1 || Math.abs(y1 - y0) < 1) return
      const [l, t, r, b] = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)]
      const s2 = addItem('structures', { pts: [[l, t], [r, t], [r, b], [l, b]], floor: room.floor, wall: room.wall, thickness: room.thickness, doors: [] })
      if (s2) setSel(s2)
    } else if (tool === 'erase') {
      const cur = doc.layers[layerIdx]
      const kind: LayerKind = cur && (cur.kind === 'terrain' || cur.kind === 'water') ? cur.kind : 'terrain'
      const [d, i] = target(doc, kind)
      if (d !== doc) return // nothing of that kind to rub out
      const cut: Shape = pts.length === 1 ? { kind: 'circle', pts, r: brush.size / 2, erase: true } : { kind: 'stroke', pts, width: brush.size, erase: true }
      const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]), pad = brush.size / 2
      const hits = (b: number[] | null) => !!b && b[0] <= Math.max(...xs) + pad && b[2] >= Math.min(...xs) - pad && b[1] <= Math.max(...ys) + pad && b[3] >= Math.min(...ys) - pad
      const l = d.layers[i]
      const items = l.items.map((it) => {
        const sp = it as Splat
        return hits(boxOf(l.kind, sp)) && sp.shapes.length < 500 ? { ...sp, shapes: [...sp.shapes, cut] } : sp
      })
      set({ ...d, layers: d.layers.map((x, j) => (j === i ? { ...l, items } : x)) })
      setLayerIdx(i)
    } else if (tool === 'object') {
      const [x, y] = pts[0]
      // trees, rocks and clutter get a turn of their own; stairs and furniture stay square to the map
      const turns = obj.randomTurn && assets.objects.find((a) => a.name === obj.asset)?.turn
      const st: Stamp = { asset: obj.asset, x, y, scale: obj.scale, rot: turns ? Math.round(Math.random() * 360) : 0, seed: r() }
      const s2 = addItem('objects', st)
      if (s2) setSel(s2)
    } else if (tool === 'scatter') {
      if (!scatter.assets.length) return
      const shape: Shape = pts.length === 1 ? { kind: 'circle', pts, r: scatter.size / 2 } : { kind: 'stroke', pts, width: scatter.size }
      const sc: Scatter = { scatter: scatter.assets, shapes: [shape], density: scatter.density, clump: scatter.clump, seed: r() }
      addItem('objects', sc)
    }
  }

  const finishDraft = () => {
    const pts = draft
    setDraft(null)
    setHover(null)
    if (!pts) return
    if (tool === 'path' && pts.length >= 2) {
      if (path.style === 'wall') {
        addItem('terrain', { material: 'stone_wall', shapes: [{ kind: 'stroke', pts, width: path.width }], soft: 0.03, edge: 0.1, fringe: 0 })
      } else {
        const s2 = addItem('paths', { style: path.style, pts, width: path.width })
        if (s2) setSel(s2)
      }
    } else if (tool === 'room' && pts.length >= 3) {
      const s2 = addItem('structures', { pts, floor: room.floor, wall: room.wall, thickness: room.thickness, doors: [] })
      if (s2) setSel(s2)
    }
  }
  /** A door on the room wall nearest the click (within DOOR_REACH), on the chosen layer if it holds rooms, else any. */
  const placeDoor = ([mx, my]: Pt) => {
    if (!doc) return
    let best: { li: number; ri: number; at: Pt; d: number } | null = null
    doc.layers.forEach((l, li) => {
      if (l.kind !== 'structures' || l.locked || !(l.visible ?? true)) return
      ;(l.items as Room[]).forEach((r, ri) => {
        r.pts.forEach((a, k) => {
          const b = r.pts[(k + 1) % r.pts.length]
          const dx = b[0] - a[0], dy = b[1] - a[1], len2 = dx * dx + dy * dy
          if (!len2) return
          const t = Math.max(0, Math.min(1, ((mx - a[0]) * dx + (my - a[1]) * dy) / len2))
          let at: Pt = [a[0] + dx * t, a[1] + dy * t]
          // keep it on the wall, snapped along it (straight walls only)
          if (Math.abs(dy) < 1e-9) at = [snapTo(at[0]), at[1]]
          else if (Math.abs(dx) < 1e-9) at = [at[0], snapTo(at[1])]
          const d = Math.hypot(mx - at[0], my - at[1]) - (li === layerIdx ? 0.01 : 0)
          if (d <= DOOR_REACH && (!best || d < best.d)) best = { li, ri, at, d }
        })
      })
    })
    if (!best) return
    const { li, ri, at } = best as { li: number; ri: number; at: Pt }
    const d: Door = { at, width: door.width, kind: door.kind, open: door.open }
    setLayer(li, (l) => ({ ...l, items: l.items.map((it, k) => (k === ri ? { ...(it as Room), doors: [...((it as Room).doors ?? []), d] } : it)) }))
    setLayerIdx(li)
    setSel({ layer: li, item: ri })
  }

  const onDown = (e: ReactPointerEvent) => {
    if (!doc) return
    ;(e.target as Element).setPointerCapture?.(e.pointerId)
    const [mx, my] = toMap(e)
    const panning = tool === 'pan' || e.button === 1 || space.current
    if (!panning && e.button === 0 && PAINTING.includes(tool)) {
      const snapped = ['object', 'fill', 'path', 'room'].includes(tool)
      const p: Pt = snapped ? [snapTo(mx), snapTo(my)] : [mx, my]
      if (tool === 'door') { placeDoor([mx, my]); return }
      setJson(null)
      if (tool === 'path' || (tool === 'room' && room.shape === 'shape')) {
        // click by click; the second click of a double-click finishes
        if (e.detail >= 2) { finishDraft(); return }
        setSel(null)
        setDraft((d) => (d && d.length >= 1 && d.at(-1)![0] === p[0] && d.at(-1)![1] === p[1] ? d : [...(d ?? []), p]))
        return
      }
      setSel(null)
      if (tool === 'object') { commitPaint([p]); return }
      pointer.current = { mode: 'paint', sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y, mx, my }
      setLive({ pts: [p], width: tool === 'scatter' ? scatter.size : brush.size, box: tool === 'fill' || tool === 'room' })
      return
    }
    const handle = (e.target as Element).getAttribute?.('data-handle')
    if (!panning && e.button === 0 && handle && sel) {
      const [kind, n] = handle.split(':')
      const i = Number(n)
      const it = doc.layers[sel.layer]?.items[sel.item] as Room | PathItem | undefined
      if (it && !doc.layers[sel.layer].locked) {
        if (e.altKey && kind === 'pt') { // Alt+click drops a corner (a path keeps 2, a room 3)
          if (it.pts.length > ('style' in it ? 2 : 3)) setItem(sel, (x) => ({ ...(x as Room), pts: (x as Room).pts.filter((_, k) => k !== i) }))
          return
        }
        if (e.altKey && kind === 'door') {
          setItem(sel, (x) => ({ ...(x as Room), doors: ((x as Room).doors ?? []).filter((_, k) => k !== i) }))
          return
        }
        pointer.current = { mode: 'vertex', sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y, mx, my }
        setVdrag({ i, door: kind === 'door', p: kind === 'door' ? (it as Room).doors![i].at : it.pts[i] })
        return
      }
    }
    if (!panning && e.button === 0) {
      const s = hit([mx, my])
      setSel(s)
      setJson(null)
      if (s) {
        pointer.current = { mode: 'move', sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y, mx, my }
        return
      }
    }
    pointer.current = { mode: 'pan', sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y, mx, my }
  }
  const onMove = (e: ReactPointerEvent) => {
    if (draft) { const [mx, my] = toMap(e); setHover([snapTo(mx), snapTo(my)]) }
    const p = pointer.current
    if (!p) return
    if (p.mode === 'vertex') {
      const [mx, my] = toMap(e)
      setVdrag((v) => (v ? { ...v, p: [snapTo(mx), snapTo(my)] } : v))
      return
    }
    if (p.mode === 'pan') {
      setView((v) => ({ ...v, x: p.vx + e.clientX - p.sx, y: p.vy + e.clientY - p.sy }))
    } else if (p.mode === 'paint') {
      const [mx, my] = toMap(e)
      setLive((lv) => {
        if (!lv) return lv
        if (lv.box) return { ...lv, pts: [lv.pts[0], [snapTo(mx), snapTo(my)]] }
        const last = lv.pts.at(-1)!
        if (Math.hypot(mx - last[0], my - last[1]) < Math.max(0.1, lv.width * STROKE_STEP)) return lv
        return lv.pts.length >= 3900 ? lv : { ...lv, pts: [...lv.pts, [Math.round(mx * 100) / 100, Math.round(my * 100) / 100]] }
      })
    } else {
      const [mx, my] = toMap(e)
      setDrag({ dx: snapTo(mx - p.mx), dy: snapTo(my - p.my) })
    }
  }
  const onUp = () => {
    const p = pointer.current
    pointer.current = null
    if (p?.mode === 'paint') {
      if (live) commitPaint(live.pts)
      setLive(null)
      return
    }
    if (p?.mode === 'vertex') {
      const v = vdrag
      setVdrag(null)
      if (v && sel) setItem(sel, (it) => withHandle(it, v))
      return
    }
    if (p?.mode === 'move' && drag && sel && (drag.dx || drag.dy)) nudge(drag.dx, drag.dy)
    setDrag(null)
  }
  const zoomAt = (factor: number, cx?: number, cy?: number) => {
    const el = box.current
    if (!el) return
    const px = cx ?? el.clientWidth / 2, py = cy ?? el.clientHeight / 2
    setView((v) => {
      const z = Math.max(MIN_Z, Math.min(MAX_Z, v.z * factor))
      return { z, x: px - ((px - v.x) * z) / v.z, y: py - ((py - v.y) * z) / v.z }
    })
  }
  // wheel: a non-passive listener, so the page itself doesn't scroll
  useEffect(() => {
    const el = box.current
    if (!el) return
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), e.clientX - r.left, e.clientY - r.top)
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  })

  // keys
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (typing(e.target)) return
      const mod = e.ctrlKey || e.metaKey
      const k = e.key.toLowerCase()
      if (mod && k === 'z') { e.preventDefault(); if (e.shiftKey) h.redo(); else h.undo(); return }
      if (mod && k === 'y') { e.preventDefault(); h.redo(); return }
      if (mod && k === 'd') { e.preventDefault(); duplicateSel(); return }
      if (mod) return
      if (k === ' ') { space.current = true; e.preventDefault(); return }
      if (k === 'delete' || k === 'backspace') { e.preventDefault(); removeSel(); return }
      if (k === 'escape') { if (draft) { setDraft(null); setHover(null) } else { setSel(null); setJson(null) } return }
      if (k === 'enter' && draft) { e.preventDefault(); finishDraft(); return }
      if (k === 'v') setTool('select')
      else if (k === 'h') setTool('pan')
      else if (k === 'b') setTool('brush')
      else if (k === 'e') setTool('erase')
      else if (k === 'x') setTool('fill')
      else if (k === 'o') setTool('object')
      else if (k === 'c') setTool('scatter')
      else if (k === 'p') setTool('path')
      else if (k === 'm') setTool('room')
      else if (k === 'd') setTool('door')
      else if (k === 'r' && sel && doc?.layers[sel.layer]?.kind === 'objects' && !doc.layers[sel.layer].locked) {
        setItem(sel, (it) => ('scatter' in it ? it : { ...(it as Stamp), rot: (((it as Stamp).rot ?? 0) + (e.shiftKey ? 90 : 15)) % 360 }))
      }
      else if (k === 'g') setGrid((g) => !g)
      else if (k === 'f' || k === '0') fit()
      else if (k === '+' || k === '=') zoomAt(1.25)
      else if (k === '-') zoomAt(0.8)
      else if (k.startsWith('arrow') && sel) {
        e.preventDefault()
        const d = e.shiftKey ? 0.1 : step || 0.5
        nudge(k === 'arrowleft' ? -d : k === 'arrowright' ? d : 0, k === 'arrowup' ? -d : k === 'arrowdown' ? d : 0)
      }
    }
    const up = (e: KeyboardEvent) => { if (e.key === ' ') space.current = false }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  })

  // leaving with changes not yet saved
  useEffect(() => {
    const before = (e: BeforeUnloadEvent) => { if (status !== 'saved') e.preventDefault() }
    window.addEventListener('beforeunload', before)
    return () => window.removeEventListener('beforeunload', before)
  }, [status])

  const exportIt = async (push: boolean) => {
    if (status !== 'saved') return
    setSaveError('')
    try {
      await studioApi.exportIt(id, push)
      setSaveError(push ? 'On the table, and in the library.' : 'Saved to the library.')
    } catch (e) {
      setSaveError((e as Error).message)
    }
  }

  if (error) return <Shell><p className="p-6 text-rose-300">{error}</p></Shell>
  if (!doc) return <Shell><p className="p-6 text-ink-400">Loading…</p></Shell>

  const W = doc.squares_w, H = doc.squares_h
  return (
    <div className="flex h-full flex-col bg-ink-950 text-ink-100">
      <header className="flex flex-wrap items-center gap-2 border-b border-ink-800 px-3 py-2">
        <a href="/dm/studio" className="inline-flex items-center gap-1 text-sm text-ink-300 hover:text-ink-100"><Icon of={ArrowLeft} /> Studio</a>
        <span className="w-56 shrink-0">
          <input aria-label="Map title" className={inputCls} value={doc.title} maxLength={80}
            onChange={(e) => set((d) => ({ ...d, title: e.target.value || 'Untitled map' }))} />
        </span>
        <span className={`text-xs ${status === 'error' ? 'text-rose-300' : 'text-ink-400'}`} role="status" title={saveError}>
          {status === 'saved' ? 'Saved' : status === 'saving' ? 'Saving…' : status === 'dirty' ? 'Changed' : 'Not saved'}
        </span>
        <div className="mx-2 flex items-center gap-1">
          <Button title="Undo (Ctrl+Z)" aria-label="Undo" disabled={!h.canUndo} onClick={h.undo}><Icon of={Undo2} /></Button>
          <Button title="Redo (Ctrl+Shift+Z)" aria-label="Redo" disabled={!h.canRedo} onClick={h.redo}><Icon of={Redo2} /></Button>
        </div>
        <div className="flex items-center gap-1">
          <Button title="Select and move (V)" aria-label="Select" active={tool === 'select'} onClick={() => setTool('select')}><Icon of={MousePointer2} /></Button>
          <Button title="Pan (H, or hold Space)" aria-label="Pan" active={tool === 'pan'} onClick={() => setTool('pan')}><Icon of={Hand} /></Button>
          <span className="mx-1 h-5 w-px bg-ink-700" />
          {([['brush', Brush, 'B'], ['erase', Eraser, 'E'], ['fill', PaintBucket, 'X'], ['object', StampIcon, 'O'], ['scatter', Sprout, 'C'],
            ['path', Route, 'P'], ['room', BrickWall, 'M'], ['door', DoorOpen, 'D']] as const).map(([t, of, key]) => (
            <Button key={t} title={`${TOOL_WORDS[t]} (${key})`} aria-label={TOOL_WORDS[t]} active={tool === t} onClick={() => setTool(t)}><Icon of={of} /></Button>
          ))}
        </div>
        <div className="flex items-center gap-1">
          <Button title="Grid (G)" aria-label="Grid" active={grid} onClick={() => setGrid(!grid)}><Icon of={Grid3x3} /></Button>
          <label className="flex items-center gap-1 text-xs text-ink-300" title="Snap moves to the grid">
            <Icon of={Magnet} />
            <select className={`${inputCls} py-1`} value={snap} onChange={(e) => setSnap(e.target.value as typeof snap)}>
              <option value="0">Free</option><option value="0.5">½ square</option><option value="1">1 square</option>
            </select>
          </label>
        </div>
        <div className="ml-auto flex items-center gap-2">
          {saveError && status !== 'error' && <span className="text-xs text-ink-300">{saveError}</span>}
          <Button variant="subtle" disabled={status !== 'saved'} onClick={() => exportIt(false)}>Save to library</Button>
          <Button variant="primary" disabled={status !== 'saved'} onClick={() => exportIt(true)}><Icon of={Send} /> Put on the table</Button>
        </div>
      </header>
      {status === 'error' && saveError && (
        <p className="border-b border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-200">Couldn't save: {saveError}</p>
      )}
      <div className="flex min-h-0 flex-1">
        <LayersPanel doc={doc} active={layerIdx} cat={cat}
          onPick={(i) => { setLayerIdx(i); setSel(null); setJson(null) }}
          set={set} />
        <div ref={box} className={`relative min-w-0 flex-1 touch-none overflow-hidden bg-ink-900 ${tool === 'pan' ? 'cursor-grab' : PAINTING.includes(tool) ? 'cursor-crosshair' : 'cursor-default'}`}
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
          <div className="absolute top-0 left-0 origin-top-left" style={{ transform: `translate(${view.x}px, ${view.y}px)`, width: W * view.z, height: H * view.z }}>
            {shown ? <img src={shown} alt="" draggable={false} className="h-full w-full select-none" />
              : <div className="h-full w-full animate-pulse bg-ink-800" />}
            <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 h-full w-full overflow-visible" aria-hidden>
              {grid && <GridLines w={W} h={H} z={view.z} />}
              {draft && (
                <path d={[...draft, ...(hover ? [hover] : [])].map((p, i) => `${i ? 'L' : 'M'}${p[0]} ${p[1]}`).join('') + (tool === 'room' && draft.length > 1 ? 'Z' : '')}
                  className="text-ember-300" fill={tool === 'room' ? 'currentColor' : 'none'} fillOpacity={0.15} stroke="currentColor"
                  strokeOpacity={tool === 'path' && path.style !== 'wall' ? 0.45 : 0.9}
                  strokeWidth={tool === 'path' ? path.width : 2 / view.z} strokeLinecap="round" strokeLinejoin="round" />
              )}
              {live && (live.box && live.pts.length > 1
                ? <rect x={Math.min(live.pts[0][0], live.pts[1][0])} y={Math.min(live.pts[0][1], live.pts[1][1])}
                    width={Math.abs(live.pts[1][0] - live.pts[0][0])} height={Math.abs(live.pts[1][1] - live.pts[0][1])}
                    className="text-ember-300" fill="currentColor" fillOpacity={0.3} stroke="currentColor" strokeWidth={2 / view.z} />
                : <path d={live.pts.map((p, i) => `${i ? 'L' : 'M'}${p[0]} ${p[1]}`).join('') + (live.pts.length === 1 ? 'l0.001 0' : '')}
                    className={tool === 'erase' ? 'text-rose-300' : 'text-ember-300'} fill="none" stroke="currentColor" strokeOpacity={0.45}
                    strokeWidth={live.width} strokeLinecap="round" strokeLinejoin="round" />)}
              {layer && (layer.visible ?? true) && layer.items.map((it, k) => {
                const on = sel?.layer === layerIdx && sel.item === k
                const off = on && drag ? drag : { dx: 0, dy: 0 }
                return (
                  <g key={k} transform={`translate(${off.dx} ${off.dy})`}>
                    <Outline kind={layer.kind} item={on && vdrag ? withHandle(it, vdrag) : it} on={on} z={view.z} />
                  </g>
                )
              })}
            </svg>
          </div>
          {sel && tool === 'select' && layer && sel.layer === layerIdx && (layer.kind === 'paths' || layer.kind === 'structures') && !layer.locked && (() => {
            const it = layer.items[sel.item] as Room | PathItem | undefined
            if (!it) return null
            const shown = vdrag ? withHandle(it, vdrag) as Room | PathItem : it
            const dot = (p: Pt, h: string, round: boolean) => (
              <div key={h} data-handle={h} title={h.startsWith('door') ? 'Drag along the wall; Alt+click removes it' : 'Drag the corner; Alt+click removes it'}
                className={`absolute size-3 -translate-1/2 cursor-move border-2 border-ink-950 ${round ? 'rounded-full bg-violet-300' : 'bg-ember-300'}`}
                style={{ left: view.x + p[0] * view.z, top: view.y + p[1] * view.z }} />
            )
            return <>{shown.pts.map((p, i) => dot(p, `pt:${i}`, false))}{('doors' in shown ? shown.doors ?? [] : []).map((d, i) => dot(d.at, `door:${i}`, true))}</>
          })()}
          <div className="absolute right-2 bottom-2 flex flex-col gap-1 rounded-lg bg-ink-950/80 p-1 ring-1 ring-ink-700" onPointerDown={(e) => e.stopPropagation()}>
            <Button title="Zoom in (+)" aria-label="Zoom in" onClick={() => zoomAt(1.25)}><Icon of={ZoomIn} /></Button>
            <Button title="Zoom out (−)" aria-label="Zoom out" onClick={() => zoomAt(0.8)}><Icon of={ZoomOut} /></Button>
            <Button title="Fit (F)" aria-label="Fit the map" onClick={fit}><Icon of={Maximize} /></Button>
          </div>
          {(drawing || status === 'dirty' || status === 'saving') && (
            <p className="absolute top-2 right-2 rounded bg-ink-950/80 px-2 py-1 text-xs text-ink-300" role="status">Drawing…</p>
          )}
          {layer?.locked && <p className="absolute bottom-2 left-2 rounded bg-ink-950/80 px-2 py-1 text-xs text-ink-300">This layer is locked.</p>}
        </div>
        <Properties doc={doc} cat={cat} layerIdx={layerIdx} sel={sel} set={set} setItem={setItem}
          tools={PAINTING.includes(tool) ? (
            <ToolOptions tool={tool as PaintTool} materials={assets.materials} objects={assets.objects} brush={brush} setBrush={setBrush}
              path={path} setPath={setPath} room={room} setRoom={setRoom} door={door} setDoor={setDoor}
              obj={obj} setObj={setObj} scatter={scatter} setScatter={setScatter} fav={fav} onFav={toggleFav} />
          ) : null}
          json={json} setJson={setJson} onDelete={removeSel} onDuplicate={duplicateSel} />
      </div>
    </div>
  )
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-full bg-ink-950 text-ink-100">
      <header className="border-b border-ink-800 px-4 py-3">
        <a href="/dm/studio" className="inline-flex items-center gap-1 text-sm text-ink-300 hover:text-ink-100"><Icon of={ArrowLeft} /> Studio</a>
      </header>
      {children}
    </div>
  )
}

function GridLines({ w, h, z }: { w: number; h: number; z: number }) {
  const lines = useMemo(() => {
    const out: string[] = []
    for (let x = 0; x <= w; x++) out.push(`M${x} 0V${h}`)
    for (let y = 0; y <= h; y++) out.push(`M0 ${y}H${w}`)
    return out.join('')
  }, [w, h])
  return <path d={lines} fill="none" stroke="currentColor" className="text-ink-100/25" strokeWidth={1 / z} />
}

const line = (pts: [number, number][]) => pts.map((p, i) => `${i ? 'L' : 'M'}${p[0]} ${p[1]}`).join('')

/** The shapes of one item, over the picture: thin lines, bolder when selected. */
function Outline({ kind, item, on, z }: { kind: LayerKind; item: Item; on: boolean; z: number }) {
  const sw = (on ? 2.5 : 1.2) / z
  const cls = on ? 'text-ember-300' : 'text-sky-300/70'
  const shape = (s: Shape, i: number) => {
    if (s.kind === 'circle' && s.pts[0]) return <circle key={i} cx={s.pts[0][0]} cy={s.pts[0][1]} r={s.r ?? 1} />
    if (s.kind === 'rect' && s.pts.length >= 2) {
      const [[x0, y0], [x1, y1]] = s.pts
      return <rect key={i} x={Math.min(x0, x1)} y={Math.min(y0, y1)} width={Math.abs(x1 - x0)} height={Math.abs(y1 - y0)} />
    }
    if (s.kind === 'stroke') return <path key={i} d={line(s.pts)} strokeWidth={s.width ?? 1} strokeOpacity={on ? 0.2 : 0.08} strokeLinecap="round" strokeLinejoin="round" />
    return <path key={i} d={line(s.pts) + 'Z'} />
  }
  const g = (children: React.ReactNode) => (
    <g className={cls} fill="none" stroke="currentColor" strokeWidth={sw} strokeDasharray={dash(on ? 0 : 4 / z)}>{children}</g>
  )
  switch (kind) {
    case 'terrain':
    case 'water': {
      const sp = item as Splat
      return g(<>{sp.shapes.map((s, i) => s.kind === 'stroke'
        ? <g key={i}>{shape(s, i)}<path d={line(s.pts)} /></g> : shape(s, i))}</>)
    }
    case 'paths':
      return g(<path d={line((item as PathItem).pts)} />)
    case 'structures': {
      const r = item as Room
      return g(<>
        <path d={line(r.pts) + 'Z'} />
        {r.doors?.map((d, i) => <circle key={i} cx={d.at[0]} cy={d.at[1]} r={0.25} fill="currentColor" fillOpacity={0.5} />)}
        {r.name && on && <text x={r.pts[0][0]} y={r.pts[0][1] - 0.3} fontSize={12 / z} fill="currentColor" stroke="none">{r.name}</text>}
      </>)
    }
    case 'objects': {
      if ('scatter' in item) return g(<>{(item.shapes ?? []).map(shape)}</>)
      const st = item as Stamp
      return g(<circle cx={st.x} cy={st.y} r={0.5 * (st.scale ?? 1)} />)
    }
    case 'lighting':
      return g(<>{((item as Lighting).lights ?? []).map((l, i) => <circle key={i} cx={l.x} cy={l.y} r={l.radius ?? 4} />)}</>)
    case 'notes': {
      const n = item as Note
      return g(<>
        <circle cx={n.x} cy={n.y} r={0.3} fill="currentColor" />
        <text x={n.x + 0.45} y={n.y + 0.15} fontSize={12 / z} fill="currentColor" stroke="none">{n.text.slice(0, 40)}</text>
      </>)
    }
  }
}
const dash = (v: number) => (v ? `${v} ${v}` : undefined)

function LayersPanel({ doc, active, cat, onPick, set }: {
  doc: StudioDoc
  active: number
  cat: Catalogue | null
  onPick: (i: number) => void
  set: (fn: (d: StudioDoc) => StudioDoc) => void
}) {
  const kinds = (cat?.layers ?? Object.keys(LAYER_WORDS)) as LayerKind[]
  const flip = (i: number, key: 'visible' | 'locked' | 'dm_only', dflt: boolean) =>
    set((d) => ({ ...d, layers: d.layers.map((l, j) => (j === i ? { ...l, [key]: !(l[key] ?? dflt) } : l)) }))
  const swap = (i: number, j: number) => {
    if (j < 0 || j >= doc.layers.length) return
    set((d) => {
      const layers = [...d.layers];
      [layers[i], layers[j]] = [layers[j], layers[i]]
      return { ...d, layers }
    })
    onPick(j)
  }
  const add = (kind: LayerKind) => {
    if (kind === 'lighting' && doc.layers.some((l) => l.kind === 'lighting')) return
    set((d) => ({ ...d, layers: [...d.layers, newLayer(d, kind)] }))
    onPick(doc.layers.length)
  }
  const rename = async (i: number) => {
    const name = await askText({ title: 'Rename layer', value: doc.layers[i].name || LAYER_WORDS[doc.layers[i].kind], yes: 'Rename' })
    if (name === null) return
    set((d) => ({ ...d, layers: d.layers.map((l, j) => (j === i ? { ...l, name: name.trim().slice(0, 60) } : l)) }))
  }
  const remove = async (i: number) => {
    const l = doc.layers[i]
    if (l.items.length && !(await ask({ title: `Delete the layer ${l.name || LAYER_WORDS[l.kind]}?`, body: `Its ${l.items.length} item${l.items.length === 1 ? '' : 's'} go with it (Undo brings them back).`, yes: 'Delete', danger: true }))) return
    set((d) => ({ ...d, layers: d.layers.filter((_, j) => j !== i) }))
    onPick(Math.max(0, Math.min(i, doc.layers.length - 2)))
  }
  // top of the list = drawn last (on top), as in any paint program
  const order = doc.layers.map((_, i) => i).reverse()
  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-ink-800 bg-ink-950" aria-label="Layers">
      <div className="flex items-center gap-2 px-3 py-2 text-sm font-medium text-ink-200"><Icon of={Layers} /> Layers</div>
      <ul className="min-h-0 flex-1 overflow-y-auto px-1">
        {order.map((i) => {
          const l = doc.layers[i]
          const visible = l.visible ?? true
          return (
            <li key={l.id}>
              <div className={`group flex items-center gap-1 rounded-lg px-1 py-1 text-sm ${i === active ? 'bg-ember-500/15 ring-1 ring-ember-400/40' : 'hover:bg-ink-800'}`}>
                <button type="button" className="min-w-0 flex-1 truncate px-1 text-left" onClick={() => onPick(i)} onDoubleClick={() => rename(i)} title="Double-click to rename">
                  <span className={visible ? 'text-ink-100' : 'text-ink-400 line-through'}>{l.name || LAYER_WORDS[l.kind]}</span>
                  <span className="ml-1 text-xs text-ink-400">{l.kind === 'lighting' ? '' : l.items.length}</span>
                  {l.dm_only && <span className="ml-1 rounded bg-violet-500/20 px-1 text-[10px] text-violet-200">DM</span>}
                </button>
                <button type="button" className="rounded p-1 text-ink-300 hover:text-ink-100" title={visible ? 'Hide' : 'Show'} aria-label={visible ? 'Hide layer' : 'Show layer'} onClick={() => flip(i, 'visible', true)}><Icon of={visible ? Eye : EyeOff} /></button>
                <button type="button" className="rounded p-1 text-ink-300 hover:text-ink-100" title={l.locked ? 'Unlock' : 'Lock'} aria-label={l.locked ? 'Unlock layer' : 'Lock layer'} onClick={() => flip(i, 'locked', false)}><Icon of={l.locked ? Lock : LockOpen} /></button>
              </div>
              {i === active && (
                <div className="mb-1 flex flex-wrap items-center gap-1 px-2 pb-1">
                  <Toggle checked={!!l.dm_only} onChange={() => flip(i, 'dm_only', l.kind === 'notes')} label={<span className="text-xs">DM only</span>} />
                  <span className="ml-auto" />
                  <button type="button" className="rounded p-1 text-ink-300 hover:text-ink-100" title="Up (drawn later)" aria-label="Move layer up" onClick={() => swap(i, i + 1)}><Icon of={ChevronUp} /></button>
                  <button type="button" className="rounded p-1 text-ink-300 hover:text-ink-100" title="Down (drawn earlier)" aria-label="Move layer down" onClick={() => swap(i, i - 1)}><Icon of={ChevronDown} /></button>
                  <button type="button" className="rounded p-1 text-ink-300 hover:text-rose-300" title="Delete layer" aria-label="Delete layer" onClick={() => remove(i)}><Icon of={Trash2} /></button>
                </div>
              )}
            </li>
          )
        })}
        {!doc.layers.length && <li className="px-2 py-1 text-xs text-ink-400">No layers yet: the map is all {doc.base ?? 'grass'}.</li>}
      </ul>
      <label className="border-t border-ink-800 p-2 text-xs text-ink-300">
        <span className="mb-1 flex items-center gap-1"><Icon of={Plus} /> Add a layer</span>
        <select className={`${inputCls} w-full`} value="" onChange={(e) => e.target.value && add(e.target.value as LayerKind)}>
          <option value="">Choose…</option>
          {kinds.map((k) => (
            <option key={k} value={k} disabled={k === 'lighting' && doc.layers.some((l) => l.kind === 'lighting')}>{LAYER_WORDS[k]}</option>
          ))}
        </select>
      </label>
    </aside>
  )
}

function Num({ label, value, onChange, min, max, step = 1 }: { label: string; value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number }) {
  return (
    <label className="block text-xs text-ink-300">
      {label}
      <input type="number" className={`${inputCls} mt-0.5 w-full`} value={value} min={min} max={max} step={step}
        onChange={(e) => { const v = parseFloat(e.target.value); if (Number.isFinite(v)) onChange(v) }} />
    </label>
  )
}

function Properties({ doc, cat, layerIdx, sel, set, setItem, json, setJson, onDelete, onDuplicate, tools }: {
  tools: React.ReactNode
  doc: StudioDoc
  cat: Catalogue | null
  layerIdx: number
  sel: Sel
  set: (fn: (d: StudioDoc) => StudioDoc, step?: boolean) => void
  setItem: (s: NonNullable<Sel>, fn: (it: Item) => Item) => void
  json: string | null
  setJson: (v: string | null) => void
  onDelete: () => void
  onDuplicate: () => void
}) {
  const [jsonError, setJsonError] = useState('')
  const layer = doc.layers[layerIdx]
  const item = sel && doc.layers[sel.layer]?.items[sel.item]
  const kind = sel ? doc.layers[sel.layer]?.kind : undefined
  const locked = !!(sel && doc.layers[sel.layer]?.locked)
  const applyJson = () => {
    if (!sel || json === null) return
    try {
      const v = JSON.parse(json)
      setItem(sel, () => v)
      setJson(null)
      setJsonError('')
    } catch (e) {
      setJsonError((e as Error).message)
    }
  }
  const lighting = layer?.kind === 'lighting' ? (layer.items[0] as Lighting | undefined) : undefined

  return (
    <aside className="w-72 shrink-0 space-y-4 overflow-y-auto border-l border-ink-800 bg-ink-950 p-3 text-sm" aria-label="Properties">
      {tools}
      {item && kind && sel ? (
        <section className="space-y-2">
          <h2 className="font-medium text-ink-200">Selected: {describe(kind, item)}</h2>
          <div className="flex gap-1">
            <Button variant="subtle" disabled={locked || kind === 'lighting'} onClick={onDuplicate} title="Duplicate (Ctrl+D)"><Icon of={CopyPlus} /> Duplicate</Button>
            <Button variant="subtle" disabled={locked} onClick={onDelete} title="Delete (Del)"><Icon of={Trash2} /> Delete</Button>
          </div>
          {kind === 'objects' && !('scatter' in item) && (
            <StampFields stamp={item as Stamp} stamps={cat?.stamps ?? []} disabled={locked} onChange={(st) => setItem(sel, () => st)} />
          )}
          {kind === 'structures' && (
            <label className="block text-xs text-ink-300">Room name (lists it for one-click fog)
              <input className={`${inputCls} mt-0.5 w-full`} disabled={locked} value={(item as Room).name ?? ''} maxLength={60}
                onChange={(e) => setItem(sel, (it) => ({ ...(it as Room), name: e.target.value || null }))} />
            </label>
          )}
          {json === null ? (
            <Button disabled={locked} onClick={() => { setJson(JSON.stringify(item, null, 1)); setJsonError('') }}><Icon of={Braces} /> Edit as JSON</Button>
          ) : (
            <div className="space-y-1">
              <textarea className={`${inputCls} h-64 w-full font-mono text-xs`} value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} />
              {jsonError && <p className="text-xs text-rose-300">{jsonError}</p>}
              <div className="flex gap-1">
                <Button variant="primary" onClick={applyJson}>Apply</Button>
                <Button variant="subtle" onClick={() => setJson(null)}>Cancel</Button>
              </div>
            </div>
          )}
        </section>
      ) : (
        <p className="text-xs text-ink-400">
          {layer ? <>Click a shape on <b className="text-ink-200">{layer.name || LAYER_WORDS[layer.kind]}</b> to select it; drag to move, arrows to nudge (Shift: finer).</> : 'Add a layer to start.'}
        </p>
      )}

      {lighting && (
        <section className="space-y-2">
          <h2 className="font-medium text-ink-200">Light</h2>
          <Segmented value={(['day', 'dusk', 'night'].includes(lighting.ambient ?? 'day') ? lighting.ambient ?? 'day' : 'day') as 'day' | 'dusk' | 'night'}
            options={[{ value: 'day', label: 'Day' }, { value: 'dusk', label: 'Dusk' }, { value: 'night', label: 'Night' }]}
            onChange={(v) => set((d) => ({ ...d, layers: d.layers.map((l, j) => (j === layerIdx ? { ...l, items: [{ ...lighting, ambient: v }] } : l)) }))} />
        </section>
      )}

      <section className="space-y-2">
        <h2 className="font-medium text-ink-200">Map</h2>
        <div className="grid grid-cols-2 gap-2">
          <Num label="Squares across" value={doc.squares_w} min={4} max={200} onChange={(v) => set((d) => ({ ...d, squares_w: Math.round(Math.max(4, Math.min(200, v))) }))} />
          <Num label="Squares down" value={doc.squares_h} min={4} max={200} onChange={(v) => set((d) => ({ ...d, squares_h: Math.round(Math.max(4, Math.min(200, v))) }))} />
        </div>
        <label className="block text-xs text-ink-300">Ground under everything
          <select className={`${inputCls} mt-0.5 w-full`} value={doc.base ?? 'grass'} onChange={(e) => set((d) => ({ ...d, base: e.target.value }))}>
            {(cat?.materials ?? [doc.base ?? 'grass']).map((m) => <option key={m} value={m}>{words(m)}</option>)}
          </select>
        </label>
        <div className="flex items-end gap-2">
          <div className="flex-1"><Num label="Seed (the map's randomness)" value={doc.seed ?? 0} min={0} onChange={(v) => set((d) => ({ ...d, seed: Math.max(0, Math.round(v)) }))} /></div>
          <Button title="Another seed" aria-label="Another seed" onClick={() => set((d) => ({ ...d, seed: Math.floor(Math.random() * 1e6) }))}><Icon of={Shuffle} /></Button>
        </div>
        <PackPicker doc={doc} set={set} />
        <p className="text-xs text-ink-400">Saved at {doc.px_per_square ?? 140} px a square ({(doc.squares_w * (doc.px_per_square ?? 140)).toLocaleString()} px across), so the table's grid lands on its squares.</p>
      </section>
    </aside>
  )
}

function StampFields({ stamp, stamps, disabled, onChange }: { stamp: Stamp; stamps: string[]; disabled: boolean; onChange: (s: Stamp) => void }) {
  const list = stamps.includes(stamp.asset) ? stamps : [stamp.asset, ...stamps]
  return (
    <div className="grid grid-cols-2 gap-2">
      <label className="col-span-2 block text-xs text-ink-300">Object
        <select className={`${inputCls} mt-0.5 w-full`} disabled={disabled} value={stamp.asset} onChange={(e) => onChange({ ...stamp, asset: e.target.value })}>
          {list.map((n) => <option key={n} value={n}>{words(n)}</option>)}
        </select>
      </label>
      <Num label="Turn (degrees)" value={stamp.rot ?? 0} step={15} onChange={(v) => onChange({ ...stamp, rot: ((v % 360) + 360) % 360 })} />
      <Num label="Size" value={stamp.scale ?? 1} step={0.1} min={0.1} max={10} onChange={(v) => onChange({ ...stamp, scale: Math.max(0.1, v) })} />
      <div className="col-span-2"><Toggle checked={!!stamp.flip} onChange={(v) => onChange({ ...stamp, flip: v })} label="Mirrored" /></div>
    </div>
  )
}


function describe(kind: LayerKind, item: Item): string {
  switch (kind) {
    case 'terrain':
    case 'water':
      return `${words((item as Splat).material)} (${(item as Splat).shapes.length} shape${(item as Splat).shapes.length === 1 ? '' : 's'})`
    case 'paths':
      return `${(item as PathItem).style}, ${pointsOf(kind, item).length} points`
    case 'structures':
      return (item as Room).name || `a room of ${(item as Room).pts.length} corners`
    case 'objects':
      return 'scatter' in item ? `clutter: ${item.scatter.map(words).join(', ')}` : words((item as Stamp).asset)
    case 'lighting':
      return 'the light'
    case 'notes':
      return 'a note'
  }
}

/** The asset packs whose art the map is drawn with: the first pack that has a thing wins, built-in art fills in. */
function PackPicker({ doc, set }: { doc: StudioDoc; set: (fn: (d: StudioDoc) => StudioDoc) => void }) {
  const [packs, setPacks] = useState<PackSummary[] | null>(null)
  useEffect(() => { packsApi.list().then(setPacks, () => setPacks([])) }, [])
  const on = packIds(doc)
  if (!packs?.length && !on.length) return null
  const toggle = (id: string) => {
    const next = on.includes(id) ? on.filter((x) => x !== id) : [...on, id]
    set((d) => ({ ...d, pack: next.length === 0 ? null : next.length === 1 ? next[0] : next }))
  }
  return (
    <fieldset className="space-y-1">
      <legend className="text-xs text-ink-300">Art from packs (first ticked wins)</legend>
      {(packs ?? []).map((p) => (
        <label key={p.id} className="flex items-center gap-2 text-xs text-ink-200">
          <input type="checkbox" checked={on.includes(p.id)} onChange={() => toggle(p.id)} />
          {p.title} <span className="text-ink-400">({p.counts.kept} kept)</span>
        </label>
      ))}
    </fieldset>
  )
}

/** A path's or room's corner, or a room's door, moved to where it was dragged. */
function withHandle(it: Item, v: { i: number; door: boolean; p: Pt }): Item {
  if (v.door) {
    const r = it as Room
    return { ...r, doors: (r.doors ?? []).map((d, k) => (k === v.i ? { ...d, at: v.p } : d)) }
  }
  const x = it as Room | PathItem
  return { ...x, pts: x.pts.map((p, k) => (k === v.i ? v.p : p)) } as Item
}
