/** Dungeons across the whole world (Codex, Places: "⛏ Dungeons across the world…"): how many, legendary lairs, the
 * lost civilisation; a preview of every one (kind, flavour, age, where), then one save (backend dungeon/placing.py).
 * The save is one [dm] commit, so History can take it back; it runs in the job tray (it takes minutes). */
import { useState } from "react";
import { createPortal } from "react-dom";
import { api, DungeonsAcross } from "../api";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { confirmWrite } from "./cardParts";
import { GameIcon, Icon, RotateCcw } from "../icons";

export function WorldDungeons({ onClose, onMade }: { onClose: () => void; onMade: () => void }) {
  const [count, setCount] = useState("some");
  const [legendary, setLegendary] = useState(1);
  const [band, setBand] = useState("");
  const [lost, setLost] = useState("");
  const [pv, setPv] = useState<DungeonsAcross | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const body = () => ({ count, legendary, band: band.trim() || null, lost: lost.trim() || null });
  const preview = async () => {
    setBusy(true); setErr(null); setDone(null);
    try { setPv(await api.dungeonsAcross({ ...body(), preview: true })); }
    catch (e) { setErr(String((e as Error)?.message ?? e)); } finally { setBusy(false); }
  };
  const place = async () => {
    if (!pv || !confirmWrite("Placing the dungeons")) return;
    setBusy(true); setErr(null);
    try {
      await api.dungeonsAcross({ ...body(), lost: pv.lost, band: pv.band, seed: pv.seed, preview: false });
      setDone(`Placing ${pv.dungeons.length} dungeons in the background: the job tray shows when they're made (a few minutes). History can take them all back in one go.`);
      setPv(null); onMade();
    } catch (e) { setErr(String((e as Error)?.message ?? e)); } finally { setBusy(false); }
  };
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-2" onClick={onClose}>
      <div className="flex max-h-[92dvh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-ink-600 bg-ink-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Dungeons across the world">
        <div className="border-b border-ink-700 px-4 py-2 font-semibold text-ink-100"><GameIcon name="mining" className="text-ember-300" /> Dungeons across the world</div>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
          <p className="text-xs text-ink-400">Tombs, ruins, warrens, delvers' halls and more, spread over the provinces, each suited to
            its land, with who made it and how long ago. The nearest town knows the way in; legendary lairs are known to every realm.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            <Field label="How many">
              <select className={inputCls} value={count} onChange={(e) => { setCount(e.target.value); setPv(null); }}>
                <option value="few">A few</option><option value="some">Some (one for every two provinces)</option><option value="many">Many</option>
              </select>
            </Field>
            <Field label="Legendary lairs" hint="A dragon, a lich: far from the party, made for a party well above it">
              <select className={inputCls} value={legendary} onChange={(e) => { setLegendary(+e.target.value); setPv(null); }}>
                {[0, 1, 2, 3].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </Field>
            <Field label="Party levels" hint="Blank = round the party's own level">
              <input className={inputCls} value={band} placeholder="e.g. 3-6" maxLength={5} onChange={(e) => { setBand(e.target.value); setPv(null); }} />
            </Field>
            <Field label="A lost civilisation" hint="Its ruins turn up everywhere. Blank = named for you">
              <input className={inputCls} value={lost} maxLength={80} onChange={(e) => { setLost(e.target.value); setPv(null); }} />
            </Field>
          </div>
          <ErrorBox error={err} />
          {done && <p className="text-sm text-emerald-300">{done}</p>}
          {busy && <Spinner />}
          {pv && !busy && (
            <div className="space-y-1">
              <div className="text-xs text-ink-400">{pv.dungeons.length} dungeons for party levels {pv.band}; the lost civilisation: <b>{pv.lost}</b></div>
              <ul className="divide-y divide-ink-800 rounded border border-ink-700">
                {pv.dungeons.map((d) => (
                  <li key={d.name} className="px-2 py-1.5 text-sm">
                    <span className={cx("font-medium", d.legendary ? "text-amber-300" : "text-ink-100")}>{d.name}</span>
                    <span className="ml-2 text-xs text-ink-400">{d.kind}{d.flavour !== "As it is" ? ` · ${d.flavour}` : ""} · {d.age}
                      {d.province ? ` · ${d.province}` : ""}{d.town ? ` · near ${d.town}` : ""} · level {d.party_level}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <div className="flex gap-2 border-t border-ink-700 px-4 py-2">
          <Button variant="ghost" disabled={busy} onClick={onClose}>{done ? "Close" : "Cancel"}</Button>
          <Button className="ml-auto" disabled={busy} onClick={() => void preview()}>{pv ? <><Icon of={RotateCcw} /> Preview again</> : "Preview"}</Button>
          <Button variant="primary" disabled={busy || !pv || !pv.dungeons.length} onClick={() => void place()}>Place them</Button>
        </div>
      </div>
    </div>, document.body);
}
