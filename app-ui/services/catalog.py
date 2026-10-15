"""受控台账校验：不预设未知设备参数。"""
from decimal import Decimal, InvalidOperation
from db import new_id, now_iso, now, parse_iso, to_iso, DatabaseError
from models import catalog as model, accounts as people
from . import audit
from .errors import ValidationError, ConflictError, NotFoundError


def number(value, label):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result <= 0 or result > Decimal("1000000000"):
            raise ValueError()
        return result
    except (ValueError, InvalidOperation, TypeError):
        raise ValidationError(f"{label}需为有效正数")


def effective(value):
    try:
        stamp = parse_iso(value) if value else now()
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=now().tzinfo)
        if stamp > now():
            raise ValidationError("生效时间不能晚于当前时间")
        return to_iso(stamp)
    except (ValueError, TypeError):
        raise ValidationError("生效时间无效")


def ready(balance):
    return bool(balance["status"] == "active" and balance.get("model") and balance.get("department")
        and len(balance["ranges"]) == (2 if balance["range_type"] == "dual" else 1)
        and len(balance["weights"]) == 3 and all(w["range_id"] for w in balance["weights"]))


def data(db, actor):
    bs = model.balances(db)
    for b in bs:
        b["configuration_ready"] = ready(b)
    return {"balances": bs, "weightSets": model.weight_sets(db),
        "people": [dict(id=p["id"], login_name=p["login_name"], display_name=p["display_name"],
                        employee_code=p.get("employee_code"), department=p.get("department"))
                   for p in people.list_users(db) if p["status"] == "active" and p["role"] == "operator"]}


def save_balance(db, actor, payload, ident=None):
    existing = next((b for b in model.balances(db) if b["id"] == ident), None)
    if ident and not existing:
        raise NotFoundError("天平不存在")
    if existing and payload.get("version") != existing["config_version"]:
        raise ConflictError("天平配置已被修改，请刷新后重试")
    serial = str(payload.get("serialNo") or "").strip().upper()
    name = str(payload.get("model") or "").strip()
    department = str(payload.get("department") or "").strip()
    if not serial or len(serial) > 64 or not name or not department:
        raise ValidationError("天平编号、型号和科室均需填写")
    range_type = payload.get("rangeType", "single")
    raw_ranges, raw_weights = payload.get("ranges", []), payload.get("weights", [])
    if range_type not in ("single", "dual") or not isinstance(raw_ranges, list) or not isinstance(raw_weights, list):
        raise ValidationError("量程与砝码配置无效")
    if len(raw_ranges) != (2 if range_type == "dual" else 1) or len(raw_weights) != 3:
        raise ValidationError("单量程需一条量程、双量程需两条；均需三个不同的标准砝码")
    if any(not isinstance(r, dict) for r in raw_ranges + raw_weights):
        raise ValidationError("量程与砝码需为配置对象")
    ident, stamp = ident or new_id(), now_iso()
    ranges, by_index = [], {}
    for i, raw in enumerate(raw_ranges, 1):
        row = dict(id=new_id(), balance_id=ident, range_index=i,
            max_value_g=str(number(raw.get("maxG"), "最大称量值")),
            division_mg=str(number(raw.get("divisionMg"), "分度值")), tolerance_pct="0.05", created_at=stamp)
        ranges.append(row); by_index[i] = row
    if len(ranges) == 2 and Decimal(ranges[0]["max_value_g"]) >= Decimal(ranges[1]["max_value_g"]):
        raise ValidationError("第二量程最大称量值需大于第一量程")
    weights, seen = [], set()
    for raw in raw_weights:
        nominal = number(raw.get("nominalG"), "砝码标称值")
        index = raw.get("rangeIndex", 1)
        if nominal in seen or index not in by_index or nominal > Decimal(by_index[index]["max_value_g"]):
            raise ValidationError("砝码重复、量程无效或砝码超过量程上限")
        seen.add(nominal)
        weights.append(dict(id=new_id(), balance_id=ident, range_id=by_index[index]["id"], nominal_g=str(nominal),
            lower_limit_g=str(nominal * Decimal("0.9995")), upper_limit_g=str(nominal * Decimal("1.0005")), repeat_count=3))
    method = payload.get("internalCalibration", "NA")
    if method not in ("automatic", "manual", "NA"):
        raise ValidationError("内部校正方式无效")
    version = existing["config_version"] + 1 if existing else 1
    values = dict(id=ident, serial_no=serial, model=name[:64], department=department[:64], range_type=range_type,
        status="disabled" if payload.get("disabled") else "active", rule_version=f"v{version}", config_version=version,
        effective_at=effective(payload.get("effectiveAt")), internal_calib_method=method,
        note=str(payload.get("note") or ""), created_at=existing["created_at"] if existing else stamp,
        created_by=existing["created_by"] if existing else actor["id"], updated_at=stamp, updated_by=actor["id"])
    try:
        with db.transaction():
            current = next((b for b in model.balances(db) if b["id"] == ident), None)
            if existing and current["config_version"] != existing["config_version"]:
                raise ConflictError("配置版本已改变，请刷新")
            model.save_balance(db, values, ranges, weights, existing)
            saved = next(b for b in model.balances(db) if b["id"] == ident)
            model.revision(db, "balance", saved, actor["id"])
            audit.record(db, action="config_change", actor=actor, target_type="balance", target_id=ident,
                         before=existing, after=saved, detail="维护天平及量程/砝码配置")
    except DatabaseError as exc:
        raise ConflictError("天平编号重复或配置写入失败") from exc
    return saved


