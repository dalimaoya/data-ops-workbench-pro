"""审计中间件骨架 · 纯函数契约测试(route_map 映射 + 参数脱敏)。

中间件本身已被全量 gate 间接覆盖(它在每个 TestClient 请求上运行,若破坏请求处理
则其它测试会红)。这里锁两条最易回归的契约:核心路由必须映射、敏感字段必须脱敏。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.audit.route_map import match_route
from app.audit.sanitize import sanitize_params


def test_core_write_routes_are_mapped():
    # 核心写接口必须命中映射(否则审计漏记)
    assert match_route("POST", "/api/datasource")["op_type"] == "新建"
    assert match_route("PUT", "/api/datasource/{ds_id}")["module"] == "数据源"
    assert match_route("DELETE", "/api/table-config/{tc_id}")["op_type"] == "删除"
    assert match_route("POST", "/api/form-fill/forms")["module"] == "填报管理"
    assert match_route("POST", "/api/form-fill/batches/{batch_id}/execute-writeback")["op_type"] == "执行批量回写"
    assert match_route("PATCH", "/api/capability/{cap_key}")["target_param"] == "cap_key"
    # 带 require_capability 的连接测试也映射(用于 authz_cap_key 留痕)
    assert match_route("POST", "/api/datasource/{ds_id}/test")["op_type"] == "连接测试"


def test_unmapped_route_returns_none():
    # 骨架版:未映射路由返 None → 中间件跳过(不记)
    assert match_route("GET", "/api/datasource") is None
    assert match_route("POST", "/api/auth/login") is None
    assert match_route("POST", "/api/some/unknown/route") is None


def test_method_case_insensitive():
    assert match_route("post", "/api/datasource") is not None


def test_sanitize_redacts_sensitive_keys_recursively():
    raw = {
        "body": {"name": "x", "password": "SECRET", "nested": {"token": "t", "host": "h"}},
        "query": {"access_token": "z", "page": "1"},
    }
    out = sanitize_params(raw)
    assert out["body"]["password"] == "***"
    assert out["body"]["nested"]["token"] == "***"
    assert out["query"]["access_token"] == "***"
    # 非敏感字段保持原样
    assert out["body"]["name"] == "x"
    assert out["body"]["nested"]["host"] == "h"
    assert out["query"]["page"] == "1"


def test_sanitize_handles_lists_and_atoms():
    assert sanitize_params([{"password": "p"}, {"ok": 1}]) == [{"password": "***"}, {"ok": 1}]
    assert sanitize_params("plain") == "plain"
    assert sanitize_params(None) is None
