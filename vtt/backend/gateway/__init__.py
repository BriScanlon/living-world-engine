"""One VTT per DM behind a small reverse proxy (multi-user mode). Run with ``python -m gateway``.

Each signed-in DM gets their own VTT process (``app.main``) with its own ``DATA_DIR`` (``/data/tables/<user>``):
their own library, table, fog, tokens, scene and session log. The VTT itself doesn't know about users at all.

Two listeners:

* **DM port** (``GATEWAY_PORT``, 8000) behind the sign-in proxy: the table is the signed-in user's
  (``AUTH_USER_HEADER``; ``X-LWE-Proxy-Key`` must match ``AUTH_PROXY_SECRET`` when set). The world engine calls it too,
  naming a table in ``X-LWE-Table`` with ``X-LWE-Engine-Key`` = ``VTT_ENGINE_KEY``.
* **Screen port** (``GATEWAY_SCREEN_PORT``, 8001), public: the player-facing ``/table`` display only. ``/join/<key>``
  (the link on the DM screen) remembers the table in a cookie; after that only the table page, its scripts, media
  and a ``role=table`` socket are served, so a leaked link shows the table and nothing else (hidden tokens and the
  DM's scene never reach table sockets). Rotating the key on the DM screen cuts old links off.
"""
