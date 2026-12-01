"""单日天平校验记录表的打印页（浏览器打印 / 另存为 PDF）。

版式严格按 Excel《单日天平校验记录》Sheet 的字段顺序和两列表格组织：
- 不显示记录编号、状态、版本；
- 不输出颜色、图例、提示语；
- 只允许复核确认人员导出已确认记录。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from html import escape
import json

from db import SQLiteDatabase
from models import balance as balance_model
from models import evidence
from services import audit
from services import verification as verification_service
from services import measurement_review
from services.errors import ConflictError, ForbiddenError, ValidationError

WEEKLY_COLUMNS = 5
MAX_EXPORT_DATES = 7

CALIBRATION_LABELS = {
    "auto": "自动触发",
    "manual": "手动触发",
    "na": "NA",
}


def _text(value) -> str:
    if value is None:
        return ""
    return escape(str(value))


def _num(value) -> str:
    if value is None or value == "":
        return ""
    try:
        text = format(Decimal(str(value)), "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    except (TypeError, ValueError, InvalidOperation):
        return escape(str(value))


def _limit_num(value) -> str:
    """限度按模板保留四位小数。"""
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):.4f}"
    except (TypeError, ValueError):
        return escape(str(value))


def _date_dot(value) -> str:
    """2026-10-24 → 2026.10.24；访问不到就原样返回。"""
    if not value:
        return ""
    text = str(value)
    try:
        return datetime.fromisoformat(text).strftime("%Y.%m.%d")
    except ValueError:
        return escape(text)


def _datetime_dot(value) -> str:
    """保留逐次测量的秒级时间。"""
    if not value:
        return ""
    text = str(value)
    try:
        return datetime.fromisoformat(text).strftime("%Y.%m.%d %H:%M:%S")
    except ValueError:
        return escape(text)


def _check(label: str, active: bool) -> str:
    return f"{'☑' if active else '☐'}{label}"


def _clean_check(value) -> str:
    # 模板这一行只列了“是”，异常情况由备注承担。
    return _check("是", value == "ok")


def _inner_check(value) -> str:
    return "".join([
        _check("是", value == "pass"),
        _check("否", value == "fail"),
        _check("NA", value == "na"),
    ])


def _outer_check(value) -> str:
    return "".join([
        _check("是", value == "pass"),
        _check("否", value == "fail"),
    ])


def _method_check(value) -> str:
    if value not in CALIBRATION_LABELS:
        return "历史未留存"
    return "     ".join(_check(label, value == key)
                        for key, label in CALIBRATION_LABELS.items())


def confirmed_export_data(db, *, actor, record_id):
    if (actor or {}).get("role") != "reviewer":
        raise ForbiddenError("仅复核确认人员可以导出正式记录")
    data = verification_service.get_record(db, record_id, actor=actor)
    record = data["record"]
    if record["status"] != "confirmed":
        raise ConflictError("仅已确认记录可以导出 PDF")
    current = verification_service.vmodel.find(db, record_id)
    if current["status"] != "confirmed" or current["version_no"] != record["versionNo"]:
        raise ConflictError("记录版本已变化，请刷新后重新导出")
    measurement_review.validate_record(db, current, check_video=False)

    revisions = evidence.revisions(db, record_id)
    saved = next((r for r in revisions if r["version_no"] == record["versionNo"]), None)
    return json.loads(saved["payload"]) if saved else data


def build_print_payload(db: SQLiteDatabase, *, actor: dict | None,
                        record_id: str, client_ip: str | None = None, log_export: bool = True) -> dict:
    data = confirmed_export_data(db, actor=actor, record_id=record_id)
    payload = single_day_payload(data)
    if log_export:
        audit.record(
            db, action="export", actor=actor, target_type="verification",
            target_id=record_id,
            detail=f"准备单日记录打印页 {data['record']['recordNo']}，PDF 保存和归档另行确认",
            client_ip=client_ip)
    return payload


def single_day_payload(data):
    record = data["record"]
    balance = (record.get("frozenContext") or {}).get("balance") or {}
    snapshot = record.get("snapshot") or {}
    groups = data.get("groups") or []
    extra = record.get("extra") or {}

    columns = []
    for index in range(3):
        group = groups[index] if index < len(groups) else {}
        items = group.get("items") or []
        columns.append({
            "index": index + 1,
            "nominal": group.get("nominalG"),
            "lower": group.get("lowerLimitG"),
            "upper": group.get("upperLimitG"),
            "values": [item.get("rawDisplayValue") for item in items[:3]],
            "units": [item.get("rawDisplayUnit") for item in items[:3]],
            "times": [item.get("measuredAt") for item in items[:3]],
            "normalized": [item.get("normalizedG") for item in items[:3]],
            "judgements": [item.get("judgementLabel") for item in items[:3]],
        })

    method = (balance or {}).get("internal_calibration_method")
    filename = f"{record['recordNo']}_v{record['versionNo']}_单日天平校验记录"
    return {
        "filename": filename,
        "record": record,
        "balance": balance or {},
        "method": method,
        "snapshot": snapshot,
        "columns": columns,
        "clean": _clean_check(extra.get("cleanliness")),
        "level": _clean_check(extra.get("levelStatus")),
        "inner": _inner_check(extra.get("innerCalibResult")),
        "outer": _outer_check(extra.get("outerCalibResult")),
        "remark_top": record.get("remark") or "",
        "remark_bottom": extra.get("abnormalNote") or "",
        "operator": ((record.get("operator") or {}).get("name") or ""),
        "reviewer": ((record.get("reviewer") or {}).get("name") or ""),
        "template": record.get("template") or {},
    }


def render_for_record(db, *, actor, record_id, client_ip=None):
    try:
        payload = build_print_payload(db, actor=actor, record_id=record_id, client_ip=client_ip)
        return render_single_day_html(payload)
    except Exception as exc:
        audit.record(db, action="export", result="failed", actor=actor, target_type="verification",
                     target_id=record_id, detail=f"打印页生成失败：{str(exc)[:300]}", client_ip=client_ip)
        raise


def build_weekly_print_payload(db: SQLiteDatabase, *, actor: dict | None,
                               record_id: str, client_ip: str | None = None) -> dict:
    """六列周表：同一台天平最近五次已确认记录，每列一个校验日期。"""
    role = (actor or {}).get("role")
    if role != "reviewer":
        raise ForbiddenError("仅复核确认人员可以导出周记录")

    selected = verification_service.get_record(db, record_id, actor=actor)
    record = selected["record"]
    if record["status"] != "confirmed":
        raise ConflictError("仅已确认记录可以导出周记录")
    balance_id = (record.get("balance") or {}).get("id")
    if not balance_id:
        raise ConflictError("记录没有关联天平，不能导出周记录")

    rows = verification_service.vmodel.confirmed_for_balance(
        db, balance_id=balance_id,
        until=record.get("verifiedOn") or "9999-12-31", limit=20)
    by_id = {row["id"] for row in rows}
    if record["id"] not in by_id:
        rows = [{"id": record["id"], "verified_on": record.get("verifiedOn")}] + rows
    rows.sort(key=lambda row: row.get("verified_on") or "", reverse=True)
    unique_rows = []
    seen_dates = set()
    for row in rows:
        date = row.get("verified_on") or ""
        if not date or date in seen_dates:
            continue
        seen_dates.add(date)
        unique_rows.append(row)
        if len(unique_rows) == 5:
            break
    rows = sorted(unique_rows, key=lambda row: row.get("verified_on") or "")
    filename = f"{record['recordNo']}_天平校验记录表"
    audit.record(
        db, action="export", actor=actor, target_type="verification",
        target_id=record_id, detail=f"导出六列校验记录表 {record['recordNo']}",
        client_ip=client_ip)
    selected_rows = [verification_service.get_record(db, row["id"], actor=actor) for row in rows]
    return {"filename": filename, "pages": weekly_pages(selected_rows)}


def _weekly_column(data):
    item = data["record"]
    extra = item.get("extra") or {}
    return {
        "date": item.get("verifiedOn") or "",
        "clean": _clean_check(extra.get("cleanliness")),
        "level": _clean_check(extra.get("levelStatus")),
        "inner": _inner_check(extra.get("innerCalibResult")),
        "outer": _outer_check(extra.get("outerCalibResult")),
        "remark": _text(item.get("remark")),
        "remark_bottom": _text(extra.get("abnormalNote")),
        "set_no": _text((item.get("weightSet") or {}).get("setNo")),
        "operator": _text((item.get("operator") or {}).get("name")),
        "reviewer": _text((item.get("reviewer") or {}).get("name")),
        "groups": data["groups"],
    }


def weekly_pages(records):
    pages = []
    for data in records:
        record = data["record"]
        balance = (record.get("frozenContext") or {}).get("balance") or {}
        snapshot = record.get("snapshot") or {}
        device = balance.get("device_serial") or snapshot.get("device_serial") or record["balance"]["serialNo"]
        key = (record.get("department"), device, balance.get("internal_calibration_method"),
               snapshot.get("max_value_g"), snapshot.get("division_mg"), snapshot.get("tolerance_pct"))
        if not pages or pages[-1]["key"] != key or len(pages[-1]["columns"]) == WEEKLY_COLUMNS:
            pages.append({"key": key, "record": record, "device": device, "balance": balance,
                          "snapshot": snapshot, "columns": []})
        pages[-1]["columns"].append(_weekly_column(data))
    return pages


def selected_weekly_records(db, *, actor, record_ids):
    if (not isinstance(record_ids, list) or not 1 <= len(record_ids) <= MAX_EXPORT_DATES
            or any(not isinstance(value, str) or not value for value in record_ids)
            or len(set(record_ids)) != len(record_ids)):
        raise ValidationError("请选择 1 至 7 条不同的校验记录")
    records = [confirmed_export_data(db, actor=actor, record_id=rid) for rid in record_ids]
    if len({data["record"]["balance"]["id"] for data in records}) != 1:
        raise ValidationError("多日导出只能选择同一台天平")
    dates = {data["record"].get("verifiedOn") for data in records}
    if None in dates or "" in dates or len(dates) != len(records):
        raise ValidationError("每个校验日期只能选择一条记录")
    return sorted(records, key=lambda data: data["record"]["verifiedOn"])


_PRINT_SCRIPT = "<script>window.addEventListener('load', () => window.print());</script>"


def render_single_day_html(payload: dict, *, auto_print: bool = True) -> str:
    record = payload["record"]
    balance = payload["balance"]
    snapshot = payload["snapshot"]
    columns = payload["columns"]
    filename = payload["filename"]

    # 行高直接取自 电子天平日常校验记录表.xlsx：
    # 1 空行、2 标题、3..41 正文、42 注释。
    body_heights = [
        21.75, 23.0, 23.0, 23.0, 25.0, 23.0, 23.0, 23.0, 23.0, 34.5, 22.0,
        23.5, 22.5, 22.0, 23.0, 23.0, 23.0, 23.0, 22.5, 22.5, 22.5, 22.0,
        22.0, 23.0, 23.0, 23.5, 22.0, 22.0, 22.5, 23.5, 23.0, 23.0, 22.0,
        22.0, 23.0, 23.0, 34.5, 23.0, 23.25,
    ]
    measurement_heights = body_heights[11:35]
    before_measurement = body_heights[:11]
    after_measurement = body_heights[35:]

    def row(label: str, value: str, height: float) -> str:
        return (
            f'<tr style="height:{height:g}pt">'
            f'<td class="label">{label}</td>'
            f'<td class="value">{value or "&nbsp;"}</td></tr>'
        )

    def measurement_rows() -> str:
        rows = []
        height_index = 0
        for col in columns:
            i = col["index"]
            rows.append(row(
                f"砝码标称质量值(L{i})",
                f'{_num(col["nominal"])}g' if col["nominal"] is not None else "",
                measurement_heights[height_index]))
            height_index += 1
            tolerance = snapshot.get("tolerance_pct")
            tol_text = _num(tolerance) if tolerance is not None else ""
            limit_label = f"限度(1±{tol_text}%)L{i}" if tol_text else f"限度L{i}"
            rows.append(row(
                limit_label,
                f'{_limit_num(col["lower"])}g~{_limit_num(col["upper"])}g'
                if col["lower"] is not None and col["upper"] is not None else "",
                measurement_heights[height_index]))
            height_index += 1
            for repeat in range(3):
                value = col["values"][repeat] if repeat < len(col["values"]) else None
                shown = _text(value) if value is not None else ""
                if shown:
                    unit = col["units"][repeat]
                    normalized = col["normalized"][repeat]
                    judgement = col["judgements"][repeat]
                    measured = verification_service.format_measured_g(normalized)
                    shown += f' {_text(unit)}　（{_text(measured)} g，{_text(judgement)}）'
                rows.append(row(f"测量示值(I{i}-{repeat + 1})", shown,
                                measurement_heights[height_index]))
                height_index += 1
                when = col["times"][repeat] if repeat < len(col["times"]) else None
                rows.append(row(f"测量时间(I{i}-{repeat + 1})",
                                _datetime_dot(when),
                                measurement_heights[height_index]))
                height_index += 1
        return "".join(rows)

    device_serial = _text(balance.get("device_serial") or "历史未留存")
    max_g = _num(snapshot.get("max_value_g"))
    div_mg = _num(snapshot.get("division_mg"))
    verified_on = _date_dot(record.get("verifiedOn"))
    set_no = _text((record.get("weightSet") or {}).get("setNo") or "—")
    method = _method_check(payload["method"])
    template = payload.get("template") or {}
    title = _text(template.get("title") or "电子天平日常校验记录表")
    labels = {item.get("key"): item.get("label") or item.get("key")
              for item in template.get("fields", [])}
    values = {
        "department": _text(record.get("department")),
        "device_serial": device_serial,
        "max": max_g,
        "division": div_mg,
        "method": method,
        "verified_on": verified_on,
        "cleanliness": payload["clean"],
        "level_status": payload["level"],
        "inner_calib": payload["inner"],
        "remark": _text(payload["remark_top"]),
        "set_no": set_no,
        "measurements": measurement_rows(),
        "outer_calib": payload["outer"],
        "abnormal_note": _text(payload["remark_bottom"]),
        "operator": _text(payload["operator"]),
        "reviewer": _text(payload["reviewer"]),
    }
    rendered = []
    before = list(before_measurement)
    after = list(after_measurement)
    fields = template.get("fields", [])
    required = {"measurements": "测量数据", "operator": "校验人员签名", "reviewer": "复核确认人签名"}
    present = {item.get("key") for item in fields}
    for item in [*fields, *({"key": key, "label": label} for key, label in required.items() if key not in present)]:
        key = item.get("key")
        if key not in values:
            continue
        if key not in required and (not item.get("visible", True) or item.get("print") is False):
            continue
        if key == "measurements":
            rendered.append(values[key])
        else:
            height = before.pop(0) if before else (after.pop(0) if after else 23.0)
            rendered.append(row(_text(labels.get(key) or item.get("label") or key), values[key], height))

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{_text(filename)}</title>
<style>
@page {{ size: A4 portrait; margin: 0.75in 0.7in 0.75in 0.7in; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: #fff; color: #000; }}
body {{ font-family: "SimSun", "宋体", "Microsoft YaHei", sans-serif; font-size: 11pt; }}
table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
col.label-col {{ width: 25.7778%; }}
col.value-col {{ width: 74.2222%; }}
td {{ border: 1px solid #000; padding: 0 1.5mm; vertical-align: middle; line-height: 1.12; }}
td.label {{ text-align: center; font-family: Arial, "SimSun", "宋体", sans-serif; }}
td.value {{ text-align: center; font-family: "SimSun", "宋体", serif; white-space: normal; word-break: break-all; }}
td.title {{ border: none; text-align: center; vertical-align: middle; font-family: Arial, "SimSun", "宋体", sans-serif; font-size: 16pt; font-weight: 700; letter-spacing: 1px; }}
td.note {{ border: none; text-align: left; vertical-align: middle; padding-left: 1.5mm; font-size: 12pt; font-family: "SimSun", "宋体", serif; }}
td.blank {{ border: none; }}
tr {{ page-break-inside: avoid; }}
</style>
</head>
<body>
<table>
  <colgroup><col class="label-col"><col class="value-col"></colgroup>
  <tr style="height:34.5pt"><td colspan="2" class="blank"></td></tr>
  <tr style="height:21pt"><td colspan="2" class="title">{title}</td></tr>
  {"".join(rendered)}
  <tr style="height:36pt"><td colspan="2" class="note">注：出现异常时应在备注栏准确记录，必要时及时报修。</td></tr>
</table>
{_PRINT_SCRIPT if auto_print else ""}
</body>
</html>"""


