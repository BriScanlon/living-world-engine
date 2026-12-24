// Typed client for the FastAPI backend.

export type Doc = Record<string, any> & { "@id": string; "@type": string; name?: string };

export interface Campaign {
  id: string;
  label: string;
  description: string;
  active: boolean;
  /** owner | shared | admin | demo (read-only) */
  role: "owner" | "shared" | "admin" | "demo";
  owner: string | null;
  shared: string[];
  writable: boolean;
  manageable: boolean;
  demo: boolean;
}

export type MachineUse = "cpu" | "ollama" | "comfyui" | "battlemap";

/** A helper machine (epic #137): another PC on the LAN that takes work off the server. */
export interface Machine {
  id: string;
  name: string;
  enabled: boolean;
  /** what it may be given, each switched on the Machines page */
  uses: Record<MachineUse, boolean>;
  online: boolean;
  last_seen: number;
  added_by: string | null;
  added_at: number | null;
  capabilities: {
    cpu?: { cores: number; workers: number; os: string; tippecanoe: boolean };
    ollama?: { url: string; models: string[]; serves?: boolean; serves_models?: string[]; reachable?: boolean; is_server?: boolean };
    comfyui?: { url: string; gpu: string; vram_gb: number; models: Record<string, number> | null; reachable?: boolean; shared?: boolean };
    battlemap?: { url: string; ok: boolean; lanes: number; blender: boolean; assets: boolean; comfy: boolean; reachable?: boolean; shared?: boolean;
      gpu?: boolean | null; device?: string | null; farm?: boolean };
  } & Record<string, any>;
  version: { block?: number; frame?: number; code?: string; python?: string; updates?: boolean; updating?: boolean; update_error?: string };
  jobs: { id: string; kind: string; started: number; slug?: string; block?: string }[];
}

export interface Machines {
  machines: Machine[];
  engine_url: string | null;
  versions: { block: number; frame: number; code: string };
  llm: { model: string; models: Record<string, string>; mock: boolean; pool: boolean; servers: { url: string; name: string; helper: boolean; busy: number; resting: boolean }[] };
}

export interface Me {
  name: string;
  display: string;
  admin: boolean;
  multi_user: boolean;
}

export type WizardField = {
  key: string;
  label: string;
  type: "text" | "number" | "select" | "checkbox";
  options?: Record<string, string>;
  hint?: string;
  roll?: string;
  min?: number;
  max?: number;
};

export interface WizardSpec {
  fmg_port?: number | null;  // the self-hosted map generator, when it runs
  fmg_url?: string | null;  // its public address behind a proxy (wins over fmg_port)
  approaches: Record<string, { label: string; order: string[]; blurb: string }>;
  focuses: Record<string, { label: string; defaults: WizardAnswers }>;
  steps: Record<string, { title: string; guide: string; fields: WizardField[] }>;
  rolls: Record<string, string[]>;
}

/** The wizard's "From a picture of my map": a photo, the page's corners, the first guess at its ground (one byte per
 * cell of `kinds`, base64), the DM's corrections, and the region made from them (an Azgaar upload). */
export interface SketchUpload { id: string; width: number; height: number; corners: number[][] }
export interface SketchReading { width: number; height: number; kinds: string[]; palette: string[]; grid: string; rivers: string }
export interface SketchPlace { name: string; x: number; y: number; kind: string; realm: string | null }
export interface SketchRealm { name: string; capital: string; color?: string | null }
export interface SketchBuildBody {
  width: number; height: number; grid: string; rivers: string; km_tall: number; places: SketchPlace[];
  realms: SketchRealm[]; name: string; seed: number | null; climate: string; n_states: number; n_cultures: number;
  culture_style: string | null;
}
export interface SketchMade { upload_id: string; name: string; seed: number; states: number; towns: number; cells: number }
export type WizardAnswers = Record<string, any> & { approach: string; focus: string };

export interface WizardJob {
  id: string;
  status: string;
  events: { seq: number; step: string; kind: string; message: string; data?: any }[];
  result: { campaign: string; name: string; seed: number; atlas: string; town: string; steps: Record<string, { documents: number; message: string }> } | null;
  error: string | null;
}

export interface Health {
  status: string;
  campaign: string;
  default_campaign: string;
  terminusdb: { ok: boolean; version?: string; error?: string };
  mock_llm: boolean;
  llm_model: string | null;
  llm_models: Record<string, string> | null; // each kind of call (session, agent, arbiter, rumors, extract, prose) and its model
  database: string;
  vtt_public_url: string | null;
  fmg_public_url: string | null;
  docling: boolean;
  whisper: boolean;
}

export interface Branch {
  id: string;
  name: string;
  head: string | null;
  is_forecast: boolean;
  run?: {
    session_number: number;
    start_day: number;
    end_day: number;
    created_at: string;
    status: string;
    mock_llm: boolean;
    base_commit: string;
    summary: string;
  };
  live?: { id: string; status: string };
}

export interface Meta {
  branch: string;
  current_day: number;
  last_session: number;
  sessions: string[];
  demo_summary: string;
  counts: Record<string, number>;
}

export interface ProgressEvent {
  seq: number;
  ts: number;
  step: string;
  kind: "start" | "done" | "error" | "complete";
  message: string;
  data?: any;
}

export interface Ref {
  id: string;
  name: string;
}

/** Where a briefing item happened, and how many battle maps are linked there (for "Open in VTT"). */
export interface PlaceRef extends Ref {
  maps: number;
}

export interface EventBrief {
  id: string;
  place: PlaceRef | null;
  title: string;
  summary: string;
  day: number;
  event_type: string;
  visibility: string;
  actors: Ref[];
  targets: Ref[];
  location: Ref | null;
  caused_by: { id: string; title: string } | null;
  reasoning: string | null;
  /** why it happened, as the forecast recorded it (graph/briefing.py why_of): the actor's intent and what they knew */
  why?: EventWhy | null;
  reactions?: EventBrief[];
  affected?: (Ref & { type: string })[];
  woken?: { id: string; name: string; distance: number; path: string[] }[];
}

export interface EventWhy {
  agent: Ref | null;
  action: string | null;
  reasoning: string | null;
  round: number | null;
  goal: Ref | null;
  answering: { id: string; title: string } | null;
  /** what the actor knew (or believed) that day of the things it acted on, and since when */
  knew: { id: string; name: string; kind: "KNOWS" | "BELIEVES"; confidence: number | null; since: number | null }[];
}

export interface RelShift {
  from: Ref;
  to: Ref;
  before: number | null;
  after: number | null;
  delta: number;
  label_before: string | null;
  label_after: string | null;
  history: { day: number; trust: number; event: string; event_title: string; note: string | null }[];
}

export interface GoalShift {
  id: string;
  name: string;
  owner: Ref;
  is_new: boolean;
  clock_before: number | null;
  clock_after: number;
  segments: number;
  status_before: string | null;
  status_after: string;
  target: Ref | null;
  description: string | null;
}

export interface Rumor {
  id: string;
  text: string;
  dialogue: string;
  speaker: string | null;
  accuracy: "True" | "Exaggerated" | "False";
  day: number;
  location: Ref;
  place: PlaceRef;
  about_event: { id: string; title: string } | null;
  /** 0: heard near the event; more: passed on town to town that many times (simulation/news.py) */
  hops?: number;
  /** the towns a passed-on rumour came through, first telling first (empty when heard where it began) */
  trail?: { id: string; place: Ref | null; day: number | null }[];
}

