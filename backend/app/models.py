"""Platform database models - 11 core tables (incl. field_change_log for v2.0) + ai_config for v3.0 + health_check + field_sensitivity for v3.0-P2 + scheduler for v3.1."""

from datetime import datetime, timezone, timedelta
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, SmallInteger, Float, Boolean,
    UniqueConstraint,
)
from app.database import Base

# 北京时间 UTC+8
_BJT = timezone(timedelta(hours=8))


def _now_bjt() -> datetime:
    return datetime.now(_BJT)


# ── Mixin for audit fields ──
class AuditMixin:
    created_by = Column(String(64), nullable=False, default="system")
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_by = Column(String(64), nullable=False, default="system")
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)
    is_deleted = Column(SmallInteger, nullable=False, default=0)


# ── 0. project_space / project_folder / project_resource_binding ──
class ProjectSpace(AuditMixin, Base):
    __tablename__ = "project_space"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_code = Column(String(64), unique=True, nullable=False)
    project_name = Column(String(128), nullable=False)
    project_type = Column(String(32), nullable=False, default="operations")
    status = Column(String(32), nullable=False, default="enabled", index=True)
    owner_user = Column(String(64), nullable=True)
    default_datasource_id = Column(Integer, nullable=True)
    remark = Column(String(500), nullable=True)


class ProjectFolder(AuditMixin, Base):
    __tablename__ = "project_folder"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    parent_id = Column(Integer, nullable=True, index=True)
    folder_name = Column(String(128), nullable=False)
    folder_type = Column(String(32), nullable=False, default="data")
    path = Column(String(500), nullable=False)
    sort_no = Column(Integer, nullable=False, default=0)
    remark = Column(String(500), nullable=True)

    __table_args__ = (
        UniqueConstraint("project_id", "path", name="uq_project_folder_path"),
    )


class ProjectResourceBinding(AuditMixin, Base):
    __tablename__ = "project_resource_binding"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    resource_type = Column(String(64), nullable=False, index=True)
    resource_id = Column(Integer, nullable=False, index=True)
    display_name = Column(String(255), nullable=True)
    sort_no = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("project_id", "resource_type", "resource_id", name="uq_project_resource"),
    )


class ProjectFolderPermission(AuditMixin, Base):
    __tablename__ = "project_folder_permission"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    subject_type = Column(String(32), nullable=False, index=True)  # user / role
    subject_id = Column(String(64), nullable=False, index=True)  # user id or role name
    actions_json = Column(Text, nullable=False)
    status = Column(String(32), nullable=False, default="enabled", index=True)
    remark = Column(String(500), nullable=True)

    __table_args__ = (
        UniqueConstraint("project_id", "folder_id", "subject_type", "subject_id", name="uq_project_folder_perm"),
    )


class ProjectMemoryEntry(AuditMixin, Base):
    __tablename__ = "project_memory_entry"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    memory_type = Column(String(64), nullable=False, index=True)
    memory_key = Column(String(255), nullable=False, index=True)
    memory_value = Column(Text, nullable=False)
    aliases_json = Column(Text, nullable=True)
    source_type = Column(String(64), nullable=False, default="manual", index=True)
    confidence = Column(Float, nullable=False, default=1.0)
    status = Column(String(32), nullable=False, default="confirmed", index=True)
    usage_count = Column(Integer, nullable=False, default=0)
    last_used_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)


# ── 0.5 project form fill collaboration ──
class ProjectForm(AuditMixin, Base):
    __tablename__ = "project_form"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    table_config_id = Column(Integer, nullable=False, index=True)
    form_code = Column(String(64), unique=True, nullable=False)
    form_name = Column(String(128), nullable=False)
    form_type = Column(String(32), nullable=False, default="single_table")
    form_schema_json = Column(Text, nullable=False)
    submit_mode = Column(String(32), nullable=False, default="review_writeback")
    status = Column(String(32), nullable=False, default="draft", index=True)
    remark = Column(String(500), nullable=True)
    # P1: form-design-as-first-class. NULL current_version_id = legacy form (renders/submits
    # via form_schema_json exactly as the baseline). design_mode "schema" preserves old behavior;
    # "designer" routes through form_design_version. multi_row_enabled is gated (P5, default off).
    current_version_id = Column(Integer, nullable=True)
    design_mode = Column(String(16), nullable=False, default="schema")
    multi_row_enabled = Column(SmallInteger, nullable=False, default=0)
    # 填报核心重构(P-A1): how the form's backing table came to be / data lands.
    #   managed = related to an already-onboarded business table (回写业务表, baseline)
    #   collect = platform created a collection table in the designated 采集库
    #   create  = platform created a table in an admin-chosen datasource/db
    # collect/create still bind table_config_id (table is created+onboarded before the
    # form row is inserted), so existing managed flow is unchanged when storage_mode='managed'.
    storage_mode = Column(String(32), nullable=False, default="managed")


class FormFillTask(AuditMixin, Base):
    __tablename__ = "form_fill_task"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    form_id = Column(Integer, nullable=False, index=True)
    task_code = Column(String(64), unique=True, nullable=False)
    task_name = Column(String(128), nullable=False)
    target_folder_ids_json = Column(Text, nullable=False)
    cycle_type = Column(String(32), nullable=False, default="once")
    due_at = Column(DateTime, nullable=True)
    status = Column(String(32), nullable=False, default="draft", index=True)
    submit_policy = Column(String(32), nullable=False, default="per_folder")
    remark = Column(String(500), nullable=True)
    # P2: task management. auto_period=1 opts into persisted period instances + a frozen
    # assignee snapshot (the denominator); legacy tasks (auto_period=0) behave exactly as before.
    plan_config_json = Column(Text, nullable=True)
    assignee_mode = Column(String(16), nullable=False, default="folder")  # folder/user/role
    reminder_policy_json = Column(Text, nullable=True)
    auto_period = Column(SmallInteger, nullable=False, default=0)


