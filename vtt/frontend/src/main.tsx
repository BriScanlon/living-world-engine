import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { DmPage } from './dm/DmPage'
import { EmbedPage } from './dm/EmbedPage'
import { StudioPage } from './studio/StudioPage'
import { TablePage } from './table/TablePage'
import './index.css'
import './looks.css'
import { applyLook, LOOKS, setLook, type LookId } from './looks'
import { Lantern } from './brand'

// The engine passes its look to the screens it opens (`?look=`, e.g. the Session screen's table): keep it here too.
const asked = new URLSearchParams(location.search).get('look')
if (asked && LOOKS.some((l) => l.id === asked)) setLook(asked as LookId)
else applyLook()

function Home() {
  return (
    <div className="flex min-h-full flex-col items-center justify-center gap-8 bg-ink-950 p-8 text-center">
      <span className="text-7xl text-ember-300"><Lantern /></span>
      <div>
        <h1 className="font-display text-3xl text-ink-100">Living World Engine · Tabletop</h1>
        <p className="mt-2 text-ink-400">Open the table on the players' screen and the DM screen on your own device.</p>
      </div>
      <div className="flex flex-wrap justify-center gap-4">
        <a href="/table" className="rounded-xl bg-ember-500 px-6 py-4 text-left text-ink-950 shadow-lg hover:bg-ember-400">
          <div className="text-lg font-semibold">The table</div>
          <div className="text-sm opacity-80">Full screen, for the players' display</div>
        </a>
        <a href="/dm" className="rounded-xl bg-ink-800 px-6 py-4 text-left ring-1 ring-ink-600 hover:bg-ink-700">
          <div className="text-lg font-semibold text-ink-100">The DM screen</div>
          <div className="text-sm text-ink-400">Maps, fog, tokens and the table's controls</div>
        </a>
      </div>
    </div>
  )
}

const path = window.location.pathname.replace(/\/+$/, '')
const Page = path.startsWith('/table')
  ? TablePage
  : path.startsWith('/dm/embed')
    ? EmbedPage
    : path.startsWith('/dm/studio')
      ? StudioPage
      : path.startsWith('/dm')
        ? DmPage
      : Home

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Page />
  </StrictMode>,
)
