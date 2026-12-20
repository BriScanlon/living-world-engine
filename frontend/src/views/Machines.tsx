import { useCallback, useEffect, useState } from "react";
import { api, Machine, MachineUse, Machines as MachineList, Me } from "../api";
import { Badge, Button, Card, Empty, ErrorBox, modelsText, Spinner } from "../ui";
import { Download, Icon, Plus } from "../icons";

const ago = (t: number) => {
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago`
    : `${Math.round(s / 86400)} days ago`;
};

/** Helper machines (epic #137): other PCs on the network that take work off the server. Admins only. */
export default function Machines({ me }: { me: Me | null }) {
  const [list, setList] = useState<MachineList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState<{ code: string; expires: number } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);

  const load = useCallback(() => {
    api.machines().then((m) => { setList(m); setError(null); }).catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    load();
    const t = window.setInterval(load, 10000);
    return () => window.clearInterval(t);
  }, [load]);

  if (me && !me.admin) return <Empty>Only admins manage helper machines.</Empty>;

  const engine = list?.engine_url || `http://${location.hostname}:8000`;
  const act = async (id: string, f: () => Promise<unknown>) => {
    setBusy(id); setError(null);
    try { await f(); load(); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };
  const newCode = () => act("code", async () => setCode(await api.machineJoinCode()));

  return (
    <div className="space-y-4">
      <Card title="Helper machines"
        subtitle="Other computers on your network that take work off the server: they build the world map's detail, and share their Ollama (the engine's model calls), ComfyUI (the table's paintings) and battle-map workers (the battle-map farm)."
        actions={<Button variant="primary" disabled={busy === "code"} onClick={newCode}><Icon of={Plus} /> Add a machine</Button>}>
        <ErrorBox error={error} />
        {code && <JoinSteps code={code} engine={engine} onClose={() => setCode(null)} />}
        {list && !list.llm.mock && list.llm.servers.length > 1 && (
          <p className="mb-3 text-xs text-ink-400">
            Model calls ({modelsText(list.llm.model, list.llm.models)}) go to the least busy of:{" "}
            {list.llm.servers.map((sv) => `${sv.helper ? sv.name : "the server's own"}${sv.busy ? ` (${sv.busy} now)` : ""}${sv.resting ? " (resting after a failure)" : ""}`).join(", ")}.
          </p>
        )}
        {!list ? <Spinner /> : list.machines.length === 0 ? (
          <Empty>No helper machines yet. Add one to share the work.</Empty>
        ) : (
          <ul className="divide-y divide-ink-800">
            {list.machines.map((m) => (
              <MachineRow key={m.id} m={m} versions={list.versions} llm={list.llm} busy={busy === m.id} removing={removing === m.id}
                onSwitch={() => act(m.id, () => api.setMachine(m.id, !m.enabled))}
                onUse={(use, on) => act(m.id, () => api.setMachineUses(m.id, { [use]: on }))}
                onRemove={() => (removing === m.id
                  ? act(m.id, () => api.removeMachine(m.id)).then(() => setRemoving(null))
                  : setRemoving(m.id))}
                onKeep={() => setRemoving(null)} />
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

function OllamaLine({ o, wanted, mock, off }: { o: NonNullable<Machine["capabilities"]["ollama"]>; wanted: string[]; mock: boolean; off: boolean }) {
  // the engine's models (LLM_MODEL and any per kind of call) this machine has: it takes those calls
  const has = o.serves_models ?? (o.serves ? wanted.slice(0, 1) : []);
  const lacks = wanted.filter((m) => !has.includes(m));
  const why = off && !o.is_server ? "switched off for this machine" : o.is_server ? "the server's own model server (LLM_BASE_URL)"
    : !o.reachable ? "the server can't reach it: set OLLAMA_HOST=0.0.0.0 on that machine and restart Ollama"
    : has.length === 0 ? `it doesn't have ${wanted.join(" or ")}: ollama pull ${wanted[0]}`
    : mock ? "takes calls once the engine runs the real model (MOCK_LLM=false)"
    : lacks.length === 0 ? "takes the engine's model calls"
    : `takes the calls for ${has.join(", ")} (not ${lacks.join(", ")}: ollama pull ${lacks[0]})`;
  const ok = o.reachable && has.length > 0 && (!off || o.is_server);
  return (
    <div className="text-xs text-ink-400">
      <span className={ok ? "text-emerald-300" : "text-ember-300"}>Ollama</span>
      {" "}· {o.models.length} model{o.models.length === 1 ? "" : "s"} · {why}
    </div>
  );
}

function ComfyLine({ c, off }: { c: NonNullable<Machine["capabilities"]["comfyui"]>; off: boolean }) {
  const why = off ? "switched off for this machine" : !c.reachable ? "the server can't reach it: start ComfyUI with --listen on that machine"
    : !c.shared ? "not sent to the table (no tabletop linked, or COMFY_POOL=false)"
    : "paints maps, portraits and studio packs when it's the least busy with the models a job needs";
  const ckpts = c.models?.checkpoints;
  return (
    <div className="text-xs text-ink-400">
      <span className={c.shared ? "text-emerald-300" : "text-ember-300"}>ComfyUI</span>
      {c.gpu ? ` · ${c.gpu}${c.vram_gb ? ` (${c.vram_gb} GB)` : ""}` : ""}
      {ckpts !== undefined ? ` · ${ckpts} checkpoint${ckpts === 1 ? "" : "s"}` : ""} · {why}
    </div>
  );
}

const USES: { use: MachineUse; label: string; what: string }[] = [
  { use: "cpu", label: "World building", what: "builds areas of the world map (CPU)" },
  { use: "ollama", label: "Ollama", what: "takes the engine's model calls" },
  { use: "comfyui", label: "ComfyUI", what: "paints for the table: maps, portraits, battle maps" },
  { use: "battlemap", label: "Battle maps", what: "renders battle maps in Blender (its battle-map worker)" },
];

/** What the machine may be given, each one switched on or off. */
function UseSwitches({ m, busy, onUse }: { m: Machine; busy: boolean; onUse: (use: MachineUse, on: boolean) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 pt-1 text-xs">
      <span className="text-ink-500">Give it:</span>
      {USES.map(({ use, label, what }) => {
        const has = use === "cpu" ? true : !!m.capabilities[use];
        const own = use === "ollama" && m.capabilities.ollama?.is_server;
        const title = !has ? `${label} wasn't found on it (it's looked for every minute)`
          : own ? "This is the server's own Ollama (LLM_BASE_URL): the server always uses it; switching it here only stops it being counted twice"
          : `${what}`;
        return (
          <label key={use} title={title} className={`flex items-center gap-1.5 ${has ? "text-ink-200" : "text-ink-600"} ${busy || !m.enabled ? "" : "cursor-pointer"}`}>
            <input type="checkbox" className="accent-emerald-400" disabled={busy || !m.enabled}
              checked={m.uses[use]} onChange={(e) => onUse(use, e.target.checked)} />
            {label}{!has && " (not found)"}{own && " (the server's own)"}
          </label>
        );
      })}
    </div>
  );
}

function BattlemapLine({ b, off }: { b: NonNullable<Machine["capabilities"]["battlemap"]>; off: boolean }) {
  const why = off ? "switched off for this machine"
    : !b.reachable ? "the server can't reach it: let port 8095 through that machine's firewall"
    : !b.ok ? `it can't render yet: ${!b.blender ? "no Blender" : !b.assets ? "no textures and models" : "see its log"}`
    : b.gpu === null ? "checking which graphics card Blender can use…"
    : b.farm === false ? "no graphics card Blender can use, so a map would take most of an hour: kept out (set \"battlemap_cpu\": true in its helper.json to use it anyway)"
    : !b.shared ? "not sent to the table (no tabletop linked, or BATTLEMAP_FARM=false)"
    : "renders battle maps when it's the least busy worker";
  return (
    <div className="text-xs text-ink-400">
      <span className={b.shared ? "text-emerald-300" : "text-ember-300"}>Battle maps</span>
      {` · ${b.lanes} lane${b.lanes === 1 ? "" : "s"}${b.device && b.device !== "NONE" ? ` · ${b.device}` : b.gpu === false ? " · processor only" : ""}${b.comfy ? " · paints on its own ComfyUI" : ""}`} · {why}
    </div>
  );
}

function MachineRow({ m, versions, llm, busy, removing, onSwitch, onUse, onRemove, onKeep }: {
  m: Machine; versions: MachineList["versions"]; llm: MachineList["llm"]; busy: boolean; removing: boolean;
  onSwitch: () => void; onUse: (use: MachineUse, on: boolean) => void; onRemove: () => void; onKeep: () => void;
}) {
  const cpu = m.capabilities.cpu;
  const behind = m.version.block !== undefined && (m.version.block !== versions.block || m.version.frame !== versions.frame);
  const older = !behind && m.version.code !== undefined && m.version.code !== versions.code;
  return (
    <li className="flex flex-wrap items-start gap-3 py-3">
      <span aria-hidden className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${!m.enabled ? "bg-ink-600" : m.online ? "bg-emerald-400" : "bg-rose-400"}`} />
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-ink-100">{m.name}</span>
          {!m.enabled ? <Badge>switched off</Badge> : m.online ? <Badge tone="green">online</Badge>
            : <Badge tone="red">offline · {ago(m.last_seen)}</Badge>}
          {m.version.updating && m.online ? <Badge tone="ember" title="It's fetching the server's code and will start again">updating…</Badge>
            : (behind || older) && m.version.updates && !m.version.update_error
              ? <Badge tone="slate" title="It updates itself to the server's code once its current work is done">update pending</Badge>
              : <>
                  {behind && <Badge tone="ember" title="It runs older code and can't update itself: it's given no work until it's started again with today's helper (from then on it keeps itself up to date), or its installer is run again">needs update</Badge>}
                  {older && <Badge tone="slate" title="Its code differs from the server's and it can't update itself, but it can still do the work: start it again with today's helper (from then on it keeps itself up to date), or run its installer again">older code</Badge>}
                </>}
          {m.version.update_error && <Badge tone="red" title={m.version.update_error}>update failed</Badge>}
        </div>
        <div className="text-xs text-ink-400">
          {cpu ? `${cpu.os} · ${cpu.cores} cores, ${cpu.workers} at work · ${cpu.tippecanoe ? "makes its own map tiles" : "map tiles made on the server"}` : "—"}
          {m.added_by ? ` · added by ${m.added_by}` : ""}
        </div>
        {m.capabilities.ollama && <OllamaLine o={m.capabilities.ollama} wanted={[...new Set(Object.values(llm.models ?? { x: llm.model }))]} mock={llm.mock} off={!m.uses.ollama} />}
        {m.capabilities.comfyui && <ComfyLine c={m.capabilities.comfyui} off={!m.uses.comfyui} />}
        {m.capabilities.battlemap && <BattlemapLine b={m.capabilities.battlemap} off={!m.uses.battlemap} />}
        <UseSwitches m={m} busy={busy} onUse={onUse} />
        {m.jobs.length > 0 && (
          <div className="text-xs text-ink-300">
            Building {m.jobs.map((j) => j.block ? `${j.slug} area ${j.block}` : j.kind).join(", ")}
          </div>
        )}
      </div>
      <div className="flex gap-2">
        <Button disabled={busy} onClick={onSwitch}>{m.enabled ? "Switch off" : "Switch on"}</Button>
        {removing ? (
          <>
            <Button variant="danger" disabled={busy} onClick={onRemove}>Remove it</Button>
            <Button onClick={onKeep}>Keep</Button>
          </>
        ) : <Button disabled={busy} onClick={onRemove}>Remove…</Button>}
      </div>
    </li>
  );
}

function JoinSteps({ code, engine, onClose }: { code: { code: string; expires: number }; engine: string; onClose: () => void }) {
  const [maps, setMaps] = useState(false);  // #159: it renders battle maps too
  const linux = `curl -fsSL ${engine}/api/agents/install.sh | sudo sh -s -- --join ${code.code}${maps ? " --battlemap" : ""}`;
  const msi = maps ? "lwe-helper-battlemaps.msi" : "lwe-helper.msi";
  const byHand = `python -m helper --engine ${engine} --join ${code.code}`;
  return (
    <div className="mb-4 space-y-2 rounded-lg border border-ember-600/40 bg-ember-600/10 p-3 text-sm text-ink-200">
      <div className="flex items-start justify-between gap-3">
        <div>
          Join code <code className="rounded bg-ink-900 px-1.5 py-0.5 text-ember-300">{code.code}</code>, good once,
          until {new Date(code.expires * 1000).toLocaleString()}.
        </div>
        <Button onClick={onClose}>Done</Button>
      </div>
      <label className="flex items-start gap-2 text-xs text-ink-300">
        <input type="checkbox" className="mt-0.5 accent-emerald-400" checked={maps} onChange={(e) => setMaps(e.target.checked)} />
        <span>
          <b className="text-ink-200">It renders battle maps too</b>: also installs Blender, its textures and models
          (about 650 MB) and runs a battle-map worker, so the machine joins the battle-map farm. Best on a machine with a
          graphics card; painting goes to a ComfyUI on the network.
        </span>
      </label>
      <p className="text-xs text-ink-400">
        <b className="text-ink-200">Linux</b> (Debian, Ubuntu, Fedora…): installs Python if needed, the engine's code
        and a <code>lwe-helper</code> service that starts with the machine. Run it again later to update.
      </p>
      <pre className="overflow-x-auto rounded bg-ink-950 p-2 text-xs text-ink-100">{linux}</pre>
      <p className="text-xs text-ink-400">
        <b className="text-ink-200">Windows</b> (10, 11, Server 2019 or later): download the installer, copy it to the
        machine and double-click it. It has this join code inside, so use it on one machine only. It installs its own
        Python, the engine's code and an "LWE Helper" task that starts with the machine; uninstall it from Apps.
      </p>
      <a
        className="inline-block rounded bg-ember-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-ember-500"
        href={`/api/machines/helper.msi?code=${encodeURIComponent(code.code)}${maps ? "&battlemap=true" : ""}`}
        download={msi}
      >
        <Icon of={Download} /> Windows installer (.msi)
      </a>
      <p className="text-xs text-ink-400">
        By hand anywhere: from a copy of this app's code with Python 3.11 or later and
        {" "}<code>pip install -r backend/requirements-helper.txt</code>, in the <code>backend</code> folder:
      </p>
      <pre className="overflow-x-auto rounded bg-ink-950 p-2 text-xs text-ink-100">{byHand}</pre>
    </div>
  );
}
