import { useEffect, useState } from "react";
import { api, CatalogueHit, NamedDoc } from "../../api";
import { confirmWrite, Follow, useWritable } from "../cardParts";
import { AT_NOUN, AtKind, NewAtPlace } from "../NewAtPlace";
import { Badge, Button, cx, ErrorBox, inputCls, Spinner } from "../../ui";
import { Icon, Plus } from "../../icons";

export const DRAG_DOC = "application/x-lwe-doc";  // a person, creature or thing dragged from a card onto the map
const CATALOGUE_KIND: Record<AtKind, "monster" | "item"> = { Character: "monster", Monster: "monster", Item: "item" };

/** A list on a place's card (who's here, creatures, things) with its own ＋: someone already in the world moved here,
 * an SRD or homebrew entry, or someone new. */
export function AtPlace({ kind, title, place, rows, branch, day, go, onChanged }: {
  kind: AtKind; title: string; place: { id: string; name: string };
  rows: { id: string; name: string; note: string; here?: boolean }[];
  branch: string; day: number | null; go: (id: string) => void; onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const writable = useWritable();
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center justify-between gap-2">
        <div className="text-xs font-medium uppercase tracking-wide text-ink-400">{title}</div>
        {!open && writable && (
          <button type="button" className="rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800"
            title={`Put a ${AT_NOUN[kind]} in ${place.name}`} onClick={() => setOpen(true)}><Icon of={Plus} /> Add</button>
        )}
      </div>
      {!!rows.length && (
        <ul className="space-y-1 text-sm text-ink-200">
          {rows.map((r) => (
            <li key={r.id} className={cx(r.here === false ? "opacity-70" : "", writable && "cursor-grab")} draggable={writable}
              title={writable ? "Drag onto a place on the map to move them there" : undefined}
              onDragStart={(e) => { e.dataTransfer.setData(DRAG_DOC, JSON.stringify({ id: r.id, name: r.name })); e.dataTransfer.effectAllowed = "move"; }}>
              <Follow id={r.id} name={r.name} go={go} /> <span className="text-ink-400">{r.note}</span>
            </li>
          ))}
        </ul>
      )}
      {!rows.length && !open && <p className="text-xs text-ink-500">None yet.</p>}
      {open && (
        <LinkOrCreate kind={kind} place={place} here={new Set(rows.filter((r) => r.here !== false).map((r) => r.id))}
          branch={branch} day={day} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onChanged(); }} />
      )}
    </div>
  );
}

/** One box: type a name; pick someone already in the world (moved here from the day shown), an SRD or homebrew
 * entry, or make someone new. */
