/** Map Studio in the browser (#86): `/dm/studio` lists the maps, `/dm/studio/<id>` edits one. DM-only, like `/dm`
 * (the gateway's screen listener redirects every `/dm/...` page to the table). */
import { useEffect, useState } from 'react'
import { Lantern } from '../brand'
import { ask, askText } from '../dialogs'
import { Button } from '../dm/ui'
import { ArrowLeft, Icon, Plus, Trash2 } from '../icons'
import { studioApi, type StudioRow } from '../lib/studio'
import { Editor } from './Editor'

export function StudioPage() {
  const id = location.pathname.replace(/\/+$/, '').split('/')[3]
  return id ? <Editor id={id} /> : <StudioList />
}

function StudioList() {
  const [rows, setRows] = useState<StudioRow[] | null>(null)
  const [error, setError] = useState('')
  const load = () => studioApi.list().then(setRows, (e: Error) => setError(e.message))
  useEffect(() => { load() }, [])

  const make = async () => {
    const title = await askText({ title: 'New Studio map', body: 'What is it? You can change this later.', value: 'Untitled map', yes: 'Make it' })
    if (!title?.trim()) return
    try {
      const row = await studioApi.create({ title: title.trim().slice(0, 80), squares_w: 28, squares_h: 28, base: 'grass', layers: [] })
      location.href = `/dm/studio/${row.id}`
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const remove = async (row: StudioRow) => {
    if (!(await ask({ title: `Delete ${row.title}?`, body: 'The map\'s document goes. A copy already saved to the library stays there.', yes: 'Delete', danger: true }))) return
    await studioApi.remove(row.id).catch((e: Error) => setError(e.message))
    load()
  }

  return (
    <div className="min-h-full bg-ink-950 text-ink-100">
      <header className="flex items-center gap-3 border-b border-ink-800 px-4 py-3">
        <span className="text-xl text-ember-300"><Lantern /></span>
        <a href="/dm" className="inline-flex items-center gap-1 text-sm text-ink-300 hover:text-ink-100"><Icon of={ArrowLeft} /> DM screen</a>
        <h1 className="font-display text-xl">Map Studio</h1>
        <Button variant="primary" className="ml-auto" onClick={make}><Icon of={Plus} /> New map</Button>
      </header>
      <main className="mx-auto max-w-6xl p-4">
        {error && <p className="mb-3 rounded-lg bg-rose-500/10 px-3 py-2 text-sm text-rose-300">{error}</p>}
        {rows === null ? (
          <p className="text-ink-400">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="text-ink-400">No Studio maps yet. Make one, or draw a dungeon in the World atlas: its levels arrive here.</p>
        ) : (
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(14rem,1fr))] gap-4">
            {rows.map((r) => (
              <li key={r.id} className="overflow-hidden rounded-xl bg-ink-900 ring-1 ring-ink-800">
                <a href={`/dm/studio/${r.id}`} className="block">
                  <img src={studioApi.preview(r.id, 448, r.updated_at)} alt="" loading="lazy"
                    className="aspect-square w-full bg-ink-800 object-cover" />
                </a>
                <div className="flex items-center gap-2 p-2">
                  <a href={`/dm/studio/${r.id}`} className="min-w-0 flex-1 truncate text-sm hover:text-ember-200">{r.title}</a>
                  <Button aria-label={`Delete ${r.title}`} title="Delete" onClick={() => remove(r)}><Icon of={Trash2} /></Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  )
}
