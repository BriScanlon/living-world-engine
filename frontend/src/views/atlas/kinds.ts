// Kinds of places (no map code, so a card can use them without loading MapLibre): their icons, the chips offered
// when adding one, settlements' kinds and sizes.

/** A place's kind as a small picture on the globe, close in (from PLACE_ICONS_FROM): what the DM adds with "Add a
 * place here", and the kinds a town plan gives its buildings (atlas/buildings.py). Drawn from emoji on a disc, so no
 * sprite sheet: the label fonts are bundled glyphs, which have no emoji. */
export const PLACE_ICONS: Record<string, string> = {
  tavern: "🍺", inn: "🛏️", temple: "🏛️", chapel: "⛪", shrine: "🕯️", shop: "🧺", market: "⚖️", smithy: "⚒️",
  guildhall: "📜", manor: "🏡", palace: "👑", castle: "🏰", keep: "🏰", fort: "🛡️", tower: "🗼", barracks: "⚔️", docks: "⚓",
  warehouse: "📦", hideout: "🗝️", park: "🌳", landmark: "🗿", ruin: "🏚️", camp: "⛺", cave: "🕳️", mine: "⛏️",
  mill: "🌾", watermill: "🌾", windmill: "🌾", granary: "🌾", stables: "🐎", bathhouse: "♨️", brewery: "🍺",
  playhouse: "🎭", theatre: "🎭", fightpit: "🥊", arena: "🥊", graveyard: "🪦", library: "📚", school: "📚",
  workshop: "🔨", tannery: "🔨", pottery: "🔨", house: "🏠", building: "🏠", farm: "🐄", bridge: "🌉", lair: "🐉", dungeon: "⛏",
  quarry: "🪨", "lumber camp": "🪓", fishery: "🐟",
};
/** Workings that add a material to their province (atlas/resources.py WORKINGS): what each makes unless told. */
export const WORKINGS: Record<string, string> = { mine: "iron", quarry: "stone", "lumber camp": "timber", fishery: "fish", farm: "grain" };
/** The kinds offered as buttons when adding a place (any other can be typed). */
export const KIND_CHIPS = ["tavern", "inn", "temple", "shrine", "shop", "smithy", "guildhall", "manor", "house", "barracks",
  "docks", "hideout", "landmark", "ruin", "camp", "cave", "tower", "lair", "mine", "quarry", "lumber camp", "fishery", "farm"];
export const PLACE_ICONS_FROM = 13;
/** Settlements and strongholds the DM can found: they stand on their own, have people and a holder, and are drawn on
 * the parchment map (atlas/added.py). */
export const SETTLE_CHIPS: [string, string][] = [["hamlet", "🛖"], ["village", "🏘️"], ["town", "🏙️"], ["city", "🏙️"],
  ["capital", "👑"], ["castle", "🏰"], ["fort", "🛡️"], ["tower", "🗼"]];
export const SETTLEMENT_KINDS = ["hamlet", "village", "town", "city", "capital"];
export const HELD_KINDS = [...SETTLEMENT_KINDS, "castle", "keep", "fort", "tower"];
export const POPULATION_GUESS: Record<string, number> = { hamlet: 60, village: 300, town: 3000, city: 15000, capital: 40000,
  castle: 150, keep: 80, fort: 120, tower: 10 };
/** Settlements aren't moved by hand: their plans, villages and battle maps are laid where they stand. */
export const NOT_MOVED = ["continent", "capital", "city", "town", "village", "hamlet"];
