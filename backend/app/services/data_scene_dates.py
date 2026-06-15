"""Shared date-rule helpers for data scene preview and restore."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Optional


def parse_date_like(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    try:
        from dateutil import parser as date_parser
        return date_parser.parse(str(value))
    except Exception:
        return None


def format_date_like(original: Any, dt_value: datetime, field_type: str, preserve_time: bool) -> Any:
    if isinstance(original, datetime):
        return dt_value if preserve_time else datetime.combine(dt_value.date(), time.min)
    if isinstance(original, date):
        return dt_value.date()
    dtype = (field_type or "").lower()
    if "date" in dtype and not any(part in dtype for part in ("time", "timestamp", "datetime")):
        return dt_value.date().isoformat()
    if preserve_time:
        return dt_value.strftime("%Y-%m-%d %H:%M:%S")
    return dt_value.date().isoformat()


def json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def calc_date_rule_value(
    original: Any,
    field_type: str,
    rule_type: str,
    offset_days: int,
    preserve_time: bool,
    baseline_dt: datetime,
    apply_dt: datetime,
) -> Optional[Any]:
    parsed = parse_date_like(original)
    if not parsed:
        return None
    if rule_type == "shift_by_apply_date":
        day_delta = (apply_dt.date() - baseline_dt.date()).days
        new_dt = parsed + timedelta(days=day_delta + int(offset_days or 0))
    elif rule_type == "set_apply_date":
        base_date = apply_dt.date() + timedelta(days=int(offset_days or 0))
        original_time = parsed.time() if preserve_time else time.min
        new_dt = datetime.combine(base_date, original_time)
    else:
        return None
    return format_date_like(original, new_dt, field_type, preserve_time)
