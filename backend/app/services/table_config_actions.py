"""Action services for managed table configuration."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai.rules_engine import suggest_semantic_name
from app.i18n import t
from app.models import FieldConfig, TableConfig, UserAccount, _now_bjt
from app.schemas.table_config import StructureCheckResponse, TableConfigOut
from app.services.table_config_common import enrich_table_config_out, generate_table_code, get_table_datasource
from app.services.table_config_fields import auto_generate_fields, merge_remote_fields
from app.services.project_context import bind_project_resource, resolve_folder_id, resolve_project_id
from app.services.project_memory import find_project_memory_match
from app.services.maintenance_lookup import (
    MaintenanceLookupError,
    ensure_table_config_permission,
    get_table_config as get_permitted_table_config,
)
from app.utils.audit import log_operation
from app.utils.crypto import decrypt_password
from app.utils.remote_db import compute_structure_hash, fetch_sample_data, list_columns, ssh_config_from_ds


def create_managed_table(body: object, db: Session, user: UserAccount) -> TableConfigOut:
    ds = get_table_datasource(db, body.datasource_id, user)
    project_id = resolve_project_id(db, body.project_id or ds.project_id)
    folder_id = resolve_folder_id(db, project_id, getattr(body, "folder_id", None))

    existing = db.query(TableConfig).filter(
        TableConfig.datasource_id == body.datasource_id,
        TableConfig.db_name == (body.db_name or ds.database_name),
        TableConfig.table_name == body.table_name,
        TableConfig.is_deleted == 0,
    ).first()
    if existing:
        raise HTTPException(409, t("table_config.already_managed"))

    pwd = decrypt_password(ds.password_encrypted)
    use_db = body.db_name or ds.database_name
    use_schema = body.schema_name or ds.schema_name
    try:
        columns = list_columns(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=body.table_name,
            database=use_db, schema=use_schema,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        raise HTTPException(500, t("table_config.fetch_columns_failed", error=str(e)))

    structure_hash = compute_structure_hash(columns)
    table_memory_match = find_project_memory_match(
        db,
        project_id=project_id,
        folder_id=folder_id,
        memory_type="table_alias",
        key=body.table_name,
    )
    table_alias = (
        table_memory_match["value"] if table_memory_match else
        body.table_alias if (body.table_alias and body.table_alias != body.table_name) else
        body.table_comment if (
            body.table_comment
            and body.table_comment.strip()
            and body.table_comment.strip() != body.table_name
        ) else
        (suggest_semantic_name(body.table_name) or body.table_alias or body.table_name)
    )

    row = TableConfig(
        project_id=project_id,
        table_config_code=generate_table_code(db),
        datasource_id=body.datasource_id,
        db_name=use_db,
        schema_name=use_schema,
        table_name=body.table_name,
        table_alias=table_alias,
        table_comment=body.table_comment,
        config_version=1,
        structure_version_hash=structure_hash,
        primary_key_fields=body.primary_key_fields,
        unique_key_fields=body.unique_key_fields,
        allow_export_current=body.allow_export_current,
        allow_export_all=body.allow_export_all,
        allow_import_writeback=body.allow_import_writeback,
        allow_insert_rows=body.allow_insert_rows,
        allow_delete_rows=body.allow_delete_rows,
        template_reserved_blank_rows=body.template_reserved_blank_rows,
        backup_keep_count=body.backup_keep_count,
        strict_template_version=body.strict_template_version,
        strict_field_order=body.strict_field_order,
        status="enabled",
        structure_check_status="normal",
        last_structure_check_at=_now_bjt(),
        last_sync_at=_now_bjt(),
        created_by=user.username,
        updated_by=user.username,
    )
    db.add(row)
    db.flush()

    try:
        col_names, sample_rows = fetch_sample_data(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=body.table_name,
            database=use_db, schema=use_schema,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            limit=5,
            ssh=ssh_config_from_ds(ds),
        )
        sample_map = {}
        if sample_rows:
            for i, cn in enumerate(col_names):
                for sr in sample_rows:
                    if sr[i] is not None:
                        sample_map[cn] = sr[i]
                        break
        for col in columns:
            col["sample_value"] = sample_map.get(col["field_name"])
    except Exception:
        pass

    auto_generate_fields(
        db,
        row.id,
        columns,
        body.primary_key_fields,
        operator_name=user.username,
        project_id=project_id,
        folder_id=folder_id,
    )
    bind_project_resource(
        db,
        project_id=project_id,
        folder_id=folder_id,
        resource_type="table_config",
        resource_id=row.id,
        display_name=row.table_alias or row.table_name,
        operator=user.username,
    )

    log_operation(db, "纳管表配置", "创建纳管表", "success",
                  target_id=row.id, target_code=row.table_config_code,
                  target_name=row.table_name,
                  message=f"创建纳管表 {row.table_alias or row.table_name}",
                  operator=user.username,
                  project_id=project_id)

    db.commit()
    db.refresh(row)
    out = TableConfigOut.model_validate(row)
    out.datasource_name = ds.datasource_name
    out.db_type = ds.db_type
    out.field_count = len(columns)
    return out


def update_managed_table(tc_id: int, body: object, db: Session, user: UserAccount) -> TableConfigOut:
    row = db.query(TableConfig).filter(
        TableConfig.id == tc_id, TableConfig.is_deleted == 0
    ).first()
    if not row:
        raise HTTPException(404, t("table_config.not_found"))
    try:
        ensure_table_config_permission(db, row, user, action="edit")
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    updates = body.model_dump(exclude_unset=True)
    folder_provided = "folder_id" in updates
    folder_id = updates.pop("folder_id", None)
    for k, v in updates.items():
        setattr(row, k, v)
    row.project_id = resolve_project_id(db, row.project_id)
    # 归类语义:给真值→归入该目录(不存在落根);显式给 null→移出目录=未归类;
    # 没给 folder_id(只改别名等)→ 不动现有归类。
    clear_folder = folder_provided and not folder_id
    resolved_folder_id = (
        resolve_folder_id(db, row.project_id, folder_id) if (folder_provided and folder_id) else None
    )
    row.updated_by = user.username
    row.updated_at = _now_bjt()
    row.config_version = row.config_version + 1
    bind_project_resource(
        db,
        project_id=row.project_id,
        folder_id=resolved_folder_id,
        clear_folder=clear_folder,
        resource_type="table_config",
        resource_id=row.id,
        display_name=row.table_alias or row.table_name,
        operator=user.username,
    )
    log_operation(db, "纳管表配置", "编辑纳管表", "success",
                  target_id=row.id, target_code=row.table_config_code,
                  target_name=row.table_name,
                  message=f"编辑纳管表 {row.table_alias or row.table_name}",
                  operator=user.username,
                  project_id=row.project_id)
    db.commit()
    db.refresh(row)
    return enrich_table_config_out(db, row)


def delete_managed_table(tc_id: int, db: Session, user: UserAccount) -> dict:
    row = db.query(TableConfig).filter(
        TableConfig.id == tc_id, TableConfig.is_deleted == 0
    ).first()
    if not row:
        raise HTTPException(404, t("table_config.not_found"))
    try:
        ensure_table_config_permission(db, row, user, action="edit")
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    row.is_deleted = 1
    row.updated_at = _now_bjt()
    db.query(FieldConfig).filter(FieldConfig.table_config_id == tc_id).update(
        {"is_deleted": 1}, synchronize_session=False
    )
    log_operation(db, "纳管表配置", "删除纳管表", "success",
                  target_id=row.id, target_code=row.table_config_code,
                  target_name=row.table_name,
                  message=f"删除纳管表 {row.table_alias or row.table_name}",
                  operator=user.username,
                  project_id=row.project_id)
    db.commit()
    return {"detail": t("table_config.deleted")}


def check_managed_table_structure(tc_id: int, db: Session, user: UserAccount) -> StructureCheckResponse:
    try:
        row = get_permitted_table_config(db, tc_id, user, action="view")
    except MaintenanceLookupError:
        raise HTTPException(404, t("table_config.not_found"))
    ds = get_table_datasource(db, row.datasource_id, user)
    pwd = decrypt_password(ds.password_encrypted)
    try:
        columns = list_columns(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=row.table_name,
            database=row.db_name, schema=row.schema_name,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        row.structure_check_status = "error"
        row.last_structure_check_at = _now_bjt()
        db.commit()
        return StructureCheckResponse(
            status="error", message=t("table_config.remote_db_error", error=str(e)),
            current_hash=None, saved_hash=row.structure_version_hash,
        )

    current_hash = compute_structure_hash(columns)
    saved_hash = row.structure_version_hash

    if current_hash == saved_hash:
        row.structure_check_status = "normal"
        row.last_structure_check_at = _now_bjt()
        log_operation(db, "纳管表配置", "结构检测", "success",
                      target_id=row.id, target_name=row.table_name,
                      message="表结构未发生变化",
                      operator=user.username,
                      project_id=row.project_id)
        db.commit()
        return StructureCheckResponse(
            status="normal", message=t("table_config.structure_normal"),
            current_hash=current_hash, saved_hash=saved_hash,
        )

    row.structure_check_status = "changed"
    row.last_structure_check_at = _now_bjt()
    log_operation(db, "纳管表配置", "结构检测", "warning",
                  target_id=row.id, target_name=row.table_name,
                  message="表结构已发生变化",
                  operator=user.username,
                  project_id=row.project_id)
    db.commit()
    return StructureCheckResponse(
        status="changed", message=t("table_config.structure_changed"),
        current_hash=current_hash, saved_hash=saved_hash,
    )


def diff_managed_table_structure(tc_id: int, db: Session, user: UserAccount) -> dict:
    """列级结构差异(只读):实时拉远程列,与已保存字段配置 FieldConfig 按字段名比对,返回
    新增/删除/类型变更明细。check 只给 normal/changed/error 标签,这里给"改了什么"。"""
    try:
        row = get_permitted_table_config(db, tc_id, user, action="view")
    except MaintenanceLookupError:
        raise HTTPException(404, t("table_config.not_found"))
    ds = get_table_datasource(db, row.datasource_id, user)
    pwd = decrypt_password(ds.password_encrypted)
    try:
        live = list_columns(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=row.table_name,
            database=row.db_name, schema=row.schema_name,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        raise HTTPException(502, t("table_config.remote_db_error", error=str(e)))

    saved = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == tc_id, FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()
    live_by = {c.get("field_name"): c for c in live if c.get("field_name")}
    saved_by = {f.field_name: f for f in saved}

    def _norm(v) -> str:  # 同源 list_columns 格式,小写去空白即可
        return (v or "").strip().lower()

    added = [
        {"field_name": name, "db_data_type": c.get("db_data_type"),
         "is_primary_key": int(bool(c.get("is_primary_key"))), "column_comment": c.get("column_comment")}
        for name, c in live_by.items() if name not in saved_by
    ]
    removed = [
        {"field_name": f.field_name, "field_alias": f.field_alias, "db_data_type": f.db_data_type}
        for name, f in saved_by.items() if name not in live_by
    ]
    type_changed = [
        {"field_name": name, "field_alias": saved_by[name].field_alias,
         "saved_type": saved_by[name].db_data_type, "live_type": live_by[name].get("db_data_type")}
        for name in live_by
        if name in saved_by and _norm(live_by[name].get("db_data_type")) != _norm(saved_by[name].db_data_type)
    ]
    return {
        "table_config_id": row.id, "table_name": row.table_name, "table_alias": row.table_alias,
        "datasource_name": ds.datasource_name,
        "structure_check_status": row.structure_check_status,
        "last_structure_check_at": row.last_structure_check_at.isoformat() if row.last_structure_check_at else None,
        "saved_count": len(saved), "live_count": len(live_by),
        "summary": {"added": len(added), "removed": len(removed), "type_changed": len(type_changed)},
        "added": added, "removed": removed, "type_changed": type_changed,
    }


def sync_managed_table_fields(tc_id: int, db: Session, user: UserAccount) -> dict:
    row = db.query(TableConfig).filter(
        TableConfig.id == tc_id, TableConfig.is_deleted == 0
    ).first()
    if not row:
        raise HTTPException(404, t("table_config.not_found"))
    try:
        ensure_table_config_permission(db, row, user, action="edit")
    except MaintenanceLookupError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    ds = get_table_datasource(db, row.datasource_id, user)
    pwd = decrypt_password(ds.password_encrypted)
    try:
        columns = list_columns(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=row.table_name,
            database=row.db_name, schema=row.schema_name,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
        col_names, sample_rows = fetch_sample_data(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=row.table_name,
            database=row.db_name, schema=row.schema_name,
            charset=ds.charset, timeout=ds.connect_timeout_seconds or 10,
            limit=5,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        raise HTTPException(500, t("table_config.fetch_fields_failed", error=str(e)))

    sample_map = {}
    if sample_rows:
        for i, cn in enumerate(col_names):
            for sr in sample_rows:
                if sr[i] is not None:
                    sample_map[cn] = sr[i]
                    break
    for col in columns:
        col["sample_value"] = sample_map.get(col["field_name"])

    merge_remote_fields(db, tc_id, columns, row.primary_key_fields, operator_name=user.username)

    new_hash = compute_structure_hash(columns)
    row.structure_version_hash = new_hash
    row.structure_check_status = "normal"
    row.last_structure_check_at = _now_bjt()
    row.last_sync_at = _now_bjt()
    row.config_version = row.config_version + 1
    row.updated_at = _now_bjt()
    log_operation(db, "纳管表配置", "字段同步", "success",
                  target_id=row.id, target_name=row.table_name,
                  message=f"字段同步完成，{len(columns)} 个字段",
                  operator=user.username,
                  project_id=row.project_id)
    db.commit()

    return {"detail": t("table_config.fields_synced"), "field_count": len(columns), "structure_hash": new_hash}
