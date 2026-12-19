# Economy: design

Status: phase 1 built (`simulation/economy.py`, `atlas/shops.py`); phase 2 steps 1-2 built (raw materials, goods on the move). Research behind it: *Living world economy and gaps* (kept outside the repo).
Decisions below were taken with the DM on 2026-12-14; each one was the report's recommended default.

## Decisions

| Question | Decision |
|---|---|
| Grain | Market towns of 1,000+ people. Villages and hamlets are pooled into their `near` town, the rest of a province is a rural pool. Shops are never simulated one by one. |
| Goods | None in phase 1 (prosperity only). About 8 categories in phase 2. |
| At the table | Shop sheets with a price modifier per town by prosperity band (about +-10-50%); "out of stock" lines in shortages (phase 2). No haggling. |
| DM confirmation | Economy changes ride the forecast branch and are merged or cherry-picked like everything else. The briefing shows band crossings and caravan losses only. |
| `Faction.resources` | Was 1 point = 100 gp; that made a realm of millions earn 100x its treasury a day. Now money is gold in `Faction.treasury`, and `resources` is its **means**, 0-100 on a log scale (9,000 gp 39, 100,000 gp 60, 3M gp 90), for prompts and battles. |
| Party coin ledger | None. Party sales are events that move a town's prosperity (within its liquidity). |
| Treasury history | By bands: exact numbers stay where they are, band changes become Events (valid time). |
| Prices and taxes from LLMs | Never directly. Agents choose bounded policies (phase 2); code applies clamped effects. |
| Price list | SRD 5.2.1 as captured plus homebrew prices. Fix the parser so weapon and armour tables are captured; verify magic-item prices by rarity before encoding them. |
| Calendar | Per world: a wizard step with months, four seasons and holy days, defaulting to a 12-month year. Needed before phase 2. |
| Famine and war | Famine prices capped at about 3x; recovery by a capped step, so a bad season is a story, not a death spiral. |

## The bug this fixes first

Treasuries only go down. `warfare.upkeep` charges a point per `UPKEEP_TROOPS` (100) troops **per round** whatever
the round's length, and the only income is a `trade` action (+6 in mock mode). Long forecasts bankrupt factions with
armies and their men desert. Caravans count as fighters (`strength.Forces.side`), pay upkeep, carry nothing and never
move by themselves.

## Phase 1: prosperity ledger (no goods)

New module `backend/simulation/economy.py`, one deterministic step per round in `world_arbiter`, **before
`warfare.upkeep`**, on the same Mutator (no LLM calls, nothing new for mock mode).

**Prosperity.** `Location.prosperity` (INT 0-100, in `INT_FIELDS`, applied by `main._bootstrap`) on settlements;
bands `ruined` < 20 <= `poor` < 45 <= `steady` < 75 <= `thriving`. Missing means the baseline, `BASELINE` 60, so
existing worlds need no backfill. Province `prosperity` covers its rural pool.
- Shocks, from the round's applied events and reports: an attack or raid at the place -15, control changing hands
  -20, a battle within a day's ride -10, a company routed there -5; party loot sold there +5 (below).
- Recovery towards the baseline by `RECOVER_PER_DAY` (1) a day of the round, never past it; thriving is reached
  only by sustained trade (caravan arrivals +2 each, capped).
- A band crossing writes an Event (`event_type` `economy`, at the place, witnessed by locals) so it spreads as a
  rumour, reaches agents through `known_ids`, and shows in the briefing (`shifts.prosperity`).

