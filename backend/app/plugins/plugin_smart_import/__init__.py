"""Plugin: Smart Import — 数据维护导入链路增强"""

from fastapi import FastAPI


def register(app: FastAPI, manifest: dict):
    from app.routers.smart_import import router
    app.include_router(router)
    print(f"[PLUGIN] {manifest['display_name']} v{manifest['version']} loaded")
