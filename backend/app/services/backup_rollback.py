"""Execute table backup rollback operations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import DatasourceConfig, TableBackupVersion, TableConfig, _now_bjt
from app.services.db_ops import count_rows, delete_all, qualified_table
from app.services.table_backup import build_backup_table_name, create_table_backup, generate_batch_no
from app.services.writeback_recording import record_writeback_activity
from app.utils.crypto import decrypt_password
from app.utils.remote_db import _connect, ssh_config_from_ds


class BackupRollbackError(RuntimeError):
    pass


@dataclass
class BackupRollbackPreview:
    backup_version_no: str
    table_name: str
    source_db_name: Optional[str]
    source_schema_name: Optional[str]
    current_record_count: int
    backup_record_count: int
    can_rollback: bool
    warnings: list[str]
    blocking_warnings: list[str]

    def to_response(self) -> dict:
        return {
            "backup_version_no": self.backup_version_no,
            "table_name": self.table_name,
            "source_db_name": self.source_db_name,
            "source_schema_name": self.source_schema_name,
            "current_record_count": self.current_record_count,
            "backup_record_count": self.backup_record_count,
            "can_rollback": self.can_rollback,
            "warnings": self.warnings,
            "blocking_warnings": self.blocking_warnings,
        }


@dataclass
class BackupRollbackResult:
    rollback_batch_no: str
    backup_version_no: str
    pre_rollback_backup_no: str
    pre_rollback_backup_table: str
    pre_rollback_record_count: int
    restored_record_count: int
    started_at: object
    finished_at: object

    def to_response(self) -> dict:
        return {
            "success": True,
            "message": t("backup.rollback_success", count=self.restored_record_count),
            "rollback_batch_no": self.rollback_batch_no,
            "backup_version_no": self.backup_version_no,
            "pre_rollback_backup_no": self.pre_rollback_backup_no,
            "pre_rollback_backup_table": self.pre_rollback_backup_table,
            "pre_rollback_record_count": self.pre_rollback_record_count,
            "restored_record_count": self.restored_record_count,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
        }


def preview_backup_rollback(
    *,
    backup_version: TableBackupVersion,
    table_config: TableConfig,
    datasource: DatasourceConfig,
) -> BackupRollbackPreview:
    conn = None
    warnings: list[str] = []
    blocking_warnings: list[str] = []
    current_count = 0
    backup_count = 0

    try:
        conn = _connect_backup_datasource(datasource, table_config, backup_version)
        cur = conn.cursor()
        schema = _effective_schema(table_config, backup_version, datasource)
        source_qt = qualified_table(datasource.db_type, table_config.table_name, schema)
        backup_qt = qualified_table(datasource.db_type, backup_version.backup_table_name, schema)

        try:
            current_count = count_rows(cur, source_qt)
        except Exception as exc:
            blocking_warnings.append(f"读取目标表行数失败: {exc}")

        try:
            backup_count = count_rows(cur, backup_qt)
        except Exception as exc:
            blocking_warnings.append(f"读取备份表行数失败: {exc}")

        if backup_version.storage_status != "valid":
            blocking_warnings.append(f"备份版本状态异常: {backup_version.storage_status}")
        if not backup_version.can_rollback:
            blocking_warnings.append("该备份版本已标记为不可回退")
        if current_count != backup_count:
            warnings.append(f"当前表 {current_count} 行，备份版本 {backup_count} 行，回退后行数会变化")

        return BackupRollbackPreview(
            backup_version_no=backup_version.backup_version_no,
            table_name=table_config.table_name,
            source_db_name=_effective_database(table_config, backup_version, datasource),
            source_schema_name=schema,
            current_record_count=current_count,
            backup_record_count=backup_count,
            can_rollback=len(blocking_warnings) == 0,
            warnings=warnings,
            blocking_warnings=blocking_warnings,
        )
    except Exception as exc:
        raise BackupRollbackError(t("backup_rollback.rollback_dry_run_failed", error=exc)) from exc
    finally:
        if conn:
            conn.close()


def execute_backup_rollback(
    db: Session,
    *,
    backup_version: TableBackupVersion,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    operator_user: str,
) -> BackupRollbackResult:
    started_at = _now_bjt()
    rollback_batch_no = generate_batch_no("RB")
    conn = None

    try:
        conn = _connect_backup_datasource(datasource, table_config, backup_version)
        cur = conn.cursor()
        schema = _effective_schema(table_config, backup_version, datasource)
        source_qt = qualified_table(datasource.db_type, table_config.table_name, schema)

        pre_backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            source_qt,
            "triggered_by_rollback",
            operator_user,
            backup_table_name=build_backup_table_name(table_config.table_name, "pre_rb"),
            related_writeback_batch_no=rollback_batch_no,
            started_at=started_at,
            remark=f"回退前自动备份，回退目标版本: {backup_version.backup_version_no}",
        )

        backup_qt = qualified_table(
            datasource.db_type,
            backup_version.backup_table_name,
            schema,
        )
        delete_all(cur, source_qt)
        cur.execute(f"INSERT INTO {source_qt} SELECT * FROM {backup_qt}")
        restored_count = count_rows(cur, source_qt)
        conn.commit()

        finished_at = _now_bjt()
        record_writeback_activity(
            db,
            table_config,
            writeback_batch_no=rollback_batch_no,
            backup_version_no=pre_backup.version_no,
            total_row_count=restored_count,
            success_row_count=restored_count,
            failed_row_count=0,
            inserted_row_count=restored_count,
            deleted_row_count=pre_backup.record_count,
            status="success",
            message=f"从备份版本 {backup_version.backup_version_no} 回退成功，恢复 {restored_count} 条记录",
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            operation_type="执行回退",
            operation_message=(
                f"回退 {rollback_batch_no}，目标版本 {backup_version.backup_version_no}，"
                f"回退前备份 {pre_backup.version_no}，恢复 {restored_count} 条，替换前 {pre_backup.record_count} 条"
            ),
            notification_title="版本回退完成",
            notification_message=f"表「{table_config.table_alias or table_config.table_name}」已回退到版本 {backup_version.backup_version_no}",
            notification_url="/log-center",
        )
        db.commit()

        return BackupRollbackResult(
            rollback_batch_no=rollback_batch_no,
            backup_version_no=backup_version.backup_version_no,
            pre_rollback_backup_no=pre_backup.version_no,
            pre_rollback_backup_table=pre_backup.table_name,
            pre_rollback_record_count=pre_backup.record_count,
            restored_record_count=restored_count,
            started_at=started_at,
            finished_at=finished_at,
        )
    except Exception as exc:
        if conn:
            conn.rollback()
        raise BackupRollbackError(t("backup.rollback_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def _effective_database(
    table_config: TableConfig,
    backup_version: TableBackupVersion,
    datasource: DatasourceConfig,
) -> Optional[str]:
    return backup_version.source_db_name or table_config.db_name or datasource.database_name or None


def _effective_schema(
    table_config: TableConfig,
    backup_version: TableBackupVersion,
    datasource: DatasourceConfig,
) -> Optional[str]:
    return backup_version.source_schema_name or table_config.schema_name or datasource.schema_name or None


def _connect_backup_datasource(
    datasource: DatasourceConfig,
    table_config: TableConfig,
    backup_version: TableBackupVersion,
):
    return _connect(
        datasource.db_type,
        datasource.host,
        datasource.port,
        datasource.username,
        decrypt_password(datasource.password_encrypted),
        _effective_database(table_config, backup_version, datasource),
        _effective_schema(table_config, backup_version, datasource),
        datasource.charset,
        datasource.connect_timeout_seconds or 10,
        ssh=ssh_config_from_ds(datasource),
    )
