/* Read-only acceptance of full post paths using one saved result. No inference. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const ROOT=path.resolve(__dirname,'..');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const JOB=process.env.DEMO_HISTORY_JOB||'e3f70ce30fca4876b48565fb4d210706';
const OUT=path.join(ROOT,'output/playwright/post-graph-fullscreen-ui');
const checks=[],contexts=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
async function loaded(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));await page.waitForFunction(()=>document.querySelectorAll('#postGraphPlot .post-node').length>0)}
async function expanded(page){await page.waitForFunction(()=>document.querySelector('#postGraphFullscreenDialog').open&&document.querySelector('#postGraphPanel').classList.contains('graph-expanded'))}
async function closed(page){await page.waitForFunction(()=>!document.querySelector('#postGraphFullscreenDialog').open&&!document.querySelector('#postGraphPanel').classList.contains('graph-expanded'))}
function postNode(page,id){return page.locator('#postGraphPlot .post-node[data-post-id="'+id+'"]')}
async function counts(page){return page.locator('#postGraphPlot').evaluate(el=>({nodes:el.querySelectorAll('.post-node').length,edges:el.querySelectorAll('line[data-source-post]').length,plots:document.querySelectorAll('#postGraphPlot').length}))}
async function cardFits(page){
 const box=await page.locator('#postGraphTooltip').evaluate(el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,w:innerWidth,h:innerHeight}});
 assert.ok(box.x>=-1&&box.y>=-1&&box.right<=box.w+1&&box.bottom<=box.h+1,JSON.stringify(box));
}
async function openGraph(page){await page.locator('#postGraphFullscreenBtn').click();await expanded(page);await page.waitForTimeout(150)}
async function watch(context){
 const requests=[],errors=[],page=await context.newPage();
 page.on('pageerror',error=>errors.push(error.message));
 page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/v1/'))requests.push({method:request.method(),path:new URL(request.url()).pathname})});
 await page.route('**/api/v1/**',route=>route.request().method()==='GET'?route.continue():route.fulfill({status:500,json:{error:{message:'Saved post viewing must remain read-only'}}}));
 return {page,requests,errors};
}
async function noWrites(watched){assert.deepEqual(watched.errors,[]);assert.ok(watched.requests.every(row=>row.method==='GET'),JSON.stringify(watched.requests.filter(row=>row.method!=='GET')))}

(async()=>{
 await fs.mkdir(OUT,{recursive:true});
 const browser=await chromium.launch({channel:'chrome',headless:true});let current;
 try{
  const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});contexts.push(context);
  const watched=await watch(context),page=watched.page;current=page;
  const [dataset,bundle]=await Promise.all(['/dataset','/bundle'].map(async suffix=>{const response=await context.request.get(BASE+'/api/v1/simulations/'+JOB+suffix);assert.equal(response.status(),200);return response.json()}));
  const posts=bundle.propagation.posts,seedPost=posts.find(post=>post.action==='seed')||posts[0],childPost=posts.find(post=>post.parent_post_id),seed=dataset.users.find(user=>user.user_id===seedPost.author_id);
  const graphSeed=bundle.graph.nodes.find(node=>node.id===seed.user_id),expected={nodes:posts.length,edges:bundle.propagation.edges.length,plots:1};
  await page.goto(BASE+'/?job='+JOB);await loaded(page);
  await record('saved full post path preserves 597 posts and hover shows the actual author and post',async()=>{
   assert.deepEqual(await counts(page),expected);assert.equal(expected.nodes,597);assert.equal(expected.edges,596);
   const repeat=posts.find(post=>posts.filter(other=>other.author_id===post.author_id).length>1);assert.ok(repeat);
   assert.equal(await page.locator('#postGraphPlot .post-node[data-author-id="'+repeat.author_id+'"]').count(),posts.filter(post=>post.author_id===repeat.author_id).length);
   await postNode(page,seedPost.post_id).locator('circle').hover();await page.locator('#postGraphTooltip').waitFor({state:'visible'});
   const text=await page.locator('#postGraphTooltip').innerText();
   for(const value of [seed.display_name,seed.user_id,seedPost.post_id,seed.profile.region,seed.profile.occupation_context,...seed.profile.interests])assert.ok(text.includes(value),'Missing actual value: '+value);
   assert.ok(text.includes(graphSeed.initial_opinion.toFixed(3)));assert.ok(text.includes(graphSeed.final_opinion.toFixed(3)));assert.ok(text.includes('初始'));
   assert.ok((await postNode(page,seedPost.post_id).getAttribute('aria-describedby')||'').includes('postGraphTooltip'));await cardFits(page);
   await page.screenshot({path:path.join(OUT,'post-normal-hover-desktop.png')});
   await page.mouse.move(5,5);await page.locator('#postGraphTooltip').waitFor({state:'hidden'});
  });
  await record('post focus and click retain the exact source evidence and choose its author agent',async()=>{
   assert.ok(childPost);await postNode(page,childPost.post_id).focus();await page.locator('#postGraphTooltip').waitFor({state:'visible'});await page.keyboard.press('Enter');
   const detail=await page.locator('#postGraphDetail').innerText();
   for(const value of [childPost.post_id,childPost.author_id,childPost.parent_post_id,childPost.source_observation_id])assert.ok(detail.includes(value),'Missing post detail: '+value);
   assert.equal(await page.locator('#agentSelect').inputValue(),childPost.author_id);assert.equal(await postNode(page,childPost.post_id).getAttribute('aria-current'),'true');
   await page.locator('#postGraphFullscreenBtn').focus();await page.mouse.move(5,5);await page.locator('#postGraphTooltip').waitFor({state:'hidden'});assert.equal(await page.locator('#postGraphDetail').innerText(),detail);
  });
  let nativeFullscreen=false;
  await record('post fullscreen fit zoom and hover preserve every path and the selected post',async()=>{
   await openGraph(page);nativeFullscreen=await page.evaluate(()=>document.fullscreenElement?.id==='postGraphFullscreenStage');
   const size=await page.locator('#postGraphFullscreenDialog').evaluate(el=>{const r=el.getBoundingClientRect();return {w:r.width,h:r.height,vw:innerWidth,vh:innerHeight}});assert.ok(size.w>=size.vw-35&&size.h>=size.vh-35,JSON.stringify(size));
   assert.deepEqual(await counts(page),expected);assert.equal(await postNode(page,childPost.post_id).getAttribute('aria-current'),'true');assert.ok((await page.locator('#postGraphDetail').innerText()).includes(childPost.post_id));
   await page.locator('#postGraphFitBtn').click();const fit=parseFloat(await page.locator('#postGraphZoomLabel').innerText());assert.ok(fit>0&&fit<=100);
   await page.locator('#postGraphZoomIn').click();const larger=parseFloat(await page.locator('#postGraphZoomLabel').innerText());assert.ok(larger>fit);
   await page.locator('#postGraphZoomOut').click();assert.ok(parseFloat(await page.locator('#postGraphZoomLabel').innerText())<larger);
   await page.locator('#postGraphActualSizeBtn').click();assert.equal(parseFloat(await page.locator('#postGraphZoomLabel').innerText()),100);
   await postNode(page,seedPost.post_id).locator('circle').hover();await page.locator('#postGraphTooltip').waitFor({state:'visible'});await cardFits(page);
   assert.ok((await page.locator('#postGraphTooltip').innerText()).includes(seed.display_name));await page.screenshot({path:path.join(OUT,'post-fullscreen-hover-desktop.png')});
   await page.mouse.wheel(0,60);await page.locator('#postGraphTooltip').waitFor({state:'hidden'});assert.deepEqual(await counts(page),expected);
  });
  await record('exit Escape and repeated entry restore one post graph and keep the overview independent',async()=>{
   await page.locator('#postGraphFullscreenClose').click();await closed(page);assert.deepEqual(await counts(page),expected);
   assert.equal(await page.evaluate(()=>document.activeElement.id),'postGraphFullscreenBtn');assert.equal(await page.evaluate(()=>document.body.style.overflow),'');
   assert.equal(await postNode(page,childPost.post_id).getAttribute('aria-current'),'true');
   await openGraph(page);await page.keyboard.press('Escape');await closed(page);
   await openGraph(page);await page.locator('#postGraphFullscreenClose').click();await closed(page);assert.ok(await page.locator('#postGraphTooltip').isHidden());
   await page.locator('#graphFullscreenBtn').click();await page.waitForFunction(()=>document.querySelector('#graphFullscreenDialog').open);assert.equal(await page.locator('#postGraphFullscreenDialog').evaluate(el=>el.open),false);
   await page.locator('#graphFullscreenClose').click();await page.waitForFunction(()=>!document.querySelector('#graphFullscreenDialog').open);assert.deepEqual(await counts(page),expected);
   assert.equal(await page.locator('#graphPlot .graph-node').count(),376);
  });
  await noWrites(watched);await context.close();

  const fallback=await browser.newContext({viewport:{width:360,height:820},deviceScaleFactor:1,hasTouch:true,isMobile:true});contexts.push(fallback);
  await fallback.addInitScript(()=>{Element.prototype.requestFullscreen=function(){window.__postFullscreenAttempts=(window.__postFullscreenAttempts||0)+1;return Promise.reject(new DOMException('Explicit test denial','NotAllowedError'))}});
  const mobile=await watch(fallback);current=mobile.page;await mobile.page.goto(BASE+'/?job='+JOB);await loaded(mobile.page);
  await record('denied native fullscreen keeps the post path usable and author card contained on phones',async()=>{
   await openGraph(mobile.page);assert.equal(await mobile.page.evaluate(()=>!!document.fullscreenElement),false);assert.ok(await mobile.page.evaluate(()=>(window.__postFullscreenAttempts||0)>0));
   const bounds=await mobile.page.evaluate(()=>({viewport:innerWidth,scroll:document.documentElement.scrollWidth,dialog:document.querySelector('#postGraphFullscreenDialog').getBoundingClientRect().width}));assert.ok(bounds.scroll<=bounds.viewport+1,JSON.stringify(bounds));assert.ok(bounds.dialog>=bounds.viewport-30);
   assert.deepEqual(await counts(mobile.page),expected);await mobile.page.locator('#postGraphActualSizeBtn').click();await postNode(mobile.page,seedPost.post_id).locator('circle').tap();await mobile.page.locator('#postGraphTooltip').waitFor({state:'visible'});await cardFits(mobile.page);
   assert.ok((await mobile.page.locator('#postGraphDetail').innerText()).includes(seedPost.post_id));await mobile.page.screenshot({path:path.join(OUT,'post-fullscreen-hover-mobile.png')});
   await mobile.page.keyboard.press('Escape');await closed(mobile.page);assert.deepEqual(await counts(mobile.page),expected);assert.ok(await mobile.page.locator('#postGraphTooltip').isHidden());
  });
  await noWrites(mobile);await fallback.close();

  const legacy=structuredClone(bundle),legacyData=structuredClone(dataset),malicious='<img src=x onerror="window.__postGraphXss=true">合成人员';
  legacyData.users=[{user_id:seed.user_id,display_name:malicious,cohort_id:seed.cohort_id,role:'audience'}];
  legacy.graph={graph_type:legacy.graph.graph_type,nodes:[{id:seed.user_id,label:malicious,cohort_id:seed.cohort_id,role:'audience',activated:true,activated_at_step:0,parent_user_id:null,depth:0}],edges:[]};
  legacy.propagation={graph_type:legacy.propagation.graph_type,posts:[{...seedPost,text:malicious}],edges:[],observations:[]};
  legacy.agents={...legacy.agents,policy:'local_rules',items:[{user_id:seed.user_id,role:'audience',memory_count:0,post_count:1,memories:[],reflections:[],plan:null}],decisions:[]};
  legacy.request={...legacy.request,engine:'local_agent_demo',steps:18};delete legacy.request.run_until_extinct;
  legacy.metadata={...legacy.metadata,engine:'local_agent_demo'};delete legacy.opinions;delete legacy.llm;
  const old=await browser.newContext({viewport:{width:1100,height:900}});contexts.push(old);const oldWatched=await watch(old);current=oldWatched.page;
  await oldWatched.page.route('**/api/v1/simulations/'+JOB+'**',async route=>{const resource=new URL(route.request().url()).pathname.split('/').at(-1);return route.fulfill({json:resource==='dataset'?legacyData:resource==='bundle'?legacy:{job_id:JOB,status:'completed',request:legacy.request,summary:legacy.summary,metadata:legacy.metadata,finished_at:'2026-10-31T12:56:12Z'}})});
  await oldWatched.page.goto(BASE+'/?job='+JOB);await loaded(oldWatched.page);
  await record('older rule-agent paths with missing optional person fields remain literal safe text',async()=>{
   assert.deepEqual(await counts(oldWatched.page),{nodes:1,edges:0,plots:1});await postNode(oldWatched.page,seedPost.post_id).locator('circle').hover();await oldWatched.page.locator('#postGraphTooltip').waitFor({state:'visible'});
   assert.ok((await oldWatched.page.locator('#postGraphTooltip').innerText()).includes(malicious));assert.equal(await oldWatched.page.locator('#postGraphTooltip img, #postGraphTooltip [onerror]').count(),0);assert.equal(await oldWatched.page.evaluate(()=>window.__postGraphXss),undefined);await cardFits(oldWatched.page);
   await openGraph(oldWatched.page);await oldWatched.page.locator('#postGraphFullscreenClose').click();await closed(oldWatched.page);assert.deepEqual(await counts(oldWatched.page),{nodes:1,edges:0,plots:1});
  });
  await noWrites(oldWatched);await old.close();
  const report={status:'pass',checks,native_fullscreen_observed:nativeFullscreen,inference:'none; read-only saved history and explicit legacy fixture',screenshots:['post-normal-hover-desktop.png','post-fullscreen-hover-desktop.png','post-fullscreen-hover-mobile.png']};
  await fs.writeFile(path.join(OUT,'post-graph-fullscreen-ui-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,nativeFullscreen,report:path.join(OUT,'post-graph-fullscreen-ui-report.json')}));
 }catch(error){if(current&&!current.isClosed())await current.screenshot({path:path.join(OUT,'failure.png')}).catch(()=>{});throw error}
 finally{for(const context of contexts)await context.close().catch(()=>{});await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
