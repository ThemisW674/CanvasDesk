  // Editor only. Use the runtime's control handlers with private state and the ledger's generated fixtures.
  const businessKinds={search:'搜索',filter:'筛选',metric:'统计卡',rank:'分组排名',jump:'页面跳转',write:'表格读写',action:'写入动作'};
  const businessStatus={pass:'通过',fail:'失败',skip:'未覆盖'};
  function businessSummary(checks){
    return checks.length?Object.entries(businessStatus).map(([k,v])=>v+' '+checks.filter(c=>c.status===k).length).join(' · '):
      '所选范围内没有可验收的业务控件';
  }
  function describeBusiness(host,checks,expand=false){
    if(!checks)return;
    const box=document.createElement('details'),title=document.createElement('summary');
    box.className='cd-business';box.open=expand||checks.some(c=>c.status==='fail');
    title.textContent='业务验收　'+businessSummary(checks);box.append(title);
    const note=document.createElement('small');
    note.textContent='仅用虚构记录和临时 SQLite。读写检查覆盖表格数据层，外部接口、后台流程和真实权限需另行验证。';
    box.append(note);
    const order={fail:0,skip:1,pass:2};
    const sorted=[...checks].sort((a,b)=>order[a.status]-order[b.status]);
    for(const page of new Set(sorted.map(r=>r.page))){
      const rows=sorted.filter(r=>r.page===page),heading=document.createElement('h4');
      heading.textContent=rows[0].pageName||page;box.append(heading);
      for(const r of rows){
        const line=document.createElement('p'),badge=document.createElement('b');
        badge.dataset.status=r.status;badge.textContent=businessStatus[r.status];
        const label=document.createElement('strong'),detail=document.createElement('span');
        label.textContent=[...new Set([r.label||r.id,businessKinds[r.kind]])].join(' · ');
        detail.textContent=r.detail||'';
        line.append(badge,label,detail);box.append(line);
      }
    }
    host.append(box);
  }

  // Exercise selection ambiguity and both branches, including exact numeric boundaries.
  function exerciseJump(ctrl,source,dest,columns,target){
    const rule=ctrl.jumpWhen,values={number:17,text:'0017',date:'2026-02-07',boolean:'是'};
    const row={id:'trial',[ctrl.sourceField]:values[target.type]};
    const read=(st,r)=>resolveJump(ctrl,st,[r],columns,target,source);
    const reject=(st,r)=>{try{read(st,r);return false;}catch{return true;}};
    const one={selected:new Set(),activeRowId:row.id};
    if(!reject({selected:new Set()},row)||!reject({selected:new Set(['trial','other'])},row))return false;
    let cases=[[row,true]];
    if(rule){
      const col=checkJumpRule(rule,columns,ctrl.sourceField);
      const n=Number(rule.value);
      const alt=col.type==='number'?n+1:col.type==='date'?(rule.value==='2026-03-01'?'2026-03-02':'2026-03-01'):
        col.type==='boolean'?(rule.value==='是'?'否':'是'):rule.value+'x';
      const compare={eq:[[rule.value,true],[alt,false]],ne:[[rule.value,false],[alt,true]],
        empty:[['',true],[values[col.type],false]],filled:[['',false],[values[col.type],true]],
        gt:[[n-1,false],[n,false],[n+1,true]],gte:[[n-1,false],[n,true],[n+1,true]],
        lt:[[n-1,true],[n,false],[n+1,false]],lte:[[n-1,true],[n,true],[n+1,false]]};
      cases=compare[rule.op].map(([v,ok])=>[{...row,[rule.field]:v},ok]);
    }
    return cases.every(([record,ok])=>{
      if(!ok)return reject(one,record);
      const visit=read(one,record),expected=target.type==='number'?String(Number(record[ctrl.sourceField])):String(record[ctrl.sourceField]);
      const filters=v=>visitFilters(dest,{filters:{}},ctrl.action.slice(5),v);
      return visit.value===expected&&read({selected:new Set([record.id])},record).value===expected&&
        filters(visit)[target.key]===expected&&!Object.hasOwn(filters(null),target.key);
    });
  }

  function exerciseWire(page,table,{bar,ctrl,kind,field},value){
    const states=new Map(getTableBlocks(page).map(t=>[t.id,{selected:new Set(),searches:{},filters:{},kw:''}]));
    const get=id=>states.get(id),st=get(table.id);
    const push=v=>{
      if(kind==='filter'){
        updateWireFilter(page,ctrl,field,v,get);
        return visitFilters(table,st,page.id,null)[field]||'';
      }
      updateWireSearch(page,bar,ctrl,v,get,(schema,c,t)=>mappedField(schema,c,t,{}));
      const match=st.searches[bar.id+'::'+ctrl.id];
      return match?.field===field?match.value:!field?st.kw:'';
    };
    return push(value)===value&&push('')==='';
  }

  function checkStatistic({metric,rank,index},rows,batch){
    if(metric){
      if(metric==='count')return cardValue(metric,[],batch)===rows.length;
      const [,mode,key]=/^(total|mean|min|max)_(.+)$/.exec(metric);
      const values=rows.map(r=>r[key]).filter(v=>v!=null&&v!==''&&Number.isFinite(Number(v))).map(Number);
      const sum=values.reduce((v,n)=>v+n,0);
      const value=mode==='min'||mode==='max'?Math[mode](...values):mode==='mean'?sum/values.length:sum;
      const expected=values.length?value.toLocaleString('zh-CN',{maximumFractionDigits:2}):'—';
      return cardValue(metric,[],batch)===expected;
    }
    const entries=batch.rankings[index]?.entries,groups=new Map();
    for(const row of rows){
      const k=row[rank.groupBy],values=groups.get(k)||[];
      values.push(row[rank.metricField]);groups.set(k,values);
    }
    if(entries?.length!==groups.size)return false;
    return entries.every(([k,v],i)=>{
      const values=groups.get(k);
      if(!values||i&&entries[i-1][1]<v)return false;
      groups.delete(k);
      const expected=rank.agg==='count'?values.length:values.reduce((a,b)=>a+b,0)/(rank.agg==='avg'?values.length:1);
      return Math.abs(v-expected)<1e-6;
    });
  }

  async function businessAcceptance(canvas,groups,getPage,active){
    const checks=[],memo=new Map(),allowed=new Map(groups.map(g=>[g.id,g]));
    const selected=canvas.selection||[],within=b=>!selected.length||selected.includes(b.id);
    const schemaFields=ds=>ds.columns.map(({key,type,required})=>({key,type,required:!!required}));
    for(const {page:id} of [canvas,...canvas.extraPages||[]]){
      if(!allowed.has(id))allowed.set(id,{id,page:getPage(id)});
    }
    function source(group,t){
      const key=t?.config.dataSourceId;
      if(!key)return null;
      // A connector snapshot contributes field types only. Never contact the provider or test its writes.
      const ds=DATA_SOURCES[key];
      if(key.startsWith('ds_conn_')&&ds?.dataset&&ds.kind==='connector')
        return {snapshot:true,columns:ds.columns,writable:false};
      return group.site?.sample?.id===key?{columns:group.site.sample.columns,model:true,writable:true}:
        (key==='ds_projects'||sourceKinds.get(key)==='model')?DATA_SOURCES[key]:null;
    }
    // A mapped append can be tested only when both tables are within the selected scope.
    const models=new Map();
    for(const group of allowed.values())if(group.page){
      for(const t of getTableBlocks(group.page).filter(t=>within(t)&&t.visible!==false)){
        const ds=source(group,t);
        if(ds?.model)models.set(t.config.dataSourceId,ds);
      }
    }
    for(const group of groups){
      if(!active())throw Error('任务已停止');
      const {page,id}=group,blocks=page.blocks.filter(b=>b.visible!==false&&within(b));
      const tables=getTableBlocks(page).filter(t=>blocks.includes(t));
      const actions=new Map(tables.map(t=>[t,[]]));
      const record=(b,kind,status,detail,label=b.title)=>checks.push({page:id,pageName:page.name,id:b.id,kind,status,label,detail});
      const missing=(b,kind,label)=>record(b,kind,selected.length?'skip':'fail',
        selected.length?'请同时选中关联积木':'请检查表格是否可见、已连接',label);
      for(const bar of blocks.filter(b=>b.type==='toolbar')){
        for(const ctrl of bar.config.controls||[]){
          const link=bindingFor(page,bar.id,ctrl.id),tb=wireTable(ctrl,page);
          const action=ctrl.action||'';
          const jump=(status,detail)=>record(bar,'jump',status,detail,ctrl.label);
          const steps=Array.isArray(link?.steps)?link.steps:[],insert=steps.find(s=>s.action==='insertModel');
          if(insert&&steps.every(s=>['insertModel','requireRow','confirm','notify'].includes(s.action))){
            const target=models.get(insert.model),sourceDs=source(group,tb);
            if(!actions.has(tb)||ctrl.unbound)missing(bar,'action',ctrl.label);
            else if(!target?.writable||!sourceDs||tb.config.scopeField||actions.get(tb).length>=8)
              record(bar,'action','skip','请同时选中来源表和可写的目标模型表，单表最多 8 项',ctrl.label);
            else if(target.revision!==insert.revision)record(bar,'action','fail','目标模型版本已变化，请重新核对映射',ctrl.label);
            else try{
              validateWireSteps(steps);
              const mapping=wireValues(insert.mapping,Object.fromEntries(sourceDs.columns.map(c=>[c.key,c.key])));
              actions.get(tb).push({bar,label:ctrl.label,spec:{fields:schemaFields(target),mapping}});
            }catch{record(bar,'action','fail','请核对动作和来源字段',ctrl.label);}
          }else if(insert||steps.some(s=>/^(write:|flow:)/.test(s.action))||/^(write:|flow:)/.test(action)){
            record(bar,'action','skip','未调用真实写入动作或流程',ctrl.label);
          }
          if(['search','select'].includes(ctrl.kind)&&!ctrl.fieldPicker&&!tables.some(t=>controlsTable(ctrl,t.id))){
            missing(bar,ctrl.kind==='select'?'filter':'search',ctrl.label);
          }
          if(!action.startsWith('page:')||link?.steps)continue;
          const to=action.slice(5),dest=allowed.get(to);
          if(!dest){jump('skip','请同时选择目标页');continue;}
          if(!dest.page||id===to||ctrl.unbound){jump('fail','目标页面不可用');continue;}
          if(!ctrl.sourceField){
            if(ctrl.jumpWhen)jump('fail','有跳转条件，缺少来源字段');
            else jump('skip','普通导航未执行，未设置带值跳转');
            continue;
          }
          const grid=getTableBlocks(dest.page).find(t=>t.id===ctrl.jumpTable&&t.visible!==false);
          if(!grid||!tables.includes(tb)){missing(bar,'jump',ctrl.label);continue;}
          const left=source(group,tb),right=source(dest,grid);
          if(!left||!right||grid.config.scopeField){jump('skip','外部表、受限表或字段未加载');continue;}
          const fields=left.columns.filter(c=>!tb.config.hidden?.includes(c.key));
          const target=right.columns.find(c=>c.key===ctrl.targetField&&!grid.config.hidden?.includes(c.key));
          try{
            if(!target||!fields.some(c=>c.key===ctrl.sourceField&&c.type===target.type)||
                !exerciseJump(ctrl,id,grid,fields,target))throw Error();
            jump('pass',(ctrl.jumpWhen?'检查条件两侧、':'')+'单选带值、空选与多选拦截、清空');
          }catch{jump('fail','请核对关联列、类型、跳转条件和目标过滤');}
        }
      }
      const stats=blocks.filter(b=>['kpi-group','chart-deck'].includes(b.type));
      const targets=(b,t)=>b.config.targetTableId?b.config.targetTableId===t.id:getTableById('',page)===t;
      for(const b of stats)if(!tables.some(t=>targets(b,t)))missing(b,b.type==='kpi-group'?'metric':'rank');
      for(const table of tables){
        if(!active())throw Error('任务已停止');
        const ds=source(group,table),cfg=table.config,columns=ds?.columns||[];
        const support=columns.length&&!cfg.scopeField;
        const unable=cfg.scopeField?'固定分区需单独验收':'仅支持已加载的项目台账和本地数据模型';
        const queries=[],metrics=[],rankings=[];
        for(const bar of blocks.filter(b=>b.type==='toolbar')){
          for(const ctrl of bar.config.controls||[]){
            if(!controlsTable(ctrl,table.id)||ctrl.fieldPicker||!['search','select'].includes(ctrl.kind))continue;
            const kind=ctrl.kind==='select'?'filter':'search';
            if(!support||kind==='search'&&cfg.searchSource||kind==='filter'&&(choiceList(ctrl).length||!['select','segments'].includes(presetOf(ctrl)))){
              record(bar,kind,'skip',!support?unable:'此输入预设需单独验证',ctrl.label);continue;
            }
            const picker=ctrl.fieldFrom&&mappedControl(page,ctrl.fieldFrom);
            if(ctrl.fieldFrom&&(!picker||!blocks.some(b=>b.config.controls?.includes(picker)))){
              missing(bar,kind,ctrl.label);continue;
            }
            const link=bindingFor(page,bar.id,ctrl.id);
            const field=kind==='filter'?ctrl.fieldKey||columns.find(c=>c.type==='text'&&!c.req)?.key||columns[0].key:
              ctrl.fieldFrom?picker.fieldKey:link?.field||'';
            if((!field&&(ctrl.fieldFrom||kind==='filter'))||field&&!columns.some(c=>c.key===field)||
              link&&ctrl.targetTableId!=='all'&&link.toBlockId!==table.id){
              record(bar,kind,'fail','请重新选择连线的目标表格和字段',ctrl.label);continue;
            }
            if(queries.length>=32){record(bar,kind,'skip','单表最多检查 32 个条件',ctrl.label);continue;}
            const annual=ctrl.switchMode==='year';
            if(annual&&!columns.some(c=>c.key===field&&c.type==='date')){
              record(bar,kind,'fail','年度切换需要日期字段',ctrl.label);continue;
            }
            queries.push({bar,ctrl,kind,field,annual});
          }
        }
        for(const band of blocks.filter(b=>b.type==='ui-interval'&&b.config.targetTableId===table.id)){
          const spec=extensionBlocks.get(band.type)?.choiceSet?.(band.config.direction,presetFields(table),band.id);
          if(!support)record(band,'filter','skip',unable);
          else if(!spec?.bounds)record(band,'filter','fail','请核对数值列、可见性和组件库');
          else queries.push({kind:'filter',bar:band,ctrl:band,range:true,field:spec.keys[0]});
        }
        for(const b of stats.filter(b=>targets(b,table))){
          const kind=b.type==='kpi-group'?'metric':'rank';
          if(!support){record(b,kind,'skip',unable);continue;}
          if(kind==='rank'){
            const rank=filteredRanking(b.config,ds);
            if(chartKind(b.config.chartType)!=='ranked-bar'||b.config.summaryScope!=='filtered'||rankings.length>=8)
              record(b,kind,'skip','仅检查按全部筛选结果排名的前 8 张图');
            else if(!rank)record(b,kind,'fail','请检查分组和数值字段');
            else metrics.push({b,kind,rank,index:rankings.push(rank)-1});
          }else for(const {metric,label} of b.config.cards||[]){
            const key=/^(total|mean|min|max)_(.+)$/.exec(metric)?.[2];
            if(metric!=='count'&&!key)record(b,kind,'skip','支持计数、合计、平均值及最小和最大值',label);
            else if(key&&!columns.some(c=>c.key===key&&c.type==='number'))record(b,kind,'fail','请重新选择数值字段',label);
            else metrics.push({b,kind,metric,label});
          }
        }
        if(!support){record(table,'write','skip',unable);continue;}
        const spec={kind:ds.model||ds.snapshot?'model':'projects',write:!!ds.writable,rankings,
          probes:queries.map(({kind,field,annual,range})=>({kind:range?'range':annual?'year':kind,field}))};
        if(spec.kind==='model')spec.fields=schemaFields(ds);
        const writes=actions.get(table);
        if(writes.length)spec.mappings=writes.map(w=>w.spec);
        const cache=JSON.stringify(spec);
        if(!memo.has(cache)&&memo.size<8){
          try{memo.set(cache,await projectRequest('agent/acceptance',spec));}catch{memo.set(cache,null);}
        }
        if(!active())throw Error('任务已停止');
        const result=memo.get(cache);
        if(!result){
          const reason=memo.has(cache)?'本机验收未完成，请检查字段结构并重试':'已达本轮 8 组上限，请缩小范围';
          record(table,'write','skip',reason);
          for(const w of writes)record(w.bar,'action','skip',reason,w.label);
          for(const q of queries)record(q.bar,q.kind,'skip',reason,q.ctrl.label);
          for(const m of metrics)record(m.b,m.kind,'skip',reason,m.label);
          continue;
        }
        writes.forEach(({bar,label},i)=>{
          const ok=result.mappings[i]==='passed';
          record(bar,'action',ok?'pass':'fail',ok?'临时模型按映射写入并读回 6 条':'请核对字段映射、类型和必填项',label);
        });
        const {rows,page:batch,empty,cleared,results,write}=result;
        const base=rows.length===6&&batch.ids.length===2&&batch.total===6&&empty.total===0&&cleared.total===6;
        const trials=[[rows,batch],[[],empty],[rows,cleared]];
        queries.forEach((query,i)=>{
          const {kind,field,bar,ctrl}=query,{value,batch:hit}=results[i];
          if(query.range){
            const bounds=results[i].bounds;
            const expected=bounds?rows.filter(r=>r[field]>=bounds.minValue&&r[field]<=bounds.maxValue):[];
            const ok=base&&expected.length===4&&hit?.total===4&&expected.every(r=>hit.ids.includes(r.id));
            if(ok)trials.push([expected,hit]);
            record(bar,'filter',ok?'pass':'fail',ok?'含上下限的区间命中 4 / 6，已核对清空还原':'请检查区间边界与目标列');
            return;
          }
          if(query.annual){
            const current=yearChoice(table,{},page,ds),all=yearChoice(table,{yearAll:true},page,ds);
            const expected=rows.filter(r=>String(r[field]).slice(0,4)===String(current?.year));
            const restored=results[i].restored;
            const ok=base&&current?.field===field&&!current.all&&all?.all&&expected.length===4&&
              hit?.total===4&&expected.every(r=>hit.ids.includes(r.id))&&restored?.total===6&&
              rows.every(r=>restored.ids.includes(r.id))&&[hit,restored].every(b=>b.period?.yr===4&&b.period?.n===6);
            if(ok)trials.push([expected,hit],[rows,restored]);
            record(bar,kind,ok?'pass':'fail',ok?'本年度 4 → 全部 6，已核对按钮计数':'请检查年度字段和切换计数',ctrl.label);
            return;
          }
          const expected=rows.filter(r=>kind==='filter'?String(r[field])===value:
            (field?[field]:columns.map(c=>c.key)).some(k=>String(r[k]).toLowerCase().includes(value?.toLowerCase())));
          const ok=base&&expected.length>0&&expected.length<rows.length&&hit?.total===expected.length&&
            expected.every(r=>hit.ids.includes(r.id))&&exerciseWire(page,table,query,value);
          if(ok)trials.push([expected,hit]);
          record(bar,kind,ok?'pass':'fail',ok?'全部 6 → 命中 '+expected.length+' → 无匹配 0 → 清空 6':'请核对目标字段、命中记录及清空行为',ctrl.label);
        });
        for(const m of metrics){
          const ok=base&&trials.every(([list,slice])=>checkStatistic(m,list,slice));
          const value=m.metric?'全部记录 '+cardValue(m.metric,[],batch):'共 '+(batch.rankings[m.index]?.entries.length||0)+' 组';
          record(m.b,m.kind,ok?'pass':'fail',ok?value+' · 已验证空结果、还原'+(trials.length>3?'和 '+(trials.length-3)+' 组筛选':''):'汇总结果不一致，请检查统计字段及范围',m.label);
        }
        if(ds.snapshot)continue;
        const steps={insert:'插入',read:'读回',update:'修改',conflict:'旧版本拦截',validation:'无效输入拦截',delete:'删除与还原'};
        record(table,'write',write==='passed'?'pass':write==='skipped'?'skip':'fail',write==='passed'?
          '新增、读回、修改、冲突与无效值拦截、删除还原':write==='skipped'?'表格只读':steps[write]+'未通过');
      }
    }
    return checks;
  }

  function preservesBusiness(before=[],after=[]){
    const passed=after.filter(r=>r.status==='pass');
    for(const r of before.filter(r=>r.status==='pass')){
      const i=passed.findIndex(s=>s.page===r.page&&s.id===r.id&&s.kind===r.kind&&s.label===r.label);
      if(i<0)return false;
      passed.splice(i,1);
    }
    return after.filter(r=>r.status==='fail').length<=before.filter(r=>r.status==='fail').length;
  }
