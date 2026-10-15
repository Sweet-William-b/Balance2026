"""仅从锁定记录、冻结配置和电子确认生成正式 PDF；失败可重试。"""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
from xml.sax.saxutils import escape
from db import data_dir, new_id, now_iso, parse_iso
from models import records as model
from . import records, audit
from .errors import ConflictError, ServiceError

TEMPLATE = "EBVA-PDF-1.0"
_font_lock = threading.Lock()
_render_lock = threading.Lock()  # ReportLab 禁止同一个 TTFont 同时构建多个文档。


class ExportError(ServiceError):
    http_status = 503
    code = "export_failed"


def font_name():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    with _font_lock:
        if "BalanceChinese" not in pdfmetrics.getRegisteredFontNames():
            root = Path(__file__).resolve().parents[1]
            candidates = [os.environ.get("BALANCE_PDF_FONT"), root/"assets/fonts/Chinese.ttf",
                          Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts/msyh.ttc",
                          Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts/simhei.ttf"]
            selected = next((Path(p) for p in candidates if p and Path(p).is_file()), None)
            if not selected:
                raise ExportError("缺少本地中文字体，请安装中文字体或设置 BALANCE_PDF_FONT 后重试")
            pdfmetrics.registerFont(TTFont("BalanceChinese", str(selected), subfontIndex=0))
    return "BalanceChinese"


def timestamp(value, minute=False):
    return parse_iso(value).strftime("%Y-%m-%d %H:%M" if minute else "%Y-%m-%d %H:%M:%S") if value else "—"


def render(path, detail, template_version):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
    font = font_name(); width = A4[0]-64
    style = ParagraphStyle("body",fontName=font,fontSize=8.5,leading=13,wordWrap="CJK",splitLongWords=True)
    small = ParagraphStyle("small",parent=style,fontSize=7.5,leading=11)
    heading = ParagraphStyle("heading",parent=style,fontSize=10.5,leading=18,spaceBefore=10,spaceAfter=5)
    title = ParagraphStyle("title",parent=style,fontSize=16,leading=23,alignment=1,spaceAfter=12)
    def p(value, cell=False):
        value = "—" if value is None else str(value)
        value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
        return Paragraph(escape(value).replace("\n", "<br/>"), small if cell else style)
    def table(rows, widths, headers=False):
        result = Table([[p(v,True) for v in row] for row in rows], colWidths=widths, repeatRows=1 if headers else 0, hAlign="LEFT")
        commands=[("GRID",(0,0),(-1,-1),.4,colors.HexColor("#94a3b8")),("VALIGN",(0,0),(-1,-1),"TOP"),
                  ("TOPPADDING",(0,0),(-1,-1),4),("BOTTOMPADDING",(0,0),(-1,-1),4),
                  ("LEFTPADDING",(0,0),(-1,-1),5),("RIGHTPADDING",(0,0),(-1,-1),5)]
        if headers:
            commands.append(("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e8edf3")))
        result.setStyle(TableStyle(commands));return result
    d=detail; config=d["configuration"]; evaluation=d["evaluation"]; extra=d["extras"]
    outcomes={"pass":"合格","fail":"不合格","undetermined":"无法判定"}
    releases={"usable":"可使用","unusable":"不可使用","undetermined":"条件未完整确认"}
    states={"ok":"正常","abnormal":"异常","pass":"合格","fail":"不合格","na":"NA","NA":"NA","automatic":"自动触发","manual":"手动触发"}
    op=d["operatorSignature"]; reviewer=d["reviewerSignature"]; selected=op.get("selectedOperator") or op
    story=[Paragraph("电子天平日常校验记录",title),p(f"记录编号：{d['recordNo']}    状态：已确认并锁定"),Spacer(1,8)]
    story.append(table([
        [f"天平编号：{config['balance_serial_no']}",f"型号：{config['balance_model']}"],
        [f"科室：{d['department']}",f"整盒砝码唯一号：{config['weight_set_no']}"],
        [f"开始拍摄时间：{timestamp(d['videoStartedAt'],True)}",f"校验人员：{selected['display_name']}（{selected['login_name']}）"],
        [f"台账版本：{config['balance_config_version']} / 套装版本：{config['weight_set_config_version']}",f"配置生效时间：{timestamp(config['balance_effective_at'])}"],
    ],[width/2]*2))
    story.append(Paragraph("量程与校验前状态",heading))
    range_labels={r["source_range_id"]:f"R{r['range_index']}" for r in config["ranges"]}
    story.append(table([["适用量程","最大称量 Max / g","分度值 d / mg"]]+[
        [f"R{r['range_index']}",r["max_value_g"],r["division_mg"]] for r in config["ranges"]],[width/3]*3,True))
    story.append(Spacer(1,7))
    story.append(p(f"清洁：{states.get(extra['cleanliness'],'—')}；水平调节：{states.get(extra['level_status'],'—')}；内部校正：{states.get(extra['inner_calib_method'],'—')} / {states.get(extra['inner_calib_result'],'—')}；外部校验：{outcomes[evaluation['overallResult']]}"))
    story.append(Paragraph("九次测量与判定（允许误差 ±0.05%，含上下边界）",heading))
    computed={v["seq"]:v for v in evaluation["items"]}
    rows=[["序号\n量程","标称值\ng","原始示值","原始\n单位","规范化值\ng","允许下限～上限\ng","测量时间","视频位置\n秒","判定"]]
    for m in d["measurements"]:
        item=computed[m["seq"]]
        rows.append([f"{m['seq']}\n{range_labels.get(m['rangeId'],'—')}",item["nominalG"],m["display"],m["unit"],item["normalizedG"],
            f"{item['lowerG']}\n～ {item['upperG']}",timestamp(m["measurementDatetime"]),m["offset"],outcomes[item["judgement"]]])
    story.append(table(rows,[width*n/476 for n in (25,39,64,26,61,83,100,42,36)],True))
    story.append(Spacer(1,9))
    story.append(p(f"测量总体结论：{outcomes[evaluation['overallResult']]}；校验当日放行结论：{releases[evaluation['dailyReleaseStatus']]}。"))
    story.append(Paragraph("备注与处置说明",heading))
    story.append(p(d["remark"] or "无"))
    if extra.get("abnormal_note"):
        story.append(p("异常或处置说明："+extra["abnormal_note"]))
    if d.get("identityNote"):
        story.append(p("人员／设备核实说明："+d["identityNote"]))
    if d.get("measurementExceptionNote"):
        story.append(p("候选取舍说明："+d["measurementExceptionNote"]))
    if d.get("correctsId"):
        story.append(p("本记录为受控更正版本，被更正记录 ID："+d["correctsId"]))
    confirmation=next((h for h in d["history"] if h["change_type"]=="confirm"),None)
    if confirmation and confirmation.get("reason"):
        story.append(p("复核意见："+confirmation["reason"]))
    signatures=[Paragraph("电子确认与锁定",heading),p(f"校验电子确认：{op['display_name']}（{op['login_name']}）；确认时间：{timestamp(d['operatorSignedAt'])}"),
        p(f"复核电子确认：{reviewer['display_name']}（{reviewer['login_name']}）；确认时间：{timestamp(d['reviewedAt'])}"),
        p(f"锁定时间：{timestamp(d['lockedAt'])}；记录模板：{template_version}；PDF 模板：{TEMPLATE}"),
        p("以上为系统保存的电子确认信息。原始示值及单位、逐次时间与判定依据均取自锁定记录。")]
    story.append(KeepTogether(signatures))
    def footer(canvas, doc):
        canvas.saveState();canvas.setFont(font,7)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawString(32,A4[1]-16,"电子天平日常校验视频分析系统")
        canvas.drawRightString(A4[0]-32,A4[1]-16,"已确认并锁定记录" if doc.page==1 else "已确认并锁定记录（续）")
        canvas.setStrokeColor(colors.HexColor("#94a3b8"));canvas.line(32,30,A4[0]-32,30)
        canvas.drawString(32,19,f"{d['recordNo']} | {TEMPLATE}")
        canvas.drawRightString(A4[0]-32,19,f"第 {doc.page} 页")
        canvas.restoreState()
    doc=SimpleDocTemplate(str(path),pagesize=A4,leftMargin=32,rightMargin=32,topMargin=28,bottomMargin=43,
                          title="电子天平日常校验记录 "+d["recordNo"],author="电子天平日常校验视频分析系统")
    doc.build(story,onFirstPage=footer,onLaterPages=footer)


