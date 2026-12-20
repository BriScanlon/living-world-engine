import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { useTableSync } from '../lib/sync'
import type { MapRoom, TableState } from '../lib/types'
import { Button, Panel } from './ui'

type Sync = ReturnType<typeof useTableSync>

/** The rooms of the map on the table, when it was drawn in Map Studio (a dungeon level): `[]` otherwise. */
export function useRooms(mapId: string | null): MapRoom[] {
  const [rooms, setRooms] = useState<MapRoom[]>([])
  useEffect(() => {
    setRooms([])
    if (!mapId) return
    let live = true
    api.rooms(mapId).then((r) => live && setRooms(r.rooms)).catch(() => undefined)
    return () => {
      live = false
    }
  }, [mapId])
  return rooms
}

/**
 * Rooms drive the fog (#251): reveal or hide a whole room (walls included) in one click, and frame the table on it.
 * Secret rooms are marked; they stay hidden until the DM reveals them.
 */
export function RoomList({ state, sync, rooms, compact = false }: {
  state: TableState
  sync: Pick<Sync, 'send' | 'sendFogOp' | 'patch' | 'fogMeta'>
  rooms: MapRoom[]
  compact?: boolean
}) {
  const fog = (mode: 'reveal' | 'hide', r: MapRoom) => {
    if (!sync.fogMeta.enabled) sync.send({ type: 'fog_enabled', enabled: true })
    sync.sendFogOp({ mode, shape: 'poly', pts: r.pts })
  }
  const frame = (r: MapRoom) => sync.patch('view', { cx: r.centre[0], cy: r.centre[1] })
  if (!state.map) return <p className="text-sm text-slate-500">No map on the table.</p>
  if (!rooms.length) {
    return <p className="text-sm text-slate-500">This map has no rooms to reveal: brush the fog by hand. Maps drawn in Map Studio (dungeon levels) list their rooms here.</p>
  }
  return (
    <ul className={compact ? 'flex flex-wrap gap-1.5' : 'space-y-1.5'}>
      {rooms.map((r, i) => (
        <li key={`${i}-${r.name}`} className={compact
          ? 'flex items-center gap-1 rounded-lg bg-white/5 py-0.5 pr-0.5 pl-2 text-xs ring-1 ring-white/10'
          : 'flex items-center gap-2 text-sm'}>
          <span className={`min-w-0 truncate ${compact ? '' : 'flex-1'} ${r.secret ? 'text-fuchsia-300' : 'text-slate-200'}`}
            title={r.secret ? 'Secret: hidden from the players until you reveal it' : undefined}>
            {r.name}{r.secret ? ' (secret)' : ''}
          </span>
          <Button variant="subtle" className="px-2 py-0.5 text-xs" onClick={() => fog('reveal', r)} title="Clear the fog over this room">Reveal</Button>
          <Button className="px-2 py-0.5 text-xs" onClick={() => fog('hide', r)} title="Fog this room again">Hide</Button>
          <Button className="px-2 py-0.5 text-xs" onClick={() => frame(r)} title="Centre the table on this room">Frame</Button>
        </li>
      ))}
    </ul>
  )
}

export function RoomsPanel({ state, sync }: { state: TableState; sync: Sync }) {
  const rooms = useRooms(state.map?.id ?? null)
  return (
    <Panel title="Rooms">
      <RoomList state={state} sync={sync} rooms={rooms} />
    </Panel>
  )
}