class FormSubmission(AuditMixin, Base):
    __tablename__ = "form_submission"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    task_id = Column(Integer, nullable=False, index=True)
    form_id = Column(Integer, nullable=False, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    submission_code = Column(String(64), unique=True, nullable=False)
    submitter_user = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="draft", index=True)
    data_json = Column(Text, nullable=False)
    diff_json = Column(Text, nullable=True)
    validation_result_json = Column(Text, nullable=True)
    writeback_batch_no = Column(String(64), nullable=True, index=True)
    submitted_at = Column(DateTime, nullable=True)
    reviewed_by = Column(String(64), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_comment = Column(String(500), nullable=True)


# ── 1. datasource_config ──
class DatasourceConfig(AuditMixin, Base):
    __tablename__ = "datasource_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    datasource_code = Column(String(64), unique=True, nullable=False)
    datasource_name = Column(String(128), nullable=False)
    db_type = Column(String(32), nullable=False, index=True)  # mysql/postgresql/sqlserver
    host = Column(String(255), nullable=False)
    port = Column(Integer, nullable=False)
    database_name = Column(String(128), nullable=True)
    schema_name = Column(String(128), nullable=True)
    username = Column(String(128), nullable=False)
    password_encrypted = Column(Text, nullable=False)
    charset = Column(String(32), nullable=True, default="utf8")
    connect_timeout_seconds = Column(Integer, nullable=True, default=10)
    status = Column(String(32), nullable=False, default="enabled", index=True)
    last_test_status = Column(String(32), nullable=True)
    last_test_message = Column(String(1000), nullable=True)
    last_test_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)
    # 填报核心重构(P-A2): admin marks one datasource as the platform's 采集库 — the
    # default place 平台采集 (storage_mode='collect') forms create their fb_collect_* tables.
    is_collection_store = Column(SmallInteger, nullable=False, default=0)
    # SSH 隧道(运维增强):库在跳板机后时,经 SSH 转发本地端口再连。ssh_enabled=0 时连接路径字节不变。
    ssh_enabled = Column(SmallInteger, nullable=False, default=0)
    ssh_host = Column(String(255), nullable=True)
    ssh_port = Column(Integer, nullable=True, default=22)
    ssh_username = Column(String(128), nullable=True)
    ssh_password_encrypted = Column(Text, nullable=True)
    ssh_private_key_encrypted = Column(Text, nullable=True)


# ── 2. table_config ──
class TableConfig(AuditMixin, Base):
    __tablename__ = "table_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    table_config_code = Column(String(64), unique=True, nullable=False)
    datasource_id = Column(Integer, nullable=False)
    db_name = Column(String(128), nullable=True)
    schema_name = Column(String(128), nullable=True)
    table_name = Column(String(128), nullable=False)
    table_alias = Column(String(128), nullable=True)
    table_comment = Column(String(500), nullable=True)
    config_version = Column(Integer, nullable=False, default=1)
    structure_version_hash = Column(String(128), nullable=True)
    primary_key_fields = Column(String(500), nullable=False)
    unique_key_fields = Column(String(500), nullable=True)
    allow_export_current = Column(SmallInteger, nullable=False, default=1)
    allow_export_all = Column(SmallInteger, nullable=False, default=1)
    allow_import_writeback = Column(SmallInteger, nullable=False, default=1)
    allow_insert_rows = Column(SmallInteger, nullable=False, default=1)
    allow_delete_rows = Column(SmallInteger, nullable=False, default=1)
    template_reserved_blank_rows = Column(Integer, nullable=False, default=200)
    backup_keep_count = Column(Integer, nullable=False, default=3)
    strict_template_version = Column(SmallInteger, nullable=False, default=1)
    strict_field_order = Column(SmallInteger, nullable=False, default=1)
    status = Column(String(32), nullable=False, default="enabled")
    structure_check_status = Column(String(32), nullable=True)
    last_structure_check_at = Column(DateTime, nullable=True)
    last_sync_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)
    # 填报核心重构(P-A1): provenance of the physical table.
    #   onboarded  = an existing remote table registered as-is (baseline behaviour)
    #   collection = platform CREATEd this table in the designated 采集库 for a form
    #   created    = platform CREATEd this table in an admin-chosen datasource/db
    # Platform-owned (collection/created) tables may have their structure edited by the
    # platform; onboarded business tables stay structure-read-only.
    origin = Column(String(32), nullable=False, default="onboarded")


# ── 3. field_config ──
class FieldConfig(AuditMixin, Base):
    __tablename__ = "field_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    table_config_id = Column(Integer, nullable=False)
    field_name = Column(String(128), nullable=False)
    field_alias = Column(String(128), nullable=True)
    db_data_type = Column(String(64), nullable=False)
    field_order_no = Column(Integer, nullable=False)
    sample_value = Column(String(1000), nullable=True)
    is_displayed = Column(SmallInteger, nullable=False, default=1)
    is_editable = Column(SmallInteger, nullable=False, default=1)
    is_required = Column(SmallInteger, nullable=False, default=0)
    is_primary_key = Column(SmallInteger, nullable=False, default=0)
    is_unique_key = Column(SmallInteger, nullable=False, default=0)
    is_system_field = Column(SmallInteger, nullable=False, default=0)
    include_in_export = Column(SmallInteger, nullable=False, default=1)
    include_in_import = Column(SmallInteger, nullable=False, default=1)
    max_length = Column(Integer, nullable=True)
    enum_options_json = Column(Text, nullable=True)
    validation_rule_json = Column(Text, nullable=True)
    default_display_type = Column(String(32), nullable=True, default="text")
    editable_roles = Column(String(255), nullable=True)  # v2.4: comma-separated roles, e.g. "admin,operator"
    sensitivity_level = Column(String(32), nullable=True, default="normal")  # v3.0-P2: normal/sensitive/high_sensitive
    sensitivity_note = Column(String(500), nullable=True)  # v3.0-P2: admin description of impact
    remark = Column(String(500), nullable=True)


# ── 4. template_export_log ──
class TemplateExportLog(Base):
    __tablename__ = "template_export_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    export_batch_no = Column(String(64), unique=True, nullable=False)
    table_config_id = Column(Integer, nullable=False)
    datasource_id = Column(Integer, nullable=False)
    export_type = Column(String(32), nullable=False)
    row_count = Column(Integer, nullable=False, default=0)
    field_count = Column(Integer, nullable=False, default=0)
    template_version = Column(Integer, nullable=False)
    file_name = Column(String(255), nullable=True)
    file_path = Column(String(500), nullable=True)
    export_filters_json = Column(Text, nullable=True)
    operator_user = Column(String(64), nullable=False)
    operator_ip = Column(String(64), nullable=True)
    remark = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 5. import_task_log ──
