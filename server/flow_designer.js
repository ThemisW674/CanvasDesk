  // Editor only. The assistant returns data, the normal project flow endpoints save and run it.
  const requiredAction='core_universal_analytics/check_required';
  function issuancePlan(){
    const fields=[
      ['bond','债券简称','text','债券简称,债券名称,债券全称','',true],
      ['issuer','发行人','text','发行人,发行主体,发行人名称','',true],
      ['amount','发行规模','number','发行规模,实际发行金额','亿元',true],
      ['term','期限','number','债券期限,期限','年',false],
      ['rate','票面利率','number','票面利率,发行利率','%',false],
      ['start','起息日','date','起息日,起息日期','',true],
      ['maturity','到期日','date','到期日,到期日期','',false],
      ['lead','主承销商','text','主承销商,牵头主承销商','',false]
    ].map(([key,label,type,aliases,unit,required])=>({key,label:unit?label+'（'+unit+'）':label,type,aliases:aliases.split(','),unit,required}));
    return {name:'发行要素复核',document:{name:'发行要素台账',fields,check:'',provider:'local'}};
  }
  async function planFlow(prompt='',provider='',initial='',existing=null){
    const [caps,{models},data,datasets]=await Promise.all([projectRequest('agent/channels',{}),projectRequest('models'),projectRequest('flows'),datasetInfo()]);
    const choices=datasets.filter(s=>s.ready&&!data.flows.some(f=>f.id!==existing?.id&&collectionOf(f)?.source===s.source));
    const preferred=aiDefaults().provider;
    const channel=provider||(caps[preferred]?preferred:caps.cli||!caps.api?'cli':'api');
    panel('AI 编排流程','描述要完成的工作。生成后先核对步骤和字段，确认前不会建表、写入数据或执行动作。',
      `<div class="ws-form-grid">
        <label>流程类型<select name="kind"><option value="document">Word 提取、复核与入库</option><option value="services">组合已启用的积木动作</option><option value="collection">数据采集与校验</option></select></label>
        <label>生成方式<select name="provider">${options([['cli','本机 Codex CLI'],['api','模型 API']],channel)}</select></label>
      </div>
      <div id="planModel"><label>复核后写入<select name="source">${options([['','根据需求新建台账'],...models.map(m=>[m.id,m.name])],'')}</select></label></div>
      <label class="cd-plan-request">需求描述<textarea name="prompt" maxlength="4000" required rows="4" autofocus class="cd-memo" placeholder="例如，从发行结果公告中提取债券简称、发行人、发行规模（亿元）、票面利率和起息日，复核后入库。">${esc(prompt)}</textarea></label>
      <div id="planDataset" hidden><label>只读接口<select name="dataset">${options(choices.map(s=>[s.source,s.name+' · v'+s.version]),collectionOf(existing)?.source)}</select></label><p id="planColumns"></p><div id="planSetup"></div></div>
      <div class="ws-line" id="planTools"></div>
      <p id="planScope"></p>`,'生成流程草稿',async fd=>{
        const model=models.find(m=>m.id===fd.get('source'));
        const kind=fd.get('kind');
        const source=kind==='collection'?choices.find(s=>s.source===fd.get('dataset')):null;
        const intro=$('#planScope');
        const locked=[controls.kind,controls.provider,controls.prompt,sample,controls.dataset];
        if(kind==='document')locked.push(controls.source);
        locked.forEach(c=>c.disabled=true);
        $('#wsApply').textContent='正在编排…';
        try{
          const draft=await projectRequest('agent/flow',{kind,provider:fd.get('provider'),cliModel:aiCLIModel(fd.get('provider')),prompt:fd.get('prompt'),
            source:source?.source||model?.id,binding:source?.binding,revision:model?.revision,confirmed:true});
          if(!intro.isConnected||!desk.open)return;
          if(source){
            const old=collectionOf(existing);
            if(old&&old.source===source.source){
              const rules=draft.nodes[0].rules;
              rules.paging=old.rules.paging;
              if(rules.mode==='merge')rules.sinceParam=old.rules.sinceParam;
            }
            if(existing?.schedule.paused)draft.schedule.paused=true;
            await collectionEditor({...draft,ai:true,id:existing?.id,revision:existing?.revision,recipe:existing?.recipe});
          }else if(kind==='document')reviewDocumentPlan(draft,data);
          else await flowDesign(draft,data);
        }finally{
          if(intro.isConnected){
            locked.forEach(c=>c.disabled=false);
            $('#wsApply').textContent='生成流程草稿';
          }
        }
      });
    const controls=deskForm.elements;
    const sample=act('试用发行样例 · 不调用模型',()=>{
      const draft=issuancePlan();
      const model=models.find(m=>m.id===controls.source.value);
      const base=draft.document.name;
      for(let i=2;models.some(m=>m.name===draft.document.name);i++)draft.document.name=base+' '+i;
      if(model){
        draft.document={...draft.document,source:model.id,name:model.name,revision:model.revision,
          fields:model.fields.map(f=>{
            const item=draft.document.fields.find(p=>p.label===f.label||p.aliases.includes(f.label));
            return {...f,aliases:item?.aliases||[f.label],unit:f.type==='number'&&item?item.unit:''};
          })};
      }
      reviewDocumentPlan(draft,data);
    },'btn small');
    $('#planTools').append(sample);
    $('#planSetup').append(act('配置数据源',()=>sourcePanel()));
    function draw(){
      const doc=controls.kind.value==='document',cli=controls.provider.value==='cli';
      const collect=controls.kind.value==='collection',target=choices.find(s=>s.source===controls.dataset.value);
      const enabled=cli?caps.cli:caps.api;
      $('#planModel').hidden=sample.hidden=!doc;
      $('#planDataset').hidden=!collect;
      $('#planColumns').textContent=target?'将共享的字段  '+target.fields.map(f=>f.label+'（'+f.key+' · '+f.type+'）').join('、'):'暂无可用来源。请配置只读 JSON 或 CSV 接口，已有任务请从任务列表调整。';
      controls.source.disabled=!doc;
      controls.prompt.placeholder=doc?'从发行公告提取简称、发行人、规模（亿元）、票面利率和起息日，复核后入库。':'如需检查差额，请描述实际值、基准值、容差和希望生成的说明。';
      const dest=cli?'本机 CLI · '+(aiCLIModel('cli')||'默认模型')+'（可能联网）':(caps.host||'模型 API');
      $('#planScope').textContent=(enabled?'将需求和'+(doc?'所选台账的列定义':'可用动作的接口说明')+'发往 '+dest+'。不发送行数据或 Word 原件。请先移除敏感内容。':
        (cli?'未检测到 Codex CLI。':'请先设置模型 API。')+(doc?' 也可直接试用本地样例。':''));
      if(collect){
        controls.prompt.placeholder='每天下午五点读取最新记录，编号唯一，数据日必须一致。缺数时每隔十分钟重试两次。';
        if(enabled)$('#planScope').textContent='仅将需求和上面的字段定义发往 '+dest+'。请移除敏感内容。接口地址、凭据和数据不发送。';
      }
      $('#wsApply').disabled=!enabled||collect&&!target;
    }
    controls.kind.onchange=controls.provider.onchange=controls.dataset.onchange=draw;
    if(initial==='collection'||/采集|定时取数|按日取数|增量同步/.test(prompt))controls.kind.value='collection';
    draw();
  }

  async function reviseFlow(spec,data){
    if(collectionOf(spec))return planFlow('','','collection',spec);
    const caps=await projectRequest('agent/channels',{});
    const doc=spec.document;
    const channels=[['cli','本机 CLI'],['api','模型 API']].filter(([k])=>caps[k]);
    const scope=doc?'只调整要素提取后、必填检查前的处理步骤。保留原文、复核和写入目标。':
      '只调整流程开头连续的公式、本地计算动作和已映射的纯计算代码。其余步骤保留原顺序。';
    panel('AI 调整 · '+spec.name,scope,
      `<label>调整需求<textarea required autofocus class="cd-memo" rows="4" maxlength="4000" name="prompt" placeholder="例如，按发行规模计算万元金额，作为复核参考"></textarea></label>
       <label>生成方式<select name="provider">${options(channels,caps[aiDefaults().provider]?aiDefaults().provider:channels[0]?.[0])}</select></label>
       <p>${channels.length?'将需求、字段定义、处理段的公式与映射、可用接口和纯计算积木名称发送给所选模型。请先确认已脱敏。不会发送默认值、业务记录、原文或源码。':'请先在 AI 助手中配置 CLI 或模型 API。'}</p>`,
      '生成修改草稿',async fd=>{
        const request=deskForm.elements.prompt;
        const res=await projectRequest('agent/flow',{kind:'revise',id:spec.id,revision:spec.revision,
          provider:fd.get('provider'),cliModel:aiCLIModel(fd.get('provider')),prompt:fd.get('prompt'),confirmed:true});
        if(!request.isConnected||!desk.open)return;
        if(res.id!==spec.id||res.revision!==spec.revision)throw Error('版本已变化，请重新打开。');
        const previous=doc?doc.processors||[]:spec.nodes.slice(0,res.replaceCount);
        const draft=structuredClone(spec);
        if(doc)draft.document.processors=res.nodes;
        else draft.nodes.splice(0,res.replaceCount,...res.nodes);
        await flowDesign(draft,data);
        const diff=document.createElement('details');diff.className='cd-diff';diff.open=true;
        diff.innerHTML=`<summary>AI 修改草稿 · 原有 ${previous.length} 步，建议 ${res.nodes.length} 步 · 尚未保存</summary>
          <p>${scope} 核对后可继续编辑，取消将丢弃建议。</p>
          <div><section><b>原处理步骤</b>${processorList(previous)}</section><section><b>建议步骤</b>${processorList(res.nodes)}</section></div>`;
        panelBody.prepend(diff);panelBody.scrollTop=0;
      });
    $('#wsApply').disabled=!channels.length;
  }


  function reviewDocumentPlan(spec,data){
    const doc=structuredClone(spec.document),existing=!!doc.source;
    const check=data.contracts?.[requiredAction];
    const changed=doc.check&&doc.check!==check?.contract;
    const types=[['text','文本'],['number','数字'],['date','日期'],['boolean','是非']];
    const units=['','元','万元','亿元','%','年','月','天'].map(k=>[k,k||'无']);
    const frozen=existing?'disabled':'';
    panel('核对流程与字段','',
      `<div id="mapStages"></div><div class="ws-form-grid cd-map-form">
        <label>流程名称<input name="flowName" required maxlength="50" value="${esc(spec.name)}"></label>
        <label>${existing?'写入已有台账 · v'+doc.revision:'确认后新建空台账'}<input name="modelName" ${frozen} required maxlength="60" value="${esc(doc.name)}"></label>
        <label>提取方式<select name="extraction">${options([['local','本地匹配标签 · 不外发'],['cli','Codex CLI · 逐次确认'],['api','模型 API · 逐次确认']],doc.provider)}</select></label>
      </div>
      <div class="cd-map-check"><label class="ws-inline"><input type="checkbox" name="check" ${check?'':'disabled'} ${doc.check&&!changed?'checked':''}>${check?'复用必填检查积木（需服务权限）':'在复核时检查必填项'}</label><small id="mapNote"></small><span id="docInsert"></span></div>
      <div id="cdNodes"></div><div class="ws-line" id="cdAdd"></div>
      ${changed?'<p>原必填检查积木已停用或版本已变化。重新选择可用版本，或确认只在复核时检查必填项。</p>':''}
      <div class="ws-line" id="mapBar"><b>字段映射</b><small>${matchMedia('(pointer:coarse)').matches?'轻触编辑':'双击编辑 · Tab 换格 · Esc 取消'}　多个标签用逗号分隔</small></div>
      <div id="docMappings"></div>`,spec.id?'确认修改':'确认创建并使用',async fd=>{
        validateNodes();
        const fields=grid.validate().map(r=>({...r,aliases:r.aliases.split(/[，,]/).map(s=>s.trim()).filter(Boolean)}));
        const next={...doc,name:existing?doc.name:fd.get('modelName'),provider:fd.get('extraction'),fields,
          check:fd.has('check')?check.contract:''};
        const {id}=await projectRequest('flows',{id:spec.id,revision:spec.revision,name:fd.get('flowName'),
          document:next,recipe:spec.recipe,confirmed:true});
        const saved=(await projectRequest('flows')).flows.find(f=>f.id===id);
        sourceKinds.set(saved.document.source,'model');
        if(!spec.id)flowRun(saved);
        else await flowPanel();
      });
    if(spec.notice)panelBody.prepend(Object.assign(document.createElement('p'),{textContent:spec.notice}));
    doc.processors??=[];
    const validateNodes=nodeEditor(doc.processors,data);
    simulationTools(fd=>{
      validateNodes();
      const fields=grid.validate().map(r=>({...r,aliases:r.aliases.split(/[，,]/).map(s=>s.trim()).filter(Boolean)}));
      return {name:fd.get('flowName'),id:spec.id,document:{...doc,fields,name:existing?doc.name:fd.get('modelName'),
        provider:fd.get('extraction'),check:fd.has('check')?check.contract:''}};
    },true);
    const rows=doc.fields.map(f=>({...f,aliases:f.aliases.join('，')}));
    const {extraction,check:checkBox}=deskForm.elements;
    function updateStages(){
      $('#mapStages').innerHTML=documentStages({fields:rows,provider:extraction.value,check:checkBox.checked},'plan');
      $('#mapNote').textContent=extraction.value==='local'?'金额自动换算，缺失或冲突的值留待复核。':'运行时另行授权发送正文，仅接受原文中的短摘录。';
    }
    extraction.onchange=checkBox.onchange=updateStages;updateStages();
    const grid=fieldGrid($('#docMappings'),'文档字段映射',rows,[
      {key:'aliases',title:'文档标签',placeholder:'原文标签',required:true},
      {key:'label',title:'台账列名',width:132,maxLength:40,locked:existing,required:true},
      {key:'key',title:'字段键',width:105,maxLength:40,locked:existing,pattern:/^[a-z][a-z0-9_]{0,39}$/,required:true},
      {key:'type',title:'类型',width:76,options:types,locked:existing},
      {key:'unit',title:'单位',width:76,options:units,locked:r=>r.type!=='number'},
      {key:'required',title:'必填',width:50,type:'checkbox',locked:existing}
    ],{bar:$('#mapBar'),ordered:true,minimum:665,remove:existing?null:()=>true,change(r,k){
      if(!k)updateStages();
      if(k==='type'&&r.type!=='number'&&r.unit){r.unit='';k='unit';}
      if(k!=='unit'||existing)return;
      const base=r.label.replace(/[（(](元|万元|亿元|[%％]|年|月|天)[）)]$/,'');
      if(base)r.label=base+(r.unit?'（'+r.unit+'）':'');
    }});
    if(!existing)grid.actions.prepend(act('添加字段',()=>grid.add({aliases:'',label:'',key:'',type:'text',unit:'',required:false})));
  }
