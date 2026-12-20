import { useEffect, useState } from "react";
import { useMemo } from "react";
import { api, ApiError, Branch, Health, IngestJob, IngestReview, IngestRow, NamedDoc } from "../api";
import { RefPicker } from "./cardParts";
import { navigate } from "../route";
import { Badge, Button, Card, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { ask } from "../dialogs";
import { FileText, Icon } from "../icons";

export default function Ingest({ branches, health, onChanged }: { branches: Branch[]; health: Health | null; onChanged: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [text, setText] = useState("");
  const [title, setTitle] = useState("notes.md");
  const [branch, setBranch] = useState("main");
  const [newBranch, setNewBranch] = useState("");
  const [isSession, setIsSession] = useState(false);
  const [day, setDay] = useState<string>("");
  const [job, setJob] = useState<IngestJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const [saved, setSaved] = useState<{ written: number; branch: string } | null>(null);

  useEffect(() => {
    if (!job || job.status === "complete" || job.status === "failed") {
      if (job) onChanged();
      return;
    }
    const t = setTimeout(() => api.job(job.id).then(setJob).catch(() => undefined), 700);
    return () => clearTimeout(t);
  }, [job, onChanged]);

  const target = newBranch.trim() || branch;
  const dayVal = day === "" ? null : +day;

  const submit = async (dryRun = false) => {
    setError(null);
    setSaved(null);
    try {
      if (files.length) setJob(await api.ingestFiles(files, target, isSession, dayVal, dryRun));
      else setJob(await api.ingestText({ title, text, branch: target, is_session: isSession, in_world_day: dayVal, dry_run: dryRun }));
      if (!dryRun) setFiles([]);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const previewed = !!job?.dry_run && job.status === "complete";

  const accept = [".md", ".markdown", ".txt", ".pdf", ".docx", ".html", ...(health?.docling ? [".pptx", ".odt"] : []), ...(health?.whisper ? ["audio/*"] : [])].join(",");

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card title="Ingest campaign lore" subtitle="Obsidian notes (frontmatter + [[wikilinks]]), PDFs, Word docs, session notes or audio.">
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); setFiles([...files, ...Array.from(e.dataTransfer.files)]); }}
          className={cx("rounded-lg border-2 border-dashed p-6 text-center text-sm transition", drag ? "border-ember-400 bg-ember-500/5" : "border-ink-700")}
        >
          <p className="text-ink-300">Drop files here or <label className="cursor-pointer text-ember-300 hover:text-ember-400">browse<input type="file" multiple accept={accept} className="hidden" onChange={(e) => setFiles([...files, ...Array.from(e.target.files ?? [])])} /></label></p>
          <p className="mt-1 text-xs text-ink-400">
            .md .txt .pdf .docx {health?.docling ? "· docling ✓" : "· (docling off: pypdf/python-docx fallback)"} {health?.whisper ? "· audio ✓" : "· (audio needs faster-whisper)"}
          </p>
          {!!files.length && (
            <ul className="mt-3 flex flex-wrap justify-center gap-1.5">
              {files.map((f, i) => <Badge key={i} tone="ember">{f.name} <button onClick={() => setFiles(files.filter((_, j) => j !== i))}>×</button></Badge>)}
            </ul>
          )}
        </div>

        {!files.length && (
          <div className="mt-4 space-y-3">
            <Field label="…or paste Markdown">
              <textarea className={cx(inputCls, "h-40 font-mono text-[13px]")} value={text} onChange={(e) => setText(e.target.value)}
                placeholder={"---\ntype: npc\nfaction: \"[[House Vane]]\"\nwants: [\"[[Greywater Docks]]\"]\n---\nOld Tamsin fears Sela Marrow."} />
            </Field>
            <Field label="Title"><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
          </div>
        )}

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <Field label="Into">
            <select className={inputCls} value={branch} onChange={(e) => setBranch(e.target.value)}>
              {branches.filter((b) => !b.is_forecast).map((b) => <option key={b.id} value={b.name}>{b.name === "main" ? "Canon" : b.name}</option>)}
            </select>
          </Field>
          <Field label="…or a new draft to review first" hint="A name; merge it into canon once checked">
            <input className={inputCls} placeholder="ingest-session-15" value={newBranch} onChange={(e) => setNewBranch(e.target.value.replace(/[^a-zA-Z0-9_-]/g, "-"))} />
          </Field>
          <Field label="In-world day" hint="Blank = the latest day; below 0 = the recent past, before day 0">
            <input type="number" className={inputCls} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
          <label className="mt-6 flex items-center gap-2 text-sm text-ink-300">
            <input type="checkbox" className="accent-amber-500" checked={isSession} onChange={(e) => setIsSession(e.target.checked)} />
            These are session notes (stamp facts with the day)
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button variant="primary" disabled={!files.length && !text.trim()} onClick={() => submit(true)}
            title="Read the notes and show what they would add, line by line, to check before anything is saved">Read and check</Button>
          <button type="button" disabled={!files.length && !text.trim()} onClick={() => submit()}
            title="Save what the notes say straight away, without checking it first"
            className="tap text-xs text-ink-400 underline-offset-2 hover:text-ember-300 hover:underline disabled:opacity-40">
            or save without checking → {target === "main" ? "canon" : target}
          </button>
          <ErrorBox error={error} />
        </div>
      </Card>

      <Card title={saved ? "Saved" : job?.dry_run ? "Preview: nothing written yet" : "Ingestion result"} subtitle={job ? <>job <span className="font-mono">{job.id}</span> → {job.branch}</> : "Each file becomes one commit."}>
        {!job ? <p className="text-sm text-ink-400">Entity resolution merges “The Baron” / “Lord Vane” into one canonical node via the alias table and fuzzy matching.</p> : (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <Badge tone={job.status === "complete" ? "green" : job.status === "failed" ? "red" : "ember"}>{job.status}</Badge>
              {job.status === "running" && <Spinner />}
            </div>
            <ErrorBox error={job.error} />
            {previewed && !saved && (
              <Review job={job} onSaved={(r) => { setSaved(r); setFiles([]); onChanged(); }} />
            )}
            {saved && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/5 px-3 py-2 text-sm text-emerald-200">
                Saved {saved.written} {saved.written === 1 ? "document" : "documents"} to {saved.branch === "main" ? "canon" : saved.branch}.
                <Button variant="ghost" className="ml-auto py-0.5" onClick={() => navigate({ page: "codex", tab: "people" })}>Open the codex</Button>
              </div>
            )}
            {job.results.map((r) => (
              <div key={r.source} className="rounded-lg border border-ink-800 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ink-100">{r.source}</span>
                  <Badge tone="slate">{r.converter}</Badge>
                  <Badge>{r.chunks} chunks</Badge>
                  <Badge tone="green">+{r.created.length} nodes</Badge>
                  <Badge tone="blue">+{r.edges} edges</Badge>
                  {!!r.catalogue_links && <Badge tone="slate" title="Creatures, treasures and peoples linked to the SRD or your homebrew">{r.catalogue_links} linked to the catalogue</Badge>}
                  {!!r.events?.length && <Badge tone="ember">+{r.events.length} events</Badge>}
                  <Badge tone="slate">day {r.in_world_day}</Badge>
                </div>
                {!!r.created.length && <div className="mt-2 text-xs text-ink-300">New: {r.created.map((c) => c.name).join(", ")}</div>}
                {!!r.events?.length && <div className="mt-1 text-xs text-ink-300">Events: {r.events.map((e) => `${e.name} (day ${e.day})`).join("; ")}</div>}
                {!!r.aliases_merged.length && (
                  <div className="mt-1 text-xs text-ink-300">Resolved: {r.aliases_merged.map((a) => `“${a.surface}” → ${a.canonical}`).join("; ")}</div>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>
      <Drafts branches={branches} onChanged={onChanged} />
    </div>
  );
}

/** Imports made into a draft of their own: look at one on the map, then merge it into canon or discard it. */
function Drafts({ branches, onChanged }: { branches: Branch[]; onChanged: () => void }) {
  const drafts = branches.filter((b) => !b.is_forecast && b.name !== "main");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const act = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key); setError(null);
    try { await fn(); onChanged(); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };
  if (!drafts.length) return null;
  return (
    <Card title="Drafts waiting for review" subtitle="Notes ingested into a draft of their own. Look at one on the map, then merge it into canon or discard it.">
      <ErrorBox error={error} />
      <ul className="space-y-2">
        {drafts.map((b) => (
          <li key={b.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-ink-800 px-3 py-2">
            <span className="font-mono text-sm text-ink-100">{b.name}</span>
            <div className="ml-auto flex flex-wrap gap-2">
              <Button variant="ghost" onClick={() => navigate({ page: "world", forecast: b.name })}>Show on the map</Button>
              <Button variant="primary" disabled={!!busy} onClick={async () => await ask({ title: `Merge the draft ${b.name} into canon?`, body: "What the notes added becomes canon. It can be undone from canon's history.", yes: "Merge" }) && act(`m${b.id}`, () => api.merge(b.name))}>
                {busy === `m${b.id}` ? <Spinner /> : "Merge into canon"}
              </Button>
              <Button variant="danger" disabled={!!busy} onClick={async () => await ask({ title: `Discard the draft ${b.name}?`, body: "Nothing in it reaches canon.", yes: "Discard", danger: true }) && act(`d${b.id}`, () => api.discard(b.name))}>Discard</Button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

const TYPES = ["Character", "Faction", "Location", "Item", "Monster"];
const TYPE_WORD: Record<string, string> = { Character: "person", Faction: "faction", Location: "place", Item: "thing", Monster: "creature" };
/** What a row that isn't a thing is, in the DM's words (never the store's class names). */
const ROW_WORD: Record<string, string> = {
  EpistemicEdge: "Knows", DesireEdge: "Motive", ControlEdge: "Holds", RelationshipEdge: "Tie", Event: "Event",
  Alias: "Also called", Goal: "Goal", Rumor: "Rumour", Province: "Province",
};

/** The preview as a list to check before saving: untick what's wrong (what goes with it goes too), rename a new
 * thing, change what kind of thing it is, or say it's someone already in the world. Saves exactly this. */
export function Review({ job, onSaved }: { job: IngestJob; onSaved: (r: { written: number; branch: string }) => void }) {
  const rows = useMemo(() => job.results.flatMap((r) => r.preview ?? []), [job]);
  const [skip, setSkip] = useState<Set<string>>(new Set());
  const [rename, setRename] = useState<Record<string, string>>({});
  const [retype, setRetype] = useState<Record<string, string>>({});
  const [merge, setMerge] = useState<Record<string, string>>({});
  const [names, setNames] = useState<Record<string, NamedDoc[]>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const branch = job.read_from ?? job.branch;
  useEffect(() => {
    api.names(TYPES, branch, null).then((n) => {
      const by: Record<string, NamedDoc[]> = {};
      for (const d of n) (by[d.type] ??= []).push(d);
      setNames(by);
    }).catch(() => undefined);
  }, [branch]);
  const things = rows.filter((r) => r.name);
  const rest = rows.filter((r) => !r.name);
  const gone = (r: IngestRow): string | null => {
    if (skip.has(r.id)) return "skipped";
    const dep = (r.needs ?? []).find((n) => skip.has(n));
    return dep ? `goes with ${rows.find((x) => x.id === dep)?.name ?? dep}` : null;
  };
  const toggle = (id: string) => setSkip((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const kept = rows.filter((r) => !gone(r) && !merge[r.id]).length;
  // the cast: people and creatures the notes name, and names already matched to someone in the world
  const cast = things.filter((r) => r.type === "Character" || r.type === "Monster");
  const resolved = job.results.flatMap((r) => r.aliases_merged ?? []);
  const nameOf = (type: string, id: string) => (names[type] ?? []).find((d) => d.id === id)?.name ?? id.split("/")[1];
  const save = async (force = false) => {
    setBusy(true); setErr(null);
    const review: IngestReview = { skip: [...skip], rename, retype, merge };
    try {
      const r = await api.ingestSave(job.id, { ...review, force });
      onSaved({ written: r.written, branch: r.branch });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setStale(true);
      setErr((e as Error).message);
    } finally { setBusy(false); }
  };
  const row = (r: IngestRow) => {
    const why = gone(r);
    const isNew = r.change === "new" && !!r.name;
    const type = retype[r.id] ?? r.type;
    return (
      <li key={r.id} className={cx("flex flex-wrap items-center gap-x-2 gap-y-1 py-1", why && "opacity-45")}>
        <input type="checkbox" className="accent-amber-500" checked={!skip.has(r.id)} disabled={!!why && !skip.has(r.id)}
          onChange={() => toggle(r.id)} aria-label={`Keep ${r.name ?? r.text}`} />
        <Badge tone={r.change === "new" ? "green" : r.change === "ended" ? "red" : "blue"}>{r.change}</Badge>
        {isNew && !why ? (
          <>
            <input aria-label="Its name" className={cx(inputCls, "!w-40 py-0.5 text-xs")} value={rename[r.id] ?? r.name ?? ""}
              onChange={(e) => setRename((o) => ({ ...o, [r.id]: e.target.value }))} disabled={!!merge[r.id]} />
            <select aria-label="What it is" className={cx(inputCls, "!w-auto py-0.5 text-xs")} value={type} disabled={!!merge[r.id]}
              onChange={(e) => { setRetype((o) => ({ ...o, [r.id]: e.target.value })); setMerge(({ [r.id]: _, ...o }) => o); }}>
              {TYPES.map((t) => <option key={t} value={t}>{TYPE_WORD[t]}</option>)}
            </select>
            {r.detail && <span className="text-ink-500">{r.detail}</span>}
            <span className="ml-auto flex items-center gap-1 text-ink-400">
              same as
              <span className="w-40"><RefPicker value={merge[r.id] ?? ""} choices={names[type] ?? []} placeholder="nobody: new"
                onChange={(v) => setMerge(({ [r.id]: _, ...o }) => (v ? { ...o, [r.id]: v } : o))} /></span>
            </span>
          </>
        ) : (
          <>
            <span className="text-ink-400">{r.name ? TYPE_WORD[r.type] ?? ROW_WORD[r.type] ?? r.type : ROW_WORD[r.type] ?? r.type.replace(/Edge$/, "")}</span>
            <span className="min-w-0 flex-1 text-ink-200">{r.text}</span>
          </>
        )}
        {why && why !== "skipped" && <span className="w-full pl-6 text-[11px] text-ink-500">{why}</span>}
        <Lines lines={r.lines} />
      </li>
    );
  };
  return (
    <div className="space-y-2 rounded-lg border border-ink-700 p-3 text-xs">
      <p className="text-sm text-ink-300">Check it before it's saved. Untick anything wrong (what goes with it goes too), fix a
        name or kind, or pick who it already is. This exact list is saved: the notes aren't read again.</p>
      {(!!cast.length || !!resolved.length) && (
        <div className="rounded-md border border-ink-800 bg-ink-950/40 p-2">
          <div className="font-medium uppercase tracking-wide text-ink-400">Cast</div>
          <p className="mt-0.5 text-[11px] text-ink-500">Who the notes name. A name you fix below is kept as another name for them, so later notes find them.</p>
          <ul className="mt-1 flex flex-wrap gap-1.5">
            {cast.map((r) => {
              const fixed = merge[r.id] ? `same as ${nameOf(retype[r.id] ?? r.type, merge[r.id])}` : rename[r.id]?.trim() && rename[r.id].trim() !== r.name ? rename[r.id].trim() : null;
              return (
                <li key={r.id} className={cx("rounded-md border border-ink-800 px-1.5 py-0.5", gone(r) && "line-through opacity-45")}
                  title={[r.detail, r.aliases?.length ? `also called ${r.aliases.join(", ")}` : null, r.lines?.length ? `line ${r.lines.map((l) => l.n).join(", ")}` : null].filter(Boolean).join(" · ")}>
                  <span className="text-ink-200">{r.name}</span>
                  {fixed && <span className="text-ember-300"> → {fixed}</span>}
                  <span className="ml-1 text-ink-500">{r.change === "new" ? (r.type === "Monster" ? "new creature" : "new") : "known"}</span>
                </li>
              );
            })}
            {resolved.map((a, i) => (
              <li key={`a${i}`} className="rounded-md border border-ink-800 px-1.5 py-0.5" title="Matched to someone or something already in the world">
                <span className="text-ink-400">“{a.surface}”</span> <span className="text-ink-200">= {a.canonical}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {!!things.length && <>
        <div className="font-medium uppercase tracking-wide text-ink-400">People, places and things</div>
        <ul className="divide-y divide-ink-900">{things.map(row)}</ul>
      </>}
      {!!rest.length && <>
        <div className="pt-1 font-medium uppercase tracking-wide text-ink-400">Ties, knowledge and events</div>
        <ul className="max-h-72 divide-y divide-ink-900 overflow-auto">{rest.map(row)}</ul>
      </>}
      <ErrorBox error={err} />
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <Button variant="primary" disabled={busy || !kept} onClick={() => save(false)}>
          Save {kept} → {job.branch === "main" ? "canon" : job.branch}
        </Button>
        {stale && <Button variant="ghost" disabled={busy} onClick={() => save(true)}>Save anyway</Button>}
        {busy && <Spinner />}
      </div>
    </div>
  );
}

/** Where in the notes a previewed fact came from: the first line naming it, the rest on hover. A match by name. */
function Lines({ lines }: { lines?: { n: number; text: string }[] }) {
  if (!lines?.length) return null;
  const [first, ...more] = lines;
  return (
    <span className="flex w-full min-w-0 items-baseline gap-1 pl-6 text-[11px] text-ink-500"
      title={lines.map((l) => `Line ${l.n}: ${l.text}`).join("\n")}>
      <Icon of={FileText} className="shrink-0" />
      <span className="shrink-0">line {first.n}{more.length ? ` (+${more.length})` : ""}:</span>
      <span className="truncate italic">{first.text}</span>
    </span>
  );
}
