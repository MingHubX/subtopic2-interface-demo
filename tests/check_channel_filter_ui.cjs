/* Read-only channel-filter acceptance on a saved result. No simulation or model calls. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const ROOT=path.resolve(__dirname,'..');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const JOB=process.env.DEMO_HISTORY_JOB||'e3f70ce30fca4876b48565fb4d210706';
const OUT=path.join(ROOT,'output/playwright/channel-filter-ui');
const checks=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
async function loaded(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));await page.waitForFunction(()=>document.querySelectorAll('#graphPlot .graph-node').length>0)}
async function expanded(page,prefix){const panel=prefix==='graph'?'userGraphPanel':prefix+'Panel';await page.waitForFunction(([p,id])=>document.querySelector('#'+p+'FullscreenDialog').open&&document.querySelector('#'+id).classList.contains('graph-expanded'),[prefix,panel])}
async function closed(page,prefix){const panel=prefix==='graph'?'userGraphPanel':prefix+'Panel';await page.waitForFunction(([p,id])=>!document.querySelector('#'+p+'FullscreenDialog').open&&!document.querySelector('#'+id).classList.contains('graph-expanded'),[prefix,panel])}
async function waitFilter(page){await page.waitForTimeout(180)}
function bothSet(observations){
  const byUser=new Map();
  observations.forEach(observation=>{const kind=observation.delivery_channel;if(kind!=='share'&&kind!=='recommendation')return;const id=observation.target_user_id;if(!byUser.has(id))byUser.set(id,new Set());byUser.get(id).add(kind)});
  return new Set([...byUser].filter(([,kinds])=>kinds.has('share')&&kinds.has('recommendation')).map(([id])=>id));
}
function expectedBothOverview(edges,nodes,both){
  const active=nodes.filter(node=>node.activated),activeIds=new Set(active.map(node=>node.id)),first=new Map(edges.map(edge=>[edge.target,edge])),targets=new Set([...both].filter(id=>activeIds.has(id)&&first.has(id)));
  const candidate=[...targets].map(id=>first.get(id)).filter(edge=>edge.delivery_channel==='share'||edge.delivery_channel==='recommendation'),parents=new Set(candidate.map(edge=>edge.source));
  const visible=active.filter(node=>node.parent_user_id===null||node.parent_user_id===undefined||targets.has(node.id)||parents.has(node.id)),ids=new Set(visible.map(node=>node.id));
  return {nodes:visible.length,edges:candidate.filter(edge=>ids.has(edge.source)&&ids.has(edge.target)).length};
}
function expectedBothPost(edges,posts,observations,both){
  const received=new Set(observations.filter(observation=>both.has(observation.target_user_id)&&(observation.delivery_channel==='share'||observation.delivery_channel==='recommendation')).map(observation=>observation.post_id));
  const byId=new Map(posts.map(post=>[post.post_id,post])),parents=new Set([...received].map(id=>byId.get(id)?.parent_post_id).filter(Boolean));
  const visible=posts.filter(post=>!post.parent_post_id||received.has(post.post_id)||parents.has(post.post_id)),ids=new Set(visible.map(post=>post.post_id));
  const visibleEdges=edges.filter(edge=>received.has(edge.target_post_id)&&ids.has(edge.source_post_id)&&ids.has(edge.target_post_id)&&(edge.delivery_channel==='share'||edge.delivery_channel==='recommendation'));
  return {nodes:visible.length,edges:visibleEdges.length};
}
function expected(edges,nodes,channel,isPost){
  const selected=edges.filter(edge=>channel==='all'||edge.delivery_channel===channel),endpoints=new Set();
  selected.forEach(edge=>{endpoints.add(isPost?edge.source_post_id:edge.source);endpoints.add(isPost?edge.target_post_id:edge.target)});
  const active=isPost?nodes:nodes.filter(node=>node.activated);
  const visible=active.filter(node=>channel==='all'||(isPost?!node.parent_post_id:(node.parent_user_id===null||node.parent_user_id===undefined))||endpoints.has(isPost?node.post_id:node.id));
  const ids=new Set(visible.map(node=>isPost?node.post_id:node.id));
  const visibleEdges=selected.filter(edge=>ids.has(isPost?edge.source_post_id:edge.source)&&ids.has(isPost?edge.target_post_id:edge.target));
  return {nodes:visible.length,edges:visibleEdges.length};
}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});
  const page=await context.newPage(),errors=[],requests=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/v1/'))requests.push({method:request.method(),path:new URL(request.url()).pathname})});
  await page.route('**/api/v1/**',route=>route.request().method()==='GET'?route.continue():route.fulfill({status:500,json:{error:{message:'Channel-filter viewing must remain read-only'}}}));
  try{
    const [dataset,bundle]=await Promise.all(['/dataset','/bundle'].map(async suffix=>{const response=await context.request.get(BASE+'/api/v1/simulations/'+JOB+suffix);assert.equal(response.status(),200);return response.json()}));
    const graph=structuredClone(bundle),data=structuredClone(dataset);
    graph.metadata={...graph.metadata,delivery_mode:'share_plus_recommendation',recommendation_mode:'xiaohongshu_like_v1'};
    graph.request={...graph.request,recommendation_parameters:{...(graph.request.recommendation_parameters||{}),mode:'xiaohongshu_like_v1'}};
    const observations=graph.propagation.observations||[],obsCounts=new Map();
    observations.forEach(observation=>obsCounts.set(observation.target_user_id,(obsCounts.get(observation.target_user_id)||0)+1));
    const activeIds=new Set(graph.graph.nodes.filter(node=>node.activated).map(node=>node.id)),firstTargets=new Set(graph.graph.edges.map(edge=>edge.target));
    const bothTarget=[...obsCounts].find(([id,count])=>count>=2&&activeIds.has(id)&&firstTargets.has(id))?.[0];
    assert.ok(bothTarget,'fixture needs a user with two receive records');
    let seenBoth=0;
    observations.forEach((observation,index)=>{observation.delivery_channel=observation.target_user_id===bothTarget?(seenBoth++===0?'share':'recommendation'):index%3===0?'recommendation':'share'});
    const both=bothSet(observations);assert.ok(both.has(bothTarget));
    let index=0;
    graph.graph.edges.forEach(edge=>{edge.delivery_channel=index++%3===0?'recommendation':'share'});
    graph.propagation.edges.forEach(edge=>{edge.delivery_channel=index++%3===0?'recommendation':'share'});
    const relationGraphEdge=graph.graph.edges.find(edge=>!both.has(edge.target));assert.ok(relationGraphEdge);relationGraphEdge.delivery_channel='relation';
    const receivedPosts=new Set(observations.filter(observation=>both.has(observation.target_user_id)&&(observation.delivery_channel==='share'||observation.delivery_channel==='recommendation')).map(observation=>observation.post_id));
    const relationPostEdge=graph.propagation.edges.find(edge=>!receivedPosts.has(edge.target_post_id));if(relationPostEdge)relationPostEdge.delivery_channel='relation';
    assert.ok(graph.graph.edges.some(edge=>edge.delivery_channel==='share')&&graph.graph.edges.some(edge=>edge.delivery_channel==='recommendation')&&graph.graph.edges.some(edge=>edge.delivery_channel==='relation'));
    const graphAll=expected(graph.graph.edges,graph.graph.nodes,'all',false),graphShare=expected(graph.graph.edges,graph.graph.nodes,'share',false),graphRec=expected(graph.graph.edges,graph.graph.nodes,'recommendation',false),graphBoth=expectedBothOverview(graph.graph.edges,graph.graph.nodes,both);
    const postAll=expected(graph.propagation.edges,graph.propagation.posts,'all',true),postShare=expected(graph.propagation.edges,graph.propagation.posts,'share',true),postRec=expected(graph.propagation.edges,graph.propagation.posts,'recommendation',true),postBoth=expectedBothPost(graph.propagation.edges,graph.propagation.posts,observations,both);
    await page.route('**/api/v1/simulations/'+JOB+'**',route=>{const resource=new URL(route.request().url()).pathname.split('/').at(-1);return route.fulfill({json:resource==='dataset'?data:resource==='bundle'?{job_id:JOB,status:'completed',request:graph.request,summary:graph.summary,metadata:graph.metadata,finished_at:'2026-10-31T12:56:12Z',graph:graph.graph,propagation:graph.propagation,agents:graph.agents,opinions:graph.opinions,timeseries:graph.timeseries,cohorts:graph.cohorts,llm:graph.llm}:{job_id:JOB,status:'completed',request:graph.request,summary:graph.summary,metadata:graph.metadata}})});
    await page.goto(BASE+'/?job='+JOB);await loaded(page);

    await record('overview defaults to all and only shows the selected channel',async()=>{
      const inlineAll=await page.locator('#graphPlot line[data-delivery-channel]').count();assert.equal(inlineAll,graphAll.edges);
      await page.locator('#graphFullscreenBtn').click();await expanded(page,'graph');assert.ok(await page.locator('#graphChannelFilter').isVisible());
      assert.equal(await page.locator('#graphChannelFilter [aria-pressed="true"]').getAttribute('data-channel'),'all');
      assert.equal(await page.locator('#graphPlot .graph-node').count(),graphAll.nodes);assert.equal(await page.locator('#graphPlot line[data-delivery-channel]').count(),graphAll.edges);
      await page.locator('#graphChannelFilter button[data-channel="share"]').click();await waitFilter(page);
      assert.equal(await page.locator('#graphPlot .graph-node').count(),graphShare.nodes);assert.equal(await page.locator('#graphPlot line[data-delivery-channel]').count(),graphShare.edges);
      assert.equal(await page.locator('#graphPlot line[data-delivery-channel]:not([data-delivery-channel="share"])').count(),0);
      assert.ok((await page.locator('#graphLegend').textContent()).includes('关系分享'));
      await page.locator('#graphChannelFilter button[data-channel="recommendation"]').click();await waitFilter(page);
      assert.equal(await page.locator('#graphPlot .graph-node').count(),graphRec.nodes);assert.equal(await page.locator('#graphPlot line[data-delivery-channel]').count(),graphRec.edges);
      assert.equal(await page.locator('#graphPlot line[data-delivery-channel]:not([data-delivery-channel="recommendation"])').count(),0);
      assert.ok((await page.locator('#graphLegend').textContent()).includes('推荐'));
      await page.locator('#graphChannelFilter button[data-channel="both"]').click();await waitFilter(page);
      assert.equal(await page.locator('#graphPlot .graph-node').count(),graphBoth.nodes);assert.equal(await page.locator('#graphPlot line[data-delivery-channel]').count(),graphBoth.edges);
      assert.equal(await page.locator('#graphPlot line[data-delivery-channel]:not([data-delivery-channel="share"]):not([data-delivery-channel="recommendation"])').count(),0);
      assert.ok((await page.locator('#graphLegend').textContent()).includes(`${both.size} 名用户同时收到分享和推荐`));
    });

    await record('filtered overview PDF contains the current channel and closing restores the inline graph',async()=>{
      await page.locator('#graphChannelFilter button[data-channel="share"]').click();await waitFilter(page);
      const [popup]=await Promise.all([page.waitForEvent('popup'),page.locator('#graphPdfBtn').click()]);
      await popup.waitForLoadState('domcontentloaded');await popup.locator('svg').waitFor({timeout:10000});
      assert.ok((await popup.locator('body').textContent()).includes('渠道筛选：仅分享'));
      assert.equal(await popup.locator('svg line[data-delivery-channel]:not([data-delivery-channel="share"])').count(),0);
      await popup.close();
      await page.locator('#graphFullscreenClose').click();await closed(page,'graph');await waitFilter(page);
      assert.equal(await page.locator('#graphPlot line[data-delivery-channel]').count(),graphAll.edges);
    });

    await record('post fullscreen filters posts and source connections by the same channels',async()=>{
      await page.locator('#postGraphFullscreenBtn').click();await expanded(page,'postGraph');assert.ok(await page.locator('#postGraphChannelFilter').isVisible());
      assert.equal(await page.locator('#postGraphPlot .post-node').count(),postAll.nodes);assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]').count(),postAll.edges);
      await page.locator('#postGraphChannelFilter button[data-channel="share"]').click();await waitFilter(page);
      assert.equal(await page.locator('#postGraphPlot .post-node').count(),postShare.nodes);assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]').count(),postShare.edges);
      assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]:not([data-delivery-channel="share"])').count(),0);
      assert.ok((await page.locator('#postGraphSummary').textContent()).includes('当前筛选：仅分享'));
      await page.locator('#postGraphChannelFilter button[data-channel="recommendation"]').click();await waitFilter(page);
      assert.equal(await page.locator('#postGraphPlot .post-node').count(),postRec.nodes);assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]').count(),postRec.edges);
      assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]:not([data-delivery-channel="recommendation"])').count(),0);
      await page.locator('#postGraphChannelFilter button[data-channel="both"]').click();await waitFilter(page);
      assert.equal(await page.locator('#postGraphPlot .post-node').count(),postBoth.nodes);assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]').count(),postBoth.edges);
      assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]:not([data-delivery-channel="share"]):not([data-delivery-channel="recommendation"])').count(),0);
      assert.ok((await page.locator('#postGraphSummary').textContent()).includes(`${both.size} 名用户同时收到分享和推荐`));
      await page.locator('#postGraphFullscreenClose').click();await closed(page,'postGraph');await waitFilter(page);
      assert.equal(await page.locator('#postGraphPlot line[data-delivery-channel]').count(),postAll.edges);
    });

    assert.deepEqual(errors,[]);assert.ok(requests.every(row=>row.method==='GET'),JSON.stringify(requests.filter(row=>row.method!=='GET')));
    const report={status:'pass',checks,channels:{overview:graphShare.edges+' share / '+graphRec.edges+' recommendation',post:postShare.edges+' share / '+postRec.edges+' recommendation'},inference:'none; read-only saved history with explicit channel-tagged fixture'};
    await fs.writeFile(path.join(OUT,'channel-filter-ui-report.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'channel-filter-ui-report.json')}));
  } finally {await context.close().catch(()=>{});await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
