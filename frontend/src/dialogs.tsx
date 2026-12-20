/** One kind of dialog, confirm and toast for the whole app (#244). `Dialog` is Radix's: a modal with a focus trap,
 * Escape and a click outside to close, the page behind made inert for screen readers. `ask()` replaces
 * `window.confirm` (it says what will change and resolves true/false); `toast()` replaces `alert` and quiet
 * notices, optionally with an Undo. Mount `<Toaster />` once (App). Overlays share one layer: `z-50`. */
import * as D from "@radix-ui/react-dialog";
import { ReactNode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, cx } from "./ui";
import { Icon, X } from "./icons";

const overlay = "fixed inset-0 z-50 bg-black/60";
const panel = "fixed left-1/2 z-50 max-h-[92dvh] w-[calc(100%-1.5rem)] -translate-x-1/2 "
  + "overflow-y-auto rounded-xl border border-ink-700 bg-ink-900 p-4 shadow-2xl focus:outline-none sm:p-5";

export function Dialog({ open, onClose, title, description, children, footer, className, top }: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  /** a line under the title; screen readers read it when the dialog opens */
  description?: ReactNode;
  children?: ReactNode;
  /** buttons along the bottom */
  footer?: ReactNode;
  /** width etc.: `max-w-md` unless given */
  className?: string;
  /** sit near the top (a palette or quick note) instead of the middle */
  top?: boolean;
}) {
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <D.Portal>
        <D.Overlay className={overlay} />
        <D.Content className={cx(panel, top ? "top-[10vh]" : "top-1/2 -translate-y-1/2", className ?? "max-w-md")}
>
          <div className="flex items-start gap-2">
            <D.Title className="font-display text-lg text-ink-100">{title}</D.Title>
            <D.Close className="tap -mr-1 -mt-1 ml-auto rounded px-1.5 text-ink-400 hover:text-ink-100" aria-label="Close">
              <Icon of={X} className="size-5" />
            </D.Close>
          </div>
          {description
            ? <D.Description className="mt-1 text-sm text-ink-300">{description}</D.Description>
            : <D.Description className="sr-only">{typeof title === "string" ? title : "Dialog"}</D.Description>}
          {children && <div className="mt-3">{children}</div>}
          {footer && <div className="mt-4 flex flex-wrap justify-end gap-2">{footer}</div>}
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

/** Ask before doing something: what it is (`title`, e.g. "Discard this forecast?"), what will change (`body`), the
 * button's words (`yes`, e.g. "Discard"). Resolves true when they say yes; Escape or Cancel is false. */
export function ask({ title, body, yes = "OK", no = "Cancel", danger }: {
  title: string; body?: ReactNode; yes?: string; no?: string; danger?: boolean;
}): Promise<boolean> {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  return new Promise((resolve) => {
    const done = (v: boolean) => {
      resolve(v);
      root.render(<Ask open={false} />);
      setTimeout(() => { root.unmount(); host.remove(); }, 200);
    };
    function Ask({ open }: { open: boolean }) {
      return (
        <Dialog open={open} onClose={() => done(false)} title={title} description={body}
          footer={<>
            <Button variant="ghost" onClick={() => done(false)}>{no}</Button>
            <Button variant={danger ? "danger" : "primary"} onClick={() => done(true)}>{yes}</Button>
          </>} />
      );
    }
    root.render(<Ask open />);
  });
}

type Toast = { id: number; text: ReactNode; tone: "info" | "error"; undo?: () => unknown; until: number };
let toasts: Toast[] = [];
let next = 1;
const listeners = new Set<(t: Toast[]) => void>();
const publish = () => listeners.forEach((l) => l(toasts));

/** A short notice in the corner. `undo` adds an Undo button (it closes the toast and runs it); errors stay longer. */
export function toast(text: ReactNode, opts: { undo?: () => unknown; tone?: "info" | "error"; seconds?: number } = {}) {
  const tone = opts.tone ?? "info";
  const seconds = opts.seconds ?? (tone === "error" ? 10 : opts.undo ? 8 : 4);
  const t: Toast = { id: next++, text, tone, undo: opts.undo, until: Date.now() + seconds * 1000 };
  toasts = [...toasts, t].slice(-4);
  publish();
  setTimeout(() => dismiss(t.id), seconds * 1000);
  return t.id;
}

export function dismiss(id: number) {
  if (!toasts.some((t) => t.id === id)) return;
  toasts = toasts.filter((t) => t.id !== id);
  publish();
}

export function Toaster() {
  const [list, setList] = useState<Toast[]>(toasts);
  useEffect(() => { listeners.add(setList); return () => void listeners.delete(setList); }, []);
  return (
    <div aria-live="polite" role="status"
      className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--tabbar)+0.75rem)] z-[60] flex flex-col items-center gap-2 px-3 md:items-end md:px-4">
      {list.map((t) => (
        <div key={t.id} className={cx(
          "pointer-events-auto flex max-w-md items-center gap-3 rounded-lg border px-3 py-2 text-sm shadow-xl",
          t.tone === "error" ? "border-rose-500/50 bg-ink-900 text-rose-200" : "border-ink-600 bg-ink-900 text-ink-100")}>
          <span className="min-w-0 flex-1">{t.text}</span>
          {t.undo && <button type="button" className="tap shrink-0 font-semibold text-ember-300 hover:text-ember-200"
            onClick={() => { dismiss(t.id); void t.undo?.(); }}>Undo</button>}
          <button type="button" aria-label="Close" className="tap shrink-0 text-ink-400 hover:text-ink-100" onClick={() => dismiss(t.id)}>
            <Icon of={X} />
          </button>
        </div>
      ))}
    </div>
  );
}
