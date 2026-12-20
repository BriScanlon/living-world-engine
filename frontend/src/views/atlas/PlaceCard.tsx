import { useEffect } from "react";
import { DungeonCard } from "../DungeonWizard";
import { ShopsPanel } from "../Shops";
import type { Map as MlMap } from "maplibre-gl";
import { AtlasView, PlaceDetail } from "../../api";
import { Follow } from "../cardParts";
import MotivesEditor from "../Motives";
import EndIt, { Ended } from "../EndIt";
import { accuracyTone, Badge, Button, Card, cx } from "../../ui";
import { PLACE_ICONS_FROM, NOT_MOVED } from "./kinds";
import { OutputLine, PurseLine, TravelInfo, PartyMark, Section, TableLink, CardTab, DESIRE, cardTabs, CardTabs, Relationships, LastEdit, MARCHERS, MarchTo, WriteBar } from "./CardParts";
import { TownPlanView, ReplaceWizardVersion } from "./TownPlans";
import { AtPlace } from "./AtPlace";
import { TiesEditor, KnowsEditor } from "./Ties";
import { AddPlace, EditDoc } from "./EditDoc";
import { ArrowLeft, Icon, MapPin, X } from "../../icons";

/** The open card (a place, person, faction, thing...): its buttons, its tabs, and on phones a sheet over the map.
 * Needs no map: ``layout="page"`` draws it in the page's flow (the card page, the codex's side panel), without the
 * phone sheet; without ``mapRef``/``setMoving`` there is no Move; ``onShowOnMap`` adds "Show on the map". */
