/** The engine's dialogs (frontend/src/dialogs.tsx), for the tabletop's DM screens (#252): Radix's modal with a focus
 * trap, Escape and a click outside to close. `ask()` replaces `window.confirm`, `askText()` `window.prompt`. */
import * as D from '@radix-ui/react-dialog'
import { useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { Button } from './dm/ui'
import { Icon, X } from './icons'

const overlay = 'fixed inset-0 z-50 bg-black/60'
const panel =
  'fixed left-1/2 top-1/2 z-50 max-h-[92dvh] w-[calc(100%-1.5rem)] max-w-md -translate-x-1/2 -translate-y-1/2 ' +
  'overflow-y-auto rounded-xl border border-ink-700 bg-ink-900 p-4 text-ink-100 shadow-2xl focus:outline-none sm:p-5'

export function Dialog({ open, onClose, title, description, children, footer }: {
  open: boolean
  onClose: () => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
}) {
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <D.Portal>
        <D.Overlay className={overlay} />
        <D.Content className={panel}>
          <div className="flex items-start gap-2">
            <D.Title className="font-display text-lg text-ink-100">{title}</D.Title>
            <D.Close className="tap -mt-1 -mr-1 ml-auto rounded px-1.5 text-ink-400 hover:text-ink-100" aria-label="Close">
              <Icon of={X} className="size-5" />
            </D.Close>
          </div>
          {description ? (
            <D.Description className="mt-1 text-sm text-ink-300">{description}</D.Description>
          ) : (
            <D.Description className="sr-only">{typeof title === 'string' ? title : 'Dialog'}</D.Description>
          )}
          {children && <div className="mt-3">{children}</div>}
          {footer && <div className="mt-4 flex flex-wrap justify-end gap-2">{footer}</div>}
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}

/** Mount a dialog in its own root and resolve with what it gives back. */
function mount<T>(render: (open: boolean, done: (v: T) => void) => ReactNode): Promise<T> {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  return new Promise((resolve) => {
    const done = (v: T) => {
      resolve(v)
      root.render(render(false, () => undefined))
      setTimeout(() => {
        root.unmount()
        host.remove()
      }, 200)
    }
    root.render(render(true, done))
  })
}

/** Ask before doing something: what it is (`title`), what will change (`body`), the button's words (`yes`). */
export function ask({ title, body, yes = 'OK', no = 'Cancel', danger }: {
  title: string
  body?: ReactNode
  yes?: string
  no?: string
  danger?: boolean
}): Promise<boolean> {
  return mount<boolean>((open, done) => (
    <Dialog
      open={open}
      onClose={() => done(false)}
      title={title}
      description={body}
      footer={
        <>
          <Button variant="subtle" onClick={() => done(false)}>{no}</Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={() => done(true)}>{yes}</Button>
        </>
      }
    />
  ))
}

/** Ask for a line of text (a new name; a link to copy by hand). Resolves to the text, or null on Cancel. */
export function askText({ title, body, value = '', yes = 'OK', readOnly }: {
  title: string
  body?: ReactNode
  value?: string
  yes?: string
  readOnly?: boolean
}): Promise<string | null> {
  function TextAsk({ open, done }: { open: boolean; done: (v: string | null) => void }) {
    const [text, setText] = useState(value)
    return (
      <Dialog
        open={open}
        onClose={() => done(null)}
        title={title}
        description={body}
        footer={
          <>
            {!readOnly && <Button variant="subtle" onClick={() => done(null)}>Cancel</Button>}
            <Button variant="primary" onClick={() => done(text)}>{yes}</Button>
          </>
        }
      >
        <form onSubmit={(e) => { e.preventDefault(); done(text) }}>
          <input
            autoFocus
            readOnly={readOnly}
            onFocus={(e) => e.currentTarget.select()}
            className={inputCls}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </form>
      </Dialog>
    )
  }
  return mount<string | null>((open, done) => <TextAsk open={open} done={done} />)
}

export const inputCls =
  'w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-ink-100 placeholder:text-ink-400 ' +
  'focus:border-ember-500 focus:outline-none focus:ring-1 focus:ring-ember-500'
