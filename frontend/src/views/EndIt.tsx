// End something from the day shown: a death, a departure, a faction disbanded, a place destroyed, a thing lost.
import { useState } from "react";
import { api, PlaceDetail } from "../api";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { confirmWrite } from "./cardParts";

const WORDS: Record<string, { label: string; hint: string }> = {
  died: { label: "Dies", hint: "their ties, motives and goals end; others remember them" },
  left: { label: "Leaves for good", hint: "out of the story: gone from where they were" },
  vanished: { label: "Vanishes", hint: "nobody knows where" },
  disbanded: { label: "Disbands", hint: "members lose the faction; what it held is no longer held" },
  destroyed: { label: "Destroyed", hint: "places inside it go too; people and things there move out" },
  abandoned: { label: "Abandoned", hint: "places inside it go too; people and things there move out" },
  slain: { label: "Slain", hint: "gone from where it was" },
  gone: { label: "Moves on", hint: "gone from where it was" },
  lost: { label: "Lost", hint: "nobody has it any more" },
};
const PAST: Record<string, string> = {
  died: "died", left: "left for good", vanished: "vanished", disbanded: "disbanded", destroyed: "was destroyed",
  abandoned: "was abandoned", slain: "was slain", gone: "moved on", lost: "was lost",
};

export type Ended = { text: string; commit: string | null; branch: string };

export default function EndIt({ detail, branch, day, onCancel, onEnded }: {
  detail: PlaceDetail; branch: string; day: number | null; onCancel: () => void; onEnded: (e: Ended) => void;
}) {
  const ways = detail.endings ?? [];
  const [how, setHow] = useState(ways[0] ?? "");
  const [note, setNote] = useState("");
  const [record, setRecord] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const go = async () => {
    if (!(await confirmWrite(`Ending ${detail.name}`))) return;
    setBusy(true); setErr(null);
    try {
      const r = await api.endDoc({ id: detail.id, how, note: note.trim() || null, record, branch, day });
      onEnded({ text: `${detail.name} ${PAST[how] ?? how} on day ${r.day}.`, commit: r.commit, branch });
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  return (
    <div className="mb-3 space-y-2 rounded-lg border border-rose-500/40 bg-rose-500/5 p-2.5">
      <div className="text-xs font-medium uppercase tracking-wide text-rose-300">End {detail.name}</div>
      <div className="flex flex-wrap gap-1">
        {ways.map((w) => (
          <button key={w} type="button" onClick={() => setHow(w)}
            className={cx("rounded-md px-2.5 py-1 text-xs font-medium ring-1",
              how === w ? "bg-rose-500/80 text-white ring-rose-400" : "text-ink-300 ring-ink-700 hover:text-ink-100")}>
            {WORDS[w]?.label ?? w}
          </button>
        ))}
      </div>
      {WORDS[how] && <p className="text-xs text-ink-400">From day {day ?? "now"}: {WORDS[how].hint}. Earlier days keep them as they were.</p>}
      <Field label="How (optional)">
        <input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} maxLength={300}
          placeholder={how === "died" ? "Knifed on the docks." : ""} />
      </Field>
      <label className="flex items-center gap-2 text-xs text-ink-300">
        <input type="checkbox" className="accent-amber-500" checked={record} onChange={(e) => setRecord(e.target.checked)} />
        Record it as an event on the day (it shows in histories; forecasts and rumours can use it)
      </label>
      <ErrorBox error={err} />
      <div className="flex items-center gap-2">
        <Button variant="danger" onClick={go} disabled={busy || !how}>{WORDS[how]?.label ?? "End it"}</Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
    </div>
  );
}
