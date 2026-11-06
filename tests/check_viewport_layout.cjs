/* Window-width and zoom regression for the fluid page frame. */
const {chromium}=require('playwright');
const fs=require('node:fs/promises');
const path=require('node:path');
const assert=require('node:assert/strict');
const OUT=path.resolve(__dirname,'../output/playwright/viewport-layout');
const BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const measurements=[];
async function measure(page,state,width,zoom){
  await page.setViewportSize({width,height:1100});
  await page.evaluate(z=>{document.documentElement.style.zoom=String(z)},zoom);
  await page.waitForTimeout(180);
  const info=await page.evaluate(()=>{
    const box=document.querySelector('.wrap').getBoundingClientRect();
    return {viewport:innerWidth,document:document.documentElement.scrollWidth,left:box.left,right:box.right,
      width:box.width,scrollX,bodyWidth:document.body.getBoundingClientRect().width,
      rootFont:parseFloat(getComputedStyle(document.documentElement).fontSize),
      labelFont:parseFloat(getComputedStyle(document.querySelector('label[for=contentSelect]')).fontSize),
      inputHeight:document.querySelector('#contentSelect').getBoundingClientRect().height,
      cardRects:[...document.querySelectorAll('.input-card,.simulation-card')].map(e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom}})};
  });
  assert.ok(info.document<=info.viewport+1,`${state} ${width}/${zoom}: page overflow`);
  // A readable centered canvas may have margins on very wide windows.
  assert.ok(info.width>Math.min(info.viewport*.55,1100*zoom),`${state}: unexpectedly narrow canvas`);
  assert.ok(Math.abs(info.left-(info.viewport-info.right))<=20,`${state} ${width}/${zoom}: off-center frame`);
  assert.equal(info.scrollX,0,'page must not require horizontal repositioning');
  assert.ok(info.rootFont>=16 && info.labelFont>=14,'body and label text must remain readable');
  assert.ok(info.inputHeight/zoom>=47,'form controls must scale with text');
  if(width>=4000) assert.ok(info.labelFont>=28,'wide-window labels must grow with the viewport');
  const [a,b]=info.cardRects;
  const separated=a.right<=b.left+1||b.right<=a.left+1||a.bottom<=b.top+1||b.bottom<=a.top+1;
  assert.ok(separated,'input and simulation panels overlap');
  measurements.push({state,requested_width:width,zoom,...info});
}
(async()=>{
  await fs.mkdir(OUT,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const context=await browser.newContext({viewport:{width:2001,height:1100},deviceScaleFactor:1});
  const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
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
          if(body.engine==='ollama_agent_demo'){body.engine='local_agent_demo';delete body.llm_parameters;delete body.run_until_extinct;body.steps=Number(document.querySelector('#stepsInput')?.value||12);const headers=new Headers(options.headers||{});headers.delete('X-Model-Api-Key');options={...options,headers,body:JSON.stringify(body)}}
        }
        return original(url,options);
      };
      window.addEventListener('DOMContentLoaded',()=>{if(!document.querySelector('#stepsInput')){const field=document.createElement('div');field.className='field';field.innerHTML='<label for="stepsInput">历史固定窗口测试步数</label><input id="stepsInput" type="number" min="1" max="100" value="12">';document.querySelector('#naturalStopInfo').after(field)}document.querySelector('#stepsInput').value='12';document.querySelector('#maxPostsInput').value='3'});
    });
await page.goto(BASE);
    for(const width of [320,768,1440,2001,2560,4002])for(const zoom of [.67,.75,1,1.25,2])await measure(page,'empty',width,zoom);
    await page.evaluate(()=>{document.documentElement.style.zoom=''});await page.setViewportSize({width:2001,height:1100});
    await page.locator('#opinionExampleBtn').click();await page.waitForFunction(()=>!document.querySelector('#runBtn').disabled);
    await page.locator('#runBtn').click();await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('仿真完成'));
    await page.locator('#apiSection summary').click();await page.locator('[data-api="graph"]').click();
    await page.waitForFunction(()=>document.querySelector('#jsonTitle').textContent.includes('/graph'));
    for(const width of [320,768,1440,2001,2560,4002])for(const zoom of [.67,.75,1,1.25,2])await measure(page,'completed-api-open',width,zoom);
    for(const [width,height,name] of [[4002,1600,'wide-4002.png'],[2001,1100,'desktop-2001.png'],[1440,1000,'desktop-1440.png'],[390,1100,'mobile-390.png']]){
      await page.evaluate(()=>{document.documentElement.style.zoom=''});await page.setViewportSize({width,height});await page.evaluate(()=>scrollTo(0,0));await page.waitForTimeout(700);
      await page.screenshot({path:path.join(OUT,name)});
    }
    assert.deepEqual(errors,[]);
    await fs.writeFile(path.join(OUT,'layout-report.json'),JSON.stringify({run_at:new Date().toISOString(),browser:'Chrome',zoom_method:'CSS zoom, not native browser zoom',checks:measurements.length,measurements,errors},null,2));
    console.log(JSON.stringify({status:'pass',checks:measurements.length,report:path.join(OUT,'layout-report.json')}));
  }catch(e){await page.screenshot({path:path.join(OUT,'failure.png')});throw e;}
  finally{await context.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
