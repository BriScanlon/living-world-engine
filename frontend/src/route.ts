// Hash routes: every screen, every opened place (with its day, forecast and look) has a link that can be bookmarked,
// shared and stepped back through with the browser's Back.
//
//   #/session                   the Session screen: run the game night (the party's place, who's here, the table)
//   #/play                      the Play screen: your forecasts, the newest one's briefing
//   #/play/new                  a new forecast
//   #/play/<forecast>           that forecast's briefing (forecast = the branch name, URL-encoded)
//   #/world/place/<id>?day=&forecast=&look=
//   #/world?day=&forecast=&look=
//   #/card/<id>?day=&forecast=&view=party   a thing's card on its own page, without the globe
//   #/codex/<people|factions|places|things>   the world as lists
//   #/library/ingest · #/library/homebrew
//   #/history                   canon's history (undo)
//   #/new                       a new world
//   #/machines                  helper machines (admins)
//   #/assistant                 the DM assistant: a chat on the open world

export type LibraryTab = "ingest" | "homebrew";
export type CodexTab = "people" | "factions" | "places" | "things" | "companies";
const CODEX_TABS: CodexTab[] = ["people", "factions", "places", "things", "companies"];
export type WorldRoute = { page: "world"; place?: string; day?: number; forecast?: string; look?: string };
/** A card on its own page (no globe): ``view`` "party" shows it as the players know it. */
export type CardRoute = { page: "card"; id: string; day?: number; forecast?: string; view?: "dm" | "party" };
export type Route =
  | { page: "session" }
  | { page: "play"; forecast?: string }
  | WorldRoute
  | CardRoute
  | { page: "library"; tab: LibraryTab }
  | { page: "codex"; tab: CodexTab }
  | { page: "history" }
  | { page: "new" }
  | { page: "machines" }
  | { page: "assistant" };

// the old one-word hashes still open the right screen
const OLD: Record<string, Route> = {
  forecast: { page: "play", forecast: "new" }, briefing: { page: "play" }, branches: { page: "play" },
  atlas: { page: "world" }, time: { page: "history" }, ingest: { page: "library", tab: "ingest" },
  homebrew: { page: "library", tab: "homebrew" }, new: { page: "new" },
};

export function parse(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  if (OLD[raw]) return OLD[raw];
  const [path, query = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  const q = new URLSearchParams(query);
  switch (parts[0]) {
    case "session":
      return { page: "session" };
    case "play":
      return { page: "play", forecast: parts[1] };
    case "card": {
      const id = parts.slice(1).join("/");
      if (!id) return { page: "codex", tab: "people" };
      return { page: "card", id, day: dayOf(q.get("day")), forecast: q.get("forecast") ?? undefined,
               view: q.get("view") === "party" ? "party" : undefined };
    }
    case "world": {
      const day = q.get("day");
      return {
        page: "world", place: parts[1] === "place" ? parts.slice(2).join("/") || undefined : undefined,
        day: day !== null && day !== "" && !Number.isNaN(+day) ? +day : undefined,
        forecast: q.get("forecast") ?? undefined, look: q.get("look") ?? undefined,
      };
    }
    case "library":
      return { page: "library", tab: parts[1] === "homebrew" ? "homebrew" : "ingest" };
    case "codex":
      return { page: "codex", tab: CODEX_TABS.includes(parts[1] as CodexTab) ? parts[1] as CodexTab : "people" };
    case "history":
      return { page: "history" };
    case "new":
      return { page: "new" };
    case "machines":
      return { page: "machines" };
    case "assistant":
      return { page: "assistant" };
    default:
      return { page: "world" };
  }
}

const dayOf = (day: string | null) => (day !== null && day !== "" && !Number.isNaN(+day) ? +day : undefined);
const idPath = (id: string) => id.split("/").map(encodeURIComponent).join("/");

export function format(r: Route): string {
  switch (r.page) {
    case "card": {
      const q = new URLSearchParams();
      if (r.day !== undefined) q.set("day", String(r.day));
      if (r.forecast) q.set("forecast", r.forecast);
      if (r.view === "party") q.set("view", "party");
      const qs = q.toString();
      return `#/card/${idPath(r.id)}${qs ? `?${qs}` : ""}`;
    }
    case "play":
      return r.forecast ? `#/play/${encodeURIComponent(r.forecast)}` : "#/play";
    case "world": {
      const q = new URLSearchParams();
      if (r.day !== undefined) q.set("day", String(r.day));
      if (r.forecast) q.set("forecast", r.forecast);
      if (r.look && r.look !== "data") q.set("look", r.look);
      const qs = q.toString();
      return `#/world${r.place ? `/place/${r.place.split("/").map(encodeURIComponent).join("/")}` : ""}${qs ? `?${qs}` : ""}`;
    }
    case "library":
      return `#/library/${r.tab}`;
    case "codex":
      return `#/codex/${r.tab}`;
    default:
      return `#/${r.page}`;
  }
}

/** Go to a route: a new history entry (Back returns), or with `replace` the same entry updated (a slider moved). */
export function navigate(r: Route, replace = false) {
  const hash = format(r);
  if (hash === window.location.hash) return;
  if (replace) {
    window.history.replaceState(window.history.state, "", hash);
  } else {
    window.location.hash = hash;
  }
}
