# Battle-map worker

Turns a settlement plan (streets, houses, walls, piers, greens, as the town plans in the world engine have them) into
an illustrated top-down battle map: the plan is built as a 3D scene in **Blender** and rendered straight down, then
**ComfyUI** repaints the render in a hand-painted style, tile by tile, keeping every wall and street where the plan
has it. The world engine asks for one through the VTT (*✦ Battle map here* in the atlas, inside a town whose plan
is on the globe); the map lands in the VTT library at true scale.

```
world engine  POST /api/atlas/local-map {renderer: "plan"}  (the town's plan as laid on the globe, the spot, words)
   └─► VTT    POST /api/battlemaps  (job "battlemap")
         └─► battle-map worker  POST /jobs ─► prep ─► Blender ─► grade ─► ComfyUI paint ─► furnish ─► map.jpg
   ◄── VTT library: source "battlemap", 70 px a 5 ft square (no grid drawn: the table draws its own)
```

It is a separate service because it needs Blender and, for the painted finish, a GPU running ComfyUI: neither
belongs in the server's containers. One machine can run both, or the worker can run on one PC and ComfyUI on
another on the LAN.

## Pipeline

| Stage | Code | What |
|---|---|---|
| prep | `prep.py` | Cuts a window (default 40 x 28 five-foot squares) round `at`: a feature (`market`, `gate`, `docks`, `green`, a landmark kind such as `well`), plan metres `X,Y`, or `lonlat:LON,LAT` for a plan laid on the globe. Derives land and sea, paved town, roads, squares, greens, fields, houses (each plan footprint squared up inside itself, so houses sharing a wall are never built through each other; big blocks split into plots), pavements, quay edges, piers, walls with towers and gates, bridges, trees, hedges, verges, grass tufts and weeds; sites a stronghold landmark (`watchtower`, `keep`, `fort`) clear of the road, its gate turned to it, a track out, and keeps trees and houses off its ground. Decides **village** (grass, earth lanes, thatch) or **town** (cobbles, clay and slate). |
| condition | `condition.py` | How well kept the place is: `pristine`, `kept`, `worn`, `overgrown`. Given, or read from the place's description (`abandoned`, `ruined`, `crumbling` -> overgrown; `royal`, `gleaming`, `well-kept` -> pristine; `old`, `poor`, `weathered` -> worn; else kept). It sets how much grime the materials carry and how green (moss) it is, how much ivy climbs walls, towers and houses, how thick the weeds grow (cobble joints, wall feet, grass outside the walls), and words for the painter's prompt and negative prompt. The `climate` (`dry`, `warm`, `temperate`, `wet`, `cold`; the engine picks it from the biome and latitude) decides what that wear looks like and, through `condition.BUILDINGS`, what houses are built of (roof kinds by weight for towns and villages: clay, slate, thatch, wooden shingle, turf, flat behind a parapet (whitewash over plaster, cracked and chipped, or lumpy lime worn to ochre: scans tinted white, never a plain colour, or the painter leaves the roof blank; some bare packed earth); walls: plaster, stone, limewash, mud brick, timber, logs; and words for the painter) and how they are shaped (`style`: roof pitch, eaves, wall height, chimneys or smoke holes, dormers, boards crossed over the gables, domes on big flat-roofed houses, roof terraces, and the temple's walls, roof and dome or spire). Wear: dry country gets no moss or ivy, fewer weeds faded to straw, scrub instead of meadow flowers, sun-bleached thatch, pale dusty grime and words for dust and dry scrub, and once worn or overgrown, sand blown against the house and wall feet and in patches over the paving (`drifts`); warm (Mediterranean) country is half as dusty, with a little moss and ivy, whitewash under terracotta; wet country greens faster; a `people` (`condition.PEOPLES`: dwarf, wood_elf, high_elf, halfling, orc, lizardfolk, gnome, necropolis, arcane; given, or read from the description) brings its own roofs, walls and shapes (`style.shapes`: house, round house, tent, mound; and chances of stilts, stepped tiers, corner turrets or crystal spires, brass pipes, forge chimneys) whatever the climate; a `culture` (`condition.CULTURES`: the atlas's culture types naval, highland, river, lake, nomadic, hunting) shifts the mix; a `district` (rich, ordinary, poor; given, or from the plan's district names) makes the dear kinds (`condition.DEAR`: dressed stone, tile, metal) or the cheap ones (`CHEAP`: straw, hide, scrap) likelier, a small house one step poorer and a big one richer; cold country has a little moss and no ivy. |
| render | `blender/build.py` (with `scene3.py`, `scene.py`, `render.py`) | Blender 4.2, Cycles, headless. Houses with hipped and gabled roofs (clay, slate, thatch in several tints and states of wear), churches with towers and a churchyard of graves round them (headstones, ledger stones, tomb chests: on the plan's own grid, so neighbouring maps agree), a tower mill on the edge (its sails upright, seen edge on), the trades cut open with their roofs off to show what they are (a smithy's forge and anvil, an inn's or tavern's bar, barrels and tables, a guildhall's high table on its dais and long tables down the sides, a bathhouse's pools, a brewery's coppers and vats, a granary's bays of grain), a tannery's dye vats and a potter's open kilns in their yards, a playhouse (a ring of thatched galleries round an open yard, its stage under a canopy on two pillars) and a fighting pit (galleries, benches stepping down to a barrier round a sanded pit, a stake, a cage), an inn's covered wagon, crenellated town walls with round towers and gatehouses, strongholds whole (a watchtower, a keep in its walled bailey, a palisade fort in its ditch), market stalls with striped awnings, piers on posts with boats, trees, hedgerows, clutter by context (crates, barrels, carts, woodpiles, washing lines). Lit by sun and sky; 70 px a square at `BATTLEMAP_SCALE=0.5`. |
| grade | `grade.py` | Vignette, warmth, contrast. |
| paint | `paint.py` | ComfyUI img2img per 1024 px tile (128 px feathered overlap): DreamShaper XL Lightning + the D&D battle-map LoRA, the tile as both the starting latent (denoise 0.8) and the ControlNet-tile guide (0.45), so the layout stays put while the surface becomes painted. A second, gentler pass repaints open water. The prompt says what is on this window (market stalls, walls, piers, church, fields, village or town, the condition) so the painter keeps it rather than turning awnings into planks or battlements into crates. |
| furnish | `furnish.py` | A parchment name tag on each named building (Smithy, Inn, Temple...; not on the clean picture the globe shows; `labels: false` leaves them off), and the title cartouche, compass rose and "1 square = 5 feet". |

A map takes about 1-3 minutes in Blender (on a GTX 1660 Ti class GPU) and about 2 minutes to paint (RX 7900 XT).

## Setting up

### 1. The worker (where Blender runs)

```bash
pip install -r battlemap/requirements.txt
# Blender 4.2 LTS: https://www.blender.org/download/lts/4-2/ (unzip anywhere)
python battlemap/scripts/fetch_assets.py           # CC0 textures and models from Poly Haven, ~100 MB, into battlemap/assets
BLENDER=/path/to/blender COMFY_URL=http://gpu-pc:8188 \
  uvicorn battlemap.worker:app --host 0.0.0.0 --port 8095   # from the repo root
```

On Windows (PowerShell):

```powershell
$env:BLENDER = "D:\tools\blender-4.2.5-windows-x64\blender.exe"
$env:COMFY_URL = "http://192.168.1.60:8188"
python -m uvicorn battlemap.worker:app --host 0.0.0.0 --port 8095
```

| Variable | Default | Purpose |
|---|---|---|
| `BLENDER` | `blender` | Blender executable |
| `BATTLEMAP_ASSETS` | `battlemap/assets` | textures/ and models/ (from `scripts/fetch_assets.py`) |
| `COMFY_URL` | `http://127.0.0.1:8188` | ComfyUI for the painted finish; unreachable = the render is used unpainted |
| `BATTLEMAP_KEY` | empty | shared key: callers send it as `X-Battlemap-Key` (set the same as `VTT_BATTLEMAP_KEY`) |
| `BATTLEMAP_SCALE` | `0.5` | of 140 px a square: 0.5 = 70 px a square (a 40 x 28 map is 2800 x 1960) |
| `BATTLEMAP_WORK` | temp dir | job folders (kept a day) |
| `BATTLEMAP_RENDER_TIMEOUT_S` | `1800` | Blender's time limit per map |

More workers make a farm (#158): run one on a helper machine (see the main README's helper machines) and the VTT
sends each map to the least busy; `/health`'s `active` (jobs waiting or being worked on) is what it compares.

Then point the VTT at it: `VTT_BATTLEMAP_URL=http://worker-pc:8095` (and `VTT_BATTLEMAP_KEY`) in the root `.env`,
and `docker compose up -d vtt`. `GET /api/battlemaps/health` on the VTT shows whether it sees the worker, Blender,
the textures and ComfyUI.

### 2. ComfyUI (the painted finish)

ComfyUI is a node-based Stable Diffusion server; the worker drives it over its HTTP API (`/upload/image`,
`/prompt`, `/history`, `/view`). Any machine with a GPU of 12 GB or more does; 20 GB is comfortable.

- **Windows + AMD (ROCm)**, as the project's own GPU PC (RX 7900 XT): `battlemap/scripts/setup_comfyui.ps1` in an
  Administrator PowerShell. It clones ComfyUI, installs AMD's ROCm PyTorch wheels, downloads the models below and
  opens port 8188 to the LAN. `-Nvidia` installs CUDA PyTorch instead; `-ComfyDir` picks the folder.
- **Linux**: `COMFY_DIR=~/ComfyUI bash battlemap/scripts/setup_comfyui.sh` (NVIDIA; `ROCM=1` for AMD).
- Start it listening on the LAN: `python main.py --listen 0.0.0.0 --port 8188` (in ComfyUI's venv), and leave it
  running.

Models (downloaded by the setup scripts, never committed; check each model's licence for your use):

| ComfyUI folder | File | Source |
|---|---|---|
| `models/checkpoints` | `DreamShaperXL_Lightning.safetensors` | [Lykon/dreamshaper-xl-lightning](https://huggingface.co/Lykon/dreamshaper-xl-lightning) |
| `models/loras` | `dnd_battlemap_sdxl.safetensors` | [Fixedbot/sdxl_dnd_battlemap_lora](https://huggingface.co/Fixedbot/sdxl_dnd_battlemap_lora) |
| `models/controlnet` | `xinsir_tile_sdxl.safetensors` | [xinsir/controlnet-tile-sdxl-1.0](https://huggingface.co/xinsir/controlnet-tile-sdxl-1.0) |
| `models/vae` | `sdxl_vae_fp16_fix.safetensors` | [madebyollin/sdxl-vae-fp16-fix](https://huggingface.co/madebyollin/sdxl-vae-fp16-fix) |

The graph the worker sends for each tile is in `workflows/paint_tile_api.json` (ComfyUI's API format: load it with
*Workflow -> Open*, put a picture in node 5 to try it by hand). Settings that matter: 8 steps, CFG 2, sampler
`dpmpp_sde` / `karras` (Lightning), denoise 0.8, ControlNet tile strength 0.45, LoRA 1.0. Lower denoise keeps more of
the render (0.55 is barely painted); two passes over-ink.

The painter shares the GPU with anything else on it: an LLM resident in the same card's memory (Ollama) can push
SDXL out of VRAM and make tiles take minutes. Stop it, or give ComfyUI a card of its own.

## API

| Method | Path | |
|---|---|---|
| GET | `/health` | Blender found, assets there, ComfyUI reachable, queue length, `px_per_square`, the conditions and climates |
| POST | `/jobs` | `{plan, land?, at, size, condition?, climate?, people?, culture?, district?, margin?, context?, description?, title?, subtitle?, mode: day\|evening, paint, seed}` -> a job |
| GET | `/jobs/{id}` | `status` (queued, running, done, error), `stage` (prep, render, paint, furnish), `progress`, `condition`, `climate`, `kind`, `squares`, `painted`, `px_per_square` |
| | | `margin` squares are rendered round the map and `context` (up to 8 `{image: base64 JPEG, dx, dy}`: the maps next door, their centres in metres east and north of this one's) is laid into that frame and given to the painter: it starts from their paint and keeps it in the overlap, fading into its own (`paint.keep`); the map is the core, the padded picture is kept. Everything prep and the builder choose at random is seeded by where it stands on the plan, so overlapping maps build the same houses, trees and clutter |
| GET | `/jobs/{id}/image` | the finished map (JPEG); `?clean=true`: without title, compass and scale (the atlas lays that one on the globe); `?padded=true`: a tile's painted picture with its margin |

`plan` is GeoJSON: a generator's export (Watabou's City Generator "Export as JSON" or the engine's own `citygen`:
features keyed by `id`, metres) or a plan as the engine lays it on the globe (`layer` on every feature, lon/lat round
`properties.anchor`; send `land` with it so the sea is sea). Jobs go through two lanes, each one job at a time and in order: render (prep and Blender) and paint (ComfyUI, furnish), so with ComfyUI on another machine the next map renders while the last is painted (`BATTLEMAP_LANES=1`, or ComfyUI on the same machine: one lane).

## Tests

```bash
python -m pytest -q battlemap/tests     # prep, condition and the job API (Blender and ComfyUI stubbed)
```

## Credits

Textures and models: [Poly Haven](https://polyhaven.com), CC0 (listed in `assets/CREDITS.txt` once fetched).
