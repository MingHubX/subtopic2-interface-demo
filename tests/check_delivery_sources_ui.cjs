/* Delivery-source UI acceptance with explicit in-memory records only.
 * All API traffic is intercepted. No simulation, model call or server write.
 */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const ROOT=path.resolve(__dirname,'..'),BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.join(ROOT,'output/playwright/delivery-sources-ui');
const MALICIOUS='合成读者<img src=x onerror="window.__deliveryXss=true">';
const data={schema_version:'1.0',dataset_id:'explicit-delivery-ui-fixture',data_version:'v1',provenance:{kind:'synthetic',description:'明确的消息来源界面夹具，不是真实模拟结果'},platform:{platform_id:'demo',name:'演示平台'},event:{event_id:'topic',title:'合成消息来源核对',fact_anchor:'仅用于界面验证'},contents:[{content_id:'c1',modality:'text',title:'合成内容',text:'【合成】消息来源展示测试。',stance:.8}],cohorts:[{cohort_id:'g1',name:'圈层一'},{cohort_id:'g2',name:'圈层二'}],users:Array.from({length:5},(_,i)=>({user_id:'u'+(i+1),display_name:i===0?'首发用户':i===1?MALICIOUS:i===4?'仅展示未打开':'合成用户'+(i+1),cohort_id:i<3?'g1':'g2',role:'audience',opinion:.4,profile:{activity_level:.7,interests:['文旅']}})),relations:[{source_user_id:'u1',target_user_id:'u2',activation_probability:1},{source_user_id:'u2',target_user_id:'u4',activation_probability:1}]};
const request={dataset_id:data.dataset_id,content_id:'c1',publisher_ids:['u1'],engine:'local_agent_demo',scenario_name:'明确的双通路界面夹具',steps:4,run_until_extinct:false,random_seed:11,opinion_parameters:{confidence_threshold:.5,convergence_rate:.25,endorse_probability:.6,criticize_probability:.2},time_parameters:{step_minutes:30,half_life_minutes:180,duration_minutes:120},agent_parameters:{memory_limit:40,retrieval_count:5,max_posts_per_agent:2,cooldown_steps:2,reflection_interval:3},recommendation_parameters:{mode:'xiaohongshu_like_v1'}};
function observation(id,target,source,post,step,channel){return {observation_id:id,memory_id:'m-'+id,post_id:post,source_user_id:source,target_user_id:target,step,elapsed_minutes:step*30,delivery_channel:channel,impression_id:channel==='recommendation'?'i-'+id:null,contact_probability:.5,base_contact_probability:.5,freshness_factor:.8};}
const observations=[observation('o3','u2','u3','p3',3,'recommendation'),observation('o2','u3','u1','p1',2,'recommendation'),observation('o4','u4','u2','p2',3,'share'),observation('o1','u2','u1','p1',1,'share')];
const posts=[{post_id:'p1',author_id:'u1',action:'seed',step:0,elapsed_minutes:0,parent_post_id:null,source_observation_id:null,root_post_id:'p1',depth:0,stance:.8,text:'合成首发'},{post_id:'p2',author_id:'u2',action:'endorse',step:1,elapsed_minutes:30,parent_post_id:'p1',source_observation_id:'o1',root_post_id:'p1',depth:1,stance:.8,text:'合成分享后发表'},{post_id:'p3',author_id:'u3',action:'endorse',step:2,elapsed_minutes:60,parent_post_id:'p1',source_observation_id:'o2',root_post_id:'p1',depth:1,stance:.8,text:'合成推荐后发表'},{post_id:'p4',author_id:'u4',action:'comment',step:3,elapsed_minutes:90,parent_post_id:'p2',source_observation_id:'o4',root_post_id:'p1',depth:2,stance:.4,text:'合成后续评论'}];
const edgeRows=posts.filter(post=>post.parent_post_id).map(post=>{const o=observations.find(row=>row.observation_id===post.source_observation_id);return {source_post_id:post.parent_post_id,target_post_id:post.post_id,source_user_id:o.source_user_id,target_user_id:post.author_id,observation_id:o.observation_id,impression_id:o.impression_id,step:post.step,elapsed_minutes:post.elapsed_minutes,delivery_channel:o.delivery_channel,action:post.action};});
const summary={population_users:5,initial_publishers:1,total_activated_users:4,newly_activated_users:3,total_posts:4,repeated_publications:0,max_depth:2,max_post_depth:2,agent_decisions:3,agent_reflections:0,simulated_contacts:4,simulated_impressions:3,simulated_opens:2,recommended_impressions:3,relation_impressions:0,recommendation_opens:2,steps_completed:4,requested_steps:4,simulated_duration_minutes:120,requested_duration_minutes:120,finished_reason:'horizon_reached',final_freshness_factor:2**(-120/180)};
const base={job_id:'a'.repeat(32),request,summary,metadata:{data_version:'v1',engine:'local_agent_demo',delivery_mode:'share_plus_recommendation',recommendation_mode:'xiaohongshu_like_v1',time_parameters:request.time_parameters},timeseries:{items:Array.from({length:5},(_,step)=>({step,elapsed_minutes:step*30,new_activated_users:step<4?1:0,cumulative_activated_users:Math.min(4,step+1),new_posts:step<4?1:0,cumulative_posts:Math.min(4,step+1),freshness_factor:2**(-step/6)}))},graph:{graph_type:'simulated_activation_forest',nodes:data.users.map(user=>{const post=posts.find(row=>row.author_id===user.user_id);return {id:user.user_id,label:user.display_name,cohort_id:user.cohort_id,role:user.role,activated:!!post,activated_at_step:post?.step??null,activated_at_minutes:post?.elapsed_minutes??null,parent_user_id:post?.parent_post_id?posts.find(row=>row.post_id===post.parent_post_id).author_id:null,depth:post?.depth??null,initial_opinion:.4,final_opinion:.4}}),edges:edgeRows.map(row=>({source:row.source_user_id,target:row.target_user_id,step:row.step,elapsed_minutes:row.elapsed_minutes,delivery_channel:row.delivery_channel,observation_id:row.observation_id,kind:'simulated_activation',action:row.action}))},cohorts:{items:[{cohort_id:'g1',name:'圈层一',population_users:3,activated_users:3,activation_rate:1,first_activation_step:0},{cohort_id:'g2',name:'圈层二',population_users:2,activated_users:1,activation_rate:.5,first_activation_step:3}]},propagation:{graph_type:'simulated_post_forest',posts,edges:edgeRows,observations,impressions:[...observations.filter(row=>row.delivery_channel==='recommendation').map(row=>({impression_id:row.impression_id,post_id:row.post_id,source_user_id:row.source_user_id,target_user_id:row.target_user_id,step:row.step,elapsed_minutes:row.elapsed_minutes,channel:'recommendation',opened:true})),{impression_id:'unopened-u5',post_id:'p1',source_user_id:'u1',target_user_id:'u5',step:1,elapsed_minutes:30,channel:'recommendation',opened:false}]},agents:{policy:'local_rules',items:data.users.map(user=>({user_id:user.user_id,role:user.role,opinion:.4,profile_used:user.profile,memory_count:observations.filter(row=>row.target_user_id===user.user_id).length,post_count:posts.filter(row=>row.author_id===user.user_id).length,memories:[],reflections:[],plan:null})),decisions:[]},opinions:null,llm:null};
const modern=structuredClone(base),legacy=structuredClone(base),plain=structuredClone(base),empty=structuredClone(base);
legacy.job_id='b'.repeat(32);delete legacy.metadata.delivery_mode;
for(const rows of [legacy.propagation.observations,legacy.propagation.edges,legacy.graph.edges])for(const row of rows)if(row.delivery_channel==='share')row.delivery_channel='relation';
plain.job_id='c'.repeat(32);delete plain.metadata.delivery_mode;delete plain.metadata.recommendation_mode;delete plain.request.recommendation_parameters;
for(const rows of [plain.propagation.observations,plain.propagation.edges,plain.graph.edges])for(const row of rows)delete row.delivery_channel;
plain.propagation.impressions=[];
empty.job_id='d'.repeat(32);empty.propagation.observations=[];
const bundles=new Map([modern,legacy,plain,empty].map(value=>[value.job_id,value]));
const checks=[],requests=[],errors=[],unexpected=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
function state(bundle){return {job_id:bundle.job_id,status:'completed',request:bundle.request,summary:bundle.summary,metadata:bundle.metadata,created_at:'2026-11-05T01:00:00Z',finished_at:'2026-11-05T01:01:00Z',error:null};}
function row(page,user){return page.locator('#deliverySourceRows tr[data-user-id="'+user+'"]');}
async function ids(page){return page.locator('#deliverySourceRows tr[data-user-id]').evaluateAll(rows=>rows.filter(row=>!row.hidden).map(row=>row.dataset.userId).sort());}
async function load(page,bundle){await page.goto(BASE+'/?job='+bundle.job_id);await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));await page.locator('#deliverySourcesPanel').waitFor({state:'visible'});}
async function contactCounts(page,user,share,recommendation){const cells=await row(page,user).locator('td').allTextContents();assert.equal(Number(cells.at(-2)),share);assert.equal(Number(cells.at(-1)),recommendation);}
async function exportGraph(page,prefix){
 const opened=page.waitForEvent('popup');await page.locator('#'+prefix+'PdfBtn').click();const popup=await opened;
 await popup.waitForFunction(()=>document.querySelector('.pdf-page')?.style.height&&document.querySelector('svg line[data-delivery-channel]'));
 const exported=await popup.locator('svg line[data-delivery-channel]').evaluateAll(lines=>lines.map(line=>({channel:line.getAttribute('data-delivery-channel'),stroke:line.getAttribute('stroke'),dash:line.getAttribute('stroke-dasharray')})));
 const original=await page.locator('#'+prefix+'Plot svg line[data-delivery-channel]').evaluateAll(lines=>lines.map(line=>({channel:line.getAttribute('data-delivery-channel'),stroke:line.getAttribute('stroke'),dash:line.getAttribute('stroke-dasharray')})));
 assert.deepEqual(exported,original);const text=await popup.locator('.pdf-sheet').innerText();assert.ok(text.includes('分享')&&text.includes('推荐'),'PDF must include source legend');
 const file=path.join(OUT,prefix+'-delivery-sources.pdf'),buffer=await popup.pdf({path:file,preferCSSPageSize:true,printBackground:true});assert.equal(buffer.subarray(0,4).toString(),'%PDF');
 await popup.screenshot({path:path.join(OUT,prefix+'-print-preview.png'),fullPage:true});await popup.close();
}
(async()=>{
 await fs.mkdir(OUT,{recursive:true});const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:1440,height:1050},deviceScaleFactor:1});
 await context.addInitScript(()=>{window.print=()=>{window.__deliveryPrintCalls=(window.__deliveryPrintCalls||0)+1};});
 await context.route('**/api/v1/**',async route=>{
  const req=route.request(),url=new URL(req.url());requests.push({method:req.method(),path:url.pathname});
  if(req.method()!=='GET'){unexpected.push(req.method()+' '+url.pathname);return route.fulfill({status:500,json:{error:{message:'消息来源检查禁止任何写操作'}}})}
  if(url.pathname==='/api/v1/simulations')return route.fulfill({json:{total:bundles.size,items:[...bundles.values()].map(bundle=>({...state(bundle),scenario_name:bundle.request.scenario_name,engine:bundle.request.engine,dataset_id:data.dataset_id}))}});
  const match=url.pathname.match(/^\/api\/v1\/simulations\/([a-f0-9]{32})(?:\/(dataset|bundle))?$/),bundle=match&&bundles.get(match[1]);
  if(bundle)return route.fulfill({json:match[2]==='dataset'?data:match[2]==='bundle'?bundle:state(bundle)});
  unexpected.push(url.pathname);return route.fulfill({status:404,json:{error:{message:'不在明确测试夹具内的请求'}}});
 });
 const page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
 try{
  await record('receivers come only from observations and both channels retain separate counts',async()=>{
   await load(page,modern);assert.deepEqual(await ids(page),['u2','u3','u4']);assert.equal(await row(page,'u2').getAttribute('data-source-kind'),'both');assert.equal(await row(page,'u3').getAttribute('data-source-kind'),'recommendation');assert.equal(await row(page,'u4').getAttribute('data-source-kind'),'share');
   await contactCounts(page,'u2',1,1);await contactCounts(page,'u3',0,1);await contactCounts(page,'u4',1,0);
   assert.equal(await row(page,'u5').count(),0);assert.equal(await row(page,'u1').count(),0);
   const text=await row(page,'u2').innerText();assert.ok(text.includes('30')&&text.includes('首发用户')&&text.includes('u1'),'first observation must be selected by time, not input order');
   assert.ok((await page.locator('#deliverySourcesSummary').innerText()).includes('3'));await page.locator('#deliverySourcesPanel').screenshot({path:path.join(OUT,'modern-delivery-users.png')});
  });
  await record('source filters include dual-source users and user search remains literal safe text',async()=>{
   await page.locator('#deliverySourceFilter').selectOption('share');assert.deepEqual(await ids(page),['u2','u4']);
   await page.locator('#deliverySourceFilter').selectOption('recommendation');assert.deepEqual(await ids(page),['u2','u3']);
   await page.locator('#deliverySourceFilter').selectOption('both');assert.deepEqual(await ids(page),['u2']);
   await page.locator('#deliverySourceFilter').selectOption('all');await page.locator('#deliverySourceSearch').fill('u3');assert.deepEqual(await ids(page),['u3']);
   await page.locator('#deliverySourceSearch').fill('合成读者');assert.deepEqual(await ids(page),['u2']);assert.ok((await row(page,'u2').innerText()).includes(MALICIOUS));
   assert.equal(await page.locator('#deliverySourcesPanel img,#deliverySourcesPanel [onerror]').count(),0);assert.equal(await page.evaluate(()=>window.__deliveryXss),undefined);await page.locator('#deliverySourceSearch').fill('');
  });
  await record('both graphs distinguish share and recommendation edges and expose sources in details',async()=>{
   for(const prefix of ['graph','postGraph']){
    const lines=page.locator('#'+prefix+'Plot line[data-delivery-channel]');assert.equal(await lines.count(),3);
    const styles=await lines.evaluateAll(items=>items.map(item=>({channel:item.getAttribute('data-delivery-channel'),stroke:item.getAttribute('stroke'),dash:item.getAttribute('stroke-dasharray')})));
    const a=styles.find(item=>item.channel==='share'),b=styles.find(item=>item.channel==='recommendation');assert.ok(a&&b);assert.ok(a.stroke!==b.stroke||a.dash!==b.dash,'channels must look different');
    const legend=await page.locator('#'+prefix+'Legend').innerText();assert.ok(legend.includes('分享')&&legend.includes('推荐'));
   }
   const firstChannels=await page.locator('#graphPlot .graph-node').evaluateAll(nodes=>Object.fromEntries(nodes.map(node=>[node.dataset.userId,{channel:node.dataset.firstParticipationChannel,label:node.querySelector('[data-first-participation-channel]')?.textContent}])));
   assert.deepEqual(firstChannels,{u1:{channel:'seed',label:'首发'},u2:{channel:'share',label:'分享'},u3:{channel:'recommendation',label:'推荐'},u4:{channel:'share',label:'分享'}});
   assert.equal(await page.locator('#graphPlot .graph-node[data-user-id="u5"]').count(),0);
   assert.equal(await page.locator('#agentSelect option[value="u2"]').getAttribute('data-receipt-source'),'分享＋推荐');assert.equal(await page.locator('#agentSelect option[value="u3"]').getAttribute('data-first-participation'),'推荐');assert.equal(await page.locator('#agentSelect option[value="u5"]').getAttribute('data-receipt-source'),'未接收');
   await page.locator('#agentSelect').selectOption('u2');assert.ok((await page.locator('#agentProfile').innerText()).includes('接收来源 分享＋推荐'));
   await page.locator('#graphPlot .graph-node[data-user-id="u2"]').focus();await page.keyboard.press('Enter');assert.ok((await page.locator('#graphDetail').innerText()).includes('分享'));assert.ok((await page.locator('#graphDetail').innerText()).includes('推荐'));
   await page.locator('#postGraphPlot .post-node[data-post-id="p3"]').focus();await page.keyboard.press('Enter');assert.ok((await page.locator('#postGraphDetail').innerText()).includes('推荐'));assert.ok((await page.locator('#postGraphTooltip').innerText()).includes('推荐'));
   await page.locator('#replayTimeline').evaluate(el=>{el.value=el.max;el.dispatchEvent(new Event('input',{bubbles:true}))});
   for(const [id,channel] of Object.entries({u1:'seed',u2:'share',u3:'recommendation',u4:'share'}))assert.equal(await page.locator('#replayPlot .replay-node[data-user-id="'+id+'"]').getAttribute('data-first-participation-channel'),channel);
   for(const selector of ['#graphPlot .graph-node','#replayPlot .replay-node']){
    const overlap=await page.locator(selector).evaluateAll(nodes=>{const boxes=nodes.map(node=>{const id=node.querySelector('text:not([data-first-participation-channel])'),badge=node.querySelector('text[data-first-participation-channel]');return {id:node.dataset.userId,y:Number(id?.getAttribute('y')),badge:Number(badge?.getAttribute('y'))}});return boxes.some(a=>boxes.some(b=>a!==b&&a.id!==b.id&&Math.abs(a.y-b.badge)<12&&Math.abs(a.badge-b.badge)<22))});
    assert.equal(overlap,false,selector+' must not place source badges on adjacent users');
   }
  });
  await record('PDF exports retain channel edge styles and the source legend',async()=>{
   await exportGraph(page,'graph');await exportGraph(page,'postGraph');
  });
  await record('legacy feed relations are labelled as historical recommendations rather than shares',async()=>{
   await load(page,legacy);await contactCounts(page,'u2',0,2);await contactCounts(page,'u3',0,1);await contactCounts(page,'u4',0,1);
   const text=await page.locator('#deliverySourceRows').innerText();assert.ok(text.includes('关系内推荐（历史）'));assert.ok(text.includes('非关系推荐（历史）'));
   assert.equal(await row(page,'u2').getAttribute('data-source-kind'),'recommendation');assert.equal(await page.locator('#graphPlot .graph-node[data-user-id="u2"]').getAttribute('data-first-participation-channel'),'legacy_relation');assert.equal(await page.locator('#graphPlot .graph-node[data-user-id="u3"] [data-first-participation-channel]').textContent(),'历史推荐');await page.locator('#deliverySourceFilter').selectOption('share');assert.deepEqual(await ids(page),[]);await page.locator('#deliverySourceFilter').selectOption('all');
   for(const prefix of ['graph','postGraph']){const legend=await page.locator('#'+prefix+'Legend').innerText();assert.ok(legend.includes('关系内推荐（历史）')&&legend.includes('非关系推荐（历史）'));}
  });
  await record('old relation-only runs without channel fields fall back to relation sharing',async()=>{
   await load(page,plain);assert.deepEqual(await ids(page),['u2','u3','u4']);await contactCounts(page,'u2',2,0);await contactCounts(page,'u3',1,0);await contactCounts(page,'u4',1,0);
   assert.ok((await page.locator('#deliverySourceRows').innerText()).includes('关系分享'));assert.equal(await row(page,'u2').getAttribute('data-source-kind'),'share');
  });
  await record('an empty observation ledger never turns displayed users into receivers',async()=>{
   await load(page,empty);assert.deepEqual(await ids(page),[]);assert.ok((await page.locator('#deliverySourcesSummary').innerText()).includes('0'));assert.equal(await row(page,'u5').count(),0);
  });
  assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);assert.ok(requests.every(row=>row.method==='GET'));
  await fs.writeFile(path.join(OUT,'delivery-sources-ui-report.json'),JSON.stringify({status:'pass',inference:'none; explicit in-memory fixtures and GET-only intercepted API traffic',checks,errors,requests},null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'delivery-sources-ui-report.json')}));
 }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error}
 finally{await context.close();await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
