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
async function shot(name) {
  await sleep(500);
  const result = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
  writeFileSync(path.join(folder, name + '.png'), Buffer.from(result.data, 'base64'));
}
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
  await eventually(() => existsSync(path.join(profile, 'DevToolsActivePort')), 'Chrome 调试端口');
  const port = readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0];
  const page = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
  ws = new WebSocket(page.webSocketDebuggerUrl);
  ws.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.id) { const p = pending.get(message.id); if (p) { pending.delete(message.id); message.error ? p.reject(new Error(JSON.stringify(message.error))) : p.resolve(message.result); } }
    if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails);
  });
  await new Promise(resolve => ws.addEventListener('open', resolve, { once: true }));
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
  await send('Page.addScriptToEvaluateOnNewDocument', { source: 'window.print = () => {}; // CDP 保存 PDF，避免页面自动打印与其并发' });
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await login('operator');
  await evaluate(`location.hash='#/workbench/new'`);
  await evaluate(`fetch('/api/v1/records/${fixture.draft}').then(r => r.json()).then(detail => {
    detail.recognition_evidence.recognition_mode = 'visual_candidates';
    detail.measurements.forEach(item => {
      item.raw_value = null;
      item.raw_unit = null;
      item.normalized_value_g = null;
      item.normalized_value_g_display = null;
      item.needs_review = true;
      item.anomalies = ['missing'];
    });
    renderResult(adaptRecord(detail));
  })`);
  assert((await evaluate(`document.querySelector('#result-badge').textContent`)).includes('视觉候选'));
  assert.equal(await evaluate(`document.querySelectorAll('#result-candidates tbody tr').length`), 1);
  assert((await evaluate(`document.querySelector('#result-candidates').textContent`)).includes('200.0000 g'));
  assert((await evaluate(`document.querySelector('#result-groups').textContent`)).includes('待补齐'));
  assert(!(await evaluate(`document.querySelector('#result-groups').textContent`)).includes('0.0000'));
  checks.push('无声结果展示视觉候选，缺测统计显示待补齐');
  await shot('silent-result-candidates');
  await evaluate(`fetch('/api/v1/records/${fixture.prefill}').then(r => r.json()).then(detail => {
    const result = adaptRecord(detail);
    renderResult(result);
    renderIdentity(result);
  })`);
  assert.equal(await evaluate(`document.querySelector('#f-operator').value`), '李一');
  assert.equal(await evaluate(`document.querySelector('#f-date').value`), '2026-11-10');
  assert.notEqual(await evaluate(`document.querySelector('#f-balance').value`), '—');
  checks.push('识别完成后校验信息由占位符更新为结果');
  assert((await evaluate(`document.querySelector('#result-badge').textContent`)).includes('已预填 9 次'));
  assert((await evaluate(`document.querySelector('#result-badge').textContent`)).includes('待人工核对'));
  assert((await evaluate(`document.querySelector('#result-rows').textContent`)).includes('200.0000'));
  await shot('silent-prefilled');
  await navigate(`http://127.0.0.1:18870/#/review/records/${fixture.prefill}`);
  await eventually(async () => (await text()).includes('已按冻结台账预填 9 条'), '预填记录详情');
  await click('核对 / 修正测量');
  await eventually(() => evaluate(`!!document.querySelector('.modal input[aria-label=第1次示值]')`), '预填测量编辑器');
  assert.equal(await evaluate(`document.querySelector('.modal input[aria-label=第1次示值]').value`), '200.0000');
  assert.equal(await evaluate(`document.querySelector('.modal tbody tr select').value`), '0');
  await click('取消');
  checks.push('无声候选直接预填测量行，保持待核对并自动带入核对编辑器');
  await evaluate(`location.hash='#/review/records/${fixture.draft}'`);
  await eventually(async () => (await text()).includes('核对 / 修正测量'), '草稿详情');
  assert((await text()).includes('低置信')); checks.push('网页低置信醒目标记'); await shot('draft-low-confidence');
  assert((await text()).includes('片尾观察 2000.070 mg'));
  assert((await text()).includes('语音事件与视觉候选数量不同'));
  checks.push('识别片尾证据及事件数量告警展示');
  await click('核对 / 修正测量');
  await eventually(() => evaluate('!!document.querySelector(".modal input[aria-label=第1次示值]")'), '测量编辑器');
  assert(await evaluate(`[...document.querySelectorAll('.modal option')].some(n => n.textContent.includes('与上一候选是否为两次称量待核对'))`));
  checks.push('视觉候选独立性提示');
  await shot('measurement-editor');
  await evaluate(`document.querySelector('.modal textarea[name=reason]').value='浏览器逐项核对合成录像夹具'; document.querySelector('.modal input[aria-label=第1次示值]').value='200000.2000'; [...document.querySelectorAll('.modal tbody tr')][0].querySelectorAll('select')[1].value='mg'; document.querySelector('.modal form').requestSubmit();`);
  await eventually(() => evaluate('!document.querySelector(".modal")'), '保存核对');
  await eventually(async () => (await text()).includes('已人工核对'), '核对痕迹');
  const detail = await evaluate(`fetch('/api/records/${fixture.draft}').then(r=>r.json())`);
  assert.equal(detail.measurements[0].normalizedG, 200.0002); assert(!detail.measurements.some(m => m.needsReview)); checks.push('浏览器单位修正、重算及核对痕迹');
  await click('提交复核'); await eventually(() => evaluate('!!document.querySelector(".modal")'), '提交弹窗');
  await evaluate(`document.querySelector('.modal form').requestSubmit()`);
  await eventually(async () => (await text()).includes('待复核') && !(await evaluate('!!document.querySelector(".modal")')), '提交成功'); checks.push('核对后提交');
  if (fixture.silent) {
    await navigate(`http://127.0.0.1:18870/#/review/records/${fixture.silent}`);
    await eventually(async () => (await text()).includes('核对 / 修正测量') && (await text()).includes('识别结果需要人工核对'), '无语音候选草稿');
    await click('核对 / 修正测量');
    await eventually(() => evaluate('document.querySelectorAll(".modal tbody tr").length === 9'), '无语音候选选择');
    await evaluate(`document.querySelectorAll('.modal tbody tr').forEach((row, index) => { const select=row.querySelector('select'); select.value=String(index); select.dispatchEvent(new Event('change')); }); document.querySelector('.modal textarea[name=reason]').value='真实去音轨样例，按九个视觉平台逐次核对';`);
    await shot('silent-candidate-review');
    await evaluate(`document.querySelector('.modal form').requestSubmit()`);
    await eventually(() => evaluate('!document.querySelector(".modal")'), '候选保存');
    const silentDetail = await evaluate(`fetch('/api/records/${fixture.silent}').then(r=>r.json())`);
    assert.equal(silentDetail.measurements.length, 9);
    assert(silentDetail.measurements.every(m => m.reviewedAt && m.original.candidate));
    checks.push('完整无语音录像的九次候选人工选择、补齐及证据关联');
  }
  await evaluate(`fetch('/api/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})`);
  await login('reviewer');
  await evaluate(`location.hash='#/review/records/${fixture.confirmed}'`);
  await eventually(async () => (await text()).includes('正式 PDF 归档与历史版本'), '复核详情');
  assert((await text()).includes('50.00005'));
  await navigate(`http://127.0.0.1:18870/print/records/${fixture.confirmed}`);
  await eventually(async () => (await text()).includes('50.00005 g'), '打印页保留换算精度');
  const pdf = await send('Page.printToPDF', { printBackground: false, preferCSSPageSize: true, paperWidth: 8.2677, paperHeight: 11.6929 });
  await evaluate(`const changed = [...document.querySelectorAll('td.value')].find(n => n.textContent.includes('50000.05')); changed.textContent = changed.textContent.replace('50000.05', '50000.06');`);
  const wrong = await send('Page.printToPDF', { printBackground: false, preferCSSPageSize: true });
  const pdfPath = path.join(folder, 'formal-record.pdf'); writeFileSync(pdfPath, Buffer.from(pdf.data, 'base64')); checks.push('Chrome 实际保存正式 PDF');
  await shot('print-page');
  await navigate(`http://127.0.0.1:18870/#/review/records/${fixture.confirmed}`);
  await eventually(() => evaluate('[...document.querySelectorAll("summary")].some(n => n.textContent.includes("正式 PDF"))'), 'PDF 展开入口');
  await evaluate(`[...document.querySelectorAll('summary')].find(n => n.textContent.includes('正式 PDF')).click()`);
  await eventually(() => evaluate('!!document.querySelector("input[type=file]")'), 'PDF 归档入口');
  const documentNode = await send('DOM.getDocument'); const inputNode = await send('DOM.querySelector', { nodeId: documentNode.root.nodeId, selector: 'input[type=file]' });
  await send('DOM.setFileInputFiles', { nodeId: inputNode.nodeId, files: [pdfPath] });
  const current = await evaluate(`fetch('/api/records/${fixture.confirmed}').then(r=>r.json())`);
  const mismatch = await evaluate(`fetch('/api/records/${fixture.confirmed}/pdfs', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(${JSON.stringify({versionNo: current.record.versionNo, dataBase64: wrong.data})}),
  }).then(r => r.json())`);
  assert(mismatch.message.includes('PDF 内容与当前确认版本不一致'));
  checks.push('拒绝仅修改一个示值的 PDF');
  await click(`归档到 v${current.record.versionNo}`);
  await eventually(() => evaluate(`fetch('/api/records/${fixture.confirmed}').then(r=>r.json()).then(d => d.record.pdfs.length > 0)`), 'PDF 已持久化');
  await eventually(() => evaluate('[...document.querySelectorAll("summary")].some(n => n.textContent.includes("正式 PDF") && /份 PDF/.test(n.textContent))'), '归档计数更新');
  await evaluate(`const pdfSummary = [...document.querySelectorAll('summary')].find(n => n.textContent.includes('正式 PDF')); if (!pdfSummary.parentElement.open) pdfSummary.click()`);
  await eventually(async () => (await text()).includes(`下载 v${current.record.versionNo} PDF`), 'PDF 归档完成'); checks.push('浏览器选择 PDF 回传并绑定正式版本');
  await shot('pdf-archived');
  await evaluate(`location.hash='#/review/trend'`);
  await eventually(() => evaluate('!!document.querySelector("select[name=balance]")'), '趋势筛选');
  await evaluate(`document.querySelector('select[name=balance]').value='${fixture.balance}'; document.querySelector('select[name=balance]').dispatchEvent(new Event('change'))`);
  await eventually(() => evaluate('document.querySelectorAll("circle[role=link]").length >= 6'), '跨日期趋势点'); await shot('historical-trend');
  const count = await evaluate('document.querySelectorAll("circle[role=link]").length'); assert(count >= 6); checks.push('跨日期趋势、历史限值和多记录点');
  await evaluate(`document.querySelector('circle[role=link]').dispatchEvent(new MouseEvent('click'))`);
  await eventually(() => evaluate('location.hash.startsWith("#/review/records/")'), '趋势点跳转记录'); checks.push('趋势点跳转详情');
  assert.equal(errors.length, 0, JSON.stringify(errors));
  writeFileSync(path.join(folder, 'browser-results.json'), JSON.stringify({ ok: true, checks, errors, fixture }, null, 2));
  console.log(JSON.stringify({ ok: true, checks }));
} catch (error) {
  try { if (ws) await shot('failure'); } catch {}
  writeFileSync(path.join(folder, 'browser-results.json'), JSON.stringify({ ok: false, checks, errors, error: String(error) }, null, 2));
  try { console.error('页面错误提示:', await evaluate('document.querySelector(".modal-notice")?.textContent')); } catch {}
  console.error(error); process.exitCode = 1;
} finally {
  try { if (ws?.readyState === 1) { await send('Browser.close'); ws.close(); } } catch {}
  chrome.kill(); service.kill(); closeSync(log);
}
