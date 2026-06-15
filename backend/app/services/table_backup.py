"""Shared service for physical table backups and backup-version records."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import TableBackupVersion, TableConfig, _now_bjt
from app.services.db_ops import (
    count_rows,
    create_copy_table,
    drop_qualified_table_if_exists,
    qualified_table,
)


@dataclass
class CreatedTableBackup:
    record: TableBackupVersion
    version_no: str
    table_name: str
    qualified_table: str
    record_count: int


def generate_batch_no(prefix: str) -> str:
    ts = _now_bjt().strftime("%Y%m%d%H%M%S")
    rand = uuid.uuid4().hex[:4].upper()
    return f"{prefix}_{ts}_{rand}"


def build_backup_table_name(source_table_name: str, suffix: str = "bak") -> str:
    ts = _now_bjt().strftime("%Y%m%d_%H%M%S")
    rand = uuid.uuid4().hex[:4].upper()
    return f"{source_table_name}_{suffix}_{ts}_{rand}"


def create_table_backup(
    db: Session,
    conn,
    cur,
    db_type: str,
    table_config: TableConfig,
    source_qt: str,
    trigger_type: str,
    operator_user: str,
    *,
    related_writeback_batch_no: Optional[str] = None,
    backup_version_no: Optional[str] = None,
    backup_table_name: Optional[str] = None,
    started_at=None,
    remark: Optional[str] = None,
    can_rollback: int = 1,
) -> CreatedTableBackup:
    started_at = started_at or _now_bjt()
    version_no = backup_version_no or generate_batch_no("BK")
    table_name = backup_table_name or build_backup_table_name(table_config.table_name)

    create_copy_table(cur, db_type, source_qt, table_name, table_config.schema_name)
    backup_qt = qualified_table(db_type, table_name, table_config.schema_name)
    record_count = count_rows(cur, backup_qt)
    conn.commit()

    record = TableBackupVersion(
        project_id=table_config.project_id,
        backup_version_no=version_no,
        table_config_id=table_config.id,
        datasource_id=table_config.datasource_id,
        backup_table_name=table_name,
        source_table_name=table_config.table_name,
        source_db_name=table_config.db_name,
        source_schema_name=table_config.schema_name,
        trigger_type=trigger_type,
        related_writeback_batch_no=related_writeback_batch_no,
        record_count=record_count,
        storage_status="valid",
        can_rollback=can_rollback,
        backup_started_at=started_at,
        backup_finished_at=_now_bjt(),
        operator_user=operator_user,
        remark=remark,
    )
    db.add(record)
    db.flush()

    return CreatedTableBackup(
        record=record,
        version_no=version_no,
        table_name=table_name,
        qualified_table=backup_qt,
        record_count=record_count,
    )


def prune_table_backups(
    db: Session,
    conn,
    cur,
    db_type: str,
    table_config: TableConfig,
    keep_count: Optional[int] = None,
) -> int:
    keep = table_config.backup_keep_count if keep_count is None else keep_count
    rows = (
        db.query(TableBackupVersion)
        .filter(
            TableBackupVersion.table_config_id == table_config.id,
            TableBackupVersion.storage_status == "valid",
        )
        .order_by(TableBackupVersion.id.desc())
        .all()
    )
    if len(rows) <= keep:
        return 0

    expired = 0
    for old_backup in rows[keep:]:
        try:
            old_qt = qualified_table(db_type, old_backup.backup_table_name, old_backup.source_schema_name)
            drop_qualified_table_if_exists(cur, db_type, old_qt)
            conn.commit()
        except Exception:
            pass
        old_backup.storage_status = "expired"
        old_backup.can_rollback = 0
        expired += 1
    return expired


def cleanup_unrecorded_table_backup(db: Session, conn, db_type: str, backup: Optional[CreatedTableBackup]) -> None:
    if not backup:
        return
    try:
        cur = conn.cursor()
        drop_qualified_table_if_exists(cur, db_type, backup.qualified_table)
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    try:
        db.rollback()
    except Exception:
        pass
