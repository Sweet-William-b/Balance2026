/* 执行实际工作台脚本，覆盖不同草稿之间的视频状态隔离；无需 npm 依赖。 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
  constructor() { this.children=[]; this.dataset={}; this.value=''; this.attrs={}; this.loads=0; this.classList={add(){},remove(){}}; }
  replaceChildren(...nodes) { this.children=nodes; }
  add(node) { this.children.push(node); }
  append(...nodes) { this.children.push(...nodes); }
  appendChild(node) { this.children.push(node); return node; }
  addEventListener() {}
  getAttribute(key) { return this.attrs[key] ?? null; }
  setAttribute(key,value) { this.attrs[key]=value; }
  removeAttribute(key) { delete this.attrs[key]; }
  set src(value) { this.attrs.src=value; }
  load() { this.loads++; }
}

async function main() {
  const elements=new Map();
  const get=id=>{ if(!elements.has(id))elements.set(id,new Element());return elements.get(id); };
  const base={recordNo:'test',version:1,operatorId:'operator',status:'draft',warnings:[],measurements:[],extras:{},evaluation:{items:[]},runStatus:null,videoInfo:{}};
  const fixtures={A:{...base,id:'A',runStatus:'done',videoInfo:{path:'C:/test/video-A.mp4'},videoUrl:'/api/records/A/video'},
    B:{...base,id:'B'},C:{...base,id:'C',runStatus:'failed',videoInfo:{path:'C:/test/video-C.mp4'},videoUrl:'/api/records/C/video'}};
  const rendered=[];
  const context={window:{},document:{getElementById:get,createElement:()=>new Element()},
    Option:class{constructor(text,value){this.text=text;this.value=value;}},
    SESSION:{user:{id:'operator'},role:'operator',permissions:[]},STATE:{running:false,video:null},
    apiFetch:async url=>({ok:!!fixtures[url.split('/').pop()],json:async()=>fixtures[url.split('/').pop()]||{message:'missing'}}),
    ReviewFlow:{outcomes:{},render(){},lock(){}},renderResult(){},renderIdentity(){},goTo(){},
    renderVideo(video){rendered.push(video);},setPhase(phase){context.phase=phase;},loadResult:async()=>{},el:{}};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../ui/workbench.js'),'utf8'),context);
  const workbench=context.window.Workbench;
  await workbench.open('A',false);
  assert.equal(context.STATE.video.path,fixtures.A.videoInfo.path);
  assert.equal(get('evidence-video').getAttribute('src'),fixtures.A.videoUrl);
  await workbench.open('B',false);
  assert.equal(workbench.record.id,'B');
  assert.equal(context.STATE.video,null,'无视频草稿不能沿用上一条视频');
  assert.equal(rendered.at(-1),null,'导入卡片应清除旧视频');
  assert.equal(context.phase,'idle');
  assert.equal(get('evidence-video').getAttribute('src'),null,'旧视频应停止加载并移除来源');
  assert.equal(get('evidence-video').hidden,true);
  await workbench.open('C',false);
  assert.equal(context.STATE.video.path,fixtures.C.videoInfo.path);
  assert.equal(context.phase,'ready');
  await assert.rejects(workbench.open('missing',false),/missing/);
  assert.equal(workbench.record.id,'C','加载失败时保留当前记录');
  assert.equal(context.STATE.video.path,fixtures.C.videoInfo.path);
  context.STATE.running=true;
  await assert.rejects(workbench.open('A',false),/识别运行期间/);
  assert.equal(workbench.record.id,'C');
  console.log('Video isolation, empty draft, failed load and active job: passed');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
