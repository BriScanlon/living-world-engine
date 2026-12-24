import { useEffect, useMemo, useRef, useState } from "react";
import { api, WizardAnswers, WizardField, WizardJob, WizardSpec } from "../api";
import { Badge, Button, Card, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { Check, GameIcon, Icon, Sparkles } from "../icons";
import { Steps, SummaryRow } from "../wizard";
import SketchMap from "./SketchMap";

const STEP_GUIDE_ORDER = ["world", "continents", "kingdoms", "local", "history"];

export default function NewWorld({ onSwitched }: { onSwitched: () => void }) {
  const [spec, setSpec] = useState<WizardSpec | null>(null);
  const [answers, setAnswers] = useState<WizardAnswers | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<WizardJob | null>(null);
  const [upload, setUpload] = useState<{ name: string; states: number } | null>(null);
  const [sketch, setSketch] = useState<{ name: string; states: number; towns: number } | null>(null);
  const [switching, setSwitching] = useState(false);
  // what the DM set (typed, picked or rolled), as "step.key": a new focus keeps these and changes only the rest
  const touched = useRef(new Set<string>());
  const [, bump] = useState(0);

  useEffect(() => {
    api.wizardSpec()
      .then((s) => {
        setSpec(s);
        setAnswers(structuredClone(s.focuses["classic-realms"].defaults));
      })
      .catch((e) => setError(e.message));
  }, []);

  // poll a running build
  useEffect(() => {
    if (!job || job.status === "complete" || job.status === "failed") return;
    const t = setTimeout(() => api.wizardJob(job.id).then(setJob).catch(() => undefined), 600);
    return () => clearTimeout(t);
  }, [job]);

  const order = useMemo(
    () => (spec && answers ? spec.approaches[answers.approach]?.order ?? STEP_GUIDE_ORDER : STEP_GUIDE_ORDER),
    [spec, answers],
  );

  if (!spec || !answers) return error ? <ErrorBox error={error} /> : <Spinner />;

  const set = (step: string, key: string, value: any) => {
    touched.current.add(`${step}.${key}`);
    bump((n) => n + 1);
    setAnswers((a) => {
      if (!a) return a;
      // another map source: the map uploaded or made for the last one doesn't come with it
      const extra = step === "world" && key === "source" && value !== a.world.source ? { upload_id: null } : {};
      return { ...a, [step]: { ...a[step], [key]: value, ...extra } };
    });
    if (step === "world" && key === "source") {
      setUpload(null);
      setSketch(null);
    }
  };
  // every step is on the page at once: the step bar and the summary scroll to one
  const go = (step: string) => document.getElementById(`step-${step}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  const setIn = (step: string) => [...touched.current].some((k) => k.startsWith(`${step}.`));

  const chooseFocus = (focus: string) => {
    const d = structuredClone(spec.focuses[focus].defaults);
    // keep what the DM already typed, and everything they set themselves
    d.approach = answers.approach;
    d.world.name = answers.world.name;
    d.world.seed = answers.world.seed;
    d.world.lore = answers.world.lore;
    d.world.upload_id = answers.world.upload_id;
    d.local.town_name = answers.local.town_name;
    d.local.party_name = answers.local.party_name;
    for (const k of touched.current) {
      const [step, key] = k.split(".");
      if (d[step] && answers[step]) d[step][key] = answers[step][key];
    }
    setAnswers(d);
  };

  const rollField = (step: string, f: WizardField) => {
    const pick = <T,>(xs: T[]) => xs[Math.floor(Math.random() * xs.length)];
    if (f.roll && spec.rolls[f.roll]) return set(step, f.key, pick(spec.rolls[f.roll]));
    if (f.type === "select" && f.options) return set(step, f.key, pick(Object.keys(f.options)));
    if (f.type === "number") {
      if (f.key === "seed") return set(step, f.key, Math.floor(Math.random() * 1e9));
      const lo = f.min ?? 1, hi = f.max ?? 10;
      return set(step, f.key, lo + Math.floor(Math.random() * (hi - lo + 1)));
    }
    if (f.type === "checkbox") return set(step, f.key, Math.random() < 0.5);
  };
  const rollStep = (step: string) =>
    spec.steps[step].fields
      .filter((f) => !(step === "world" && f.key === "source") && f.type !== "checkbox" || f.key === "saga")
      .forEach((f) => rollField(step, f));

  const build = async () => {
    setError(null);
    try {
      setJob(await api.wizardBuild(answers));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const doUpload = async (file: File) => {
    setError(null);
    try {
      const r = await api.wizardUpload(file);
      setUpload({ name: r.name, states: r.states });
      set("world", "upload_id", r.upload_id);
      if (!answers.world.name) set("world", "name", r.name);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const switchTo = async () => {
    if (!job?.result) return;
    setSwitching(true);
    try {
      await api.activateCampaign(job.result.campaign);
      onSwitched();
    } catch (e) {
      setError((e as Error).message);
      setSwitching(false);
    }
  };

  const building = job && job.status !== "complete" && job.status !== "failed";

  return (
    <div className="grid gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(320px,1fr)]">
      <div className="space-y-5">
        <Card title="Create a new world" subtitle="Follows the decision order of the AD&D World Builder's Guidebook. Each world gets its own campaign, so nothing here touches your current one.">
          <div className="grid gap-3 md:grid-cols-4">
            {Object.entries(spec.approaches).map(([id, ap]) => (
              <button
                key={id}
                onClick={() => {
                  setAnswers({ ...answers, approach: id });
                  // bringing your own map: show where it goes (a picture unless an Azgaar export is already chosen)
                  if (id === "literary") {
                    if (answers.world.source === "generate") set("world", "source", "sketch");
                    setTimeout(() => go("world"), 50);
                  }
                }}
                className={cx("rounded-lg border p-3 text-left transition", answers.approach === id ? "border-ember-500 bg-ember-500/10" : "border-ink-700 hover:border-ink-600")}
              >
                <div className="text-sm font-medium text-ink-100">{ap.label}</div>
                <div className="mt-1 text-xs text-ink-400">{ap.blurb}</div>
              </button>
            ))}
          </div>
          {answers.approach === "literary" && (
            <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-ember-500/40 bg-ember-500/5 p-3 text-sm text-ink-200">
              <span>Your map:</span>
              {([["sketch", "A picture of my own map"], ["azgaar", "An Azgaar export"]] as const).map(([v, label]) => (
                <button key={v} type="button" onClick={() => { set("world", "source", v); setTimeout(() => go("world"), 50); }}
                  className={cx("tap rounded-full border px-3 text-sm", answers.world.source === v ? "border-ember-500 bg-ember-500/15 text-ink-100" : "border-ink-700 text-ink-300 hover:border-ink-500")}>
                  {label}
                </button>
              ))}
              <span className="text-xs text-ink-400">You upload it in step 1, World.</span>
            </div>
          )}
          <div className="mt-4 grid gap-3 md:grid-cols-[1fr_2fr]">
            <Field label="Campaign focus" hint="Sets sensible defaults for every step; what you've set yourself stays">
              <select className={inputCls} value={answers.focus} onChange={(e) => chooseFocus(e.target.value)}>
                {Object.entries(spec.focuses).map(([id, f]) => <option key={id} value={id}>{f.label}</option>)}
              </select>
            </Field>
            <p className="self-end pb-2 text-xs text-ink-400">
              Your approach sets the order you answer in. The world itself is always built planet-first (a town needs a planet to sit on),
              one <span className="font-mono">[setup]</span> commit per step, so you can diff or rebuild it like any branch.
            </p>
          </div>
        </Card>

        {order.map((stepId, i) => {
          const step = spec.steps[stepId];
          const vals = answers[stepId] ?? {};
          return (
            <div key={stepId} id={`step-${stepId}`} className="scroll-mt-24">
            <Card
              title={<><span className="mr-2 text-ember-300">{i + 1}.</span>{step.title}</>}
              subtitle={`Guidebook: ${step.guide}`}
              actions={<Button variant="ghost" onClick={() => rollStep(stepId)} title="Roll random choices for this step"><GameIcon name="rolling-dices" /> Surprise me</Button>}
            >
              <div className="grid gap-3 md:grid-cols-3">
                {step.fields.map((f) => {
                  if (stepId === "world" && f.key === "lore") return null;
                  return (
                    <Field key={f.key} label={f.label} hint={f.hint}>
                      <div className="flex gap-1.5">
                        {f.type === "select" ? (
                          <select className={inputCls} value={vals[f.key] ?? ""} onChange={(e) => set(stepId, f.key, e.target.value)}>
                            {Object.entries(f.options ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                          </select>
                        ) : f.type === "checkbox" ? (
                          <label className="flex h-9 items-center gap-2 text-sm text-ink-200">
                            <input type="checkbox" className="accent-amber-500" checked={!!vals[f.key]} onChange={(e) => set(stepId, f.key, e.target.checked)} />
                            include
                          </label>
                        ) : (
                          <input
                            className={inputCls}
                            type={f.type === "number" ? "number" : "text"}
                            min={f.min}
                            max={f.max}
                            value={vals[f.key] ?? ""}
                            placeholder={f.key === "seed" ? "random" : ""}
                            onChange={(e) => set(stepId, f.key, f.type === "number" ? (e.target.value === "" ? null : +e.target.value) : e.target.value)}
                          />
                        )}
                        {(f.roll || f.type === "number" || f.type === "select") && (
                          <button className="rounded-md px-1.5 text-ink-400 hover:bg-ink-800 hover:text-ink-100" title="Roll" onClick={() => rollField(stepId, f)}><GameIcon name="rolling-dices" /></button>
                        )}
                      </div>
                    </Field>
                  );
                })}
              </div>
              {stepId === "world" && (
                <div className="mt-3 space-y-3">
                  <Field label="One-line pitch" hint="Recorded in the World commit">
                    <input className={inputCls} value={vals.lore ?? ""} placeholder="A drowned empire's heirs squabble over its islands…" onChange={(e) => set("world", "lore", e.target.value)} />
                  </Field>
                  {vals.source === "sketch" && (
                    <div className="rounded-lg border border-dashed border-ink-600 p-3 text-sm text-ink-300">
                      <SketchMap
                        context={{ name: answers.world.name ?? "", seed: answers.world.seed ?? null, climate: answers.world.climate,
                          n_states: answers.kingdoms.n_states, n_cultures: answers.kingdoms.n_cultures,
                          culture_style: answers.kingdoms.culture_style ?? null }}
                        onMade={(m) => {
                          setSketch(m ? { name: m.name, states: m.states, towns: m.towns } : null);
                          setAnswers((a) => (a ? { ...a, world: { ...a.world, upload_id: m?.upload_id ?? null } } : a));
                        }} />
                      <p className="mt-2 text-xs text-ink-400">Land, climate, realms and towns come from your map; the other steps still apply.</p>
                    </div>
                  )}
                  {vals.source === "azgaar" && (
                    <div className="rounded-lg border border-dashed border-ink-600 p-3 text-sm text-ink-300">
                      {(spec.fmg_url || spec.fmg_port) && (
                        <p className="mb-2">
                          <a className="text-ember-300 hover:text-ember-400" target="_blank" rel="noreferrer"
                            href={spec.fmg_url ?? `${location.protocol}//${location.hostname}:${spec.fmg_port}/`}>Open the map generator ↗</a>{" "}
                          <span className="text-xs text-ink-400">(self-hosted Azgaar). For a campaign-sized map, lower its Options → Map size and Burgs number before generating.</span>
                        </p>
                      )}
                      Upload the file from Azgaar's <b>Export → Export to JSON → Full</b>.{" "}
                      <label className="cursor-pointer text-ember-300 hover:text-ember-400">
                        Choose file
                        <input type="file" accept=".json" className="hidden" onChange={(e) => e.target.files?.[0] && doUpload(e.target.files[0])} />
                      </label>
                      {upload && <span className="ml-2"><Badge tone="green">{upload.name} · {upload.states} realms</Badge></span>}
                      <p className="mt-1 text-xs text-ink-400">Land, climate, realm and culture counts come from your map; the other steps still apply.</p>
                    </div>
                  )}
                </div>
              )}
            </Card>
            </div>
          );
        })}
      </div>

      <div className="space-y-5 xl:sticky xl:top-20 xl:self-start">
        <Card title="Your world">
          <Steps steps={order.map((s) => spec.steps[s].title)} at={-1} reached={order.length - 1}
            onGo={(i) => go(order[i])} done={(i) => setIn(order[i])} className="mb-3" />
          <dl className="space-y-1.5 text-sm">
            <Row k="Name" v={answers.world.name || "rolled at build time"} onEdit={() => go("world")} />
            <Row k="Approach" v={spec.approaches[answers.approach].label} />
            <Row k="Focus" v={spec.focuses[answers.focus].label} />
            <Row k="Land" v={answers.world.source === "azgaar" ? (upload ? `Azgaar: ${upload.name}` : "Azgaar export (not uploaded)")
              : answers.world.source === "sketch" ? (sketch ? `Your map: ${sketch.states} realms, ${sketch.towns} towns` : "Your map (not made yet)")
              : `${answers.continents.land}, ${answers.world.climate}`} onEdit={() => go(answers.world.source === "generate" ? "continents" : "world")} />
            <Row k="Realms" v={`${answers.kingdoms.n_states} · ${answers.kingdoms.hostility}`} onEdit={() => go("kingdoms")} />
            <Row k="Peoples" v={`${answers.kingdoms.n_cultures} cultures · ${answers.kingdoms.species_mix}`} onEdit={() => go("kingdoms")} />
            <Row k="Faiths" v={String(answers.kingdoms.n_religions)} onEdit={() => go("kingdoms")} />
            <Row k="Start" v={`${answers.local.town_name || "a port town"} · ${answers.local.local_factions}`} onEdit={() => go("local")} />
            <Row k="History" v={`${answers.history.years_back} years · ${answers.history.cataclysm}`} onEdit={() => go("history")} />
            <Row k="Monsters" v={`${answers.history.monster_density} · levels ${answers.history.level_band}`} onEdit={() => go("history")} />
          </dl>
          <div className="mt-4">
            <Button variant="primary" className="w-full" onClick={build} disabled={!!building || (answers.world.source !== "generate" && !answers.world.upload_id)}>
              {building ? <Spinner className="border-t-ink-950" /> : <Icon of={Sparkles} />} Build this world
            </Button>
          </div>
          <div className="mt-2"><ErrorBox error={error} /></div>
          <p className="mt-3 text-[11px] leading-snug text-ink-400">
            Creatures, peoples, classes and magic items come from the System Reference Document 5.2.1 ("SRD 5.2.1") by
            Wizards of the Coast LLC, available at dndbeyond.com/srd, licensed under CC-BY-4.0.
          </p>
        </Card>

        {job && (
          <Card title="Building" subtitle={job.result ? <span className="font-mono text-xs">{job.result.campaign}</span> : undefined}>
            <ol className="space-y-2 text-sm">
              {[...STEP_GUIDE_ORDER, ...(job.events.some((e) => e.step === "prose") ? ["prose"] : [])].map((s, i) => {
                const done = job.events.find((e) => e.step === s && e.kind === "done");
                // the prose pass reports each batch: show the latest
                const started = [...job.events].reverse().find((e) => e.step === s && (e.kind === "start" || e.kind === "progress"));
                return (
                  <li key={s} className="flex gap-2">
                    <span className={cx("mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] ring-1",
                      done ? "bg-emerald-500/20 text-emerald-300 ring-emerald-500/50" : started ? "animate-pulse bg-ember-500/20 text-ember-300 ring-ember-400" : "bg-ink-800 text-ink-400 ring-ink-600")}>
                      {done ? <Icon of={Check} label="Done" /> : i + 1}
                    </span>
                    <span className={done ? "text-ink-200" : "text-ink-400"}>{done ? done.message : started ? started.message + "…" : spec.steps[s]?.title ?? "Descriptions"}</span>
                  </li>
                );
              })}
            </ol>
            <ErrorBox error={job.error} />
            {job.result && (
              <div className="mt-4 space-y-2">
                <Button variant="primary" className="w-full" disabled={switching} onClick={switchTo}>
                  {switching ? <Spinner /> : "→"} Switch to {job.result.name} and open the atlas
                </Button>
                <p className="text-xs text-ink-400">Your current campaign stays as it is; switch back any time from the campaign menu at the top.</p>
              </div>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}

function Row({ k, v, onEdit }: { k: string; v: string; onEdit?: () => void }) {
  return <SummaryRow k={k} onEdit={onEdit} className="gap-3 text-sm">{v}</SummaryRow>;
}