class ImportTaskLog(Base):
    __tablename__ = "import_task_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    import_batch_no = Column(String(64), unique=True, nullable=False)
    table_config_id = Column(Integer, nullable=False)
    datasource_id = Column(Integer, nullable=False)
    related_export_batch_no = Column(String(64), nullable=True)
    import_file_name = Column(String(255), nullable=False)
    import_file_path = Column(String(500), nullable=True)
    template_version = Column(Integer, nullable=True)
    total_row_count = Column(Integer, nullable=False, default=0)
    passed_row_count = Column(Integer, nullable=False, default=0)
    warning_row_count = Column(Integer, nullable=False, default=0)
    failed_row_count = Column(Integer, nullable=False, default=0)
    diff_row_count = Column(Integer, nullable=False, default=0)
    new_row_count = Column(Integer, nullable=False, default=0)
    validation_status = Column(String(32), nullable=False, default="waiting")
    validation_message = Column(String(1000), nullable=True)
    error_detail_json = Column(Text, nullable=True)
    import_status = Column(String(32), nullable=False, default="uploaded")
    operator_user = Column(String(64), nullable=False)
    operator_ip = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 6. writeback_log ──
class WritebackLog(Base):
    __tablename__ = "writeback_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    writeback_batch_no = Column(String(64), unique=True, nullable=False)
    import_task_id = Column(Integer, nullable=True)  # nullable for multi-table AI writeback
    table_config_id = Column(Integer, nullable=False)
    datasource_id = Column(Integer, nullable=False)
    backup_version_no = Column(String(64), nullable=True)
    total_row_count = Column(Integer, nullable=False, default=0)
    success_row_count = Column(Integer, nullable=False, default=0)
    failed_row_count = Column(Integer, nullable=False, default=0)
    skipped_row_count = Column(Integer, nullable=False, default=0)
    inserted_row_count = Column(Integer, nullable=False, default=0)
    updated_row_count = Column(Integer, nullable=False, default=0)
    deleted_row_count = Column(Integer, nullable=False, default=0)
    writeback_status = Column(String(32), nullable=False, default="running")
    writeback_message = Column(String(1000), nullable=True)
    failed_detail_json = Column(Text, nullable=True)
    operator_user = Column(String(64), nullable=False)
    operator_ip = Column(String(64), nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 7. table_backup_version ──
class TableBackupVersion(Base):
    __tablename__ = "table_backup_version"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    backup_version_no = Column(String(64), unique=True, nullable=False)
    table_config_id = Column(Integer, nullable=False)
    datasource_id = Column(Integer, nullable=False)
    backup_table_name = Column(String(255), nullable=False)
    source_table_name = Column(String(255), nullable=False)
    source_db_name = Column(String(128), nullable=True)
    source_schema_name = Column(String(128), nullable=True)
    trigger_type = Column(String(32), nullable=False)
    related_writeback_batch_no = Column(String(64), nullable=True)
    record_count = Column(Integer, nullable=True)
    storage_status = Column(String(32), nullable=False, default="valid")
    can_rollback = Column(SmallInteger, nullable=False, default=1)
    backup_started_at = Column(DateTime, nullable=True)
    backup_finished_at = Column(DateTime, nullable=True)
    operator_user = Column(String(64), nullable=False)
    remark = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 7b. data_scene_snapshot ──
class DataSceneSnapshot(Base):
    __tablename__ = "data_scene_snapshot"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    scene_no = Column(String(64), unique=True, nullable=False)
    scene_name = Column(String(128), nullable=False)
    datasource_id = Column(Integer, nullable=False, index=True)
    scope_type = Column(String(32), nullable=False, default="selected")  # all_managed / selected
    status = Column(String(32), nullable=False, default="creating")  # creating / ready / partial / failed / restored / archived
    baseline_date = Column(String(32), nullable=True)
    table_count = Column(Integer, nullable=False, default=0)
    total_row_count = Column(Integer, nullable=False, default=0)
    snapshot_started_at = Column(DateTime, nullable=True)
    snapshot_finished_at = Column(DateTime, nullable=True)
    operator_user = Column(String(64), nullable=False)
    remark = Column(String(500), nullable=True)
    error_message = Column(String(1000), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 7c. data_scene_snapshot_item ──
class DataSceneSnapshotItem(Base):
    __tablename__ = "data_scene_snapshot_item"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scene_id = Column(Integer, nullable=False, index=True)
    table_config_id = Column(Integer, nullable=False, index=True)
    datasource_id = Column(Integer, nullable=False, index=True)
    source_table_name = Column(String(255), nullable=False)
    source_db_name = Column(String(128), nullable=True)
    source_schema_name = Column(String(128), nullable=True)
    snapshot_table_name = Column(String(255), nullable=False)
    scene_table_name = Column(String(255), nullable=False)
    record_count = Column(Integer, nullable=False, default=0)
    structure_hash = Column(String(128), nullable=True)
    copy_status = Column(String(32), nullable=False, default="pending")
    error_message = Column(String(1000), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 7d. data_scene_apply_job ──
class DataSceneApplyJob(Base):
    __tablename__ = "data_scene_apply_job"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    scene_id = Column(Integer, nullable=False, index=True)
    apply_batch_no = Column(String(64), unique=True, nullable=False)
    apply_type = Column(String(32), nullable=False, default="restore_scene")
    source_type = Column(String(32), nullable=False, default="scene")
    status = Column(String(32), nullable=False, default="running")
    table_count = Column(Integer, nullable=False, default=0)
    total_row_count = Column(Integer, nullable=False, default=0)
    pre_backup_json = Column(Text, nullable=True)
    error_detail_json = Column(Text, nullable=True)
    operator_user = Column(String(64), nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 7e. data_scene_date_rule ──
class DataSceneDateRule(Base):
    __tablename__ = "data_scene_date_rule"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scene_id = Column(Integer, nullable=False, index=True)
    table_config_id = Column(Integer, nullable=False, index=True)
    scene_item_id = Column(Integer, nullable=False, index=True)
    field_name = Column(String(128), nullable=False)
    field_alias = Column(String(128), nullable=True)
    rule_type = Column(String(32), nullable=False, default="shift_by_apply_date")
    offset_days = Column(Integer, nullable=False, default=0)
    preserve_time = Column(SmallInteger, nullable=False, default=1)
    enabled = Column(SmallInteger, nullable=False, default=1)
    remark = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 8. user_account ──
class UserAccount(Base):
    __tablename__ = "user_account"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(32), nullable=False, default="operator")  # superadmin / admin / operator / filler / viewer
    display_name = Column(String(128), nullable=True)
    status = Column(String(32), nullable=False, default="enabled")
    last_login_at = Column(DateTime, nullable=True)  # v3.6: track last login time
    wechat_unionid = Column(String(128), nullable=True)  # v5.0: bind first WeChat scan to admin
    department_id = Column(Integer, nullable=True, index=True)  # v6: 主部门(组织级 Department,无 FK 约束)
    token_version = Column(Integer, nullable=False, default=0, server_default="0")  # P0 安全: 改密/强制下线时自增,使旧 JWT 失效(server_default 让 create_all 与 ALTER 两路 DDL 收敛)
    external_idp = Column(String(32), nullable=True, index=True)   # P3 OA: 外部身份源 ldap/dingtalk/wecom/feishu/oidc
    external_id = Column(String(255), nullable=True, index=True)   # P3 OA: 外部稳定标识(LDAP DN/objectGUID 等)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 8b. department (组织部门树,v6 审批管理 P1) ──
class Department(AuditMixin, Base):
    """组织部门树。组织级 master data(不绑 project_id,跨项目共享),为审批人来源 /
    任务下发 / OA 同步打底。层级靠 parent_id,path 用不透明唯一串(便于子树查询 + 唯一约束)。"""
    __tablename__ = "department"

    id = Column(Integer, primary_key=True, autoincrement=True)
    parent_id = Column(Integer, nullable=True, index=True)
    dept_name = Column(String(128), nullable=False)
    dept_code = Column(String(64), nullable=True, index=True)  # 业务编码,OA 映射 / 显示用
    path = Column(String(500), nullable=False)
    leader_user_id = Column(Integer, nullable=True, index=True)  # 部门负责人 → 上级审批
    sort_no = Column(Integer, nullable=False, default=0)
    status = Column(String(32), nullable=False, default="enabled", index=True)  # enabled / disabled
    external_source = Column(String(32), nullable=True)  # OA 同步预留: dingtalk / wecom / feishu
    external_id = Column(String(128), nullable=True, index=True)  # OA 侧部门 id 预留
    remark = Column(String(500), nullable=True)

    __table_args__ = (
        UniqueConstraint("path", name="uq_department_path"),
    )


# ── 8d. role (P1 角色可管理化:角色可动态增 + 动作上限可配) ──
class Role(Base):
    """可管理化角色。role_key 与历史 5 角色同名以平滑兼容(superadmin/admin/operator/filler/viewer):
    无对应行时 project_permissions.role_allowed_actions 回落到硬编码 ROLE_ACTION_LIMITS,故 5 个系统角色
    零种子即正确;为系统角色建行=对其动作上限做"覆盖"。自定义角色必须有行,actions_json 为允许的 action
    子集(权限上限);is_admin=1 时忽略 actions(全开),P1 仅 superadmin/admin 两个系统角色为 is_admin。
    data_scope 由 P2 数据范围消费(现仅存储)。external_* 为 OA 同步预留。"""
    __tablename__ = "role"

    id = Column(Integer, primary_key=True, autoincrement=True)
    role_key = Column(String(64), nullable=False)
    name = Column(String(128), nullable=False)
    is_admin = Column(Integer, nullable=False, default=0, server_default="0")
    is_system = Column(Integer, nullable=False, default=0, server_default="0")
    data_scope = Column(String(32), nullable=False, default="custom", server_default="custom")  # all/dept/dept_and_child/self/custom
    status = Column(String(32), nullable=False, default="enabled", server_default="enabled", index=True)
    actions_json = Column(Text, nullable=True)
    remark = Column(String(500), nullable=True)
    external_source = Column(String(32), nullable=True)
    external_id = Column(String(128), nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)

    __table_args__ = (
        UniqueConstraint("role_key", name="uq_role_role_key"),
    )


# ── 8c. approval_flow / approval_flow_node (v6 审批管理 P2:审批流定义) ──
class ApprovalFlow(AuditMixin, Base):
    """审批流定义(模板)。biz_type 决定它审什么(fill_writeback/fill_revise/...),
    scope 决定适用范围(global 默认 / 某表单 / 某部门);运行时按 biz_type+scope 解析,
    无匹配则用该 biz_type 的 is_default 流。节点存 ApprovalFlowNode(线性 seq 排序)。
    运行时引擎(ApprovalInstance/Task)与现有审批的收编为 P2.2。"""
    __tablename__ = "approval_flow"

    id = Column(Integer, primary_key=True, autoincrement=True)
    flow_name = Column(String(128), nullable=False)
    biz_type = Column(String(32), nullable=False, index=True)  # fill_writeback / fill_revise / ops_writeback / generic
    scope_type = Column(String(16), nullable=False, default="global")  # global / form / dept
    scope_id = Column(Integer, nullable=True, index=True)  # form_id / dept_id(scope_type≠global 时)
    status = Column(String(32), nullable=False, default="enabled", index=True)  # enabled / disabled
    is_default = Column(SmallInteger, nullable=False, default=0)  # 该 biz_type 的兜底流
    remark = Column(String(500), nullable=True)


class ApprovalFlowNode(AuditMixin, Base):
    """审批流节点(P2 线性多级;条件分支/并行/画布坐标留到 P3 设计器)。"""
    __tablename__ = "approval_flow_node"

    id = Column(Integer, primary_key=True, autoincrement=True)
    flow_id = Column(Integer, nullable=False, index=True)
    node_name = Column(String(128), nullable=False)
    seq = Column(Integer, nullable=False, default=0)  # 线性顺序(0,1,2…)
    approver_source = Column(String(32), nullable=False)  # role / dept_leader / specified_user / initiator
    approver_value_json = Column(Text, nullable=True)  # role 名 / 用户 id / 部门 id 列表(JSON)
    multi_mode = Column(String(16), nullable=False, default="any")  # any(或签) / all(会签)
    reject_strategy = Column(String(16), nullable=False, default="to_initiator")  # to_initiator / to_prev
    node_key = Column(String(64), nullable=True, index=True)  # v6 P3.2:稳定图 id(线性流回填 'n{seq}')
    node_type = Column(String(16), nullable=False, default="approval")  # approval/condition/parallel_fork/parallel_join/end


# ── 8c-2. approval_flow_edge (v6 审批管理 P3.2:非线性图连线) ──
class ApprovalFlowEdge(AuditMixin, Base):
    """审批流连线(图边)。source→target;condition_json 非空=条件边(闭包枚举),空=无条件/默认边。
    线性流无 edge 行(引擎按 seq 合成隐式顺序边)。"""
    __tablename__ = "approval_flow_edge"

    id = Column(Integer, primary_key=True, autoincrement=True)
    flow_id = Column(Integer, nullable=False, index=True)
    source_node_key = Column(String(64), nullable=False)
    target_node_key = Column(String(64), nullable=False)
    condition_json = Column(Text, nullable=True)  # {op:and|or, rules:[{var,cmp,value}]};None=默认/无条件边
    sort_no = Column(Integer, nullable=False, default=0)  # 出边求值顺序


# ── 8d. approval_instance / approval_task (v6 审批管理 P2.2:运行时引擎) ──
class ApprovalInstance(AuditMixin, Base):
    """一次审批流程的运行实例,绑定业务对象(submission/batch),按 ApprovalFlow 推进节点。
    收编现有填报审批:**终态仍镜像 FormSubmission/Batch.status**,回写门禁(读 status=='approved')不受影响。
    nodes_json = 发起时冻结的节点快照(流程后续改动不影响在跑实例)。"""
    __tablename__ = "approval_instance"

    id = Column(Integer, primary_key=True, autoincrement=True)
    flow_id = Column(Integer, nullable=True, index=True)  # 解析到的 ApprovalFlow;内置默认单节点流时为 None
    biz_type = Column(String(32), nullable=False, index=True)  # fill_writeback / fill_revise / ops_writeback / generic
    biz_target_type = Column(String(32), nullable=False, index=True)  # submission / batch
    biz_target_id = Column(Integer, nullable=False, index=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    status = Column(String(32), nullable=False, default="running", index=True)  # running / approved / rejected / returned / cancelled
    current_seq = Column(Integer, nullable=False, default=0)  # 当前节点序(0 起)
    total_nodes = Column(Integer, nullable=False, default=1)
    initiator_user = Column(String(64), nullable=True)
    nodes_json = Column(Text, nullable=True)  # 冻结的节点快照(JSON list;含 node_key/node_type)
    edges_json = Column(Text, nullable=True)  # v6 P3.2:冻结的连线快照(JSON list);空=纯线性
    runtime_json = Column(Text, nullable=True)  # v6 P3.2:图运行标记 {active:[key],joins:{jk:[arrived]},done:[key]};NULL=遗留 current_seq 模式
    context_json = Column(Text, nullable=True)  # v6 P3.2:发起时冻结的条件变量(提交 data_json 快照)
    finished_at = Column(DateTime, nullable=True)


class ApprovalTask(AuditMixin, Base):
    """实例在某节点上的待办,承载"我的待办"读模型。会签节点按人展开多条(assignee_user_id);
    或签/folder 单条通用待办。node_key 标识所属图节点(线性流回填 'n{seq}')。"""
    __tablename__ = "approval_task"

    id = Column(Integer, primary_key=True, autoincrement=True)
    instance_id = Column(Integer, nullable=False, index=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    seq = Column(Integer, nullable=False, default=0)  # 所属节点序(线性兼容)
    node_key = Column(String(64), nullable=True, index=True)  # v6 P3.2:所属图节点 key
    node_name = Column(String(128), nullable=True)
    approver_source = Column(String(32), nullable=True)  # role / dept_leader / specified_user / initiator / folder_approve
    approver_value_json = Column(Text, nullable=True)
    assignee_user_id = Column(Integer, nullable=True, index=True)  # 会签:每条 task 指派给具体审批人;或签/folder 为 None
    status = Column(String(32), nullable=False, default="pending", index=True)  # pending / approved / returned / rejected / skipped
    actor_user = Column(String(64), nullable=True)
    action = Column(String(32), nullable=True)  # approve / return / reject
    comment = Column(String(1000), nullable=True)
    acted_at = Column(DateTime, nullable=True)


# ── 9. system_operation_log ──
class SystemOperationLog(Base):
    __tablename__ = "system_operation_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    operation_type = Column(String(64), nullable=False)
    operation_module = Column(String(64), nullable=False)
    target_id = Column(Integer, nullable=True)
    target_code = Column(String(64), nullable=True)
    target_name = Column(String(255), nullable=True)
    operation_status = Column(String(32), nullable=False)
    operation_message = Column(String(1000), nullable=True)
    request_method = Column(String(16), nullable=True)
    request_path = Column(String(255), nullable=True)
    request_params_json = Column(Text, nullable=True)
    operator_user = Column(String(64), nullable=False)
    operator_ip = Column(String(64), nullable=True)
    # 授权依据留痕:中间件审计记录该路由要求的 require_capability cap key(吸收自 smart-data-platform)
    authz_cap_key = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 10. user_datasource_permission (v2.2) ──
class UserDatasourcePermission(Base):
    __tablename__ = "user_datasource_permission"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    datasource_id = Column(Integer, nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 10b. user_plugin_permission (v5.1) ──
class UserPluginPermission(Base):
    __tablename__ = "user_plugin_permission"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    plugin_name = Column(String(100), nullable=False)
    granted_at = Column(DateTime, nullable=False, default=_now_bjt)

    __table_args__ = (
        UniqueConstraint("user_id", "plugin_name", name="uq_user_plugin"),
    )


# ── 11. approval_request (v2.2) ──
class ApprovalRequest(Base):
    __tablename__ = "approval_request"

    id = Column(Integer, primary_key=True, autoincrement=True)
    import_task_id = Column(Integer, nullable=True)
    table_config_id = Column(Integer, nullable=False)
    request_type = Column(String(32), nullable=False)  # writeback/delete/batch_insert/inline_update/inline_insert
    request_data_json = Column(Text, nullable=True)  # serialized request body for replay
    requested_by = Column(String(64), nullable=False)
    request_time = Column(DateTime, nullable=False, default=_now_bjt)
    status = Column(String(32), nullable=False, default="pending")  # pending/approved/rejected
    approved_by = Column(String(64), nullable=True)
    approve_time = Column(DateTime, nullable=True)
    reject_reason = Column(String(1000), nullable=True)
    structure_hash_at_request = Column(String(128), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 12. system_setting (v2.2) ──
class SystemSetting(Base):
    __tablename__ = "system_setting"

    id = Column(Integer, primary_key=True, autoincrement=True)
    setting_key = Column(String(128), unique=True, nullable=False)
    setting_value = Column(String(1000), nullable=False)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 13. export_task (v2.3) ──
class ExportTask(Base):
    __tablename__ = "export_task"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    task_id = Column(String(64), unique=True, nullable=False)
    table_config_id = Column(Integer, nullable=False)
    datasource_id = Column(Integer, nullable=False)
    export_type = Column(String(32), nullable=False, default="all")
    export_filters_json = Column(Text, nullable=True)
    status = Column(String(32), nullable=False, default="processing")  # processing/completed/failed
    row_count = Column(Integer, nullable=True)
    file_name = Column(String(255), nullable=True)
    file_path = Column(String(500), nullable=True)
    error_message = Column(String(1000), nullable=True)
    operator_user = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    finished_at = Column(DateTime, nullable=True)


# ── 14. notification (v2.3) ──
class Notification(Base):
    __tablename__ = "notification"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=True)
    type = Column(String(32), nullable=False, default="info")  # info/success/warning/error
    is_read = Column(SmallInteger, nullable=False, default=0)
    related_url = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 15. field_change_log (v2.0) ──
class FieldChangeLog(Base):
    __tablename__ = "field_change_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    writeback_log_id = Column(Integer, nullable=False, index=True)
    row_pk_value = Column(String(500), nullable=False)
    field_name = Column(String(128), nullable=False)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    change_type = Column(String(32), nullable=False)  # update / insert / delete
    # P5 (gated): multi-row insert-batch audit anchor. row_pk_value is NOT NULL but
    # DB-generated PKs are unknown pre-execution, so for batch inserts the row identity
    # comes from submission_row_id (post-exec row_pk_value is backfilled). NULL on the
    # single-row path — zero behavior change.
    submission_row_id = Column(Integer, nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 16. ai_config (v3.0) ──
class AIConfig(Base):
    __tablename__ = "ai_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ai_enabled = Column(SmallInteger, nullable=False, default=1)  # 1=on, 0=off
    engine_mode = Column(String(32), nullable=False, default="builtin")  # builtin / local / cloud

    # ── Legacy columns (kept for backward compat, unused after migration) ──
    platform_name = Column(String(64), nullable=True)
    api_protocol = Column(String(32), nullable=True, default="openai")
    api_url = Column(String(500), nullable=True)
    api_key_encrypted = Column(Text, nullable=True)
    model_name = Column(String(128), nullable=True)
    max_tokens = Column(Integer, nullable=False, default=4096)
    temperature = Column(Float, nullable=False, default=0.3)

    # ── Local model config (independent) ──
    local_api_protocol = Column(String(32), nullable=True, default="openai")
    local_api_url = Column(String(500), nullable=True)
    local_api_key_encrypted = Column(Text, nullable=True)
    local_model_name = Column(String(128), nullable=True)
    local_max_tokens = Column(Integer, nullable=True, default=4096)
    local_temperature = Column(Float, nullable=True, default=0.3)

    # ── Cloud LLM config (independent) ──
    cloud_platform_name = Column(String(64), nullable=True)
    cloud_api_protocol = Column(String(32), nullable=True, default="openai")
    cloud_api_url = Column(String(500), nullable=True)
    cloud_api_key_encrypted = Column(Text, nullable=True)
    cloud_model_name = Column(String(128), nullable=True)
    cloud_max_tokens = Column(Integer, nullable=True, default=4096)
    cloud_temperature = Column(Float, nullable=True, default=0.3)

    feature_flags = Column(Text, nullable=True)  # JSON: 7 feature toggles
    updated_by = Column(String(64), nullable=False, default="system")
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 16b. smart_import_mapping_template (v3.0-P2) ──
class MappingTemplate(AuditMixin, Base):
    __tablename__ = "smart_import_mapping_template"

    id = Column(Integer, primary_key=True, autoincrement=True)
    template_name = Column(String(128), nullable=False)
    target_table_id = Column(Integer, nullable=False)
    mappings_json = Column(Text, nullable=False)  # JSON: [{source_pattern, target_field, match_type}]
    source_headers_json = Column(Text, nullable=True)  # JSON: original headers for template matching
    use_count = Column(Integer, nullable=False, default=0)
    last_used_at = Column(DateTime, nullable=True)


# ── 17. health_check_result (v3.0-P2) ──
class HealthCheckResult(Base):
    __tablename__ = "health_check_result"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=True, default=1, index=True)
    check_batch_no = Column(String(64), nullable=False, index=True)
    datasource_id = Column(Integer, nullable=False, index=True)
    table_config_id = Column(Integer, nullable=True)
    check_item = Column(String(64), nullable=False)  # connection/table_exists/structure/response_time/row_count
    check_status = Column(String(32), nullable=False)  # ok/warning/error/info
    check_message = Column(String(1000), nullable=True)
    detail_json = Column(Text, nullable=True)  # Extra info (e.g. old/new hash, row count)
    response_time_ms = Column(Integer, nullable=True)
    operator_user = Column(String(64), nullable=False, default="system")
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 18. health_check_config (v3.0-P2) ──
class HealthCheckConfig(Base):
    __tablename__ = "health_check_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    check_interval_minutes = Column(Integer, nullable=False, default=60)
    auto_check_enabled = Column(SmallInteger, nullable=False, default=0)
    notify_on_error = Column(SmallInteger, nullable=False, default=1)
    slow_threshold_ms = Column(Integer, nullable=False, default=5000)
    updated_by = Column(String(64), nullable=False, default="system")
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 19. scheduled_task (v3.1) ──
class ScheduledTask(Base):
    __tablename__ = "scheduled_task"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False)
    type = Column(String(32), nullable=False)  # health_check / platform_backup / data_export
    schedule_json = Column(Text, nullable=False)  # JSON: {type: "cron"/"interval", ...}
    enabled = Column(SmallInteger, nullable=False, default=1)
    config_json = Column(Text, nullable=True)  # JSON: task-specific config
    last_run = Column(DateTime, nullable=True)
    next_run = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── 20. task_execution_log (v3.1) ──
class TaskExecutionLog(Base):
    __tablename__ = "task_execution_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, nullable=False, index=True)
    started_at = Column(DateTime, nullable=False, default=_now_bjt)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(32), nullable=False, default="running")  # running/success/failed
    result_summary = Column(String(1000), nullable=True)
    error_message = Column(String(1000), nullable=True)


# ── 21. plugin_status (v4.6) ──
class PluginStatus(Base):
    __tablename__ = "plugin_status"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plugin_id = Column(String(100), unique=True, nullable=False)
    enabled = Column(Boolean, default=False)
    enabled_by = Column(String(100), nullable=True)
    enabled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now_bjt)
    updated_at = Column(DateTime, nullable=False, default=_now_bjt, onupdate=_now_bjt)


# ── 22. activation_record (v5.0) ──
class ActivationRecord(Base):
    __tablename__ = "activation_record"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(64), unique=True, nullable=False)
    product = Column(String(64), nullable=False)
    plugin_keys = Column(Text, nullable=False)  # JSON array string
    expires_at = Column(DateTime, nullable=True)  # null = permanent
    activated_at = Column(DateTime, nullable=False, default=_now_bjt)
    signature = Column(Text, nullable=False)


# ── 23. trial_activation (v5.1) ──
class TrialActivation(Base):
    __tablename__ = "trial_activation"

    id = Column(Integer, primary_key=True, autoincrement=True)
    activation_type = Column(String(32), nullable=False, default="wechat_login")  # wechat_login / manual
    activated_at = Column(DateTime, nullable=False, default=_now_bjt)
    expires_at = Column(DateTime, nullable=False)
    account_id = Column(String(128), nullable=True, index=True)  # unified auth account id


## UserPluginPermission already defined at line 257 (v5.1)


# ── P1: form design as a first-class object ──
class FormDesignVersion(AuditMixin, Base):
    """A versioned snapshot of a form's design. project_form.current_version_id points at the active one."""
    __tablename__ = "form_design_version"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    form_id = Column(Integer, nullable=False, index=True)
    version_no = Column(Integer, nullable=False, default=1)
    status = Column(String(16), nullable=False, default="draft", index=True)  # draft | active | archived
    design_json = Column(Text, nullable=False, default="{}")  # layout/meta snapshot (not field rows)
    remark = Column(String(500), nullable=True)

    __table_args__ = (UniqueConstraint("form_id", "version_no", name="uq_form_design_version"),)


class FormFieldDef(AuditMixin, Base):
    """A field inside a form design version. 8.5 decision: every field maps a physical column."""
    __tablename__ = "form_field_def"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    version_id = Column(Integer, nullable=False, index=True)
    field_key = Column(String(64), nullable=False)
    label = Column(String(128), nullable=False)
    field_type = Column(String(32), nullable=False, default="string")  # string|number|date|datetime|enum|bool
    db_mapping_field = Column(String(128), nullable=False)  # physical column in the managed table
    default_value = Column(Text, nullable=True)
    default_reuse_last = Column(SmallInteger, nullable=False, default=0)  # 上次填报复用
    enum_values_json = Column(Text, nullable=True)
    display_order = Column(Integer, nullable=False, default=0)
    is_required = Column(SmallInteger, nullable=False, default=0)
    is_readonly = Column(SmallInteger, nullable=False, default=0)
    is_visible = Column(SmallInteger, nullable=False, default=1)
    remark = Column(String(500), nullable=True)

    __table_args__ = (UniqueConstraint("version_id", "field_key", name="uq_field_def_version_key"),)


class FormFieldValidation(AuditMixin, Base):
    """A validation rule. field_def_id NULL = a form-level cross-field rule."""
    __tablename__ = "form_field_validation"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    version_id = Column(Integer, nullable=False, index=True)
    field_def_id = Column(Integer, nullable=True, index=True)
    rule_type = Column(String(32), nullable=False)  # required|unique|enum|range|format|cross_field
    rule_config_json = Column(Text, nullable=False, default="{}")
    error_message = Column(String(255), nullable=True)
    severity = Column(String(16), nullable=False, default="error")  # error | warning
    sort_no = Column(Integer, nullable=False, default=0)


# ── P1: schema migration ledger (records applied compat/DDL steps for replayable upgrades) ──
class SchemaMigration(Base):
    __tablename__ = "schema_migration"

    migration_key = Column(String(128), primary_key=True)
    applied_at = Column(DateTime, nullable=False, default=_now_bjt)


# ── P2: task management — persisted period instances + frozen assignee snapshot ──
class FormTaskPeriod(AuditMixin, Base):
    """A persisted period instance of a task. target_total is the denominator frozen at open."""
    __tablename__ = "form_task_period"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    task_id = Column(Integer, nullable=False, index=True)            # -> form_fill_task.id (by convention)
    period_code = Column(String(64), nullable=False, index=True)     # stable ASCII, e.g. "monthly:202606"
    period_label = Column(String(64), nullable=True)                # display, e.g. "2026年6月"
    period_type = Column(String(32), nullable=False, default="once")  # once/daily/weekly/monthly
    period_start = Column(DateTime, nullable=True)                   # once -> NULL
    period_end = Column(DateTime, nullable=True)
    due_at = Column(DateTime, nullable=True)
    status = Column(String(32), nullable=False, default="open", index=True)  # open/closed/overdue/archived
    target_total = Column(Integer, nullable=False, default=0)        # frozen denominator
    submitted_count = Column(Integer, nullable=False, default=0)
    approved_count = Column(Integer, nullable=False, default=0)
    written_back_count = Column(Integer, nullable=False, default=0)
    opened_at = Column(DateTime, nullable=True)
    closed_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)

    __table_args__ = (UniqueConstraint("task_id", "period_code", name="uq_form_task_period"),)


class FormTaskAssignee(AuditMixin, Base):
    """A frozen "should-fill" unit for a period. period_id NULL = task-level standing."""
    __tablename__ = "form_task_assignee"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    task_id = Column(Integer, nullable=False, index=True)
    period_id = Column(Integer, nullable=True, index=True)
    assignee_type = Column(String(16), nullable=False, default="folder", index=True)  # folder/user/role
    assignee_id = Column(String(64), nullable=False, index=True)     # folder -> str(folder_id)
    status = Column(String(32), nullable=False, default="pending", index=True)
    # pending/in_progress/submitted/approved/overdue/exempt
    last_submission_ref = Column(String(64), nullable=True)          # form_submission.submission_code
    last_activity_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)

    __table_args__ = (UniqueConstraint(
        "task_id", "period_id", "assignee_type", "assignee_id", name="uq_form_task_assignee"),)