export interface Briefing {
  base: string;
  compare: string;
  run: Record<string, any> | null;
  /** this forecast's events already in canon (merged, or ticked and merged) */
  in_canon?: number;
  stats: { added: number; changed: number; removed: number; events: number; rumors: number; violations: number };
  ripples: EventBrief[];
  offscreen: EventBrief[];
  shifts: {
    relationships: RelShift[];
    goals: GoalShift[];
    desires: { id: string; agent: Ref; kind: string; target: string; priority: number; change: string; note: string | null }[];
    controls: { change: string; holder: string; kind: string; target: string; day: number; event: string | null }[];
    knowledge: { agent: Ref; learned: { fact: string; kind: string; confidence: number; day: number }[] }[];
    resources: { faction: string; before: number; after: number; gp_before?: number; gp_after?: number }[];
    deaths: { id: string; name: string; day: number; event: string }[];
    /** who is somewhere else at the end, and the day they left */
    moves?: { id: string; name: string; from: { id: string; name: string } | null; to: { id: string; name: string } | null; day: number | null; event: string | null }[];
    /** companies that marched, fought, recruited or lost men on the branch */
    companies?: { id: string; name: string; faction: Ref | null; troops_before: number | null; troops: number | null;
      marches: { to: Ref; set_out: number; arrives: number; note: string | null }[]; to: Ref | null; arrives: number | null }[];
    /** places whose fortunes moved (simulation/economy.py), band changes first */
    prosperity?: { id: string; name: string; before: number; after: number; band_before: string; band_after: string }[];
    /** caravan trips set out on the branch: arrived, or plundered on the road */
    trade?: { caravan: Ref; from: Ref | null; to: Ref; set_out: number; day: number | null; plundered: boolean;
      event: string | null; gp: number; cargo?: string; load?: number }[];
  };
  rumors: Rumor[];
  activations: { id: string; name: string; reason: string; distance: number | null; path: string[]; round: number; goal_ticks: Record<string, number> }[];
  intents: {
    agent_id: string;
    agent_name: string;
    action: string;
    target_id: string | null;
    target_name: string | null;
    resources_spent: number;
    reasoning: string;
    public_or_secret: string;
    responding_to: string | null;
    round: number;
  }[];
  violations: { round: number; message: string }[];
  rounds: [number, number][];
}

export interface Snapshot {
  day: number | null;
  nodes: (Doc & { alive: boolean })[];
  edges: Doc[];
  counts: Record<string, number>;
  names: Record<string, string>;
  max_day: number;
  branch: string;
  commit: string | null;
}

export interface CanonUndo {
  commit: string;
  message: string;
  /** the saves after it, newest first, that the undo takes back */
  undoes: string[];
  documents: number;
  names: string[];
  /** the changed things that have a card, to open it */
  docs?: { id: string; name: string }[];
  restored?: boolean;
}

export interface Commit {
  commit: string;
  author: string;
  message: string;
  timestamp: number;
}

export interface IngestRow {
  type: string; id: string; text: string; change: "new" | "changed" | "ended"; needs?: string[];
  name?: string | null; detail?: string | null; aliases?: string[];
  /** the note's lines naming what this is about (a match by name: extraction doesn't say which line it read) */
  lines?: { n: number; text: string }[];
}
export interface IngestReview { skip: string[]; rename: Record<string, string>; retype: Record<string, string>; merge: Record<string, string> }

export interface IngestJob {
  id: string;
  branch: string;
  status: string;
  sources: string[];
  results: {
    source: string;
    converter: string;
    chunks: number;
    documents_written: number;
    created: Ref[];
    aliases_merged: { surface: string; canonical: string }[];
    edges: number;
    catalogue_links?: number;
    in_world_day: number;
    events?: { id: string; name: string; day: number }[];
    /** A dry run: what would be written, in words. */
    /** a dry run: each document it would write; ``needs``: the new things it goes with; a thing has ``name`` */
    preview?: IngestRow[];
  }[];
  error: string | null;
  dry_run?: boolean;
  read_from?: string | null; // a preview into a new draft reads canon
  saved?: boolean;
}

/** A forecast run as the backend remembers it (runs are kept on disk and survive restarts). */
export interface RunSummary {
  id: string;
  branch: string;
  status: "queued" | "running" | "complete" | "failed" | "interrupted";
  error: string | null;
  request: { session_number: number; start_day: number; end_day: number; forecast_days: number };
  created_at: number;
  updated_at: number;
  resumable: boolean;
  next_step: string | null;
  /** Being run by another live process (e.g. scripts/forecast_check.py): watch it, don't resume it. */
  running_elsewhere: boolean;
  owner: string | null;
}

/** A homebrew catalogue entry (shaped like an SRD entry, id home:<uid>). */
export type HomebrewKind = "monster" | "species" | "item" | "spell";
export interface HomebrewEntry {
  id?: string;
  uid?: string;
  kind: HomebrewKind;
  name: string;
  description?: string | null;
  tags?: string[];
  overrides?: string | null;
  derived_from?: string | null;
  in_world?: boolean;
  updated_at?: string | null;
  [field: string]: unknown;
}
export interface HomebrewState {
  entries: HomebrewEntry[];
  in_world_only: HomebrewEntry[];
  kinds: HomebrewKind[];
  fields: Record<HomebrewKind, string[]>;
  sizes: string[];
  rarities: string[];
  schools: string[];
  biomes: Record<string, string>;
  campaign: string;
}

export interface AtlasState {
  atlas: { slug: string; name: string; bbox: number[]; centre: [number, number] | null; layers: string[]; has_tiles: boolean; parchment?: string; outer?: string | null;
    // the world's detailed blocks on the globe (#132): their joined tiles' version, and their squares (coarse hidden there)
    outer_detail?: { v: string | null; tiles: boolean; mask: GeoJSON.Geometry | null; building: boolean } | null } | null;
  branch: string;
  compare: string | null;
  day: number;
  max_day: number;
  /** canon: the party's day (graph/clock.py); a forecast: its last day. Later days hold what's still to come. */
  today?: number;
  factions: { id: string; name: string; color: string; provinces: number; party: boolean }[];
  provinces: Record<string, { id: string; name: string | null; lon: number | null; lat: number | null; controller: string | null; controller_name: string | null; color: string; changed: boolean; previous: string | null; known: PartyKnows; fortunes?: Fortunes | null; known_for?: Material | null }>;
  view?: AtlasView;
  party?: { name: string | null; where: string | null; where_id?: string | null; visited: number; heard: number; provinces: number } | null;
  places: GeoJSON.FeatureCollection;
  events: GeoJSON.FeatureCollection;
  rumors: GeoJSON.FeatureCollection;
  /** companies where they are on the day (on the road: part way), and the roads of marches under way */
  companies?: GeoJSON.FeatureCollection;
  marches?: GeoJSON.FeatureCollection;
  changed_provinces: number;
  maps?: MapFootprint[];
  /** towns whose saved plan is drawn on the globe at true scale (GeoJSON, a `layer` on every feature) */
  towns?: { place: string; name: string; url: string; lon?: number | null; lat?: number | null }[];
}

