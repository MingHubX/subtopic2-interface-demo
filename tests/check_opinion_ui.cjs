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
async function ready(page){await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled,null,{timeout:15000});}
async function run(page){const pending=page.waitForResponse(r=>r.url().endsWith('/api/v1/simulations')&&r.request().method()==='POST');await page.locator('#runBtn').click();const response=await pending;assert.equal(response.status(),202);await done(page);return response.request().postDataJSON();}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});
  const page=await context.newPage(),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  try{
    await page.goto(BASE);
    await record('opinion example enables explicit engine and parameters',async()=>{
      await page.locator('#opinionExampleBtn').click();await ready(page);
      assert.equal(await page.locator('#engineSelect').inputValue(),'ic_deffuant_demo');
      assert.ok(await page.locator('#opinionSettings').isVisible());
      const request=await run(page);assert.equal(request.engine,'ic_deffuant_demo');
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
    await record('parameter edits invalidate previous results and requests use new values',async()=>{
      await page.locator('#convergenceInput').fill('0.5');
      assert.ok(await page.locator('#resultBody').isHidden());
      assert.equal(await page.locator('#jobId').textContent(),'尚未提交');
      assert.ok(await page.locator('#apiOpinions').isDisabled());
      const request=await run(page);assert.equal(request.opinion_parameters.convergence_rate,.5);
    });
    await record('switching engine clears attitude results and keeps baseline available',async()=>{
      await page.locator('#engineSelect').selectOption('ic_demo');
      assert.ok(await page.locator('#opinionSettings').isHidden());
      assert.ok(await page.locator('#resultBody').isHidden());
      const request=await run(page);assert.equal(request.engine,'ic_demo');
      assert.ok(!Object.hasOwn(request,'opinion_parameters'));
      assert.ok(await page.locator('#opinionResults').isHidden());
      assert.ok(await page.locator('#apiOpinions').isDisabled());
      const id=await page.locator('#jobId').textContent();
      const response=await context.request.get(BASE+'/api/v1/simulations/'+id+'/opinions');
      assert.equal(response.status(),409);
      assert.equal((await response.json()).error.code,'output_not_available');
    });
    await record('missing opinions block the attitude engine before submission',async()=>{
      await page.locator('#exampleBtn').click();await ready(page);
      await page.locator('#engineSelect').selectOption('ic_deffuant_demo');
      assert.ok(await page.locator('#runBtn').isDisabled());
      assert.ok(await page.locator('#apiSubmit').isDisabled());
      assert.ok((await page.locator('#opinionReadiness').textContent()).includes('opinion'));
      await page.locator('#engineSelect').selectOption('ic_demo');await ready(page);
    });
    await record('HTTP rejects missing opinions and invalid parameters without returning a job',async()=>{
      const basic=await (await context.request.get(BASE+'/api/v1/example-dataset')).json();
      const missing=await context.request.post(BASE+'/api/v1/simulations',{data:{dataset_id:basic.dataset_id,content_id:basic.contents[0].content_id,publisher_ids:[basic.users[0].user_id],engine:'ic_deffuant_demo'}});
      assert.equal(missing.status(),422);assert.ok(!Object.hasOwn(await missing.json(),'job_id'));
      const opinion=await (await context.request.get(BASE+'/api/v1/example-opinion-dataset')).json();
      const invalid=await context.request.post(BASE+'/api/v1/simulations',{data:{dataset_id:opinion.dataset_id,content_id:opinion.contents[0].content_id,publisher_ids:[opinion.users[0].user_id],engine:'ic_deffuant_demo',opinion_parameters:{confidence_threshold:2.1}}});
      assert.equal(invalid.status(),422);assert.ok(!Object.hasOwn(await invalid.json(),'job_id'));
    });
    await record('non-forwarder attitude follows the hand calculation and labels remain text',async()=>{
      const response=await context.request.get(BASE+'/api/v1/example-opinion-dataset');assert.equal(response.status(),200);
      const data=await response.json();data.dataset_id='opinion-browser-'+Date.now();
      const cohort=data.cohorts[0].cohort_id;
      data.users=[{user_id:'op-seed',display_name:'种子用户',cohort_id:cohort,role:'media',opinion:.6},{user_id:'op-receiver',display_name:'<img src=x onerror=alert(1)>',cohort_id:cohort,role:'audience',opinion:.2}];
      data.contents[0].stance=.6;data.relations=[{source_user_id:'op-seed',target_user_id:'op-receiver',activation_probability:1}];
      await page.locator('#engineSelect').selectOption('ic_deffuant_demo');
      await page.locator('#fileInput').setInputFiles({name:'opinion-known-case.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});
      await ready(page);
      await page.locator('#convergenceInput').fill('0.25');await page.locator('#confidenceInput').fill('0.5');
      await page.locator('#endorseInput').fill('0');await page.locator('#criticizeInput').fill('0');
      await run(page);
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
    const report={status:'pass',checks,errors};await fs.writeFile(path.join(OUT,'opinion-ui-report.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'opinion-ui-report.json')}));
  }catch(error){await page.screenshot({path:path.join(OUT,'failure.png'),fullPage:true}).catch(()=>{});throw error;}
  finally{await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
