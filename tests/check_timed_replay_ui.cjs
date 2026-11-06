/* Real timed API plus deterministic history fixtures. No language-model inference. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const ROOT=path.resolve(__dirname,'..'),BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const OUT=path.join(ROOT,'output/playwright/timed-replay');
const fixtures=JSON.parse(execFileSync('python3',['-B','-c',`
import json,sys
from unittest.mock import patch
sys.path.insert(0,'tests')
from test_agent_model import fixture,request,EagerPolicy,ZeroRandom
from contracts import validate_dataset,validate_simulation
from agent_model import run_agent_simulation
data=validate_dataset(fixture((.8,)*5))
data['dataset_id']='timed-replay-ui-fixture'
bundles={}
for index,label in enumerate(('timed','short','cancelled','zero','legacy','day'),1):
    body=request(data,max_posts_per_agent=1)
    body.pop('steps')
    duration=2 if label=='short' else 4320 if label=='day' else 7
    body['time_parameters']={'step_minutes':2.5,'half_life_minutes':3,'duration_minutes':duration}
    if label=='legacy':
        body['run_until_extinct']=True
        body['time_parameters'].pop('duration_minutes')
    body=validate_simulation(body,data)
    progress={'step':0}
    with patch('agent_model.random.Random',return_value=ZeroRandom()):
        result=run_agent_simulation(data,body,policy=EagerPolicy(),
            progress_callback=lambda step,total:progress.update(step=step),
            should_cancel=lambda:label=='zero' or (label=='cancelled' and progress['step']>=1))
    result.update(job_id=hex(index)[2:]*32,request=body)
    bundles[label]=result
quiet=validate_dataset(fixture((.8,)*5,edges=[]))
quiet['dataset_id']='timed-empty-api-fixture'
print(json.dumps({'data':data,'quiet':quiet,'bundles':bundles},ensure_ascii=False))
`],{cwd:ROOT,encoding:'utf8'}));
const checks=[];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
async function frame(page,index){await page.locator('#replayTimeline').evaluate((el,value)=>{el.value=String(value);el.dispatchEvent(new Event('input',{bubbles:true}))},index)}
async function replayTime(page){return page.locator('#replayPlot svg').evaluate(el=>Number(el.dataset.elapsedMinutes))}
async function counts(page){return page.evaluate(()=>({user:document.querySelectorAll('#graphPlot .graph-node').length,post:document.querySelectorAll('#postGraphPlot .post-node').length,replay:document.querySelectorAll('#replayPlot .replay-node').length,edges:document.querySelectorAll('#replayPlot .replay-edge').length,newNodes:document.querySelectorAll('#replayPlot .replay-node.replay-new').length}))}
async function positions(page){return page.locator('#replayPlot .replay-node').evaluateAll(nodes=>Object.fromEntries(nodes.map(node=>[node.dataset.userId,[node.querySelector('circle').getAttribute('cx'),node.querySelector('circle').getAttribute('cy')]])))}
async function loadHistory(page,label){await page.goto(BASE+'/?job='+fixtures.bundles[label].job_id);await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));await page.locator('#replayPlot svg').waitFor()}
async function waitTerminal(request,id){for(let i=0;i<100;i++){const state=await(await request.get(BASE+'/api/v1/simulations/'+id)).json();if(['completed','cancelled','failed'].includes(state.status))return state;await new Promise(resolve=>setTimeout(resolve,50))}throw Error('Timed API did not finish')}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1050},deviceScaleFactor:1});
  const page=await context.newPage(),errors=[],rawRequests=[];
  page.on('pageerror',error=>errors.push(error.message));
  const bundleMap=new Map(Object.values(fixtures.bundles).map(bundle=>[bundle.job_id,bundle]));
  await page.route('**/api/v1/**',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.pathname==='/api/v1/simulations'&&req.method()==='GET')return route.fulfill({json:{total:bundleMap.size,items:[...bundleMap.values()].map(bundle=>({job_id:bundle.job_id,status:bundle.metadata.partial_result?'cancelled':'completed',engine:bundle.request.engine,scenario_name:'明确的离线回放夹具',dataset_id:fixtures.data.dataset_id,created_at:'2026-11-02T00:00:00Z',finished_at:'2026-11-02T00:00:01Z'}))}});
    if(url.pathname==='/api/v1/simulations'&&req.method()==='POST'){
      const raw=req.postDataJSON();rawRequests.push(raw);
      const body={...raw,engine:'local_agent_demo'};delete body.llm_parameters;
      const headers={...req.headers()};delete headers['x-model-api-key'];
      return route.fulfill({response:await route.fetch({postData:JSON.stringify(body),headers})});
    }
    const match=url.pathname.match(/^\/api\/v1\/simulations\/([a-f0-9]{32})(?:\/(dataset|bundle))?$/),bundle=match&&bundleMap.get(match[1]);
    if(bundle){const state={job_id:bundle.job_id,status:bundle.metadata.partial_result?'cancelled':'completed',request:bundle.request,metadata:bundle.metadata,summary:bundle.summary};return route.fulfill({json:match[2]==='dataset'?fixtures.data:match[2]==='bundle'?bundle:state})}
    return route.continue();
  });
  try{
    await record('real API runs all 72 simulated hours despite an empty propagation frontier',async()=>{
      assert.equal((await context.request.post(BASE+'/api/v1/datasets',{data:fixtures.quiet})).status(),201);
      const body={dataset_id:fixtures.quiet.dataset_id,content_id:'c1',publisher_ids:['u1'],engine:'local_agent_demo',time_parameters:{step_minutes:30,half_life_minutes:180,duration_minutes:4320}};
      const response=await context.request.post(BASE+'/api/v1/simulations',{data:body});assert.equal(response.status(),202);
      const {job_id:id}=await response.json(),state=await waitTerminal(context.request,id);assert.equal(state.status,'completed');assert.deepEqual(state.progress,{completed_steps:144,total_steps:144});
      const result=await(await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle')).json();assert.equal(result.summary.simulated_duration_minutes,4320);assert.equal(result.summary.finished_reason,'horizon_reached');assert.equal(result.summary.total_posts,1);assert.equal(result.agents.decisions.length,0);assert.equal(result.timeseries.items.length,145);assert.equal(result.timeseries.items.at(-1).elapsed_minutes,4320);assert.equal(result.metadata.stopping_reason,'time_horizon_reached');
    });
    await record('new controls submit independent half-life and duration through the real API',async()=>{
      await page.goto(BASE);assert.equal(await page.locator('#durationDaysInput').inputValue(),'3');assert.ok(await page.locator('#replayPlay').isDisabled());
      await page.locator('#fileInput').setInputFiles({name:'timed-fixture.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(fixtures.data))});
      await page.waitForFunction(()=>!document.querySelector('#llmApiKeyInput').disabled);
      await page.locator('#llmApiKeyInput').fill('sk-browser-test');
      await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled);
      await page.locator('#stepMinutesInput').fill('2.5');await page.locator('#halfLifeHoursInput').fill('0.05');await page.locator('#durationDaysInput').fill(String(7/1440));
      await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已达到设定的模拟总时长'),null,{timeout:20000});
      const body=rawRequests.at(-1);assert.equal(body.engine,'ollama_agent_demo');assert.equal(body.run_until_extinct,false);assert.ok(!('steps' in body));assert.deepEqual(body.time_parameters,{step_minutes:2.5,half_life_minutes:3,duration_minutes:7});
      const id=await page.locator('#jobId').textContent(),result=await(await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle')).json();assert.equal(result.summary.simulated_duration_minutes,7);assert.equal(result.summary.steps_completed,3);assert.equal(result.timeseries.items.at(-1).elapsed_minutes,7);assert.equal(result.metadata.llm_used,false);assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'4');
      await page.locator('#timeSettings').screenshot({path:path.join(OUT,'time-settings.png')});
    });
    await record('day and hour conversions do not create an extra round from floating-point noise',async()=>{
      for(const [days,step,hours,minutes,steps] of [['0.06875','33','0.55',99,3],[String(4.2/1440),'1.4','0.07',4.2,3],[String(1/1440),'1',String(1/60),1,1]]){
        await page.locator('#durationDaysInput').fill(days);await page.locator('#stepMinutesInput').fill(step);await page.locator('#halfLifeHoursInput').fill(hours);
        await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled);
        await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已达到设定的模拟总时长'),null,{timeout:20000});
        const body=rawRequests.at(-1);assert.equal(body.time_parameters.duration_minutes,minutes);assert.equal(body.time_parameters.half_life_minutes,minutes===99?33:minutes);
        const id=await page.locator('#jobId').textContent(),result=await(await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle')).json();assert.equal(result.summary.steps_completed,steps);assert.equal(result.summary.simulated_duration_minutes,minutes);assert.equal(result.timeseries.items.at(-1).elapsed_minutes,minutes);
      }
    });
    await record('invalid duration or half-life blocks submission and clears previous replay',async()=>{
      const before=rawRequests.length;
      for(const [id,value] of [['durationDaysInput',''],['durationDaysInput','0'],['durationDaysInput','30.1'],['halfLifeHoursInput','0']]){
        await page.locator('#durationDaysInput').fill('3');await page.locator('#halfLifeHoursInput').fill('3');await page.locator('#'+id).fill(value);assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#replayPanel').isHidden());assert.ok(await page.locator('#replayPlay').isDisabled());
      }
      assert.equal(rawRequests.length,before);
    });
    await record('fixed time checkpoints reveal the correct users and edges including a final short interval',async()=>{
      await loadHistory(page,'timed');assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'4');
      let previous={};
      for(const [index,time,total,edges,added] of [[0,0,1,0,1],[1,1,1,0,0],[2,3,2,1,1],[3,5,3,2,1],[4,7,4,3,1]]){
        await frame(page,index);assert.equal(await replayTime(page),time);const c=await counts(page);assert.equal(c.replay,total);assert.equal(c.edges,edges);assert.equal(c.newNodes,added);assert.equal(c.user,4);assert.equal(c.post,4);
        const now=await positions(page);for(const [id,point] of Object.entries(previous))assert.deepEqual(now[id],point);previous=now;
      }
      assert.equal(await page.locator('#replayTime').textContent(),'7 分钟');assert.ok((await page.locator('#replaySummary').textContent()).includes('5 分钟 → 7 分钟'));
      await page.locator('#replayPanel').screenshot({path:path.join(OUT,'replay-end.png')});
      await frame(page,2);await page.locator('#replayPanel').screenshot({path:path.join(OUT,'replay-checkpoints.png')});
    });
    await record('play, pause, seek and previous/next leave both original graphs intact',async()=>{
      await frame(page,0);await page.locator('#replayPlay').click();await page.waitForFunction(()=>Number(document.querySelector('#replayTimeline').value)>0);await page.locator('#replayPlay').click();assert.equal(await page.locator('#replayPlay').getAttribute('aria-pressed'),'false');const held=await replayTime(page);await page.waitForTimeout(1150);assert.equal(await replayTime(page),held);
      await frame(page,4);assert.ok(await page.locator('#replayNext').isDisabled());await page.locator('#replayPrev').click();assert.equal(await replayTime(page),5);await page.locator('#replayNext').click();assert.equal(await replayTime(page),7);
      await page.locator('#graphFullscreenBtn').click();await page.waitForFunction(()=>document.querySelector('#graphFullscreenDialog').open);assert.equal((await counts(page)).user,4);await page.locator('#graphFullscreenClose').click();
      await page.locator('#postGraphFullscreenBtn').click();await page.waitForFunction(()=>document.querySelector('#postGraphFullscreenDialog').open);assert.equal((await counts(page)).post,4);await page.locator('#postGraphFullscreenClose').click();
      await frame(page,0);await page.locator('#replayPlay').click();await frame(page,2);assert.equal(await page.locator('#replayPlay').getAttribute('aria-pressed'),'false');assert.equal(await replayTime(page),3);
    });
    await record('history uses its own saved timing and supports short, partial and zero-round runs',async()=>{
      await page.locator('#halfLifeHoursInput').fill('20');assert.ok(await page.locator('#replayPanel').isHidden());
      await loadHistory(page,'timed');assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'4');await frame(page,1);assert.equal(await replayTime(page),1);
      await loadHistory(page,'short');assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'2');await frame(page,2);assert.equal(await replayTime(page),2);
      await loadHistory(page,'cancelled');assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'2');await frame(page,2);assert.equal(await replayTime(page),2.5);assert.ok((await page.locator('#resultMeta').textContent()).includes('部分结果'));
      await loadHistory(page,'zero');assert.equal(await replayTime(page),0);assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'0');assert.ok(await page.locator('#replayPlay').isDisabled());assert.ok(await page.locator('#replayNext').isDisabled());
      await loadHistory(page,'legacy');assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'5');for(const [index,time] of [[0,0],[1,1],[2,3],[3,5],[4,10],[5,12.5]]){await frame(page,index);assert.equal(await replayTime(page),time)}
      await frame(page,5);assert.equal(await replayTime(page),fixtures.bundles.legacy.summary.simulated_duration_minutes);
    });
    await record('the standard observation schedule spans 1 minute through 72 hours',async()=>{
      await loadHistory(page,'day');assert.equal(await page.locator('#replayTimeline').getAttribute('max'),'17');
      const schedule=['0 分钟','1 分钟','3 分钟','5 分钟','10 分钟','15 分钟','30 分钟','1 小时','1.5 小时','2 小时','3 小时','6 小时','12 小时','18 小时','24 小时','36 小时','48 小时','72 小时'];
      for(let index=0;index<schedule.length;index++){await frame(page,index);assert.equal(await page.locator('#replayTime').textContent(),schedule[index])}
      await page.locator('#replayPanel').screenshot({path:path.join(OUT,'replay-standard-schedule.png')});
    });
    await record('mobile and desktop layouts contain the replay and preserve time on resize',async()=>{
      await loadHistory(page,'timed');await frame(page,2);
      for(const width of [320,390,768,1440]){
        await page.setViewportSize({width,height:1000});await page.waitForTimeout(180);assert.equal(await replayTime(page),3);
        const size=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));assert.ok(size.scroll<=size.width+1,JSON.stringify(size));
      }
      await page.setViewportSize({width:390,height:844});await page.locator('#replayPanel').screenshot({path:path.join(OUT,'replay-mobile.png')});
    });
    assert.deepEqual(errors,[]);await fs.writeFile(path.join(OUT,'report.json'),JSON.stringify({status:'pass',inference:'No LLM calls. Real timed rule-agent HTTP runs and explicit deterministic history fixtures.',checks,errors},null,2));
    console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error}
  finally{await context.close();await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
