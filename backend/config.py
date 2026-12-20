"""Runtime configuration (environment variables / .env)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


LLM_KINDS = ("session", "agent", "arbiter", "rumors", "extract", "prose", "assistant")  # kinds of LLM call


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # TerminusDB
    terminusdb_url: str = "http://127.0.0.1:6363/"
    terminusdb_user: str = "admin"
    terminusdb_pass: str = "root"
    terminusdb_team: str = "admin"
    terminusdb_db: str = "living_world"

    # App
    seed_on_startup: bool = True
    log_level: str = "INFO"
    cors_origins: str = "*"

    # LLM
    mock_llm: bool = True
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "llama3.1:8b"
    llm_temperature: float = 0.7
    llm_json_mode: Literal["json_object", "json_schema", "none"] = "json_object"
    llm_concurrency: int = 4  # calls at once per LLM server (LLM_BASE_URL, and each helper's Ollama)
    llm_pool: bool = True  # helper machines' Ollama take calls too (#142)
    comfy_pool: bool = True  # helper machines' ComfyUI are sent to the VTT for its paintings (#143)
    battlemap_farm: bool = True  # helper machines' battle-map workers are sent to the VTT (#158)
    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 2
    # Cap on each reply, so a model that starts looping stops instead of running until the timeout.
    # The largest legitimate reply seen so far is about 1.5K tokens (lore extraction).
    llm_max_tokens: int = 4096
    # The model's context window in tokens, if known (0 = unknown): only used to warn before sending a prompt that
    # likely won't fit with room for LLM_MAX_TOKENS of reply.
    llm_context_tokens: int = 0
    # Sent as reasoning_effort when set: none | low | medium | high ("none" turns a reasoning model's thinking off).
    llm_reasoning_effort: Literal["", "none", "minimal", "low", "medium", "high"] = ""
    # A model for each kind of call (blank = LLM_MODEL): LLM_MODEL_SESSION (the session notes), _AGENT (each NPC's
    # and faction's intent), _ARBITER (what happens), _RUMORS, _EXTRACT (lore from notes), _PROSE (the wizard's).
    # Calls go to whichever servers have the model (LLM_BASE_URL's Ollama and/or helpers'), else LLM_MODEL (llm.pool).
    llm_model_session: str = ""
    llm_model_agent: str = ""
    llm_model_arbiter: str = ""
    llm_model_rumors: str = ""
    llm_model_extract: str = ""
    llm_model_prose: str = ""
    llm_model_assistant: str = ""

    def model_for(self, kind: str | None = None) -> str:
        """The model for a kind of call (``LLM_KINDS``): its own setting, else LLM_MODEL."""
        if kind is not None and kind not in LLM_KINDS:
            raise ValueError(f"Unknown kind of LLM call {kind!r}")
        return (getattr(self, f"llm_model_{kind}") if kind else "") or self.llm_model

    def llm_models(self) -> dict[str, str]:
        """Each kind of call and its model."""
        return {k: self.model_for(k) for k in LLM_KINDS}

    # Simulation
    round_length_days: int = 3
    max_rounds: int = 4
    activation_hops: int = 2
    goal_priority_threshold: float = 0.6

    # Ingestion
    whisper_model: str = "base"
    upload_dir: str = "/tmp/lwe_uploads"

    # World Atlas
    atlas_dir: str = "./data/atlas"
    # Forecast run records and checkpoints (default: runs/ next to the atlas folder, in the data volume)
    runs_dir: str = ""
    # TerminusDB database holding the homebrew library (custom creatures, peoples, items shared by every world)
    homebrew_db: str = "homebrew_library"
    rules_db: str = "srd_rules"  # the SRD rules (srd/rules.py), shared by every world and user, loaded at start-up
    rules_on_startup: bool = True
    # On first start, generate the sample planet, import it and place the Greywater demo on it
    atlas_sample_on_startup: bool = True
    tippecanoe_bin: str = "tippecanoe"
    # Imported coasts get fractal detail down to ~100 m (coves and headlands that appear as you zoom in, #62)
    atlas_coast_detail: bool = True
    # The party map's look: "colour" (biome and realm washes) or "ink" (paper and ink only, like Tolkien's maps)
    party_map_style: str = "colour"
    # Parchment atlas tiles over land are drawn ahead in the background up to this tile zoom (below 3 = off), at most
    # this many per look: zoom 8 is about zoom 7 on the globe, a few hundred tiles for a medium region
    # The world round a region (#74): a low-detail planet made by the same generator, map only; off skips making it
    atlas_outer_world: bool = True
    # ... and that world at the region's own detail, block by block in the background (epic #128), in this many
    # worker processes (0 = one at a time in the background thread)
    atlas_world_blocks: bool = True
    atlas_block_workers: int = 4
    # Where helper machines reach the engine (shown on the Machines page); empty: this page's host on port 8000
    agent_public_url: str = ""
    parchment_warm_zoom: int = 8
    parchment_warm_tiles: int = 1500
    # Processes drawing parchment tiles side by side (0 = in the request's own thread, one at a time)
    parchment_workers: int = 3

    # Virtual tabletop (vtt/): where the world engine sends maps and scenes. Empty = not linked.
    vtt_url: str = ""
    # The self-hosted Azgaar Fantasy Map Generator's port (fmg/), linked from the wizard; empty = not running
    fmg_port: int | None = None
    vtt_timeout_seconds: float = 10.0
    # Public addresses behind a reverse proxy (empty = this host with VTT_PORT / FMG_PORT), shown as links in the UI
    vtt_public_url: str = ""
    fmg_public_url: str = ""

    # Users (multi-user mode). "none": one implicit admin, today's single-DM behaviour. "header": a reverse proxy
    # (Traefik + authentik forward auth) signs people in and passes who they are in AUTH_USER_HEADER.
    auth_mode: Literal["none", "header"] = "none"
    auth_user_header: str = "X-authentik-username"
    auth_name_header: str = "X-authentik-name"
    auth_groups_header: str = "X-authentik-groups"  # "|"-separated, as authentik sends them
    auth_admin_group: str = "Admin"
    # When set, requests must carry it in X-LWE-Proxy-Key (the proxy adds it), so nothing that can reach the
    # container directly can claim to be someone. Also sent to the VTT with the table to act on.
    auth_proxy_secret: str = ""
    # Multi-user: proves to the VTT gateway that a call naming a table (X-LWE-Table) comes from this engine
    vtt_engine_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