def _weekly_table(payload: dict) -> str:
    record = payload["record"]
    balance = payload["balance"]
    snapshot = payload["snapshot"]
    columns = payload["columns"]
    # 每周 Sheet 第 1..39 行行高。
    heights = [
        34.5, 21.0, 21.75, 23.0, 23.0, 23.0, 23.0, 23.0, 34.5, 22.0,
        23.5, 22.5, 22.0, 23.0, 23.0, 23.0, 23.0, 22.5, 22.5, 22.5,
        22.0, 22.0, 23.0, 23.0, 23.5, 22.0, 22.0, 22.5, 23.5, 23.0,
        23.0, 22.0, 22.0, 23.0, 23.0, 34.5, 23.0, 23.25, 10.5,
    ]

    def blank(value):
        return value if value not in (None, "") else "&nbsp;"

    def date_value(index):
        if index >= len(columns):
            return ""
        return _date_dot(columns[index]["date"])

    def col_value(index, key):
        if index >= len(columns):
            return ""
        return columns[index].get(key) or ""

    def group(index, group_index):
        if index >= len(columns):
            return {}
        groups = columns[index].get("groups") or []
        return groups[group_index] if group_index < len(groups) else {}

    def item(index, group_index, item_index, field):
        g = group(index, group_index)
        items = g.get("items") or []
        if item_index >= len(items):
            return None
        return items[item_index].get(field)

    def label_row(row_index, label, values, *, label_cls="label"):
        height = heights[row_index - 1] * .72
        tds = [f'<td class="{label_cls}">{_text(label)}</td>']
        for value in values:
            tds.append(f'<td class="value">{blank(value)}</td>')
        return f'<tr style="height:{height:g}pt">{"".join(tds)}</tr>'

    def group_rows(row_index, group_index, letter):
        rows = []
        nominals = []
        limits = []
        tolerance = snapshot.get("tolerance_pct")
        tol_text = _num(tolerance) if tolerance is not None else ""
        limit_label = f"限度(1±{tol_text}%)L{letter}" if tol_text else f"限度L{letter}"
        for i in range(WEEKLY_COLUMNS):
            g = group(i, group_index)
            nominal = g.get("nominalG")
            nominals.append(f"{_num(nominal)}g" if nominal is not None else "")
            lower = g.get("lowerLimitG")
            upper = g.get("upperLimitG")
            limits.append(
                f"{_limit_num(lower)}g~{_limit_num(upper)}g"
                if lower is not None and upper is not None else "")
        rows.append(label_row(
            row_index, f"砝码标称质量值(L{letter})", nominals))
        rows.append(label_row(row_index + 1, limit_label, limits))
        for repeat in range(3):
            rows.append(label_row(
                row_index + 2 + repeat * 2,
                f"测量示值(I{letter}-{repeat + 1})",
                [(_text(item(i, group_index, repeat, "rawDisplayValue")) +
                  ' ' + _text(item(i, group_index, repeat, "rawDisplayUnit")) +
                  '<br>(' + _text(verification_service.format_measured_g(
                      item(i, group_index, repeat, "normalizedG"))) +
                  ' g, ' + _text(item(i, group_index, repeat, "judgementLabel")) + ')')
                 if item(i, group_index, repeat, "rawDisplayValue") is not None
                 else "" for i in range(WEEKLY_COLUMNS)]))
            rows.append(label_row(
                row_index + 3 + repeat * 2,
                f"测量时间(I{letter}-{repeat + 1})",
                [_datetime_dot(item(i, group_index, repeat, "measuredAt"))
                 for i in range(WEEKLY_COLUMNS)]))
        return "".join(rows)

    device = _text(payload["device"])
    max_g = _num(snapshot.get("max_value_g"))
    div_mg = _num(snapshot.get("division_mg"))
    method = _method_check(balance.get("internal_calibration_method"))
    dates = [date_value(i) for i in range(5)]
    clean = [col_value(i, "clean") for i in range(5)]
    level = [col_value(i, "level") for i in range(5)]
    inner = [col_value(i, "inner") for i in range(5)]
    remark = [col_value(i, "remark") for i in range(5)]
    set_no = [col_value(i, "set_no") for i in range(5)]
    outer = [col_value(i, "outer") for i in range(5)]
    remark_bottom = [col_value(i, "remark_bottom") for i in range(5)]
    operators = [col_value(i, "operator") for i in range(5)]
    reviewers = [col_value(i, "reviewer") for i in range(5)]

    rows = []
    rows.append('<tr style="height:24.84pt"><td colspan="4" class="blank"></td><td colspan="2" class="blank"></td></tr>')
    rows.append('<tr style="height:15.12pt"><td colspan="6" class="title">电子天平日常校验记录表</td></tr>')
    rows.append(
        '<tr style="height:15.66pt">'
        f'<td class="label">科 室</td><td class="value">{_text(record.get("department"))}</td>'
        f'<td class="label">天平唯一号</td><td class="value">{device}</td>'
        f'<td class="label">Max(g)</td><td class="value">{max_g}</td></tr>')
    rows.append(
        '<tr style="height:16.56pt">'
        f'<td class="label">d(mg)</td><td class="value">{div_mg}</td>'
        '<td class="label">内部校正方式：</td>'
        f'<td class="value" colspan="3">{method}</td></tr>')
    rows.append(label_row(5, "校验日期", dates))
    rows.append(label_row(6, "清洁", clean))
    rows.append(label_row(7, "水平调节", level))
    rows.append(label_row(8, "内部校正是否通过", inner))
    rows.append(label_row(9, "备注", remark))
    rows.append(label_row(10, "砝码唯一号", set_no))
    rows.append(group_rows(11, 0, "1"))
    rows.append(group_rows(19, 1, "2"))
    rows.append(group_rows(27, 2, "3"))
    rows.append(label_row(35, "外部校正是否通过", outer))
    rows.append(label_row(36, "备注", remark_bottom))
    rows.append(label_row(37, "校验人员签名", operators))
    rows.append(label_row(38, "复核确认人签名", reviewers))
    rows.append(
        f'<tr style="height:{heights[38] * .72:g}pt"><td colspan="6" class="note">'
        '注：出现异常时应在备注栏准确记录，必要时及时报修。</td></tr>')
    return ('<table class="weekly-page"><colgroup><col class="label-col">'
            + '<col>' * WEEKLY_COLUMNS + '</colgroup>' + "".join(rows) + '</table>')


