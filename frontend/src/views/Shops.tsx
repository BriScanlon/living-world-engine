/** A settlement's shops on its card (DM view): generated from its size, plan and fortunes (backend atlas/shops.py),
 * the first few of each kind with keeper and stock. "Make it real" founds one in the world (keeper, workers, stock);
 * "The party sells loot" records a sale the town can afford (simulation/economy.py: it lifts the town). */
import { useEffect, useState } from "react";

import { api, type SaleResult, type ShopSheet } from "../api";
import { Button, ErrorBox, Spinner, cx, inputCls } from "../ui";
import { confirmWrite, useWritable } from "./cardParts";

const FORTUNE_TONE: Record<string, string> = {
  thriving: "text-emerald-300", steady: "text-ink-200", poor: "text-amber-300", ruined: "text-rose-300",
};

export function ShopsPanel({ place, branch, day, go, onChanged }: {
  place: string; branch: string; day: number | null; go: (id: string) => void; onChanged: () => void;
}) {
  const [sheet, setSheet] = useState<ShopSheet | null>(null);
  const writable = useWritable();
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [gp, setGp] = useState("");
  const [what, setWhat] = useState("");
  const [magic, setMagic] = useState(false);
  const [black, setBlack] = useState(false);
  const [sold, setSold] = useState<SaleResult | null>(null);

  const load = () => {
    setErr(null);
    api.shops(place, branch, day).then(setSheet, (e) => setErr(String(e?.message ?? e)));
  };
  useEffect(load, [place, branch, day]);

  const makeReal = async (kind: string, index: number, name: string) => {
    if (!(await confirmWrite(`Making ${name} real`))) return;
    setBusy(`${kind}:${index}`);
    try {
      const made = await api.shopReal({ place, kind, index, branch, day });
      onChanged();
      go(made.id);
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  };

  const sell = async () => {
    const n = Math.round(Number(gp));
    if (!n || n <= 0 || !(await confirmWrite("Recording the sale"))) return;
    setBusy("sell");
    setErr(null);
    try {
      setSold(await api.sell({ place, gp: n, what: what.trim(), branch, day, magic, black_market: magic && black }));
      setGp("");
      setWhat("");
      setMagic(false);
      setBlack(false);
      load();
      onChanged();
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  };

  if (err && !sheet) return <ErrorBox error={err} />;
  if (!sheet) return <Spinner />;
  const pct = Math.round(sheet.price_change * 100);
  return (
    <div className="space-y-3 text-sm">
      <p className="text-ink-300">
        <span className={cx("font-medium", FORTUNE_TONE[sheet.fortunes])}>{sheet.fortunes}</span>
        {sheet.prosperity != null && <span className="font-mono text-xs text-ink-400"> ({sheet.prosperity})</span>}
        {" · "}prices {pct === 0 ? "as the book" : pct > 0 ? `+${pct}%` : `${pct}%`}
        {" · "}serves about {sheet.catchment.toLocaleString()} people
        {!!sheet.boom && <span className="text-amber-300" title="Coin from loot spent here lately has put prices up"> · loot money: +{Math.round(sheet.boom * 100)}%</span>}
      </p>
      {sheet.supply && Object.values(sheet.supply).some((v) => v !== "usual") && (
        <p className="text-xs text-ink-400" title="From what the province's land produces for its people: plentiful is cheaper and fuller, scarce dearer and thin">
          Local supply:{" "}
          {Object.entries(sheet.supply).filter(([, v]) => v !== "usual").map(([m, v], i) => (
            <span key={m}>{i > 0 && ", "}<span className={v === "plentiful" ? "text-emerald-300" : "text-rose-300"}>{m} {v}</span></span>
          ))}
        </p>
      )}
      <ErrorBox error={err} />
      <ul className="space-y-1">
        {sheet.kinds.map((k) => (
          <li key={k.kind}>
            <span className="text-ink-100">{k.label}</span>
            <span className="text-ink-400"> × {k.count}</span>
            <ul className="ml-3 mt-1 space-y-1">
              {k.shops.map((s) => {
                const id = `${s.kind}:${s.index}`;
                return (
                  <li key={id}>
                    <button type="button" className="text-left text-ember-300 hover:underline"
                      onClick={() => setOpen(open === id ? null : id)}>
                      {s.name}
                    </button>
                    <span className="text-xs text-ink-400"> · {s.keeper}</span>
                    {open === id && (
                      <div className="mt-1 rounded-lg border border-ink-800 bg-ink-950/40 p-2">
                        {s.stock.length ? (
                          <table className="w-full text-xs">
                            <tbody>
                              {s.stock.map((l) => (
                                <tr key={l.key}>
                                  <td className="text-ink-200">{l.name}</td>
                                  <td className="text-right font-mono text-ink-300">{l.price}</td>
                                  <td className="pl-2 text-right text-ink-400">×{l.count}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        ) : <p className="text-xs text-ink-400">The shelves are bare this week.</p>}
                        {writable && <>
                          <Button className="mt-2" disabled={busy === id} onClick={() => makeReal(s.kind, s.index, s.name)}>
                            {busy === id ? "Making…" : "Make it real"}
                          </Button>
                          <p className="mt-1 text-xs text-ink-400">Adds the shop in {sheet.name}, its keeper, staff and stock.</p>
                        </>}
                      </div>
                    )}
                  </li>
                );
              })}
              {k.count > k.shops.length && <li className="text-xs text-ink-400">and {k.count - k.shops.length} more</li>}
            </ul>
          </li>
        ))}
      </ul>
      {writable && <div className="rounded-lg border border-ink-800 p-2">
        <p className="mb-1 text-ink-200">The party sells loot here</p>
        <div className="flex flex-wrap gap-2">
          <input aria-label="Gold for the loot" className={cx(inputCls, "w-24")} inputMode="numeric" placeholder="gp" value={gp}
            onChange={(e) => setGp(e.target.value.replace(/[^0-9]/g, ""))} />
          <input aria-label="What is sold" className={cx(inputCls, "min-w-0 flex-1")} placeholder="what (optional)" value={what}
            onChange={(e) => setWhat(e.target.value)} />
          <Button disabled={!gp || busy === "sell"} onClick={sell}>{busy === "sell" ? "Selling…" : "Sell"}</Button>
        </div>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-300">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={magic} onChange={(e) => setMagic(e.target.checked)} /> It's magic
          </label>
          {magic && (
            <label className="flex items-center gap-1.5" title="Where the holder shuns magic: a secret sale, no lift for the town, and a chance the holder hears of it">
              <input type="checkbox" checked={black} onChange={(e) => setBlack(e.target.checked)} /> On the black market
            </label>
          )}
        </div>
        {sold && (
          <p className="mt-1 text-xs text-emerald-300">
            {sold.black_market
              ? `Sold on the black market for ${sold.gp} gp${sold.caught ? ", and word of it reached the holder" : ", quietly"}. `
              : <>Sold for {sold.gp} gp; {sheet.name} {sold.prosperity && sold.prosperity.after > sold.prosperity.before ? "is the richer for it" : "took it"}
                {sold.toll && ` (the holder's cut: ${sold.toll.gp} gp)`}. </>}
            It can pay about {sold.left} gp more this month.
          </p>
        )}
      </div>}
    </div>
  );
}