export function PlaceCard({ detail, trail, setTrail, back, dmWrite, editing, setEditing, mapRef, setAdding, setMoving,
  marching, setMarching, ending, setEnding, setEnded, closeDetail, branch, day, today, toToday, load, openDetail,
  cardTab, setCardTab, follow, view, writable, sheetTall = false, setSheetTall, layout = "sheet", onShowOnMap }: {
  detail: PlaceDetail;
  trail: string[];
  setTrail: React.Dispatch<React.SetStateAction<string[]>>;
  back: () => void;
  dmWrite: boolean;
  editing: boolean;
  setEditing: React.Dispatch<React.SetStateAction<boolean>>;
  mapRef?: React.MutableRefObject<MlMap | null>;
  setAdding?: (at: { lon: number; lat: number } | null) => void;
  setMoving?: (moving: { id: string; name: string; lon: number; lat: number } | null) => void;
  marching: boolean;
  setMarching: React.Dispatch<React.SetStateAction<boolean>>;
  ending: boolean;
  setEnding: React.Dispatch<React.SetStateAction<boolean>>;
  setEnded: React.Dispatch<React.SetStateAction<(Ended & { undoing?: boolean; error?: string }) | null>>;
  closeDetail: () => void;
  branch: string;
  day: number | null;
  today: number | null;
  toToday: () => void;
  load: (again?: unknown) => Promise<void>;
  openDetail: (id: string) => void;
  cardTab: CardTab;
  setCardTab: (tab: CardTab) => void;
  follow: (id: string) => void;
  view: AtlasView;
  writable: boolean;
  sheetTall?: boolean;
  setSheetTall?: React.Dispatch<React.SetStateAction<boolean>>;
  /** sheet: a sheet over the map on phones, beside it on wide screens; page: in the page's flow */
  layout?: "sheet" | "page";
  /** "Show on the map": open it on the World page */
  onShowOnMap?: () => void;
}) {
  const sheet = layout === "sheet";
  const tabs = cardTabs(detail);
  const open = tabs.find((t) => t.id === cardTab);
  useEffect(() => { if (!open || open.off) setCardTab("about"); });  // the view changed under a tab that no longer applies
  return (
            <div className={!sheet ? undefined : cx("fixed inset-x-0 bottom-[var(--tabbar)] z-30 overflow-y-auto overscroll-contain rounded-t-2xl bg-ink-900 shadow-2xl shadow-black/60 xl:static xl:bg-transparent xl:z-auto xl:max-h-none xl:overflow-visible xl:rounded-none xl:shadow-none",
              sheetTall ? "max-h-[calc(100dvh-var(--tabbar)-env(safe-area-inset-top)-0.5rem)]" : "max-h-[45dvh]")}>
            {sheet && <button type="button" onClick={() => setSheetTall?.((t) => !t)}
              aria-label={sheetTall ? "Show less of the card" : "Show more of the card"} aria-expanded={sheetTall}
              className="sticky top-0 z-10 flex h-7 w-full items-center justify-center rounded-t-2xl bg-ink-900 xl:hidden">
              <span className="h-1 w-10 rounded-full bg-ink-600" />
            </button>}
            <Card className={sheet ? "rounded-t-none border-t-0 xl:rounded-t-xl xl:border-t" : undefined} title={detail.name} subtitle={[detail.type, typeof detail.fields?.role === "string" ? detail.fields.role : null, detail.kind, detail.population ? `pop. ${detail.population.toLocaleString()}` : null].filter(Boolean).join(" · ")}
              actions={<>
                {!!trail.length && <Button variant="ghost" onClick={back} title="Back to what was open before"><Icon of={ArrowLeft} /> Back</Button>}
                {dmWrite && !!Object.keys(detail.editable ?? {}).length && (
                  <Button variant="ghost" onClick={() => setEditing((e) => !e)}>{editing ? "Cancel" : "Edit"}</Button>
                )}
                {onShowOnMap && (
                  <Button variant="ghost" title="Open it on the World page's map" onClick={onShowOnMap}><Icon of={MapPin} /> Show on the map</Button>
                )}
                {dmWrite && mapRef && setMoving && detail.editable?.lon && !NOT_MOVED.includes(detail.kind ?? "") && (
                  <Button variant="ghost" title="Drag its pin to where it stands on the map"
                    onClick={() => {
                      const c = mapRef.current?.getCenter();
                      const lon = typeof detail.fields?.lon === "number" ? detail.fields.lon : c?.lng ?? 0;
                      const lat = typeof detail.fields?.lat === "number" ? detail.fields.lat : c?.lat ?? 0;
                      setAdding?.(null);
                      setMoving({ id: detail.id, name: detail.name, lon, lat });
                      mapRef.current?.easeTo({ center: [lon, lat], zoom: Math.max(mapRef.current.getZoom(), PLACE_ICONS_FROM) });
                    }}>Move</Button>
                )}
                {dmWrite && MARCHERS.includes(detail.type) && !editing && (
                  <Button variant="ghost" title="Send it along the roads to a place: it arrives days later, at its pace"
                    onClick={() => setMarching((m) => !m)}>{marching ? "Stay" : "March…"}</Button>
                )}
                {dmWrite && !!detail.endings?.length && !editing && (
                  <Button variant="ghost" title="A death, a departure, a faction disbanded, a place destroyed…"
                    onClick={() => setEnding((e) => !e)}>{ending ? "Keep" : "End…"}</Button>
                )}
                <Button variant="ghost" aria-label="Close the card" onClick={() => { closeDetail(); setTrail([]); setEditing(false); }}><Icon of={X} /></Button>
              </>}>
              {dmWrite && <WriteBar branch={branch} day={day} today={today} onToday={toToday} />}
              {marching && (
                <MarchTo key={detail.id} detail={detail} branch={branch} day={day} onCancel={() => setMarching(false)}
                  onDone={() => { setMarching(false); openDetail(detail.id); load(); }} />
              )}
              {ending && (
                <EndIt key={detail.id} detail={detail} branch={branch} day={day} onCancel={() => setEnding(false)}
                  onEnded={(e) => { setEnded(e); closeDetail(); setTrail([]); load(); }} />
              )}
              {editing && detail.editable && (
                <EditDoc detail={detail} branch={branch} day={day} onCancel={() => setEditing(false)}
                  bar={<WriteBar branch={branch} day={day} today={today} onToday={toToday} />}
                  onSaved={() => { setEditing(false); openDetail(detail.id); load(); }} />
              )}
              <CardTabs tabs={tabs} tab={cardTab} onTab={setCardTab} />
              {cardTab === "about" && <>
                {detail.view === "party" && (
                  <p className="mb-1 text-xs text-ember-300">
                    {detail.party?.here ? "The party is here. " : ""}
                    {detail.party?.state === "visited" ? "The party has been here." : "The party has only heard of this place."}
                  </p>
                )}
                {detail.last_edit && dmWrite && (
                  <LastEdit edit={detail.last_edit} branch={branch} onUndone={() => { openDetail(detail.id); load(); }} />
                )}
                {detail.description && <p className="text-sm text-ink-300">{detail.description}</p>}
                {detail.on_road && (
                  <p className="mt-1 text-sm text-amber-200">
                    On the road to <Follow id={detail.on_road.to.id} name={detail.on_road.to.name} go={follow} />
                    {detail.on_road.from && <> from <Follow id={detail.on_road.from.id} name={detail.on_road.from.name} go={follow} /></>}
                    <span className="text-ink-400"> · set out d{detail.on_road.set_out}, arrives d{detail.on_road.arrives}{detail.on_road.pace ? ` (${detail.on_road.pace} pace)` : ""}</span>
                  </p>
                )}
                {detail.watching && (
                  <p className="mt-1 text-sm text-violet-300">
                    Watching <Follow id={detail.watching.town.id} name={detail.watching.town.name} go={follow} />: what happens there
                    reaches {detail.watching.faction.name} {detail.watching.late ? `${detail.watching.late} day${detail.watching.late === 1 ? "" : "s"} later` : "the same day"}.
                    <span className="text-ink-400"> The town's holder may catch them.</span>
                  </p>
                )}
                {detail.strength && detail.type === "Company" && (
                  <p className="mt-1 text-xs text-ink-400" title={detail.strength.units.join(", ")}>
                    Strength <span className="font-mono text-ink-200">{detail.strength.strength}</span> · {detail.strength.units.slice(0, 3).join(", ")}
                  </p>
                )}
                {detail.purse && view === "dm" && <PurseLine purse={detail.purse} />}
                {detail.output && view === "dm" && <OutputLine output={detail.output} />}
                {detail.summary && <p className="text-sm text-ink-300">{detail.day != null && <span className="mr-1 font-mono text-xs text-ink-400">d{detail.day}</span>}{detail.summary}</p>}
                <div className="mt-2 space-y-1 text-sm">
                  {detail.controller && <div><span className="text-ink-400">Held by</span> <Follow id={detail.controller.id} name={detail.controller.name} go={follow} /></div>}
                  {detail.province && <div><span className="text-ink-400">Province</span> <Follow id={detail.province.id} name={detail.province.name} go={follow} /></div>}
                  {detail.links?.map((l, i) => (
                    <div key={`${l.label}-${l.id}-${i}`}><span className="text-ink-400">{l.label}</span> <Follow id={l.id} name={l.name} go={follow} />{l.note && <span className="text-ink-400"> · {l.note}</span>}</div>
                  ))}
                </div>
                {!!detail.whereabouts?.length && <Section title="Whereabouts">{detail.whereabouts.map((p, i) => (
                  <li key={i} className={cx(day !== null && p.from <= day && (p.to === null || day < p.to) && "font-medium")}>
                    <span className="font-mono text-xs text-ink-400">{p.to === null ? `since d${p.from}` : `d${p.from}–${p.to}`}</span>{" "}
                    <Follow id={p.id} name={p.name} go={follow} />
                  </li>
                ))}</Section>}
                {!!detail.desires?.length && <Section title="Wants, needs and fears">{detail.desires.map((d, i) => (
                  <li key={i}><Badge tone={d.kind === "FEARS" ? "violet" : d.kind === "NEEDS" ? "ember" : "blue"}>{DESIRE[d.kind] ?? d.kind}</Badge>{" "}
                    {d.target ? <Follow id={d.target.id} name={d.target.name} go={follow} /> : <span className="text-ink-200">{d.text}</span>}
                    {d.target && d.text && <span className="text-ink-400"> · {d.text}</span>}
                  </li>
                ))}</Section>}
                {!!detail.relationships?.length && detail.view === "party" && <Relationships rel={detail.relationships} name={detail.name} go={follow} />}
                {detail.view !== "party" && detail.type === "Location" ? <>
                  {detail.kind === "dungeon" && <DungeonCard id={detail.id} branch={branch} />}
                  <AtPlace kind="Character" title="Who's here" place={detail} branch={branch} day={day} go={follow}
                    onChanged={() => { openDetail(detail.id); load(); }}
                    rows={detail.people.map((p) => ({ id: p.id, name: p.name, here: p.here,
                      note: [p.role, [p.species, p.char_class].filter(Boolean).join(" ")].filter(Boolean).join(" · ") }))} />
                  <AtPlace kind="Monster" title="Creatures" place={detail} branch={branch} day={day} go={follow}
                    onChanged={() => { openDetail(detail.id); load(); }}
                    rows={(detail.monsters ?? []).map((m) => ({ id: m.id, name: m.name, here: m.here,
                      note: [m.count && m.count > 1 ? `×${m.count}` : null, m.challenge ? `CR ${m.challenge}` : null].filter(Boolean).join(" · ") }))} />
                  <AtPlace kind="Item" title="Things" place={detail} branch={branch} day={day} go={follow}
                    onChanged={() => { openDetail(detail.id); load(); }}
                    rows={(detail.items ?? []).map((i) => ({ id: i.id, name: i.name, here: i.here,
                      note: [i.item_type, i.rarity].filter(Boolean).join(" · ") }))} />
                </> : <>
                {!!detail.people.length && <Section title="Who's here">{detail.people.map((p) => (
                  <li key={p.id}><Follow id={p.id} name={p.name} go={follow} /> <span className="text-ink-400">{p.role}{p.species ? ` · ${p.species}` : ""}{p.char_class ? ` ${p.char_class}` : ""}{p.srd_ref ? ` · SRD ${p.srd_ref.replace("srd:", "")}` : ""}</span></li>
                ))}</Section>}
                {!!detail.monsters?.length && <Section title="Creatures (SRD)">{detail.monsters.map((m) => (
                  <li key={m.id}><Follow id={m.id} name={m.name} go={follow} /> <span className="text-ink-400">CR {m.challenge}</span></li>
                ))}</Section>}
                </>}
                {!!detail.rumors.length && <Section title="Rumours heard here">{detail.rumors.map((r, i) => <li key={i} className="italic">{r.dialogue} {r.accuracy && <Badge tone={accuracyTone(r.accuracy)}>{r.accuracy}</Badge>}</li>)}</Section>}
                {detail.travel && <TravelInfo t={detail.travel} />}
              </>}
              {cardTab === "motives" && (
                <MotivesEditor detail={detail} branch={branch} day={day} go={follow}
                  onChanged={() => { openDetail(detail.id); load(); }} />
              )}
              {cardTab === "places" && <>
                {!!detail.places.length
                  ? <Section title={`Places in ${detail.name}`}>{detail.places.map((p) => <li key={p.id}><Follow id={p.id} name={p.name} go={follow} /> <span className="text-ink-400">{p.kind}</span></li>)}</Section>
                  : <p className="text-sm text-ink-400">No places inside {detail.name} yet.</p>}
                {dmWrite && detail.type === "Location" && (
                  <AddPlace key={detail.id} parent={detail} branch={branch} day={day} onAdded={(id) => { load(); follow(id); }} />
                )}
              </>}
              {cardTab === "shops" && (
                <ShopsPanel key={detail.id} place={detail.id} branch={branch} day={day} go={follow}
                  onChanged={() => { openDetail(detail.id); load(); }} />
              )}
              {cardTab === "ties" && <>
                {(detail.type === "Character" || detail.type === "Faction") && <>
                  <TiesEditor detail={detail} branch={branch} day={day} go={follow} onChanged={() => { openDetail(detail.id); load(); }} />
                  <KnowsEditor detail={detail} mode="knows" branch={branch} day={day} go={follow} onChanged={() => openDetail(detail.id)} />
                </>}
                <KnowsEditor detail={detail} mode="known_by" branch={branch} day={day} go={follow} onChanged={() => openDetail(detail.id)} />
              </>}
              {cardTab === "history" && <>
                {!!detail.events.length && <Section title="What happened">{detail.events.map((e) => <li key={e.id}><span className="font-mono text-xs text-ink-400">d{e.day}</span> <Follow id={e.id} name={e.title} go={follow} /></li>)}</Section>}
                {!!detail.goals?.length && detail.view === "party" && <Section title="Goals">{detail.goals.map((g) => (
                  <li key={g.id}>{g.name} <span className="text-ink-400">{g.progress ?? 0}/{g.segments ?? "?"}</span>{g.target && <> · <Follow id={g.target.id} name={g.target.name} go={follow} /></>}</li>
                ))}</Section>}
              </>}
              {cardTab === "maps" && <>
                {detail.town_plan && (
                  <TownPlanView plan={detail.town_plan} name={detail.name} placeId={detail.id} branch={branch} day={day}
                    dm={dmWrite} onSaved={() => { openDetail(detail.id); load(); }} />
                )}
                {detail.type === "Location" && dmWrite && (
                  <TableLink detail={detail} branch={branch} day={day}
                    onChanged={() => { openDetail(detail.id); load(); }} />
                )}
              </>}
              {cardTab === "tools" && <>
                {detail.party && writable && (
                  <PartyMark detail={detail} branch={branch} day={day} onChanged={() => { openDetail(detail.id); load(); }} />
                )}
                {["capital", "city", "town", "village"].includes(detail.kind ?? "") && (
                  <ReplaceWizardVersion placeId={detail.id} name={detail.name} branch={branch} day={day}
                    onDone={() => { openDetail(detail.id); load(); }} />
                )}
              </>}
            </Card>
            </div>
  );
}
