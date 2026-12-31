  // One-hop exploration of the saved bindings, not a trace of runtime traffic.
  function projectGraph(report,data,filter,bar,list,go,edit,workspace){
    const nodes=new Map(), edges=[];
    const kinds={table:'数据表',page:'页面',flow:'流程',action:'动作'};
    function node(kind,id,name){
      const key=kind+':'+id;
      if(!nodes.has(key))nodes.set(key,{kind,id,name:name||id,key,refs:[]});
      return nodes.get(key);
    }
    for(const [id,name] of Object.entries(report.models))node('table',id,name);
    for(const [id,name] of Object.entries(report.pages))node('page',id,name);
    for(const f of data.flows)node('flow',f.id,f.name);
    if(workspace){
      for(const [id,name] of Object.entries({...report.sources,...report.adapters}))node('table',id,name);
    }
    if(filter&&Object.hasOwn(report.adapters,filter))node('table',filter,report.adapters[filter]);
    if(filter&&Object.hasOwn(data.services,filter))node('action',filter,data.services[filter]);
    for(const l of report.links){
      const owner=l.page?node('page',l.page,l.name):node('flow',l.flow,l.name);
      const type=l.kind==='跨页'?'page':['按钮','完成事件','任务跟踪','看板移动'].includes(l.kind)?'flow':
        l.kind==='流程'&&!Object.hasOwn(l,'write')?'action':'table';
      const target=node(type,l.key,DATA_SOURCES[l.key]?.name||l.label);
      const output=l.write||['按钮','跨页','看板移动'].includes(l.kind);
      const text=l.wire?l.control+' · 第 '+l.step+' 步'+(l.write?'写入':'触发'):l.control||(l.step?'第 '+l.step+' 步 · '+(l.write?'写入':l.column||l.kind):l.title||l.kind);
      const edge={link:l,from:output?owner:target,to:output?target:owner,text,extra:!!l.slot,wire:!!l.wire};
      edges.push(edge);owner.refs.push(edge);
      if(owner!==target)target.refs.push(edge);
    }
    let focus;
    const all=[...nodes.values()], extras=edges.filter(e=>e.extra).length,wired=edges.filter(e=>e.wire).length;
    if(!workspace)bar.append(act('编辑关系',async()=>{
      if(running()||dirty)throw Error('请先保存或取消当前页面的修改，并退出预览。');
      const saved=await backendRequest('graph-layout');
      return backendPanel('links',focus?.id,saved);
    },'btn primary'));
    if(!all.length){list.textContent='先建立数据模型或保存一张页面，再查看项目关系。';return;}
    focus=all.find(x=>x.key===workspace?.layout?.focus)||all.find(x=>x.id===filter)||all.filter(x=>x.kind==='table'&&x.refs.some(e=>e.from.kind==='flow')).sort((a,b)=>b.refs.length-a.refs.length)[0]||all[0];
    const history=[];
    let tab=focus.kind, extended=true,includeSteps=true;
    list.innerHTML=`<div id="cdGraph">
      <aside><input type="search" aria-label="搜索关系" placeholder="搜索数据表、页面、流程"><div class="ws-tabs"></div><nav></nav></aside>
      <section><div class="ws-line" id="cgTitle"></div>
        <div id="cgMap"><svg aria-hidden="true"></svg><div></div><div id="cgFocus"></div><div></div></div>
        <small>点击节点逐层查看。实线表示直接配置，虚线表示积木内部引用。计入动作步骤中的写表和流程调用。表内筛选、动态代码和运行记录不计入。</small></section>
    </div>`;
    const el=$('#cdGraph'),query=el.querySelector('input'),tabs=el.querySelector('.ws-tabs'),index=el.querySelector('nav');
    let editor;
    const map=$('#cgMap'),[svg,left,center,right]=map.children,header=$('#cgTitle');
    const show=e=>(extended||!e.extra)&&(includeSteps||!e.wire);
    const back=act('返回',()=>{if(history.length)choose(history.pop(),false)});
    const toggle=act('',()=>{extended=!extended;render()});
    toggle.hidden=!extras;
    const steps=act('',()=>{includeSteps=!includeSteps;render()});
    steps.hidden=!wired;
    const count=document.createElement('b');
    bar.append(count,toggle,steps,act('引用明细',()=>backendPanel('refs')),act('刷新',()=>backendPanel('links',focus.id)));
    function choose(next,remember=true){
      if(editor)return editor.reveal(next);
      if(remember&&next!==focus)history.push(focus);
      focus=next;tab=next.kind;query.value='';render();
      index.querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
    }
    function directory(){
      const term=query.value.trim().toLowerCase();
      tabs.replaceChildren();index.replaceChildren();
      for(const [kind,name] of Object.entries(kinds)){
        const group=all.filter(x=>x.kind===kind);
        if(!group.length)continue;
        const btn=act((kind==='table'?'表':name)+' '+group.length,()=>{tab=kind;query.value='';directory();index.scrollTop=0},'');
        btn.setAttribute('aria-pressed',!term&&tab===kind);tabs.append(btn);
        for(const x of group){
          if(term?!x.name.toLowerCase().includes(term):tab!==kind)continue;
          const b=act('',()=>choose(x),'cg-item');
          b.innerHTML=`<span>${term&&workspace?kinds[x.kind]+' · ':''}${esc(x.name)}</span><b>${x.refs.filter(show).length}</b>`;
          b.setAttribute('aria-current',focus===x);b.title=name+' · '+x.name;index.append(b);
        }
      }
      if(!index.childElementCount)index.textContent='未找到匹配项';
    }
    function branch(parent,items,inward){
      parent.innerHTML=`<b>${inward?'上游来源':'下游引用'} · ${items.length}</b>`;
      for(const e of items){
        const x=inward?e.from:e.to;
        const b=act('',()=>choose(x),'cg-item'+(e.extra?' cg-extra':''));
        b.innerHTML=`<strong>${esc(x.name)}</strong><small>${kinds[x.kind]} · ${e.extra?'积木内 · ':''}${esc(e.text)}</small>`;
        parent.append(b);
      }
      if(!items.length)parent.insertAdjacentHTML('beforeend','<small>暂无已识别的关系</small>');
    }
    function draw(){
      if(!map.isConnected||!svg.clientWidth)return;
      const box=svg.getBoundingClientRect(),mid=center.getBoundingClientRect();
      let paths='';
      for(const b of map.querySelectorAll('.cg-item')){
        const r=b.getBoundingClientRect(),forward=b.parentNode===left;
        const [src,dst]=forward?[r,mid]:[mid,r];
        const x=src.right-box.left,y=src.top+src.height/2-box.top,u=dst.left-box.left-3,v=dst.top+dst.height/2-box.top;
        const d=(u-x)*.6;
        paths+=`<g ${b.classList.contains('cg-extra')?'stroke="var(--warn)"':''}><path d="M${x} ${y} C${x+d} ${y} ${u-d} ${v} ${u} ${v}" ${b.classList.contains('cg-extra')?'stroke-dasharray="4 4"':''}/><path d="M${u-4} ${v-3}l4 3 -4 3"/></g>`;
      }
      svg.innerHTML=paths;
    }
    function render(){
      count.textContent=edges.filter(show).length+' 处引用 · 其中积木内 '+(extended?extras:0)+' 处';
      toggle.textContent=extended?'隐藏积木内引用':'包含积木内引用';
      steps.textContent=(includeSteps?'隐藏动作步骤':'包含动作步骤')+' · '+wired;
      back.disabled=!history.length;
      const related=focus.refs.filter(show).sort((a,b)=>Number(a.extra)-Number(b.extra));
      header.replaceChildren(back);
      const h=document.createElement('b');h.textContent=focus.name+' · '+related.length+' 处';header.append(h);
      if(focus.kind==='page'&&Object.hasOwn(report.pages,focus.id))header.append(go(focus.id));
      if(focus.kind==='flow'&&data.flows.some(x=>x.id===focus.id))header.append(edit(focus.id));
      if(focus.kind==='table'&&focus.id.startsWith('ds_conn_'))header.append(act('配置数据源',()=>sourceDesigner(focus.id.slice(8))));
      if(Object.hasOwn(report.models,focus.id))header.append(act('数据模型',modelPanel));
      center.innerHTML=`<span>${kinds[focus.kind]}</span><strong>${esc(focus.name)}</strong>`;
      branch(left,related.filter(e=>e.to===focus),true);
      branch(right,related.filter(e=>e.from===focus),false);
      directory();draw();
    }
    query.oninput=directory;
    if(workspace){
      el.classList.add('cg-edit');
      editor=graphEditor({el,bar,report,data,nodes,edges,kinds,workspace,focus,
        select(x){focus=x;directory();}});
      directory();
      return;
    }
    render();
    const observer=new ResizeObserver(()=>{if(!map.isConnected)observer.disconnect();else draw()});
    observer.observe(map);
  }

  function bindProjectSource(block,id){
    const cfg=block.config;
    if(cfg.pluginId==='core_universal_connector'){
      cfg.connectorId=id.slice(8);
    }else if(!id){
      cfg.dataSourceId='';
    }else{
      if(!DATA_SOURCES[id])throw Error('无法读取数据源，未更改表格。');
      if((cfg.formulaCols||[]).some(f=>DATA_SOURCES[id].columns.some(c=>c.key===f.key)))
        throw Error('目标字段与公式列重名，请先调整公式列。');
      Object.assign(cfg,bindGroupTable(id,cfg));
    }
  }

  async function configureSource(block){
    const adapter=block.config.pluginId==='core_universal_connector';
    const key=adapter?block.config.connectorId:block.config.dataSourceId;
    const current=adapter?key:key?.startsWith('ds_conn_')?key.slice(8):'';
    const page=curPageId, draft=activeSchema();
    const [report,{connectors}]=await Promise.all([backendRequest('inspect'),projectRequest('connectors')]);
    const items=connectors.filter(c=>adapter||c.adapterKind==='mapped');
    const sources=adapter?[]:Object.values(DATA_SOURCES).filter(s=>s.id&&!s.id.startsWith('ds_conn_')&&!s.id.startsWith('sys_'));
    const choices=[...items.map(c=>['ds_conn_'+c.id,c.name+' · v'+c.version]),...sources.map(s=>[s.id,s.name])];
    const id=adapter&&current?'ds_conn_'+current:key;
    const note=dirty?'同时保存当前画布尚未保存的修改。':'保存后立即更新当前开发页。';
    const bind=async (next,data)=>{
      if(page!==curPageId||activeSchema()!==draft)throw Error('画布已切换，请重新选择绑定。');
      if(dirty&&!await flushCanvas())throw Error('画布未保存，未更改绑定。');
      const copy=structuredClone(draft),target=copy.blocks.find(b=>b.id===block.id);
      if(!target)throw Error('积木已移除。');
      if(!adapter&&!data)throw Error('无法读取数据源，未更改表格。');
      bindProjectSource(target,next);
      if(tableStates[block.id]?.dirtyEdits?.size)throw Error('请先处理表格中未提交的单元格。');
      if(!await persistPageToBackend(page,copy,'绑定数据源 · '+next))throw Error('绑定未保存，请刷新核对页面版本。');
      publishedPages[page]=copy;
      if(editMode){draftSchema=structuredClone(copy);dirty=false;updateFloatChrome();}
      delete tableStates[block.id];
      desk.close();renderCanvas();
      if(editMode&&!$('#studioFloat').hidden)renderStudioBody();
      toast('已保存并绑定 · '+block.title);
    };
    panel('配置数据源 · '+block.title,note,`<label>选择已有数据源<select id="cgSource" required>${options([['','选择数据源…'],...choices],id)}</select></label>
      <div id="cgImpact"></div><div id="cgTools" class="ws-inline"></div>`,'保存并绑定',async()=>{
        const next=$('#cgSource').value;
        if(!next||!confirm('将「'+block.title+'」绑定到「'+$('#cgSource').selectedOptions[0].textContent+'」？'+note))return;
        const data=adapter?null:DATA_SOURCES[next]||await refreshDataSourceFromBackend(next);
        await bind(next,data);
      });
    const select=$('#cgSource'),tools=$('#cgTools');
    select.onchange=()=>{
      const next=select.value,rec=items.find(c=>'ds_conn_'+c.id===next);
      const refs=report.links.filter(l=>l.key===next);
      $('#cgImpact').textContent=next?'已保存引用 '+refs.length+' 处 · '+([...new Set(refs.map(l=>l.name))].join('、')||'尚未绑定'):'请选择已有来源，或新建映射。';
      tools.replaceChildren(act('新建并绑定',()=>sourceDesigner('',false,{bind,note}),'btn'));
      if(next)tools.append(act('查看关系',()=>backendPanel('links',next)));
      if(rec){
        tools.append(act('接口文档',()=>sourceDesigner(rec.id,true)));
        if(rec.adapterKind==='mapped'){
          tools.append(act('采集与快照',()=>datasetDetail(next)),act('编辑共享配置',()=>sourceDesigner(rec.id,false,{bind,note})),
            act('另存为副本',()=>sourceDesigner('',false,{bind,note,copy:rec})));
        }
      }
    };
    select.onchange();
  }

  function adminTemplates(selected,bundle){
    if(project.view!=='edit'||!canDo('admin'))throw Error('需要搭建管理员权限。');
    if(dirty)throw Error('请先保存当前画布再创建管理页。');
    const existing=new Map(Object.values(publishedPages).filter(p=>p.systemPage).map(p=>[p.systemPage,p]));
    panel('搭建管理后台','勾选所需的管理页。新页面归入「系统管理」，可继续调整表格、工具栏和菜单。已有页面保持不变。',
      '<div id="cdAdminSet"></div><small>仅管理员可见，操作日志也可由审计人员查阅。账号、授权和参数在运行环境中维护，成员管理需要开启团队模式。</small>',
      '创建管理页',async fd=>{
        const chosen=fd.getAll('adminPage');
        if(!chosen.length)throw Error('请选择管理页。');
        if(!confirm('确认在当前项目新建 '+chosen.length+' 张管理页？不修改现有页面、用户或授权。'))return;
        const pages=chosen.map(kind=>systemTemplate(kind).build('admin_'+kind,sysText(kind)));
        await backendRequest('admin-pages',{pages,bundle,confirmed:true});
        events?.postMessage({application:true});
        history.replaceState(null,'',location.pathname+'#design='+pages[0].id);
        location.reload();
      });
    const host=$('#cdAdminSet');
    const update=()=>{
      const n=host.querySelectorAll('input:checked').length;
      $('#wsApply').textContent=n?'创建 '+n+' 张管理页':'请选择管理页';
      $('#wsApply').disabled=!n;
    };
    for(const [group,items] of systemSections){
      const section=document.createElement('section');section.className='sys-section';
      section.innerHTML=`<h3>${esc(group)}</h3><div class="sys-menu"></div>`;
      for(const [kind,note] of items){
        const saved=existing.get(kind);
        const label=document.createElement(saved?'button':'label');
        label.className='sys-item';
        label.innerHTML=`<b>${saved?'':`<input type="checkbox" name="adminPage" value="${kind}" ${!Array.isArray(selected)||selected.includes(kind)?'checked':''}>`}${esc(sysText(kind))}</b><small>${saved?'已创建 · 编辑页面':esc(note)}</small>`;
        if(saved){label.type='button';label.onclick=()=>{location.assign(location.pathname+'#design='+encodeURIComponent(saved.id));location.reload();};}
        section.lastElementChild.append(label);
      }
      host.append(section);
    }
    host.onchange=update;
    for(const [title,checked] of [['全选',true],['清空选择',false]])
      $('#wsFootTools').append(act(title,()=>{host.querySelectorAll('input').forEach(c=>c.checked=checked);update()}));
    update();
  }

  function pageChoices(select,origin,value){
    const group=document.createElement('optgroup');group.label='跨页联动';
    for(const m of appMenu().filter(m=>!m.hidden&&m.id!==origin)){
      const action='page:'+m.id;
      group.append(new Option(m.label,action,false,value===action));
    }
    select.append(group);
  }

  function jumpRuleFields(host,ctrl,fields,changed){
    const optionsFor=field=>Object.entries(jumpOps).filter(([op])=>field?.type==='number'||['eq','ne','filled','empty'].includes(op));
    const wrap=document.createElement('div');
    wrap.className='cd-jump-rule';
    host.append(wrap);
    function draw(){
      const rule=ctrl.jumpWhen,field=fields.find(f=>f.key===rule?.field);
      wrap.replaceChildren();
      const input=(name,title,choices,value,update)=>{
        const label=document.createElement('label'),el=document.createElement(choices?'select':'input');
        label.className='sf-field';label.textContent=title;
        el.className='sel-in';el.dataset.condition=name;
        if(choices)el.innerHTML=options(choices,value||'');
        el.value=value||'';
        el[choices?'onchange':'oninput']=()=>{
          update(el.value);
          changed();
          if(choices&&name!=='value')draw();else validate();
        };
        label.append(el);wrap.append(label);
        return el;
      };
      input('field','跳转前检查',[['','无需检查'],...fields.map(f=>[f.key,f.label||f.key])],rule?.field,v=>{
        if(!v)delete ctrl.jumpWhen;
        else ctrl.jumpWhen={field:v,op:'filled'};
      });
      if(!rule)return;
      input('op','满足条件',optionsFor(field),rule.op,op=>{
        rule.op=op;
        if(['empty','filled'].includes(op))delete rule.value;
        else rule.value??=field?.type==='boolean'?'是':'';
      });
      if(!['empty','filled'].includes(rule.op)){
        const val=input('value','比较值',field?.type==='boolean'?[['是','是'],['否','否']]:null,rule.value,v=>rule.value=v);
        if(val.tagName==='INPUT'){
          val.type=field?.type==='date'?'date':'text';
          if(field?.type==='number')val.inputMode='decimal';
          val.maxLength=120;
        }
      }
      const hint=input('message','不满足时提示（可选）',null,rule.message,v=>{
        if(v.trim())rule.message=v;else delete rule.message;
      });
      hint.maxLength=100;hint.placeholder='留空自动说明原因';
      const status=document.createElement('small');status.setAttribute('role','status');wrap.append(status);
      function validate(){
        try{checkJumpRule(rule,fields,ctrl.sourceField);status.textContent='';}
        catch(e){status.textContent=e.message;}
      }
      validate();
    }
    draw();
  }


  function jumpFields(host,ctrl,table,changed){
    const page=publishedPages[ctrl.action.slice(5)];
    host.replaceChildren();
    if(!page){host.textContent='目标页面不存在。';return;}
    if(!table){host.textContent='仅跳转。绑定来源表格后可带入选中行的字段。';return;}
    function pick(name,title,choices,empty){
      const label=document.createElement('label');label.className='sf-field';label.textContent=title;
      const sel=document.createElement('select');sel.className='sel-in';sel.dataset.jump=name;
      sel.innerHTML=options([['',empty],...choices],ctrl[name]||'');
      sel.onchange=()=>{
        ctrl[name]=sel.value;
        if(name!=='targetField')delete ctrl.targetField;
        if(name==='sourceField'){
          delete ctrl.jumpTable;
          if(!sel.value)delete ctrl.jumpWhen;
        }
        changed();jumpFields(host,ctrl,table,changed);
      };
      label.append(sel);host.append(label);
    }
    const columns=b=>jumpColumns(b).map(c=>[c.key,c.label||c.key]);
    pick('sourceField','选中行字段',columns(table),'仅打开页面，不传值');
    if(!ctrl.sourceField)return;
    const targets=getTableBlocks(page).filter(b=>b.visible!==false);
    pick('jumpTable','目标表格',targets.map(t=>[t.id,t.title]),'选择表格');
    const target=targets.find(t=>t.id===ctrl.jumpTable);
    if(target)pick('targetField','按此字段精确筛选',columns(target),'选择字段');
    if(ctrl.targetField)jumpRuleFields(host,ctrl,jumpColumns(table),changed);
  }

  function jumpDesigner(origin=curPageId){
    if(dirty)throw Error('请先保存当前画布，再添加跨页按钮。');
    const choices=appMenu().filter(m=>!m.hidden&&publishedPages[m.id]?.blocks.some(b=>b.type==='toolbar'&&b.visible!==false));
    if(!choices.length)throw Error('先在来源页面放入工具栏。');
    const from=choices.some(m=>m.id===origin)?origin:choices[0].id,page=publishedPages[from];
    const bars=page.blocks.filter(b=>b.type==='toolbar'&&b.visible!==false);
    const ctrl={id:'jump_'+crypto.randomUUID().slice(0,8),kind:'button',zone:'row1-right',action:''};
    panel('添加跨页按钮','向来源页的工具栏添加一个按钮。只传选中行的一个值，目标页沿用原有权限。',
      `<div class="ws-form-grid"><label>来源页面<select id="jpFrom">${options(choices.map(m=>[m.id,m.label]),from)}</select></label>
      <label>工具栏<select id="jpBar">${options(bars.map(b=>[b.id,b.title]),bars[0].id)}</select></label>
      <label>来源表格<select id="jpSource">${options(getTableBlocks(page).map(t=>[t.id,t.title]),'')}</select></label>
      <label>按钮名称<input required maxlength="64" name="label" value="查看详情"></label>
      <label>目标页面<select id="jpTo" required><option value="">请选择页面</option></select></label></div>
      <div class="ws-form-grid" id="jpFields"></div>`,'保存并添加',async fd=>{
        const label=fd.get('label').trim();
        if(!label||!ctrl.action)throw Error('请填写按钮名称、选择目标页面。');
        if(ctrl.sourceField&&(!ctrl.jumpTable||!ctrl.targetField))throw Error('请选全目标表格和筛选字段。');
        if(ctrl.jumpWhen)checkJumpRule(ctrl.jumpWhen,jumpColumns(getTableBlocks(page).find(t=>t.id===$('#jpSource').value)),ctrl.sourceField);
        if(!confirm('在「'+page.name+'」中新增「'+label+'」并保存开发版？'))return;
        const copy=structuredClone(page),bar=copy.blocks.find(b=>b.id===$('#jpBar').value);
        bar.config.controls.push({...ctrl,label,targetTableId:$('#jpSource').value});
        if(!await persistPageToBackend(from,copy,'添加跨页按钮'))throw Error('保存失败，请刷新后重新核对。');
        publishedPages[from]=copy;
        if(from===curPageId){
          if(editMode)draftSchema=structuredClone(copy);
          renderCanvas();
        }
        await backendPanel('links',from);
      });
    $('#jpFrom').onchange=e=>jumpDesigner(e.target.value);
    pageChoices($('#jpTo'),from,'');
    $('#jpTo').onchange=$('#jpSource').onchange=()=>{
      ctrl.action=$('#jpTo').value;
      clearJump(ctrl);
      const src=getTableBlocks(page).find(t=>t.id===$('#jpSource').value);
      if(ctrl.action)jumpFields($('#jpFields'),ctrl,src,()=>{});
      else $('#jpFields').replaceChildren();
    };
  }
