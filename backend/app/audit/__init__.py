"""系统级审计(吸收自 smart-data-platform)。

单入口 HTTP 中间件:每个会改数据的核心写请求自动落 SystemOperationLog(脱敏 +
authz_cap_key 授权留痕 + 单线程串行落盘 fail-open),取代散落的手工 log_operation。
骨架版:route_map 只覆盖核心写接口,后续逐步补全。
"""
from app.audit.middleware import AuditMiddleware, flush_audit_queue

__all__ = ["AuditMiddleware", "flush_audit_queue"]
