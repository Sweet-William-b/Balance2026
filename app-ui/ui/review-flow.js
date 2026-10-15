/* 判定依据、电子确认、差异核实及受控更正。所有状态变更由服务端重新校验。 */
'use strict';
window.ReviewFlow = (() => {
  const q = id => document.getElementById(id);
  const node = (tag,text,cls) => { const n=document.createElement(tag); if(text!=null)n.textContent=text;if(cls)n.className=cls;return n; };
  const statusNames={draft:'草稿',pending_review:'待复核',rejected:'已退回',confirmed:'已确认并锁定'};
  const outcomes={pass:'合格',fail:'不合格',undetermined:'无法判定'};
  const releases={usable:'符合可使用条件',unusable:'不可使用',undetermined:'条件未完整确认'};
  const actions={create:'建立草稿',edit:'修改',submit:'提交',resubmit:'重新提交',reject:'退回',confirm:'确认锁定',correct:'受控更正'};
  const time=iso=>iso?new Date(iso).toLocaleString('zh-CN',{hour12:false}):'—';
  const guarded=fn=>async e=>{try{await fn(e);}catch(err){Workbench.message(err.message,true);}};
  function button(text,fn,primary=false){const b=node('button',text,`btn ${primary?'btn-primary':'btn-ghost'}`);b.type='button';b.addEventListener('click',guarded(fn));return b;}
  async function request(path,body){const r=await apiFetch(path,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw new Error(data.message||`请求失败 ${r.status}`);return data;}
  function focus(field){let target;if(field.startsWith('measurement:'))target=q('review-rows').querySelector(`tr[data-seq="${Number(field.split(':')[1])}"]`);else target=q(({configuration:'config-bar',video:'video-card',operator:'f-operator',identity:'f-identity-note',startTime:'f-date',department:'f-department',extras:'extra-details',remark:'f-remark',measurements:'review-rows'})[field]||'measurement-review');if(target){target.scrollIntoView({behavior:'smooth',block:'center'});target.classList.add('attention');setTimeout(()=>target.classList.remove('attention'),1800);}}
  function markDirty(){q('decision-saved-note').textContent='有未保存修改：下方判定仍基于上次保存内容，请保存并更新判定。';q('decision-saved-note').classList.add('is-dirty');}
  function modal({title,description,label='操作意见',initial='',required=true,submit='确认',send}){
    q('flow-dialog-title').textContent=title;q('flow-dialog-description').textContent=description;q('flow-reason-label').textContent=label;
    q('flow-dialog-reason').value=initial;q('flow-dialog-reason').required=required;q('flow-dialog-confirm').checked=false;
    q('flow-dialog-error').className='notice is-hidden';q('flow-dialog-submit').textContent=submit;q('flow-dialog-submit').disabled=false;
    q('flow-dialog-form').onsubmit=async e=>{e.preventDefault();const b=q('flow-dialog-submit');b.disabled=true;try{const data=await send(q('flow-dialog-reason').value.trim());Workbench.accept(data);q('flow-dialog').close();Workbench.message(`${submit}已完成，当前状态：${statusNames[data.status]}。`);}catch(err){q('flow-dialog-error').textContent=err.message;q('flow-dialog-error').className='notice';}finally{b.disabled=false;}};
    q('flow-dialog').showModal();
  }
  async function currentSaved(){if(Workbench.dirty)await Workbench.save();return Workbench.record;}
  async function submitRecord(){const d=await currentSaved();if(d.evaluation.blockers.length){focus(d.evaluation.blockers[0].field);throw new Error('仍有提交检查项未完成，请处理页面列出的原因。');}
    modal({title:'校验人员电子确认并提交',description:`记录 ${d.recordNo}，测量${outcomes[d.overallResult]}；校验当日${releases[d.dailyReleaseStatus]}。提交后进入复核队列。`,label:'提交说明（可选）',required:false,submit:'确认提交',send:reason=>request(`/api/records/${d.id}/submit`,{version:d.version,operatorConfirmed:true,reason})});}
  async function reviewRecord(decision){const d=Workbench.record;modal({title:decision==='confirm'?'复核确认并锁定':'退回校验人员',description:decision==='confirm'?`记录 ${d.recordNo}：测量${outcomes[d.overallResult]}，校验当日${releases[d.dailyReleaseStatus]}。确认后记录锁定，后续更正需申请关联版本。`:'退回后校验人员可以修改，修改及重新提交都会保留版本痕迹。',label:decision==='confirm'?'复核意见':'退回原因（必填）',required:decision!=='confirm',submit:decision==='confirm'?'确认并锁定':'确认退回',send:reason=>request(`/api/records/${d.id}/review`,{version:d.version,decision,reason,reviewerConfirmed:true})});}
  async function requestIdentity(){const d=await currentSaved();modal({title:'申请人员/设备差异核实',description:'核实申请将进入复核人员待处理列表。请确认已保存具体差异说明；授权通过前无法直接提交复核。',label:'核实申请说明（请先在人员差异核实说明中保存）',required:false,submit:'发送核实申请',send:()=>request(`/api/records/${d.id}/identity-request`,{version:d.version})});}
  function authorizeIdentity(decision){const d=Workbench.record;modal({title:decision==='approve'?'确认人员/设备差异核实通过':'差异核实退回',description:decision==='approve'?'授权仅适用于当前视频、人员、设备和核实说明；这些内容改变后需要重新核实。':'请填写无法核实或需要补充的内容，校验人员可补充说明后再次申请。',label:'核实结论（必填）',submit:decision==='approve'?'确认核实通过':'退回核实申请',send:reason=>request(`/api/records/${d.id}/identity-authorize`,{version:d.version,reason,decision,reviewerConfirmed:true})});}
  function requestCorrection(){const d=Workbench.record;modal({title:'申请受控更正',description:'原记录保持锁定。复核批准后建立关联更正草稿，由原校验人员重新核对、提交并复核。',label:'更正原因（必填）',submit:'提交更正申请',send:reason=>request(`/api/records/${d.id}/corrections`,{version:d.version,reason})});}
  function decideCorrection(c,decision){modal({title:decision==='approve'?'批准受控更正':'驳回更正申请',description:`原记录 ${Workbench.record.recordNo}。申请原因：${c.reason}。${decision==='approve'?'批准后创建更正草稿，原记录不被覆盖。':''}`,label:'审批意见（必填）',submit:decision==='approve'?'批准并建立更正草稿':'驳回申请',send:reason=>request(`/api/corrections/${c.id}/decision`,{decision,reason,reviewerConfirmed:true})});}
  function render(d){const e=d.evaluation;if(!e)return;
    q('new-record-title').textContent=`校验记录 · ${statusNames[d.status]}`;q('review-detail-title').textContent=`${d.recordNo} · ${statusNames[d.status]}`;
    const frozen=d.configuration;const person=d.operatorDetails?.display_name||d.operatorSignature?.display_name||d.operatorId||'待确认';
    q('review-record-summary').textContent=`天平 ${frozen?.balance_serial_no||'—'} · ${d.department||'科室待填写'} · 砝码套 ${frozen?.weight_set_no||'—'} · 校验人员 ${person} · 配置 ${frozen?.rule_version||'—'}`;
    const context=q('record-context');context.replaceChildren();
    [`校验人员：${person}；视频识别工号：${d.recognizedOperatorCode||'未识别'}；科室：${d.department||'未填写'}`,
      `开始拍摄时间：${time(d.videoStartedAt)}；${d.videoStartConfirmed?'已人工确认':'尚未确认'}`,
      `记录备注：${d.remark||'无'}`,`人员/设备差异说明：${d.identityNote||'无'}`].forEach(t=>context.append(node('p',t)));
    if(frozen){context.append(node('p',`天平 ${frozen.balance_serial_no} · ${frozen.balance_model||'型号未填写'}；台账版本 ${frozen.balance_config_version}，生效时间 ${time(frozen.balance_effective_at)}`));
      frozen.ranges.forEach(r=>context.append(node('p',`量程 ${r.range_index}：Max ${r.max_value_g} g；分度值 d ${r.division_mg} mg`)));
      context.append(node('p',`砝码套 ${frozen.weight_set_no||'未选择'}；版本 ${frozen.weight_set_config_version||'—'}，生效时间 ${time(frozen.weight_set_effective_at)}；判定规则 ${frozen.rule_version}`));}
    const summary=q('decision-summary');summary.replaceChildren();
    [['测量总体结论',outcomes[e.overallResult],e.overallResult],['校验当日放行条件',releases[e.dailyReleaseStatus],e.dailyReleaseStatus==='usable'?'pass':e.dailyReleaseStatus==='unusable'?'fail':'undetermined'],['记录状态',statusNames[d.status],d.status==='confirmed'?'pass':'undetermined']].forEach(([k,v,state])=>{const box=node('div',null,`decision-box is-${state}`);box.append(node('span',k),node('strong',v));summary.append(box);});
    q('decision-saved-note').textContent=d.status==='confirmed'?`规则 ${e.ruleVersion}；结论已随复核确认冻结，锁定时间 ${time(d.lockedAt)}。`:'判定依据已保存的核对数据；可使用条件需经复核确认后生效，修改后请保存更新。';q('decision-saved-note').classList.remove('is-dirty');
    const blockers=q('submission-blockers');blockers.replaceChildren();e.blockers.forEach(b=>{const li=node('li');li.append(button(b.message,()=>focus(b.field)));blockers.append(li);});
    const reason=q('record-return-reason');reason.className=d.rejectReason?'notice':'notice is-hidden';reason.textContent=d.rejectReason?'复核退回原因：'+d.rejectReason:'';
    q('measurement-exception-note').value=d.measurementExceptionNote||'';q('pending-amendment-reason').value='';q('pending-amendment-field').hidden=!(SESSION.role==='operator'&&d.status==='pending_review');
    const identity=q('identity-review-panel'),review=e.identityReview||{};identity.replaceChildren();identity.hidden=!review.required;
    if(review.required){identity.append(node('b','人员/设备差异核实'),node('p',review.reasons.join('；')));if(review.authorized)identity.append(node('p',`已授权核实：${review.authorizationReason} · ${time(review.authorizedAt)}`));else if(review.authorizationReason)identity.append(node('p','核实意见：'+review.authorizationReason));
      if(SESSION.role==='operator'&&['draft','rejected'].includes(d.status)&&!review.authorized){if(review.requestedAt)identity.append(node('p','已申请，等待复核人员核实；补充差异说明后请重新申请。'));else identity.append(button('申请复核人员核实',requestIdentity));}
      if(SESSION.role==='reviewer'&&review.requestedAt){identity.append(button('核实通过',()=>authorizeIdentity('approve'),true),button('核实退回',()=>authorizeIdentity('reject')));}}
    const area=q('workflow-actions');area.replaceChildren();
    if(SESSION.role==='operator'&&['draft','rejected'].includes(d.status))area.append(button(d.status==='rejected'?'重新提交复核':'电子确认并提交复核',submitRecord,true));
    if(SESSION.role==='operator'&&d.status==='pending_review')area.append(node('p','已进入复核队列。可修改测量核对、现场状态和备注；需填写修改说明，保存后重新提交。'));
    if(SESSION.role==='reviewer'&&d.status==='pending_review')area.append(button('确认并锁定',()=>reviewRecord('confirm'),true),button('退回修改',()=>reviewRecord('reject')));
    if(SESSION.role==='operator'&&d.status==='confirmed'&&!d.relatedRecords.length&&!d.corrections.some(c=>c.status==='pending'))area.append(button('申请受控更正',requestCorrection));
    if(d.status==='confirmed'&&SESSION.permissions.includes('record.export_pdf'))area.append(button('导出正式 PDF',event=>RecordTools.exportPDF(d,event),true));
    q('electronic-signatures').textContent=`校验电子确认：${d.operatorSignature?`${d.operatorSignature.display_name} (${d.operatorSignature.login_name}) · ${time(d.operatorSignedAt)}`:'尚未提交'}；复核电子确认：${d.reviewerSignature?`${d.reviewerSignature.display_name} (${d.reviewerSignature.login_name}) · ${time(d.reviewedAt)}`:'尚未确认'}。`;
    renderCorrections(d);renderHistory(d);lock(d);
  }
  function lock(d){const own=SESSION.role==='operator',editable=own&&['draft','rejected','pending_review'].includes(d.status),constrained=d.status==='pending_review'||!!d.correctsId;
    ['f-operator','f-balance','f-weights','f-date','f-time','f-start-confirmed','f-department','btn-refresh-config'].forEach(id=>{q(id).disabled=!editable||constrained;});
    ['f-identity-note','f-remark','measurement-exception-note','pending-amendment-reason','btn-draft','btn-save-review'].forEach(id=>{q(id).disabled=!editable;});
    q('btn-draft').hidden=!own;q('btn-save-review').hidden=!own;
    q('review-rows').querySelectorAll('input,select').forEach(n=>{n.disabled=!editable;});q('extra-fields').querySelectorAll('select,textarea').forEach(n=>{n.disabled=!editable;});
    q('btn-pick').disabled=!own||['pending_review','confirmed'].includes(d.status)||!!d.correctsId;
    q('btn-run').disabled=!own||['pending_review','confirmed'].includes(d.status)||!!d.correctsId||!STATE.video;
  }
  function renderCorrections(d){const area=q('record-corrections');area.replaceChildren();if(d.correctsId){area.append(node('p','本记录为受控更正版本，沿用原视频及配置；原记录保持锁定。'));area.append(button('查看被更正的原记录',()=>Workbench.open(d.correctsId)));}
    d.relatedRecords.forEach(r=>{const p=node('p',`关联更正版本 ${r.record_no} · ${statusNames[r.status]} `);p.append(button('打开关联版本',()=>Workbench.open(r.id)));area.append(p);});
    d.corrections.forEach(c=>{const box=node('div',null,'correction-event');box.append(node('b',`更正申请 · ${{pending:'待审批',approved:'已批准',rejected:'已驳回'}[c.status]}`),node('p',`${c.requested_name||'—'} · ${time(c.requested_at)} · ${c.reason}`));if(c.decision_note)box.append(node('p','审批意见：'+c.decision_note));if(c.status==='pending'&&SESSION.role==='reviewer')box.append(button('批准更正',()=>decideCorrection(c,'approve'),true),button('驳回申请',()=>decideCorrection(c,'reject')));area.append(box);});
  }
  function renderHistory(d){const body=q('record-history');body.replaceChildren();d.history.forEach(h=>{const tr=node('tr');[`${h.version_no} / ${actions[h.change_type]||h.change_type}`,h.actor_name||'—',time(h.changed_at),h.reason||'—'].forEach(t=>tr.append(node('td',t)));const td=node('td');td.append(button('查看变更前后',async()=>{const data=await request(`/api/records/${d.id}/history/${h.id}`);let before=data.before_value,after=data.after_value;try{before=JSON.parse(before);after=JSON.parse(after);}catch{}q('history-content').textContent=JSON.stringify({动作:actions[h.change_type],说明:h.reason,变更前:before,变更后:after},null,2);q('history-dialog').showModal();}));tr.append(td);body.append(tr);});}
  function renderQueue(corrections){q('pending-corrections').hidden=!corrections.length;const body=q('correction-queue');body.replaceChildren();corrections.forEach(c=>{const tr=node('tr');[c.record_no,c.requested_name,c.reason,time(c.requested_at)].forEach(v=>tr.append(node('td',v||'—')));const td=node('td');td.append(button('查看原记录并审批',()=>Workbench.open(c.verification_id)));tr.append(td);body.append(tr);});}
  function init(){q('flow-dialog-cancel').addEventListener('click',()=>q('flow-dialog').close());q('history-close').addEventListener('click',()=>q('history-dialog').close());q('btn-review-back').addEventListener('click',()=>navigate(Workbench.currentKey||'review.pending'));}
  return {init,render,lock,markDirty,renderQueue,outcomes,releases,statusNames};
})();
