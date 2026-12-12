"""#143: the worker paints on the least busy ComfyUI that has the painter's models (helper machines' too)."""
from battlemap import comfy_pick, paint


def test_the_painter_goes_where_its_models_are(monkeypatch):
    g = paint.graph("x", 0, 0.5, 0.5, 0.5, 8, 8)
    wanted = dict((n, f) for f, n in comfy_pick.needs(g))
    assert wanted["DreamShaperXL_Lightning.safetensors"] == ("checkpoints",)
    assert wanted["dnd_battlemap_sdxl.safetensors"] == ("loras",)
    full = {"checkpoints": ["DreamShaperXL_Lightning.safetensors"], "loras": ["dnd_battlemap_sdxl.safetensors"],
            "vae": ["sdxl_vae_fp16_fix.safetensors"], "controlnet": ["xinsir_tile_sdxl.safetensors"]}
    pool = [{"url": "http://full:8188", "models": full},
            {"url": "http://bare:8188", "models": {"checkpoints": ["DreamShaperXL_Lightning.safetensors"]}}]
    q = {"http://here:8188": 3, "http://full:8188": 1, "http://bare:8188": 0}
    monkeypatch.setattr(comfy_pick, "queue_length", lambda url: q.get(url))
    assert comfy_pick.pick("http://here:8188", pool, g) == "http://full:8188"  # bare lacks the LoRA and the rest
    q["http://full:8188"] = 3
    assert comfy_pick.pick("http://here:8188", pool, g) == "http://here:8188"  # a tie: this worker's own
    q.update({"http://here:8188": None, "http://full:8188": None})
    assert comfy_pick.pick("http://here:8188", pool, g) is None  # none answers: not painted
