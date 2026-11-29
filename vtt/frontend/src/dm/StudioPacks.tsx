import { useCallback, useEffect, useMemo, useState } from 'react'
import { packsApi, type PackManifest, type PackSummary, type PackTheme, type PackVariant } from '../lib/api'
import type { Job } from '../lib/types'
import { Button, Panel, ProgressBar } from './ui'

type Toast = (m: string, l?: 'info' | 'warn' | 'error' | 'success') => void

const KIND_TITLES = { material: 'Ground', object: 'Objects', decal: 'Clutter' } as const
const STATUS_RING: Record<PackVariant['status'], string> = {
  pending: 'ring-white/15',
  kept: 'ring-emerald-400',
  rejected: 'ring-red-500/70 opacity-40',
}

/**
 * Map Studio asset packs (#78): make a pack from a theme (the GPU paints it in the background), then review it:
 * keep, reject or re-roll each picture. Rejected pictures are never drawn on a map.
 */
export function StudioPacks({ version, jobs, toast }: { version: number; jobs: Job[]; toast: Toast }) {
  const [themes, setThemes] = useState<PackTheme[]>([])
  const [packs, setPacks] = useState<PackSummary[]>([])
  const [open, setOpen] = useState<PackManifest | null>(null)
  const [title, setTitle] = useState('Temperate wilds')
  const [theme, setTheme] = useState('temperate')
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState<'all' | 'pending' | 'kept' | 'rejected'>('all')

  const running = useMemo(() => jobs.find((j) => j.kind === 'studio_pack' && (j.status === 'running' || j.status === 'queued')), [jobs])

  const reload = useCallback(async () => {
    try {
      setPacks(await packsApi.list())
      if (open) setOpen(await packsApi.get(open.id))
    } catch (e) {
      toast(`Packs: ${(e as Error).message}`, 'error')
    }
  }, [open, toast])

  useEffect(() => {
    packsApi.themes().then(setThemes).catch(() => undefined)
  }, [])
  useEffect(() => {
    void reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version])
  useEffect(() => {  // while painting, pictures arrive one by one: look again now and then
    if (!running) return
    const t = window.setInterval(() => void reload(), 6000)
    return () => window.clearInterval(t)
  }, [running, reload])

  const create = async () => {
    setBusy(true)
    try {
      const { pack } = await packsApi.create({ title, theme })
      toast(`Painting “${pack.title}”: it takes a while (about 30-60 s a picture); review as they arrive`, 'info')
      await reload()
      setOpen(await packsApi.get(pack.id))
    } catch (e) {
      toast((e as Error).message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
      await reload()
    } catch (e) {
      toast((e as Error).message, 'error')
    }
  }

  if (open) {
    const byKind = { material: [] as string[], object: [] as string[], decal: [] as string[] }
    for (const [name, a] of Object.entries(open.assets)) byKind[a.kind].push(name)
    return (
      <Panel
        title={`Pack: ${open.title}`}
        actions={
          <>
            <Button variant="subtle" onClick={() => setOpen(null)}>All packs</Button>
            <Button onClick={() => act(() => packsApi.paint(open.id))} title="Paint any pictures still missing (after re-rolls)">
              Paint missing
            </Button>
          </>
        }
      >
        {running && (
          <div className="mb-3 space-y-1 text-xs text-slate-300">
            <div>{running.message || 'Queued…'}</div>
            <ProgressBar value={running.progress} />
          </div>
        )}
        <div className="mb-3 flex gap-1 text-xs">
          {(['all', 'pending', 'kept', 'rejected'] as const).map((f) => (
            <Button key={f} variant="subtle" active={filter === f} onClick={() => setFilter(f)}>{f}</Button>
          ))}
        </div>
        {(Object.keys(byKind) as (keyof typeof byKind)[]).map((kind) => (
          <div key={kind} className="mb-4">
            <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">{KIND_TITLES[kind]}</div>
            <div className="space-y-2">
              {byKind[kind].map((name) => {
                const a = open.assets[name]
                const shown = a.variants.map((v, i) => [v, i] as const).filter(([v]) => filter === 'all' || v.status === filter)
                if (!shown.length) return null
                return (
                  <div key={name} className="flex items-start gap-3">
                    <div className="w-28 shrink-0 pt-1 text-xs text-slate-300" title={a.what}>
                      {name}
                      <div className="text-[10px] text-slate-500">{a.size} sq{a.turn ? '' : ' · fixed'}</div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {shown.map(([v, i]) => (
                        <div key={i} className={`w-24 rounded-lg bg-black/30 p-1 ring-2 ${STATUS_RING[v.status]}`}>
                          {v.thumb ? (
                            <img src={packsApi.file(open.id, v.thumb)} alt={name}
                              className="h-20 w-full rounded object-contain"
                              style={{ background: kind === 'material' ? undefined : 'repeating-conic-gradient(#3a3f47 0 25%, #2c3038 0 50%) 0 0 / 12px 12px' }} />
                          ) : (
                            <div className="flex h-20 items-center justify-center text-[10px] text-slate-500">painting…</div>
                          )}
                          <div className="mt-1 flex justify-between">
                            <button className="px-1 text-emerald-300 hover:text-emerald-200 disabled:opacity-30" disabled={!v.file}
                              title="Keep" onClick={() => act(() => packsApi.status(open.id, name, i, v.status === 'kept' ? 'pending' : 'kept'))}>✓</button>
                            <button className="px-1 text-red-300 hover:text-red-200 disabled:opacity-30" disabled={!v.file}
                              title="Reject: never drawn" onClick={() => act(() => packsApi.status(open.id, name, i, v.status === 'rejected' ? 'pending' : 'rejected'))}>✕</button>
                            <button className="px-1 text-amber-300 hover:text-amber-200" title="Re-roll: paint a new one"
                              onClick={() => act(() => packsApi.reroll(open.id, name, i))}>↻</button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        ))}
      </Panel>
    )
  }

  return (
    <Panel title="Map Studio Packs">
      <p className="mb-3 text-xs text-slate-400">
        The art Studio maps are drawn with, painted once on the GPU. A map names its pack and draws in seconds.
      </p>
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <label className="text-xs text-slate-300">
          Title
          <input className="mt-1 block w-44 rounded bg-slate-900 px-2 py-1 text-sm ring-1 ring-white/10" value={title}
            onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="text-xs text-slate-300">
          Theme
          <select className="mt-1 block rounded bg-slate-900 px-2 py-1 text-sm ring-1 ring-white/10" value={theme}
            onChange={(e) => setTheme(e.target.value)}>
            {themes.map((t) => (
              <option key={t.id} value={t.id}>{t.title} ({t.materials} grounds, {t.objects} objects, {t.decals} clutter)</option>
            ))}
          </select>
        </label>
        <Button variant="primary" disabled={busy || !title.trim()} onClick={create}>Make pack</Button>
      </div>
      {running && (
        <div className="mb-3 space-y-1 text-xs text-slate-300">
          <div>{running.message || 'Queued…'}</div>
          <ProgressBar value={running.progress} />
        </div>
      )}
      <div className="space-y-2">
        {packs.length === 0 && <div className="text-xs text-slate-500">No packs yet.</div>}
        {packs.map((p) => (
          <div key={p.id} className="flex items-center justify-between rounded-lg bg-white/5 px-3 py-2 text-sm">
            <div>
              <div className="text-slate-100">{p.title}</div>
              <div className="text-xs text-slate-400">
                {p.counts.kept} kept · {p.counts.pending} to review · {p.counts.rejected} rejected
                {p.counts.to_paint ? ` · ${p.counts.to_paint} still to paint` : ''}
              </div>
            </div>
            <div className="flex gap-1">
              <Button onClick={() => act(async () => setOpen(await packsApi.get(p.id)))}>Review</Button>
              <Button variant="subtle" onClick={() => window.confirm(`Delete pack “${p.title}”?`) && act(() => packsApi.remove(p.id))}>
                Delete
              </Button>
            </div>
          </div>
        ))}
      </div>
    </Panel>
  )
}
