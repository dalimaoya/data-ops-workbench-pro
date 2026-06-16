"""Shared WHERE-clause builders for managed table browsing and exports."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from app.services.db_ops import cast_to_text, placeholder, quote_col
from app.utils.sql_security import check_sql_injection
from app.i18n import t


@dataclass
class FilterClause:
    where_sql: str = ""
    params: list[Any] = field(default_factory=list)


_STRUCTURED_OPS = {
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "like",
    "not_like",
    "is_null",
    "is_not_null",
    "in",
    "not_in",
    "between",
}


def _field_map(fields: Iterable[Any]) -> dict[str, Any]:
    return {field.field_name: field for field in fields}


def _has_unsafe_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, list):
        return any(_has_unsafe_value(item) for item in value)
    return check_sql_injection(str(value))


def _is_date_or_number(field_cfg: Any) -> tuple[bool, bool]:
    dtype = (getattr(field_cfg, "db_data_type", "") or "").lower()
    is_date = any(part in dtype for part in ("date", "time", "timestamp"))
    is_numeric = any(part in dtype for part in ("int", "decimal", "numeric", "float", "double", "real", "bigint", "smallint"))
    return is_date, is_numeric


def build_table_filter_clause(
    db_type: str,
    fields: Iterable[Any],
    *,
    keyword: Optional[str] = None,
    field_filters: Optional[str] = None,
    structured_filters: Optional[str] = None,
) -> FilterClause:
    fields = list(fields)
    fields_by_name = _field_map(fields)
    ph = placeholder(db_type)
    where_parts: list[str] = []
    params: list[Any] = []

    if keyword:
        if check_sql_injection(keyword):
            raise ValueError(t("data_filter.keyword_unsafe_chars"))
        kw_parts = [
            f"{cast_to_text(db_type, quote_col(db_type, field.field_name))} LIKE {ph}"
            for field in fields
        ]
        params.extend([f"%{keyword}%"] * len(kw_parts))
        if kw_parts:
            where_parts.append(f"({' OR '.join(kw_parts)})")

    if field_filters:
        try:
            parsed_filters = json.loads(field_filters)
            for field_name, value in parsed_filters.items():
                if not value or field_name not in fields_by_name:
                    continue
                if _has_unsafe_value(value):
                    raise ValueError(t("data_filter.filter_value_unsafe_chars", field_name=field_name))
                where_parts.append(f"{cast_to_text(db_type, quote_col(db_type, field_name))} LIKE {ph}")
                params.append(f"%{value}%")
        except (json.JSONDecodeError, TypeError, AttributeError):
            pass

    if structured_filters:
        try:
            parsed_structured = json.loads(structured_filters)
            for item in parsed_structured:
                field_name = item.get("field", "")
                op = item.get("operator", "")
                value = item.get("value")
                field_cfg = fields_by_name.get(field_name)
                if not field_cfg or op not in _STRUCTURED_OPS or _has_unsafe_value(value):
                    continue

                col_expr = quote_col(db_type, field_name)
                is_date, is_numeric = _is_date_or_number(field_cfg)
                text_expr = cast_to_text(db_type, col_expr)

                if op == "eq":
                    where_parts.append(f"{col_expr if is_numeric or is_date else text_expr} = {ph}")
                    params.append(str(value))
                elif op == "neq":
                    where_parts.append(f"{col_expr if is_numeric or is_date else text_expr} != {ph}")
                    params.append(str(value))
                elif op == "gt":
                    where_parts.append(f"{col_expr} > {ph}")
                    params.append(str(value))
                elif op == "gte":
                    where_parts.append(f"{col_expr} >= {ph}")
                    params.append(str(value))
                elif op == "lt":
                    where_parts.append(f"{col_expr} < {ph}")
                    params.append(str(value))
                elif op == "lte":
                    where_parts.append(f"{col_expr} <= {ph}")
                    params.append(str(value))
                elif op == "like":
                    where_parts.append(f"{text_expr} LIKE {ph}")
                    params.append(f"%{value}%")
                elif op == "not_like":
                    where_parts.append(f"{text_expr} NOT LIKE {ph}")
                    params.append(f"%{value}%")
                elif op == "is_null":
                    where_parts.append(f"{col_expr} IS NULL")
                elif op == "is_not_null":
                    where_parts.append(f"{col_expr} IS NOT NULL")
                elif op == "in" and isinstance(value, list) and value:
                    where_parts.append(f"{text_expr} IN ({', '.join([ph] * len(value))})")
                    params.extend([str(item) for item in value])
                elif op == "not_in" and isinstance(value, list) and value:
                    where_parts.append(f"{text_expr} NOT IN ({', '.join([ph] * len(value))})")
                    params.extend([str(item) for item in value])
                elif op == "between" and isinstance(value, list) and len(value) == 2:
                    where_parts.append(f"{col_expr} BETWEEN {ph} AND {ph}")
                    params.extend([str(value[0]), str(value[1])])
        except (json.JSONDecodeError, TypeError, AttributeError):
            pass

    return FilterClause(
        where_sql=(" WHERE " + " AND ".join(where_parts)) if where_parts else "",
        params=params,
    )
