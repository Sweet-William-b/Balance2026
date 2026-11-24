// 无额外 npm 依赖，使用 Chrome DevTools Protocol 验证实际浏览器流程。
import { spawn, execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync, existsSync, openSync, closeSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const folder = path.join(root, 'app-ui/.cache/browser-acceptance');
execFileSync(path.join(root, 'python/python.exe'), ['-X', 'utf8', path.join(root, 'app-ui/tests/browser_fixture.py')], { cwd: root, windowsHide: true });
const fixture = JSON.parse(readFileSync(path.join(folder, 'fixture.json'), 'utf8'));
const profile = path.join(folder, `chrome-${Date.now()}`); mkdirSync(profile, { recursive: true });
const log = openSync(path.join(folder, 'server.log'), 'w');
const previewSample = path.join(folder, 'preview-sample.mp4');
execFileSync(path.join(root, 'tools/ffmpeg/ffmpeg.exe'), ['-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x480:rate=15:duration=12','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-movflags','+faststart','-y',previewSample], { windowsHide:true });
const startup = `import server,picker; picker.choose_video=lambda: ${JSON.stringify(previewSample)}; server.main(['--port','18870'])`;
const service = spawn(path.join(root, 'python/python.exe'), ['-X', 'utf8', '-u', '-c', startup], {
  cwd: path.join(root, 'app-ui'), env: { ...process.env, BALANCE_DATA_DIR: folder, BALANCE_TASK_WORKER: '0', PYTHONDONTWRITEBYTECODE: '1' },
  windowsHide: true, stdio: ['ignore', log, log],
});
const chrome = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe', ['--headless=new', '--disable-gpu', '--no-first-run',
  '--no-default-browser-check', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const errors = []; let ws; let counter = 0; const pending = new Map(); const checks = [];
async function eventually(fn, message, timeout = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeout) { try { if (await fn()) return; } catch {} await sleep(200); }
  throw new Error(`等待失败：${message}`);
}
function send(method, params = {}) {
  const id = ++counter;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout ${method}`)); }, 30000);
    pending.set(id, { resolve: value => { clearTimeout(timer); resolve(value); }, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const data = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (data.exceptionDetails) throw new Error(data.exceptionDetails.text + JSON.stringify(data.exceptionDetails.exception));
  return data.result.value;
}
async function text() { return evaluate('document.body.innerText'); }
async function shot(name) { const result = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
  writeFileSync(path.join(folder, name + '.png'), Buffer.from(result.data, 'base64')); }
async function navigate(url) { await send('Page.navigate', { url }); await eventually(() => evaluate('document.readyState === "complete"'), url); }
async function click(label) {
  await evaluate(`(() => { const b = [...document.querySelectorAll('button')].find(b => b.getClientRects().length && !b.disabled && b.textContent.trim() === ${JSON.stringify(label)}); if (!b) throw Error('button missing or disabled'); b.click(); })()`);
}
async function login(name) {
  await navigate('http://127.0.0.1:18870/login.html');
  await eventually(() => evaluate('!!document.querySelector("#login-name")'), '登录表单');
  await evaluate(`document.querySelector('#login-name').value=${JSON.stringify(name)}; document.querySelector('#login-password').value='Balance2026'; document.querySelector('#form-login').requestSubmit();`);
  await eventually(() => evaluate('!!window.Balance && !!window.Balance.getSession().role'), '登录完成');
}
try {
  await eventually(async () => (await fetch('http://127.0.0.1:18870/api/health')).ok, '隔离服务');
  await eventually(() => existsSync(path.join(profile, 'DevToolsActivePort')), 'Chrome');
  const port=readFileSync(path.join(profile,'DevToolsActivePort'),'utf8').split('\n')[0];
  const page=await(await fetch(`http://127.0.0.1:${port}/json/new?about:blank`,{method:'PUT'})).json();
  ws=new WebSocket(page.webSocketDebuggerUrl);
  ws.addEventListener('message',event=>{const message=JSON.parse(event.data);if(message.id){const p=pending.get(message.id);if(p){pending.delete(message.id);message.error?p.reject(new Error(JSON.stringify(message.error))):p.resolve(message.result);}}if(message.method==='Runtime.exceptionThrown')errors.push(message.params.exceptionDetails);});
  await new Promise(resolve=>ws.addEventListener('open',resolve,{once:true}));
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1366,height:900,deviceScaleFactor:1,mobile:false});
  await login('operator');await evaluate("location.hash='#/workbench/new'");
  await eventually(()=>evaluate('!!document.querySelector("#btn-pick")?.getClientRects().length'),'新建校验');
  assert(await evaluate(`['f-operator','f-department','f-balance','f-weights','f-date','f-time'].every(id => {
    const field = document.getElementById(id);
    return field.getClientRects().length && field.readOnly && field.value === '—';
  })`));
  checks.push('识别前校验信息字段可见，值为占位符');
  await click('选择视频');
  await eventually(()=>evaluate('document.querySelector("#video-preview").readyState>=2'),'选中视频可解码');
  assert(await evaluate('document.querySelector("#video-preview").controls'));
  assert(await evaluate('document.querySelector("#video-preview").getAttribute("src").startsWith("/api/video-previews/")'));
  checks.push('选择视频后展示可解码播放器及原生控件');
  await evaluate('const preview=document.querySelector("#video-preview"); preview.muted=true; preview.play()');
  await eventually(()=>evaluate('document.querySelector("#video-preview").currentTime>.5'),'开始播放');
  await evaluate('document.querySelector("#video-preview").pause(); document.querySelector("#video-preview").currentTime=5');
  await eventually(()=>evaluate('Math.abs(document.querySelector("#video-preview").currentTime-5)<.2'),'拖动到五秒');
  checks.push('识别前播放、暂停、拖动');
  const originalSource=await evaluate('document.querySelector("#video-preview").getAttribute("src")');
  await click('开始识别');
  await eventually(()=>evaluate('!!STATE.taskId && STATE.phase === "queued"'),'任务进入队列');
  assert((await evaluate('document.querySelector("#status-text").textContent')).includes('等待开始识别'));
  assert.equal(await evaluate('document.querySelector("#stat-elapsed").textContent'), '—');
  assert.equal(await evaluate('document.querySelector("#user-label").textContent'), '李一');
  checks.push('排队状态、识别计时和登录姓名正确');
  const taskId=await evaluate('STATE.taskId');
  const py=`import sys;sys.path.insert(0,${JSON.stringify(path.join(root,'app-ui'))});from db import connect;db=connect(${JSON.stringify(path.join(folder,'balance.db'))});db.execute("UPDATE recognition_task SET status='processing', stage='recognizing', progress_percent=30 WHERE id=?",(${JSON.stringify(taskId)},));db.close_all()`;
  execFileSync(path.join(root,'python/python.exe'),['-X','utf8','-c',py],{windowsHide:true});
  await eventually(()=>evaluate('document.querySelector("#percent").textContent.includes("30")'),'识别进度轮询');
  assert(await evaluate(`['f-operator','f-department','f-balance','f-weights','f-date','f-time'].every(id => {
    const field = document.getElementById(id);
    return field.getClientRects().length && field.value === '—';
  })`));
  await shot('info-fields-before-recognition');
  checks.push('排队及识别中保留校验信息字段和空值');
  await evaluate('document.querySelector("#video-preview").play()');
  const before=await evaluate('document.querySelector("#video-preview").currentTime');
  await sleep(1800);
  const after=await evaluate('document.querySelector("#video-preview").currentTime');
  assert(after>before+1);assert.equal(await evaluate('document.querySelector("#video-preview").getAttribute("src")'),originalSource);
  checks.push('识别中可播放，轮询不重置视频或进度');
  await evaluate('document.querySelector("#video-preview").currentTime=8; document.querySelector("#video-preview").pause()');
  await eventually(()=>evaluate('Math.abs(document.querySelector("#video-preview").currentTime-8)<.2'),'识别中拖动');
  await shot('selected-video-preview');checks.push('识别中可拖动和暂停');
  await evaluate("location.hash='#/workbench/overview'");await sleep(300);
  assert(await evaluate('document.querySelector("#video-preview").paused'));
  await evaluate("location.hash='#/workbench/new'");await sleep(300);
  assert(await evaluate('document.querySelector("#video-preview").readyState>=2'));
  checks.push('切页暂停并保留可继续播放的预览');
  await send('Page.reload', { ignoreCache: true });
  await eventually(()=>evaluate('document.querySelector("#video-preview")?.readyState>=2 && document.querySelector("#video-preview").getAttribute("src").startsWith("/api/tasks/")'),'刷新后从任务恢复播放器');
  checks.push('刷新后通过持久化任务地址恢复预览');
  const ownerId = await evaluate('window.Balance.getSession().user.id');
  const savedTask = await evaluate('readTaskState()');
  assert.equal(savedTask.userId, ownerId);
  await evaluate('saveDraft()');
  assert.equal(await evaluate('readDraft().userId'), ownerId);
  await evaluate(`localStorage.removeItem('balance-jiaoyan-task:' + ${JSON.stringify(ownerId)});
    localStorage.setItem('balance-jiaoyan-task', JSON.stringify(${JSON.stringify({ id: taskId, startedAt: savedTask.startedAt, video: savedTask.video })}));`);
  await send('Page.reload', { ignoreCache: true });
  await eventually(() => evaluate(`readTaskState()?.userId === ${JSON.stringify(ownerId)} && STATE.taskId === ${JSON.stringify(taskId)}`), '本人旧任务缓存迁移');
  assert.equal(await evaluate(`localStorage.getItem('balance-jiaoyan-task')`), null);
  checks.push('旧版本人任务先校验归属，再迁移到账号缓存');
  await evaluate(`fetch('/api/logout', { method: 'POST' })`);
  await login('operator2');
  await evaluate(`location.hash='#/workbench/new'`);
  assert.equal(await evaluate('STATE.taskId'), null);
  assert.equal(await evaluate('STATE.video'), null);
  assert.equal(await evaluate('readDraft()'), null);
  assert.equal(await evaluate('document.querySelector("#video-preview").getAttribute("src")'), null);
  assert.equal(await evaluate(`fetch('/api/v1/tasks/${taskId}').then(r => r.status)`), 404);
  assert.equal(await evaluate(`fetch('/api/tasks/${taskId}/video').then(r => r.status)`), 403);
  assert(!(await evaluate(`fetch('/api/v1/tasks').then(r => r.json()).then(d => d.items.map(t => t.task_id))`)).includes(taskId));
  checks.push('第二检验人员不恢复第一人的视频，后台任务和任务录像拒绝越权');
  await evaluate(`localStorage.setItem('balance-jiaoyan-task', JSON.stringify(${JSON.stringify({ id: taskId, startedAt: savedTask.startedAt, video: savedTask.video })}));
    localStorage.setItem('balance-jiaoyan-draft', JSON.stringify({ videoName: 'PRIVATE-LEGACY-VIDEO.mp4' }));`);
  await send('Page.reload', { ignoreCache: true });
  await eventually(() => evaluate(`!!window.Balance?.getSession().user && localStorage.getItem('balance-jiaoyan-task') === null`), '清理其他账号的旧缓存');
  assert.equal(await evaluate('STATE.video'), null);
  assert(!(await text()).includes('PRIVATE-LEGACY-VIDEO'));
  assert(!(await text()).includes('无法获取任务进度'));
  checks.push('其他账号的旧版任务与无归属草稿不展示视频信息');
  await click('选择视频');
  await eventually(() => evaluate('document.querySelector("#video-preview").readyState>=2'), '第二人的视频预览');
  await click('开始识别');
  await eventually(() => evaluate('!!STATE.taskId'), '第二人的任务');
  const secondTaskId = await evaluate('STATE.taskId');
  assert.notEqual(secondTaskId, taskId);
  await evaluate(`fetch('/api/logout', { method: 'POST' })`);
  await login('operator');
  await eventually(() => evaluate(`STATE.taskId === ${JSON.stringify(taskId)}`), '第一人登录后恢复自己的任务');
  assert.equal(await evaluate('readDraft().userId'), ownerId);
  checks.push('账号分别保存任务，切回第一人可恢复本人任务和草稿');
  const accountPage = await (await fetch(`http://127.0.0.1:${port}/json/new?http://127.0.0.1:18870/`, { method: 'PUT' })).json();
  const accountSocket = new WebSocket(accountPage.webSocketDebuggerUrl);
  await new Promise(resolve => accountSocket.addEventListener('open', resolve, { once: true }));
  let accountCommandId = 0;
  function accountEvaluate(expression) {
    const id = ++accountCommandId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        accountSocket.removeEventListener('message', receive);
        reject(new Error('Second tab evaluation timed out'));
      }, 10000);
      function receive(event) {
        const message = JSON.parse(event.data);
        if (message.id !== id) return;
        clearTimeout(timer);
        accountSocket.removeEventListener('message', receive);
        if (message.error || message.result?.exceptionDetails) {
          reject(new Error(JSON.stringify(message)));
        } else {
          resolve(message.result.result.value);
        }
      }
      accountSocket.addEventListener('message', receive);
      accountSocket.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true } }));
    });
  }
  try {
    await eventually(() => accountEvaluate(`document.readyState === 'complete' && !!window.Balance?.getSession().user?.id`), '第二标签页');
    await accountEvaluate(`fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ loginName: 'operator2', password: 'Balance2026' }) }).then(r => { if (!r.ok) throw Error('login failed'); return true; })`);
    await accountEvaluate(`location.reload()`);
    await eventually(() => evaluate(`!!window.Balance?.getSession().user?.id && window.Balance.getSession().user.id !== ${JSON.stringify(ownerId)} && STATE.taskId === ${JSON.stringify(secondTaskId)}`), '旧标签页切换到新账号自己的任务');
  } finally {
    accountSocket.close();
  }
  assert((await evaluate('document.querySelector("#video-preview").getAttribute("src")')).includes(secondTaskId));
  checks.push('其他标签页切换账号时，旧标签页清理视频和轮询');
  await evaluate(`location.hash='#/workbench/new'`);
  await eventually(() => evaluate(`!!document.querySelector('#btn-stop').getClientRects().length && !document.querySelector('#btn-stop').disabled`), '显示中止按钮');
  await click('中止');
  await eventually(() => evaluate(`STATE.phase === 'stopped' && !STATE.running`), '排队任务中止');
  assert.equal(await evaluate(`fetch('/api/v1/tasks/${secondTaskId}').then(r=>r.json()).then(d=>d.error.code)`), 'TASK_CANCELLED');
  assert(await evaluate(`document.querySelector('#btn-stop').classList.contains('is-hidden')`));
  assert.equal(await evaluate(`fetch('/api/v1/tasks/${taskId}/cancel', { method:'POST', headers:{'Content-Type':'application/json'}, body:'{}' }).then(r=>r.status)`), 404);
  checks.push('中止按钮取消本人排队任务，并拒绝中止他人任务');
  await evaluate(`fetch('/api/logout', { method:'POST' })`);
  await login('operator');
  await evaluate(`location.hash='#/workbench/new'`);
  await eventually(() => evaluate(`STATE.taskId === ${JSON.stringify(taskId)} && STATE.running`), '本人处理中任务恢复');
  await click('中止');
  await eventually(() => evaluate(`document.querySelector('#btn-stop').textContent.includes('正在中止')`), '处理中任务提交中止请求');
  const cancelScript = `import sys;sys.path.insert(0,${JSON.stringify(path.join(root,'app-ui'))});from db import connect;from models import tasks;db=connect(${JSON.stringify(path.join(folder,'balance.db'))});tasks.mark_cancelled(db,${JSON.stringify(taskId)});db.close_all()`;
  execFileSync(path.join(root,'python/python.exe'),['-X','utf8','-c',cancelScript],{windowsHide:true});
  await eventually(() => evaluate(`STATE.phase === 'stopped' && !STATE.running`), '处理任务停止后恢复界面');
  await evaluate('window.confirm = () => true');
  await click('退出登录');
  await eventually(() => evaluate(`location.pathname === '/login.html' && !!document.querySelector('#form-login')`), '中止后正常退出登录');
  checks.push('处理中任务可申请中止，收到停止状态后可退出登录');
  assert.equal(errors.length,0,JSON.stringify(errors));
  writeFileSync(path.join(folder,'preview-browser-results.json'),JSON.stringify({ok:true,checks,taskId,errors},null,2));
  console.log(JSON.stringify({ok:true,checks}));
}catch(error){try{if(ws)await shot('preview-failure');}catch{}console.error(error);process.exitCode=1;
}finally{try{if(ws?.readyState===1){await send('Browser.close');ws.close();}}catch{}chrome.kill();service.kill();closeSync(log);}
