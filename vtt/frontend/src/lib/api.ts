import type { AppConfig, Asset, Job, LogEntry, MapRoom, Token } from './types'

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

export interface PackSummary {
  id: string
  title: string
  theme: string
  created_at: number
  updated_at: number
  counts: { pending: number; kept: number; rejected: number; to_paint: number }
}
export interface PackVariant {
  seed: number
  status: 'pending' | 'kept' | 'rejected'
  file: string | null
  thumb?: string | null
  /** the cut-out check (#79): share of key colour left, and whether it's clean */
  quality?: { residue: number; fill: number | null; ok: boolean } | null
}
export interface PackAsset { kind: 'material' | 'object' | 'decal'; what: string; size: number; turn: boolean; variants: PackVariant[] }
export interface PackManifest { id: string; title: string; theme: string; assets: Record<string, PackAsset> }
export interface PackTheme { id: string; title: string; materials: number; objects: number; decals: number }

const jpost = (url: string, body?: unknown, method = 'POST') =>
  fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })

/** Map Studio asset packs (#78). */
export const packsApi = {
  themes: () => fetch('/api/studio/themes').then((r) => json<PackTheme[]>(r)),
  list: () => fetch('/api/studio/packs').then((r) => json<PackSummary[]>(r)),
  get: (id: string) => fetch(`/api/studio/packs/${id}`).then((r) => json<PackManifest>(r)),
  create: (body: { title: string; theme: string; variants?: Record<string, number> }) =>
    jpost('/api/studio/packs', body).then((r) => json<{ pack: PackSummary; job: Job | null }>(r)),
  paint: (id: string) => jpost(`/api/studio/packs/${id}/paint`).then((r) => json<{ job: Job }>(r)),
  status: (id: string, name: string, i: number, status: PackVariant['status']) =>
    jpost(`/api/studio/packs/${id}/assets/${encodeURIComponent(name)}/${i}`, { status }, 'PUT').then((r) => json(r)),
  reroll: (id: string, name: string, i: number) =>
    jpost(`/api/studio/packs/${id}/assets/${encodeURIComponent(name)}/${i}/reroll`).then((r) => json<{ job: Job }>(r)),
  audit: (id: string) => jpost(`/api/studio/packs/${id}/audit`).then((r) => json<{ flagged: [string, number][] }>(r)),
  rerollFlagged: (id: string) =>
    jpost(`/api/studio/packs/${id}/reroll`, { flagged: true }).then((r) => json<{ job: Job | null; items: [string, number][] }>(r)),
  /** a zip of bought or downloaded pictures as a pack (#79); pxPerSquare is the maker's stated scale */
  importZip: (file: File, title: string, pxPerSquare: number) => {
    const body = new FormData()
    body.append('file', file)
    body.append('title', title)
    body.append('px_per_square', String(pxPerSquare))
    return fetch('/api/studio/packs/import', { method: 'POST', body }).then((r) =>
      json<{ pack: PackSummary; skipped: string[] }>(r),
    )
  },
  remove: (id: string) => fetch(`/api/studio/packs/${id}`, { method: 'DELETE' }).then((r) => json(r)),
  file: (id: string, rel: string) => `/api/studio/packs/${id}/files/${rel}`,
}

export const api = {
  config: () => fetch('/api/config').then((r) => json<AppConfig>(r)),
  rooms: (mapId: string) => fetch(`/api/maps/${mapId}/rooms`).then((r) => json<{ rooms: MapRoom[] }>(r)),
  assets: (type: 'map' | 'token' = 'map') => fetch(`/api/maps?type=${type}`).then((r) => json<Asset[]>(r)),
  push: (id: string) => fetch(`/api/maps/${id}/push`, { method: 'POST' }).then((r) => json(r)),
  clearTable: () => fetch('/api/table/clear', { method: 'POST' }).then((r) => json(r)),
  rename: (id: string, title: string) =>
    fetch(`/api/maps/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
    }).then((r) => json<Asset>(r)),
  remove: (id: string) => fetch(`/api/maps/${id}`, { method: 'DELETE' }).then((r) => json(r)),
  generate: (body: { description: string; style: string; animate: boolean; push: boolean }) =>
    fetch('/api/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<Job>(r)),
  placeToken: (body: { asset_id?: string; name?: string; hidden?: boolean }) =>
    fetch('/api/table/tokens', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((r) => json<Token>(r)),
  addNote: (text: string) =>
    fetch('/api/session-log', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }).then((r) => json<LogEntry>(r)),
  deleteLogEntry: (id: number) => fetch(`/api/session-log/${id}`, { method: 'DELETE' }).then((r) => json(r)),
  newSession: () => fetch('/api/session-log', { method: 'DELETE' }).then((r) => json(r)),
}

/** Multipart upload with progress (4K PNGs are 10-30 MB). */
export function uploadMap(
  file: File,
  opts: { mode: 'display' | 'animate'; push: boolean },
  onProgress: (fraction: number) => void,
): Promise<{ queued: boolean; asset?: Asset; job?: Job }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const form = new FormData()
    form.append('file', file)
    form.append('mode', opts.mode)
    form.append('push', String(opts.push))
    xhr.open('POST', '/api/upload')
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    xhr.onload = () => {
      try {
        const body = JSON.parse(xhr.responseText)
        if (xhr.status >= 400) reject(new Error(body.detail ?? `HTTP ${xhr.status}`))
        else resolve(body)
      } catch (e) {
        reject(e)
      }
    }
    xhr.onerror = () => reject(new Error('Upload failed'))
    xhr.send(form)
  })
}
