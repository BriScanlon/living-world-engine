"""Download the battle-map renderer's CC0 textures (2k: colour, normal, roughness, displacement) and models (1k glTF)
from Poly Haven into the assets folder (``$BATTLEMAP_ASSETS``, default ``battlemap/assets``; ~100 MB).

    python battlemap/scripts/fetch_assets.py [textures] [models]
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("BATTLEMAP_ASSETS") or Path(__file__).resolve().parents[1] / "assets")
TEXTURES = {
    "cobbles": "cobblestone_floor_04", "flagstone": "stone_tiles_02", "planks": "brown_planks_05",
    "dirt": "brown_mud_dry", "grass": "sparse_grass", "roof_clay": "clay_roof_tiles_02", "roof_slate": "grey_roof_tiles",
    "brick": "castle_brick_07", "stone_wall": "rustic_stone_wall", "thatch": "thatch_roof_angled", "sand": "coast_sand_01",
    # regional and fantasy building materials (condition.MATERIALS)
    "reed": "reed_roof_04", "stone_slates": "roof_slates_02", "bark": "pine_bark", "log_wall": "wood_trunk_wall",
    "weatherboard": "weathered_plank_siding", "basalt": "volcanic_rock_tiles", "granite": "granite_wall",
    "marble": "marble_tiles", "copper": "green_metal_rust", "leather": "brown_leather", "felt": "leather_white",
    "sandstone": "large_sandstone_blocks", "scrap": "rusty_metal_sheet", "plaster_wall": "plastered_wall_02",
    # whitewashed flat roofs and walls: cracked old wash over plaster, lumpy hand-laid lime
    "whitewash": "preconcrete_wall_001", "lime_plaster": "medieval_wall_01",
}
MODELS = ["wooden_crate_01", "wooden_crate_02", "wine_barrel_01", "wooden_barrels_01", "barrel_03", "wicker_basket_01",
          "wooden_bucket_01", "painted_wooden_bench", "wooden_stool_01", "wooden_lantern_01", "treasure_chest",
          "tree_stump_01"]
UA = {"User-Agent": "living-world-engine-battlemap/1.0"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def save(url: str, to: Path) -> None:
    if to.exists() and to.stat().st_size:
        return
    to.parent.mkdir(parents=True, exist_ok=True)
    to.write_bytes(get(url))


def textures() -> None:
    for name, pid in TEXTURES.items():
        files = json.loads(get(f"https://api.polyhaven.com/files/{pid}"))
        for key, want in (("Diffuse", "diff"), ("nor_gl", "nor"), ("Rough", "rough"), ("Displacement", "disp")):
            m = files.get(key) or {}
            res = m.get("2k") or m.get("1k")
            if not res:
                continue
            f = res.get("jpg") or res.get("png")
            save(f["url"], ROOT / "textures" / name / f"{want}.{f['url'].rsplit('.', 1)[-1]}")
        print("texture", name, pid, flush=True)


def models() -> None:
    for pid in MODELS:
        files = json.loads(get(f"https://api.polyhaven.com/files/{pid}"))
        g = files["gltf"].get("1k") or next(iter(files["gltf"].values()))
        g = g["gltf"]
        out = ROOT / "models" / pid
        save(g["url"], out / f"{pid}.gltf")
        for rel, inc in (g.get("include") or {}).items():
            save(inc["url"], out / rel)
        print("model", pid, flush=True)


if __name__ == "__main__":
    which = sys.argv[1:] or ["textures", "models"]
    if "textures" in which:
        textures()
    if "models" in which:
        models()
    (ROOT / "CREDITS.txt").write_text("Textures and models from Poly Haven (https://polyhaven.com), CC0.\n"
                                      + "\n".join(f"texture {k}: {v}" for k, v in TEXTURES.items()) + "\n"
                                      + "\n".join(f"model: {m}" for m in MODELS) + "\n", encoding="utf-8")
