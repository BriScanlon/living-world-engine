import { useEffect, useState } from "react";
import { api, Branch, Health, IngestJob } from "../api";
import { navigate } from "../route";
import { Badge, Button, Card, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";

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
  const [keepFiles, setKeepFiles] = useState<File[]>([]); // what a preview read, to ingest for real after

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
    try {
      if (files.length) setJob(await api.ingestFiles(files, target, isSession, dayVal, dryRun));
      else setJob(await api.ingestText({ title, text, branch: target, is_session: isSession, in_world_day: dayVal, dry_run: dryRun }));
      if (dryRun) setKeepFiles(files);
      else { setFiles([]); setKeepFiles([]); }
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
        <div className="mt-4 flex items-center gap-3">
          <Button variant="ghost" disabled={!files.length && !text.trim()} onClick={() => submit(true)}
            title="Read the notes and show what they would add, without writing anything">Preview</Button>
          <Button variant="primary" disabled={!files.length && !text.trim()} onClick={() => submit()}>Ingest → {target}</Button>
          <ErrorBox error={error} />
        </div>
      </Card>

      <Card title={job?.dry_run ? "Preview: nothing written yet" : "Ingestion result"} subtitle={job ? <>job <span className="font-mono">{job.id}</span> → {job.branch}</> : "Each file becomes one commit."}>
        {!job ? <p className="text-sm text-ink-400">Entity resolution merges “The Baron” / “Lord Vane” into one canonical node via the alias table and fuzzy matching.</p> : (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <Badge tone={job.status === "complete" ? "green" : job.status === "failed" ? "red" : "ember"}>{job.status}</Badge>
              {job.status === "running" && <Spinner />}
            </div>
            <ErrorBox error={job.error} />
            {previewed && (
              <div className="flex items-center gap-2 text-sm">
                <Button variant="primary" onClick={async () => {
                  setError(null);
                  try {
                    if (keepFiles.length) setJob(await api.ingestFiles(keepFiles, job.branch, isSession, dayVal));
                    else setJob(await api.ingestText({ title, text, branch: job.branch, is_session: isSession, in_world_day: dayVal }));
                    setFiles([]); setKeepFiles([]);
                  } catch (e) { setError((e as Error).message); }
                }}>Looks right: ingest → {job.branch}</Button>
                <span className="text-ink-400">The model reads the notes again, so it may differ a little.</span>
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
                {r.preview && (
                  <ul className="mt-2 max-h-80 space-y-0.5 overflow-auto text-xs">
                    {r.preview.map((p) => (
                      <li key={p.id} className="flex gap-2">
                        <Badge tone={p.change === "new" ? "green" : p.change === "ended" ? "red" : "blue"}>{p.change}</Badge>
                        <span className="text-ink-400">{p.type.replace(/Edge$/, "")}</span>
                        <span className="text-ink-200">{p.text}</span>
                      </li>
                    ))}
                  </ul>
                )}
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
              <Button variant="primary" disabled={!!busy} onClick={() => confirm(`Merge the draft ${b.name} into canon?`) && act(`m${b.id}`, () => api.merge(b.name))}>
                {busy === `m${b.id}` ? <Spinner /> : "Merge into canon"}
              </Button>
              <Button variant="danger" disabled={!!busy} onClick={() => confirm(`Discard the draft ${b.name}?`) && act(`d${b.id}`, () => api.discard(b.name))}>Discard</Button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
