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
const service = spawn(path.join(root, 'python/python.exe'), ['-X', 'utf8', '-u', 'server.py', '--port', '18870'], {
  cwd: path.join(root, 'app-ui'), env: { ...process.env, BALANCE_DATA_DIR: folder, BALANCE_TASK_WORKER: '0', PYTHONDONTWRITEBYTECODE: '1' },
  windowsHide: true, stdio: ['ignore', log, log],
});
const chrome = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe', ['--headless=new', '--disable-gpu', '--no-first-run',
  '--no-default-browser-check', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const phase = process.argv[2] || 'before';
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
  const port = readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0];
  const page = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
  ws = new WebSocket(page.webSocketDebuggerUrl);
  ws.addEventListener('message', event => {
    const message=JSON.parse(event.data);
    if(message.id){const p=pending.get(message.id);if(p){pending.delete(message.id);message.error?p.reject(new Error(JSON.stringify(message.error))):p.resolve(message.result);}}
    if(message.method==='Runtime.exceptionThrown')errors.push(message.params.exceptionDetails);
  });
  await new Promise(resolve=>ws.addEventListener('open',resolve,{once:true}));
  await send('Page.enable');await send('Runtime.enable');
  const measurements=[];
  const routes={operator:[['overview','workbench/overview'],['new','workbench/new'],['mine','workbench/mine'],['draft',`review/records/${fixture.draft}`]],reviewer:[['pending','review/pending'],['all','review/all'],['trend','review/trend'],['confirmed',`review/records/${fixture.confirmed}`],['templates','config/templates'],['balances','config/balance'],['tasks','config/tasks']],admin:[['users','config/users'],['audit','config/audit'],['backup','config/backup']]};
  for(const [role,pages] of Object.entries(routes)){
    await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
    await login(role);
    for(const [name,route] of pages){
      await evaluate(`location.hash=${JSON.stringify('#/'+route)}`);
      await sleep(1000);
      if(name==='trend')await eventually(()=>evaluate('document.querySelectorAll("circle[role=link]").length>0'),'趋势数据');
      for(const [width,height] of (phase==='before'?[[1440,1000]]:[[1440,1000],[1024,768],[640,900]])){
        await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});await sleep(100);
        const metrics=await evaluate(`({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,height:document.body.scrollHeight,cards:[...document.querySelectorAll('main .card')].filter(n=>n.getClientRects().length).length,title:document.querySelector('main h1')?.textContent})`);
        measurements.push({role,name,...metrics});
        if(width===1440&&['new','draft','trend','overview','confirmed','backup'].includes(name))await shot(`layout-${phase}-${name}`);
        if(phase==='after'){
          const expandedWidth=await evaluate(`(() => { const folds=[...document.querySelectorAll('main details.disclosure')]; const states=folds.map(n=>n.open); folds.forEach(n=>n.open=true); const width=document.documentElement.scrollWidth; folds.forEach((n,i)=>n.open=states[i]); return width; })()`);
          assert(expandedWidth<=width+1,`${name} 展开区在 ${width}px 溢出：${expandedWidth}`);
        }
      }
    }
    await evaluate(`fetch('/api/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})`);
  }
  if(phase==='after'){
    await navigate('http://127.0.0.1:18870/login.html');
    for(const [width,height] of [[1440,1000],[1024,768],[640,900]]){
      await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});await sleep(100);
      measurements.push({role:'public',name:'login',...await evaluate('({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,height:document.body.scrollHeight})')});
      if(width===1440)await shot('layout-after-login');
    }
  }
  if(phase==='after'){assert.equal(errors.length,0,JSON.stringify(errors));assert(measurements.every(m=>m.scrollWidth<=m.width+1),JSON.stringify(measurements.filter(m=>m.scrollWidth>m.width+1)));}
  writeFileSync(path.join(folder,`layout-${phase}.json`),JSON.stringify({ok:true,measurements,errors},null,2));console.log(JSON.stringify({ok:true,pages:measurements.length,errors:errors.length}));
}catch(error){try{if(ws)await shot(`layout-${phase}-failure`);}catch{}console.error(error);process.exitCode=1;
}finally{try{if(ws?.readyState===1){await send('Browser.close');ws.close();}}catch{}chrome.kill();service.kill();closeSync(log);}