**Tax income.** Per day of the round, each holder gets `population x TAX_GP_PER_HEAD_DAY x band_rate x burden_rate`
in gp into its treasury, plus its `other_income` (mines, tribute, tolls; gp a day). `tax_burden` light / normal /
heavy / war takes 0.5 / 1 / 1.5 / 2x the taxes and makes its places settle at the baseline +5 / 0 / -10 / -25, so a
realm on a war footing pays for its army with poorer towns. Towns pay whoever holds them (a
`ControlEdge`, else the province's controller); the rural pool (`Province.population` less its towns) pays the
province's controller. `band_rate`: ruined 0.2, poor 0.6, steady 1.0, thriving 1.4.

**Upkeep per day.** `upkeep` changes from per round to per day: `SOLDIER_GP_DAY` (0.2 gp, the SRD untrained
hireling's 2 sp) per trooper, or the company's own `wage` (2 gp a trained soldier, more for an elite guard). Calibrated so a steady realm keeps about one soldier per 70
people (`TAX_GP_PER_HEAD_DAY` = 0.003); a realm at war spends its savings, one at peace saves.

**Caravans.** A caravan Company gets `trade_with` (a Location). When idle at either end it `march`es to the other;
each arrival pays its faction `gravity(pop_a, pop_b) / km` (capped) and gives both towns +2 prosperity. An
`intercepts` rout plunders it: the trip's takings go to the winner's faction, an Event names the loss, and the
caravan limps home. Caravans leave `Forces.side` musters and pay no troop upkeep (guards are paid from takings).

**Party loot.** `POST /api/world/sell` (or a briefing/session-log line): the party sells for N gp in a town. That
town's liquidity is `population x LIQUIDITY_GP` (about 0.5 gp a head) less sales in the last 30 days; above it the
sale is refused ("nobody here can pay that"). An accepted sale is an Event, +5 prosperity (capped), and the
holder's treasury gains its toll in points.

**Agents.** `agent_context` gains the agent's faction treasury band (`broke` / `tight` / `comfortable` / `rich`)
and the prosperity bands of places it holds or knows, so a broke faction looks for coin and a rich one hires.

**Shops (the shops and markets epic, built on this).** Not simulated. A place card's *Shops* tab asks
`GET /api/world/shops?place=` for a generated sheet: businesses from MDME support values over the catchment
(the town plus its pooled villages), checked against the town plan's building kinds (`atlas/buildings.py`), stock
lines from the SRD catalogue (and homebrew), prices x the band modifier (ruined +50%, poor +20%, steady 0,
thriving -10%), seeded by place and day so it's stable. *Make it real* founds the shop through `graph.found.found`:
a `Location` (`location_type` `shop`) with a keeper Character, workers, and `OWNS` Items; only those persist.

**Briefing.** `shifts.resources` gains income and upkeep lines; new `shifts.prosperity` (band changes) and
`shifts.trade` (caravan arrivals and losses).

**Tests.** Treasury balance over a long mock forecast (a steady realm with a modest army doesn't go broke; one
at war does); shocks and recovery; caravan trips, takings and plunder; liquidity refusals; shop sheets seeded
and stable; existing warfare tests still pass with per-day upkeep.

## Phase 2, step 1: raw materials from the land (done)

`backend/atlas/resources.py`. Every province produces gp a day of grain, livestock, timber, fish, stone, iron, copper,
tin, silver, gold and gems from its atlas cells (biome, height, coast, rivers and lakes, ports; ore deposits seeded by
place), worked by its people (1,000 a cell for full output) at its fortunes' rate, plus mines, quarries, lumber camps,
fisheries and farms the DM marks (200 gp a day each). The holder takes a royalty each forecast day (metals and gems a
fifth; timber, stone, fish a twentieth; farming none, as the head tax covers it). Shops price and stock by local supply
(plentiful x0.85 price, scarce x1.3 and thinner), and fishmongers appear only where fish is landed. On Orelin: Eldoria
is a breadbasket (grain ~13k gp a day, almost no metal, ~270 gp royalties); the hill realms earn more (Rukkrag ~1,600).

## Phase 2, step 2: goods on the move (done)

Caravans carry a load each leg: what their province has plenty of and the other end lacks (scarce there first), else
metals or gems the other end doesn't make, up to 600 gp (5 days of the origin's output of it). Delivered, it earns a
quarter on top of the trip's takings and keeps the destination's province supplied for 30 days (scarce counts as
usual in its shops). A caravan with no fixed route picks the best-paying market within 12 days' walk in another
province, never one an enemy holds, and comes home between trips. Plundered, the load goes to the raiders; if the
town was short of it, it runs short: an event, -5 prosperity, dearer prices. A hostile action (seize, sabotage,
attack, steal) at a mine or other working stops it for 30 days; one held by someone other than its province's holder
pays the royalty to them. The load is written in the journey's note, so there's no new schema.

## Treasure and magic (done)

Agreed with the DM on 2026-12-14 (items 1 to 4 of "treasure and magic from adventurers", plus the magic attitude):
- **Hoards come home.** NPC adventurers who clear a lair bring back coin by the strongest monster's tier (the dungeon
  builder's hoard sizes) and spend it in the nearest town, as far as that town can pay.
- **Treasure-trove law.** The land's holder takes a fifth. A holder that shuns magic seizes the magic items found.
- **Boom towns.** Loot coin spent lately raises a town's prices, up to +25% when it has taken all it can.
- **Black market.** The party can sell magic where it's shunned only on the black market: secret, with no lift or
  toll, and a 25% chance the holder learns of it.
- **Lairs** lower the fortunes nearby towns settle at (-5 each within 25 km, -15 at most) and fall on caravans whose
  road passes within 10 km (30% a lair), until they're cleared.

Later, with goods and harvests: spellcasting services, magic that works the land, magic items counted as wealth.

## Living dungeons (done)

`simulation/dungeons.py`, after the round's fights and before `economy.step`:
- **Raids.** Raider lairs (warren, hideout, lair kinds, or their creatures) fall on the nearest settlement within
  25 km (25% a round). Defence = companies standing there + a guard (CR 1/8) per 50 people; the fight is the
  adventurers' logistic. Won: a `conflict` at the town (`shocks` -15) and the holder FEARS the lair (`quests.BOUNTY`).
  Lost: the raiders' weakest band is killed.
- **Scattering.** A lair's strongest creature slain (anyone's event) -> the weaker ones left are ended, a `world` event.
- **Restocking.** A dungeon emptied 30+ days ago: 30% a round, creatures of its kind worth 75% of the XP it lost.

