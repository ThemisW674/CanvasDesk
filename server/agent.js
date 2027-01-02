  // Only injected by the project editor. Agent changes never write through the MCP transport.
  function setupAgent(host){
    if(!canDo('admin'))return;
    const launch=act('Agent 接入',()=>show(),'nav-item');
    launch.id='agentOpen';launch.title='Agent 接入';
    const helper=act('开发工具',assistant,'nav-item');
    helper.id='assistantOpen';helper.title='开发工具';
    host.append(helper,launch);
    openAIEntry=(draft='',attachment)=>assistant({entry:true,draft:typeof draft==='string'?draft:'',attachment});
    const reviewHistory=[];
    let session=null, pending=null, undo=null, busy=false, fingerprint='', revision='';
    const available=()=>({motionLibrary:!!motionKit?.propose,paletteIds:paletteList().map(p=>p.id),paletteVersion:studioKit?.revision,presetVersions:activePresetVersions(),presetLibrary:mounted.get(libraryId)?.catalog?.registryVersion,layouts:layoutRecipes.map(r=>r[0]).filter(layoutReady),
      charts:chartChoices().map(t=>t.id),recipeIds:recipeChoices().map(r=>r.id),
      omittedPresets:Object.keys(presetRegistry).filter(k=>!presetListed(k))});
    const currentPages=()=>visiblePages().filter(p=>p.id!==curPageId&&pageVersions.has(p.id));
    const getPage=id=>id===curPageId?activeSchema():publishedPages[id];
    let access,context;
    function resetScope(ids=[]){
      access={extra:[],selection:ids,projectPalette:false,structure:false,planData:false,modelIds:[],appearanceOnly:false,shareBrief:false,shareResources:false,shareProperties:false};
      fingerprint='';
    }
    resetScope();
    const stamp=()=>JSON.stringify([curPageId,activeSchema(),!!motionKit?.propose,appConfig.motionDefaults,appConfig.designGuide,appConfig.colorSet,appConfig.revision,available(),
      access,access.structure&&[appConfig.revision,appMenu(),[...pageVersions]],access.extra.map(id=>[pageVersions.get(id),publishedPages[id]]),pageVersions.get(curPageId)]);
    function describe(page,shared){
      return {page:page.id,title:page.name,revision,pagePalette:page.colorSet?.id,paint:pageColors(page),canvasInsets:page.canvasInsets,explicitLinks:page.links?.length||0,
        groups:(page.blockGroups||[]).map(({members,axis,weights,span})=>({members,axis,weights,span})),
        blocks:page.blocks.map(b=>({id:b.id,title:b.title,type:b.type,span:b.span,visible:b.visible!==false,
          presetFields:shared&&b.type==='fin-grid'?Object.fromEntries(presetFields(b).map(f=>[f.key,f.type||'text'])):undefined,
          placement:!findBlockGroup(page,b.id)&&(b.config.layoutZone||'flow')==='flow'?blockPlacement(page,b.id):null,
          properties:propertyRows(page,b,shared),paint:b.paint,blockPalette:b.colorSet?.id,chartPalette:b.chartPalette?.id,
          master:b.config?.styleMaster?{page:b.config.styleMaster.page,id:b.config.styleMaster.id}:undefined,
          density:b.type==='fin-grid'?densitySetting(b.config):undefined,chart:b.type==='chart-deck'?b.config.chartType:undefined,
          locked:b.config.designLock==="on",grouped:!!findBlockGroup(page,b.id),source:b.type==='fin-grid'?b.config.dataSourceId:undefined,
          controls:b.type==='toolbar'?b.config.controls.map(c=>({id:c.id,kind:c.kind})):
            b.type==='kpi-group'?b.config.cards.map(c=>({id:c.id,kind:'metric'})):undefined})),
        links:collectEffectiveBlockLinks(page).map(l=>({from:l.fromBlockId,to:l.toBlockId,relation:l.relation,control:l.controlId,implicit:!!l.implicit}))};
    }
    // Coordinates refer to the canvas scroll origin, not the browser or scaled preview.
    // Only for the two isolated review frames. Never expose cell contents or measurements in agent state.
    function measureGrid(el){
      const table=el.querySelector('.fg-table');
      if(!table?.offsetWidth)return;
      const doc=el.ownerDocument,css=n=>doc.defaultView.getComputedStyle(n);
      const view=el.hasAttribute('data-summary')?'summary':el.dataset.records||'table';
      const rows=Array.from(table.tBodies[0]?.rows||[]).filter(r=>r.hasAttribute('data-row-id')&&r.offsetHeight).slice(0,20);
      const rect=table.closest('.fg-shell')?.getBoundingClientRect()||el.getBoundingClientRect();
      const top=Math.max(rect.top,0),bottom=Math.min(rect.bottom,doc.documentElement.clientHeight);
      const shown=rows.filter(r=>{const box=r.getBoundingClientRect();return box.top>=top-1&&box.bottom<=bottom+1;}).length;
      const result={view,shown,density:table.dataset.density||'standard',height:rows[0]?.offsetHeight||0};
      if(view!=='table')return result;
      const clipped=new Set();
      for(const tr of rows)for(const cell of tr.querySelectorAll('td[data-paint-col]')){
        if(cell.clientWidth&&cell.scrollWidth>cell.clientWidth+1&&css(cell).textOverflow==='ellipsis')clipped.add(cell.cellIndex);
      }
      result.cut=[...clipped];
      // Restrict contrast checks to opaque, solid fills. A sticky header may use an opaque gradient.
      function luminance(value){
        const match=/^rgb\((\d+), (\d+), (\d+)\)$/.exec(value);
        const srgb=/^color\(srgb ([\d.]+) ([\d.]+) ([\d.]+)\)$/.exec(value);
        if(!match&&!srgb)return null;
        return (match||srgb).slice(1).reduce((y,c,i)=>{
          const v=Number(c)/(match?255:1);
          return y+[.2126,.7152,.0722][i]*(v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
        },0);
      }
      for(const th of table.querySelectorAll('thead th[data-paint-col]')){
        if(!th.offsetWidth)continue;
        const bg=css(th),stops=bg.backgroundImage.match(/rgba?\([^)]+\)/g)||[];
        const fill=bg.backgroundImage==='none'?bg.backgroundColor:stops.length>1&&stops.every(c=>c===stops[0])?stops[0]:'';
        const a=luminance(fill),b=luminance(css(th.querySelector('.fg-sort-btn span')||th).color);
        if(a===null||b===null)continue;
        const ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
        if(ratio<(result.ratio??Infinity)){
          result.ratio=Number(ratio.toFixed(2));
          result.ink=a>.179?'#000000':'#ffffff';
        }
      }
      return result;
    }
    // Compare actual runtime nodes, keeping all text, rendered values and selectors in this frame.
    function renderedPart(block,key){
      const win=block.ownerDocument.defaultView;
      const find=part=>[...block.querySelectorAll('[data-refine="'+CSS.escape(part)+'"]')].filter(n=>n.getClientRects().length);
      let nodes=find(key),caption=false;
      if(!nodes.length&&key.startsWith('head_')&&block.dataset.records==='cards'){
        nodes=find('cell_'+key.slice(5)).filter(n=>win.getComputedStyle(n,'::before').display!=='none');
        caption=true;
      }
      return {nodes,caption};
    }
    function measurePart(block,key){
      const win=block.ownerDocument.defaultView,{nodes,caption}=renderedPart(block,key);
      if(!nodes.length)return {visible:false};
      const textRect=el=>{
        const node=el.firstChild;
        if(node?.nodeType!==3||!node.textContent.trim())return el.getBoundingClientRect();
        const range=el.ownerDocument.createRange();
        range.setStart(node,0);range.setEnd(node,node.textContent.trimEnd().length);return range.getBoundingClientRect();
      };
      const overlaps=(a,b)=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1;
      const node=nodes[0],style=win.getComputedStyle(node,caption?'::before':null);
      const result={visible:true,size:parseFloat(style.fontSize),caption};
      for(const el of nodes.slice(0,40)){
        if(el.clientWidth&&el.scrollWidth>el.clientWidth+1||el.clientHeight&&el.scrollHeight>el.clientHeight+2)
          result.clipped=true;
        const card=el.closest('.kpi-item');
        if(card){
          const r=textRect(el),outer=card.getBoundingClientRect();
          if(r.left<outer.left-1||r.right>outer.right+1||r.top<outer.top-1||r.bottom>outer.bottom+1)result.clipped=true;
          for(const other of card.querySelectorAll('[data-refine]')){
            if(other!==el&&other.textContent.trim()&&overlaps(r,textRect(other)))result.overlap=true;
          }
        }
      }
      return result;
    }
    function measureCanvas(doc,grids=false,targets=[]){
      const area=doc.querySelector('#canvasScroll'),root=area.getBoundingClientRect();
      const scale=area.offsetWidth?root.width/area.offsetWidth:1;
      function rect(el){
        const r=el.getBoundingClientRect();
        return {x:Math.round((r.left-root.left)/scale+area.scrollLeft),y:Math.round((r.top-root.top)/scale+area.scrollTop),
          width:el.offsetWidth,height:el.offsetHeight};
      }
      const blocks=[...doc.querySelectorAll('#canvasGrid .c-block[data-block-id]')].map(el=>{
        const row={id:el.dataset.blockId,visible:!!el.offsetWidth&&!!el.offsetHeight};
        if(!row.visible)return row;
        Object.assign(row,rect(el));
        if(el.hasAttribute('data-unsupported'))row.unsupported=true;
        const stage=el.querySelector('.fg-stage');
        if(stage)row.stageHeight=stage.offsetHeight;
        if(stage&&grids)row.grid=measureGrid(el);
        for(const t of targets)if(t.id===row.id&&t.op==='set_property'&&t.property==='partStyle')
          (row.refined??={})[t.part]=measurePart(el,t.part);
        row.parts=[...el.querySelectorAll('[data-dpart]')].filter(p=>p.offsetWidth).map(p=>({part:p.dataset.dpart,...rect(p)}));
        const crops=v=>['clip','hidden'].includes(v);
        if([el,el.querySelector('.block-body'),...el.querySelectorAll('[data-dpart]')].some(node=>{
          if(!node?.offsetWidth)return false;
          const css=doc.defaultView.getComputedStyle(node);
          return crops(css.overflowX)&&node.scrollWidth>node.clientWidth+2||crops(css.overflowY)&&node.scrollHeight>node.clientHeight+2;
        }))row.clipped=true;
        return row;
      });
      for(const a of blocks.filter(b=>b.visible)){
        const peers=blocks.filter(b=>b.visible&&a!==b&&Math.min(a.x+a.width,b.x+b.width)-Math.max(a.x,b.x)>2);
        const bottom=a.y+a.height,next=peers.filter(b=>b.y>=bottom-2);
        if(peers.some(b=>Math.min(bottom,b.y+b.height)-Math.max(a.y,b.y)>2))a.overlap=true;
        a.freeBelow=Math.max(0,area.clientHeight-bottom);
        a.gapBelow=next.length?Math.max(0,Math.min(...next.map(b=>b.y))-bottom):a.freeBelow;
        if(!doc.querySelector("#appShell").dataset.screen&&a.stageHeight&&!next.length&&a.freeBelow>80&&!a.overlap)a.fillCandidate=true;
      }
      return {width:area.clientWidth,height:area.clientHeight,overflowX:area.scrollWidth-area.clientWidth,
        overflowY:area.scrollHeight-area.clientHeight,blocks};
    }
    const development=developmentTools({read:state,compare,measure:measureCanvas,siteGroups,getPage});
    let checked=null;
    inspectDesign=(before,page,projectColors)=>layoutReview([{id:page.id,before,page,projectColors,sample:true}],null,[]);
    inspectLayout=(page,repair,ids,fine)=>layoutReview([{id:page.id,before:fine?.before||publishedPages[page.id]||page,page,fine}],null,ids,repair);
    function layoutReview(groups,item,indices,repair){
      const dialog=document.createElement('dialog');
      dialog.id='layoutReview';
      dialog.innerHTML='<header class="ws-line"><b>隔离预览</b><select class="sel-in" aria-label="预览页面"></select></header><p>左右独立 · 可试搜索、区间筛选、排序和勾选。关闭即清空试用状态。禁止写入、导出和外发。</p><div data-checks aria-live="polite"></div><section></section>';
      const header=dialog.querySelector('header'),select=header.querySelector('select'),host=dialog.querySelector('section'),checks=dialog.querySelector('[data-checks]');
      if(repair)header.querySelector('b').textContent='排版检查 · 已保存与当前草稿';
      const site=!!groups[0]?.site;
      if(site)dialog.querySelector('p').textContent='使用拟定的菜单和运行页排版，仅预览本次新增内容。表格使用虚构记录，不连接新数据源。';
      const devices=reviewDevices;
      const trial=!site&&!repair&&!groups[0].fine;
      let frames=[],generation=0,current=innerWidth<640?'phone':'desktop',onlyNext=innerWidth<900&&trial;
      // Both sides keep their real device viewport. Only the visible area changes.
      let wiping=false;
      const hint=dialog.querySelector('p'),trialHint=hint.textContent;
      const track=document.createElement('label');
      track.className='review-wipe';
      track.innerHTML='<input type="range" min="0" max="100" value="50" aria-label="原稿显示比例"><span aria-hidden="true"></span>';
      const split=track.querySelector('input');
      function reveal(){
        const pct=Number(split.value);
        split.setAttribute('aria-valuetext','原稿 '+pct+'%，建议稿 '+(100-pct)+'%');
        track.style.setProperty('--divider',pct+'%');
        host.style.setProperty('--cut',((host.clientWidth-track.clientWidth)/2+track.clientWidth*pct/100)+'px');
      }
      split.oninput=reveal;
      split.ondblclick=()=>{split.value=50;reveal();};
      track.addEventListener('wheel',e=>{
        if(!wiping||e.ctrlKey)return;
        e.preventDefault();
        const factor=e.deltaMode===1?16:e.deltaMode===2?track.clientHeight:1;
        const dx=e.deltaX*factor,dy=e.deltaY*factor;
        // Scroll both copies of the same table, even when it moved in the proposed layout.
        const side=e.clientX<track.getBoundingClientRect().left+track.clientWidth*Number(split.value)/100?0:1;
        const box=Array.from(frames[side].contentDocument.querySelectorAll('.fg-shell')).find(shell=>{
          const rect=shell.getBoundingClientRect(),r=frames[side].getBoundingClientRect(),scale=r.width/frames[side].clientWidth;
          const x=(e.clientX-r.x)/scale,y=(e.clientY-r.y)/scale;
          return x>=rect.left&&x<=rect.right&&y>=rect.top&&y<=rect.bottom;
        });
        const owner=box?.closest('[data-block-id]')?.dataset.blockId;
        const tables=owner&&frames.map(f=>f.contentDocument.querySelector('[data-block-id="'+CSS.escape(owner)+'"] .fg-shell'));
        const tableScroll=tables?.every(Boolean)&&tables.some(n=>dy>0&&n.scrollTop+n.clientHeight<n.scrollHeight-1||
          dy<0&&n.scrollTop>0||dx>0&&n.scrollLeft+n.clientWidth<n.scrollWidth-1||dx<0&&n.scrollLeft>0);
        const targets=tableScroll?tables:frames.map(f=>f.contentDocument.getElementById('canvasScroll'));
        for(const target of targets)target?.scrollBy(dx,dy);
      },{passive:false});
      const wipe=act('拉帘对比',()=>{
        wiping=!wiping;
        if(wiping){
          onlyNext=false;
          for(const f of frames){
            const doc=f.contentDocument;
            for(const el of doc.querySelectorAll('#canvasScroll,.fg-shell'))el.scrollTo(0,0);
          }
        }
        fit();
      },'btn xs');
      wipe.dataset.compare='wipe';wipe.setAttribute('aria-pressed','false');
      const zoom=act('',()=>{onlyNext=!onlyNext;wiping=false;fit();},'btn xs');
      const reset=act('重置试用',()=>load(),'btn xs');
      if(trial)header.append(wipe,zoom,reset);
      else if(!site)dialog.querySelector('p').textContent='使用本机快照检查布局。代码、外部接口和未支持的扩展需另验。';
      function focusPart(f,key){
        const doc=f.contentDocument;
        if(!doc?.body||key!==current||!dialog.open)return;
        const block=doc.querySelector('#canvasGrid [data-block-id="'+CSS.escape(precision.id)+'"]');
        if(!block)return;
        const node=renderedPart(block,precision.part).nodes[0];
        if(!node)return;
        revealPart(node);
        node.style.outline='2px dashed var(--accent)';
        node.style.outlineOffset='-2px';
      }
      for(const g of groups)select.add(new Option(g.page.name,g.id));
      function fit(){
        const [w,h]=devices[current];
        zoom.textContent=onlyNext?'并排对比':'放大建议';
        const overlay=trial&&wiping&&!reset.disabled&&frames.length===2;
        if(trial){
          host.classList.toggle('wiping',overlay);
          wipe.textContent=overlay?'并排对比':'拉帘对比';
          wipe.setAttribute('aria-pressed',String(overlay));
          wipe.classList.toggle('edit-on',overlay);
          hint.textContent=overlay?'左侧是当前布局，右侧是建议稿。拖动分界线或用方向键比较，双击居中。两侧保留各自试用条件，点重置恢复。':trialHint;
          if(overlay){if(!track.isConnected)host.append(track);}else track.remove();
        }
        for(const f of frames){
          f.parentNode.parentNode.hidden=onlyNext&&!reset.disabled&&f!==frames.at(-1);
          f.inert=!trial||overlay||!dialog.dataset.ready;
          f.cdInteractive=!f.inert;
        }
        const target=frames.at(-1)?.parentNode;
        if(target)host.style.height=(Math.ceil(target.clientWidth*h/w)+33)+'px';
        for(const f of frames){
          const box=f.parentNode;
          const scale=Math.min(box.clientWidth/w,box.clientHeight/h);
          f.style.cssText='width:'+w+'px;height:'+h+'px;transform:translateX(-50%) scale('+scale+')';
          if(overlay){track.style.width=w*scale+'px';track.style.height=h*scale+'px';}
        }
        if(overlay)reveal();
      }
      for(const [key,[w,h,title]] of Object.entries(devices)){
        const button=act(title+' '+w,()=>{
          current=key;fit();
          if(precision)for(const f of frames)setTimeout(()=>focusPart(f,key),300);
          for(const b of header.querySelectorAll('[data-device]'))b.classList.toggle('primary',b.dataset.device===key);
        },'btn xs'+(key===current?' primary':''));
        button.dataset.device=key;header.append(button);
      }
      const precision=groups[0]?.fine;
      if(precision){
        select.hidden=true;
        header.querySelector('b').textContent='精修对比 · '+precision.label;
        dialog.querySelector('p').textContent='从本次进入精修时开始对比。手机摘要只显示部分字段。';
      }
      if(groups[0].sample)header.querySelector('b').textContent='设计对比';
      header.append(act(groups[0].sample?'返回取样与组合':precision?'返回精修':'返回审核',()=>dialog.close(),'btn'));
      function report(view,page){
        const notes=[];
        if(view.overflowX>2)notes.push('横向溢出 '+view.overflowX+'px');
        for(const b of view.blocks){
          const name=page.blocks.find(x=>x.id===b.id)?.title||b.id;
          if(b.unsupported)notes.push(name+' 需另验');
          if(b.overlap)notes.push(name+' 重叠');
          if(b.clipped)notes.push(name+' 可能裁切');
          if(b.fillCandidate)notes.push(name+' 下方可用 '+b.freeBelow+'px，可检查是否适合填满');
        }
        return notes.join('，')||'未发现异常';
      }
      async function load(){
        const tick=++generation,g=groups.find(x=>x.id===select.value);
        checked=null;host.replaceChildren();checks.textContent='正在核对三种屏幕…';
        delete dialog.dataset.ready;wipe.disabled=reset.disabled=zoom.disabled=true;
        for(const button of header.querySelectorAll('[data-device]'))button.disabled=true;
        frames=(site?[g.page]:[g.before,g.page]).map((page,i)=>{
          const column=document.createElement('div');
          column.innerHTML='<b>'+(site?'新增页面预览':precision?(i?'精修后':'精修前'):repair?(i?'当前草稿':'已保存'):(i?'建议布局':'当前布局'))+'</b><div></div>';
          const frame=reviewFrame(page,i||site?'建议布局':'当前布局',g.site,i?g.projectColors:null);
          column.lastChild.append(frame);host.append(column);
          return frame;
        });
        fit();
        const targets=precision?[precision]:g.targets??item?.changes?.filter((c,i)=>indices.includes(i)&&(c.page||curPageId)===g.id)??[];
        const pairs=await reviewSizes(frames,doc=>measureCanvas(doc,false,targets),()=>tick===generation);
        if(tick!==generation)return;
        reset.disabled=false;
        if(!pairs){checks.textContent='页面未就绪，请检查页面权限和数据源后重试。';return;}
        const views={},messages=[];
        for(const [key,pair] of Object.entries(pairs)){
          const view=pair.at(-1);
          views[key]=view;
          const detail=[];
          for(const op of targets.filter(c=>c.property==='partStyle')){
            const read=v=>v.blocks.find(b=>b.id===op.id)?.refined?.[op.part];
            const old=read(pair[0]),next=read(view);
            if(!next?.visible)detail.push(op.part.startsWith('sum_')?'未显示汇总行':'此部位未显示');
            else if(next.overlap||next.clipped)detail.push(next.overlap?'部位重叠':'局部可能裁切');
            else if(old?.size&&old.size!==next.size)detail.push(old.size+' → '+next.size+'px');
          }
          messages.push(devices[key][2]+' · '+[...new Set(detail),report(view,g.page)].filter(t=>t!=='未发现异常'||!detail.length).join('，'));
        }
        checks.textContent=messages.join('　');dialog.dataset.ready='yes';wipe.disabled=zoom.disabled=false;fit();
        if(precision)for(const f of frames)focusPart(f,current);
        for(const button of header.querySelectorAll('[data-device]'))button.disabled=false;
        if(repair){
          const candidates=views.desktop.blocks.filter(b=>b.fillCandidate&&indices.includes(b.id)
            &&!findBlockGroup(g.page,b.id)&&g.page.blocks.some(x=>x.id===b.id&&x.config.designLock!=='on'&&x.config.heightMode!=='viewport'));
          if(candidates.length===1)checks.append(act('让所选表格填满剩余高度',()=>{
            dialog.close();repair(candidates[0].id);
          }));
        }else if(item&&!site&&g.id===curPageId&&pending===item&&state().revision===item.revision){
          checked={item,views};sync();
        }
      }
      select.onchange=load;
      document.body.append(dialog);dialog.showModal();
      dialog.onclose=()=>{generation++;window.removeEventListener('resize',fit);dialog.remove();};
      window.addEventListener('resize',fit);load();
    }
    function state(local=false){
      const current=stamp();
      if(current!==fingerprint){fingerprint=current;revision=crypto.randomUUID();}
      const {selection,extra,appearanceOnly,shareBrief,shareResources}=access;
      const shareProperties=local||access.shareProperties;
      const reviewed=pending&&checked?.item===pending&&pending.revision===revision?checked.views:{};
      return {measurement:{editor:measureCanvas(document),...reviewed},...available(),designGuide:guideKeyForProject(),shareProperties,...describe(activeSchema(),shareProperties),editing:editMode,
        sources:[...sourceKinds].filter(([,kind])=>kind==='model').map(([id])=>id).concat('ds_projects'),
        ...(access.structure?{structure:{revision:appConfig.revision||0,home:appConfig.home,layout:appConfig.layout,
          ...(access.planData?{data:context.models.filter(m=>access.modelIds.includes(m.id))}:{}),
          menu:appMenu().filter(m=>pageVersions.has(m.id)).map(m=>({id:m.id,label:m.label,hidden:!!m.hidden,group:m.group,version:pageVersions.get(m.id)}))}}:{}),
        activeProjectPalette:appConfig.colorSet?.id,
        projectPalette:!!(access.projectPalette&&!access.structure&&!selection.length&&!extra.length&&paletteList().length),
        selection,appearanceOnly,...(access.partFocus?{partFocus:access.partFocus}:{}),extraPages:extra.map(id=>describe(getPage(id),shareProperties)),
        ...(shareBrief?{shareBrief,brief:context.brief}:{}),
        ...(shareResources?{shareResources,models:context.models,flows:context.flows}:{})};
    }
    const rangeLabel=()=>access.structure?(access.planData?'工作台规划 · '+access.modelIds.length+' 张已有表':'网站规划'):access.selection.length?'限定 '+access.selection.length+' 个积木':access.extra.length?'已选 '+(access.extra.length+1)+' 页':access.projectPalette?'当前页 · 可单独提议项目配色':'当前页面';
    function scopeOptions(host,external=false){
      const others=currentPages(),blocks=activeSchema().blocks;
      const choose=(item,key,name)=>`<label class="ws-option"><input type="checkbox" data-range="${key}" value="${esc(item.id)}" ${access[key].includes(item.id)?'checked':''}>${esc(name)}</label>`;
      const toggle=(key,name)=>`<label class="ws-option"><input type="checkbox" data-range="${key}" ${access[key]?'checked':''}>${name}</label>`;
      host.innerHTML=`<div class="ws-line"><b id="scopeLabel"></b><small>排版 · ${esc(designBook.profiles[guideKeyForProject()].name)}</small>${external?'':'<button type="button" class="btn small" id="pickBlocks">在画布上框选</button>'}
        ${toggle('appearanceOnly','仅改外观')}
        ${paletteList().length?toggle('projectPalette','允许单独提议整个项目配色'):''}</div>
        ${toggle('structure','规划页面、菜单和首页（共享本项目目录）')}
        <small id="siteHint" hidden>从空白首页开始，或为原项目追加页面。保留已有页面内容，整组审核后由你保存。</small>
        <div id="dataGrant" hidden>${toggle('planData','允许规划数据工作台和新建空表')}
          <div id="modelGrant" hidden><small>需要引用已有表时逐张勾选。只共享所选模型的名称和字段定义，不含数据行。</small>
            <div class="ws-form-grid" id="modelChoices"></div></div></div>
        ${toggle('shareProperties','共享静态图文、问答、控件文字与字段配置（不含数据行）')}
        <details id="scopeDetails"><summary>选择页面或积木</summary>
          <p>始终包含当前页。勾选其他页会共享这些页面的结构，允许提案时可跨页修改。勾选积木会限定在本页。</p>
          <div class="ws-form-grid"><div><b>其他已保存页面</b>${others.map(p=>choose(p,'extra',p.name)).join('')||'<small> 暂无</small>'}</div>
          <div><b>本页积木</b>${blocks.map(b=>choose(b,'selection',b.title||b.type)).join('')}</div></div>
        </details>`;
      let previousDirectory=false;
      const chooseModels=meta=>{
        const list=host.querySelector('#modelChoices');
        if(!list?.isConnected||session)return;
        context=meta;
        list.innerHTML=meta.models.map(m=>choose(m,'modelIds',m.name+' · v'+m.revision+' · '+m.fields.length+' 列')).join('')||'<small>当前没有已有模型，可在方案中新建。</small>';
      };
      if(external)projectRequest('agent/context',{}).then(chooseModels).catch(e=>{
        if(host.isConnected)host.querySelector('#modelChoices').textContent=e.message;
      });
      else chooseModels(context);
      const summary=()=>{
        const site=host.querySelector('[data-range=structure]');
        const palette=host.querySelector('[data-range=projectPalette]');
        if(palette){
          palette.disabled=!!(access.extra.length||access.selection.length||access.structure);
          if(palette.disabled)palette.checked=access.projectPalette=false;
        }
        const limited=access.extra.length||access.selection.length||access.appearanceOnly;
        site.disabled=!!limited||dirty||!pageVersions.has(curPageId);
        site.parentElement.title=site.disabled?'先保存当前页并取消局部选择和仅改外观':'';
        for(const el of host.querySelectorAll('[data-range=appearanceOnly],[data-range=selection],[data-range=extra],#pickBlocks'))el.disabled=access.structure;
        $('#siteHint').hidden=!access.structure;
        $('#dataGrant').hidden=!access.structure;
        $('#modelGrant').hidden=!access.planData;
        if($('#aiStartProject'))$('#aiStartProject').hidden=!!limited;
        if(external){
          const dir=$('#shareProjectPages');
          if(access.structure&&!dir.disabled)previousDirectory=dir.checked;
          if(access.structure||dir.disabled)dir.checked=access.structure||previousDirectory;
          dir.disabled=access.structure;
        }else $('#aiQuestion').placeholder=access.planData?'搭建一个服务台账，按类型筛选，统计记录数和服务费。':access.structure?'为设计工作室建一个网站，首页展示代表作，另设作品、服务、关于和联系页。':'把选中页面的表头改成深蓝底白字，保留已有连线。';
        const addSearch=$('#aiQuickKind option[value=search]');
        if(addSearch){
          addSearch.disabled=!!access.selection.length||access.appearanceOnly;
          if(addSearch.disabled&&addSearch.selected)$('#aiQuickKind').selectedIndex=0;
        }
        $('#scopeLabel').textContent=rangeLabel()+(access.selection.length?' · '+blocks.filter(b=>access.selection.includes(b.id)).map(b=>b.title).join('、'):'');
      };
      host.onchange=e=>{
        const key=e.target.dataset.range;
        $('#wsError').textContent='';
        if(['structure','planData','projectPalette','appearanceOnly','shareResources','shareBrief','shareProperties'].includes(key))access[key]=e.target.checked;
        if(!access.structure)access.planData=host.querySelector('[data-range=planData]').checked=false;
        if(!access.planData||key==='modelIds'){
          const picks=Array.from(host.querySelectorAll('[data-range=modelIds]:checked'));
          if(picks.length>8){e.target.checked=false;$('#wsError').textContent='一次最多选择 8 张已有表。';return;}
          if(!access.planData)picks.forEach(el=>el.checked=false);
          access.modelIds=access.planData?picks.map(el=>el.value):[];
        }
        if(key==='extra'||key==='selection'){
          const other=key==='extra'?'selection':'extra';
          if(key==='extra'&&e.target.checked&&access.extra.length>=19){
            e.target.checked=false;$('#wsError').textContent='一次最多选择 20 页。';return;
          }
          if(e.target.checked&&access[other].length&&!confirm('切换范围会清除已选的 '+access[other].length+(other==='extra'?' 个其他页面':' 个本页积木')+'，继续吗？')){
            e.target.checked=false;return;
          }
          host.querySelectorAll('[data-range='+other+']').forEach(x=>x.checked=false);
          access[other]=[];
          access[key]=Array.from(host.querySelectorAll('[data-range='+key+']:checked'),x=>x.value);
        }
        summary();
        if($('#localProperties')&&['selection','extra','appearanceOnly'].includes(key))propertyEditor();
      };
      if(!external)$('#pickBlocks').onclick=()=>pickBlocks();
      else{
        const notes=document.createElement('div');
        notes.className='ws-line';host.append(notes);
        notes.innerHTML=toggle('shareBrief','共享已保存的规范与记忆')+toggle('shareResources','共享模型字段与流程名称');
      }
      summary();
    }
    validateDesignBatch=async (changes,selection=null)=>{
      if(session||asking||running()||role!=='admin')throw Error('请先结束现有会话或预览。');
      const current=access;
      // Local edits do not inherit a conversation's optional sharing grants.
      const mapped=changes.some(c=>blockProperties[c.property]?.studio&&blockProperties[c.property].shared);
      const includeParts=mapped||!!selection&&changes.some(c=>blockProperties[c.property]?.part==='field'||c.property==='partStyle');
      const canvas={...available(),...describe(activeSchema(),includeParts),revision:crypto.randomUUID(),designGuide:guideKeyForProject()};
      if(mapped){
        canvas.shareProperties=true;
        for(const b of canvas.blocks){
          delete b.presetFields;
          b.properties=b.properties.filter(r=>!blockProperties[r.property]?.shared||
            changes.some(c=>c.id===b.id&&c.property===r.property&&c.part===r.part));
        }
      }
      if(selection){
        const resize=changes.some(c=>c.property==='span');
        Object.assign(canvas,{selection,shareProperties:includeParts,appearanceOnly:!resize});
        canvas.blocks=canvas.blocks.filter(b=>selection.includes(b.id));
        for(const b of canvas.blocks){
          delete b.presetFields;
          b.properties=b.properties.filter(r=>changes.some(c=>c.id===b.id&&c.property===r.property&&c.part===r.part));
        }
      }
      await projectRequest('agent/review',{state:canvas,changes});
      if(session||asking||running()||current!==access||role!=='admin')throw Error('操作环境已变化，请重新选择。');
    };
    function sameMaster(ref,pid,id){
      return ref?.page===pid&&ref?.id===id;
    }
    function masterInUse(pid,id,staged){
      return Object.values(publishedPages).some(p=>(staged?.get(p.id)?.page||getPage(p.id))?.blocks?.some(x=>sameMaster(x.config?.styleMaster,pid,id)));
    }
    function masterOperation(page,c,staged){
      const b=page.blocks.find(x=>x.id===c.id);
      if(!b||b.config?.designLock==='on')throw Error('实例已移除或锁定。');
      const link=b.config.styleMaster;
      if(c.op==='unlink_master'){
        if(!link)throw Error('关联已解除。');
        delete b.config.styleMaster;
        return '解除母版关联 · '+b.title+'，保留当前样式';
      }
      if(![curPageId,...access.extra].includes(c.sourcePage))throw Error('母版所在页尚未授权。');
      const parent=staged.get(c.sourcePage)?.page||getPage(c.sourcePage);
      const source=parent?.blocks.find(x=>x.id===c.source);
      const syncing=c.op==='sync_master';
      if(!source||b.type!==source.type||sameMaster({page:page.id,id:b.id},parent.id,c.source)||source.config?.styleMaster||
          masterInUse(page.id,b.id,staged)||(syncing?!sameMaster(link,parent.id,source.id):!!link))
        throw Error('母版与实例需要同类、互相独立，且不能循环关联。');
      const base=blockStyleSnapshot(parent,source);
      const kept=applyStyleSnapshot(page,b,base,link?.base);
      b.config.styleMaster={page:parent.id,id:source.id,base};
      return (syncing?'同步':'关联')+'「'+parent.name+' / '+source.title+'」 → '+b.title+(kept?' · 保留 '+kept+' 项个性设置':'');
    }
    openStyleMaster=id=>{
      if(session)return show();
      if(asking||running()||role!=='admin'||!editMode)return;
      const current=activeSchema(),b=current.blocks.find(x=>x.id===id);
      if(!b)return;
      resetScope();
      const active=b.config.styleMaster,sourcePage=active?.page||curPageId,source=active?.id||id;
      const pages=[current,...currentPages().map(p=>getPage(p.id))].filter(Boolean);
      const parent=pages.find(p=>p.id===sourcePage);
      const master=parent?.blocks.find(x=>x.id===source&&x.type===b.type&&!x.config?.styleMaster);
      const base=master&&blockStyleSnapshot(parent,master);
      const choices=[];
      panel('样式母版',master?'来源 · '+parent.name+' / '+master.title:'原母版不可用',
        '<div id="masterChoices" class="cd-list"></div><small>首次关联会套用母版外观。再次同步保留本地改过的样式，文字、数据、列、动作与位置始终独立。</small>',
        '预览修改',async()=>{
          const changes=choices.filter(r=>r.check.checked).map(r=>r.op);
          if(!changes.length)throw Error('请先选择要同步的实例。');
          if(changes.length>20)throw Error('每次最多选择 20 个实例。');
          access.extra=[...new Set(changes.flatMap(c=>[c.page,c.sourcePage]).filter(k=>k&&k!==curPageId))];
          if(access.extra.length>19)throw Error('一次最多处理 20 页。');
          if(access.extra.length&&dirty)throw Error('跨页同步前请先保存当前修改。');
          await requestProposal(state(),changes,'样式母版 · 核对所选实例，保留各自的数据和动作。',true);
        });
      const box=$('#masterChoices');
      for(const page of pages)for(const target of page.blocks){
        if(target.type!==b.type||active&&target!==b||target===master)continue;
        const ref=target.config?.styleMaster;
        if(ref&&!sameMaster(ref,sourcePage,source)||!ref&&masterInUse(page.id,target.id))continue;
        const op={op:ref?'sync_master':'link_master',page:page.id,id:target.id,sourcePage,source};
        const upToDate=ref&&base&&JSON.stringify(base)===JSON.stringify(ref.base);
        const locked=target.config?.designLock==='on';
        const row=document.createElement('label'),check=document.createElement('input'),caption=document.createElement('span');
        row.className='ws-option';check.type='checkbox';check.disabled=!!(locked||upToDate||!master);
        caption.textContent=page.name+' / '+target.title+' · '+(locked?'已锁定':!master?'来源缺失':upToDate?'已同步':ref?'有更新':'可关联');
        choices.push({check,op});row.append(check,caption);box.append(row);
      }
      if(!choices.length)box.textContent='暂无同类积木。请在本项目添加另一个同类积木后再关联。';
      if(active)$('#wsFootTools').append(act('解除关联',()=>requestProposal(state(),[{op:'unlink_master',id}],'解除关联并保留当前样式',true),'btn'));
    };
    // Ink belongs to this editor session only. Never attach paths or note text to the page schema.
    const inkDrafts=new WeakMap();
    // The gesture resolves identity locally. Model output can select a control, never a block or field.
    const inkGaps={spaceLeft:'margin-left',spaceRight:'margin-right',spaceTop:'margin-top',spaceBottom:'margin-bottom',inset:'--block-pad',span:'grid-column',corner:'--cd-corner'};
    // Resolve only known renderer parts locally. The model can choose style keys, never targets.
    function inkParts(block,t,zone,text){
      if(t.columns){
        const roles=t.rowRole?[t.rowRole]:zone==='both'?['head','cell']:zone==='header'?['head']:['cell'];
        return t.columns.flatMap(key=>roles.map(role=>role+'_'+key));
      }
      if(block.type==='kpi-group'&&t.key?.startsWith('item_')){
        const role=/单位/.test(text)?'unit':/数字|数值|金额/.test(text)?'value':/标题|名称/.test(text)?'name':'';
        if(role)return [role+'_'+t.key.slice(5)];
      }
      return t.refine?[t.refine]:[];
    }
    function localPartPatch(raw,part,column,style){
      const s=raw.replace(/^(?:标题|文字|字体大小|字体|这个|指标|金额|数值|数字|单位|表头|汇总行|参考行|单元格|列内容|整列|列数据|正文|的|设为|改为|改成|调整为|调成|字号)+/,'');
      const size=s.match(/^(\d{1,2})(?:px|像素|号)?$/i);
      if(size&&/字号|字体|大小|px|像素|号/.test(raw)&&+size[1]>=10&&+size[1]<=40)return {size:+size[1]};
      if(/^(?:加粗|粗体|加粗一点|更粗|粗一点)$/.test(s))return {weight:700};
      if(/^(?:取消加粗|常规|不加粗)$/.test(s))return {weight:400};
      if(/^(?:斜体|倾斜)$/.test(s))return {italic:'on'};
      if(/^(?:加上?|添加)?下划线$/.test(s))return {underline:'on'};
      if(/^(?:再|调|放)?(?:大|小)(?:一点点?|一些|些)$/.test(s)){
        const size=Math.round(parseFloat(getComputedStyle(part).fontSize));
        return {size:Math.max(10,Math.min(40,size+(s.includes('大')?2:-2)))};
      }
      const color=s.match(/^(颜色|字色|底色|背景色?)?(?:改为|设为|换成|改成)?(#[a-f\d]{6})$/i);
      if(color)return {[/底色|背景/.test(s)?'background':'color']:color[2]};
      const move=s.match(/^(?:向|往)?([左右上下])(?:移|挪)?(?:一点点?|些|一些|(\d{1,2})(?:px|像素))$/i);
      if(move&&(!column||'上下'.includes(move[1]))){
        const key='左右'.includes(move[1])?'x':'y',sign='左上'.includes(move[1])?-1:1;
        const v=(style[key]||0)+sign*Number(move[2]??(key==='x'&&part.matches('td')?4:2)),[lo,hi]=refineFields[key].integer;
        if(v>=lo&&v<=hi)return {[key]:v};
      }
      const align=s.match(/^(左对齐|右对齐|居中|靠左|靠右)$/);
      if(!column&&align)return {align:s.includes('左')?'left':s.includes('右')?'right':'center'};
    }
    function inkJob(note,n,page){
      const targets=note.targets.filter(t=>t.on),t=targets[0];
      const blocks=targets.map(t=>page.blocks.find(b=>b.id===t.id));
      const table=blocks.every(b=>b.type==='fin-grid'),single=targets.length===1;
      const area=t.columns?.length?t.key==='head'?'header':'cell':t.key==='title'?'title':
        t.key?.startsWith('text')?'text':t.key?'control':table?'table':'block';
      const text=note.text.trim();
      const column=['header','cell'].includes(area);
      const zone=/整列|表头和|表头与/.test(text)?'both':/标题行|表头|字段名/.test(text)?'header':
        /列内容|单元格|数据行|列数据/.test(text)?'field':area==='header'?'header':'field';
      const placement=column&&!t.rowRole;
      const tools=placement?['fieldAlign','fieldShift']:table?[]:['contentAlign','fontPx'];
      if(placement&&t.columns.length===1)tools.push('fieldWidth');
      if(table&&!t.rowRole)tools.push('density');
      if(!column){
        tools.push('spaceLeft','spaceRight','spaceTop','spaceBottom','inset');
        if(blocks.every(b=>!findBlockGroup(page,b.id)))tools.push('span','corner');
        if(table&&blocks.every(b=>!b.height&&(b.config.heightMode||'fixed')==='fixed'))tools.push('stageHeight');
      }
      const selector=single&&!t.rowRole&&blocks[0].type!=='custom-code'&&/^[\w-]+$/.test(t.id)?
        t.key==='title'?'[data-dpart="title"]':area==='text'?'[data-dpart="'+t.key+'"]':
        column&&t.columns.every(k=>/^[\w-]+$/.test(k))?t.columns.map(k=>
          (area==='header'?'thead th':'tbody td')+'[data-paint-col="'+k+'"]'+(area==='header'?' .fg-sort-btn span':'')).join(', '):'':'';
      const parts=single?inkParts(blocks[0],t,zone,text):[];
      const node=parts.length?$('#canvasGrid .c-block[data-block-id="'+CSS.escape(t.id)+'"] [data-refine="'+CSS.escape(parts[0])+'"]'):null;
      if(node&&parts.length<=20)tools.push('partStyle');
      if(selector)tools.push('style');
      const job={note,n,targets,blocks,area,zone,tools,selector,text,parts,enabled:true};
      const raw=text.normalize('NFKC').replace(/[\s。！!「」“”]/g,'').replace(/^(?:麻烦|请|帮我|把|这个|这里|这张|将|让)+/,'')
        .replace(/[,，]?(?:其他不变|其余不变|保留原来的字号|保留现有字号)$/,'');
      if(tools.includes('partStyle')){
        const value=localPartPatch(raw,node,placement,partAppearance(blocks[0].config,parts[0]));
        if(value){job.pick={tool:'partStyle',value};return job;}
      }
      const s=raw.replace(/^(?:表格|数据表|整列|表头和列内容|表头|字段名?|这列|列内容|列数据|单元格|数据行|标题|正文|内容|文字|文本|的|设为|改成|调整为|改为)+/,'');
      let m;
      if((m=s.match(/^(?:向|往)?(左|右)(?:边)?对齐$|^靠(左|右)$|^(居中|水平居中|居中对齐)$/))){
        const tool=column?'fieldAlign':'contentAlign';
        if(tools.includes(tool))job.pick={tool,value:m[3]?'center':(m[1]||m[2])==='左'?'left':'right'};
      }else if(placement&&(m=s.match(/^(?:再|稍微|稍|向|往|靠|偏|移|挪)*(左|右)(?:边|移|挪|偏|移动|移到)?(?:一?点点?儿?|一些|一下|些|(\d+)(?:px|像素)?)$/i))){
        job.pick={tool:'fieldShift',value:(m[1]==='左'?-1:1)*Number(m[2]??4)};
      }else if(tools.includes('fieldWidth')&&(m=s.match(/^(?:列宽|宽度|列宽度)?(?:设置|调整|调|改|设)?(?:到|至|为)?(\d{1,3})(?:px|像素)?$/i))&&/宽/.test(raw)){
        job.pick={tool:'fieldWidth',value:Number(m[1])};
      }else if(tools.includes('fieldWidth')&&(m=s.match(/^(?:列宽|宽度)?(?:再|稍微|调|拉|变|加|收)*(宽|窄)(?:一?点点?|些|一些)$/))){
        job.pick={tool:'fieldWidth',value:m[1]==='宽'?12:-12,delta:true};
      }else if(table&&(m=raw.match(/^(?:表格?|数据表|的|行距|密度|行间距|行高|改成|改|调成|调|再|更)*(紧凑|紧密|标准|舒展|宽松)(?:点|一点|些)?$/))){
        job.pick={tool:'density',value:['紧凑','紧密'].includes(m[1])?'compact':m[1]==='标准'?'standard':'comfortable'};
      }else if((m=raw.match(/^(?:标题|整块|卡片|积木)?(背景色?|底色|文字|字体|文字颜色|标题)?(?:换成|改成|改为|用|设为)?(#[\da-f]{6}|深蓝色?|浅蓝色?|红色|蓝色|黑色|白色)$/i))&&!column&&area!=='control'&&area!=='text'){
        const name=m[2].replace(/色$/,'');
        const value=({深蓝:'#183d80',浅蓝:'#e2eeff',红:'#c43935',蓝:'#2464d4',黑:'#111827',白:'#ffffff'})[name]||m[2];
        const region=t.key==='title'?'title':'whole';
        const channel=/背景|底色/.test(raw)?'bg':/字|标题/.test(raw)||region==='title'?'text':'bg';
        job.pick={tool:'color',region,channel,value};
      }else{
        const l=layoutIntent(text,page.blocks);
        if(l?.keys?.length&&!l.scope&&l.keys.every(k=>tools.includes(k))&&blocks.every(b=>l.candidates.includes(b))&&
           (!l.unit||((l.keys[0]==='span')===(l.unit==='列')))&&!(l.side&&l.keys[0]==='inset')){
          job.pick={tool:l.keys[0],keys:l.keys,value:l.absolute?l.amount:l.sign*(l.amount??(l.keys[0]==='span'?1:4)),delta:!l.absolute};
        }
      }
      return job;
    }
    function inkRequest(jobs,outside){
      const ids=new Set(),lines=jobs.map(({n,targets,text})=>{
        const refs=targets.map(t=>{ids.add(t.id);return t.id+(t.part?' / '+t.part:'');});
        return n+'. ['+refs.join('、')+'] '+text;
      });
      const text='按编号分别修改圈选的积木，只处理下列对象。\n'+lines.join('\n');
      if(text.length>4000)return toast('内容过长，请拆分批注');
      resetScope([...ids]);
      if(outside)return show(true,true,text);
      assistant({resume:true,entry:true,focus:[...ids],draft:text,ink:true}).catch(e=>toast(e.message));
    }
    // A plan can enter the hand tools only if every operation has an exact local control.
    function previewNativeTools(changes,report){
      if(!editMode||session||asking||!changes.length)return false;
      const page=activeSchema(),jobs=[];
      const regions={whole:'整块',title:'标题',head:'表头',base:'参考行',rows:'数据区',sum:'汇总',foot:'分页',actions:'操作区',tools:'工具区'};
      for(const op of changes){
        const b=page.blocks.find(b=>b.id===op.id);
        if(!b||b.visible===false||b.config.designLock==='on'||op.page&&op.page!==page.id)return false;
        const node=$('#canvasGrid .c-block[data-block-id="'+CSS.escape(b.id)+'"]');
        if(!node?.offsetWidth)return false;
        const target={id:b.id,on:true};
        let pick,label;
        if(op.op==='set_property'&&op.property==='partStyle'){
          if(!op.value||typeof op.value!=='object'||Object.values(op.value).includes('inherit'))return false;
          const part=refineParts(b).find(p=>p.part===op.part);
          if(!part||!node.querySelector('[data-refine="'+CSS.escape(op.part)+'"]'))return false;
          jobs.push({n:jobs.length+1,text:part.label,targets:[target],blocks:[b],ai:true,
            parts:[part.part],pick:{tool:'partStyle',value:checkedStyle(op.value)},enabled:true});
          continue;
        }
        if(op.op==='set_color'&&regions[op.region]&&['bg','text'].includes(op.channel)&&/^#[a-f\d]{6}$/i.test(op.color)){
          pick={tool:'color',region:op.region,channel:op.channel,value:op.color};
          label=regions[op.region]+(op.channel==='bg'?'背景色':'文字颜色');
        }else{
          const tool=op.op==='set_density'?'density':op.op==='set_property'&&op.part==='self'?op.property:'';
          if(!['density','inset','spaceLeft','spaceRight','spaceTop','spaceBottom','corner','fontPx','contentAlign'].includes(tool)||
              tool==='density'&&!node.querySelector('.fg-table')||!blockProperties[tool]?.appearance)return false;
          pick={tool,value:op.op==='set_density'?op.density:op.value};label=blockProperties[tool].label;
        }
        jobs.push({n:jobs.length+1,text:label,targets:[target],blocks:[b],ai:true,pick,enabled:true});
      }
      inkAdjust(jobs,false,page,[],report.corrections);
      return true;
    }
    function inkAdjust(jobs,outside,page,notes,corrections=[]){
      const revision=stamp(),card=id=>$('#canvasGrid .c-block[data-block-id="'+CSS.escape(id)+'"]');
      const valid=()=>editMode&&!running()&&!session&&!asking&&role==='admin'&&page===activeSchema()&&revision===stamp();
      const missed=()=>jobs.filter(j=>!j.pick);
      const first=jobs[0],provider=outside?'workbuddy':aiDefaults().provider;
      if(missed().length===jobs.length&&provider==='workbuddy')return inkRequest(jobs,outside);
      const stale='目标或页面已变化，请重新圈选。';
      const props=new Map();
      const rowFor=(b,k,part='self')=>{
        if(!props.has(b))props.set(b,propertyRows(page,b,true));
        return props.get(b).find(r=>r.property===k&&r.part===part);
      };
      function checkTargets(list){
        if(!valid())throw Error(stale);
        for(const j of list)for(const t of j.targets){
          const node=card(t.id),b=page.blocks.find(b=>b.id===t.id);
          if(!node?.offsetWidth||!b||b.config.designLock==='on'||b.visible===false)throw Error(stale);
          if(j.pick?.tool==='partStyle'&&(!j.parts?.length||j.parts.some(key=>
            !rowFor(b,'partStyle',key)||!node.querySelector('[data-refine="'+CSS.escape(key)+'"]'))))throw Error(stale);
          if(t.columns){
            const visible=[...node.querySelectorAll('.fg-table thead th[data-paint-col]')].map(th=>th.dataset.paintCol);
            if(t.source!==b.config.dataSourceId||JSON.stringify(t.columnOrder)!==JSON.stringify(visible)||
               t.columns.some(k=>!rowFor(b,'fieldAlign',k)))throw Error('列已变化或不支持调整，请重新圈选字段。');
          }
        }
      }
      checkTargets(jobs);
      let busy=false,applied=null,leave=null,painted=false,original=false;
      async function commit(ops,list,view){
        checkTargets(list);
        const next=structuredClone(page);
        for(const op of ops)editCanvas(next,op);
        await validateDesignBatch(ops,[...new Set(ops.map(c=>c.id))]);
        if(!desk.open||!view.isConnected)return;
        checkTargets(list);
        verifyDesign(ops,next);
        directTools.applyReviewed(next);
        applied=list.map(j=>j.note);
        desk.close();
      }
      if(notes.length===1&&first.targets.length===1&&first.pick?.keys){
        const {keys,value,delta}=first.pick;
        const error=spacingPanel(first.targets[0].id,{keys,amount:value,absolute:!delta,valid,commit:ops=>commit(ops,jobs,$('#gapTune'))});
        if(error)toast(error);
        return;
      }
      const reset=[];
      const restore=()=>{
        while(reset.length)reset.pop()();
        if(painted){paintTool.preview();painted=false;}
      };
      panel(notes.length?'批注微调':'AI 微调','本机工具 · 确认后才保存',
        '<div id="gapSettings"><div id="gapTune"><div id="inkTune"></div></div><small id="rulerHint" role="status"></small><small id="inkVisual" role="status"></small></div>',
        '确认调整',apply);
      const root=$('#inkTune'),applyBtn=$('#wsApply'),hint=$('#rulerHint');
      const compare=act('看原样',()=>update(!original));
      compare.id='inkCompare';$('#wsTitle').append(compare);
      const visual=$('#inkVisual');
      const inspect=act('三屏对比',()=>{
        checkTargets(jobs);
        const next=structuredClone(page);
        const ops=operations();
        for(const op of ops)editCanvas(next,op);
        const fine=ops.length===1&&ops[0].property==='partStyle'?{...ops[0],label:titleFor(jobs.find(j=>j.enabled))}:null;
        layoutReview([{id:page.id,before:page,page:next,fine,targets:ops}],null,[]);
      },'btn xs');
      inspect.id='inkInspect';visual.after(inspect);
      let timer,tick=0;
      function verify(ops){
        if(!ops.length||busy||!pageVersions.has(page.id))return;
        inspect.hidden=false;
        const n=tick,active=()=>n===tick&&desk.open&&root.isConnected&&valid();
        visual.textContent='正在核对电脑、平板和手机…';
        delete visual.dataset.warn;
        timer=setTimeout(async()=>{
          if(!active())return;
          try{
            const scope={page:page.id,selection:[...new Set(ops.map(c=>c.id))]};
            const report=await development.preflight(scope,ops,active,()=>{},[],true);
            if(!active())return;
            const errors=[...new Set(report.issues.map(r=>development.labels[r.code]))];
            if(errors.length)visual.dataset.warn='';
            visual.textContent=[errors.join('、')||'三屏已检查',development.visualStatus(report)].filter(Boolean).join(' · ');
          }catch{if(active())visual.textContent='预览未就绪，请手动核对。';}
        },360);
      }
      const scroll=$('#canvasScroll'),origin=scroll.scrollTop;
      const fit=()=>{
        const t=first.targets[0],el=card(t.id);
        if(!el)return;
        const focus=t.columns?el.querySelector((t.key==='head'?'th':'tbody td')+'[data-paint-col="'+CSS.escape(t.columns[0])+'"]'):null;
        const target=focus||el,view=scroll.getBoundingClientRect(),r=target.getBoundingClientRect();
        if(r.top<view.top||r.top>view.bottom-24)scroll.scrollTop+=(r.top-view.top-30)/(view.width/scroll.offsetWidth||1);
        const c=target.getBoundingClientRect();
        const top=c.top+Math.min(c.height/2,50)<innerHeight/2;
        const right=c.left+c.width/2>innerWidth*.6;
        desk.dataset.inkSide=innerWidth<720?(top?'bottom':'top'):right?'left':'right';
      };
      fit();window.addEventListener('resize',fit);
      desk.addEventListener('close',async()=>{
        clearTimeout(timer);tick++;
        restore();delete desk.dataset.inkSide;window.removeEventListener('resize',fit);
        scroll.scrollTop=origin;
        if(applied){
          const edit=changeNumber;
          if(!await flushCanvas()||!editMode||activeSchema()!==page||edit!==changeNumber)return;
          if(!notes.length)return;
          const keep=notes.filter(n=>!applied.includes(n));
          inkDrafts.set(page,{notes:keep,version:pageVersions.get(page.id)});
          if(keep.length&&!desk.open&&!session&&!$('#cdSelectLayer'))annotate();
        }else if(leave&&valid())leave();
      },{once:true});
      const exit=fn=>{leave=fn;desk.close();};
      const current=(b,k,j)=>{
        if(k==='fieldWidth'){
          const key=j.targets[0].columns[0];
          const col=card(b.id).querySelector('th[data-paint-col="'+CSS.escape(key)+'"]');
          return col?.offsetWidth||rowFor(b,k,key).value;
        }
        if(k==='inset')return Math.round(parseFloat(getComputedStyle(card(b.id).querySelector('.block-body')).paddingLeft));
        return rowFor(b,k)?.value;
      };
      const clamp=(k,v)=>{
        const [lo,hi]=blockProperties[k].integer;
        return Math.min(hi,Math.max(lo,v));
      };
      const alignment=j=>['fieldAlign','fieldShift'].includes(j.pick.tool);
      function configure(j){
        const {tool,value,keys,delta}=j.pick;
        j.values={};
        if(alignment(j)){
          j.align=tool==='fieldAlign'?value:'keep';
          j.shift=tool==='fieldShift'?clamp('fieldShift',value):0;
          j.shiftEdited=tool==='fieldShift';
        }else if(tool==='partStyle')j.values={...checkedStyle(value)};
        else if(tool==='color')j.color=value;
        else if(!['style','discuss'].includes(tool)){
          for(const k of keys||[tool]){
            const original=current(j.blocks[0],k,j);
            j.values[k]=blockProperties[k].integer?clamp(k,value+(delta?original:0)):value;
          }
        }
      }
      const titleFor=j=>j.targets.map((t,i)=>{
        const b=j.blocks[i],names=t.columns?.map(k=>rowFor(b,'fieldAlign',k)?.label).join('、');
        if(j.pick?.tool==='partStyle')return b.title+' · '+j.parts.map(k=>rowFor(b,'partStyle',k)?.label).join('、');
        if(j.pick?.tool==='density')return b.title+' · 整张表';
        if(['contentAlign','fontPx'].includes(j.pick?.tool))return b.title+' · 整块文字';
        return b.title+(names?' · '+names:t.label?' · '+t.label:'');
      }).join('、');
      const fields=j=>j.zone==='both'?['header','field']:[j.zone];
      function operations(){
        const changes=new Map(),originals=new Map();
        for(const j of jobs){
          if(!j.enabled||!j.pick||['discuss','style'].includes(j.pick.tool))continue;
          for(const b of j.blocks){
            const put=(property,value,part='self')=>{
              const row=rowFor(b,property,part);
              if(!row||row.locked)throw Error('目标已锁定或属性不可用。');
              const id=JSON.stringify([b.id,property,part]),prev=changes.get(id);
              if(property==='partStyle'){
                const patch={...prev?.value};
                for(const [k,v] of Object.entries(value)){
                  if(Object.hasOwn(patch,k)&&patch[k]!==v)throw Error('同一部位的'+refineFields[k].label+'有不同建议，请保留一条。');
                  if(row.value[k]!==v)patch[k]=v;
                }
                if(!Object.keys(patch).length)return;
                changes.set(id,{op:'set_property',id:b.id,part,property,value:patch});return;
              }
              if(prev&&prev.value!==value)throw Error('同一位置有不同建议，请取消一条或统一数值。');
              originals.set(id,['inset','fieldWidth'].includes(property)?current(b,property,j):row.value);
              changes.set(id,{op:'set_property',id:b.id,part,property,value});
            };
            if(j.pick.tool==='partStyle'){
              for(const key of j.parts)put('partStyle',j.values,key);
            }else if(j.pick.tool==='color'){
              const {region,channel}=j.pick,id=JSON.stringify([b.id,region,channel]);
              if(changes.has(id)&&changes.get(id).color!==j.color)throw Error('颜色建议冲突，请保留一条。');
              if(b.paint?.[region]?.[channel]!==j.color+'ff')
                changes.set(id,{op:'set_color',id:b.id,region,channel,color:j.color});
            }else if(j.pick.tool==='fieldWidth'){
              const key=j.targets[0].columns[0];
              put('fieldWidth',j.values.fieldWidth,key);
            }else if(alignment(j)){
              for(const key of j.targets[0].columns)for(const zone of fields(j)){
                if(j.align!=='keep')put(zone+'Align',j.align,key);
                if(j.shiftEdited)put(zone+'Shift',clamp('fieldShift',(b.config[zone+'Shift']?.[key]||0)+j.shift),key);
              }
            }else{
              for(const [k,v] of Object.entries(j.values)){
                if(k==='span'&&(innerWidth<=1040||card(b.id).parentElement!==$('#canvasGrid')))
                  throw Error('请在宽屏下调整独立积木的宽度。');
                const relative=j.pick.delta&&b!==j.blocks[0];
                put(k,relative?clamp(k,current(b,k)+v-current(j.blocks[0],k)):v);
              }
            }
          }
        }
        const ops=[...changes].filter(([id,c])=>c.op==='set_color'||c.value!==originals.get(id)).map(([,c])=>c);
        if(ops.length>20)throw Error('超过 20 项修改，请分批或只调本条。');
        return ops;
      }
      // Preview only the tool's presentation. Never load a second page, connector or code block.
      function preview(ops){
        const paints=[],cells=new Map();
        const set=(el,attr,value)=>{
          const old=el.getAttribute(attr);
          reset.push(()=>old==null?el.removeAttribute(attr):el.setAttribute(attr,old));
          if(value!==undefined)el.setAttribute(attr,value);
        };
        for(const op of ops){
          const {id,part,property:k,value:v}=op,el=card(id);
          if(op.op==='set_color'){
            const owner=page.blocks.find(b=>b.id===id);
            let p=paints.find(p=>p.owner===owner&&p.key===op.region);
            if(!p){p={owner,key:op.region,after:{...owner.paint?.[op.region]}};paints.push(p);}
            p.after[op.channel]=op.color+'ff';
          }else if(k==='partStyle'){
            for(const item of el.querySelectorAll('[data-refine="'+CSS.escape(part)+'"]')){
              set(item,'style');set(item,'data-ink-focus','');
              if(item.matches('.cd-metric-number'))set(item.parentElement,'style');
              for(const node of item.querySelectorAll('.fg-sort-btn,.fg-sort-btn span,button,input,select,textarea'))set(node,'style');
              const cfg=page.blocks.find(b=>b.id===id).config;
              renderRefinedElement(item,{...partAppearance(cfg,part),...v});
            }
          }else if(fieldPlacementKeys.includes(k)||k==='fieldWidth'){
            if(!cells.has(id))cells.set(id,{});
            const cfg=cells.get(id);
            (cfg[k]??=Object.create(null))[part]=v;
          }else if(inkGaps[k]){
            set(el,'style');el.style.setProperty(inkGaps[k],k==='span'?'span '+v:v+'px');
            if(k==='inset')set(el,'data-custom-inset','');
          }else if(k==='density'){
            const grid=el.querySelector('.fg-table');
            set(grid,'data-density',v==='inherit'?'standard':v);
            set(grid,'data-local-density');
            grid.toggleAttribute('data-local-density',v!=='inherit');
          }else if(k==='stageHeight'){
            const stage=el.querySelector('.fg-stage');set(stage,'style');stage.style.height=v+'px';
          }else if(k==='fontPx'||k==='contentAlign'){
            for(const item of el.querySelectorAll('[data-dpart],[data-design-control] :is(input,button,select)')){
              set(item,'style');
              if(k==='fontPx')item.style.fontSize=v?Math.max(10,v)+'px':'';
              else item.style.textAlign=v==='inherit'?'':v;
            }
          }
        }
        for(const [id,cfg] of cells)if(cfg.fieldWidth){
          const grid=card(id).querySelector('.fg-table');
          reset.push(()=>gridFieldWidths(grid));gridFieldWidths(grid,cfg.fieldWidth);
        }
        for(const [id,cfg] of cells)for(const el of card(id).querySelectorAll('.fg-table [data-paint-col]')){
          const key=el.dataset.paintCol;
          if(el.matches('tfoot td,tr[data-role=reference] td'))continue;
          const zone=el.tagName==='TH'?'header':'field';
          if(!cfg.fieldWidth?.[key]&&cfg[zone+'Align']?.[key]==null&&cfg[zone+'Shift']?.[key]==null)continue;
          set(el,'data-ink-focus','');set(el,'style');
          if(cfg[zone+'Align']?.[key]==='inherit'){
            const b=page.blocks.find(b=>b.id===id);
            el.style.textAlign=zone==='header'?'':tableFields(b).find(c=>c.key===key)?.align||'left';
          }
          if(cfg[zone+'Shift']?.[key]===0)el.style.paddingLeft=el.style.paddingRight='';
          fieldPlacement(el,cfg,key);
        }
        if(paints.length){painted=true;paintTool.preview(paints);}
      }
      function update(showOriginal=false){
        clearTimeout(timer);tick++;visual.textContent='';inspect.hidden=true;
        restore();applyBtn.disabled=true;
        $('#wsError').textContent='';
        original=showOriginal;
        compare.textContent=original?'看调整':'看原样';
        compare.setAttribute('aria-pressed',String(original));
        compare.disabled=true;
        const run=$('#inkClassify');
        if(run)run.disabled=busy||!missed().some(j=>j.enabled);
        applyBtn.hidden=!jobs.some(j=>j.pick&&!['style','discuss'].includes(j.pick.tool));
        try{
          checkTargets(jobs);
          if([...root.querySelectorAll('input[type=number]:enabled')].some(el=>!el.validity.valid))throw Error('请在标明的范围内输入整数。');
          const ops=operations();
          if(!original){preview(ops);verify(ops);}
          compare.disabled=busy||!ops.length;
          applyBtn.disabled=original||compare.disabled;
          hint.textContent=original?'正在看原样，切回调整后可确认。':ops.length?'正在预览 '+ops.length+' 项调整，取消可恢复原样。':missed().length?'未识别的意见可交给 AI 判断。':'与原值相同或未选中调整。';
        }catch(e){restore();hint.textContent=e.message;}
      }
      async function apply(){
        if(busy||original||!root.isConnected||!desk.open)return;
        restore();checkTargets(jobs);
        const ops=operations();if(!ops.length)return;
        const selected=jobs.filter(j=>j.enabled&&j.pick&&!['style','discuss'].includes(j.pick.tool));
        busy=true;root.inert=true;compare.disabled=true;
        try{await commit(ops,selected,root);}
        finally{
          busy=false;root.inert=false;
          if(root.isConnected&&desk.open)update();
        }
      }
      function select(host,label,items,value,fn){
        const control=document.createElement('select');
        control.setAttribute('aria-label',label);
        for(const [id,name] of Object.entries(items))control.add(new Option(name,id));
        control.value=value;control.onchange=()=>{fn(control.value);update();};host.append(control);
      }
      function slider(host,key,label,v,fn,spec=blockProperties[key]){
        const [lo,hi]=spec.integer;
        const line=document.createElement('div');line.className='tune-control';
        line.innerHTML='<span></span><input type="number" required><span></span><input type="range">';
        line.firstChild.textContent=label;line.children[2].textContent=key==='span'?'列':key==='leading'?'%':'px';
        const [num,range]=line.querySelectorAll('input');
        for(const el of [num,range]){
          el.min=lo;el.max=hi;el.value=v;el.title=lo+' 至 '+hi;el.setAttribute('aria-label',label);
          el.oninput=()=>{
            if(el.validity.valid){
              (el===range?num:range).value=el.value;
              fn(el.valueAsNumber);
            }
            update();
          };
        }
        host.append(line);
      }
      function row(j){
        const box=document.createElement('section'),top=document.createElement('label');
        box.dataset.note=j.n;
        const check=document.createElement('input');check.type='checkbox';check.checked=j.enabled;
        const tools=document.createElement('fieldset');
        const enable=()=>{tools.disabled=!j.enabled;box.classList.toggle('muted',!j.enabled);};
        check.onchange=()=>{j.enabled=check.checked;enable();update();};
        const desc=document.createElement('small');
        desc.textContent=titleFor(j)+(j.ai?' · AI 建议':'');
        if(notes.length&&j.ai&&j.pick.tool!=='discuss'){
          const change=act('换工具',()=>{
            restore();j.ai=false;j.pick=null;j.values=null;j.manualShift=false;draw();
          });
          change.disabled=!j.enabled;desc.append(' ',change);check.addEventListener('change',()=>change.disabled=!j.enabled);
        }
        if(jobs.length>1)top.append(check);
        top.append(j.n+' · '+j.text);
        box.append(top,desc,tools);enable();root.append(box);
        if(!j.pick||j.pick.tool==='discuss'){
          const opts={'':j.pick?'需要进一步说明':'手动选择工具'};
          for(const key of j.tools)if(key!=='style')opts[key]=({fieldShift:'水平微移',fieldAlign:'文字对齐'})[key]||blockProperties[key].label;
          select(tools,'选择调整工具',opts,'',k=>{
            if(!k)return;
            restore();j.pick={tool:k,value:k==='partStyle'?{size:14}:k==='fieldShift'?0:k==='fieldAlign'?'left':current(j.blocks[0],k,j)};
            j.ai=false;configure(j);draw();
          });
          if(j.pick)tools.append(act('继续对话',()=>exit(()=>inkRequest([j],outside))));
        }else if(j.pick.tool==='style'){
          const css=j.selector+' { '+Object.entries(j.pick.value).map(([k,v])=>k+': '+v+';').join(' ')+' }';
          const draft=document.createElement('code');draft.textContent=css;
          tools.append(draft,act('查看样式代码草稿',()=>{
            checkTargets([j]);exit(()=>openBlockCodeEditor(j.targets[0].id,css));
          }));
        }else if(j.pick.tool==='partStyle'){
          for(const [key,value] of Object.entries(j.values)){
            const spec=refineFields[key],label=spec.label;
            if(spec.integer)slider(tools,key,label,value,v=>j.values[key]=v,spec);
            else if(spec.hex){
              const line=document.createElement('label'),color=document.createElement('input');
              color.type='color';color.value=value;color.setAttribute('aria-label',label);
              color.oninput=()=>{j.values[key]=color.value;update();};line.append(label,color);tools.append(line);
            }else select(tools,label,Object.fromEntries(spec.choices.map(v=>[v,refineLabels[v]||v])),value,
              v=>j.values[key]=key==='weight'?Number(v):v);
          }
        }else if(alignment(j)){
          const line=document.createElement('div');line.className='ink-line';
          select(line,'调整位置',{header:'表头',field:'列内容',both:'整列'},j.zone,v=>j.zone=v);
          select(line,'文字对齐',{keep:'保留对齐',...fieldAlignLabels},j.align,v=>{
            j.align=v;
            if(j.pick.tool==='fieldShift'&&!j.manualShift){
              j.shift=v==='keep'?clamp('fieldShift',j.pick.value):0;
              for(const input of tools.querySelectorAll('input'))input.value=j.shift;
            }
          });
          tools.append(line);
          slider(tools,'fieldShift','左右微移',j.shift,v=>{j.shift=v;j.shiftEdited=true;j.manualShift=true;});
          const limit=document.createElement('small');limit.textContent='向左为负，向右为正，累计最多 8 px。';tools.append(limit);
        }else if(j.pick.tool==='color'){
          const line=document.createElement('label'),color=document.createElement('input');
          color.type='color';color.value=j.color;color.oninput=()=>{j.color=color.value;update();};
          line.append(j.pick.channel==='bg'?'背景色':'文字颜色',color);tools.append(line);
        }else for(const [key,value] of Object.entries(j.values)){
          const spec=blockProperties[key];
          if(spec.integer)slider(tools,key,spec.label.replace(/（.*$/,''),value,v=>j.values[key]=v);
          else select(tools,spec.label,key==='density'?densityNamesLocal:fieldAlignLabels,value,v=>j.values[key]=v);
        }
      }
      async function classify(){
        if(!desk.open||!root.isConnected||busy)return;
        const pending=missed().filter(j=>j.enabled);
        if(!pending.length)return;
        checkTargets(pending);
        if(provider==='workbuddy')return exit(()=>inkRequest(pending,outside));
        if(!provider)return exit(()=>aiSetup('cli',()=>inkAdjust(jobs,outside,page,notes)));
        busy=true;applyBtn.disabled=true;compare.disabled=true;root.inert=true;
        $('#wsError').textContent='';hint.textContent='正在选择工具…';
        try{
          const items=pending.map(({n,text,area,tools})=>({n,text,area,tools}));
          const result=await projectRequest('agent/ink-tools',{items,provider,cliModel:aiCLIModel(provider),confirmed:true});
          if(!desk.open||!root.isConnected)return;
          checkTargets(pending);restore();
          for(const j of pending){
            j.pick=result.picks.find(p=>p.n===j.n);j.ai=true;configure(j);
          }
          draw();
        }finally{
          busy=false;root.inert=false;
          if(root.isConnected&&desk.open)update();
        }
      }
      function draw(){
        restore();root.replaceChildren();
        $('#wsDesc').textContent=jobs.some(j=>j.ai)?'AI 建议 · 确认后才保存':'本机工具 · 确认后才保存';
        for(const j of jobs)row(j);
        if(corrections.length){
          const note=document.createElement('small');
          note.textContent='本机纠偏建议 · '+corrections.join('、');
          root.append(note);
        }
        if(missed().length){
          const note=document.createElement('small');
          note.textContent=provider==='workbuddy'?'仅转交未匹配的意见，另行授权。':!provider?'先连接 AI，不自动发送。':
            '发送编辑规则、未匹配的意见和可用工具至 '+(provider==='cli'?'本机 CLI（可能联网）':(backendState.aiConfig.model||'模型 API'))+'。';
          const run=act(provider==='workbuddy'?'转给外部 Agent':provider?'AI 选工具':'连接 AI',classify,'btn small');
          run.id='inkClassify';root.append(note,run);
        }
        update();
      }
      jobs.filter(j=>j.pick&&!j.values).forEach(configure);
      draw();
    }

    function annotate(){
      const page=activeSchema(),scroll=$('#canvasScroll'),grid=$('#canvasGrid');
      const draft=inkDrafts.get(page),version=pageVersions.get(page.id);
      const notes=draft&&draft.version===version?draft.notes:[];
      inkDrafts.set(page,{version,notes});
      const layer=document.createElement('div'),bar=document.createElement('div'),card=document.createElement('section');
      layer.id='cdSelectLayer';layer.className='cd-ink';
      layer.innerHTML='<div><svg aria-hidden="true"><g></g><path class="drawing"/></svg></div>';
      bar.id='cdSelectBar';bar.className='ws-line cd-ink-bar';bar.dataset.cdSurface='floating';
      card.id='cdInkNote';card.hidden=true;card.dataset.cdSurface='floating';
      card.innerHTML=`<header><b></b><div></div><button type="button" aria-label="删除这条批注" title="删除这条批注">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 6h16M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6m4-6v6"/></svg></button></header>
        <textarea aria-label="修改意见" rows="3" maxlength="320" placeholder="希望这里怎么改？"></textarea>
        <footer><small>仅本次编辑可见</small></footer>`;
      const status=document.createElement('span'),field=card.querySelector('textarea'),chips=card.querySelector('header div');
      status.setAttribute('role','status');
      const next=act('下一处',()=>{
        edit(notes[(notes.indexOf(selected)+1)%notes.length]);reveal();
      },'btn small');
      const undo=act('撤销',()=>remove(notes.at(-1)),'btn small');
      const send=act('智能调整',()=>handoff(false),'btn small primary'),external=act('外部 Agent',()=>handoff(true),'btn small');
      const single=act('只调本条',()=>handoff(false,selected),'btn small');
      const hide=act('收起',close,'btn small');
      const more=act('继续圈选',()=>{edit(null);layer.focus({preventScroll:true});},'btn small primary');
      card.querySelector('footer').append(single,more);
      const title=document.createElement('b');title.textContent='画笔批注';
      bar.append(title,status,next,undo,external,send,hide);
      const svg=layer.querySelector('svg'),live=svg.querySelector('path'),group=svg.querySelector('g');
      const cards=()=>[...grid.querySelectorAll('.c-block[data-block-id]')].filter(el=>
        el.offsetWidth&&el.offsetHeight&&!el.hasAttribute('data-design-hidden'));
      const schema=id=>page.blocks.find(b=>b.id===id);
      const anchor=(el,key)=>key==='head'?el.querySelector('.fg-table thead'):
        key?el.querySelector('[data-dpart="'+CSS.escape(key)+'"]'):el;
      const valid=()=>editMode&&!running()&&role==='admin'&&activeSchema()===page&&pageVersions.get(page.id)===version;
      const ready=n=>n.text.trim()&&n.targets.some(t=>t.on);
      let selected=null,stroke=null,frame=0;
      function refresh(hint){
        const count=notes.filter(ready).length;
        status.textContent=hint||(notes.length?count+' / '+notes.length+' 条意见':'圈出一处，写下修改意见');
        send.disabled=external.disabled=!count||count!==notes.length;
        next.hidden=notes.length<2;undo.hidden=!notes.length;
        single.hidden=notes.length<2;
        single.disabled=more.disabled=!!selected&&!ready(selected);
      }
      function close(){
        cancelAnimationFrame(frame);resize.disconnect();
        scroll.removeEventListener('scroll',schedule);window.removeEventListener('resize',reveal);
        window.removeEventListener('keydown',key,true);
        layer.remove();bar.remove();card.remove();
        $('#designRail [data-tool=ink]')?.focus({preventScroll:true});
      }
      function handoff(outside,one=null){
        if(!valid()){close();return toast('画布已变化，请重新圈选。');}
        const run=one?[one]:notes;
        if(!run.length||!run.every(ready))return;
        if(run.some(n=>n.targets.some(t=>t.on&&(!schema(t.id)||schema(t.id).visible===false||schema(t.id).config.designLock==='on'))))
          return refresh('目标不可用，请重新圈选');
        const jobs=run.map(n=>inkJob(n,notes.indexOf(n)+1,page));
        close();inkAdjust(jobs,outside,page,notes);
      }
      function remove(n){
        if(!n)return;
        notes.splice(notes.indexOf(n),1);edit(null);layer.focus({preventScroll:true});
      }
      function edit(n){
        selected=n;card.hidden=!n;
        if(n){
          card.querySelector('header b').textContent=notes.indexOf(n)+1;
          chips.replaceChildren();
          for(const t of n.targets){
            const b=schema(t.id),label=(b.title||b.type)+(t.label?' · '+t.label:'');
            const chip=act(label,()=>{
              if(n.targets.length===1)return;
              t.on=!t.on;chip.setAttribute('aria-pressed',String(t.on));refresh();
            },'ink-target');
            chip.title=n.targets.length>1?'点选要修改的积木 · '+label:label;
            chip.setAttribute('aria-pressed',String(t.on));chips.append(chip);
          }
          field.value=n.text;
        }
        refresh();draw();
        if(n)field.focus({preventScroll:true});
      }
      field.oninput=()=>{if(selected){selected.text=field.value;refresh();}};
      card.querySelector('header button').onclick=()=>remove(selected);
      function key(e){
        if(e.isComposing||e.keyCode===229)return;
        if(e.key==='Escape'){
          e.preventDefault();e.stopImmediatePropagation();
          if(stroke)return cancel();
          if(selected){if(ready(selected))more.click();else if(!selected.text.trim())remove(selected);else close();}
          else close();
        }else if(e.key==='Enter'&&e.target===field&&!e.shiftKey){
          e.preventDefault();more.click();
        }else if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'&&e.target!==field){
          e.preventDefault();undo.click();
        }else if(e.key==='Tab'){
          const controls=[...document.querySelectorAll('#cdSelectBar button,#cdInkNote :is(button,textarea),.cd-ink button')].filter(b=>b.offsetWidth&&!b.disabled);
          const i=controls.indexOf(e.target);
          e.preventDefault();controls[(i+(e.shiftKey?-1:1)+controls.length)%controls.length]?.focus({preventScroll:true});
        }
        e.stopImmediatePropagation();
      }
      const path=points=>'M'+points.map(p=>p.join(' ')).join(' L');
      function bounds(rects){
        const x=Math.min(...rects.map(r=>r.left)),y=Math.min(...rects.map(r=>r.top));
        return {x,y,w:Math.max(...rects.map(r=>r.right))-x,h:Math.max(...rects.map(r=>r.bottom))-y};
      }
      function draw(){
        if(!valid()){close();return toast('画布已变化，请重新圈选。');}
        const view=scroll.getBoundingClientRect(),nodes=cards(),w=innerWidth,h=innerHeight;
        layer.firstElementChild.style.clipPath='inset('+[view.top,w-view.right,h-view.bottom,view.left].map(v=>Math.max(0,v)+'px').join(' ')+')';
        group.replaceChildren();layer.querySelectorAll('button').forEach(b=>b.remove());
        notes.forEach((n,i)=>{
          const anchors=n.targets.map(t=>nodes.find(el=>el.dataset.blockId===t.id)).filter(Boolean);
          if(anchors.length!==n.targets.length)return;
          const base=bounds(anchors.map((el,k)=>(anchor(el,n.targets[k].key)||el).getBoundingClientRect()));
          const points=n.points.map(([u,v])=>[base.x+base.w*u,base.y+base.h*v]);
          const d=document.createElementNS(svg.namespaceURI,'path');
          d.setAttribute('d',path(points));d.classList.toggle('active',n===selected);group.append(d);
          const pos=bounds(points.map(([x,y])=>({left:x,right:x,top:y,bottom:y})));
          const pin=act(String(i+1),()=>edit(n),'ink-pin');
          pin.setAttribute('aria-label','编辑批注 '+(i+1));pin.title=n.text||'填写修改意见';
          pin.style.left=Math.min(view.right-15,pos.x+pos.w*.86)+'px';
          const topEdge=pos.y+pos.h*.12;
          pin.style.top=(pos.y+pos.h>view.top&&pos.y<view.bottom?Math.max(view.top+14,Math.min(view.bottom-14,topEdge)):topEdge)+'px';
          layer.firstElementChild.append(pin);
          if(n!==selected)return;
          const cw=card.offsetWidth,ch=card.offsetHeight;
          const left=pos.x+pos.w+20+cw<w?pos.x+pos.w+20:pos.x>cw+20?pos.x-cw-20:pos.x;
          const top=left===pos.x?(pos.y+pos.h+ch+22<h?pos.y+pos.h+12:pos.y-ch-12):pos.y-4;
          card.style.left=Math.max(10,Math.min(w-cw-10,left))+'px';
          card.style.top=Math.max(bar.getBoundingClientRect().bottom+8,Math.min(h-ch-10,top))+'px';
        });
      }
      function schedule(){
        if(!frame)frame=requestAnimationFrame(()=>{frame=0;draw();});
      }
      function reveal(){
        if(selected){
          const t=selected.targets[0],el=cards().find(c=>c.dataset.blockId===t.id);
          if(el)(anchor(el,t.key)||el).scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
        }
        schedule();
      }
      const resize=new ResizeObserver(schedule);
      function cancel(){
        stroke=null;live.removeAttribute('d');
      }
      function point(e){
        const v=scroll.getBoundingClientRect();
        return [Math.round(Math.max(v.left,Math.min(v.right,e.clientX))),Math.round(Math.max(v.top,Math.min(v.bottom,e.clientY)))];
      }
      layer.onpointerdown=e=>{
        if(!e.isPrimary||e.button!==0||e.target.closest('button'))return;
        const view=scroll.getBoundingClientRect();
        if(e.clientX<view.left||e.clientX>view.right||e.clientY<view.top||e.clientY>view.bottom)return;
        if(selected&&!ready(selected))return refresh('请先填写意见并选中目标');
        if(notes.length>=8)return refresh('一次最多 8 条意见');
        e.preventDefault();layer.setPointerCapture(e.pointerId);edit(null);
        stroke={id:e.pointerId,points:[point(e)]};
      };
      layer.onpointermove=e=>{
        if(!stroke||e.pointerId!==stroke.id)return;
        const ps=stroke.points,[x,y]=point(e),[a,b]=ps.at(-1);
        if(Math.hypot(x-a,y-b)<2)return;
        if(ps.length>=512)stroke.points=ps.filter((_,i)=>i%2===0);
        stroke.points.push([x,y]);live.setAttribute('d',path(stroke.points));
      };
      layer.onpointercancel=layer.onlostpointercapture=cancel;
      layer.onpointerup=e=>{
        if(!stroke||e.pointerId!==stroke.id)return;
        let ps=stroke.points;ps.push(point(e));cancel();
        const box=bounds(ps.map(([x,y])=>({left:x,right:x,top:y,bottom:y})));
        const x=box.x+box.w/2,y=box.y+box.h/2,tap=box.w+box.h<9;
        if(tap)ps=Array.from({length:33},(_,i)=>[x+15*Math.cos(i*Math.PI/16),y+15*Math.sin(i*Math.PI/16)]);
        // Sample inside the actual stroke, not its bounding box. Ignore incidental edge grazes.
        const ctx=document.createElement('canvas').getContext('2d'),shape=new Path2D(path(ps)),samples=[];
        for(let i=0;i<24&&!tap;i++)for(let j=0;j<24;j++){
          const u=box.x+(i+.5)*box.w/24,v=box.y+(j+.5)*box.h/24;
          if(ctx.isPointInPath(shape,u,v,'evenodd'))samples.push([u,v]);
        }
        const points=tap?[[x,y]]:samples.length>12?samples:ps;
        const hits=cards().map(el=>{
          const r=el.getBoundingClientRect(),b=schema(el.dataset.blockId);
          const count=points.filter(([u,v])=>u>=r.left&&u<=r.right&&v>=r.top&&v<=r.bottom).length;
          return {el,r,b,count};
        }).filter(t=>t.count&&t.b&&t.b.visible!==false&&t.b.config.designLock!=='on');
        const max=Math.max(...hits.map(t=>t.count));
        const picked=hits.filter(t=>t.count>=max*.12);
        if(!picked.length)return refresh('请圈选未锁定的积木');
        function fieldTarget(t,table,head){
          const cols=[...table.querySelectorAll('th[data-paint-col]')];
          const viewport=table.closest('.fg-shell').getBoundingClientRect();
          const pinRight=cols.findLast(th=>th.classList.contains('fg-pin-left'))?.getBoundingClientRect().right||viewport.left;
          const indices=cols.flatMap((th,k)=>{
            const c=th.getBoundingClientRect();
            const left=Math.max(c.left,th.classList.contains('fg-pin-left')?viewport.left:pinRight);
            const right=Math.min(c.right,viewport.right);
            if(right<=left)return [];
            return (tap?x>=left&&x<right:Math.min(box.x+box.w,right)-Math.max(box.x,left)>Math.min(right-left,box.w)*.45)?[k]:[];
          });
          if(!indices.length)return;
          t.columns=indices.map(i=>cols[i].dataset.paintCol);
          t.columnOrder=cols.map(c=>c.dataset.paintCol);
          t.source=schema(t.id).config.dataSourceId;
          const role=head?'表头':t.rowRole==='sum'?'汇总行':t.rowRole==='ref'?'参考行':'列内容';
          t.part=t.label=role+(indices.length===cols.length?'':'第 '+indices.map(i=>i+1).join('、')+' 列');
        }
        const targets=picked.map(({el,b,r:rect})=>{
          const t={id:b.id,on:true};
          if(picked.length===1){
            for(const child of el.querySelectorAll('[data-dpart],.fg-table thead')){
              const r=child.getBoundingClientRect();
              if(!r.width||!r.height||box.h>r.height+52||y<r.top-4||y>r.bottom+4)continue;
              const overlap=Math.min(box.x+box.w,r.right)-Math.max(box.x,r.left);
              if((x<r.left||x>r.right)&&(tap||overlap<r.width*.6))continue;
              const key=child.dataset.dpart;
              if(!key||key==='title')t.part=t.label=key?'标题':'表头';
              else if(/^(?:item_[\w-]+|text\d+)$/.test(key)){
                t.label=key.startsWith('text')?'正文':b.type==='kpi-group'?'指标':'控件';
                t.part=t.label+' '+key;
              }
              if(!key){
                fieldTarget(t,child,true);
              }
              if(t.part)t.key=key||'head';
              break;
            }
            // Scrolled rows can share the same screen position as the sticky footer.
            const table=el.querySelector('.fg-table');
            if(!t.part&&b.type==='fin-grid'&&table?.tBodies[0]){
              const view=table.closest('.fg-shell').getBoundingClientRect();
              if(y>=view.top&&y<=view.bottom&&x>=view.left&&x<=view.right){
                for(const row of table.querySelectorAll('tfoot tr>td:first-child,tr[data-role=reference]>td:first-child')){
                  const r=row.getBoundingClientRect();
                  if(r.height&&y>=r.top&&y<=r.bottom&&(tap||box.h<r.height+22)){
                    t.rowRole=row.closest('tfoot')?'sum':'ref';break;
                  }
                }
                const body=table.tBodies[0].getBoundingClientRect();
                if(t.rowRole||y>=body.top&&y<=body.bottom&&box.y>=body.top-10&&box.h<view.height)
                  fieldTarget(t,table,false);
              }
            }
            if(!t.columns){
              const precise=[...el.querySelectorAll('[data-refine]:not(td,th)')].find(node=>{
                const r=node.getBoundingClientRect();
                return r.width&&r.height&&x>=r.left&&x<=r.right&&y>=r.top&&y<=r.bottom&&
                  (tap||box.w<=r.width+32&&box.h<=r.height+22);
              });
              if(precise){
                t.refine=precise.dataset.refine;
                if(!t.part)t.part=t.label='局部元素';
              }
            }
            if(!t.part&&box.w<rect.width*.65&&box.h<rect.height*.65){
              const u=(x-rect.left)/rect.width,v=(y-rect.top)/rect.height;
              const row=v<.33?0:v<.67?1:2,col=u<.33?0:u<.67?1:2;
              t.part=t.label=['左上','上方','右上','左侧','中间','右侧','左下','下方','右下'][row*3+col]+'区域';
            }
          }
          return t;
        });
        const base=bounds(picked.map(({el},i)=>anchor(el,targets[i].key).getBoundingClientRect()));
        const note={targets,text:'',points:ps.map(([u,v])=>[(u-base.x)/base.w,(v-base.y)/base.h])};
        notes.push(note);edit(note);
      };
      layer.onwheel=e=>{e.preventDefault();if(!stroke)scroll.scrollBy(e.deltaX,e.deltaY);};
      layer.tabIndex=-1;
      document.body.append(layer,bar,card);
      scroll.addEventListener('scroll',schedule);window.addEventListener('resize',reveal);
      resize.observe(grid);resize.observe(scroll);resize.observe(card);
      window.addEventListener('keydown',key,true);
      layer.focus({preventScroll:true});refresh();draw();
    }
    pickDesignScope=async(ids,ink=false)=>{
      if(session)return show();
      if(asking||running()||role!=='admin'||$('#cdSelectLayer'))return;
      if(ink){
        if(dirty&&!await flushCanvas())return;
        if(!editMode||previewing||session||asking||running()||role!=='admin'||$('#cdSelectLayer')||desk.open)return;
        paintTool.close();annotate();return;
      }
      resetScope(ids);
      pickBlocks(true);
    };
    function pickBlocks(direct=false){
      const id=curPageId,chosen=new Set(access.selection),scroll=$('#canvasScroll');
      const layer=document.createElement('div'),rect=document.createElement('div'),bar=document.createElement('div');
      layer.id='cdSelectLayer';rect.id='cdSelectRect';rect.hidden=true;
      bar.id='cdSelectBar';bar.className='ws-line';
      const info=document.createElement('b');
      function refresh(){
        info.textContent='点击或拖框选择 · 已选 '+chosen.size;
        for(const b of $$('#canvasGrid .c-block'))b.classList.toggle('cd-ai-selected',chosen.has(b.dataset.blockId));
      }
      function finish(commit,destination){
        if(commit&&!chosen.size)return toast('请至少选择一个积木。');
        document.removeEventListener('keydown',key,true);
        layer.remove();bar.remove();
        $$('.cd-ai-selected').forEach(b=>b.classList.remove('cd-ai-selected'));
        if(id!==curPageId||running()||role!=='admin')return;
        if(commit&&access.extra.length&&!confirm('框选积木会清除其他页选择，继续吗？'))commit=false;
        if(commit){access.selection=[...chosen];access.extra=[];}
        if(direct&&!commit)return;
        if(destination==='manual')return directTools.selectLayers([...chosen]);
        if(destination==='chat')return askAboutBlock([...chosen]);
        if(destination==='external')return show(true);
        assistant({resume:true}).catch(e=>toast(e.message));
      }
      const key=e=>{if(e.key==='Escape'){e.stopImmediatePropagation();finish(false);}};
      document.addEventListener('keydown',key,true);
      bar.append(info,act('取消',()=>finish(false),'btn small'));
      if(direct)bar.append(act('画笔批注',()=>{finish(false);pickDesignScope([],true);},'btn small'),act('手动编辑',()=>finish(true,'manual'),'btn small'),act('外部 Agent',()=>finish(true,'external'),'btn small'),
        act('问 AI',()=>finish(true,'chat'),'btn small primary'));
      else bar.append(act('确认范围',()=>finish(true),'btn small primary'));
      desk.close();paintTool.close();document.body.append(layer,bar);layer.append(rect);refresh();
      layer.onwheel=e=>{e.preventDefault();scroll.scrollBy(e.deltaX,e.deltaY);};
      layer.onpointercancel=()=>{layer.onpointermove=layer.onpointerup=null;rect.hidden=true;};
      layer.onpointerdown=e=>{
        if(!e.isPrimary||e.button!==0)return;
        const x=e.clientX,y=e.clientY;
        layer.setPointerCapture(e.pointerId);
        layer.onpointermove=v=>{
          rect.hidden=false;Object.assign(rect.style,{left:Math.min(x,v.clientX)+'px',top:Math.min(y,v.clientY)+'px',
            width:Math.abs(x-v.clientX)+'px',height:Math.abs(y-v.clientY)+'px'});
        };
        layer.onpointerup=v=>{
          layer.onpointermove=layer.onpointerup=null;rect.hidden=true;
          const view=scroll.getBoundingClientRect(),drag=Math.hypot(v.clientX-x,v.clientY-y)>5;
          for(const b of $$('#canvasGrid .c-block')){
            const r=b.getBoundingClientRect(),k=b.dataset.blockId;
            if(!r.width||!r.height)continue;
            if(Math.max(view.left,r.left,Math.min(x,v.clientX))<=Math.min(view.right,r.right,Math.max(x,v.clientX))&&
               Math.max(view.top,r.top,Math.min(y,v.clientY))<=Math.min(view.bottom,r.bottom,Math.max(y,v.clientY))){
              if(!drag&&chosen.has(k))chosen.delete(k);else chosen.add(k);
            }
          }
          refresh();
        };
      };
    }
    function briefOptions(){
      const host=$('#aiBrief'),range=access;
      host.innerHTML=`<summary>项目规范与记忆</summary>
        <p>保存在本项目，仅搭建管理员可编辑。填写前请去除凭据和业务记录。勾选共享后才会随当前画布请求发送。</p>
        ${[['goal','项目目标'],['rules','开发约定与禁止修改项'],['decisions','已确认的决定与待办'],['terms','项目术语与指标口径']].map(([k,n])=>
          `<label>${n}<textarea rows="2" maxlength="2000" data-note="${k}" class="cd-memo">${esc(range.notes?.[k]??context.brief[k]??'')}</textarea></label>`).join('')}
        <div class="ws-line"><small role="status"></small></div>`;
      const readNotes=()=>Object.fromEntries(Array.from(host.querySelectorAll('[data-note]'),x=>[x.dataset.note,x.value]));
      if(range.notes)host.querySelector('small').textContent='规范有未保存的修改';
      host.oninput=()=>{
        range.notesVersion??=context.version;
        range.notes=readNotes();
        host.querySelector('small').textContent='规范有未保存的修改';
      };
      host.querySelector('.ws-line').append(act('保存项目规范',async()=>{
        const brief=readNotes();
        const result=await projectRequest('agent/brief',{brief,version:range.notesVersion??context.version,confirmed:true});
        if(!host.isConnected||range!==access)return;
        delete range.notes;delete range.notesVersion;
        context={...context,brief,version:result.version};
        host.querySelector('small').textContent='已保存 · v'+context.version;
      },'btn small'));
    }
    // An offline way to exercise exactly the same proposal and approval path.
    function propertyEditor(){
      const host=$('#localProperties');
      const targets=[curPageId,...access.extra].flatMap(id=>getPage(id).blocks
        .filter(b=>!access.selection.length||access.selection.includes(b.id)).map(b=>({id,b})));
      if(!targets.length){host.textContent='先添加积木，再选择属性。';return;}
      host.innerHTML=`<label>编辑积木<select id="propertyTarget">${options(targets.map(({id,b},i)=>[i,getPage(id).name+' · '+(b.title||b.id)]),0)}</select></label>
        <div id="propertyList"></div><button type="button" class="btn small" id="propertyReview">查看属性修改</button>`;
      const target=$('#propertyTarget'),list=$('#propertyList');
      function draw(){
        const {id,b}=targets[target.selectedIndex];
        list.replaceChildren();
        const captions={...layoutNames,fixed:'按列宽',fill:'适应宽度',page:'仅本页',filtered:'全部筛选结果',sum:'求和',avg:'平均',count:'计数',show:'显示',hide:'隐藏',compact:'紧凑',standard:'标准',comfortable:'舒展'};
        const origins={override:'已自定义',source:'数据源',template:'模板',default:'默认',configured:'当前配置'};
        for(const r of propertyRows(getPage(id),b)){
          const spec=blockProperties[r.property];
          if(r.property==='iconRef'&&iconDesk)r.choiceLabels=iconDesk.labels();
          if(r.property==='partStyle')continue; // Structured values use the on-canvas inspector.
          if(access.appearanceOnly&&!spec.appearance)continue;
          const line=document.createElement('label'),values=r.choices||spec.choices;
          const control=document.createElement(values?'select':r.property==='text'?'textarea':'input');
          line.textContent=spec.label+(r.part!=='self'?' · '+r.label:'')+(r.locked?'　已锁定':r.origin==='configured'?'':'　'+origins[r.origin]);
          if(values){
            if(!values.includes(r.value))control.append(new Option(r.value||'请选择',r.value));
            for(const x of values)control.append(new Option((r.property==='chart'?FINANCIAL_CHART_TEMPLATES.find(t=>t.id===x)?.name:null)||r.choiceLabels?.[x]||(Object.hasOwn(layoutDefaults,r.property)&&layoutNames[x])||captions[x]||x,x));
          }else if(spec.integer){
            control.type='number';[control.min,control.max]=spec.integer;
          }else control.maxLength=spec.maxLength;
          if(r.property==='text'){control.rows=2;control.className='cd-memo';}
          control.disabled=r.locked;control.value=r.value;
          control.dataset.property=r.property;control.dataset.part=r.part;
          control.dataset.original=control.value;
          if(r.property==='text'&&r.label.startsWith('正文'))line.style.gridColumn='1 / -1';
          line.append(control);list.append(line);
        }
        if(!list.children.length)list.textContent='当前范围无可编辑属性。';
        $('#propertyReview').onclick=async()=>{
          const changes=[...list.querySelectorAll('[data-property]')].filter(el=>!el.disabled&&el.value!==el.dataset.original)
            .map(el=>({op:'set_property',page:id,id:b.id,property:el.dataset.property,part:el.dataset.part,
              value:el.type==='number'?Number(el.value):el.value}));
          try{
            if(!changes.length)throw Error('所选属性没有变化。');
            await requestProposal(state(true),changes,'本机属性编辑 · '+b.title,true);
          }catch(error){$('#wsError').textContent=error.message;}
        };
      }
      target.onchange=draw;draw();
    }


    async function manual(){
      const s=state(),changes=[],kind=$('#aiQuickKind').value;
      for(const page of [s,...s.extraPages]){
        for(const b of page.blocks){
          if(s.selection.length&&!s.selection.includes(b.id))continue;
          const base={id:b.id,page:page.page};
          if(kind==='color')changes.push({...base,op:'set_color',region:'whole',channel:'bg',color:$('#aiInk').value});
          else if(b.type==='fin-grid'){
            if(kind==='header')changes.push({...base,op:'set_color',region:'head',channel:'bg',color:$('#aiInk').value});
            if(kind==='compact')changes.push({...base,op:'set_density',density:'compact'});
            if(kind==='search')changes.push({...base,op:'add_search',target:b.id,id:'find_'+crypto.randomUUID().slice(0,8),title:'搜索'+b.title});
          }
        }
      }
      if(!changes.length)throw Error('所选范围没有适用对象，请选择其他操作或范围。');
      if(changes.length>20)throw Error('共有 '+changes.length+' 项修改，请将本批范围缩小到 20 项以内。');
      return requestProposal(s,changes,'本机操作 · '+rangeLabel());
    }
    quickProject=async()=>{
      if(session)return show();
      if(asking||role!=='admin'||running()||dirty||!pageVersions.has(curPageId))throw Error('请先完成当前操作并保存画布。');
      resetScope();access.structure=true;
      const canvas=state(),meta=await projectRequest('agent/context',{});
      if(session||state().revision!==canvas.revision||dirty)throw Error('项目已变化，请重新打开快速搭建。');
      context=meta;
      let version=canvas.revision;
      const prepare=plan=>{
        if(state().revision!==version||dirty)throw Error('页面或菜单已变化，请重新打开快速搭建。');
        access.planData=plan.pages.some(p=>p.ledger);
        access.modelIds=meta.models.filter(m=>plan.pages.some(p=>p.ledger?.source===m.id)).map(m=>m.id);
        const current=state();version=current.revision;
        return current;
      };
      const review=(plan,back)=>requestProposal(prepare(plan),[plan],'快速搭建',true,null,back);
      const ask=async plan=>{
        const prompt='请按以下结构完善项目，保留页面顺序、首页与字段。只返回一个 plan_site 提案。\n'+JSON.stringify(plan);
        if(prompt.length>4000)throw Error('方案较长，请精简页面介绍，或直接在本机预览。');
        if(lastPage===curPageId&&lastPrompt&&!confirm('用本次方案替换上次输入？不会直接发送。'))return;
        prepare(plan);lastPrompt=prompt;lastPage=curPageId;await assistant({resume:true});
      };
      projectPlanner(canvas,meta.models,review,ask);
    };
    reviewProjectBundle=async(plan,local,draft=null)=>{
      if(session)return show();
      if(asking||role!=='admin'||running()||dirty||!pageVersions.has(curPageId))throw Error('请先完成当前操作并保存画布。');
      resetScope();access.structure=true;access.planData=true;
      context={models:[]};
      const canvas=state();
      if(draft){
        if(draft.origin!==curPageId)throw Error('请先打开原页面。');
        return requestProposal(canvas,draft.changes,'已暂存的前中后台方案，请再次核对。',true,draft.id,null,draft.bundle);
      }
      const {site,id}=bundleSite(canvas,plan);
      await requestProposal(canvas,[site],'只审核页面与空表。保存后可继续核对流程和管理页。',local,null,null,{plan,id});
    };
    async function requestProposal(canvas,changes,answer,local=false,draftId=null,back=null,companion=null){
      if(asking||session)throw Error('请先处理当前请求。');
      const origin=companion?($('#intelDraft')||$('#aiScope')):back?$('#planInputs'):($('#masterChoices')||$('#aiScope'));
      await projectRequest('agent/review',{state:canvas,changes});
      if(!origin?.isConnected||!desk.open||session||asking||state().revision!==canvas.revision)throw Error('范围已变化，请重试。');
      session={mode:'internal',page:curPageId};
      pending={revision:canvas.revision,id:crypto.randomUUID(),changes,answer,local,draftId,back,companion};badge();show();
    }
    askAboutBlock=(id,partFocus)=>{
      if(session)return show();
      const focus=Array.isArray(id)?id:[id];
      if(!focus.length||focus.some(k=>!activeSchema().blocks.some(b=>b.id===k)))return toast('选区已变化，请重新框选。');
      resetScope(focus);
      if(partFocus)access.partFocus=partFocus;
      assistant({resume:true,entry:true,focus,partFocus}).catch(e=>toast(e.message));
    };

    let lastPrompt='',lastPage='',lastProvider='',asking=false;
    askMotion=async(id,part)=>{
      if(asking)return toast('请先等待本次调用结束');
      if(session)return show();
      if(lastPage===curPageId&&lastPrompt&&!confirm('将上次助手输入替换为本次动效要求？'))return;
      lastPage=curPageId;
      const target=id?'积木 '+id+(part==='self'?' 本身':' 内的 '+part):'当前页面上的按钮、指标卡和表格';
      lastPrompt='仅给'+target+'推荐简洁的动效组合。保留布局、数据和已有动作，说明选择理由。';
      $('#assetStudio').hidden=true;
      try{await assistant({motionOnly:true,id,part});}catch(e){toast(e.message);}
    };
    const dropDraft=id=>id?projectRequest('agent/draft-drop',{id,confirmed:true}):Promise.resolve();
    function history(drafts){
      const host=$('#propertyHistory');
      if(!drafts.length)return;
      host.hidden=false;
      host.innerHTML=`<summary>项目恢复点 · ${drafts.length}</summary>
        <small>仅保存操作和版本。恢复需重新核对，不会直接应用或重新连接外部 Agent。</small>`;
      for(const draft of drafts){
        const ids=Object.keys(draft.versions),names=ids.map(id=>publishedPages[id]?.name||id);
        const stale=ids.filter(id=>draft.changed.includes(id)||draft.versions[id]!==pageVersions.get(id));
        const box=document.createElement('section');box.className='cd-node';
        const row=document.createElement('div');row.className='ws-line';
        const title=document.createElement('b');title.textContent=draft.origin?(draft.modelVersions?'工作台方案 · ':'网站方案 · ')+draft.changes[0].pages.length+' 页':names.join('、')+' · '+draft.changes.length+' 项';
        const stamp=document.createElement('small');stamp.textContent=draft.time;
        row.append(title,stamp);box.append(row);
        const hint=document.createElement('p');
        if(draft.designGuide&&draft.designGuide!==guideKeyForProject())hint.textContent='排版规范已变化，请按当前规范重新规划或切回原规范。';
        else if(draft.changedModels?.length)hint.textContent='模型版本已变化，请核对字段后重新规划。';
        else if(draft.origin&&(draft.siteRevision!==appConfig.revision||ids.length!==pageVersions.size))hint.textContent='菜单或页面已变化，请重新规划。';
        else if(draft.origin&&draft.origin!==curPageId)hint.textContent='请从「'+(publishedPages[draft.origin]?.name||draft.origin)+'」重新审核。';
        else if(stale.length)hint.textContent='版本冲突，已阻止覆盖：'+stale.map(id=>publishedPages[id]?.name||id).join('、');
        else if(!ids.includes(curPageId))hint.textContent='请打开其中一个页面再恢复。';
        else if(dirty)hint.textContent='请先保存当前手工修改。';
        if(hint.textContent)box.append(hint);
        const view=document.createElement('details');
        view.innerHTML='<summary>查看操作与原版本</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere"></pre>';
        view.querySelector('pre').textContent=JSON.stringify({versions:draft.versions,modelVersions:draft.modelVersions,changes:draft.changes},null,2);
        box.append(view);
        const count=draft.origin?draft.changes[0].pages.length:ids.length;
        if(!hint.textContent)box.append(act('重新审核',async()=>{
          if(dirty||session||!box.isConnected||!confirm('在本机重新审核这 '+count+' 页的操作？不会发送给模型。'))return;
          resetScope(draft.selection);access.structure=!!draft.origin;
          if(draft.modelVersions){access.planData=true;access.modelIds=Object.keys(draft.modelVersions);}
          access.extra=draft.origin?[]:ids.filter(id=>id!==curPageId);access.appearanceOnly=draft.appearanceOnly;
          const canvas=state(true);
          await requestProposal(canvas,draft.changes,'恢复点 · '+names.join('、'),true,draft.id,null,draft.bundle);
        }));
        box.append(act('移除恢复点',async()=>{
          if(!confirm('只移除此恢复点？已保存页面不变。'))return;
          await dropDraft(draft.id);await assistant();
        }));
        host.append(box);
      }
    }


    function imageScope(){
      const blocks=activeSchema().blocks;
      const fixed=pending||access.structure||access.extra.length||!blocks.length;
      const targets=fixed?[]:blocks.filter(b=>b.visible!==false&&b.config.designLock!=='on'&&
        (!access.selection.length||access.selection.includes(b.id)));
      return {fixed:access.appearanceOnly?'style':fixed?'edit':'',hasBlocks:!!blocks.length,targets,label:rangeLabel(),sample:!fixed&&!access.partFocus&&!session&&!!studioKit?.designPanel,ids:access.selection};
    }
    function imageCanvas({imageReference:ref}){
      const canvas=state();
      if(ref){
        if(ref.target)canvas.selection=[ref.target];
        if(ref.mode==='style')canvas.appearanceOnly=true;
      }
      return canvas;
    }
    // Retain the narrower grant for review and follow-ups, without altering the session on cancel.
    function retainScope(canvas,plan){
      if(access.appearanceOnly===canvas.appearanceOnly&&access.selection===canvas.selection)return plan;
      access.appearanceOnly=canvas.appearanceOnly;
      access.selection=canvas.selection;
      return {...plan,revision:state().revision};
    }

    function startDevelopment(provider,prompt,previous=null,inputs={}){
      if(asking||session&&!previous)throw Error('请先处理当前任务。');
      if(access.shareBrief&&access.notes)throw Error('请先保存项目规范，或取消勾选共享。');
      const canvas=imageCanvas(inputs);
      if(previous&&previous.revision!==canvas.revision)throw Error('画布有变化，请重新生成提案。');
      if(previous)inputs.cliModel=aiCLIModel(provider);
      development.open({canvas,provider,prompt,previous,inputs,
        valid:()=>pending===previous&&role==='admin'&&!running()&&curPageId===canvas.page&&(!session||internal()),
        back:text=>{
          if(previous)return show();
          lastPrompt=text;return assistant({resume:true,images:inputs.images,imageReference:inputs.imageReference});
        },
        finish:(result,text)=>{
          lastPrompt=text;
          session={mode:'internal',page:curPageId};
          pending={...retainScope(canvas,result),id:crypto.randomUUID()};badge();show();
        }});
    }
    async function checkCurrent(canvas,active){
      const groups=[canvas,...canvas.extraPages].map(({page:id})=>({id,page:getPage(id)}));
      return {checked:groups.map(g=>g.id),business:await businessAcceptance(canvas,groups,getPage,active)};
    }

    function chat(provider,caps,configure,prior=null,focus=null,draft='',ink=false,attachment=null){
      const part=access.partFocus,header=part?.startsWith('head_');
      const reset=()=>{resetScope(focus||[]);if(part)access.partFocus=part;};
      const origin=curPageId,cliModel=aiCLIModel(provider);
      const model=provider==='workbuddy'?'外部 Agent':provider==='api'?caps.model+' · '+caps.host:'本机 Codex'+(cliModel?' · '+cliModel:'');
      const turns=[];
      let run=null;
      const references=()=>{
        const entries=[['页面',activeSchema().name,'@当前页面['+origin+']']];
        const sources=new Set();
        for(const b of activeSchema().blocks){
          if(b.visible===false||access.selection.length&&!access.selection.includes(b.id))continue;
          const title=(b.title||b.type).replace(/[\r\n「」\[\]]/g,' ').slice(0,64);
          entries.push(['积木',title,'@「'+title+'」['+b.id+']']);
          if(b.type==='fin-grid'&&b.config.dataSourceId)sources.add(b.config.dataSourceId);
        }
        if(!access.appearanceOnly&&!access.selection.length){
          for(const id of sources)entries.push(['数据源',DATA_SOURCES[id]?.name||id,'@数据源['+id+']']);
          if(!access.structure&&Object.keys(activePresetVersions()).some(k=>presetRegistry[k]?.reference))
            entries.push(['技能','按文档组合积木','【组件组合】查阅已挂载的组件文档，将可复用的筛选组合做成高级积木。']);
          entries.push(['技能','数据联动','【数据联动】核对数据源、字段和连线，缺少授权先询问。']);
        }
        entries.push(['技能','页面排版','【页面排版】'],['技能','手机适配','【手机适配】检查窄屏溢出、控件尺寸与阅读顺序。']);
        return entries;
      };
      const local=text=>{
        if(access.structure||access.extra.length)return false;
        text=text.replace(/^【页面排版】\s*/,'');
        const mention=text.match(/^@「[^」]*」\[([^\]]+)\]\s*/);
        if(mention){
          const item=activeSchema().blocks.find(b=>b.id===mention[1]&&b.visible!==false&&
            (!access.selection.length||access.selection.includes(b.id)));
          if(!item||item.config.designLock==='on')return false;
          const intent=layoutIntent(text.slice(mention[0].length),[item]);
          if(!intent||access.appearanceOnly&&!intent.keys?.every(k=>blockProperties[k]?.appearance))return false;
          return {...intent,candidates:[item],explicit:true,named:true};
        }
        if(access.appearanceOnly){
          const intent=layoutIntent(text,activeSchema().blocks);
          return intent&&intent.keys?.every(key=>blockProperties[key]?.appearance)?intent:false;
        }
        if(!access.selection.length&&/(?:前[台端]?、?中[台端]?、?后[台端]|前台.{0,30}流程.{0,30}管理页|一体化工作台)/.test(text))
          return {bundle:true};
        if(!access.selection.length&&/^(?:分析|检查|解释|梳理).{0,14}(?:项目依赖|改动影响|异常原因|项目关系)/.test(text))return {impact:true};
        if(!access.selection.length&&/(?:定时|每天|每日|每周|每隔|增量|自动|按周|按日).{0,32}(?:采集|取数|拉取|同步)|(?:创建|新建|编排|调整|修改).{0,12}采集任务/.test(text))
          return {collection:true};
        return layoutIntent(text,activeSchema().blocks);
      };
      const ui=aiChatPanel({provider,model,local,imageScope,references,origin:activeSchema().name,configure:()=>configure(provider,ui.q.value),
        send,stop:()=>cancel(true),review:prior?show:null});
      if(draft)ui.fill(draft);
      if(attachment&&provider!=='workbuddy')ui.composer.add([attachment]);
      if(!prior){
        studioKit?.receipt?.($('#aiLog'),reviewHistory);
        if(latestCheck)checkReceipt($('#aiLog'),latestCheck);
        const presets=document.createElement('div');
        presets.className='ws-line';presets.style.justifyContent='center';
        const toggle=(key,title)=>{
          const btn=act(title,()=>{
            access[key]=!access[key];scopeHint();
          },'btn small');
          btn.dataset.chatGrant=key;
          presets.append(btn);
        };
        if(context.version&&Object.values(context.brief).some(v=>v.trim()))toggle('shareBrief','引用项目记忆 v'+context.version);
        toggle('appearanceOnly','只调外观');
        if(!focus&&paletteList().length)toggle('projectPalette','整项目配色');
        $('#aiWelcome').append(presets);
      }
      const live=()=>desk.open&&ui.view.isConnected&&curPageId===origin&&role==='admin'&&!running();
      const versions=canvas=>Object.fromEntries([canvas,...canvas.extraPages].filter(p=>pageVersions.has(p.page)).map(p=>[p.page,pageVersions.get(p.page)]));
      function release(task){
        if(task)projectRequest('agent/task-cancel',{task}).catch(()=>{});
      }
      function cancel(visible){
        if(!run)return;
        const old=run;run=null;release(old.task);old.clock?.update(null,'stopped');
        if(visible&&live()){
          old.status.textContent='已停止，本次没有修改画布。';
          ui.lock(false);ui.composer.restore(old.inputs);ui.fill(old.text);ui.scroll();
        }
      }
      function dispose(){
        cancel(false);
        desk.removeEventListener('close',dispose);window.removeEventListener('pagehide',dispose);
        observer.disconnect();window.removeEventListener('resize',ui.resize);
      }
      window.addEventListener('resize',ui.resize);
      const observer=new MutationObserver(()=>{if(!ui.view.isConnected)dispose();});
      observer.observe(panelBody,{childList:true});
      desk.addEventListener('close',dispose);window.addEventListener('pagehide',dispose);

      function scopeHint(retry){
        if($('#aiRefs img'))ui.composer.draw();
        const hints=[];
        if(access.selection.length){
          const target=activeSchema().blocks.find(b=>b.id===access.selection[0]);
          hints.push(access.selection.length>1?'仅修改选中的 '+access.selection.length+' 个积木':'只改「'+(target?.title||target?.type||'选中积木')+'」');
        }
        for(const b of ui.view.querySelectorAll('[data-chat-grant]')){
          const on=!!access[b.dataset.chatGrant];
          b.setAttribute('aria-pressed',String(on));b.classList.toggle('primary',on);
        }
        if(access.shareBrief)hints.push('附上项目记忆 v'+context.version);
        if(access.appearanceOnly)hints.push('只调外观');
        if(access.projectPalette&&!access.structure&&!access.extra.length)hints.push('可单独提议整个项目配色');
        if(access.extra.length)hints.push('附上「'+getPage(access.extra[0]).name+'」的结构');
        if(access.structure)hints.push('附上项目菜单');
        if(access.planData)hints.push(access.modelIds.length?'附上「'+context.models.find(m=>m.id===access.modelIds[0])?.name+'」的字段':'允许规划空表');
        if(part)hints.push(header?'只改当前表头'+(access.shareProperties?' · 已共享该列表头':''):'仅改当前色位的颜色和透明度');
        else if(access.shareProperties)hints.push('附上页面文字与字段设置');
        if(prior)hints.push('基于上次提案继续');
        ui.range(hints.join(' · '),prior||(focus&&!access.shareProperties&&!access.shareBrief&&!access.appearanceOnly)?null:()=>{reset();scopeHint();ui.fill('');retry?.();});
      }
      function clarify(need,question){
        if(!need)return;
        if(prior){ui.message('assistant','上次提案仍可审核。要换操作范围，请先处理该提案。');return;}
        if((focus||access.appearanceOnly)&&need!=='properties'){
          ui.message('assistant',access.appearanceOnly?'当前只调整外观。要改其他内容，请取消本次范围。':'当前只调整选中的积木。要改其他内容，请从左侧 AI 打开新对话。');return;
        }
        const items=[];
        let hint='';
        function option(label,patch,reply=label){
          items.push([label,()=>{
            Object.assign(access,patch);scopeHint(()=>clarify(need,question));ui.fill(reply);
          }]);
        }
        if(need==='table'||need==='block'){
          hint='只会修改你选中的'+(need==='table'?'表格':'积木')+'。';
          for(const b of activeSchema().blocks.filter(b=>need!=='table'||b.type==='fin-grid')){
            if(b.config?.designLock==='on')continue;
            option(b.title||b.type,{selection:[b.id],extra:[],structure:false,planData:false,modelIds:[]},'只调整「'+(b.title||b.type)+'」。');
          }
        }else if(need==='page'){
          hint='选择要一起处理的页面。仅附加这个页面的结构。';
          for(const p of currentPages())option(p.name,{selection:[],extra:[p.id],structure:false,planData:false,modelIds:[],shareProperties:false},'一起处理「'+p.name+'」。');
        }else if(need==='properties'){
          hint='将附上所选页面的文案、控件文字和字段设置，不含台账行。';
          option('本次提供',{shareProperties:true},'请按这些文字和字段继续。');
        }else if(need==='site'||need==='model'){
          if(dirty||!pageVersions.has(curPageId)){
            ui.message('assistant','请先保存当前页面，再进行跨页规划。');return;
          }
          const plan={selection:[],extra:[],structure:true,shareProperties:false,planData:need==='model',modelIds:[]};
          if(need==='site'){
            hint='规划页面需要使用项目菜单和首页信息。';
            option('本次提供菜单',plan,'请根据菜单规划页面。');
          }else{
            hint='规划时附上项目菜单。选已有表只附上表名和字段，不含数据行。';
            for(const m of context.models)option(m.name,{...plan,modelIds:[m.id]},'使用「'+m.name+'」的字段。');
            option('新建空表',plan,'请规划一张新的空表。');
          }
        }else if(need==='flow'){
          hint='流程需要单独核对输入与写入目标。';
          items.push(['打开流程编排',()=>planFlow(question,provider)]);
        }
        ui.select(items.length?hint:'这里没有可选的对象，请补充要求。',items,()=>{
          reset();scopeHint();ui.fill('暂不提供，请只用已知的信息回答。');
        });
      }
      // Resolve targets here, before task-prepare. No model can select a hidden or locked block.
      function adjustLayout(intent){
        const {keys,unit,scope,side,explicit,sign,amount,absolute}=intent;
        const page=activeSchema(),revision=stamp(),appRev=appConfig.revision;
        const valid=()=>role==='admin'&&!running()&&!session&&page===activeSchema()&&revision===stamp()&&appRev===appConfig.revision;
        const notice=text=>ui.message('assistant',text);
        const ask=(message,items)=>{
          notice(message);
          $('#aiPrivacy').textContent='选择后在本机预览，确认后才应用。';
          ui.select('',items,()=>ui.fill(intent.text||''));
        };
        const global=keys?.[0]==='x'||keys?.[0]==='y';
        if(!keys){
          if(side)return notice('请说明想调左、右、上、下哪一侧的边距。');
          const choose=keys=>()=>adjustLayout({...intent,keys});
          return ask('想调整哪一处？',[
            ['左右边距',choose(['spaceLeft','spaceRight'])],['内容内距',choose(['inset'])],['积木宽度',choose(['span'])]
          ]);
        }
        if(!keys.length||side&&keys[0]==='inset')return notice('内容内距会同时调整四边。要单独调整某一侧，请说“左边距”或“右边距”。');
        const width=keys[0]==='span';
        if(unit&&(width!==(unit==='列')))return notice(width?'积木宽度按列调整，请指定 1 到 12 列。':'边距和间距按像素调整。');
        const open=b=>{
          if(!live()||!valid())return notice('画布已变化，请重新选择要调整的对象。');
          const error=spacingPanel(b?.id,{keys,absolute,amount:sign&&!absolute?sign*(amount??(width?1:4)):amount,valid,model:intent.model});
          if(error)notice(error);
        };
        if(global){
          if(access.selection.length||explicit||scope==='页面')return notice('横纵间距会影响整个项目。单个积木可调四周的边距。');
          return open();
        }
        if(scope)return notice('项目间距可以按横向、纵向调整。调整边距或宽度时，请指定一个积木。');
        let targets=intent.candidates.filter(b=>b.visible!==false&&(!access.selection.length||access.selection.includes(b.id)));
        if(!intent.named&&!intent.model&&editMode&&selectedBlockId!==initialSelection&&targets.some(b=>b.id===selectedBlockId)){
          targets=targets.filter(b=>b.id===selectedBlockId);
        }
        if(!targets.length)return notice('当前范围没有可调整的对象，请先在画布上选中目标。');
        if(targets.length===1)return open(targets[0]);
        const items=targets.map(b=>[b.title||b.type,()=>open(b)]);
        const names=items.map(([name])=>name);
        items.forEach((item,i)=>{if(names.indexOf(item[0])!==names.lastIndexOf(item[0]))item[0]+=' · 第 '+(i+1)+' 个';});
        ask('要调整哪个积木？',items);
      }
      async function send(){
        if(run||!live())return;
        const inputs=ui.composer.payload(),text=ui.composer.prompt();
        if(!text)return;
        const available=references();
        for(const ref of text.match(/@(?:当前页面|数据源|「[^」]*」)\[[^\]]+\]/g)||[]){
          if(!available.some(([, ,value])=>value===ref))return ui.message('assistant','引用已失效或不在本次范围内，请重新输入 @ 选择。');
        }
        const colorRequest=/配色/.test(text)||paletteList().some(p=>text.includes(p.name));
        if(colorRequest&&!inputs.images&&!prior&&!focus&&!access.structure&&!access.extra.length&&!access.selection.length&&!access.projectPalette&&/整个项目|全项目|全站|整个网站/.test(text)){
          if(!paletteList().length)return ui.message('assistant','请先挂载含配色库的附属组件库。');
          return ui.select('是否允许针对整个项目提出配色建议？确认提案后才会保存。',[
            ['允许并生成建议',()=>{access.projectPalette=true;scopeHint();ui.fill(text);send();}],
            ],()=>ui.fill(text));
        }
        if(header&&!access.shareProperties){
          return ui.select('允许本次提供所选表头的字段键、文字和排版？不提供其他列与数据行。',[
            ['仅共享这个表头',()=>{access.shareProperties=true;scopeHint();ui.fill(text);send();}],
          ],()=>ui.fill(text));
        }
        const intent=!part&&!colorRequest&&!inputs.images&&local(text);
        if(intent){
          if(prior)return ui.message('assistant','请先处理待审核的提案，再打开调试工具。');
          if(intent.bundle)return projectBlueprint(text,provider);
          if(intent.impact)return intelligencePanel();
          if(intent.collection){
            if(/https?:\/\//i.test(text))return ui.message('assistant','请在数据源管理中心配置地址，需求中只保留采集规则。');
            const channel=provider==='workbuddy'?'':provider;
            ui.sent(text);
            ui.select('先选择已配置的来源，核对字段后再生成草稿。还没有向模型发送内容。',[
              ['新建采集草稿',()=>planFlow(text,channel,'collection')],
              ['调整已有任务',()=>dataCenter()],['配置数据源',()=>sourceDesigner()]
            ],()=>ui.fill(text));
            return;
          }
          ui.sent(text);
          return adjustLayout(intent);
        }
        if(provider==='workbuddy'){
          if(ink)return show(true,true,text);
          lastProvider=provider;lastPrompt=text;lastPage=origin;show(true,true);return;
        }
        const canvas=imageCanvas(inputs);
        if(prior&&prior.revision!==canvas.revision)throw Error('画布已变化，请先处理原提案。');
        const active={text:ui.q.value,inputs,status:null,task:null};
        const here=()=>run===active&&live()&&pending===prior&&state().revision===canvas.revision;
        run=active;
        $('#wsError').textContent='';
        ui.sent(text,inputs.images?.length,inputs.imageReference);ui.lock(true);
        active.status=ui.message('assistant working','正在准备…');
        const clock=active.clock=developmentClock(active.status);
        clock.update('prepare');
        try{
          if(access.shareBrief){
            const meta=await projectRequest('agent/context',{});
            if(!here())return;
            if(meta.version!==context.version)throw Error('项目记忆已更新，请重新打开对话核对。');
          }
          const task=await projectRequest('agent/task-prepare',{provider,cliModel,prompt:text,...inputs,
            state:canvas,versions:versions(canvas),protect:true,repair:false,allowDelete:false,
            prior:prior?.changes.filter((_,i)=>!prior.excluded?.includes(i)),conversation:turns.slice(-3)});
          if(!here()){release(task.task);return;}
          active.task=task.task;
          const expected=provider==='cli'?'本机 Codex CLI'+(cliModel?' · '+cliModel:''):model;
          if(task.destination!==expected||task.limit!==1||(prior&&prior.dev.destination!==task.destination))throw Error('接入设置已变化，请重新打开 AI 后核对。');
          const log=[];
          const result=await development.evaluate(task,canvas,here,message=>log.push(message),stage=>{
            active.status.textContent=stage===1?'正在思考…':'正在临时画布上预演…';
          },text,clock);
          if(!here())return;
          active.status.remove();
          if(result.candidate){
            clock.remove();
            const {plan,report}=result.candidate;
            const localParts=plan.changes.every(c=>c.op==='set_property'&&c.property==='partStyle');
            if((inputs.imageReference||localParts)&&!prior&&report.issues.every(r=>['contrast','noContrast','rowUnchanged','cellCut','noRows'].includes(r.code))&&
               previewNativeTools(plan.changes,report))return;
            const [op]=plan.changes;
            const key=op.op==='resize'?'span':op.op==='set_property'&&op.part==='self'?op.property:null;
            if(!prior&&plan.changes.length===1&&(!op.page||op.page===origin)&&
                ['span','spaceLeft','spaceRight','spaceTop','spaceBottom','inset'].includes(key)){
              return adjustLayout({keys:[key],absolute:true,amount:op.op==='resize'?op.span:op.value,model:true,
                explicit:true,candidates:activeSchema().blocks.filter(b=>b.id===op.id)});
            }
            session={mode:'internal',page:curPageId};
            pending=prior={...retainScope(canvas,plan),id:crypto.randomUUID(),dev:{chat:true,timeline:clock.rows,calls:result.calls,goals:[],protect:true,report,destination:task.destination,log,provider}};
            badge();scopeHint();ui.proposal(prior,()=>show());
          }else if(result.answer){
            const {answer,need}=result.answer;
            ui.message('assistant',answer||'请补充一下你的需求。');
            turns.push({question:text,answer:answer.slice(0,4000)});
            if(!need&&!prior){reset();scopeHint();}
            if(need)ui.composer.restore(inputs);
            clarify(need,text);
          }else{
            ui.message('assistant',log.at(-1)||'没有可预演的修改，请换一种说法。');
            ui.composer.restore(inputs);ui.fill(active.text);
          }
        }catch(error){
          if(run===active&&live()){
            clock.update(null,'failed',error.message);
            active.status.remove();ui.message('assistant',error.message);ui.composer.restore(inputs);ui.fill(active.text);
          }
        }finally{
          if(run===active){
            release(active.task);run=null;
            if(live()){
              if(active.status.isConnected){
                clock.update(null,'conflict');active.status.textContent='画布已变化，请重新打开对话。';
              }
              ui.lock(false);ui.scroll();
            }
          }
        }
      }
      scopeHint();
      if(prior)ui.proposal(prior,()=>show());
    }

    async function assistant(scope){
      if(session){
        if(scope?.entry&&internal()&&pending?.dev?.chat&&pending.revision===state().revision){
          const item=pending,caps=await projectRequest('agent/channels',{});
          if(pending===item&&session?.page===curPageId&&!running())chat(item.dev.provider,caps,null,item);
          return;
        }
        show();
        if(!pending&&!undo)$('#agentButtons').append(act('断开并切回内置助手',async()=>{
          await stop();lastProvider='';await openAIEntry();
        },'btn'));
        return;
      }
      if(!scope?.resume)resetScope();
      const range=access,origin=curPageId;
      const [caps,meta,saved]=await Promise.all([projectRequest('agent/channels',{}),projectRequest('agent/context',{}),scope?.entry?null:projectRequest('agent/draft-list',{})]);
      if(origin!==curPageId||access!==range||session||role!=='admin'||running())return;
      context=meta;
      if(lastPage!==curPageId){lastPage=curPageId;lastPrompt='';}
      const defaults=aiDefaults(),images=[...(scope?.images||[])];
      const source=scope?.configured||(!scope?.entry&&lastProvider)||defaults.provider||(caps.cli||!caps.api?'cli':'api');
      const configure=(provider,draft)=>aiSetup(provider,async selected=>{
        lastProvider=selected;
        if(scope?.entry){
          if(scope.focus)resetScope(scope.focus);
          if(scope.partFocus)access.partFocus=scope.partFocus;
          return assistant({entry:true,configured:selected,resume:!!scope.focus,focus:scope.focus,draft,ink:scope.ink,partFocus:scope.partFocus,attachment:scope.attachment});
        }
        await assistant({resume:true,motionOnly:scope?.motionOnly,id:scope?.id,part:scope?.part});
      });
      if(scope?.entry){
        if(!scope.configured&&(!defaults.provider||source!=='workbuddy'&&!caps[source]))return configure(source,scope.draft);
        return chat(source,caps,configure,null,scope.focus,scope.draft,scope.ink,scope.attachment);
      }
      panel('开发工具','配置开发范围、编辑积木属性或在本机验收。日常对话请点画布左侧 AI。',
        `<div class="ai-context">
          <span class="ai-mark" aria-hidden="true">AI</span>
          <div><b>${esc(activeSchema().name)}</b><small>${activeSchema().blocks.length} 个积木 · ${state().links.length} 条连线</small></div>
          <select id="aiChannel" aria-label="调用方式">${options([['cli','本机 Codex CLI'],['api','模型 API'],['workbuddy','外部 Agent · MCP']],source)}</select>
          <button class="btn small" id="aiSettings" type="button">接入设置</button>
        </div>
        ${aiInputMarkup}
        <div class="ws-line" id="aiActions"></div>
        <section id="aiDestination"></section>
        <section class="cd-node" role="status" id="aiReply" hidden style="white-space:pre-wrap;overflow-wrap:anywhere"></section>
        <details id="propertyHistory" hidden></details>
        <section class="cd-node" id="aiScope"></section>
        <div id="businessReview" aria-live="polite"></div>
        <details id="propertyEditor"><summary>编辑积木属性 · 仅限本机</summary><div id="localProperties"></div></details>
        <details id="localActions"><summary>手动批量修改 · 无需模型</summary>
          <div class="ws-line"><select id="aiQuickKind" aria-label="批量操作"><option value="header">表头背景</option><option value="color">积木背景</option>
          <option value="compact">紧凑表格</option><option value="search">为表格添加搜索框</option></select>
          <input id="aiInk" type="color" value="#21568c" aria-label="批量填色"><button type="button" class="btn small" id="aiTry">查看修改</button></div>
        </details>
        <details id="aiBrief"></details>
        <div id="aiSharing" class="ws-line"><label class="ws-option"><input type="checkbox" id="sendBrief">附上已保存的规范与记忆</label>
          <label class="ws-option"><input type="checkbox" id="sendMeta">附上 ${context.models.length} 张模型的字段和 ${context.flows.length} 个流程名称</label></div>`);
      $('#aiQuestion').value=lastPrompt;
      if(scope?.motionOnly){
        for(const el of ['#aiScope','#propertyEditor','#localActions','#aiBrief','#aiSharing'])$(el).hidden=true;
      }else{
        scopeOptions($('#aiScope'));briefOptions();history(saved.drafts);
        $('#propertyEditor').ontoggle=()=>{if($('#propertyEditor')?.open)propertyEditor();};
        $('#sendBrief').checked=access.shareBrief;$('#sendMeta').checked=access.shareResources;
        $('#sendBrief').onchange=e=>access.shareBrief=e.target.checked;
        $('#sendMeta').onchange=e=>access.shareResources=e.target.checked;
        $('#aiQuickKind').onchange=e=>$('#aiInk').hidden=!['color','header'].includes(e.target.value);
        $('#aiTry').onclick=()=>manual().catch(e=>$('#wsError').textContent=e.message);
        if(!dirty&&!access.selection.length&&!access.extra.length&&!access.appearanceOnly&&pageVersions.has(curPageId)){
          const start=act('快速搭建',quickProject,'btn small');
          start.id='aiStartProject';$('#aiScope .ws-line').append(start);
        }
        referencePanel($('#aiScope').parentElement,{});
        const verify=act('业务验收',async()=>{
          const canvas=state(),host=$('#businessReview');
          const active=()=>desk.open&&host.isConnected&&role==='admin'&&state().revision===canvas.revision;
          verify.disabled=true;host.textContent='正在用虚构记录检查当前范围…';
          try{
            const {business:checks}=await checkCurrent(canvas,active);
            if(!active())return;
            host.replaceChildren();describeBusiness(host,checks,true);
            host.scrollIntoView({block:'nearest'});
          }finally{
            verify.disabled=false;
            if(!active())host.replaceChildren();
          }
        },'btn');
        verify.id='businessCheck';verify.title='使用虚构记录检查所选范围，无需调用模型';
        $('#aiScope').addEventListener('change',()=>$('#businessReview').replaceChildren());
        $('#wsFootTools').append(verify,act('隔离模拟',()=>simulate([curPageId,...access.extra].map(id=>({id,page:getPage(id)})),()=>assistant({resume:true})),'btn'));
      }

      const channel=$('#aiChannel'),q=$('#aiQuestion'),reply=$('#aiReply'),actions=$('#aiActions');
      q.oninput=()=>{lastPrompt=q.value;};
      const composer=aiComposer(q,channel,images,imageScope,scope?.imageReference);
      $('#aiScope').addEventListener('change',composer.draw);
      $('#aiSettings').onclick=()=>{
        if(images.length&&!confirm('进入接入设置会移除本次参考图，继续？'))return;
        images.length=0;
        configure(channel.value);
      };
      function inputs(){
        const data=composer.payload();
        if(channel.value==='cli')data.cliModel=defaults.cliModel;
        return data;
      }
      function draw(){
        const provider=channel.value;
        lastProvider=provider;
        composer.draw();
        const target=$('#aiDestination');
        actions.replaceChildren();reply.hidden=true;
        if(provider==='workbuddy'){
          target.innerHTML='<b>连接外部 Agent</b><p>下一步选择授权范围，再将 MCP 配置和任务复制到客户端。WorkBuddy 也支持令牌转交。</p>';
          actions.append(act('接入外部 Agent',()=>{inputs();access.shareBrief=access.shareResources=access.shareProperties=false;show(true);},'btn primary'));
          return;
        }
        if(provider==='cli'){
          target.innerHTML=caps.cli?'<b>本机 Codex · '+esc(defaults.cliModel||'默认模型')+'</b><p>使用 CLI 自身的登录和额度，可能联网。</p>':
            '<b>没有检测到 Codex CLI</b><p>请安装并登录后重启程序，或切换至模型 API。</p>';
        }else{
          target.innerHTML=caps.api?`<b>${esc(caps.model)} · ${esc(caps.protocol)}</b><p>发送至 ${esc(caps.host)}，费用和数据处理方式由该服务决定。</p>`:
            '<b>尚未配置模型</b><p>请填写接口地址、模型名称及所需的 API Key。</p>';
          if(!caps.api)actions.append(act('设置模型接口',()=>$('#aiSettings').click(),'btn'));
        }
        if(provider==='cli'){
          const probe=act('检测 CLI',async()=>{
            probe.disabled=true;
            try{
              const status=await projectRequest('agent/task-doctor',{});
              if(channel.value!=='cli'||!probe.isConnected)return;
              const result=document.createElement('p');result.textContent=[status.version,status.reason].filter(Boolean).join(' · ');
              target.querySelector('[data-probe]')?.remove();result.dataset.probe='';target.append(result);
            }finally{probe.disabled=false;}
          });
          target.append(probe);
        }
        if(!asking&&!scope?.motionOnly){
          const build=act('AI 开发',()=>{const data=inputs();startDevelopment(provider,composer.prompt(),null,data);},'btn primary');
          build.id='devOpen';build.disabled=!caps[provider];build.title='确认发送范围，在副本中预演并检查排版和业务';
          actions.prepend(build);
        }
        if(!asking&&!scope?.motionOnly)actions.append(act('AI 编排流程',()=>{
          if(access.selection.length||access.extra.length||access.appearanceOnly)
            throw Error('流程编排另有授权范围。请清除页面、积木或外观限定后再打开。');
          if(inputs().images||/https?:\/\//i.test(q.value))throw Error('流程编排只接收文字，请先移除图片和网址，或选择 AI 开发。');
          return planFlow(q.value,provider);
        },'btn'));
        for(const [mode,title] of [['question','只回答'],['proposal','生成提案']]){
          const button=act(title,()=>request(mode),mode==='proposal'&&scope?.motionOnly?'btn primary':'btn');
          button.disabled=!caps[provider]||asking;actions.append(button);
        }
      }
      async function request(mode){
        const data=inputs(),prompt=composer.prompt();
        if(asking||!prompt)throw Error(asking?'请等待本次调用结束。':'请先输入要求。');
        if(access.shareBrief&&access.notes)throw Error('请先保存项目规范，或取消勾选共享。');
        const canvas=imageCanvas(data),provider=channel.value;
        if(access.planData&&access.modelIds.length&&!confirm('发送所选模型的字段定义？不发送业务记录。\\n'+canvas.structure.data.map(m=>m.name+' · v'+m.revision).join('、')))return;
        if(data.images&&!confirm('将 '+data.images.length+' 张参考图和当前需求发送到 '+(provider==='cli'?'本机 Codex':caps.host+' · '+caps.model)+'？'))return;
        const locked=['#aiCompose','#aiSettings','#aiScope','#aiStartProject','#propertyEditor','#localActions','#aiBrief','#aiSharing','#wsFootTools .btn'].map(s=>$(s)).filter(Boolean);
        locked.forEach(el=>el.inert=true);
        asking=true;channel.disabled=q.disabled=true;draw();
        $('#wsError').textContent='';reply.hidden=false;reply.textContent='正在等待回复…';reply.scrollIntoView({block:'nearest'});
        try{
          const result=await projectRequest('agent/ask',{provider,mode,prompt,state:canvas,confirmed:true,...data});
          if(!desk.open||!reply.isConnected)return;
          if(session||state().revision!==result.revision||canvas.page!==curPageId||role!=='admin')throw Error('画布已变化，请重新发起请求。');
          if(scope?.motionOnly&&result.changes.some(c=>c.op!=='set_motion'||(scope.id&&(c.id!==scope.id||c.part!==scope.part))))
            throw Error('建议包含范围外的修改，请重新生成当前对象的动效建议。');
          reply.textContent=result.answer||'未生成可用修改。';
          if(result.changes.length){
            session={mode:'internal',page:curPageId};
            pending={...retainScope(canvas,result),id:crypto.randomUUID()};badge();show();
          }
        }catch(error){
          if(reply.isConnected){reply.hidden=false;reply.textContent=error.message;}
        }finally{
          asking=false;channel.disabled=q.disabled=false;locked.forEach(el=>el.inert=false);
          actions.querySelectorAll('button').forEach(b=>b.disabled=false);
          if(!reply.isConnected&&$('#aiActions'))$('#aiChannel').onchange();
        }
      }
      channel.onchange=draw;draw();
    }

    function workbuddy(box){
      const details=document.createElement('details');
      details.open=lastProvider==='workbuddy';
      details.innerHTML=`<summary style="cursor:pointer">WorkBuddy 自定义连接器</summary>
        <p>复制上方配置，在 WorkBuddy 的「连接器 → 自定义连接器」中添加。保留已有条目，新建任务时启用此连接器。</p>
        <label>交给 WorkBuddy 的任务<textarea class="cd-memo" rows="3" maxlength="4000" placeholder="查看第一张表及其关联的控件。">${esc(lastPage===curPageId?lastPrompt:'')}</textarea></label>
        <div class="ws-line"></div>
        <details><summary style="cursor:pointer">已有开放平台授权，直接发送</summary>
          <p>通过腾讯开放平台触发 PC 助理，使用其账号权限和额度。发送任务、连接器标识和画布版本，请核对后发送。</p>
          <label>WorkBuddy Open API 访问令牌<input type="password" autocomplete="off" placeholder="仅本次使用，不保存在项目中"></label>
          <div class="ws-line"></div>
        </details><p role="status"></p>`;
      box.append(details);
      const input=details.querySelector('textarea'),token=details.querySelector('input');
      const [manual,remote]=details.querySelectorAll('.ws-line'),status=details.querySelector('[role=status]');
      desk.addEventListener('close',()=>{token.value='';},{once:true});
      async function transfer(copyOnly){
        const prompt=input.value.trim();
        if(!prompt)throw Error('请填写任务。');
        if(!copyOnly&&!token.value.trim())throw Error('请填写访问令牌，或选择「复制任务」。');
        const data={tab:session.tab,revision:state().revision,prompt,confirmed:true,copyOnly};
        if(!copyOnly){data.token=token.value.trim();token.value='';}
        const buttons=details.querySelectorAll('button');
        buttons.forEach(b=>b.disabled=true);status.textContent='正在准备…';
        try{
          const result=await projectRequest('agent/workbuddy',data);
          if(copyOnly){
            try{await navigator.clipboard.writeText(result.message);status.textContent='已复制任务，请粘贴到 WorkBuddy。';}
            catch{const out=document.createElement('textarea');out.readOnly=true;out.className='cd-memo';out.value=result.message;manual.append(out);out.select();status.textContent='请手动复制选中的任务。';}
          }else{
            status.textContent='消息已送达，回复请在 WorkBuddy 查看。画布提案仍需在此审核。';
          }
        }catch(error){status.textContent=error.message;}
        finally{buttons.forEach(b=>b.disabled=false);}
      }
      manual.append(act('复制任务',()=>transfer(true),'btn'));
      remote.append(act('发送给 WorkBuddy',()=>transfer(false),'btn primary'));
    }


    const internal=()=>session?.mode==='internal';
    function badge(){
      const text=pending?'审核提案':undo?'已应用 · 可撤销':session?(session.mode==='read'?'只读':'已连接'):'接入';
      host.parentElement.toggleAttribute('data-review',!!pending);
      launch.innerHTML=glyph('plug')+'<span class="side-label">Agent '+(internal()?'接入':text)+'</span>';
      helper.innerHTML=glyph('bolt')+'<span class="side-label">'+(internal()?'AI '+text:'开发工具')+'</span>';
      launch.style.color=pending&&!internal()?'var(--accent)':'';
      helper.style.color=pending&&internal()?'var(--accent)':'';
    }
    function clear(){
      checked=session=pending=undo=null;
      badge();
      if(desk.open&&$('#agentPanel'))show();
    }
    async function stop(){
      const s=session;
      if(s?.tab)await projectRequest('agent/stop',{tab:s.tab});
      if(session===s)clear();
    }
    // A save receipt is not an acceptance result. Keep only the most recent local summary.
    let latestCheck;
    function verificationPlan(canvas,changes,groups){
      return structuredClone({canvas:{page:canvas.page,selection:canvas.selection,
        extraPages:canvas.extraPages?.map(({page})=>({page}))},changes,
        groups:groups.map(({id,before,page})=>({id,before,page}))});
    }
    verifyDesign=(changes,next)=>{
      if(!project||saveJob||onCanvasSaved||!pageVersions.has(next.id))return;
      const job=verificationPlan({page:next.id},changes,[{id:next.id,before:activeSchema(),page:next}]);
      onCanvasSaved=()=>{void verifyAfterSave(job);};
    };
    function checkReceipt(host,check,floating=false){
      const card=document.createElement('details'),lines=document.createElement('div');
      card.className='cd-saved-check';
      card.innerHTML='<summary><span role="status"></span><i aria-hidden="true"></i></summary>';
      const title=card.querySelector('span'),steps=card.querySelector('i');
      card.append(lines);
      if(floating){
        card.id='cdSavedCheck';
        const close=act('×',()=>card.remove(),'btn xs');
        close.setAttribute('aria-label','关闭验收结果');card.append(close);
      }
      const draw=()=>{
        const {state,text,notes,step}=check;
        title.textContent=text;card.dataset.state=state;
        steps.replaceChildren();lines.replaceChildren();
        for(let i=0;i<3;i++){
          const line=document.createElement('b');
          line.dataset.state=i<step?'pass':state==='running'?'waiting':state;
          steps.append(line);
        }
        for(const message of notes)lines.append(Object.assign(document.createElement('p'),{textContent:message}));
      };
      host.append(card);
      check.views=check.views.filter(v=>v.card.isConnected);
      check.views.push({card,draw});draw();
    }
    async function verifyAfterSave(job,id,owner){
      for(const g of job.groups)g.version=pageVersions.get(g.id);
      const check=latestCheck={state:'running',step:0,text:'已保存 · 正在回读',views:[],notes:['核对已保存的版本、三屏排版和业务样例。']};
      $('#cdSavedCheck')?.remove();checkReceipt(document.body,check,true);
      const active=()=>latestCheck===check&&role==='admin'&&job.groups.every(g=>pageVersions.get(g.id)===g.version);
      function display(state,text,step,notes=check.notes){
        Object.assign(check,{state,text,step,notes});
        check.views=check.views.filter(v=>v.card.isConnected);
        for(const v of check.views)v.draw();
      }
      let pages=0,passed=0,failed=0,skipped=0;
      try{
        const report=await development.verifySaved(job,active,msg=>{
          display('running','已保存 · '+msg,msg.startsWith('验证')?2:1);
        });
        if(!report||!active())display('stale','验收已过期',0,['保存版本已变化，请对最新页面重新验收。']);
        else{
          const names={header:'表头',phoneLabel:'手机详情标签',intervalLabel:'区间标题',rangeShape:'分布图形',rangeApply:'筛选时机',
            pagePalette:'页面强调色',patternStyle:'预设样式',patternMotion:'预设动效',patternAction:'动作配置',palette:'积木强调色',density:'表格密度',motion:'动效挂载'};
          const results=[...report.rendered,...report.business||[]],problems=new Set();
          pages=report.checked.length;
          for(const issue of report.issues){
            problems.add([issue.page&&job.groups.find(g=>g.id===issue.page)?.page.name,reviewDevices[issue.device]?.[2],
              development.labels[issue.code]||'请手动核对'].filter(Boolean).join(' · '));
            if(['deferred','unsupported','unavailable','noRows','noContrast'].includes(issue.code))skipped++;
            else failed++;
          }
          for(const r of results){
            if(r.status==='pass'){passed++;continue;}
            if(r.status==='skip')skipped++;else failed++;
            problems.add([reviewDevices[r.device]?.[2],names[r.code]||businessKinds[r.kind],businessStatus[r.status],r.detail].filter(Boolean).join(' · '));
          }
          const details=[job.groups.map(g=>g.page.name+' v'+g.version).join('、')+' · 回读与审核内容一致',
            pages+' 页 × 3 种屏幕'+(report.pageChecked?' · 整页一致性检查':''),development.visualStatus(report),
            [...new Set(report.rendered.filter(r=>r.status==='pass').map(r=>names[r.code]))].join('、'),
            ...new Set((report.business||[]).filter(r=>r.status==='pass').map(r=>'样例 · '+businessKinds[r.kind]+' · '+r.detail)),
            ...problems,'仅验开发版。真实写入、外部接口和后台任务未执行。'].filter(Boolean);
          const ok=!failed&&!skipped;
          display(ok?'pass':'attention',ok?'已保存 · 验收通过':'已保存 · '+(failed+skipped)+' 项待核对',
            ok?3:report.issues.length||report.rendered.some(r=>r.status!=='pass')?1:2,details);
        }
      }catch(error){
        const known=['项目设置与审核内容不一致','回读页面与审核内容不一致'].includes(error.message);
        display(active()?'unavailable':'stale','已保存 · 验收未完成',0,
          [known?error.message:active()?'请核对项目服务、页面权限和本机数据源。':'版本已变化，请重新检查。']);
      }
      if(owner?.tab&&session===owner&&latestCheck===check){
        owner.verification={id,state:check.state,pages,passed,failed,skipped};
        sync();
      }
    }

    async function savedReview(item,job){
      const owner=session;
      try{await decide(item,'saved',undefined,true);}
      catch{clear();toast('开发版已保存，未能通知助手。');}
      void verifyAfterSave(job,item.id,owner);
    }
    async function decide(item,decision,accepted,verify=false){
      const s=session;
      if(item.draftId&&['undone','saved'].includes(decision)){
        await dropDraft(item.draftId).catch(()=>toast('恢复点清理失败，请在开发工具内核对。'));
      }
      const record=()=>{
        if(!studioKit?.receipt||!['saved','undone','rejected'].includes(decision))return;
        reviewHistory.unshift({time:new Date().toTimeString().slice(0,5),count:accepted?.length||item.changes?.length,
          text:({saved:'已保存开发版',undone:'已撤销',rejected:'已放弃'})[decision]});
        reviewHistory.splice(8);
      };
      if(internal()){
        record();
        pending=null;
        if(decision!=='applied')session=null;
        badge();return;
      }
      await projectRequest('agent/decision',{id:item.id,tab:s.tab,decision,accepted,verify,state:state()});
      if(session!==s)throw Error('授权已结束，请重新接入。');
      record();pending=null;badge();
    }
    async function checkExternal(s,check){
      const task=s.check={id:check.id};
      const active=()=>session===s&&s.check===task&&!pending&&curPageId===s.page&&!running()&&role==='admin'&&state().revision===check.revision;
      try{
        const report=check.changes.length?await development.preflight(state(),check.changes,active):await checkCurrent(state(),active);
        if(active()){
          task.report=report;
          s.preview={revision:check.revision,changes:check.changes,report};
        }
      }catch{
        if(active())task.report={issues:[{code:'unavailable'}]};
      }
      if(active())sync();
    }
    async function sync(){
      if(!session||busy||document.body.inert)return;
      const s=session;
      busy=true;
      try{
        if(s.page!==curPageId||role!=='admin'||running()){await stop();return;}
        if(internal()&&pending&&pending.revision!==state().revision){
          clear();toast('画布已变化，请重新生成提案。');return;
        }
        if(undo&&stamp()!==undo.after){
          const item=undo;
          undo=null;
          await decide(item,'conflict');
          if(item.groups||item.site){toast('画布已变化，请重新生成项目提案。');if($('#agentPanel'))desk.close();}
        }
        if(!s.tab)return;
        const previous=pending;
        const posted=s.check?.report?{checkId:s.check.id,report:{...s.check.report,
          business:s.check.report.business?.map(({page,id,kind,status})=>({page,id,kind,status}))}}:{};
        const verification=s.verification;
        const reply=await projectRequest('agent/sync',{tab:s.tab,state:state(),...posted,verification});
        if(s.verification===verification)delete s.verification;
        if(session!==s||document.body.inert||pending!==previous)return;
        if(!reply.check)s.check=null;
        else if(s.check?.id!==reply.check.id&&s.allowChecks&&!pending)checkExternal(s,reply.check);
        const changed=reply.pending?.id!==pending?.id;
        if(changed&&reply.pending){
          if(reply.pending.preflight&&s.preview?.revision===reply.pending.revision&&
              JSON.stringify(s.preview.changes)===JSON.stringify(reply.pending.changes)){
            reply.pending.preflight=s.preview.report;
          }
          toast('Agent 提交了修改建议，请在左侧审核。');
        }
        if(changed)pending=reply.pending;
        badge();
        if(changed&&desk.open&&$('#agentPanel'))show();
      }catch(e){if(session===s){clear();toast(e.message);}}
      finally{busy=false;}
    }
    function propose(page,c,staged){
      if(['link_master','sync_master','unlink_master'].includes(c.op))return masterOperation(page,c,staged);
      if(c.op==='delete_block'&&masterInUse(page.id,c.id,staged))throw Error('请先解除实例关联再移除母版。');
      const blocks=page.blocks,notes=[];
      const b=blocks.find(x=>x.id===c.id), table=blocks.find(x=>x.id===c.target&&x.type==='fin-grid');
      if(c.target&&!table)throw Error('找不到目标表格 '+c.target);
      if(['canvas_insets','place_block','copy_style','auto_layout','group_axis','group_width','group_weights','group_blocks','detach_block','ungroup','distribute','delete_block','set_property','rename','rename_page','move','resize','set_chart','set_color','set_palette','set_visibility','set_density','set_motion'].includes(c.op)){
        if(['move','resize'].includes(c.op)&&b&&findBlockGroup(page,b.id))throw Error('请先在画布调整组合中的积木。');
        if(c.op==='set_chart'&&(b?.type!=='chart-deck'||!chartChoices().some(t=>t.id===c.chart)))throw Error('请选择已挂载的图表和目标图表积木。');
        return editCanvas(page,c);
      }
      if(c.op==='add_component')return addReviewedComponent(page,c);
      if(c.op==='add_preset')return applyRegisteredPreset(page,c);
      if(c.op==='add_layout'||c.op==='add_scene'){
        if(b)throw Error('积木编号已存在 '+c.id);
        const key=c.layout||'scene';
        const params=c.op==='add_scene'?{palette:c.palette,far:c.far.join(','),mid:c.mid.join(','),near:c.near.join(',')}:null;
        appendLayout(page,key,c.id,c.title,'',params);
        notes.push('追加'+layoutRecipes.find(r=>r[0]===key)[1]+' · '+c.title);
        return notes.join(' · ');
      }
      if(c.op.startsWith('add_')){
        if(b)throw Error('积木编号已存在 '+c.id);
        const item={id:c.id,title:c.title,span:12,visible:true};
        if(c.op==='add_table'){
          if(!state().sources.includes(c.source)||!Object.hasOwn(DATA_SOURCES,c.source))throw Error('请先加载目标数据源。');
          item.type='fin-grid';item.config=makeTableConfig(c.source);
        }else if(c.op==='add_search'){
          item.type='toolbar';
          item.config={controls:[{id:c.id+'_input',kind:'search',label:c.title,placeholder:c.title,zone:'row1-left',width:224}]};
        }else if(c.op==='add_count'){
          item.type='kpi-group';item.span=4;
          item.config={cards:[{id:c.id+'_count',label:c.title,metric:'count',unit:'条',tone:'accent'}]};
        }else if(c.op==='add_chart'){
          item.type='chart-deck';item.span=8;
          item.config=structuredClone(chartChoices()[0].defaultConfig);
        }else throw Error('此积木暂不支持。');
        blocks.push(item);
        notes.push('添加「'+c.title+'」 · '+item.type+(c.source?' · '+c.source:''));
      }else if(!b)throw Error('找不到积木 '+c.id);
      else if(c.op!=='connect')throw Error('不支持的操作。');
      if(table){
        const source=blocks.find(x=>x.id===c.id);
        const controls=source.config.controls;
        const search=source.type==='toolbar'&&controls.length===1&&controls[0].kind==='search';
        if(!search&&!['kpi-group','chart-deck'].includes(source.type))throw Error('仅可连接单搜索框、指标卡和图表。');
        if(!connectBlocks(page,c.id,table.id,search?{controlId:controls[0].id}:{}))throw Error('无法建立连接。');
        notes.push('「'+source.title+'」连接「'+table.title+'」');
      }
      return notes.join(' · ');
    }
    function layout(page){
      return '<div class="ai-plan">'+page.blocks.map(b=>{
        const hex=b.paint?.head?.bg||b.paint?.whole?.bg,span=Math.min(12,Math.max(1,parseInt(b.span)||12));
        const swatch=/^#[0-9a-f]{8}$/i.test(hex)?`<i style="background:${hex}"></i>`:'';
        const hidden=Object.values(b.config.partDisplay||{}).filter(x=>x==='hide').length;
        const sizing={fixed:'固定',content:'适应内容',viewport:'填满剩余高度'}[b.config.heightMode];
        return `<div style="grid-column:span ${span}">${swatch}${esc(b.title||b.type)}${b.visible===false?' · 隐藏':''}${hidden?' · 隐藏 '+hidden+' 项':''}${sizing?' · '+sizing:''}</div>`;
      }).join('')+'</div>';
    }
    // No project renderer, formula, plugin, network action or persistent table state is mounted here.
    function sampleRow(cols,i){
      const row=Object.create(null);
      cols.forEach((c,j)=>{
        row[c.key]=['number','int','float','decimal','percent','money'].includes(c.type)?(100+25*i+j):
          c.type==='date'?'2026-01-0'+(i+1):c.type==='boolean'?(i%2?'是':'否'):'样例 '+(i+1);
      });
      return row;
    }

    function sampleRecords(page,models){
      const cfg=page.ledger,model=models.find(m=>(m.alias||m.id)===cfg.source);
      const fields=cfg.columns.map(key=>model.fields.find(f=>f.key===key));
      const rule=cfg.jump?.when;
      const rows=Array.from({length:6},(_,i)=>{
        const row=sampleRow(fields,i);
        const group=fields.find(f=>f.key===cfg.filter);
        if(group?.type==='text'){
          const values=cfg.presentation?.lanes?.map(l=>l.value)||['类型 A','类型 B','类型 C'];
          row[cfg.filter]=values[i%values.length];
        }
        if(rule&&i===0){
          if(['eq','ne'].includes(rule.op))row[rule.field]=fields.find(f=>f.key===rule.field).type==='number'?Number(rule.value):rule.value;
          if(['empty','filled'].includes(rule.op)&&rule.field!==cfg.jump.sourceField)row[rule.field]='';
        }
        return row;
      });
      if(rule&&['lt','lte','gt','gte'].includes(rule.op)){
        const n=Number(rule.value),less=rule.op.startsWith('l');
        const values=rows.map(row=>row[rule.field]);
        if(!values.some(v=>less?v<n:v>n)){
          const edge=rule.op.endsWith('e')?n:n+(less?-1:1)*Math.max(1,Math.abs(n)*Number.EPSILON);
          if(Number.isFinite(edge))rows[5][rule.field]=edge;
        }
      }
      return rows;
    }

    function sampleLedger(view,page,blocks,models,preview,visit,filter){
      const cfg=page.ledger,model=models.find(m=>(m.alias||m.id)===cfg.source);
      const col=key=>model.fields.find(f=>f.key===key);
      const cols=cfg.columns.map(col);
      const current=preview.get(page.id),rows=current.rows;
      const button=blocks.flatMap(b=>b.config.controls||[]).find(c=>c.kind==='button'&&c.action?.startsWith('page:'));
      const cards=blocks.find(b=>b.type==='kpi-group')?.config.cards||[];
      const rank=blocks.find(b=>b.type==='chart-deck');
      const section=document.createElement('section');
      section.className='plan-sample';
      section.innerHTML=`<div class="ws-line"><b>${model.alias?'新建空表':'引用现有表'} · ${esc(model.name)}</b>
        <small>虚构样例 · 不读取或写入记录</small></div>
        <div class="cd-filter-nav"></div><div class="plan-controls"></div>
        ${button?'<div class="plan-link"></div>':''}<div class="kpi-flex"></div>
        ${rank?'<div class="fin-chart-box" aria-label="排名预览"></div>':''}
        <div class="plan-table"><table class="fg-table"><thead><tr>${cols.map(c=>'<th scope="col">'+esc(c.label)+'</th>').join('')}</tr></thead><tbody></tbody></table></div>
        <small role="status"></small>`;
      view.replaceChildren(section);
      const controls=section.querySelector('.plan-controls'),status=section.querySelector('[role=status]');
      const layout=cfg.presentation;
      const grids=blocks.filter(b=>b.type==='fin-grid');
      if(layout){
        const hint=document.createElement('small');
        hint.textContent=({sheet:'铺满台账 · 紧凑指标与随窗口伸缩的表格',lanes:'并排队列 · 按筛选值分栏',intake:'左选右录 · 运行时按权限开启录入、文件和粘贴'})[layout.mode];
        controls.before(hint);
        if(layout.mode==='intake'){
          const banner=document.createElement('div');banner.className='cd-entry-banner';controls.after(banner);
        }
        if(layout.mode==='lanes')section.querySelector('.plan-table').className='cd-preview-lanes';
      }
      if(filter){
        const bar=section.querySelector('.cd-filter-nav');
        bar.append(act('返回来源页',()=>visit(filter.from),'btn small'),
          act('清除跨页筛选 · '+col(filter.field).label+' = '+filter.value,()=>visit(page.id),'btn small'));
      }
      const search=document.createElement('input'),select=document.createElement('select');
      if(cfg.search){
        search.type='search';search.placeholder='搜索'+col(cfg.search).label;
        search.setAttribute('aria-label',search.placeholder);
        search.value=current.keyword||'';search.oninput=render;controls.append(search);
      }
      if(cfg.filter){
        const label=col(cfg.filter).label;
        select.setAttribute('aria-label','筛选'+label);
        select.innerHTML=options([['','全部'+label],...[...new Set(rows.map(r=>String(r[cfg.filter])))].map(v=>[v,v])],'');
        select.value=current.group||'';
        select.onchange=render;controls.append(select);
      }
      if(controls.childElementCount)controls.append(act('清除',()=>{search.value=select.value='';render();},'btn small'));
      const link=section.querySelector('.plan-link');
      if(button){
        const dest=preview.get(cfg.jump.to).page,rule=button.jumpWhen;
        const target=models.find(m=>(m.alias||m.id)===dest.ledger.source).fields.find(f=>f.key===button.targetField);
        const text=document.createElement('span');
        text.textContent=col(button.sourceField).label+' → '+dest.label+' · '+target.label+
          (rule?'　条件为'+col(rule.field).label+jumpOps[rule.op]+(rule.value||''):'');
        link.append(text,status);
      }
      function pickExample(row){
        current.selected=row;
        section.querySelectorAll('tbody tr').forEach((tr,i)=>tr.setAttribute('aria-selected',String(row===data[i])));
        try{
          jumpValue(button,row,cols);
          status.textContent='已选第 '+(data.indexOf(row)+1)+' 行，可点击「'+button.label+'」。';
          status.classList.remove('blocked');
        }catch(e){blocked(e);}
      }
      function blocked(e){
        status.textContent=e.message;status.classList.add('blocked');
      }
      let data;
      if(button)controls.append(act(button.label,()=>{
        try{
          const value=jumpValue(button,current.selected,cols);
          visit(cfg.jump.to,{from:page.id,field:button.targetField,value});
        }catch(e){blocked(e);status.scrollIntoView({block:'nearest'});}
      },'btn small primary'));
      function render(){
        current.keyword=search.value;current.group=select.value;
        data=rows.filter(r=>(!filter||String(r[filter.field])===filter.value)&&(!select.value||String(r[cfg.filter])===select.value)&&
          (!search.value||String(r[cfg.search]).toLowerCase().includes(search.value.trim().toLowerCase())));
        section.querySelector('.kpi-flex').innerHTML=cards.map(c=>`<div class="kpi-item">
          <div class="kpi-item-title">${esc(c.label)}</div><div class="kpi-item-val">${cardValue(c.metric,data)} ${esc(c.unit||'')}</div></div>`).join('');
        for(const el of section.querySelectorAll('.kpi-item-val'))el.title=el.textContent.trim();
        if(rank)section.querySelector('.fin-chart-box').innerHTML=renderFinancialChartSvg('ranked-bar',data,rank.config);
        const rowHtml=(rows,columns)=>rows.map(r=>'<tr>'+columns.map(c=>'<td>'+esc(String(r[c.key]))+'</td>').join('')+'</tr>').join('');
        if(layout?.mode==='lanes'){
          const host=section.querySelector('.cd-preview-lanes');
          host.style.setProperty('--cd-split',String((layout.split||6)*100/12)+'%');
          host.innerHTML=grids.map((g,i)=>{
            const set=data.filter(r=>String(r[cfg.filter])===g.config.scopeValue),fields=g.config.order.map(col);
            const title=esc(g.title)+' · '+set.length;
            const body='<div class="plan-table"><table class="fg-table"><thead><tr>'+fields.map(c=>'<th>'+esc(c.label)+'</th>').join('')+'</tr></thead><tbody>'+rowHtml(set,fields)+'</tbody></table></div>';
            return i<2?'<div><b>'+title+'</b>'+body+'</div>':'<details><summary>› '+title+'</summary>'+body+'</details>';
          }).join('');
        }else{
          if(layout?.mode==='intake')section.querySelector('.cd-entry-banner').textContent=(select.value||'全部'+col(cfg.filter).label)+' · '+data.length+' 条';
          section.querySelector('tbody').innerHTML=rowHtml(data,cols);
        }
        if(!data.includes(current.selected))delete current.selected;
        status.classList.remove('blocked');
        if(link){
          link.querySelector('button')?.remove();
          const example=data.find(row=>{
            try{jumpValue(button,row,cols);return true;}catch{return false;}
          });
          if(example)link.insertBefore(act('选中可跳转样例',()=>pickExample(example)),status);
        }
        status.textContent=data.length?'显示 '+data.length+' 条虚构记录'+(button?' · 先选择一行，再点「'+button.label+'」':''):'没有匹配记录，试试清除筛选。';
        if(button)section.querySelectorAll('tbody tr').forEach((tr,i)=>{
          tr.dataset.open='';tr.tabIndex=0;tr.setAttribute('aria-selected',String(current.selected===data[i]));
          tr.onclick=()=>pickExample(data[i]);
          tr.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();tr.click();}};
        });
        if(button&&current.selected)pickExample(current.selected);
      }
      render();
    }


    function simulate(groups,back){
      panel('隔离模拟','虚构数据仅在本次模拟中生效。按实际字段检查样例、计数、静态图文和排名图。扩展、动态内容需到运行页核对。代码、外发、真实写入与定时任务均不执行。',
        `<div class="ws-line"><select aria-label="模拟页面" id="simPage">${options(groups.map(g=>[g.id,g.page.name]),groups[0].id)}</select>
          <button type="button" class="btn small" id="simReset">重置样例</button></div><div id="simGrid"></div>`);
      $('#wsFootTools').append(act(pending||undo?'返回审核':'返回助手',back,'btn'));
      const grid=$('#simGrid'),data=new Map();
      function color(el,style){
        for(const [k,prop] of [['bg','backgroundColor'],['text','color'],['edge','borderColor']]){
          if(/^#[a-f0-9]{8}$/i.test(style?.[k]))el.style[prop]=style[k];
        }
      }
      function render(){
        const page=groups.find(g=>g.id===$('#simPage').value).page;
        grid.replaceChildren();grid.removeAttribute('style');color(grid,page.paint?.canvas);
        const tables=new Map(),updates=[],picks=new Map();
        for(const b of getTableBlocks(page)){
          if(!Object.hasOwn(DATA_SOURCES,b.config.dataSourceId))continue;
          const extra=(previewColumns.get(b.config.dataSourceId)||[]).filter(c=>pluginEnabled(page,c.plugin));
          const all=tableFields(b,extra),cols=all.filter(c=>!b.config.hidden?.includes(c.key)||c.req||b.config.pinned?.[c.key]);
          const key=b.config.dataSourceId+'/'+JSON.stringify(all.map(c=>c.key).sort());
          if(!data.has(key))data.set(key,Array.from({length:5},(_,i)=>sampleRow(all,i)));
          const table={rows:data.get(key),queries:new Map(),cols,all};
          table.filtered=()=>table.rows.filter(r=>[...table.queries.values()].every(q=>{
            const field=q.picker?picks.get(q.picker):q.field;
            return !q.value||cols.some(c=>(q.picker||field?c.key===field:true)&&String(r[c.key]).toLowerCase().includes(q.value));
          }));
          tables.set(b.id,table);
        }
        function refresh(){for(const f of updates)f();}
        for(const b of page.blocks.filter(b=>b.visible!==false)){
          const box=document.createElement('section');
          box.className='cd-node';box.style.gridColumn='span '+Math.max(1,Math.min(12,Number(b.span)||12));
          box.dataset.simBlock=b.id;
          const caption=document.createElement('b');caption.textContent=b.title||b.type;
          if(b.config.headingStyle!=='hidden')box.append(caption);
          color(box,b.paint?.whole);color(caption,b.paint?.title);grid.append(box);
          const table=tables.get(b.id);
          if(table){
            const out=document.createElement('div'),ds=DATA_SOURCES[b.config.dataSourceId];
            const actions=isWorkspaceMode()&&(ds.id==='ds_projects'||ds.model&&ds.writable!==false);
            out.className='sim-table';
            box.append(act('添加样例',()=>{table.rows.push(sample(table.all,table.rows.length));refresh();}),out);
            updates.push(()=>{
              const tbl=document.createElement('table'),head=tbl.createTHead().insertRow(),body=tbl.createTBody();
              tbl.className='fg-table';tbl.dataset.density=b.config.density||'standard';
              const header=(label,width)=>{
                const th=document.createElement('th');th.textContent=label;
                th.style.minWidth=width+'px';color(th,b.paint?.head);head.append(th);return th;
              };
              header('序号',48);
              for(const c of table.cols){
                const th=header(c.label||c.key,b.config.widths?.[c.key]||c.width||110);
                color(th,b.paint?.['column:'+c.key]);
              }
              if(actions)header('操作',64);
              const rows=table.filtered();
              for(const r of rows){
                const tr=body.insertRow();
                tr.insertCell().textContent=table.rows.indexOf(r)+1;
                for(const {key,label,plugin,isFormula} of table.cols){
                  const cell=tr.insertCell(),input=document.createElement('input');
                  if(plugin||isFormula){cell.textContent='仅运行时计算';continue;}
                  input.type=typeof r[key]==='number'?'number':'text';input.value=r[key];input.setAttribute('aria-label','模拟'+(label||key));
                  input.onchange=()=>{r[key]=input.type==='number'?Number(input.value):input.value;refresh();};
                  color(cell,b.paint?.rows);color(cell,b.paint?.['column:'+key]);cell.append(input);
                }
                if(actions)tr.insertCell().append(act('移除',()=>{table.rows.splice(table.rows.indexOf(r),1);refresh();}));
              }
              out.replaceChildren(tbl,'命中 '+rows.length+' 条');
            });
          }else if(b.type==='toolbar'){
            for(const c of b.config.controls){
              if(b.config.partDisplay?.['item_'+c.id]==='hide')continue;
              const targets=[...tables].filter(([id])=>controlsTable(c,id)).map(([,t])=>t);
              if(c.fieldPicker&&targets.length){
                const sel=document.createElement('select');sel.className='sel-in';sel.setAttribute('aria-label',c.label);
                for(const f of presetFields(wireTable(c,page)))sel.add(new Option(f.label||f.key,f.key,false,f.key===c.fieldKey));
                picks.set(c.id,sel.value);
                sel.onchange=()=>{picks.set(c.id,sel.value);refresh();};box.append(sel);
              }else if(c.kind==='search'&&targets.length){
                const input=document.createElement('input');input.type='search';input.placeholder=c.placeholder||'搜索样例';
                const link=bindingFor(page,b.id,c.id);
                const update=()=>{
                  for(const t of targets)t.queries.set(c.id,{value:input.value.trim().toLowerCase(),field:link?.field,picker:c.fieldFrom});
                  refresh();
                };
                box.append(input);
                if(link?.trigger==='submit'){
                  input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)update();};
                  box.append(act('查',update));
                }else input.oninput=update;
              }else box.append(Object.assign(document.createElement('button'),{type:'button',disabled:true,textContent:c.label||'模拟已停用',className:'btn small'}));
              color(box.lastElementChild,b.paint?.['item:'+c.id]);
            }
          }else if(b.type==='kpi-group'||b.type==='chart-deck'){
            const source=tables.get(b.config.targetTableId||bindingFor(page,b.id)?.toBlockId),out=document.createElement('div');box.append(out);
            updates.push(()=>{
              if(!source){out.textContent='没有可模拟的关联表格';return;}
              const rows=source.filtered();
              if(b.type==='chart-deck'){
                if(chartKind(b.config.chartType)==='ranked-bar'&&!extensionCharts.has('ranked-bar')){
                  const {groupBy,metricField,agg}=b.config;
                  out.innerHTML=renderFinancialChartSvg('ranked-bar',rows,{groupBy,metricField,agg});
                }else out.textContent='扩展图表需要到运行页核对。';
              }else out.replaceChildren(...b.config.cards.filter(c=>b.config.partDisplay?.['item_'+c.id]!=='hide').map(c=>{
                const item=document.createElement('p');
                item.textContent=(c.label||'指标')+' · '+(c.metric==='count'?'模拟命中 '+rows.length+' 条':/^(total|mean|min|max)_/.test(c.metric)?cardValue(c.metric,rows):'仅运行时计算');
                color(item,b.paint?.['item:'+c.id]);return item;
              }));
            });
          }else if(b.type==='template-html'){
            const data=copySource(b),source=data?.source;
            for(const slot of data?.slots||[])if(b.config.partDisplay?.[slot.part]==='hide')slot.node.remove();
            if(source&&!source.content.textContent.trim()&&b.config.headingStyle==='hidden'){box.remove();continue;}
            if(!source){box.append('含数据绑定，请到运行页核对。');continue;}
            // Rebuild inert static markup. Never mount project HTML, styles, handlers, links or resources.
            function copy(node,parent){
              if(node.nodeType===3){parent.append(node.textContent.replace(/\{\{[^}]*\}\}/g,'〔全站设置〕'));return;}
              if(!node.matches?.('div,article,section,header,footer,main,aside,nav,hr,br,details,ul,ol,em,i,'+copyTags))return;
              const el=document.createElement(node.localName==='a'?'span':node.localName);
              for(const k of node.classList)if(/^cd-(paper|print|strip|ticket|site(-cover|-copy|-feature|-text|-contact|-faq)?|art(-tide|-bars|-orbit)?)$/.test(k))el.classList.add(k);
              for(const child of node.childNodes)copy(child,el);
              parent.append(el);
            }
            for(const node of source.content.childNodes)copy(node,box);
            drawSiteArt(box);
          }else if(presetRegistry[b.config.presetOrigin]?.sample){
            // Describe, never execute, a third-party renderer during isolated proposal review.
            const spec=presetRegistry[b.config.presetOrigin],ref=spec.reference;
            const source=tables.get(b.config.targetTableId),fields=b.config.direction?.fields||b.config;
            const labels=Object.keys(spec.params).map(slot=>source?.cols.find(c=>c.key===fields[slot])?.label||'待映射');
            if(ref)box.dataset.docComponent=ref.component;
            box.dataset.familyPreset=b.config.presetOrigin;
            const title=spec.family+' · '+spec.name+(ref?' · '+ref.component+' '+ref.version:'');
            for(const text of [title,labels.join(' → '),'交互请在运行页核对'].filter(Boolean)){
              const node=document.createElement('small');node.textContent=text;box.append(node);
            }
          }else box.append(Object.assign(document.createElement('small'),{textContent:b.type+' · 需在运行页核对'}));
        }
        refresh();
      }

      $('#simReset').onclick=()=>{data.clear();render();};
      $('#simPage').onchange=render;render();
    }

    function compare(item,indices){
      const groups=new Map(),rows=new Map(),skipped=new Set();
      for(const i of indices){
        const c=item.changes[i],id=c.page||curPageId;
        if(id!==curPageId&&!access.extra.includes(id))throw Error('页面超出本次授权范围。');
        if(!groups.has(id))groups.set(id,{id,before:getPage(id),page:structuredClone(getPage(id)),version:pageVersions.get(id)});
        const group=groups.get(id);
        if(c.op==='set_palette'&&c.scope==='project'){
          if(!access.projectPalette||access.selection.length||access.extra.length||access.structure||item.changes.length!==1||'page' in c)
            throw Error('整个项目配色需要单独授权和确认。');
          const change=paletteChange(group.page,c);
          rows.set(i,change.label);
          if(change.changed)group.projectColors=change;else skipped.add(i);
          continue;
        }
        const previous=JSON.stringify(group.page);
        try{rows.set(i,propose(group.page,c,groups));}
        catch(error){error.operation=i;throw error;}
        if(JSON.stringify(group.page)===previous)skipped.add(i);
      }
      return {groups:[...groups.values()].filter(g=>g.projectColors||JSON.stringify(g.page)!==JSON.stringify(g.before)),rows,skipped};
    }
    function siteGroups(canvas,plan,{sections,layout}){
      const menu=plan.pages.map(p=>{
        const current=appConfig.menu.find(m=>m.id===p.id);
        return {id:p.id,label:p.label.trim(),icon:current?.icon||(p.id===plan.home?'home':'page'),hidden:false,
          group:p.ledger?.presentation?.menuGroup?.trim()||current?.group||''};
      });
      const data=plan.pages.some(p=>p.ledger);
      const blank=appConfig.purpose==='blank'&&canvas.structure.menu.length===1&&sections[canvas.page];
      const purpose=blank?(plan.purpose||(data?'work':'business')):appConfig.purpose;
      const models=[...(plan.models||[]),...(canvas.structure.data||[])];
      return plan.pages.filter(p=>Object.hasOwn(sections,p.id)).map(p=>{
        const site={menu,home:plan.home,layout:plan.layout,purpose};
        const page={id:p.id,name:p.label.trim(),blocks:sections[p.id],links:[],blockGroups:[],plugins:{},pageState:{},
          pageMode:'dashboard',allowUserResize:true,...layout?.[p.id]};
        if(p.id===canvas.page)page.deviceLayouts=activeSchema().deviceLayouts;
        if(p.ledger){
          const model=models.find(m=>(m.alias||m.id)===p.ledger.source);
          const rows=sampleRecords(p,models).map((row,i)=>({...row,id:'sample_'+i}));
          site.sample={id:p.ledger.source,name:model.name,columns:model.fields.map(f=>({...f,
            align:f.type==='number'?'right':'left',width:Math.max(110,f.label.length*16+36)})),rows};
        }
        return {id:p.id,page,site,before:{...page,blocks:[],links:[],blockGroups:[]}};
      });
    }

    // Website navigation and its new destinations are reviewed and saved as one unit.
    async function siteReview(box,buttons,item,staged=false){
      const canvas=state(),plan=item.changes[0],old=canvas.structure;
      if(!old||item.revision!==canvas.revision||dirty)throw Error('请先保存当前页面，再重新规划。');
      const reviewed=await projectRequest('agent/review',{state:canvas,changes:item.changes});
      const {sections}=reviewed;
      if(!box.isConnected||!desk.open||state().revision!==item.revision)return;
      const before=old.menu.filter(m=>!m.hidden);
      const data=plan.pages.some(p=>p.ledger),type=data?'工作台':'网站';
      const models=[...(plan.models||[]),...(old.data||[]).filter(m=>plan.pages.some(p=>p.ledger?.source===m.id))];
      function fieldsFor({label,ledger,id}){
        const types={text:'文本',number:'数值',boolean:'是 / 否',date:'日期'};
        const model=models.find(m=>(m.alias||m.id)===ledger.source);
        const rows=ledger.columns.map(key=>{
          const f=model.fields.find(f=>f.key===key),roles=[];
          if(ledger.search===key)roles.push('搜索');
          if(ledger.filter===key)roles.push(ledger.chart===false?'筛选':'筛选和排名');
          if(ledger.total===key)roles.push('合计和均值');
          if(ledger.jump?.sourceField===key)roles.push('打开明细');
          if(ledger.jump?.when?.field===key)roles.push('条件');
          if(plan.pages.some(p=>p.ledger?.jump?.targetField===key&&p.ledger.jump.to===id))roles.push('关联');
          return `<tr><td>${esc(f.label)}<small>${esc(key)}</small></td>
            <td>${types[f.type]}${f.required?' · 必填':''}</td><td>${roles.join('、')||'展示'}</td></tr>`;
        });
        const extra=model.fields.length-rows.length;
        const ui=ledger.presentation;
        const summary=[ui?.combined&&'组合工具栏',ui?.menuGroup&&'菜单分组 · '+ui.menuGroup,ui?.period&&'年度切换 · '+ui.period,
          ...(ledger.formatRules||[]).map(r=>'格式 · '+r.label+'　'+r.field+' '+formatOps[r.op]+' '+(r.value||'')+' → '+(r.target||'整行')+' '+r.color)].filter(Boolean);
        return `<section><b>${esc(label)} · ${model.alias?'新建空表':'引用 v'+model.revision}</b>
          <small>${esc(model.name)} · 显示 ${rows.length} 列${extra?' · 另有 '+extra+' 列未展示':''}</small>
          ${summary.map(s=>'<small>'+esc(s)+'</small>').join('')}
          <table class="fg-table" aria-label="${esc(label)}字段用途"><thead><tr><th>字段</th><th>类型</th><th>用途</th></tr></thead>
            <tbody>${rows.join('')}</tbody></table></section>`;
      }
      const label=id=>plan.pages.find(p=>p.id===id).label;
      const startWebsite=appConfig.purpose==='blank'&&old.menu.length===1&&sections[curPageId];
      const current=before.find(m=>m.id===old.home)?.label||before[0]?.label||'未指定';
      const count=Object.values(sections).reduce((n,b)=>n+b.length,0);
      box.innerHTML=`<div id="siteReview">
        <div class="plan-summary"><b>${type}${staged?'草稿已暂存':'方案'} · ${plan.pages.length} 个菜单项 · 新增 ${count} 个积木</b>
          <small>${startWebsite?esc(purposes[plan.purpose||(data?'work':'business')][0])+' · ':''}${plan.layout===old.layout?'':esc(layouts[old.layout][0])+' → '}${esc(layouts[plan.layout][0])}　${plan.home===old.home&&current===label(plan.home)?'保留首页「'+esc(current)+'」':'首页「'+esc(current)+'」→「'+esc(label(plan.home))+'」'}</small></div>
        ${before.length>1?'<small>原菜单　'+esc(before.map(m=>m.label).join(' / '))+'</small>':''}
        ${data?`<details id="planChanges"><summary>新建 ${plan.models?.length||0} 张空表 · 引用 ${models.filter(m=>m.id).length} 张现有表 · 查看字段与版本</summary>
          <div class="plan-roles">${plan.pages.filter(p=>p.ledger).map(fieldsFor).join('')}</div></details>`:''}
        <div class="plan-head"><nav aria-label="${data?'预览工作台菜单':'预览网站菜单'}"></nav><small id="siteSummary" role="status"></small></div>
        <div id="siteSample"></div><small>${staged?'关闭后可从开发工具的项目恢复点重新审核。':data?'可试用筛选。只有确认保存开发版后才会创建模型和绑定。':'可点击菜单和站内链接预览。页面和导航一起确认，保留已有内容。预览不会发送邮件。'}</small>
      </div>`;
      if(item.dev&&!staged)box.prepend(development.resultCard(item.dev));
      if(item.preflight&&!staged)box.prepend(development.resultCard({destination:'外部 Agent 预演',report:item.preflight}));
      const groups=siteGroups(canvas,plan,reviewed);
      if(data&&groups.length&&(!box.querySelector('.cd-business')||staged)){
        const verify=act('业务验收',async()=>{
          const active=()=>box.isConnected&&desk.open&&state().revision===item.revision;
          verify.disabled=true;
          try{
            const checks=await businessAcceptance(canvas,groups,getPage,active);
            if(active()){box.querySelector('.cd-business')?.remove();describeBusiness(box,checks,true);}
          }finally{verify.disabled=false;}
        },'btn');
        buttons.prepend(verify);
      }
      if(groups.length)buttons.prepend(act('排版预览',()=>layoutReview(groups,item,[0]),'btn'));
      $('#wsFootTools').append(buttons);
      if(data){
        const fields=$('#planChanges'),note=document.createElement('small');
        note.textContent='结构文件含页面与可见字段名称、统计设置及一层关联。省略记录、授权、数据源编号、条件值和自定义提示。';
        fields.append(note,act('导出台账结构',()=>exportLedgerTemplate(plan.pages,models),'btn small'));
      }
      const nav=$('#siteReview nav'),view=$('#siteSample');
      const preview=new Map(plan.pages.filter(p=>p.ledger).map(p=>[p.id,{page:p,rows:sampleRecords(p,models)}]));
      for(const p of plan.pages){
        const jump=p.ledger?.jump;
        if(!jump)continue;
        const dest=preview.get(jump.to),seed=dest.rows;
        const amount=p.ledger.total,detail=plan.pages.find(d=>d.id===jump.to).ledger.total;
        dest.rows=preview.get(p.id).rows.slice(0,6).flatMap((row,i)=>[0,1].map(j=>{
          const item={...seed[(i*2+j)%seed.length],[jump.targetField]:row[jump.sourceField]};
          if(amount&&detail&&detail!==jump.targetField&&typeof row[amount]==='number'){
            const first=Math.round(row[amount]*60)/100;
            item[detail]=j===0?first:Math.round((row[amount]-first)*100)/100;
          }
          return item;
        }));
      }
      function visit(id,filter){
        const blocks=sections[id];
        [...nav.children].forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.page===id)));
        $('#siteSummary').textContent=label(id)+(id===plan.home&&label(id)!=='首页'?' · 首页':'')+' · '+(blocks?
          (before.some(m=>m.id===id)?'填充空页':'新增页面')+' · '+blocks.length+' 个积木':'保留原页面');
        const page=plan.pages.find(p=>p.id===id);
        if(page.ledger)sampleLedger(view,page,blocks,models,preview,visit,filter);
        else view.innerHTML=blocks?blocks.map(b=>sanitizeSafeHtml(b.config.html)).join(''):'已有页面保留原内容，仅调整菜单。';
        drawSiteArt(view);
        for(const a of view.querySelectorAll('a'))a.onclick=e=>{
          e.preventDefault();
          const href=a.getAttribute('href');
          if(href.startsWith('#page='))visit(href.slice(6));
        };
        view.scrollTop=0;
      }
      for(const p of plan.pages){
        const b=act(p.label,()=>visit(p.id),'btn small');b.dataset.page=p.id;nav.append(b);
      }
      // Review appended content first, without changing the project's startup page.
      const added=plan.pages.find(p=>sections[p.id]);
      visit(plan.home===old.home&&!sections[plan.home]&&added?added.id:plan.home);
      const currentPlan=()=>!dirty&&role==='admin'&&!running()&&desk.open&&box.isConnected&&
        item===(staged?undo:pending)&&state().revision===item.revision;
      if(!staged){
        buttons.prepend(act('暂存'+type+'方案',async()=>{
          if(!currentPlan())throw Error('方案已变化，请重新审核。');
          const versions=Object.fromEntries(old.menu.map(m=>[m.id,m.version]));
          document.body.inert=true;
          let draftId=item.draftId;
          try{
            const bundle=item.companion?{...item.companion.plan}:undefined;
            if(bundle)delete bundle.recipe;
            if(!draftId)draftId=(await projectRequest('agent/draft-save',{state:canvas,changes:item.changes,bundle,versions,confirmed:true})).id;
            if(!currentPlan())throw Error('方案已变化，请重新审核。');
            await decide(item,'applied',[0]);
            undo={...item,draftId,site:true,after:stamp()};badge();show();
          }catch(error){
            if(draftId&&!item.draftId)await dropDraft(draftId);
            throw error;
          }finally{document.body.inert=false;}
        },'btn primary'));
        return;
      }
      buttons.prepend(act('保存'+type+'开发版',async()=>{
        if(!currentPlan())throw Error('页面已变化，请重新核对。');
        const detail=data?'新建 '+(plan.models?.length||0)+' 张空表，引用 '+models.filter(m=>m.id).length+' 张现有表，不导入样例。':'';
        if(!confirm('确认保存'+type+'的页面、菜单和首页？'+detail+'只更新开发版，不发布。'))return;
        document.body.inert=true;
        try{
          const saved=await projectRequest('agent/save-site',{id:item.draftId,confirmed:true});
          undo=null;
          const job=verificationPlan(canvas,item.changes,Object.entries(saved.pages).map(([id,{schema:page}])=>
            ({id,before:publishedPages[id]||page,page})));
          job.application=saved.application;
          appConfig={...appConfig,...saved.application};
          const sources=new Set(Object.values(saved.pages).flatMap(p=>p.schema.blocks.filter(b=>b.type==='fin-grid').map(b=>b.config.dataSourceId)));
          for(const id of sources)sourceKinds.set(id,'model');
          const loads=await Promise.allSettled([...sources].map(loadProjectSource));
          for(const [id,result] of Object.entries(saved.pages)){
            const page=result.schema;
            publishedPages[id]=page;pageVersions.set(id,result.version);
            baselinePages[id]??=structuredClone(page);pageStates[id]??={};
            (snapshots[id]??=[]).push({ver:result.ver,time:result.updatedAt,note:type+'提案',schema:structuredClone(page)});
            if(id===curPageId&&editMode)draftSchema=structuredClone(page);
          }
          await savedReview({...item,draftId:null},job);
          desk.close();badge();refreshWorkspace();updateFloatChrome();
          if(startWebsite)liveLesson?.built();
          events?.postMessage({site:true});
          if(loads.some(r=>r.status==='rejected')){
            toast('开发版已保存，部分模型载入失败，请刷新后核对。');
          }else if(plan.models?.length)toast('已保存开发版。请在空表上方点「新增」或「导入」填入自己的数据。');
          else toast('已保存'+type+'开发版，可从运行页查看。');
          if(item.companion)await continueProjectBundle(item.draftId);
        }finally{document.body.inert=false;}
      },'btn primary'),act('撤销此次修改',async()=>{
        if(!currentPlan())throw Error('方案已变化。');
        await decide(item,'undone');undo=null;badge();desk.close();toast('已撤销'+type+'草稿。');
      },'btn'));
    }


    function review(box,buttons,item){
      if(state().revision!==item.revision)throw Error('画布已改变，请重新生成。');
      const ids=item.changes.map((_,i)=>i),all=compare(item,ids);
      const indices=ids.filter(i=>!all.skipped.has(i));
      box.innerHTML=`${item.answer?'<section class="cd-node">'+esc(item.answer)+'</section>':''}
        <div class="ws-line"><b id="aiTotals"></b><small>勾选要接受的改动</small></div>
        ${all.skipped.size?'<small id="aiSkipped">已跳过 '+all.skipped.size+' 项相同设置，保留原值。</small>':''}
        <div id="aiDiff"></div><div id="aiImpact"></div><div id="aiCompare"></div><small id="draftNotice"></small>`;
      const receipt=item.dev?development.resultCard(item.dev):
        item.preflight?development.resultCard({destination:'外部 Agent 预演',report:item.preflight}):null;
      const timeline=item.dev?.timeline||item.timeline;
      if(timeline?.length)taskTimeline(box,timeline,{title:item.dev?'AI 耗时':'Agent 耗时',reason:s=>s.note});
      if(receipt)box.prepend(receipt);
      let selected=indices,checkVersion=0;
      const localResult=document.createElement('div');
      localResult.setAttribute('aria-live','polite');
      $('#aiDiff').before(localResult);
      const recheck=act('检查所选修改',async()=>{
        const version=++checkVersion;
        const active=()=>version===checkVersion&&desk.open&&localResult.isConnected&&pending===item&&
          item.revision===state().revision&&role==='admin'&&!running();
        if(!active())throw Error('提案已变化，请重新打开审核。');
        recheck.disabled=true;
        localResult.textContent='正在本机检查，不调用模型…';
        try{
          const report=await development.preflight(state(),selected.map(i=>item.changes[i]),active,
            line=>{localResult.textContent=line;},item.dev?.goals);
          if(!active())return;
          if(receipt)receipt.hidden=true;
          localResult.replaceChildren(development.resultCard({destination:'所选 '+selected.length+' 项 · 本机检查',report}));
        }catch(error){
          if(version===checkVersion)localResult.textContent=error.message;
        }finally{
          if(version===checkVersion)recheck.disabled=false;
        }
      });
      recheck.id='checkSelection';
      $('#aiTotals').parentElement.append(recheck);
      const checks=indices.map(i=>{
        const row=document.createElement('label'),check=document.createElement('input'),message=document.createElement('span');
        row.className='ws-option';check.type='checkbox';check.checked=!item.excluded?.includes(i);
        row.append(check,message);$('#aiDiff').append(row);
        check.onchange=refresh;
        return {check,message,i};
      });
      const summary=studioKit?.reviewTools?.(box,item,checks,refresh,internal()&&!item.draftId?blockProperties:null);
      const inspect=act('排版预览',()=>layoutReview(compare(item,selected).groups,item,selected),'btn');
      const preview=act('隔离模拟',()=>simulate(compare(item,selected).groups,show),'btn');
      const accept=act('确认应用并保存',async()=>{
        if(session?.page!==curPageId||state().revision!==item.revision||item.id!==pending?.id||role!=='admin'||running())throw Error('画布或提案已变化。');
        const canvas=state(!!item.local),accepted=[...selected];
        const {groups}=compare(item,accepted);
        const job=verificationPlan(canvas,accepted.map(i=>item.changes[i]),groups);
        if(item.dev?.protect)development.protect(groups);
        if(!groups.length)throw Error('请勾选修改。');
        const sources=[...new Set(accepted.map(i=>item.changes[i].sourcePage).filter(Boolean))];
        const sourceVersions=Object.fromEntries(sources.map(id=>[id,pageVersions.get(id)]));
        const batch=groups.some(g=>g.id!==curPageId)||sources.some(id=>id!==curPageId);
        if(batch&&dirty)throw Error('本页还有手工修改，请先保存后重新生成跨页提案。');
        if(dirty||saveJob)throw Error('画布正在保存，请稍后重新核对提案。');
        document.body.inert=true;
        try{
          await projectRequest('agent/review',{state:canvas,changes:accepted.map(i=>item.changes[i])});
          if(state().revision!==item.revision||item.id!==pending?.id||!desk.open)throw Error('提案已变化。');
          const projectColors=groups[0]?.projectColors;
          if(projectColors){
            const revision=appConfig.revision;
            await decide(item,'applied',accepted);
            try{
              if(!desk.open||state().revision!==item.revision)throw Error('项目已变化，请重新确认。');
              await saveProjectPalette(projectColors,revision);
            }catch(e){
              await decide({id:item.id},'undone').catch(()=>clear());
              throw e;
            }
            desk.close();
            job.application=structuredClone(appConfig);
            await savedReview({id:item.id},job);
            toast('已保存整个项目的默认配色，局部配色保留。');
            return;
          }
          let draftId=item.draftId;
          const versions={...sourceVersions,...Object.fromEntries(groups.map(g=>[g.id,g.version]))};
          if(groups.every(g=>g.version)&&(!draftId||accepted.length!==item.changes.length)){
            const changes=accepted.map(i=>item.changes[i]);
            draftId=(await projectRequest('agent/draft-save',{confirmed:true,versions,state:canvas,changes})).id;
          }
          try{
            if(!desk.open||state().revision!==item.revision)throw Error('页面或提案已改变。');
            await decide(item,'applied',accepted);
          }catch(error){
            if(draftId!==item.draftId)await dropDraft(draftId);
            throw error;
          }
          if(item.draftId&&draftId!==item.draftId)await dropDraft(item.draftId).catch(()=>toast('请核对之前的恢复点。'));
          if(batch){
            undo={id:item.id,draftId,groups,sourceVersions,after:stamp(),job};
            try{await commitBatch(undo);}catch(e){if(undo)show();throw e;}
          }else{
            if(!editMode)enterEditMode();
            const owner=session;
            onCanvasSaved=async()=>{
              if(session!==owner)return;
              await savedReview({id:item.id,draftId},job);
            };
            directTools.applyReviewed(groups[0].page);
            desk.close();
            await flushCanvas();
          }
        }finally{document.body.inert=false;}
      },'btn primary');
      function refresh(){
        checked=null;
        checkVersion++;localResult.replaceChildren();
        selected=checks.filter(x=>x.check.checked).map(x=>x.i);
        item.excluded=checks.filter(x=>!x.check.checked).map(x=>x.i);
        if(receipt)receipt.hidden=!!item.tuned||selected.length!==indices.length;
        $('#aiTotals').textContent='待审核 · '+selected.length+' / '+indices.length+' 项';
        $('#draftNotice').textContent=!dirty&&selected.every(i=>pageVersions.get(item.changes[i].page||curPageId))?
          '确认后保存所选修改，不会发布。':'请等待画布保存后再核对。';
        const detail=$('#aiCompare');
        inspect.disabled=preview.disabled=accept.disabled=!selected.length;
        try{
          const plan=compare(item,selected);
          if(item.dev?.protect)development.protect(plan.groups);
          if(!plan.groups.length)inspect.disabled=preview.disabled=accept.disabled=true;
          selected=selected.filter(i=>!plan.skipped.has(i));
          showChangeScope($('#aiImpact'),plan.groups,item.changes,selected);
          summary?.(plan.groups.length,selected.length);
          for(const {i,message} of checks){
            const id=item.changes[i].page||curPageId;
            const text=plan.rows.get(i)||all.rows.get(i),op=item.changes[i];
            message.textContent=(op.scope==='project'?'':getPage(id).name+'　')+text;
            if(op.op==='set_palette'){
              const colors=paletteList().find(p=>p.id===op.scheme);
              const samples=colors&&(op.scope==='chart'?colors.series:[...Object.values(colors.colors),...colors.series]);
              if(samples){
                const swatch=document.createElement('span');
                swatch.style.cssText='display:inline-flex;gap:2px;margin-left:8px;vertical-align:middle';
                for(const color of samples){
                  const dot=document.createElement('i');
                  dot.style.cssText='width:14px;height:14px;border-radius:4px;box-shadow:inset 0 0 0 1px #8884;background:'+color;
                  dot.title=color;swatch.append(dot);
                }
                message.append(swatch);
              }
            }
            if(summary&&op.title&&text?.length>95){
              const row=message.closest('label');
              let extra=row.nextElementSibling;
              if(!extra?.classList.contains('cd-wb-changes')){
                extra=document.createElement('details');extra.className='cd-wb-changes';
                extra.append(document.createElement('summary'),document.createElement('p'));
                extra.firstChild.textContent='查看字段映射和版本';
                row.after(extra);
              }
              message.textContent=getPage(id).name+'　'+op.title;
              extra.lastChild.textContent=text;
            }
          }
          detail.innerHTML=!plan.groups.length?'没有需要应用的变化。':plan.groups.map(g=>`<details ${plan.groups.length===1?'open':''}><summary>${esc(g.before.name)} · 布局对比</summary>
            <div class="ws-form-grid"><div><small>当前布局</small>${layout(g.before)}</div><div><small>建议布局</small>${layout(g.page)}</div></div></details>`).join('');
          if(plan.groups.length&&!item.site&&(!receipt||receipt.hidden)){
            const line=document.createElement('small');
            line.textContent=development.describeImpact(development.impact(plan.groups));
            detail.prepend(line);
          }
        }catch(error){
          summary?.(0,0,true);
          $('#aiImpact').replaceChildren();
          detail.textContent='请核对勾选项。'+error.message;
          inspect.disabled=preview.disabled=accept.disabled=true;
        }
        recheck.disabled=inspect.disabled;
      }
      if(item.changes.some(c=>c.op==='set_palette')){
        inspect.textContent=item.changes.every(c=>c.op==='set_palette')?'配色预览':'交互预览';
        buttons.append(accept,inspect);
        if(item.changes.every(c=>c.op==='set_palette'))$('#aiCompare').hidden=true;
      }else buttons.append(accept,inspect,preview);
      refresh();
    }
    async function commitBatch(item){
        if(undo!==item||stamp()!==item.after||role!=='admin'||dirty||running())throw Error('页面已变化，请重新核对。');
        const pages=Object.fromEntries(item.groups.map(g=>[g.id,{schema:g.page,expectedVersion:g.version}]));
        document.body.inert=true;
        try{
          const result=await projectRequest('agent/save-batch',{pages,sourceVersions:item.sourceVersions,confirmed:true});
          for(const {id,page} of item.groups){
            publishedPages[id]=page;pageVersions.set(id,result.pages[id].version);
            (snapshots[id]??=[]).push({ver:result.pages[id].ver,time:result.pages[id].updatedAt,note:'项目提案',schema:structuredClone(page)});
            if(id===curPageId&&editMode)draftSchema=structuredClone(page);
            events?.postMessage(id);
          }
          undo=null;renderSidebarNav();renderCanvas();updateFloatChrome();
          desk.close();toast('已保存 '+item.groups.length+' 个开发页面。');
          await savedReview(item,item.job);
        }finally{document.body.inert=false;}
    }
    function staged(box,buttons,item){
      box.innerHTML='<b>跨页修改未保存</b><p>已保留恢复点。页面版本有变化时请重新审核。</p>';
      buttons.append(act('重试保存',()=>commitBatch(item),'btn primary'),act('隔离模拟',()=>simulate(item.groups,show),'btn'),act('撤销此次修改',async()=>{
        await decide(item,'undone');undo=null;badge();desk.close();toast('项目草稿已撤销。');
      },'btn'));
    }

    function show(keepRange=false,simple=false,annotation=''){
      panel(pending?.changes?.some(c=>c.op.endsWith('_master'))?'样式母版 · 修改预览':pending?.back?'快速搭建 · 方案预览':internal()?'AI 助手 · 修改提案':'Agent 接入',internal()?'确认后自动保存到开发版，不会发布。':'共享选定的画布结构与已启用的积木接口说明，30 分钟后到期。切换页面、关闭窗口或退出项目后停止共享。',
        '<div id="agentPanel"></div><div class="ws-line" id="agentButtons"></div>');
      const box=$('#agentPanel'),buttons=$('#agentButtons');
      if(!session){
        if(!keepRange)resetScope();
        if(simple){
          box.innerHTML=`<section class="cd-node"><b>允许外部 Agent 访问「${esc(activeSchema().name)}」吗？</b><p>${esc(rangeLabel())}</p>
            <p>共享选定范围的积木名称、布局、连线和可选数据源编号，不含台账记录和密钥。${access.shareBrief?'本次会附上项目记忆。':''}${access.shareProperties?'本次会附上文字与字段设置。':''}${access.appearanceOnly?'只允许调整外观。':''}离开页面或 30 分钟后失效。</p>
            <p>只想咨询请选「只读连接」。需要调整页面请选择「允许提案」，所有修改都由你审核。</p></section>`;
        }else{
          box.innerHTML=`<section class="cd-node"><b>${esc(activeSchema().name)}</b><p>共享积木名称、编号、类型、布局、连线和可选数据源编号。台账行、代码、接口配置及凭据不在共享范围内。</p></section>
          <label class="ws-option"><input type="checkbox" id="shareProjectPages">额外共享本项目页面目录（只读）</label>
          <small>包含已保存的页面名称、编号、分组、首页、隐藏状态及积木和连线数量。目录不会授权修改。</small><div class="cd-node" id="agentScope"></div>
          <label class="ws-option"><input type="checkbox" id="allowAgentChecks">允许在临时画布预演排版和业务（虚构记录，仅返回检查状态）</label>
          <small>最多预演四个已保存页面。只返回检查标记与尺寸变化，不含业务行或截图。不会自动提交或保存。</small>
          <p>支持 WorkBuddy、Codex 等 MCP 客户端。授权后可复制配置。仅连接可信的本机客户端。勾选共享的规范和模型摘要会提供给客户端。只读可检查结构，允许提案还可建议调整页面。审核确认后自动保存至开发版。</p>`;
          scopeOptions($('#agentScope'),true);
        }
        if(annotation){
          const label=document.createElement('label'),preview=document.createElement('textarea');
          label.textContent='授权后同时共享以下批注，画面与笔迹留在本机';
          preview.className='cd-memo';preview.readOnly=true;preview.rows=4;preview.value=annotation;
          label.append(preview);box.append(label);
        }
        for(const mode of ['read','propose'])buttons.append(act(mode==='read'?'只读连接':'允许提案',async()=>{
          const sharePages=!simple&&box.querySelector('#shareProjectPages').checked;
          box.inert=buttons.inert=true;
          try{
            if(access.shareBrief||access.shareResources||access.planData){
              const origin=curPageId,meta=await projectRequest('agent/context',{});
              if(!box.isConnected||!desk.open||origin!==curPageId)return;
              if(access.shareBrief&&context&&context.version!==meta.version)throw Error('项目记忆已更新，请重新打开核对。');
              if(access.modelIds.some(id=>!meta.models.some(m=>m.id===id&&m.revision===context?.models.find(old=>old.id===id)?.revision)))
                throw Error('所选模型已修改，请重新打开并确认。');
              context=meta;
            }
            const canvas=state();
            const allowChecks=!simple&&mode==='propose'&&box.querySelector('#allowAgentChecks').checked;
            const result=await projectRequest('agent/start',{mode,sharePages,allowChecks,confirmed:true,state:canvas,...(annotation?{annotation}:{})});
            if(!box.isConnected||!desk.open||state().revision!==canvas.revision){
              await projectRequest('agent/stop',{tab:result.tab});return;
            }
            session={...result,mode,sharePages,allowChecks,page:curPageId};badge();show();
          }finally{box.inert=buttons.inert=false;}
        },mode==='read'?'btn primary':'btn'));
        return;
      }
      const site=(item,staged)=>siteReview(box,buttons,item,staged).catch(e=>{if(box.isConnected)box.textContent=e.message;});
      if(pending){
        const item=pending;
        try{
          if(item.changes[0]?.op==='plan_demo'){
            const steps=item.changes[0].steps;
            const heading=document.createElement('b');heading.textContent='操作示教 · '+steps.length+' 步';box.append(heading);
            for(const step of steps){
              const page=getPage(step.page),block=page?.blocks.find(b=>b.id===step.table);
              infoRow(box,page?.name+' / '+block?.title,'预期 '+step.expected+' 条 · '+(step.metric||'记录数')+
                (step.minimum==null?'':' ≥ '+step.minimum)+' · '+step.selection.args.length+' 个条件');
            }
            buttons.append(act('查看示教草稿',async()=>{
              if(pending!==item||state().revision!==item.revision||dirty)throw Error('请先保存当前页面并重新核对。');
              await projectRequest('agent/review',{state:state(),changes:item.changes});
              await projectRequest('flows/demonstrations',{mode:'draft',case:{steps}});
              if(pending!==item||state().revision!==item.revision||!box.isConnected)throw Error('画布已变化。');
              await decide(item,'reviewed');
              await demoReview({steps});
            },'btn primary'));
          }else if(item.changes[0]?.op==='plan_site')site(item,false);
          else review(box,buttons,item);
        }catch(e){box.textContent=e.message;}
        if(internal()&&item.dev){
          const refine=act('补充要求',()=>item.dev.chat?openAIEntry():startDevelopment(item.dev.provider,'',item),'btn');
          refine.id='devRefine';buttons.append(refine);
        }
        if(item.back)buttons.append(act('返回调整',()=>{
          if(!internal()||pending!==item||state().revision!==item.revision)throw Error('方案已变化，请重新打开。');
          session=pending=null;badge();item.back();
        },'btn'));
        else buttons.append(act('拒绝提案',async()=>{
          const local=internal();
          await decide(item,'rejected');
          if(local)await assistant(item.dev?.chat?{entry:true}:{resume:true});else show();
        }));
      }else if(undo?.site){
        site(undo,true);
      }else if(undo?.groups){
        staged(box,buttons,undo);
      }else{
        const fn='canvasdesk-'+project.id.slice(0,10);
        const cfg=JSON.stringify({mcpServers:{[fn]:{type:'stdio',...session.config}}},null,2);
        const win=session.config.command.toLowerCase().endsWith('.exe');
        const quote=arg=>"'"+arg.replaceAll("'",win?"''":"'\\''")+"'";
        const command='codex mcp add '+fn+' -- '+[session.config.command,...session.config.args].map(quote).join(' ');
        box.innerHTML=`<section class="cd-node"><b>${esc(activeSchema().name)} · ${session.mode==='read'?'只读':'允许提案'}</b>
          <p>${session.sharePages?'已共享本项目页面目录，可调用 project_pages 只读查看。':'未共享目录。'}本次范围为${esc(rangeLabel())}${access.appearanceOnly?' · 仅改外观':''}${access.shareProperties?' · 已共享图文与字段配置':''}${access.shareBrief?' · 已共享项目规范':''}${access.shareResources?' · 已共享模型字段和流程名称':''}。在客户端的本机 MCP 设置中添加下方启动命令和参数。</p></section>
          <label>MCP 配置<textarea class="cd-memo" rows="4" readonly>${esc(cfg)}</textarea></label>
          <div id="agentCopy" class="ws-line"></div>
          <details><summary style="cursor:pointer">使用 Codex CLI</summary><p>核对命令后在本机${win?' PowerShell ':'终端'}执行一次，重新打开 Codex 会话。仅添加此项目的工具入口，授权仍由这里控制。</p>
          <textarea class="cd-memo" readonly rows="3">${esc(command)}</textarea></details>
          <small>例如，读取当前画布，为第一张表增加一个搜索框和命中条数卡片。</small>`;
        function copy(label,index){
          return act(label,async()=>{
            const field=box.querySelectorAll('textarea')[index];
            if(index)box.querySelector('details').open=true;
            field.select();
            try{await navigator.clipboard.writeText(field.value);}catch{if(!document.execCommand('copy'))throw Error('请手动复制选中的内容。');}
            toast('已'+label);
          },index?'btn':'btn primary');
        }
        workbuddy(box);
        $('#agentCopy').append(copy(lastProvider==='workbuddy'?'复制 WorkBuddy 配置':'复制 MCP 配置',0),copy('复制 Codex 命令',1));
      }
      if(!internal())buttons.append(act('断开连接',stop));
    }
    badge();
    window.addEventListener('pagehide',()=>{
      if(session?.tab)fetch(apiUrl('/api/v1/agent/stop'),{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({tab:session.tab})}).catch(()=>{});
      checked=session=pending=undo=null;badge();
    });
    setInterval(sync,1500);
  }
