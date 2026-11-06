/* UI-only correction acceptance. All Qwen requests and outputs are explicit mocks.
 * A local-rule fixture supplies propagation resources; no model is called.
 */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.resolve(__dirname,'../output/playwright/correction-ui-mock');
const checks=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
function assertTimedDefaults(request){assert.equal(request.run_until_extinct,false);assert.ok(!Object.hasOwn(request,'steps'));assert.equal(request.time_parameters.duration_minutes,4320)}
async function ruleFixture(context,dataset){
  const imported=await context.request.post(BASE+'/api/v1/datasets',{data:dataset});assert.equal(imported.status(),201);
  const request={dataset_id:dataset.dataset_id,content_id:dataset.contents[0].content_id,publisher_ids:[dataset.users[0].user_id],steps:6,random_seed:20261029,engine:'local_agent_demo',opinion_parameters:{confidence_threshold:.5,convergence_rate:.25,endorse_probability:.6,criticize_probability:.2},time_parameters:{step_minutes:30,half_life_minutes:180},agent_parameters:{memory_limit:40,retrieval_count:5,max_posts_per_agent:2,cooldown_steps:2,reflection_interval:3}};
  const submitted=await context.request.post(BASE+'/api/v1/simulations',{data:request});assert.equal(submitted.status(),202);const job=await submitted.json();
  for(let attempt=0;attempt<100;attempt++){const state=await(await context.request.get(BASE+job.status_url)).json();if(state.status==='completed')return(await context.request.get(BASE+job.status_url+'/bundle')).json();assert.notEqual(state.status,'failed');await new Promise(resolve=>setTimeout(resolve,50))}
  throw new Error('rule fixture did not finish');
}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1100},deviceScaleFactor:1});
  const sample=await(await context.request.get(BASE+'/api/v1/example-qwen-dataset')).json();assert.equal(sample.users.length,500);
  const original=await ruleFixture(context,sample),page=await context.newPage(),errors=[];page.on('pageerror',error=>errors.push(error.message));
  const jobId='correction-ui-mock';let uiRequest,currentRequest,bundle,release=false;
  const counts={corrected_decisions:1,retried_calls:2,skipped_decisions:1,invalid_calls:3};
  function buildBundle(){
    const value=structuredClone(original);value.job_id=jobId;value.request=currentRequest;
    value.metadata={...value.metadata,engine:'ollama_agent_demo',engine_version:'ollama-agent-demo-2.0-api',agent_policy:'compatible_api',llm_used:true,run_until_extinct:false};
    value.summary.requested_steps=6;value.summary.llm_calls=5;
    for(const [key,count]of Object.entries(counts)){value.summary['llm_'+key]=count;value.metadata['llm_'+key]=count;}
    const actual=value.agents.decisions.filter(row=>row.executed);assert.ok(actual.length>1,'fixture needs multiple publications');
    const repaired=actual[0];repaired.decision_source='api';repaired.model_call_id='mock-correction-1';repaired.validation_repaired=true;repaired.validation_repairs=[{code:'source_added_to_evidence',field:'evidence_memory_ids',message:'已补入本人已知来源'}];
    const skipped={...structuredClone(repaired),decision_id:'mock-skip-decision',step:repaired.step+1,action:'read',scheduled_step:null,executed:false,decision_source:'validation_skip',model_call_id:'mock-correction-4',skipped:true,validation_error:{code:'api_decision_invalid',message:'三次返回的来源未通过校验'},reason:'模型连续三次返回无效来源，环境跳过本次决策；未发表。'};delete skipped.validation_repaired;delete skipped.validation_repairs;
    const later=actual.find(row=>row.user_id!==repaired.user_id)||actual[1];later.decision_source='api';later.model_call_id='mock-correction-5';
    value.agents.decisions.push(skipped);value.summary.agent_decisions=value.agents.decisions.length;value.agents.policy='compatible_api';
    for(const edge of value.graph.edges){edge.probability=null;edge.action_probability=null;edge.probability_kind='not_estimated';}
    const calls=Array.from({length:5},(_,index)=>({call_id:'mock-correction-'+(index+1),user_id:index===4?later.user_id:repaired.user_id,step:index===4?later.step:skipped.step,attempt:index===0||index===4?1:index,request:{model:'deepseek-flash',messages:[{role:'user',content:'EXPLICIT MOCK; never sent to a model'}]},response:{done:true,message:{content:index>0&&index<4?'EXPLICIT MOCK INVALID RESPONSE':'EXPLICIT MOCK VALID RESPONSE'}},elapsed_seconds:.1,decision:index===0?repaired:index===4?later:null,error:index>0&&index<4?{code:'api_decision_invalid',message:'明确mock的来源错误'}:null,validation_issues:index>0&&index<4?[{field:'source_memory_id',code:'unknown_source'}]:[],repairs:index===0?repaired.validation_repairs:[],skipped:index===3}));
    value.llm={provider:'deepseek',model:'deepseek-flash',model_digest:'',prompt_version:'yunnan-api-agent-2.0',endpoint:'https://api.deepseek.com/chat/completions',parameters:currentRequest.llm_parameters,calls,summary:{call_count:5,prompt_tokens:5,completion_tokens:5,total_duration_seconds:.5,...counts}};
    value.__fixture={repairedUser:repaired.user_id,laterUser:later.user_id,skippedId:skipped.decision_id};return value;
  }
  await page.route('**/api/v1/simulations',async route=>{if(route.request().method()==='GET')return route.continue();uiRequest=route.request().postDataJSON();currentRequest=structuredClone(uiRequest);delete currentRequest.time_parameters.duration_minutes;currentRequest.run_until_extinct=false;currentRequest.steps=6;bundle=buildBundle();return route.fulfill({status:202,json:{job_id:jobId,status:'queued',status_url:'/api/v1/simulations/'+jobId}})});
  await page.route('**/api/v1/simulations/'+jobId+'**',async route=>{
    const resource=new URL(route.request().url()).pathname.split('/').slice(5).join('/');
    if(!resource)return route.fulfill({json:{job_id:jobId,status:release?'completed':'running',request:currentRequest,metadata:bundle.metadata,summary:release?bundle.summary:null,progress:{completed_steps:release?6:2,total_steps:6},llm_progress:{completed_calls:release?5:4,max_calls:null,active_user_id:bundle.__fixture.laterUser,model:'deepseek-flash',status:'failed',last_call_seconds:.1,...counts}}});
    if(resource==='bundle'){const value=structuredClone(bundle);delete value.__fixture;return route.fulfill({json:value});}
    return route.fulfill({json:{job_id:jobId,metadata:bundle.metadata,...bundle[resource]}});
  });
  try{
    await page.goto(BASE);await page.locator('#opinionExampleBtn').click();await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled);
    await record('retry and skipped progress keeps the full simulation running',async()=>{
      await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已跳过 1 次决策'));
      const status=await page.locator('#runStatus').textContent();assert.ok(status.includes('已纠正 1 次'));assert.ok(status.includes('纠错重试 2 次'));assert.ok(status.includes(bundle.__fixture.laterUser));assert.ok(await page.locator('#alert').isHidden());assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#cancelBtn').isEnabled());assertTimedDefaults(uiRequest);assert.equal(currentRequest.run_until_extinct,false);assert.equal(currentRequest.steps,6);assert.ok(!Object.hasOwn(currentRequest.time_parameters,'duration_minutes'));assert.equal(currentRequest.llm_parameters.max_calls,null);
      await page.locator('.run-row').screenshot({path:path.join(OUT,'correction-progress.png')});release=true;await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'));
    });
    await record('completed result exposes correction and skip counts without losing later posts',async()=>{
      assert.equal(await page.locator('#llmCorrectedCount').textContent(),'1');assert.equal(await page.locator('#llmRetryCount').textContent(),'2');assert.equal(await page.locator('#llmSkippedCount').textContent(),'1');assert.equal(await page.locator('#llmInvalidCount').textContent(),'3');assert.ok((await page.locator('#llmCorrectionNote').textContent()).includes('跳过会影响模拟传播'));assert.ok((await page.locator('#runStatus').textContent()).includes('已跳过 1 次无效决策'));
      await page.locator('#agentSelect').selectOption(bundle.__fixture.laterUser);assert.ok((await page.locator('#agentDecisions').textContent()).includes('已发表'));assert.ok((await page.locator('#agentDecisions').textContent()).includes('mock-correction-5'));
    });
    await record('skipped decision is never presented as a model reading choice',async()=>{
      await page.locator('#agentSelect').selectOption(bundle.__fixture.repairedUser);const skipped=page.locator('#agentDecisions [data-decision-id="mock-skip-decision"]');assert.ok((await skipped.textContent()).includes('决策跳过'));assert.ok((await skipped.textContent()).includes('本次未发表'));assert.ok(!(await skipped.textContent()).includes('阅读'));assert.ok(!(await skipped.textContent()).includes('本地规则决策'));assert.equal(await skipped.getAttribute('data-skipped'),'true');assert.ok((await page.locator('#agentDecisions [data-repaired="true"]').first().textContent()).includes('证据已纠正'));
    });
    await record('download preserves raw invalid outputs and explicit skip markers',async()=>{
      const pending=page.waitForEvent('download');await page.locator('#downloadResults').click();const download=await pending,value=JSON.parse(await fs.readFile(await download.path(),'utf8'));assert.equal(value.llm.calls.length,5);assert.equal(value.llm.calls[3].skipped,true);assert.equal(value.llm.calls[3].response.message.content,'EXPLICIT MOCK INVALID RESPONSE');assert.ok(value.agents.decisions.some(row=>row.skipped&&row.decision_source==='validation_skip'));assert.equal(value.llm.summary.invalid_calls,3);
    });
    await record('correction summary reflows on desktop and mobile and clears with plan edits',async()=>{
      for(const width of [320,390,768,1440])for(const zoom of [1,2]){await page.setViewportSize({width,height:1100});await page.evaluate(value=>document.documentElement.style.zoom=String(value),zoom);await page.waitForTimeout(100);const sizes=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));assert.ok(sizes.document<=sizes.viewport+1,'overflow '+width+' zoom '+zoom)}
      await page.evaluate(()=>document.documentElement.style.zoom='');await page.setViewportSize({width:390,height:844});await page.locator('#llmResults').screenshot({path:path.join(OUT,'correction-summary-mobile.png')});await page.setViewportSize({width:1440,height:1100});await page.locator('#llmResults').screenshot({path:path.join(OUT,'correction-summary-desktop.png')});await page.locator('#seedInput').fill('20261030');assert.ok(await page.locator('#llmCorrectionStats').isHidden());assert.equal(await page.locator('#llmSkippedCount').textContent(),'—');
    });
    assert.deepEqual(errors,[]);await fs.writeFile(path.join(OUT,'correction-ui-report.json'),JSON.stringify({status:'pass',inference:'explicit mocks only; no model inference',checks,errors},null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'correction-ui-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error}
  finally{await context.close();await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
