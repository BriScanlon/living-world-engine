import { useEffect, useRef } from 'react'
import { useNaturalSize } from '../lib/mapView'
import { useTableSync } from '../lib/sync'
import { FogEditor } from './FogEditor'
import { RoomList, useRooms } from './Rooms'

/**
 * /dm/embed — the table alone, for the engine's Session screen to show in its middle (#245): the live mirror with fog
 * brush, tokens and pan (FogEditor), plus Blackout / Between scenes and, on a Map Studio map, its rooms to reveal and
 * frame (#251). Same DM socket as /dm; the players' screen port never serves it.
 */
export function EmbedPage() {
  const sync = useTableSync('dm')
  const [natural, onNatural] = useNaturalSize(sync.state?.map ?? null)
  const { state, connected, toasts } = sync
  const rooms = useRooms(state?.map?.id ?? null)

  useEffect(() => {
    document.title = 'Table · Local-AI VTT'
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
    return <div className="flex h-full min-h-40 items-center justify-center bg-[#0b0d12] text-sm text-slate-500">Connecting to the tabletop…</div>
  }
  const blackout = !!state.display.blackout
  const between = blackout && !!state.display.card
  const online = state.clients.table
  return (
    <div ref={root} className="bg-[#0b0d12] text-slate-200">
      <div className="flex flex-wrap items-center gap-2 px-2 pt-2 text-xs">
        <span className="flex items-center gap-1.5 rounded-full bg-white/5 px-2.5 py-1 text-slate-300 ring-1 ring-white/10">
          <span className={`h-2 w-2 rounded-full ${connected && online ? 'bg-emerald-400' : 'bg-red-500'}`} />
          {!connected ? 'Reconnecting…' : online ? `Players' screen on (${online})` : "Players' screen not open"}
        </span>
        {state.map && <span className="truncate text-slate-400">{state.map.title}</span>}
        <button
          type="button"
          aria-pressed={between}
          onClick={() => sync.patch('display', between ? { blackout: false } : { blackout: true, card: 'Between scenes' })}
          title="Black out the players' screen with “Between scenes” on it, or show the table again"
          className={`ml-auto min-h-9 rounded-lg px-3 text-sm font-semibold ring-1 ${
            between ? 'bg-amber-600 text-white ring-amber-400' : 'bg-amber-950/60 text-amber-200 ring-amber-500/40 hover:bg-amber-900/60'
          }`}
        >
          {between ? 'Between scenes: show again' : 'Between scenes'}
        </button>
        <button
          type="button"
          aria-pressed={blackout && !between}
          onClick={() => sync.patch('display', blackout && !between ? { blackout: false } : { blackout: true, card: '' })}
          title="Turn the players' screen black, or back on"
          className={`min-h-9 rounded-lg px-3 text-sm font-semibold ring-1 ${
            blackout && !between ? 'bg-red-600 text-white ring-red-400' : 'bg-red-950/60 text-red-200 ring-red-500/40 hover:bg-red-900/60'
          }`}
        >
          {blackout && !between ? 'Blacked out: show again' : 'Blackout'}
        </button>
      </div>
      {rooms.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 px-2 pt-2">
          <span className="text-xs text-slate-400">Rooms:</span>
          <RoomList state={state} sync={sync} rooms={rooms} compact />
        </div>
      )}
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
          <div key={t.id} className="rounded-lg bg-slate-800 px-3 py-2 text-sm text-slate-200 shadow-xl ring-1 ring-white/10">
            {t.message}
          </div>
        ))}
      </div>
    </div>
  )
}
