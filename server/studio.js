  // Included by the project host only. All tables use the shared FinGrid renderer.
  const sourceKinds = new Map();
  const projectRequest = async (path, data) => {
    if(trial)throw Error('请先将画布保存为项目。');
    const result=await studioRequest(apiUrl('/api/v1/' + path), data);
    if(path==='flows'&&data&&result?.id)events?.postMessage({flow:result.id});
    return result;
  };
  const canDo = key => !!project&&(!project.permissions || project.permissions.includes(key));
  // The page and task center share the same renderer. Only confirmed model edits use a write route.
  const boardProject = {
    get canStart(){return canDo('flow');},
    get tasks(){
      if(typeof taskBoard!=='function'||!['flow','approve','audit'].some(canDo))return null;
      return (menu,box,opt,view)=>{
        if(studioKit?.taskList&&['track','inbox'].includes(opt.presentation)){
          return studioKit.taskList(menu,box,opt,{
            read:id=>projectRequest('flows/cards'+(id?'/'+encodeURIComponent(id):'')),
            open:!editMode&&canDo('approve')?()=>flowPanel():null,
            steps:{...nodeLabels,fetch:'读取来源',inspect:'数据校验',snapshot:'生效快照'}
          });
        }
        return taskBoard(menu,box,view,opt);
      };
    },
    writable(tb,col){
      const ds=DATA_SOURCES[tb?.config.dataSourceId];
      return !!(ds?.model&&ds.writable&&col?.type==='text'&&!col.readOnly&&canDo('write')&&
        (project.standalone||['edit','run'].includes(project.view))&&
        ds.columns.some(c=>c.key===col.key&&!c.readOnly&&c.type==='text'));
    },
    async choices(task){
      const {flows}=await projectRequest('flows');
      return flows.filter(f=>task||f.boardEligible).map(({id,name,revision})=>({id,name,revision}));
    },
    async refresh(tb,st,valid){
      const ds=DATA_SOURCES[tb.config.dataSourceId],key=st.queryKey;
      // A background redraw would discard an in-progress IME composition or inline edit.
      const ready=()=>valid()&&!st.busy&&!st.dirtyEdits?.size&&
        !document.activeElement?.matches('#canvasGrid :is(input,textarea,[contenteditable=true],.fg-inline-input)');
      if(!ds?.remote||st.source!==ds.id||!key||!ready())return;
      const res=await projectRequest('ledger/'+ds.id,{...ledgerFilter(tb,st),page:st.page});
      if(key!==st.queryKey||DATA_SOURCES[ds.id]!==ds||!ready())return;
      if(res.dataset&&ds.dataset?.batch!==res.dataset.batch||ds.model&&res.revision!==ds.revision)
        return refreshDataset(ds.id);
      if(!st.failure&&JSON.stringify(res)===JSON.stringify(st.batch))return;
      st.failure='';st.batch=res;st.page=res.page;st.queryKey=st.criteria+':'+res.page;
      renderCanvas();
    },
    async move(tb,row,field,to,opt,title){
      const ds=DATA_SOURCES[tb.config.dataSourceId],st=getTableState(tb.id);
      const flow=opt.move==='flow',label=flow?'发起流程，完成后更新':'更新状态';
      if(editMode||layoutReviewMode||!this.writable(tb,presetFields(tb).find(c=>c.key===field))||
         opt.binding?.model!==ds.id||opt.binding.field!==field||opt.binding.revision!==ds.revision||
         !['flow','direct'].includes(opt.move)||flow&&(!this.canStart||!/^[a-f0-9]{20}$/.test(opt.flow))||!st.batch?.rows.includes(row)||
         st.dirtyEdits?.size||st.busy)throw Error('请先完成表格编辑，刷新并核对权限。');
      if(!confirm(label+'？\n'+title+'\n'+(row[field]||'未分组')+' → '+to))return;
      const record={id:row.id,version:row._version};
      const fresh=()=>getTableById(tb.id)===tb&&!editMode;
      try{
        if(flow){
          const move={...record,model:ds.id,revision:ds.revision,field,to};
          const result=await projectRequest('flows/'+opt.flow+'/run',{revision:opt.revision,confirmed:true,move});
          events?.postMessage({flow:opt.flow});
          if(result.state==='waiting')return toast('已送复核，通过前卡片保持原位');
          if(result.state!=='done')throw Error(result.steps.at(-1)?.error||'流程未完成，状态未变。');
        }else{
          const records=[{...record,data:{[field]:to}}];
          await projectRequest('models/'+ds.id,{op:'update',revision:ds.revision,confirmed:true,records});
        }
        events?.postMessage({modelRows:ds.id});
        for(const other of Object.values(tableStates))if(other!==st&&other.source===ds.id)other.queryKey=null;
        toast('已移至「'+to+'」');
      }finally{
        await this.refresh(tb,st,fresh);
      }
    }
  };
  const act = (label, onClick, style='btn xs') => {
    const b = document.createElement('button');
    b.type='button'; b.className=style; b.textContent=label;
    b.onclick = async event => {
      event.stopPropagation();
      try { await onClick(event); } catch(error) {
        if (desk.open) $('#wsError').textContent=error.message; else toast(error.message);
      }
    };
    return b;
  };
  function dataTabs(host,titles,active,open){
    for(const [key,title] of titles){
      const b=act(title,()=>open(key),'');
      b.setAttribute('aria-pressed',String(key===active));host.append(b);
    }
  }
  function options(values, current) {
    return values.map(([value,label])=>`<option value="${esc(value)}" ${value===current?'selected':''}>${esc(label)}</option>`).join('');
  }
  async function loadProjectSource(id) {
    const kind=sourceKinds.get(id);
    const mapped=id.startsWith('ds_conn_');
    if (!mapped&&!['model','db_table','rest_api','relation'].includes(kind) && id!=='ds_projects') return;
    const data=await projectRequest('ledger/'+id, {size:mapped?300:50,rest:kind==='rest_api'});
    DATA_SOURCES[id]={...data,remote:mapped?data.total>data.size:kind!=='rest_api',model:kind==='model'};
    cachePreviewColumns(id);
    if (kind==='rest_api') DATA_SOURCES[id].name+=' · 接口本次响应';
    for(const s of Object.values(tableStates)) if(s.source===id) s.queryKey=null;
    return DATA_SOURCES[id];
  }
  async function refreshDataset(id,keepPrevious=false){
    try{
      const ds=await loadProjectSource(id);
      for(const t of forSource(id)){
        const st=getTableState(t.id);
        st.selected.clear();delete st.exportAll;st.activeRowId=null;st.batch=null;st.queryKey=null;
      }
      renderCanvas();
      return ds;
    }catch(e){
      if(!keepPrevious){delete DATA_SOURCES[id];renderCanvas();}
      throw e;
    }
  }
  let checkingDatasets=false;
  async function checkDatasets(){
    if(checkingDatasets||document.hidden||editMode||desk.open||!backendState.connected||layoutReviewMode)return;
    const ids=new Set(getTableBlocks().filter(t=>t.visible!==false).map(t=>t.config.dataSourceId).filter(k=>k?.startsWith('ds_conn_')));
    if(!ids.size)return;
    checkingDatasets=true;
    function offline(id){
      const ds=DATA_SOURCES[id];
      if(ds?.dataset)ds.dataset.warning='状态检查失败，显示上次读取';
    }
    try{
      const {datasources}=await projectRequest('datasources');
      for(const id of ids){
        if(editMode||desk.open)break;
        if(!forSource(id).length)continue;
        const existing=DATA_SOURCES[id],current=datasources.find(s=>s.id===id);
        if(!current){
          if(existing){delete DATA_SOURCES[id];renderCanvas();}
        }else if(current.version!==existing?.version||JSON.stringify(current.dataset)!==JSON.stringify(existing?.dataset)){
          try{await refreshDataset(id,current.version===existing?.version);}
          catch{offline(id);if(!editMode)renderCanvas();}
        }
      }
    }catch{
      ids.forEach(offline);
      if(!editMode)renderCanvas();
    }finally{checkingDatasets=false;}
  }
  if(runOnly&&!trial){
    setInterval(checkDatasets,30000);
    document.addEventListener('visibilitychange',checkDatasets);
  }
  function ledgerFilter(tb,st){
    const facets=activeSchema().blocks.flatMap(b=>b.config?.controls||[]).filter(c=>c.kind==='select'&&c.switchMode!=='year'&&c.fieldKey).map(c=>c.fieldKey);
    if(patternKit)for(const b of activeSchema().blocks){
      if(b.visible===false||!patternKit.filters.includes(b.config?.patternView)||patternTable(activeSchema(),b)!==tb)continue;
      const key=patternKit.facet(b,presetFields(tb));
      if(key&&!facets.includes(key))facets.push(key);
    }
    const rankings=new Map(),ds=DATA_SOURCES[tb.config.dataSourceId],choices=new Map();
    for(const b of activeSchema().blocks){
      if(b.visible===false||b.config?.unbound||b.config?.targetTableId!==tb.id)continue;
      const spec=extensionBlocks.get(b.type)?.choiceSet?.(b.config.direction,presetFields(tb),b.id);
      if(spec&&choices.size<16)choices.set(JSON.stringify(spec),spec);
    }
    for(const b of activeSchema().blocks){
      if(b.type!=='chart-deck'||b.config?.targetTableId!==tb.id||b.visible===false)continue;
      const spec=filteredRanking(b.config,ds);
      if(spec&&rankings.size<8)rankings.set(JSON.stringify(spec),spec);
    }
    const base=tb.config.searchSource&&activeSchema().blocks.find(b=>b.id===tb.config.searchSource&&b.type==='fin-grid'&&b.config.dataSourceId===ds.id);
    const source=base?getTableState(base.id):st;
    const duplicateKeys=[...new Set(activeFormats(tb.config,ds.columns).filter(r=>r.op==='duplicate').map(r=>r.field))];
    const period=yearChoice(tb,st);
    return {kw:st.kw,searches:Object.values(source.searches||{}), filters:visitFilters(tb,st), sort:st.sort,
      group:st.group||'',size:st.size||tb.config.pageSize||50,facets,choiceSets:[...choices.values()],rankings:[...rankings.values()],period,duplicateKeys};
  }
  function ledgerRows(tb,ds,st){
    if(layoutReviewMode&&window.frameElement?.cdPlan)return [];
    const req=ledgerFilter(tb,st);
    const signature=JSON.stringify([ds.id,ds.dataset?.batch,req]);
    if(st.criteria!==signature) {
      st.selected.clear();delete st.exportAll;
      st.page=1; st.criteria=signature; st.folded=new Set();
    }
    const key=signature+':'+st.page;
    if(st.queryKey!==key) {
      st.queryKey=key; st.source=ds.id; st.failure=''; st.busy=true;
      st.batch=null;
      clearTimeout(st.ledgerTimer);
      st.finishQuery?.(false);
      st.ready=new Promise(resolve=>{st.finishQuery=resolve;});
      st.ledgerTimer=setTimeout(async()=>{
        try{
          const res=await projectRequest('ledger/'+ds.id,{...req,page:st.page});
          if(st.queryKey!==key)return;
          if(res.dataset&&ds.dataset?.batch!==res.dataset.batch){
            st.queryKey=null;st.busy=false;st.finishQuery(false);
            await refreshDataset(ds.id);return;
          }
          st.batch=res;st.page=res.page;st.queryKey=signature+':'+res.page;
        }catch(err){if(st.queryKey===key)st.failure=err.message;}
        if(st.criteria!==signature || st.queryKey!==signature+':'+st.page)return;
        st.busy=false;
        st.finishQuery(!st.failure);
        const input=document.activeElement, target=input?.dataset?.searchId, pos=input?.selectionStart;
        const segment=input?.closest('.cd-segments')?.dataset.owner;
        renderCanvas();
        if(segment)$$('.cd-segments').find(n=>n.dataset.owner===segment)?.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
        if(target){
          const next=$$('[data-search-id]').find(n=>n.dataset.searchId===target);
          next?.focus({preventScroll:true});next?.setSelectionRange(pos,pos);
        }
      },st.kw||Object.keys(st.searches||{}).length?190:0);
    }
    return st.batch?.rows||[];
  }
  function forSource(id) {
    return getTableBlocks().filter(t=>t.config.dataSourceId===id);
  }
  function addSourceTable(m,fields=[]){
    if(!editMode)enterEditMode();
    const id='tbl_'+Date.now().toString(36);
    const config=makeTableConfig(m.id);
    for(const f of fields)if(!['元','万元','亿元'].includes(f.unit))config.aggs[f.key]='none';
    activeSchema().blocks.push({id,type:'fin-grid',title:m.name,span:12,visible:true,config});
    selectedBlockId=id; markDirty();renderCanvas();renderStudioBody();
    document.querySelector('[data-block-id="'+id+'"]')?.scrollIntoView({block:'center'});
    toast('表格已加入画布。');
  }
  const studioDrafts={model:[],flow:[]};
  function projectDrafts(){
    const drafts=structuredClone(studioDrafts);
    for(const flow of drafts.flow){
      try{flow.defaults=JSON.parse(flow.raw||'{}');}
      catch{throw Error('请补全流程「'+(flow.name||'未命名')+'」的默认输入 JSON。');}
      delete flow.raw;
    }
    return drafts;
  }
  function watchDraft(kind,original,read){
    const list=studioDrafts[kind], index=original?list.indexOf(original):list.length;
    const form=$('#wsBody').firstElementChild;
    const status=document.createElement('small');
    status.id='wsDraftStatus';
    status.textContent='自动保存在本机';
    $('#wsFootTools').append(status);
    const update=()=>{
      if(!form.isConnected)return;
      list[index]=read();
      queueTrial();
    };
    const scope=new AbortController();
    for(const name of ['input','change'])panelBody.addEventListener(name,update,{signal:scope.signal});
    panelBody.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&e.target.matches('.fg-inline-input'))queueMicrotask(update);
    },{capture:true,signal:scope.signal});
    desk.addEventListener('close',()=>scope.abort(),{once:true});
    return update;
  }
  function draftRows(container,kind,edit,reopen){
    const list=studioDrafts[kind];
    list.forEach((item,index)=>{
      const row=document.createElement('div');
      row.className='ws-line';
      const count=document.createElement('small');
      count.textContent=kind==='model'?item.fields.length+' 个字段':item.nodes.length+' 个节点';
      row.append(act('继续编辑 · '+(item.name||'未命名 '+(index+1)),()=>edit(item),'btn'),count,
        act('丢弃此草稿',async()=>{
          if(!confirm('清除「'+(item.name||'未命名')+'」？画布和其他草稿将保留。'))return;
          list.splice(index,1);
          queueTrial();
          await writeTrial();
          if(trialBlocked){list.splice(index,0,item);return;}
          reopen();
        }));
      container.append(row);
    });
  }
  async function finishDraft(changed){
    changed();
    await writeTrial();
    if(!trialBlocked)desk.close();
  }
  async function modelPanel(){
    const {models}=trial?{models:[]}:await projectRequest('models');
    panel('数据模型','定义自己的台账结构。字段、记录和发布版本均保存在当前项目中。',
      '<div class="ws-line"><b>项目模型 · '+models.length+'</b><button class="btn primary" type="button" id="newModel">＋ 新建模型</button></div><div id="modelRows"></div>');
    $('#newModel').onclick=()=>designModel();
    if(trial){
      $('#modelRows').previousElementSibling.querySelector('b').textContent='模型草稿 · '+studioDrafts.model.length;
      draftRows($('#modelRows'),'model',designModel,modelPanel);
      $('#wsDesc').textContent='可新建多份模型，自动保存到项目数据目录。建项时一并建表。';
      return;
    }
    if(project.view==='edit')$('#wsFootTools').append(act('关联视图与 API',contractCenter));
    if(!models.length) $('#modelRows').innerHTML='<p>先创建一张表，再导入 CSV 或从画布录入第一行。</p>';
    for(const m of models) {
      const row=document.createElement('div');row.className='ws-line cd-line';
      row.innerHTML=`<div><b>${esc(m.name)}</b><small>${m.fields.length} 个字段 · ${m.rowCount} 条记录 · v${m.revision}</small></div>`;
      const actions=document.createElement('div');actions.className='ws-inline';
      if(project.view==='edit')actions.append(act('结构历史',()=>modelHistory(m)));
      actions.append(act('字段',()=>designModel(m)),act('导入',()=>importPanel(m,true)),act('加入画布',async()=>{
        sourceKinds.set(m.id,'model');await loadProjectSource(m.id);
        desk.close(); addSourceTable(m);
      },'btn small primary'));
      row.append(actions);$('#modelRows').append(row);
    }
  }
  function designModel(m){
    panel(m?'编辑数据模型':'新建数据模型','英文键用于绑定积木和公式。保存后可修改显示名、调整顺序、添加非必填字段。',
      `<label>模型名称<input required autofocus name="name" maxlength="60" value="${esc(m?.name||'')}" placeholder="例如 项目进度"></label>
      <div class="ws-line"><b>字段定义</b><button class="btn small" type="button" id="moreField">＋ 添加字段</button></div>
      <div id="modelFields"></div>`,
      trial?'完成':'保存模型',async fd=>{
        const fields=grid.validate();
        if(trial)return finishDraft(changed);
        let impact='';
        if(m?.id&&project.view==='edit'){
          const review=await backendRequest('schema/review',{id:m.id,revision:m.revision,name:fd.get('name'),fields});
          impact='当前 '+review.rows+' 条 · 新增 '+review.added.length+' 列 · 更名 '+review.renamed.length+' 列 · 引用 '+review.references.length+' 处。\n';
          const links=(await backendRequest('inspect')).links.filter(l=>l.key===m.id);
          if(links.length)impact+='直接引用 '+links.length+' 处，包括 '+[...new Set(links.map(l=>l.name))].slice(0,5).join('、')+'。修改后需重新核对相关写入流程。\n';
        }
        if(!confirm(impact+'确认将字段定义写入当前项目？'))return;
        const res=await projectRequest('models',{id:m?.id,revision:m?.revision,name:fd.get('name'),fields,confirmed:true});
        sourceKinds.set(res.id,'model');await loadProjectSource(res.id);
        renderCanvas();await modelPanel();
      });
    const blank=()=>({key:'',label:'',type:'text',required:false});
    const rows=(m?.fields||[{label:'名称',key:'name',required:true},{label:'分类',key:'category'},{label:'金额',key:'amount',type:'number'}]).map(r=>({...blank(),...r}));
    const fixed=new Set(m?.id?rows:[]);
    const changed=trial?watchDraft('model',m,()=>{
      const fields=structuredClone(rows);
      const cell=$('#modelFields input:focus')?.closest('td[data-col]');
      if(cell&&fields[cell.parentElement.sectionRowIndex])fields[cell.parentElement.sectionRowIndex][cell.dataset.col]=cell.querySelector('input').value;
      return {name:deskForm.elements.namedItem('name').value,fields};
    }):undefined;
    const grid=fieldGrid($('#modelFields'),'字段定义',rows,modelFieldColumns(fixed,!!m?.id),{bar:$('#moreField').parentElement,ordered:true,change:changed,moved:changed,remove:r=>!fixed.has(r)});
    grid.actions.prepend($('#moreField'));
    $('#moreField').onclick=()=>grid.add(blank());
  }
  function modelFieldColumns(fixed,existing){
    return [
      {key:'label',title:'显示名',required:true,maxLength:40},
      {key:'key',title:'英文键',required:true,pattern:/^[a-z][a-z0-9_]{0,39}$/,maxLength:40,locked:r=>fixed.has(r)},
      {key:'type',title:'类型',options:[['text','文本'],['number','数值'],['date','日期'],['boolean','是 / 否']],width:104,locked:r=>fixed.has(r)},
      {key:'required',title:'必填',width:56,type:'checkbox',locked:existing}
    ];
  }
  async function writeModel(m, data) {
    const res=await projectRequest('models/'+m.id,{...data,revision:m.revision,confirmed:true});
    await loadProjectSource(m.id);
    for(const tb of forSource(m.id))getTableState(tb.id).selected.clear();
    desk.close();renderCanvas();toast('已更新 '+res.count+' 条记录');
  }
  // Layout only: model reads, imports and editing still use the normal gated paths.
  function workspaceControls(body,block,schema){
    const cfg=block.config,tb=schema.blocks.find(t=>t.type==='fin-grid'&&t.id===cfg.targetTableId);
    const ds=tb&&DATA_SOURCES[tb.config.dataSourceId];
    if(!ds||!ds.model)return false;
    const st=getTableState(tb.id),enabled=canDo('write')&&ds.writable!==false;
    const mode=cfg.controlView;
    if(mode==='status'){
      renderToolbarBlock(body,block,schema);
      const info=document.createElement('div');info.className='cd-list-status';
      const period=yearChoice(tb,st),batch=st.batch;
      info.textContent=st.failure||(st.busy||!batch?'正在查询…':
        (period?(period.all?'全部年度':period.year+' 年')+' · ':'')+'共 '+batch.total+' 条；当前页显示 '+batch.rows.length+' 条，'+
        getTableColumns(tb).filter(c=>!tb.config.hidden?.includes(c.key)||c.req||tb.config.pinned?.[c.key]).length+' 个字段。');
      body.querySelector('.tb-row')?.prepend(info);
      return true;
    }
    if(mode==='selector'||mode==='actions'){
      renderToolbarBlock(body,block,schema);
      if(mode==='actions'){
        const right=body.querySelector('.tb-row .zone-right');
        if(enabled&&right){
          for(const button of [act('＋ 新增记录',()=>modelEditor(ds),'btn primary small'),act('导入',()=>importPanel(ds),'btn small')]){
            button.disabled=editMode;right.append(button);
          }
        }
        return true;
      }
      const control=cfg.controls.find(c=>c.kind==='select');
      if(!control)return true;
      const field=control.fieldKey;
      const title=document.createElement('strong');title.textContent=block.title;body.prepend(title);
      const list=document.createElement('div');list.className='cd-choice-list';
      const options=st.batch?.facets?.[field]||[];
      const current=st.filters[field]||'';
      for(const value of options){
        const btn=act(String(value),()=>{
          const input=body.querySelector('select');
          if(!input)return;
          input.value=String(value)===current?'':String(value);
          input.dispatchEvent(new Event('change'));
        },'');
        btn.setAttribute('aria-pressed',String(String(value)===current));list.append(btn);
      }
      if(!options.length)list.textContent=st.busy?'正在加载…':'暂无可选分组';
      list.inert=editMode;
      body.append(list);
      return true;
    }
    if(mode!=='intake')return false;
    const label=ds.columns.find(c=>c.key===cfg.groupBy)?.label||'分组';
    const selected=st.filters[cfg.groupBy]||'';
    const banner=document.createElement('div');banner.className='cd-entry-banner';
    banner.innerHTML=`<div><small>${esc(block.title)}</small><h3>${esc(selected||'全部'+label)}</h3>
      <small>${esc(ds.name)} · ${st.batch?.total??0} 条记录</small></div>`;
    const reload=act('刷新数据',()=>{st.queryKey=null;renderCanvas();},'btn small');
    reload.disabled=editMode;banner.append(reload);
    body.append(banner);
    if(!enabled){
      const note=document.createElement('small');
      note.textContent='当前为只读视图';
      body.append(note);return true;
    }
    const tabs=document.createElement('div'),content=document.createElement('div');
    tabs.className='cd-entry-tabs';content.className='cd-entry-main';
    const items=['单条录入','文件导入','粘贴数据'];
    function draw(index){
      [...tabs.children].forEach((el,i)=>el.setAttribute('aria-selected',String(index===i)));
      content.replaceChildren();
      const title=document.createElement('b');title.textContent=items[index]+' · '+ds.name;content.append(title);
      const note=document.createElement('small');
      note.textContent='核对后追加到当前数据表。分组筛选仅影响查看，写入以录入内容为准。';
      content.append(note);
      if(!index){content.append(act('填写记录',()=>modelEditor(ds),'btn primary'));return;}
      const el=document.createElement(index===1?'input':'textarea');
      if(index===1){
        el.type='file';el.accept='.csv,.tsv,.txt';
        note.textContent='支持 UTF-8 的 CSV、TSV 和 TXT。首行填写字段名，确认后追加到当前表，分组筛选只影响查看。';
      }
      else {el.rows=4;el.placeholder='粘贴含表头的表格数据';}
      el.setAttribute('aria-label',items[index]);
      content.append(el,act('预览与核对',async()=>{
        if(index===1&&el.files[0]?.size>16*1024*1024)throw Error('文件请控制在 16 MB 以内。');
        const value=index===1?await el.files[0]?.text():el.value;
        if(!value?.trim())throw Error('请先选择 UTF-8 CSV 或粘贴带表头的数据。');
        if(content.isConnected&&content.contains(el))importPanel(ds,false,value);
      },'btn primary'));
    }
    items.forEach((label,i)=>tabs.append(act(label,()=>draw(i),'btn small')));
    // Keep the real form footprint while the canvas is being built, with no write actions.
    content.inert=editMode;
    body.append(tabs,content);draw(1);return true;
  }

  function importPanel(m,back=false,initial){
    const fields=m.fields||m.columns;
    panel('导入 · '+m.name,'UTF-8 CSV 或从表格粘贴。首行用显示名或英文键，最多 10 万行、请求体 16 MB。仅追加，校验失败全部撤销。',
      `<label>选择文件<input id="modelFile" type="file" accept=".csv,.tsv,.txt"></label>
       <label>待导入记录<textarea class="cd-memo" required name="csv" rows="9">${esc(fields.map(c=>c.label).join(','))}&#10;</textarea></label>`,
      '核对并追加',async fd=>{
        if(!confirm('确认追加至「'+m.name+'」？不会覆盖已有记录。'))return;
        await writeModel(m,{op:'insert',csv:fd.get('csv')});
        if(back)await modelPanel();
      });
    if(initial!==undefined)deskForm.elements.csv.value=initial;
    $('#modelFile').onchange=async e=>{if(e.target.files.length)deskForm.elements.csv.value=await e.target.files[0].text();};
  }
  function modelEditor(m,row){
    panel((row?'编辑记录 · ':'新增记录 · ')+m.name,'保存时检查字段类型和记录版本。',
      '<div class="ws-form-grid">'+m.columns.map(f=>{
        const val=row?.[f.key]??'';
        if(f.readOnly)return `<label>${esc(f.label)} · 只读<input disabled value="${esc(val)}"></label>`;
        return `<label>${esc(f.label)}${f.required?' *':''}${f.type==='boolean'?`<select name="${f.key}" ${f.required?'required':''}>${options([['','请选择'],['是','是'],['否','否']],val)}</select>`:
          `<input name="${f.key}" type="${f.type}" step="any" ${f.required?'required':''} value="${esc(val)}">`}</label>`;
      }).join('')+'</div>', '保存记录',async fd=>{
        if(!confirm('确认保存当前记录？'))return;
        const data=Object.fromEntries(fd);
        await writeModel(m,row?{op:'update',records:[{id:row.id,version:row._version,data}]}:{op:'insert',rows:[data]});
      });
    recordFields($('#wsBody .ws-form-grid'));
  }
  function batchText(ds,fields,records){
    const pairs=fields.map(c=>[c.key,c.label]);
    panel('批量修改','本页已选 '+records.length+' 条，仅修改所选文字列。未选行保持原样。',
      '<div class="ws-form-grid"><label>修改字段<select name="field">'+options(pairs,pairs[0][0])+
      '</select></label><label>新内容<input name="value" required maxlength="1000"></label></div>','核对修改',async fd=>{
        const field=fields.find(c=>c.key===fd.get('field')),value=String(fd.get('value')||'').trim();
        if(!field||!value)throw Error('请指定字段和新内容。');
        if(!confirm('将本页 '+records.length+' 条的「'+field.label+'」统一改为「'+value+'」？'))return;
        await writeModel(ds,{op:'update',records:records.map(r=>({...r,data:{[field.key]:value}}))});
      });
  }
  async function exportLedger(tb,fmt,selection){
    const st=getTableState(tb.id),ds=DATA_SOURCES[tb.config.dataSourceId];
    const keys=visibleTableColumns(tb,ds,st).map(c=>c.key).filter(k=>ds.columns.some(c=>c.key===k));
    // A small snapshot is filtered locally. Resolve its IDs on the complete original page.
    const source=ds.remote?st.batch:ds;
    const query=selection&&!ds.remote?{size:ds.size,page:1}:{...ledgerFilter(tb,st),page:st.page};
    if(selection&&source?.kind==='connector'){
      const stamp=source.dataset;
      query.snapshot=[stamp.batch||'',stamp.updatedAt||'',stamp.revision??null];
    }
    const res=await fetch(apiUrl('/api/v1/ledger/'+ds.id+'/'+fmt),{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...query,keys,selection})});
    if(!res.ok)throw Error((await res.json()).error);
    const url=URL.createObjectURL(await res.blob()),a=document.createElement('a');
    a.href=url;a.download=tb.title+'.'+fmt;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
    toast(selection?'已导出所选 '+(selection.total||selection.records.length)+' 条的可见数据列':'已导出全部命中记录的可见数据列');
  }
  function ledgerTools(body,tb,ds,st){
    const state=()=>({kw:st.kw,searches:st.searches||{},filters:st.filters,sort:st.sort,group:st.group||'',size:st.size||50});
    const cache='cd.views.'+project.id+'.'+(project.viewer||'local')+'.'+tb.id+'.'+ds.id;
    const views=stored(cache,[]);
    const bar=document.createElement('div');bar.className='cd-ledger';
    const redraw=()=>{st.selected.clear();delete st.exportAll;renderCanvas();};
    const choose=(name,pairs,val,change)=>{
      const sel=document.createElement('select');sel.className='sel-in';sel.title=name;sel.setAttribute('aria-label',name);
      sel.innerHTML=options(pairs,val);sel.onchange=()=>change(sel.value);bar.append(sel);
    };
    const input=document.createElement('input');input.type='search';input.className='sel-in';input.placeholder='检索全部记录';input.value=st.kw;input.dataset.searchId=tb.id;
    input.oninput=()=>{st.kw=input.value;const pos=input.selectionStart;redraw();const next=$$('input[data-search-id]').find(i=>i.dataset.searchId===tb.id);next?.focus();next?.setSelectionRange(pos,pos);};
    if(!activeSchema().blocks.some(b=>b.config?.controls?.some(c=>c.kind==='search' && controlsTable(c,tb.id))))bar.append(input);
    choose('按字段分组',[['','不分组'],...ds.columns.map(c=>[c.key,'按'+c.label])],st.group,v=>{st.group=v;redraw();});
    if(!editMode&&studioKit?.tables.some(p=>p.id===tb.config.tablePreset)){
      const {hidden,order,widths,pinned,density,aggs}=tb.config;
      bar.append(act('视图',()=>studioKit.viewMenu(tb,st,st.batch?.rows||[],canDo('export'),{
        cache,layout:{hidden,order,widths,pinned,density,aggs}
      })));
    }else{
      choose('个人视图',[['','切换视图'],['reset','清空筛选'],...views.map((v,i)=>[String(i),v.name])],'',v=>{
        if(!v)return;
        const view=views[Number(v)];
        if(view) {Object.assign(st,{searches:{}},view.query);Object.assign(tb.config,view.layout);}
        else Object.assign(st,{kw:'',filters:{},searches:{},sort:null,group:''});
        redraw();
      });
      bar.append(act('保存视图',()=>{
        const name=prompt('保存当前筛选、分组、排序和字段排版，输入视图名称')?.trim();
        if(!name)return;
        if(views.some(v=>v.name===name) && !confirm('覆盖同名个人视图？'))return;
        const {hidden,order,widths,pinned,density,aggs}=tb.config;
        remember(cache,[{name,query:state(),layout:{hidden,order,widths,pinned,density,aggs}},...views.filter(v=>v.name!==name)]);
        renderCanvas();
      }));
    }
    bar.append(act('筛选',()=>{
      panel('全表筛选','多个条件同时生效，按字段精确匹配。留空即不限。','<div class="ws-form-grid">'+ds.columns.map(c=>`<label>${esc(c.label)}<input name="${esc(c.key)}" value="${esc(st.filters[c.key]||'')}"></label>`).join('')+'</div>','应用筛选',fd=>{
        st.filters=Object.fromEntries([...fd].filter(([,v])=>v!==''));desk.close();redraw();
      });
      recordFields($('#wsBody .ws-form-grid'));
    }));
    for(const [k,v] of Object.entries(st.filters))if(v)bar.append(act(v+' ×',()=>{delete st.filters[k];redraw();}));
    if(ds.model && ds.writable!==false && canDo('write')){
      const upload=act('导入',()=>importPanel(ds));
      upload.disabled=editMode;bar.append(upload);
      if(st.selected.size&&tb.config.selectionTools==='off'&&st.batch?.canDelete===true){
        const remove=act('删除选中',async()=>{
          const records=st.batch.rows.filter(r=>st.selected.has(r.id)).map(r=>({id:r.id,version:r._version}));
          if(confirm('确认删除本页选中的 '+records.length+' 条记录？'))await writeModel(ds,{op:'delete',records});
        },'btn xs danger');
        remove.disabled=editMode;bar.append(remove);
      }
    }
    if(canDo('export'))bar.append(act('Excel',()=>exportLedger(tb,'xlsx')),act('CSV',()=>exportLedger(tb,'csv')));
    const pager=document.createElement('div');pager.className='cd-ledger cd-pager';
    const pageSize=st.size||tb.config.pageSize||50,joined=tb.config.frameMode==='joined';
    const n=st.batch?.total??0,last=Math.max(1,Math.ceil(n/pageSize));
    pager.toggleAttribute('data-single',last===1&&!st.busy&&!st.failure);
    const info=document.createElement('span');
    info.textContent=st.failure||(st.busy?'正在查询…':`共 ${n.toLocaleString()} 条 · ${st.page} / ${last} 页`);
    if(joined&&!st.failure&&!st.busy)info.textContent='第 '+(n?(st.page-1)*pageSize+1:0)+'–'+Math.min(n,st.page*pageSize)+' 条，共 '+n+' 条';
    pager.append(info);
    const jump=(label,page)=>{
      const btn=act(label,()=>{st.page=page;redraw();});
      btn.disabled=!!st.busy||page<1||page>last;pager.append(reviewControl(btn));
    };
    choose('每页行数',[...new Set([20,50,100,200,500,pageSize])].sort((a,b)=>a-b).map(n=>[String(n),n+(joined?' 条':' 条/页')]),String(pageSize),n=>{st.size=Number(n);redraw();});
    if(joined)pager.append('每页',bar.lastElementChild);
    jump('上一页',st.page-1);
    if(joined)pager.append((st.page||1)+' / '+last);
    jump('下一页',st.page+1);
    bar.append(act('刷新',()=>{st.queryKey=null;redraw();}),pager);
    bar.onpointerdown=e=>e.stopPropagation();bar.onclick=e=>e.stopPropagation();
    body.append(bar);
  }

  // Accounts belong to the server hosting the project. A local project needs no login.
  const rightNames={write:'写入业务数据',export:'导出表格',flow:'发起流程',approve:'复核流程',service:'调用服务与 AI',audit:'查看审计'};
  function setupProjectTools(){
    if(project.team)$('#auditClearBtn').hidden=true;
    const bar=document.createElement('nav');
    bar.id='cdTeam';bar.setAttribute('aria-label','运行工具');
    if(canDo('flow')||canDo('approve')||canDo('audit'))bar.append(act('流程与待办',flowPanel));
    if(canDo('admin'))bar.append(act('系统管理',systemPanel));
    if(project.team)bar.append(act(project.viewer,()=>teamPanel()));
    if(bar.childElementCount)document.body.append(bar);
  }
  function infoRow(host,name,note,...buttons){
    const row=document.createElement('div');row.className='ws-line cd-line';
    row.innerHTML=`<div><b>${esc(name)}</b><small>${esc(note)}</small></div>`;
    if(buttons.length){
      const actions=document.createElement('div');actions.className='ws-inline';actions.append(...buttons);row.append(actions);
    }
    host.append(row);
  }
  const passwordInput=`<input type="password" name="password" minlength="10" maxlength="192" autocomplete="new-password" placeholder="至少 10 个字符">`;
  async function teamPanel(kind='',verb='',key=''){
    const admin=canDo('admin');
    const update=async(path,values)=>{
      await projectRequest('team/'+path,{...values,confirmed:true});
      if(['enable','logout','password'].includes(path))location.reload();
      else {await syncSystemTables(activeSchema(),true);await teamPanel();}
    };
    const passwordPanel=initial=>{
      panel(initial?'开启团队模式':'修改管理员密码','本项目将要求使用账号登录。请妥善保存管理员账号 admin 和密码。',
        `<div class="ws-form-grid"><label>管理员密码${passwordInput}</label><label>再次输入${passwordInput.replace('name="password"','name="repeat"')}</label></div>
        <label class="ws-inline"><input required type="checkbox">我已记住密码，确认启用登录保护</label>`,
        initial?'确认开启':'更新并重新登录',async fd=>{
          if(!fd.get('password')||fd.get('password')!==fd.get('repeat'))throw Error('请填写两次相同的密码。');
          await update(initial?'enable':'password',{password:fd.get('password')});
        });
    };
    const audit=async()=>{
      const {events}=await projectRequest('team/events');
      panel('操作审计','最近 200 条项目操作，包含登录、授权、业务写入、发布及被拒绝的请求。','<div class="ws-line" id="backTeam"></div>');
      $('#backTeam').append(act('返回账号',teamPanel));
      for(const ev of events)infoRow(panelBody,ev.actor+' · '+ev.action+'  '+ev.target,ev.at+'    '+(ev.status<400?'成功':'未通过')+'  '+ev.status);
      if(!events.length)panelBody.append('还没有操作记录。');
    };
    const {members,jobs}=admin&&project.team?await projectRequest('team'):{};
    const memberForm=m=>{
      const choices=Object.keys(jobs).filter(k=>k!=='管理员').map(k=>[k,k]);
      panel(m?'调整成员':'添加成员','每人一个部门和岗位。调整授权或停用后，原登录会话立即失效。',
        `<div class="ws-form-grid">
        <label>登录账号<input name="login" required maxlength="40" value="${esc(m?.login||'')}" ${m?'readonly':'autofocus'}></label>
        <label>所属部门<input name="dept" maxlength="40" required value="${esc(m?.dept||'')}"></label>
        <label>岗位<select name="job">${options(choices,m?.job||'只读成员')}</select></label>
        <label>${m?'重设密码，留空保留原密码':'初始密码'}${passwordInput}</label></div>
        <label class="ws-inline"><input type="checkbox" name="active" ${!m||m.active?'checked':''}>允许登录</label>`,
        '保存成员',async fd=>{
          if(!confirm('确认此成员的部门、权限和登录状态？'))return;
          await update('member',{...Object.fromEntries(fd),editing:!!m,active:fd.has('active')});
        });
    };
    const jobForm=job=>{
      panel(job?'岗位授权':'新增岗位','勾选该岗位允许执行的操作。业务权限和数据范围另行设置。保存后该岗位的成员需要重新登录。',
        `<label>岗位名称<input name="job" maxlength="30" required value="${esc(job||'')}" ${job?'readonly':'autofocus'}></label>
        <div class="ws-form-grid" style="margin-top:16px">${Object.entries(rightNames).map(([key,label])=>
          `<label class="ws-inline"><input type="checkbox" name="rights" value="${key}" ${job&&jobs[job].includes(key)?'checked':''}>${label}</label>`).join('')}</div>`,
        '保存岗位',async fd=>{
          if(!job && Object.hasOwn(jobs,fd.get('job')))throw Error('岗位已存在，请在原岗位中修改。');
          if(confirm('确认将权限应用到该岗位的全部成员？'))await update('job',{job:fd.get('job'),permissions:fd.getAll('rights')});
        });
    };
    if(kind==='audit'&&canDo('audit'))return audit();
    if(kind==='enable'&&!project.team&&admin&&!runOnly)return passwordPanel(true);
    if(admin&&project.team&&['new','edit'].includes(verb)){
      if(key==='admin'||key==='管理员')throw Error('管理员请在账号面板维护。');
      if(kind==='members'){
        const member=members.find(m=>m.login===key);
        if(key&&!member)throw Error('成员已发生变化，请刷新。');
        return memberForm(member);
      }
      if(kind==='jobs')return jobForm(key);
    }
    panel(admin?'团队与权限':'我的账号',project.team?'已登录为 '+project.viewer+' · 授权范围仅限此项目。':'当前为本机个人模式，可直接试用。开启团队模式后，搭建和运行入口均需登录。','<div id="accountBar" class="ws-line"></div><div class="cd-list" id="teamList"></div>');
    const bar=$('#accountBar'),list=$('#teamList');
    if(admin)bar.append(act('系统管理',systemPanel));
    if(canDo('audit'))bar.append(act('操作审计',audit));
    if(project.team){
      if(admin)bar.append(act('修改管理员密码',()=>passwordPanel(false)));
      bar.append(act('退出登录',()=>update('logout',{})));
    }else{
      if(!runOnly)bar.append(act('开启团队模式',()=>passwordPanel(true),'btn primary'));
      infoRow(list,'业务经办','录入、导出数据，发起流程');
      infoRow(list,'独立复核','复核他人发起的流程，查看审计');
      infoRow(list,'只读成员','浏览运行页和台账');
      return;
    }
    if(!admin){
      infoRow(list,'当前权限',['读取数据',...project.permissions.map(k=>rightNames[k])].join(' · '));
      return;
    }
    infoRow(list,'项目成员',members.length+' 人',act('添加成员',()=>memberForm(),'btn primary xs'));
    for(const m of members)infoRow(list,m.login,m.dept+' · '+m.job+(m.active?'':' · 已停用'),...(m.login==='admin'?[]:[act('调整',()=>memberForm(m))]));
    infoRow(list,'岗位授权','管理员独有搭建、发布与账号管理权限',act('新增岗位',()=>jobForm()));
    for(const [job,rights] of Object.entries(jobs))if(job!=='管理员')infoRow(list,job,['读取数据',...rights.map(k=>rightNames[k])].join(' · '),act('授权',()=>jobForm(job)));
  }


  const nodeLabels={boardMove:'更新看板状态',collect:'数据采集与快照',code:'Python 积木',formula:'公式计算',group:'循环与并行计算',condition:'条件分支',summary:'台账统计',approval:'人工复核',extract:'本地文档识别',ai:'AI 结构化识别',service:'积木后端服务',log:'记录结果',record:'写入数据模型'};
  const runLabels={interrupted:'中断，需核查',running:'运行中',waiting:'待复核',failed:'执行失败',rejected:'已驳回',done:'已完成'};
  const pretty=value=>esc(JSON.stringify(value,null,2));
  const hasExternal=spec=>spec.nodes.some(n=>['ai','service'].includes(n.type)||(n.type==='code'&&!n.pure));
  async function attachFlowChoices(select,ctrl){
    const group=document.createElement('optgroup');group.label='项目流程';
    select.append(group);
    const current=ctrl.action;
    if(current?.startsWith('flow:'))group.append(new Option('已绑定流程 · '+ctrl.label,current,true,true));
    try{
      const {flows}=await projectRequest('flows');
      if(!select.isConnected||select.value!==current)return;
      for(const spec of flows){
        const value='flow:'+spec.id;
        if(value===current)group.firstElementChild.textContent=spec.name;
        else group.append(new Option(spec.name,value));
      }
    }catch{/* Keep the saved binding when the project host is unavailable. */}
  }
  const acceptsDocument=spec=>spec.nodes.some(n=>n.type==='extract'||n.type==='ai');
  const documentBridge=Object.freeze({
    async list(){
      if(!canDo('flow'))return [];
      return (await projectRequest('flows')).flows.filter(acceptsDocument).map(({id,name})=>({id,name}));
    },
    async readWord(file){
      if(!canDo('flow'))throw Error('当前岗位不能读取流程文档');
      if(!/\.docx$/i.test(file.name)||file.size>8*1024*1024)throw Error('请选择不超过 8 MB 的 Word 文档。');
      const base64=await new Promise((resolve,reject)=>{
        const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(Error('文件读取失败'));r.readAsDataURL(file);
      });
      return (await projectRequest('capabilities/docx-text',{base64})).text;
    },
    open:(id,text)=>openFlowById(id,null,{},String(text??''))
  });
  async function openFlowById(id,table,mapping={},documentText=null,sourceButton=null){
    if(!canDo('flow'))throw Error('当前岗位不能发起流程');
    const spec=(await projectRequest('flows')).flows.find(f=>f.id===id);
    if(!spec)throw Error('找不到已绑定的流程');
    if(table){
      const active=getTableState(table.id).activeRowId;
      const row=active && getFilteredRowsForTable(table).find(r=>r.id===active);
      if(row)for(const k of Object.keys(spec.defaults))if(Object.hasOwn(row,k))spec.defaults[k]=row[k];
    }
    for(const k of Object.keys(mapping))if(!Object.hasOwn(spec.defaults,k))throw Error('流程输入已变更，请检查映射');
    Object.assign(spec.defaults,mapping);
    if(documentText!==null && (!acceptsDocument(spec)||!documentText.trim()||documentText.length>16000))
      throw Error('请核对文档流程与正文长度。');
    flowRun(spec,null,sourceButton);
    if(documentText!==null){
      const area=deskForm.elements.text;
      area.value=documentText;area.oninput();
    }
  }
  function refreshModelTables(id){
    let visible=false;
    for(const state of Object.values(tableStates))if(state.source===id){
      state.queryKey=null;
      visible=true;
    }
    if(visible)renderCanvas();
  }
  function showFlowResult(result,back){
    const last=result.steps.at(-1);
    if(result.state==='done'&&['record','boardMove'].includes(last?.type)){
      refreshModelTables(last.source);
      if(!runOnly||project.view==='run')events?.postMessage({modelRows:last.source});
    }
    if(project.view==='edit'&&result.state==='failed'&&autoDiagnosis)return backendPanel('issues');
    return flowPanel(result.id,back);
  }
  function processorList(nodes){
    if(!nodes.length)return '<p>无</p>';
    const pairs=(map,input)=>Object.entries(map||{}).map(([key,value])=>input?value+' → '+key:key+' → '+value);
    return '<ol>'+nodes.map(n=>{
      const text=n.type==='formula'?n.key+' = '+n.expr:
        [n.label||nodeLabels[n.type],...pairs(n.inputs,true),...pairs(n.outputs,false)].join(' · ');
      return '<li>'+esc(text)+'</li>';
    }).join('')+'</ol>';
  }

  // Only backend steps prove execution. Import and inline validation are UI stages.
  function documentStages(doc,phase,run=null){
    const waiting=run?.state==='waiting',done=run?.state==='done',rejected=run?.state==='rejected';
    const steps=new Map(run?.steps.map(step=>[step.type,step]));
    const state=type=>{
      const step=steps.get(type);
      return step?.error?'error':step?'done':'';
    };
    const extract=state(doc.provider==='local'?'extract':'ai');
    const extra=doc.processors||[];
    const checked=run?.steps.filter(s=>s.index===extra.length+2&&s.type==='service').at(-1);
    const check=doc.check?(checked?.error?'error':checked?'done':''):done?'done':'';
    const stages=[
      ['page','导入 Word',phase==='input'?'current':extract?'done':'','也可粘贴正文'],
      ['search','提取 '+doc.fields.length+' 要素',extract,doc.provider==='local'?'本地识别':doc.provider==='cli'?'Codex CLI':'模型 API'],
      ['tune','必填检查',check,doc.check?'独立检查':'复核时检查'],
      ['guide','人工复核',waiting?'current':rejected?'rejected':state('approval'),'核对原文'],
      ['table','写入台账',state('record'),rejected?'未写入':'通过后写入']
    ];
    const labels={done:'已完成',error:'失败',current:waiting?'待复核':'当前步骤',rejected:'已驳回'};
    const short=['导入','提取','检查','复核','入库'];
    const path=`<ol class="cd-stages" aria-label="文档流程">${stages.map(([icon,title,status,hint],i)=>
      `<li data-state="${status}" ${status==='current'?'aria-current="step"':''}>
        <span>${glyph(icon,16)}</span><b data-short="${short[i]}" aria-label="${title}">${title}</b><small ${i===2?'id="cdCheckState"':''}>${labels[status]||hint}</small>
      </li>`).join('')}</ol>`;
    if(!extra.length)return path;
    return path+`<details class="cd-diff" ${phase==='input'?'open':''}><summary>提取后处理 · ${extra.length} 步</summary>${processorList(extra)}</details>`;
  }

  function queryInputs(spec){
    const args=spec?.nodes?.[0]?.selection?.args;
    if(!args||Object.keys(spec.defaults||{}).length!==args.length)return null;
    const keys=args.map((_,i)=>'条件'+(i+1));
    if(!keys.every(k=>Object.hasOwn(spec.defaults,k)))return null;
    const ops={contains:'搜索',equal:'等于',oneOf:'多选，逗号分隔',minimum:'下限',between:'起始日期/结束日期',year:'年份'};
    return {
      fields:required=>args.map(({field,op},i)=>`<label>${keys[i]} · ${esc(field||'全表')} · ${ops[op]}<input name="query${i}" autocomplete="off" maxlength="2000" value="${esc(spec.defaults[keys[i]]??'')}" ${required?'required':'placeholder="运行时填写"'}></label>`).join(''),
      values:fd=>Object.fromEntries(keys.map((key,i)=>[key,fd.get('query'+i)]))
    };
  }

  function flowRun(spec,retry=null,sourceButton=null,back=null){
    const inputs=!retry&&queryInputs(spec);
    if(spec?.nodes[0]?.type==='collect')return runCollection(spec);
    const external=retry?retry.external:hasExternal(spec);
    const mapping=(retry||spec).document;
    const doc=retry||spec.nodes.some(n=>['extract','ai'].includes(n.type));
    const plan=retry?'从失败节点继续。先核对前次服务是否已受理，已完成的步骤保留。':mapping?
      '复核通过后写入「'+mapping.name+'」':spec.nodes.map(n=>n.label||nodeLabels[n.type]+(n.action?' · '+n.action:'')).join(' → ');
    const consent=mapping?(mapping.provider==='local'?'允许执行本次流程中的本地积木服务':'允许将本次正文发给所选模型并执行已列出的步骤'):'允许将本次原文或字段发送至已配置的 AI 或积木服务';
    panel((retry?'重试 · ':'运行 · ')+(retry||spec).name,plan,
      `${mapping?documentStages(mapping,'input'):retry?`<pre class="cd-code">${pretty(retry.fields)}</pre>`:inputs?inputs.fields(true):`<label>输入字段（JSON 对象）<textarea name="fields" class="cd-memo" rows="5" required>${pretty(spec.defaults)}</textarea></label>`}
       ${doc?`<div class="cd-import">
         <div class="ws-line"><b>文档原文</b><small id="docLength"></small></div>
         <div class="cd-source">
           <div class="cd-upload"><span class="btn small">${glyph('send',15)} 导入 Word</span><span id="docFilename">.docx · 最大 8 MB</span>
             <input aria-label="导入 Word" id="flowDoc" type="file" accept=".docx"></div>
           <textarea aria-label="文档原文" name="text" maxlength="16000" rows="7" class="cd-memo" placeholder="在这里粘贴正文，或导入含文字、两列表格的 Word 文档"></textarea>
         </div>
       </div>`:''}
       <p>${mapping?'请核对正文再送审。流程记录只保留要素、原值摘录和复核记录。':'仅填写本次所需的信息。字段、公式和结果会留在项目中，原文不会写入流程记录。'}</p>
       ${external?`<label class="ws-inline"><input required type="checkbox" name="external">${consent}</label>`:''}`,

       retry?'确认重试':mapping?'提取并送审':'确认运行',async fd=>{
         let input={};
         if(!retry&&!mapping){
           if(inputs)input=inputs.values(fd);
           else try{input=JSON.parse(fd.get('fields'));}catch{throw Error('请检查输入字段的 JSON 格式。');}
           if(!input||typeof input!=='object'||Array.isArray(input))throw Error('请输入字段对象。');
         }
         if(mapping&&!String(fd.get('text')||'').trim())throw Error('请先导入 Word 或粘贴正文。');
         if(!mapping&&!confirm('确认按上述步骤运行？入库或服务节点可能写入业务数据。'))return;
         const signal=stage=>{if(sourceButton)motionKit?.signal(sourceButton,stage);};
         signal('pending');
         let res;
         try{
           res=await projectRequest('flows/'+(retry||spec).id+(retry?'/retry':'/run'),{
             input,revision:spec?.revision,text:fd.get('text')||'',externalConfirmed:fd.has('external'),confirmed:true});
         }catch(e){signal('error');throw e;}
         signal(res.state==='done'?'success':res.state==='failed'?'error':'');
         await showFlowResult(res,back);
       });
    if(doc){
      const area=deskForm.elements.text;
      area.oninput=()=>{$('#docLength').textContent=area.value.length.toLocaleString('zh-CN')+' / 16,000 字符';};
      area.oninput();
    }
    if(doc)$('#flowDoc').onchange=async e=>{
      const file=e.target.files[0];if(!file)return;
      const picker=e.target,area=deskForm.elements.text;
      picker.disabled=area.disabled=$('#wsApply').disabled=true;
      area.value='';area.oninput();$('#docFilename').textContent='正在读取…';
      try{
        const text=await documentBridge.readWord(file);
        if(picker.isConnected){area.value=text;area.oninput();$('#docFilename').textContent=file.name;$('#wsError').textContent='';}
      }catch(err){if(picker.isConnected){$('#docFilename').textContent='读取失败，请重新选择';picker.value='';$('#wsError').textContent=err.message;}}
      finally{if(picker.isConnected)picker.disabled=area.disabled=$('#wsApply').disabled=false;}
    };
  }
  const cdWeek=['周一','周二','周三','周四','周五','周六','周日'];
  function timeFields(p,sources=[]){
    return `<label>触发方式<select name="period">${options([['manual','手动'],['interval','固定间隔'],['daily','每日'],['weekly','每周'],['event','上游流程完成']],p.kind)}</select></label>
      <label>上游流程<select required name="after">${options([['','选择流程'],...sources.map(f=>[f.id,f.name])],p.after||'')}</select></label>
      <label>批次处理<select name="delivery">${options([['latest','合并通知，读取最新数据'],['all','逐批排队，保留上游快照']],p.delivery||'latest')}</select></label>
      <label>执行间隔（秒）<input type="number" min="60" max="31536000" name="seconds" required value="${p.seconds||300}"></label>
      <label>星期<select name="weekday">${options(cdWeek.map((d,i)=>[String(i),d]),String(p.weekday??0))}</select></label>
      <label>北京时间<input type="time" required name="clock" value="${esc(p.at||'12:00')}"></label>`;
  }
  function bindPeriod(){
    const period=panelBody.querySelector('[name=period]');
    period.onchange=()=>{
      for(const [name,active] of Object.entries({after:['event'],delivery:['event'],seconds:['interval'],weekday:['weekly'],clock:['daily','weekly']})){
        const control=panelBody.querySelector('[name='+name+']');
        control.disabled=!active.includes(period.value);
        control.parentElement.style.display=control.disabled?'none':'';
      }
    };
    period.onchange();
  }
  function readPeriod(fd){
    return {kind:fd.get('period'),after:fd.get('after'),delivery:fd.get('delivery'),seconds:Number(fd.get('seconds')),weekday:Number(fd.get('weekday')),at:fd.get('clock')};
  }
  function periodName(p){
    if(p.kind==='manual')return '手动';
    if(p.kind==='event')return p.delivery==='all'?'上游完成 · 逐批':'上游完成时';
    return p.kind==='interval'?'每 '+p.seconds+' 秒':(p.kind==='daily'?'每日':cdWeek[p.weekday])+' '+p.at+' 北京时间';
  }
  function runtimePlan(spec,flows){
    const p=spec.schedule.kind==='manual'&&!spec.schedule.params?(spec.defaultPlan||spec.schedule):spec.schedule;
    const values=Object.keys(spec.defaults);
    panel('运行设置 · '+spec.name,'仅修改当前独立应用。间隔最短 60 秒，停机错过多个周期时只补一次。',
      `<div class="ws-form-grid">${timeFields(p,flows.filter(f=>f.id!==spec.id))}</div>`+(values.length?`<b>运行参数</b><div class="ws-form-grid">${values.map((k,i)=>
        `<label>${esc(k)}<input name="param${i}" value="${esc(String(spec.defaults[k]??''))}"></label>`).join('')}</div>`:'')+
      (spec.nodes[0]?.type==='collect'?'<p>确认后授权本机读取绑定的接口，校验通过后更新数据集。来源或规则变化须重新确认。</p>':'<p>应用升级保留这里的时间和参数。普通定时任务只执行本地只读步骤。</p>'),
      '保存设置',async fd=>{
        const params={};
        values.forEach((k,i)=>{
          const raw=fd.get('param'+i), orig=spec.defaults[k];
          if(raw===String(orig??'')){
            if(Object.hasOwn(spec.schedule.params||{},k))params[k]=orig;
            return;
          }
          if(typeof orig==='number'&&(!raw.trim()||!Number.isFinite(Number(raw))))throw Error(k+' 需要数字');
          if(typeof orig==='boolean'&&!['true','false'].includes(raw))throw Error(k+' 需要 true 或 false');
          params[k]=typeof orig==='number'?Number(raw):typeof orig==='boolean'?raw==='true':raw;
        });
        await savePeriod(spec,readPeriod(fd),false,params);
      });
    bindPeriod();
  }
  async function savePeriod(spec,schedule,paused,params,done=flowPanel){
    const description=paused?'暂停定时任务':periodName(schedule);
    const collect=spec.nodes[0]?.type==='collect'&&!paused&&schedule.kind!=='manual';
    let notice='';
    if(collect){
      const s=(await datasetInfo()).find(d=>d.binding===spec.nodes[0].binding);
      if(!s?.ready)throw Error('请先检查来源与本地映射。');
      notice='将授权读取 '+s.host+' 的「'+s.name+'」v'+s.version+' 并更新数据集。';
    }
    if(!confirm('确认将「'+spec.name+'」设为'+description+'？'+notice))return;
    await projectRequest('flows/'+spec.id+'/schedule',{confirmed:true,revision:spec.revision,schedule,paused,params,
      expectedSchedule:spec.schedule,collectionConfirmed:collect});
    await done();
  }

  async function runtimeDiagnostics(data){
    const info=await projectRequest('flows/diagnostics');
    const status=info.owner==='preview'?'版本预览 · 不调度':info.owner==='center'&&project.standalone?'调度由原项目中心负责，未探测远端':
      (info.owner==='runtime'?'独立调度':'项目中心调度')+(info.alive?' · 运行中':' · 未运行');
    panel('运行诊断',status+' · '+info.checkedAt,
      '<div class="ws-line" id="runtimeTools"></div><div class="cd-list" id="runtimeChecks"></div><p>待复核与历史失败按最近 100 条可见记录统计。自动执行连续失败三次会暂停。</p>');
    $('#runtimeTools').append(act('返回流程',()=>flowPanel()),act('刷新',async()=>runtimeDiagnostics(await projectRequest('flows'))));
    for(const item of info.flows){
      const f=data.flows.find(x=>x.id===item.id);
      const actions=[];
      if(item.failed)actions.push(act('历史异常',()=>flowPanel(item.failed)));
      if(f?.automatic&&info.owner==='runtime')actions.push(act('运行设置',()=>runtimePlan(f,data.flows)));
      const period=f?(f.schedule.paused?'已暂停 · ':'')+periodName(f.schedule):'请刷新';
      infoRow($('#runtimeChecks'),item.name,period+' · 待复核 '+item.waiting+' · '+(item.issues.join('，')||'未发现配置异常'),...actions);
    }
    if(!info.flows.length)$('#runtimeChecks').textContent='当前版本没有流程。';
  }
  function reviewDocument(run,editable){
    const doc=run.document;
    const box=$('#docReview');
    const changes=run.steps.find(step=>step.type==='approval')?.changes||{};
    const label=document.createElement('div');label.className='ws-line';
    label.innerHTML=`<b>${esc(doc.name)}</b><small aria-live="polite"></small>`;
    box.append(label);
    const host=document.createElement('div');
    box.append(host);
    const columns=new Set(doc.fields.map(f=>f.key));
    const extra=Object.entries(run.fields).filter(([k])=>!columns.has(k)&&!k.startsWith('check.'));
    if(extra.length){
      const summary=document.createElement('p');summary.className='cd-result';
      summary.textContent='处理结果（仅供参考）　'+extra.map(([k,v])=>k+' = '+(v??'空')).join('　·　');
      host.before(summary);
    }
    const rows=doc.fields.map(f=>{
      const name=f.label+(f.unit&&!f.label.includes(f.unit)?'（'+f.unit+'）':'');
      const v=run.fields[f.key],change=changes[f.key];
      return {...f,name,caption:name+(f.required?' *':''),evidence:run.evidence?.[f.key]||'未识别',
        value:editable?String(v??''):(change?(change.before??'空')+' → ':'')+(v??'—')};
    });
    function count(){
      const missing=rows.filter(r=>r.required&&(editable?!r.value.trim():run.fields[r.key]==null)).length;
      if(editable&&!doc.check){
        const status=$('#cdCheckState');
        status.textContent=missing?'待补 '+missing+' 项':'已填齐';
        status.classList.toggle('cd-lack',missing>0);
      }
      label.querySelector('small').textContent=rows.length+' 项 · '+(missing?'缺少 '+missing+' 个必填值':'必填项已齐全')+(run.state==='waiting'?' · 尚未入库':'');
    }
    count();
    const grid=fieldGrid(host,'文档要素复核',rows,[
      {key:'caption',title:'台账字段',width:'27%',locked:true},
      {key:'evidence',title:'原文取值',short:'原文',locked:true},
      {key:'value',title:editable?(matchMedia('(pointer:coarse)').matches?'复核值 · 轻触编辑':'复核值 · 双击编辑'):'当前值',short:editable?'复核值':'当前值',name:r=>r.name,locked:!editable,width:'40%',
        type:r=>r.type==='boolean'?'text':r.type,options:r=>editable&&r.type==='boolean'?[['','请选择'],['是','是'],['否','否']]:null,
        placeholder:r=>r.required?'请补齐':'可留空',maxLength:2000,required:r=>r.required}
    ],{bar:label,minimum:0,change:count});
    return ()=>Object.fromEntries(grid.validate().map(r=>[r.key,r.value.trim()||null]));
  }

  async function flowPanel(focusId,back,timing){
    if(trial){
      const data={flows:[]};
      panel('流程编排','可新建多份流程，自动保存到项目数据目录。建项时一并带入，定时计划默认暂停。',
        '<div class="ws-line" id="flowBar"><b>流程草稿 · '+studioDrafts.flow.length+'</b></div><div id="flowDrafts"></div>');
      $('#flowBar').append(act('新建流程',()=>flowDesign(null,data),'btn primary'),
        act('使用复核示例',()=>flowDesign(null,data,'review')));
      draftRows($('#flowDrafts'),'flow',item=>flowDesign(item,data),flowPanel);
      return;
    }
    const data=await projectRequest(back?'flows/'+focusId:'flows');
    const editor=!runOnly&&canDo('admin');
    const readOnly=back&&data.owner==='preview';
    if(editor&&!data.owner)data.legacy=true;
    const detail=run=>{
      const meta=run.actor+' 发起 · '+run.created+' · 第 '+run.attempt+' 次执行 · v'+run.revision+
        (run.finished?(run.state==='waiting'?' · 送审 ':' · 本轮结束 ')+run.finished+' · '+run.duration+' 秒':'')+(run.heartbeat?' · 心跳 '+run.heartbeat:'');
      const doc=run.document;
      panel(run.name+' · '+runLabels[run.state],doc?run.actor+' 发起 · '+run.created+' · v'+run.revision:meta,
        doc?`${documentStages(doc,'result',run)}<div id="docReview"></div>
          <details class="cd-history" ${['failed','interrupted'].includes(run.state)?'open':''}>
            <summary>执行过程 · ${run.steps.length} 条记录</summary><p>${esc(meta)}</p><div id="docLog"></div>
          </details>`:`<div class="ws-line" id="runBar"></div><b>当前字段</b><pre class="cd-code">${pretty(run.fields)}</pre><b>执行过程</b>`);
      const span=taskTimeline(panelBody,run.timeline,{open:true,focus:timing,reason:s=>{
        if(s.state!=='failed')return '';
        const step=run.steps.filter(x=>x.index===s.index)[(s.attempt||1)-1];
        return step?.error||run.steps.find(x=>x.index===s.index&&x.error)?.error||'请核对执行过程。';
      }});
      panelBody.prepend(span);
      if(run.state==='running'){
        const live=()=>desk.open&&span.isConnected;
        let stamp=JSON.stringify(run.timeline);
        const refresh=async()=>{
          if(!live())return;
          try{
            const next=await projectRequest('flows/'+run.id);
            if(!live())return;
            const latest=next.runs.find(r=>r.id===run.id);
            if(!latest)throw Error();
            if(latest.state!==run.state||stamp!==JSON.stringify(latest.timeline))return detail(latest);
            setTimeout(refresh,1500);
          }catch{
            if(live())span.replaceWith(act('执行记录已离线，点击刷新',()=>flowPanel(run.id,back,timing)));
          }
        };
        setTimeout(refresh,1500);
      }
      if(run.boardMove)infoRow(panelBody,'本次状态调整',run.boardMove);
      const allowed=!readOnly&&canDo('approve')&&(!project.team||run.actor!==project.viewer);
      const read=doc?reviewDocument(run,run.state==='waiting'&&allowed):null;
      for(const step of run.steps){
        if(step.type==='collect'&&step.report)batchInfo(panelBody,step.report,[]);
        const values=step.type!=='approval'&&step.changes?Object.entries(step.changes).map(([k,v])=>k+' = '+(v.after??'空')).join('，'):'';
        infoRow(doc?$('#docLog'):panelBody,step.index+'  '+nodeLabels[step.type]+(step.reviewer?' · '+step.reviewer:''),
          [step.at,step.label||step.action,step.expr,step.key,step.error||String(step.result),values,step.jump?'转至 '+step.jump:''].filter(Boolean).join('  ·  '));
      }
      const bar=doc?$('#wsFootTools'):$('#runBar');
      bar.append(back?act('返回看板',back):act('返回流程',()=>flowPanel()));
      if(run.state==='waiting'){
        const hint=project.team?'由发起人之外的复核人员确认。':'个人模式下可自行复核。';
        if(doc){
          const notice=document.createElement('p');notice.textContent=hint;
          $('#docReview').append(notice);
        }else infoRow(panelBody,'等待人工复核',hint);
        if(allowed){

          for(const accept of [false,true])bar.append(act(accept?(read?'确认复核并入库':'复核通过'):'驳回',async()=>{
            const reviewed=accept&&read?read():undefined;
            if(!confirm(accept?(read?'确认写入「'+run.document.name+'」一条记录？':'确认通过并继续执行后续步骤？'):'确认驳回并终止流程？'))return;
            const result=await projectRequest('flows/'+run.id+'/approve',{confirmed:true,accept,reviewed});
            await showFlowResult(result,back);
          },accept?'btn primary xs':'btn xs'));
        }
      }
      if(run.steps.some(s=>s.type==='collect')){
        const current=data.flows.find(f=>f.id===run.flowId);
        if(current)bar.append(act('采集与快照',()=>datasetDetail(current.nodes[0].source)));
        if(!readOnly&&current&&run.state==='failed'&&canDo('flow'))bar.append(act('按当前规则重跑',()=>runCollection(current,back)));
      }else if(!readOnly&&!run.boardMove&&!run.event?.id&&run.state==='failed'&&run.attempt<4&&run.actor===project.viewer&&canDo('flow'))
        bar.append(act('重试失败节点',()=>flowRun(null,run,null,back)));
    };
    const selected=data.runs.find(r=>r.id===focusId);
    if(selected)return detail(selected);
    panel(editor?'流程编排':'流程与待办',editor?'按执行顺序添加节点，将已保存的流程绑定到当前画布。':(data.owner==='runtime'?'独立后台负责调度。首次使用请在运行设置中确认时间。':data.owner==='preview'?'版本预览仅手动运行。下载独立包后可启用定时。':'定时任务由原项目中心执行。本页可手动运行。'),
      '<div class="ws-line" id="flowBar"></div><div id="flowList" class="cd-list"></div><div class="ws-line"><b>执行记录</b><small>最近 100 次 · 待复核优先 · 北京时间</small></div><div id="runList" class="cd-list"></div>');
    if(editor){
      $('#flowBar').append(act('中台设计',()=>backendPanel('links')),act('新建流程',()=>flowDesign(null,data),'btn primary'),
        act('AI 编排',()=>planFlow(),'btn'),
        act('使用复核示例',()=>flowDesign(null,data,'review')),
        act('定时统计示例',()=>flowDesign(null,data,'timer')));
      if(data.contracts?.['core_universal_analytics/compare_values'])
        $('#flowBar').append(act('差额核对示例',()=>flowDesign(null,data,'difference')));
    }
    if(canDo('admin')){
      if(!trial)$('#flowBar').append(act('任务编排中心',()=>dataCenter()));
      $('#flowBar').append(act('运行诊断',()=>runtimeDiagnostics(data)));
    }
    $('#flowBar').append(act('刷新',()=>flowPanel()));
    for(const spec of data.flows){
      const buttons=[];
      if(editor&&!data.legacy)buttons.push(act('AI 调整',()=>reviseFlow(spec,data)));
      if(editor)buttons.push(act('编排',()=>flowDesign(spec,data)),act('添加到画布',async()=>{
        if(collectionOf(spec)){
          const source=await refreshDataset(collectionOf(spec).source);
          desk.close();return addSourceTable(source,source.columns);
        }
        const target=spec.document?.source;
        if(target){
          sourceKinds.set(target,'model');
          await loadProjectSource(target);
        }
        desk.close();if(!editMode)enterEditMode();
        const control={action:'flow:'+spec.id,label:spec.name,zone:'row1-left'};
        if(target){
          if(!forSource(target).length)addSourceTable({id:target,name:spec.document.name},spec.document.fields);
          control.targetTableId=forSource(target)[0].id;
        }
        addToolbarControl('button',control);
      }));
      if(canDo('flow'))buttons.push(act('运行',()=>flowRun(spec),'btn primary xs'));
      const schedule=spec.schedule||{kind:spec.seconds?'interval':'manual',seconds:spec.seconds};
      if(data.owner==='runtime'&&canDo('admin')&&spec.automatic){
        buttons.push(act('运行设置',()=>runtimePlan(spec,data.flows)));
        if(schedule.kind!=='manual')buttons.push(act(schedule.paused?'恢复':'暂停',()=>savePeriod(spec,schedule,!schedule.paused,schedule.params)));
      }
      const next=spec.nextAt?' · 下次 '+new Date(spec.nextAt*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})+' 北京时间':'';
      const when=(schedule.paused?'已暂停 · ':'')+periodName(schedule);
      const latest=data.runs.find(r=>r.flowId===spec.id);
      const last=latest?' · 最近 '+latest.created+' '+runLabels[latest.state]:'';
      const summary=spec.document?'文档提取 · '+spec.document.fields.length+' 个要素 · '+spec.document.name:spec.nodes.map(n=>n.label||nodeLabels[n.type]).join(' → ');
      infoRow($('#flowList'),spec.name,'v'+spec.revision+' · '+when+next+last+' · '+summary,...buttons);
    }
    if(!data.flows.length)$('#flowList').innerHTML=editor?'<p>从复核示例开始，试算预算使用率、判断是否超过 80%，再确认结果。</p>':'<p>还没有发布的流程。</p>';
    for(const r of data.runs)
      infoRow($('#runList'),r.name+' · '+runLabels[r.state],r.actor+' · '+r.created+(r.duration!=null?' · '+r.duration+' 秒':''),act(r.state==='waiting'?'查看复核':'查看结果',()=>detail(r)));
    if(!data.runs.length)$('#runList').innerHTML='<p>运行一次流程后，可在这里查看每一步的结果。</p>';
  }
  function serviceEditor(card,node,data,doc){
    const label=document.createElement('label');
    label.textContent='已安装的后端动作';
    const select=document.createElement('select');
    select.required=true;
    select.add(new Option('请选择动作',''));
    const contracts=data.contracts||{};
    const groups=new Map();
    for(const [ref,title] of Object.entries(data.services)){
      if(doc&&!data.localActions.includes(ref))continue;
      const spec=contracts[ref], name=spec?.group||'其他服务';
      if(!groups.has(name)){
        const group=document.createElement('optgroup');group.label=name;
        groups.set(name,group);select.append(group);
      }
      groups.get(name).append(new Option(spec?spec.name+' · '+spec.pack+(spec.flow?'':'（原积木操作）'):title,ref));
    }
    label.append(select);
    const body=document.createElement('div');
    card.append(label,body);
    select.value=node.action||'';
    select.onchange=()=>{
      node.action=select.value;
      delete node.inputs;delete node.outputs;delete node.contract;delete node.label;
      if(contracts[node.action])node.contract=contracts[node.action].contract;
      draw();
    };
    function draw(){
      body.replaceChildren();
      const spec=contracts[node.action];
      card.querySelector('.cd-node-name').textContent=spec?.name||nodeLabels.service;
      const note=document.createElement('small');body.append(note);
      const changed=node.contract&&node.contract!==spec?.contract;
      note.textContent=changed?'接口已更改，请重新选择动作并核对字段。':spec?
        `${spec.group} · ${spec.effect} · v${spec.version}　${spec.hint}`:
        node.action?'旧版服务会接收全部流程字段。请核对输入与服务地址。':'请在组件管理中启用所需后端，再选择动作。';
      select.setCustomValidity(changed?'请重新选择动作':spec&&!spec.flow?'此动作请在原积木中操作':'');
      if(changed||!spec)return;
      if(!spec.flow){
        const summary=document.createElement('p');
        summary.textContent='请在原积木操作。需核对的内容包括'+Object.values(spec.inputs).map(x=>x.label).join('、')+'。';
        body.append(summary);return;
      }
      const types={number:'数字','number?':'数字或空',text:'文本',boolean:'是或否',count:'列表数量',fields:'多字段',numbers:'多项数字'};
      const fallback=(side,key)=>side==='inputs'?(spec.bindings?.[key]||key):key.split('.').at(-1);
      for(const side of ['inputs','outputs']){
        const entries=Object.entries(spec[side]);
        if(!entries.length)continue;
        const input=side==='inputs';
        const part=document.createElement('details');
        part.open=input;
        const title=document.createElement('summary');
        const describe=()=>{
          title.textContent=input?'输入字段 · 引用默认值或上一步结果':
            '输出到 · '+entries.map(([k])=>node.outputs?.[k]||fallback(side,k)).join('、');
        };
        describe();
        const grid=document.createElement('div');
        const rows=entries.map(([key,meta])=>({key,label:meta.label+(meta.required?' *':''),type:types[meta.type],binding:node[side]?.[key]??''}));
        part.append(title,grid);
        fieldGrid(grid,input?'输入字段映射':'输出字段映射',rows,[
          {key:'label',title:input?'输入参数':'输出参数',locked:true},
          {key:'type',title:'类型',width:100,locked:true},
          {key:'binding',title:input?'取自 · 双击编辑':'输出到 · 双击编辑',placeholder:r=>fallback(side,r.key),name:r=>r.label}
        ],{minimum:394,change:r=>{
          node[side]??={};
          if(r.binding)node[side][r.key]=r.binding;
          else delete node[side][r.key];
          describe();
        }});
        if(!doc&&input&&Object.keys(spec.example).length){
          const tools=document.createElement('div');tools.className='ws-inline';
          const status=document.createElement('small');status.setAttribute('role','status');
          status.textContent=spec.bindings?'多字段用逗号分隔。留空使用提示中的字段名。':'留空使用提示中的字段名。';
          tools.append(act('填入示例',()=>{
            const area=deskForm.elements.defaults;
            let defaults;
            try{defaults=JSON.parse(area.value||'{}');}catch{throw Error('请先检查默认输入的 JSON 格式。');}
            if(!defaults||typeof defaults!=='object'||Array.isArray(defaults))throw Error('默认输入应为字段对象。');
            const remap={...node.inputs};
            for(const [key,example] of Object.entries(spec.bindings||{})){
              const mapped=(node.inputs?.[key]||example).split(/[，,]/).map(x=>x.trim());
              example.split(',').forEach((k,i)=>{remap[k]=mapped[i]||k;});
            }
            let count=0;
            for(const [k,val] of Object.entries(spec.example)){
              const name=remap[k]||k;
              if(!Object.hasOwn(defaults,name)&&!['__proto__','constructor','prototype'].includes(name)){
                defaults[name]=k==='template'?val.replace(/\{\{([\w.-]+)\}\}/g,(_,field)=>'{{'+(remap[field]||field)+'}}'):val;
                count++;
              }
            }
            area.value=JSON.stringify(defaults,null,2);
            status.textContent=count?`已补充 ${count} 个默认值，保留已有输入。`:'默认输入已有同名字段，已保留。';
          }),status);
          part.append(tools);
        }
        body.append(part);
      }
    }
    draw();
  }
  async function flowDesign(spec,data,template='',afterSave=null){
    if(spec?.nodes[0]?.type==='collect')return collectionEditor(spec);
    if(spec?.document)return reviewDocumentPlan(spec,data);
    const {models}=trial?{models:[]}:await projectRequest('models');
    if(!trial&&!data.legacy)data.snapshots=await snapshotSources();
    const review=template==='review', timer=template==='timer', difference=template==='difference';
    const demo={项目:'样例',实际:102,计划:100,容差:2,模板:'{{项目}} 的差额为 {{差额}}。'};
    const service=(key,inputs,outputs)=>{
      const action='core_universal_analytics/'+key;
      return {type:'service',action,inputs,outputs,contract:data.contracts[action].contract};
    };
    const nodes=spec?structuredClone(spec.nodes):difference?[
      service('check_required',{values:'项目,实际,计划,容差,模板'},{complete:'已填齐'}),
      {type:'condition',expr:'[已填齐] == 1',skip:0},
      service('compare_values',{actual:'实际',reference:'计划',tolerance:'容差'},{difference:'差额',withinTolerance:'容差内'}),
      service('render_text',{template:'模板',values:'项目,差额'},{rendered:'核对说明'})
    ]:review?[
      {type:'formula',key:'使用率',expr:'[已用] / [预算] * 100'},
      {type:'condition',expr:'[使用率] >= 80',skip:1},{type:'approval'},{type:'log'}
    ]:timer?[{type:'summary',source:'ds_projects',column:'',key:'记录数'},{type:'log'}]:[];
    const inputs=!trial&&queryInputs(spec);
    panel(spec&&(!inputs||spec.id)?'编辑流程':'新建流程','从上到下执行。使用 [字段名] 引用输入或前序结果。修改不影响正在复核的任务。',
      `<div class="ws-form-grid">
        <label>流程名称<input name="name" required maxlength="50" value="${esc(spec?.name||(difference?'差额核对':review?'预算复核':timer?'项目台账统计':''))}" autofocus></label>
        ${data.legacy?`<label>间隔秒数（0 为手动）<input type="number" min="0" name="seconds" value="${spec?.seconds??(timer?300:0)}"></label>`:timeFields(spec?.schedule||(timer?{kind:'interval',seconds:300}:{kind:'manual'}),data.flows.filter(f=>f.id!==spec?.id))}
       </div>
       ${inputs?inputs.fields(false):`<label>默认输入字段（JSON 对象，请勿填写密钥）<textarea rows="3" class="cd-memo" name="defaults">${spec?.raw!=null?esc(spec.raw):pretty(spec?.defaults||(difference?demo:review?{已用:86,预算:100}:{}))}</textarea></label>`}
       <p>${data.legacy?'项目中心尚未重启，仅支持原有间隔统计。':'定时最短 60 秒。上游事件默认合并，可切换逐批处理。仅自动执行本地统计及纯计算，独立包需重新确认。'}</p>
       <div id="cdNodes"></div><div class="ws-line" id="cdAdd"></div>`,
       trial?'完成':'保存流程',async fd=>{
         let defaults;
         if(inputs)defaults=inputs.values(fd);
         else try{defaults=JSON.parse(fd.get('defaults')||'{}');}catch{throw Error('请检查默认输入的 JSON 格式。');}
         validateNodes();
         if(trial){
           if(!nodes.length)throw Error('请至少添加一个节点。');
           return finishDraft(changed);
         }
         if(!confirm('确认保存流程？设置周期后，将在项目中心自动运行。'))return;
         await projectRequest('flows',{id:spec?.id,bundle:spec?.bundle,revision:spec?.revision,recipe:spec?.recipe,name:fd.get('name'),schedule:readPeriod(fd),seconds:Number(fd.get('seconds')),defaults,nodes,confirmed:true});
         if(afterSave)return afterSave();
         await flowPanel();
       });
    if(!data.legacy)bindPeriod();
    const changed=trial?watchDraft('flow',spec,()=>{
      const fd=new FormData(deskForm);
      return {name:fd.get('name'),schedule:readPeriod(fd),raw:fd.get('defaults'),nodes:structuredClone(nodes)};
    }):null;
    const validateNodes=nodeEditor(nodes,data,models,changed);
    if(spec?.notice)panelBody.prepend(Object.assign(document.createElement('p'),{textContent:spec.notice}));
    if(trial){
      $('#wsDesc').textContent='输入和节点顺序自动保存在本机。运行与后端节点在项目中启用。';
      panelBody.querySelector('[name=period] option[value=event]').remove();
      if(template)changed();
      return;
    }
    simulationTools(fd=>{
      validateNodes();
      return {name:fd.get('name'),nodes,defaults:JSON.parse(fd.get('defaults')||'{}')};
    });
  }
  function recordGrid(host,node,model){
    host.replaceChildren();
    if(!model)return;
    const rows=model.fields.map(f=>({key:f.key,label:(f.required?'* ':'')+f.label+' · '+f.key,
      value:node.inputs?.[f.key]||''}));
    const bar=document.createElement('div'),table=document.createElement('div');
    bar.className='ws-line';
    bar.innerHTML='<b>写入映射</b>';
    host.append(bar,table);
    const unmatched=Object.keys(node.inputs||{}).filter(k=>!rows.some(r=>r.key===k));
    if(unmatched.length){
      const msg=document.createElement('small');
      msg.textContent='请重新核对目标表缺少的字段：'+unmatched.join('、');
      host.append(msg,act('移除失效映射',()=>{
        for(const k of unmatched)delete node.inputs[k];
        recordGrid(host,node,model);
      }));
    }
    fieldGrid(table,'写入字段映射',rows,[
      {key:'label',title:'目标列',locked:true},
      {key:'value',title:'流程字段',placeholder:r=>r.key,maxLength:60}
    ],{bar,minimum:300,change:r=>{
      if(r.value.trim())(node.inputs??={})[r.key]=r.value.trim();
      else if(node.inputs)delete node.inputs[r.key];
    }});
  }
  function nodeEditor(nodes,data,models=null,changed=null){
    const doc=models===null,limit=doc?12:32;
    const sources=models?.map(m=>[m.id,m.name]);
    const box=$('#cdNodes'),add=$('#cdAdd');
    const choices=Object.entries(nodeLabels).filter(([type])=>type!=='collect').filter(([type])=>trial?['formula','condition','approval','log'].includes(type):doc?
      type==='formula'||type==='code'&&data.pureBlocks?.length||type==='service'&&data.localActions?.length:
      !data.legacy||type!=='code');
    const maps=new WeakMap();
    const validators=[];
    function codeGrid(card,node){
      if(!maps.has(node))maps.set(node,{});
      for(const side of ['inputs','outputs']){
        const input=side==='inputs',title=input?'输入映射':'输出映射';
        const rows=maps.get(node)[side]??=Object.entries(node[side]||{}).map(([key,value])=>({key,value}));
        const bar=document.createElement('div'),host=document.createElement('div');
        bar.className='ws-line';
        bar.innerHTML=`<b>${title}</b><small>${input?'留空传入全部字段':doc?'至少指定一个返回字段':'留空沿用全部返回字段'}</small>`;
        card.append(bar,host);
        const grid=fieldGrid(host,'代码积木'+title,rows,[
          {key:'key',title:input?'代码参数名':'代码返回键',required:true,maxLength:60},
          {key:'value',title:input?'来自流程字段':'写入流程字段',required:true,maxLength:60}
        ],{bar,remove:()=>true,minimum:330});
        grid.actions.prepend(act('添加字段',()=>grid.add({key:'',value:''})));
        validators.push(()=>{
          const fail=message=>{card.querySelector('.cd-fold[aria-expanded=false]')?.click();bar.scrollIntoView({block:'nearest'});throw Error(message);};
          if(!rows.length){
            if(!input&&doc)fail('请添加代码输出映射。');
            delete node[side];return;
          }
          if(new Set(rows.map(r=>r.key)).size!==rows.length)fail(title+'中参数名不能重复。');
          if(rows.some(r=>!r.key||!r.value))card.querySelector('.cd-fold[aria-expanded=false]')?.click();
          node[side]=Object.fromEntries(grid.validate().map(r=>[r.key,r.value]));
        });
      }
    }
    function insert(at,type){
      if(nodes.length>=limit){$('#wsError').textContent='最多添加 '+limit+' 个步骤。';return;}
      nodes.splice(at,0,type==='condition'?{type,skip:0}:type==='group'?{
        type,mode:'parallel',cycles:1,join:'sum',key:'结果',
        branches:[{key:'甲',when:'',expr:'[轮次]'},{key:'乙',when:'',expr:'[上轮] + 1'}]}:{type});
      paint();
      box.children[at].querySelector('.cd-fold').focus();
      box.children[at].scrollIntoView({block:'nearest'});
    }
    function plus(at){
      const slot=document.createElement('span');
      slot.className='cd-insert';
      slot.innerHTML=`${glyph('add',14)}<select aria-label="在第 ${at+1} 步前插入节点"><option value="" disabled selected>插入节点</option>${options(choices,'')}</select>`;
      const select=slot.lastElementChild;
      if(doc){
        for(const [kind,reason] of [['code','先保存纯计算 Python 积木'],['service','先启用本地计算动作']]){
          if(!choices.some(([k])=>k===kind)){
            const hint=new Option(nodeLabels[kind]+' · '+reason,'');
            hint.disabled=true;select.append(hint);
          }
        }
      }
      select.onchange=()=>{const type=select.value;select.selectedIndex=0;insert(at??nodes.length,type);};
      return slot;
    }

    const folded=new WeakSet();
    let initialized=false;
    function paint(){
      if(initialized)changed?.();
      initialized=true;
      box.replaceChildren();validators.length=0;
      add.hidden=doc&&nodes.length===0;
      if(doc){
        $('#docInsert .cd-caption').textContent=nodes.length?'提取后处理 · '+nodes.length+' 步':'添加处理步骤';
      }
      if(!nodes.length&&!doc)box.innerHTML='<p class="cd-line">选择节点类型并添加第一步。</p>';
      nodes.forEach((node,i)=>{
        const card=document.createElement('section');card.className='cd-node';
        card.innerHTML=`<div class="ws-line"><button class="fg-grip" type="button" title="拖动节点或按 ↑ ↓ 移动" aria-label="拖动第 ${i+1} 步"></button><button type="button" class="cd-fold" aria-expanded="true"><span class="cd-index">${i+1}</span><span class="cd-node-name">${nodeLabels[node.type]}</span>${glyph('down',14)}</button><div class="ws-inline"></div></div>`;
        const fold=card.querySelector('.cd-fold');
        const collapse=hide=>{
          if(hide)folded.add(node);else folded.delete(node);
          card.classList.toggle('cd-folded',hide);
          fold.setAttribute('aria-expanded',!hide);
        };
        collapse(folded.has(node));
        fold.onclick=()=>collapse(!folded.has(node));
        card.addEventListener('invalid',()=>collapse(false),true);
        const actions=card.querySelector('.ws-inline');
        const move=to=>{
          if(to===i)return;
          nodes.splice(to,0,...nodes.splice(i,1));paint();$('#wsError').textContent='';
          box.children[to].querySelector('.fg-grip').focus();
        };
        bindDragGrip(card.querySelector('.fg-grip'),panelBody,card,'.cd-node',target=>{
          if(target)move([...box.children].indexOf(target));
        });
        card.firstChild.append(plus(i));
        if(i>0)actions.append(act('上移',()=>move(i-1)));
        if(i<nodes.length-1)actions.append(act('下移',()=>move(i+1)));
        actions.append(act('移除',()=>{nodes.splice(i,1);paint();}));
        const field=(key,label,hint='',opts=null)=>{
          const el=document.createElement('label');
          el.textContent=label;
          const control=document.createElement(opts?'select':'input');
          if(opts){
            control.innerHTML=options([['','请选择'],...opts],node[key]||'');
            control.required=true;
          }else{
            control.placeholder=hint;control.value=node[key]??'';
            control.required=!['column','hint'].includes(key);
          }
          control.oninput=()=>{node[key]=control.value;};
          el.append(control);card.append(el);return control;
        };
        const kind=node.type;
        if(kind==='group'){
          field('mode','分支方式','',[['parallel','并行 · 同时计算命中的分支'],['choice','择一 · 首个命中的分支']]);
          const cycles=field('cycles','循环轮数（1 至 50）');
          cycles.type='number';cycles.min=1;cycles.max=50;cycles.oninput=()=>{node.cycles=Number(cycles.value);};
          const note=document.createElement('small'),grid=document.createElement('div');
          note.textContent='每轮从同一输入开始。[轮次] 从 1 起，[上轮] 初始为 0。条件留空始终命中。只计算公式，不写入或联网。';
          card.append(note,grid);
          const rows=fieldGrid(grid,'计算分支',node.branches,[{key:'key',title:'分支输出',required:true,maxLength:60},
            {key:'when',title:'命中条件',placeholder:'默认',maxLength:240},
            {key:'expr',title:'计算公式',required:true,maxLength:240}],
            {ordered:true,minimum:368,remove:()=>node.branches.length>1});
          rows.actions.prepend(act('＋ 分支',()=>{
            if(node.branches.length>=8)throw Error('最多 8 条分支。');
            rows.add({key:'',when:'',expr:''});
          }));
          validators.push(()=>rows.validate());
          field('join','汇合方式','',[['sum','求和'],['avg','平均'],['max','最大'],['min','最小']]);
          field('key','最终输出字段');
        }
        if(kind==='formula'||kind==='condition')field('expr',kind==='formula'?'计算公式':'满足时执行下一步','[金额] * [费率]');
        if(kind==='condition')field('skip','不满足时跳过几步（0 结束流程）','0');
        if(kind==='summary'){
          if(node.selection){
            const hint=document.createElement('small'),q=node.selection;
            const filters=q.args.map((a,i)=>(a.field||'全表')+' ← 条件'+(i+1+(q.offset||0)));
            if(q.sort)filters.push(q.sort.key+(q.sort.dir==='desc'?' 降序':' 升序'));
            hint.textContent='示教查询 · '+(filters.join('、')||'全部记录');
            card.append(hint);
          }
          const snapshots=data.snapshots||[];
          const table=field('source','数据表','',[['ds_projects','项目台账'],...sources,...snapshots.map(m=>[m.id,m.name])]);
          const hint=document.createElement('small');card.append(hint);
          const refresh=()=>{
            const item=snapshots.find(m=>m.id===table.value);
            hint.textContent=!item?'':node.binding!==item.binding?'采集来源已变化，请重新选择数据表并核对字段。':
              '只统计已生效的快照。'+item.fields.map(f=>f.label+' · '+f.key).join('，');
          };
          table.onchange=()=>{
            node.source=table.value;node.binding=snapshots.find(m=>m.id===table.value)?.binding;refresh();
          };
          refresh();
        }
        if(kind==='record'){
          const select=field('source','数据表','',sources),host=document.createElement('div');
          card.append(host);
          select.onchange=()=>recordGrid(host,node,models.find(m=>m.id===select.value));
          select.onchange();
        }
        if(kind==='summary'){
          if(node.aggregate)field('aggregate','统计口径','',[['sum','合计'],['avg','均值'],['min','最小值'],['max','最大值']]);
          field('column',node.aggregate?'数值字段键':'字段键（求和时留空统计行数）','amount');
          const check=document.createElement('input');
          check.type='checkbox';check.checked=!!node.missing;
          check.onchange=()=>{node.missing=check.checked;};
          const label=document.createElement('label');label.className='ws-inline';
          label.append(check,'统计此字段缺失的行数');if(!node.aggregate)card.append(label);
        }
        if(kind==='code'){
          const select=field('action','已保存的代码积木','',Object.entries(data.blocks||{}).filter(([k])=>!doc||data.pureBlocks.includes(k)));
          const title=()=>{card.querySelector('.cd-node-name').textContent=data.blocks?.[select.value]||nodeLabels.code;};
          select.onchange=title;title();
          codeGrid(card,node);
        }
        if(kind==='service')serviceEditor(card,node,data,doc);
        if(kind==='ai')field('hint','识别提示（可选）');
        if(kind==='formula'||kind==='summary')field('key','输出字段名','合计');
        const note={code:'使用已保存的 Python 后端。输入与输出按键映射，代码修改后须重新选择。',record:'仅放在末步，插入一行。双击修改来源字段，留空按同名键取值。',approval:'暂停并等待人工复核。团队模式下禁止本人复核。',log:'保存执行结果，可在运行记录中查看。',ai:'使用项目 AI 接口，须在运行时确认外发。',extract:'按本机规则识别粘贴文本或 Word 文档，不连接外部服务。'}[kind];
        if(note){const intro=document.createElement('small');intro.textContent=note;card.append(intro);}
        box.append(card);
      });
    }
    add.innerHTML=`<select aria-label="节点类型">${options(choices,'formula')}</select>`;
    add.append(act('添加节点',()=>insert(nodes.length,add.querySelector('select').value)));
    if(!doc){
      const tray=document.createElement('div');
      tray.className='cd-tray';
      tray.setAttribute('aria-label','点击追加或拖入流程');
      let dragged;
      for(const [type,label] of choices){
        const b=act(label,()=>insert(nodes.length,type));
        b.draggable=true;b.title='点击追加，或拖到目标步骤前';
        b.ondragstart=e=>{dragged=type;e.dataTransfer.setData('text/plain',label);};
        b.ondragend=()=>{dragged=null;box.querySelector('.cd-drop')?.classList.remove('cd-drop');};
        tray.append(b);
      }
      box.before(tray);
      box.ondragover=e=>{
        if(!dragged)return;
        e.preventDefault();
        const card=e.target.closest('.cd-node');
        box.querySelector('.cd-drop')?.classList.remove('cd-drop');card?.classList.add('cd-drop');
      };
      box.ondrop=e=>{
        if(!dragged)return;
        e.preventDefault();
        const card=e.target.closest('.cd-node');
        insert(card?[...box.children].indexOf(card):nodes.length,dragged);
      };
    }
    if(doc){
      const start=plus(null);
      start.lastElementChild.setAttribute('aria-label','提取后插入处理步骤');
      const caption=document.createElement('span');caption.className='cd-caption';
      start.lastElementChild.before(caption);
      $('#docInsert').append(start);
    }
    paint();
    return ()=>validators.forEach(validate=>validate());
  }
