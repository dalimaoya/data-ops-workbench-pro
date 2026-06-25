"""Batch onboarding services for table and field configuration."""

from __future__ import annotations

import json
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.ai.ai_engine import AIEngine
from app.ai.rules_engine import suggest_semantic_name, is_system_field, is_readonly_field
from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, TableConfig, UserAccount, _now_bjt
from app.services.batch_manage_common import generate_table_config_code
from app.services.project_context import bind_project_resource, resolve_folder_id, resolve_project_id
from app.services.project_memory import (
    build_project_memory_context,
    find_project_memory_match,
    project_memory_to_recommendation,
)
from app.utils.audit import log_operation
from app.utils.crypto import decrypt_password
from app.utils.remote_db import compute_structure_hash, fetch_sample_data, list_columns, ssh_config_from_ds

_NUMERIC_TYPE_PATTERNS = re.compile(
    r"(int|integer|bigint|smallint|tinyint|mediumint|serial|float|double|decimal|numeric|real|number)",
    re.IGNORECASE,
)
_AUTO_INC_PATTERNS = re.compile(
    r"(auto_increment|serial|nextval|identity)", re.IGNORECASE,
)
_SYSTEM_KEYWORDS = {
    "created_at", "updated_at", "created_by", "updated_by", "is_deleted",
    "create_time", "update_time", "create_by", "update_by",
    "gmt_create", "gmt_modified",
}


def _is_numeric_type(db_data_type: str) -> bool:
    return bool(_NUMERIC_TYPE_PATTERNS.search(db_data_type))


def _is_auto_increment(db_data_type: str, column_default: Optional[str] = None) -> bool:
    if _AUTO_INC_PATTERNS.search(db_data_type):
        return True
    if column_default and _AUTO_INC_PATTERNS.search(column_default):
        return True
    return False


def _analyze_column_values(col_idx: int, rows: list, is_numeric: bool):
    """Analyze sampled values for a single column."""
    values = []
    for row in rows:
        v = row[col_idx]
        if v is not None:
            values.append(v)

    result = {"total": len(rows), "non_null": len(values)}
    if not values:
        return result

    if is_numeric:
        nums = []
        for v in values:
            try:
                nums.append(float(v))
            except (ValueError, TypeError):
                pass
        if nums:
            result["min"] = min(nums)
            result["max"] = max(nums)
            result["avg"] = round(sum(nums) / len(nums), 2)
    else:
        str_values = [str(v) for v in values]
        unique = list(dict.fromkeys(str_values))
        result["unique_count"] = len(unique)
        if len(unique) <= 20:
            freq = {}
            for sv in str_values:
                freq[sv] = freq.get(sv, 0) + 1
            sorted_vals = sorted(unique, key=lambda x: freq[x], reverse=True)
            result["enum_candidates"] = sorted_vals

    return result


def _build_llm_prompt(
    uncovered_fields: list,
    sample_info: dict,
    table_name: str,
    memory_context: str = "",
) -> str:
    """Build a prompt for LLM to enhance field semantic names."""
    prompt = f"""你是一个数据库字段语义分析助手。请根据表名「{table_name}」、字段名、数据类型和样本数据，为以下字段推荐中文语义名和表的中文别名。

要求：
1. 返回严格的 JSON 对象格式
2. 包含 table_display_name（表的中文别名）和 fields 数组
3. fields 中每个元素包含 field_name, display_name, reason
4. display_name 是简洁的中文名称（2-6个字）
5. reason 是推荐理由（一句话）
6. 如果项目记忆中有明确匹配，以项目记忆优先；不要覆盖人工确认的项目记忆

字段列表：
"""
    for f in uncovered_fields:
        info = sample_info.get(f["field_name"], {})
        sample_vals = ""
        if "enum_candidates" in info:
            sample_vals = f"，样本值: {info['enum_candidates'][:5]}"
        elif "min" in info:
            sample_vals = f"，范围: {info['min']}-{info['max']}"
        prompt += f"- {f['field_name']} (类型: {f['db_data_type']}{sample_vals})\n"

    if memory_context:
        prompt += f"\n项目记忆参考：\n{memory_context}\n"

    prompt += "\n请返回 JSON 对象 {\"table_display_name\": \"...\", \"fields\": [...]}，不要输出其他内容："
    return prompt


