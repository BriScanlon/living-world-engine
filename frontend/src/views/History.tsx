import { useCallback, useEffect, useState } from "react";
import { api, CanonUndo, Commit } from "../api";
import { Button, Card, ErrorBox, Spinner } from "../ui";
import { CardLink } from "./cardParts";

/** Plain words for a save's message: its tag ([dm], [merge], [vtt]…) as who or what made it. */
const TAGS: Record<string, string> = {
  dm: "You", merge: "Merged forecast", forecast: "Forecast", vtt: "Tabletop", atlas: "Atlas", party: "Party knowledge",
  setup: "New world", ingest: "Ingested notes", schema: "System", seed: "Demo world", homebrew: "Homebrew",
};

function describe(message: string) {
  const m = message.match(/^\[([a-z-]+)\]\s*(.*)$/i);
  return m ? { who: TAGS[m[1].toLowerCase()] ?? m[1], what: m[2] } : { who: "", what: message };
}

/** Canon's history: every save to canon, newest first, and Undo to here (canon put back as it was after that save,
 * as one new save, so an undo can itself be undone). */
export default function History({ onChanged }: { onChanged: () => void }) {
  const [log, setLog] = useState<Commit[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<CanonUndo | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [system, setSystem] = useState(false); // the schema saves made at every start-up

  const load = useCallback(() => {
    api.log("main", 150).then(setLog).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const ask = async (c: Commit) => {
    setBusy(c.commit); setError(null); setNotice(null);
    try { setPreview(await api.undoCanon(c.commit, true)); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(null); }
  };
  const undo = async () => {
    if (!preview) return;
    setBusy("undo"); setError(null);
    try {
      const r = await api.undoCanon(preview.commit, false);
      setNotice(r.restored ? `Canon is back as it was after “${describe(r.message).what}”. Undo that too from the top of the list.`
        : "Nothing to undo: canon already matches that save.");
      setPreview(null);
      load();
      onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(null); }
  };

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <Card title="Canon history" subtitle="Every save to canon, newest first. Undo to here puts canon back as it was after that save; the undo is a save of its own, so it can be undone too.">
        <ErrorBox error={error} />
        {notice && <div className="mb-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-200">{notice}</div>}
        <label className="mb-2 flex items-center gap-1.5 text-xs text-ink-400">
          <input type="checkbox" className="accent-amber-500" checked={system} onChange={(e) => setSystem(e.target.checked)} />
          Show system saves (the engine's own, at every start-up)
        </label>
        {!log ? <Spinner /> : (
          <ol className="divide-y divide-ink-800">
            {log.map((c, i) => {
              if (!system && i > 0 && /^\[schema\]/i.test(c.message)) return null;
              const d = describe(c.message);
              return (
                <li key={c.commit} className="flex items-start gap-3 py-2">
                  <div className="min-w-0 flex-1">
                    <div className="text-sm text-ink-100">{d.what || c.message}</div>
                    <div className="text-xs text-ink-400">
                      {d.who && <>{d.who} · </>}{new Date(c.timestamp * 1000).toLocaleString()}
                      {i === 0 && <> · <span className="text-ember-300">now</span></>}
                    </div>
                  </div>
                  {i > 0 && (
                    <Button variant="ghost" className="shrink-0 px-2 py-1 text-xs" disabled={!!busy} onClick={() => ask(c)}
                      title="See what would change back, then confirm">
                      {busy === c.commit ? <Spinner /> : "Undo to here…"}
                    </Button>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </Card>

      <div>
        {preview ? (
          <Card title="Undo to here?" subtitle={`Canon goes back to how it was after: ${describe(preview.message).what}`}>
            <p className="text-sm text-ink-300">
              This takes back {preview.undoes.length === 1 ? "1 later save" : `${preview.undoes.length} later saves`} and
              changes {preview.documents === 1 ? "1 thing" : `${preview.documents} things`} back:
            </p>
            {preview.names.length > 0 && (
              <ul className="mt-2 max-h-48 list-disc overflow-y-auto pl-5 text-sm text-ink-200">
                {preview.names.map((n) => <li key={n}><CardLink id={preview.docs?.find((d) => d.name === n)?.id} name={n} /></li>)}
                {preview.documents > preview.names.length && <li className="text-ink-400">and {preview.documents - preview.names.length} more</li>}
              </ul>
            )}
            <details className="mt-3 text-xs text-ink-400">
              <summary className="cursor-pointer">The saves it takes back</summary>
              <ul className="mt-1 space-y-0.5">{preview.undoes.map((m, i) => <li key={i}>{describe(m).what || m}</li>)}</ul>
            </details>
            <p className="mt-3 text-xs text-ink-400">Forecasts already made are not changed. The undo is a new save, so you can undo it from this list.</p>
            <div className="mt-3 flex gap-2">
              <Button variant="danger" disabled={busy === "undo" || preview.documents === 0} onClick={undo}>
                {busy === "undo" ? <Spinner /> : "Undo to here"}
              </Button>
              <Button variant="ghost" onClick={() => setPreview(null)}>Cancel</Button>
            </div>
          </Card>
        ) : (
          <Card title="Undo">
            <p className="text-sm text-ink-300">Pick a save in the list to see what undoing back to it would change. Nothing changes until you confirm.</p>
          </Card>
        )}
      </div>
    </div>
  );
}
