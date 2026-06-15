"""Create platform backup archives and manifests."""

from __future__ import annotations

import json
import os
import shutil
import zipfile

from sqlalchemy.orm import Session

from app.database import DATA_DIR
from app.models import (
    AIConfig,
    ActivationRecord,
    DatasourceConfig,
    FieldConfig,
    MappingTemplate,
    Notification,
    PluginStatus,
    SystemOperationLog,
    SystemSetting,
    TableConfig,
    TrialActivation,
    UserAccount,
    UserDatasourcePermission,
    UserPluginPermission,
)
from app.plugins.plugin_notification_push.routers import (
    NotificationChannel,
    NotificationLog,
    NotificationSubscription,
)
from app.services.platform_backup_files import (
    APP_VERSION,
    BACKUP_DIR,
    MANIFEST_SCHEMA_VERSION,
    file_size_human,
    now_bjt,
    sanitize_password,
    sha256_file,
)
from app.services.platform_backup_ai_config import serialize_ai_config
from app.services.platform_backup_notification_config import sanitize_notification_config
from app.services.platform_backup_project_config import export_project_config
from app.utils.audit import log_operation


def create_platform_backup(req: object, db: Session, current_user: object) -> dict:
    """Create a platform backup ZIP."""
    timestamp = now_bjt().strftime("%Y%m%d-%H%M%S")
    backup_name = f"data-ops-backup-{timestamp}"
    tmp_dir = os.path.join(BACKUP_DIR, f".tmp-{backup_name}")
    os.makedirs(tmp_dir, exist_ok=True)

    try:
        # 1. Export configs as JSON
        config_dir = os.path.join(tmp_dir, "config")
        os.makedirs(config_dir, exist_ok=True)

        # Datasources (password sanitised)
        datasources = db.query(DatasourceConfig).filter(DatasourceConfig.is_deleted == 0).all()
        ds_list = []
        for ds in datasources:
            ds_list.append({
                "id": ds.id,
                "project_id": ds.project_id,
                "datasource_code": ds.datasource_code,
                "datasource_name": ds.datasource_name,
                "db_type": ds.db_type,
                "host": ds.host,
                "port": ds.port,
                "database_name": ds.database_name,
                "schema_name": ds.schema_name,
                "username": ds.username,
                "password_encrypted": sanitize_password(""),
                "charset": ds.charset,
                "connect_timeout_seconds": ds.connect_timeout_seconds,
                "status": ds.status,
                "remark": ds.remark,
            })
        with open(os.path.join(config_dir, "datasources.json"), "w", encoding="utf-8") as f:
            json.dump(ds_list, f, ensure_ascii=False, indent=2, default=str)

        # Tables
        tables = db.query(TableConfig).filter(TableConfig.is_deleted == 0).all()
        tbl_list = []
        for tbl in tables:
            tbl_list.append({
                "id": tbl.id,
                "project_id": tbl.project_id,
                "table_config_code": tbl.table_config_code,
                "datasource_id": tbl.datasource_id,
                "db_name": tbl.db_name,
                "schema_name": tbl.schema_name,
                "table_name": tbl.table_name,
                "table_alias": tbl.table_alias,
                "table_comment": tbl.table_comment,
                "config_version": tbl.config_version,
                "structure_version_hash": tbl.structure_version_hash,
                "primary_key_fields": tbl.primary_key_fields,
                "unique_key_fields": tbl.unique_key_fields,
                "allow_export_current": tbl.allow_export_current,
                "allow_export_all": tbl.allow_export_all,
                "allow_import_writeback": tbl.allow_import_writeback,
                "allow_insert_rows": tbl.allow_insert_rows,
                "allow_delete_rows": tbl.allow_delete_rows,
                "template_reserved_blank_rows": tbl.template_reserved_blank_rows,
                "backup_keep_count": tbl.backup_keep_count,
                "strict_template_version": tbl.strict_template_version,
                "strict_field_order": tbl.strict_field_order,
                "status": tbl.status,
                "structure_check_status": tbl.structure_check_status,
                "last_structure_check_at": str(tbl.last_structure_check_at) if tbl.last_structure_check_at else None,
                "last_sync_at": str(tbl.last_sync_at) if tbl.last_sync_at else None,
                "remark": tbl.remark,
            })
        with open(os.path.join(config_dir, "tables.json"), "w", encoding="utf-8") as f:
            json.dump(tbl_list, f, ensure_ascii=False, indent=2, default=str)

        # Fields
        fields = db.query(FieldConfig).filter(FieldConfig.is_deleted == 0).all()
        fld_list = []
        for fld in fields:
            fld_list.append({
                "id": fld.id,
                "table_config_id": fld.table_config_id,
                "field_name": fld.field_name,
                "field_alias": fld.field_alias,
                "db_data_type": fld.db_data_type,
                "field_order_no": fld.field_order_no,
                "sample_value": fld.sample_value,
                "is_displayed": fld.is_displayed,
                "is_editable": fld.is_editable,
                "is_required": fld.is_required,
                "is_primary_key": fld.is_primary_key,
                "is_unique_key": fld.is_unique_key,
                "is_system_field": fld.is_system_field,
                "include_in_export": fld.include_in_export,
                "include_in_import": fld.include_in_import,
                "max_length": fld.max_length,
                "enum_options_json": fld.enum_options_json,
                "validation_rule_json": fld.validation_rule_json,
                "default_display_type": fld.default_display_type,
                "editable_roles": fld.editable_roles,
                "sensitivity_level": fld.sensitivity_level,
                "sensitivity_note": fld.sensitivity_note,
                "remark": fld.remark,
            })
        with open(os.path.join(config_dir, "fields.json"), "w", encoding="utf-8") as f:
            json.dump(fld_list, f, ensure_ascii=False, indent=2, default=str)

        # Users (password hash kept)
        users = db.query(UserAccount).all()
        usr_list = []
        for u in users:
            usr_list.append({
                "id": u.id,
                "username": u.username,
                "password_hash": u.password_hash,
                "role": u.role,
                "display_name": u.display_name,
                "status": u.status,
                "last_login_at": str(u.last_login_at) if u.last_login_at else None,
                "wechat_unionid": u.wechat_unionid,
            })
        with open(os.path.join(config_dir, "users.json"), "w", encoding="utf-8") as f:
            json.dump(usr_list, f, ensure_ascii=False, indent=2, default=str)

        # Settings (API keys sanitised)
        settings = db.query(SystemSetting).all()
        settings_list = []
        for s in settings:
            val = s.setting_value
            key_lower = s.setting_key.lower()
            if "key" in key_lower or "secret" in key_lower or "token" in key_lower or "password" in key_lower:
                val = "***"
            settings_list.append({
                "id": s.id,
                "setting_key": s.setting_key,
                "setting_value": val,
            })
        # Also export AI config
        ai_configs = db.query(AIConfig).all()
        ai_list = [serialize_ai_config(ac) for ac in ai_configs]
        combined_settings = {
            "system_settings": settings_list,
            "ai_config": ai_list,
        }
        with open(os.path.join(config_dir, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(combined_settings, f, ensure_ascii=False, indent=2, default=str)

        # v5.0 tables: trial_activation, activation_record, plugin_status
        trial_rows = db.query(TrialActivation).all()
        trial_list = []
        for t_row in trial_rows:
            trial_list.append({
                "id": t_row.id,
                "activation_type": t_row.activation_type,
                "activated_at": str(t_row.activated_at) if t_row.activated_at else None,
                "expires_at": str(t_row.expires_at) if t_row.expires_at else None,
                "account_id": t_row.account_id,
            })
        with open(os.path.join(config_dir, "trial_activation.json"), "w", encoding="utf-8") as f:
            json.dump(trial_list, f, ensure_ascii=False, indent=2, default=str)

        act_rows = db.query(ActivationRecord).all()
        act_list = []
        for a_row in act_rows:
            act_list.append({
                "id": a_row.id,
                "code": a_row.code,
                "product": a_row.product,
                "plugin_keys": a_row.plugin_keys,
                "expires_at": str(a_row.expires_at) if a_row.expires_at else None,
                "activated_at": str(a_row.activated_at) if a_row.activated_at else None,
                "signature": a_row.signature,
            })
        with open(os.path.join(config_dir, "activation_record.json"), "w", encoding="utf-8") as f:
            json.dump(act_list, f, ensure_ascii=False, indent=2, default=str)

        ps_rows = db.query(PluginStatus).all()
        ps_list = []
        for ps in ps_rows:
            ps_list.append({
                "id": ps.id,
                "plugin_id": ps.plugin_id,
                "enabled": ps.enabled,
                "enabled_by": ps.enabled_by,
                "enabled_at": str(ps.enabled_at) if ps.enabled_at else None,
            })
        with open(os.path.join(config_dir, "plugin_status.json"), "w", encoding="utf-8") as f:
            json.dump(ps_list, f, ensure_ascii=False, indent=2, default=str)

        # v5.1: User permission tables
        ds_perm_rows = db.query(UserDatasourcePermission).all()
        ds_perm_list = [{"id": r.id, "user_id": r.user_id, "datasource_id": r.datasource_id} for r in ds_perm_rows]
        with open(os.path.join(config_dir, "user_datasource_permissions.json"), "w", encoding="utf-8") as f:
            json.dump(ds_perm_list, f, ensure_ascii=False, indent=2, default=str)

        plugin_perm_rows = db.query(UserPluginPermission).all()
        plugin_perm_list = [{"id": r.id, "user_id": r.user_id, "plugin_name": r.plugin_name, "granted_at": str(r.granted_at) if r.granted_at else None} for r in plugin_perm_rows]
        with open(os.path.join(config_dir, "user_plugin_permissions.json"), "w", encoding="utf-8") as f:
            json.dump(plugin_perm_list, f, ensure_ascii=False, indent=2, default=str)

        # Notification push tables
        nch_rows = db.query(NotificationChannel).all()
        nch_list = []
        for ch in nch_rows:
            nch_list.append({
                "id": ch.id,
                "channel_type": ch.channel_type,
                "name": ch.name,
                "config": sanitize_notification_config(ch.config),
                "enabled": ch.enabled,
                "created_by": ch.created_by,
                "created_at": str(ch.created_at) if ch.created_at else None,
                "updated_at": str(ch.updated_at) if ch.updated_at else None,
            })
        with open(os.path.join(config_dir, "notification_channels.json"), "w", encoding="utf-8") as f:
            json.dump(nch_list, f, ensure_ascii=False, indent=2, default=str)

        nsub_rows = db.query(NotificationSubscription).all()
        nsub_list = []
        for sub in nsub_rows:
            nsub_list.append({
                "id": sub.id,
                "channel_id": sub.channel_id,
                "event_type": sub.event_type,
                "created_at": str(sub.created_at) if sub.created_at else None,
            })
        with open(os.path.join(config_dir, "notification_subscriptions.json"), "w", encoding="utf-8") as f:
            json.dump(nsub_list, f, ensure_ascii=False, indent=2, default=str)

        nlog_rows = db.query(NotificationLog).all()
        nlog_list = []
        for nl in nlog_rows:
            nlog_list.append({
                "id": nl.id,
                "channel_id": nl.channel_id,
                "channel_name": nl.channel_name,
                "channel_type": nl.channel_type,
                "event_type": nl.event_type,
                "payload": nl.payload,
                "status": nl.status,
                "error_message": nl.error_message,
                "sent_at": str(nl.sent_at) if nl.sent_at else None,
            })
        with open(os.path.join(config_dir, "notification_logs.json"), "w", encoding="utf-8") as f:
            json.dump(nlog_list, f, ensure_ascii=False, indent=2, default=str)

        # In-app notifications (v5.2)
        notif_rows = db.query(Notification).order_by(Notification.id).all()
        notif_list = []
        for n in notif_rows:
            notif_list.append({
                "id": n.id,
                "user_id": n.user_id,
                "title": n.title,
                "message": n.message,
                "type": n.type,
                "is_read": n.is_read,
                "related_url": n.related_url,
                "created_at": str(n.created_at) if n.created_at else None,
            })
        with open(os.path.join(config_dir, "notifications.json"), "w", encoding="utf-8") as f:
            json.dump(notif_list, f, ensure_ascii=False, indent=2, default=str)

        # Smart import mapping templates (v5.2)
        mt_rows = db.query(MappingTemplate).filter(MappingTemplate.is_deleted == 0).all()
        mt_list = []
        for mt in mt_rows:
            mt_list.append({
                "id": mt.id,
                "template_name": mt.template_name,
                "target_table_id": mt.target_table_id,
                "mappings_json": mt.mappings_json,
                "source_headers_json": mt.source_headers_json,
                "use_count": mt.use_count,
                "last_used_at": str(mt.last_used_at) if mt.last_used_at else None,
                "created_by": mt.created_by,
                "updated_by": mt.updated_by,
            })
        with open(os.path.join(config_dir, "mapping_templates.json"), "w", encoding="utf-8") as f:
            json.dump(mt_list, f, ensure_ascii=False, indent=2, default=str)

        # Project spaces, folders, resource bindings, and AI project memory
        project_stats = export_project_config(db, config_dir)

        # 2. Optional: logs
        if req.include_logs:
            logs_dir = os.path.join(tmp_dir, "logs")
            os.makedirs(logs_dir, exist_ok=True)
            log_entries = db.query(SystemOperationLog).order_by(SystemOperationLog.id).all()
            log_list = []
            for log in log_entries:
                log_list.append({
                    "id": log.id,
                    "operation_type": log.operation_type,
                    "operation_module": log.operation_module,
                    "target_id": log.target_id,
                    "target_code": log.target_code,
                    "target_name": log.target_name,
                    "operation_status": log.operation_status,
                    "operation_message": log.operation_message,
                    "operator_user": log.operator_user,
                    "created_at": str(log.created_at) if log.created_at else None,
                })
            with open(os.path.join(logs_dir, "audit_log.json"), "w", encoding="utf-8") as f:
                json.dump(log_list, f, ensure_ascii=False, indent=2, default=str)

        # 3. Optional: backups dir (table backup data)
        if req.include_backups:
            backups_src = os.path.join(DATA_DIR, "backups")
            if os.path.isdir(backups_src):
                shutil.copytree(backups_src, os.path.join(tmp_dir, "backups"))

        # 4. Build manifest
        manifest = {
            "version": MANIFEST_SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "created_at": now_bjt().isoformat(),
            "created_by": getattr(current_user, "username", "system"),
            "contents": {
                "platform_config": True,
                "users": True,
                "settings": True,
                "project_config": True,
                "project_memory": True,
                "logs": req.include_logs,
                "backups": req.include_backups,
            },
            "stats": {
                "datasources": len(ds_list),
                "tables": len(tbl_list),
                "fields": len(fld_list),
                "users": len(usr_list),
                "trial_activations": len(trial_list),
                "activation_records": len(act_list),
                "plugin_statuses": len(ps_list),
                "user_datasource_permissions": len(ds_perm_list),
                "user_plugin_permissions": len(plugin_perm_list),
                "notification_channels": len(nch_list),
                "notification_subscriptions": len(nsub_list),
                "notification_logs": len(nlog_list),
                "notifications": len(notif_list),
                "mapping_templates": len(mt_list),
                **project_stats,
                "log_entries": len(log_list) if req.include_logs else 0,
            },
            "security": {
                "raw_platform_db_included": False,
                "sensitive_config_values": "redacted",
                "password_hashes_included": True,
            },
            "checksums": {},
        }

        # Compute checksums for key files
        for root, dirs, files in os.walk(tmp_dir):
            for fn in files:
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, tmp_dir)
                manifest["checksums"][rel] = sha256_file(fp)

        with open(os.path.join(tmp_dir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

        # 5. ZIP it
        zip_filename = f"{backup_name}.zip"
        zip_path = os.path.join(BACKUP_DIR, zip_filename)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(tmp_dir):
                for fn in files:
                    fp = os.path.join(root, fn)
                    arcname = os.path.relpath(fp, tmp_dir)
                    zf.write(fp, arcname)

        file_size = os.path.getsize(zip_path)
        operator = getattr(current_user, "username", "system")

        log_operation(
            db,
            "平台备份",
            "创建备份",
            "success",
            target_name=zip_filename,
            message=(
                f"创建平台备份 {zip_filename}，大小 {file_size_human(file_size)}，"
                f"包含日志: {'是' if req.include_logs else '否'}，"
                f"包含表备份: {'是' if req.include_backups else '否'}"
            ),
            operator=operator,
        )
        db.commit()

        try:
            from app.plugins.plugin_notification_push.routers import send_notification
            send_notification("platform_backup", f"平台备份 {zip_filename} 创建成功，大小 {file_size_human(file_size)}")
        except Exception:
            pass

        return {
            "success": True,
            "data": {
                "filename": zip_filename,
                "download_url": f"/api/platform/backup/download/{zip_filename}",
                "file_size": file_size,
                "file_size_human": file_size_human(file_size),
                "created_at": now_bjt().isoformat(),
                "manifest": manifest,
            },
        }
    finally:
        # Clean up tmp dir
        if os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