class FormTaskReminderLog(AuditMixin, Base):
    """One reminder dispatch record, dual-written alongside Notification for dedup + audit."""
    __tablename__ = "form_task_reminder_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    task_id = Column(Integer, nullable=False, index=True)
    period_id = Column(Integer, nullable=True, index=True)
    assignee_id = Column(String(64), nullable=True, index=True)      # str(folder_id|user_id), matches assignee
    reminder_type = Column(String(16), nullable=False, index=True)   # due_soon/overdue
    channel = Column(String(16), nullable=False, default="in_app")
    sent_to = Column(Integer, nullable=False, index=True)            # Notification.user_id / UserAccount.id
    sent_at = Column(DateTime, nullable=False, default=_now_bjt, index=True)
    result = Column(String(16), nullable=False, default="sent")     # sent/suppressed/failed
    notification_id = Column(Integer, nullable=True)                # NULL when suppressed/failed
    trigger = Column(String(16), nullable=False, default="scheduler")  # scheduler/manual


# ── P3: fill-domain approval (first-class; coexists with the ops approval_request chain) ──
class FormApprovalRecord(AuditMixin, Base):
    """A fill-domain approval. The ops `approval_request` chain is separate and untouched."""
    __tablename__ = "form_approval_record"

    id = Column(Integer, primary_key=True, autoincrement=True)
    approval_code = Column(String(64), unique=True, nullable=False)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)           # folder 'approve' action anchor
    task_id = Column(Integer, nullable=True, index=True)
    form_id = Column(Integer, nullable=True, index=True)
    approval_target = Column(String(32), nullable=False, default="submission")  # submission/batch/submission_row
    target_id = Column(Integer, nullable=False, index=True)          # = form_submission.id (soft ref)
    approval_type = Column(String(32), nullable=False)               # fill_writeback / fill_revise
    status = Column(String(32), nullable=False, default="pending", index=True)  # pending/approved/rejected/returned
    requested_by = Column(String(64), nullable=False)
    request_time = Column(DateTime, nullable=False, default=_now_bjt)
    approver_user = Column(String(64), nullable=True)
    approve_time = Column(DateTime, nullable=True)
    decision_comment = Column(String(1000), nullable=True)
    row_decisions_json = Column(Text, nullable=True)                 # partial-return detail (multi-row future)

    __table_args__ = (UniqueConstraint("approval_target", "target_id", "status", name="uq_fap_target_status"),)


