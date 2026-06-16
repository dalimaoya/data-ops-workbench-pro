"""Create data scene snapshots and editable scene copies."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import List, Optional

from sqlalchemy.orm import Session

from app.models import (
    DataSceneDateRule,
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    ProjectResourceBinding,
    SystemOperationLog,
    TableConfig,
    _now_bjt,
)
from app.services.db_ops import (
    count_rows,
    create_copy_table,
    drop_table_if_exists,
    qualified_table,
)
from app.services.data_scene_db_context import (
    connect_scene_datasource,
    item_db_context,
    require_single_context,
    table_db_context,
)
from app.i18n import t


class DataSceneCreationError(RuntimeError):
    pass


@dataclass
class DataSceneCreationResult:
    scene_id: int
    status: str
    error_message: Optional[str]


MUTABLE_SCENE_STATUSES = {"ready", "partial", "restored"}


def create_data_scene_snapshot(
    db: Session,
    *,
    datasource: DatasourceConfig,
    tables: List[TableConfig],
    project_id: int,
    scene_name: str,
    scope_type: str,
    baseline_date: Optional[str],
    remark: Optional[str],
    operator_user: str,
) -> DataSceneCreationResult:
    if not tables:
        raise DataSceneCreationError(t("data_scene.no_managed_tables_to_create_scene_version"))

    baseline = baseline_date or date.today().isoformat()
    scene = DataSceneSnapshot(
        project_id=project_id,
        scene_no=_gen_no("SCN"),
        scene_name=scene_name.strip(),
        datasource_id=datasource.id,
        scope_type=scope_type,
        status="creating",
        baseline_date=baseline,
        table_count=0,
        total_row_count=0,
        snapshot_started_at=_now_bjt(),
        operator_user=operator_user,
        remark=remark,
    )
    db.add(scene)
    db.flush()
    db.add(ProjectResourceBinding(
        project_id=project_id,
        resource_type="scene",
        resource_id=scene.id,
        display_name=scene.scene_name,
        created_by=operator_user,
        updated_by=operator_user,
    ))

    success_count = 0
    total_rows = 0
    errors: List[str] = []
    conn = None

    try:
        context = require_single_context(
            (table_db_context(datasource, table_config) for table_config in tables),
            "创建场景版本",
        )
        conn = connect_scene_datasource(datasource, context)
        cur = conn.cursor()
        for idx, table_config in enumerate(tables, 1):
            snapshot_table = _copy_table_name("dops_sn", scene.id, table_config.table_name, idx)
            scene_table = _copy_table_name("dops_sc", scene.id, table_config.table_name, idx)
            item = DataSceneSnapshotItem(
                scene_id=scene.id,
                table_config_id=table_config.id,
                datasource_id=table_config.datasource_id,
                source_table_name=table_config.table_name,
                source_db_name=context.database,
                source_schema_name=context.schema,
                snapshot_table_name=snapshot_table,
                scene_table_name=scene_table,
                structure_hash=table_config.structure_version_hash,
                copy_status="running",
            )
            db.add(item)
            db.flush()
            try:
                source_qt = qualified_table(datasource.db_type, table_config.table_name, context.schema)
                drop_table_if_exists(cur, datasource.db_type, snapshot_table, context.schema)
                drop_table_if_exists(cur, datasource.db_type, scene_table, context.schema)
                create_copy_table(cur, datasource.db_type, source_qt, snapshot_table, context.schema)
                snapshot_qt = qualified_table(datasource.db_type, snapshot_table, context.schema)
                create_copy_table(cur, datasource.db_type, snapshot_qt, scene_table, context.schema)
                row_count = count_rows(cur, snapshot_qt)
                conn.commit()
                item.record_count = row_count
                item.copy_status = "success"
                success_count += 1
                total_rows += row_count
            except Exception as exc:
                conn.rollback()
                item.copy_status = "failed"
                item.error_message = str(exc)[:1000]
                errors.append(f"{table_config.table_name}: {exc}")
    except Exception as exc:
        if conn:
            conn.rollback()
        errors.append(str(exc))
    finally:
        if conn:
            conn.close()

    scene.table_count = success_count
    scene.total_row_count = total_rows
    scene.snapshot_finished_at = _now_bjt()
    if success_count == len(tables):
        scene.status = "ready"
    elif success_count > 0:
        scene.status = "partial"
        scene.error_message = "\n".join(errors)[:1000]
    else:
        scene.status = "failed"
        scene.error_message = "\n".join(errors)[:1000] if errors else "创建场景版本失败"

    _log_operation(
        db,
        "创建场景版本",
        scene.id,
        scene.scene_name,
        scene.status,
        f"创建场景版本 {scene.scene_no}，成功 {success_count}/{len(tables)} 张表，数据 {total_rows} 行",
        operator_user,
        project_id=scene.project_id,
    )
    db.commit()

    return DataSceneCreationResult(
        scene_id=scene.id,
        status=scene.status,
        error_message=scene.error_message,
    )


def add_tables_to_data_scene(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    tables: List[TableConfig],
    operator_user: str,
) -> None:
    if scene.status not in MUTABLE_SCENE_STATUSES:
        raise DataSceneCreationError(t("data_scene.scene_status_cannot_add_tables", status=scene.status))
    if not tables:
        raise DataSceneCreationError(t("data_scene.select_at_least_one_table_to_add"))

    existing_items = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene.id,
    ).order_by(DataSceneSnapshotItem.id.asc()).all()
    existing_table_ids = {item.table_config_id for item in existing_items}
    duplicated_tables = [table.table_name for table in tables if table.id in existing_table_ids]
    if duplicated_tables:
        raise DataSceneCreationError(t("data_scene.tables_already_in_scene_version", tables=', '.join(duplicated_tables[:5])))

    conn = None
    success_count = 0
    total_rows = 0
    errors: List[str] = []
    start_idx = len(existing_items)

    try:
        context = require_single_context(
            [item_db_context(datasource, item) for item in existing_items]
            + [table_db_context(datasource, table_config) for table_config in tables],
            "新增场景表",
        )
        conn = connect_scene_datasource(datasource, context)
        cur = conn.cursor()
        for offset, table_config in enumerate(tables, 1):
            idx = start_idx + offset
            snapshot_table = _copy_table_name("dops_sn", scene.id, table_config.table_name, idx)
            scene_table = _copy_table_name("dops_sc", scene.id, table_config.table_name, idx)
            item = DataSceneSnapshotItem(
                scene_id=scene.id,
                table_config_id=table_config.id,
                datasource_id=table_config.datasource_id,
                source_table_name=table_config.table_name,
                source_db_name=context.database,
                source_schema_name=context.schema,
                snapshot_table_name=snapshot_table,
                scene_table_name=scene_table,
                structure_hash=table_config.structure_version_hash,
                copy_status="running",
            )
            db.add(item)
            db.flush()
            try:
                source_qt = qualified_table(datasource.db_type, table_config.table_name, context.schema)
                drop_table_if_exists(cur, datasource.db_type, snapshot_table, context.schema)
                drop_table_if_exists(cur, datasource.db_type, scene_table, context.schema)
                create_copy_table(cur, datasource.db_type, source_qt, snapshot_table, context.schema)
                snapshot_qt = qualified_table(datasource.db_type, snapshot_table, context.schema)
                create_copy_table(cur, datasource.db_type, snapshot_qt, scene_table, context.schema)
                row_count = count_rows(cur, snapshot_qt)
                conn.commit()
                item.record_count = row_count
                item.copy_status = "success"
                success_count += 1
                total_rows += row_count
            except Exception as exc:
                conn.rollback()
                item.copy_status = "failed"
                item.error_message = str(exc)[:1000]
                errors.append(f"{table_config.table_name}: {exc}")
    except Exception as exc:
        if conn:
            conn.rollback()
        errors.append(str(exc))
    finally:
        if conn:
            conn.close()

    _refresh_scene_summary(db, scene, errors)
    _log_operation(
        db,
        "新增场景表",
        scene.id,
        scene.scene_name,
        "success" if success_count == len(tables) else "partial" if success_count else "failed",
        f"场景 {scene.scene_no} 新增 {success_count}/{len(tables)} 张表，数据 {total_rows} 行",
        operator_user,
        project_id=scene.project_id,
    )
    db.commit()


def remove_table_from_data_scene(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    item: DataSceneSnapshotItem,
    operator_user: str,
) -> None:
    if scene.status not in MUTABLE_SCENE_STATUSES:
        raise DataSceneCreationError(t("data_scene.scene_status_cannot_remove_tables", status=scene.status))

    item_count = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene.id,
    ).count()
    if item_count <= 1:
        raise DataSceneCreationError(t("data_scene.scene_version_must_keep_one_table"))

    context = item_db_context(datasource, item)
    conn = None
    try:
        conn = connect_scene_datasource(datasource, context)
        cur = conn.cursor()
        drop_table_if_exists(cur, datasource.db_type, item.scene_table_name, context.schema)
        drop_table_if_exists(cur, datasource.db_type, item.snapshot_table_name, context.schema)
        conn.commit()
    except Exception as exc:
        if conn:
            conn.rollback()
        raise DataSceneCreationError(t("data_scene.remove_scene_table_failed", exc=exc)) from exc
    finally:
        if conn:
            conn.close()

    table_name = item.source_table_name
    table_alias = None
    table_config = db.query(TableConfig).filter(TableConfig.id == item.table_config_id).first()
    if table_config:
        table_alias = table_config.table_alias
    db.query(DataSceneDateRule).filter(
        DataSceneDateRule.scene_id == scene.id,
        DataSceneDateRule.scene_item_id == item.id,
    ).delete(synchronize_session=False)
    db.delete(item)
    db.flush()
    _refresh_scene_summary(db, scene)
    _log_operation(
        db,
        "移除场景表",
        scene.id,
        scene.scene_name,
        "success",
        f"场景 {scene.scene_no} 移除表 {table_alias or table_name}（{table_name}）",
        operator_user,
        project_id=scene.project_id,
    )
    db.commit()


def _gen_no(prefix: str) -> str:
    ts = _now_bjt().strftime("%Y%m%d%H%M%S")
    return f"{prefix}_{ts}_{uuid.uuid4().hex[:4].upper()}"


def _safe_table_suffix(name: str, max_len: int = 36) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_]+", "_", name).strip("_")
    if not cleaned:
        cleaned = "table"
    return cleaned[:max_len]


def _copy_table_name(prefix: str, scene_id: int, table_name: str, idx: int) -> str:
    suffix = _safe_table_suffix(table_name)
    rand = uuid.uuid4().hex[:4]
    return f"{prefix}_{scene_id}_{idx}_{suffix}_{rand}"


def _refresh_scene_summary(
    db: Session,
    scene: DataSceneSnapshot,
    errors: Optional[List[str]] = None,
) -> None:
    rows = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene.id,
    ).all()
    success_rows = [item for item in rows if item.copy_status == "success"]
    failed_rows = [item for item in rows if item.copy_status == "failed"]
    scene.table_count = len(success_rows)
    scene.total_row_count = sum(item.record_count or 0 for item in success_rows)
    scene.snapshot_finished_at = _now_bjt()
    scene.updated_at = _now_bjt()

    if not rows:
        scene.status = "failed"
        scene.error_message = "场景版本未包含可用表"
    elif failed_rows:
        scene.status = "partial" if success_rows else "failed"
        messages = errors or [item.error_message for item in failed_rows if item.error_message]
        scene.error_message = "\n".join(messages)[:1000] if messages else "部分场景表处理失败"
    elif success_rows:
        scene.status = "ready"
        scene.error_message = None
    else:
        scene.status = "failed"
        scene.error_message = "场景版本未包含可用表"


def _log_operation(
    db: Session,
    operation_type: str,
    target_id: Optional[int],
    target_name: str,
    status: str,
    message: str,
    operator: str,
    project_id: Optional[int] = None,
) -> None:
    db.add(SystemOperationLog(
        project_id=project_id or 1,
        operation_type=operation_type,
        operation_module="场景版本管理",
        target_id=target_id,
        target_name=target_name,
        operation_status=status,
        operation_message=message,
        operator_user=operator,
    ))
