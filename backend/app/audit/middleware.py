"""FastAPI 审计中间件(单一入口,0 侵入 service)。吸收自 smart-data-platform,PRIMARY 适配。

要点:
1. 读 body 后 patch request._body 让下游可再读
2. 路由/path_params 在 call_next 后(匹配完成)才可用,从 request.scope['route'] 取
3. 中间件无 DI,手动解 JWT(decode_token);异常视作匿名,不阻断业务
4. authz_cap_key 反射路由挂的 require_capability(X)
5. fail-open:落 log 失败不影响业务响应
6. cap.audit.operation_log 关时跳过;单线程池串行落盘避开 SQLite writer 锁竞争
7. 骨架版:route_map 只覆盖核心写接口,未映射的路由直接跳过(不记)
"""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.responses import Response as StarletteResponse
from starlette.types import ASGIApp

from app.audit import service as audit_service
from app.audit.route_map import is_no_audit, match_route
from app.audit.sanitize import sanitize_params
from app.capability import Capability, is_enabled
from app.database import SessionLocal
from app.utils.auth import decode_token

logger = logging.getLogger("dataops.audit")

# 单线程池串行落盘 · fire-and-forget:audit INSERT 与业务写争抢 SQLite writer 锁会死锁,
# 单线程让 audit 之间串行、且读完 route/actor 立即释放主线程,不阻塞业务 response。
_AUDIT_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dataops-audit")


def flush_audit_queue(timeout: float = 10.0) -> None:
    """测试辅助:提交空任务到队尾,等它完成 = 前面所有 audit 已落盘。"""
    _AUDIT_EXECUTOR.submit(lambda: None).result(timeout=timeout)


_BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _extract_client_ip(request: Request) -> str | None:
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    client = request.client
    return client.host if client else None


def _extract_actor(request: Request) -> dict[str, Any] | None:
    """中间件层手动解 JWT(不能依赖 Depends)。PRIMARY token: sub=用户名, role。"""
    auth = request.headers.get("Authorization") or request.headers.get("authorization")
    if not auth or not auth.lower().startswith("bearer "):
        return None
    token = auth[7:].strip()
    if not token:
        return None
    try:
        payload = decode_token(token)
    except Exception:
        return None
    return {"username": payload.get("sub") or "(unknown)", "role": payload.get("role") or "(unknown)"}


def _extract_authz_caps(route) -> list[str]:
    """从 APIRoute 的 dependant chain 反射 require_capability(X) 的 cap key。"""
    caps: list[str] = []
    dependant = getattr(route, "dependant", None)
    if dependant is None:
        return caps
    stack = list(getattr(dependant, "dependencies", []) or [])
    seen_ids: set[int] = set()
    while stack:
        d = stack.pop()
        if id(d) in seen_ids:
            continue
        seen_ids.add(id(d))
        stack.extend(getattr(d, "dependencies", []) or [])
        call = getattr(d, "call", None)
        closure = getattr(call, "__closure__", None)
        if not closure:
            continue
        for cell in closure:
            try:
                v = cell.cell_contents
            except ValueError:
                continue
            cap_key: str | None = None
            if isinstance(v, str) and v.startswith("cap."):
                cap_key = v
            elif hasattr(v, "value") and isinstance(getattr(v, "value", None), str) and v.value.startswith("cap."):
                cap_key = v.value
            if cap_key:
                caps.append(cap_key)
    return sorted(set(caps))


def _pick_target_from_path_params(path_params: dict, target_param: str | None = None) -> tuple[int | None, str | None]:
    """用 path_params 推 target_id;event 显式 target_param 优先,否则走候选列表。"""
    if target_param and target_param in path_params:
        v = path_params[target_param]
        try:
            return int(v), None
        except (TypeError, ValueError):
            return None, str(v)
    candidates = [
        "ds_id", "tc_id", "field_id", "form_id", "batch_id", "project_id",
        "user_id", "task_id", "instance_id", "backup_id", "log_id",
        "notification_id", "folder_id", "permission_id", "cap_key",
    ]
    for k in candidates:
        if k in path_params:
            v = path_params[k]
            try:
                return int(v), None
            except (TypeError, ValueError):
                return None, str(v)
    return None, None


async def _safe_read_body(request: Request) -> bytes:
    body = await request.body()
    request._body = body  # type: ignore[attr-defined]  # patch 让后续 Depends 再读
    return body


def _parse_body_json(body: bytes) -> Any:
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


class AuditMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        body_raw: bytes = b""
        if request.method in _BODY_METHODS:
            try:
                body_raw = await _safe_read_body(request)
            except Exception:
                body_raw = b""
        ip = _extract_client_ip(request)

        response: Response = await call_next(request)

        response_json: dict | None = None
        response = await self._peek_json_body(response)
        if isinstance(getattr(response, "_peeked_json", None), dict):
            response_json = response._peeked_json  # type: ignore[attr-defined]

        try:
            payload = self._prepare_audit_payload(request, response, body_raw, ip, response_json)
            if payload is not None:
                _AUDIT_EXECUTOR.submit(_write_audit_task, payload)
        except Exception:
            logger.exception("audit prepare failed (fail-open)")

        return response

    async def _peek_json_body(self, response: Response) -> Response:
        """对小 JSON 2xx 响应消费 body_iterator → 解析 dict → 重建 Response(供取创建 id)。"""
        status_code = response.status_code
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type or not (200 <= status_code < 300):
            return response
        try:
            chunks: list[bytes] = []
            async for chunk in response.body_iterator:
                chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode("utf-8"))
            full_body = b"".join(chunks)
        except Exception:
            return response
        parsed: dict | None = None
        if len(full_body) < 16384:
            try:
                data = json.loads(full_body.decode("utf-8"))
                if isinstance(data, dict):
                    parsed = data
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = None
        headers = {k: v for k, v in response.headers.items() if k.lower() not in {"content-length", "content-encoding"}}
        new_resp = StarletteResponse(content=full_body, status_code=status_code, headers=headers, media_type=response.media_type)
        new_resp._peeked_json = parsed  # type: ignore[attr-defined]
        return new_resp

    def _prepare_audit_payload(self, request: Request, response: Response, body_raw: bytes,
                               ip: str | None, response_json: dict | None = None) -> dict[str, Any] | None:
        route = request.scope.get("route")
        if route is None:
            return None
        path_template = getattr(route, "path", None)
        if not path_template:
            return None
        method = request.method.upper()
        if is_no_audit(method, path_template):
            return None
        event = match_route(method, path_template)
        if event is None:
            return None  # 未映射路由:骨架版直接跳过

        authz_caps = _extract_authz_caps(route)
        actor = _extract_actor(request)

        path_params: dict = request.scope.get("path_params") or {}
        target_id, target_name = _pick_target_from_path_params(path_params, event.get("target_param"))
        if target_id is None and response_json is not None:
            body_id = response_json.get("id")
            if isinstance(body_id, int):
                target_id = body_id
            if target_name is None:
                for nk in ("form_name", "table_alias", "datasource_name", "project_name", "name", "title"):
                    nv = response_json.get(nk)
                    if isinstance(nv, str) and nv:
                        target_name = nv
                        break

        params: dict[str, Any] = {}
        if request.query_params:
            params["query"] = dict(request.query_params)
        body_json = _parse_body_json(body_raw)
        if body_json is not None:
            params["body"] = body_json
        if path_params:
            params["path"] = path_params
        sanitized = sanitize_params(params) if params else None
        params_json = json.dumps(sanitized, ensure_ascii=False, default=str) if sanitized is not None else None

        status_label = "success" if 200 <= response.status_code < 400 else "failure"
        detail = f"http_{response.status_code}" if status_label == "failure" else None

        return {
            "module": event["module"],
            "op_type": event["op_type"],
            "target_type": event.get("target_type"),
            "target_id": target_id,
            "target_name": target_name,
            "status": status_label,
            "detail": detail,
            "request_method": method,
            "request_path": request.url.path,
            "request_params_json": params_json,
            "operator_ip": ip,
            "authz_caps": authz_caps,
            "actor": actor,
        }


def _write_audit_task(payload: dict[str, Any]) -> None:
    """实际落盘 · 运行在单线程池(串行)· fail-open。"""
    db = SessionLocal()
    try:
        if not is_enabled(Capability.AUDIT_OPERATION_LOG, db=db):
            return
        authz_caps = payload.get("authz_caps") or []
        authz_cap_key = None
        if authz_caps and is_enabled(Capability.AUDIT_AUTHZ_TRACE, db=db):
            authz_cap_key = "|".join(authz_caps)
        actor = payload.get("actor") or {}
        operator_user = actor.get("username") or "(anonymous)"
        audit_service.log(
            db,
            module=payload["module"],
            op_type=payload["op_type"],
            target_type=payload.get("target_type"),
            target_id=payload.get("target_id"),
            target_name=payload.get("target_name"),
            status=payload["status"],
            detail=payload.get("detail"),
            request_method=payload.get("request_method"),
            request_path=payload.get("request_path"),
            request_params_json=payload.get("request_params_json"),
            operator_user=operator_user,
            operator_ip=payload.get("operator_ip"),
            authz_cap_key=authz_cap_key,
        )
    except Exception:
        logger.warning("audit write failed (async swallowed)", exc_info=True)
    finally:
        try:
            db.close()
        except Exception:
            pass


__all__ = ["AuditMiddleware", "flush_audit_queue"]
