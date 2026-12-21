import { useEffect, useState, type ReactNode } from 'react'
import { api } from '../lib/api'
import { useTableSync } from '../lib/sync'
import type { AppConfig } from '../lib/types'
import { FogEditor } from './FogEditor'
import { Generator } from './Generator'
import { Importer } from './Importer'
import { Jobs } from './Jobs'
import { Library } from './Library'
import { WorldPanel } from './WorldPanel'
import { RoomsPanel } from './Rooms'
import { atlasLink, engineBase } from '../lib/engine'
import { SessionLog } from './SessionLog'
import { StudioPacks } from './StudioPacks'
import { useNaturalSize } from '../lib/mapView'
import { CalibrationControls, DisplayControls, FxControls, GridControls, MapScaleControls } from './TableControls'
import { ArrangeProvider, ZoneView } from './Arrange'
import { DEFAULT_LAYOUT, loadLayout, normalize, sameLayout, saveLayout, type Layout, type PanelId } from './layout'
import { Button, LookPicker } from './ui'
import { Brand } from '../brand'
import { ask, askText } from '../dialogs'
import { Brush, ExternalLink, Icon, LayoutGrid, Link, RotateCw } from '../icons'

/** /dm — the Dungeon Master's control panel (laptop / tablet). */
export function DmPage() {
  const sync = useTableSync('dm')
  const [natural, onNatural] = useNaturalSize(sync.state?.map ?? null)
  const { state, connected, toasts, toast } = sync
  const [config, setConfig] = useState<AppConfig | null>(null)
  // Panel layout: `saved` is what's in use; `draft` exists only while in layout edit mode.
  const [saved, setSaved] = useState<Layout>(loadLayout)
  const [draft, setDraft] = useState<Layout | null>(null)
  const editing = draft !== null
  const layout = draft ?? saved

  const startEditing = () => setDraft(saved)
  const cancelEditing = () => setDraft(null)
  const saveEditing = () => {
    if (draft) {
      saveLayout(draft)
      setSaved(draft)
    }
    setDraft(null)
    toast('Layout saved', 'success')
  }

  useEffect(() => {
    if (!editing) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setDraft(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [editing])

  useEffect(() => {
    api.config().then(setConfig).catch(() => undefined)
  }, [])

  useEffect(() => {
    document.title = 'DM screen · Living World Engine · Tabletop'
  }, [])

  const renderPanel = (id: PanelId): ReactNode => {
    if (!state) return null
    switch (id) {
      case 'preview':
        return (
          <FogEditor
            state={state}
            fog={sync.fog}
            fogMeta={sync.fogMeta}
            sendFogOp={sync.sendFogOp}
            tokens={sync.tokens}
            send={sync.send}
            patch={sync.patch}
            natural={natural}
            onNatural={onNatural}
          />
        )
      case 'mapScale':
        return <MapScaleControls state={state} patch={sync.patch} natural={natural} />
      case 'grid':
        return <GridControls state={state} patch={sync.patch} />
      case 'calibration':
        return <CalibrationControls state={state} send={sync.send} defaultHexPx={config?.defaultHexPx ?? 91.8} />
      case 'fx':
        return <FxControls state={state} patch={sync.patch} />
      case 'display':
        return <DisplayControls state={state} patch={sync.patch} />
      case 'library':
        return <Library version={sync.libraryVersion} currentMapId={state.map?.id ?? null} toast={toast} />
      case 'generator':
        return <Generator config={config} toast={toast} />
      case 'jobs':
        return <Jobs jobs={sync.jobs} />
      case 'importer':
        return <Importer toast={toast} watchInbox={config?.watchInbox ?? true} />
      case 'world':
        return <WorldPanel scene={sync.scene} send={sync.send} tokens={sync.tokens} hasMap={!!state.map} engine={engineBase(config)} />
      case 'sessionLog':
        return <SessionLog entries={sync.log} toast={toast} />
      case 'packs':
        return <StudioPacks version={sync.packsVersion} jobs={sync.jobs} toast={toast} />
      case 'rooms':
        return <RoomsPanel state={state} sync={sync} />
    }
  }

  return (
    <div className="min-h-full bg-ink-950 text-ink-200">
      <header className="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-ink-700 bg-ink-950/90 px-4 py-2.5 backdrop-blur">
        <h1><Brand what="Tabletop · DM screen" /></h1>
        <StatusPill ok={connected} label={connected ? 'Connected' : 'Reconnecting…'} />
        {state && (
          <StatusPill
            ok={state.clients.table > 0}
            label={state.clients.table > 0 ? `Table online (${state.clients.table})` : 'No table connected'}
          />
        )}
        {config?.mock && (
          <span className="rounded bg-violet-500/15 px-2 py-0.5 text-xs font-semibold tracking-wide text-violet-300 uppercase ring-1 ring-violet-500/40 ring-inset"
            title="Maps and pictures are made by fixed stand-ins (the AI is off)">
            AI (mock)
          </span>
        )}
        <div className="ml-auto flex items-center gap-3">
          {!editing && state && (
            <Button variant="subtle" onClick={startEditing} title="Rearrange and move the DM panels">
              <Icon of={LayoutGrid} /> Edit layout
            </Button>
          )}
          <a href="/dm/studio" className="inline-flex items-center gap-1 text-sm text-ember-300 hover:text-ember-200" title="Draw battle maps by hand">
            <Icon of={Brush} /> Map Studio
          </a>
          <EngineLink base={engineBase(config)} scene={sync.scene} />
          <ScreenLink toast={toast} />
          <LookPicker />
          <a href="/table" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-sm text-ember-300 hover:text-ember-200">
            Open the table <Icon of={ExternalLink} />
          </a>
        </div>
      </header>

      {editing && draft && (
        <div className="sticky top-[49px] z-20 flex flex-wrap items-center gap-3 border-b border-ember-400/30 bg-ember-900/90 px-4 py-2 backdrop-blur">
          <span className="text-sm font-semibold text-ember-200">Layout edit mode</span>
          <span className="text-xs text-ember-200/70">
            Drag panels to reorder or move them between the main area and the sidebar, or use the arrows. Esc cancels.
          </span>
          <div className="ml-auto flex gap-2">
            <Button
              variant="subtle"
              disabled={sameLayout(draft, normalize(DEFAULT_LAYOUT))}
              onClick={() => setDraft(normalize(DEFAULT_LAYOUT))}
            >
              Reset to default
            </Button>
            <Button onClick={cancelEditing}>Cancel</Button>
            <Button variant="primary" onClick={saveEditing} disabled={sameLayout(draft, saved)}>
              Save layout
            </Button>
          </div>
        </div>
      )}

      {!state ? (
        <div className="flex h-[60vh] items-center justify-center text-ink-400">Connecting to the tabletop…</div>
      ) : (
        <ArrangeProvider value={{ editing, layout, setLayout: setDraft }}>
          <main className="mx-auto grid max-w-[1800px] items-start gap-4 p-4 xl:grid-cols-[minmax(0,1fr)_400px]">
            <ZoneView zone="main" className="grid min-w-0 items-start gap-4 md:grid-cols-2 2xl:grid-cols-3" render={renderPanel} />
            <ZoneView zone="side" className="grid min-w-0 items-start gap-4" render={renderPanel} />
          </main>
        </ArrangeProvider>
      )}

      <div className="fixed right-4 bottom-4 z-50 flex w-80 flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={`rounded-lg border bg-ink-900 px-3 py-2 text-sm shadow-xl ${
              t.level === 'error'
                ? 'border-rose-500/50 text-rose-200'
                : t.level === 'success'
                  ? 'border-emerald-500/50 text-emerald-200'
                  : t.level === 'warn'
                    ? 'border-ember-500/50 text-ember-200'
                    : 'border-ink-600 text-ink-100'
            }`}
          >
            {t.message}
          </div>
        ))}
      </div>
    </div>
  )
}

/** A plain link to the world engine's atlas (on the scene's place when there is one): the tabletop never calls it. */
function EngineLink({ base, scene }: { base: string | null; scene: ReturnType<typeof useTableSync>['scene'] }) {
  if (!base) return null
  return (
    <a href={atlasLink(base, scene?.place, scene?.day, scene?.branch)} target="lwe-world" rel="noreferrer"
      className="text-sm text-ember-300 hover:text-ember-200" title="Open the world engine's atlas (on the scene's place)">
      Open in the World atlas <Icon of={ExternalLink} />
    </a>
  )
}

function StatusPill({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="flex items-center gap-1.5 rounded-full bg-ink-800/60 px-2.5 py-0.5 text-xs text-ink-300 ring-1 ring-ink-700">
      <span className={`h-2 w-2 rounded-full ${ok ? 'bg-emerald-400' : 'bg-rose-500 animate-pulse'}`} />
      {label}
    </span>
  )
}

/** Behind the multi-user gateway: the private link that opens this DM's table on the players' screen (no sign-in). */
function ScreenLink({ toast }: { toast: ReturnType<typeof useTableSync>['toast'] }) {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    fetch('/gateway/screen')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setUrl(d?.url ? new URL(d.url, location.href).href : null))
      .catch(() => undefined)
  }, [])
  if (!url) return null
  const copy = (u: string) =>
    navigator.clipboard.writeText(u).then(
      () => toast('Player screen link copied: open it on the table display', 'success'),
      () => void askText({ title: 'Player screen link', body: 'Open it on the table display.', value: u, yes: 'Done', readOnly: true }),
    )
  const rotate = async () => {
    if (!(await ask({ title: 'Make a new player screen link?', body: 'Screens using the old link will stop showing your table.', yes: 'Make a new link' }))) return
    const r = await fetch('/gateway/screen/rotate', { method: 'POST' })
    const d = await r.json()
    const u = new URL(d.url, location.href).href
    setUrl(u)
    copy(u)
  }
  return (
    <span className="flex items-center gap-1">
      <Button variant="subtle" onClick={() => copy(url)} title="Copy the link that shows your table on the players' screen">
        <Icon of={Link} /> Player screen link
      </Button>
      <Button variant="subtle" onClick={rotate} title="Replace the link (old links stop working)" aria-label="Make a new link">
        <Icon of={RotateCw} />
      </Button>
    </span>
  )
}
