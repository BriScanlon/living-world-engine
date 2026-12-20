import { useEffect, useRef } from 'react'
import { useNaturalSize } from '../lib/mapView'
import { useTableSync } from '../lib/sync'
import { FogEditor } from './FogEditor'

/**
 * /dm/embed — the table alone, for the engine's Session screen to show in its middle (#245): the live mirror with fog
 * brush, tokens and pan (FogEditor), plus Blackout. Same DM socket as /dm; the players' screen port never serves it.
 */
export function EmbedPage() {
  const sync = useTableSync('dm')
  const [natural, onNatural] = useNaturalSize(sync.state?.map ?? null)
  const { state, connected, toasts } = sync

  useEffect(() => {
    document.title = 'Table · Living World Engine · Tabletop'
  }, [])

  // tell the page showing this how tall it is, so it needn't scroll inside a fixed box (only a height is sent)
  const root = useRef<HTMLDivElement>(null)
  const hasState = !!state
  useEffect(() => {
    const el = root.current
    if (!el || window.parent === window) return
    const say = () => window.parent.postMessage({ lweTableHeight: Math.ceil(el.getBoundingClientRect().height) }, '*')
    const ro = new ResizeObserver(say)
    ro.observe(el)
    say()
    return () => ro.disconnect()
  }, [hasState])

  if (!state) {
    return <div className="flex h-full min-h-40 items-center justify-center bg-ink-950 text-sm text-ink-400">Connecting to the tabletop…</div>
  }
  const blackout = !!state.display.blackout
  const online = state.clients.table
  return (
    <div ref={root} className="bg-ink-950 text-ink-200">
      <div className="flex flex-wrap items-center gap-2 px-2 pt-2 text-xs">
        <span className="flex items-center gap-1.5 rounded-full bg-ink-800/60 px-2.5 py-1 text-ink-300 ring-1 ring-ink-700">
          <span className={`h-2 w-2 rounded-full ${connected && online ? 'bg-emerald-400' : 'bg-rose-500'}`} />
          {!connected ? 'Reconnecting…' : online ? `Players' screen on (${online})` : "Players' screen not open"}
        </span>
        {state.map && <span className="truncate text-ink-400">{state.map.title}</span>}
        <button
          type="button"
          aria-pressed={blackout}
          onClick={() => sync.patch('display', { blackout: !blackout })}
          title="Turn the players' screen black, or back on"
          className={`ml-auto min-h-9 rounded-lg px-3 text-sm font-semibold ring-1 ${
            blackout ? 'bg-red-600 text-white ring-red-400' : 'bg-red-950/60 text-red-200 ring-red-500/40 hover:bg-red-900/60'
          }`}
        >
          {blackout ? 'Blacked out: show again' : 'Blackout'}
        </button>
      </div>
      <div className="p-2">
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
      </div>
      <div className="fixed right-2 bottom-2 z-50 flex w-72 flex-col gap-2">
        {toasts.map((t) => (
          <div key={t.id} className="rounded-lg bg-ink-800 px-3 py-2 text-sm text-ink-200 shadow-xl ring-1 ring-ink-700">
            {t.message}
          </div>
        ))}
      </div>
    </div>
  )
}
