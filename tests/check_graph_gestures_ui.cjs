/* Read-only saved-result acceptance of Ctrl+wheel and trackpad pinch adapters. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const ROOT=path.resolve(__dirname,'..'),BASE=process.env.DEMO_TEST_URL||'http://127.0.0.1:8765';
const JOB=process.env.DEMO_HISTORY_JOB||'e3f70ce30fca4876b48565fb4d210706';
const OUT=path.join(ROOT,'output/playwright/graph-gestures-ui'),checks=[];
const graphs=[{prefix:'graph',node:'.graph-node',attribute:'data-user-id',seed:'u011',nodes:376,edges:375},{prefix:'postGraph',node:'.post-node',attribute:'data-post-id',seed:'p000001',nodes:597,edges:596}];
async function record(name,fn){await fn();checks.push({name,status:'pass'});console.log('PASS '+name)}
const control=(page,g,suffix)=>page.locator('#'+g.prefix+suffix);
const node=(page,g)=>page.locator('#'+g.prefix+'Plot '+g.node+'['+g.attribute+'="'+g.seed+'"]');
async function zoom(page,g){return control(page,g,'Plot').locator('svg').evaluate(el=>Number(el.dataset.graphZoom))}
async function counts(page,g){return control(page,g,'Plot').evaluate((el,selector)=>({nodes:el.querySelectorAll(selector).length,edges:el.querySelectorAll('line[marker-end]').length}),g.node)}
async function open(page,g){await control(page,g,'FullscreenBtn').click();await page.waitForFunction(prefix=>document.querySelector('#'+prefix+'FullscreenDialog').open,g.prefix);await page.waitForTimeout(250)}
async function close(page,g){await control(page,g,'FullscreenClose').click();await page.waitForFunction(prefix=>!document.querySelector('#'+prefix+'FullscreenDialog').open,g.prefix);await page.waitForTimeout(200)}
async function prepareAnchor(page,g){
 await control(page,g,'ActualSizeBtn').click();for(let i=0;i<4;i++)await control(page,g,'ZoomIn').click();
 await control(page,g,'Plot').evaluate(el=>{el.scrollLeft=Math.min(400,(el.scrollWidth-el.clientWidth)/2);el.scrollTop=Math.min(900,(el.scrollHeight-el.clientHeight)/2)});await page.waitForTimeout(150);
 return control(page,g,'Plot').evaluate(el=>{
  const r=el.getBoundingClientRect(),x=r.left+el.clientLeft+el.clientWidth*.39,y=r.top+el.clientTop+el.clientHeight*.43,svg=el.querySelector('svg'),point=svg.createSVGPoint();point.x=x;point.y=y;const local=point.matrixTransform(svg.getScreenCTM().inverse());
  return {x,y,localX:local.x,localY:local.y,scrollLeft:el.scrollLeft,scrollTop:el.scrollTop,right:el.scrollWidth-el.clientWidth-el.scrollLeft,bottom:el.scrollHeight-el.clientHeight-el.scrollTop};
 });
}
async function assertAnchor(page,g,anchor){
 const point=await control(page,g,'Plot').evaluate((el,a)=>{const svg=el.querySelector('svg'),p=svg.createSVGPoint();p.x=a.localX;p.y=a.localY;const screen=p.matrixTransform(svg.getScreenCTM());return {x:screen.x,y:screen.y}},anchor);
 assert.ok(Math.abs(point.x-anchor.x)<=2.2&&Math.abs(point.y-anchor.y)<=2.2,JSON.stringify({prefix:g.prefix,anchor,point}));
}
async function realWheel(page,g,delta,anchor,ctrl=true){
 const old=await zoom(page,g);await page.mouse.move(anchor.x,anchor.y);if(ctrl)await page.keyboard.down('Control');
 try{await page.mouse.wheel(0,delta)}finally{if(ctrl)await page.keyboard.up('Control')}
 if(ctrl)await page.waitForFunction(({prefix,value})=>Number(document.querySelector('#'+prefix+'Plot svg').dataset.graphZoom)!==value,{prefix:g.prefix,value:old});
 await page.waitForTimeout(140);return zoom(page,g);
}
async function wheelEvent(page,g,deltaY,deltaMode=0,anchor,where='Plot'){
 return control(page,g,where).evaluate((el,args)=>{const r=el.getBoundingClientRect(),event=new WheelEvent('wheel',{bubbles:true,cancelable:true,ctrlKey:true,deltaY:args.deltaY,deltaMode:args.deltaMode,clientX:args.anchor?.x??r.left+30,clientY:args.anchor?.y??r.top+30});el.dispatchEvent(event);return event.defaultPrevented},{deltaY,deltaMode,anchor});
}
async function safari(page,g,type,scale,anchor,where='Plot'){
 return control(page,g,where).evaluate((el,args)=>{const r=el.getBoundingClientRect(),event=new Event(args.type,{bubbles:true,cancelable:true});Object.defineProperties(event,{scale:{value:args.scale},clientX:{value:args.anchor?.x??r.left+30},clientY:{value:args.anchor?.y??r.top+30}});el.dispatchEvent(event);return event.defaultPrevented},{type,scale,anchor});
}
function near(a,b,tolerance=1e-8){assert.ok(Math.abs(a-b)<=tolerance,`${a} != ${b}`)}

(async()=>{
 await fs.mkdir(OUT,{recursive:true});const browser=await chromium.launch({channel:'chrome',headless:true});let page;
 try{
  const context=await browser.newContext({viewport:{width:1440,height:1000},deviceScaleFactor:1});page=await context.newPage();
  const requests=[],errors=[];page.on('pageerror',error=>errors.push(error.message));page.on('request',request=>{if(new URL(request.url()).pathname.startsWith('/api/v1/'))requests.push({method:request.method(),path:new URL(request.url()).pathname})});
  await page.route('**/api/v1/**',route=>route.request().method()==='GET'?route.continue():route.fulfill({status:500,json:{error:{message:'Gesture checks must not start simulations'}}}));
  await page.goto(BASE+'/?job='+JOB);await page.waitForFunction(()=>document.querySelector('#runStatus').textContent.includes('已载入历史'));await page.waitForFunction(()=>document.querySelectorAll('#postGraphPlot .post-node').length===597);
  for(const g of graphs){
   await record(g.prefix+': Ctrl+wheel outside fullscreen is not intercepted',async()=>{
    const old=await zoom(page,g);assert.equal(await wheelEvent(page,g,-40),false);assert.equal(await safari(page,g,'gesturestart',1),false);assert.equal(await safari(page,g,'gesturechange',1.3),false);near(await zoom(page,g),old);
   });
   await node(page,g).focus();await page.keyboard.press('Enter');const detail=await control(page,g,'Detail').innerText();await open(page,g);
   await record(g.prefix+': real Ctrl+wheel zooms in and out around the exact cursor point',async()=>{
    const anchor=await prepareAnchor(page,g);assert.ok(anchor.scrollLeft>30&&anchor.scrollTop>30&&anchor.right>30&&anchor.bottom>30,JSON.stringify(anchor));const before=await zoom(page,g);
    assert.ok(await realWheel(page,g,-80,anchor)>before);await assertAnchor(page,g,anchor);
    assert.ok(await realWheel(page,g,80,anchor)<before*1.5);await assertAnchor(page,g,anchor);near(await zoom(page,g),before,1e-6);
    assert.equal(await node(page,g).getAttribute('aria-current'),'true');assert.equal(await control(page,g,'Detail').innerText(),detail);assert.deepEqual(await counts(page,g),{nodes:g.nodes,edges:g.edges});
   });
   await record(g.prefix+': ordinary wheel scrolls and other fullscreen controls do not consume zoom events',async()=>{
    const anchor=await prepareAnchor(page,g),before=await zoom(page,g),top=await control(page,g,'Plot').evaluate(el=>el.scrollTop);await realWheel(page,g,120,anchor,false);near(await zoom(page,g),before);
    assert.ok(await control(page,g,'Plot').evaluate(el=>el.scrollTop)>top);assert.equal(await wheelEvent(page,g,-40,0,null,'ZoomControls'),false);assert.equal(await safari(page,g,'gesturestart',1,null,'ZoomControls'),false);near(await zoom(page,g),before);
   });
   await record(g.prefix+': pixel line and page wheel units produce the same zoom factor',async()=>{
    const values=[];for(const mode of [0,1,2]){const anchor=await prepareAnchor(page,g),height=await control(page,g,'Plot').evaluate(el=>el.clientHeight),delta=mode===0?-16:mode===1?-1:-16/height;assert.equal(await wheelEvent(page,g,delta,mode,anchor),true);values.push(await zoom(page,g))}
    near(values[0],values[1],1e-7);near(values[0],values[2],1e-7);
   });
   await record(g.prefix+': wheel limits stay within 2.5 to 400 percent and manual gestures release fit mode',async()=>{
    const anchor=await prepareAnchor(page,g);for(const sign of [-1,1]){await control(page,g,'Plot').evaluate((el,args)=>{for(let i=0;i<50;i++)el.dispatchEvent(new WheelEvent('wheel',{bubbles:true,cancelable:true,ctrlKey:true,deltaY:args.sign*10000,clientX:args.anchor.x,clientY:args.anchor.y}))},{sign,anchor});near(await zoom(page,g),sign<0?4:.025)}
    assert.equal(await control(page,g,'ZoomOut').isDisabled(),true);await control(page,g,'FitBtn').click();const fitted=await zoom(page,g),r=await control(page,g,'Plot').boundingBox(),point={x:r.x+r.width*.4,y:r.y+r.height*.4};assert.ok(await realWheel(page,g,-80,point)>fitted);
    const manual=await zoom(page,g);await control(page,g,'Plot').evaluate(el=>{el.style.width='calc(100% - 80px)'});await page.waitForTimeout(350);near(await zoom(page,g),manual);await control(page,g,'Plot').evaluate(el=>{el.style.width=''});await page.waitForTimeout(350);near(await zoom(page,g),manual);
   });
   await record(g.prefix+': Safari pinch scale is anchored and does not double apply concurrent Ctrl+wheel',async()=>{
    const anchor=await prepareAnchor(page,g),before=await zoom(page,g);assert.equal(await safari(page,g,'gesturestart',1,anchor),true);assert.equal(await safari(page,g,'gesturechange',1.25,anchor),true);near(await zoom(page,g),before*1.25,1e-6);await assertAnchor(page,g,anchor);
    const held=await zoom(page,g);assert.equal(await wheelEvent(page,g,-40,0,anchor),true);near(await zoom(page,g),held);
    assert.equal(await safari(page,g,'gesturechange',.8,anchor),true);near(await zoom(page,g),before*.8,1e-6);await assertAnchor(page,g,anchor);assert.equal(await safari(page,g,'gestureend',.8,anchor),true);
    assert.ok(await realWheel(page,g,-40,anchor)>before*.8);await assertAnchor(page,g,anchor);
    assert.deepEqual(await counts(page,g),{nodes:g.nodes,edges:g.edges});assert.equal(await node(page,g).getAttribute('aria-current'),'true');assert.equal(await control(page,g,'Detail').innerText(),detail);
    await node(page,g).locator('circle').hover();await control(page,g,'Tooltip').waitFor({state:'visible'});assert.ok((await control(page,g,'Tooltip').innerText()).includes(g.seed));await page.screenshot({path:path.join(OUT,g.prefix+'-gesture-hover.png')});
   });
   await record(g.prefix+': exiting mid-pinch clears gesture state for the next fullscreen session',async()=>{
    const anchor=await prepareAnchor(page,g);await safari(page,g,'gesturestart',1,anchor);await safari(page,g,'gesturechange',1.1,anchor);await close(page,g);near(await zoom(page,g),1);
    assert.equal(await safari(page,g,'gesturechange',1.5),false);assert.equal(await wheelEvent(page,g,-40),false);near(await zoom(page,g),1);await open(page,g);
    const next=await prepareAnchor(page,g),before=await zoom(page,g);assert.ok(await realWheel(page,g,-40,next)>before);await assertAnchor(page,g,next);assert.deepEqual(await counts(page,g),{nodes:g.nodes,edges:g.edges});assert.equal(await node(page,g).getAttribute('aria-current'),'true');await close(page,g);assert.equal(await page.evaluate(()=>document.body.style.overflow),'');
   });
  }
  assert.deepEqual(errors,[]);assert.ok(requests.every(row=>row.method==='GET'),JSON.stringify(requests.filter(row=>row.method!=='GET')));
  const report={status:'pass',checks,inference:'none; saved history GET only',browser:'Chrome headless: real Ctrl+wheel; synthetic Safari gesture adapter events',screenshots:graphs.map(g=>g.prefix+'-gesture-hover.png')};await fs.writeFile(path.join(OUT,'graph-gestures-ui-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({status:'pass',checks:checks.length,report:path.join(OUT,'graph-gestures-ui-report.json')}));await context.close();
 }catch(error){if(page&&!page.isClosed())await page.screenshot({path:path.join(OUT,'failure.png')}).catch(()=>{});throw error}
 finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