def export(db, actor, ident, *, client_ip=None):
    row=records.owned(db,actor,ident)
    if row["status"] != "confirmed":
        raise ConflictError("仅已确认并锁定的记录可导出正式 PDF")
    detail=records.get(db,actor,ident)
    if not detail["operatorSignature"] or not detail["reviewerSignature"] or not detail["configuration"]:
        raise ConflictError("历史记录缺少冻结配置或双方电子确认，暂不能生成正式 PDF")
    file_id=new_id();folder=data_dir()/"exports"/ident;temporary=folder/(file_id+".part");final=folder/(file_id+".pdf")
    try:
        folder.mkdir(parents=True,exist_ok=True)
        with _render_lock:
            render(temporary,detail,row["template_version"])
        digest=hashlib.sha256(temporary.read_bytes()).hexdigest()
        filename=re.sub(r'[\\/:*?"<>|\x00-\x1f]',"_",f"{row['record_no']}_{detail['configuration']['balance_serial_no']}_{row['verified_on']}.pdf")
        with db.transaction():
            current=model.find(db,ident)
            if current["status"] != "confirmed" or current["version_no"] != row["version_no"]:
                raise ConflictError("记录状态已变化，请重新载入后导出")
            temporary.replace(final)
            model.insert(db,"file_object",dict(id=file_id,kind="pdf",abs_path=str(final.resolve()),mime="application/pdf",
                size_bytes=final.stat().st_size,sha256=digest,verification_id=ident,created_at=now_iso(),
                notes=json.dumps(dict(template=TEMPLATE,recordVersion=row["version_no"],filename=filename),ensure_ascii=False)))
            audit.record(db,action="export",actor=actor,target_type="verification",target_id=ident,client_ip=client_ip,
                         detail="正式 PDF 已生成",after=dict(fileId=file_id,filename=filename,sha256=digest,template=TEMPLATE))
        return final,filename
    except Exception as exc:
        for path in (temporary,final):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass  # 保留原始失败原因；临时文件从未对外索引。
        audit.record(db,action="export",result="failed",actor=actor,target_type="verification",target_id=ident,
                     client_ip=client_ip,detail="PDF 生成失败，可重试；错误类型："+type(exc).__name__)
        if isinstance(exc,ExportError):
            raise
        raise ExportError("PDF 生成失败，记录仍保持已确认状态。请检查本地依赖、字体与存储后重试") from exc
