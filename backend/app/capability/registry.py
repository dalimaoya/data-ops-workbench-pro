"""Capability 静态登记表(硬编码,编译期已知)。

只登记 MVP 🟢 级 capability(约 45 条);Phase 2/3 的 cap 对应周次再补。
完整 cap 清单见 docs/architecture/01-功能架构-L1-L2.md(SSOT)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Capability(str, Enum):
    # L1-1 数据源接入
    DATASOURCE_CRUD = "cap.datasource.crud"
    DATASOURCE_TEST = "cap.datasource.test"
    DATASOURCE_SCHEMA = "cap.datasource.schema"
    DATASOURCE_MULTI_DB = "cap.datasource.multi_db"

    # L1-2 表纳管与字段配置
    TABLE_MANAGEMENT = "cap.table.management"
    FIELD_CONFIG = "cap.field.config"
    FIELD_FORMAT = "cap.field.format"
    FIELD_VALIDATION = "cap.field.validation"
    FIELD_SENSITIVITY = "cap.field.sensitivity"
    TABLE_GROUP = "cap.table.group"

    # L1-3 数据修订与维护
    DATA_QUERY = "cap.data.query"
    DATA_EXCEL_EDITOR = "cap.data.excel_editor"
    DATA_EDIT_CRUD = "cap.data.edit_crud"
    DATA_PASTE = "cap.data.paste"
    TEMPLATE_DOWNLOAD = "cap.template.download"
    TEMPLATE_ANTI_TAMPER = "cap.template.anti_tamper"
    TEMPLATE_IMPORT = "cap.template.import"
    IMPORT_DIFF_PREVIEW = "cap.import.diff_preview"
    DATA_WRITEBACK = "cap.data.writeback"
    DATA_EXPORT = "cap.data.export"

    # L1-4 数据填报
    FILL_EXCEL_FORM = "cap.fill.excel_form"
    FILL_TASK_DISPATCH = "cap.fill.task_dispatch"
    FILL_SCHEDULED_DISPATCH = "cap.fill.scheduled_dispatch"
    FILL_TASK_TEMPLATE = "cap.fill.task_template"
    FILL_MY_TASKS = "cap.fill.my_tasks"
    FILL_PROGRESS = "cap.fill.progress"
    FILL_HISTORY = "cap.fill.history"
    FILL_DRAFT = "cap.fill.draft"
    FILL_SUBMIT_REVIEW = "cap.fill.submit_review"
    FILL_EXAMPLE = "cap.fill.example"

    # L1-5 备份与回退
    BACKUP_PRE_WRITE = "cap.backup.pre_write"
    BACKUP_VERSION_LIST = "cap.backup.version_list"
    BACKUP_FULL_RESTORE = "cap.backup.full_restore"

    # L1-6 审批与留痕
    APPROVAL_TOGGLE = "cap.approval.toggle"
    APPROVAL_WRITEBACK = "cap.approval.writeback"
    APPROVAL_FILL_SUBMIT = "cap.approval.fill_submit"
    AUDIT_OPERATION_LOG = "cap.audit.operation_log"
    AUDIT_FIELD_CHANGE = "cap.audit.field_change"
    AUDIT_FILL_HISTORY = "cap.audit.fill_history"
    # W9 扩入 🟢 MVP · Q1 拍板(01 标 🟡 → 轻扩不动 01)
    APPROVAL_NOTIFICATION = "cap.approval.notification"
    AUDIT_AUTHZ_TRACE = "cap.audit.authz_trace"
    AUDIT_REPORT = "cap.audit.report"

    # L1-7 权限与用户
    USER_CRUD = "cap.user.crud"
    ROLE_BASIC_FOUR = "cap.role.basic_four"
    AUTH_PASSWORD = "cap.auth.password"
    AUTH_CAPTCHA = "cap.auth.captcha"
    PERMISSION_DATASOURCE = "cap.permission.datasource"
    PERMISSION_PLUGIN = "cap.permission.plugin"
    AUTH_JWT = "cap.auth.jwt"
    PERMISSION_FILL_SCOPE = "cap.permission.fill_scope"

    # L1-9 系统管理(MVP 精选)
    SYSTEM_LOG_VIEW = "cap.system.log_view"
    SYSTEM_TOP_NAV = "cap.system.top_nav"
    # W10 新增 · 超管专属 · 统管全局 cap 启停面板
    SYSTEM_CAPABILITIES = "cap.system.capabilities"


@dataclass(frozen=True)
class CapabilityMeta:
    name: str
    l1: str
    l2: str
    default_enabled: bool = True
    require_license: bool = False
    deprecated: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)


_L1_DS = "L1-1 数据源接入"
_L1_TABLE = "L1-2 表纳管与字段配置"
_L1_DATA = "L1-3 数据修订与维护"
_L1_FILL = "L1-4 数据填报"
_L1_BACKUP = "L1-5 备份与回退"
_L1_APPROVAL = "L1-6 审批与留痕"
_L1_USER = "L1-7 权限与用户"
_L1_SYSTEM = "L1-9 系统管理与运维"


CAPABILITY_META: dict[Capability, CapabilityMeta] = {
    # L1-1
    Capability.DATASOURCE_CRUD: CapabilityMeta("数据源 CRUD", _L1_DS, "数据源 CRUD"),
    Capability.DATASOURCE_TEST: CapabilityMeta("连接测试", _L1_DS, "连接测试"),
    Capability.DATASOURCE_SCHEMA: CapabilityMeta("Schema 浏览", _L1_DS, "Schema 浏览"),
    Capability.DATASOURCE_MULTI_DB: CapabilityMeta(
        "多 DB 类型支持", _L1_DS, "多 DB 类型支持(MVP:MySQL/PostgreSQL/SQLite)"
    ),
    # L1-2
    Capability.TABLE_MANAGEMENT: CapabilityMeta("表纳入/解除", _L1_TABLE, "表纳入/解除"),
    Capability.FIELD_CONFIG: CapabilityMeta("字段基础配置", _L1_TABLE, "字段基础配置"),
    Capability.FIELD_FORMAT: CapabilityMeta("字段格式化", _L1_TABLE, "字段格式化"),
    Capability.FIELD_VALIDATION: CapabilityMeta("字段校验(单字段)", _L1_TABLE, "字段校验规则"),
    Capability.FIELD_SENSITIVITY: CapabilityMeta("字段敏感度标签", _L1_TABLE, "字段敏感度标签"),
    Capability.TABLE_GROUP: CapabilityMeta("表分组", _L1_TABLE, "表分组"),
    # L1-3
    Capability.DATA_QUERY: CapabilityMeta("数据查询浏览", _L1_DATA, "数据查询浏览"),
    Capability.DATA_EXCEL_EDITOR: CapabilityMeta(
        "Excel 风格在线编辑", _L1_DATA, "Excel 风格在线编辑"
    ),
    Capability.DATA_EDIT_CRUD: CapabilityMeta("在线新增/删除行", _L1_DATA, "在线新增/删除行"),
    Capability.DATA_PASTE: CapabilityMeta("粘贴智能处理", _L1_DATA, "粘贴智能处理"),
    Capability.TEMPLATE_DOWNLOAD: CapabilityMeta("模板下载(受控)", _L1_DATA, "模板下载"),
    Capability.TEMPLATE_ANTI_TAMPER: CapabilityMeta(
        "模板元信息防篡改", _L1_DATA, "下载时嵌入元信息,导入时校验非平台模板"
    ),
    Capability.TEMPLATE_IMPORT: CapabilityMeta("模板导入", _L1_DATA, "模板导入"),
    Capability.IMPORT_DIFF_PREVIEW: CapabilityMeta("导入差异预览", _L1_DATA, "导入差异预览"),
    Capability.DATA_WRITEBACK: CapabilityMeta("回写执行+自动备份", _L1_DATA, "回写执行"),
    Capability.DATA_EXPORT: CapabilityMeta("数据导出", _L1_DATA, "数据导出"),
    # L1-4
    Capability.FILL_EXCEL_FORM: CapabilityMeta(
        "Excel 风格在线填报表", _L1_FILL, "Excel 风格在线填报表"
    ),
    Capability.FILL_TASK_DISPATCH: CapabilityMeta(
        "填报任务下发(单次)", _L1_FILL, "填报任务下发"
    ),
    Capability.FILL_SCHEDULED_DISPATCH: CapabilityMeta(
        "定时填报任务派发", _L1_FILL, "定时填报任务派发(月/周)"
    ),
    Capability.FILL_TASK_TEMPLATE: CapabilityMeta(
        "填报任务模板管理", _L1_FILL, "填报任务模板管理"
    ),
    Capability.FILL_MY_TASKS: CapabilityMeta("我的填报任务", _L1_FILL, "填报任务接收"),
    Capability.FILL_PROGRESS: CapabilityMeta("填报进度追踪", _L1_FILL, "填报进度追踪"),
    Capability.FILL_HISTORY: CapabilityMeta("填报历史记录", _L1_FILL, "填报历史记录"),
    Capability.FILL_DRAFT: CapabilityMeta("填报草稿暂存", _L1_FILL, "填报草稿暂存"),
    Capability.FILL_SUBMIT_REVIEW: CapabilityMeta(
        "填报提交与审核", _L1_FILL, "填报提交与审核"
    ),
    Capability.FILL_EXAMPLE: CapabilityMeta("填报模板示例", _L1_FILL, "填报模板示例"),
    # L1-5
    Capability.BACKUP_PRE_WRITE: CapabilityMeta(
        "写前自动表级备份", _L1_BACKUP, "写前自动表级备份"
    ),
    Capability.BACKUP_VERSION_LIST: CapabilityMeta("备份版本列表", _L1_BACKUP, "备份版本列表"),
    Capability.BACKUP_FULL_RESTORE: CapabilityMeta(
        "一键整表回退", _L1_BACKUP, "一键整表回退"
    ),
    # L1-6
    Capability.APPROVAL_TOGGLE: CapabilityMeta("审批流开关", _L1_APPROVAL, "审批流开关"),
    Capability.APPROVAL_WRITEBACK: CapabilityMeta("修订审批", _L1_APPROVAL, "修订审批"),
    Capability.APPROVAL_FILL_SUBMIT: CapabilityMeta("填报审批", _L1_APPROVAL, "填报审批"),
    Capability.AUDIT_OPERATION_LOG: CapabilityMeta(
        "操作日志(全量)", _L1_APPROVAL, "操作日志"
    ),
    Capability.AUDIT_FIELD_CHANGE: CapabilityMeta(
        "字段变更明细", _L1_APPROVAL, "字段变更明细"
    ),
    Capability.AUDIT_FILL_HISTORY: CapabilityMeta(
        "填报历史明细", _L1_APPROVAL, "填报历史明细"
    ),
    Capability.APPROVAL_NOTIFICATION: CapabilityMeta(
        "审批通知中心", _L1_APPROVAL, "应用内通知(提交 / 通过 / 驳回 / 自动通过)"
    ),
    Capability.AUDIT_AUTHZ_TRACE: CapabilityMeta(
        "授权依据留痕", _L1_APPROVAL, "审计日志记录 require_capability 授权 cap key"
    ),
    Capability.AUDIT_REPORT: CapabilityMeta(
        "审计报告导出", _L1_APPROVAL, "审计日志 Excel 导出(行数上限 10 万)"
    ),
    # L1-7
    Capability.USER_CRUD: CapabilityMeta("用户 CRUD", _L1_USER, "用户 CRUD"),
    Capability.ROLE_BASIC_FOUR: CapabilityMeta(
        "四级角色", _L1_USER, "superadmin/admin/operator/viewer"
    ),
    Capability.AUTH_PASSWORD: CapabilityMeta(
        "密码策略 + bcrypt", _L1_USER, "密码策略 + bcrypt"
    ),
    Capability.AUTH_CAPTCHA: CapabilityMeta(
        "图形验证码防暴力", _L1_USER, "登录验证码(5 分钟有效,一次性使用)"
    ),
    Capability.PERMISSION_DATASOURCE: CapabilityMeta(
        "数据源级权限", _L1_USER, "数据源级权限"
    ),
    Capability.PERMISSION_PLUGIN: CapabilityMeta("插件级权限", _L1_USER, "插件级权限"),
    Capability.AUTH_JWT: CapabilityMeta("JWT 基础认证", _L1_USER, "JWT 基础认证"),
    Capability.PERMISSION_FILL_SCOPE: CapabilityMeta(
        "填报人员权限", _L1_USER, "谁能填哪张表哪些字段"
    ),
    # L1-9
    Capability.SYSTEM_LOG_VIEW: CapabilityMeta("操作日志查看", _L1_SYSTEM, "操作日志查看"),
    Capability.SYSTEM_TOP_NAV: CapabilityMeta(
        "顶部导航 + 布局", _L1_SYSTEM, "顶部导航 + 布局"
    ),
    Capability.SYSTEM_CAPABILITIES: CapabilityMeta(
        "Capability 管理页", _L1_SYSTEM, "超管启停全局 cap 功能开关 · Day 1 嵌入"
    ),
}


def all_capabilities() -> list[Capability]:
    return list(Capability)


def get_meta(cap: Capability) -> CapabilityMeta:
    return CAPABILITY_META[cap]