async def process_single_table(
    ds: DatasourceConfig,
    table_name: str,
    sample_count: int,
    db: Session,
    auto_ai: bool,
    managed_tables: set,
    override_db: Optional[str] = None,
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
):
    """Process a single table: fetch columns, sample data, AI suggest."""
    pwd = decrypt_password(ds.password_encrypted)
    use_db = override_db or ds.database_name
    use_schema = ds.schema_name
    resolved_project_id = project_id or ds.project_id

    is_managed = table_name in managed_tables

    try:
        columns = list_columns(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=table_name,
            database=use_db, schema=use_schema,
            charset=ds.charset or "utf8",
            timeout=ds.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception as e:
        return {
            "table_name": table_name,
            "status": "error",
            "error": t("batch_manage.fetch_fields_failed", error=str(e)[:200]),
            "is_managed": is_managed,
            "fields": [],
            "ai_suggestions": {},
        }

    pk_fields = []
    for col in columns:
        if col.get("is_primary_key"):
            pk_fields.append(col["field_name"])
    if not pk_fields and columns:
        for col in columns:
            if col["field_name"].lower() == "id":
                pk_fields = [col["field_name"]]
                break
        if not pk_fields:
            pk_fields = [columns[0]["field_name"]]

    sample_rows = []
    col_names = []
    try:
        col_names, sample_rows = fetch_sample_data(
            db_type=ds.db_type, host=ds.host, port=ds.port,
            user=ds.username, password=pwd,
            table_name=table_name,
            database=use_db, schema=use_schema,
            charset=ds.charset or "utf8",
            timeout=ds.connect_timeout_seconds or 10,
            limit=sample_count,
            ssh=ssh_config_from_ds(ds),
        )
    except Exception:
        pass

    col_index = {c: i for i, c in enumerate(col_names)} if col_names else {}

    fields = []
    ai_suggestions = {}
    uncovered_fields = []
    memory_used = False

    table_memory_match = None
    if auto_ai:
        table_memory_match = find_project_memory_match(
            db,
            project_id=resolved_project_id,
            folder_id=folder_id,
            memory_type="table_alias",
            key=table_name,
        )
        if table_memory_match:
            memory_used = True

    for col in columns:
        fname = col["field_name"]
        ftype = col["db_data_type"]
        is_pk = fname in pk_fields or col.get("is_primary_key", False)
        is_sys = fname.lower() in _SYSTEM_KEYWORDS
        is_numeric = _is_numeric_type(ftype)
        auto_inc = _is_auto_increment(ftype)
        is_ro = is_readonly_field(fname) if auto_ai else False

        sample_val = None
        if col_index.get(fname) is not None and sample_rows:
            idx = col_index[fname]
            for sr in sample_rows:
                if sr[idx] is not None:
                    sample_val = str(sr[idx])
                    break

        field_info = {
            "field_name": fname,
            "db_data_type": ftype,
            "field_order_no": col.get("ordinal_position", 0),
            "is_primary_key": 1 if is_pk else 0,
            "is_editable": 0 if (is_pk or is_sys or auto_inc) else 1,
            "is_required": 1 if is_pk else 0,
            "is_system_field": 1 if is_sys else 0,
            "is_displayed": 1,
            "include_in_export": 0 if is_sys else 1,
            "include_in_import": 0 if (is_pk or is_sys) else 1,
            "sample_value": sample_val,
        }
        fields.append(field_info)

        if auto_ai:
            recs = []
            memory_match = find_project_memory_match(
                db,
                project_id=resolved_project_id,
                folder_id=folder_id,
                memory_type="field_alias",
                key=fname,
            )
            if memory_match:
                recs.append(project_memory_to_recommendation(memory_match))
                memory_used = True
            else:
                semantic = suggest_semantic_name(fname)
                if semantic:
                    recs.append({
                        "property": "display_name",
                        "value": semantic,
                        "reason": f"字段名'{fname}'的常用中文释义",
                        "confidence": 0.95,
                    })
                else:
                    uncovered_fields.append({"field_name": fname, "db_data_type": ftype})

            if is_pk or auto_inc or is_ro:
                reason_parts = []
                if is_pk:
                    reason_parts.append("主键字段")
                if auto_inc:
                    reason_parts.append("自增字段")
                if is_ro and not is_pk:
                    reason_parts.append("系统时间/审计字段")
                recs.append({
                    "property": "is_readonly",
                    "value": True,
                    "reason": "、".join(reason_parts) + "不应由用户编辑",
                    "confidence": 0.98 if is_pk else 0.92,
                })

            if is_system_field(fname):
                recs.append({
                    "property": "is_system_field",
                    "value": True,
                    "reason": f"字段名'{fname}'匹配系统字段模式",
                    "confidence": 0.95,
                })

            if not is_numeric and col_index.get(fname) is not None:
                analysis = _analyze_column_values(col_index[fname], sample_rows, False)
                if "enum_candidates" in analysis:
                    candidates = analysis["enum_candidates"]
                    unique_count = analysis.get("unique_count", len(candidates))
                    recs.append({
                        "property": "enum_values",
                        "value": candidates,
                        "reason": f"采样{len(sample_rows)}条数据中发现{unique_count}个唯一值",
                        "confidence": 0.85 if unique_count <= 10 else 0.70,
                    })

            if recs:
                ai_suggestions[fname] = recs

    table_display_name = table_memory_match["value"] if table_memory_match else None
    engine_parts = ["builtin_rules"]
    if memory_used:
        engine_parts.append("project_memory")

    if auto_ai:
        engine = AIEngine(db)
        if engine.engine_mode == "cloud" and engine.is_feature_enabled("field_suggest"):
            client = engine.get_llm_client()
            if client:
                try:
                    sample_info = {}
                    for f in uncovered_fields:
                        idx = col_index.get(f["field_name"])
                        if idx is not None:
                            is_num = _is_numeric_type(f["db_data_type"])
                            sample_info[f["field_name"]] = _analyze_column_values(idx, sample_rows, is_num)

                    all_fields_for_prompt = uncovered_fields if uncovered_fields else [
                        {"field_name": col["field_name"], "db_data_type": col["db_data_type"]}
                        for col in columns[:10]
                    ]
                    memory_context = build_project_memory_context(
                        db,
                        project_id=resolved_project_id,
                        folder_id=folder_id,
                        memory_types=["business_term", "table_alias", "field_alias", "enum_dict", "import_mapping"],
                        limit=80,
                    ).get("context_text", "")
                    prompt = _build_llm_prompt(all_fields_for_prompt, sample_info, table_name, memory_context)
                    resp = await client.chat([
                        {"role": "system", "content": "你是数据库字段语义分析助手。只返回JSON，不要其他文字。"},
                        {"role": "user", "content": prompt},
                    ])
                    content = resp.get("content", "").strip()

                    json_match = re.search(r'\{.*\}', content, re.DOTALL)
                    if json_match:
                        llm_result = json.loads(json_match.group())
                        if not table_display_name:
                            table_display_name = llm_result.get("table_display_name")
                        llm_fields = llm_result.get("fields", [])
                        for item in llm_fields:
                            fname = item.get("field_name", "")
                            display_name = item.get("display_name", "")
                            reason = item.get("reason", "AI语义推断")
                            if not fname or not display_name:
                                continue
                            rec = {
                                "property": "display_name",
                                "value": display_name,
                                "reason": f"AI推荐：{reason}",
                                "confidence": 0.80,
                            }
                            if fname in ai_suggestions:
                                has_dn = any(r["property"] == "display_name" for r in ai_suggestions[fname])
                                if not has_dn:
                                    ai_suggestions[fname].insert(0, rec)
                            else:
                                ai_suggestions[fname] = [rec]
                        engine_parts.append("llm")
                except Exception:
                    pass

    if not table_display_name:
        table_display_name = table_name

    return {
        "table_name": table_name,
        "status": "success",
        "is_managed": is_managed,
        "table_display_name": table_display_name,
        "primary_key": ",".join(pk_fields),
        "fields": fields,
        "ai_suggestions": ai_suggestions,
        "engine": "+".join(dict.fromkeys(engine_parts)),
        "field_count": len(fields),
        "sample_count": len(sample_rows),
    }


def confirm_batch_tables(
    body: object,
    db: Session,
    user: UserAccount,
    ds: DatasourceConfig,
) -> dict:
    """Batch save table configs and field configs."""
    pwd = decrypt_password(ds.password_encrypted)
    use_db = body.db_name or ds.database_name
    use_schema = ds.schema_name
    project_id = resolve_project_id(db, getattr(body, "project_id", None) or ds.project_id)
    folder_id = resolve_folder_id(db, project_id, getattr(body, "folder_id", None))

    created_tables = []
    errors = []

    for table_item in body.tables:
        try:
            existing = db.query(TableConfig).filter(
                TableConfig.datasource_id == body.datasource_id,
                TableConfig.db_name == use_db,
                TableConfig.table_name == table_item.table_name,
                TableConfig.is_deleted == 0,
            ).first()
            if existing:
                errors.append({"table_name": table_item.table_name, "error": t("batch_manage.already_managed")})
                continue

            try:
                columns = list_columns(
                    db_type=ds.db_type, host=ds.host, port=ds.port,
                    user=ds.username, password=pwd,
                    table_name=table_item.table_name,
                    database=use_db, schema=use_schema,
                    charset=ds.charset or "utf8",
                    timeout=ds.connect_timeout_seconds or 10,
                    ssh=ssh_config_from_ds(ds),
                )
                structure_hash = compute_structure_hash(columns)
            except Exception:
                structure_hash = None

            tc = TableConfig(
                project_id=project_id,
                table_config_code=generate_table_config_code(db),
                datasource_id=body.datasource_id,
                db_name=use_db,
                schema_name=use_schema,
                table_name=table_item.table_name,
                table_alias=table_item.display_name or table_item.table_name,
                config_version=1,
                structure_version_hash=structure_hash,
                primary_key_fields=table_item.primary_key,
                status="enabled",
                structure_check_status="normal",
                last_structure_check_at=_now_bjt(),
                last_sync_at=_now_bjt(),
                created_by=user.username,
                updated_by=user.username,
            )
            db.add(tc)
            db.flush()
            bind_project_resource(
                db,
                project_id=project_id,
                folder_id=folder_id,
                resource_type="table_config",
                resource_id=tc.id,
                display_name=tc.table_alias or tc.table_name,
                operator=user.username,
            )

            for fi in table_item.fields:
                fc = FieldConfig(
                    table_config_id=tc.id,
                    field_name=fi.field_name,
                    field_alias=fi.field_alias or fi.field_name,
                    db_data_type=fi.db_data_type,
                    field_order_no=fi.field_order_no,
                    sample_value=fi.sample_value,
                    is_displayed=fi.is_displayed,
                    is_editable=fi.is_editable,
                    is_required=fi.is_required,
                    is_primary_key=fi.is_primary_key,
                    is_unique_key=0,
                    is_system_field=fi.is_system_field,
                    include_in_export=fi.include_in_export,
                    include_in_import=fi.include_in_import,
                    enum_options_json=fi.enum_options_json,
                    editable_roles=fi.editable_roles,
                    remark=fi.remark,
                    created_by=user.username,
                    updated_by=user.username,
                )
                db.add(fc)

            log_operation(
                db, "纳管表配置", "多表纳管", "success",
                target_id=tc.id, target_code=tc.table_config_code,
                target_name=tc.table_name,
                message=f"多表纳管保存 {tc.table_alias or tc.table_name}",
                operator=user.username,
                project_id=project_id,
            )

            created_tables.append({
                "table_name": table_item.table_name,
                "table_config_id": tc.id,
                "display_name": tc.table_alias,
                "field_count": len(table_item.fields),
            })
        except Exception as e:
            errors.append({"table_name": table_item.table_name, "error": str(e)[:200]})

    db.commit()

    return {
        "success": True,
        "data": {
            "created": len(created_tables),
            "failed": len(errors),
            "tables": created_tables,
            "errors": errors,
        },
    }