def save_weight_set(db, actor, payload, ident=None):
    existing = next((w for w in model.weight_sets(db) if w["id"] == ident), None)
    if ident and not existing:
        raise NotFoundError("砝码套装不存在")
    if existing and payload.get("version") != existing["config_version"]:
        raise ConflictError("砝码套装已被修改，请刷新")
    no = str(payload.get("setNo") or "").strip()
    raw = payload.get("nominalsG", [])
    if not no or len(no) > 64 or not isinstance(raw, list) or not raw:
        raise ValidationError("请填写整盒砝码唯一号及可用砝码")
    numbers = [number(n, "砝码标称值") for n in raw]
    if len(numbers) != len(set(numbers)):
        raise ValidationError("套装中的标称值不能重复")
    ident, stamp = ident or new_id(), now_iso()
    values = dict(id=ident, set_no=no, status="disabled" if payload.get("disabled") else "active",
        note=str(payload.get("note") or ""), config_version=existing["config_version"]+1 if existing else 1,
        effective_at=effective(payload.get("effectiveAt")), created_at=existing["created_at"] if existing else stamp,
        created_by=existing["created_by"] if existing else actor["id"], updated_at=stamp, updated_by=actor["id"])
    items = [dict(id=new_id(), weight_set_id=ident, nominal_g=str(n), created_at=stamp) for n in numbers]
    try:
        with db.transaction():
            current = next((w for w in model.weight_sets(db) if w["id"] == ident), None)
            if existing and current["config_version"] != existing["config_version"]:
                raise ConflictError("砝码套装版本已改变，请刷新")
            model.save_weight_set(db, values, items, existing)
            saved = next(w for w in model.weight_sets(db) if w["id"] == ident)
            model.revision(db, "weight_set", saved, actor["id"])
            audit.record(db, action="config_change", actor=actor, target_type="weight_set", target_id=ident,
                         before=existing, after=saved, detail="维护整盒砝码套装")
    except DatabaseError as exc:
        raise ConflictError("砝码套装唯一号重复或写入失败") from exc
    return saved


def seed_f001(db):
    with db.transaction():
        if any(b["serial_no"] == "F001" for b in model.balances(db)):
            return
        ident, stamp = new_id(), now_iso()
        model.insert(db, "balance", dict(id=ident, serial_no="F001", range_type="single", status="active",
            rule_version="SRS-1.0", created_at=stamp, config_version=1, effective_at=stamp,
            note="仅预置 SRS 已确认的砝码与限值；型号、科室、Max 与 d 待受控资料补充"))
        for nominal in (Decimal(200), Decimal(50), Decimal(10)):
            model.insert(db, "balance_weight", dict(id=new_id(), balance_id=ident, nominal_g=str(nominal),
                lower_limit_g=str(nominal*Decimal("0.9995")), upper_limit_g=str(nominal*Decimal("1.0005")), repeat_count=3))
        model.revision(db, "balance", next(b for b in model.balances(db) if b["id"] == ident), None)
