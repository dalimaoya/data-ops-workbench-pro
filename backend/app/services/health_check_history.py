"""History query service for datasource health checks."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import DatasourceConfig, HealthCheckResult, TableConfig


def list_health_check_history(
    db: Session,
    *,
    page: int,
    page_size: int,
    datasource_id: int | None,
    check_status: str | None,
) -> dict:
    query = db.query(HealthCheckResult)
    if datasource_id:
        query = query.filter(HealthCheckResult.datasource_id == datasource_id)
    if check_status:
        query = query.filter(HealthCheckResult.check_status == check_status)

    total = query.count()
    rows = query.order_by(HealthCheckResult.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    datasource_names = _datasource_name_map(db, rows)
    table_names = _table_name_map(db, rows)

    batches = (
        db.query(HealthCheckResult.check_batch_no)
        .distinct()
        .order_by(HealthCheckResult.check_batch_no.desc())
        .limit(10)
        .all()
    )

    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "check_batch_no": row.check_batch_no,
                "datasource_id": row.datasource_id,
                "datasource_name": datasource_names.get(row.datasource_id, ""),
                "table_config_id": row.table_config_id,
                "table_name": table_names.get(row.table_config_id, "") if row.table_config_id else None,
                "check_item": row.check_item,
                "check_status": row.check_status,
                "check_message": row.check_message,
                "response_time_ms": row.response_time_ms,
                "detail_json": row.detail_json,
                "operator_user": row.operator_user,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "recent_batches": [batch[0] for batch in batches],
    }


def _datasource_name_map(db: Session, rows) -> dict[int, str]:
    ids = {row.datasource_id for row in rows if row.datasource_id}
    if not ids:
        return {}
    return {
        row.id: row.datasource_name
        for row in db.query(DatasourceConfig).filter(DatasourceConfig.id.in_(ids)).all()
    }


def _table_name_map(db: Session, rows) -> dict[int, str]:
    ids = {row.table_config_id for row in rows if row.table_config_id}
    if not ids:
        return {}
    return {
        row.id: row.table_alias or row.table_name
        for row in db.query(TableConfig).filter(TableConfig.id.in_(ids)).all()
    }