## Phase 2: market towns with goods bands (after the calendar)

- About 8 categories: grain/food, livestock, timber, ore/metal, cloth, tools/arms, luxuries, reagents.
- Production per day from population, biome, buildings and season; consumption from population and lodging tier.
- Numbers in a side store (`.npz` per branch and round beside `runs/`, so resumes are safe).
- Each round: produce and consume; ship along the K cheapest travel edges by price gap less transport cost
  (capped by caravan capacity); price = SRD base x clamp(k^((target - days) / target), min, max), famine cap 3x.
- One `Market` doc per town, ended and replaced only when a category changes band
  (glut / normal / scarce / shortage / famine, with hysteresis). Band changes are Events: rumours carry prices at news
  speed, spies report distant prices, famine adds NEEDS food desires.
- LLM policies from a menu (embargo, a 5-15% toll on a road, open a route, hoard grain), clamped, each with a mock
  rule; seeded harvests per province per season (about one bad year in eight).
- Shop sheets then show shortages as "out of stock" and prices from the town's bands.

## Other systems, in the agreed order of payoff

1. Hooks and quests generated from what changed (only what the party could have heard).
2. Calendar, seasons and festivals (unblocks phase 2, winter campaigning, holy days).
3. Succession and leader death.
4. Party reputation and standing with factions.
5. A pacing "storyteller" with DM dials.
6. Law, crime and bounties.
7. Disease and plague.
8. Religions as agents.

Then monster ecology, weather events, refugees, noble houses, criers, construction and ruin. Deferred: births and
ageing, hourly NPC schedules, magic as a world force.
