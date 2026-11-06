/* Local Agent controls, private records and event-backed post paths through the real API. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.resolve(__dirname,'../output/playwright/agents');
const checks=[];
const defaults={memory_limit:40,retrieval_count:5,max_posts_per_agent:3,cooldown_steps:2,reflection_interval:3};
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name);}
async function ready(page){await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000});}
async function done(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'),null,{timeout:30000});}
async function run(page){const pending=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/v1/simulations'&&response.request().method()==='POST');await page.locator('#runBtn').click();const response=await pending;assert.equal(response.status(),202);await done(page);return response.request().postDataJSON();}
async function bundle(page,context){const id=await page.locator('#jobId').textContent();const response=await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle');assert.equal(response.status(),200);return response.json();}
async function choose(page,user){await page.locator('#agentSelect').selectOption(user.user_id);assert.equal(await page.locator('#agentDetail').getAttribute('data-user-id'),user.user_id);}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1100},deviceScaleFactor:1});
  const page=await context.newPage(),errors=[],requests=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/api/v1/simulations')requests.push(request.postDataJSON())});
  try{
        // Regression fixtures intentionally use the saved rule-agent dataset and policy.
    // The production page keeps the Qwen engine; this test-only fetch adapter avoids inference.
    await page.addInitScript(()=>{
      const original=window.fetch.bind(window);
      window.fetch=(resource,options={})=>{
        let url=String(resource);
        if(url.includes('/api/v1/example-qwen-dataset'))url=url.replace('/api/v1/example-qwen-dataset','/api/v1/example-agent-dataset');
        if(options.method==='POST'&&new URL(url,location.href).pathname==='/api/v1/simulations'&&typeof options.body==='string'){
          const body=JSON.parse(options.body);
          if(body.engine==='ollama_agent_demo'){body.engine='local_agent_demo';delete body.llm_parameters;delete body.run_until_extinct;if(body.time_parameters)delete body.time_parameters.duration_minutes;body.steps=Number(document.querySelector('#stepsInput')?.value||12);const headers=new Headers(options.headers||{});headers.delete('X-Model-Api-Key');options={...options,headers,body:JSON.stringify(body)}}
        }
        return original(url,options);
      };
      window.addEventListener('DOMContentLoaded',()=>{if(!document.querySelector('#stepsInput')){const field=document.createElement('div');field.className='field';field.innerHTML='<label for="stepsInput">历史固定窗口测试步数</label><input id="stepsInput" type="number" min="1" max="100" value="12">';document.querySelector('#naturalStopInfo').after(field)}document.querySelector('#stepsInput').value='12';document.querySelector('#maxPostsInput').value='3'});
    });
await page.goto(BASE);
    await record('one local Agent example exposes bounded local settings',async()=>{
      assert.equal(await page.locator('#engineSelect,#exampleBtn').count(),0);
      assert.equal(await page.locator('.load-actions .button.primary').count(),1);
      assert.equal(await page.locator('#opinionExampleBtn').textContent(),'加载 Agent 示例');
      assert.ok((await page.locator('#agentSettingsTitle').textContent()).includes('外部模型 API'));
      assert.ok(await page.locator('#maxPostsInput').isDisabled());
      await page.locator('#opinionExampleBtn').click();await ready(page);
      assert.ok((await page.locator('#datasetSource').textContent()).includes('synthetic-yunnan-agents-'));
      assert.equal(await page.locator('#maxPostsInput').inputValue(),'3');assert.equal(await page.locator('#cooldownInput').inputValue(),'2');
      assert.equal(await page.locator('a[href="/api/v1/example-dataset"]').count(),0);
    });
    let result;
    await record('real requests carry Agent, opinion and time parameters and controls lock while busy',async()=>{
      let release;const gate=new Promise(resolve=>{release=resolve});const hold=async route=>{await gate;await route.continue()};await page.route('**/api/v1/simulations',hold);
      const pending=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/v1/simulations'&&response.request().method()==='POST');
      try{await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#simulationForm').getAttribute('aria-busy')==='true');for(const id of ['maxPostsInput','cooldownInput','memoryLimitInput','retrievalCountInput','reflectionIntervalInput'])assert.ok(await page.locator('#'+id).isDisabled());}finally{release()}
      const response=await pending;assert.equal(response.status(),202);const request=response.request().postDataJSON();assert.equal(request.engine,'local_agent_demo');assert.deepEqual(request.agent_parameters,defaults);assert.equal(Object.keys(request.opinion_parameters).length,4);assert.deepEqual(request.time_parameters,{step_minutes:30,half_life_minutes:180});
      await done(page);await page.unroute('**/api/v1/simulations',hold);result=await bundle(page,context);
      assert.equal(result.metadata.engine,'local_agent_demo');assert.equal(result.agents.policy,'local_rules');assert.equal(result.agents.items.length,Number((await page.locator('#statUsers').textContent()).replaceAll(',','')));
      assert.ok(await page.locator('#agentResults').isVisible());assert.equal(Number((await page.locator('#agentTotalPosts').textContent()).replaceAll(',','')),result.summary.total_posts);
    });
    await record('complete post graph preserves every post and its real contact reference',async()=>{
      const posts=new Map(result.propagation.posts.map(post=>[post.post_id,post])),observations=new Map(result.propagation.observations.map(row=>[row.observation_id,row]));
      assert.equal(await page.locator('#postGraphPlot .post-node').count(),posts.size);
      assert.ok(result.summary.repeated_publications>0,'sample must exercise repeated publication');
      const authors=new Map();for(const post of posts.values())authors.set(post.author_id,(authors.get(post.author_id)||0)+1);const repeated=[...authors].find(([,count])=>count>1);assert.ok(repeated);assert.equal(await page.locator('#postGraphPlot .post-node[data-author-id="'+repeated[0]+'"]').count(),repeated[1]);
      assert.equal(await page.locator('#postGraphPlot line[data-source-post]').count(),result.propagation.edges.length);
      for(const edge of result.propagation.edges){const source=posts.get(edge.source_post_id),target=posts.get(edge.target_post_id),observation=observations.get(edge.observation_id);assert.ok(source&&target&&observation);assert.equal(target.parent_post_id,source.post_id);assert.equal(observation.target_user_id,target.author_id);assert.equal(observation.post_id,source.post_id);assert.ok(source.step<target.step);}
      const post=result.propagation.posts.find(item=>item.parent_post_id)||result.propagation.posts[0];
      await page.locator('#postGraphPlot .post-node[data-post-id="'+post.post_id+'"]').focus();await page.keyboard.press('Enter');
      const text=await page.locator('#postGraphDetail').textContent();assert.ok(text.includes(post.author_id));assert.ok(text.includes(post.post_id));assert.equal(await page.locator('#agentSelect').inputValue(),post.author_id);
    });
    await record('selecting an Agent displays only that users retained evidence and decisions',async()=>{
      const users=result.agents.items.filter(item=>item.memories.length>0);assert.ok(users.length>=2,'sample must exercise at least two private memories');
      const observations=new Map(result.propagation.observations.map(row=>[row.observation_id,row]));
      for(const user of users.slice(0,2)){
        await choose(page,user);assert.equal(await page.locator('#agentMemories li[data-memory-id]').count(),user.memories.length);
        assert.deepEqual(await page.locator('#agentMemories li[data-memory-id]').evaluateAll(nodes=>nodes.map(node=>node.dataset.memoryId)),user.memories.map(memory=>memory.memory_id));
        for(const memory of user.memories){const observation=observations.get(memory.observation_id);assert.ok(observation);assert.equal(observation.target_user_id,user.user_id);}
        assert.equal(await page.locator('#agentReflections li[data-reflection-id]').count(),user.reflections.length);
        const displayed=await page.locator('#agentDecisions li[data-decision-id]').evaluateAll(nodes=>nodes.map(node=>node.dataset.decisionId));
        assert.deepEqual(displayed,result.agents.decisions.filter(row=>row.user_id===user.user_id).slice(-30).map(row=>row.decision_id));
      }
    });
    await record('new resources and full download match the stored Agent and propagation records',async()=>{
      await page.locator('#apiSection summary').click();
      for(const resource of ['agents','propagation']){await page.locator('[data-api="'+resource+'"]').click();await page.waitForFunction(key=>document.querySelector('#jsonTitle').textContent.includes('/'+key),resource);const displayed=JSON.parse(await page.locator('#jsonOutput').textContent());for(const key of Object.keys(result[resource]))assert.deepEqual(displayed[key],result[resource][key]);}
      const pending=page.waitForEvent('download');await page.locator('#downloadResults').click();const downloaded=JSON.parse(await fs.readFile(await (await pending).path(),'utf8'));assert.deepEqual(downloaded.agents,result.agents);assert.deepEqual(downloaded.propagation,result.propagation);assert.deepEqual(downloaded.request.agent_parameters,defaults);
    });
    await record('all Agent settings reject empty, fractional and out of range values before submission',async()=>{
      const count=requests.length;await page.locator('#agentSettings details summary').click();
      const values={maxPostsInput:'3',cooldownInput:'2',memoryLimitInput:'40',retrievalCountInput:'5',reflectionIntervalInput:'3'};
      for(const [id,value] of [['maxPostsInput',''],['maxPostsInput','0'],['maxPostsInput','6'],['maxPostsInput','1.5'],['cooldownInput','11'],['memoryLimitInput','4'],['retrievalCountInput','11'],['reflectionIntervalInput','0']]){for(const [field,valid]of Object.entries(values))await page.locator('#'+field).fill(valid);await page.locator('#'+id).fill(value);assert.ok(await page.locator('#runBtn').isDisabled(),id+' '+value);assert.ok(await page.locator('#apiSubmit').isDisabled());assert.ok(await page.locator('#agentReadiness').isVisible());}
      for(const [field,valid]of Object.entries(values))await page.locator('#'+field).fill(valid);await page.locator('#memoryLimitInput').fill('5');await page.locator('#retrievalCountInput').fill('6');assert.ok(await page.locator('#runBtn').isDisabled());assert.ok((await page.locator('#agentReadiness').textContent()).includes('不能超过'));assert.equal(requests.length,count);
      for(const [field,valid]of Object.entries(values))await page.locator('#'+field).fill(valid);await ready(page);
    });
    await record('editing an Agent setting clears all old records and the new value reaches the API',async()=>{
      await page.locator('#maxPostsInput').fill('2');assert.ok(await page.locator('#agentResults').isHidden());assert.equal(await page.locator('#postGraphPlot .post-node').count(),0);assert.equal(await page.locator('#agentMemories li').count(),0);assert.equal(await page.locator('#jobId').textContent(),'尚未提交');assert.ok(await page.locator('#apiAgents').isDisabled());
      const request=await run(page);assert.equal(request.agent_parameters.max_posts_per_agent,2);result=await bundle(page,context);assert.ok(result.agents.items.every(user=>user.post_count<=2));
    });
    await record('local Agent views remain contained at phone, desktop and enlarged content widths',async()=>{
      await page.locator('#maxPostsInput').fill('3');await run(page);assert.ok(await page.locator('#agentReflections li[data-reflection-id]').count()>0,'default detail should show a user with evidence-backed reflection');
      for(const width of [320,390,768,1440,2560])for(const zoom of [1,2]){await page.setViewportSize({width,height:1100});await page.evaluate(value=>{document.documentElement.style.zoom=String(value)},zoom);await page.waitForTimeout(180);const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));assert.ok(size.document<=size.viewport+1,'overflow '+width+' zoom '+zoom);}
      await page.evaluate(()=>{document.documentElement.style.zoom=''});await page.setViewportSize({width:1440,height:1100});await page.screenshot({path:path.join(OUT,'agents-desktop.png'),fullPage:true});await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(OUT,'agents-mobile.png'),fullPage:true});await page.locator('#agentSettings').screenshot({path:path.join(OUT,'agent-settings-mobile.png')});await page.locator('#agentResults > .visual-panel').screenshot({path:path.join(OUT,'post-path-mobile.png')});await page.locator('#agentDetail').screenshot({path:path.join(OUT,'agent-detail-mobile.png')});
    });
    assert.deepEqual(errors,[]);requests.forEach(request=>{assert.equal(request.engine,'local_agent_demo');assert.ok(request.agent_parameters)});
    await fs.writeFile(path.join(OUT,'agent-ui-report.json'),JSON.stringify({status:'pass',checks,errors},null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'agent-ui-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error;}
  finally{await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