def render_weekly_html(payload: dict, *, auto_print: bool = True) -> str:
    """按 Excel 的五个日期栏出页，保留每一页完整表头和签名栏。"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{_text(payload["filename"])}</title>
<style>
@page {{ size: A4 portrait; margin: 0.75in 0.7in 0.75in 0.7in; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: #fff; color: #000; }}
body {{ font-family: "SimSun", "宋体", "Microsoft YaHei", sans-serif; font-size: 8pt; }}
table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
col.label-col {{ width: 15.18%; }}
.weekly-page + .weekly-page {{ break-before: page; }}
td {{ border: 0.75px solid #000; padding: 0 0.7mm; vertical-align: middle; line-height: 1.1; }}
td.label {{ text-align: center; font-family: Arial, "SimSun", "宋体", sans-serif; }}
td.value {{ text-align: center; font-family: "SimSun", "宋体", serif; white-space: normal; word-break: break-all; }}
td.title {{ border: none; text-align: center; vertical-align: middle; font-family: Arial, "SimSun", "宋体", sans-serif; font-size: 14pt; font-weight: 700; letter-spacing: 1px; }}
td.note {{ border: none; text-align: left; vertical-align: middle; font-size: 8pt; font-family: "SimSun", "宋体", serif; }}
td.blank {{ border: none; }}
tr {{ page-break-inside: avoid; }}
</style>
</head>
<body>
{"".join(_weekly_table(page) for page in payload["pages"])}
{_PRINT_SCRIPT if auto_print else ""}
</body>
</html>"""

