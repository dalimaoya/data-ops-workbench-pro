"""路由 → 审计事件映射(吸收自 smart-data-platform,PRIMARY 适配)。

骨架版:只映射**核心写接口**(其余 match_route 返 None → 中间件跳过不记)。
后续逐步补全(把更多 (METHOD, path) 加进 _ROUTE_EVENT_MAP 即可)。

Key = (METHOD, APIRoute.path 模板),精确字符串匹配,零正则。
"""
from __future__ import annotations

from typing import Optional

# event dict keys: module, op_type, target_type(可选), target_param(可选,显式指定取哪个 path 参数当 target_id)
_ROUTE_EVENT_MAP: dict[tuple[str, str], dict[str, str]] = {
    # ── 数据源 ──
    ("POST", "/api/datasource"): {"module": "数据源", "op_type": "新建", "target_type": "datasource"},
    ("PUT", "/api/datasource/{ds_id}"): {"module": "数据源", "op_type": "编辑", "target_type": "datasource", "target_param": "ds_id"},
    ("DELETE", "/api/datasource/{ds_id}"): {"module": "数据源", "op_type": "删除", "target_type": "datasource", "target_param": "ds_id"},
    ("POST", "/api/datasource/{ds_id}/test"): {"module": "数据源", "op_type": "连接测试", "target_type": "datasource", "target_param": "ds_id"},
    # ── 库表纳管 / 字段 ──
    ("POST", "/api/table-config"): {"module": "纳管表配置", "op_type": "新建纳管", "target_type": "table_config"},
    ("PUT", "/api/table-config/{tc_id}"): {"module": "纳管表配置", "op_type": "编辑", "target_type": "table_config", "target_param": "tc_id"},
    ("DELETE", "/api/table-config/{tc_id}"): {"module": "纳管表配置", "op_type": "删除", "target_type": "table_config", "target_param": "tc_id"},
    ("POST", "/api/table-config/{tc_id}/sync-fields"): {"module": "纳管表配置", "op_type": "同步字段", "target_type": "table_config", "target_param": "tc_id"},
    ("PUT", "/api/field-config/{field_id}"): {"module": "字段配置", "op_type": "编辑", "target_type": "field_config", "target_param": "field_id"},
    ("PUT", "/api/field-config/batch/update"): {"module": "字段配置", "op_type": "批量编辑", "target_type": "field_config"},
    # ── 填报 ──
    ("POST", "/api/form-fill/forms"): {"module": "填报管理", "op_type": "新建表单", "target_type": "form"},
    ("POST", "/api/form-fill/forms/{form_id}/batches"): {"module": "填报管理", "op_type": "提交批量填报", "target_type": "form", "target_param": "form_id"},
    ("POST", "/api/form-fill/batches/{batch_id}/review"): {"module": "填报管理", "op_type": "审批批量填报", "target_type": "batch", "target_param": "batch_id"},
    ("POST", "/api/form-fill/batches/{batch_id}/execute-writeback"): {"module": "填报管理", "op_type": "执行批量回写", "target_type": "batch", "target_param": "batch_id"},
    # ── 项目 ──
    ("POST", "/api/projects"): {"module": "项目空间", "op_type": "新建项目", "target_type": "project"},
    ("PUT", "/api/projects/{project_id}"): {"module": "项目空间", "op_type": "修改项目", "target_type": "project", "target_param": "project_id"},
    # ── 能力开关 ──
    ("PATCH", "/api/capability/{cap_key}"): {"module": "能力开关", "op_type": "启停", "target_type": "capability", "target_param": "cap_key"},
    # ── 用户 ──
    ("POST", "/api/users"): {"module": "用户管理", "op_type": "新建用户", "target_type": "user"},
    ("PUT", "/api/users/{user_id}"): {"module": "用户管理", "op_type": "编辑用户", "target_type": "user", "target_param": "user_id"},
    ("PUT", "/api/users/{user_id}/reset-password"): {"module": "用户管理", "op_type": "重置密码", "target_type": "user", "target_param": "user_id"},
    ("PUT", "/api/users/{user_id}/status"): {"module": "用户管理", "op_type": "改用户状态", "target_type": "user", "target_param": "user_id"},
}

# 显式"不记"白名单(可选;骨架版主要靠 match_route 返 None 跳过未映射路由)。
_NO_AUDIT: set[tuple[str, str]] = set()


def match_route(method: str, path_template: str) -> Optional[dict[str, str]]:
    """命中核心映射返事件;未映射返 None(中间件跳过)。"""
    return _ROUTE_EVENT_MAP.get((method.upper(), path_template))


def is_no_audit(method: str, path_template: str) -> bool:
    return (method.upper(), path_template) in _NO_AUDIT
