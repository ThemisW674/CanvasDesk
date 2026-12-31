  // A graph edit is a revision of the ordinary flow. Only the inspector owns a draft.
  function graphFlows(data,inspector,refresh){
    const find=id=>data.flows.find(f=>f.id===id);
    function note(box,text){
      const n=document.createElement('small');n.textContent=text;box.append(n);return n;
    }
    function field(box,label,value='',choices){
      const l=document.createElement('label'),input=document.createElement(choices?'select':'input');
      l.textContent=label;l.append(input);box.append(l);
      if(choices)input.innerHTML=options(choices,value);
      else input.value=value;
      return input;
    }
    function overview(id,box){
      const f=find(id);
      if(!f)return note(box,'流程已不可用，请刷新关系。');
      note(box,'v'+f.revision+' · '+(f.schedule.paused?'已暂停 · ':'')+periodName(f.schedule));
      note(box,f.nodes.map((n,i)=>(i+1)+' '+nodeLabels[n.type]+(n.expr?' '+n.expr:n.key?' → '+n.key:'')).join('　'));
      const bar=document.createElement('div');bar.className='ws-line';box.append(bar);
      bar.append(act('流程编排',()=>flowDesign(f,data)),act('存为组合',()=>saveBackendRecipe(f)),
        act('手动运行',()=>flowRun(f)));
      note(box,'从模型连入读取统计，从这里连出到模型写入，连到只读流程配置完成事件。');
    }
    function create(){
      const {fields,foot}=inspector('新建业务流程');
      const name=field(fields,'流程名称');name.maxLength=50;
      note(fields,'从手动触发和记录结果开始。创建后拖线添加读写、条件或下游流程。');
      const recipes=backendRecipes();
      if(recipes.length){
        const recipe=field(fields,'或从组合复用',recipes[0].id,recipes.map(r=>[r.id,r.name+' · v'+r.version]));
        fields.append(act('使用副本',()=>useBackendRecipe(recipes.find(r=>r.id===recipe.value),data)));
      }
      foot.append(act('创建流程',async()=>{
        if(!name.value.trim())throw Error('请填写流程名称。');
        const result=await projectRequest('flows',{name:name.value.trim(),nodes:[{type:'log'}],confirmed:true});
        await refresh(result.id);
      },'btn primary'));
      name.focus();
    }
    function connect(from,to,link){
      const event=from.kind==='flow'&&to.kind==='flow',write=to.kind==='table';
      const spec=find(write?from.id:to.id);
      const {fields,foot}=inspector(event?'上游完成事件':write?'写入项目表':'读取项目表');
      fields.parentElement.classList.add('cg-flow');
      const path=note(fields,from.name+' → '+to.name);
      path.className='cg-endpoints';
      if(!spec)return note(fields,'流程已经变更，请刷新关系。');
      if(collectionOf(spec)){
        note(fields,'采集任务需要一起核对上游、字段和更新范围。');
        const plan=event?{...spec,schedule:{kind:'event',after:from.id,paused:spec.schedule.paused}}:spec;
        if(event&&spec.schedule.kind==='event')foot.append(act('改回手动',()=>collectionEditor({...spec,schedule:{kind:'manual'}})));
        foot.append(act('配置采集和触发方式',()=>collectionEditor(plan)));return;
      }
      if(spec.document||event&&!spec.automatic||write&&spec.schedule.kind!=='manual'){
        note(fields,spec.document?'文档流程的字段和复核入库必须一起调整，不能单独更换目标表。':
          event?'只有本地只读流程可以自动接收事件。':'自动任务不能写库。请先核对并改成手动触发。');
        foot.append(act('流程编排',()=>flowDesign(spec,data)));return;
      }
      const {id,revision,name,nodes,defaults,recipe,schedule}=spec;
      async function save(next,description,plan=schedule){
        if(!next.length)throw Error('流程需要保留至少一步，请在流程编排中调整。');
        if(!confirm('「'+name+'」v'+revision+' · '+description+'？将保存到开发版。页面按钮仍引用同一流程。'))return;
        await projectRequest('flows',{id,revision,name,nodes:next,defaults,recipe,schedule:plan,expectedSchedule:schedule,confirmed:true});
        await refresh();
        $('#cgHint').textContent='已保存「'+name+'」v'+(revision+1)+'，流程编排与关系图已同步。';
      }
      if(event){
        const upstream=field(fields,'上游流程',from.id,data.flows.filter(f=>f!==spec).map(f=>[f.id,f.name]));
        note(fields,'下游「'+name+'」仅在上游成功后排队。多次通知合并，不传递业务数据或权限。');
        note(fields,'当前触发方式 · '+(schedule.paused?'已暂停 · ':'')+periodName(schedule)+
          (schedule.kind==='event'?' · '+(find(schedule.after)?.name||'上游缺失'):''));
        if(schedule.kind==='event')foot.append(act('断开',()=>save(nodes,'取消完成事件，恢复手动触发',{kind:'manual'}),'btn xs cg-break'));
        foot.append(act('保存连接',()=>save(nodes,'将原触发方式替换为「'+find(upstream.value).name+'」完成后自动运行',
          {kind:'event',after:upstream.value}),'btn primary'));
        return;
      }
      const tableId=write?to.id:from.id;
      const models=data.models.filter(m=>!write||m.writable);
      if(!write)models.push(...data.snapshots||[]);
      if(!write)models.unshift({id:'ds_projects',name:'通用项目台账',fields:DATA_SOURCES.ds_projects?.columns||[]});
      if(!models.some(m=>m.id===tableId)){
        note(fields,'请选择可用的项目数据模型。外部连接可通过已启用的服务动作接入。');
        foot.append(act('流程编排',()=>flowDesign(spec,data)));return;
      }
      const index=link?link.step-1:write?nodes.findIndex(n=>n.type==='record'):-1;
      const prior=nodes[index],before=nodes[index-1];
      const guard=before?.type==='condition'&&(before.skip===1||!before.skip&&index===nodes.length-1)?before:null;
      const at=prior?index-Number(!!guard):write?nodes.length:0;
      const previous=prior?1+Number(!!guard):0;
      const table=field(fields,write?'写入目标':'读取来源',tableId,models.map(m=>[m.id,m.name]));
      const model=()=>models.find(m=>m.id===table.value);
      const body=document.createElement('div');fields.append(body);
      const known=new Set([...Object.keys(defaults),...nodes.flatMap(n=>[n.key,...Object.values(n.outputs||{})])].filter(Boolean));
      let output='统计结果';
      for(let i=2;known.has(output);i++)output='统计结果'+i;
      const read={type:'summary',key:prior?.key||output,column:prior?.column||'',missing:prior?.missing||false};
      const record={type:'record',inputs:structuredClone(prior?.inputs||{})};
      function configure(){
        body.replaceChildren();
        path.textContent=write?name+' → '+model().name:model().name+' → '+name;
        if(write){
          note(body,'仅手动运行时在末步插入一行。双击右列指定流程字段，留空使用同名键。* 为必填列。');
          if(known.size)note(body,'已声明字段 · '+[...known].join('、'));
          const host=document.createElement('div');body.append(host);
          recordGrid(host,record,model());
          return;
        }
        const mode=field(body,'统计方式',read.missing?'missing':read.column?'sum':'count',
          [['count','记录数'],['sum','数值求和'],['missing','缺失行数']]);
        const column=field(body,'统计字段','',[]);
        const key=field(body,'输出字段',read.key);key.maxLength=60;
        key.oninput=()=>{read.key=key.value.trim();};
        column.onchange=()=>{read.column=column.value;};
        mode.onchange=()=>{
          column.parentElement.hidden=mode.value==='count';
          column.parentElement.style.display=column.parentElement.hidden?'none':'';
          const choices=model().fields.filter(f=>mode.value==='missing'||f.type==='number');
          column.innerHTML=options([['','请选择字段'],...choices.map(f=>[f.key,f.label+' · '+f.key])],read.column);
          read.missing=mode.value==='missing';
          read.column=mode.value==='count'?'':column.value;
        };
        mode.onchange();
        note(body,prior?'更新原流程的第 '+(index+1)+' 步。':'在流程开头读取，后续步骤可使用 [输出字段]。');
      }
      table.onchange=configure;configure();
      const condition=field(fields,'执行条件（可留空）',guard?.expr||'');
      condition.placeholder=write?'例如 [统计结果] > 0':'例如 [阈值] > 0';
      condition.maxLength=240;
      note(fields,'使用本步之前已有的数值。条件成立才执行本步，否则跳过本步。');
      function change(remove=false){
        const next=[...nodes],items=[],expr=condition.value.trim();
        if(!remove){
          if(!write&&(!read.key||body.querySelector('select').value!=='count'&&!read.column))
            throw Error('请填写输出字段，并核对统计字段。');
          if(expr)items.push({type:'condition',expr,skip:guard?.skip??1});
          items.push(write?{...record,source:table.value,revision:model().revision}:{...read,source:table.value,binding:model().binding});
        }
        if(items.length!==previous&&nodes.slice(0,at).some((n,i)=>n.type==='condition'&&i+n.skip>=at))
          throw Error('此处位于其他条件的跳转范围，请在流程编排中一起调整跳转步数。');
        next.splice(at,previous,...items);
        return next;
      }
      const result=document.createElement('div');result.setAttribute('role','status');fields.append(result);
      fields.oninput=()=>{result.replaceChildren();result.className='';};
      if(prior)foot.append(act('断开',()=>save(change(true),'移除第 '+(index+1)+' 步'+(guard?'及其单步条件':'')),'btn xs cg-break'));
      foot.append(act('模拟测试',async()=>{
        const draft={name,nodes:change(),defaults};
        const r=await backendRequest('simulate',{draft,confirmed:true});
        result.className='cg-result';
        result.textContent=r.steps.map(s=>s.step+' · '+nodeLabels[s.type]+'　'+
          (typeof s.result==='boolean'?(s.result?'满足':'不满足'):s.status+' '+(s.result??s.error??''))).join('\n');
        result.scrollIntoView({block:'nearest'});
      }),act('保存连接',()=>save(change(),(prior?'更新第 '+(index+1)+' 步':'添加')+
        (write?'写入':'读取')+'「'+model().name+'」'+(condition.value.trim()?'及条件':'')+'，不会立即运行'),'btn primary'));
    }
    return {connect,overview,create};
  }
