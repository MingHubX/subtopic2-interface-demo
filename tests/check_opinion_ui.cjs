/* Opinion controls and one hand-calculated end-to-end bounded-confidence case. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.resolve(__dirname,'../output/playwright/opinion');
const checks=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name);}
async function done(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'),null,{timeout:20000});}
async function ready(page){await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000});}
async function run(page,engine='local_agent_demo'){const pending=page.waitForResponse(r=>r.url().endsWith('/api/v1/simulations')&&r.request().method()==='POST');await page.locator('#runBtn').click();const response=await pending;assert.equal(response.status(),202);const request=response.request().postDataJSON();assert.equal(request.engine,engine);assert.ok(request.opinion_parameters);assert.equal(Object.keys(request.opinion_parameters).length,4);await done(page);return request;}
async function upload(page,data,name){await page.locator('#fileInput').setInputFiles({name,mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});await page.waitForFunction(id=>document.querySelector('#platformDatasetSelect').value===id,data.dataset_id,{timeout:15000});}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});
  const page=await context.newPage(),errors=[],submissions=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/api/v1/simulations')submissions.push(request.postDataJSON())});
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
      window.addEventListener('DOMContentLoaded',()=>{if(!document.querySelector('#stepsInput')){const field=document.createElement('div');field.className='field';field.innerHTML='<label for="stepsInput">历史固定窗口测试步数</label><input id="stepsInput" type="number" min="1" max="100" value="12">';document.querySelector('#naturalStopInfo').after(field)}document.querySelector('#stepsInput').value='12'});
    });
await page.goto(BASE);
    await record('page exposes one attitude model and one primary example action',async()=>{
      assert.equal(await page.locator('#exampleBtn').count(),0);assert.equal(await page.locator('#engineSelect').count(),0);
      assert.equal(await page.locator('.load-actions .button.primary').count(),1);
      assert.equal(await page.locator('#opinionExampleBtn').textContent(),'加载 Agent 示例');
      assert.ok(await page.locator('#opinionSettings').isVisible());assert.ok(await page.locator('#runBtn').isDisabled());
      assert.equal(await page.locator('a[href="/api/v1/example-dataset"]').count(),0);
    });
    await record('opinion example always sends the attitude engine and complete parameters',async()=>{
      const template=await (await context.request.get(BASE+'/api/v1/example-agent-dataset')).json();
      await page.locator('#opinionExampleBtn').click();await ready(page);
      assert.equal(Number(await page.locator('#statUsers').textContent()),template.users.length);
      assert.equal(Number(await page.locator('#statCohorts').textContent()),template.cohorts.length);
      assert.equal(await page.locator('#contentSelect option').count(),template.contents.length);assert.ok(template.contents.length>=3);
      assert.ok((await page.locator('#sourceBadge').textContent()).includes('合成'));
      assert.ok((await page.locator('#syntheticPeople').textContent()).includes('媒体账号'));
      const axis=template.event.metadata.opinion_axis;assert.ok(axis);
      const labels=await page.locator('#opinionAxisDescription').textContent();
      [axis.negative_label,axis.neutral_label,axis.positive_label].forEach(label=>assert.ok(labels.includes(label)));
      const region=template.users.find(user=>typeof user.profile?.region==='string')?.profile.region;
      assert.ok(region);assert.ok((await page.locator('#syntheticRegions').textContent()).includes(region));
      assert.ok((await page.locator('#opinionActionsCaption').textContent()).includes('针对所接触消息'));
      assert.ok(await page.locator('#opinionSettings').isVisible());
      const request=await run(page);assert.equal(request.engine,'local_agent_demo');
      assert.equal(request.stance_perception,'personal_neutral_point_v1');
      assert.deepEqual(request.time_parameters,{step_minutes:30,half_life_minutes:180});
      assert.equal(request.opinion_parameters.confidence_threshold,.5);
      assert.equal(request.opinion_parameters.convergence_rate,.25);
      assert.ok(await page.locator('#opinionResults').isVisible());
      const id=await page.locator('#jobId').textContent();
      const response=await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle');
      assert.equal(response.status(),200);const result=await response.json();
      assert.equal(await page.locator('#opinionRows tr').count(),result.opinions.items.length);
      assert.equal(Number(await page.locator('#opinionChanged').textContent()),result.summary.opinion_changed_users);
      assert.ok(await page.locator('#opinionPlot svg').count());
      await page.locator('#apiSection summary').click();await page.locator('#apiOpinions').click();
      await page.waitForFunction(()=>document.querySelector('#jsonTitle').textContent.includes('/opinions'));
      const displayed=JSON.parse(await page.locator('#jsonOutput').textContent());
      assert.deepEqual(displayed.items,result.opinions.items);
      const downloadPromise=page.waitForEvent('download');await page.locator('#downloadResults').click();
      const download=await downloadPromise;const downloaded=JSON.parse(await fs.readFile(await download.path(),'utf8'));
      assert.deepEqual(downloaded.opinions,result.opinions);
    });
    await record('content variants keep the same model and update the selected stance',async()=>{
      const template=await (await context.request.get(BASE+'/api/v1/example-agent-dataset')).json();
      const content=template.contents[1];
      await page.locator('#contentSelect').selectOption(content.content_id);
      assert.ok(await page.locator('#resultBody').isHidden());
      const request=await run(page);assert.equal(request.content_id,content.content_id);
      const id=await page.locator('#jobId').textContent();
      const result=await (await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle')).json();
      assert.equal(result.opinions.content_stance,content.stance);
      assert.equal(result.metadata.engine,'local_agent_demo');
    });
    await record('parameter edits invalidate previous results and requests use new values',async()=>{
      await page.locator('#convergenceInput').fill('0.5');
      assert.ok(await page.locator('#resultBody').isHidden());
      assert.equal(await page.locator('#jobId').textContent(),'尚未提交');
      assert.ok(await page.locator('#apiOpinions').isDisabled());
      const request=await run(page);assert.equal(request.opinion_parameters.convergence_rate,.5);
    });
    await record('missing user opinions or content stance block submission',async()=>{
      const template=await (await context.request.get(BASE+'/api/v1/example-agent-dataset')).json();
      for(const field of ['opinion','stance']){
        const data=structuredClone(template);data.dataset_id='opinion-missing-'+field+'-'+Date.now();
        if(field==='opinion')delete data.users[0].opinion;else data.contents.forEach(content=>{delete content.stance});
        const before=submissions.length;await upload(page,data,'missing-'+field+'.json');
        assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#apiSubmit').isDisabled());
        assert.ok((await page.locator('#opinionReadiness').textContent()).includes(field));
        assert.ok(await page.locator('#resultBody').isHidden());assert.equal(submissions.length,before);
        const missing=await context.request.post(BASE+'/api/v1/simulations',{data:{dataset_id:data.dataset_id,content_id:data.contents[0].content_id,publisher_ids:[data.users[0].user_id],engine:'ic_deffuant_demo'}});
        assert.equal(missing.status(),422);assert.ok(!Object.hasOwn(await missing.json(),'job_id'));
      }
    });
    await record('invalid parameters block the page and are rejected by HTTP',async()=>{
      await page.locator('#opinionExampleBtn').click();await ready(page);
      await page.locator('#confidenceInput').fill('2.1');
      assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#apiSubmit').isDisabled());
      assert.ok((await page.locator('#opinionReadiness').textContent()).includes('门槛'));
      const opinion=await (await context.request.get(BASE+'/api/v1/example-agent-dataset')).json();
      const invalid=await context.request.post(BASE+'/api/v1/simulations',{data:{dataset_id:opinion.dataset_id,content_id:opinion.contents[0].content_id,publisher_ids:[opinion.users[0].user_id],engine:'ic_deffuant_demo',opinion_parameters:{confidence_threshold:2.1}}});
      assert.equal(invalid.status(),422);assert.ok(!Object.hasOwn(await invalid.json(),'job_id'));
      await page.locator('#confidenceInput').fill('0.5');await ready(page);
    });
    await record('non-forwarder attitude follows the hand calculation and labels remain text',async()=>{
      // Isolate the original bounded-confidence arithmetic from stochastic time-decayed contact.
      // The product always sends time parameters; only this deterministic legacy math fixture omits them.
      const legacyMath=async route=>{if(route.request().method()==='GET')return route.continue();const request=route.request().postDataJSON();request.engine='ic_deffuant_demo';delete request.llm_parameters;delete request.agent_parameters;delete request.time_parameters;await route.continue({postData:JSON.stringify(request)});};
      await page.route('**/api/v1/simulations',legacyMath);
      const response=await context.request.get(BASE+'/api/v1/example-agent-dataset');assert.equal(response.status(),200);
      const data=await response.json();data.dataset_id='opinion-browser-'+Date.now();
      if(data.event.metadata)delete data.event.metadata.opinion_axis;
      const cohort=data.cohorts[0].cohort_id;
      data.users=[{user_id:'op-seed',display_name:'种子用户',cohort_id:cohort,role:'media',opinion:.6,profile:{opinion_neutral_point:0}},{user_id:'op-receiver',display_name:'<img src=x onerror=alert(1)>',cohort_id:cohort,role:'audience',opinion:.2,profile:{opinion_neutral_point:0}}];
      data.contents[0].stance=.6;data.relations=[{source_user_id:'op-seed',target_user_id:'op-receiver',activation_probability:1}];
      await upload(page,data,'opinion-known-case.json');
      await ready(page);
      assert.ok(await page.locator('#syntheticRegions').isHidden());
      const fallback=await page.locator('#opinionAxisDescription').textContent();
      assert.ok(fallback.includes('反对'));assert.ok(fallback.includes('支持'));assert.ok(!fallback.includes('负面评价'));
      await page.locator('#convergenceInput').fill('0.25');await page.locator('#confidenceInput').fill('0.5');
      await page.locator('#endorseInput').fill('0');await page.locator('#criticizeInput').fill('0');
      await run(page,'ic_deffuant_demo');
      assert.equal(await page.locator('#kpiTotal').textContent(),'1');
      assert.equal(await page.locator('#opinionChanged').textContent(),'1');
      const row=page.locator('#opinionRows tr[data-user-id="op-receiver"]'),cells=await row.locator('td').allTextContents();
      assert.ok(cells[0].includes('<img src=x onerror=alert(1)>'));
      assert.equal(Number(cells[1]),.2);assert.equal(Number(cells[2]),.3);assert.equal(Number(cells[3]),.1);
      assert.equal(await page.locator('#opinionRows img').count(),0);
      const id=await page.locator('#jobId').textContent();
      const result=await (await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle')).json();
      const receiver=result.opinions.items.find(item=>item.user_id==='op-receiver');
      assert.ok(Math.abs(receiver.final_opinion-.3)<1e-12);
      assert.equal(result.graph.nodes.find(node=>node.id==='op-receiver').activated,false);
      assert.equal(result.summary.criticize_transmissions,0);
      assert.ok(await page.locator('#timeResults').isHidden());
      assert.ok(await page.locator('#agentResults').isHidden());assert.equal(await page.locator('#postGraphPlot .post-node').count(),0);assert.ok(await page.locator('#apiAgents').isDisabled());
      assert.ok((await page.locator('#chartPlot svg').textContent()).includes('仿真步数'));
      await page.unroute('**/api/v1/simulations',legacyMath);
    });
    await record('attitude controls, chart and table stay inside the page at each width',async()=>{
      for(const width of [320,390,768,1440,2560]){
        await page.setViewportSize({width,height:1100});await page.waitForTimeout(200);
        const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));
        assert.ok(size.document<=size.viewport+1,'page overflow at '+width);
      }
      await page.setViewportSize({width:1440,height:1100});await page.screenshot({path:path.join(OUT,'opinion-desktop.png'),fullPage:true});
      await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(OUT,'opinion-mobile.png'),fullPage:true});
    });
    assert.deepEqual(errors,[]);
    assert.ok(submissions.length>=3);
    submissions.filter(request=>!request.dataset_id.startsWith('opinion-browser-')).forEach(request=>{assert.equal(request.engine,'local_agent_demo');assert.equal(Object.keys(request.opinion_parameters).length,4)});
    const report={status:'pass',checks,errors};await fs.writeFile(path.join(OUT,'opinion-ui-report.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'opinion-ui-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error;}
  finally{await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
