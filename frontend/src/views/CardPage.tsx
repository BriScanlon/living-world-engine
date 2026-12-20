// A thing's card without the globe (#250): the same card as the World page's (views/atlas/PlaceCard.tsx, its tabs
// and editors), on its own page (`#/card/<id>`) or in the codex's side panel. Nothing here loads MapLibre, so it
// opens at once on a phone; "Show on the map" goes to the World page with the card open there.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, AtlasView, PlaceDetail } from "../api";
import { ask, toast } from "../dialogs";
import { CardRoute, format, navigate } from "../route";
import { Button, cx, ErrorBox, Spinner } from "../ui";
import { setConfirmWrite, Writable } from "./cardParts";
import { Ended } from "./EndIt";
import { CardTab, branchLabel, plural } from "./atlas/CardParts";
import { PlaceCard } from "./atlas/PlaceCard";
import { ArrowLeft, ExternalLink, Icon } from "../icons";

/** One card, loaded by id. ``mode`` page: following a name opens its own page (the browser's Back returns);
 * panel: it opens in the same panel, with the card's own Back; ``pageLink`` adds a link to the card's own page. */
export function CardView({ id, branch, day, view = "dm", writable, mode, onClose, pageLink }: {
  id: string; branch: string; day: number | null; view?: AtlasView; writable: boolean;
  mode: "page" | "panel"; onClose: () => void; pageLink?: boolean;
}) {
  const [cur, setCur] = useState(id);
  const [trail, setTrail] = useState<string[]>([]);
  useEffect(() => { setCur(id); setTrail([]); }, [id]);
  const [detail, setDetail] = useState<PlaceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [today, setToday] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [marching, setMarching] = useState(false);
  const [ending, setEnding] = useState(false);
  const [cardTab, setCardTab] = useState<CardTab>("about");

  useEffect(() => {
    api.meta(branch).then((m) => setToday(m.current_day)).catch(() => setToday(null));
  }, [branch]);
  // a change on a past day rewrites what follows it: ask first, as the atlas does
  useEffect(() => {
    setConfirmWrite((what) => {
      if (day === null || today === null || day >= today) return true;
      return ask({
        title: `${what} in the past?`,
        body: `This changes ${branchLabel(branch)} from day ${day} on, ${plural(today - day, "day")} before today `
          + `(day ${today}). Everything after it is rewritten to follow.`,
        yes: "Go ahead",
      });
    });
    return () => setConfirmWrite(() => true);
  }, [branch, day, today]);

  const asked = useRef(0);  // a later request's answer wins
  const openDetail = useCallback((which: string) => {
    const n = ++asked.current;
    setError(null);
    api.place(which, branch, day, view)
      .then((d) => { if (n === asked.current) setDetail(d); })
      .catch((e) => { if (n === asked.current) setError((e as Error).message); });
  }, [branch, day, view]);
  useEffect(() => { openDetail(cur); }, [cur, openDetail]);
  useEffect(() => { setCardTab("about"); setEditing(false); setMarching(false); setEnding(false); }, [cur]);

  const follow = (to: string) => {
    if (mode === "page") {
      navigate({ page: "card", id: to, day: day ?? undefined, forecast: branch !== "main" ? branch : undefined,
                 view: view === "party" ? "party" : undefined });
      return;
    }
    setTrail((t) => [...t, cur]);
    setCur(to);
  };
  const back = () => {
    const prev = trail[trail.length - 1];
    setTrail((t) => t.slice(0, -1));
    if (prev) setCur(prev);
  };
  // the End… flow closes the card; its notice (with Undo) is a toast, which outlives the card
  const setEnded = (v: React.SetStateAction<(Ended & { undoing?: boolean; error?: string }) | null>) => {
    const e = typeof v === "function" ? v(null) : v;
    if (!e) return;
    toast(e.text, {
      undo: e.commit ? async () => {
        try { await api.undoEdit(e.commit!, e.branch); toast("Undone."); }
        catch (err) { toast(`Couldn't undo it: ${(err as Error).message}`, { tone: "error" }); }
      } : undefined,
    });
  };
  const toToday = () => {
    if (mode === "page") navigate({ page: "card", id: cur, forecast: branch !== "main" ? branch : undefined,
                                    view: view === "party" ? "party" : undefined }, true);
  };

  if (error && !detail) return <ErrorBox error={error} />;
  if (!detail) return <div className="flex items-center gap-2 text-sm text-ink-400"><Spinner /> Opening the card…</div>;
  const dmWrite = detail.view !== "party" && writable;
  return (
    <Writable.Provider value={writable}>
      <ErrorBox error={error} />
      {pageLink && (
        <div className="mb-1 flex justify-end">
          <a href={format({ page: "card", id: detail.id, day: day ?? undefined, forecast: branch !== "main" ? branch : undefined })}
            className="text-xs text-ink-400 hover:text-ember-300">Open on its own page <Icon of={ExternalLink} /></a>
        </div>
      )}
      <PlaceCard layout="page" detail={detail} trail={trail} setTrail={setTrail} back={back} dmWrite={dmWrite}
        editing={editing} setEditing={setEditing} marching={marching} setMarching={setMarching}
        ending={ending} setEnding={setEnding} setEnded={setEnded} closeDetail={onClose}
        branch={branch} day={day} today={today} toToday={toToday} load={async () => openDetail(cur)}
        openDetail={openDetail} cardTab={cardTab} setCardTab={setCardTab} follow={follow} view={view}
        writable={writable}
        onShowOnMap={() => navigate({ page: "world", place: detail.id, day: day ?? undefined,
                                      forecast: branch !== "main" ? branch : undefined })} />
    </Writable.Provider>
  );
}

/** ``#/card/<id>``: the card on a page of its own. */
export default function CardPage({ route, writable }: { route: CardRoute; writable: boolean }) {
  const branch = route.forecast ?? "main";
  const view: AtlasView = route.view ?? "dm";
  const close = () => {
    // back to wherever it was opened from; a card opened from a bookmark goes to the codex
    if (window.history.length > 1) window.history.back();
    else navigate({ page: "codex", tab: "people" });
  };
  const setView = (v: AtlasView) => navigate({ ...route, view: v === "party" ? "party" : undefined }, true);
  return (
    <div className="mx-auto max-w-3xl space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-400">
        <Button variant="ghost" className="py-1" onClick={close}><Icon of={ArrowLeft} /> Back</Button>
        <span>Showing {branchLabel(branch)}{route.day !== undefined ? ` · as of day ${route.day}` : ""}</span>
        <div role="group" aria-label="Whose view" className="ml-auto flex overflow-hidden rounded-md ring-1 ring-ink-700">
          {(["dm", "party"] as const).map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)}
              className={cx("tap px-2.5 py-1", view === v ? "bg-ink-800 text-ember-300" : "text-ink-400 hover:text-ink-200")}>
              {v === "dm" ? "DM view" : "What the party knows"}
            </button>
          ))}
        </div>
      </div>
      <CardView key={`${branch}|${route.id}`} id={route.id} branch={branch} day={route.day ?? null} view={view}
        writable={writable} mode="page" onClose={close} />
    </div>
  );
}
