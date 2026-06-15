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
from app.services.platform_backup_ai_config import apply_ai_config_backup, ai_config_restore_kwargs
from app.services.platform_backup_notification_config import merge_notification_config, strip_sensitive_notification_config
from app.services.platform_backup_project_config import (
    restore_project_base_merge,
    restore_project_details_merge,
)


def _parse_dt(value):
    if not value or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def restore_merge(db: Session, extract_dir: str, contents: dict):
    """Merge mode: import without clearing, conflict resolution favours backup."""
    config_dir = os.path.join(extract_dir, "config")
    if not os.path.isdir(config_dir):
        return
    user_id_map: dict[int, int] = {}
    datasource_id_map: dict[int, int] = {}
    table_id_map: dict[int, int] = {}
    channel_id_map: dict[int, int] = {}
    project_id_map, folder_id_map, project_default_datasources = restore_project_base_merge(db, config_dir)

    # Merge users (by username, protect superadmin)
    users_file = os.path.join(config_dir, "users.json")
    if os.path.isfile(users_file):
        with open(users_file, "r", encoding="utf-8") as f:
            users_data = json.load(f)
        for u in users_data:
            old_id = u.get("id")
            existing = db.query(UserAccount).filter(UserAccount.username == u["username"]).first()
            if existing:
                existing.password_hash = u["password_hash"]
                # Don't downgrade superadmin
                if existing.role != "superadmin":
                    existing.role = u.get("role", existing.role)
                existing.display_name = u.get("display_name", existing.display_name)
                if existing.role != "superadmin":
                    existing.status = u.get("status", existing.status)
                # Don't overwrite existing wechat_unionid
                if not existing.wechat_unionid and u.get("wechat_unionid"):
                    existing.wechat_unionid = u["wechat_unionid"]
                if u.get("last_login_at"):
                    existing.last_login_at = _parse_dt(u.get("last_login_at"))
                db.flush()
                if old_id is not None:
                    user_id_map[old_id] = existing.id
            else:
                created = UserAccount(
                    username=u["username"],
                    password_hash=u["password_hash"],
                    role=u.get("role", "readonly"),
                    display_name=u.get("display_name"),
                    status=u.get("status", "enabled"),
                    wechat_unionid=u.get("wechat_unionid"),
                    last_login_at=_parse_dt(u.get("last_login_at")),
                )
                db.add(created)
                db.flush()
                if old_id is not None:
                    user_id_map[old_id] = created.id
        db.commit()

    # Merge datasources (by datasource_code)
    ds_file = os.path.join(config_dir, "datasources.json")
    if os.path.isfile(ds_file):
        with open(ds_file, "r", encoding="utf-8") as f:
            ds_data = json.load(f)
        for ds in ds_data:
            old_id = ds.get("id")
            project_id = project_id_map.get(ds.get("project_id"), ds.get("project_id"))
            existing = db.query(DatasourceConfig).filter(
                DatasourceConfig.datasource_code == ds["datasource_code"]
            ).first()
            if existing:
                if project_id is not None:
                    existing.project_id = project_id
                existing.datasource_name = ds["datasource_name"]
                existing.db_type = ds["db_type"]
                existing.host = ds["host"]
                existing.port = ds["port"]
                existing.database_name = ds.get("database_name")
                existing.schema_name = ds.get("schema_name")
                existing.username = ds["username"]
                # Don't overwrite password with ***
                existing.status = ds.get("status", "enabled")
                existing.remark = ds.get("remark")
                existing.updated_by = "restore"
                db.flush()
                if old_id is not None:
                    datasource_id_map[old_id] = existing.id
            else:
                created = DatasourceConfig(
                    project_id=project_id if project_id is not None else 1,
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
                )
                db.add(created)
                db.flush()
                if old_id is not None:
                    datasource_id_map[old_id] = created.id
        db.commit()

    # Merge tables (by table_config_code)
    tbl_file = os.path.join(config_dir, "tables.json")
    if os.path.isfile(tbl_file):
        with open(tbl_file, "r", encoding="utf-8") as f:
            tbl_data = json.load(f)
        for tbl in tbl_data:
            old_id = tbl.get("id")
            datasource_id = datasource_id_map.get(tbl.get("datasource_id"), tbl.get("datasource_id"))
            project_id = project_id_map.get(tbl.get("project_id"), tbl.get("project_id"))
            existing = db.query(TableConfig).filter(
                TableConfig.table_config_code == tbl["table_config_code"]
            ).first()
            if existing:
                tbl_to_apply = dict(tbl)
                tbl_to_apply["datasource_id"] = datasource_id
                if project_id is not None:
                    tbl_to_apply["project_id"] = project_id
                for k in [
                    "project_id", "datasource_id", "db_name", "schema_name", "table_name", "table_alias",
                    "table_comment", "config_version", "structure_version_hash",
                    "primary_key_fields", "unique_key_fields", "allow_export_current",
                    "allow_export_all", "allow_import_writeback", "allow_insert_rows",
                    "allow_delete_rows", "template_reserved_blank_rows",
                    "backup_keep_count", "strict_template_version", "strict_field_order",
                    "status", "structure_check_status", "remark",
                ]:
                    if k in tbl_to_apply:
                        setattr(existing, k, tbl_to_apply[k])
                existing.last_structure_check_at = _parse_dt(tbl.get("last_structure_check_at"))
                existing.last_sync_at = _parse_dt(tbl.get("last_sync_at"))
                existing.updated_by = "restore"
                db.flush()
                if old_id is not None:
                    table_id_map[old_id] = existing.id
            else:
                created = TableConfig(
                    project_id=project_id if project_id is not None else 1,
                    table_config_code=tbl["table_config_code"],
                    datasource_id=datasource_id,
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
                )
                db.add(created)
                db.flush()
                if old_id is not None:
                    table_id_map[old_id] = created.id
        db.commit()

    restore_project_details_merge(
        db,
        config_dir,
        project_id_map=project_id_map,
        folder_id_map=folder_id_map,
        datasource_id_map=datasource_id_map,
        table_id_map=table_id_map,
        user_id_map=user_id_map,
        project_default_datasources=project_default_datasources,
    )

    # Merge fields (by table_config_id + field_name)
    fld_file = os.path.join(config_dir, "fields.json")
    if os.path.isfile(fld_file):
        with open(fld_file, "r", encoding="utf-8") as f:
            fld_data = json.load(f)
        for fld in fld_data:
            table_config_id = table_id_map.get(fld.get("table_config_id"), fld.get("table_config_id"))
            if table_config_id is None:
                continue
            existing = db.query(FieldConfig).filter(
                FieldConfig.table_config_id == table_config_id,
                FieldConfig.field_name == fld["field_name"],
            ).first()
            if existing:
                fld_to_apply = dict(fld)
                fld_to_apply["table_config_id"] = table_config_id
                for k in [
                    "field_alias", "db_data_type", "field_order_no", "sample_value",
                    "is_displayed", "is_editable", "is_required", "is_primary_key",
                    "is_unique_key", "is_system_field", "include_in_export",
                    "include_in_import", "max_length", "enum_options_json",
                    "validation_rule_json", "default_display_type", "editable_roles",
                    "sensitivity_level", "sensitivity_note", "remark",
                ]:
                    if k in fld_to_apply:
                        setattr(existing, k, fld_to_apply[k])
                existing.updated_by = "restore"
            else:
                db.add(FieldConfig(
                    table_config_id=table_config_id,
                    field_name=fld["field_name"],
                    field_alias=fld.get("field_alias"),
                    db_data_type=fld["db_data_type"],
                    field_order_no=fld["field_order_no"],
                    sample_value=fld.get("sample_value"),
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
                    remark=fld.get("remark"),
                    created_by="restore",
                    updated_by="restore",
                ))
        db.commit()

    # Merge settings; backup values win unless the value was sanitised.
    settings_file = os.path.join(config_dir, "settings.json")
    if os.path.isfile(settings_file):
        with open(settings_file, "r", encoding="utf-8") as f:
            settings_data = json.load(f)

        for s in settings_data.get("system_settings", []):
            if s.get("setting_value") == "***":
                continue
            existing = db.query(SystemSetting).filter(
                SystemSetting.setting_key == s.get("setting_key")
            ).first()
            if existing:
                existing.setting_value = s.get("setting_value")
            else:
                db.add(SystemSetting(
                    setting_key=s.get("setting_key"),
                    setting_value=s.get("setting_value"),
                ))

        ai_list = settings_data.get("ai_config", [])
        if ai_list:
            target = db.query(AIConfig).first()
            for ac in ai_list:
                if target:
                    apply_ai_config_backup(target, ac, clear_sensitive=False)
                else:
                    target = AIConfig(**ai_config_restore_kwargs(ac))
                    db.add(target)
        db.commit()

    # v5.0: Merge trial_activation (by account_id + activation_type)
    trial_file = os.path.join(config_dir, "trial_activation.json")
    if os.path.isfile(trial_file):
        with open(trial_file, "r", encoding="utf-8") as f:
            trial_data = json.load(f)
        for tr in trial_data:
            existing = db.query(TrialActivation).filter(
                TrialActivation.account_id == tr.get("account_id"),
                TrialActivation.activation_type == tr.get("activation_type"),
            ).first()
            if not existing:
                db.add(TrialActivation(
                    activation_type=tr.get("activation_type", "wechat_login"),
                    activated_at=_parse_dt(tr.get("activated_at")),
                    expires_at=_parse_dt(tr.get("expires_at")),
                    account_id=tr.get("account_id"),
                ))
        db.commit()

    # v5.0: Merge activation_record (by code)
    act_file = os.path.join(config_dir, "activation_record.json")
    if os.path.isfile(act_file):
        with open(act_file, "r", encoding="utf-8") as f:
            act_data = json.load(f)
        for ar in act_data:
            existing = db.query(ActivationRecord).filter(
                ActivationRecord.code == ar["code"],
            ).first()
            if not existing:
                db.add(ActivationRecord(
                    code=ar["code"],
                    product=ar["product"],
                    plugin_keys=ar["plugin_keys"],
                    expires_at=_parse_dt(ar.get("expires_at")),
                    activated_at=_parse_dt(ar.get("activated_at")),
                    signature=ar["signature"],
                ))
        db.commit()

    # v5.0: Merge plugin_status (by plugin_id)
    ps_file = os.path.join(config_dir, "plugin_status.json")
    if os.path.isfile(ps_file):
        with open(ps_file, "r", encoding="utf-8") as f:
            ps_data = json.load(f)
        for ps in ps_data:
            existing = db.query(PluginStatus).filter(
                PluginStatus.plugin_id == ps["plugin_id"],
            ).first()
            if existing:
                existing.enabled = ps.get("enabled", False)
                existing.enabled_by = ps.get("enabled_by")
                existing.enabled_at = _parse_dt(ps.get("enabled_at"))
            else:
                db.add(PluginStatus(
                    plugin_id=ps["plugin_id"],
                    enabled=ps.get("enabled", False),
                    enabled_by=ps.get("enabled_by"),
                    enabled_at=_parse_dt(ps.get("enabled_at")),
                ))
        db.commit()

    # v5.1: Merge user_datasource_permissions (by user_id + datasource_id)
    ds_perm_file = os.path.join(config_dir, "user_datasource_permissions.json")
    if os.path.isfile(ds_perm_file):
        with open(ds_perm_file, "r", encoding="utf-8") as f:
            ds_perm_data = json.load(f)
        for r in ds_perm_data:
            user_id = user_id_map.get(r.get("user_id"), r.get("user_id"))
            datasource_id = datasource_id_map.get(r.get("datasource_id"), r.get("datasource_id"))
            if user_id is None or datasource_id is None:
                continue
            existing = db.query(UserDatasourcePermission).filter(
                UserDatasourcePermission.user_id == user_id,
                UserDatasourcePermission.datasource_id == datasource_id,
            ).first()
            if not existing:
                db.add(UserDatasourcePermission(user_id=user_id, datasource_id=datasource_id))
        db.commit()

    # v5.1: Merge user_plugin_permissions (by user_id + plugin_name)
    plugin_perm_file = os.path.join(config_dir, "user_plugin_permissions.json")
    if os.path.isfile(plugin_perm_file):
        with open(plugin_perm_file, "r", encoding="utf-8") as f:
            plugin_perm_data = json.load(f)
        for r in plugin_perm_data:
            user_id = user_id_map.get(r.get("user_id"), r.get("user_id"))
            if user_id is None:
                continue
            existing = db.query(UserPluginPermission).filter(
                UserPluginPermission.user_id == user_id,
                UserPluginPermission.plugin_name == r["plugin_name"],
            ).first()
            if not existing:
                db.add(UserPluginPermission(
                    user_id=user_id,
                    plugin_name=r["plugin_name"],
                    granted_at=_parse_dt(r.get("granted_at")),
                ))
        db.commit()

    # Merge notification_channels (by name + channel_type)
    nch_file = os.path.join(config_dir, "notification_channels.json")
    if os.path.isfile(nch_file):
        with open(nch_file, "r", encoding="utf-8") as f:
            nch_data = json.load(f)
        for ch in nch_data:
            old_id = ch.get("id")
            existing = db.query(NotificationChannel).filter(
                NotificationChannel.name == ch["name"],
                NotificationChannel.channel_type == ch["channel_type"],
            ).first()
            if existing:
                existing.config = merge_notification_config(existing.config, ch.get("config", existing.config))
                existing.enabled = ch.get("enabled", existing.enabled)
                db.flush()
                if old_id is not None:
                    channel_id_map[old_id] = existing.id
            else:
                created = NotificationChannel(
                    channel_type=ch["channel_type"],
                    name=ch["name"],
                    config=strip_sensitive_notification_config(ch.get("config", "{}")),
                    enabled=ch.get("enabled", 1),
                    created_by=ch.get("created_by", "restore"),
                    created_at=_parse_dt(ch.get("created_at")),
                    updated_at=_parse_dt(ch.get("updated_at")),
                )
                db.add(created)
                db.flush()
                if old_id is not None:
                    channel_id_map[old_id] = created.id
        db.commit()

    # Merge notification_subscriptions (by channel_id + event_type)
    nsub_file = os.path.join(config_dir, "notification_subscriptions.json")
    if os.path.isfile(nsub_file):
        with open(nsub_file, "r", encoding="utf-8") as f:
            nsub_data = json.load(f)
        for sub in nsub_data:
            channel_id = channel_id_map.get(sub.get("channel_id"), sub.get("channel_id"))
            if channel_id is None:
                continue
            existing = db.query(NotificationSubscription).filter(
                NotificationSubscription.channel_id == channel_id,
                NotificationSubscription.event_type == sub["event_type"],
            ).first()
            if not existing:
                db.add(NotificationSubscription(
                    channel_id=channel_id,
                    event_type=sub["event_type"],
                    created_at=_parse_dt(sub.get("created_at")),
                ))
        db.commit()

    # Merge notification_logs (append all, no dedup — logs are immutable)
    nlog_file = os.path.join(config_dir, "notification_logs.json")
    if os.path.isfile(nlog_file):
        with open(nlog_file, "r", encoding="utf-8") as f:
            nlog_data = json.load(f)
        for nl in nlog_data:
            channel_id = channel_id_map.get(nl.get("channel_id"), nl.get("channel_id"))
            if channel_id is None:
                continue
            db.add(NotificationLog(
                channel_id=channel_id,
                channel_name=nl.get("channel_name"),
                channel_type=nl.get("channel_type"),
                event_type=nl["event_type"],
                payload=nl.get("payload"),
                status=nl.get("status", "pending"),
                error_message=nl.get("error_message"),
                sent_at=_parse_dt(nl.get("sent_at")),
            ))
        db.commit()

    # Merge in-app notifications (append all, immutable)
    notif_file = os.path.join(config_dir, "notifications.json")
    if os.path.isfile(notif_file):
        with open(notif_file, "r", encoding="utf-8") as f:
            notif_data = json.load(f)
        for n in notif_data:
            user_id = user_id_map.get(n.get("user_id"), n.get("user_id"))
            if user_id is None:
                continue
            db.add(Notification(
                user_id=user_id,
                title=n["title"],
                message=n.get("message"),
                type=n.get("type", "info"),
                is_read=n.get("is_read", 0),
                related_url=n.get("related_url"),
                created_at=_parse_dt(n.get("created_at")),
            ))
        db.commit()

    # Merge mapping templates (by template_name, skip duplicates)
    mt_file = os.path.join(config_dir, "mapping_templates.json")
    if os.path.isfile(mt_file):
        with open(mt_file, "r", encoding="utf-8") as f:
            mt_data = json.load(f)
        existing_names = {m.template_name for m in db.query(MappingTemplate).filter(MappingTemplate.is_deleted == 0).all()}
        for mt in mt_data:
            target_table_id = table_id_map.get(mt.get("target_table_id"), mt.get("target_table_id"))
            if target_table_id is None:
                continue
            if mt["template_name"] not in existing_names:
                db.add(MappingTemplate(
                    template_name=mt["template_name"],
                    target_table_id=target_table_id,
                    mappings_json=mt.get("mappings_json"),
                    source_headers_json=mt.get("source_headers_json"),
                    use_count=mt.get("use_count", 0),
                    last_used_at=_parse_dt(mt.get("last_used_at")),
                    created_by=mt.get("created_by", "system"),
                    updated_by=mt.get("updated_by", "system"),
                ))
        db.commit()