export interface MapFootprint {
  id: string;
  name: string;
  place: string;
  vtt_map_id: string;
  thumb_path: string | null;
  corners: [number, number][];
  width_m: number;
  height_m: number;
}

export interface VttMap {
  id: string;
  title: string;
  source: string | null;
  media_type: string | null;
  width: number | null;
  height: number | null;
  thumb: string | null;
}

export interface LinkedMap {
  id: string;
  name: string;
  kind: string | null;
  vtt_map_id: string;
  from_day: number | null;
  thumb: string | null;
  /** an AI model painted the picture (a generated painting or a battle map): shown with the AI badge */
  painted?: boolean;
}

export type AtlasView = "dm" | "party";
/** What the party knows of a place: been there, heard of it, or nothing (fog). */
export type PartyKnows = "visited" | "heard" | null;

export interface TownPlan {
  generator: "city" | "village" | "custom";
  link: string;
  preview: string;
  /** features the place's lore turned on, with the words that did it */
  from_lore?: Record<string, string[]>;
}

/** A town's places on its saved plan: `bare` is the plan without pins or key (null until the plan is saved) and
 * each pin is [x, y] as fractions of it. */
export interface PlanPins {
  place: string;
  name: string;
  link: string;
  map: string | null;
  bare: string | null;
  places: { id: string; name: string; kind: string; faction: string | null; pin: [number, number] | null }[];
}

export interface WizardVersion {
  place: string; name: string; day: number; dry_run: boolean; ended: number; links: number;
  places: Ref[]; people: Ref[]; factions: Ref[]; goals: Ref[]; rumors: Ref[];
}

export type DesireKind = "WANTS" | "NEEDS" | "FEARS";

export type CodexKind = "people" | "factions" | "places" | "things" | "companies";
/** one row of the codex; which fields are set depends on the kind */
export interface CodexRow {
  id: string; name: string; known_by?: number; major?: boolean; party?: boolean;
  role?: string | null; kind?: string | null; species?: string | null; class?: string | null; level?: number | null;
  where?: Ref | null; faction?: Ref | null; motive?: string | null; motives?: number; goals?: number;
  color?: string | null; seat?: Ref | null; members?: number; holds?: number;
  inside?: Ref | null; population?: number | null; held_by?: Ref | null; people?: number;
  type?: "Monster" | "Item"; count?: number | null; rarity?: string | null; srd?: string | null;
  leader?: Ref | null; troops?: number; bound_for?: Ref | null; arrives?: number | null; strength?: number;
  /** places: simulation.economy.ledger */
  fortunes?: Fortunes | null; tax_gp_day?: number | null; produces?: string | null; royalties_gp_day?: number | null;
  /** factions: their purse (not the party's) */
  treasury_gp?: number; income_gp_day?: number; wages_gp_day?: number; net_gp_day?: number; days_left?: number | null;
}
export type Fortunes = "thriving" | "steady" | "poor" | "ruined";
/** A faction's money as it stands (simulation.economy.ledger), gold pieces */
export interface Purse {
  treasury_gp: number; means: number; set: boolean; burden: "light" | "normal" | "heavy" | "war";
  taxes_gp_day: number; other_gp_day: number; income_gp_day: number; wages_gp_day: number; net_gp_day: number;
  troops: number; caravans: number; taxed_places: number; days_left: number | null;
  /** royalties on its provinces' raw materials (atlas/resources.py), and their output, gp a day */
  royalties_gp_day: number; output: Record<string, number>;
}
/** raw materials (backend atlas/resources.py MATERIALS) */
export type Material = "grain" | "livestock" | "timber" | "fish" | "stone" | "iron" | "copper" | "tin" | "silver" | "gold" | "gems";
/** a province's raw materials on its card: gp a day of each, the holder's royalty, metal deposits (cells) */
export interface Output {
  made: Partial<Record<Material, number>>; gp_day: number; royalty_gp_day: number;
  deposits: Partial<Record<Material, number>>; known_for: Material | null;
}
/** the kinds of company (graph.schema.COMPANY_KINDS) */
export const COMPANY_KINDS = ["army", "warband", "adventurers", "caravan", "spies"] as const;
export interface March { id: string; to: string; day: number; arrives: number; days: number; pace: string; km: number; journey: string | null }

/** A settlement's shops, generated (atlas/shops.py): how many of each kind, the first few with keeper and stock. */
export interface ShopLine { key: string; name: string; unit: string; gp: number; price: string; count: number }
export interface Shop { kind: string; index: number; name: string; keeper: string; workers: number; markup: number; stock: ShopLine[] }
export interface ShopSheet {
  place: string; name: string; day: number;
  /** ruined | poor | steady | thriving (simulation/economy.py) */
  fortunes: string; prosperity: number | null; catchment: number; buildings: Record<string, number>;
  price_change: number; /** prices up from loot coin spent here lately (simulation/treasure.py) */ boom?: number;
  supply?: Partial<Record<Material, "plentiful" | "usual" | "scarce">>; kinds: { kind: string; label: string; count: number; shops: Shop[] }[];
}
export interface SaleResult {
  event: string; day: number; gp: number; prosperity: { before: number; after: number } | null;
  toll: { faction: string; gp: number } | null; left: number;
  /** a sale of magic: the holder's attitude (open | distrusted | shunned); black-market sales say if they were found out */
  attitude?: string | null; black_market?: boolean; caught?: boolean; caught_by?: string | null;
}

