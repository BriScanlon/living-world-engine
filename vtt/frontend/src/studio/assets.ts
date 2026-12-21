/** What a Studio map can be painted with (#86 part 2): the built-in materials and objects, then those of the packs the
 * map names (the renderer uses a pack's art where it has it, so a pack can add new names or replace built-in ones). */
import { useEffect, useState } from 'react'
import { packsApi, type PackManifest } from '../lib/api'
import type { Catalogue, StudioDoc } from '../lib/studio'

export interface AssetChoice {
  name: string
  label: string
  group: string
  thumb: string
  flat?: boolean // a decal: lies flat, no shadow
  turn?: boolean // looks right at any angle (trees, rocks, clutter): placed with a turn of its own
}

/** `stairs.down` -> "stairs, down"; `forest_floor` -> "forest floor". */
export const words = (id: string) => id.replace(/_/g, ' ').replace(/\./g, ', ')

const GROUPS: [RegExp, string][] = [
  [/^tree\.|^bush|^rock/, 'Nature'],
  [/^stairs|^bridge|^door/, 'Building'],
  [/^crate|^barrel|^chest|^table|^bed/, 'Furniture'],
  [/^altar|^sarcophagus|^statue|^pillar|^brazier/, 'Dungeon'],
  [/^bones|^rubble|^decal\./, 'Clutter'],
]
const groupOf = (name: string) => GROUPS.find(([re]) => re.test(name))?.[1] ?? 'Other'

const swatch = (kind: 'material' | 'object', name: string, px = 96) =>
  `/api/studio/swatch/${kind}/${encodeURIComponent(name)}.webp?px=${px}`

export const packIds = (doc: StudioDoc) => (doc.pack == null ? [] : Array.isArray(doc.pack) ? doc.pack : [doc.pack])

export function useAssets(doc: StudioDoc | null, cat: Catalogue | null) {
  const ids = doc ? packIds(doc).join('|') : ''
  const [packs, setPacks] = useState<PackManifest[]>([])
  useEffect(() => {
    if (!ids) { setPacks([]); return }
    Promise.all(ids.split('|').map((id) => packsApi.get(id).catch(() => null)))
      .then((got) => setPacks(got.filter((p): p is PackManifest => !!p)))
  }, [ids])

  const materials: AssetChoice[] = (cat?.materials ?? []).filter((m) => m !== 'stone_wall')
    .map((m) => ({ name: m, label: words(m), group: 'Built in', thumb: swatch('material', m) }))
  const objects: AssetChoice[] = (cat?.stamps ?? [])
    .map((s) => ({ name: s, label: words(s), group: groupOf(s), thumb: swatch('object', s), flat: s.startsWith('decal.'),
      turn: ['Nature', 'Clutter'].includes(groupOf(s)) }))
  for (const p of packs) {
    for (const [name, a] of Object.entries(p.assets)) {
      const v = a.variants.find((x) => x.status !== 'rejected' && x.file)
      if (!v) continue
      const choice = { name, label: words(name), group: p.title, thumb: packsApi.file(p.id, v.thumb ?? v.file!), flat: a.kind === 'decal', turn: a.turn }
      const list = a.kind === 'material' ? materials : objects
      const at = list.findIndex((x) => x.name === name)
      if (at >= 0) list[at] = choice // the pack's art is what the map will show
      else list.push(choice)
    }
  }
  return { materials, objects, packs }
}

const FAVOURITES = 'lwe-studio-favourites'

export function useFavourites() {
  const [fav, setFav] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem(FAVOURITES) ?? '[]') } catch { return [] }
  })
  const toggle = (name: string) => setFav((f) => {
    const next = f.includes(name) ? f.filter((x) => x !== name) : [...f, name]
    localStorage.setItem(FAVOURITES, JSON.stringify(next))
    return next
  })
  return { fav, toggle }
}
