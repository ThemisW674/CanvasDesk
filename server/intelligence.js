  // Only loaded by the editor. Reuse the reviewed page proposal, node editor and admin templates.
  let reviewProjectBundle;
  const insight=(action,body)=>backendRequest('intelligence/'+action,body);
  const insightTypes={page:'页面',model:'模型',flow:'流程',view:'关联视图',api:'接口',code:'代码',source:'数据源',external:'引用'};
  function caseList(host,test){
    const ok=test.cases.filter(c=>c.ok).length;
    const result=document.createElement('details');result.className='cd-diff';result.open=ok!==test.cases.length;
    result.innerHTML=`<summary>隔离验收　${ok} / ${test.cases.length} 通过 · ${test.rows.length} 条虚构记录</summary>
      <ul>${test.cases.map(c=>'<li>'+esc(c.name)+(c.ok?' · 通过':' · 需核对')+
        (c.actual!=null?'（'+c.actual+' / '+c.expected+'）':'')+'</li>').join('')}</ul><section></section>`;
    host.append(result);
    fieldGrid(result.querySelector('section'),'虚构样本',test.rows,test.fields.map(f=>({key:f.key,title:f.label,locked:true,width:125})),
      {minimum:Math.max(345,test.fields.length*125)});
    return ok===test.cases.length;
  }
  function suggestedProvider(){
    const p=aiDefaults().provider;
    return ['cli','api'].includes(p)?p:'local';
  }
  const planChannels=[['local','本机示例 · 不调用模型'],['cli','本机 Codex CLI'],['api','已配置的模型 API']];
  async function intelligencePanel(focus){
    const [graph,library]=await Promise.all([insight('map'),bundleLibrary()]);
    const priority=['model','flow','page','view','api','code','source','external'];
    const order=graph.nodes.map(n=>n.id);
    const nodes=graph.nodes.sort((a,b)=>priority.indexOf(a.kind)-priority.indexOf(b.kind));
    const map=new Map(nodes.map((n,i)=>[n.id,n]));
    const lookup=id=>map.get(id)?.title||'引用已失效';
    const counts=priority.filter(k=>graph.counts[k]).map(k=>graph.counts[k]+' '+insightTypes[k]).join('　');
    panel('项目助手',counts+' · 按已保存配置分析',
      `<div class="ws-line" id="intelBar"></div><div id="intelBundles"></div>
       <label>修改前检查<select id="intelSelect">${options(nodes.map(n=>[n.id,insightTypes[n.kind]+' · '+n.title]),focus||nodes[0]?.id)}</select></label>
       <div id="intelResults" aria-live="polite"></div>`);
    const pick=$('#intelSelect'),bar=$('#intelBar'),body=$('#intelResults');
    bar.append(act('生成前中后台',()=>projectBlueprint(),'btn primary small'),act('刷新',()=>intelligencePanel(pick.value)));
    $('#wsFootTools').append(act('中台设计',()=>backendPanel('links')),act('自动排查 · '+graph.issues.length,()=>backendPanel('issues')));
    bundleRows($('#intelBundles'),library);
    let epoch=0;
    async function show(){
      const ticket=++epoch,focus=pick.value;
      body.textContent='分析依赖…';
      const payload={stamp:graph.stamp,focus,confirmed:true};
      const report=await insight('impact',payload);
      if(ticket!==epoch||!body.isConnected)return;
      body.replaceChildren();
      const impacted=new Set([focus,...report.affected.map(p=>p.id),...report.upstream.map(p=>p.id)]);
      const problems=graph.issues.filter(i=>impacted.has(i.node));
      const actions=document.createElement('div');actions.className='ws-line';
      const status=document.createElement('p');status.textContent='依赖 '+report.upstream.length+' 项 · 影响 '+report.affected.length+' 项 · 异常线索 '+problems.length+' 条';
      actions.append(status);body.append(actions);
      const cases=document.createElement('div');body.append(cases);
      if(map.get(focus)?.kind==='model'){
        actions.append(act('生成样本并验收',async()=>{
          cases.textContent='使用内存数据库测试…';const r=await insight('test',payload);
          cases.replaceChildren();caseList(cases,r);
          cases.firstElementChild.open=true;
        }));
      }
      const choice=document.createElement('select');choice.setAttribute('aria-label','分析通道');
      choice.innerHTML=options(planChannels.slice(1),suggestedProvider());
      const advice=document.createElement('pre');advice.className='cd-code';advice.hidden=true;
      const anonymized=JSON.stringify(report.facts,null,2);
      const consent=document.createElement('details');consent.className='cd-diff';
      consent.innerHTML='<summary>AI 解读依赖与异常 · 仅发送匿名编号、类型、关系和故障码</summary><pre class="cd-code"></pre>';
      consent.querySelector('pre').textContent=anonymized;
      consent.append(choice,act('发送以上摘要',async()=>{
        if(!confirm('仅发送上面列出的匿名摘要给所选模型？不会发送名称、数据行、代码或原始日志。'))return;
        const provider=choice.value;
        const reply=await insight('explain',{...payload,provider,cliModel:aiCLIModel(provider)});
        advice.textContent=reply.advice;advice.hidden=false;
      }),advice);
      body.append(consent);
      const list=document.createElement('section');list.className='cd-list';body.append(list);
      const alias=id=>'N'+(order.indexOf(id)+1);
      status.textContent=alias(focus)+'　'+status.textContent;
      for(const issue of problems.slice(0,10)){
        const title=(issue.run?'历史记录 · ':'当前配置 · ')+lookup(issue.node)+(issue.step?' · 第 '+issue.step+' 步':'');
        infoRow(list,title,(issue.current?'':'旧版记录，请先核对当前配置。')+issue.fix,
          act(issue.run?'查看执行':'检查配置',()=>issue.run?flowPanel(issue.run):issue.reason==='quality'?dataCenter('datasets'):backendPanel('issues')));
      }
      for(const [name,refs] of [['会影响',report.affected],['依赖于',report.upstream]]){
        for(const ref of refs){
          const n=map.get(ref.id);
          infoRow(list,name+'　'+n.title,alias(n.id)+' · '+insightTypes[n.kind]+' · '+(ref.distance===1?'直接':'经 '+lookup(ref.via))+' · '+ref.label,
            act('以此为起点',()=>{pick.value=ref.id;return show()}));
        }
      }
      if(!report.affected.length&&!report.upstream.length)infoRow(list,alias(focus)+' · 暂无已登记的依赖','自定义代码内部的动态调用需要人工核对。');
    }
    pick.onchange=()=>show().catch(e=>{$('#wsError').textContent=e.message;});
    await show();
  }

  async function bundleLibrary(){
    const [{notes},{drafts}]=await Promise.all([insight('notes'),projectRequest('agent/draft-list',{})]);
    return {notes,staged:drafts.filter(d=>d.bundle),patterns:notes.filter(n=>n.stage==='pattern')};
  }
  function patternSummary(pattern){
    const parts=[pattern.columns.length+' 列','按第 '+(pattern.group+1)+' 列分组'];
    if(pattern.metric>=0)parts.push('第 '+(pattern.metric+1)+' 列合计');
    if(pattern.review)parts.push('人工复核');
    return parts.concat(pattern.admin.map(sysText)).join(' · ');
  }
  function bundleRows(host,{notes,staged}){
    const open=notes.filter(n=>n.stage==='flow'||n.stage==='admin');
    if(staged.length||open.length){
      host.innerHTML='<section id="intelDraft"></section>';
      for(const d of staged){
        const stale=d.changed.length||d.siteRevision!==appConfig.revision||Object.keys(d.versions).length!==pageVersions.size||
          Object.entries(d.versions).some(([k,v])=>pageVersions.get(k)!==v)||d.designGuide!==guideKeyForProject();
        const origin=d.origin===curPageId;
        const hint=stale?'页面或菜单已变化，请重新规划。':!origin?'请先打开「'+(publishedPages[d.origin]?.name||d.origin)+'」。':'页面与空表已暂存，继续时重新审核。';
        const go=act('继续审核',()=>reviewProjectBundle(d.bundle.plan,true,d));
        go.disabled=!!stale||!origin;
        infoRow($('#intelDraft'),d.bundle.plan.name+'　1 / 3',hint,go,act('移除',async()=>{
          if(!confirm('只移除此方案的暂存记录？'))return;
          await projectRequest('agent/draft-drop',{id:d.id,confirmed:true});await intelligencePanel();
        }));
      }
      for(const n of open){
        const flow=n.stage==='flow',go=act(flow?'继续流程':'继续管理页',()=>continueProjectBundle(n.id));
        go.disabled=n.stale;
        infoRow(host,n.plan.name+(flow?'　2 / 3':'　3 / 3'),n.stale?'页面、模型或流程已变更。请核对后从相应编辑器继续。':'已保存到项目，仅本人可继续。',go,remove(n));
      }
    }
    function remove(n){return act('移除',async()=>{
      if(!confirm('移除这条记录？已保存的页面、数据和流程会保留。'))return;
      await insight('remove',{id:n.id,stage:n.stage,confirmed:true});await intelligencePanel();
    });}
    const library=document.createElement('details');library.className='cd-diff';
    library.innerHTML='<summary>已完成的方案与开发经验</summary><small>经验只复用原建议的字段类型、必填、分组、统计、复核和模板类型。不会带出名称、字段名、数据、后续手动修改、代码或授权。</small>';
    async function store(data){
      const name=window.prompt('给经验命名（仅本人在当前项目可见，最多 32 字）');
      if(!name?.trim())return;
      await insight('pattern',{...data,name:name.trim(),confirmed:true});
      await intelligencePanel();$('#intelBundles details').open=true;
    }
    for(const n of notes){
      if(n.stage==='done'){
        infoRow(library,n.plan.name,'已完成 · '+n.created.slice(0,10),
          act('提炼经验',()=>store({id:n.id})),remove(n));
      }else if(n.stage==='pattern'){
        infoRow(library,n.name,patternSummary(n.pattern),act('复用',()=>projectBlueprint('','local',n.id)),
          act('导出',()=>{
            const a=document.createElement('a');
            a.href=URL.createObjectURL(new Blob([JSON.stringify(n.pattern,null,2)],{type:'application/json'}));
            a.download='CanvasDesk-pattern.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
          }),remove(n));
      }
    }
    const input=document.createElement('input');input.type='file';input.accept='.json';input.hidden=true;
    input.onchange=async()=>{
      try{
        const f=input.files[0];if(!f)return;
        if(f.size>4096)throw Error('经验文件过大。');
        await store({pattern:JSON.parse(await f.text())});
      }catch(e){$('#wsError').textContent=e instanceof SyntaxError?'请选择 JSON 经验文件。':e.message;}
      finally{input.value='';}
    };
    library.append(input,act('导入脱敏经验',()=>input.click()));
    host.append(library);
  }

  async function projectBlueprint(prompt='',channel=suggestedProvider(),patternId=''){
    const {patterns}=await bundleLibrary();
    const patternOptions=patterns.length?`<label>开发经验<select name="pattern">${options([['','不使用'],...patterns.map(n=>[n.id,n.name])],patternId)}</select></label><small id="patternHint"></small>`:'';
    const selected=()=>patterns.find(n=>n.id===deskForm.elements.pattern?.value)?.pattern;
    const provider=planChannels.some(([v])=>v===channel)?channel:'local';
    panel('生成前中后台','暂存后可从项目助手继续。页面、流程、后台分别确认，不自动运行或发布。',
      `<label>生成方式<select name="provider">${options(planChannels,provider)}</select></label>
       <label>${prompt?'项目需求':'名称或需求'}<textarea name="goal" class="cd-memo" rows="3" maxlength="1200" placeholder="例如，设计交付台账，按客户汇总费用，并在提交后人工复核" required>${esc(prompt)}</textarea></label>
       ${patternOptions}<small id="intelScope"></small><div id="intelDraft"></div>`,'生成草稿',async fd=>{
        const goal=String(fd.get('goal')).trim(),provider=fd.get('provider'),host=$('#intelDraft');
        const pattern=selected();
        if(provider!=='local'&&!confirm('向所选模型发送上方需求、'+(pattern?'所选脱敏结构经验':'通用示例')+'与项目排版规范？不读取已有业务记录。'))return;
        const result=await insight('blueprint',{prompt:goal,provider,pattern,cliModel:aiCLIModel(provider),confirmed:true});
        if(!host.isConnected||pattern!==selected()||goal!==deskForm.elements.goal.value.trim()||provider!==deskForm.elements.provider.value)return;
        const {plan,tests}=result;
        host.replaceChildren();
        infoRow(host,'1　'+plan.name+' · 空表与页面',plan.fields.map(f=>f.label+(f.required?' *':'')).join('　'));
        infoRow(host,'2　手动统计流程','记录数'+(plan.metric?' · '+plan.fields.find(f=>f.key===plan.metric).label+'合计':'')+(plan.review?' → 人工复核':'')+' → 记录结果');
        infoRow(host,'3　管理后台',plan.admin.map(sysText).join('、'));
        const passed=caseList(host,tests);
        const review=act('审核页面与空表',()=>reviewProjectBundle(plan,provider==='local'),'btn primary');
        review.disabled=!passed;
        host.append(review);$('#wsApply').hidden=true;review.scrollIntoView({block:'nearest'});
      });
    const reset=()=>{
      $('#intelDraft').replaceChildren();
      $('#wsApply').hidden=false;
      const pattern=selected();
      if($('#patternHint'))$('#patternHint').textContent=pattern?patternSummary(pattern):'';
      $('#intelScope').textContent=pattern?'本机按经验使用通用列名。模型可以按需求重新命名字段。':deskForm.elements.provider.value==='local'?
        '输入不超过 28 个字的台账名称。使用项目、客户、金额和交付日四列。':'只描述用途和字段，不填账号、网址、业务记录。';
    };
    if(deskForm.elements.pattern)deskForm.elements.pattern.onchange=reset;
    deskForm.elements.provider.onchange=reset;deskForm.elements.goal.oninput=reset;reset();
    $('#wsFootTools').append(act('项目助手',()=>intelligencePanel()));
  }

  function bundleSite(canvas,plan){
    const old=canvas.structure;
    const pages=old.menu.filter(m=>!m.hidden).map(({id,label})=>({id,label}));
    const current=activeSchema();
    const reuse=pages.find(p=>p.id===curPageId)&&!['blocks','links','blockGroups'].some(k=>current[k]?.length)&&!current.systemPage;
    const id=reuse?curPageId:'desk_'+crypto.randomUUID().replaceAll('-','').slice(0,12);
    const target=reuse?pages.find(p=>p.id===id):{id};
    if(!reuse)pages.push(target);
    target.label=plan.name;
    const text=plan.fields.find(f=>f.type==='text');
    target.ledger={source:'main',columns:plan.fields.map(f=>f.key),search:text.key,filter:plan.group,chart:true,
      ...(plan.metric?{total:plan.metric}:{})};
    const site={op:'plan_site',layout:old.layout,home:pages.some(p=>p.id===old.home)?old.home:id,pages,
      models:[{alias:'main',name:plan.name,fields:plan.fields}]};
    return {site,id};
  }

  async function continueProjectBundle(id){
    if(dirty)throw Error('请先保存当前画布。');
    const item=(await insight('notes')).notes.find(n=>n.id===id);
    if(!item||item.stale||!['flow','admin'].includes(item.stage))throw Error('方案已变化，请从项目助手重新核对。');
    const {plan,model}=item;
    const skip=async()=>{
      const next=item.stage==='flow';
      if(!confirm(next?'跳过流程创建，继续核对管理页？':'结束此方案？不会再创建管理页。'))return;
      await insight('skip',{id,stage:item.stage,confirmed:true});
      return next?continueProjectBundle(id):intelligencePanel();
    };
    if(item.stage==='admin'){
      adminTemplates(plan.admin,id);
      $('#wsFootTools').append(act('不再新建，完成方案',skip));
      return;
    }
    const nodes=plan.recipe.map(n=>n.type==='summary'?{...n,source:model}:n);
    const flow={name:plan.name+'统计',schedule:{kind:'manual'},defaults:{},nodes,bundle:id,
      notice:'页面已保存 · 现在核对统计和复核步骤。流程需单独确认，保存后可继续创建管理页。'};
    const data=await projectRequest('flows');
    await flowDesign(flow,data,'',()=>continueProjectBundle(id));
    $('#wsFootTools').append(act('跳过流程，核对管理页',skip));
  }