# ── P3: persisted data-review findings (read-only inspection; target tables never modified) ──
class DataReviewRecord(AuditMixin, Base):
    __tablename__ = "data_review_record"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    review_code = Column(String(64), nullable=False, index=True)
    review_scope = Column(String(32), nullable=False, index=True)    # task_period/batch/submission/table
    scope_ref_id = Column(String(64), nullable=False, index=True)    # period_id/batch_no/submission_code/table_config_id
    review_type = Column(String(32), nullable=False, index=True)     # completeness/consistency/anomaly/cross_table
    review_status = Column(String(32), nullable=False, default="pending", index=True)  # pending/passed/flagged/resolved
    task_id = Column(Integer, nullable=True, index=True)
    severity = Column(String(16), nullable=False, default="info")    # info/warn/error
    finding_json = Column(Text, nullable=True)
    metric_json = Column(Text, nullable=True)
    reviewer_user = Column(String(64), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    remark = Column(String(500), nullable=True)


# ── P6: offline license (signed; at most one active row matters) ──
class LicenseGrant(AuditMixin, Base):
    """An imported, signed offline license. Ed25519 signature covers a canonical
    body incl. machine_fingerprint. No FK to other tables (name-only refs).
    When the table is empty the license gate is a no-op (behavior == baseline)."""
    __tablename__ = "license_grant"

    id = Column(Integer, primary_key=True, autoincrement=True)
    license_no = Column(String(64), unique=True, nullable=False)
    product = Column(String(64), nullable=False)                  # must == "data-ops-workbench"
    fingerprint = Column(String(128), nullable=False)             # bound machine fingerprint
    max_projects = Column(Integer, nullable=True)                 # null = unlimited
    max_users = Column(Integer, nullable=True)                    # null = unlimited
    modules_json = Column(Text, nullable=False, default="[]")     # authorized module names
    plugin_keys = Column(Text, nullable=False, default="[]")      # JSON array (activation semantics)
    feature_flags_json = Column(Text, nullable=False, default="{}")
    issued_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=True)                  # null = perpetual
    grace_days = Column(Integer, nullable=False, default=7)
    signature = Column(Text, nullable=False)                      # base64(Ed25519 sig)
    status = Column(String(16), nullable=False, default="active")  # snapshot; runtime re-evaluates
    raw_payload_json = Column(Text, nullable=False)               # original body text (re-verify/audit)
    imported_by = Column(String(64), nullable=True)


