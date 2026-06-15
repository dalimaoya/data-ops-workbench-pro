"""Rule-based checks for AI-assisted data validation."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List, Optional

from app.models import FieldConfig

def _get_percentile_bounds(values: List[float], range_key: str) -> tuple:
    """Return (lower, upper) percentile bounds."""
    if not values:
        return (0, 0)
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    ranges = {
        "p1_p99": (1, 99),
        "p5_p95": (5, 95),
        "p10_p90": (10, 90),
    }
    low_pct, high_pct = ranges.get(range_key, (5, 95))

    def _percentile(pct):
        k = (n - 1) * pct / 100.0
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return sorted_vals[int(k)]
        d0 = sorted_vals[int(f)] * (c - k)
        d1 = sorted_vals[int(c)] * (k - f)
        return d0 + d1

    return (_percentile(low_pct), _percentile(high_pct))


def _is_numeric_column(db_data_type: str) -> bool:
    return bool(re.search(
        r"(int|integer|bigint|smallint|tinyint|float|double|decimal|numeric|real|number)",
        db_data_type, re.IGNORECASE
    ))


def _is_date_column(db_data_type: str) -> bool:
    return bool(re.search(r"(date|time|timestamp)", db_data_type, re.IGNORECASE))


def _try_float(val) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(str(val).strip())
    except (ValueError, TypeError):
        return None


# ── Phone / date regex patterns ──

PHONE_PATTERNS = [
    (re.compile(r'^1[3-9]\d{9}$'), "11位手机号"),
    (re.compile(r'^0\d{2,3}-?\d{7,8}$'), "固定电话"),
    (re.compile(r'^\+?\d{1,4}-?\d{6,11}$'), "国际号码"),
]

DATE_PATTERNS = [
    (re.compile(r'^\d{4}-\d{2}-\d{2}$'), "YYYY-MM-DD"),
    (re.compile(r'^\d{4}/\d{1,2}/\d{1,2}$'), "YYYY/M/D"),
    (re.compile(r'^\d{4}\.\d{1,2}\.\d{1,2}$'), "YYYY.M.D"),
    (re.compile(r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}$'), "YYYY-MM-DD HH:MM:SS"),
    (re.compile(r'^\d{4}/\d{1,2}/\d{1,2}\s+\d{2}:\d{2}:\d{2}$'), "YYYY/M/D HH:MM:SS"),
    (re.compile(r'^\d{8}$'), "YYYYMMDD"),
]

# Cross-field date pairs
DATE_PAIR_PATTERNS = [
    (r"start_(?:date|time)", r"end_(?:date|time)"),
    (r"begin_(?:date|time)", r"end_(?:date|time)"),
    (r"from_(?:date|time)", r"to_(?:date|time)"),
    (r"(?:create|created)_(?:at|time|date)", r"(?:update|updated|modify|modified)_(?:at|time|date)"),
]

# Cross-field min/max pairs
MINMAX_PAIR_PATTERNS = [
    (r"min_(\w+)", r"max_(\w+)"),
    (r"(\w+)_min", r"(\w+)_max"),
    (r"low_(\w+)", r"high_(\w+)"),
    (r"(\w+)_low", r"(\w+)_high"),
]


def _detect_phone_format(value: str) -> Optional[str]:
    """Detect phone number format."""
    for pat, name in PHONE_PATTERNS:
        if pat.match(value.strip()):
            return name
    return None


def _detect_date_format(value: str) -> Optional[str]:
    """Detect date string format."""
    for pat, name in DATE_PATTERNS:
        if pat.match(value.strip()):
            return name
    return None



def run_outlier_checks(import_data: List[Dict], historical_data: List[Dict],
                       fields: List[FieldConfig], config: dict,
                       skip_fields: set) -> List[dict]:
    """Detect outlier values in import data based on historical statistics."""
    warnings = []
    range_key = config.get("outlier_range", "p5_p95")

    stddev_factor = config.get("outlier_stddev_factor", 3)

    for field in fields:
        fname = field.field_name
        if fname in skip_fields or field.is_primary_key:
            continue  # Skip primary keys from outlier detection (they're expected to grow)

        is_numeric = _is_numeric_column(field.db_data_type)

        if is_numeric:
            # Numeric outlier: P-range based + stddev based
            hist_nums = [_try_float(r.get(fname)) for r in historical_data]
            hist_nums = [v for v in hist_nums if v is not None]
            if len(hist_nums) < 5:
                continue

            lower, upper = _get_percentile_bounds(hist_nums, range_key)

            # Also compute mean/stddev for 3-sigma detection
            avg = sum(hist_nums) / len(hist_nums)
            variance = sum((x - avg) ** 2 for x in hist_nums) / len(hist_nums)
            stddev = variance ** 0.5
            sigma_lower = avg - stddev_factor * stddev
            sigma_upper = avg + stddev_factor * stddev

            flagged_rows = set()  # avoid duplicate warnings for same cell

            for i, row in enumerate(import_data):
                val = _try_float(row.get(fname))
                if val is None:
                    continue
                row_num = row.get("_row_num", i + 2)

                # Percentile range check
                if val < lower or val > upper:
                    range_label = range_key.replace("p", "P").replace("_", "-")
                    warnings.append({
                        "row": row_num,
                        "column": field.field_alias or fname,
                        "field_name": fname,
                        "value": str(row.get(fname, "")),
                        "check_type": "outlier",
                        "message": f"数值偏离正常范围（{range_label}: {lower:.2f} ~ {upper:.2f}）",
                        "detail": f"历史数据{range_label}范围为 {lower:.2f} ~ {upper:.2f}，当前值 {val}",
                        "severity": "warning",
                        "historical_pattern": f"{lower:.2f}~{upper:.2f}",
                    })
                    flagged_rows.add(row_num)

                # 3-sigma stddev check (only if not already flagged by percentile)
                if row_num not in flagged_rows and stddev > 0:
                    if val < sigma_lower or val > sigma_upper:
                        deviation = abs(val - avg) / stddev
                        warnings.append({
                            "row": row_num,
                            "column": field.field_alias or fname,
                            "field_name": fname,
                            "value": str(row.get(fname, "")),
                            "check_type": "outlier",
                            "message": f"数值偏离 {deviation:.1f} 倍标准差（均值 {avg:.2f}，标准差 {stddev:.2f}）",
                            "detail": f"历史均值 {avg:.2f}，标准差 {stddev:.2f}，当前值 {val} 偏离 {deviation:.1f}σ",
                            "severity": "warning" if deviation < stddev_factor * 2 else "error",
                            "historical_pattern": f"μ={avg:.2f}, σ={stddev:.2f}",
                        })
        else:
            # Text length outlier
            hist_lens = []
            for r in historical_data:
                v = r.get(fname)
                if v is not None:
                    hist_lens.append(len(v))
            if len(hist_lens) < 5:
                continue

            avg_len = sum(hist_lens) / len(hist_lens)
            std_len = (sum((l - avg_len) ** 2 for l in hist_lens) / len(hist_lens)) ** 0.5
            if std_len < 1:
                std_len = 1

            for i, row in enumerate(import_data):
                v = row.get(fname)
                if v is None:
                    continue
                cur_len = len(v)
                # Flag if length is beyond 3 standard deviations
                if avg_len > 0 and abs(cur_len - avg_len) > 3 * std_len and abs(cur_len - avg_len) > 10:
                    direction = "远超" if cur_len > avg_len else "远短于"
                    warnings.append({
                        "row": row.get("_row_num", i + 2),
                        "column": field.field_alias or fname,
                        "field_name": fname,
                        "value": v[:50] + ("..." if len(v) > 50 else ""),
                        "check_type": "outlier",
                        "message": f"文本长度{direction}历史平均（平均 {avg_len:.0f} 字符，当前 {cur_len} 字符）",
                        "detail": f"历史平均长度 {avg_len:.0f}±{std_len:.0f}，当前长度 {cur_len}",
                        "severity": "warning",
                    })

    return warnings


def run_format_checks(import_data: List[Dict], historical_data: List[Dict],
                      fields: List[FieldConfig], skip_fields: set) -> List[dict]:
    """Detect format inconsistencies."""
    warnings = []

    for field in fields:
        fname = field.field_name
        if fname in skip_fields:
            continue

        # Determine if field looks like phone/date/code
        fname_lower = fname.lower()
        is_phone = any(kw in fname_lower for kw in ("phone", "mobile", "tel", "手机", "电话"))
        is_date_text = any(kw in fname_lower for kw in ("date", "time", "日期", "时间"))
        is_code = any(kw in fname_lower for kw in ("code", "no", "编码", "编号", "number"))

        if is_phone:
            # Detect dominant phone format in history
            hist_formats = Counter()
            for r in historical_data:
                v = r.get(fname)
                if v:
                    fmt = _detect_phone_format(v)
                    if fmt:
                        hist_formats[fmt] += 1

            if hist_formats:
                dominant_fmt = hist_formats.most_common(1)[0][0]
                dominant_pct = hist_formats.most_common(1)[0][1] / sum(hist_formats.values())

                if dominant_pct > 0.8:  # 80%+ same format
                    for i, row in enumerate(import_data):
                        v = row.get(fname)
                        if not v:
                            continue
                        cur_fmt = _detect_phone_format(v)
                        if cur_fmt and cur_fmt != dominant_fmt:
                            warnings.append({
                                "row": row.get("_row_num", i + 2),
                                "column": field.field_alias or fname,
                                "value": v,
                                "field_name": fname,
                                "check_type": "format",
                                "message": f"格式与历史数据不一致（历史主流: {dominant_fmt}，当前: {cur_fmt}）",
                                "detail": f"历史数据中 {dominant_pct*100:.0f}% 为{dominant_fmt}格式",
                                "severity": "warning",
                                "historical_pattern": dominant_fmt,
                            })

        if is_date_text and not _is_date_column(field.db_data_type):
            # Date text format consistency
            hist_formats = Counter()
            for r in historical_data:
                v = r.get(fname)
                if v:
                    fmt = _detect_date_format(v)
                    if fmt:
                        hist_formats[fmt] += 1

            if hist_formats:
                dominant_fmt = hist_formats.most_common(1)[0][0]
                dominant_pct = hist_formats.most_common(1)[0][1] / sum(hist_formats.values())

                if dominant_pct > 0.7:
                    for i, row in enumerate(import_data):
                        v = row.get(fname)
                        if not v:
                            continue
                        cur_fmt = _detect_date_format(v)
                        if cur_fmt and cur_fmt != dominant_fmt:
                            warnings.append({
                                "row": row.get("_row_num", i + 2),
                                "column": field.field_alias or fname,
                                "value": v,
                                "field_name": fname,
                                "check_type": "format",
                                "message": f"日期格式不统一（历史: {dominant_fmt}，当前: {cur_fmt}）",
                                "detail": f"历史数据中 {dominant_pct*100:.0f}% 使用 {dominant_fmt} 格式",
                                "severity": "warning",
                                "historical_pattern": dominant_fmt,
                            })

        if is_code:
            # Code prefix/length consistency
            hist_prefixes = Counter()
            hist_lengths = Counter()
            for r in historical_data:
                v = r.get(fname)
                if v and len(v) >= 2:
                    # Extract prefix (non-digit part)
                    prefix_match = re.match(r'^([A-Za-z_-]+)', v)
                    if prefix_match:
                        hist_prefixes[prefix_match.group(1)] += 1
                    hist_lengths[len(v)] += 1

            if hist_prefixes:
                dominant_prefix = hist_prefixes.most_common(1)[0][0]
                dominant_pct = hist_prefixes.most_common(1)[0][1] / sum(hist_prefixes.values())

                if dominant_pct > 0.8:
                    for i, row in enumerate(import_data):
                        v = row.get(fname)
                        if not v:
                            continue
                        prefix_match = re.match(r'^([A-Za-z_-]+)', v)
                        if prefix_match and prefix_match.group(1) != dominant_prefix:
                            warnings.append({
                                "row": row.get("_row_num", i + 2),
                                "column": field.field_alias or fname,
                                "value": v,
                                "field_name": fname,
                                "check_type": "format",
                                "message": f"编码前缀不一致（历史: {dominant_prefix}，当前: {prefix_match.group(1)}）",
                                "detail": f"历史数据中 {dominant_pct*100:.0f}% 以 '{dominant_prefix}' 开头",
                                "severity": "warning",
                                "historical_pattern": f"{dominant_prefix}*",
                            })

            if hist_lengths:
                dominant_len = hist_lengths.most_common(1)[0][0]
                dominant_pct = hist_lengths.most_common(1)[0][1] / sum(hist_lengths.values())

                if dominant_pct > 0.8:
                    for i, row in enumerate(import_data):
                        v = row.get(fname)
                        if not v:
                            continue
                        if len(v) != dominant_len:
                            warnings.append({
                                "row": row.get("_row_num", i + 2),
                                "column": field.field_alias or fname,
                                "value": v,
                                "field_name": fname,
                                "check_type": "format",
                                "message": f"编码长度不一致（历史: {dominant_len}位，当前: {len(v)}位）",
                                "detail": f"历史数据中 {dominant_pct*100:.0f}% 长度为 {dominant_len}",
                                "severity": "warning",
                            })

    return warnings


def run_duplicate_checks(import_data: List[Dict], historical_data: List[Dict],
                         fields: List[FieldConfig], skip_fields: set) -> List[dict]:
    """Detect duplicate/constant value issues."""
    warnings = []

    for field in fields:
        fname = field.field_name
        if fname in skip_fields or field.is_primary_key:
            continue

        import_vals = [row.get(fname) for row in import_data if row.get(fname) is not None]
        if not import_vals:
            continue

        # Check: all same value in import data (non-pk column)
        unique_import = set(import_vals)
        if len(import_vals) > 3 and len(unique_import) == 1:
            warnings.append({
                "row": 0,
                "column": field.field_alias or fname,
                "value": str(list(unique_import)[0])[:50],
                "field_name": fname,
                "check_type": "duplicate",
                "message": f"导入数据的 {field.field_alias or fname} 列所有值都相同（{list(unique_import)[0]}），可能是批量填充错误",
                "detail": f"共 {len(import_vals)} 行数据全部为同一值",
                "severity": "warning",
            })

        # Check: historically unique field now has duplicates
        hist_vals = [r.get(fname) for r in historical_data if r.get(fname) is not None]
        if hist_vals:
            hist_unique = set(hist_vals)
            hist_unique_ratio = len(hist_unique) / len(hist_vals) if hist_vals else 0

            if hist_unique_ratio > 0.95:  # Historically ~unique
                import_dup_counter = Counter(import_vals)
                dups = {v: c for v, c in import_dup_counter.items() if c > 1}
                if dups:
                    # Report first few duplicates
                    for dup_val, dup_count in list(dups.items())[:3]:
                        dup_rows = [row.get("_row_num", idx + 2) for idx, row in enumerate(import_data)
                                    if row.get(fname) == dup_val]
                        warnings.append({
                            "row": dup_rows[0] if dup_rows else 0,
                            "column": field.field_alias or fname,
                            "value": str(dup_val)[:50],
                            "field_name": fname,
                "check_type": "duplicate",
                            "message": f"历史数据中该字段值唯一，但导入数据出现重复（值 '{str(dup_val)[:30]}' 出现 {dup_count} 次）",
                            "detail": f"历史唯一率 {hist_unique_ratio*100:.0f}%，重复出现在行: {dup_rows[:5]}",
                            "severity": "warning",
                        })

    return warnings


def run_cross_field_checks(import_data: List[Dict], fields: List[FieldConfig],
                           skip_fields: set) -> List[dict]:
    """Detect cross-field logical inconsistencies."""
    warnings = []
    # Find date pairs
    for start_pat, end_pat in DATE_PAIR_PATTERNS:
        start_fields = [f for f in fields if re.match(start_pat, f.field_name.lower()) and f.field_name not in skip_fields]
        end_fields = [f for f in fields if re.match(end_pat, f.field_name.lower()) and f.field_name not in skip_fields]

        for sf in start_fields:
            for ef in end_fields:
                for i, row in enumerate(import_data):
                    sv = row.get(sf.field_name)
                    ev = row.get(ef.field_name)
                    if sv and ev:
                        try:
                            if str(sv).strip() > str(ev).strip():
                                warnings.append({
                                    "row": row.get("_row_num", i + 2),
                                    "column": f"{sf.field_alias or sf.field_name} / {ef.field_alias or ef.field_name}",
                                    "value": f"{sv} > {ev}",
                                    "field_name": sf.field_name,
                                    "check_type": "cross_field",
                                    "message": f"{sf.field_alias or sf.field_name}({sv}) 晚于 {ef.field_alias or ef.field_name}({ev})",
                                    "detail": "开始日期不应晚于结束日期",
                                    "severity": "warning",
                                })
                        except Exception:
                            pass

    # Find min/max pairs
    for min_pat, max_pat in MINMAX_PAIR_PATTERNS:
        for f in fields:
            min_match = re.match(min_pat, f.field_name.lower())
            if not min_match:
                continue
            # Try to find corresponding max field
            for f2 in fields:
                max_match = re.match(max_pat, f2.field_name.lower())
                if not max_match:
                    continue
                # Check if they match (same suffix)
                if min_match.group(1) == max_match.group(1):
                    if f.field_name in skip_fields or f2.field_name in skip_fields:
                        continue
                    for i, row in enumerate(import_data):
                        min_v = _try_float(row.get(f.field_name))
                        max_v = _try_float(row.get(f2.field_name))
                        if min_v is not None and max_v is not None and min_v > max_v:
                            warnings.append({
                                "row": row.get("_row_num", i + 2),
                                "column": f"{f.field_alias or f.field_name} / {f2.field_alias or f2.field_name}",
                                "value": f"{min_v} > {max_v}",
                                "field_name": f.field_name,
                                "check_type": "cross_field",
                                "message": f"最小值({min_v}) 大于 最大值({max_v})",
                                "detail": f"{f.field_alias or f.field_name} 不应大于 {f2.field_alias or f2.field_name}",
                                "severity": "warning",
                            })

    return warnings

