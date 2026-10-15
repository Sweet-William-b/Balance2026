/* Headless Chromium：只操作测试脚本传入的临时服务。 */
const {chromium}=require(process.argv[2]);
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const [base,recordId,root]=process.argv.slice(3);
const output=path.resolve(__dirname,'../../.cache/round3');fs.mkdirSync(output,{recursive:true});
async function main(){
  const chromePaths=[process.env.BALANCE_TEST_BROWSER,'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].filter(Boolean);
  const executablePath=chromePaths.find(p=>fs.existsSync(p));
  const browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  const errors=[];
  async function login(name,password){
    const context=await browser.newContext({viewport:{width:1100,height:900},acceptDownloads:true});const page=await context.newPage();
    page.on('pageerror',error=>errors.push(error.message));await page.goto(base+'/login.html');
    await page.locator('#login-name').fill(name);await page.locator('#login-password').fill(password);
    await page.locator('#btn-login').click();await page.waitForURL(url=>!url.pathname.includes('login.html'));
    await page.locator('#btn-logout').waitFor();return {page,context};
  }
  async function navigate(page,hash){await page.goto(base+'/'+hash);}
  async function loaded(page,id){await page.locator('#'+id).filter({hasText:'符合条件共'}).waitFor();}
  try{
    const admin=await login('admin','Testing123');let p=admin.page;
    await navigate(p,'#/config/audit');await loaded(p,'audit-counts');
    await p.locator('#audit-action').selectOption('config_change');await p.locator('#audit-filter-form button[type=submit]').click();await loaded(p,'audit-counts');
    await p.locator('#audit-next').click();await p.locator('#audit-page').filter({hasText:'第 2 /'}).waitFor();
    await p.locator('#audit-list button').first().click();await p.locator('#audit-detail-dialog').waitFor();
    assert((await p.locator('#audit-detail-content').innerText()).includes('config_change'));
    await p.locator('#audit-detail-close').click();
    const auditDownload=p.waitForEvent('download');await p.locator('#audit-export').click();const archive=await auditDownload;
    const archivePath=path.join(root,'audit-browser.json');await archive.saveAs(archivePath);
    const data=JSON.parse(fs.readFileSync(archivePath,'utf8'));assert(data.count>20);assert(data.entries.every(e=>e.action==='config_change'));
    await loaded(p,'audit-counts');await p.screenshot({path:path.join(output,'audit-ui.png'),fullPage:true,animations:'disabled'});await admin.context.close();

    const rv=await login('reviewer','Testing123');p=rv.page;
    await navigate(p,'#/review/all');await loaded(p,'record-counts');
    await p.locator('#record-filter-form select[name=status]').selectOption('confirmed');await p.locator('#record-filter-form button[type=submit]').click();
    await p.locator('#record-counts').filter({hasText:'符合条件共 1 条'}).waitFor();await p.locator('#record-list button').first().click();
    const pdf=p.getByRole('button',{name:'导出正式 PDF',exact:true});await pdf.waitFor();
    await p.route('**/api/records/'+recordId+'/pdf',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({message:'测试导出失败，请重试'})}));
    await pdf.click();await p.locator('#workbench-message').filter({hasText:'测试导出失败'}).waitFor();assert(await pdf.isEnabled());
    await p.unroute('**/api/records/'+recordId+'/pdf');const pdfDownload=p.waitForEvent('download');await pdf.click();const document=await pdfDownload;
    assert(document.suggestedFilename().includes('F001'));const pdfPath=path.join(root,'browser.pdf');await document.saveAs(pdfPath);assert(fs.readFileSync(pdfPath).subarray(0,5).equals(Buffer.from('%PDF-')));
    // 筛选 F001，确认其最后一条待复核记录后，已选条件必须仍可见。
    await navigate(p,'#/review/pending');await loaded(p,'record-counts');
    const balanceA=await p.locator('#query-balances option').filter({hasText:'F001'}).getAttribute('value');
    await p.locator('#query-balances').selectOption(balanceA);await p.locator('#record-filter-form button[type=submit]').click();
    await p.locator('#record-counts').filter({hasText:'符合条件共 1 条'}).waitFor();
    await p.locator('#record-list button').first().click();await p.getByRole('button',{name:'确认并锁定',exact:true}).click();
    await p.locator('#flow-dialog-confirm').check();await p.locator('#flow-dialog-submit').click();await p.locator('#flow-dialog').waitFor({state:'hidden'});
    await p.locator('#btn-review-back').click();await p.locator('#record-counts').filter({hasText:'符合条件共 0 条'}).waitFor();
    const selected=await p.locator('#query-balances').evaluate(s=>[...s.selectedOptions].map(o=>({value:o.value,label:o.textContent})));
    assert.equal(selected.length,1);assert.equal(selected[0].value,balanceA);assert(selected[0].label.includes('当前范围无记录'));
    await p.screenshot({path:path.join(output,'pending-filter-after-confirm.png'),fullPage:true,animations:'disabled'});
    await p.locator('#record-filter-reset').click();await p.locator('#record-counts').filter({hasText:'符合条件共 1 条'}).waitFor();
    assert((await p.locator('#record-list').innerText()).includes('F002'));
    await rv.context.close();

    const op=await login('operator','Balance2026');p=op.page;await loaded(p,'record-counts');
    assert((await p.locator('#record-counts').innerText()).includes('符合条件共 4 条'));
    await p.locator('#record-filter-form input[name=dateTo]').fill('2000-01-01');await p.locator('#record-filter-form button[type=submit]').click();
    await p.locator('#record-counts').filter({hasText:'符合条件共 0 条'}).waitFor();assert((await p.locator('#record-list').innerText()).includes('没有符合'));
    await p.locator('#record-filter-reset').click();await p.locator('#record-counts').filter({hasText:'符合条件共 4 条'}).waitFor();
    const balances=await p.locator('#query-balances option').evaluateAll(opts=>opts.map(o=>o.value));assert.equal(balances.length,2);
    await p.locator('#query-balances').selectOption(balances);const queried=p.waitForResponse(response=>response.url().includes('/api/records?')&&new URL(response.url()).searchParams.getAll('balanceId').length===2);
    await p.locator('#record-filter-form button[type=submit]').click();assert.equal((await queried).status(),200);
    await loaded(p,'record-counts');await p.setViewportSize({width:760,height:900});
    await p.screenshot({path:path.join(output,'records-ui.png'),fullPage:true,animations:'disabled'});
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'页面应在窄窗口内使用表格滚动，而非整体横向溢出');
    await navigate(p,'#/config/audit');assert(await p.locator('#view-audit').isHidden());await op.context.close();
    assert.deepEqual(errors,[]);console.log('真实浏览器通过：组合筛选、多选天平、空结果、审计分页/详情/完整归档、PDF 失败重试和下载、窄屏布局、角色入口隔离。');
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
