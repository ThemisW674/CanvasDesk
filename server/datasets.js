  // Collection is a native workflow block. Its direction changes only the validated rules.
  const collectionOf=f=>f?.nodes?.[0]?.type==='collect'?f.nodes[0]:null;
  const datasetInfo=()=>projectRequest('flows/datasets').then(r=>r.datasets);
  const snapshotSources=async()=>(await datasetInfo()).filter(s=>s.ready).map(s=>({
    id:s.source,name:s.name+' · 采集快照',fields:s.fields,binding:s.binding,writable:false
  }));
  const datasetLabel=s=>[s.day&&'数据日 '+s.day,s.local?'本地映射 · 暂不使用采集快照':s.batch?'批次 '+s.batch.slice(0,8):s.updatedAt?'已导入':'未采集',
    s.warning].filter(Boolean).join(' · ');
  const sourceShort=id=>id.slice('ds_conn_'.length);

  function sourcePages(id){
    return Object.values(publishedPages).map(page=>({page,targets:(page.blocks||[]).filter(b=>
      b.config?.dataSourceId===id||b.config?.connectorId&&'ds_conn_'+b.config.connectorId===id||
      Object.values(b.config?.sources||{}).includes(id))})).filter(p=>p.targets.length);
  }
  function markStatus(list,label,level){
    const tag=document.createElement('span');
    tag.className='cd-ds-status';tag.dataset.level=level;tag.textContent=label;
    list.lastElementChild.querySelector('b').after(tag);
  }
  function queueControls(e,owner,head,refresh){
    if(!head||e.state==='running'||owner==='preview'||!(project.view==='edit'||owner==='runtime'))return [];
    const action=(cmd,title)=>act(title,async()=>{
      if(!confirm(title+'这项任务的当前批次？'+(cmd==='skip'?'跳过后不再执行该批次。':'')))return;
      await projectRequest('flows/queue',{confirmed:true,command:cmd,event:e.id,flow:e.flow_id,run_id:e.run_id,attempt:e.attempt});
      await refresh();
    });
    return [...(e.state==='blocked'?[action('retry','重试')]:[]),action('skip','跳过')];
  }
  async function dataCenter(section='tasks',boardState){
    const edit=project.view==='edit';
    const board=section==='board';
    const [data,sources,inventory]=board?[{}]:await Promise.all([projectRequest('flows'),datasetInfo(),
      section==='datasets'?projectRequest('datasources'):null]);
    const {flows,runs,owner}=data;
    runs?.sort((a,b)=>b.started-a.started);
    panel(section==='overview'?'运行总览':section==='datasets'?'数据源管理中心':'任务编排中心',
      board?'':section==='datasets'?'一个接入器对应一个数据集。页面只读取已生效的快照。':'查看触发条件、下次执行和最近结果。时间为北京时间。',
      '<div class="ws-line"><nav id="dsTabs" class="ws-tabs" aria-label="管理视图"></nav><div class="ws-inline" id="dsMenu"></div></div><div id="dsList" class="cd-list"></div>');
    const tabs=[['overview','运行总览'],['tasks','任务'],['datasets','数据集'],['runs','执行记录']];
    if(canDo('audit'))tabs.splice(1,0,['board','看板']);
    dataTabs($('#dsTabs'),tabs,section,dataCenter);
    const menu=$('#dsMenu'),list=$('#dsList');
    if(board)return taskBoard(menu,list,boardState);
    menu.append(act('刷新',()=>dataCenter(section)));
    if(edit&&section==='tasks'&&typeof demoLibrary==='function')menu.append(act('我的示教',demoLibrary));
    if(edit&&section==='datasets'&&canDo('admin')&&typeof demoLineage==='function')
      menu.append(act('数据血缘',()=>demoLineage(()=>dataCenter(section))));
    if(section==='overview'){
      const state=await projectRequest('flows/overview');
      if(!list.isConnected)return;
      if(typeof diagnosticTools==='function')diagnosticTools(menu,list,state,flows,sources,runs);
      const name=id=>flows.find(f=>f.id===id)?.name||'待核对流程';
      const mode=state.version?'v'+state.version+(state.owner==='runtime'?' 独立运行':' 发布预览'):'开发环境';
      infoRow(list,mode+' · '+state.engine,(state.shared?'共享业务记录':'本地数据')+' · '+(state.alive?'调度中':'调度未启用')+' · '+state.checkedAt);

      if(state.clock&&owner!=='preview'){
        const gate=state.clock;
        const buttons=gate.mine||gate.busy?[]:[act('接管自动调度',async()=>{
          if(!confirm('由当前环境接管？原环境将停止自动执行。两端各自保留计划和授权，本端已启用的到期任务可能立即运行。'))return;
          await projectRequest('flows/take-clock',{revision:gate.revision,confirmed:true});
          return dataCenter(section);
        })];
        infoRow(list,'共享库调度 · '+(gate.mine?'当前环境':gate.owner),gate.busy?'批次执行中，暂不能切换':'只允许一个环境自动执行。切换后仍使用各自的计划。',...buttons);
      }
      infoRow(list,state.flows+' 个流程 · '+state.sources+' 个数据集',
        '执行中 '+state.active+' · 排队 '+state.pending+' · 待复核 '+state.waiting+' · 未读告警 '+state.unread);
      if(!state.alerts.length)infoRow(list,'当前未发现异常','刷新后检查调度、数据新鲜度与最近执行结果。');
      for(const a of state.alerts){
        const buttons=[];
        if(a.kind==='source')buttons.push(act('数据集',()=>datasetDetail(a.key)));
        if(a.kind==='run')buttons.push(act('执行记录',()=>flowPanel(a.key)));
        if(a.kind==='flow')buttons.push(act('任务',()=>dataCenter()));
        if(!a.seen&&owner!=='preview')buttons.push(act('已知悉',async()=>{
          await projectRequest('flows/overview',{id:a.id,confirmed:true});await dataCenter(section);
        }));
        infoRow(list,a.name,a.detail,...buttons);
        markStatus(list,a.seen?'已知悉':'待检查',a.seen?'':'warn');
      }
      const shown=new Set();
      for(const e of state.queue){
        const controls=queueControls(e,owner,!shown.has(e.flow_id),()=>dataCenter(section));
        shown.add(e.flow_id);
        infoRow(list,name(e.flow_id),'上游 '+name(e.parent)+' · '+(e.batch?'批次 '+e.batch.slice(0,8):'事件 '+e.upstream.slice(0,8))+' · 已执行 '+e.attempt+' 次',...controls);
        markStatus(list,({pending:'排队',running:'执行中',blocked:'待处理'})[e.state],e.state==='blocked'?'warn':'');
      }
      if(state.pending>100)infoRow(list,'仅列出最早 100 项','处理后刷新查看后续批次。');
      state.next.forEach(n=>infoRow(list,name(n.id),'下次 '+n.at));
    }else if(section==='tasks'){
      if(edit)menu.append(act('新建流程',()=>flowDesign(null,data)),act('AI 编排',()=>planFlow('','','collection')),
        act('新建采集',()=>collectionEditor(),'btn primary xs'));
      for(const spec of flows){
        const n=collectionOf(spec),s=sources.find(s=>s.source===n?.source),p=spec.schedule;
        const recent=runs.find(r=>r.flowId===spec.id);
        const after=p.kind==='event'?' · '+(flows.find(f=>f.id===p.after)?.name||'上游缺失'):'';
        const retry=n&&p.failures>0&&p.failures<=n.rules.retries;
        const next=spec.nextAt?(retry?'重试 '+p.failures+'/'+n.rules.retries+' · ':'下次 ')+new Date(spec.nextAt*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'';
        const buttons=[];
        if(n&&s)buttons.push(act('数据集',()=>datasetDetail(n.source)));
        if(edit&&n&&s?.ready)buttons.push(act('AI 调整',()=>planFlow('','','collection',spec)));
        if(edit)buttons.push(act('编辑',()=>flowDesign(spec,data)));
        if(owner==='runtime'&&spec.automatic)buttons.push(act('运行设置',()=>runtimePlan(spec,flows)));
        if((edit&&n||owner==='runtime'&&spec.automatic)&&p.kind!=='manual')
          buttons.push(act(p.paused?'恢复':'暂停',()=>savePeriod(spec,p,!p.paused,p.params,dataCenter)));
        if(canDo('flow'))buttons.push(act('运行',()=>flowRun(spec)));
        if(recent)buttons.push(act('结果',()=>flowPanel(recent.id)));
        infoRow(list,spec.name,[n?(s?.binding===n.binding?'采集 · '+s.name:'来源已变化，需重新绑定'):'业务流程',
          periodName(p)+after,next,s?.status.day&&'数据日 '+s.status.day,
          recent&&'上次 '+recent.created,recent?.state==='failed'&&recent.steps.at(-1)?.error].filter(Boolean).join(' · '),...buttons);
        const stale=n&&(!s?.ready||s.binding!==n.binding);
        const state=stale?'待核对':p.paused?'已暂停':retry&&recent?.state==='failed'?'待重试':recent?runLabels[recent.state]:'尚未运行';
        markStatus(list,state,stale||p.paused?'warn':recent?.state);
      }
      if(!flows.length)list.textContent='暂无任务。先配置数据源，再从采集方向或业务流程开始。';
    }else if(section==='datasets'){
      menu.append(act('管理接入器',()=>sourcePanel()));
      if(edit)menu.append(act('关联视图与 API',contractCenter),act('新建数据源',()=>sourceDesigner(),'btn primary xs'));
      for(const s of sources){
        const task=flows.find(f=>collectionOf(f)?.source===s.source);
        const tools=[act('查看详情',()=>datasetDetail(s.source))];
        if(edit)tools.push(act(task?'编辑采集':s.ready?'新建采集':'配置接口',()=>task||s.ready?collectionEditor(task,s.source):sourceDesigner(sourceShort(s.source))));
        infoRow(list,s.name+' · v'+s.version,[s.host||'本地导入',s.needsCredential&&'待配置运行凭据',datasetLabel(s.status),
          sourcePages(s.source).length+' 页使用'].filter(Boolean).join(' · '),...tools);
        const warn=s.status.warning||s.needsCredential;
        markStatus(list,warn?'待检查':s.status.updatedAt?'已生效':'待取数',warn?'warn':s.status.updatedAt?'done':'');
      }
      if(!sources.length)list.textContent='暂无映射数据集。可用 JSON 或 CSV 配置字段映射。';
      const other=inventory.datasources.filter(s=>s.kind!=='connector'&&!s.id.startsWith('sys_'));
      if(other.length){
        const details=document.createElement('details'),title=document.createElement('summary');
        title.textContent='其他项目来源 · '+other.length;details.id='dsInventory';
        details.append(title);list.append(details);details.open=!sources.length;
        const kinds={db_table:'数据库表',builtin_db:'内置台账',rest_api:'直连接口',model:'项目模型'};
        for(const item of other){
          const names=sourcePages(item.id).map(p=>p.page.name);
          const tools=edit?[act('引用关系',()=>backendPanel('links',item.id))]:[];
          infoRow(details,item.name,[kinds[item.kind]||item.kind,names.length?'使用页 '+names.join('、'):'暂无直接引用'].join(' · '),...tools);
        }
      }
      if(edit)$('#wsFootTools').append(act('全部来源',()=>{desk.close();openDataSourceDlg();}));
    }else{
      for(const r of runs){
        const step=r.steps.at(-1);
        infoRow(list,r.name,[r.created,r.trigger==='timer'?'定时':r.trigger==='event'?'上游完成':'手动',r.event?.batch&&'上游批次 '+r.event.batch.slice(0,8),
          r.finished&&r.duration+' 秒',step?.batch&&'批次 '+step.batch.slice(0,8),step?.error||step?.result].filter(Boolean).join(' · '),act('查看记录',()=>flowPanel(r.id)));
        markStatus(list,runLabels[r.state],r.state);
      }
      if(!runs.length)list.textContent='还没有执行记录。';
    }
    $('#wsFootTools').append(act('流程与待办',()=>flowPanel()));
    if(edit)$('#wsFootTools').append(act('中台关系图',()=>backendPanel('links')));
  }

  function batchInfo(host,report,fields){
    const names=new Map(fields.map(f=>[f.key,f.label]));
    const missing=Object.entries(report.missing||{}).map(([k,n])=>(names.get(k)||k)+' 缺 '+n+' 项，覆盖 '+((report.count-n)*100/report.count).toFixed(2)+'%');
    const text=[report.fetched+' 条取回',report.pages>1&&report.pages+' 页',report.cursor&&'增量起点 '+report.cursor,
      report.day&&'数据日 '+report.day,report.issues.length?'未通过':report.unchanged?'无新增 · 沿用原快照':'通过 · 共 '+report.count+' 条',
      ...missing].filter(Boolean);
    infoRow(host,text.join(' · '),report.issues.join('，')||'');
  }
  function compareBatches(s,keys){
    const choices=s.versions.map(v=>[v.batch,v.at.slice(0,19)+' · '+v.batch.slice(0,8)+' · '+v.count+' 条']);
    const labels=new Map(s.fields.map(f=>[f.key,f.label]));
    const pages=sourcePages(s.source).map(i=>i.page.name);
    panel('对比快照',s.name,'<div class="ws-form-grid"><label>原批次<select id="dsBefore">'+options(choices,choices[1][0])+
      '</select></label><label>新批次<select id="dsAfter">'+options(choices,choices[0][0])+'</select></label></div>'+
      '<b>匹配字段</b><div class="ws-inline" id="dsMatch"></div><div id="dsChanges" class="cd-list" aria-live="polite"></div>');
    const box=$('#dsChanges'), match=$('#dsMatch'),before=$('#dsBefore'),after=$('#dsAfter');
    for(const f of s.fields){
      const label=document.createElement('label'),input=document.createElement('input');
      input.type='checkbox';input.value=f.key;input.checked=keys.includes(f.key);
      label.append(input,f.label);match.append(label);
    }
    let revision=0;
    for(const el of [match,before,after])el.onchange=()=>{revision++;box.replaceChildren();$('#wsError').textContent='';};
    async function load(offset=0){
      const id=++revision,keys=[...match.querySelectorAll(':checked')].map(el=>el.value);
      box.replaceChildren();$('#wsError').textContent='';
      const result=await projectRequest('flows/datasets/compare',{source:s.source,binding:s.binding,before:before.value,after:after.value,keys,offset});
      if(!box.isConnected||id!==revision)return;
      const {counts:c,details,total}=result;
      infoRow(box,'新增 '+c.added+'　移除 '+c.removed+'　变更 '+c.changed+'　不变 '+c.unchanged,
        '变为空值 '+c.cleared+' 格 · '+(pages.length?'关联页面　'+pages.join('、'):'无页面直接引用'));
      const kind={added:'新增',removed:'移除',changed:'改值',cleared:'置空'};
      const display=v=>v==null||v===''?'（空）':String(v);
      for(const d of details)infoRow(box,kind[d.kind]+' · '+d.key.join(' / '),
        d.column?labels.get(d.column)+'　'+display(d.before)+' → '+display(d.after):keys.map(k=>labels.get(k)).join(' / '));
      if(total>50)infoRow(box,(offset+1)+'–'+(offset+details.length)+' / '+total,'',
        ...offset?[act('上一页',()=>load(offset-50))]:[],...offset+50<total?[act('下一页',()=>load(offset+50))]:[]);
    }
    $('#wsFootTools').append(act('返回快照',()=>datasetDetail(s.source,'history')),act('对比',()=>load(),'btn primary xs'));
  }

  async function datasetDetail(id,tab='status'){
    const [all,data]=await Promise.all([datasetInfo(),projectRequest('flows')]);
    const s=all.find(x=>x.source===id);
    if(!s)throw Error('该数据源已移除，请刷新列表。');
    const spec=data.flows.find(f=>collectionOf(f)?.source===id);
    const edit=project.view==='edit',status=s.status;
    panel(s.name,datasetLabel(status),
      '<div class="ws-line"><nav class="ws-tabs" aria-label="数据集详情" id="datasetViews"></nav><div class="ws-inline" id="dsTools"></div></div><div id="dsDetail" class="cd-list"></div>');
    dataTabs($('#datasetViews'),[['status','采集与校验'],['history','版本快照'],['consumers','页面使用']],tab,key=>datasetDetail(id,key));
    const box=$('#dsDetail');
    $('#dsTools').append(act('刷新',()=>datasetDetail(id,tab)));
    if(tab==='status'){
      infoRow(box,s.host||'本地导入','映射 v'+s.version+' · '+s.fields.length+' 列 · '+s.format.toUpperCase(),
        act('接口文档',()=>sourceDesigner(sourceShort(id),true)));
      if(s.needsCredential)infoRow(box,'待配置运行凭据','请按独立包中的 CONNECTORS.txt 设置本机环境变量后重启。');
      if(spec)infoRow(box,spec.name,(spec.schedule.paused?'已暂停 · ':'')+periodName(spec.schedule),
        ...s.ready&&s.binding===collectionOf(spec).binding?[act('运行一次',()=>flowRun(spec))]:[]);
      if(s.last){
        batchInfo(box,s.last,s.fields);
        if(s.last.ruleVersion)infoRow(box,'规则 '+s.last.ruleVersion,[s.last.expectedDay&&'应到 '+s.last.expectedDay,
          status.checkedAt&&'检查 '+status.checkedAt.slice(0,19),status.updatedAt&&'生效 '+status.updatedAt.slice(0,19)].filter(Boolean).join(' · '),
          ...data.runs.some(x=>x.id===s.last.run)?[act('执行记录',()=>flowPanel(s.last.run))]:[]);
        if(status.warning)infoRow(box,'当前数据未更新',status.warning);
      }
      const target=document.createElement('div');box.append(target);
      fieldGrid(target,'来源字段与项目列',s.fields,[
        {key:'source',title:'来源',locked:true},{key:'label',title:'显示名',locked:true},
        {key:'key',title:'字段键',locked:true},{key:'type',title:'类型',locked:true}],{minimum:390});
    }else if(tab==='history'){
      if(edit&&s.versions.length>1)$('#dsTools').append(act('对比快照',()=>compareBatches(s,collectionOf(spec)?.rules?.keys||[])));
      for(const v of s.versions){
        const current=v.batch===status.batch;
        const tools=[];
        if(edit&&!current)tools.push(act('恢复此版',async()=>{
          if(!confirm('将「'+s.name+'」切回 '+v.at+' 的 '+v.count+' 条记录？会新增恢复快照，计划不变。'))return;
          await projectRequest('flows/datasets/restore',{confirmed:true,binding:s.binding,source:id,batch:v.batch,expected:status.updatedAt});
          await refreshDataset(id);await datasetDetail(id,tab);
        }));
        infoRow(box,(current?'当前 · ':'')+v.at.slice(0,19),[v.batch.slice(0,8),v.day,v.count+' 条',
          v.restoredFrom&&'恢复自 '+v.restoredFrom.slice(0,8)].filter(Boolean).join(' · '),...tools);
      }
      if(!s.versions.length)box.textContent='采集通过后显示最近 10 份快照。';
    }else{
      for(const {page,targets} of sourcePages(id)){
        const live=page.id===curPageId?DATA_SOURCES[id]?.dataset:null;
        infoRow(box,page.name,targets.map(b=>b.title||b.type).join('、')+' · '+(live?
          (live.updatedAt===status.updatedAt?'当前页 '+datasetLabel(live):'当前页待刷新'):'已绑定 · 未核对运行状态'));
      }
      if(!box.childElementCount)box.textContent='没有找到已保存页面的直接引用。';
    }
    const foot=$('#wsFootTools');
    foot.append(act('返回数据集',()=>dataCenter('datasets')));
    if(edit){
      if(spec)foot.append(act('存为组合',()=>saveBackendRecipe(spec)));
      foot.append(act('放到画布',async()=>{
        const source=await refreshDataset(id);desk.close();addSourceTable(source,source.columns);
      }));
      if(spec||s.ready)foot.append(act(spec?'编辑采集':'新建采集',()=>collectionEditor(spec,id),'btn primary xs'));
      else foot.append(act('配置接口',()=>sourceDesigner(sourceShort(id)),'btn primary xs'));
    }
  }

  async function runCollection(spec,back){
    const n=collectionOf(spec),s=(await datasetInfo()).find(d=>d.source===n.source);
    if(!s?.ready||s.binding!==n.binding)throw Error('来源已变化，请先在搭建页重新绑定采集任务。');
    if(!confirm('确认读取「'+s.name+'」v'+s.version+' 的 '+s.host+' 接口？校验通过后更新此项目的快照。'))return;
    const result=await projectRequest('flows/'+spec.id+'/run',{revision:spec.revision,confirmed:true,externalConfirmed:true});
    await refreshDataset(n.source);
    return flowPanel(result.id,back);
  }

  async function collectionEditor(spec=null,selected=''){
    const [sources,data]=await Promise.all([datasetInfo(),projectRequest('flows')]);
    const prev=collectionOf(spec);
    const available=sources.filter(s=>s.ready&&!data.flows.some(f=>f.id!==spec?.id&&collectionOf(f)?.source===s.source));
    if(!available.length){
      panel('新建采集','请先配置一个可读取的 JSON 或 CSV 接口。一个数据集由一份采集任务维护。',
        '<div class="ws-line" id="dsSetup"></div>');
      $('#dsSetup').append(act('已有任务',()=>dataCenter()),act('配置数据源',()=>sourcePanel(),'btn primary'));
      return;
    }
    const plan=spec?.schedule||{kind:'manual'};
    const matched=available.find(s=>s.source===(selected||prev?.source));
    if(spec?.ai&&(!matched||matched.binding!==prev.binding))throw Error('来源已变化，请重新生成采集草稿。');
    const init=matched||available[0];
    const stages=['选择来源','字段校验','更新快照'];
    const r=prev?.rules||{},pg=r.paging||{};
    panel(spec?.id?'编辑采集':spec?.ai?'核对 AI 采集草稿':'新建采集',
      spec?.ai?'尚未保存。核对触发时间、字段和最低条数后，可先只读试取。':'复用通用采集积木。只访问已保存的接口，校验通过后切换数据集。',
      `<section id="dsForm">
        <div class="ws-form-grid">
          <label>任务名称<input name="taskName" required maxlength="50" value="${esc(spec?.name||init.name+'采集')}"></label>
          <label>采集方向<select name="direction">${options([['custom','自订方向'],['daily','每日快照'],['merge','增量同步'],['all','全量覆盖']],prev?'custom':'all')}</select></label>
        </div>
        <nav class="ds-stages" aria-label="编排步骤"></nav>
        <section id="dsFrom"><div class="ws-form-grid">
          <label>读取来源<select name="dataset">${options(available.map(s=>[s.source,s.name+' · v'+s.version]),init.source)}</select></label>
          ${timeFields(plan,data.flows.filter(f=>f.id!==spec?.id))}
        </div>
        <p id="dsAccess"></p>
        <details id="dsPages" ${r.paging?'open':''}><summary>接口分页</summary>
          <label class="ws-inline"><input type="checkbox" name="paged" ${r.paging?'checked':''}>按页读取 JSON，页码从 1 开始</label>
          <div class="ws-form-grid" id="dsPaging">
            <label>页码参数<input name="pageKey" value="${esc(pg.page||'page')}"></label>
            <label>页大小参数<input name="sizeKey" value="${esc(pg.size||'size')}"></label>
            <label>每页条数<input type="number" name="limit" min="1" max="300" value="${Number(pg.limit)||250}"></label>
            <label>总数路径<input name="totalPath" value="${esc(pg.total||'total')}"></label>
          </div>
        </details></section>
        <section id="dsChecks"><div class="ws-form-grid">
          <label>数据日字段<select name="dayField"></select></label>
          <label>日期检查<select name="dayCheck">${options([['none','不限制同日'],['same','全部同一天'],['today','全部是今天'],['business','最近应到工作日']],r.datePolicy||'none')}</select></label>
        </div>
        <div class="ws-form-grid" id="dsCalendar">
          <label>工作日截止（北京）<input name="cutoff" type="time" value="${esc(r.calendar?.cutoff||'00:00')}"></label>
          <label>休息日 · 逗号分隔<input name="closedDays" placeholder="YYYY-MM-DD" value="${esc((r.calendar?.closed||[]).join(','))}"></label>
          <label>额外工作日<input name="openDays" placeholder="YYYY-MM-DD" value="${esc((r.calendar?.open||[]).join(','))}"></label>
          <p>默认周一至五。截止前允许上一工作日，节假日请自行核对。</p>
        </div>
        <div id="dsColumns"></div>
        <details ${r.limits||r.retain?'open':''}><summary>数值与行数变化</summary>
          <label>至少保留上批行数的 %<input type="number" step="any" name="retain" min="0.01" max="100" placeholder="不限" value="${esc(String(r.retain||''))}"></label>
          <div id="dsRanges"></div>
        </details>
        <p id="dsWarnings"></p></section>
        <section id="dsPublish"><div class="ws-form-grid">
          <label>更新方式<select name="mode">${options([['replace','全量替换'],['merge','按唯一键增量更新']],r.mode||'replace')}</select></label>
          <label>最低有效总行数<input name="minRows" type="number" required min="1" max="100000" value="${Number(r.minRows)||1}"></label>
          <label>失败重试<select name="retries">${options([['0','不额外重试'],['1','重试一次'],['2','重试两次']],String(r.retries||0))}</select></label>
          <label>重试间隔（分钟）<input type="number" name="retryMinutes" min="1" max="1440" required value="${Number(r.retryMinutes)||10}"></label>
          <label>增量日期参数（可选）<input name="sinceParam" maxlength="40" placeholder="例如 since" value="${esc(r.sinceParam||'')}"></label>
        </div><p id="dsPolicy"></p></section>
        <div id="dsTrial" aria-live="polite"></div>
      </section>`,'下一步',async()=>{
        if(currentStage<2)return stage(currentStage+1);
        const draft=read(),s=chosen(),scheduled=draft.schedule.kind!=='manual';
        const pause=spec?.schedule?.paused&&scheduled;
        const lost=unmatched();
        if(lost.length&&!confirm('以下原字段已失效，保存时将移除这些检查。已重新选择对应字段吗？\n'+lost.join('、')))return;
        if(!confirm('保存「'+draft.name+'」？\n'+(pause?'任务将继续暂停。':scheduled?
          '授权 '+periodName(draft.schedule)+' 从 '+s.host+' 读取「'+s.name+'」v'+s.version+'，校验通过后更新快照。':'本次只保存，手动运行时再确认取数。')))return;
        await projectRequest('flows',{...draft,confirmed:true,collectionConfirmed:scheduled&&!pause,paused:!!pause});
        await dataCenter('tasks');
      });
    bindPeriod();
    const form=$('#dsForm'),ctl=deskForm.elements,trialBox=$('#dsTrial');
    const chosen=()=>available.find(s=>s.source===ctl.dataset.value);
    const unmatched=()=>[...new Set([...(r.keys||[]),...(r.required||[]),...Object.keys(r.coverage||{}),...Object.keys(r.limits||{}),r.dateField].filter(k=>k&&!chosen().fields.some(f=>f.key===k)))];
    let rows,revision=0,currentStage=0;
    const back=act('上一步',()=>stage(currentStage-1));
    function changed(){
      revision++;trialBox.replaceChildren();
      const merge=ctl.mode.value==='merge',paged=ctl.paged.checked;
      ctl.sinceParam.disabled=!merge;ctl.sinceParam.parentElement.hidden=!merge;
      ctl.retryMinutes.disabled=ctl.retries.value==='0';
      $('#dsCalendar').hidden=ctl.dayCheck.value!=='business';
      $('#dsPaging').hidden=!paged;
      for(const el of $('#dsPaging').querySelectorAll('input'))el.disabled=!paged;
      $('#dsPolicy').textContent=(merge?'按唯一键合并，新记录覆盖同键记录。填写增量参数后会发送上一批最大数据日。':'整批校验通过后替换旧记录。')+
        ' 自动任务连续失败 3 次暂停。';
      const hints=[chosen().name,rows.filter(f=>f.must||f.unique||f.coverage).length+' 列检查',merge?'增量更新':'全量替换'];
      form.querySelectorAll('.ds-stages small').forEach((el,i)=>el.textContent=hints[i]);
    }
    function fields(){
      const s=chosen();
      rows=s.fields.map(f=>({...f,unique:r.keys?.includes(f.key)||false,must:r.required?.includes(f.key)||false,
        ...Object.fromEntries(['min','max','delta'].map(k=>[k,String(r.limits?.[f.key]?.[k]??'')])),
        coverage:Object.hasOwn(r.coverage||{},f.key)?String(r.coverage[f.key]):''}));
      ctl.dayField.innerHTML=options([['','不指定'],...rows.filter(f=>f.type==='text').map(f=>[f.key,f.label])],r.dateField||'');
      const rebound=prev?.binding&&prev.binding!==s.binding;
      $('#dsAccess').textContent=(rebound?'原来源已变更。请核对新接口和所有字段。 ':'')+s.host+' · 只读 GET · '+s.format.toUpperCase()+' · '+s.fields.length+' 个字段';
      $('#dsPages').hidden=s.format!=='json';if(s.format!=='json')ctl.paged.checked=false;
      const warn=unmatched();
      $('#dsWarnings').textContent=warn.length?'未匹配的原字段 '+warn.join('、')+'。请重新指定。':
        '多列可组成唯一键。允许部分空值时，双击填写最低覆盖率，例如 90 代表至少九成有值。数值 0 计为有值。';
      const host=document.createElement('div');$('#dsColumns').replaceChildren(host);
      fieldGrid(host,'采集字段',rows,[{key:'label',title:'项目列',locked:true},{key:'key',title:'字段键',locked:true},
        {key:'unique',title:'唯一键',type:'checkbox',width:68},{key:'must',title:'必填',type:'checkbox',width:58},
        {key:'coverage',title:'最低覆盖率 %',width:108,maxLength:7,placeholder:'不限',locked:f=>f.unique||f.must}],{change:changed,minimum:440});
      const limits=rows.filter(f=>f.type==='number'),box=$('#dsRanges');
      box.replaceChildren();
      if(limits.length)fieldGrid(box,'数值检查',limits,[{key:'label',title:'数值字段',locked:true},
        ...[['min','最低值'],['max','最高值'],['delta','同键最大变动量']].map(([key,title])=>({key,title,placeholder:'不限',maxLength:20}))],{change:changed,minimum:395});
      changed();
    }
    function read(){
      const fd=new FormData(deskForm),s=chosen();
      const coverage=Object.fromEntries(rows.filter(f=>!f.unique&&!f.must&&f.coverage).map(f=>[f.key,Number(f.coverage)]));
      const rules={mode:ctl.mode.value,keys:rows.filter(f=>f.unique).map(f=>f.key),required:rows.filter(f=>f.must).map(f=>f.key),
        coverage,dateField:ctl.dayField.value,datePolicy:ctl.dayCheck.value,minRows:Number(ctl.minRows.value),
        retries:Number(ctl.retries.value),retryMinutes:Number(ctl.retryMinutes.value),sinceParam:ctl.mode.value==='merge'?ctl.sinceParam.value.trim():'',
        paging:ctl.paged.checked?{page:ctl.pageKey.value.trim(),size:ctl.sizeKey.value.trim(),limit:Number(ctl.limit.value),total:ctl.totalPath.value.trim()}:null};
      if(ctl.retain.value)rules.retain=Number(ctl.retain.value);
      if(rules.datePolicy==='business'){
        const days=s=>s.trim().split(/[,，\s]+/).filter(Boolean);
        rules.calendar={cutoff:ctl.cutoff.value,open:days(ctl.openDays.value),closed:days(ctl.closedDays.value)};
      }
      rules.limits=Object.fromEntries(rows.map(f=>[f.key,Object.fromEntries(['min','max','delta'].filter(k=>f[k].trim()).map(k=>[k,Number(f[k])]))]).filter(([,v])=>Object.keys(v).length));
      return {id:spec?.id,revision:spec?.revision,recipe:spec?.recipe,name:ctl.taskName.value.trim(),schedule:readPeriod(fd),
        expectedSchedule:spec?.id?data.flows.find(f=>f.id===spec.id)?.schedule:undefined,
        nodes:[{type:'collect',source:s.source,binding:s.binding,rules}]};
    }
    function stage(i){
      currentStage=i;back.hidden=i===0;
      $('#wsApply').textContent=i===2?'保存任务':'下一步';
      form.querySelectorAll('.ds-stages button').forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
      [$('#dsFrom'),$('#dsChecks'),$('#dsPublish')].forEach((s,j)=>s.hidden=i!==j);
    }
    form.addEventListener('invalid',event=>{
      const tab=[$('#dsFrom'),$('#dsChecks'),$('#dsPublish')].findIndex(s=>s.contains(event.target));
      if(tab>=0)stage(tab);
    },true);
    stages.forEach((title,i)=>{
      const b=act(title,()=>stage(i),'');b.append(document.createElement('small'));form.querySelector('.ds-stages').append(b);
    });
    ctl.direction.onchange=()=>{
      const which=ctl.direction.value;
      if(which==='custom')return;
      ctl.mode.value=which==='merge'?'merge':'replace';
      ctl.dayCheck.value=which==='daily'?'today':'none';
      if(which==='daily'){
        ctl.period.value='daily';ctl.clock.value='17:00';ctl.period.onchange();
        if(!ctl.dayField.value)ctl.dayField.value=rows.find(f=>f.type==='text'&&/日期|数据日|date|day/i.test(f.label+f.key))?.key||'';
        ctl.retries.value='2';
      }
      changed();
    };
    ctl.dataset.onchange=fields;
    form.addEventListener('input',changed);
    fields();stage(0);
    const tryRead=act('只读试取',async()=>{
      const draft=read(),s=chosen(),stamp=revision;
      if(!confirm('本次只读访问 '+s.host+' 并检查返回值，不保存数据。继续？'))return;
      tryRead.disabled=true;
      trialBox.textContent='取数并检查中…';
      try{
        const result=await projectRequest('flows/datasets/preview',{...draft,confirmed:true,collectionConfirmed:true});
        if(!form.isConnected||stamp!==revision)return;
        trialBox.replaceChildren();
        batchInfo(trialBox,result.report,s.fields);
        const sample=document.createElement('div');trialBox.append(sample);
        fieldGrid(sample,'前 5 条 · 未保存',result.rows,s.fields.map(f=>({key:f.key,title:f.label,locked:true,width:124})));
        trialBox.scrollIntoView({block:'nearest'});
      }catch(e){
        if(stamp===revision)trialBox.textContent=e.message;
      }finally{tryRead.disabled=false;}
    });
    $('#wsFootTools').append(tryRead,back);
  }
