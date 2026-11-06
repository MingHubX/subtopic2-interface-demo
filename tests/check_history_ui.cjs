/* History viewing is read-only. Local model doubles produce fixtures; no real inference. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const ROOT=path.resolve(__dirname,'..'),BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.join(ROOT,'output/playwright/history-ui');
const fixture=JSON.parse(execFileSync('python3',['-c',`
import copy,json,sys
from unittest.mock import patch
sys.path.insert(0,'tests')
from agent_model import run_agent_simulation
from contracts import validate_dataset,validate_simulation
from model import run_simulation
from test_agent_model import fixture,request,ZeroRandom
from test_api_correction_integration import CorrectingHTTP,natural_request
from api_policy import APIPolicy
data=fixture(values=[0,0,0,0],edges=[(1,2),(1,3),(2,4),(3,4)])
qreq=natural_request(data)
policy=APIPolicy(qreq['llm_parameters'],'sk-history-fixture')
with patch('agent_model.random.Random',return_value=ZeroRandom()),patch('api_policy.APIPolicy._request_json',side_effect=CorrectingHTTP('repair')):
 result=run_agent_simulation(data,qreq,policy=policy)
cancelled=run_agent_simulation(data,qreq,policy=APIPolicy(qreq['llm_parameters'],'sk-history-fixture',should_cancel=lambda:True))
bundles={}
for label,engine in [('ic','ic_demo'),('opinion','ic_deffuant_demo'),('rule','local_agent_demo')]:
 req=request(data)
 if engine=='ic_demo':req={key:req[key] for key in ('dataset_id','content_id','publisher_ids','steps','random_seed','scenario_name')}
 elif engine=='ic_deffuant_demo':req.pop('agent_parameters')
 req['engine']=engine
 bundles[label]=run_simulation(data,req)
 bundles[label]['request']=validate_simulation(req,validate_dataset(data))
result['request']=qreq;cancelled['request']=qreq
bundles.update(complete=result,cancelled=cancelled)
for index,(label,bundle) in enumerate(bundles.items(),1):bundle['job_id']=str(index)*32
print(json.dumps({'data':data,'bundles':bundles},ensure_ascii=False))
`],{cwd:ROOT,encoding:'utf8'}));
const checks=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
const complete=fixture.bundles.complete,cancelled=fixture.bundles.cancelled,failedId='e'.repeat(32),missingId='f'.repeat(32);
const states=new Map(Object.entries(fixture.bundles).map(([label,bundle])=>[bundle.job_id,{job_id:bundle.job_id,status:label==='cancelled'?'cancelled':'completed',created_at:label==='cancelled'?'2026-10-31T13:00:00Z':'2026-10-31T12:00:00Z',started_at:'2026-10-31T12:00:00Z',finished_at:label==='cancelled'?'2026-10-31T13:00:01Z':'2026-10-31T12:01:00Z',request:bundle.request,metadata:bundle.metadata,summary:bundle.summary,error:null}]));
states.set(failedId,{job_id:failedId,status:'failed',created_at:'2026-10-31T11:00:00Z',started_at:'2026-10-31T11:00:00Z',finished_at:'2026-10-31T11:01:00Z',request:complete.request,summary:null,error:{code:'explicit_mock_failure',message:'明确的历史失败夹具'}});
const bundleMap=new Map(Object.values(fixture.bundles).map(bundle=>[bundle.job_id,bundle]));
(async()=>{
 await fs.mkdir(OUT,{recursive:true});const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:1440,height:1100},deviceScaleFactor:1}),page=await context.newPage();
 const errors=[],requests=[];page.on('pageerror',error=>errors.push(error.message));let held=false,release;
 await page.route('**/api/v1/**',async route=>{
  const req=route.request(),url=new URL(req.url());requests.push({method:req.method(),path:url.pathname});
  if(req.method()!=='GET')return route.fulfill({status:500,json:{error:{message:'History must never submit a task'}}});
  if(url.pathname==='/api/v1/simulations')return route.fulfill({json:{total:states.size,items:[states.get(cancelled.job_id),states.get(complete.job_id),...Array.from(states.values()).filter(item=>![cancelled.job_id,complete.job_id].includes(item.job_id))].map(item=>({...item,scenario_name:'历史界面测试',engine:item.request.engine,dataset_id:item.request.dataset_id}))}});
  const match=url.pathname.match(/^\/api\/v1\/simulations\/([a-f0-9]{32})(?:\/(dataset|bundle))?$/);
  if(!match||!states.has(match[1]))return route.fulfill({status:404,json:{error:{message:'找不到该历史任务'}}});
  const [,id,resource]=match;
  if(resource==='bundle'&&held){held=false;await new Promise(resolve=>{release=resolve});}
  return route.fulfill({json:resource==='dataset'?fixture.data:resource==='bundle'?bundleMap.get(id):states.get(id)});
 });
 const ready=()=>page.waitForFunction(()=>!document.querySelector('#viewHistoryBtn').disabled);
 const loaded=()=>page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));
 try{
  await record('history defaults to completed rather than newer partial result',async()=>{
   await page.goto(BASE);await ready();assert.equal(await page.locator('#historyJobSelect').inputValue(),complete.job_id);
   await page.locator('#viewHistoryBtn').click();await loaded();assert.equal(await page.locator('#kpiTotal').textContent(),String(complete.summary.total_activated_users));assert.equal(await page.locator('#llmCorrectedCount').textContent(),'1');assert.equal(await page.locator('#contentSelect').inputValue(),complete.request.content_id);assert.ok(await page.locator('#publisherList input[value="u1"]').isChecked());assert.ok(page.url().includes('job='+complete.job_id));
   assert.equal(await page.locator('#maxPostsInput').inputValue(),String(complete.request.agent_parameters.max_posts_per_agent));
   const waiting=page.waitForEvent('download');await page.locator('#downloadResults').click();const download=await waiting;
   assert.ok(download.suggestedFilename().includes(complete.job_id));assert.equal(JSON.parse(await fs.readFile(await download.path(),'utf8')).job_id,complete.job_id);
  });
  await record('deep link restores a result on refresh and editing clears stale link',async()=>{
   await page.reload();await loaded();assert.equal(await page.locator('#jobId').textContent(),complete.job_id);
   await page.locator('#seedInput').fill(String(Number(await page.locator('#seedInput').inputValue())+1));await page.waitForFunction(()=>!new URL(location.href).searchParams.has('job'));assert.ok(await page.locator('#resultBody').isHidden());
  });
  await record('partial and historical IC, opinion and rule results remain viewable',async()=>{
   for(const label of ['cancelled','ic','opinion','rule']){
    const bundle=fixture.bundles[label];await page.goto(BASE+'/?job='+bundle.job_id);await loaded();
    assert.equal(await page.locator('#kpiTotal').textContent(),String(bundle.summary.total_activated_users));assert.ok((await page.locator('#resultMeta').textContent()).includes(bundle.request.engine));
    if(label==='cancelled')assert.ok((await page.locator('#resultMeta').textContent()).includes('部分结果'));
    if(label==='ic')assert.ok(await page.locator('#opinionResults').isHidden());
    if(label!=='cancelled')assert.ok(await page.locator('#llmResults').isHidden());
   }
  });
  await record('invalid identifiers, missing jobs and failed jobs are reported without loading bundles',async()=>{
   for(const [id,message] of [['../../not-a-job','编号格式不正确'],[missingId,'找不到该历史任务'],[failedId,'明确的历史失败夹具']]){
    const before=requests.length;await page.goto(BASE+'/?job='+encodeURIComponent(id));await page.waitForFunction(()=>!document.querySelector('#alert').hidden);
    assert.ok((await page.locator('#alert').textContent()).includes(message));assert.ok(!requests.slice(before).some(item=>item.path.endsWith('/bundle')));
    if(id.includes('/'))assert.ok(!requests.slice(before).some(item=>item.path.startsWith('/api/v1/simulations/')));
   }
  });
  await record('history loading prevents concurrent actions and fits narrow screens',async()=>{
   await page.goto(BASE);await ready();held=true;await page.locator('#viewHistoryBtn').click();await page.waitForFunction(()=>document.querySelector('#historyStatus').textContent.includes('正在读取已保存'));
   for(let i=0;i<100&&!release;i++)await page.waitForTimeout(10);assert.equal(typeof release,'function');
   assert.ok(await page.locator('#viewHistoryBtn').isDisabled());assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#opinionExampleBtn').isDisabled());release();await loaded();
   for(const width of [360,1440]){await page.setViewportSize({width,height:1000});await page.waitForTimeout(150);const bounds=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));assert.ok(bounds.scroll<=bounds.width+1);await page.locator('.result-card').screenshot({path:path.join(OUT,'history-'+width+'.png')});}
  });
  assert.deepEqual(errors,[]);assert.ok(requests.every(item=>item.method==='GET'));
  await fs.writeFile(path.join(OUT,'history-ui-report.json'),JSON.stringify({status:'pass',inference:'explicit model doubles only; history requests GET only',checks,errors},null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'history-ui-report.json')}));
 }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error}
 finally{await context.close();await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