export interface PlaceDetail {
  id: string;
  type: string;
  name: string;
  description: string | null;
  /** where it is on the map (its own spot, else its place's, seat's or province's), to fly there */
  at?: [number, number] | null;
  kind: string | null;
  population: number | null;
  controller: Ref | null;
  province: Ref | null;
  /** ``here``: at this place itself (not somewhere inside it) */
  people: { id: string; name: string; role: string | null; species?: string | null; char_class?: string | null; srd_ref?: string | null; here?: boolean }[];
  monsters?: { id: string; name: string; challenge: string | null; srd_ref: string | null; count?: number | null; here?: boolean }[];
  items?: { id: string; name: string; item_type: string | null; rarity: string | null; srd_ref: string | null; here: boolean }[];
  events: { id: string; title: string; day: number; summary: string }[];
  rumors: { dialogue: string; accuracy: string; speaker: string | null }[];
  places: { id: string; name: string; kind: string | null }[];
  maps?: LinkedMap[];
  party?: { state: PartyKnows; here: boolean; marked: "KNOWS" | "BELIEVES" | null } | null;
  view?: AtlasView;
  travel?: Travel | null;
  /** The settlement's plan on Watabou's generators, linked as Azgaar does (towns, cities, villages) */
  town_plan?: TownPlan | null;
  /** DM view: the fields the DM may edit (kind: text | int | bool | list | ref:<Type>|<Type>) and their values */
  editable?: Record<string, string>;
  fields?: Record<string, unknown>;
  /** What it's tied to: a character's place and realm, a realm's seat, lands and members, an event's people */
  links?: { label: string; id: string; name: string; note: string | null }[];
  /** a person's or realm's active goals, most pressing first; ``every``: the clock ticks every N days off-screen */
  goals?: { id: string; name: string; progress: number | null; segments: number | null; target: Ref | null;
    every?: number | null; priority?: number | null; description?: string | null }[];
  /** a person's or realm's ties: how it feels about others ("out") and others about it ("in"), strongest first */
  relationships?: { id: string; name: string; way: "out" | "in"; label: string | null; trust: number | null }[];
  /** DM: what a person or faction is told of, and who knows of this (the DM's KNOWS / BELIEVES marks) */
  knows?: { id: string; name: string; type: string; kind: "KNOWS" | "BELIEVES" }[];
  knows_total?: number;
  known_by?: { id: string; name: string; type: string | null; kind: "KNOWS" | "BELIEVES" }[];
  known_by_total?: number;
  /** what a person or realm wants, needs and fears, most pressing first */
  desires?: { id?: string; kind: DesireKind; priority: number | null; target: Ref | null; text: string | null }[];
  /** DM: how it can be ended (died, left, disbanded, destroyed...); empty for what can't */
  endings?: string[];
  /** a faction's money (DM view; not the party's) */
  purse?: Purse;
  output?: Output;
  /** where a person, creature or thing has been, oldest first (``to`` null = there now); empty until it moves */
  whereabouts?: { id: string; name: string; from: number; to: number | null }[];
  /** on a journey on the day: bound where, set out from where, arriving when */
  on_road?: { to: Ref; from: Ref | null; set_out: number; arrives: number; pace: string | null } | null;
  /** a company's battle strength (its people and rank and file) */
  strength?: { strength: number; xp: number; units: string[] } | null;
  /** a spy ring: the town it watches, and how many days its news takes to reach its faction */
  watching?: { town: Ref; faction: Ref; late: number } | null;
  /** the DM's newest edit to it (Undo takes just that edit back) */
  last_edit?: { commit: string; fields: string; timestamp: number } | null;
  summary?: string | null;
  day?: number | null;
}

/** The DM assistant (backend assistant/): a chat on the open world; changes wait as proposals until saved. */
export interface AssistantStep { tool: string; what: string; ok: boolean; error?: string }
export interface AssistantMessage { role: "dm" | "assistant"; text: string; steps?: AssistantStep[] }
export interface AssistantProposal {
  n: number;
  tool: string;
  summary: string;
  status: "proposed" | "saved" | "skipped" | "failed";
  error?: string;
  /** the things the change touches, to open their cards */
  refs?: { id: string; name: string }[];
}
export interface Conversation {
  id: string;
  day: number;
  messages: AssistantMessage[];
  status: "idle" | "thinking" | "error";
  error: string | null;
  proposals: AssistantProposal[];
}

/** Our own city generator drawing a town's plan (atlas/citygen): polled until done or failed. */
export interface OwnPlanJob {
  job: string;
  status: "running" | "done" | "failed";
  message: string | null;
  error: string | null;
  linked: { map: string } | null;
  globe: { on_land: number; docks_at_sea: number | null } | null;
  spec: { population: number; layout: string; walls: string; wharves: number; landmarks: string[]; districts: string[]; streets?: string } | null;
}

/** The dungeon wizard (backend dungeon/): what a spot suggests, the plan its choices make, and the saved plan. */
export interface DungeonFlavour { id: string; label: string; blurb: string; name: string; hooks: string[]; maker: string }
export interface DungeonKind {
  id: string; label: string; blurb: string; cave: boolean; name: string; hooks: string[]; denizens: string[]; bosses: string[];
  legendary: boolean; maker: string; age: string; styles: DungeonFlavour[];
}
export interface DungeonSuggest {
  lon: number; lat: number; day: number; seed: string;
  biome: { index: number; name: string } | null; nearest: { id: string; name: string; km: number; direction: string } | null;
  town: string | null; province: { id: string; name: string } | null;
  party: { level: number; size: number; name: string | null };
  kinds: DungeonKind[];
  makers: { id: string; label: string; blurb: string }[];
  ages: { id: string; label: string; condition: string }[];
  coast: boolean;
  creatures: { id: string; name: string; km: number; challenge: string | null; where: string }[];
  levels: number; rooms: number;
}
export interface DungeonSpec {
  lon: number; lat: number; kind: string; name?: string | null; levels: number; rooms: number;
  party_level?: number | null; party_size?: number | null; denizens?: string[]; boss?: string | null;
  lair_of?: string | null; story?: string | null; seed?: string | null; town?: string | null;
  locals_know?: boolean; party?: "visited" | "heard" | null; to_vtt?: boolean;
  style?: string | null; maker?: string | null; age?: string | null; biome?: number | null;
}
export interface DungeonsAcross {
  lost: string; band: string; seed: string; job?: string;
  dungeons: { name: string; kind: string; flavour: string; maker: string; age: string; legendary: boolean;
    province: string | null; town: string | null; lon: number; lat: number; party_level: number }[];
  made: { id: string; name: string; kind: string; style: string; age: string; legendary: boolean; rooms: number; xp: number }[];
}
export interface DungeonRoom {
  id: string; n: number; role: string; title: string; key: string; pts: [number, number][]; cx: number; cy: number;
  hidden: boolean; place_id?: string; master?: string;
  monsters: { ref: string; name: string; cr: string; xp: number; count: number }[];
  trap: { name: string } | null; treasure: { gp: number; items: { name: string; rarity: string }[] } | null; secret: string | null;
}
export interface DungeonLevel {
  index: number; size: [number, number]; cave: boolean; rooms: DungeonRoom[];
  ways: { a: string; b: string; pts: [number, number][]; width: number; secret: boolean }[];
  stairs: { up: string | null; down: string | null };
}
export interface DungeonPlan {
  id?: string; kind: string; name: string; seed: string; story: string; party_level: number; party_size: number;
  tier: number; xp: number; rooms: number; levels: DungeonLevel[];
  style?: string; maker?: string; age?: string; years?: number; history?: string; condition?: string; legendary?: boolean;
  maps?: { level: number; studio_id: string; asset_id: string; title: string }[];
}

/** A settlement or stronghold founded whole (POST /world/found; backend graph/found.py). `at`: index into places. */
export interface FoundSpec {
  place: Record<string, unknown>;
  ruler?: { id?: string; name?: string; role?: string; description?: string } | null;
  places: { name: string; location_type: string; description?: string }[];
  people: { name: string; role?: string; description?: string; at?: number | null; faction?: string }[];
  creatures: { name: string; srd_ref?: string; count?: number; at?: number | null }[];
  move: string[];
  locals_know: boolean;
  party: "visited" | "heard" | null;
}

export interface NamedDoc { id: string; name: string; type: string; kind: string | null; at?: string | null }

/** An SRD or homebrew entry (GET /catalogue/search): homebrew first. */
export interface CatalogueHit {
  id: string; name: string; kind: "monster" | "species" | "item"; detail: string; cr: string | null;
  rarity: string | null; homebrew: boolean;
}

/** How far a place is from where the party is, by the quickest route (roads where they help). */
export interface Travel {
  from: string;
  from_id: string;
  km: number;
  road_km: number;
  sea_km: number;
  straight_km: number;
  days: { foot: number; horse: number; army: number; rumor: number };
  path: [number, number][];
}

