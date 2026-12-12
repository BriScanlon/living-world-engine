"""A helper machine (epic #137): takes work off the Living World Engine's server over the LAN.

    python -m helper --engine http://server:8000 --join 3f9a1c-07be42-d1e0aa   # once: swaps the code for a key
    python -m helper                                                            # from then on

It asks the engine for jobs it can do (world blocks, #138), builds them in worker processes at a low priority and
sends the results back. Settings (engine, id, key) are kept in ``config_path()``.
"""