function LinkOrCreate({ kind, place, here, branch, day, onClose, onDone }: {
  kind: AtKind; place: { id: string; name: string }; here: Set<string>; branch: string; day: number | null;
  onClose: () => void; onDone: () => void;
}) {
  const [q, setQ] = useState("");
  const [names, setNames] = useState<NamedDoc[] | null>(null);
  const [hits, setHits] = useState<CatalogueHit[]>([]);
  const [making, setMaking] = useState<{ srd: CatalogueHit | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.names([kind], branch, day).then(setNames).catch((e) => setErr((e as Error).message)); }, [kind, branch, day]);
  useEffect(() => {
    if (kind === "Character") return;  // people are made by hand; a stat block can be set on their card
    let live = true;
    const t = setTimeout(() => {
      api.catalogue(q, CATALOGUE_KIND[kind]).then((h) => live && setHits(h)).catch(() => undefined);
    }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [q, kind]);
  const needle = q.trim().toLowerCase();
  const found = (names ?? []).filter((n) => !here.has(n.id) && (!needle || n.name.toLowerCase().includes(needle))).slice(0, 8);
  const moveHere = async (n: NamedDoc) => {
    if (!(await confirmWrite(`Moving ${n.name}`))) return;
    setBusy(true); setErr(null);
    try {
      await api.editDoc(n.id, { changes: { location: place.id }, branch, day });
      onDone();
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  if (making) {
    return <NewAtPlace kind={kind} place={place} name={making.srd?.name ?? q.trim()} srd={making.srd} branch={branch} day={day}
      onBack={() => setMaking(null)} onDone={onDone} />;
  }
  const row = "flex w-full items-baseline justify-between gap-2 rounded px-2 py-1 text-left text-sm hover:bg-ink-800 disabled:opacity-50";
  return (
    <div className="mt-1 rounded-lg border border-ink-700 bg-ink-950/50 p-2">
      <input className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} autoFocus
        placeholder={kind === "Character" ? "A name: someone in the world, or someone new" : kind === "Monster"
          ? "Goblin, wolf, your own creature…" : "A sword, a letter, a magic item…"}
        onKeyDown={(e) => { if (e.key === "Escape") onClose(); }} />
      <div className="mt-1 max-h-64 overflow-y-auto">
        {!!found.length && <div className="px-2 pt-1 text-[11px] uppercase tracking-wide text-ink-500">In the world: move here</div>}
        {found.map((n) => (
          <button key={n.id} type="button" className={row} disabled={busy} onClick={() => moveHere(n)}>
            <span className="text-ink-100">{n.name}{n.kind ? <span className="text-ink-400"> · {n.kind}</span> : null}</span>
            <span className="shrink-0 text-xs text-ink-500">{n.at ? `now at ${n.at}` : "nowhere yet"}</span>
          </button>
        ))}
        {!!hits.length && <div className="px-2 pt-1 text-[11px] uppercase tracking-wide text-ink-500">{kind === "Monster" ? "Bestiary" : "Catalogue"}: new here</div>}
        {hits.slice(0, 8).map((h) => (
          <button key={h.id} type="button" className={row} disabled={busy} onClick={() => setMaking({ srd: h })}>
            <span className="text-ink-100">{h.name} <span className="text-ink-400">{h.detail}</span></span>
            {h.homebrew && <Badge tone="violet">homebrew</Badge>}
          </button>
        ))}
        <button type="button" className={cx(row, "text-ember-300")} disabled={busy} onClick={() => setMaking({ srd: null })}>
          <Icon of={Plus} /> {q.trim() ? `New ${AT_NOUN[kind]} “${q.trim()}”` : `A new ${AT_NOUN[kind]}`}
        </button>
      </div>
      <ErrorBox error={err} />
      <div className="mt-1 flex items-center gap-2">
        <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
        {(busy || names === null) && <Spinner />}
        <span className="text-[11px] text-ink-500">From day {day ?? "now"}.</span>
      </div>
    </div>
  );
}

/** The short form for someone or something new at a place. */

/** A stat block from the SRD or the homebrew, for the edit sheet. */
export function CataloguePicker({ value, kind, onChange }: { value: string; kind: "monster" | "item"; onChange: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [hits, setHits] = useState<CatalogueHit[]>([]);
  useEffect(() => {
    if (!open) return;
    let live = true;
    const t = setTimeout(() => { api.catalogue(q, kind).then((h) => live && setHits(h)).catch(() => undefined); }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [q, kind, open]);
  return (
    <div className="relative">
      <input className={inputCls} value={open ? q : value} placeholder="—"
        onFocus={() => { setQ(""); setOpen(true); }} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={(e) => setQ(e.target.value)} />
      {open && (
        <div className="absolute inset-x-0 top-full z-10 mt-1 max-h-56 overflow-y-auto rounded-lg border border-ink-600 bg-ink-900 shadow-xl">
          <button type="button" className="block w-full px-2 py-1 text-left text-sm text-ink-400 hover:bg-ink-800"
            onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(""); setOpen(false); }}>— none</button>
          {hits.map((h) => (
            <button key={h.id} type="button" className="block w-full px-2 py-1 text-left text-sm text-ink-100 hover:bg-ink-800"
              onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(h.id); setOpen(false); }}>
              {h.name} <span className="text-ink-400">{h.detail}{h.homebrew ? " · homebrew" : ""}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
