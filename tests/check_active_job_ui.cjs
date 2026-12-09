/* Active-job recovery acceptance. Every API response and cancellation is a fixture;
 * the only real HTTP request is the page itself. No model or server writes occur.
 */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const ROOT=path.resolve(__dirname,'..'),BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.join(ROOT,'output/playwright/active-job-ui');
const ACTIVE='a'.repeat(32),OTHER='b'.repeat(32),COMPLETE='c'.repeat(32),PARTIAL='d'.repeat(32);
const fixture=JSON.parse(execFileSync('python3',['-B','-c',`
import copy,json,sys
from unittest.mock import patch
sys.path.insert(0,'tests')
from agent_model import run_agent_simulation
from contracts import validate_dataset,validate_simulation
from test_agent_model import fixture,request,ZeroRandom,EagerPolicy
data=validate_dataset(fixture(values=(.8,.8,.8,.8)))
data['dataset_id']='active-job-browser-fixture'
raw=request(data,steps=12,reflection_threshold=175)
raw.update(scenario_name='恢复运行的明确离线夹具',random_seed=20261105,run_until_extinct=False)
raw['time_parameters']={'step_minutes':30,'half_life_minutes':180,'duration_minutes':360}
body=validate_simulation(raw,data)
bundles={}
for label in ('complete','cancelled'):
    progress={'step':0}
    with patch('agent_model.random.Random',return_value=ZeroRandom()):
        value=run_agent_simulation(data,body,policy=EagerPolicy(),
            progress_callback=lambda step,total:progress.update(step=step),
            should_cancel=lambda:label=='cancelled' and progress['step']>=3)
    value['request']=copy.deepcopy(body)
    # Explicit browser fixture only: no Ollama code is invoked.
    value['request']['engine']='ollama_agent_demo'
    value['request']['llm_parameters']={'provider':'deepseek','model':'deepseek-flash','temperature':0,'max_calls':None,'timeout_seconds':120,'max_output_tokens':256}
    value['metadata'].update(engine='ollama_agent_demo',llm_used=False)
    value['llm']={'provider':'deepseek','model':'deepseek-flash','prompt_version':'explicit-browser-fixture','model_digest':'not-a-real-model','calls':[],'summary':{'call_count':0,'prompt_tokens':0,'completion_tokens':0,'total_duration_seconds':0}}
    bundles[label]=value
print(json.dumps({'data':data,'bundles':bundles},ensure_ascii=False))
`],{cwd:ROOT,encoding:'utf8'}));
const checks=[],allRequests=[],allErrors=[],unexpected=[],contexts=[],deliberateSubmissions=[];
let browser,current;
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
function bundle(id,partial=false){const value=structuredClone(fixture.bundles[partial?'cancelled':'complete']);value.job_id=id;return value}
function savedState(id,status){
 const value=bundle(id,status==='cancelled');
 return {job_id:id,status,created_at:id===PARTIAL?'2026-11-05T02:00:00Z':'2026-11-05T01:00:00Z',started_at:'2026-11-05T01:00:01Z',finished_at:'2026-11-05T01:00:02Z',request:value.request,metadata:value.metadata,summary:value.summary,error:null,progress:{completed_steps:value.summary.steps_completed,total_steps:12}};
}
async function scenario(initial='running',hasActive=true){
 const context=await browser.newContext({viewport:{width:1440,height:1100},deviceScaleFactor:1});contexts.push(context);
 const control={status:initial,hasActive,otherStatus:null,recommendationMode:'off',outage:false,listFailures:0,listFailedReads:0,statusFailures:0,statusReads:0,failedReads:0,resultFailures:0,resultFailedReads:0,holdCancel:false,releaseCancel:null,allowSubmit:false,submissions:[],submittedRequest:null,cancelRequests:[],requests:[],pages:[]};
 const historical=[savedState(PARTIAL,'cancelled'),savedState(COMPLETE,'completed')];
 function activeState(id=ACTIVE,status=control.status){
  const terminal=['completed','cancelled'].includes(status),value=bundle(id,status==='cancelled');
  if(control.submittedRequest&&id===ACTIVE)value.request=structuredClone(control.submittedRequest);
  if(control.recommendationMode!=='off'){value.request.recommendation_parameters={mode:control.recommendationMode};value.metadata.recommendation_mode=control.recommendationMode;}
  return {job_id:id,status,created_at:'2026-11-05T00:00:00Z',started_at:'2026-11-05T00:00:01Z',finished_at:terminal?'2026-11-05T03:00:00Z':null,request:value.request,metadata:value.metadata,summary:terminal?value.summary:null,cancel_requested:['cancelling','cancelled'].includes(status),error:status==='failed'?{code:'explicit_fixture_failure',message:'明确的运行中恢复失败夹具'}:null,progress:{completed_steps:terminal?value.summary.steps_completed:status==='queued'?0:3,total_steps:12},llm_progress:{completed_calls:7,max_calls:null,active_user_id:'u2',model:'deepseek-flash',status:'running',last_call_seconds:.2}};
 }
 await context.route('**/api/v1/**',async route=>{
  const request=route.request(),url=new URL(request.url()),entry={method:request.method(),path:url.pathname};control.requests.push(entry);allRequests.push(entry);
  if(entry.path==='/api/v1/simulations'&&entry.method==='GET'){
   if(control.listFailures>0){control.listFailures--;control.listFailedReads++;return route.fulfill({status:503,json:{error:{message:'明确的初始列表瞬断夹具'}}})}
   const items=[...historical,...(control.hasActive?[activeState()]:[]),...(control.otherStatus?[activeState(OTHER,control.otherStatus)]:[])].map(item=>({...item,scenario_name:item.request.scenario_name,engine:item.request.engine,dataset_id:item.request.dataset_id}));
   return route.fulfill({json:{total:items.length,items}});
  }
  if(entry.path==='/api/v1/simulations'&&entry.method==='POST'&&control.allowSubmit){
   control.submittedRequest=request.postDataJSON();control.submissions.push(control.submittedRequest);deliberateSubmissions.push(entry);control.hasActive=true;control.status='running';
   return route.fulfill({status:202,json:{job_id:ACTIVE,status:'queued',status_url:'/api/v1/simulations/'+ACTIVE}});
  }
  const match=entry.path.match(/^\/api\/v1\/simulations\/([a-f0-9]{32})(?:\/(dataset|bundle|timeseries|graph|cohorts|opinions|agents|propagation|llm|cancel))?$/);
  if(match){
   const [,id,resource]=match,job=id===ACTIVE?activeState():id===OTHER&&control.otherStatus?activeState(OTHER,control.otherStatus):historical.find(row=>row.job_id===id);
   if(!job)return route.fulfill({status:404,json:{error:{message:'明确夹具中不存在该任务'}}});
   if(resource==='cancel'&&entry.method==='POST'&&id===ACTIVE){
    control.cancelRequests.push({id,body:request.postDataJSON()});control.status='cancelling';
    if(control.holdCancel)await new Promise(resolve=>{control.releaseCancel=resolve});
    return route.fulfill({json:{job_id:id,status:'cancelling',cancel_requested:true}});
   }
   if(entry.method==='GET'){
    if(!resource){
     if(id===ACTIVE){control.statusReads++;if(control.outage||control.statusFailures>0){control.statusFailures=Math.max(0,control.statusFailures-1);control.failedReads++;return route.fulfill({status:503,json:{error:{code:'explicit_fixture_outage',message:'明确的瞬断夹具'}}})}}
     return route.fulfill({json:job});
    }
    if(resource==='dataset')return route.fulfill({json:fixture.data});
    if(['queued','running','cancelling'].includes(job.status))return route.fulfill({status:409,json:{error:{message:'运行中的夹具还没有结果'}}});
    if(id===ACTIVE&&resource==='graph'&&control.resultFailures>0){control.resultFailures--;control.resultFailedReads++;return route.fulfill({status:503,json:{error:{message:'明确的终态结果瞬断夹具'}}})}
    const value=bundle(id,job.status==='cancelled');
    return route.fulfill({json:resource==='bundle'?value:{job_id:id,metadata:value.metadata,...value[resource]}});
   }
  }
  unexpected.push(entry);return route.fulfill({status:500,json:{error:{message:'未约定的API请求被测试拦截；不会访问真实服务'}}});
 });
 control.newPage=async(url=BASE)=>{
  const page=await context.newPage();current=page;control.pages.push(page);page.on('pageerror',error=>allErrors.push(error.message));await page.goto(url);return page;
 };
 control.close=()=>context.close();
 return control;
}
async function active(page,status='running',id=ACTIVE){
 await page.waitForFunction(({id,status})=>{
  const cancel=document.querySelector('#cancelBtn'),text=document.querySelector('#runStatus').textContent;
  return document.querySelector('#jobId').textContent===id&&document.querySelector('#runBtn').disabled&&(status==='cancelling'?cancel.disabled&&text.includes('停止'):!cancel.disabled&&(status==='queued'?text.includes('排队'):text.includes('7')&&text.includes('u2')));
 },{id,status});
 assert.ok(page.url().includes('job='+id),'recovery must preserve a shareable active-job URL');
 assert.ok(await page.locator('#resultBody').isHidden(),'active task must not show terminal result');
}
async function restoredForm(page,recommendationMode='off'){
 const body=fixture.bundles.complete.request;
 await page.waitForFunction(expected=>{
  try{return JSON.parse(document.querySelector('#datasetEditor').value).dataset_id===expected.datasetId&&document.querySelector('#scenarioInput').value===expected.scenarioName&&document.querySelector('#recommendationModeInput').value===expected.recommendationMode}catch(error){return false}
 },{datasetId:fixture.data.dataset_id,scenarioName:body.scenario_name,recommendationMode});
 assert.equal(await page.locator('#scenarioInput').inputValue(),body.scenario_name);
 assert.equal(await page.locator('#seedInput').count(),0);
 assert.equal(await page.locator('#contentSelect').inputValue(),body.content_id);
 assert.equal(await page.locator('#stepMinutesInput').inputValue(),'30');
 assert.equal(await page.locator('#halfLifeValueInput').inputValue(),'3');
 assert.equal(await page.locator('#durationDaysInput').inputValue(),'0.25');
 assert.equal(await page.locator('#maxPostsInput').count(),0);
 assert.equal(await page.locator('#cooldownInput').count(),0);
 assert.equal(await page.locator('#reflectionThresholdInput').inputValue(),'175');
 assert.equal(await page.locator('#recommendationModeInput').inputValue(),recommendationMode);
 assert.ok(await page.locator('#publisherList input[value="u1"]').isChecked());
 assert.ok(await page.locator('#scenarioInput').isDisabled());
 assert.equal(JSON.parse(await page.locator('#datasetEditor').inputValue()).dataset_id,fixture.data.dataset_id);
}
async function terminal(page,partial=false){
 await page.waitForFunction(partial=>!document.querySelector('#resultBody').hidden&&document.querySelector('#cancelBtn').disabled&&(partial?document.querySelector('#resultMeta').textContent.includes('部分结果'):document.querySelector('#runStatus').textContent.includes('完成')),partial);
 const expected=fixture.bundles[partial?'cancelled':'complete'];
 assert.equal(await page.locator('#kpiTotal').textContent(),String(expected.summary.total_activated_users));
 assert.equal(await page.locator('#jobId').textContent(),ACTIVE);
 assert.ok(await page.locator('#downloadResults').isEnabled());
}
(async()=>{
 await fs.mkdir(OUT,{recursive:true});browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  await record('bare URL discovers queued, running and cancelling jobs ahead of completed history',async()=>{
   for(const status of ['queued','running','cancelling']){
    const control=await scenario(status),page=await control.newPage();await active(page,status);await restoredForm(page);
    assert.equal(await page.locator('#historyJobSelect').inputValue(),ACTIVE);assert.equal(control.cancelRequests.length,0);
    assert.ok(!control.requests.some(row=>row.path.endsWith('/bundle')),'active recovery must not fetch a result bundle');await control.close();
   }
  });
  await record('initial history-list failure retries automatically while inputs stay locked',async()=>{
   const control=await scenario();control.listFailures=1;const page=await control.newPage();
   await page.waitForFunction(()=>document.querySelector('#historyStatus').textContent.includes('自动重试'));
   for(const id of ['runBtn','opinionExampleBtn','fileInput','applyInput','scenarioInput'])assert.ok(await page.locator('#'+id).isDisabled(),id+' must stay locked during discovery');
   assert.equal(control.listFailedReads,1);await active(page);await restoredForm(page);await control.close();
  });
  await record('first status-read failure retries for both deep links and discovered active jobs',async()=>{
   for(const url of [BASE,BASE+'/?job='+ACTIVE]){
    const control=await scenario();control.statusFailures=1;const page=await control.newPage(url);
    await page.waitForFunction(()=>document.querySelector('#historyStatus').textContent.includes('正在恢复任务')&&document.querySelector('#historyStatus').textContent.includes('重试'));
    assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#opinionExampleBtn').isDisabled());assert.equal(control.failedReads,1);
    await active(page);await restoredForm(page);assert.ok(control.statusReads>=2);await control.close();
   }
  });
  await record('active deep link restores original input and progress after browser refresh',async()=>{
   const control=await scenario(),page=await control.newPage(BASE+'/?job='+ACTIVE);await active(page);await restoredForm(page);
   assert.equal(await page.locator('#progressBar').evaluate(el=>el.style.width),'25%');
   await page.reload();await active(page);await restoredForm(page);assert.equal(control.cancelRequests.length,0);
   await page.locator('.run-row').screenshot({path:path.join(OUT,'restored-progress.png')});await control.close();
  });
  await record('recommended-mode active fixture restores the saved recommendation setting',async()=>{
   const control=await scenario();control.recommendationMode='xiaohongshu_like_v1';
   const page=await control.newPage(BASE+'/?job='+ACTIVE);await active(page);await restoredForm(page,'xiaohongshu_like_v1');assert.equal(control.cancelRequests.length,0);await control.close();
  });
  await record('closing the tab preserves the task and a new bare page can stop the same job',async()=>{
   const control=await scenario(),first=await control.newPage();await active(first);await first.close();assert.equal(control.cancelRequests.length,0);
   const page=await control.newPage();await active(page);await page.locator('#cancelBtn').click();
   await page.waitForFunction(()=>document.querySelector('#cancelBtn').disabled&&document.querySelector('#runStatus').textContent.includes('停止'));
   assert.deepEqual(control.cancelRequests,[{id:ACTIVE,body:{}}]);control.status='cancelled';await terminal(page,true);
   assert.ok((await page.locator('#runStatus').textContent()).includes('停止'));await page.locator('.result-card').screenshot({path:path.join(OUT,'restored-partial-result.png')});await control.close();
  });
  await record('recovered task completion loads the complete result and releases controls',async()=>{
   const control=await scenario(),page=await control.newPage();await active(page);control.status='completed';await terminal(page);
   assert.ok(await page.locator('#scenarioInput').isEnabled());assert.ok(await page.locator('#viewHistoryBtn').isEnabled());assert.equal(control.cancelRequests.length,0);await control.close();
  });
  await record('terminal-result failure disables cancellation and retries result reads',async()=>{
   const control=await scenario(),page=await control.newPage();await active(page);control.resultFailures=1;control.status='completed';
   await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('任务已结束')&&document.querySelector('#runStatus').textContent.includes('重试'));
   assert.equal(control.resultFailedReads,1);assert.ok(await page.locator('#cancelBtn').isDisabled());assert.ok(await page.locator('#runBtn').isDisabled());
   await terminal(page);assert.ok(control.requests.filter(row=>row.path==='/api/v1/simulations/'+ACTIVE+'/graph').length>=2);assert.equal(control.cancelRequests.length,0);await control.close();
  });
  await record('a delayed cancellation response cannot change another recovered active job',async()=>{
   const control=await scenario(),page=await control.newPage();await active(page);control.holdCancel=true;await page.locator('#cancelBtn').click();
   for(let i=0;i<100&&!control.releaseCancel;i++)await page.waitForTimeout(10);assert.equal(typeof control.releaseCancel,'function');
   control.otherStatus='running';control.status='completed';await terminal(page);
   await page.waitForFunction(id=>Array.from(document.querySelector('#historyJobSelect').options).some(option=>option.value===id),OTHER);
   await page.locator('#historyJobSelect').selectOption(OTHER);await page.locator('#viewHistoryBtn').click();await active(page,'running',OTHER);
   const received=page.waitForResponse(response=>response.url().endsWith('/'+ACTIVE+'/cancel'));control.releaseCancel();await received;
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   await active(page,'running',OTHER);assert.ok(!(await page.locator('#runStatus').textContent()).includes('停止请求'));assert.deepEqual(control.cancelRequests,[{id:ACTIVE,body:{}}]);await control.close();
  });
  await record('recovered task failure displays the stored error and releases the stop button',async()=>{
   const control=await scenario(),page=await control.newPage();await active(page);control.status='failed';
   await page.waitForFunction(()=>!document.querySelector('#alert').hidden&&document.querySelector('#alert').textContent.includes('明确的运行中恢复失败夹具')&&document.querySelector('#cancelBtn').disabled);
   assert.ok(await page.locator('#resultBody').isHidden());assert.ok(await page.locator('#scenarioInput').isEnabled());assert.equal(control.cancelRequests.length,0);await control.close();
  });
  await record('transient polling failure keeps cancellation available and recovers partial output',async()=>{
   const control=await scenario(),page=await control.newPage();await active(page);control.outage=true;
   await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('重试'));assert.ok(control.failedReads>0);assert.ok(await page.locator('#cancelBtn').isEnabled());
   await page.locator('#cancelBtn').click();await page.waitForFunction(()=>document.querySelector('#cancelBtn').disabled);
   assert.deepEqual(control.cancelRequests,[{id:ACTIVE,body:{}}]);control.outage=false;control.status='cancelled';await terminal(page,true);await control.close();
  });
  await record('without active tasks the existing completed-history default is preserved',async()=>{
   const control=await scenario('completed',false),page=await control.newPage();await page.waitForFunction(()=>!document.querySelector('#viewHistoryBtn').disabled);
   assert.equal(await page.locator('#historyJobSelect').inputValue(),COMPLETE);assert.equal(await page.locator('#jobId').textContent(),'尚未提交');assert.ok(await page.locator('#cancelBtn').isDisabled());assert.ok(await page.locator('#resultBody').isHidden());
   await page.locator('#viewHistoryBtn').click();await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));
   assert.equal(await page.locator('#jobId').textContent(),COMPLETE);await control.close();
  });
  await record('an explicit new submission writes its URL immediately and reload never resubmits',async()=>{
   const control=await scenario('running',false);control.allowSubmit=true;const page=await control.newPage(BASE+'/?job='+COMPLETE);
   await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));
   control.outage=true;await page.locator('#runBtn').click();
   await page.waitForFunction(id=>document.querySelector('#jobId').textContent===id&&new URL(location.href).searchParams.get('job')===id,ACTIVE);
   assert.equal(control.submissions.length,1);assert.equal(control.submissions[0].dataset_id,fixture.data.dataset_id);assert.equal(control.submissions[0].engine,'ollama_agent_demo');
   control.outage=false;await active(page);await page.reload();await active(page);await restoredForm(page);assert.equal(control.submissions.length,1);await control.close();
  });
  await record('only the deliberate submission occurs and every API write stays inside fixtures',async()=>{
   assert.deepEqual(allErrors,[]);assert.deepEqual(unexpected,[]);assert.ok(allRequests.every(row=>row.method==='GET'||row.method==='POST'&&row.path==='/api/v1/simulations/'+ACTIVE+'/cancel'||deliberateSubmissions.includes(row)));
   assert.equal(deliberateSubmissions.length,1);assert.deepEqual(allRequests.filter(row=>row.method==='POST'&&row.path==='/api/v1/simulations'),deliberateSubmissions);
  });
  const report={status:'pass',inference:'none; explicit deterministic offline fixture; all API calls intercepted',checks,errors:allErrors,requests:allRequests};
  await fs.writeFile(path.join(OUT,'active-job-ui-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'active-job-ui-report.json')}));
 }catch(error){if(current&&!current.isClosed())await current.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error}
 finally{for(const context of contexts)await context.close().catch(()=>{});await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
