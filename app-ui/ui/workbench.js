/* 持久化工作台。业务数据来自已鉴权 API，HTML 只呈现核对与维护入口。 */
'use strict';
window.Workbench = (() => {
  let catalog = { balances: [], weightSets: [], people: [] };
  let record = null, users = [], editingPerson = null, editingBalance = null, editingWeights = null;
  let dirty = false, saving = false, refreshConfig = false;
  let currentKey = '';
  const q = id => document.getElementById(id);
  const value = id => q(id).value;
  const put = (id, v) => { q(id).value = v ?? ''; };
  const roleNames = { admin: '系统管理员', operator: '校验人员', reviewer: '复核确认人员' };
  const statusNames = { draft: '草稿', rejected: '已退回', pending_review: '待复核', confirmed: '已确认' };
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
  const localMinute = iso => { const d = iso ? new Date(iso) : new Date(); if (isNaN(d)) return ''; const pad = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  function message(text, error = false) {
    const n = q('workbench-message'); n.textContent = text; n.className = text ? `notice${error ? '' : ' is-info'}` : 'notice is-hidden';
  }
  async function request(url, body, method = 'POST') {
    const response = await apiFetch(url, body === undefined ? { cache: 'no-store' } : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await response.json(); if (!response.ok) throw new Error(data.message || `请求失败 ${response.status}`); return data;
  }
  const guarded = fn => async event => { try { await fn(event); } catch (err) { message(err.message, true); } };
  const on = (id, event, fn) => q(id).addEventListener(event, guarded(fn));
  function action(text, fn) { const b = node('button', text, 'btn btn-ghost'); b.type = 'button'; b.addEventListener('click', guarded(fn)); return b; }
  function cells(tr, values) { values.forEach(v => tr.appendChild(node('td', v ?? '—'))); }
  function options(select, rows, selected, label, prompt = '请选择') {
    select.replaceChildren(new Option(prompt, ''));
    rows.forEach(r => select.add(new Option(label(r), r.id)));
    if (selected && !rows.some(r => r.id === selected)) select.add(new Option('已停用或历史条目', selected));
    select.value = selected || '';
  }
  async function loadCatalog() {
    if (!SESSION.permissions.includes('verification.create') && !SESSION.permissions.includes('balance.manage')) return;
    catalog = await request('/api/catalog');
  }
  function fillSelects() {
    options(q('f-operator'), catalog.people, record?.operatorId || SESSION.user.id, p => `${p.display_name} · ${p.employee_code || p.login_name}`);
    options(q('f-balance'), catalog.balances.filter(b => b.status === 'active' || b.id === record?.balanceId), record?.balanceId, b => `${b.serial_no} · ${b.model || '参数待完善'}${b.status !== 'active' ? '（停用）' : ''}`);
    options(q('f-weights'), catalog.weightSets.filter(w => w.status === 'active' || w.id === record?.weightSetId), record?.weightSetId, w => `${w.set_no}${w.status !== 'active' ? '（停用）' : ''}`);
  }
  function updateConfigLabel() {
    const current = catalog.balances.find(b => b.id === value('f-balance'));
    const snapshot = record?.configuration;
    q('config-bar').textContent = snapshot && !refreshConfig && record.balanceId === value('f-balance')
      ? `已保存快照：${snapshot.balance_serial_no} · 规则 ${snapshot.rule_version || '—'} · ${(snapshot.weights || []).map(w => w.nominal_g+' g × 3').join(' / ')}${current && snapshot.rule_version !== current.rule_version ? '。台账已有新版本，原快照继续保留。' : ''}`
      : current ? `${current.serial_no} · 当前台账 v${current.config_version} · ${current.weights.map(w => w.nominal_g+' g × 3').join(' / ')}${current.configuration_ready ? '' : '。型号、科室、Max 或 d 待补充。'}` : '请选择受控天平与整盒砝码套装。';
  }
  function reset() {
    record = null; dirty = false; refreshConfig = false; STATE.runId = null;
    q('measurement-review').hidden = true; q('evidence-video').removeAttribute('src'); q('evidence-video').load();
    fillSelects(); ['f-department','f-date','f-time','f-identity-note','measurement-exception-note','pending-amendment-reason'].forEach(id => put(id,'')); put('f-remark','无');
    q('f-start-confirmed').checked = false; q('draft-label').textContent = '尚未保存草稿'; updateConfigLabel();
    q('new-record-title').textContent='新建校验';q('view-new').querySelectorAll('.form-grid input,.form-grid select,.check-field input,#btn-refresh-config,#btn-draft').forEach(n=>{n.disabled=false;});q('btn-draft').hidden=SESSION.role!=='operator';
    q('btn-pick').disabled=SESSION.role!=='operator';
  }
  function fields() {
    const date = value('f-date'), time = value('f-time');
    return { version: record?.version, operatorId: value('f-operator'), balanceId: value('f-balance') || null,
      weightSetId: value('f-weights') || null, department: value('f-department'), videoStartedAt: date && time ? `${date}T${time}:00+08:00` : null,
      videoStartConfirmed: q('f-start-confirmed').checked, identityNote: value('f-identity-note'), remark: value('f-remark'),
      measurementExceptionNote:value('measurement-exception-note'),amendmentReason:value('pending-amendment-reason'),refreshConfig };
  }
  function measurementPayload() {
    return [...q('review-rows').children].map(tr => ({ seq: Number(tr.dataset.seq), candidateId: tr.querySelector('[data-field=candidate]').value || null,
      display: tr.querySelector('[data-field=display]').value || null, unit: tr.querySelector('[data-field=unit]').value || null,
      offset: tr.querySelector('[data-field=offset]').value || null, reviewed: tr.querySelector('[data-field=reviewed]').checked,
      changeReason: tr.querySelector('[data-field=reason]').value }));
  }
  async function save() {
    if (STATE.sampleMode) throw new Error('示例数据仅供查看，请清除示例后新建校验');
    if (STATE.running) throw new Error('请等待识别完成或中止后再保存');
    if (saving) throw new Error('正在保存，请稍候');
    saving = true;
    try {
      const body = fields();
      if (record) { body.measurements = measurementPayload(); body.extras = {}; q('extra-fields').querySelectorAll('select').forEach(s => { body.extras[s.dataset.field] = s.value || null; }); }
      if(record)body.extras.abnormal_note=q('extra-fields').querySelector('textarea').value;
      const saved = await request(record ? `/api/records/${record.id}` : '/api/records', body, record ? 'PATCH' : 'POST');
      paintRecord(saved); dirty = false; refreshConfig = false;
      message(`草稿已保存：${record.recordNo} · 版本 ${record.version}。可从「我的记录」继续。`); return saved;
    } finally { saving = false; }
  }
  function paintRecord(data) {
    record = data; STATE.runId = data.latestRunId; fillSelects();
    put('f-department',data.department); put('f-identity-note',data.identityNote); put('f-remark',data.remark);
    const started = data.videoStartedAt ? localMinute(data.videoStartedAt).split('T') : [];
    put('f-date',started[0]); put('f-time',started[1]); q('f-start-confirmed').checked = data.videoStartConfirmed;
    q('draft-label').textContent = `${data.recordNo} · 草稿版本 ${data.version} · 模板 SRS-1.0`;
    q('measurement-review').hidden = false;
    q('draft-warnings').replaceChildren(...data.warnings.map(w => node('li',w)));
    const video = q('evidence-video');
    if (data.videoUrl && video.getAttribute('src') !== data.videoUrl) { video.src = data.videoUrl; video.load(); }
    if (!data.videoUrl && video.getAttribute('src')) { video.removeAttribute('src'); video.load(); }
    video.hidden = !data.videoUrl;
    q('review-video-note').textContent = data.videoUrl ? `视频证据已保存，可定位回看。片长 ${Number(data.videoInfo.duration || 0).toFixed(1)} 秒。` : '视频在开始识别时复制保存；已有草稿可先核对信息。';
    renderMeasurements(); renderExtras(); updateConfigLabel();
    ReviewFlow.render(data);
    q('btn-next').disabled = false;
  }
  function renderMeasurements() {
    const list = q('review-rows'); list.replaceChildren();
    const editable = SESSION.role === 'operator' && ['draft','rejected','pending_review'].includes(record.status);
    record.measurements.forEach(m => {
      const tr = node('tr'); tr.dataset.seq = m.seq;
      const range=record.configuration?.ranges.find(r=>r.source_range_id===m.rangeId);
      cells(tr,[`${m.group} / ${m.index}`,`${m.standard??'—'} g / ${range?'量程 '+range.range_index:'待确认'}`]);
      const labels = { candidate: '视觉候选', display: '显示示值', unit: '单位', offset: '视频秒数', reviewed: '已核对', reason: '修正原因' };
      const addControl = (type, key, val) => { const td = node('td'); const input = node(type === 'select' ? 'select' : 'input'); if (type !== 'select') input.type = type; input.dataset.field = key; input.setAttribute('aria-label',`第 ${m.seq} 次${labels[key]}`); if (type === 'checkbox') input.checked = val; else input.value = val ?? ''; input.disabled = !editable; td.appendChild(input); tr.appendChild(td); return input; };
      const choose = addControl('select','candidate',''); choose.add(new Option('人工补充 / 未分配',''));
      record.candidates.forEach(c => choose.add(new Option(`${c.candidate_id} · ${c.display_value ?? '—'} ${c.display_unit || '?'} · ${Number(c.timestamp).toFixed(1)}s`,c.candidate_id)));
      choose.value = m.candidateId || '';
      const display = addControl('text','display',m.display); display.inputMode = 'decimal';
      const unit = addControl('select','unit',''); ['', 'g','mg'].forEach(u => unit.add(new Option(u || '待核对',u))); unit.value = m.unit || '';
      const computed=record.evaluation.items.find(v=>v.seq===m.seq)||{};
      const basis=node('td',null,'decision-basis');basis.append(node('strong',computed.normalizedG??'—'),node('span',`${computed.lowerG??'—'} ～ ${computed.upperG??'—'}`),node('small',`偏差 ${computed.deviationMg??'—'} mg`));tr.append(basis);
      const state=node('td');state.append(node('span',ReviewFlow.outcomes[computed.judgement]||'无法判定',`badge ${computed.judgement==='pass'?'badge-ok':computed.judgement==='fail'?'badge-red':'badge-amber'}`));state.title=(computed.reasons||[]).join('；');tr.append(state);
      const offset = addControl('number','offset',m.offset); offset.min = '0'; offset.step = '0.001';
      const evidenceTime = node('td', `${m.measurementDatetime ? new Date(m.measurementDatetime).toLocaleString('zh-CN',{hour12:false}) : '起始时间待确认'} / ${m.confidence == null ? '—' : Math.round(m.confidence*100)+'%'}`); tr.appendChild(evidenceTime);
      const reviewed = addControl('checkbox','reviewed',m.reviewed);
      addControl('text','reason',m.changeReason);
      const evidence = node('td');
      evidence.append(action('定位',() => { if (offset.value !== '' && record.videoUrl) { q('evidence-video').currentTime = Number(offset.value); q('evidence-video').scrollIntoView({block:'center',behavior:'smooth'}); } }));
      const details = node('details'); details.append(node('summary','原始证据'));
      const text = { originalDisplay: m.originalDisplay, originalUnit: m.originalUnit, ...m.evidence };
      details.append(node('pre',JSON.stringify(text,null,2))); evidence.append(details); tr.appendChild(evidence);
      choose.addEventListener('change',() => { const c = record.candidates.find(c => c.candidate_id === choose.value); if(c) { display.value = c.display_value ?? ''; unit.value = c.display_unit || ''; offset.value = c.display_reading_timestamp ?? c.timestamp ?? ''; } reviewed.checked = false; dirty = true; });
      [display,unit,offset].forEach(n => n.addEventListener('change',() => { reviewed.checked = false; }));
      list.appendChild(tr);
    });
  }
  function renderExtras() {
    const fields = q('extra-fields'); fields.replaceChildren();
    const definitions = [ ['inner_calib_method','内部校正方式', [['automatic','自动'],['manual','手动'],['NA','不适用']]], ['inner_calib_result','内部校正结果',[['pass','通过'],['fail','未通过'],['na','不适用']]], ['cleanliness','清洁状态',[['ok','正常'],['abnormal','异常']]], ['level_status','水平状态',[['ok','正常'],['abnormal','异常']]] ];
    definitions.forEach(([key,title,choices]) => { const label=node('label',null,'field'); label.append(node('span',title)); const s=node('select'); s.dataset.field=key;s.setAttribute('aria-label',title); s.add(new Option('待核对','')); choices.forEach(([v,t]) => s.add(new Option(t,v))); s.value=record.extras[key] || ''; s.disabled=SESSION.role!=='operator'; label.append(s); fields.append(label); });
    const external=node('div',null,'field');external.append(node('span','外部校验结果（由九次测量汇总）'),node('b',ReviewFlow.outcomes[record.overallResult]));fields.append(external);
    const label=node('label',null,'field');label.append(node('span','异常或处置说明（异常时必填，也可填写记录备注）'));const note=node('textarea');note.rows=2;note.maxLength=2000;note.value=record.extras.abnormal_note||'';label.append(note);fields.append(label);
  }
  async function open(id, move = true) {
    if (STATE.running && id !== record?.id) throw new Error('识别运行期间请保留当前草稿');
    if (dirty) await save();
    const data = await request(`/api/records/${id}`); paintRecord(data); dirty=false;message('');
    renderResult(null); renderIdentity(null); q('btn-next').disabled=false;
    STATE.sampleMode=false; q('btn-sample').textContent='载入示例数据';
    if (move&&SESSION.role==='reviewer') {
      q('view-records').hidden=true;q('view-review-detail').hidden=false;q('review-detail-host').append(q('measurement-review'));el.viewNew.hidden=true;
      el.crumbCurrent.textContent='复核记录详情';document.title='复核记录详情 · 电子天平日常校验';
    } else if(move) goTo('workbench.new');
    STATE.video = data.videoInfo?.path ? data.videoInfo : null;
    renderVideo(STATE.video);
    if (data.runStatus !== 'running') setPhase(data.runStatus === 'done' ? 'done' : STATE.video ? 'ready' : 'idle');
    if (data.runStatus === 'done') await loadResult();
    ReviewFlow.lock(data);
  }
  async function reload() { if(record) { const data=await request(`/api/records/${record.id}`); paintRecord(data); dirty=false; } }
  async function listRecords() { return RecordTools.records(currentKey); }
  async function listUsers() {
    users=(await request('/api/users')).users; const body=q('user-list');body.replaceChildren();
    users.forEach(p=>{const tr=node('tr');cells(tr,[p.login_name,p.display_name,p.employee_code,p.department,roleNames[p.role],p.active?'在用':'停用']);const td=node('td');td.append(action('编辑',()=>editPerson(p)),action('重置密码',()=>resetPasswordDialog(p)));tr.append(td);body.append(tr);});
  }
  function resetPasswordDialog(person) {
    const dialog=q('password-reset-dialog'),form=q('password-reset-form'),error=q('password-reset-error');
    form.reset();error.className='notice is-hidden';
    q('password-reset-target').textContent=`${person.display_name}（${person.login_name}）。重置后该账户的全部旧会话立即失效，登录后会提示修改密码。${person.id===SESSION.user.id?'这是当前账户，保存后需要重新登录。':''}`;
    form.onsubmit=async event=>{
      event.preventDefault();const submit=q('password-reset-submit');submit.disabled=true;
      try {
        await request(`/api/users/${person.id}/password`,{newPassword:value('password-reset-new'),confirmPassword:value('password-reset-repeat'),resetConfirmed:q('password-reset-confirm').checked});
        dialog.close();
        if(person.id===SESSION.user.id){location.replace('/login.html');return;}
        await listUsers();message(`已重置 ${person.login_name} 的密码，该账户的旧会话已失效。`);
      } catch(err) {error.textContent=err.message;error.className='notice';}
      finally {submit.disabled=false;}
    };
    dialog.showModal();
  }
  function editPerson(p=null) {
    editingPerson=p;q('person-form').reset();q('person-form').hidden=false;q('person-title').textContent=p?'编辑人员':'新增人员';
    put('p-login',p?.login_name);q('p-login').disabled=!!p; put('p-name',p?.display_name);put('p-code',p?.employee_code);put('p-department',p?.department);put('p-role',p?.role||'operator');put('p-status',p?.status||'active');q('p-password-field').hidden=!!p;q('p-password').required=!p;
  }
  async function paintCatalog() {
    await loadCatalog();const body=q('balance-list-table');body.replaceChildren();
    catalog.balances.forEach(b=>{const tr=node('tr');cells(tr,[`${b.serial_no} / ${b.model||'待完善'}`,b.department,b.ranges.map(r=>`R${r.range_index}: ${r.max_value_g} g / ${r.division_mg} mg`).join('；')||'Max 与 d 待补充',b.weights.map(w=>w.nominal_g).join(' / '),`v${b.config_version} · ${b.status==='active'?'在用':'停用'}${b.configuration_ready?'':' · 配置不完整'}`]);const td=node('td');td.append(action('维护',()=>editBalance(b)));tr.append(td);body.append(tr);});
    const list=q('weight-set-list');list.replaceChildren();catalog.weightSets.forEach(w=>{const tr=node('tr');cells(tr,[w.set_no,w.items.map(i=>i.nominal_g).join(' / '),`v${w.config_version} · ${w.status==='active'?'在用':'停用'}`]);const td=node('td');td.append(action('维护',()=>editWeights(w)));tr.append(td);list.append(tr);});
  }
  function editBalance(b=null) {
    editingBalance=b;q('balance-form').reset();q('balance-form').hidden=false;
    put('b-no',b?.serial_no);put('b-model',b?.model);put('b-department',b?.department);put('b-range-type',b?.range_type||'single');
    for(let i=1;i<=2;i++){const r=b?.ranges.find(r=>r.range_index===i);put('b-max'+i,r?.max_value_g);put('b-d'+i,r?.division_mg);}
    put('b-internal',b?.internal_calib_method||'NA');put('b-effective',localMinute());q('b-disabled').checked=b?.status==='disabled';
    const box=q('balance-weights');box.replaceChildren();
    for(let i=0;i<3;i++){const row=node('div',null,'weight-config');const label=node('label',null,'field');label.append(node('span',`标准砝码 ${i+1}（g）`));const input=node('input');input.type='number';input.step='any';input.min='0';input.required=true;input.id=`b-weight${i}`;input.value=b?.weights[i]?.nominal_g??'';label.append(input);row.append(label);const rl=node('label',null,'field');rl.append(node('span','归属量程'));const select=node('select');select.id=`b-weight-range${i}`;select.add(new Option('量程 1','1'));select.add(new Option('量程 2','2'));select.value=String(b?.ranges.find(r=>r.id===b?.weights[i]?.range_id)?.range_index||1);rl.append(select);row.append(rl);box.append(row);}
    q('balance-form').scrollIntoView({block:'center',behavior:'smooth'});
  }
  function editWeights(w=null) {editingWeights=w;q('weights-form').reset();q('weights-form').hidden=false;put('w-no',w?.set_no);put('w-values',w?.items.map(i=>i.nominal_g).join(', '));put('w-effective',localMinute());q('w-disabled').checked=w?.status==='disabled';}
  function confirmDisable(kind,number) {
    const dialog=q('catalog-disable-dialog');q('catalog-disable-description').textContent=`将停用${kind} ${number}。新校验及未确认记录的提交会受影响，已确认记录保留原配置与判定。`;
    q('catalog-disable-confirm').checked=false;
    return new Promise(resolve=>{let accepted=false;q('catalog-disable-form').onsubmit=e=>{e.preventDefault();accepted=true;dialog.close();};q('catalog-disable-cancel').onclick=()=>dialog.close();dialog.onclose=()=>resolve(accepted);dialog.showModal();});
  }
  function accountDialog(admin) {
    const dialog=q('account-dialog'),box=q('account-dialog-fields');box.replaceChildren();q('account-dialog-error').className='notice is-hidden';q('account-dialog-title').textContent=admin?'创建首位管理员':'修改本人密码';
    const inputs=admin?[['loginName','管理员登录名','text'],['displayName','姓名','text'],['password','密码：至少 8 位，含字母和数字','password']]:[['currentPassword','当前密码','password'],['newPassword','新密码：至少 8 位，含字母和数字','password']];
    inputs.forEach(([key,title,type])=>{const label=node('label',null,'field');label.append(node('span',title));const input=node('input');input.name=key;input.type=type;input.required=true;input.autocomplete=key==='currentPassword'?'current-password':'new-password';label.append(input);box.append(label);});
    q('account-dialog-form').onsubmit=async e=>{e.preventDefault();const submit=e.submitter;submit.disabled=true;try{const body=Object.fromEntries(new FormData(e.currentTarget));await request(admin?'/api/bootstrap/admin':'/api/me/password',body);dialog.close();if(admin)q('btn-admin-init').hidden=true;else q('default-pwd-warning').classList.add('is-hidden');message(admin?'管理员已创建。退出当前账户后使用新管理员登录，可新增复核人员。':'密码已修改，其他会话已退出。');}catch(err){q('account-dialog-error').textContent=err.message;q('account-dialog-error').className='notice';}finally{submit.disabled=false;}};dialog.showModal();
  }
  async function init(session) {
    await loadCatalog();reset();q('btn-admin-init').hidden=!session.bootstrapAdminAllowed;
    ReviewFlow.init();RecordTools.init();
    q('btn-sample').hidden=!SESSION.permissions.includes('verification.create');
    on('btn-password','click',()=>accountDialog(false));on('btn-admin-init','click',()=>accountDialog(true));on('account-dialog-cancel','click',()=>q('account-dialog').close());
    on('password-reset-cancel','click',()=>q('password-reset-dialog').close());
    q('password-reset-dialog').addEventListener('close',()=>q('password-reset-form').reset());
    on('btn-new-record','click',async()=>{if(STATE.running)throw new Error('请先完成当前识别');if(dirty)await save();STATE.video=null;STATE.sampleMode=false;clearAll();reset();goTo('workbench.new');});
    on('btn-reload-records','click',listRecords);on('btn-save-review','click',save);
    on('btn-reload-draft','click',async()=>{if(dirty && !window.confirm('将放弃本页尚未保存的修改，重新载入服务端已保存版本。确定继续吗？'))return;await reload();message('已重新载入保存的草稿版本。');});
    on('btn-refresh-config','click',()=>{refreshConfig=true;dirty=true;ReviewFlow.markDirty();updateConfigLabel();message('下次保存将按拍摄时间加载适用版本并建立配置快照，原快照保留；九次测量需重新核对。');});
    ['f-operator','f-balance','f-weights','f-department','f-date','f-time','f-start-confirmed','f-identity-note','f-remark'].forEach(id=>on(id,'change',()=>{dirty=true;ReviewFlow.markDirty();if(id==='f-balance'){const b=catalog.balances.find(b=>b.id===value(id));if(b)put('f-department',b.department);updateConfigLabel();}}));
    q('measurement-review').addEventListener('input',()=>{dirty=true;ReviewFlow.markDirty();});q('measurement-review').addEventListener('change',()=>{dirty=true;ReviewFlow.markDirty();});
    window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
    on('btn-new-user','click',()=>editPerson());on('btn-person-cancel','click',()=>{q('person-form').hidden=true;});
    on('person-form','submit',async e=>{e.preventDefault();const body={loginName:value('p-login'),displayName:value('p-name'),employeeCode:value('p-code'),department:value('p-department'),role:value('p-role'),status:value('p-status'),password:value('p-password')};await request(editingPerson?`/api/users/${editingPerson.id}`:'/api/users',body,editingPerson?'PATCH':'POST');q('person-form').hidden=true;await listUsers();message('人员账户已保存。');});
    on('btn-new-balance','click',()=>editBalance());on('btn-balance-cancel','click',()=>{q('balance-form').hidden=true;});
    on('balance-form','submit',async e=>{e.preventDefault();const dual=value('b-range-type')==='dual';const body={version:editingBalance?.config_version,serialNo:value('b-no'),model:value('b-model'),department:value('b-department'),rangeType:value('b-range-type'),internalCalibration:value('b-internal'),effectiveAt:value('b-effective')+':00+08:00',disabled:q('b-disabled').checked,ranges:[1,...(dual?[2]:[])].map(i=>({maxG:value('b-max'+i),divisionMg:value('b-d'+i)})),weights:[0,1,2].map(i=>({nominalG:value('b-weight'+i),rangeIndex:Number(value('b-weight-range'+i))}))};if(body.disabled&&editingBalance?.status!=='disabled'&&!await confirmDisable('天平',body.serialNo))return;await request(editingBalance?`/api/balances/${editingBalance.id}`:'/api/balances',body,editingBalance?'PATCH':'POST');q('balance-form').hidden=true;await paintCatalog();message('天平配置版本已保存。');});
    on('btn-new-weights','click',()=>editWeights());on('btn-weights-cancel','click',()=>{q('weights-form').hidden=true;});
    on('weights-form','submit',async e=>{e.preventDefault();const body={version:editingWeights?.config_version,setNo:value('w-no'),nominalsG:value('w-values').split(/[,，\s]+/).filter(Boolean),effectiveAt:value('w-effective')+':00+08:00',disabled:q('w-disabled').checked};if(body.disabled&&editingWeights?.status!=='disabled'&&!await confirmDisable('砝码套装',body.setNo))return;await request(editingWeights?`/api/weight-sets/${editingWeights.id}`:'/api/weight-sets',body,editingWeights?'PATCH':'POST');q('weights-form').hidden=true;await paintCatalog();message('整盒砝码套装已保存。');});
  }
  function navigate(key) {
    currentKey=key;RecordTools.route(key);q('view-audit').hidden=key!=='config.audit';q('view-review-detail').hidden=true;
    if(key==='workbench.new')q('review-anchor').after(q('measurement-review'));
    q('view-records').hidden=!['workbench.overview','workbench.mine','review.pending','review.all'].includes(key);q('view-users').hidden=key!=='config.users';q('view-catalog').hidden=key!=='config.balance';
    q('btn-new-record').hidden=SESSION.role!=='operator';
    const task=key==='config.audit'?RecordTools.audit:key==='config.users'?listUsers:key==='config.balance'?paintCatalog:['workbench.overview','workbench.mine','review.pending','review.all'].includes(key)?listRecords:null;
    q('records-title').textContent=({'workbench.overview':'工作台概览','workbench.mine':'我的记录','review.pending':'待复核记录','review.all':'全部已提交记录'})[key]||'我的记录';
    q('record-list-title').textContent=key==='review.pending'?'待复核与待核实记录':SESSION.role==='reviewer'?'已提交记录':'校验记录与草稿';
    if(task) task().catch(err=>message(err.message,true));
  }
  async function picked() { if(record?.videoUrl) {if(dirty)await save();reset();message('已新建校验；原草稿与视频仍保存在「我的记录」。');} STATE.runId=null; }
  function setRunning(running) {
    q('view-new').querySelectorAll('.form-grid input,.form-grid select,.check-field input,#btn-refresh-config,#btn-save-review,#btn-draft,.review-table input,.review-table select').forEach(n => { n.disabled=running; });
    if(!running&&record)ReviewFlow.lock(record);
  }
  function accept(data){paintRecord(data);dirty=false;refreshConfig=false;}
  return { init, navigate, reset, save, open, reload, picked, message, setRunning, accept, get currentKey(){return currentKey;}, get record(){return record;}, get dirty(){return dirty;} };
})();
