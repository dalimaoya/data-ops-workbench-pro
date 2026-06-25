"""Project-space compatibility helpers.

Stage 1 keeps existing flows working while giving core resources a project
anchor. The default project is the compatibility bucket for historical data.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    DatasourceConfig,
    ProjectFolder,
    ProjectResourceBinding,
    ProjectSpace,
    TableConfig,
    _now_bjt,
)

DEFAULT_PROJECT_CODE = "DEFAULT"
DEFAULT_PROJECT_NAME = "默认项目"
DEFAULT_PROJECT_ID = 1
DEFAULT_FOLDER_PATH = "/"


def ensure_default_project(db: Session) -> ProjectSpace:
    """Create the default project and root folder if missing."""
    project = db.query(ProjectSpace).filter(
        ProjectSpace.project_code == DEFAULT_PROJECT_CODE,
        ProjectSpace.is_deleted == 0,
    ).first()
    if project is None:
        project = ProjectSpace(
            project_code=DEFAULT_PROJECT_CODE,
            project_name=DEFAULT_PROJECT_NAME,
            project_type="operations",
            status="enabled",
            owner_user="admin",
            remark="历史数据和未选择项目时的默认归属。",
            created_by="system",
            updated_by="system",
        )
        db.add(project)
        db.flush()

    folder = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project.id,
        ProjectFolder.path == DEFAULT_FOLDER_PATH,
        ProjectFolder.is_deleted == 0,
    ).first()
    if folder is None:
        db.add(ProjectFolder(
            project_id=project.id,
            parent_id=None,
            folder_name="默认目录",
            folder_type="data",
            path=DEFAULT_FOLDER_PATH,
            sort_no=0,
            created_by="system",
            updated_by="system",
        ))

    db.flush()
    return project


def resolve_project_id(db: Session, project_id: Optional[int]) -> int:
    """Return a usable project id, falling back to the default project."""
    if project_id:
        project = db.query(ProjectSpace.id).filter(
            ProjectSpace.id == project_id,
            ProjectSpace.is_deleted == 0,
            ProjectSpace.status == "enabled",
        ).first()
        if project:
            return int(project[0])
    return ensure_default_project(db).id


def ensure_project_root_folder(db: Session, project_id: int) -> ProjectFolder:
    """Create a root folder for a project when it does not exist."""
    folder = db.query(ProjectFolder).filter(
        ProjectFolder.project_id == project_id,
        ProjectFolder.path == DEFAULT_FOLDER_PATH,
        ProjectFolder.is_deleted == 0,
    ).first()
    if folder:
        return folder
    folder = ProjectFolder(
        project_id=project_id,
        parent_id=None,
        folder_name="默认目录",
        folder_type="data",
        path=DEFAULT_FOLDER_PATH,
        sort_no=0,
        created_by="system",
        updated_by="system",
    )
    db.add(folder)
    db.flush()
    return folder


def resolve_folder_id(db: Session, project_id: int, folder_id: Optional[int]) -> int:
    """Return a folder id inside the project, falling back to the root folder."""
    if folder_id:
        folder = db.query(ProjectFolder.id).filter(
            ProjectFolder.id == folder_id,
            ProjectFolder.project_id == project_id,
            ProjectFolder.is_deleted == 0,
        ).first()
        if folder:
            return int(folder[0])
    return ensure_project_root_folder(db, project_id).id


def infer_project_id_from_datasource(db: Session, datasource_id: Optional[int]) -> int:
    if datasource_id:
        row = db.query(DatasourceConfig.project_id).filter(
            DatasourceConfig.id == datasource_id,
            DatasourceConfig.is_deleted == 0,
        ).first()
        if row and row[0]:
            return int(row[0])
    return ensure_default_project(db).id


def infer_project_id_from_table(db: Session, table_config_id: Optional[int]) -> int:
    if table_config_id:
        row = db.query(TableConfig.project_id).filter(
            TableConfig.id == table_config_id,
            TableConfig.is_deleted == 0,
        ).first()
        if row and row[0]:
            return int(row[0])
    return ensure_default_project(db).id


def bind_project_resource(
    db: Session,
    *,
    project_id: int,
    resource_type: str,
    resource_id: int,
    display_name: Optional[str] = None,
    folder_id: Optional[int] = None,
    clear_folder: bool = False,
    operator: str = "system",
) -> None:
    """Create or update a project resource binding without changing ownership.

    folder_id=None means "leave the existing folder untouched" (so callers that only
    refresh display_name don't accidentally unclassify). To explicitly move a resource
    out of any folder (未归类), pass clear_folder=True.
    """
    existing = db.query(ProjectResourceBinding).filter(
        ProjectResourceBinding.project_id == project_id,
        ProjectResourceBinding.resource_type == resource_type,
        ProjectResourceBinding.resource_id == resource_id,
        ProjectResourceBinding.is_deleted == 0,
    ).first()
    if existing:
        if display_name is not None:
            existing.display_name = display_name
        if clear_folder:
            existing.folder_id = None
        elif folder_id is not None:
            existing.folder_id = folder_id
        existing.updated_by = operator
        existing.updated_at = _now_bjt()
        return
    db.add(ProjectResourceBinding(
        project_id=project_id,
        folder_id=None if clear_folder else folder_id,
        resource_type=resource_type,
        resource_id=resource_id,
        display_name=display_name,
        created_by=operator,
        updated_by=operator,
    ))


def run_project_compat_migration(db_path: str) -> None:
    """Idempotently add project_id columns and backfill historical rows."""
    if not os.path.exists(db_path):
        return

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        _ensure_schema_migration_table(cur)
        _ensure_default_project_sql(cur)
        _ensure_project_folder_permission_sql(cur)
        for table in (
            "datasource_config",
            "table_config",
            "template_export_log",
            "import_task_log",
            "writeback_log",
            "table_backup_version",
            "data_scene_snapshot",
            "data_scene_apply_job",
            "system_operation_log",
            "export_task",
            "health_check_result",
        ):
            _add_project_id_if_missing(cur, table)
            _backfill_project_id(cur, table)
        _seed_project_resource_bindings(cur)
        _run_form_design_columns_migration(cur)
        _run_form_task_period_columns_migration(cur)
        _run_license_grant_migration(cur)
        _run_p5_multirow_migration(cur)
        _run_fillcore_storage_migration(cur)
        _run_fillcore_collection_store_migration(cur)
        _run_org_department_migration(cur)
        _run_auth_token_version_migration(cur)
        _run_external_identity_migration(cur)
        _run_approval_task_assignee_migration(cur)
        _run_approval_graph_migration(cur)
        _run_datasource_ssh_migration(cur)
        conn.commit()
    finally:
        conn.close()


def _table_exists(cur: sqlite3.Cursor, table_name: str) -> bool:
    cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_name,))
    return cur.fetchone() is not None


def _column_names(cur: sqlite3.Cursor, table_name: str) -> set[str]:
    cur.execute(f"PRAGMA table_info({table_name})")
    return {row[1] for row in cur.fetchall()}


def _ensure_schema_migration_table(cur: sqlite3.Cursor) -> None:
    cur.execute(
        "CREATE TABLE IF NOT EXISTS schema_migration ("
        "migration_key TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
    )


def _migration_applied(cur: sqlite3.Cursor, key: str) -> bool:
    if not _table_exists(cur, "schema_migration"):
        return False
    cur.execute("SELECT 1 FROM schema_migration WHERE migration_key = ?", (key,))
    return cur.fetchone() is not None


def _record_migration(cur: sqlite3.Cursor, key: str) -> None:
    cur.execute(
        "INSERT OR IGNORE INTO schema_migration (migration_key, applied_at) VALUES (?, ?)",
        (key, datetime.now().isoformat(timespec="seconds")),
    )


def _add_column_if_missing(cur: sqlite3.Cursor, table: str, column: str, coldef: str) -> None:
    if not _table_exists(cur, table):
        return
    if column not in _column_names(cur, table):
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coldef}")


def _run_form_design_columns_migration(cur: sqlite3.Cursor) -> None:
    """P1: add form-design columns to project_form, default-preserving. Ledger-tracked + idempotent."""
    key = "p1_form_design_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "project_form", "current_version_id", "INTEGER")
    _add_column_if_missing(cur, "project_form", "design_mode", "VARCHAR(16) NOT NULL DEFAULT 'schema'")
    _add_column_if_missing(cur, "project_form", "multi_row_enabled", "SMALLINT NOT NULL DEFAULT 0")
    _record_migration(cur, key)


def _run_form_task_period_columns_migration(cur: sqlite3.Cursor) -> None:
    """P2: add period/assignee/reminder columns to form_fill_task. Ledger-tracked + idempotent.
    The new tables (form_task_period/assignee/reminder_log) are created by create_all, not here."""
    key = "p2_form_task_period_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "form_fill_task", "plan_config_json", "TEXT")
    _add_column_if_missing(cur, "form_fill_task", "assignee_mode", "VARCHAR(16) NOT NULL DEFAULT 'folder'")
    _add_column_if_missing(cur, "form_fill_task", "reminder_policy_json", "TEXT")
    _add_column_if_missing(cur, "form_fill_task", "auto_period", "SMALLINT NOT NULL DEFAULT 0")
    _record_migration(cur, key)


def _run_datasource_ssh_migration(cur: sqlite3.Cursor) -> None:
    """运维增强:datasource_config 加 SSH 隧道列(跳板机后的库)。ledger 幂等。默认 ssh_enabled=0 →
    既有数据源连接路径不变。"""
    key = "v6_datasource_ssh_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "datasource_config", "ssh_enabled", "SMALLINT NOT NULL DEFAULT 0")
    _add_column_if_missing(cur, "datasource_config", "ssh_host", "VARCHAR(255)")
    _add_column_if_missing(cur, "datasource_config", "ssh_port", "INTEGER DEFAULT 22")
    _add_column_if_missing(cur, "datasource_config", "ssh_username", "VARCHAR(128)")
    _add_column_if_missing(cur, "datasource_config", "ssh_password_encrypted", "TEXT")
    _add_column_if_missing(cur, "datasource_config", "ssh_private_key_encrypted", "TEXT")
    _record_migration(cur, key)


def _run_org_department_migration(cur: sqlite3.Cursor) -> None:
    """v6 审批管理 P1: 给 user_account 加 department_id(主部门,无 FK)。
    新表 department 由 create_all 建,不在此处。Ledger-tracked + idempotent。"""
    key = "v6_org_department_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "user_account", "department_id", "INTEGER")
    _record_migration(cur, key)


def _run_auth_token_version_migration(cur: sqlite3.Cursor) -> None:
    """P0 安全: 给 user_account 加 token_version(改密/管理员强制下线时自增,使旧 JWT 失效)。
    Ledger-tracked + idempotent。"""
    key = "p0_auth_token_version"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "user_account", "token_version", "INTEGER NOT NULL DEFAULT 0")
    _record_migration(cur, key)


def _run_external_identity_migration(cur: sqlite3.Cursor) -> None:
    """P3 OA: 给 user_account 加 external_idp / external_id(外部身份映射锚点)。
    Ledger-tracked + idempotent。"""
    key = "p3_user_external_identity"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "user_account", "external_idp", "VARCHAR(32)")
    _add_column_if_missing(cur, "user_account", "external_id", "VARCHAR(255)")
    _record_migration(cur, key)


def _run_approval_task_assignee_migration(cur: sqlite3.Cursor) -> None:
    """v6 审批管理 P3.1(真·会签): 给 approval_task 加 assignee_user_id(会签按人展开多条 task)。
    新表 approval_instance/task 由 create_all 建,本步只补已建库的列。Ledger-tracked + idempotent。"""
    key = "v6_approval_task_assignee"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "approval_task", "assignee_user_id", "INTEGER")
    _record_migration(cur, key)


def _run_approval_graph_migration(cur: sqlite3.Cursor) -> None:
    """v6 审批管理 P3.2(非线性图): approval_flow_node 加 node_key/node_type、approval_task 加 node_key、
    approval_instance 加 edges_json/runtime_json/context_json。新表 approval_flow_edge 由 create_all 建。
    线性流回填 node_key='n{seq}'(与隐式顺序边一致)。Ledger-tracked + idempotent。"""
    key = "v6_approval_graph_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "approval_flow_node", "node_key", "VARCHAR(64)")
    _add_column_if_missing(cur, "approval_flow_node", "node_type", "VARCHAR(16) NOT NULL DEFAULT 'approval'")
    _add_column_if_missing(cur, "approval_task", "node_key", "VARCHAR(64)")
    _add_column_if_missing(cur, "approval_instance", "edges_json", "TEXT")
    _add_column_if_missing(cur, "approval_instance", "runtime_json", "TEXT")
    _add_column_if_missing(cur, "approval_instance", "context_json", "TEXT")
    if _table_exists(cur, "approval_flow_node"):
        cur.execute("UPDATE approval_flow_node SET node_key='n'||seq WHERE node_key IS NULL")
    if _table_exists(cur, "approval_task"):
        cur.execute("UPDATE approval_task SET node_key='n'||seq WHERE node_key IS NULL")
    _record_migration(cur, key)


def _run_license_grant_migration(cur: sqlite3.Cursor) -> None:
    """P6: license_grant table is created by create_all (not here); ledger placeholder
    for future column-level ADD COLUMN backfills. Idempotent."""
    key = "p6_license_grant_columns"
    if _migration_applied(cur, key):
        return
    _record_migration(cur, key)


def _run_p5_multirow_migration(cur: sqlite3.Cursor) -> None:
    """P5 (gated): add field_change_log.submission_row_id (multi-row insert-batch audit anchor).
    The new tables (form_submission_batch/row) are created by create_all, not here. The
    single-row writeback path leaves submission_row_id NULL — zero behavior change. Idempotent."""
    key = "p5_multirow_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "field_change_log", "submission_row_id", "INTEGER")
    _record_migration(cur, key)


def _run_fillcore_storage_migration(cur: sqlite3.Cursor) -> None:
    """填报核心重构 P-A1: add provenance columns so a form can land data in a platform-created
    collection table (采集库) or an admin-chosen DB, not only an already-onboarded business table.
    Defaults preserve baseline ('managed' / 'onboarded'), so existing forms/tables are unchanged.
    Idempotent + ledger-tracked."""
    key = "fillcore_storage_columns"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "project_form", "storage_mode", "VARCHAR(32) NOT NULL DEFAULT 'managed'")
    _add_column_if_missing(cur, "table_config", "origin", "VARCHAR(32) NOT NULL DEFAULT 'onboarded'")
    _record_migration(cur, key)


def _run_fillcore_collection_store_migration(cur: sqlite3.Cursor) -> None:
    """填报核心重构 P-A2: mark a datasource as the platform 采集库 (where 平台采集 forms
    auto-create their tables). Additive, default 0 (no datasource is a collection store
    until an admin opts one in). Idempotent + ledger-tracked."""
    key = "fillcore_collection_store"
    if _migration_applied(cur, key):
        return
    _add_column_if_missing(cur, "datasource_config", "is_collection_store", "SMALLINT NOT NULL DEFAULT 0")
    _record_migration(cur, key)


def _add_project_id_if_missing(cur: sqlite3.Cursor, table_name: str) -> None:
    if not _table_exists(cur, table_name):
        return
    if "project_id" not in _column_names(cur, table_name):
        cur.execute(f"ALTER TABLE {table_name} ADD COLUMN project_id INTEGER DEFAULT {DEFAULT_PROJECT_ID}")


def _backfill_project_id(cur: sqlite3.Cursor, table_name: str) -> None:
    if not _table_exists(cur, table_name) or "project_id" not in _column_names(cur, table_name):
        return
    cur.execute(
        f"UPDATE {table_name} SET project_id = ? WHERE project_id IS NULL",
        (DEFAULT_PROJECT_ID,),
    )


def _ensure_default_project_sql(cur: sqlite3.Cursor) -> None:
    if not _table_exists(cur, "project_space"):
        return
    now = datetime.now().isoformat(sep=" ")
    cur.execute(
        """
        INSERT OR IGNORE INTO project_space (
            id, project_code, project_name, project_type, status, owner_user,
            default_datasource_id, remark, created_by, created_at, updated_by, updated_at, is_deleted
        )
        VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, 0)
        """,
        (
            DEFAULT_PROJECT_ID,
            DEFAULT_PROJECT_CODE,
            DEFAULT_PROJECT_NAME,
            "operations",
            "enabled",
            "admin",
            "历史数据和未选择项目时的默认归属。",
            "system",
            now,
            "system",
            now,
        ),
    )
    if _table_exists(cur, "project_folder"):
        cur.execute(
            """
            INSERT OR IGNORE INTO project_folder (
                project_id, parent_id, folder_name, folder_type, path, sort_no,
                remark, created_by, created_at, updated_by, updated_at, is_deleted
            )
            VALUES (?, NULL, ?, ?, ?, 0, NULL, ?, ?, ?, ?, 0)
            """,
            (DEFAULT_PROJECT_ID, "默认目录", "data", DEFAULT_FOLDER_PATH, "system", now, "system", now),
        )


def _ensure_project_folder_permission_sql(cur: sqlite3.Cursor) -> None:
    if _table_exists(cur, "project_folder_permission"):
        return
    cur.execute(
        """
        CREATE TABLE project_folder_permission (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL DEFAULT 1,
            folder_id INTEGER,
            subject_type TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            actions_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'enabled',
            remark TEXT,
            created_by TEXT NOT NULL DEFAULT 'system',
            created_at DATETIME NOT NULL,
            updated_by TEXT NOT NULL DEFAULT 'system',
            updated_at DATETIME NOT NULL,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            UNIQUE(project_id, folder_id, subject_type, subject_id)
        )
        """
    )
    cur.execute("CREATE INDEX IF NOT EXISTS ix_project_folder_perm_project ON project_folder_permission(project_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS ix_project_folder_perm_folder ON project_folder_permission(folder_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS ix_project_folder_perm_subject ON project_folder_permission(subject_type, subject_id)")


def _seed_project_resource_bindings(cur: sqlite3.Cursor) -> None:
    if not _table_exists(cur, "project_resource_binding"):
        return
    now = datetime.now().isoformat(sep=" ")
    resource_specs = (
        ("datasource_config", "datasource", "datasource_name"),
        ("table_config", "table_config", "table_alias"),
        ("data_scene_snapshot", "scene", "scene_name"),
        ("table_backup_version", "backup_version", "backup_version_no"),
    )
    for table_name, resource_type, display_column in resource_specs:
        if not _table_exists(cur, table_name):
            continue
        cols = _column_names(cur, table_name)
        if "id" not in cols or "project_id" not in cols or display_column not in cols:
            continue
        deleted_clause = "AND IFNULL(is_deleted, 0) = 0" if "is_deleted" in cols else ""
        cur.execute(
            f"""
            SELECT id, IFNULL(project_id, ?), {display_column}
            FROM {table_name}
            WHERE 1 = 1 {deleted_clause}
            """,
            (DEFAULT_PROJECT_ID,),
        )
        for resource_id, project_id, display_name in cur.fetchall():
            cur.execute(
                """
                INSERT OR IGNORE INTO project_resource_binding (
                    project_id, folder_id, resource_type, resource_id, display_name, sort_no,
                    created_by, created_at, updated_by, updated_at, is_deleted
                )
                VALUES (?, NULL, ?, ?, ?, 0, ?, ?, ?, ?, 0)
                """,
                (
                    project_id or DEFAULT_PROJECT_ID,
                    resource_type,
                    resource_id,
                    display_name,
                    "system",
                    now,
                    "system",
                    now,
                ),
            )
