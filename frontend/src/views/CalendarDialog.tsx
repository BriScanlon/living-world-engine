import { useEffect, useMemo, useState } from "react";
import { api, Calendar, CalendarRealm, CalendarState, NamedDoc } from "../api";
import { dateOf, parts, yearLength } from "../calendar";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";

const small = cx(inputCls, "!px-2 !py-1");

/** The world's calendar: months, festival days, and which date today is. One ``[dm] Calendar`` save. */
export default function CalendarDialog({ onClose }: { onClose: () => void }) {
  const [state, setState] = useState<CalendarState | null>(null);
  const [cal, setCal] = useState<Calendar | null>(null);
  // today: engine day N is ``date`` of month index ``at`` (>= 0) or festival ``at`` ("f:<name>")
  const [day, setDay] = useState(0);
  const [at, setAt] = useState("0");
  const [date, setDate] = useState(1);
  const [year, setYear] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [factions, setFactions] = useState<NamedDoc[]>([]);

  useEffect(() => {
    api.names(["Faction"], "main", null).then(setFactions).catch(() => undefined);
  }, []);

  useEffect(() => {
    api.calendar().then((s) => {
      setState(s);
      const c = s.calendar ?? s.preset;
      setCal(c);
      setDay(s.today);
      if (s.calendar) {
        const d = dateOf(s.calendar, s.today);
        setAt(d.festival !== null ? `f:${d.festival}` : String(d.month ?? 0));
        setDate(d.date);
        setYear(d.year !== null ? String(d.year) : "");
      }
    }).catch((e) => setError((e as Error).message));
  }, []);

  const length = useMemo(() => (cal ? yearLength(cal) : 0), [cal]);
  const choices = useMemo(() => (cal ? parts(cal) : []), [cal]);
  if (!cal || !state) {
    return <Shell onClose={onClose}>{error ? <ErrorBox error={error} /> : <Spinner />}</Shell>;
  }
  const setMonth = (i: number, m: Partial<Calendar["months"][number]>) =>
    setCal({ ...cal, months: cal.months.map((x, j) => (j === i ? { ...x, ...m } : x)) });
  const setFest = (i: number, f: Partial<Calendar["festivals"][number]>) =>
    setCal({ ...cal, festivals: cal.festivals.map((x, j) => (j === i ? { ...x, ...f } : x)) });
  const realms = cal.realms ?? [];
  const setRealm = (i: number, r: Partial<CalendarRealm>) =>
    setCal({ ...cal, realms: realms.map((x, j) => (j === i ? { ...x, ...r } : x)) });
  const unnamed = factions.filter((f) => !realms.some((r) => r.realm === f.id));
  const span = at.startsWith("f:")
    ? cal.festivals.find((f) => f.name === at.slice(2))?.days ?? 1
    : cal.months[+at]?.days ?? 30;

  const save = async () => {
    setBusy(true); setError(null);
    try {
      const y = year.trim() === "" ? null : Math.round(+year);
      if (y !== null && Number.isNaN(y)) throw new Error("The year must be a number, or left empty");
      // realms name festivals by the calendar's festival name: a festival renamed or removed loses its realm names
      const tidy = realms.map((r) => {
        const months = r.months.slice(0, cal.months.length);
        while (months.length && !months[months.length - 1].trim()) months.pop();
        const festivals = Object.fromEntries(Object.entries(r.festivals)
          .filter(([k, v]) => v.trim() && cal.festivals.some((f) => f.name === k)));
        return { ...r, months, festivals, era: r.era?.trim() || null };
      });
      await api.setCalendar({ ...cal, realms: tidy }, {
        day, date, year: y,
        ...(at.startsWith("f:") ? { festival: at.slice(2) } : { month: +at }),
      });
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    setBusy(true);
    try { await api.removeCalendar(); onClose(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <Shell onClose={onClose}>
      <p className="text-sm text-ink-300">
        The engine counts days; the calendar names them. {state.calendar ? "" : "Start from this year of 365 days and rename it as yours."}
      </p>

      <h3 className="mt-4 text-xs font-medium uppercase tracking-wide text-ink-400">Today</h3>
      <div className="mt-1 flex flex-wrap items-end gap-2 text-sm text-ink-200">
        <Field label="Day">
          <input type="number" className={cx(small, "!w-20")} value={day} onChange={(e) => setDay(Math.round(+e.target.value))} />
        </Field>
        <span className="pb-1.5">is</span>
        <Field label="Date">
          <input type="number" min={1} max={span} className={cx(small, "!w-16")} value={date}
            onChange={(e) => setDate(Math.max(1, Math.min(span, Math.round(+e.target.value))))} />
        </Field>
        <Field label="Of">
          <select className={cx(small, "!w-auto")} value={at} onChange={(e) => { setAt(e.target.value); setDate(1); }}>
            {choices.map((p) => p.kind === "month"
              ? <option key={`m${p.month}`} value={String(p.month)}>{cal.months[p.month].name}</option>
              : <option key={`f${p.name}`} value={`f:${p.name}`}>{p.name} (festival)</option>)}
          </select>
        </Field>
        <Field label="Year">
          <input className={cx(small, "!w-24")} value={year} placeholder="uncounted" onChange={(e) => setYear(e.target.value)} />
        </Field>
        <Field label="Era">
          <input className={cx(small, "!w-20")} value={cal.era ?? ""} placeholder="e.g. AR" maxLength={30}
            onChange={(e) => setCal({ ...cal, era: e.target.value || null })} />
        </Field>
      </div>
      <p className="mt-1 text-xs text-ink-400">
        Canon's latest day is day {state.today}. Leave the year empty if your world doesn't count them.
      </p>

      <h3 className="mt-4 text-xs font-medium uppercase tracking-wide text-ink-400">
        Months <span className="normal-case tracking-normal text-ink-500">· a year of {length} days</span>
      </h3>
      <div className="mt-1 space-y-1">
        {cal.months.map((m, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <span className="w-6 text-right text-xs text-ink-500">{i + 1}</span>
            <input className={small} value={m.name} maxLength={40} aria-label={`Month ${i + 1} name`}
              onChange={(e) => setMonth(i, { name: e.target.value })} />
            <input className={small} value={m.folk ?? ""} maxLength={40} placeholder="folk name (optional)" aria-label={`Month ${i + 1} folk name`}
              onChange={(e) => setMonth(i, { folk: e.target.value || null })} />
            <input type="number" min={1} max={100} className={cx(small, "!w-16")} value={m.days} aria-label={`Days in month ${i + 1}`}
              onChange={(e) => setMonth(i, { days: Math.max(1, Math.round(+e.target.value)) })} />
            <Button variant="ghost" className="!px-1.5 !py-0.5" title="Remove this month" disabled={cal.months.length <= 1}
              onClick={() => setCal({
                ...cal, months: cal.months.filter((_, j) => j !== i),
                realms: (cal.realms ?? []).map((r) => ({ ...r, months: r.months.filter((_, j) => j !== i) })),
                festivals: cal.festivals.map((f) => ({ ...f, after: f.after > i ? f.after - 1 : f.after === i ? i - 1 : f.after })),
              })}>✕</Button>
          </div>
        ))}
        <Button variant="ghost" className="!py-0.5 text-xs" onClick={() => setCal({ ...cal, months: [...cal.months, { name: `Month ${cal.months.length + 1}`, days: 30 }] })}>
          ＋ Month
        </Button>
      </div>

      <h3 className="mt-4 text-xs font-medium uppercase tracking-wide text-ink-400">Festival days <span className="normal-case tracking-normal text-ink-500">· in no month</span></h3>
      <div className="mt-1 space-y-1">
        {cal.festivals.map((f, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <input className={small} value={f.name} maxLength={60} aria-label="Festival name"
              onChange={(e) => setFest(i, { name: e.target.value })} />
            <select className={cx(small, "!w-auto")} value={f.after} aria-label="When" onChange={(e) => setFest(i, { after: +e.target.value })}>
              <option value={-1}>opens the year</option>
              {cal.months.map((m, j) => <option key={j} value={j}>after {m.name}</option>)}
            </select>
            <input type="number" min={1} max={30} className={cx(small, "!w-16")} value={f.days} aria-label="Days"
              onChange={(e) => setFest(i, { days: Math.max(1, Math.round(+e.target.value)) })} />
            <Button variant="ghost" className="!px-1.5 !py-0.5" title="Remove this festival"
              onClick={() => setCal({ ...cal, festivals: cal.festivals.filter((_, j) => j !== i) })}>✕</Button>
          </div>
        ))}
        <Button variant="ghost" className="!py-0.5 text-xs" onClick={() => setCal({ ...cal, festivals: [...cal.festivals, { name: "New festival", after: -1, days: 1 }] })}>
          ＋ Festival
        </Button>
      </div>

      <h3 className="mt-4 text-xs font-medium uppercase tracking-wide text-ink-400">
        Names by realm <span className="normal-case tracking-normal text-ink-500">· same days, their own words</span>
      </h3>
      <p className="mt-1 text-xs text-ink-400">
        A realm can call the months, festivals and era its own way. In forecasts, people and factions see dates in
        their realm's names: their own faction's, else whoever holds where they are. Leave a name empty to use the one above.
      </p>
      <div className="mt-1 space-y-3">
        {realms.map((r, i) => (
          <div key={r.realm} className="rounded-lg border border-ink-700 p-2">
            <div className="flex items-center gap-2">
              <span className="text-sm font-medium text-ink-100">{factions.find((f) => f.id === r.realm)?.name ?? r.realm}</span>
              <Field label="Era">
                <input className={cx(small, "!w-28")} value={r.era ?? ""} placeholder={cal.era ?? "—"} maxLength={30}
                  onChange={(e) => setRealm(i, { era: e.target.value })} />
              </Field>
              <Button variant="ghost" className="ml-auto !px-1.5 !py-0.5" title="Remove this realm's names"
                onClick={() => setCal({ ...cal, realms: realms.filter((_, j) => j !== i) })}>✕</Button>
            </div>
            <div className="mt-1 grid grid-cols-2 gap-1 sm:grid-cols-3">
              {cal.months.map((m, j) => (
                <input key={`m${j}`} className={small} value={r.months[j] ?? ""} placeholder={m.name} maxLength={40}
                  aria-label={`${m.name} in this realm`}
                  onChange={(e) => {
                    const months = [...r.months];
                    while (months.length <= j) months.push("");
                    months[j] = e.target.value;
                    setRealm(i, { months });
                  }} />
              ))}
              {cal.festivals.map((f) => (
                <input key={`f${f.name}`} className={small} value={r.festivals[f.name] ?? ""} placeholder={`${f.name} (festival)`}
                  maxLength={60} aria-label={`${f.name} in this realm`}
                  onChange={(e) => setRealm(i, { festivals: { ...r.festivals, [f.name]: e.target.value } })} />
              ))}
            </div>
          </div>
        ))}
        {unnamed.length > 0 && (
          <select className={cx(small, "!w-auto")} value="" aria-label="Add a realm's names"
            onChange={(e) => e.target.value && setCal({ ...cal, realms: [...realms, { realm: e.target.value, months: [], festivals: {} }] })}>
            <option value="">＋ Names for a realm…</option>
            {unnamed.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
        )}
      </div>

      <div className="mt-3"><ErrorBox error={error} /></div>
      <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
        {state.calendar && (
          <Button variant="danger" className="mr-auto" disabled={busy} onClick={remove}
            title="Back to plain day numbers">Remove calendar</Button>
        )}
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={busy} onClick={save}>Save</Button>
      </div>
    </Shell>
  );
}

function Shell({ children, onClose }: { children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-30 grid place-items-center overflow-y-auto bg-black/60 p-4" onClick={onClose}>
      <div className="w-full max-w-2xl rounded-xl border border-ink-700 bg-ink-900 p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="font-display text-lg text-ink-100">📅 Calendar</h2>
        {children}
      </div>
    </div>
  );
}
