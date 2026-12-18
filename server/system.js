  // System lists use ordinary page blocks. Access is always checked by the project host.
  const systemLists = {
    members:['用户管理','成员', {login:'账号',dept:'部门',job:'岗位',status:'状态'}],
    jobs:['岗位授权','岗位', {name:'岗位',rights:'授权范围'}],
    groups:['用户组','用户组', {name:'名称',key:'标识',members:'组内成员'}],
    portfolios:['投资组合','投组', {name:'名称',key:'投组代码',groups:'授权组',members:'单独授权'}],
    scopes:['数据范围','规则', {name:'模型',key:'模型标识',field:'投组字段'}],
    grants:['业务权限','权限', {name:'名称',key:'权限标识',jobs:'岗位',groups:'用户组',targets:'受限对象'}],
    params:['系统参数','参数', {name:'名称',key:'参数名',value:'当前值'}],
    tasks:['任务管理','任务', {name:'流程',period:'运行周期',next:'下次运行'}],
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
    for(const [kind,[title,,fields]] of Object.entries(systemLists)){
      const id='sys_'+kind;
      DATA_SOURCES[id]={id,name:'系统 · '+title,rows:[],writable:false,defaultPinned:{},columns:
        Object.entries(fields).map(([key,label],i)=>({key,label,width:['members','groups','rights','targets','jobs'].includes(key)?300:i===0?225:192,type:'text',agg:'none',align:'left'}))};
      if(!sysAllowed(kind))continue;
      for(const verb of ['open','reload',...(['tasks','audit'].includes(kind)?[]:['new','edit'])]){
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
    if(kind==='audit'){
      const {events}=await projectRequest('team/events');
      return events.map((r,i)=>({...r,id:String(i),status:String(r.status)}));
    }
    if(kind==='tasks'){
      const {flows}=await projectRequest('flows');
      return flows.map(s=>({id:s.id,name:s.name,period:periodName(s.schedule),next:s.nextAt?new Date(s.nextAt*1000).toLocaleString():'—'}));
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
      if(activeSchema()===page)renderCanvas();
    }catch(e){toast(e.message);}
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

  function systemPanel(){
    panel('系统管理','管理本应用的账号、授权与运行参数。页面布局与外观在搭建器中调整。','<div id="sysHome"></div>');
    const home=$('#sysHome');
    const sections=[
      ['团队成员',[['members','管理账号、部门和登录状态'],['groups','为多名成员分配相同的访问范围'],['jobs','设置写入、导出和复核等权限']]],
      ['权限与数据',[['grants','限定页面、按钮、模型及流程'],['portfolios','为用户组或成员分配投组'],['scopes','指定台账中用于匹配投组的字段']]],
      ['应用运行',[['params','文本、数字及开关参数'],['tasks','待办、执行记录与定时计划'],['audit','登录、修改和被拒绝的操作']]]
    ];
    const icons={members:'input',groups:'layers',jobs:'check',grants:'filter',portfolios:'box',scopes:'database',params:'tune',tasks:'clock',audit:'note'};
    for(const [title,items] of sections){
      const node=document.createElement('section');node.className='sys-section';
      const h=document.createElement('h3');h.textContent=title;node.append(h);
      const cards=document.createElement('div');cards.className='sys-menu';
      for(const [kind,note] of items){
        const b=act('',()=>openSystem(kind),'sys-item');
        b.dataset.service=kind;
        b.innerHTML='<b>'+glyph(icons[kind])+sysText(kind)+'</b><small>'+note+'</small>';
        cards.append(b);
      }
      node.append(cards);home.append(node);
    }
    if(!project.team){
      const note=document.createElement('small');
      note.textContent=runOnly?'当前为个人模式。请在搭建器中开启团队模式后再管理成员和授权。':'当前为个人模式。开启团队模式后可管理成员和授权。';
      home.prepend(note);
      if(!runOnly)$('#wsFootTools').append(act('开启团队模式',()=>teamPanel('enable'),'btn primary'));
    }
    if(!runOnly)$('#wsFootTools').append(act('从模板新建管理页',()=>{desk.close();openNewCanvasDlg('system');},'btn'));
  }

  async function openSystem(kind,verb='open',key=''){
    if(!sysAllowed(kind))throw Error('无权访问此功能。');
    if(kind==='tasks')return flowPanel();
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
        <label>投组代码字段<select name="field" required></select></label></div>
        <small>仅按文本精确匹配。绑定前请核对存量记录，空值不会对普通用户开放。涉及此模型的共享流程仅管理员可运行。</small>`);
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
      for(const m of (await projectRequest('models')).models)for(const [id,t] of [['read','读取'],['write','写入'],['export','导出']])
        targets.push([id+':'+m.id,t+' · '+m.name]);
      for(const a of SERVER_WRITE_ACTIONS)targets.push(['action:'+a.id,'写入动作 · '+a.label]);
      for(const f of (await projectRequest('flows')).flows)targets.push(['flow:'+f.id,'流程 · '+f.name]);
      html.push('<small>页面与按钮控制可用入口。要限制数据或执行操作，请同时选择模型、写入动作或流程。业务权限不会替代岗位授权。</small>');
      checks('targets','受限对象',targets);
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
