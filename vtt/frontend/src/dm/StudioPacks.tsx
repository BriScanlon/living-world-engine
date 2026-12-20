import { useCallback, useEffect, useMemo, useState } from 'react'
import { packsApi, type PackManifest, type PackSummary, type PackTheme, type PackVariant } from '../lib/api'
import type { Job } from '../lib/types'
import { Button, Panel, ProgressBar } from './ui'
import { ask } from '../dialogs'
import { Check, Icon, RotateCw, X } from '../icons'

type Toast = (m: string, l?: 'info' | 'warn' | 'error' | 'success') => void

const KIND_TITLES = { material: 'Ground', object: 'Objects', decal: 'Clutter' } as const
const STATUS_RING: Record<PackVariant['status'], string> = {
  pending: 'ring-ink-600',
  kept: 'ring-emerald-400',
  rejected: 'ring-rose-500/70 opacity-40',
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
  const [zip, setZip] = useState<File | null>(null)
  const [zipTitle, setZipTitle] = useState('')
  const [zipPps, setZipPps] = useState(200)

  const importZip = async () => {
    if (!zip) return
    setBusy(true)
    try {
      const { pack, skipped } = await packsApi.importZip(zip, zipTitle.trim() || zip.name.replace(/\.zip$/i, ''), zipPps)
      const n = pack.counts.pending + pack.counts.kept
      toast(`Imported “${pack.title}”: ${n} picture(s)` + (skipped.length ? `, ${skipped.length} skipped` : ''), 'success')
      setZip(null)
      await reload()
      setOpen(await packsApi.get(pack.id))
    } catch (e) {
      toast(`Import: ${(e as Error).message}`, 'error')
    } finally {
      setBusy(false)
    }
  }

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
            <Button
              title="Check every cut-out for key colour left behind, and paint the flagged ones again"
              onClick={() =>
                act(async () => {
                  const { items } = await packsApi.rerollFlagged(open.id)
                  toast(items.length ? `Painting ${items.length} flagged picture(s) again` : 'Every cut-out is clean', 'info')
                })
              }
            >
              Re-roll flagged
            </Button>
          </>
        }
      >
        {running && (
          <div className="mb-3 space-y-1 text-xs text-ink-300">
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
            <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-400">{KIND_TITLES[kind]}</div>
            <div className="space-y-2">
              {byKind[kind].map((name) => {
                const a = open.assets[name]
                const shown = a.variants.map((v, i) => [v, i] as const).filter(([v]) => filter === 'all' || v.status === filter)
                if (!shown.length) return null
                return (
                  <div key={name} className="flex items-start gap-3">
                    <div className="w-28 shrink-0 pt-1 text-xs text-ink-300" title={a.what}>
                      {name}
                      <div className="text-[10px] text-ink-400">{a.size} sq{a.turn ? '' : ' · fixed'}</div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {shown.map(([v, i]) => (
                        <div key={i} className={`relative w-24 rounded-lg bg-black/30 p-1 ring-2 ${STATUS_RING[v.status]}`}>
                          {v.quality && !v.quality.ok && (
                            <span className="absolute right-1 top-1 z-10 rounded bg-ember-500 px-1 text-[10px] font-bold text-ink-950"
                              title={`Cut-out not clean: ${(v.quality.residue * 100).toFixed(1)}% key colour left`}>!</span>
                          )}
                          {v.thumb ? (
                            <img src={packsApi.file(open.id, v.thumb)} alt={name}
                              className="h-20 w-full rounded object-contain"
                              style={{ background: kind === 'material' ? undefined : 'repeating-conic-gradient(#3a3f47 0 25%, #2c3038 0 50%) 0 0 / 12px 12px' }} />
                          ) : (
                            <div className="flex h-20 items-center justify-center text-[10px] text-ink-400">painting…</div>
                          )}
                          <div className="mt-1 flex justify-between">
                            <button className="px-1 text-emerald-300 hover:text-emerald-200 disabled:opacity-30" disabled={!v.file}
                              title="Keep" onClick={() => act(() => packsApi.status(open.id, name, i, v.status === 'kept' ? 'pending' : 'kept'))}><Icon of={Check} label="Keep" /></button>
                            <button className="px-1 text-rose-300 hover:text-rose-200 disabled:opacity-30" disabled={!v.file}
                              title="Reject: never drawn" onClick={() => act(() => packsApi.status(open.id, name, i, v.status === 'rejected' ? 'pending' : 'rejected'))}><Icon of={X} label="Reject" /></button>
                            <button className="px-1 text-ember-300 hover:text-ember-200" title="Re-roll: paint a new one"
                              onClick={() => act(() => packsApi.reroll(open.id, name, i))}><Icon of={RotateCw} label="Re-roll" /></button>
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
      <p className="mb-3 text-xs text-ink-400">
        The art Studio maps are drawn with, painted once on the GPU. A map names its pack and draws in seconds.
      </p>
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <label className="text-xs text-ink-300">
          Title
          <input className="mt-1 block w-44 rounded bg-ink-900 px-2 py-1 text-sm ring-1 ring-ink-700" value={title}
            onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="text-xs text-ink-300">
          Theme
          <select className="mt-1 block rounded bg-ink-900 px-2 py-1 text-sm ring-1 ring-ink-700" value={theme}
            onChange={(e) => setTheme(e.target.value)}>
            {themes.map((t) => (
              <option key={t.id} value={t.id}>{t.title} ({t.materials} grounds, {t.objects} objects, {t.decals} clutter)</option>
            ))}
          </select>
        </label>
        <Button variant="primary" disabled={busy || !title.trim()} onClick={create}>Make pack</Button>
      </div>
      <div className="mb-4 rounded-lg bg-ink-800/60 p-3">
        <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-400">Import a bought pack</div>
        <p className="mb-2 text-xs text-ink-400">
          A .zip of top-down pictures: opaque ones become grounds, transparent ones objects or clutter. Set the maker's
          pixels per square (it's in their readme; often 100, 140, 200 or 256) so things come out the right size.
        </p>
        <div className="flex flex-wrap items-end gap-2">
          <input type="file" accept=".zip" className="text-xs text-ink-300"
            onChange={(e) => setZip(e.target.files?.[0] ?? null)} />
          <label className="text-xs text-ink-300">
            Title
            <input className="mt-1 block w-40 rounded bg-ink-900 px-2 py-1 text-sm ring-1 ring-ink-700" value={zipTitle}
              placeholder={zip?.name.replace(/\.zip$/i, '') ?? ''} onChange={(e) => setZipTitle(e.target.value)} />
          </label>
          <label className="text-xs text-ink-300">
            px per square
            <input type="number" min={20} max={1000} className="mt-1 block w-24 rounded bg-ink-900 px-2 py-1 text-sm ring-1 ring-ink-700"
              value={zipPps} onChange={(e) => setZipPps(Number(e.target.value) || 200)} />
          </label>
          <Button disabled={busy || !zip} onClick={importZip}>{busy && zip ? 'Importing…' : 'Import'}</Button>
        </div>
      </div>
      {running && (
        <div className="mb-3 space-y-1 text-xs text-ink-300">
          <div>{running.message || 'Queued…'}</div>
          <ProgressBar value={running.progress} />
        </div>
      )}
      <div className="space-y-2">
        {packs.length === 0 && <div className="text-xs text-ink-400">No packs yet.</div>}
        {packs.map((p) => (
          <div key={p.id} className="flex items-center justify-between rounded-lg bg-ink-800/60 px-3 py-2 text-sm">
            <div>
              <div className="text-ink-100">{p.title}</div>
              <div className="text-xs text-ink-400">
                {p.counts.kept} kept · {p.counts.pending} to review · {p.counts.rejected} rejected
                {p.counts.to_paint ? ` · ${p.counts.to_paint} still to paint` : ''}
              </div>
            </div>
            <div className="flex gap-1">
              <Button onClick={() => act(async () => setOpen(await packsApi.get(p.id)))}>Review</Button>
              <Button variant="subtle" onClick={async () => (await ask({ title: `Delete pack “${p.title}”?`, yes: 'Delete', danger: true })) && act(() => packsApi.remove(p.id))}>
                Delete
              </Button>
            </div>
          </div>
        ))}
      </div>
    </Panel>
  )
}
