/* Qwen UI contract tests with explicit mocked inference responses.
 * A real rule-agent run supplies graph fixtures. No Qwen model is called here.
 * Real Qwen inference and its service integration are verified separately.
 */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.resolve(__dirname,'../output/playwright/qwen-ui-mock');
const checks=[];
const llmDefaults={provider:'deepseek',model:'deepseek-flash',max_calls:null,timeout_seconds:60,temperature:0.2,max_output_tokens:384};
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
async function ready(page){await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000})}
async function done(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'),null,{timeout:15000})}
function assertTimedDefaults(request){assert.equal(request.run_until_extinct,false);assert.ok(!Object.hasOwn(request,'steps'));assert.equal(request.time_parameters.duration_minutes,4320)}
async function ruleFixture(context,dataset){
  const imported=await context.request.post(BASE+'/api/v1/datasets',{data:dataset});assert.equal(imported.status(),201);
  const request={dataset_id:dataset.dataset_id,content_id:dataset.contents[0].content_id,publisher_ids:[dataset.users[0].user_id],steps:6,random_seed:20261029,engine:'local_agent_demo',opinion_parameters:{confidence_threshold:.5,convergence_rate:.25,endorse_probability:.6,criticize_probability:.2},time_parameters:{step_minutes:30,half_life_minutes:180},agent_parameters:{memory_limit:40,retrieval_count:5,max_posts_per_agent:2,cooldown_steps:2,reflection_interval:3}};
  const submitted=await context.request.post(BASE+'/api/v1/simulations',{data:request});assert.equal(submitted.status(),202);const job=await submitted.json();
  for(let attempt=0;attempt<100;attempt++){const response=await context.request.get(BASE+job.status_url),state=await response.json();if(state.status==='completed'){const result=await context.request.get(BASE+job.status_url+'/bundle');return result.json()}assert.notEqual(state.status,'failed');await new Promise(resolve=>setTimeout(resolve,50))}
  throw new Error('rule fixture did not finish');
}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1100},deviceScaleFactor:1});
  const sample=await (await context.request.get(BASE+'/api/v1/example-qwen-dataset')).json();
  assert.ok(sample.users?.length>1&&sample.users.length===500,'Qwen default fixture must contain 500 users');
  const original=await ruleFixture(context,sample);
  const page=await context.newPage(),errors=[],requests=[];
  page.on('pageerror',error=>errors.push(error.message));
  let mode='success',release=false,polls=0,currentRequest,currentBundle;
  const jobId='qwen-ui-mock';
  function buildBundle(){
    const value=structuredClone(original);value.job_id=jobId;value.request=currentRequest;value.summary.requested_steps=6;value.metadata.run_until_extinct=false;
    if(mode==='legacy'){value.request={...currentRequest,engine:'local_agent_demo'};delete value.request.llm_parameters;delete value.request.run_until_extinct;delete value.metadata.run_until_extinct;return value;}
    value.metadata={...value.metadata,engine:'ollama_agent_demo',engine_version:'ollama-agent-demo-2.0-api',agent_policy:'compatible_api',llm_used:true,llm_model:'deepseek-flash'};
    value.agents.policy='compatible_api';value.summary.llm_calls=2;
    for(const edge of value.graph.edges){edge.probability=null;edge.action_probability=null;edge.probability_kind='not_estimated'}
    value.agents.decisions.forEach((decision,index)=>{decision.decision_source=index%2===0?'api':'environment';decision.model_call_id=index%2===0?'call-ui-001':null});
    value.llm={provider:'deepseek',model:'deepseek-flash',model_digest:'mock-only-model-digest',prompt_version:'yunnan-api-agent-2.0',endpoint:'https://api.deepseek.com/chat/completions',parameters:currentRequest.llm_parameters,calls:[{call_id:'call-ui-001',user_id:value.agents.decisions[0]?.user_id||sample.users[0].user_id,step:1,request:{model:'deepseek-flash',messages:[{role:'user',content:'MOCK: own observed messages only'}],stream:false},response:{message:{content:'{"action":"read"}'},done:true,eval_count:42},elapsed_seconds:4.25,decision:{action:'read'},error:null}],summary:{call_count:2,prompt_tokens:120,completion_tokens:42,total_duration_seconds:4.25}};
    value.llm.calls[0].elapsed_seconds=1.75;value.llm.calls[0].response.eval_count=21;
    const second=structuredClone(value.llm.calls[0]);second.call_id='call-ui-002';second.elapsed_seconds=2.5;value.llm.calls.push(second);
    return value;
  }
  await page.route('**/api/v1/simulations',async route=>{
    if(route.request().method()==='GET')return route.continue();
    const uiRequest=route.request().postDataJSON();requests.push(uiRequest);currentRequest=structuredClone(uiRequest);delete currentRequest.time_parameters.duration_minutes;currentRequest.run_until_extinct=false;currentRequest.steps=6;polls=0;
    if(mode==='postError')return route.fulfill({status:422,json:{error:{code:'llm_model_missing',message:'模型 API 密钥或模型配置无效。'}}});
    currentBundle=buildBundle();
    return route.fulfill({status:202,json:{job_id:jobId,status:'queued',status_url:'/api/v1/simulations/'+jobId}});
  });
  await page.route('**/api/v1/simulations/'+jobId+'**',async route=>{
    const resource=new URL(route.request().url()).pathname.split('/').slice(5).join('/');
    if(!resource){
      if(mode==='failure')return route.fulfill({json:{job_id:jobId,status:'failed',request:currentRequest,progress:{completed_steps:0,total_steps:6},error:{code:'llm_connection_error',message:'无法连接外部模型 API，请检查网络与服务商状态。'}}});
      const completed=release||++polls>8;
      const request=currentBundle.request;
      return route.fulfill({json:{job_id:jobId,status:completed?'completed':'running',request,metadata:currentBundle.metadata,summary:completed?currentBundle.summary:null,progress:{completed_steps:completed?6:0,total_steps:6},llm_progress:{completed_calls:1,max_calls:currentRequest.llm_parameters.max_calls,active_user_id:sample.users[1].user_id,model:'deepseek-flash',status:'generating',last_call_seconds:1.25}}});
    }
    if(resource==='bundle')return route.fulfill({json:currentBundle});
    if(resource in currentBundle)return route.fulfill({json:{job_id:jobId,...currentBundle[resource],metadata:currentBundle.metadata}});
    return route.fulfill({status:404,json:{error:{message:'Unknown mock resource'}}});
  });
  try{
    await page.goto(BASE);
    await record('one Qwen entry exposes 500 users and an editable three-day horizon',async()=>{
      assert.equal(await page.locator('#engineSelect,#exampleBtn').count(),0);assert.equal(await page.locator('.load-actions .button.primary').count(),1);
      assert.ok((await page.locator('#llmSettings').textContent()).includes('DeepSeek'));assert.equal(await page.locator('#llmMaxCallsInput,#stepsInput').count(),0);assert.equal(await page.locator('#durationDaysInput').inputValue(),'3');assert.ok((await page.locator('#naturalStopInfo').textContent()).includes('总时长'));
      assert.equal(await page.locator('#maxPostsInput').inputValue(),'2');
      await page.locator('#opinionExampleBtn').click();await ready(page);
      assert.equal(Number((await page.locator('#statUsers').textContent()).replaceAll(',','')),sample.users.length);
      assert.ok((await page.locator('#agentSettingsTitle').textContent()).includes('反思摘要与发表模板仍由程序执行'));
    });
    await record('real page requests Qwen and displays individual model progress while controls lock',async()=>{
      release=false;await page.locator('#runBtn').click();
      await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('DeepSeek推理'));
      assert.equal(currentRequest.engine,'ollama_agent_demo');assert.deepEqual(currentRequest.llm_parameters,llmDefaults);assert.equal(currentRequest.agent_parameters.max_posts_per_agent,2);
      assertTimedDefaults(requests.at(-1));assert.equal(currentRequest.steps,6);assert.ok(!Object.hasOwn(currentRequest.time_parameters,'duration_minutes'));
      assert.ok(!('endpoint' in currentRequest.llm_parameters));assert.ok(!('api_key' in currentRequest.llm_parameters));
      assert.ok((await page.locator('#runStatus').textContent()).includes(sample.users[1].user_id));assert.ok((await page.locator('#runStatus').textContent()).includes('已完成 1 次模型调用'));assert.ok((await page.locator('#runStatus').textContent()).includes('不设总上限'));
      assert.ok(await page.locator('#cancelBtn').isEnabled());assert.ok(await page.locator('#maxPostsInput').isDisabled());
      release=true;await done(page);
    });
    await record('Qwen audit summary distinguishes real runtime, action source and unestimated probabilities',async()=>{
      assert.ok(await page.locator('#llmResults').isVisible());assert.equal(await page.locator('#llmModelName').textContent(),'DeepSeek / deepseek-flash');assert.equal(await page.locator('#llmCallCount').textContent(),'2');assert.equal(await page.locator('#llmRunSeconds').textContent(),'4.25 秒');assert.equal(await page.locator('#llmOutputTokens').textContent(),'42');
      assert.ok((await page.locator('#llmAuditNote').textContent()).includes('mock-only-model-digest'));assert.ok((await page.locator('#llmProbabilityNote').textContent()).includes('未估计'));
      const decision=currentBundle.agents.decisions.find(row=>row.decision_source==='api');assert.ok(decision,'rule fixture needs a decision');await page.locator('#agentSelect').selectOption(decision.user_id);assert.ok((await page.locator('#agentDecisions').textContent()).includes('模型 API 决策'));
      assert.ok((await page.locator('#agentResultNote').textContent()).includes('规则反思'));
    });
    await record('model API and full download preserve explicit mocked request and response records',async()=>{
      await page.locator('#apiSection summary').click();await page.locator('#apiLlm').click();await page.waitForFunction(()=>document.querySelector('#jsonTitle').textContent.includes('/llm'));
      const displayed=JSON.parse(await page.locator('#jsonOutput').textContent());assert.deepEqual(displayed.calls,currentBundle.llm.calls);
      const pending=page.waitForEvent('download');await page.locator('#downloadResults').click();const download=await pending,value=JSON.parse(await fs.readFile(await download.path(),'utf8'));assert.deepEqual(value.llm,currentBundle.llm);assert.ok(value.graph.edges.every(edge=>edge.probability===null&&edge.action_probability===null));
    });
    await record('plan edits clear old Qwen records while calls remain unbounded',async()=>{
      await page.locator('#seedInput').fill('20261030');assert.ok(await page.locator('#llmResults').isHidden());assert.equal(await page.locator('#llmCallCount').textContent(),'—');assert.ok(await page.locator('#apiLlm').isDisabled());await ready(page);
      assert.equal(currentRequest.llm_parameters.max_calls,null);assertTimedDefaults(requests.at(-1));
    });
    await record('missing service and model failures remain failures without rule fallback',async()=>{
      mode='failure';await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#alert').textContent.includes('无法连接外部模型 API'));assert.equal(currentRequest.llm_parameters.max_calls,null);assert.ok(await page.locator('#resultBody').isHidden());assert.ok(await page.locator('#llmResults').isHidden());assert.ok(!(await page.locator('#runStatus').textContent()).includes('仿真完成'));
      mode='postError';await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#alert').textContent.includes('模型 API 密钥或模型配置无效'));assert.ok(await page.locator('#resultBody').isHidden());
    });
    await record('saved rule-agent responses hide model-only information and remain readable',async()=>{
      mode='legacy';release=true;await page.locator('#runBtn').click();await done(page);assert.ok(await page.locator('#agentResults').isVisible());assert.ok(await page.locator('#llmResults').isHidden());assert.ok(await page.locator('#apiLlm').isDisabled());
    });
    await record('Qwen information and controls reflow across phone, desktop and enlarged content',async()=>{
      mode='success';release=true;await page.locator('#runBtn').click();await done(page);
      for(const width of [320,390,768,1440,2560])for(const zoom of [1,2]){await page.setViewportSize({width,height:1100});await page.evaluate(value=>{document.documentElement.style.zoom=String(value)},zoom);await page.waitForTimeout(180);const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));assert.ok(size.document<=size.viewport+1,'overflow '+width+' zoom '+zoom)}
      await page.evaluate(()=>{document.documentElement.style.zoom=''});await page.setViewportSize({width:1440,height:1100});await page.locator('#llmResults').screenshot({path:path.join(OUT,'qwen-summary-desktop.png')});await page.setViewportSize({width:390,height:844});await page.locator('#llmResults').screenshot({path:path.join(OUT,'qwen-summary-mobile.png')});await page.locator('#llmSettings').screenshot({path:path.join(OUT,'qwen-settings-mobile.png')});
    });
    assert.deepEqual(errors,[]);requests.forEach(request=>{assert.equal(request.engine,'ollama_agent_demo');assertTimedDefaults(request)});
    await fs.writeFile(path.join(OUT,'qwen-ui-mock-report.json'),JSON.stringify({status:'pass',inference:'mocked; no Qwen calls made',checks,errors},null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,inference:'mocked',report:path.join(OUT,'qwen-ui-mock-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error}
  finally{await context.close();await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
