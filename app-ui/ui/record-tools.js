/* 记录组合查询、正式 PDF 下载与管理员审计查询。筛选范围仍由服务端控制。 */
'use strict';
window.RecordTools = (() => {
  const q=id=>document.getElementById(id);
  const node=(tag,text)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;return n;};
  const time=v=>v?new Date(v).toLocaleString('zh-CN',{hour12:false}):'—';
  const actions={login:'登录',import:'导入',correct:'修正',submit:'提交',review:'复核',config_change:'配置变更',export:'导出',controlled_correction:'受控更正',access_denied:'越权访问'};
  const results={success:'成功',failed:'失败',denied:'拒绝'};
  const recordStates=new Map();let activeKey='',generation=0,recordsState=null;
  const auditState={filters:new URLSearchParams(),page:1,size:20};
  const guarded=fn=>async e=>{try{await fn(e);}catch(err){Workbench.message(err.message,true);}};
  const on=(id,event,fn)=>q(id).addEventListener(event,guarded(fn));
  async function request(url){const response=await apiFetch(url,{cache:'no-store'});const data=await response.json();if(!response.ok)throw new Error(data.message||`请求失败 ${response.status}`);return data;}
  function route(key){activeKey=key;generation++;}
  function capture(id){const params=new URLSearchParams();for(const [k,v] of new FormData(q(id)))if(v)params.append(k,v);return params;}
  function restore(id,params){q(id).reset();q(id).querySelectorAll('[name]').forEach(el=>{if(el.multiple)[...el.options].forEach(o=>{o.selected=params.getAll(el.name).includes(o.value);});else el.value=params.get(el.name)||'';});}
  function fill(id,rows,prompt){const select=q(id);select.replaceChildren();if(prompt)select.add(new Option(prompt,''));rows.forEach(r=>select.add(new Option(r.label,r.id)));}
  function fillRecordFilter(id,rows,state,name,prompt){
    const labels=state.labels||(state.labels=new Map());
    rows.forEach(r=>labels.set(name+':'+r.id,r.label));
    const visible=[...rows];
    state.filters.getAll(name).forEach(id=>{if(!visible.some(r=>r.id===id))visible.push({id,label:`${labels.get(name+':'+id)||id}（当前范围无记录）`});});
    fill(id,visible,prompt);
  }
  function query(state){const params=new URLSearchParams(state.filters);params.set('page',state.page);params.set('pageSize',state.size);return params;}
  function pages(prefix,state,data){state.page=data.page;const total=Math.max(1,Math.ceil(data.total/data.pageSize));q(prefix+'-page').textContent=`第 ${data.page} / ${total} 页`;q(prefix+'-prev').disabled=data.page<=1;q(prefix+'-next').disabled=data.page>=total;q(prefix+'-size').value=String(state.size);}
  function placeholder(id,text,span){const tr=node('tr'),td=node('td',text);td.colSpan=span;tr.append(td);q(id).replaceChildren(tr);}
  function busy(prefix){q(prefix+'-prev').disabled=true;q(prefix+'-next').disabled=true;}
  async function records(key,refreshOptions=true){
    const ticket=++generation;
    if(!recordStates.has(key))recordStates.set(key,{filters:new URLSearchParams(),page:1,size:20});
    recordsState=recordStates.get(key);const state=recordsState;
    q('record-counts').textContent='正在查询…';busy('records');placeholder('record-list','正在载入…',10);
    try{
      if(refreshOptions){const opts=await request('/api/records/filters'+(key==='review.pending'?'?scope=pending':''));if(ticket!==generation||activeKey!==key)return;
        fillRecordFilter('query-balances',opts.balances,state,'balanceId');fillRecordFilter('query-operator',opts.operators,state,'operatorId','全部人员');restore('record-filter-form',state.filters);
        q('record-filter-form').elements.status.querySelector('[value=draft]').hidden=SESSION.role==='reviewer';}
      const params=query(state);if(key==='review.pending')params.set('scope','pending');
      const data=await request('/api/records?'+params);if(ticket!==generation||activeKey!==key)return;
      const body=q('record-list');body.replaceChildren();
      data.records.forEach(r=>{const tr=node('tr');[r.record_no,r.balance_no,`${r.verified_on||'—'} / ${r.operator_name||'—'}`,r.department,`${r.measured_count} / ${r.reviewed_count}（共 9 次）`,ReviewFlow.outcomes[r.overall_result]||'待判定',ReviewFlow.releases[r.release_status]||'待确认',(ReviewFlow.statusNames[r.status]||r.status)+(r.identity_review_requested_at?' · 待差异核实':''),time(r.updated_at)].forEach(v=>tr.append(node('td',v??'—')));
        const td=node('td'),button=node('button',SESSION.role==='reviewer'?'查看处理':r.status==='confirmed'?'查看记录':'继续核对');button.type='button';button.className='btn btn-ghost';button.addEventListener('click',guarded(()=>Workbench.open(r.id)));td.append(button);tr.append(td);body.append(tr);});
      if(!data.records.length)placeholder('record-list','没有符合筛选条件的记录。可重置筛选后重试。',10);
      q('record-counts').textContent=`符合条件共 ${data.total} 条；待复核 ${data.counts.pending_review} 条，已确认 ${data.counts.confirmed} 条。日期按校验日期筛选。`;
      pages('records',state,data);ReviewFlow.renderQueue(data.corrections||[]);
    }catch(err){if(ticket===generation){placeholder('record-list','查询失败，请点击「刷新」重试。',10);q('record-counts').textContent=err.message;Workbench.message(err.message,true);}}
  }
  async function audit(refreshOptions=true){
    const ticket=++generation;q('audit-counts').textContent='正在查询…';busy('audit');q('audit-export').disabled=true;placeholder('audit-list','正在载入…',6);
    try{
      if(refreshOptions){const opts=await request('/api/audit/options');if(ticket!==generation||activeKey!=='config.audit')return;
        fill('audit-actor',opts.actors.map(v=>({id:v,label:v})),'全部账户');fill('audit-type',opts.targetTypes.map(v=>({id:v,label:v})),'全部类型');
        fill('audit-action',opts.actions.map(v=>({id:v,label:actions[v]||v})),'全部动作');fill('audit-result',opts.results.map(v=>({id:v,label:results[v]||v})),'全部结果');restore('audit-filter-form',auditState.filters);}
      const data=await request('/api/audit?'+query(auditState));if(ticket!==generation||activeKey!=='config.audit')return;
      const body=q('audit-list');body.replaceChildren();data.entries.forEach(entry=>{const tr=node('tr');[time(entry.occurred_at),entry.actor_login||'系统 / 未登录',`${actions[entry.action]||entry.action} / ${results[entry.result]||entry.result}`,`${entry.target_type||'—'} / ${entry.target_id||'—'}`,entry.detail||'—'].forEach(v=>tr.append(node('td',v)));
        const td=node('td'),button=node('button','查看详情');button.type='button';button.className='btn btn-ghost';button.addEventListener('click',guarded(async()=>{const data=await request('/api/audit/'+entry.id);q('audit-detail-content').textContent=JSON.stringify(data,null,2);q('audit-detail-dialog').showModal();}));td.append(button);tr.append(td);body.append(tr);});
      if(!data.entries.length)placeholder('audit-list','没有符合筛选条件的日志。',6);
      q('audit-counts').textContent=`符合条件共 ${data.total} 条。离线归档包含全部符合条件的条目。`;pages('audit',auditState,data);q('audit-export').disabled=false;
    }catch(err){if(ticket===generation){placeholder('audit-list','查询失败，请点击「刷新」重试。',6);q('audit-counts').textContent=err.message;Workbench.message(err.message,true);}}
  }
  async function download(url,button,fallback){
    const label=button.textContent;button.disabled=true;button.textContent='正在生成…';
    try{const response=await apiFetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      if(!response.ok){let data;try{data=await response.json();}catch{}throw new Error(data?.message||`导出失败 ${response.status}`);}
      const disposition=response.headers.get('Content-Disposition')||'';const match=disposition.match(/filename\*=UTF-8''([^;]+)/i);
      let filename=fallback;if(match){try{filename=decodeURIComponent(match[1]);}catch{}}
      const blob=await response.blob(),link=node('a'),objectURL=URL.createObjectURL(blob);link.href=objectURL;link.download=filename;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(objectURL),30000);
      Workbench.message(`已生成并下载：${filename}`);
    }finally{button.disabled=false;button.textContent=label;}
  }
  function exportPDF(detail,event){return download(`/api/records/${detail.id}/pdf`,event.currentTarget,detail.recordNo+'.pdf');}
  function init(){
    on('record-filter-form','submit',e=>{e.preventDefault();recordsState.filters=capture('record-filter-form');recordsState.page=1;return records(activeKey,false);});
    on('record-filter-reset','click',()=>{recordsState.filters=new URLSearchParams();recordsState.page=1;restore('record-filter-form',recordsState.filters);return records(activeKey,false);});
    on('audit-filter-form','submit',e=>{e.preventDefault();auditState.filters=capture('audit-filter-form');auditState.page=1;return audit(false);});
    on('audit-filter-reset','click',()=>{auditState.filters=new URLSearchParams();auditState.page=1;restore('audit-filter-form',auditState.filters);return audit(false);});
    [['records',()=>recordsState,()=>records(activeKey,false)],['audit',()=>auditState,()=>audit(false)]].forEach(([prefix,state,load])=>{
      on(prefix+'-prev','click',()=>{state().page--;return load();});on(prefix+'-next','click',()=>{state().page++;return load();});on(prefix+'-size','change',e=>{state().size=Number(e.target.value);state().page=1;return load();});});
    on('audit-reload','click',()=>audit());on('audit-detail-close','click',()=>q('audit-detail-dialog').close());
    on('audit-export','click',async e=>{await download('/api/audit/archive?'+auditState.filters,e.currentTarget,'audit-archive.json');if(activeKey==='config.audit')await audit(false);});
  }
  return {init,route,records,audit,exportPDF};
})();
