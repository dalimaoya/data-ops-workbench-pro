"""Plugin: Batch Operations — 批量操作

NOTE (库表纳管 核心化, 2026-06-16): the batch_manage router is now mounted in
core (app.main) and is always available regardless of plugin state, so this
plugin no longer includes it — doing so would double-mount the routes. The
plugin record is kept only for backward compat with plugin-center; it registers
nothing. The legacy /db-maintenance menu entry is retired separately.
"""

from fastapi import FastAPI


def register(app: FastAPI, manifest: dict):
    # Router moved to core (app.include_router(batch_manage_router.router) in main.py).
    print(f"[PLUGIN] {manifest['display_name']} v{manifest['version']} loaded (router core-mounted)")
