"""SRS FR-RULE-01～06：只从原始十进制文本计算，不使用浮点规范化列判边界。"""
from decimal import Decimal, InvalidOperation, localcontext
import re
import json

VERSION = "SRS-1.0/rules-1"


def decimal(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def normalized(raw, unit):
    if not isinstance(raw, str) or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw) or unit not in ("g", "mg"):
        return None
    with localcontext() as ctx:
        ctx.prec = 80
        value = decimal(raw)
        return value / Decimal(1000) if value is not None and unit == "mg" else value


def text(value):
    return format(value, "f") if value is not None else None


def evaluate(record, config, measurements, extra):
    """无数据库副作用。数据完整性与差异授权由 workflow 服务另加检查。"""
    blockers, release_reasons, config_errors = [], [], []
    def block(field, message):
        blockers.append({"field": field, "message": message})
    weights = config.get("weights", []) if config else []
    ranges = {r["source_range_id"]: r for r in (config or {}).get("ranges", [])}
    try:
        frozen = json.loads((config or {}).get("catalog_json") or "{}")
    except (ValueError, TypeError):
        frozen = {}
    balance = frozen.get("balance") or {}
    mode = balance.get("internal_calib_method")
    if not config or not balance.get("model") or not balance.get("department"):
        config_errors.append("型号、科室或受控配置快照不完整")
    if len(ranges) != (2 if balance.get("range_type") == "dual" else 1):
        config_errors.append("单/双量程配置不完整")
    if len(weights) != 3 or len({str(w["nominal_g"]) for w in weights}) != 3:
        config_errors.append("需配置三个不同的标准砝码")
    for r in ranges.values():
        if any(decimal(r.get(k)) is None or decimal(r[k]) <= 0 for k in ("max_value_g", "division_mg")):
            config_errors.append("量程 Max 与分度值 d 无效")
    with localcontext() as ctx:
        ctx.prec = 80
        for w in weights:
            nominal, lower, upper = (decimal(w.get(k)) for k in ("nominal_g", "lower_limit_g", "upper_limit_g"))
            r = ranges.get(w.get("range_id"))
            if nominal is None or nominal <= 0 or not r or decimal(r["max_value_g"]) is None or nominal > decimal(r["max_value_g"]):
                config_errors.append("砝码与适用量程不匹配")
            elif lower != nominal * Decimal("0.9995") or upper != nominal * Decimal("1.0005") or w.get("repeat_count") != 3:
                config_errors.append("砝码限值或重复次数不符合 ±0.05%、每组三次规则")
    for reason in dict.fromkeys(config_errors):
        block("configuration", reason)
    if mode not in ("automatic", "manual", "NA"):
        block("configuration", "受控配置缺少内部校正方式")
    if len(measurements) != 9 or {m["seq"] for m in measurements} != set(range(1, 10)):
        block("measurements", "记录必须包含序号 1～9 的九次测量")
    items, offsets, previous = [], set(), {}
    for m in measurements:
        seq = m["seq"]
        reasons = []
        weight = weights[(seq-1)//3] if len(weights) == 3 and 1 <= seq <= 9 else {}
        value = normalized(m.get("raw_display_value"), m.get("raw_display_unit"))
        nominal, lower, upper = (decimal(weight.get(k)) for k in ("nominal_g", "lower_limit_g", "upper_limit_g"))
        if value is None:
            reasons.append("示值或 g/mg 单位缺失")
        if not m.get("reviewed"):
            reasons.append("尚未人工核对")
        if weight and (m.get("range_id") != weight.get("range_id") or decimal(m.get("nominal_g")) != nominal):
            reasons.append("本次测量与冻结砝码/量程不一致")
        offset = decimal(m.get("video_offset_sec"))
        if offset is None or offset < 0 or not m.get("measured_at"):
            reasons.append("测量时间或视频位置缺失")
        else:
            position = offset.quantize(Decimal("0.001"))
            if position in offsets:
                reasons.append("视频取值位置重复")
            offsets.add(position)
            group = (seq-1)//3
            if group in previous and offset <= previous[group]:
                reasons.append("组内三次测量的时间顺序不正确")
            previous[group] = offset
        if not m.get("candidate_id") and m.get("raw_display_value") and m.get("corrected_reason") in (None, "", "人工补充缺失示值"):
            reasons.append("人工补录需填写对照视频核实的具体原因")
        judgement = "undetermined"
        if not config_errors and not reasons and value is not None and lower is not None and upper is not None:
            judgement = "pass" if lower <= value <= upper else "fail"
        for reason in reasons:
            block(f"measurement:{seq}", f"第 {seq} 次：{reason}")
        with localcontext() as ctx:
            ctx.prec = 80
            deviation = (value-nominal)*1000 if value is not None and nominal is not None else None
        items.append(dict(seq=seq, normalizedG=text(value), nominalG=text(nominal), lowerG=text(lower), upperG=text(upper),
                          deviationMg=text(deviation), rangeId=weight.get("range_id"), judgement=judgement, reasons=reasons))
    overall = "fail" if any(m["judgement"] == "fail" for m in items) else "pass" if len(items) == 9 and all(m["judgement"] == "pass" for m in items) else "undetermined"
    if not record.get("video_start_confirmed"):
        block("startTime", "请核对视频开始拍摄时间")
    if not record.get("department"):
        block("department", "请填写科室")
    states = [("cleanliness", "清洁", extra.get("cleanliness"), {"ok"}, {"abnormal"}),
              ("level_status", "水平调节", extra.get("level_status"), {"ok"}, {"abnormal"})]
    configured_mode = mode if mode in ("automatic", "manual", "NA") else None
    if extra.get("inner_calib_method") != configured_mode or configured_mode is None:
        block("extras", "内部校正方式需与受控天平配置一致")
    states.append(("inner_calib_result", "内部校正", extra.get("inner_calib_result"), {"na"} if mode == "NA" else {"pass"}, set() if mode == "NA" else {"fail"}))
    abnormal = overall == "fail"
    for field, label, state, passing, failing in states:
        if state in failing:
            abnormal = True; release_reasons.append(label+"异常/未通过")
        elif state not in passing:
            block("extras", label+"状态未完成或与适用性不符")
            release_reasons.append(label+"待确认")
    if overall == "fail":
        release_reasons.append("外部校验九次测量中存在超限")
    elif overall == "undetermined":
        release_reasons.append("外部校验尚未完成判定")
    if abnormal and (record.get("remark") or "").strip() in ("", "无") and not (extra.get("abnormal_note") or "").strip():
        block("remark", "存在异常或不合格项，请填写异常处置备注")
    release = "unusable" if abnormal else "usable" if not blockers and overall == "pass" else "undetermined"
    return dict(ruleVersion=VERSION, overallResult=overall, dailyReleaseStatus=release,
                releaseReasons=release_reasons, blockers=blockers, items=items, internalCalibrationMode=configured_mode)
