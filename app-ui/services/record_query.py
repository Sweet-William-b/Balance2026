"""授权组合查询：元数据先筛选，当前判定再过滤，最后分页。"""
from datetime import date
import re
from models import records as model
from . import workflow
from .assessment_batch import AssessmentBatch
from .errors import ValidationError


def page_args(request):
    page, size = request.q_int("page", 1), request.q_int("pageSize", 20)
    if page < 1 or not 1 <= size <= 100:
        raise ValidationError("页码需为正整数，每页数量需为 1～100")
    return page, size


def dates(request):
    values = [request.q("dateFrom"), request.q("dateTo")]
    for value in values:
        if value:
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                    raise ValueError()
                date.fromisoformat(value)
            except ValueError as exc:
                raise ValidationError("日期格式需为 YYYY-MM-DD") from exc
    if all(values) and values[0] > values[1]:
        raise ValidationError("开始日期不能晚于结束日期")
    return values


def visibility(actor, scope):
    if scope not in (None, "", "pending"):
        raise ValidationError("查询范围无效")
    if actor["role"] == "reviewer":
        return ["(v.status='pending_review' OR v.identity_review_requested_at IS NOT NULL)"] if scope == "pending" else ["v.status IN ('pending_review','rejected','confirmed')"]
    return []


def options(db, actor, scope=None):
    rows = model.query_options(db, actor["id"], all_records=actor["role"] == "reviewer", conditions=visibility(actor, scope))
    balances, operators = {}, {}
    for row in rows:
        if row["balance_id"]:
            balances[row["balance_id"]] = dict(id=row["balance_id"], label=row["balance_no"])
        if row["operator_id"]:
            operators[row["operator_id"]] = dict(id=row["operator_id"], label=row["operator_name"] or "历史人员")
    return dict(balances=sorted(balances.values(), key=lambda r:r["label"] or ""),
                operators=sorted(operators.values(), key=lambda r:r["label"]))


def listing(request):
    db, actor = request.db, request.actor
    page, size = page_args(request); start, end = dates(request)
    conditions, params = visibility(actor, request.q("scope")), []
    balances = [v for v in request.query.get("balanceId", []) if v]
    if len(balances) > 100 or any(len(v) > 64 for v in balances):
        raise ValidationError("选择的天平过多或编号无效")
    if balances:
        conditions.append("v.balance_id IN (" + ",".join("?" for _ in balances) + ")"); params.extend(balances)
    for key, column in (("operatorId", "v.operator_id"), ("status", "v.status")):
        value = request.q(key)
        if value:
            if key == "status" and value not in ("draft", "pending_review", "rejected", "confirmed"):
                raise ValidationError("记录状态无效")
            conditions.append(column+"=?"); params.append(value)
    if start:
        conditions.append("v.verified_on>=?"); params.append(start)
    if end:
        conditions.append("v.verified_on<=?"); params.append(end)
    outcome = request.q("outcome")
    if outcome and outcome not in ("pass", "fail", "undetermined"):
        raise ValidationError("测量结论无效")
    scope = dict(all_records=actor["role"] == "reviewer", conditions=conditions, params=params)
    evaluations = {}
    states = ("draft", "pending_review", "rejected", "confirmed")
    if outcome:
        # 结论须依当前配置重算后筛选，不能直接使用草稿中上次保存的结论。
        candidates = model.query_rows(db, actor["id"], **scope)
        context = AssessmentBatch(db, candidates)
        matched = []
        for row in candidates:
            result = workflow.assess(db, row, context=context)
            if result["overallResult"] == outcome:
                matched.append(row)
                evaluations[row["id"]] = result
        counts = {state:sum(r["status"] == state for r in matched) for state in states}
    else:
        grouped = model.query_counts(db, actor["id"], **scope)
        counts = {state:grouped.get(state, 0) for state in states}
    total = sum(counts.values())
    page = min(page, max(1, (total+size-1)//size))
    if outcome:
        selected = [r["id"] for r in matched[(page-1)*size:page*size]]
        rows = model.list_records(db, actor["id"], all_records=scope["all_records"],
            conditions=["v.id IN ("+",".join("?" for _ in selected)+")"], params=selected) if selected else []
    else:
        rows = model.list_records(db, actor["id"], **scope, limit=size, offset=(page-1)*size)
        full = model.batch_rows(db, "verification", "id", [r["id"] for r in rows])
        context = AssessmentBatch(db, full)
        evaluations = {r["id"]:workflow.assess(db, r, context=context) for r in full}
    for item in rows:
        result = evaluations[item["id"]]
        item.update(overall_result=result["overallResult"], release_status=result["dailyReleaseStatus"])
    return dict(records=rows, total=total, page=page, pageSize=size, counts=counts,
        corrections=model.corrections(db, pending=True) if actor["role"] == "reviewer" and request.q("scope") == "pending" else [])
