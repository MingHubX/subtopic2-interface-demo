/* Real Chromium acceptance against the local demo; no external network. */
const {chromium}=require('playwright');
const fs=require('node:fs/promises');
const path=require('node:path');
const assert=require('node:assert/strict');
const ROOT=path.resolve(__dirname,'..');
const OUT=path.join(ROOT,'output/playwright');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const checks=[];
async function record(name,fn){const details=await fn();checks.push({name,status:'pass',...details});console.log('PASS '+name);}
async function overflow(page,label){
 const d=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth,body:document.body.scrollWidth}));
 assert.ok(d.document<=d.viewport+1,`${label}: page overflow ${JSON.stringify(d)}`);return d;
}
async function waitDone(page){await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'),null,{timeout:20000});}
async function importFile(page,name,data){await page.locator('#fileInput').setInputFiles({name,mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});await page.locator('#runBtn').waitFor({state:'visible'});await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000});}
(async()=>{
 await fs.mkdir(OUT,{recursive:true});
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});
 const page=await context.newPage();const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
 try{
  const sample=JSON.parse(await fs.readFile(path.join(ROOT,'data/sample_agent_dataset.json'),'utf8'));
  assert.ok(sample.users.length>=2);
  const secondPublisher=sample.users[Math.min(12,sample.users.length-1)].user_id;
  const expectedPublishers=[sample.users[0].user_id,secondPublisher].sort();
  const searchUser=sample.users[Math.min(35,sample.users.length-1)].user_id;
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
await page.goto(BASE);await page.locator('#opinionExampleBtn').waitFor();
  await record('initial state disables simulation',async()=>{assert.ok(await page.locator('#runBtn').isDisabled());return {}});
  await record('empty-state responsive layout',async()=>{const sizes=[];for(const width of [320,360,390,760,768,1024,1440,1920]){await page.setViewportSize({width,height:1000});sizes.push(await overflow(page,'empty '+width));}return {sizes}});
  await page.setViewportSize({width:1440,height:1000});
  await page.locator('#opinionExampleBtn').click();await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled);
  await record('structured synthetic sample exposes its actual counts and assumptions',async()=>{
   assert.equal(Number((await page.locator('#statUsers').textContent()).replaceAll(',','')),sample.users.length);
   assert.equal(Number((await page.locator('#statRelations').textContent()).replaceAll(',','')),sample.relations.length);
   assert.equal(Number((await page.locator('#statCohorts').textContent()).replaceAll(',','')),sample.cohorts.length);
   assert.equal(await page.locator('#contentSelect option').count(),sample.contents.length);assert.ok(sample.contents.length>=3);
   assert.ok((await page.locator('#sourceBadge').textContent()).includes('合成'));
   await page.locator('#syntheticSummary summary').click();
   assert.ok((await page.locator('#syntheticPeople').textContent()).includes('媒体账号'));
   assert.ok((await page.locator('#syntheticOpinions').textContent()).includes('−0.2'));
   assert.ok((await page.locator('#syntheticNetwork').textContent()).includes('跨圈层'));
   const axis=sample.event.metadata.opinion_axis;assert.ok(axis);
   const axisText=await page.locator('#opinionAxisDescription').textContent();
   [axis.negative_label,axis.neutral_label,axis.positive_label].forEach(label=>assert.ok(axisText.includes(label)));
   const regions=[...new Set(sample.users.map(user=>user.profile?.region).filter(region=>typeof region==='string'))];
   assert.ok(regions.length>1);assert.ok(await page.locator('#syntheticRegions').isVisible());
   const regionText=await page.locator('#syntheticRegions').textContent();regions.forEach(region=>assert.ok(regionText.includes(region)));
   assert.ok(regionText.includes('不代表真实地区人群比例'));
   assert.ok((await page.locator('#opinionActionsCaption').textContent()).includes('非正负面总量'));
   const first=page.locator('#publisherList input').first().locator('..').locator('small');
   assert.ok((await first.textContent()).includes('媒体账号'));assert.ok((await first.textContent()).includes('合成活跃'));
   return {users:sample.users.length,relations:sample.relations.length,contents:sample.contents.length,cohorts:sample.cohorts.length};
  });
  await record('multi-publisher UI and exact output consistency',async()=>{
   await page.locator('#publisherList input[value="'+secondPublisher+'"]').check();
   const responsePromise=page.waitForResponse(r=>r.url().endsWith('/api/v1/simulations')&&r.request().method()==='POST');
   await page.locator('#runBtn').click();const response=await responsePromise;assert.equal(response.status(),202);const request=response.request().postDataJSON();assert.deepEqual(request.publisher_ids,expectedPublishers);assert.equal(request.engine,'local_agent_demo');
   await waitDone(page);const id=await page.locator('#jobId').textContent();const resultResponse=await context.request.get(BASE+'/api/v1/simulations/'+id+'/bundle');assert.equal(resultResponse.status(),200);const bundle=await resultResponse.json();
   assert.equal(Number((await page.locator('#kpiTotal').innerText()).replaceAll(',','')),bundle.summary.total_activated_users);
   assert.equal(Number(await page.locator('#kpiNew').innerText()),bundle.summary.newly_activated_users);
   assert.equal(Number(await page.locator('#kpiDepth').innerText()),bundle.summary.max_post_depth??(bundle.propagation?.posts?.length?Math.max(...bundle.propagation.posts.map(post=>post.depth)):bundle.summary.max_depth));
   assert.equal(bundle.summary.initial_publishers,2);assert.equal(bundle.metadata.result_kind,'simulation');assert.equal(bundle.summary.real_exposure_users,null);
   assert.equal(await page.locator('#cohortRows tr').count(),bundle.cohorts.items.length);
   for(let i=0;i<bundle.cohorts.items.length;i++){const cells=await page.locator('#cohortRows tr').nth(i).locator('td').allTextContents();assert.equal(Number(cells[1]),bundle.cohorts.items[i].population_users);assert.equal(Number(cells[2]),bundle.cohorts.items[i].activated_users);}
   return {job_id:id,publisher_ids:request.publisher_ids,total_activated:bundle.summary.total_activated_users};
  });
  await page.locator('#apiSection summary').click();await page.locator('[data-api="graph"]').click();
  await page.waitForFunction(()=>document.querySelector('#jsonTitle').textContent.includes('/graph'));
  await record('completed results and expanded API responsive layout',async()=>{const sizes=[];for(const width of [320,360,390,760,768,1024,1440,1920]){await page.setViewportSize({width,height:1000});await page.waitForTimeout(180);sizes.push(await overflow(page,'results '+width));}return {sizes}});
  await record('200 percent content scale and reflow',async()=>{
   await page.setViewportSize({width:1440,height:1000});await page.evaluate(()=>{document.documentElement.style.zoom='2'});await page.waitForTimeout(700);const scaled=await overflow(page,'CSS zoom 200%');
   await page.screenshot({path:path.join(OUT,'zoom-200.png'),fullPage:true});
   await page.evaluate(()=>{document.documentElement.style.zoom=''});
   await page.setViewportSize({width:720,height:1000});const reflow=await overflow(page,'1440px / 200% equivalent 720 CSS px');
   return {scaled,reflow,method:'CSS zoom 200% plus 720 CSS px reflow; browser-native zoom setting was not changed'};
  });
  await record('keyboard node details and publisher search',async()=>{
   await page.locator('.graph-node').first().focus();await page.keyboard.press('Enter');assert.ok((await page.locator('#graphDetail').innerText()).includes('激活'));
   await page.locator('#publisherSearch').fill(searchUser);assert.equal(await page.locator('#publisherList input').count(),1);assert.ok((await page.locator('#publisherCount').innerText()).includes('已选 2'));
   await page.locator('#publisherSearch').press('Enter');assert.ok((await page.locator('#runStatus').innerText()).includes('完成'));
   await page.locator('#publisherSearch').fill('');return {};
  });
  // Chromium needs a completed paint after repeated resizes/zoom before a
  // full-page capture; otherwise screenshot composition can retain old layers.
  await page.setViewportSize({width:1440,height:1000});await page.waitForTimeout(700);await page.screenshot({path:path.join(OUT,'desktop.png'),fullPage:true});
  await page.setViewportSize({width:390,height:844});await page.waitForTimeout(700);await page.screenshot({path:path.join(OUT,'mobile-390.png'),fullPage:true});
  await record('edited and invalid input cannot run stale data',async()=>{
   const details=page.locator('#inputDetails');
   if(!await details.evaluate(el=>el.open))await details.locator('summary').click();
   const editor=page.locator('#datasetEditor');await editor.waitFor({state:'visible'});assert.ok(await editor.isEditable());
   const previous=await editor.inputValue();
   // A user edits a large imported JSON in place. Re-sending its whole value
   // through fill is both unnecessary and expensive for the structured sample.
   await editor.press('ControlOrMeta+End');await editor.press('Space');
   const changed=await editor.inputValue();assert.equal(changed.length,previous.length+1);
   assert.ok(changed.endsWith(' ')&&changed.slice(0,-1)===previous,'one keyboard edit must change the input');
   assert.ok(await page.locator('#runBtn').isDisabled());
   await page.locator('#datasetEditor').fill('{ broken json');await page.locator('#applyInput').click();await page.locator('#alert').waitFor({state:'visible'});assert.ok(await page.locator('#runBtn').isDisabled());assert.ok(await page.locator('#datasetInfo').isHidden());
   await page.locator('#opinionExampleBtn').click();await page.locator('#llmApiKeyInput').fill('sk-browser-test');await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled);return {};
  });
  // These two tests exercise worst-case graph geometry, independently of time-decayed contact.
  // Strip time only from these layout fixtures so all p=1 links are deterministically present.
  const legacyLayout=async route=>{if(route.request().method()==='GET')return route.continue();const request=route.request().postDataJSON();request.engine='ic_deffuant_demo';delete request.llm_parameters;delete request.agent_parameters;delete request.time_parameters;await route.continue({postData:JSON.stringify(request)});};
  await page.route('**/api/v1/simulations',legacyLayout);
  await record('500-user wide graph, long text and empty cohort',async()=>{
   const data=structuredClone(sample);data.dataset_id='browser-wide-'+Date.now();data.event.title='长标题'.repeat(90);data.provenance.description='x'.repeat(1900);data.contents[0].title='长内容标题'.repeat(50);
   data.cohorts=[{cohort_id:'one',name:'长圈层名称'.repeat(35)},{cohort_id:'empty',name:'空圈层'}];
   data.users=Array.from({length:500},(_,i)=>({user_id:'user'+String(i).padStart(3,'0'),display_name:'长用户名'.repeat(35),cohort_id:'one',role:'audience',opinion:0}));
   data.relations=data.users.slice(1).map(u=>({source_user_id:'user000',target_user_id:u.user_id,activation_probability:1}));
   await importFile(page,'wide.json',data);assert.equal(await page.locator('#publisherList input').count(),500);await page.locator('#stepsInput').fill('100');await page.locator('#endorseInput').fill('1');await page.locator('#criticizeInput').fill('1');await page.locator('#runBtn').click();await waitDone(page);assert.equal(await page.locator('#kpiTotal').innerText(),'500');assert.equal(await page.locator('#cohortRows tr').filter({hasText:'空圈层'}).locator('.rate').innerText(),'—');
   const sizes=[];for(const width of [320,390,768,1440]){await page.setViewportSize({width,height:1000});await page.waitForTimeout(180);sizes.push(await overflow(page,'wide 500 '+width));}
   const graph=await page.locator('#graphPlot').evaluate(e=>({height:e.clientHeight,scrollHeight:e.scrollHeight,width:e.clientWidth,scrollWidth:e.scrollWidth}));assert.ok(graph.height<=430);assert.ok(graph.scrollHeight>graph.height);await page.screenshot({path:path.join(OUT,'large-500.png'),fullPage:true});return {sizes,graph};
  });
  await record('100-level deep graph stays within scroll container',async()=>{
   const data=structuredClone(sample);data.dataset_id='browser-deep-'+Date.now();data.users=Array.from({length:101},(_,i)=>({user_id:'d'+String(i).padStart(3,'0'),display_name:'深度节点'+i,cohort_id:data.cohorts[0].cohort_id,role:'audience',opinion:0}));data.relations=data.users.slice(1).map((u,i)=>({source_user_id:data.users[i].user_id,target_user_id:u.user_id,activation_probability:1}));
   await importFile(page,'deep.json',data);await page.locator('#stepsInput').fill('100');await page.locator('#endorseInput').fill('1');await page.locator('#criticizeInput').fill('1');await page.locator('#runBtn').click();await waitDone(page);assert.equal(await page.locator('#kpiDepth').innerText(),'100');await page.setViewportSize({width:320,height:1000});await page.waitForTimeout(180);const layout=await overflow(page,'deep 100');const graph=await page.locator('#graphPlot').evaluate(e=>({width:e.clientWidth,scrollWidth:e.scrollWidth,height:e.clientHeight}));assert.ok(graph.scrollWidth>graph.width);return {layout,graph};
  });
  await page.unroute('**/api/v1/simulations',legacyLayout);
  await record('service capabilities and Unicode HTTP handling',async()=>{
   const r=await context.request.get(BASE+'/api/v1/capabilities');assert.equal(r.status(),200);const caps=await r.json();assert.equal(caps.stage,'interface_demo');assert.equal(caps.modeled_features.multi_publisher,true);assert.equal(caps.modeled_features.content_effect,false);
   const bad=await context.request.post(BASE+'/api/v1/datasets',{headers:{'Content-Type':'application/json'},data:'{"bad\\ud800key":"value"}'});assert.equal(bad.status(),400);const valid=await context.request.get(BASE+'/api/v1/health');assert.equal(valid.status(),200);return {};
  });
  assert.deepEqual(errors,[],'browser console/page errors');
  const report={run_at:new Date().toISOString(),browser:'Google Chrome / Playwright',base_url:BASE,checks,console_errors:errors};await fs.writeFile(path.join(OUT,'ui_acceptance.json'),JSON.stringify(report,null,2));
  console.log(JSON.stringify({checks:checks.length,status:'pass',report:path.join(OUT,'ui_acceptance.json')}));
 }catch(e){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});await fs.writeFile(path.join(OUT,'ui_failure.json'),JSON.stringify({checks,errors,error:e.stack},null,2));throw e;}
 finally{await context.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
