/* Time controls exercise the real API; no probability-of-contact assumptions are used. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.resolve(__dirname,'../output/playwright/time-decay');
const checks=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name);}
async function ready(page){await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000});}
async function done(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'),null,{timeout:20000});}
async function run(page){const pending=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/v1/simulations'&&r.request().method()==='POST');await page.locator('#runBtn').click();const response=await pending;assert.equal(response.status(),202);await done(page);return response.request().postDataJSON();}
async function bundle(page,context){const id=await page.locator('#jobId').textContent();const response=await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle');assert.equal(response.status(),200);return response.json();}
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
      window.addEventListener('DOMContentLoaded',()=>{if(!document.querySelector('#stepsInput')){const field=document.createElement('div');field.className='field';field.innerHTML='<label for="stepsInput">历史固定窗口测试步数</label><input id="stepsInput" type="number" min="1" max="100" value="12">';document.querySelector('#naturalStopInfo').after(field)}document.querySelector('#stepsInput').value='12';document.querySelector('#maxPostsInput').value='3'});
    });
await page.goto(BASE);
    await record('one attitude example exposes time settings without adding another mode',async()=>{
      assert.equal(await page.locator('#engineSelect,#exampleBtn').count(),0);
      assert.equal(await page.locator('.load-actions .button.primary').count(),1);
      assert.ok(await page.locator('#timeSettings').isVisible());
      assert.equal(await page.locator('#stepMinutesInput').inputValue(),'30');
      assert.equal(await page.locator('#halfLifeHoursInput').inputValue(),'3');
      assert.ok(await page.locator('#stepMinutesInput').isDisabled());
      await page.locator('#opinionExampleBtn').click();await ready(page);
      assert.ok((await page.locator('#datasetSource').textContent()).includes('合成'));
      assert.ok((await page.locator('#opinionAxisDescription').textContent()).includes('负面评价'));
      assert.ok((await page.locator('#opinionAxisDescription').textContent()).includes('正面评价'));
      assert.ok((await page.locator('#modelNote').textContent()).includes('不重置首发年龄'));
    });
    let result;
    await record('defaults reach the real API and time settings are disabled while busy',async()=>{
      let release;const gate=new Promise(resolve=>{release=resolve});
      const hold=async route=>{await gate;await route.continue()};
      await page.route('**/api/v1/simulations',hold);
      const pending=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/v1/simulations'&&r.request().method()==='POST');
      try{
        await page.locator('#runBtn').click();
        await page.waitForFunction(()=>document.querySelector('#simulationForm').getAttribute('aria-busy')==='true');
        assert.ok(await page.locator('#stepMinutesInput').isDisabled());assert.ok(await page.locator('#halfLifeHoursInput').isDisabled());
      }finally{release();}
      const response=await pending;assert.equal(response.status(),202);assert.deepEqual(response.request().postDataJSON().time_parameters,{step_minutes:30,half_life_minutes:180});
      await done(page);await page.unroute('**/api/v1/simulations',hold);result=await bundle(page,context);
      assert.equal(result.metadata.time_decay_modeled,true);assert.equal(result.metadata.elapsed_time_unit,'minute');
      assert.deepEqual(result.metadata.time_parameters,{step_minutes:30,half_life_minutes:180});
    });
    await record('elapsed axes and freshness points agree with the API including one half-life',async()=>{
      assert.ok(await page.locator('#timeResults').isVisible());
      assert.equal(result.summary.simulated_duration_minutes,360);
      assert.ok((await page.locator('#timeSummary').textContent()).includes('6 小时（360 分钟）'));
      assert.ok((await page.locator('#timeResultNote').textContent()).includes('程序计算耗时'));
      assert.equal(await page.locator('#freshnessPlot circle').count(),result.timeseries.items.length);
      for(const row of result.timeseries.items){
        assert.equal(row.elapsed_minutes,row.step*30);
        const point=page.locator('#freshnessPlot circle[data-step="'+row.step+'"]');
        assert.equal(Number(await point.getAttribute('data-elapsed-minutes')),row.elapsed_minutes);
        assert.equal(Number(await point.getAttribute('data-freshness-factor')),row.freshness_factor);
      }
      const half=page.locator('#freshnessPlot circle[data-step="6"]');assert.equal(Number(await half.getAttribute('data-freshness-factor')),.5);
      assert.ok((await half.locator('title').textContent()).includes('50.0%'));
      for(const id of ['chartPlot','opinionPlot']){
        assert.ok((await page.locator('#'+id+' svg').textContent()).includes('仿真经过时间（小时）'));
        const title=await page.locator('#'+id+' circle[data-step="6"] title').textContent();assert.ok(title.includes('第 6 步'));assert.ok(title.includes('180 分钟'));
      }
      await page.locator('#graphPlot .graph-node').first().click();
      assert.ok((await page.locator('#graphDetail').textContent()).includes('仿真经过 0 分钟'));
    });
    await record('time edits clear stale results and hours are converted to API minutes',async()=>{
      await page.locator('#halfLifeHoursInput').fill('2.5');
      assert.ok(await page.locator('#resultBody').isHidden());assert.ok(await page.locator('#timeResults').isHidden());
      assert.equal(await page.locator('#freshnessPlot circle').count(),0);assert.equal(await page.locator('#jobId').textContent(),'尚未提交');
      assert.ok(await page.locator('#downloadResults').isDisabled());
      await page.locator('#stepMinutesInput').fill('15');await page.locator('#stepsInput').fill('10');
      const request=await run(page);assert.deepEqual(request.time_parameters,{step_minutes:15,half_life_minutes:150});
      result=await bundle(page,context);assert.equal(result.summary.simulated_duration_minutes,150);
      assert.equal(Number(await page.locator('#freshnessPlot circle[data-step="10"]').getAttribute('data-freshness-factor')),.5);
    });
    await record('download preserves time configuration and time-stamped result records',async()=>{
      const pending=page.waitForEvent('download');await page.locator('#downloadResults').click();const download=await pending;
      const downloaded=JSON.parse(await fs.readFile(await download.path(),'utf8'));
      assert.deepEqual(downloaded.metadata.time_parameters,{step_minutes:15,half_life_minutes:150});
      assert.deepEqual(downloaded.timeseries,result.timeseries);assert.deepEqual(downloaded.opinions,result.opinions);
      assert.ok(downloaded.opinions.timeseries.every(row=>row.elapsed_minutes===row.step*15));
      assert.ok(downloaded.graph.nodes.filter(node=>node.activated).every(node=>node.activated_at_minutes===node.activated_at_step*15));
      assert.ok(downloaded.graph.edges.every(edge=>edge.elapsed_minutes===edge.step*15&&typeof edge.base_contact_probability==='number'&&typeof edge.freshness_factor==='number'));
    });
    await record('empty, non-numeric and out-of-range time inputs block both submission actions',async()=>{
      const before=submissions.length;
      for(const [id,value] of [['stepMinutesInput',''],['stepMinutesInput','0'],['stepMinutesInput','1441'],['halfLifeHoursInput',''],['halfLifeHoursInput','0'],['halfLifeHoursInput','720.1'],['halfLifeHoursInput','Infinity']]){
        await page.locator('#stepMinutesInput').fill('15');await page.locator('#halfLifeHoursInput').fill('2.5');
        if(value==='Infinity')await page.locator('#'+id).evaluate(el=>{el.value='Infinity';el.dispatchEvent(new Event('input',{bubbles:true}))});else await page.locator('#'+id).fill(value);
        assert.ok(await page.locator('#runBtn').isDisabled(),id+' '+value);assert.ok(await page.locator('#apiSubmit').isDisabled());assert.ok(await page.locator('#timeReadiness').isVisible());
      }
      assert.equal(submissions.length,before);
      await page.locator('#stepMinutesInput').fill('15');await page.locator('#halfLifeHoursInput').fill('2.5');await ready(page);
    });
    await record('legal minimum and maximum time settings are accepted without rounding',async()=>{
      await page.locator('#stepsInput').fill('1');await page.locator('#stepMinutesInput').fill('1');await page.locator('#halfLifeHoursInput').fill(String(1/60));
      let request=await run(page);assert.deepEqual(request.time_parameters,{step_minutes:1,half_life_minutes:1});
      assert.equal(Number(await page.locator('#freshnessPlot circle[data-step="1"]').getAttribute('data-freshness-factor')),.5);
      assert.ok((await page.locator('#chartPlot svg').textContent()).includes('仿真经过时间（分钟）'));
      await page.locator('#stepMinutesInput').fill('1440');await page.locator('#halfLifeHoursInput').fill('720');
      request=await run(page);assert.deepEqual(request.time_parameters,{step_minutes:1440,half_life_minutes:43200});
    });
    await record('time controls and three curves remain contained across widths and zoom',async()=>{
      await page.locator('#stepsInput').fill('12');await page.locator('#stepMinutesInput').fill('30');await page.locator('#halfLifeHoursInput').fill('3');await run(page);
      for(const width of [320,390,768,1440,2560])for(const zoom of [1,2]){
        await page.setViewportSize({width,height:1100});await page.evaluate(value=>{document.documentElement.style.zoom=String(value)},zoom);await page.waitForTimeout(200);
        const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));assert.ok(size.document<=size.viewport+1,'overflow '+width+' zoom '+zoom);
      }
      await page.evaluate(()=>{document.documentElement.style.zoom=''});await page.setViewportSize({width:1440,height:1100});await page.screenshot({path:path.join(OUT,'time-desktop.png'),fullPage:true});
      await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(OUT,'time-mobile.png'),fullPage:true});
    });
    assert.deepEqual(errors,[]);submissions.forEach(request=>{assert.equal(request.engine,'local_agent_demo');assert.ok(request.time_parameters);assert.ok(request.opinion_parameters)});
    const report={status:'pass',checks,errors};await fs.writeFile(path.join(OUT,'time-ui-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'time-ui-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error;}
  finally{await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