# ── P5 (gated, Stage C): multi-row / batch fill submission ──
# These two tables are CREATED but only WRITTEN when a form has multi_row_enabled=1.
# They DO NOT touch form_submission (single-row stays the v6.0 default). See spec 3.2 / 7.P5.
class FormSubmissionBatch(AuditMixin, Base):
    """A batch-fill submission unit: review/return/backup/writeback batch. Locks a single folder.
    Coexists with single-row form_submission; created only on the multi-row path."""
    __tablename__ = "form_submission_batch"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)            # batch locks a single folder
    task_id = Column(Integer, nullable=True, index=True)
    form_id = Column(Integer, nullable=False, index=True)
    form_version_id = Column(Integer, nullable=True, index=True)      # design version locked at submit time
    batch_code = Column(String(64), unique=True, nullable=False)
    submitter_user = Column(String(64), nullable=False)
    # draft/submitted/returned/partially_returned/approved/partially_written_back/written_back/failed
    status = Column(String(32), nullable=False, default="draft", index=True)
    row_total = Column(Integer, nullable=False, default=0)
    row_draft = Column(Integer, nullable=False, default=0)
    row_submitted = Column(Integer, nullable=False, default=0)
    row_approved = Column(Integer, nullable=False, default=0)
    row_written_back = Column(Integer, nullable=False, default=0)
    row_failed = Column(Integer, nullable=False, default=0)
    writeback_batch_no = Column(String(64), nullable=True)
    backup_version_no = Column(String(64), nullable=True)
    partial_policy = Column(String(16), nullable=False, default="all_or_nothing")  # all_or_nothing/allow_partial
    validation_summary_json = Column(Text, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    reviewed_by = Column(String(64), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_comment = Column(String(1000), nullable=True)


class FormSubmissionRow(AuditMixin, Base):
    """One business-data row + row-level state within a batch. Its own id is the audit
    anchor referenced by field_change_log.submission_row_id."""
    __tablename__ = "form_submission_row"

    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(Integer, nullable=False, index=True)
    project_id = Column(Integer, nullable=False, default=1, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    row_no = Column(Integer, nullable=False, default=0)
    row_uid = Column(String(64), nullable=False, index=True)          # stable row-source identity
    row_pk_value = Column(String(500), nullable=True)                 # null => insert; set => update
    operation_type = Column(String(16), nullable=True)               # insert / update
    data_json = Column(Text, nullable=True)                          # single-row data
    diff_json = Column(Text, nullable=True)                          # row-level diff
    validation_result_json = Column(Text, nullable=True)
    # draft/submitted/returned/approved/writeback_ready/written_back/failed
    row_status = Column(String(32), nullable=False, default="draft", index=True)
    error_message = Column(String(1000), nullable=True)
    writeback_log_id = Column(Integer, nullable=True, index=True)

    __table_args__ = (UniqueConstraint("batch_id", "row_uid", name="uq_fsr_batch_rowuid"),)