/** An error from the engine: `message` is for the DM, `details` the server's own words. */
export class ApiError extends Error {
  details: string;
  status: number;
  constructor(message: string, details: string, status: number) {
    super(message);
    this.details = details;
    this.status = status;
  }
}

/** Plain words for the failures a DM can do something about; anything else is shown as the server wrote it. */
export function friendly(raw: string, status = 0): string {
  const t = raw || "";
  if (/VTT said (404|405)/.test(t)) return "The tabletop is older than the engine and can't do this yet: it needs updating.";
  if (/Can't reach the virtual tabletop|VTT said 50[234]/.test(t)) return "The tabletop isn't answering. Check it's running, then try again.";
  if (/virtual tabletop isn't linked/.test(t)) return "No tabletop is linked to this engine.";
  if (/^VTT said \d+: /.test(t)) return `The tabletop couldn't do it: ${t.replace(/^VTT said \d+: /, "")}`;
  if (/APIConnectionError|Connection error|LLM_BASE_URL|model .*not found|ollama/i.test(t))
    return "The AI model isn't answering. Check the model server is running, then try again.";
  if (/TerminusDB|terminusdb|Connection refused.*6363/.test(t)) return "The world database isn't answering. Try again in a minute.";
  if (/Failed to fetch|NetworkError|Load failed/.test(t)) return "Can't reach the engine. Check your connection, then try again.";
  if (status >= 500 && (!t || /Internal Server Error/.test(t))) return "Something went wrong on the server. Try again; if it keeps happening, look at the details.";
  return t;
}

/** A world's calendar (backend graph/calendar.py): months and festival days in order, which engine day a year
 * starts on, the year and era. */
export type CalendarMonth = { name: string; days: number; folk?: string | null };
/** ``after``: the month index it follows; -1 = the year's first day(s). */
export type CalendarFestival = { name: string; after: number; days: number };
/** How one realm (a Faction) names the year: months by index, festivals by the calendar's own festival name; an
 * empty name is the calendar's. The forecast's agents see dates in their realm's names. */
export type CalendarRealm = { realm: string; months: string[]; festivals: Record<string, string>; era?: string | null };
export type Calendar = {
  months: CalendarMonth[]; festivals: CalendarFestival[]; year_start_day: number; year: number | null; era: string | null;
  realms?: CalendarRealm[];
};
export type CalendarToday = { day: number; month?: number | null; festival?: string | null; date: number; year: number | null };
export type CalendarDate = { day: number; year: number | null; month: number | null; festival: string | null; date: number; text: string };
export type CalendarState = {
  calendar: Calendar | null; preset: Calendar; length: number | null; today: number; date: CalendarDate | null;
};

/** A write went through: the job tray looks again (a painting or plan may have started). */
/** Something set for a coming day (GET /world/countdowns, graph.countdowns). */
export interface Countdown {
  id: string; name: string; description: string | null; due_day: number; in_days: number | null;
  status: "coming" | "due" | "happened" | "failed" | "called_off"; outcome: string | null;
  visibility: "public" | "secret" | "leaked"; since: number | null; ended: number | null;
  actors: { id: string; name: string }[]; location: { id: string; name: string } | null;
  known_by: { id: string; name: string }[];
}
export interface Countdowns { day: number; coming: Countdown[]; past: Countdown[] }
export interface CountdownBody {
  countdown?: string | null; name?: string; due_day?: number; description?: string | null; actors?: string[];
  location?: string | null; visibility?: string; known_by?: string[];
  settle?: "happened" | "failed" | "called_off" | null; outcome?: string | null;
}

export const WROTE_EVENT = "lwe:wrote";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch (e) {
    const raw = (e as Error).message;
    throw new ApiError(friendly(raw), raw, 0);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* ignore */
    }
    const message = friendly(detail, res.status);
    if (message !== detail) console.warn(`${init?.method ?? "GET"} /api${path}: ${res.status} ${detail}`);
    throw new ApiError(message, detail, res.status);
  }
  if (init?.method && init.method !== "GET") window.dispatchEvent(new Event(WROTE_EVENT));
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

const enc = encodeURIComponent;

/** The party map's look: biome and realm colour washes, or paper and ink only (like Tolkien's maps). */
export type PartyMapStyle = "colour" | "ink";
/** The atlas globe's look: data colours, or the drawn parchment map in colour or ink. */
export type AtlasLook = "data" | "colour" | "ink";

/** A quick answer at the table (assistant.ask): no AI. */
export interface AskAnswer {
  q: string;
  kind: "who" | "knows" | "stats" | "spell" | "price" | "far" | "rule" | "none";
  title: string;
  about: { id: string; name: string; type: string } | null;
  lines: { text: string; tone: "fact" | "belief" | "secret"; ref: { id: string; name: string; type: string } | null }[];
  catalogue: string | null;
  /** kind "rule": the SRD section (Markdown), where it sits in the book, and the next best sections */
  rule?: { trail: string; text: string; more: boolean; book: string; also: { title: string; trail: string }[] };
}

/** The Session screen (graph.tonight): the party's place today, who's there, rumours, its maps, the table. */
export interface Tonight {
  day: number;
  place: { id: string; name: string; kind: string | null; controller: Ref | null; within: Ref[] } | null;
  party?: { id: string; name: string; members: Ref[] } | null;
  here: { id: string; name: string; role: string | null; faction: Ref | null; where: Ref | null; secret: string | null }[];
  creatures: { id: string; name: string; count: number | null; challenge: number | null; where: Ref | null }[];
  rumours: { id: string; dialogue: string | null; accuracy: string | null; speaker: Ref | null }[];
  maps: { id: string; name: string; kind: string | null; vtt_map_id: string; place: Ref | null; thumb: string | null }[];
  table: { configured: boolean; reachable: boolean; showing: string | null };
}

export const api = {
  health: () => req<Health>("/health"),
  meta: (branch = "main") => req<Meta>(`/meta?branch=${enc(branch)}`),
  branches: () => req<Branch[]>("/branches"),
  log: (branch: string, limit = 50) => req<Commit[]>(`/branches/${branch}/log?limit=${limit}`),
  /** the whole forecast into canon; ``discard``: the forecast branch goes afterwards */
  merge: (branch: string, discard = false) => req<any>(`/branches/${branch}/merge`, json({ delete_after: discard })),
  /** Put canon back as it was after a save (as one new save); dry_run first lists what would change back */
  undoCanon: (commit: string, dry_run: boolean) => req<CanonUndo>("/canon/undo", json({ commit, dry_run })),
  /** the ticked events (and their consequences) into canon; ``discardRest``: the rest of the forecast is dropped */
  cherryPick: (branch: string, eventIds: string[], discardRest = false) =>
    req<{ picked: string[]; count: number; discarded?: boolean }>(`/branches/${branch}/cherry-pick`,
      json({ event_ids: eventIds, discard_rest: discardRest })),
  discard: (branch: string) => req<any>(`/branches/${branch}`, { method: "DELETE" }),
  rerun: (branch: string) => req<{ run_id: string; branch: string }>(`/branches/${branch}/rerun`, { method: "POST" }),
  diff: (base: string, compare: string) => req<Briefing>(`/diff?base=${enc(base)}&compare=${enc(compare)}`),
  rawDiff: (base: string, compare: string) => req<any[]>(`/diff/raw?base=${enc(base)}&compare=${enc(compare)}`),
  snapshot: (branch: string, day: number | null, commit?: string | null) =>
    req<Snapshot>(
      `/world/snapshot?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}${commit ? `&commit=${enc(commit)}` : ""}`,
    ),
  agent: (agentId: string, branch: string, day: number | null) =>
    req<any>(`/world/agent/${agentId}?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  forecast: (body: {
    session_number: number;
    start_day: number;
    end_day: number;
    forecast_days: number;
    session_summary: string;
    base_branch: string;
  }) => req<{ run_id: string; branch: string }>("/forecasts", json(body)),
  forecasts: () => req<RunSummary[]>("/forecasts"),
  resumeForecast: (id: string) => req<{ run_id: string; branch: string }>(`/forecasts/${id}/resume`, { method: "POST" }),
  seed: () => req<any>("/admin/seed?reset=true", { method: "POST" }),
  assistantStart: () => req<Conversation>("/assistant", { method: "POST" }),
  assistant: (id: string) => req<Conversation>(`/assistant/${id}`),
  assistantSend: (id: string, text: string) => req<Conversation>(`/assistant/${id}/messages`, json({ text })),
  /** make the ticked proposals in canon (409: the world changed since the chat began; ``force`` saves anyway) */
  assistantSave: (id: string, chosen: number[], force = false) =>
    req<{ saved: number[]; failed: { n: number; error: string } | null; conversation: Conversation }>(
      `/assistant/${id}/save`, json({ chosen, force })),
  /** save a preview as reviewed (409: the world changed since; ``force`` saves anyway) */
  ingestSave: (jobId: string, body: IngestReview & { force?: boolean }) =>
    req<{ written: number; branch: string; results: { source: string; documents_written: number }[] }>(
      `/ingest/jobs/${jobId}/save`, json(body)),
  ingestText: (body: { title: string; text: string; branch: string; is_session: boolean; in_world_day: number | null; dry_run?: boolean }) =>
    req<IngestJob>("/ingest/text", json(body)),
  ingestFiles: (files: File[], branch: string, isSession: boolean, day: number | null, dryRun = false) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("branch", branch);
    fd.append("is_session", String(isSession));
    if (day !== null) fd.append("in_world_day", String(day));
    if (dryRun) fd.append("dry_run", "true");
    return req<IngestJob>("/ingest/files", { method: "POST", body: fd });
  },
  transcribe: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ text: string }>("/ingest/transcribe", { method: "POST", body: fd });
  },
  job: (id: string) => req<IngestJob>(`/ingest/jobs/${id}`),
  atlas: (branch: string, day: number | null, compare: string | null, view: AtlasView = "dm") =>
    req<AtlasState>(
      `/atlas?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}${compare ? `&compare=${enc(compare)}` : ""}&view=${view}`,
    ),
  place: (id: string, branch: string, day: number | null, view: AtlasView = "dm") =>
    req<PlaceDetail>(`/atlas/place/${id}?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}&view=${view}`),
  ownPlan: (placeId: string, body: { branch: string; day: number | null; layout: string; push: boolean }) =>
    req<{ job: string }>(`/places/${placeId}/own-plan`, json(body)),
  ownPlanJob: (job: string) => req<OwnPlanJob>(`/own-plans/${job}`),
  addDoc: (body: { type: string; fields: Record<string, unknown>; branch: string; day: number | null; locals_know?: boolean;
    motive?: { kind: DesireKind; target: string | null; text: string | null; priority?: number } | null; members?: string[] }) =>
    req<{ id: string; day: number; known_by: number }>("/world/add", json(body)),
  found: (body: FoundSpec & { branch: string; day: number | null }) =>
    req<{ id: string; day: number; places: string[]; known_by: number; moved: number; ruler: string | null; holder: string | null }>(
      "/world/found", json(body)),
  dungeonSuggest: (lon: number, lat: number, branch: string, day: number | null) =>
    req<DungeonSuggest>(`/dungeons/suggest?lon=${lon}&lat=${lat}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  dungeonPlan: (body: DungeonSpec & { branch: string }) => req<DungeonPlan>("/dungeons/plan", json(body)),
  dungeonsAcross: (body: { count: string; legendary: number; band?: string | null; lost?: string | null; seed?: string | null;
    preview: boolean; branch?: string }) => req<DungeonsAcross>("/dungeons/across", json(body)),
  dungeonSave: (body: DungeonSpec & { branch: string; day: number | null }) =>
    req<{ id: string; name: string; rooms: number; levels: number; known_by: number; xp: number; job?: string | null }>(
      "/dungeons", json(body)),
  dungeon: (id: string, branch: string) => req<DungeonPlan>(`/dungeons/${id.replace(/^Location\//, "")}?branch=${enc(branch)}`),
  shops: (place: string, branch: string, day: number | null) =>
    req<ShopSheet>(`/world/shops?place=${enc(place)}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  shopReal: (body: { place: string; kind: string; index: number; branch: string; day: number | null }) =>
    req<{ id: string; day: number }>("/world/shops", json(body)),
  sell: (body: { place: string; gp: number; what: string; branch: string; day: number | null; magic?: boolean;
    black_market?: boolean }) =>
    req<SaleResult>("/world/sell", json(body)),
  dungeonTable: (id: string, body: { level: number; redraw?: boolean; branch: string }) =>
    req<{ job?: string | null; asset_id?: string }>(`/dungeons/${id.replace(/^Location\//, "")}/table`, json(body)),
  spot: (lon: number, lat: number, branch: string, day: number | null) =>
    req<Spot>(`/atlas/spot?lon=${lon}&lat=${lat}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  march: (body: { id: string; to: string; branch: string; day: number | null; pace?: string | null }) =>
    req<March>("/world/march", json(body)),
  endDoc: (body: { id: string; how: string; note?: string | null; record?: boolean; branch: string; day: number | null }) =>
    req<{ ended: string[]; edges: number; moved: number; event: string | null; day: number; commit: string | null }>(
      "/world/end", json(body)),
  /** The world's calendar (null: plain day numbers), a preset to start from, canon's last day and its date. */
  calendar: () => req<CalendarState>("/world/calendar"),
  /** Save the calendar; ``today`` says which date an engine day is. */
  setCalendar: (calendar: Calendar, today: CalendarToday | null) =>
    req<CalendarState>("/world/calendar", { ...json({ calendar, today }), method: "PUT" }),
  removeCalendar: () => req<CalendarState>("/world/calendar", { method: "DELETE" }),
  codex: (kind: CodexKind, branch: string, day: number | null = null) =>
    req<{ day: number; rows: CodexRow[] }>(`/world/codex?kind=${kind}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  /** Today on canon is ``day`` (the party's day). */
  countdowns: () => req<Countdowns>("/world/countdowns"),
  countdown: (body: CountdownBody) => req<{ changed: boolean; day: number; id: string }>("/world/countdowns", json(body)),
  setToday: (day: number) => req<{ today: number }>("/world/today", { ...json({ day }), method: "PUT" }),
  undoEdit: (commit: string, branch: string) => req<{ undone: string }>("/world/undo-edit", json({ commit, branch })),
  editDoc: (id: string, body: { changes: Record<string, unknown>; branch: string; day: number | null }) =>
    req<{ id: string; changed: string[]; day: number }>(`/world/edit/${id}`, json(body)),
  names: (types: string[], branch: string, day: number | null) =>
    req<NamedDoc[]>(`/world/names?types=${enc(types.join(","))}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  markParty: (body: { place: string; state: "visited" | "heard" | "unknown"; branch: string; day: number | null }) =>
    req<{ place: string; state: string; day: number; changed: boolean; table_refreshed: boolean }>("/party/knowledge", json(body)),
  partyMapUrl: (branch: string, day: number | null, style?: PartyMapStyle) =>
    `/api/party/map.webp?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}${style ? `&style=${style}` : ""}&t=${Date.now()}`,
  partyMapToTable: (body: { branch: string; day: number | null; style?: PartyMapStyle }) =>
    req<{ title: string; vtt_map_id: string; replaced: number; places: { visited: number; heard: number } }>(
      "/party/map-to-table", json(body)),
  atlasFile: (slug: string, name: string) => `/api/atlas/files/${slug}/${name}`,
  atlasOuterFile: (slug: string, name: string) => `/api/atlas/files/${slug}/outer/${name}`,
  campaigns: () => req<Campaign[]>("/campaigns"),
  activateCampaign: (id: string) => req<{ active: string }>("/campaigns/active", json({ id })),
  deleteCampaign: (id: string) => req<any>(`/campaigns/${enc(id)}`, { method: "DELETE" }),
  copyCampaign: (id: string, label = "") => req<{ id: string; label: string }>(`/campaigns/${enc(id)}/copy`, json({ label })),
  shareCampaign: (id: string, users: string[]) =>
    req<{ id: string; shared: string[] }>(`/campaigns/${enc(id)}/share`, { ...json({ users }), method: "PUT" }),
  me: () => req<Me>("/me"),
  users: () => req<{ name: string; display: string }[]>("/users"),
  wizardSpec: () => req<WizardSpec>("/wizard/spec"),
  wizardBuild: (answers: WizardAnswers) => req<WizardJob>("/wizard/build", json(answers)),
  wizardJob: (id: string) => req<WizardJob>(`/wizard/jobs/${id}`),
  wizardUpload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ upload_id: string; name: string; states: number }>("/wizard/upload", { method: "POST", body: fd });
  },
  sketchUpload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<SketchUpload>("/wizard/sketch", { method: "POST", body: fd });
  },
  sketchRead: (id: string, corners: number[][]) => req<SketchReading>(`/wizard/sketch/${id}/read`, json({ corners })),
  sketchBuild: (id: string, body: SketchBuildBody) => req<SketchMade>(`/wizard/sketch/${id}/build`, json(body)),
  sketchFile: (id: string, name: "photo.jpg" | "flat.jpg" | "preview.png", v = 0) => `/api/wizard/sketch/${id}/${name}?v=${v}`,
  srdEntry: (id: string) => req<any>(`/srd/entry/${id}`),
  vttStatus: () => req<{ configured: boolean; reachable: boolean; url: string | null; error?: string }>("/vtt/status"),
  vttMaps: () => req<VttMap[]>("/vtt/maps"),
  linkMap: (placeId: string, body: { vtt_map_id: string; branch: string; day: number | null }) =>
    req<{ map: string }>(`/places/${placeId}/maps`, json(body)),
  unlinkMap: (mapId: string, branch: string, day: number | null) =>
    req<any>(`/maps/${mapId}?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`, { method: "DELETE" }),
  toTable: (placeId: string, body: { branch: string; day: number | null; map_doc_id?: string | null; mark_visited?: boolean }) =>
    req<{ map: LinkedMap | null; scene: { place: string; people: number; rumors: number; creatures: number } }>(
      `/places/${placeId}/to-table`, json(body)),
  srdInfo: () => req<{ attribution: string; license: string; counts: Record<string, number> }>("/srd"),
  mapBrief: (placeId: string, branch: string, day: number | null) =>
    req<MapBrief>(`/places/${placeId}/map-brief?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  paintMap: (placeId: string, body: { branch: string; day: number | null; description?: string; animate?: boolean }) =>
    req<{ job: string; brief: MapBrief }>(`/places/${placeId}/paint-map`, json(body)),
  collectPaint: (jobId: string) => req<PaintStatus>(`/vtt/jobs/${jobId}/collect`),
  replaceGenerated: (placeId: string, body: { branch: string; day: number | null; dry_run: boolean }) =>
    req<WizardVersion>(`/places/${placeId}/replace-generated`, json(body)),
  /** Render a settlement's town plan into the VTT library (and onto the table); poll collectPaint with the job */
  saveTownPlan: (placeId: string, body: { branch: string; day: number | null; push: boolean }) =>
    req<{ job: string; plan: TownPlan }>(`/places/${placeId}/town-plan`, json(body)),
  planPins: (placeId: string, branch: string, day: number | null) =>
    req<PlanPins>(`/places/${placeId}/plan-pins?branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  /** Pin places on the town's saved plan and redraw it; `job` (poll collectPaint) when it had to be drawn afresh */
  setPlanPins: (placeId: string, body: { branch: string; day: number | null; pins: Record<string, [number, number] | null> }) =>
    req<PlanPins & { asset: VttMap | null; job: string | null }>(`/places/${placeId}/plan-pins`, json(body)),
  paintTokens: (placeId: string, body: { branch: string; day: number | null }) =>
    req<{ queued: { name: string; job: string }[]; already: string[] }>(`/places/${placeId}/tokens`, json(body)),
  tableLog: () => req<TableLog>("/vtt/session-log"),
  session: (place?: string) => req<Tonight>(`/session${place ? `?place=${encodeURIComponent(place)}` : ""}`),
  sessionNote: (text: string) => req<unknown>("/session/note", json({ text })),
  ask: (q: string, place?: string | null) => req<AskAnswer>("/session/ask", json({ q, place: place ?? null })),
  homebrew: () => req<HomebrewState>("/homebrew"),
  saveHomebrew: (entry: HomebrewEntry, replace_uid?: string) =>
    req<HomebrewEntry>("/homebrew", json({ entry, replace_uid })),
  deleteHomebrew: (uid: string) => req<{ removed: string }>(`/homebrew/${enc(uid)}`, { method: "DELETE" }),
  homebrewFromSrd: (srdId: string) => req<HomebrewEntry>(`/homebrew/from-srd/${srdId}`),
  importHomebrew: (items: unknown[]) =>
    req<{ imported: number; rejected: { index: number; name: string | null; error: string }[] }>("/homebrew/import", json(items)),
  copyHomebrewToWorld: () => req<{ copied: number; campaign: string }>("/homebrew/copy-to-world", { method: "POST" }),
  searchSrd: (q: string, kind?: string) =>
    req<{ id: string; name: string; kind: HomebrewKind; detail: string }[]>(
      `/srd/search?q=${enc(q)}${kind ? `&kind=${kind}` : ""}`),
  tie: (body: { a: string; b: string; trust: number; label: string; both: boolean; end: boolean; branch: string; day: number | null }) =>
    req<{ changed: boolean; day: number }>("/world/tie", json(body)),
  desire: (body: { agent: string; kind?: DesireKind; target?: string | null; text?: string | null; priority?: number;
    replace?: string | null; end?: string | null; branch: string; day: number | null }) =>
    req<{ changed: boolean; day: number; id?: string }>("/world/desire", json(body)),
  goal: (body: { owner: string; goal?: string | null; name?: string; target?: string | null; segments?: number;
    progress?: number; every?: number; priority?: number; description?: string | null;
    end?: "achieved" | "failed" | "abandoned" | null; branch: string; day: number | null }) =>
    req<{ changed: boolean; day: number; id?: string }>("/world/goal", json(body)),
  knows: (body: { agent: string; fact: string; kind: "KNOWS" | "BELIEVES" | null; branch: string; day: number | null }) =>
    req<{ changed: boolean; day: number }>("/world/knows", json(body)),
  catalogue: (q: string, kind: "monster" | "species" | "item") =>
    req<CatalogueHit[]>(`/catalogue/search?q=${enc(q)}&kind=${kind}`),
  localBrief: (lon: number, lat: number, branch: string, day: number | null) =>
    req<LocalBrief>(`/atlas/local-brief?lon=${lon}&lat=${lat}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}`),
  /** A battle map of a spot: rendered from the town's plan (`renderer` "plan", or "auto" where one is on the globe)
   * or painted from the description; `condition` is how well kept the place looks (unset: from its descriptions) */
  paintLocal: (body: { lon: number; lat: number; branch: string; day: number | null; name?: string; description?: string;
    renderer?: "auto" | "plan" | "paint"; condition?: Condition | null }) =>
    req<{ place: string; name: string; job: string; renderer: "plan" | "paint" }>("/atlas/local-map", json(body)),
  /** Battle maps of a whole area (#160): the tiles round the spot (`radius` 1 = 3 x 3) or the town's whole plan, sent
   * across the battle-map farm in waves as one job in the tray; `preview` only counts them */
  localMaps: (body: { lon: number; lat: number; branch: string; day: number | null; area: "around" | "town";
    radius?: number; condition?: Condition | null; redo?: boolean; preview?: boolean }) =>
    req<LocalMaps>("/atlas/local-maps", json(body)),
  /** Save the plan of the town or village under a spot to the VTT library (and the table); poll collectPaint */
  planHere: (body: { lon: number; lat: number; branch: string; day: number | null; push: boolean }) =>
    req<{ place: string; name: string; job: string; plan: TownPlan }>("/atlas/local-plan", json(body)),
  /** Places, provinces, realms, people, creatures and things by name, best first, with where they are (the party's
   * view: only places the party knows) */
  searchAtlas: (q: string, branch: string, day: number | null, view: "dm" | "party" = "dm") =>
    req<{ id: string; name: string; type: string; kind: string | null; where: string | null; lon: number | null; lat: number | null }[]>(
      `/atlas/search?q=${enc(q)}&branch=${enc(branch)}${day !== null ? `&day=${day}` : ""}&view=${view}`),
  jobs: () => req<{ jobs: TrayJob[] }>("/jobs"),
  /** Take a finished job off the tray ("finished": all of them) */
  dismissJob: (id: string) => req<{ ok: boolean }>(`/jobs/${enc(id)}`, { method: "DELETE" }),
  stopJob: (id: string) => req<{ ok: boolean }>(`/jobs/${enc(id)}/stop`, { method: "POST" }),
  machines: () => req<Machines>("/machines"),
  machineJoinCode: () => req<{ code: string; expires: number }>("/machines/join-codes", { method: "POST" }),
  setMachine: (id: string, enabled: boolean) =>
    req<{ ok: boolean }>(`/machines/${enc(id)}`, { ...json({ enabled }), method: "PATCH" }),
  setMachineUses: (id: string, uses: Partial<Record<MachineUse, boolean>>) =>
    req<{ ok: boolean }>(`/machines/${enc(id)}`, { ...json({ uses }), method: "PATCH" }),
  removeMachine: (id: string) => req<{ ok: boolean }>(`/machines/${enc(id)}`, { method: "DELETE" }),
  villagePlan: (name: string, kind: string, lon: number, lat: number) =>
    req<TownPlan>(`/atlas/village-plan?name=${enc(name)}&kind=${enc(kind)}&lon=${lon}&lat=${lat}`),
};

/** A long job in the job tray: a painting, a town plan, portraits, or a forecast. */
export interface TrayJob {
  id: string;
  kind: "paint" | "town-plan" | "own-plan" | "portraits" | "plan-pins" | "forecast" | "world" | "battlemaps" | "tabletop";
  title: string;
  place: string | null;
  branch: string;
  campaign: string | null;
  ref: string | null;
  status: "running" | "done" | "failed";
  message: string | null;
  progress: number | null;
  error: string | null;
  resumable?: boolean;
  /** a batch of battle maps: Stop lets the maps in hand finish and starts no more */
  stoppable?: boolean;
  stop?: boolean;
  started_at: number;
  finished_at: number | null;
}

/** What a batch of battle maps makes: tiles to make, per wave, and how many already have a map (left alone). */
export interface LocalMaps { name: string | null; tiles: number; waves: number[]; existing: number; job: string | null }

/** How well kept a place looks on a battle map rendered from its plan (clean stone ... ivy and weeds). */
export type Condition = "pristine" | "kept" | "worn" | "overgrown";

/** A spot on the globe, described from the world around it (for a zoom-in battle map). */
/** Where a place dropped at a spot would be (GET /atlas/spot): its town, district, the building under it. */
export interface Spot {
  lon: number;
  lat: number;
  day: number;
  on_land: boolean;
  province: { id: string; name: string } | null;
  holder: { id: string; name: string } | null;  // who holds the province
  coast_km: number | null;
  settlement: { id: string | null; name: string; kind: string } | null;
  district: { id: string | null; name: string | null } | null;
  building: { kind: string; name: string | null } | null;
  inside: { id: string; name: string; kind: string | null }[];  // innermost first
}

export interface LocalBrief {
  name: string;
  description: string;
  day: number;
  existing: string | null;
  look: {
    lon: number; lat: number; on_land: boolean; nearest?: { name: string; km: number; direction: string };
    /** a battle map can be rendered from the atlas here (a town plan on the globe, or a road or river through open
     * country), its roads lined up with the globe's */
    renderable?: boolean;
    /** A town, city or village under the spot: its plan is the local map, rather than a painting */
    settlement?: { id: string | null; name: string; kind: string; km: number; plan: TownPlan | null;
      /** its plan is laid on the globe: a battle map can be rendered from its streets */
      on_globe?: boolean } | null;
  };
}

export interface MapBrief {
  place: string;
  branch: string;
  day: number;
  title: string;
  description: string;
  events: string[];
}

export interface PaintStatus {
  job: string;
  status: "queued" | "running" | "done" | "error";
  progress: number | null;
  message: string | null;
  error: string | null;
  linked: { map: string; place: string; day: number } | null;
}

export interface TableLog {
  summary: string;
  entries: number;
  notes: number;
  places: string[];
  start_day: number | null;
  end_day: number | null;
}
