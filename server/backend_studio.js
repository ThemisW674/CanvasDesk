  // Project-level editor. Flow definitions and the node editor are shared with the page studio.
  const backendRequest=(path,data)=>projectRequest('backend/'+path,data);
  function backendCode(item={}){
    panel(item.id?'保存后端积木新版本':'新建后端积木','已有流程继续使用原版本。请勿在代码中填写凭据。',
      '<label>积木名称<input required name="title" maxlength="50" value="'+esc(item.name||'')+'"></label>'+
      '<label>Python 后端<textarea class="cd-memo" rows="12" required maxlength="24000" name="program">'+
      esc(item.code||'def handle(payload, ctx):\n    return {"结果": payload["数值"] * 2}')+'</textarea></label>',
      '保存到项目',async fd=>{
        if(!confirm('保存为项目级后端积木？现有绑定不会改变。'))return;
        await backendRequest('save',{id:item.id,name:fd.get('title'),code:fd.get('program'),confirmed:true});
        await backendPanel('code');
      });
    $('#wsFootTools').append(act('返回积木库',()=>backendPanel('code')));
  }

  let autoDiagnosis='',lastDiagnosis='';
  const backendAdvice={
    source:'接入器不存在，请重新绑定。',page:'跳转页面不存在，请重新选择。',
    model:'数据表不存在，检查目标表与数据源。',column:'统计字段不存在，请重新选择列。',revision:'目标表已更新，需重新核对映射。',
    code:'后端积木版本不可用，请确认引用。',service:'动作缺失或接口版本已变，请核对服务。',flow:'按钮关联的流程不存在。',
    input:'存在未声明的字段，请核对运行输入或上游输出。',zero:'除数为零，先核对分母或在公式前加非零判断。',
    failed:'执行失败，查看详情并核对是否已产生外部操作。',interrupted:'执行曾中断，重试前核对上次结果。'
  };
  async function backendPanel(tab='flows',filter='',workspace=null){
    const [data,report]=await Promise.all([projectRequest('flows'),backendRequest('inspect')]);
    if(workspace){
      if(data.flows.length!==report.flowIds.length||data.flows.some(f=>report.flowVersions[f.id]!==f.revision))
        throw Error('流程已更新，请重新打开关系图。');
      await syncGraphPages(report);
      data.models=(await projectRequest('models')).models;
      data.snapshots=await snapshotSources();
    }
    const {codes,links,problems}=report;
    const active=problems.filter(p=>!p.run);
    panel('中台设计','已保存的项目配置 · '+project.name+'。检查不会发起流程或自动重试。',
      '<div class="ws-line"><nav class="ws-tabs" id="backendTabs" aria-label="中后台搭建"></nav></div>'+
      '<div class="ws-line" id="backendActions"></div><div class="cd-list" id="backendList"></div>');
    const nav=$('#backendTabs'),bar=$('#backendActions'),list=$('#backendList');
    for(const [key,title] of [['links','关系图'],['intel','项目助手'],['jumps','跨页联动'],['resources','数据与接口'],['admin','管理后台'],['flows','业务流程'],['code','后端积木'],['recipes','组合与模板'],['issues','自动排查 · '+problems.length]]){
      const b=act(title,()=>key==='intel'?intelligencePanel():backendPanel(key),'');b.setAttribute('aria-pressed',key===tab);nav.append(b);
    }
    const edit=id=>act('编辑流程',()=>openProjectTool('flow='+id));
    const refs=id=>act('引用 · '+links.filter(l=>l.key===id).length,()=>backendPanel('links',id));
    const note=text=>{const p=document.createElement('p');p.textContent=text;list.append(p);};
    const go=page=>act('查看页面',async()=>{if(dirty&&!await flushCanvas())return;location.href=location.pathname+'#design='+encodeURIComponent(page);location.reload();});
    if(tab==='jumps'){
      bar.append(act('添加跨页按钮',()=>jumpDesigner(),'btn primary'));
      note('选择来源页和目标页，按需传递行字段。参数只在这次访问生效，在来源页编辑按钮可修改或移除。');
      for(const l of links.filter(l=>l.kind==='跨页')){
        const mapping=l.column?l.sourceField+' → '+l.column+(l.conditionField?' · 条件字段 '+l.conditionField:''):'仅跳转';
        infoRow(list,l.name+' → '+(report.pages[l.key]||'目标缺失'),l.control+' · '+mapping,go(l.page),act('查看关系',()=>backendPanel('links',l.page)));
      }
    }else if(tab==='resources'){
      const {items}=await projectRequest('interfaces');
      const {connectors}=await projectRequest('connectors');
      bar.append(act('数据源管理中心',()=>dataCenter('datasets'),'btn primary'),act('任务编排中心',()=>dataCenter()));
      infoRow(list,'数据源管理',connectors.length+' 个接入器 · 预览、导入与版本维护',
        act('数据源管理',sourcePanel),act('新建数据源',()=>sourceDesigner(),'btn primary'));
      if(imageDesk)bar.append(act('项目图库',()=>imageDesk.open()));
      infoRow(list,'数据模型',Object.keys(report.models).length+' 张项目数据表',act('管理模型',modelPanel));
      infoRow(list,'接口管理',items.filter(x=>x.enabled).length+' / '+items.length+' 个后端接口已启用',
        act('启用与停用',()=>interfacePanel()),act('组件管理',()=>{desk.close();openMountManager()}));
    }else if(tab==='admin'){
      bar.append(act('搭建管理后台',adminTemplates,'btn primary'),act('系统管理',systemPanel));
      const saved=Object.values(publishedPages).filter(p=>p.systemPage);
      if(!saved.length)note('从一套管理页开始，按需选择账号权限、数据源、接口和运行维护。页面可单独编辑。');
      for(const p of saved)infoRow(list,p.name,sysText(p.systemPage),go(p.id));
    }else if(tab==='flows'){
      bar.append(act('任务编排中心',()=>dataCenter(),'btn primary'),act('新建采集',()=>collectionEditor()),
        act('新建流程',()=>flowDesign(null,data)),act('AI 编排',()=>planFlow()),
        act('数据模型',modelPanel),act('流程与定时',()=>flowPanel()),act('管理页',()=>systemPanel()));
      const recipes=backendRecipes();
      for(const f of data.flows){
        const newer=recipes.find(r=>r.id===f.recipe?.id&&r.version>f.recipe.version);
        const summary=f.nodes.map(n=>n.label||nodeLabels[n.type]).join(' → ');
        infoRow(list,f.name+' · v'+f.revision,(f.schedule.paused?'已暂停 · ':'')+periodName(f.schedule)+'  ·  '+summary,
          ...newer?[act('有新版 v'+newer.version,()=>useBackendRecipe(newer,data,f))]:[],
          refs(f.id),edit(f.id),act('存为组合',()=>saveBackendRecipe(f)),act('手动运行',()=>flowRun(f)));
      }
      if(!data.flows.length)note('尚无流程。可从复核或定时统计模板开始搭建。');
      infoRow(list,'从流程模板开始','创建草稿后可以调整积木顺序和字段。',
        act('人工复核',()=>flowDesign(null,data,'review')),act('定时统计',()=>flowDesign(null,data,'timer')));
    }else if(tab==='recipes'){
      return backendTemplates(data,bar,list);
    }else if(tab==='code'){
      bar.append(act('新建后端积木',()=>backendCode(),'btn primary'),act('新建流程',()=>flowDesign(null,data)));
      if(!codes.length)note('可直接新建积木，也可把已有页面代码另存为项目副本。');
      for(const c of codes){
        const latest=!codes.some(x=>x.id.split(':')[1]===c.id.split(':')[1]&&x.revision>c.revision);
        infoRow(list,c.name+' · v'+c.revision,(c.pure?'纯计算 · 可定时':'需服务权限与人工确认')+(latest?'':' · 已有新版'),
          refs(c.action),act('用于新流程',()=>flowDesign({name:c.name,defaults:{},nodes:[{type:'code',action:c.action}]},data)),latest?act('编辑新版',()=>backendCode(c)):act('查看',()=>alert(c.code)));
      }
      for(const c of report.pageCodes)infoRow(list,c.name,'页面代码 · 另存后可独立引用',refs(c.action),
        act('另存为后端积木',async()=>backendCode(await backendRequest('copy',{action:c.action,confirmed:true}))));
    }else if(tab==='links'){
      return projectGraph(report,data,filter,bar,list,go,edit,workspace);
    }else if(tab==='refs'){
      bar.append(act('返回关系图',()=>backendPanel('links',filter)));
      const input=document.createElement('input');input.type='search';input.placeholder='搜索表、列、按钮、积木或流程';
      input.setAttribute('aria-label',input.placeholder);
      bar.append(input,act('全部引用',()=>backendPanel('refs')));
      input.oninput=()=>{
        list.replaceChildren();
        for(const l of links){
          const desc=[l.kind,l.name,l.control,l.column,l.step?'第 '+l.step+' 步':''].filter(Boolean).join(' · ');
          if(filter&&l.key!==filter||!(l.label+' '+desc).toLowerCase().includes(input.value.toLowerCase()))continue;
          infoRow(list,l.label,desc,l.page?go(l.page):edit(l.flow));
        }
        if(!list.childElementCount)note('未发现匹配的直接引用。动态代码中的引用需要人工核对。');
      };
      input.oninput();
    }else{
      const box=document.createElement('div');box.className='cd-code';box.hidden=true;
      const provider=document.createElement('select');provider.setAttribute('aria-label','诊断通道');
      provider.innerHTML='<option value="cli">本机 CLI</option><option value="api">模型 API</option>';
      const scope='仅发送前 20 项问题的原因代码、所在步骤、类别和关联数量。CLI 也可能联网。';
      const signature=JSON.stringify(problems.slice(0,20));
      const analyze=async()=>{
        ai.disabled=true;box.hidden=false;box.textContent='正在分析…';
        try{box.textContent=(await backendRequest('diagnose',{confirmed:true,provider:provider.value})).advice;}
        catch(e){box.textContent=e.message+' 本地检查仍可使用。';}
        finally{ai.disabled=false;}
      };
      const ai=act('AI 分析',()=>{if(confirm(scope+'是否继续？'))return analyze();},'btn primary');
      const auto=act(autoDiagnosis?'关闭自动分析':'开启自动分析',async()=>{
        if(autoDiagnosis){autoDiagnosis='';lastDiagnosis='';return backendPanel('issues');}
        if(!confirm(scope+'本页打开期间，每次进入排查或手动执行失败时，自动分析新增或变化的问题。是否授权当前通道？'))return;
        autoDiagnosis=provider.value;
        await backendPanel('issues');
      });
      if(autoDiagnosis){provider.value=autoDiagnosis;provider.disabled=true;}
      ai.disabled=!problems.length;
      bar.append(provider,ai,auto,act('重新检查',()=>backendPanel('issues')));
      list.append(box);
      if(autoDiagnosis&&problems.length&&lastDiagnosis!==signature){lastDiagnosis=signature;void analyze();}
      note('当前配置提示 '+active.length+' 项 · 历史异常 '+(problems.length-active.length)+' 项。历史失败不代表当前仍有故障。');
      for(const p of problems){
        const actions=[];
        const f=data.flows.find(x=>x.id===p.flow);
        if(p.run)actions.push(act('查看详情',()=>flowPanel(p.run)));
        if(p.page)actions.push(go(p.page));
        if(f){
          actions.push(refs(f.id),edit(f.id),act('AI 调整',()=>reviseFlow(f,data)));
          if(p.reason==='zero'&&f.revision===p.revision&&!f.document){
            const n=f.nodes[p.step-1],key=n?.expr?.match(/\/\s*\[([\p{L}\p{N}_.-]+)\]/u)?.[1];
            if(key&&f.nodes.length<32&&!f.nodes.slice(0,p.step-1).some(x=>x.type==='condition'))
              actions.push(act('预览非零检查',()=>{
                const draft=structuredClone(f);
                draft.nodes.splice(p.step-1,0,{type:'condition',expr:'['+key+'] != 0',skip:0});
                draft.notice='修复草稿 · '+key+' 为零时结束，跳过后续步骤。请先模拟并确认这符合业务规则。';
                return flowDesign(draft,data);
              }));
          }
        }
        infoRow(list,(p.run?'历史 · ':'配置 · ')+p.name+(p.step?' · 第 '+p.step+' 步':''),
          backendAdvice[p.reason]+(p.fields||[]).join('、'),...actions);
      }
    }
  }

  function simulationTools(read,doc=false){
    const details=document.createElement('details');details.className='cd-diff';
    details.innerHTML='<summary>模拟测试 · 不保存、不外发</summary>'+
      '<p>整段按顺序模拟，单步只使用默认值与本次输入。遇到服务、审批或写入会停下。</p>'+
      (doc?'<label>测试原文<textarea class="cd-memo" rows="3" placeholder="本地识别示例，每行一个标签和值"></textarea></label>':'')+
      '<label>临时输入（JSON，覆盖默认值）<textarea class="cd-memo" rows="2">{}</textarea></label>'+
      '<div class="ws-line"><label>单步序号<input type="number" min="1" max="32" value="1"></label></div><div aria-live="polite"></div>';
    const result=details.lastElementChild;
    const run=async single=>{
      const draft=read(new FormData(deskForm));
      const input=JSON.parse(details.querySelectorAll('textarea')[doc?1:0].value);
      const req={draft,input,step:single?Number(details.querySelector('input').value):0,confirmed:true};
      if(doc)req.text=details.querySelector('textarea').value;
      result.textContent='模拟中…';
      try{
        const r=await backendRequest('simulate',req);
        result.replaceChildren();
        for(const s of r.steps)infoRow(result,'第 '+s.step+' 步 · '+nodeLabels[s.type]+' · '+s.status,String(s.result??''));
        result.append(Object.assign(document.createElement('pre'),{className:'cd-code',textContent:JSON.stringify(r.fields,null,2)}));
      }catch(e){result.textContent=e.message;}
      result.scrollIntoView({block:'nearest'});
    };
    details.querySelector('.ws-line').append(act('测试单步',()=>run(true)),act('模拟全流程',()=>run(false),'btn primary xs'));
    panelBody.append(details);
    panelBody.addEventListener('input',function invalidate(){
      if(!details.isConnected){panelBody.removeEventListener('input',invalidate);return;}
      if(result.childElementCount)result.textContent='输入已修改，请重新模拟。';
    });
    $('#wsFootTools').append(act('模拟测试',()=>{details.open=true;details.scrollIntoView({block:'nearest'});}));
  }

  const backendShelf='cd.backend.recipes.v1';
  function backendRecipes(){
    return JSON.parse(localStorage.getItem(backendShelf)||'[]');
  }
  function mountBackendRecipe(r){
    const validKeys=keys=>keys.every(k=>/^[\w.\-\u4e00-\u9fff]{1,60}$/u.test(k)&&!['constructor','prototype','__proto__'].includes(k));
    if(r?.format!=='cdflow/1'||!/^[a-f0-9]{20}$/.test(r.id)||!Number.isSafeInteger(r.version)||r.version<1||
      typeof r.name!=='string'||!Array.isArray(r.inputs)||!validKeys(r.inputs)||!Array.isArray(r.nodes)||r.nodes.length>32||
      r.nodes.some(n=>!Object.hasOwn(nodeLabels,n?.type)||Object.keys(n).some(k=>!(n.type==='collect'?['type','rules']:n.type==='group'?['type','key','mode','join','cycles','branches']:['type','key','expr','skip','column','missing','action','inputs','outputs','contract']).includes(k))||
        n.type!=='service'&&n.action||['inputs','outputs'].some(k=>n[k]&&!validKeys(Object.keys(n[k])))))throw Error('不是可用的流程组合。');
    if(r.nodes.some(n=>n.type==='group'&&(!Array.isArray(n.branches)||n.branches.length<1||n.branches.length>8||
      !Number.isSafeInteger(n.cycles)||n.cycles<1||n.cycles>50||!['parallel','choice'].includes(n.mode)||!['sum','avg','min','max'].includes(n.join)||
      n.branches.some(b=>!b||!validKeys([b.key])||typeof b.expr!=='string'||typeof b.when!=='string'))))throw Error('请检查循环与并行计算。');
    if(r.nodes.some(n=>n.type==='collect')){
      const rule=r.nodes[0].rules;
      if(r.nodes.length!==1||r.document||r.inputs.length||!rule||
        Object.keys(rule).some(k=>!['mode','keys','required','dateField','datePolicy','minRows','retries','retryMinutes','coverage','limits','retain','calendar'].includes(k))||
        rule.coverage&&(!validKeys(Object.keys(rule.coverage))||Object.values(rule.coverage).some(n=>!Number.isFinite(n)||n<=0||n>100))||
        ![rule.keys,rule.required].every(v=>Array.isArray(v)&&v.length<=32&&validKeys(v))||
        !['replace','merge'].includes(rule.mode)||!['none','same','today','business'].includes(rule.datePolicy)||
        typeof rule.dateField!=='string'||rule.dateField&&!validKeys([rule.dateField])||
        ![rule.minRows,rule.retries,rule.retryMinutes].every(Number.isSafeInteger))throw Error('请检查采集方向。');
    }
    if(r.document&&(!Array.isArray(r.document.fields)||!r.document.fields.every(f=>Array.isArray(f.aliases))))throw Error('请检查组合的文档字段。');
    const all=backendRecipes(),old=all.find(x=>x.id===r.id);
    if(old&&r.version<old.version)throw Error('组合库已有更高版本。');
    if(!confirm('将「'+r.name+'」v'+r.version+' 放入本机同一地址下的组合库？请确认名称、公式和字段可共享。不会修改已使用的流程。'))return;
    localStorage.setItem(backendShelf,JSON.stringify([r,...all.filter(x=>x.id!==r.id)]));
    return backendPanel('recipes');
  }
  async function saveBackendRecipe(f){
    return mountBackendRecipe(await backendRequest('export',{id:f.id,revision:f.revision,confirmed:true}));
  }
  async function useBackendRecipe(r,data,old){
    const doc=old?.document,previous=doc?doc.processors||[]:old?.nodes;
    if(old&&(!!doc!==!!r.document||previous.length!==r.nodes.length||previous.some((n,i)=>n.type!==r.nodes[i].type)))
      throw Error('步骤结构已变化，请用新版另建副本，原流程已保留。');
    const nodes=structuredClone(r.nodes);
    for(const [i,n] of nodes.entries()){
      const o=previous?.[i];
      if(n.type==='service'&&(!n.contract||data.contracts?.[n.action]?.contract!==n.contract||o&&o.action!==n.action))
        throw Error('第 '+(i+1)+' 步服务不匹配，请先在本项目核对组件与版本。');
      if(o&&n.type==='collect')n.rules={...n.rules,keys:o.rules.keys,required:o.rules.required,dateField:o.rules.dateField,coverage:o.rules.coverage,sinceParam:o.rules.sinceParam,paging:o.rules.paging};
      if(o)for(const k of ['source','binding','column','inputs','outputs','action','hint','key'])if(k in o)n[k]=o[k];
    }
    const spec={id:old?.id,revision:old?.revision,name:old?.name||r.name,recipe:{id:r.id,version:r.version},nodes,
      defaults:{...Object.fromEntries(r.inputs.map(k=>[k,null])),...old?.defaults},schedule:old?.schedule||{kind:'manual'}};
    if(r.document){
      const check=r.document.check?data.contracts?.[requiredAction]?.contract:'';
      if(!doc&&r.document.check&&!check)throw Error('请先启用必填检查积木。');
      spec.document={...doc,name:doc?.name||r.document.name,fields:doc?.fields||r.document.fields,
        check:doc?.check??check,provider:doc?.provider||'local',processors:nodes};
    }
    spec.notice='组合草稿 v'+r.version+' · 复核参数、条件、数据表和代码绑定后再保存。';
    if(old&&!confirm('预览新版步骤和公式？保留本地绑定、输入参数、字段映射和调度，确认保存才生效。'))return;
    if(!old&&spec.document){
      const {models}=await projectRequest('models');
      const matches=models.filter(m=>m.fields.length===spec.document.fields.length&&m.fields.every(f=>
        spec.document.fields.some(t=>t.key===f.key&&t.type===f.type&&t.label===f.label&&t.required===f.required)));
      if(matches.length){
        panel('绑定文档组合','只列出字段兼容的台账。确认前不会创建表或修改流程。',
          '<label>复核后写入<select name="destination">'+options([['','新建台账'],...matches.map(m=>[m.id,m.name])],'')+'</select></label>',
          '核对映射',async fd=>{
            const m=matches.find(x=>x.id===fd.get('destination'));
            if(m)Object.assign(spec.document,{source:m.id,name:m.name,revision:m.revision});
            await flowDesign(spec,data);
          });
        return;
      }
    }
    return flowDesign(spec,data);
  }
  function backendTemplates(data,bar,list){
    const file=document.createElement('input');file.type='file';file.accept='.json';file.hidden=true;
    file.onchange=async()=>{
      try{
        if(!file.files.length)return;
        if(file.files[0].size>256000)throw Error('组合文件超过 256 KB。');
        await mountBackendRecipe(JSON.parse(await file.files[0].text()));
      }catch(e){$('#wsError').textContent=e.message;}
    };
    bar.append(act('导入组合',()=>file.click(),'btn primary'),file,act('组件管理',()=>openMountManager()));
    for(const r of backendRecipes()){
      infoRow(list,r.name+' · v'+r.version,'本机组合 · 新项目需重新绑定',
        act('使用副本',()=>useBackendRecipe(r,data)),act('导出',()=>{
          const a=document.createElement('a');a.download=r.id+'.cdflow.json';
          a.href=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}));a.click();
          setTimeout(()=>URL.revokeObjectURL(a.href),5000);
        }), act('取消挂载',()=>{
          if(!confirm('从本机组合库移除？已保存的项目不受影响。'))return;
          localStorage.setItem(backendShelf,JSON.stringify(backendRecipes().filter(x=>x.id!==r.id)));
          return backendPanel('recipes');
        }));
    }
    const template=(name,desc,open)=>infoRow(list,name,desc,act('预览',open));
    const service=(name,desc,action,defaults,inputs,outputs)=>{
      const contract=data.contracts?.[action];
      if(!contract?.flow)return infoRow(list,name,desc+' · 请先启用 '+action.split('/')[0],act('组件管理',()=>openMountManager()));
      template(name,desc,()=>flowDesign({name,defaults,nodes:[{type:'service',action,inputs,outputs,contract:contract.contract},{type:'log'}]},data));
    };
    template('通用数据采集','选择来源 → 校验数据日、唯一键和覆盖范围 → 全量快照或增量更新',()=>collectionEditor());
    template('文档识别与入库','本地提取 → 人工核对 → 写入台账',()=>reviewDocumentPlan(issuancePlan(),data));
    service('数据接入','按已配置的接入器取数，运行前单独授权','core_universal_connector/run_adapter',{接入器:''},{id:'接入器'},{itemCount:'数量'});
    service('数据核对','比较实际与计划，计算容差','core_universal_analytics/compare_values',{实际:100,计划:98,容差:2},
      {actual:'实际',reference:'计划',tolerance:'容差'},{difference:'差额',withinTolerance:'达标'});
    template('人工复核','根据预算使用率决定是否送审',()=>flowDesign(null,data,'review'));
    template('定时统计','定时汇总台账记录数',()=>flowDesign(null,data,'timer'));
    template('异常预警','检查阈值，命中后转人工复核',()=>flowDesign({name:'阈值预警',defaults:{测量值:95,阈值:90},
      nodes:[{type:'condition',expr:'[测量值] > [阈值]',skip:0},{type:'approval'},{type:'log'}]},data));
    service('生成简报','将字段套入文本模板','core_universal_analytics/render_text',{模板:'{{项目}} 已完成 {{数量}} 项',项目:'样例',数量:3},
      {template:'模板',values:'项目,数量'},{rendered:'简报'});
    template('系统管理','成员、权限、任务及审计',()=>systemPanel());
  }
