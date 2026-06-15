"""Platform backup restore mode implementation."""

from __future__ import annotations

import json
import os
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import (
    DatasourceConfig,
    TableConfig,
    FieldConfig,
    UserAccount,
    SystemSetting,
    AIConfig,
    Notification,
    TrialActivation,
    ActivationRecord,
    PluginStatus,
    MappingTemplate,
    UserDatasourcePermission,
    UserPluginPermission,
)
from app.plugins.plugin_notification_push.routers import (
    NotificationChannel,
    NotificationSubscription,
    NotificationLog,
)
from app.services.platform_backup_ai_config import ai_config_restore_kwargs
from app.services.platform_backup_notification_config import strip_sensitive_notification_config
from app.services.platform_backup_project_config import restore_project_config_overwrite


def _id_kwargs(row: dict) -> dict:
    row_id = row.get("id")
    return {"id": row_id} if row_id is not None else {}


def _parse_dt(value):
    if not value or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def restore_overwrite(db: Session, extract_dir: str, contents: dict):
    """Overwrite mode: clear and re-import from JSON configs."""
    config_dir = os.path.join(extract_dir, "config")
    if not os.path.isdir(config_dir):
        return

    # Import users (protect existing superadmin)
    users_file = os.path.join(config_dir, "users.json")
    if os.path.isfile(users_file):
        with open(users_file, "r", encoding="utf-8") as f:
            users_data = json.load(f)
        # Remember existing superadmins to protect their role and wechat_unionid
        existing_superadmins = {
            sa.username: sa for sa in
            db.query(UserAccount).filter(UserAccount.role == "superadmin").all()
        }
        db.query(UserAccount).delete()
        for u in users_data:
            username = u["username"]
            sa = existing_superadmins.get(username)
            db.add(UserAccount(
                **_id_kwargs(u),
                username=username,
                password_hash=u["password_hash"],
                role=sa.role if sa else u.get("role", "readonly"),
                display_name=u.get("display_name"),
                status=sa.status if sa else u.get("status", "enabled"),
                wechat_unionid=sa.wechat_unionid if sa else u.get("wechat_unionid"),
                last_login_at=_parse_dt(u.get("last_login_at")),
            ))
        # Re-add superadmins that weren't in backup
        backup_usernames = {u["username"] for u in users_data}
        for username, sa in existing_superadmins.items():
            if username not in backup_usernames:
                payload = {
                    "username": sa.username,
                    "password_hash": sa.password_hash,
                    "role": sa.role,
                    "display_name": sa.display_name,
                    "status": sa.status,
                    "wechat_unionid": sa.wechat_unionid,
                    "last_login_at": sa.last_login_at,
                }
                if sa.id not in {u.get("id") for u in users_data}:
                    payload["id"] = sa.id
                db.add(UserAccount(**payload))
        db.commit()

    # Import project spaces, folders, bindings, and project memory.
    restore_project_config_overwrite(db, config_dir)

    # Import datasources (passwords will be ***)
    ds_file = os.path.join(config_dir, "datasources.json")
    if os.path.isfile(ds_file):
        with open(ds_file, "r", encoding="utf-8") as f:
            ds_data = json.load(f)
        db.query(DatasourceConfig).delete()
        for ds in ds_data:
            db.add(DatasourceConfig(
                **_id_kwargs(ds),
                project_id=ds.get("project_id", 1),
                datasource_code=ds["datasource_code"],
                datasource_name=ds["datasource_name"],
                db_type=ds["db_type"],
                host=ds["host"],
                port=ds["port"],
                database_name=ds.get("database_name"),
                schema_name=ds.get("schema_name"),
                username=ds["username"],
                password_encrypted=ds.get("password_encrypted", "***"),
                charset=ds.get("charset", "utf8"),
                connect_timeout_seconds=ds.get("connect_timeout_seconds", 10),
                status=ds.get("status", "enabled"),
                remark=ds.get("remark"),
                created_by="restore",
                updated_by="restore",
            ))
        db.commit()

    # Import tables
    tbl_file = os.path.join(config_dir, "tables.json")
    if os.path.isfile(tbl_file):
        with open(tbl_file, "r", encoding="utf-8") as f:
            tbl_data = json.load(f)
        db.query(TableConfig).delete()
        for tbl in tbl_data:
            db.add(TableConfig(
                **_id_kwargs(tbl),
                project_id=tbl.get("project_id", 1),
                table_config_code=tbl["table_config_code"],
                datasource_id=tbl["datasource_id"],
                db_name=tbl.get("db_name"),
                schema_name=tbl.get("schema_name"),
                table_name=tbl["table_name"],
                table_alias=tbl.get("table_alias"),
                table_comment=tbl.get("table_comment"),
                config_version=tbl.get("config_version", 1),
                structure_version_hash=tbl.get("structure_version_hash"),
                primary_key_fields=tbl["primary_key_fields"],
                unique_key_fields=tbl.get("unique_key_fields"),
                allow_export_current=tbl.get("allow_export_current", 1),
                allow_export_all=tbl.get("allow_export_all", 1),
                allow_import_writeback=tbl.get("allow_import_writeback", 1),
                allow_insert_rows=tbl.get("allow_insert_rows", 0),
                allow_delete_rows=tbl.get("allow_delete_rows", 0),
                template_reserved_blank_rows=tbl.get("template_reserved_blank_rows", 200),
                backup_keep_count=tbl.get("backup_keep_count", 3),
                strict_template_version=tbl.get("strict_template_version", 1),
                strict_field_order=tbl.get("strict_field_order", 1),
                status=tbl.get("status", "enabled"),
                structure_check_status=tbl.get("structure_check_status"),
                last_structure_check_at=_parse_dt(tbl.get("last_structure_check_at")),
                last_sync_at=_parse_dt(tbl.get("last_sync_at")),
                remark=tbl.get("remark"),
                created_by="restore",
                updated_by="restore",
            ))
        db.commit()

    # Import fields
    fld_file = os.path.join(config_dir, "fields.json")
    if os.path.isfile(fld_file):
        with open(fld_file, "r", encoding="utf-8") as f:
            fld_data = json.load(f)
        db.query(FieldConfig).delete()
        for fld in fld_data:
            db.add(FieldConfig(
                **_id_kwargs(fld),
                table_config_id=fld["table_config_id"],
                field_name=fld["field_name"],
                field_alias=fld.get("field_alias"),
                db_data_type=fld["db_data_type"],
                field_order_no=fld["field_order_no"],
                is_displayed=fld.get("is_displayed", 1),
                is_editable=fld.get("is_editable", 1),
                is_required=fld.get("is_required", 0),
                is_primary_key=fld.get("is_primary_key", 0),
                is_unique_key=fld.get("is_unique_key", 0),
                is_system_field=fld.get("is_system_field", 0),
                include_in_export=fld.get("include_in_export", 1),
                include_in_import=fld.get("include_in_import", 1),
                max_length=fld.get("max_length"),
                enum_options_json=fld.get("enum_options_json"),
                validation_rule_json=fld.get("validation_rule_json"),
                default_display_type=fld.get("default_display_type", "text"),
                editable_roles=fld.get("editable_roles"),
                sensitivity_level=fld.get("sensitivity_level", "normal"),
                sensitivity_note=fld.get("sensitivity_note"),
                sample_value=fld.get("sample_value"),
                remark=fld.get("remark"),
                created_by="restore",
                updated_by="restore",
            ))
        db.commit()

    # Import settings
    settings_file = os.path.join(config_dir, "settings.json")
    if os.path.isfile(settings_file):
        with open(settings_file, "r", encoding="utf-8") as f:
            settings_data = json.load(f)
        # System settings
        sys_settings = settings_data.get("system_settings", [])
        if sys_settings:
            db.query(SystemSetting).delete()
            for s in sys_settings:
                if s["setting_value"] != "***":
                    db.add(SystemSetting(
                        **_id_kwargs(s),
                        setting_key=s["setting_key"],
                        setting_value=s["setting_value"],
                    ))
            db.commit()
        # AI config
        ai_list = settings_data.get("ai_config", [])
        if ai_list:
            db.query(AIConfig).delete()
            for ac in ai_list:
                db.add(AIConfig(**_id_kwargs(ac), **ai_config_restore_kwargs(ac)))
            db.commit()

    # v5.0: Restore trial_activation
    trial_file = os.path.join(config_dir, "trial_activation.json")
    if os.path.isfile(trial_file):
        with open(trial_file, "r", encoding="utf-8") as f:
            trial_data = json.load(f)
        db.query(TrialActivation).delete()
        for tr in trial_data:
            db.add(TrialActivation(
                **_id_kwargs(tr),
                activation_type=tr.get("activation_type", "wechat_login"),
                activated_at=_parse_dt(tr.get("activated_at")),
                expires_at=_parse_dt(tr.get("expires_at")),
                account_id=tr.get("account_id"),
            ))
        db.commit()

    # v5.0: Restore activation_record
    act_file = os.path.join(config_dir, "activation_record.json")
    if os.path.isfile(act_file):
        with open(act_file, "r", encoding="utf-8") as f:
            act_data = json.load(f)
        db.query(ActivationRecord).delete()
        for ar in act_data:
            db.add(ActivationRecord(
                **_id_kwargs(ar),
                code=ar["code"],
                product=ar["product"],
                plugin_keys=ar["plugin_keys"],
                expires_at=_parse_dt(ar.get("expires_at")),
                activated_at=_parse_dt(ar.get("activated_at")),
                signature=ar["signature"],
            ))
        db.commit()

    # v5.0: Restore plugin_status
    ps_file = os.path.join(config_dir, "plugin_status.json")
    if os.path.isfile(ps_file):
        with open(ps_file, "r", encoding="utf-8") as f:
            ps_data = json.load(f)
        db.query(PluginStatus).delete()
        for ps in ps_data:
            db.add(PluginStatus(
                **_id_kwargs(ps),
                plugin_id=ps["plugin_id"],
                enabled=ps.get("enabled", False),
                enabled_by=ps.get("enabled_by"),
                enabled_at=_parse_dt(ps.get("enabled_at")),
            ))
        db.commit()

    # v5.1: Restore user_datasource_permissions
    ds_perm_file = os.path.join(config_dir, "user_datasource_permissions.json")
    if os.path.isfile(ds_perm_file):
        with open(ds_perm_file, "r", encoding="utf-8") as f:
            ds_perm_data = json.load(f)
        db.query(UserDatasourcePermission).delete()
        for r in ds_perm_data:
            db.add(UserDatasourcePermission(
                **_id_kwargs(r),
                user_id=r["user_id"],
                datasource_id=r["datasource_id"],
            ))
        db.commit()

    # v5.1: Restore user_plugin_permissions
    plugin_perm_file = os.path.join(config_dir, "user_plugin_permissions.json")
    if os.path.isfile(plugin_perm_file):
        with open(plugin_perm_file, "r", encoding="utf-8") as f:
            plugin_perm_data = json.load(f)
        db.query(UserPluginPermission).delete()
        for r in plugin_perm_data:
            db.add(UserPluginPermission(
                **_id_kwargs(r),
                user_id=r["user_id"],
                plugin_name=r["plugin_name"],
                granted_at=_parse_dt(r.get("granted_at")),
            ))
        db.commit()

    # Restore notification_channels
    nch_file = os.path.join(config_dir, "notification_channels.json")
    if os.path.isfile(nch_file):
        with open(nch_file, "r", encoding="utf-8") as f:
            nch_data = json.load(f)
        db.query(NotificationChannel).delete()
        for ch in nch_data:
            db.add(NotificationChannel(
                **_id_kwargs(ch),
                channel_type=ch["channel_type"],
                name=ch["name"],
                config=strip_sensitive_notification_config(ch.get("config", "{}")),
                enabled=ch.get("enabled", 1),
                created_by=ch.get("created_by", "restore"),
                created_at=_parse_dt(ch.get("created_at")),
                updated_at=_parse_dt(ch.get("updated_at")),
            ))
        db.commit()

    # Restore notification_subscriptions
    nsub_file = os.path.join(config_dir, "notification_subscriptions.json")
    if os.path.isfile(nsub_file):
        with open(nsub_file, "r", encoding="utf-8") as f:
            nsub_data = json.load(f)
        db.query(NotificationSubscription).delete()
        for sub in nsub_data:
            db.add(NotificationSubscription(
                **_id_kwargs(sub),
                channel_id=sub["channel_id"],
                event_type=sub["event_type"],
                created_at=_parse_dt(sub.get("created_at")),
            ))
        db.commit()

    # Restore notification_logs
    nlog_file = os.path.join(config_dir, "notification_logs.json")
    if os.path.isfile(nlog_file):
        with open(nlog_file, "r", encoding="utf-8") as f:
            nlog_data = json.load(f)
        db.query(NotificationLog).delete()
        for nl in nlog_data:
            db.add(NotificationLog(
                **_id_kwargs(nl),
                channel_id=nl["channel_id"],
                channel_name=nl.get("channel_name"),
                channel_type=nl.get("channel_type"),
                event_type=nl["event_type"],
                payload=nl.get("payload"),
                status=nl.get("status", "pending"),
                error_message=nl.get("error_message"),
                sent_at=_parse_dt(nl.get("sent_at")),
            ))
        db.commit()

    # Restore in-app notifications (v5.2)
    notif_file = os.path.join(config_dir, "notifications.json")
    if os.path.isfile(notif_file):
        with open(notif_file, "r", encoding="utf-8") as f:
            notif_data = json.load(f)
        db.query(Notification).delete()
        for n in notif_data:
            db.add(Notification(
                **_id_kwargs(n),
                user_id=n["user_id"],
                title=n["title"],
                message=n.get("message"),
                type=n.get("type", "info"),
                is_read=n.get("is_read", 0),
                related_url=n.get("related_url"),
                created_at=_parse_dt(n.get("created_at")),
            ))
        db.commit()

    # Restore mapping templates
    mt_file = os.path.join(config_dir, "mapping_templates.json")
    if os.path.isfile(mt_file):
        with open(mt_file, "r", encoding="utf-8") as f:
            mt_data = json.load(f)
        db.query(MappingTemplate).delete()
        for mt in mt_data:
            db.add(MappingTemplate(
                **_id_kwargs(mt),
                template_name=mt["template_name"],
                target_table_id=mt["target_table_id"],
                mappings_json=mt.get("mappings_json"),
                source_headers_json=mt.get("source_headers_json"),
                use_count=mt.get("use_count", 0),
                last_used_at=_parse_dt(mt.get("last_used_at")),
                created_by=mt.get("created_by", "system"),
                updated_by=mt.get("updated_by", "system"),
            ))
        db.commit()
