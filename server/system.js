  // System lists use ordinary page blocks. Access is always checked by the project host.
  const systemLists = {
    members:['用户管理','成员', {login:'账号',dept:'部门',job:'岗位',status:'状态'}],
    jobs:['岗位授权','岗位', {name:'岗位',rights:'授权范围'}],
    groups:['用户组','用户组', {name:'名称',key:'标识',members:'组内成员'}],
    portfolios:['投资组合','投组', {name:'名称',key:'投组代码',groups:'授权组',members:'单独授权'}],
    scopes:['数据范围','规则', {name:'模型',key:'模型标识',field:'投组字段'}],
    grants:['业务权限','权限', {name:'名称',key:'权限标识',jobs:'岗位',groups:'用户组',targets:'受限对象'}],
    params:['系统参数','参数', {name:'名称',key:'参数名',value:'当前值'}],
    sources:['数据源管理','接入器',{name:'名称',kind:'接入方式',version:'版本',id:'接入器编号'}],
    interfaces:['接口管理','接口',{name:'积木与动作',state:'启用状态',version:'版本',id:'接口编号'}],
    tasks:['任务管理','任务', {name:'流程',period:'运行周期',next:'下次运行'}],
    runs:['流程执行记录','执行', {name:'流程',created:'发起时间',state:'状态',trigger:'触发方式',step:'异常步骤',duration:'耗时（秒）'}],
    audit:['操作日志','日志', {at:'时间',actor:'操作人',action:'操作',target:'对象',status:'结果'}]
  };
  const sysValues = {};
  const sysLoaded = new Set();
  const systemActions = new Map();
  function sysAllowed(kind){
    return kind==='audit'?canDo('audit'):canDo('admin');
  }
  function sysText(kind){
    return systemLists[kind][0];
  }
  function sysButtonLabel(kind,verb){
    if(kind==='sources'&&verb==='edit')return '配置与文档';
    if(kind==='interfaces'&&verb==='edit')return '查看与启停';
    if(kind==='runs'&&verb==='edit')return '查看执行详情';
    if(kind==='runs'&&verb==='open')return '流程与待办';
    return verb==='open'?sysText(kind):verb==='reload'?'刷新':(verb==='new'?'新增':'调整')+systemLists[kind][1];
  }
  function systemTemplate(kind){
    const title=sysText(kind), ds='sys_'+kind;
    return {
      id:ds, name:title, desc:'系统管理 · 搜索、操作与'+title+'表格',
      thumbSvg:'<svg viewBox="0 0 180 72"><g fill="var(--accent)"><rect x="13" y="9" width="72" height="9" rx="4" opacity=".16"/><rect x="132" y="9" width="36" height="9" rx="4"/><rect x="13" y="25" width="155" height="36" rx="4" opacity=".08"/><path d="M13 37h155M13 49h155M59 25v36M114 25v36" stroke="currentColor" opacity=".2"/></g></svg>',
      build(id,name){
        const grid=id+'_grid', bar=id+'_bar';
        const controls=[{id:id+'_find',kind:'search',label:'搜索',placeholder:'搜索'+title,zone:'row1-left',width:224,targetTableId:grid}];
        for(const verb of ['reload','edit','new','open']){
          const action='system:'+kind+':'+verb;
          if(!systemActions.has(action))continue;
          controls.push({id:id+'_'+verb,kind:'button',zone:'row1-right',label:sysButtonLabel(kind,verb),
            targetTableId:grid,action,...(verb==='new'?{color:'#315DE5'}:{})});
        }
        return {schemaVersion:'1.0.0',id,name,systemPage:kind,pageMode:'workspace',plugins:{},blocks:[
          {id:bar,type:'toolbar',title:title+'工具栏',visible:true,span:12,config:{controls}},
          {id:grid,type:'fin-grid',title,visible:true,span:12,config:makeTableConfig(ds,{height:430,summaryRow:false})}
        ]};
      }
    };
  }
  function setupSystem(){
    const runWidths={name:210,created:198,state:120,trigger:112,step:112,duration:108};
    for(const [kind,[title,,fields]] of Object.entries(systemLists)){
      const id='sys_'+kind;
      DATA_SOURCES[id]={id,name:'系统 · '+title,rows:[],writable:false,defaultPinned:{},columns:
        Object.entries(fields).map(([key,label],i)=>({key,label,width:kind==='runs'?runWidths[key]:
          ['members','groups','rights','targets','jobs'].includes(key)?300:i===0?225:192,type:'text',agg:'none',align:'left'}))};
      if(!sysAllowed(kind))continue;
      for(const verb of ['open','reload',...(['runs','sources','interfaces'].includes(kind)?['edit']:['tasks','audit'].includes(kind)?[]:['new','edit'])]){
        systemActions.set('system:'+kind+':'+verb,title+' · '+sysButtonLabel(kind,verb));
      }
      if(!runOnly){
        const tpl=systemTemplate(kind);
        baseTemplates.push(tpl);
        CANVAS_STARTER_TEMPLATES.push(tpl);
      }
    }
  }

  async function systemRows(kind,config){
    if(!Object.hasOwn(systemLists,kind)||!sysAllowed(kind))throw Error('无权读取此系统服务。');
    if(kind==='sources'){
      const {connectors}=await projectRequest('connectors');
      return connectors.map(c=>({id:c.id,name:c.name,kind:c.adapterKind==='mapped'?'字段映射':'Python',version:c.version}));
    }
    if(kind==='interfaces'){
      const {items}=await projectRequest('interfaces');
      return items.map(a=>({...a,state:a.enabled?'已启用':'已停用'}));
    }
    if(kind==='audit'){
      const {events}=await projectRequest('team/events');
      return events.map((r,i)=>({...r,id:String(i),status:String(r.status)}));
    }
    if(kind==='tasks'){
      const {flows}=await projectRequest('flows');
      return flows.map(s=>({id:s.id,name:s.name,period:periodName(s.schedule),next:s.nextAt?new Date(s.nextAt*1000).toLocaleString():'—'}));
    }
    if(kind==='runs'){
      const {runs}=await projectRequest('flows');
      return runs.map(r=>({id:r.id,name:r.name,created:r.created,state:runLabels[r.state]||r.state,
        trigger:r.trigger==='timer'?'定时':r.trigger==='event'?'事件':'手动',duration:r.duration??'—',
        step:r.state==='failed'?(r.steps.findLast(s=>s.error)?.index||'—'):'—'}));
    }
    if(kind==='members'||kind==='jobs'){
      if(!project.team)return [];
      const {members,jobs}=await projectRequest('team');
      if(kind==='members')return members.map(m=>({...m,id:m.login,status:m.active?'正常':'已停用'}));
      return Object.entries(jobs).map(([name,rights])=>({id:name,name,rights:rights.map(k=>rightNames[k]||'管理').join('、')||'只读'}));
    }
    config ||= await projectRequest('team/policy');
    return Object.entries(config[kind]).map(([key,item])=>{
      const row={id:key,key,name:item.name};
      for(const [k,v] of Object.entries(item))row[k]=Array.isArray(v)?v.join('、')||'—':String(v);
      return row;
    });
  }

  async function syncSystemTables(page,force=false){
    const ids=[...new Set(page.blocks.map(b=>b.config?.dataSourceId).filter(id=>
      id?.startsWith('sys_')&&Object.hasOwn(systemLists,id.slice(4))&&sysAllowed(id.slice(4))&&(force||!sysLoaded.has(id))))];
    if(!ids.length)return;
    for(const id of ids)sysLoaded.add(id);
    try{
      await Promise.all(ids.map(async id=>{DATA_SOURCES[id].rows=await systemRows(id.slice(4));}));
      // Opening the editor replaces the saved schema with a draft of the same page.
      if(activeSchema()?.id===page.id)renderCanvas();
    }catch(e){for(const id of ids)sysLoaded.delete(id);toast(e.message);}
  }

  async function systemCall(method,arg){
    if(method==='open'){
      if(!Object.hasOwn(systemLists,arg))throw Error('未知系统服务。');
      await openSystem(arg);
      return true;
    }
    if(method==='list'){
      if(!Object.hasOwn(systemLists,arg)||!sysAllowed(arg))throw Error('无权读取该列表。');
      if(!confirm('允许此代码积木读取「'+sysText(arg)+'」列表？'))throw Error('已取消。');
      return systemRows(arg);
    }
    const me=await projectRequest('team/context');
    if(method==='can')return me.permissions.includes(arg);
    if(method==='currentUser')return {login:me.login,dept:me.dept,job:me.job,groups:me.groups};
    if(method==='portfolios')return Object.entries(me.portfolios).map(([key,name])=>({key,name}));
    if(method==='params')return me.params;
    throw Error('未知系统服务。');
  }

  async function executeSystem(ctrl,tb){
    if(!systemActions.has(ctrl.action))throw Error('无权执行该动作。');
    const [,kind,verb]=ctrl.action.split(':');
    if(verb==='reload')return syncSystemTables(activeSchema(),true);
    let key='';
    if(verb==='edit'){
      if(!tb||tb.config.dataSourceId!=='sys_'+kind)throw Error('请先将按钮连接到「'+sysText(kind)+'」表格。');
      key=getTableState(tb.id).activeRowId;
      if(!key||!getFilteredRowsForTable(tb).some(r=>r.id===key))throw Error('请先选中需要调整的行。');
    }
    await openSystem(kind,verb,key);
  }

  const systemSections=[
      ['团队成员',[['members','管理账号、部门和登录状态'],['groups','为多名成员分配相同的访问范围'],['jobs','设置写入、导出和复核等权限']]],
      ['权限与数据',[['grants','限定页面、按钮、模型及流程'],['portfolios','为用户组或成员分配投组'],['scopes','指定台账中用于匹配投组的字段']]],
      ['数据与接口',[['sources','接入器版本、映射和接口文档'],['interfaces','控制已安装的后端动作']]],
      ['应用运行',[['params','文本、数字及开关参数'],['tasks','待办与定时计划'],['runs','运行状态、耗时和异常步骤'],['audit','登录、修改和被拒绝的操作']]]
    ];
  function systemPanel(section){
    const teamOnly=trial&&section==='team';
    panel(teamOnly?'团队与权限':'系统管理','管理本应用的账号、授权与运行参数。页面布局与外观在搭建器中调整。','<div id="sysHome"></div>');
    const home=$('#sysHome');
    const icons={sources:'database',interfaces:'plug',members:'input',groups:'layers',jobs:'check',grants:'filter',portfolios:'box',scopes:'database',params:'tune',tasks:'clock',runs:'layers',audit:'note'};
    for(const [title,items] of teamOnly?systemSections.slice(0,2):systemSections){
      const node=document.createElement('section');node.className='sys-section';
      const h=document.createElement('h3');h.textContent=title;node.append(h);
      const cards=document.createElement('div');cards.className='sys-menu';
      for(const [kind,note] of items){
        const b=act('',()=>{
          if(!trial)return openSystem(kind);
          if(kind==='tasks')return flowPanel();
          if(kind==='sources'){desk.close();return openDataSourceDlg();}
          panel(sysText(kind),note,'<p>此功能需要项目数据库。可先关闭窗口继续搭建。</p>');
          $('#wsFootTools').append(act(teamOnly?'返回团队与权限':'返回系统管理',()=>systemPanel(section),'btn'),act('保存为项目…',()=>centerPanel('current'),'btn'));
        },'sys-item');
        b.dataset.service=kind;
        b.innerHTML='<b>'+glyph(icons[kind])+sysText(kind)+'</b><small>'+note+'</small>';
        cards.append(b);
      }
      node.append(cards);home.append(node);
    }
    if(trial){
      $('#wsDesc').textContent='可查看管理功能。账号、授权和运行参数需要绑定到实际项目。';
      $('#wsFootTools').append(act('保存为项目…',()=>centerPanel('current'),'btn'));
      return;
    }
    if(!project.team){
      const note=document.createElement('small');
      note.textContent=runOnly?'当前为个人模式。请在搭建器中开启团队模式后再管理成员和授权。':'当前为个人模式。开启团队模式后可管理成员和授权。';
      home.prepend(note);
      if(!runOnly)$('#wsFootTools').append(act('开启团队模式',()=>teamPanel('enable'),'btn primary'));
    }
    if(!runOnly)$('#wsFootTools').append(act('搭建管理后台',adminTemplates,'btn primary'),act('从模板新建管理页',()=>{desk.close();openNewCanvasDlg('system');},'btn'));
  }

  async function openSystem(kind,verb='open',key=''){
    if(!sysAllowed(kind))throw Error('无权访问此功能。');
    if(kind==='interfaces')return interfacePanel(key);
    if(kind==='sources')return key?sourceDesigner(key,project.view!=='edit'):sourcePanel();
    if(kind==='tasks'||kind==='runs')return flowPanel(key);
    if(kind==='audit')return teamPanel('audit');
    if(!project.team&&kind!=='params'){
      if(runOnly)throw Error('请先在搭建器开启团队模式。');
      return teamPanel('enable');
    }
    if(['members','jobs'].includes(kind))return teamPanel(kind,verb,key);
    const cfg=await projectRequest('team/policy');
    if(verb==='new'||verb==='edit')return systemForm(kind,cfg,key);
    const rows=await systemRows(kind,cfg);
    const [title,label,fields]=systemLists[kind];
    const hints={
      groups:'同一人可以加入多个组。岗位权限保持独立。',
      portfolios:'用投组代码匹配台账值。成员的直接授权与组授权取并集。',
      scopes:'只对已绑定的模型生效。无匹配授权时普通成员看不到任何行，管理员保留全部数据。',
      grants:'每个权限项允许选定岗位或用户组访问。绑定多项的对象须同时满足全部条件。',
      params:'公开运行参数会覆盖同名项目默认值。不要填写密码、密钥或私密信息。'
    };
    panel(title,hints[kind],'<div class="ws-line" id="sysOps"></div><div id="sysResults"></div>');
    $('#sysOps').append(act('返回系统管理',systemPanel),act('新增'+label,()=>systemForm(kind,cfg,''),'btn primary xs'));
    const list=$('#sysResults');
    if(!rows.length)list.textContent='暂无'+label+'，点击上方按钮添加。';
    for(const r of rows){
      const desc=Object.entries(fields).filter(([k])=>k!=='name').map(([k,name])=>name+' · '+r[k]).join('　');
      infoRow(list,r.name,desc,act('调整',()=>systemForm(kind,cfg,r.key)));
    }
  }

  async function systemForm(kind,cfg,key){
    const editing=!!key, item=cfg[kind][key]||{};
    if(editing&&!Object.hasOwn(cfg[kind],key))throw Error('该设置已被移除。');
    const label=systemLists[kind][1];
    const html=[];
    const input=(name,title,value,attrs='')=>`<label>${title}<input name="${name}" value="${esc(String(value??''))}" ${attrs}></label>`;
    function checks(name,title,pairs,selected=item[name]||[]){
      const choices=new Map(pairs);
      for(const id of selected)if(!choices.has(id))choices.set(id,id+'（当前不可用）');
      html.push(`<section class="cd-node"><b>${title}</b><div class="ws-line">${[...choices].map(([id,text])=>
        `<label class="ws-inline"><input type="checkbox" name="${name}" value="${esc(id)}" ${selected.includes(id)?'checked':''}>${esc(text)}</label>`
      ).join('')||'<small>暂无可选项</small>'}</div></section>`);
    }
    const keyTitle={portfolios:'投组代码',grants:'权限标识 · biz. 开头',params:'参数名'}[kind]||'组标识';
    let models=[];
    if(kind==='scopes'){
      models=(await projectRequest('models')).models.filter(m=>m.fields.some(f=>f.type==='text'));
      if(!models.length&&!editing)throw Error('请先在数据模型中创建带文本字段的台账。');
      const available=models.map(m=>[m.id,m.name]);
      if(editing&&!models.some(m=>m.id===key))available.push([key,item.name+'（模型不存在）']);
      html.push(`<div class="ws-form-grid"><label>数据模型<select name="key" ${editing?'disabled':''}>${options(available,key)}</select></label>
        <label>范围字段<select name="field" required></select></label>
        <label>匹配方式<select name="match">${options([['portfolio','获授权投组'],['login','本人账号'],['dept','所在部门'],['job','当前岗位']],item.match)}</select></label></div>
        <small>按文本精确匹配，空值不会对普通用户开放。涉及此模型的共享流程仅管理员可运行。</small>`);
    }else{
      html.push('<div class="ws-form-grid">'+input('name',label+'名称',item.name,'required autofocus maxlength="64"')+
        input('key',keyTitle,key||(kind==='grants'?'biz.':''),'required maxlength="64" '+(editing?'readonly':''))+'</div>');
    }
    if(kind==='params'){
      html.push('<div class="ws-form-grid"><label>类型<select name="type">'+options([['string','文本'],['number','数字'],['boolean','开关']],typeof item.value)+'</select></label>'+
        input('value','参数值',item.value,'maxlength="2048"')+'<label>参数值<select name="flag">'+options([['true','开启'],['false','关闭']],String(item.value))+'</select></label></div>');
    }
    if(['groups','portfolios','grants'].includes(kind)){
      const {members,jobs}=await projectRequest('team');
      if(kind!=='grants')checks('members',kind==='groups'?'组内成员':'直接授权成员',members.filter(m=>m.login!=='admin').map(m=>[m.login,m.login+' · '+m.dept]));
      if(kind==='grants')checks('jobs','授权岗位',Object.keys(jobs).filter(k=>k!=='管理员').map(k=>[k,k]));
      if(kind!=='groups')checks('groups','授权用户组',Object.entries(cfg.groups).map(([id,g])=>[id,g.name]));
    }
    if(kind==='grants'){
      const targets=[];
      for(const p of visiblePages()){
        targets.push(['page:'+p.id,'页面 · '+p.name]);
        for(const block of p.blocks)if(block.type==='toolbar'){
          for(const c of block.config.controls)if(c.kind==='button')targets.push(['button:'+p.id+':'+block.id+':'+c.id,p.name+' / '+c.label]);
        }
      }
      models=(await projectRequest('models')).models;
      for(const m of models)for(const [id,t] of [['read','读取'],['write','写入'],['export','导出']])
        targets.push([id+':'+m.id,t+' · '+m.name]);
      for(const api of (await projectRequest('services')).items)targets.push(['api:'+api.slug,'接口 · '+api.name]);
      for(const a of SERVER_WRITE_ACTIONS)targets.push(['action:'+a.id,'写入动作 · '+a.label]);
      for(const f of (await projectRequest('flows')).flows)targets.push(['flow:'+f.id,'流程 · '+f.name]);
      html.push('<small>页面与按钮控制可用入口。要限制数据或执行操作，请同时选择模型、写入动作或流程。业务权限不会替代岗位授权。</small>');
      const perField=/^(?:field|editField|exportField):/;
      checks('targets','受限对象',targets,(item.targets||[]).filter(t=>!perField.test(t)));
      for(const m of models){
        const pairs=m.fields.flatMap(f=>[['field','读取'],['editField','编辑'],['exportField','导出']].map(([key,label])=>
          [key+':'+m.id+':'+f.key,label+' · '+f.label]));
        html.push('<details><summary>字段限制 · '+esc(m.name)+'</summary>');
        checks('targets','授权用户才可执行',pairs,(item.targets||[]).filter(t=>perField.test(t)&&t.split(':')[1]===m.id));
        html.push('</details>');
      }
    }
    async function commit(id,record,remove=false){
      if(!editing&&Object.hasOwn(cfg[kind],id))throw Error('标识已存在，请调整原记录。');
      const warning=remove&&['grants','scopes'].includes(kind)?'移除将解除相应限制，可能扩大数据访问范围。':'';
      if(!confirm(warning+'确认'+(remove?'移除':'保存')+label+'「'+id+'」？'))return;
      await projectRequest('team/policy',{kind,key:id,item:record,remove,revision:cfg.revision,confirmed:true});
      if(kind==='params'){
        if(remove)delete sysValues[id]; else sysValues[id]=record.value;
        renderCanvas();
      }
      await syncSystemTables(activeSchema(),true);
      await openSystem(kind);
    }
    panel((editing?'调整':'新增')+label,kind==='params'?'参数对本应用成员可见。请勿存入密钥。':'修改仅对当前应用生效。',html.join(''),'保存',async fd=>{
      const id=key||fd.get('key').trim();
      const record={name:fd.get('name')?.trim()};
      for(const k of ['jobs','groups','members','targets'])record[k]=fd.getAll(k);
      if(kind==='scopes'){
        record.name=models.find(m=>m.id===id)?.name;
        record.field=fd.get('field');
        record.match=fd.get('match');
      }
      if(kind==='params')record.value=fd.get('type')==='boolean'?fd.get('flag')==='true':fd.get('type')==='number'?Number(fd.get('value')):fd.get('value');
      await commit(id,record);
    });
    if(kind==='scopes'){
      const model=panelBody.querySelector('[name=key]'),field=panelBody.querySelector('[name=field]');
      model.onchange=()=>{field.innerHTML=options((models.find(m=>m.id===model.value)?.fields||[]).filter(f=>f.type==='text').map(f=>[f.key,f.label+' · '+f.key]),item.field);};
      model.onchange();
    }
    if(kind==='params'){
      const type=panelBody.querySelector('[name=type]'),value=panelBody.querySelector('[name=value]'),flag=panelBody.querySelector('[name=flag]');
      type.onchange=()=>{
        value.parentElement.hidden=type.value==='boolean';flag.parentElement.hidden=type.value!=='boolean';
        value.type=type.value==='number'?'number':'text';value.step='any';value.required=type.value==='number';
      };
      type.onchange();
    }
    if(editing)$('#wsFootTools').append(act('移除',()=>commit(key,null,true),'btn danger'));
  }

  async function interfacePanel(selected=''){
    const {items,editable}=await projectRequest('interfaces');
    const refs=project.view==='edit'?(await backendRequest('inspect')).links:[];
    panel('接口管理','控制本项目已安装积木的后端动作。停用会阻止页面和流程调用，不修改积木代码。',
      '<div id="cdServices" class="cd-list"></div>');
    const list=$('#cdServices');
    for(const a of items.filter(a=>!selected||a.id===selected)){
      const refsHere=refs.filter(r=>r.key===a.id);
      const text=a.enabled?'停用':'启用';
      const buttons=[];
      if(refsHere.length)buttons.push(act('引用 · '+refsHere.length,()=>backendPanel('links',a.id)));
      if(editable)buttons.push(act(text,async()=>{
        const affected=refsHere.length?'涉及 '+refsHere.length+' 处流程引用。':'';
        if(!confirm(affected+'确认'+text+'「'+a.name+'」？手写代码中的调用也会受到影响。'))return;
        await projectRequest('interfaces',{action:a.id,enabled:!a.enabled,version:a.version,confirmed:true});
        await syncSystemTables(activeSchema(),true);
        await interfacePanel(selected);
      },a.enabled?'btn':'btn primary'));
      infoRow(list,a.name,(a.enabled?'已启用':'已停用')+' · v'+a.version+' · '+a.id,...buttons);
    }
    if(!list.childElementCount)list.textContent='没有可管理的接口。请先在项目中挂载并启用后端积木。';
    if(selected)$('#wsFootTools').append(act('全部接口',()=>interfacePanel()));
    if(!editable)$('#wsDesc').textContent='此处只读。请在搭建页或独立应用中设置。';
  }

  async function sourcePanel(){
    const rows=await systemRows('sources');
    panel('数据源管理','接入器按项目保存。运行时可维护文档并在发布版应用本地映射。','<div class="cd-list" id="cdAdapters"></div>');
    const list=$('#cdAdapters');
    if(canDo('admin'))$('#wsFootTools').append(act('运行总览',()=>dataCenter('overview')),act('数据源管理中心',()=>dataCenter('datasets')));
    for(const r of rows){
      const actions=[act('接口文档',()=>sourceDesigner(r.id,true))];
      if(project.view==='edit'){
        if(r.kind==='字段映射')actions.push(act('配置与导入',()=>sourceDesigner(r.id)),act('采集与快照',()=>datasetDetail('ds_conn_'+r.id)));
        actions.push(act('引用关系',()=>backendPanel('links','ds_conn_'+r.id)));
      }
      infoRow(list,r.name,r.kind+' · v'+r.version,...actions);
    }
    if(!rows.length)list.textContent='尚无已配置的接入器。';
    if(project.view==='edit')$('#wsFootTools').append(
      act('全部数据源',()=>{desk.close();openDataSourceDlg()}),
      act('新建数据源',()=>sourceDesigner(),'btn primary'));
  }

  // Keep the runtime and builder on the same local-only, data-free support format.
  function diagnosticTools(menu,list,state,flows,sources,runs){
    if(!canDo('admin'))return;
    const tag=async (type,id)=>id?(await folderDigest(new TextEncoder().encode(JSON.stringify([project.id,type,id])))).slice(0,20):'';
    const suggestions={
      flow:'核对步骤配置及积木依赖',run:'在运行端查看失败步骤，重试前核对写入结果',
      source:'核对凭据、规则与最近成功采集',scheduler:'检查调度进程及共享库归属',queue:'核对失败批次后再处理队列'
    };
    if(state.owner==='runtime'){
      menu.append(act('导出诊断',async()=>{
        const issues=[];
        for(const a of state.alerts.slice(0,100)){
          const event=state.queue.find(q=>a.kind==='queue'&&q.id===a.key);
          const source=sources.find(s=>a.kind==='source'&&s.source===a.key);
          const task=a.kind==='flow'?a.key:event?.flow_id||a.flow||(a.kind==='run'&&runs.find(r=>r.id===a.key)?.flowId);
          issues.push({kind:a.kind,ref:source?await tag('source',source.source):await tag('task',task),
            batch:await tag('batch',event?.batch||source?.status?.batch),seen:!!a.seen});
        }
        const data={format:'canvasdesk.diagnostics.1',project:await tag('project',project.id),version:state.version,
          time:Date.now(),shared:state.shared,alive:state.alive,active:state.active,pending:state.pending,waiting:state.waiting,
          count:state.alerts.length,issues};
        downloadStructure(data,'CanvasDesk-v'+state.version+'-diagnostics.json');
      }));
      return;
    }
    if(project.view!=='edit'||state.owner!=='center')return;
    const input=document.createElement('input');
    input.type='file';input.accept='.json';input.hidden=true;
    input.setAttribute('aria-label','独立应用诊断文件');
    menu.append(act('导入诊断',()=>input.click()),input);
    input.onchange=async()=>{
      const file=input.files[0];input.value='';if(!file)return;
      list.querySelector('.cd-diagnostic')?.remove();
      const box=document.createElement('section');
      box.className='cd-list cd-diagnostic';list.prepend(box);
      try{
        if(file.size>65536)throw Error();
        const d=JSON.parse(await file.text());
        const valid=v=>Number.isSafeInteger(v)&&v>=0;
        const key=v=>typeof v==='string'&&/^(?:[0-9a-f]{20})?$/.test(v);
        if(d.format!=='canvasdesk.diagnostics.1'||![d.version,d.time,d.active,d.pending,d.waiting,d.count].every(valid)||
            !d.version||d.time>8640000000000000||typeof d.shared!=='boolean'||typeof d.alive!=='boolean'||
            !Array.isArray(d.issues)||d.issues.length!==Math.min(d.count,100)||
            !d.issues.every(i=>typeof i.kind==='string'&&Object.hasOwn(suggestions,i.kind)&&key(i.ref)&&key(i.batch)&&typeof i.seen==='boolean'))throw Error();
        if(d.project!==await tag('project',project.id)){box.textContent='诊断文件不属于此项目。';return;}
        const names=new Map();
        for(const s of sources)names.set(await tag('source',s.source),s.name);
        for(const f of flows)names.set(await tag('task',f.id),f.name);
        infoRow(box,'独立应用 v'+d.version+' · '+new Date(d.time).toLocaleString(),
          (d.shared?'共享库':'独立库')+' · 调度'+(d.alive?'运行中':'未启用')+' · 执行中 '+d.active+' · 排队 '+d.pending+' · 待复核 '+d.waiting+' · 告警 '+d.count,
          act('移除报告',()=>box.remove()));
        for(const item of d.issues)infoRow(box,names.get(item.ref)||(item.kind==='scheduler'?'自动调度':'未匹配到当前版本'),
          (item.seen?'已知悉 · ':'')+suggestions[item.kind]+(item.batch?' · 批次摘要 '+item.batch.slice(0,8):''));
        if(d.count>100)box.append('仅包含前 100 条告警。');
      }catch{box.textContent='无法读取，请选择独立应用导出的诊断 JSON 文件。';}
    };
  }
