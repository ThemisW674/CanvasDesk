  // Record only a FinGrid query after a deliberate canvas interaction. No key or row logging.
  const teachApi='flows/demonstrations';
  function readDemoQuery(tb){
    const st=getTableState(tb.id),q=ledgerFilter(tb,st),args=[],params={};
    function add(field,op,value){
      args.push({field,op});params['条件'+args.length]=String(value);
    }
    if(q.kw?.trim())add('','contains',q.kw);
    for(const term of q.searches){
      const field=term.field||'';
      if(term.values?.length)add(field,'oneOf',JSON.stringify(term.values));
      else if(term.from&&term.to)add(field,'between',term.from+'/'+term.to);
      else if(term.minValue!=null)add(field,'minimum',term.minValue);
      else if(term.value?.trim())add(field,'contains',term.value);
    }
    for(const [key,value] of Object.entries(q.filters||{}))if(value!==''&&value!=null)add(key,'equal',value);
    if(q.period&&!q.period.all)add(q.period.field,'year',q.period.year);
    return {selection:{args,sort:q.sort?{key:q.sort.key,dir:q.sort.dir}:null},params,widths:{...tb.config.widths}};
  }

  function watchDemonstration(){
    const page=curPageId,abort=new AbortController();
    const tables=()=>getTableBlocks().filter(t=>t.visible!==false&&DATA_SOURCES[t.config.dataSourceId]);
    const start=new Map(tables().map(t=>[t.id,readDemoQuery(t)]));
    let target=null,problem='',resize=false,timer;
    function observe(){
      if(page!==curPageId){problem='请在同一页面完成一次表格示教。';return;}
      for(const tb of tables()){
        const initial=start.get(tb.id);
        if(!initial)continue;
        const now=readDemoQuery(tb);
        if(JSON.stringify(initial)===JSON.stringify(now))continue;
        if(target&&target.id!==tb.id){problem='本次影响多张表，请一次只演示一张表。';return;}
        target={id:tb.id,source:tb.config.dataSourceId,now};
        const feedback=$('#teachObserved');
        if(feedback)feedback.textContent=tb.title||'已识别表格';
      }
    }
    const listen=(name,fn)=>document.addEventListener(name,fn,{capture:true,signal:abort.signal});
    listen('pointerdown',e=>{resize=!!e.target.closest?.('#canvasGrid .fg-resize');});
    for(const name of ['input','change','click','pointerup'])listen(name,e=>{
      if(name==='pointerup'?!resize:!e.target.closest?.('#canvasGrid'))return;
      if($('#recordTray')?.dataset.paused==='yes'||document.hidden){
        problem='暂停期间有画布操作，请重新示教。';return;
      }
      if(document.querySelector('#canvasGrid [data-record-private],#canvasGrid input[type="password"]')){
        problem='此页含敏感控件，已停止示教。';return;
      }
      clearTimeout(timer);timer=setTimeout(observe,0);
    });
    return async()=>{
      abort.abort();clearTimeout(timer);
      if(problem)throw Error(problem);
      const tb=tables().find(t=>t.id===target?.id);
      if(!tb||page!==curPageId||tb.config.dataSourceId!==target.source)throw Error('请在同一页示范一次筛选、排序或拖动列宽。');
      const {now,source}=target,st=getTableState(tb.id);
      if(st.busy)await st.ready;
      if(st.failure||st.busy||page!==curPageId||JSON.stringify(now)!==JSON.stringify(readDemoQuery(tb)))
        throw Error('表格查询未完成或条件已变化，请重新示教。');
      const ds=DATA_SOURCES[source];
      const expected=ds.remote?st.batch?.total:getFilteredRowsForTable(tb).length;
      if(!Number.isInteger(expected))throw Error('请等台账加载完成后再试。');
      const widths=Object.fromEntries(Object.entries(now.widths).filter(([k,v])=>start.get(tb.id).widths[k]!==v));
      const spec={page,table:tb.id,source,expected,widths,selection:now.selection};
      if(!now.selection.args.length&&!now.selection.sort&&!Object.keys(widths).length)throw Error('没有保留任何查询条件或列宽变化。');
      return {spec,params:now.params};
    };
  }

  function continueTeaching(steps,params){
    if($('#recordTray'))return;
    desk.close();
    const tray=document.createElement('div');tray.id='recordTray';
    const label=document.createElement('span');label.textContent='已记 '+steps.length+' 步 · 可先切换页面';
    const button=act('记录下一步',()=>{tray.remove();teachOnly(steps,params);});
    button.id='teachNext';tray.append(label,button,act('返回',()=>{tray.remove();return demoReview({steps},params);}));
    document.body.append(tray);
  }

  function teachOnly(history=[],prior={}){
    if($('#recordTray'))return;
    const finish=watchDemonstration(),tray=document.createElement('div');
    tray.id='recordTray';tray.setAttribute('role','status');
    tray.innerHTML='<i></i><span id="teachObserved">请筛选或排序一张表</span>';
    const cleanup=()=>{window.removeEventListener('pagehide',cancel);tray.remove();};
    const cancel=()=>{cleanup();finish().catch(()=>{});if(history.length)return demoReview({steps:history},prior);};
    const stop=act('生成示教',async()=>{
      cleanup();
      try{
        const {spec,params}=await finish();
        const offset=history.reduce((n,s)=>n+s.selection.args.length,0);
        const inputs=Object.fromEntries(Object.values(params).map((value,i)=>['条件'+(offset+i+1),value]));
        await demoReview({steps:[...history,spec]},{...prior,...inputs});
      }catch(error){
        if(history.length)await demoReview({steps:history},prior);
        throw error;
      }
    });
    stop.id='teachFinish';tray.append(stop,act('取消',cancel));document.body.append(tray);
    window.addEventListener('pagehide',cancel,{once:true});
  }

  async function demoLibrary(){
    const {items}=await projectRequest(teachApi);
    panel('我的示教','按当前项目的最新数据重新验证。','<div class="cd-list" id="teachCases"></div>');
    const box=$('#teachCases');
    for(const item of items){
      infoRow(box,item.name,item.steps?item.steps.map(s=>publishedPages[s.page]?.name||'页面已移除').join(' → '):
        (publishedPages[item.page]?.name||'页面已移除')+' · 预期 '+item.expected+' 条',
        act('查看与验收',()=>demoReview(item)),act('删除',async()=>{
          if(!confirm('删除这个示教案例？已另存的流程不受影响。'))return;
          await projectRequest(teachApi,{mode:'delete',confirmed:true,id:item.id});
          await demoLibrary();
        }));
    }
    if(!items.length)box.textContent='还没有案例。演示一次筛选或排序后，点「保存示教」即可复用。';
    $('#wsFootTools').append(act('数据血缘',()=>demoLineage(demoLibrary),'btn xs'),act('开始示教',()=>{desk.close();teachOnly();},'btn primary xs'));
  }

  async function demoLineage(back){
    const {items}=await projectRequest(teachApi,{mode:'lineage'});
    panel('数据血缘','只读已保存页面。同一数据源使用相同的字段和指标定义。',
      '<div class="cd-list" id="demoLineage"></div>');
    const box=$('#demoLineage');
    if(!items.length)box.textContent='还没有已绑定的可访问表格。';
    for(const ds of items){
      const group=document.createElement('section');group.className='cd-node';
      const title=document.createElement('b');title.textContent=ds.name+' · '+ds.uses.length+' 处引用';
      const detail=document.createElement('details'),summary=document.createElement('summary');
      summary.textContent='指标口径 · '+ds.metrics.length+' 项';
      detail.append(summary);
      const metrics=document.createElement('div');metrics.className='metric-grid';
      for(const m of ds.metrics){
        const item=document.createElement('div'),name=document.createElement('b'),key=document.createElement('small');
        name.textContent=m.label;key.textContent=m.field?m.field+' · '+m.aggregate:'全部匹配记录';item.append(name,key);metrics.append(item);
      }
      detail.append(metrics);
      group.append(title,detail);
      for(const task of ds.flows||[]){
        const kind=({record:'写入',summary:'统计',collect:'采集'})[task.kind];
        infoRow(group,'流程 · '+task.name+' / 第 '+task.step+' 步',kind+' · '+(task.field||'整表'));
      }
      for(const u of ds.uses){
        const names=u.linked.map(b=>b.title+(b.metrics.length?'（'+b.metrics.map(k=>ds.metrics.find(m=>m.id===k)?.label||'自定义').join('、')+'）':''));
        infoRow(group,ds.name+' → '+u.name+' / '+u.title,names.length?'关联 · '+names.join('、'):'独立表格');
      }
      box.append(group);
    }
    if(back)$('#wsFootTools').append(act('返回',back,'btn xs'));
  }

  async function demoReview(spec,params={}){
    const draft=await projectRequest(teachApi,{mode:'draft',case:spec});
    const {flow,guide,paths}=draft;
    const steps=draft.case.steps||[draft.case];
    panel('操作示教',flow.name,
      '<nav class="ws-tabs" id="teachTabs" aria-label="示教结果"></nav><div id="teachBody" class="cd-list"></div>');
    const body=$('#teachBody'),foot=$('#wsFootTools');

    const save=act('保存示教',async()=>{
      if(!confirm('保存指南、流程草稿和验收条件？不包含示教时的输入值、业务记录或画面。'))return;
      save.disabled=true;
      try{await projectRequest(teachApi,{mode:'save',case:draft.case,confirmed:true});
        save.hidden=true;toast('已保存到「我的示教」');}
      finally{save.disabled=false;}
    },'btn primary xs');
    save.hidden=!!spec.id;
    foot.append(act('我的示教',demoLibrary),save);
    function render(view){
      const nav=$('#teachTabs');nav.replaceChildren();body.replaceChildren();
      dataTabs(nav,[['guide','操作指南'],['flow','自动化流程'],['check','业务验收']],view,render);
      $('#wsError').textContent='';
      if(view==='guide'){
        let section;
        guide.forEach((line,i)=>{
          const head=!i||/^步骤\d+ · /.test(line);
          if(head){
            section=document.createElement('div');section.className='teach-step';body.append(section);
          }
          const text=document.createElement(head?'b':'span');text.textContent=line;section.append(text);
        });
        const detail=document.createElement('details'),summary=document.createElement('summary');
        summary.textContent='数据血缘与指标 · '+steps.length+' 步';detail.append(summary);body.append(detail);
        const choices=structuredClone(steps);
        for(const [i,path] of paths.entries()){
          const section=document.createElement('section');section.className='cd-node';
          const row=choices[i],mode=document.createElement('select'),limit=document.createElement('input');
          infoRow(section,(i+1)+'　'+path.page+' / '+path.table,path.source+' → '+(path.filters.join('、')||'全部记录'));
          mode.innerHTML=options(path.metrics.map(m=>[m.id,m.label]),row.metric||'count');
          mode.setAttribute('aria-label','第 '+(i+1)+' 步指标');mode.disabled=!!spec.id;
          limit.type='number';limit.step='any';limit.placeholder='通过下限（可选）';limit.value=row.minimum??'';
          limit.setAttribute('aria-label','第 '+(i+1)+' 步指标下限');limit.disabled=!!spec.id;
          limit.hidden=mode.value==='count';
          mode.onchange=()=>{limit.hidden=mode.value==='count';limit.value='';delete row.minimum;row.metric=mode.value;};
          limit.oninput=()=>{if(limit.value==='')delete row.minimum;else row.minimum=limit.valueAsNumber;};
          const fields=document.createElement('div');fields.className='teach-choices';
          fields.append(mode,limit);section.append(fields);detail.append(section);
        }
        if(!spec.id)detail.append(act('更新指标与验收',()=>demoReview({steps:choices},params),'btn small'));
        detail.append(act('查看项目血缘',()=>demoLineage(()=>demoReview(spec,params)),'btn small'));
        const actions=document.createElement('div');actions.className='ws-line';body.append(actions);
        if(steps.length<6&&!spec.id){
          const add=act('继续示教',()=>continueTeaching(steps,params),'btn small primary');
          add.id='teachAppend';actions.append(add);
        }
        if(steps.length>1&&!spec.id)actions.append(act('撤销末步',()=>{
          const kept=steps.slice(0,-1),count=kept.reduce((n,s)=>n+s.selection.args.length,0);
          return demoReview({steps:kept},Object.fromEntries(Object.entries(params).slice(0,count)));
        },'btn small'));
        const example=document.createElement('input');example.type='checkbox';example.id='teachExample';
        const keys=Object.keys(flow.defaults);
        if(keys.length&&keys.every(key=>params[key])){
          const line=document.createElement('label');line.className='ws-inline';
          line.append(example,'下载时附上本次输入值');actions.append(line);
        }
        actions.append(act('下载指南',()=>{
          const plain=s=>String(s).replace(/[\r\n]/g,' ').replace(/[\\`*_[\]<>!#|]/g,'\\$&');
          const lines=guide.map((line,i)=>(i+1)+'. '+plain(line));
          if(example.checked)lines.push('',...keys.map(key=>'- '+key+' = '+plain(params[key])));
          const text=['# '+plain(flow.name),'',...lines].join('\n');
          const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));
          a.download='CanvasDesk-guide.md';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
        },'btn small'));
      }else if(view==='flow'){
        steps.forEach((s,i)=>{
          const path=paths[i],metric=path.metrics.find(m=>m.id===s.metric);
          infoRow(body,(i+1)+'　'+path.page+' / '+path.table,'匹配行数 = '+s.expected+
            (s.selection.sort?' · 排序 '+s.selection.sort.key:'')+(metric?' · '+metric.label:'')+(s.minimum==null?'':' ≥ '+s.minimum));
        });
        infoRow(body,'记录结果','手动触发。列宽只用于指南。');
        body.append(act('在编排中打开',async()=>{
          const data=await projectRequest('flows');
          await flowDesign(flow,data);
        },'btn primary xs'));
      }else{
        const form=document.createElement('div');form.className='ws-form-grid';
        Object.keys(flow.defaults).forEach((key,i)=>{
          const label=document.createElement('label'),el=document.createElement('input');
          label.textContent=draft.prompts[key]||guide[i+1];el.value=params[key]??'';el.autocomplete='off';el.name='teachParam'+i;
          el.oninput=()=>{params[key]=el.value;draw();};label.append(el);form.append(label);
        });
        if(form.childElementCount)body.append(form);
        const out=document.createElement('div');out.id='teachResult';
        const summary=document.createElement('output'),track=document.createElement('div'),detail=document.createElement('div');
        track.className='teach-track';detail.id='teachDetail';
        const run=act('执行验收',async()=>{
          const check=JSON.stringify(params);run.disabled=true;draw(null,'核对中…');
          try{
            const result=await projectRequest(teachApi,{mode:'verify',case:draft.case,params});
            if(check===JSON.stringify(params))draw(result.results||[result]);
          }catch(e){draw(null,'验收中断');throw e;}finally{run.disabled=false;}
        },'btn xs');
        run.title='只读核对项目数据，输入值仅用于本次查询';
        function draw(rows,prompt='待验收'){
          const count=rows?.filter(r=>r.passed).length;
          summary.textContent=rows?(count===steps.length?'通过':'未通过')+' · '+count+'/'+steps.length:prompt;
          track.replaceChildren();detail.hidden=true;detail.textContent='';
          steps.forEach((step,i)=>{
            const r=rows?.[i],status=!r?'待验收':r.passed?'通过':'未通过';
            const button=document.createElement('button');
            button.type='button';button.disabled=!r;
            button.dataset.state=!r?'pending':r.passed?'pass':'fail';
            button.textContent=(i+1)+(!r?'':r.passed?' ✓':' ×');
            button.setAttribute('aria-expanded','false');button.setAttribute('aria-controls',detail.id);
            button.title='第 '+(i+1)+' 步 · '+status+(r?' · 查看详情':'');
            button.setAttribute('aria-label',button.title);
            button.onclick=()=>{
              const show=button.getAttribute('aria-expanded')==='false';
              for(const item of track.children)item.setAttribute('aria-expanded',String(show&&item===button));
              detail.hidden=!show;
              detail.textContent=show?'第 '+(i+1)+' 步 · 预期 '+r.expected+' 条，实际 '+r.actual+' 条'+
                (r.value==null?'':' · '+paths[i].metrics.find(m=>m.id===step.metric).label+' '+r.value)+
                (step.minimum==null?'':'（下限 '+step.minimum+'）'):'';
            };
            track.append(button);
          });
        }
        draw();out.append(summary,run,track,detail);body.append(out);
      }
    }
    render('guide');
  }
