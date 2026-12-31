// Only the small same-origin desktop frame has a lessonHost. The frame never
// clicks workspace controls. A selector means "panel ready", @ means a result.
function lessonCoach(live, $, playFrom, video, lesson) {
  const doc=window.frameElement.ownerDocument, box=window.frameElement.parentElement;
  const table='[data-block-type="fin-grid"]', tools='[data-block-type="toolbar"]';
  const lib='.cd-pick-preview[data-kind="fin-grid"]', fields='#fieldDlg[open]';
  const match='#wirePanel [aria-label="匹配字段"]', plus=tools+':has([data-search-id]) .cd-port.port-left';
  const asset='[data-asset-entry]', style='#assetStudio:not([hidden])', grid='#canvasGrid';
  const addPage='#newCanvasDlg[open] .tpl-card';
  const plans={
    create:[
      [0,'点左上角项目名称，选择新建项目。','#wsCreate|#wsProject','[name=project]'],
      [2.14,'填写名称，选存储方式，核对后亲自创建。','[name=project]|#wsApply','@created'],
      [6.74,'新建画布，填写名称并选择空白画布。',addPage+'|#newPageBtn','@page']
    ],
    drop:[
      [0,'在左侧打开积木库，选择「数据表格」。','.cd-lib-item[data-add="fin-grid"]|#sideLibraryBtn',lib],
      [1.87,'选择要连接的台账。',lib+' select[aria-label="选择连接"]|'+lib+' .cd-pick-head button','@sourcePicked'],
      [3.51,'拖动「加入画布」到画布空白处。',lib+' .cd-pick-add','@added:fin-grid','#canvasScroll'],
      [5.9,'点表格上的「样式与交互」。',table+' '+asset,style],
      [7.3,'从样式库拖一张样式卡到表格。','#assetStudio .as-card','@styled',table]
    ],
    move:[
      [0,'拖动表格底边，调整高度。',table+' .cd-resize-s','@resize'],
      [1.99,'点组合 → 交互与流程 → 交互工具栏，加入画布。','.cd-pick-preview[data-kind=toolbar] .cd-pick-add|#cdPicker|[data-dock-tab=combo]','@added:toolbar'],
      [4.78,'收起面板，把工具栏把手拖到表格上沿。',tools+' .block-drag-handle','#snapConfirmDlg[open]',table],
      [6.59,'核对位置，选择贴边组合。','#snapDockBtn','@docked']
    ],
    fields:[
      [0,'打开表格右上角的「字段排版」。','.field-layout-btn',fields],
      [2,'取消勾选一个普通列，例如负责主体。',fields+' [aria-label="显示负责主体"]:checked:enabled|'+fields+' [data-zone=none] input[type=checkbox]:enabled:checked','@hide'],
      [3.83,'拖一行普通列到上面的「左侧冻结列」。','[data-zone=none] .blk-item:has([aria-label="显示计划规模"]:checked)|[data-zone=none] .blk-item:has(:checked)','@pin','[data-zone=left]'],
      [6.28,'确认列顺序后，点击「应用列排版」。','#fieldSaveBtn','@applied']
    ],
    wire:[
      [0,'进入搭建画布，点底栏「连线」。','#dockWireBtn','#dockWireBtn[aria-pressed=true]'],
      [1.92,'把带搜索框的工具栏侧边加号拖到表格。',plus,'#wirePanel .wl-list[data-kind=search]|'+match,table],
      [4.12,'选择「搜索目标表」。','#wirePanel .wl-list[data-kind=search]',match],
      [5.17,'选择要匹配的字段。保留原值可跳过。',match,'@matched'],
      [6.35,'确认目标表和匹配字段，点「应用」。','#wirePanel button.primary','@linked'],
      [7.09,'核对草稿后，点「完成」退出搭建。','#toggleEditBtn','@saved'],
      [8.27,'在刚连接的搜索框输入关键词，检查结果。','input[data-search-id]:enabled:not([readonly])','@searched']
    ],
    reuse:[
      [0,'在搭建模式下点组合顶部「保存组合」。','.cd-block-group button~保存组合','#compositionDlg[open]'],
      [1.5,'命名并核对参数，确认保存组合。','#compositionDlg button~确认保存','@savedGroup'],
      [3.93,'新建另一张空白画布。',addPage+'|#newPageBtn','@page'],
      [6.4,'打开组合 → 交互与流程 → 我的组合。','#cdPicker|[data-dock-tab=combo]','.composition-item'],
      [8.82,'配置并插入，确认数据源后插入副本。','button~插入副本|button~配置并插入','@inserted'],
      [12.57,'检查新副本后点「完成」。','#toggleEditBtn','@saved']
    ],
    code:[
      [0,'从代码 → 自定义代码加入空白代码块。','.cd-pick-add|#cdPicker|[data-dock-tab=code]','#sfBody .ai-assist-row|#pyAstCheck'],
      [4.5,'打开 Python，检查代码后手动热更新。','#pyAstCheck|#sfBody .code-subtab~Python','@python'],
      [9.02,'切回 JS，输入需求。调用 AI 前请检查内容。','#sfBody .ai-assist-row input|#sfBody .code-subtab~JS','@generated'],
      [14.72,'审阅生成的代码后再运行并热更新。','#sfBody .sf-row button.primary','@updated'],
      [16.15,'点「完成」退出搭建。','#toggleEditBtn','@saved'],
      [16.96,'搜索并勾选一行示例记录。',grid+' tbody input[type=checkbox]',grid+' tbody input[type=checkbox]:checked'],
      [19.5,'点击示例按钮并确认试算，等待后台返回。','[data-block-type=custom-code] iframe','@calculated']
    ],
    publish:[
      [0,'保存页面，在项目右上角打开发布。','#wsPublish','[name=mode]'],
      [1.91,'选择数据范围，仔细阅读提示后再勾选确认。','[name=mode]|[name=agree]','[name=agree]:checked'],
      [6.46,'仅在确定要创建真实版本时手动确认发布。','#wsApply','@released']
    ],
    menu:[
      [0,'进入左侧「菜单管理」。','#deskMenu','#wsMenu'],
      [3,'编辑名称、分组或首页。','#wsMenu input[data-key=label]|#wsMenu','@menuEdit'],
      [6,'核对导航顺序和首页后保存。','#wsApply','@menuSaved']
    ],
    template:[
      [0,'点底部「模板」，选择起始模板。','#cdPicker|[data-dock-tab=templates]','.cd-pick-preview[data-kind=template]|'+addPage],
      [3,'点「使用此模板新建」。','.cd-pick-add',addPage],
      [6,'输入新画布名，确认模板后创建。',addPage,'@page']
    ],
    source:[
      [0,'从左侧数据源打开外部 HTTP 接口。','.ds-tab~HTTP|#deskSources','#restUrl'],
      [3,'填入获授权的地址，手动测试接口。','#restUrl|#restTestBtn','@tested'],
      [6,'核对数据和权限后，手动注册并拉取。','#restSaveBtn','@registered']
    ],
    cell:[
      [0,'在非搭建模式双击允许行内编辑的单元格。','.fg-cell-editable','.fg-cell-editable input|.fg-cell-editable select'],
      [3,'修改值并按回车暂存，Esc 可取消。','.fg-cell-editable input|.fg-cell-editable select','@staged'],
      [6,'核对所有暂存修改。确认写入才点提交入库。','#fgCommitBtn','@committed']
    ],
    action:[
      [0,'从样式与交互打开动作库。','[data-library=action]|'+asset,'#hintDelay'],
      [3,'选择悬停等待时间，输入说明文字。','#hintDelay|#hintText','@hint'],
      [6,'点「应用到当前对象」，保存后悬停验证。','#actionApply','@actionSet']
    ],
    style:[
      [0,'在积木上打开「样式与交互」。',asset,style],
      [3,'把样式卡拖到同类型积木上。','#assetStudio .as-card','@styled',grid+' .c-block'],
      [6,'打开动效库，拖入动效。未挂载时可跳过。','#assetStudio [data-library=motion][aria-pressed=false]|#assetStudio [data-motion-preset]','@motion',grid+' .c-block']
    ],
    mount:[
      [0,'打开左侧组件管理。','#deskComponents','#mountDlg[open]'],
      [3,'选择本机库或文件夹，只挂载可信来源。','#mountLocal|#mountChoose','@mounted'],
      [6,'核对已挂载来源，关闭后回积木库查看。','#mountDlg [data-close]','@mountClosed']
    ],
    graph:[
      [0,'打开中台设计 → 关系图，点击编辑关系。','#backendActions button~编辑关系|#backendTabs button~关系图|#deskBackend','.cg-card'],
      [3,'把数据表的输出端拖到页面输入端。','.cg-chosen[data-kind=table] > .cg-out|.cg-card[data-kind=table] > .cg-out','#cgInspector button.primary','.cg-card[data-kind=page] .cg-in'],
      [6,'选择绑定位置，核对影响后手动保存。','#cgInspector button.primary','@graphSaved']
    ]
  };

  const controls=document.createElement('div');
  controls.innerHTML=`<div class="coachModes"><button id="follow">跟我操作</button><button id="watch">自由观看</button></div>
    <section id="coach" aria-live="polite">
      <div><b id="count"></b><span id="state"></span></div>
      <p id="instruction"></p>
      <div id="lessonScope" hidden>
        <select id="lessonTable" aria-label="选择教学表格"></select><span id="basis"></span>
        <button id="fromStart">从头学</button>
      </div>
      <nav><button id="prevStep">上一步</button><button id="locate">定位</button><button id="replayStep">重播</button><button id="skip">跳过</button></nav>
    </section>`;
  $('miniSteps').before(controls);
  const layer=doc.createElement('div');
  layer.className='cd-coach';layer.setAttribute('aria-hidden','true');
  layer.innerHTML='<svg width="100%" height="100%"><path fill="none" stroke="#2475ea" stroke-width="2.5" stroke-dasharray="6 6"/></svg><i></i><i></i>';
  const marks=layer.querySelectorAll('i');
  let plan,limit=Infinity,waiting=false,flash=0,interval;
  const active=()=>live.guided&&!box.classList.contains('compact')&&box.isConnected&&!box.inert;
  const clear=()=>layer.remove();
  function find(options){
    if(!options)return;
    for(const sel of options.split('|')){
      const [q,label]=sel.split('~');
      const root=box.parentElement;
      if(root.matches(q))return root;
      for(const el of root.querySelectorAll(q)){
        if(el.getClientRects().length&&(!label||el.textContent.includes(label)))return el;
      }
    }
  }
  function refresh(){
    if(!active()||!plan||live.context?.choose||live.key!==lesson().key)return clear();
    if(live.context?.tables)$('lessonTable').disabled=live.context.tables.length===1||!!box.closest('dialog');
    const item=plan[live.step];
    if(!item)return clear();
    const [,message,source,result,dest]=item;
    if(!result.startsWith('@')&&find(result))return advance();
    let a=find(source),b=find(dest);
    const action=!a&&source.split('|').find(q=>/^#(newPageBtn|sideLibraryBtn|deskMenu|deskSources|deskComponents|deskBackend)$/.test(q));
    const button=action&&box.parentElement.querySelector(action);
    const alias=button&&'[data-shortcut="'+button.id+'"]';
    if(alias)a=find(alias);
    const entry=button&&!a&&(button.matches('.rail-muted')?box.parentElement.querySelector(alias):button);
    const group=entry&&entry.closest('.desk-fold')?.querySelector('summary');
    const hidden=button&&!a&&!group;
    if(hidden)a=find('#prefsBtn');
    if(group)a=group.getClientRects().length?group:find('#deskBrand');
    if(live.connection&&result==='@searched')a=find('input[data-search-id="'+CSS.escape(live.connection)+'"]:enabled:not([readonly])');
    if(live.context?.table){
      const target='.c-block[data-block-id="'+CSS.escape(live.table)+'"]';
      if(source==='.field-layout-btn')a=find(target+' '+source);
      if(dest===table)b=find(target);
      if(source===plus&&live.context.bar)a=find('[data-block-id="'+CSS.escape(live.context.bar)+'"] .cd-port.port-left');
    }
    const block=live.table||find('#asTargetBar select')?.value.split('/')[0];
    if(block&&['style','drop'].includes(live.key)){
      const card=find('.c-block[data-block-id="'+CSS.escape(block)+'"]');
      if(source===table+' '+asset)a=card?.querySelector(asset);
      if(dest)b=card;
    }
    const fallback=!a&&!find('.c-block.is-editing')&&['move','wire','reuse','style','action','template','code'].includes(live.key)&&find('#toggleEditBtn');
    const nodes=[a||fallback||null,b];
    const rects=nodes.map(el=>el?.getBoundingClientRect());
    if(layer.parentElement!==box.parentElement)box.parentElement.append(layer);
    const centers=rects.map((r,i)=>{
      const mark=marks[i];
      mark.hidden=!r;
      if(!r)return;
      const w=doc.documentElement.clientWidth,h=doc.documentElement.clientHeight;
      let left=Math.max(5,r.left),top=Math.max(5,r.top),right=Math.min(w-5,r.right),bottom=Math.min(h-5,r.bottom);
      if(i&&['drop','style'].includes(live.key)){
        for(const float of [find('#studioFloat'),find('#assetStudio'),box]){
          const p=float?.getBoundingClientRect();
          if(!p||p.top>=bottom||p.bottom<=top)continue;
          if(p.left>left+65)right=Math.min(right,p.left-10);
          else if(p.right<right-65)left=Math.max(left,p.right+10);
        }
      }
      for(let el=nodes[i].parentElement;el&&el!==doc.body;el=el.parentElement){
        const style=parent.getComputedStyle(el);
        if(style.overflow!=='visible'){
          const p=el.getBoundingClientRect();
          left=Math.max(left,p.left);top=Math.max(top,p.top);right=Math.min(right,p.right);bottom=Math.min(bottom,p.bottom);
        }
        // A fixed flyout extends beyond the toolbar's scroll viewport.
        if(style.position==='fixed')break;
      }
      if(right<=left||bottom<=top){mark.hidden=true;return;}
      mark.style.cssText=`left:${left-4}px;top:${top-4}px;width:${right-left+8}px;height:${bottom-top+8}px`;
      return [(left+right)/2,(top+bottom)/2];
    });
    const [from,to]=centers;
    const path=layer.querySelector('path');
    path.setAttribute('d',a&&from&&to?`M${from} Q${(from[0]+to[0])/2},${Math.max(10,(from[1]+to[1])/2-55)} ${to}`:'');
    if(from)live.avoid(rects[0]);
    const offscreen=a&&!from||b&&!to;
    const status=!a||dest&&!b?'等待目标':offscreen?'请点定位':waiting?'等你操作':'操作示意';
    const missing={wire:'请准备含搜索框的工具栏和一张表格。',fields:'请打开已有字段的表格排版。',cell:'需要允许行内编辑的表格。',graph:'需要项目管理权限和可连接的数据表、页面。',drop:'请先打开积木库并选中数据表格。'};
    const hint=fallback&&!find('.c-block.is-editing')&&live.key!=='cell'?'先进入搭建画布。':missing[live.key]||'请打开对应面板，或先自由观看。';
    $('locate').disabled=!nodes[0]&&!b;
    $('locate').onclick=()=>((from&&!to?b:null)||nodes[0]||b)?.scrollIntoView({block:'center',inline:'center'});
    const write=(id,s)=>{if($(id).textContent!==s)$(id).textContent=s;};
    write('state',performance.now()<flash?'✓ 已完成上一步':status);
    const advice=live.context?.bind?'请在有管理权限的项目开发页操作。':hint;
    write('instruction',hidden?'工具已隐藏，请在「偏好 → 自定义工具栏」恢复显示。':group?(a===group?'先点左侧「'+group.getAttribute('aria-label')+'」。':'先点左上角图标展开工具栏。')+message:!a&&result==='@searched'&&find('.c-block.is-editing')
      ?'请先核对改动并退出搭建，再测试搜索。':(!a||dest&&!b?advice:'')+message);
  }
  function show(n,play=true){
    live.step=n;clear();waiting=false;
    const end=n===plan.length;
    live.finished=end;
    $('coach').dataset.step=n;
    $('prevStep').disabled=n===0;
    $('skip').textContent=end?'再练一次':'跳过';
    $('locate').disabled=end;
    $('replayStep').disabled=end;
    $('count').textContent=lesson().label+' · '+Math.min(n+1,plan.length)+' / '+plan.length;
    if(end){
      live.hold=null;
      video.pause();
      $('state').textContent=live.skips.length?'演示结束':'✓ 操作完成';
      $('instruction').textContent=live.skips.length?'跳过了 '+live.skips.length+' 步。可返回补练或选择其他章节。':'本节已完成。可切换章节，或在当前画布继续操作。';
      return;
    }
    const start=plan[n][0];limit=(plan[n+1]?.[0]??lesson().seconds)-.055;
    if(play)playFrom(start);
    refresh();
  }
  function advance(skip=false){
    if(skip)live.skips.push(live.step);
    else flash=performance.now()+750;
    let next=live.step+1;
    if(live.key==='fields'){
      if(next===1&&live.context?.hidden)next++;
      if(next===2&&live.context?.pinned)next++;
    }
    show(next);
  }
  function hit(event,value,tableId){
    if(tableId&&live.context?.table&&tableId!==live.table)return;
    if(!active()||!plan||live.context?.choose||live.key!==lesson().key)return;
    // A rapid selection can complete an opening step before the next paint.
    if(plan[live.step]&&!plan[live.step][3].startsWith('@'))refresh();
    if(event==='connected'&&live.key==='wire'&&live.step===1){
      live.connection=value;show(plan.findIndex(row=>row[3]==='@saved'));return;
    }
    if(plan[live.step]?.[3]!=='@'+event)return;
    if(event==='added:fin-grid')live.table=value;
    if(event==='linked')live.connection=value;
    if(event==='searched'&&live.connection&&value!==live.connection)return;
    advance();
  }
  function reset(){
    clear();clearInterval(interval);
    plan=plans[lesson().key];flash=0;
    $('follow').setAttribute('aria-pressed',String(live.guided));
    $('watch').setAttribute('aria-pressed',String(!live.guided));
    document.body.classList.toggle('guiding',live.guided);
    $('coach').hidden=!live.guided;
    $('timeline').disabled=live.guided;
    live.hold=live.guided?({move:['reuse'],reuse:['create'],template:['create'],drop:['style'],action:['style']})[lesson().key]:null;
    const ctx=live.guided&&live.context;
    document.body.classList.toggle('choosing',!!ctx?.choose);
    box.classList.toggle('choosing',!!ctx?.choose);
    $('lessonScope').hidden=!ctx?.tables;
    $('scene')?.toggleAttribute('data-bind',!!ctx?.bind);
    if(!live.guided)return;
    if(ctx?.tables){
      const select=$('lessonTable');
      select.replaceChildren(...ctx.tables.map((t,i)=>new Option((i+1)+' · '+t.title,t.id)));
      if(ctx.choose)select.prepend(new Option('选择一张表格…',''));
      select.value=ctx.table||'';
      select.disabled=ctx.tables.length===1||!!box.closest('dialog');
      select.title=select.selectedOptions[0]?.textContent||'';
      $('basis').textContent=ctx.why||'';
      if(ctx.choose){
        video.pause();
        $('coach').dataset.step='choose';
        $('count').textContent='当前画布有 '+ctx.tables.length+' 张表';
        $('instruction').textContent='选择要练习的表格，小窗会从还没完成的步骤开始。';
        $('state').textContent='';
        return;
      }
      // The host re-reads the saved binding when this dialog closes, including on cancel.
      if(ctx.bind)plan=[
        [0,'点击表格上的「配置数据源」。','.c-block[data-block-id="'+CSS.escape(ctx.table)+'"] button~配置数据源','#cgSource'],
        [3,'选择要绑定的已有数据源。','#cgSource','#cgSource:valid'],
        [6,'核对表格、数据源和未保存的改动，确认后保存并绑定。','#wsApply','@bound']
      ];
    }
    show(Math.min(live.step,plan.length));
    interval=setInterval(refresh,120);
  }
  $('lessonTable').onchange=e=>live.choose(e.target.value);
  $('fromStart').onclick=()=>live.open('drop');
  $('watch').onclick=()=>{live.mode(false);reset();playFrom(0)};
  $('follow').onclick=()=>{live.mode(true);if(live.context)live.choose(live.table);else live.open(lesson().key)};
  $('skip').onclick=()=>live.step===plan.length?live.open(lesson().key):advance(true);
  $('prevStep').onclick=()=>{flash=0;live.skips=live.skips.filter(i=>i<live.step-1);show(live.step-1)};
  $('replayStep').onclick=()=>show(live.step);
  function input(e){
    if(e.target.closest('#wsMenu'))hit('menuEdit');
    if(e.target.matches('#hintText,#hintDelay')&&find('#hintDelay')?.value!=='0'&&find('#hintText')?.value.trim())hit('hint');
  }
  function dispose(){
    clearInterval(interval);clear();
    doc.removeEventListener('input',input,true);
    doc.removeEventListener('change',input,true);
    if(live.hit===hit)live.hit=null;
  }
  live.dispose?.();
  Object.assign(live,{hit,clear,dispose});
  doc.addEventListener('input',input,true);
  doc.addEventListener('change',input,true);
  window.addEventListener('pagehide',dispose,{once:true});
  return {reset,
    tick(t){
      if(!live.guided||!plan||!plan[live.step]||t<limit)return false;
      video.pause();video.currentTime=lesson().start+limit;waiting=true;refresh();return true;
    },
    replay(){
      if(!live.guided)return false;
      if(!plan[live.step])live.open(lesson().key);
      else show(live.step);
      return true;
    }
  };
}
