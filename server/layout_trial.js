  // An inert copy of the running page owns all the transient presentation state.
  function setupLayoutTrial(host){
    const launch=act('',openLayoutTrial,'nav-item');
    launch.id='layoutTry';launch.title='排版试看';
    launch.innerHTML=glyph('panel',18)+'<span>排版试看</span>';
    launch.setAttribute('aria-label',launch.title);
    launch.setAttribute('aria-haspopup','dialog');
    host.append(launch);
    const style=document.createElement('style');
    style.textContent=`
      #layoutTrial{width:min(96vw,1760px);max-width:none;height:93dvh;max-height:none;overflow:hidden;
        border:0;padding:0;margin:auto;background:var(--surface);color:var(--ink);border-radius:20px;
        font:inherit;font-size:13px;box-shadow:0 24px 90px #11294436;--lt-fill:color-mix(in srgb,var(--accent) 9%,var(--surface))}
      #layoutTrial::backdrop{background:#111d304d;backdrop-filter:blur(5px)}
      #layoutTrial[open]{display:grid;grid-template-rows:auto minmax(0,1fr) auto}
      #layoutTrial :is(header,footer){display:flex;align-items:center;flex-wrap:wrap;gap:10px;padding:13px 18px}
      #layoutTrial strong{font-size:15px;letter-spacing:.02em;margin-right:4px}
      #layoutTrial :is(button,select){color:inherit;cursor:pointer;font-size:12px;white-space:nowrap}
      #layoutTrial select{min-width:0;max-width:100%;border-radius:9px;background:var(--surface-alt);padding:7px 9px;border:0}
      #layoutTrial select[name=page]{width:clamp(115px,15vw,220px);text-overflow:ellipsis}
      #layoutTrial .lt-switch{display:flex;gap:2px;padding:3px;background:var(--surface-alt);border-radius:10px}
      #layoutTrial .lt-switch button{background:transparent;padding:5px 12px;border-radius:8px;border:0}
      #layoutTrial .lt-switch [aria-pressed=true]{background:var(--surface);color:var(--accent);box-shadow:0 1px 3px #0b254118;font-weight:600}
      #layoutTrial .lt-switch button:hover{color:var(--accent)}
      #layoutTrial .lt-end{margin-left:auto}
      #layoutTrial .lt-body{display:grid;min-height:0;grid-template-columns:clamp(234px,21vw,308px) minmax(0,1fr)}
      #layoutTrial .lt-stage{background:color-mix(in srgb,var(--muted) 14%,var(--surface));display:flex;overflow:auto;
        min-width:0;position:relative;padding:18px;border-radius:14px;margin-right:12px}
      #layoutTrial .lt-proof{position:relative;margin:auto;flex-shrink:0;box-shadow:0 8px 30px #203d5b1e;overflow:hidden;background:var(--surface)}
      #layoutTrial iframe{transform-origin:0 0;border:0;display:block;pointer-events:none}
      #layoutTrial aside{padding:6px 19px 14px;display:flex;flex-direction:column;gap:17px;overflow:auto}
      #layoutTrial .lt-sub{font-weight:600;display:flex;align-items:center;justify-content:space-between;gap:4px}
      #layoutTrial .lt-grids{display:grid;grid-template-columns:1fr 1fr;gap:9px}
      #layoutTrial #ltMore{margin-top:-12px;align-self:center;padding:4px 12px}
      #layoutTrial details summary{cursor:pointer;font-size:12px;color:var(--muted)}
      #layoutTrial details small{display:block;padding:6px 0}
      #layoutTrial [data-structure]{padding:5px 5px 6px;background:var(--surface-alt);border:1.5px solid transparent;border-radius:11px}
      #layoutTrial [data-structure]:hover{background:var(--lt-fill)}
      #layoutTrial [data-structure][aria-pressed=true]{border-color:var(--accent);color:var(--accent);background:var(--lt-fill)}
      #layoutTrial .ws-diagram{margin:0 0 5px;border:0;aspect-ratio:2.1}
      #layoutTrial label{display:grid;gap:7px;font-size:12px;font-weight:500}
      #layoutTrial label.lt-slider{grid-template-columns:44px 1fr 40px;align-items:center;gap:6px}
      #layoutTrial input{min-width:0;max-width:100%;width:100%;accent-color:var(--accent);margin:0}
      #layoutTrial output{text-align:right;font-variant-numeric:tabular-nums;color:var(--muted)}
      #layoutTrial :is(small,[role=status]){color:var(--muted);font-size:12px;line-height:1.55}
      #layoutTrial [role=status]{flex:1;min-width:130px}
      #layoutTrial .primary{color:white;background:var(--accent)}
      #layoutTrial .lt-reset{background:none;color:var(--accent);border:none}
      @media(max-width:850px){#layoutTrial :is(header,footer){padding:10px;gap:6px}
        #layoutTrial .lt-switch button{padding:5px 8px}#layoutTrial .lt-stage{margin-right:8px;padding:10px}}
      @media(max-width:650px){#layoutTrial .lt-body{grid-template-columns:1fr;grid-template-rows:minmax(0,1fr) minmax(140px,32%)}
        #layoutTrial aside{padding:10px 14px}#layoutTrial .lt-stage{grid-row:1;margin:0 8px}#layoutTrial .lt-grids:has(+[aria-expanded=true]){grid-template-columns:repeat(3,1fr)}}
    `;
    document.head.append(style);
  }

  function openLayoutTrial(){
    if($('#layoutTrial'))return;
    const menu=appMenu().filter(m=>!m.hidden);
    if(!menu.length)return toast('先添加一个可见的项目页面。');
    const pages=new Map(menu.map(m=>[m.id,structuredClone(m.id===curPageId?activeSchema():publishedPages[m.id])]));
    const original=structuredClone(appConfig),grid=getComputedStyle($('#canvasGrid'));
    const spacing=projectSpacing()||{x:parseInt(grid.columnGap)||12,y:parseInt(grid.rowGap)<=32?parseInt(grid.rowGap):12};
    const base={layout:original.layout,theme:original.theme,density:original.density,...spacing,
      opacity:original.transparency==='reduce'?0:original.glassAmount||30};
    const sizes={desktop:[1440,900],tablet:[768,1024],phone:[390,844]};
    const range=(name,label,max,unit,step=1)=>`<label class="lt-slider">${label}<input name="${name}" type="range" min="0" max="${max}" step="${step}" value="${base[name]}" aria-label="${label}"><output data-unit="${unit}"></output></label>`;
    const dlg=document.createElement('dialog');
    dlg.id='layoutTrial';dlg.dataset.cdSurface='floating';dlg.setAttribute('aria-labelledby','ltTitle');
    dlg.innerHTML=`<header><strong id="ltTitle">排版中心</strong>
      <select name="page" aria-label="试看页面">${options(menu.map(m=>[m.id,m.label]),curPageId)}</select>
      <div class="lt-switch" aria-label="设备尺寸"><button data-size="desktop">桌面</button><button data-size="tablet">平板</button><button data-size="phone">手机</button></div>
      <button class="btn xs" id="ltScale" title="切换适应窗口或原始尺寸"></button>
      <div class="lt-switch lt-end"><button data-look="before">原样</button><button data-look="after">试看</button></div>
      <button class="icon-btn" id="ltClose" aria-label="关闭排版中心">${glyph('close')}</button></header>
      <div class="lt-body">
      <aside><div class="lt-sub">导航布局<button class="lt-reset">还原全部</button></div>
      <div class="lt-grids" id="ltChoices">${Object.entries(layouts).map(([id,[name,tip]])=>`<button data-structure="${id}" title="${tip}">${diagram(id)}${name}</button>`).join('')}</div>
      <button id="ltMore" aria-controls="ltChoices" class="lt-reset"></button>
      <label>项目主题<select name="theme">${options(APPEARANCE_PRESETS.map(p=>[p.id,p.name]),base.theme)}</select></label>
      <label>内容密度<select name="density">${opt(densityNames,base.density)}</select></label>
      ${range('x','横间距',32,' px')}${range('y','纵间距',32,' px')}${range('opacity','透明度',45,'%',5)}
      <details><summary>试看说明</summary><small>仅调整项目外观，保留页面内容与连接。外部组件请在运行页核对。</small></details></aside><div class="lt-stage"><div class="lt-proof"></div></div></div>
      <footer><span role="status" aria-live="polite"></span><button class="btn" id="ltCancel">取消</button>
      <button class="btn primary" id="ltApply" disabled>应用到${trial?'草稿':'项目'}</button></footer>`;
    const find=sel=>dlg.querySelector(sel),all=sel=>dlg.querySelectorAll(sel);
    const showChoices=foldLayouts(find('#ltChoices'),find('#ltMore'),4);
    const box=find('.lt-proof'),stage=find('.lt-stage'),status=find('[role=status]'),apply=find('#ltApply');
    const value=k=>find(`[name=${k}]`).value;
    let frame,state={...base},device='desktop',look='after',fit=true,waiting,paint,busy=false,problem='';
    function delta(){
      const changes={};
      for(const key of ['layout','theme','density'])if(base[key]!==state[key])changes[key]=state[key];
      if(changes.theme){changes.palette={};changes.colorSet=undefined;}
      if(state.x!==base.x||state.y!==base.y)changes.spacing={x:state.x,y:state.y};
      if(state.opacity!==base.opacity){
        changes.transparency=state.opacity?'custom':'reduce';
        if(state.opacity)changes.glassAmount=state.opacity;
      }
      return changes;
    }
    function draw(){
      const [w,h]=sizes[device],style=getComputedStyle(stage),pad=2*parseFloat(style.paddingLeft);
      const ratio=fit?Math.max(.03,Math.min(1,(stage.clientWidth-pad)/w,(stage.clientHeight-pad)/h)):1;
      frame.style.cssText=`width:${w}px;height:${h}px;transform:scale(${ratio})`;
      box.style.width=Math.floor(w*ratio)+'px';box.style.height=Math.floor(h*ratio)+'px';
      find('#ltScale').textContent=fit?`适应 ${Math.round(ratio*100)}%`:'100%';
    }
    function sync(){
      for(const [key,value] of [['size',device],['look',look],['structure',state.layout]])
        all(`[data-${key}]`).forEach(b=>b.setAttribute('aria-pressed',b.dataset[key]===value));
      showChoices();
      all('aside [name]').forEach(el=>{el.value=state[el.name];if(el.type==='range'){
        const out=el.nextElementSibling;
        out.textContent=el.name==='opacity'&&state.opacity===base.opacity&&!['reduce','custom'].includes(original.transparency)?'自动':el.value+out.dataset.unit;
      }});
      const changes=delta(),changed=Object.keys(changes).length>0;
      apply.disabled=busy||!frame?.cdReady||!!problem||!changed||look==='before';
      const [w,h]=sizes[device];
      status.textContent=problem||(!frame?.cdReady?'正在载入页面…':`${w} × ${h}　${look==='before'?'正在查看原样':!changed?'调整布局或参数，即时试看':changes.theme&&(original.colorSet||Object.keys(original.palette||{}).length)?'切换主题会替换自定义配色':'试看中 · 应用后对项目所有页面生效'}`);
      cancelAnimationFrame(paint);
      if(frame?.cdReady)paint=requestAnimationFrame(()=>frame.cdApplyTrial?.(look==='before'?{}:changes));
    }
    function loadPage(){
      clearInterval(waiting);cancelAnimationFrame(paint);
      problem='';frame=document.createElement('iframe');frame.inert=true;
      frame.cdLayoutTrial=true;frame.cdReview=pages.get(value('page'));frame.title='项目排版试看';
      if(trial)frame.cdPlan={...original,menu};
      frame.src=location.pathname.replace(/\/edit\/?$/,'/run')+'#layout-review';
      box.replaceChildren(frame);draw();sync();
      let attempts=0;
      waiting=setInterval(()=>{
        if(!frame.cdReady&&!frame.cdUnavailable&&++attempts<250)return;
        clearInterval(waiting);
        if(!frame.cdReady||!frame.cdApplyTrial)problem='页面暂时不可用，请检查数据源或切换页面。';
        sync();
      },60);
    }
    // Let users inspect tall mobile pages without enabling interactions in the copy.
    stage.addEventListener('wheel',event=>{
      if(!fit||!frame.cdReady||event.ctrlKey||event.metaKey)return;
      const scroll=frame.contentDocument?.querySelector('#canvasScroll');
      if(!scroll||scroll.scrollHeight<=scroll.clientHeight)return;
      scroll.scrollTop+=event.deltaY*(event.deltaMode===1?16:1);
      event.preventDefault();
    },{passive:false});
    function close(){if(!busy)dlg.close();}
    function choose(key,v){state[key]=v;look='after';sync();}
    all('[data-size]').forEach(b=>b.onclick=()=>{device=b.dataset.size;draw();sync();});
    all('[data-structure]').forEach(b=>b.onclick=()=>choose('layout',b.dataset.structure));
    all('[data-look]').forEach(b=>b.onclick=()=>{look=b.dataset.look;sync();});
    all('aside [name]').forEach(el=>el.oninput=()=>choose(el.name,el.type==='range'?el.valueAsNumber:el.value));
    find('.lt-reset').onclick=()=>{state={...base};look='after';sync();};
    find('select[name=page]').onchange=loadPage;
    find('#ltScale').onclick=()=>{fit=!fit;draw();};
    find('#ltCancel').onclick=find('#ltClose').onclick=close;
    dlg.oncancel=e=>{if(busy)e.preventDefault();};
    const observer=new ResizeObserver(draw);
    dlg.onclose=()=>{clearInterval(waiting);cancelAnimationFrame(paint);observer.disconnect();dlg.remove();};
    apply.onclick=async()=>{
      if(apply.disabled||busy)return;
      if(JSON.stringify(original)!==JSON.stringify(appConfig))return void(status.textContent='项目设置已改变，请重新打开试看。');
      busy=true;apply.disabled=true;
      try{await saveApplication(delta());dlg.close();}
      catch(e){busy=false;apply.disabled=false;status.textContent=e.message;}
    };
    document.body.append(dlg);dlg.showModal();loadPage();observer.observe(stage);
  }
