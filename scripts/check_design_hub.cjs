// Disposable SQLite and simulated AI only. No calls to a live team, code host or external model.
'use strict';
const {chromium}=require('playwright'), {spawn}=require('child_process'), {once}=require('events'), {createInterface}=require('readline');
const assert=require('node:assert/strict'), fs=require('fs'), path=require('path');
const caps=process.env.CD_HUB_SCREEN_DIR||'';
async function check(scenario){
 const args=['-B','scripts/preview_design_hub.py'];
 if(scenario==='pinned')args.push('--library',process.env.CD_TEST_LIBRARY);
 const app=spawn(process.env.PYTHON||'python3',args,{stdio:['pipe','pipe','inherit']});
 const done=once(app,'exit');
 let browser,urls,pg;
 const faults=[], requests=[], dialogs=[];
 try{
 const [line]=await Promise.race([once(createInterface({input:app.stdout}),'line'),done.then(()=>{throw Error('preview startup failed')})]);
 urls=JSON.parse(line);
 browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking']});
 const ctx=await browser.newContext({viewport:{width:1380,height:920},acceptDownloads:true});
 await ctx.addInitScript(()=>window.top===window&&localStorage.setItem('canvasdesk.tutor.seen.local','true'));
 await ctx.route('**/*',route=>{
   const u=route.request().url();
   if(!u.startsWith('http')||Object.values(urls).some(url=>new URL(u).origin===new URL(url).origin))return route.continue();
   requests.push(new URL(u).hostname);
   return route.abort();
 });
 async function start(who,url){
   const p=await ctx.newPage();pg=p;
   p.setDefaultTimeout(8500);
   p.on('pageerror',e=>{faults.push(String(e));console.error('js',e.stack?.slice(0,487));});
   p.on('dialog',d=>{dialogs.push(d.message());return d.accept();});
   p.on('response',r=>{if(r.status()>399)console.log('http',r.status(),new URL(r.url()).pathname.slice(-70));});
   await p.goto(url||urls[who]+'#gallery');
   return p;
 }
 function loc(p,key,ix){return p.locator('#cdDesignHub [data-hub="'+key+'"]'+(ix!==undefined?'[data-i="'+ix+'"]':''));}
 async function act(p,key,idx){pg=p;await loc(p,key,idx).click();await wait(p);}
 async function wait(p){await p.waitForFunction(()=>!document.querySelector('#cdDesignHub[aria-busy]'));}
 async function tab(p,key){pg=p;await p.locator('#cdDesignHub nav [data-key="'+key+'"]').click();await wait(p);}
 async function shot(p,id,sel='#cdDesignHub'){
   if(!caps)return;
   if(sel)await p.locator(sel).screenshot({path:path.join(caps,id+'.png'),animations:'disabled'});
   else await p.screenshot({path:path.join(caps,id+'.png'),animations:'disabled'});
 }
 const text=p=>p.locator('#cdDesignHub .dh-main').innerText();
 const msg=p=>p.locator('#cdDesignHub output').innerText();
 const title=p=>p.locator('#cdDesignHub h2').innerText();
 const show=p=>p.locator('#cdDesignHub .dh-card').first().waitFor();
 const nav=async(p)=>{
    const before=p.url();
    await Promise.all([p.waitForURL(u=>u.href!==before&&u.href.endsWith('/edit')),loc(p,'create').click()]);await p.waitForLoadState('domcontentloaded');
    await p.locator('#canvasGrid [data-block-id]').first().waitFor();
 };
 if(scenario==='templates'){
   const a=await start('author');await show(a);
   const kit=JSON.parse(fs.readFileSync('templates/workbenches.cdkit.json','utf8'));
   const find=async(p,theme='')=>{
     const next=await p.evaluate(()=>[...document.querySelectorAll('#cdDesignHub,.dh-main,.dh-row,.dh-pane,.dh-head,.dh-card,.dh-tools,.dh-bar,.dh-foot,.dh-thumb,.dh-bar nav,#dhImport,#dhNetwork,.dh-choices')].filter(d=>d.scrollWidth>d.clientWidth+2).map(d=>[d.className,d.scrollWidth,d.clientWidth]));
     assert.deepEqual(next,[],theme);
   };
   assert.equal(kit.templates.length,8);
   for(const [width,height] of [[1280,720],[1366,768],[1440,900]]){
     await a.setViewportSize({width,height});
     const result=await a.locator('.dh-tiles').evaluate(grid=>{
       const last=grid.lastElementChild.getBoundingClientRect();
       return [grid.children.length,getComputedStyle(grid).gridTemplateColumns.split(' ').length,
               Math.ceil(last.bottom-grid.closest('.dh-main').getBoundingClientRect().bottom)];
     });
     if(width===1280)await shot(a,'laptop',null);
     assert.deepEqual(result.slice(0,2),[8,4]);assert(result[2]<=1,JSON.stringify({width,height,result}));
   }
   for(const size of [320,390,440,768,880,1280]){
     await a.setViewportSize({width:size,height:810});
     await find(a,'home '+size);
     if(size===390)await shot(a,'mobile');
     await act(a,'online');await find(a,'direct '+size);
     await a.selectOption('#dhChannel','relay');await find(a,'relay '+size);
     if(size===390)await shot(a,'mobile-relay');
     await act(a,'online');
     await act(a,'template',0);await find(a,'item '+size);
     await tab(a,'samples');await find(a,'samples '+size);
     await tab(a,'refs');await find(a,'links '+size);
     await act(a,'compose');await find(a,'compose '+size);
     await tab(a,'home');
   }
   await act(a,'close');
   await a.evaluate(()=>document.querySelector('#themeBtn').click());
   await a.reload();await show(a);
   assert.equal(await a.locator('html').getAttribute('data-theme'),'dark');
   await shot(a,'night');
   await act(a,'close');await a.evaluate(()=>document.querySelector('#themeBtn').click());await a.reload();await show(a);
   await a.setViewportSize({width:1440,height:960});
   await a.setInputFiles('[data-file=kit]',path.resolve('templates/workbenches.cdkit.json'));
   await a.locator('#dhImport[hidden]').waitFor({state:'attached'});await wait(a);
   assert.match(await title(a),/本机文件/);
   for(const [i,item] of kit.templates.entries()){
      await act(a,'template',i);
      await a.check('#dhDemo');await nav(a);
      const url=a.url().replace(/edit$/,'run');
      const run=await start('reader',url);
      await run.locator('#canvasGrid .fg-table').first().waitFor();
      assert.equal(await run.locator('#cdDesignHub').count(),0);
      await run.locator('#canvasGrid').getByText(/共 18 条/).first().waitFor();
      const body=await run.locator('body').innerText();
      assert(!body.includes('通用项目台账'));
      await shot(run,'run-'+i,null);
      for(const [k,title] of item.titles.entries()){
        if(k){
           if(item.design.layout==='board')await run.getByLabel('切换页面').selectOption({label:title});
           else await run.getByText(title,{exact:true}).filter({visible:true}).first().click();
           await run.locator('#canvasGrid .fg-table').first().waitFor();
        }
        await run.locator('#canvasGrid').getByText(/共 18 条/).first().waitFor();
        const visible=await run.locator('#canvasGrid').innerText();
        const ok=visible.includes('18 条')&&visible.includes('示例 01');
        const count=await run.locator('#canvasGrid [data-block-id].c-block').count();
        if(!ok||count!==item.design.pages[k].length)console.log(title,visible.slice(0,230),'blocks',count);
        assert.equal(count,item.design.pages[k].length);
        assert(ok);
        assert.equal(await run.locator('#canvasGrid td[data-format]').count(),18);
        for(const u of item.design.pages[k].filter(u=>u.agg)){
          const metric={count:'记录数',avg:'平均'+item.labels[5],sum:item.labels[5]+'合计'}[u.agg];
          assert(visible.includes(item.labels[u.kind==='team'?2:3]+' · '+metric),title);
        }
        if(item.design.pages[k].some(u=>u.kind==='filters')){
          const pick=run.locator('#canvasGrid select').filter({has:run.locator('option').filter({hasText:'小组 A'})}).first();
          await pick.selectOption({label:'小组 A'});
          await run.locator('#canvasGrid').getByText(/共 4 条/).first().waitFor();
          const filtered=await run.locator('#canvasGrid').innerText();
          assert(!filtered.includes('示例 02'));
          if(filtered.includes('记录数'))assert(filtered.includes('4 条')&&!filtered.includes('18 条'));
          await run.locator('#canvasGrid').getByText('清空筛选',{exact:true}).first().click();
          await run.locator('#canvasGrid').getByText(/共 18 条/).first().waitFor();
        }
      }
      await run.setViewportSize({width:390,height:844});await run.reload();
      await run.locator('#canvasGrid [data-block-id]').first().waitFor();
      await run.locator('#canvasGrid').getByText(/示例 01/).first().waitFor();
      await shot(run,'phone-'+i,null);
      await run.close();
      await a.goto(urls.author+'#gallery');await show(a);pg=a;
      console.log('OK',item.name);
   }
   await act(a,'sources');await act(a,'kit-tools');await act(a,'unmount');
   assert.match(await title(a),/内置精选/);
 }
 if(scenario==='channels'){
   // The only upstream here is a fake, private loopback server.
   const kit=JSON.parse(fs.readFileSync('templates/workbenches.cdkit.json','utf8'));
   kit.name='通用样板演示';
   const hits=[];
   let response=kit;
   const relay=require('node:http').createServer((req,res)=>{
     hits.push([req.method,req.url,req.headers.authorization,req.headers.cookie]);
     res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(response));
   });
   relay.listen(0,'127.0.0.1');await once(relay,'listening');
   try{
     const p=await start('offline');await show(p);
     const base='http://127.0.0.1:'+relay.address().port;
     assert.equal(await p.locator('.dh-head button').count(),1);
     assert.equal(await p.locator('#dhImport:visible').count(),1);
     assert.equal(await p.locator('#dhChannel option').count(),3);
     assert(!await loc(p,'kit-file').isVisible());
     await act(p,'online');assert.equal(await p.inputValue('#dhChannel'),'auto');
     assert(!await p.isVisible('#dhRelay'));
     assert.match(await p.innerText('#dhPolicy'),/GitHub.*jsDelivr/);
     await shot(p,'direct');
     await p.selectOption('#dhChannel','relay');await act(p,'fetch-kit');
     assert.match(await msg(p),/填写中转/);assert.deepEqual(hits,[]);
     await p.fill('#dhRelay',base+'/');await shot(p,'relay');
     await act(p,'fetch-kit');assert.match(await title(p),/通用样板演示.*GitHub 中转/);
     assert.equal(await loc(p,'sources').getAttribute('aria-expanded'),'false');
     await shot(p,'imported');
     await p.reload();await show(p);
     assert.match(await title(p),/GitHub 中转/);
     assert.deepEqual(hits,[['GET','/v1/gallery/workbenches.cdkit.json',undefined,undefined]]);
     await act(p,'sources');await act(p,'online');
     assert.equal(await p.inputValue('#dhChannel'),'relay');
     assert.equal(await p.inputValue('#dhRelay'),base);
     response={...kit,untrusted:'http://example.test'};
     await act(p,'fetch-kit');assert.match(await msg(p),/校验/);
     assert.equal(hits.length,2);assert.match(await title(p),/GitHub 中转/);
     await shot(p,'rejected');
     await act(p,'kit-tools');assert(!await p.isVisible('#dhNetwork'));
     await shot(p,'more');
     const [d]=await Promise.all([p.waitForEvent('download'),act(p,'kit-file')]);
     assert.deepEqual(JSON.parse(fs.readFileSync(await d.path(),'utf8')),kit);
     await p.setInputFiles('[data-file=kit]',{name:'invalid.json',mimeType:'application/json',buffer:Buffer.from('null')});
     await p.locator('#cdDesignHub output').filter({hasText:'有效的'}).waitFor();
     await wait(p);assert.match(await title(p),/GitHub 中转/);
     const [chooser]=await Promise.all([p.waitForEvent('filechooser'),p.locator('#dhImport .dh-file').click()]);
     await chooser.setFiles({name:'local.cdkit.json',mimeType:'application/json',
       buffer:Buffer.from(JSON.stringify({...kit,name:'通用样板'}))});
     await p.locator('#dhImport[hidden]').waitFor({state:'attached'});await wait(p);
     assert.match(await title(p),/本机文件/);await shot(p,'manual');
     assert.equal(hits.length,2);
   }finally{await new Promise(resolve=>relay.close(resolve));}
 }
 if(scenario==='submission'){
   const author=await start('author');await show(author);
   await shot(author,'gallery');
   await act(author,'template',0);await shot(author,'create');
   await author.check('#dhDemo');await nav(author);
   await author.getByText('18 条',{exact:true}).first().waitFor();
   assert(!/通用项目台账/.test(await author.locator('body').innerText()));
   const edit=author.url();
   await shot(author,'project',null);
   const again=async(p,url=edit)=>{pg=p;await p.goto(url+'#gallery');await p.reload();await show(p);};
   await again(author);await tab(author,'samples');await shot(author,'samples');
   await act(author,'compose');await shot(author,'compose');
   await author.fill('#dhTitle','项目交付跟踪');await author.fill('#dhNote','按阶段查看进度。演示邮箱 sender@example.com。');
   await author.selectOption('#dhScope','all');
   const picture=await author.locator('#cdDesignHub').screenshot();
   await author.locator('[data-file="image"]').setInputFiles({name:'never-sent.png',mimeType:'image/png',buffer:picture});
   await author.locator('#dhOutline img').waitFor();
   await act(author,'preview');
   assert.equal(await title(author),'检查投稿内容');assert((await text(author)).includes('3 页'));
   const content=await author.locator('.dh-preview pre').textContent();
   const shape=JSON.parse(content);assert.equal(shape.design.pages.length,3);assert.equal(shape.tones.length,576);
   assert(!/sender|example.com|never-sent|_item|dataSourceId|交付小组|待排期|formatRules|workspace_home|营业|123456|小组 A/.test(content));
   assert(shape.design.pages[0].some(u=>u.agg==='count'));
   await shot(author,'scrub');
   await act(author,'ai');await author.locator('#dhAi button').waitFor();
   await act(author,'adopt');await act(author,'save');assert.match(await msg(author),/已保存在本机/);await shot(author,'ready');
   await act(author,'send');assert.match(await msg(author),/团队已收件/);assert((await title(author)).includes('等待审核'));
   const reader=await start('reader');await show(reader);await tab(reader,'showcase');assert.equal(await loc(reader,'detail').count(),0);
   const admin=await start('reviewer');await show(admin);await tab(admin,'mine');await act(admin,'inbox');await tab(admin,'review');
   await act(admin,'detail',0);assert.equal(await loc(admin,'feature').count(),0);
   await act(admin,'check');assert.match(await title(admin),/AI 已复检/);await shot(admin,'review');
   await act(admin,'feature');assert.equal(await loc(admin,'detail').count(),0);
   await tab(reader,'showcase');await shot(reader,'live');
   await act(reader,'detail',0);await act(reader,'reuse');await nav(reader);
   await reader.locator('#canvasGrid .fg-table').first().waitFor();
   const table=await reader.locator('#canvasGrid').innerText();
   assert(!table.includes('示例 01'));assert(!table.includes('交付单'));await shot(reader,'clone',null);
   await act(author,'withdraw');await tab(author,'showcase');assert.equal(await loc(author,'detail').count(),0);
   assert.equal(await reader.locator('#canvasGrid .fg-table').count(),1);
   const offline=await start('offline');await show(offline);
   await tab(offline,'refs');await act(offline,'new-ref');
   await offline.fill('#dhRef','示例参考');await offline.fill('#dhUrl','https://example.org/library');await act(offline,'save-ref');
   assert((await text(offline)).includes('示例参考'));await shot(offline,'links');await act(offline,'forget',0);
   await act(offline,'compose');await offline.selectOption('#dhType','issue');await offline.fill('#dhTitle','保存后列表未更新');
   await offline.fill('#dhNote','进入项目保存以后，需要刷新。');await act(offline,'quick');assert.equal(await loc(offline,'send').count(),0);
   await offline.reload();await show(offline);await tab(offline,'mine');assert((await text(offline)).includes('保存后列表未更新'));
   await act(offline,'draft',0);await shot(offline,'offline');
   const [md]=await Promise.all([offline.waitForEvent('download'),act(offline,'local-md')]);
   assert(fs.readFileSync(await md.path(),'utf8').includes('保存后列表未更新'));
   const blob={name:'example.json',buffer:Buffer.from(JSON.stringify(shape)),mimeType:'application/json'};
   await tab(offline,'showcase');await offline.setInputFiles('#cdDesignHub [data-file=doc]',blob);
   await loc(offline,'save').waitFor();await act(offline,'save');
   await tab(offline,'showcase');await loc(offline,'draft').first().waitFor();
   assert.match(await title(offline),/未共享/);await shot(offline,'local-gallery');
   await act(offline,'draft',0);await act(offline,'local-reuse');await nav(offline);
 }
 if(scenario==='feedback'){
   const a=await start('author');await show(a);
   await act(a,'online');await a.selectOption('#dhChannel','team');await act(a,'fetch-kit');
   assert.match(await title(a),/团队来源/);
   await act(a,'template',2);await a.check('#dhDemo');await nav(a);
   const url=a.url();
   const viaDock=async()=>{await a.locator('[data-dock-tab=templates]').click();
      await a.locator('#cdPicker').getByText('设计广场',{exact:true}).first().click();await show(a);};
   await viaDock();
   await tab(a,'samples');await act(a,'sample',0);
   const dlg=a.locator('#compositionDlg');
   await dlg.waitFor();await dlg.getByText('应用到画布',{exact:true}).click();
   await dlg.waitFor({state:'hidden'});
   await a.waitForFunction(()=>document.querySelector('#canvasGrid [data-group-id]'));
   await viaDock();await act(a,'compose');
   await a.fill('#dhTitle','工单复查 · 匿名');await a.fill('#dhNote','筛选和台账组合');
   await a.selectOption('#dhScope','all');await act(a,'preview');
   const doc=JSON.parse(await a.locator('.dh-preview pre').textContent());
   assert.equal(doc.design.frames[0].groups.length,1);
   await act(a,'save');await act(a,'local-reuse');await nav(a);
   assert.notEqual(url,a.url());
   const schema=await (await ctx.request.get(a.url()+'/api/v1/pages')).json();
   const home=schema.pages.workspace_home;
   assert.equal(home.blockGroups[0].members.length,2);
   assert(!/工单主题|受理日期|服务单|字段快搜|小组 A|交付小组/.test(JSON.stringify(schema)));
   const [picker,input]=home.blockGroups[0].members.map(id=>home.blocks.find(b=>b.id===id).config.controls[0]);
   assert(picker.fieldPicker);assert.equal(input.fieldFrom,picker.id);assert.equal(input.kind,'search');
   assert.equal(picker.targetTableId,input.targetTableId);assert(picker.targetTableId);
   await shot(a,'rebuilt-combo',null);
   const b=await start('reader');await show(b);
   for(const kind of ['issue','request','pr']){
     await act(b,'compose');await b.selectOption('#dhType',kind);
     await b.fill('#dhTitle','筛选反馈 · '+kind);await b.fill('#dhNote','选择后表格未刷新。重试可见。');
     if(kind==='pr')await b.fill('#dhHead','feature/filters');
     await act(b,'preview');await act(b,'ai');await act(b,'adopt');await act(b,'save');await act(b,'send');
     assert((await title(b)).includes('等待审核'));await shot(b,'kind-'+kind);
     const d=await Promise.all([b.waitForEvent('download'),act(b,'markdown')]);
     const s=fs.readFileSync(await d[0].path(),'utf8');
     assert(s.includes('表格未刷新'));assert.equal(s.includes('feature/filters'),kind==='pr');
   }
   const admin=await start('reviewer');await show(admin);await tab(admin,'mine');await act(admin,'inbox');await tab(admin,'review');
   assert.equal(await loc(admin,'detail').count(),3);await shot(admin,'queue');
   await act(admin,'detail',0);assert.equal(await loc(admin,'feature').count(),0);
   await admin.fill('#dhRemark','建议先完善步骤');await act(admin,'return');await act(admin,'detail',0);
   await act(admin,'resolve');await act(admin,'history');assert.equal(await loc(admin,'detail').count(),2);
   await tab(admin,'showcase');assert.equal(await loc(admin,'detail').count(),0);
   await tab(b,'mine');await act(b,'inbox');await act(b,'detail',0);
   assert((await text(b)).includes('建议先完善步骤'));
 }
 if(scenario==='pinned'){
   const p=await start('author');await show(p);await tab(p,'refs');
   for(const name of ['VibeFather','设计志','模型实测馆','OP Studio','OP Design Skills']){
     const ref=p.locator('#cdDesignHub .dh-card').filter({has:p.getByText(name,{exact:true})});
     assert.equal(await ref.count(),1);
     assert.equal(await ref.locator('button').count(),2);
   }
   await shot(p,'design-references');
   await tab(p,'samples');
   const ready=p.locator('#dhSamples .dh-card');
   const names=await ready.locator('strong').allTextContents();
   assert.equal(names.length,16);
   assert.equal(await ready.filter({hasText:'配置预设'}).count(),16);
   await shot(p,'demo-samples');
   await act(p,'close');await p.locator('#canvasGrid .fg-table').first().waitFor();await shot(p,'demo-project',null);
   await p.locator('[data-dock-tab=blocks]').click();
   const dock=p.locator('#cdPicker');
   await dock.getByText('交互',{exact:true}).first().click();
   await dock.getByText('输入框',{exact:true}).first().click();
   for(const name of names){
     await p.locator('#libQuery').fill(name);
     await p.locator('#studioFloat .cd-lib-item:visible').first().click();
     await p.locator('#studioFloat .cd-hub-samples').getByText(name,{exact:true}).waitFor();
     if(name==='交付泳道')await shot(p,'demo-drawer',null);
   }
   assert.equal(await p.locator('#cdAuto').isChecked(),false);
   assert.equal(await p.locator('#cdAuto').isDisabled(),true);
 }
 if(scenario==='samples'){
   const p=await start('author');await show(p);
   await act(p,'template',0);await p.check('#dhDemo');await nav(p);
   await p.locator('#canvasGrid').getByText(/共 18 条/).first().waitFor();
   const openSamples=async()=>{
     await p.locator('[data-dock-tab=templates]').click();
     await p.locator('#cdPicker').getByText('设计广场',{exact:true}).first().click();
     await show(p);await tab(p,'samples');
   };
   await openSamples();await act(p,'manage');const win=p.locator('#mountDlg');
   await p.setInputFiles('#mountInput',path.resolve(process.env.CD_TEST_LIBRARY));
   await win.getByRole('button',{name:/^取消挂载 /}).first().waitFor();
   await win.getByText('完成',{exact:true}).click();
   const pack=JSON.parse(fs.readFileSync('templates/workbenches.cdkit.json','utf8'));
   for(const [i,unit] of pack.samples.entries()){
      await openSamples();await act(p,'sample',i);
      const dlg=p.locator('#compositionDlg');
      await dlg.waitFor();
      const apply=dlg.getByText('应用到画布',{exact:true});
      assert(await apply.isEnabled(),unit.name);
      await apply.click();
      await dlg.waitFor({state:'hidden'});
   }
   await p.waitForFunction(()=>document.querySelector('#sfStatus')?.textContent==='开发版已保存');
   const target=(await (await ctx.request.get(p.url()+'/api/v1/pages')).json()).pages.workspace_home;
   for(const sample of pack.samples){
      const b=target.blocks.find(b=>b.title===sample.name&&b.config.presetOrigin===sample.preset);
      assert(b,sample.preset+' not saved');assert.equal(b.span,sample.span);
   }
   console.log('individually saved',pack.samples.length);
   await p.locator('[data-dock-tab=blocks]').click();
   const initial=p.locator('#cdPicker');
   await initial.getByText('展示',{exact:true}).first().click();await initial.getByText('数据表格',{exact:true}).first().click();
   await p.locator('.cd-hub-samples').getByText('交付泳道',{exact:true}).waitFor();
   await shot(p,'mounted-drawer',null);
   await openSamples();if(!await loc(p,'kit-tools').isVisible())await act(p,'sources');
   await act(p,'kit-tools');await act(p,'unmount');await act(p,'close');
   await p.reload();await p.locator('#canvasGrid .fg-table').first().waitFor();
   await p.locator('[data-dock-tab=blocks]').click();
   const picker=p.locator('#cdPicker');
   await picker.getByText('交互',{exact:true}).click();await picker.getByText('选择器',{exact:true}).first().click();
   await p.locator('.cd-pick-preview').waitFor();assert.equal(await p.locator('.cd-hub-samples').count(),0);
   const next=(await (await ctx.request.get(p.url()+'/api/v1/pages')).json()).pages.workspace_home;
   assert.equal(next.blocks.length,target.blocks.length);
 }
 assert.deepEqual(faults,[]);
 assert.deepEqual(requests,[]);
 console.log('Verified',scenario);
 }catch(e){
   if(pg){console.log((await pg.locator('body').innerText().catch(()=>'' )).slice(-566));if(caps)await pg.screenshot({path:path.join(caps,'error.png')}).catch(()=>{});}
   console.log(faults,dialogs.slice(-1));throw e;
 }finally{
   if(browser)await browser.close();
   app.stdin.end();await done;
 }
}
(async()=>{
 if(process.argv.includes('--pinned'))return check('pinned');
 for(const scenario of ['channels','templates','submission','feedback'])await check(scenario);
 if(process.env.CD_TEST_LIBRARY)for(const scenario of ['pinned','samples'])await check(scenario);
})().catch(e=>{console.error(e);process.exitCode=1;});
