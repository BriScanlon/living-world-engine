// Pieces the World's cards share with views outside Atlas.tsx (the motives editor, the codex): asking before a
// write to the past, a searchable picker of the world's things, and a name that opens its own card.
import { createContext, useContext, useState } from "react";
import { NamedDoc } from "../api";
import { inputCls } from "../ui";
import { format } from "../route";

/** Whether a change may go ahead: asks first when the day slider isn't on today, since the change then rewrites
 * the world from that past day on. Set by the (one) Atlas on every render (``setConfirmWrite``); a view without the
 * slider (the codex) always writes on the latest day, so the default lets it through. */
let check: (what: string) => boolean | Promise<boolean> = () => true;
export const confirmWrite = async (what: string): Promise<boolean> => check(what);
export function setConfirmWrite(fn: (what: string) => boolean | Promise<boolean>) { check = fn; }

/** Whether the open world can be changed by you (false: a demo or a world shared read-only). Cards hide their
 * add, edit, move and end controls when it can't, instead of letting the server refuse the write afterwards. */
export const Writable = createContext(true);
export const useWritable = () => useContext(Writable);
/** Fired on window to open the world's calendar dialog (App owns it): from the atlas's day slider. */
export const CALENDAR_EVENT = "lwe:calendar";

/** A searchable choice among the world's things (``choices`` from ``api.names``); "" is none. ``create``: offer
 * "＋ New <label> “typed name”", which makes one (``make`` resolves to it, or null if cancelled) and picks it. */
export function RefPicker({ value, choices, onChange, placeholder = "—", create }: {
  value: string; choices: NamedDoc[]; onChange: (id: string) => void; placeholder?: string;
  create?: { label: string; make: (name: string) => Promise<NamedDoc | null> };
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [made, setMade] = useState<NamedDoc[]>([]);  // made here, before the caller's list catches up
  const all = [...choices, ...made.filter((m) => !choices.some((c) => c.id === m.id))];
  const cur = all.find((c) => c.id === value);
  const needle = q.trim().toLowerCase();
  // the exact name first, then names starting with what's typed, then the rest: "Tortor" was listed below eight
  // "Outskirts of Tortor" spots, out of sight under the list's fold
  const rank = (c: NamedDoc) => { const n = c.name.toLowerCase(); return n === needle ? 0 : n.startsWith(needle) ? 1 : 2; };
  const list = all.filter((c) => !needle || c.name.toLowerCase().includes(needle))
    .map((c, i) => [c, i] as const)
    .sort(([a, i], [b, j]) => (needle ? rank(a) - rank(b) : 0) || i - j)
    .map(([c]) => c).slice(0, 30);
  const exact = all.some((c) => c.name.toLowerCase() === needle);
  const makeOne = async () => {
    setOpen(false);
    const doc = await create!.make(q.trim());
    if (doc) { setMade((m) => [...m, doc]); onChange(doc.id); }
  };
  return (
    <div className="relative">
      <input className={inputCls} value={open ? q : cur?.name ?? value} placeholder={placeholder}
        onFocus={() => { setQ(""); setOpen(true); }} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={(e) => setQ(e.target.value)} />
      {open && (
        <div className="absolute inset-x-0 top-full z-10 mt-1 max-h-56 overflow-y-auto rounded-lg border border-ink-600 bg-ink-900 shadow-xl">
          <button type="button" className="block w-full px-2 py-1 text-left text-sm text-ink-400 hover:bg-ink-800"
            onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(""); setOpen(false); }}>— none</button>
          {list.map((c) => (
            <button key={c.id} type="button" className="block w-full px-2 py-1 text-left text-sm text-ink-100 hover:bg-ink-800"
              onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(c.id); setOpen(false); }}>
              {c.name}{c.kind ? <span className="text-ink-400"> ({c.kind})</span> : null}
            </button>
          ))}
          {!list.length && !create && <div className="px-2 py-1 text-sm text-ink-500">Nothing called that</div>}
          {create && !exact && (
            <button type="button" className="block w-full border-t border-ink-800 px-2 py-1 text-left text-sm text-ember-300 hover:bg-ink-800"
              onMouseDown={(e) => e.preventDefault()} onClick={makeOne}>
              ＋ New {create.label}{q.trim() ? ` “${q.trim()}”` : "…"}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** A name in a card that opens its own card. */
export function Follow({ id, name, go }: { id: string; name: string; go: (id: string) => void }) {
  return <button type="button" className="text-left text-ember-300 hover:underline" onClick={() => go(id)}>{name}</button>;
}

/** A name outside the atlas (briefing, coming up, assistant, history, session) that opens its card on the card's own
 * page (no globe to load; it has "Show on the map"), or with ``map`` on the World page: a plain link, so Back returns
 * and a middle-click opens a new tab. ``forecast``: the branch to open it on (canon when missing); ``day``: the card
 * as of that day (the branch's latest when missing). No ``id``: just the name. */
export function CardLink({ id, name, forecast, day, className, map }: {
  id?: string | null; name: string; forecast?: string | null; day?: number | null; className?: string; map?: boolean;
}) {
  if (!id) return <span className={className}>{name}</span>;
  const on = { forecast: forecast && forecast !== "main" ? forecast : undefined, day: day ?? undefined };
  const href = format(map ? { page: "world", place: id, ...on } : { page: "card", id, ...on });
  return (
    <a href={href} title={map ? `Open ${name} on the map` : `Open ${name}'s card`}
      className={`underline decoration-dotted decoration-ink-500 underline-offset-2 hover:text-ember-300 hover:decoration-ember-400 ${className ?? ""}`}>
      {name}
    </a>
  );
}
