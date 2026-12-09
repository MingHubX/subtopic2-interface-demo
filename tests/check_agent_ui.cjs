/* Local Agent controls, private records and event-backed post paths through the real API. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.resolve(__dirname,'../output/playwright/agents');
const checks=[];
const defaults={memory_limit:1000,retrieval_count:5,reflection_threshold:150};
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name);}
async function ready(page){await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000});}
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
    const fixture=JSON.parse(await fs.readFile(path.join(__dirname,'../data/sample_agent_dataset.json'),'utf8'));
    fixture.platform={platform_id:'xiaohongshu',name:'小红书'};
    fixture.metadata={...fixture.metadata,preferred_engine:'local_agent_demo'};
    await page.goto(BASE+'/?platform=xiaohongshu');
    await record('the current platform form exposes memory and reflection settings without a cooldown',async()=>{
      await page.waitForFunction(()=>document.querySelector('#platformSelect').value==='xiaohongshu');
      await page.locator('#fileInput').setInputFiles({name:'agent-fixture.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(fixture))});
      assert.deepEqual(await page.locator('#activitySettings input').evaluateAll(fields=>fields.map(field=>field.id)),
        ['circadianStrengthInput','activityStartHourInput']);
      await page.locator('#circadianStrengthInput').fill('0');
      await page.locator('#halfLifeValueInput').fill('72');
      await page.locator('#durationDaysInput').fill('2');
      await ready(page);
      assert.equal(await page.locator('#activityModeInput,#decisionArchitectureInput').count(),0);
      assert.equal(JSON.parse(await page.locator('#datasetEditor').inputValue()).dataset_id,fixture.dataset_id);
      assert.equal(await page.locator('#maxPostsInput,#cooldownInput,#reflectionIntervalInput').count(),0);
      assert.equal(await page.locator('#memoryLimitInput').inputValue(),'1000');
      assert.equal(await page.locator('#reflectionThresholdInput').inputValue(),'150');
      assert.equal(await page.locator('#retrievalCountInput').inputValue(),'5');
    });
    let result;
    await record('real requests carry Agent, opinion and time parameters and controls lock while busy',async()=>{
      let release;const gate=new Promise(resolve=>{release=resolve});const hold=async route=>{await gate;await route.continue()};await page.route('**/api/v1/simulations',hold);
      const pending=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/v1/simulations'&&response.request().method()==='POST');
      try{await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#simulationForm').getAttribute('aria-busy')==='true');for(const id of ['memoryLimitInput','retrievalCountInput','reflectionThresholdInput'])assert.ok(await page.locator('#'+id).isDisabled());}finally{release()}
      const response=await pending;assert.equal(response.status(),202);const request=response.request().postDataJSON();assert.equal(request.engine,'local_agent_demo');assert.deepEqual(request.agent_parameters,defaults);assert.equal(Object.keys(request.opinion_parameters).length,4);assert.deepEqual(request.time_parameters,{step_minutes:30,half_life_minutes:4320,duration_minutes:2880});
      assert.deepEqual(request.activity_parameters,{mode:'hawkes_circadian_v1',circadian_strength:0,start_hour:8});
      await done(page);await page.unroute('**/api/v1/simulations',hold);result=await bundle(page,context);
      assert.deepEqual(result.request.activity_parameters,{mode:'hawkes_circadian_v1',baseline_sessions_per_day:2,excitation_strength:0.4,excitation_half_life_minutes:60,circadian_strength:0,start_hour:8});
      assert.equal(result.metadata.engine,'local_agent_demo');assert.equal(result.agents.policy,'local_rules');assert.equal(result.agents.items.length,Number((await page.locator('#statUsers').textContent()).replaceAll(',','')));
      assert.ok(await page.locator('#activityResults').isVisible());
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
      const values={memoryLimitInput:'1000',retrievalCountInput:'5',reflectionThresholdInput:'150'};
      for(const [id,value] of [['memoryLimitInput','4'],['memoryLimitInput','1001'],['retrievalCountInput','11'],['reflectionThresholdInput','0']]){for(const [field,valid]of Object.entries(values))await page.locator('#'+field).fill(valid);await page.locator('#'+id).fill(value);assert.ok(await page.locator('#runBtn').isDisabled(),id+' '+value);assert.ok(await page.locator('#apiSubmit').isDisabled());assert.ok(await page.locator('#agentReadiness').isVisible());}
      for(const [field,valid]of Object.entries(values))await page.locator('#'+field).fill(valid);await page.locator('#memoryLimitInput').fill('5');await page.locator('#retrievalCountInput').fill('6');assert.ok(await page.locator('#runBtn').isDisabled());assert.ok((await page.locator('#agentReadiness').textContent()).includes('不能超过'));assert.equal(requests.length,count);
      for(const [field,valid]of Object.entries(values))await page.locator('#'+field).fill(valid);await ready(page);
    });
    await record('editing an Agent setting clears all old records and the new value reaches the API',async()=>{
      await page.locator('#reflectionThresholdInput').fill('10');assert.ok(await page.locator('#agentResults').isHidden());assert.equal(await page.locator('#postGraphPlot .post-node').count(),0);assert.equal(await page.locator('#agentMemories li').count(),0);assert.equal(await page.locator('#jobId').textContent(),'尚未提交');assert.ok(await page.locator('#apiAgents').isDisabled());
      const request=await run(page);assert.equal(request.agent_parameters.reflection_threshold,10);assert.ok(!('max_posts_per_agent' in request.agent_parameters));result=await bundle(page,context);assert.equal(result.agents.parameters.reflection_threshold,10);
    });
    await record('local Agent views remain contained at phone, desktop and enlarged content widths',async()=>{
      await page.locator('#reflectionThresholdInput').fill('1');await run(page);assert.ok(await page.locator('#agentReflections li[data-reflection-id]').count()>0,'default detail should show a user with evidence-backed reflection');
      for(const width of [320,390,768,1440,2560])for(const zoom of [1,2]){await page.setViewportSize({width,height:1100});await page.evaluate(value=>{document.documentElement.style.zoom=String(value)},zoom);await page.waitForTimeout(180);const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));assert.ok(size.document<=size.viewport+1,'overflow '+width+' zoom '+zoom);}
      await page.evaluate(()=>{document.documentElement.style.zoom=''});await page.setViewportSize({width:1440,height:1100});await page.screenshot({path:path.join(OUT,'agents-desktop.png'),fullPage:true});await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(OUT,'agents-mobile.png'),fullPage:true});await page.locator('#agentSettings').screenshot({path:path.join(OUT,'agent-settings-mobile.png')});await page.locator('#agentResults > .visual-panel').screenshot({path:path.join(OUT,'post-path-mobile.png')});await page.locator('#agentDetail').screenshot({path:path.join(OUT,'agent-detail-mobile.png')});
    });
    await record('opening a legacy job restores memory settings and uses the current reflection default',async()=>{
      const id=await page.locator('#jobId').textContent();
      await page.route('**/api/v1/simulations/'+id+'/bundle',async route=>{
        const response=await route.fetch();
        const result=await response.json();
        result.request.agent_parameters={memory_limit:40,retrieval_count:5,cooldown_steps:2,reflection_interval:3};
        await route.fulfill({response,json:result});
      });
      await page.goto(BASE+'/?platform=xiaohongshu&job='+id);
      await page.waitForFunction(id=>document.querySelector('#jobId').textContent===id&&!document.querySelector('#resultBody').hidden,id);
      assert.equal(await page.locator('#memoryLimitInput').inputValue(),'40');
      assert.equal(await page.locator('#reflectionThresholdInput').inputValue(),'150');
      assert.equal(await page.locator('#cooldownInput,#reflectionIntervalInput').count(),0);
    });
    assert.deepEqual(errors,[]);requests.forEach(request=>{assert.equal(request.engine,'local_agent_demo');assert.ok(request.agent_parameters)});
    await fs.writeFile(path.join(OUT,'agent-ui-report.json'),JSON.stringify({status:'pass',checks,errors},null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'agent-ui-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error;}
  finally{await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
