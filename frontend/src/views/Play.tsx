import { useCallback, useState } from "react";
import { Branch, Health } from "../api";
import { navigate } from "../route";
import { Badge, Button, Card, cx, Spinner } from "../ui";
import Briefing from "./Briefing";
import ComingUp from "./ComingUp";
import Forecaster from "./Forecaster";
import { Icon, MapIcon, Plus } from "../icons";

/** The session loop on one screen: your forecasts, then Forecast → Briefing → Merge for the one open. */
export default function Play({ branches, health, forecast, onChanged, writable = false }: {
  branches: Branch[];
  health: Health | null;
  /** the forecast open (its branch name), "new" for a new one, or none: the newest */
  forecast?: string;
  onChanged: () => void;
  /** the open world may be written (the Coming up list's buttons) */
  writable?: boolean;
}) {
  const forecasts = branches.filter((b) => b.is_forecast)
    .sort((a, b) => (b.run?.created_at ?? "").localeCompare(a.run?.created_at ?? ""));
  const isRunning = (b: Branch) => b.live?.status === "running" || b.live?.status === "queued";
  // a forecast just merged (and closed): shown as done until another is opened
  const [done, setDone] = useState<{ branch: string; label: string; text: string } | null>(null);
  const finished = done && forecast === done.branch ? done : null;
  const making = !finished && (forecast === "new" || !forecasts.length);
  const open = making ? null : forecasts.find((b) => b.name === forecast) ?? forecasts[0];
  // events of each forecast already merged into canon, as its briefing last reported
  const [inCanon, setInCanon] = useState<Record<string, number>>({});
  const reportInCanon = useCallback((b: string, n: number) => setInCanon((m) => (m[b] === n ? m : { ...m, [b]: n })), []);
  const merged = (b: Branch) => (inCanon[b.name] ?? 0) > 0;
  const step = finished ? 3 : making || (open && isRunning(open)) ? 1 : open && merged(open) ? 3 : 2;
  const merged_ = useCallback((b: string, text: string) => {
    const f = forecasts.find((x) => x.name === b);
    setDone({ branch: b, text, label: f?.run ? `Session ${f.run.session_number}, days ${f.run.start_day}–${f.run.end_day}` : b });
    onChanged();
    navigate({ page: "play", forecast: b });
  }, [forecasts, onChanged]);
  const go = (name: string | null) => navigate({ page: "play", forecast: name ?? undefined });

  return (
    <div className="space-y-5">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ol className="flex flex-wrap items-center gap-2 text-sm" aria-label="Steps">
            {["Forecast the session", "Read the briefing", "Merge into canon"].map((label, i) => (
              <li key={label} className="flex items-center gap-2" aria-current={step === i + 1 ? "step" : undefined}>
                {i > 0 && <span aria-hidden className="text-ink-600">→</span>}
                <span className={cx("rounded-full px-2.5 py-1",
                  step === i + 1 ? "bg-ember-500/15 text-ember-300 ring-1 ring-ember-500/40"
                    : i + 1 < step || (step === 2 && i === 2) ? "text-ink-200" : "text-ink-400")}>
                  {i + 1}. {label}
                </span>
              </li>
            ))}
          </ol>
          {!making && <Button variant="primary" onClick={() => go("new")}><Icon of={Plus} /> New forecast</Button>}
        </div>
        {forecasts.length > 0 && (
          <div className="mt-4">
            <div className="mb-1.5 text-xs font-medium uppercase tracking-wide text-ink-400">Your forecasts</div>
            <ul className="flex flex-wrap gap-2">
              {forecasts.map((b) => {
                const here = !making && !finished && open?.name === b.name;
                return (
                  <li key={b.id}>
                    <button type="button" onClick={() => go(b.name)} aria-current={here ? "true" : undefined}
                      title={b.name}
                      className={cx("flex items-center gap-2 rounded-lg px-3 py-1.5 text-left text-sm ring-1 transition",
                        here ? "bg-ink-800 text-ink-100 ring-ember-500/60" : "text-ink-300 ring-ink-700 hover:bg-ink-900 hover:text-ink-100")}>
                      <span>
                        {b.run ? `Session ${b.run.session_number}` : b.name.replace(/^forecast\//, "")}
                        {b.run && <span className="text-ink-400"> · days {b.run.start_day}–{b.run.end_day}</span>}
                      </span>
                      {isRunning(b)
                        ? <Badge tone="ember"><Spinner className="h-3 w-3" /> running</Badge>
                        : merged(b) ? <Badge>merged · {inCanon[b.name]} events in canon</Badge>
                        : <Badge tone="green">ready to review</Badge>}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </Card>

      <ComingUp writable={writable} />

      {finished ? (
        <Card>
          <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Merged into canon</div>
          <h2 className="mt-1 font-serif text-xl text-ink-100">{finished.label}</h2>
          <p className="mt-2 text-sm text-ink-300">{finished.text}</p>
          <div className="mt-4 flex gap-2">
            <Button variant="primary" onClick={() => go("new")}><Icon of={Plus} /> Forecast the next session</Button>
            <Button onClick={() => navigate({ page: "world" })}><Icon of={MapIcon} /> See it on the map</Button>
          </div>
        </Card>
      ) : making ? (
        <Forecaster health={health} onChanged={onChanged} onOpenBriefing={(b) => go(b)} />
      ) : (
        <Briefing branches={branches} selected={open?.name ?? null} onSelect={(b) => go(b)} onChanged={onChanged}
          onInCanon={reportInCanon} onMerged={merged_} />
      )}
    </div>
  );
}
