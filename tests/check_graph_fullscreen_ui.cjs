/* Read-only graph acceptance on a saved result. No simulation or model calls. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const ROOT=path.resolve(__dirname,'..');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const JOB=process.env.DEMO_HISTORY_JOB||'e3f70ce30fca4876b48565fb4d210706';
const OUT=path.join(ROOT,'output/playwright/graph-fullscreen-ui');
const checks=[],contexts=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
async function loaded(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));await page.waitForFunction(()=>document.querySelectorAll('#graphPlot .graph-node').length>0)}
async function closed(page){await page.waitForFunction(()=>!document.querySelector('#graphFullscreenDialog').open&&!document.querySelector('#userGraphPanel').classList.contains('graph-expanded'))}
async function expanded(page){await page.waitForFunction(()=>document.querySelector('#graphFullscreenDialog').open&&document.querySelector('#userGraphPanel').classList.contains('graph-expanded'))}
function node(page,id){return page.locator('#graphPlot .graph-node[data-user-id="'+id+'"]')}
async function counts(page){return page.locator('#graphPlot').evaluate(el=>({nodes:el.querySelectorAll('.graph-node').length,edges:el.querySelectorAll('line[marker-end]').length,plots:document.querySelectorAll('#graphPlot').length}))}
async function cardFits(page){
 const bounds=await page.locator('#graphTooltip').evaluate(el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:innerWidth,height:innerHeight}});
 assert.ok(bounds.x>=-1&&bounds.y>=-1&&bounds.right<=bounds.width+1&&bounds.bottom<=bounds.height+1,JSON.stringify(bounds));
}
async function openGraph(page){await page.locator('#graphFullscreenBtn').click();await expanded(page);await page.waitForTimeout(120)}
async function watch(context){
 const requests=[],errors=[];const page=await context.newPage();
 page.on('pageerror',error=>errors.push(error.message));
 page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/v1/'))requests.push({method:request.method(),path:new URL(request.url()).pathname})});
 await page.route('**/api/v1/**',route=>route.request().method()==='GET'?route.continue():route.fulfill({status:500,json:{error:{message:'Graph viewing must remain read-only'}}}));
 return {page,requests,errors};
}
async function noWrites(watched){assert.deepEqual(watched.errors,[]);assert.ok(watched.requests.every(item=>item.method==='GET'),JSON.stringify(watched.requests.filter(item=>item.method!=='GET')))}

(async()=>{
 await fs.mkdir(OUT,{recursive:true});
 const browser=await chromium.launch({channel:'chrome',headless:true});
 let current;
 try{
  const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});contexts.push(context);
  const watched=await watch(context),page=watched.page;current=page;
  const [dataset,bundle]=await Promise.all(['/dataset','/bundle'].map(async suffix=>{
   const response=await context.request.get(BASE+'/api/v1/simulations/'+JOB+suffix);assert.equal(response.status(),200);return response.json();
  }));
  const seed=dataset.users.find(user=>user.user_id===bundle.request.publisher_ids[0]);
  const graphSeed=bundle.graph.nodes.find(item=>item.id===seed.user_id);
  const expected={nodes:bundle.graph.nodes.filter(item=>item.activated).length,edges:bundle.graph.edges.length,plots:1};
  await page.goto(BASE+'/?job='+JOB);await loaded(page);
  await record('saved graph retains all participants and hover exposes actual person fields',async()=>{
   assert.deepEqual(await counts(page),expected);assert.equal(expected.nodes,376);assert.equal(expected.edges,375);
   await node(page,seed.user_id).locator('circle').hover();await page.locator('#graphTooltip').waitFor({state:'visible'});
   const text=await page.locator('#graphTooltip').innerText();
   for(const value of [seed.display_name,seed.user_id,seed.profile.region,seed.profile.occupation_context,...seed.profile.interests])assert.ok(text.includes(value),'Missing user field: '+value);
   assert.ok(text.includes(graphSeed.initial_opinion.toFixed(3)));assert.ok(text.includes(graphSeed.final_opinion.toFixed(3)));
   assert.ok(text.includes('初始发布'));await cardFits(page);
   assert.ok((await node(page,seed.user_id).getAttribute('aria-describedby')||'').includes('graphTooltip'));
   await page.screenshot({path:path.join(OUT,'normal-hover-desktop.png')});
   await page.mouse.move(5,5);await page.locator('#graphTooltip').waitFor({state:'hidden'});
  });
  await record('keyboard focus and click keep the selected person detail after hover ends',async()=>{
   await node(page,seed.user_id).focus();await page.locator('#graphTooltip').waitFor({state:'visible'});
   await page.keyboard.press('Enter');assert.ok((await page.locator('#graphDetail').innerText()).includes(seed.user_id));
   await page.locator('#graphFullscreenBtn').focus();await page.mouse.move(5,5);await page.locator('#graphTooltip').waitFor({state:'hidden'});
   assert.ok((await page.locator('#graphDetail').innerText()).includes(seed.user_id));
   await node(page,seed.user_id).locator('circle').click();await page.mouse.move(5,5);await page.locator('#graphFullscreenBtn').focus();
   assert.ok((await page.locator('#graphDetail').innerText()).includes(seed.display_name));
  });
  let nativeFullscreen=false;
  await record('fullscreen fit and zoom preserve nodes and edges and allow an unclipped hover card',async()=>{
   await openGraph(page);nativeFullscreen=await page.evaluate(()=>!!document.fullscreenElement);
   const size=await page.locator('#graphFullscreenDialog').evaluate(el=>{const r=el.getBoundingClientRect();return {w:r.width,h:r.height,vw:innerWidth,vh:innerHeight}});
   assert.ok(size.w>=size.vw-35&&size.h>=size.vh-35,JSON.stringify(size));assert.deepEqual(await counts(page),expected);
   await page.locator('#graphFitBtn').click();const fit=parseFloat(await page.locator('#graphZoomLabel').innerText());assert.ok(fit>0&&fit<=100);
   await page.locator('#graphZoomIn').click();const larger=parseFloat(await page.locator('#graphZoomLabel').innerText());assert.ok(larger>fit);
   await page.locator('#graphZoomOut').click();assert.ok(parseFloat(await page.locator('#graphZoomLabel').innerText())<larger);
   await page.locator('#graphActualSizeBtn').click();assert.equal(parseFloat(await page.locator('#graphZoomLabel').innerText()),100);
   await node(page,seed.user_id).locator('circle').hover();await page.locator('#graphTooltip').waitFor({state:'visible'});await cardFits(page);
   assert.ok((await page.locator('#graphTooltip').innerText()).includes(seed.display_name));
   await page.screenshot({path:path.join(OUT,'fullscreen-hover-desktop.png')});
   await page.mouse.wheel(0,60);await page.locator('#graphTooltip').waitFor({state:'hidden'});
   await node(page,seed.user_id).locator('circle').hover();await page.locator('#graphTooltip').waitFor({state:'visible'});
   await page.locator('#graphPlot').evaluate(el=>{el.scrollTop+=50;el.dispatchEvent(new Event('scroll'))});await page.locator('#graphTooltip').waitFor({state:'hidden'});
   assert.deepEqual(await counts(page),expected);
  });
  await record('closing and repeated fullscreen entry restore one original graph and focus',async()=>{
   await page.locator('#graphFullscreenClose').click();await closed(page);assert.deepEqual(await counts(page),expected);
   assert.equal(await page.evaluate(()=>document.activeElement.id),'graphFullscreenBtn');
   assert.equal(await page.evaluate(()=>document.body.style.overflow),'');
   await openGraph(page);await page.keyboard.press('Escape');await closed(page);
   await openGraph(page);await page.locator('#graphFullscreenClose').click();await closed(page);
   assert.deepEqual(await counts(page),expected);assert.ok(await page.locator('#graphTooltip').isHidden());
  });
  await noWrites(watched);await context.close();

  const fallback=await browser.newContext({viewport:{width:360,height:820},deviceScaleFactor:1,hasTouch:true,isMobile:true});contexts.push(fallback);
  await fallback.addInitScript(()=>{Element.prototype.requestFullscreen=function(){window.__graphFullscreenAttempts=(window.__graphFullscreenAttempts||0)+1;return Promise.reject(new DOMException('Explicit test denial','NotAllowedError'))}});
  const mobile=await watch(fallback);current=mobile.page;
  await mobile.page.goto(BASE+'/?job='+JOB);await loaded(mobile.page);
  await record('denied browser fullscreen uses a usable mobile window-sized fallback',async()=>{
   await openGraph(mobile.page);assert.equal(await mobile.page.evaluate(()=>!!document.fullscreenElement),false);
   assert.ok(await mobile.page.evaluate(()=>(window.__graphFullscreenAttempts||0)>0));assert.deepEqual(await counts(mobile.page),expected);
   const bounds=await mobile.page.evaluate(()=>({viewport:innerWidth,scroll:document.documentElement.scrollWidth,dialog:document.querySelector('#graphFullscreenDialog').getBoundingClientRect().width}));assert.ok(bounds.scroll<=bounds.viewport+1,JSON.stringify(bounds));assert.ok(bounds.dialog>=bounds.viewport-30);
   await mobile.page.locator('#graphActualSizeBtn').click();await node(mobile.page,seed.user_id).locator('circle').tap();await mobile.page.locator('#graphTooltip').waitFor({state:'visible'});await cardFits(mobile.page);
   assert.ok((await mobile.page.locator('#graphDetail').innerText()).includes(seed.user_id));
   await mobile.page.screenshot({path:path.join(OUT,'fullscreen-hover-mobile.png')});
   await mobile.page.keyboard.press('Escape');await closed(mobile.page);assert.deepEqual(await counts(mobile.page),expected);
   assert.ok(await mobile.page.locator('#graphTooltip').isHidden());
  });
  await noWrites(mobile);await fallback.close();

  const legacy=structuredClone(bundle),legacyData=structuredClone(dataset),malicious='<img src=x onerror="window.__graphXss=true">合成人员';
  legacyData.users=[{user_id:seed.user_id,display_name:malicious,cohort_id:seed.cohort_id,role:'audience'}];
  legacy.graph={graph_type:legacy.graph.graph_type,nodes:[{id:seed.user_id,label:malicious,cohort_id:seed.cohort_id,role:'audience',activated:true,activated_at_step:0,parent_user_id:null,depth:0}],edges:[]};
  legacy.request={...legacy.request,engine:'ic_demo',steps:18};delete legacy.request.run_until_extinct;
  legacy.metadata={...legacy.metadata,engine:'ic_demo'};delete legacy.agents;delete legacy.propagation;delete legacy.opinions;delete legacy.llm;
  const old=await browser.newContext({viewport:{width:1100,height:900}});contexts.push(old);const oldWatched=await watch(old);current=oldWatched.page;
  await oldWatched.page.route('**/api/v1/simulations/'+JOB+'**',async route=>{
   const resource=new URL(route.request().url()).pathname.split('/').at(-1);
   return route.fulfill({json:resource==='dataset'?legacyData:resource==='bundle'?legacy:{job_id:JOB,status:'completed',request:legacy.request,summary:legacy.summary,metadata:legacy.metadata,finished_at:'2026-10-31T12:56:12Z'}});
  });
  await oldWatched.page.goto(BASE+'/?job='+JOB);await loaded(oldWatched.page);
  await record('legacy nodes with missing profile fields remain safe literal text',async()=>{
   await node(oldWatched.page,seed.user_id).locator('circle').hover();await oldWatched.page.locator('#graphTooltip').waitFor({state:'visible'});
   assert.ok((await oldWatched.page.locator('#graphTooltip').innerText()).includes(malicious));
   assert.equal(await oldWatched.page.locator('#graphTooltip img, #graphTooltip [onerror]').count(),0);assert.equal(await oldWatched.page.evaluate(()=>window.__graphXss),undefined);
   await cardFits(oldWatched.page);await openGraph(oldWatched.page);await oldWatched.page.locator('#graphFullscreenClose').click();await closed(oldWatched.page);
  });
  await noWrites(oldWatched);await old.close();
  const report={status:'pass',checks,native_fullscreen_observed:nativeFullscreen,inference:'none; read-only saved history and explicit legacy fixture',screenshots:['normal-hover-desktop.png','fullscreen-hover-desktop.png','fullscreen-hover-mobile.png']};
  await fs.writeFile(path.join(OUT,'graph-fullscreen-ui-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,nativeFullscreen,report:path.join(OUT,'graph-fullscreen-ui-report.json')}));
 }catch(error){if(current&&!current.isClosed())await current.screenshot({path:path.join(OUT,'failure.png')}).catch(()=>{});throw error}
 finally{for(const context of contexts)await context.close().catch(()=>{});await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
