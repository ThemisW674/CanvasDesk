  // Pixel statistics only. Never include the bitmap, URL or OCR text in a plan.
  function referenceFeatures(img){
    const width=480,height=Math.max(60,Math.min(600,Math.round(img.height*width/img.width)));
    const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.fillStyle='#fff';ctx.fillRect(0,0,width,height);ctx.drawImage(img,0,0,width,height);
    const px=ctx.getImageData(0,0,width,height).data;
    const at=(x,y)=>4*(y*width+x);
    const diff=(a,b)=>Math.max(...[0,1,2].map(c=>Math.abs(px[a+c]-px[b+c])));
    const strong=(x,y)=>{const i=at(x,y),r=px[i],g=px[i+1],b=px[i+2];return Math.max(r,g,b)-Math.min(r,g,b)>80;};
    let nav=0,confidence=.47;
    for(let x=25;x<150;x++){
      let line=0;
      for(let y=0;y<height;y++)if(diff(at(x-1,y),at(x+1,y))>64)line++;
      if(line/height>confidence){nav=x;confidence=line/height;}
    }
    const main=width-nav;
    let split=6,gutter=0,gap=0;
    // Find a long strip of background bounded on both sides by lighter/darker surfaces.
    for(let x=nav+Math.floor(main*.24);x<width-main*.24;x++){
      for(const radius of [2,3,4,5,6]){
        let score=0;
        for(let y=Math.round(.18*height);y<.92*height;y+=2){
          const i=at(x,y);
          if(diff(i,at(x,y-2))>3||diff(i,at(x-1,y))>4)continue;
          const l=at(x-radius-2,y),r=at(x+radius+2,y);
          if(diff(i,l)>=6&&diff(i,r)>=6&&diff(l,r)<24)score++;
        }
        score/=height*.37;
        if(score>gutter){gutter=score;split=Math.round((x-nav)*12/main);gap=radius*2;}
      }
    }
    let banner=0,bannerLeft=0;
    for(let y=0;y<height*.5;y++){
      let count=0;
      for(let x=nav+6;x<width;x++){
        count=strong(x,y)&&strong(x,y+3)?count+1:0;
        if(count>banner){banner=count;bannerLeft=x-count+1;}
      }
    }
    const side=banner/main>.29&&bannerLeft>nav+main*.18;
    const mode=side?'intake':gutter>.30?'lanes':'sheet';
    if(side)split=Math.round((bannerLeft-nav)*12/main);
    const metrics={nav:Math.round(nav/width*100),divider:gutter,band:banner/main};
    const presentation={mode,padding:mode==='sheet'?14:12,gap:Math.max(8,Math.min(18,Math.round((gap||4)*img.width/width))),radius:10};
    if(mode!=='sheet')presentation.split=Math.max(3,Math.min(9,split));
    return {presentation,metrics,canvas,px,width:img.width,height:img.height};
  }

  function compareReference(a,b){
    if(a.width!==b.width||a.height!==b.height)throw Error('请使用相同视口尺寸的截图，当前为 '+a.width+' × '+a.height+' 和 '+b.width+' × '+b.height+'。');
    const layer=document.createElement('canvas');
    layer.width=a.canvas.width;layer.height=a.canvas.height;
    const ctx=layer.getContext('2d'),mask=ctx.createImageData(layer.width,layer.height);
    let count=0;
    for(let i=0;i<a.px.length;i+=4){
      const changed=[0,1,2].some(c=>Math.abs(a.px[i+c]-b.px[i+c])>35);
      if(changed)count++;
      mask.data.set(changed?[216,69,49,218]:[a.px[i],a.px[i+1],a.px[i+2],100],i);
    }
    ctx.putImageData(mask,0,0);
    const changed=Math.round(4000*count/a.px.length)/10;
    const delta=b.metrics.nav-a.metrics.nav;
    const direction=a.presentation.mode!==b.presentation.mode?'先核对页面分区。':Math.abs(delta)>2?'先核对导航宽度。':'继续核对首行位置和高频操作。';
    return {layer,changed,message:'高差异采样点 '+changed+'% · 左侧导航估计宽度 '+a.metrics.nav+'% → '+b.metrics.nav+'%。'+direction+' 颜色与数据变化也会标红，此值不代表功能完成度。'};
  }

  const referenceModes={standard:'常规概览',sheet:'铺满台账',lanes:'并排队列',intake:'左选右录'};
  function referencePanel(host,state,apply){
    const wrapper=document.createElement('details');
    wrapper.className='cd-reference';
    wrapper.innerHTML=`<summary>参考截图与视觉对照</summary>
      <small>上传或粘贴截图，在本机分析分区。参考网页可打开后截取标签页。只向 AI 提供核对过的结构参数。</small>
      <div class="ws-line"><input type="url" placeholder="https://…" aria-label="参考网址"><button type="button" class="btn small">打开参考网页</button></div>
      <div class="cd-ref-images"></div><div class="cd-ref-result"></div>`;
    const images=wrapper.querySelector('.cd-ref-images'),output=wrapper.querySelector('.cd-ref-result');
    wrapper.querySelector('button').onclick=()=>{
      try{
        const link=new URL(wrapper.querySelector('input').value.trim());
        if(!['http:','https:'].includes(link.protocol)||link.username||link.password)throw Error();
        window.open(link.href,'_blank','noopener,noreferrer');
      }catch{output.textContent='请填写不带账号和密码的 HTTP 或 HTTPS 网址。';}
    };
    function compare(){
      output.replaceChildren();
      const a=state.before,b=state.after;
      if(!a)return;
      const hint=document.createElement('p'),ui=a.presentation;
      hint.textContent='建议 · '+referenceModes[ui.mode]+(ui.split?'　左栏 '+ui.split+'/12':'')+'　间距 '+ui.gap+' px　导航估计 '+a.metrics.nav+'%';
      output.append(hint);
      if(apply)output.append(act('采用布局建议',()=>apply(ui),'btn primary small'));
      if(!b)return;
      try{
        const report=compareReference(a,b),msg=document.createElement('p');
        msg.textContent=report.message;output.append(report.layer,msg);
      }catch(e){const error=document.createElement('p');error.textContent=e.message;output.append(error);}
    }
    for(const [key,label] of [['before','参考图'],['after','运行截图']]){
      const box=document.createElement('div'),stage=document.createElement('div');
      box.tabIndex=0;box.innerHTML=`<b>${label}</b><input type="file" aria-label="${label}" accept="image/png,image/jpeg,image/webp">`;
      box.append(stage);images.append(box);
      let token=0;
      function draw(){
        const shot=state[key];
        stage.replaceChildren();
        if(shot){
          const caption=document.createElement('small');caption.textContent=shot.width+' × '+shot.height;
          stage.append(shot.canvas,caption,act('移除',()=>{token++;delete state[key];box.querySelector('input').value='';draw();},'btn xs'));
        }
        compare();
      }
      async function read(file){
        const version=++token;
        if(!file)return;
        try{
          if(file.size>16*1024*1024||!/^image\/(png|jpeg|webp)$/.test(file.type))throw Error('请用 16 MB 以内的 PNG、JPEG 或 WebP。');
          const image=await createImageBitmap(file);
          try{
            if(image.width*image.height>24000000||image.width<160||image.height<100)throw Error('请用 160 × 100 以上、2400 万像素以内的界面截图。');
            if(token===version){state[key]=referenceFeatures(image);draw();}
          }finally{image.close();}
        }catch(e){output.textContent='未替换原图。'+e.message;}
      }
      box.querySelector('input').onchange=e=>read(e.target.files[0]);
      box.onpaste=e=>{if(e.clipboardData.files.length){e.preventDefault();read(e.clipboardData.files[0]);}};
      box.ondragover=e=>e.preventDefault();box.ondrop=e=>{e.preventDefault();read(e.dataTransfer.files[0]);};
      if(navigator.mediaDevices?.getDisplayMedia){
        box.append(act('截取窗口',async()=>{
          const stream=await navigator.mediaDevices.getDisplayMedia({video:true,audio:false});
          try{
            const video=document.createElement('video');video.muted=true;video.srcObject=stream;
            await video.play();
            const image=await createImageBitmap(video);
            try{state[key]=referenceFeatures(image);draw();}finally{image.close();}
          }finally{stream.getTracks().forEach(t=>t.stop());}
        },'btn xs'));
      }
      draw();
    }
    wrapper.open=!!state.before;host.append(wrapper);
  }

  function layoutControls(host,config,pair,rows){
    const ui=config.layout??={mode:'standard',split:6,gap:12,padding:14,radius:10,values:['','',''],titles:['','','']};
    const root=document.createElement('div');root.className='cd-layout-inputs';
    root.innerHTML=`<label>页面排版<select id="planView">${options(Object.entries(referenceModes).filter(([k])=>!pair||k!=='lanes'),ui.mode)}</select></label>
      <div class="cd-layout-fields">
      <label>左栏宽度（列）<input type="number" min="3" max="9" name="split"></label>
      <label>间距（px）<input type="number" name="gap" min="0" max="28"></label>
      <label>内距（px）<input type="number" name="padding" min="0" max="28"></label>
      <label>圆角（px）<input type="number" name="radius" min="0" max="24"></label></div>
      <label class="ws-inline" data-join><input type="checkbox" name="combined">组合工具栏和指标，加入表格 / 卡片切换</label>
      <label data-period>年度分段筛选<select name="period"></select></label>
      <small class="cd-ref-hint"></small><div class="cd-ref-groups"></div>`;
    host.append(root);
    const mode=root.querySelector('select'),fields=root.querySelector('.cd-layout-fields'),group=root.querySelector('.cd-ref-groups');
    const hint=root.querySelector('small'),rank=host.querySelector('#planRank');
    const join=root.querySelector('[name=combined]'),period=root.querySelector('[name=period]');
    const groups=ui.values.map((value,i)=>({value,label:ui.titles[i]}));
    join.checked=!!ui.combined;
    join.onchange=()=>{ui.combined=join.checked;update();};
    period.onchange=()=>ui.period=period.value;
    function refreshPeriod(){
      const dates=rows.filter(r=>r.show&&r.type==='date'&&r!==config.filter);
      if(!dates.some(r=>r.key===ui.period))delete ui.period;
      period.innerHTML=options([['','不添加'],...dates.map(r=>[r.key,r.label])],ui.period||'');
      period.parentElement.hidden=!(ui.mode==='sheet'&&ui.combined&&dates.length);
    }
    function update(){
      fields.hidden=ui.mode==='standard';
      join.parentElement.hidden=fields.hidden;
      refreshPeriod();
      for(const el of fields.querySelectorAll('input')){
        el.value=ui[el.name];el.oninput=()=>ui[el.name]=el.valueAsNumber;
        el.closest('label').hidden=el.name==='split'&&ui.mode==='sheet';
        el.disabled=fields.hidden||el.closest('label').hidden;
      }
      hint.textContent=({sheet:'主表跟随窗口高度，统计图可折叠。',lanes:'选用文本筛选列，双击填写各栏对应的精确值和标题。第 3 行可选，默认折叠。',intake:'左侧按文本筛选列选择，右侧提供当前表的录入、导入和核对。'})[ui.mode]||'';
      group.hidden=ui.mode!=='lanes';
      rank.disabled=ui.mode==='lanes'||!config.filter;
      rank.checked=!!config.filter&&config.chart&&ui.mode!=='lanes';
      if(!group.hidden&&!group.childElementCount){
        fieldGrid(group,'分栏规则',groups,[{key:'value',title:'筛选值',width:150},{key:'label',title:'栏目标题',width:165}],{
          minimum:328,change:()=>{groups.forEach((r,i)=>{ui.values[i]=r.value;ui.titles[i]=r.label;});}
        });
      }
    }
    mode.onchange=()=>{ui.mode=mode.value;ui.split=ui.mode==='intake'?4:6;update();};update();
    referencePanel(root,config.images??={},advice=>{
      if(pair&&advice.mode==='lanes')throw Error('主从跳转需要单表，分栏请在数据工作台中使用。');
      Object.assign(ui,advice);mode.value=ui.mode;update();
      mode.focus();
    });
    return refreshPeriod;
  }
  function planPresentation(config,ledger,check){
    const ui=config.layout;
    if(!ui||ui.mode==='standard')return;
    const {mode,gap,padding,radius}=ui;
    const plan=ledger.presentation={mode,gap,padding,radius};
    if(ui.combined){
      plan.combined=true;
      if(mode==='sheet'&&ui.period)plan.period=ui.period;
    }
    if(mode!=='sheet'){
      check(config.filter?.type==='text','请先选一项文本列作为下拉筛选。');
      plan.split=ui.split;
    }
    if(mode==='lanes'){
      ledger.chart=false;
      plan.lanes=ui.values.map((s,i)=>({value:s.trim(),label:ui.titles[i].trim()||s.trim()})).filter(r=>r.value);
      check(plan.lanes.length>=2,'分栏需要填写两个不同的筛选值。');
    }
  }

  // Project identity, model IDs and condition values stay local to the source.
  function ledgerTemplate(pages,models){
    const list=pages.filter(p=>p.ledger);
    const main=list.find(p=>p.ledger.jump)||list[0],jump=main?.ledger.jump;
    const detail=jump&&list.find(p=>p.id===jump.to);
    if(!main||list.length!==(jump?2:1)||jump&&(!detail||detail.ledger.jump))
      throw Error('一次可导出一张台账或一组单向关联的主表与明细。');
    const sheets=[main,detail].filter(Boolean).map(({label,ledger})=>{
      const model=models.find(m=>(m.id||m.alias)===ledger.source);
      const fields=ledger.columns.map(key=>{
        const f=model?.fields.find(c=>c.key===key);
        if(!f)throw Error('请先核对数据表与字段。');
        return {key,label:ledger.labels?.[key]||f.label,type:f.type,required:!!f.required};
      });
      const sheet={label,fields};
      for(const k of ['search','filter','total','chart'])if(ledger[k]!=null)sheet[k]=ledger[k];
      return sheet;
    });
    const file={format:'canvasdesk.ledger',version:1,sheets};
    if(jump){
      const {label,sourceField,targetField,when}=jump;
      file.jump={label,sourceField,targetField};
      if(when)file.jump.when={field:when.field,op:when.op};
    }
    return file;
  }

  async function exportLedgerTemplate(pages,models){
    const {template}=await projectRequest('agent/template',ledgerTemplate(pages,models));
    downloadStructure(template,'台账结构.cdledger.json');
  }

  // Reconstruct a plan from native links. No dependency on the original AI request or draft.
  function currentLedgers(menu,models){
    const result=[];
    function read(id,tableId){
      const page=publishedPages[id],label=menu.find(m=>m.id===id)?.label;
      const tables=page&&getTableBlocks(page).filter(b=>b.visible!==false);
      const table=tables?.length===1&&tables[0],cfg=table?.config;
      const model=models.find(m=>m.id===cfg?.dataSourceId);
      if(!label||!table||!model||tableId&&table.id!==tableId)
        throw Error('每页需有一张可见的项目模型表，且明细页可从菜单访问。');
      const fields=model.fields.map(f=>f.key);
      const keys=[...new Set([...(cfg.order||[]),...fields])].filter(k=>fields.includes(k)&&!cfg.hidden?.includes(k));
      keys.sort((a,b)=>Number(cfg.pinned?.[b]==='left')-Number(cfg.pinned?.[a]==='left'));
      const ledger={columns:keys,source:model.id,labels:cfg.fieldLabels};
      result.push({id,label,ledger});
      const unique=(key,value)=>{
        if(ledger[key]!=null&&ledger[key]!==value)throw Error('结构文件只支持一组搜索、筛选、合计和明细按钮。');
        ledger[key]=value;
      };
      for(const b of page.blocks.filter(b=>b.visible!==false)){
        if(b.type==='toolbar')for(const c of b.config.controls){
          const wire=bindingFor(page,b.id,c.id);
          if(c.visible===false||!controlsTable(c,table.id)||wire&&wire.toBlockId!==table.id)continue;
          if(c.kind==='search'&&wire?.field)unique('search',wire.field);
          if(c.kind==='select')unique('filter',c.fieldKey);
          if(c.kind==='button'&&c.action?.startsWith('page:')&&c.sourceField){
            if(tableId||wire?.steps||!c.jumpTable||(wire?.trigger||c.trigger||'click')!=='click')
              throw Error('本次只支持点击打开一层明细，不能导出自定义步骤或连续跳转。');
            unique('jump',{to:c.action.slice(5),label:c.label,sourceField:c.sourceField,targetField:c.targetField,when:c.jumpWhen,jumpTable:c.jumpTable});
          }
        }
        if(b.config?.targetTableId!==table.id)continue;
        if(b.type==='kpi-group')for(const card of b.config.cards){
          const amount=/^(total|mean)_(.+)$/.exec(card.metric);
          if(amount)unique('total',amount[2]);
        }
        if(b.type==='chart-deck'&&b.config.chartType==='ranked-bar'){
          unique('filter',b.config.groupBy);ledger.chart=true;
          if(b.config.metricField)unique('total',b.config.metricField);
        }
      }
      if(ledger.filter)ledger.chart??=false;
      if(ledger.jump)read(ledger.jump.to,ledger.jump.jumpTable);
    }
    read(curPageId);
    return result;
  }


  // A local authoring surface. Only the shared proposal review can persist anything.
  function projectPlanner(canvas, models, review, ask){
    const {structure:site}=canvas;
    const original=site.menu.filter(m=>!m.hidden);
    const empty=original.length===1&&original[0].id===canvas.page&&!canvas.blocks.length;
    const layoutsForProject=Object.entries(layouts).map(([key,[name]])=>[key,name]);
    const presets={
      web:[['work','作品','从日常通勤到城市服务，用两组案例介绍我们的工作。'],['about','关于','我们是一支专注设计与研究的小团队。'],['contact','联系','欢迎来信交流。请在正式使用前替换示例邮箱。']],
      blog:[['posts','文章','第一篇笔记，记录一次从想法到成品的过程。'],['about','关于','这里收录我的日常观察、实践记录与阅读笔记。']]
    };
    const forms=new Map();
    let kind=empty?'web':'menu';
    function starter(){
      const rows=original.map(m=>({id:m.id,label:m.label,body:empty?
        (kind==='web'?'我们把复杂的信息变成清晰的图表和页面。':'一份持续更新的创作笔记。'):'保留已有页面',existing:true}));
      const ids=new Set(site.menu.map(m=>m.id));
      for(const [id,label,body] of presets[kind]||[]){
        rows.push({id:ids.has(id)?'page_'+crypto.randomUUID():id,label,body});
      }
      return {home:site.home,layout:empty?(['work','pair'].includes(kind)?'side':'top'):site.layout,rows};
    }
    function menuForm(host,form){
      host.innerHTML=`<div class="ws-line"><b>页面与菜单</b><button type="button" class="btn small" id="planAdd">添加页面</button></div>
        <div id="planMenu"></div><small>双击单元格改文字，拖动行首调整菜单顺序。${empty?'可在预览中试用站内跳转。':'原有页面只调整菜单。'}</small>`;
      const rows=form.rows,home=$('#planHome');
      function sync(){
        if(!rows.some(r=>r.id===form.home))form.home=rows[0]?.id;
        home.innerHTML=options(rows.map(r=>[r.id,r.label||'未命名']),form.home);
      }
      const grid=fieldGrid($('#planMenu'),'页面与菜单',rows,[
        {key:'label',title:'菜单名称',maxLength:40,required:true,width:126},
        {key:'body',title:'页面介绍',placeholder:'请输入页面介绍',locked:r=>r.existing&&!empty,maxLength:800,required:true}
      ],{bar:host.firstElementChild,ordered:true,change:sync,moved:sync,remove:r=>!r.existing,minimum:288});
      const add=$('#planAdd');
      grid.actions.prepend(add);
      add.onclick=()=>{
        if(rows.length>=20){$('#wsError').textContent='一次最多规划 20 个可见页面。';return;}
        grid.add({id:'page_'+crypto.randomUUID(),label:'',body:''});
      };
      sync();
      return ()=>{
        grid.validate();
        if(new Set(rows.map(r=>r.label.trim())).size!==rows.length)throw Error('请为每个菜单填写不同的名称。');
        const pages=rows.map(({id,label,body,existing})=>{
          if(existing&&!empty)return {id,label};
          const first=id===form.home, contact=id==='contact'&&kind==='web';
          const dest=first?rows.find(r=>r.id!==id):rows.find(r=>r.id===form.home);
          const section={kind:contact?'contact':first?'cover':id==='work'?'feature':'text',
            title:first&&existing?appConfig.name:label,body};
          if(contact)section.email='hello@example.com';
          else{
            if(first||id==='work')section.art=first?(kind==='blog'?'orbit':'tide'):'bars';
            if(dest&&dest.label.length<=30)Object.assign(section,{to:dest.id,action:(first?'查看':'返回')+dest.label});
          }
          return {id,label,sections:[section]};
        });
        return {pages,...(kind==='blog'&&appConfig.purpose==='blank'?{purpose:'blog'}:{})};
      };
    }
    async function importTemplate(input){
      const file=input.files[0];
      if(!file)return;
      input.value='';
      if(file.size>65536)throw Error('结构文件不能超过 64 KB。');
      let raw;
      try{raw=JSON.parse(await file.text());}catch{throw Error('请选择导出的台账结构 JSON 文件。');}
      const {template}=await projectRequest('agent/template',raw);
      if(!desk.open||!input.isConnected)return;
      useTemplate(template);
    }
    async function importMaterial(input,file){
      if(!file)return;
      const format=file.name.split('.').pop().toLowerCase();
      input.value='';
      const token=input.token=crypto.randomUUID();
      let result,shot;
      if(/^image\/(png|jpeg|webp)$/.test(file.type)){
        if(file.size>16*1024*1024)throw Error('参考截图不能超过 16 MB。');
        const image=await createImageBitmap(file);
        try{
          if(image.width*image.height>24000000||image.width<160||image.height<100)throw Error('请使用 160 × 100 以上、2400 万像素以内的截图。');
          shot=referenceFeatures(image);
        }finally{image.close();}
        result=await projectRequest('agent/template',{format:'canvasdesk.ledger',version:1,sheets:[{
          label:'参考台账',fields:[{key:'name',label:'名称',type:'text'},{key:'status',label:'状态',type:'text'},
          {key:'amount',label:'金额',type:'number'}],search:'name',filter:'status',total:'amount'}]});
      }else{
        if(file.size>4194304||!['xlsx','docx','csv','tsv','txt','md'].includes(format))
          throw Error('请选择 4 MB 以内的 XLSX、CSV、TSV、DOCX、TXT、MD 或界面截图。');
        const content=await new Promise((resolve,reject)=>{
          const r=new FileReader();
          r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(Error('文件读取失败。'));r.readAsDataURL(file);
        });
        result=await projectRequest('agent/material',{format,content});
      }
      if(!desk.open||!input.isConnected||input.token!==token)return;
      useTemplate(result.template,shot);
      $('#planInfo').textContent=shot?'已按截图建议分区和间距。列名与状态为示例，请核对后预览。':
        '已识别 '+result.template.sheets[0].fields.length+' 列。只生成空表结构，请核对字段和统计口径。';
      $('#planTitle').focus();
    }
    function useTemplate(template,shot){
      const previous=kind;
      kind=template.jump?'pair':'work';
      const form={...starter(),template,before:forms.get(kind),previous,shot};
      if(shot&&empty)form.layout=shot.metrics.nav?'side':'top';
      const names=new Set(site.menu.filter(m=>!empty||m.id!==canvas.page).map(m=>m.label));
      for(const m of models)names.add(m.name);
      for(const sheet of template.sheets){
        const base=sheet.label;
        for(let n=1;names.has(sheet.label);n++){
          const suffix=n===1?'（副本）':'（副本 '+n+'）';
          sheet.label=Array.from(base).slice(0,40-suffix.length).join('')+suffix;
          form.renamed=true;
        }
        names.add(sheet.label);
      }
      forms.set(kind,form);draw();
    }
    function fileBar(form){
      const bar=$('#planFiles'),input=document.createElement('input');
      input.type='file';input.accept='.json,application/json';input.id='planFile';input.hidden=true;
      input.onchange=()=>importTemplate(input).catch(e=>{if(input.isConnected)$('#wsError').textContent=e.message;});
      const material=document.createElement('input');
      material.type='file';material.id='planMaterial';material.hidden=true;
      material.accept='.xlsx,.csv,.tsv,.docx,.txt,.md,image/png,image/jpeg,image/webp';
      const load=f=>importMaterial(material,f).catch(e=>{if(material.isConnected)$('#wsError').textContent=e.message;});
      material.onchange=()=>load(material.files[0]);
      const trigger=act('从 Excel、文档或截图搭建',()=>material.click(),'btn small');
      trigger.title='拖入或选择文件。仅在本机读取首张可见表的表头和样本类型。截图只分析布局。';
      trigger.ondragover=e=>{e.preventDefault();e.dataTransfer.dropEffect='copy';};
      trigger.ondrop=e=>{e.preventDefault();load(e.dataTransfer.files[0]);};
      $('#planInputs').onpaste=e=>{
        if(e.clipboardData.files.length){e.preventDefault();load(e.clipboardData.files[0]);}
      };
      bar.append(material,trigger,input,act('导入台账结构',()=>input.click(),'btn small'));
      if(form.template){
        bar.append(act('回到导入前',()=>{
          if(form.before)forms.set(kind,form.before);else forms.delete(kind);
          kind=form.previous;draw();
        },'btn small'));
      }else if(!empty&&getTableBlocks(publishedPages[curPageId]).some(t=>models.some(m=>m.id===t.config.dataSourceId))){
        bar.append(act('导出当前台账结构',()=>exportLedgerTemplate(currentLedgers(original,models),models),'btn small'));
      }
      const note=document.createElement('small');
      note.textContent=form.template?'已导入结构。可新建空表或逐张匹配已有表。请重新核对条件值与提示。':
        '只带标题、可见模型字段、筛选统计和一层明细关联。记录、条件值、样式和代码留在原项目。';
      if(form.renamed)note.textContent='同名页面已建议用副本名，可自行修改。'+note.textContent;
      if(['work','pair'].includes(kind)||bar.children.length>4)bar.append(note);
    }
    function matchKey(key,previous,next){
      const slot=[...previous.map||[]].find(([,value])=>value===key)?.[0];
      return slot?next.get(slot):key;
    }
    function mappedConfig(spec,fields,bindings,previous){
      const map=new Map(bindings.map(f=>[f.key,f.to]));
      const remap=key=>previous?matchKey(key,previous,map):map.get(key);
      const order=previous?previous.rows:spec.fields;
      const keys=order.map(f=>remap(f.key));
      const shown=new Set(keys.filter((k,i)=>order[i].show!==false));
      const rows=[...new Set([...keys,...fields.map(f=>f.key)])].map(key=>({...fields.find(f=>f.key===key),show:shown.has(key)}));
      const pick=name=>{
        const key=remap(previous?previous[name]?.key:spec[name]);
        return rows.find(r=>r.key===key);
      };
      return {rows,map,search:pick('search'),filter:pick('filter'),total:pick('total'),chart:(previous||spec).chart!==false};
    }
    function matchFields(host,form,spec,done){
      const {source,bindings}=form.match;
      host.innerHTML=`<div class="ws-line"><b>核对字段 · ${esc(source.name)} · v${source.revision}</b></div>
        <small>双击「项目字段」调整。只可选择同类型的字段，未用的列默认隐藏。原数据表不会改动。</small>
        <div id="planMapping"></div><div class="ws-line" id="planMapBar"><small role="status"></small></div>`;
      const status=$('#planMapBar small'),bar=$('#planMapBar');
      const message=()=>{
        const unbound=bindings.filter(b=>!b.to);
        const duplicate=bindings.find(b=>b.to&&bindings.some(a=>a!==b&&a.to===b.to));
        return unbound.length?'待匹配 '+unbound.length+' 项 · '+unbound.map(r=>r.label).join('、'):
          duplicate?'「'+duplicate.label+'」与另一列指向同一个字段。':'已匹配 '+bindings.length+' 项，请核对后应用。';
      };
      const update=()=>{status.textContent=message();$('#wsError').textContent='';};
      const type=modelFieldColumns(new Set(),true).find(c=>c.key==='type');
      const choices=r=>[['','选择同类型字段'],...source.fields.filter(f=>f.type===r.type).map(f=>[f.key,f.label+' · '+f.key])];
      fieldGrid($('#planMapping'),'核对字段',bindings,[
        {key:'label',title:'原字段',locked:true},{...type,locked:true},
        {key:'to',title:'项目字段',options:choices}
      ],{change:update,minimum:426});
      bar.append(act('取消匹配',()=>{delete form.match;draw();},'btn small'),act('应用匹配',()=>{
        if(bindings.some(b=>!b.to)||new Set(bindings.map(b=>b.to)).size!==bindings.length)throw Error(message());
        form.bySource.set(source.id,mappedConfig(spec,source.fields,bindings,form.bySource.get(source.id)));
        delete form.match;done(source.id);
      },'btn small'));
      update();
    }

    function ledgerForm(container,projectForm){
      const pair=kind==='pair';
      const create=(label,id,alias)=>({label,id,alias,source:'',bySource:new Map()});
      const sheets=projectForm.sheets??=[create('服务订单',empty?canvas.page:'page_'+crypto.randomUUID(),'records')];
      if(pair&&!sheets[1]){
        sheets.push(create('订单明细','page_'+crypto.randomUUID(),'details'));
        projectForm.link={label:'查看明细',sourceField:'code',targetField:'ref'};
      }
      const file=projectForm.template;
      if(file&&!projectForm.loaded){
        file.sheets.forEach((spec,i)=>{
          sheets[i].label=spec.label;
          sheets[i].bySource.set('',mappedConfig(spec,spec.fields,spec.fields.map(f=>({key:f.key,to:f.key}))));
        });
        if(projectForm.shot){
          const shot=projectForm.shot,config=sheets[0].bySource.get('');
          config.images={before:shot};
          config.layout={split:6,...shot.presentation,values:['待处理','已完成',''],titles:['待处理','已完成','']};
        }
        if(file.jump){
          const {when,...link}=file.jump;
          projectForm.link=link;
          if(when)link.jumpWhen={...when};
        }
        projectForm.loaded=true;
      }
      const link=projectForm.link;
      const make=(rows)=>{
        rows=rows.map(r=>({...r,show:true}));
        const cat=rows.find(r=>/类别|类型|状态|分组|部门|分类|地区/.test(r.label));
        return {rows,search:rows.find(r=>r.type==='text'),filter:cat,total:rows.find(r=>r.type==='number'),chart:true};
      };
      for(const [index,sheet] of sheets.entries()){
        if(sheet.bySource.has(sheet.source))continue;
        const existing=models.find(m=>m.id===sheet.source);
        sheet.bySource.set(sheet.source,make(existing?.fields||(index===0?[
          {key:'code',label:'订单编号',type:'text',required:true},{key:'customer',label:'客户名称',type:'text'},
          {key:'category',label:'服务类型',type:'text'},{key:'fee',label:'订单金额',type:'number'}
        ]:[
          {key:'ref',label:'订单编号',type:'text',required:true},{key:'item',label:'明细项目',type:'text'},
          {key:'fee',label:'项目金额',type:'number'},{key:'date',label:'服务日期',type:'date'}
        ])));
      }
      const data=sheet=>sheet.bySource.get(sheet.source);
      const columnsOf=sheet=>data(sheet).rows.filter(r=>r.show);
      const active=projectForm.tab??0,form=sheets[active];
      const labels=()=>[...(!empty?original:[]),...sheets.map(({id,label})=>({id,label:label||'未命名'}))];
      const changeTab=i=>{projectForm.tab=i;draw();};
      function syncHome(){
        const home=$('#planHome');
        home.innerHTML=options(labels().map(p=>[p.id,p.label]),projectForm.home);
        projectForm.home=home.value;
      }
      syncHome();
      let host=container;
      if(pair){
        container.innerHTML='<div id="planTabs"><div></div><small>两张台账分别建表或绑定已有表，点击第三项检查关联。</small></div><div id="planSheet"></div>';
        host=$('#planSheet');
        ['主表','明细','关联与条件'].forEach((name,i)=>{
          const b=act(name,()=>changeTab(i),'btn small');
          b.setAttribute('aria-pressed',String(i===active));
          $('#planTabs div').append(b);
        });
      }
      let grid;
      function build(){
        const pending=sheets.findIndex(s=>s.match);
        if(pending>=0){
          if(active!==pending)changeTab(pending);
          throw Error('请先应用或取消字段匹配。');
        }
        grid?.validate();
        if(new Set(labels().map(p=>p.label.trim())).size!==labels().length)throw Error('请填写不重复的页面名称。');
        const pages=empty?[]:original.map(({id,label})=>({id,label})),drafts=[];
        for(const [i,sheet] of sheets.entries()){
          const config=data(sheet),rows=config.rows;
          function check(ok,message){
            if(ok)return;
            if(active!==i)changeTab(i);
            throw Error(message);
          }
          check(sheet.label.trim(),'请填写页面名称。');
          check(sheet.source||!models.some(m=>m.name===sheet.label.trim()),
            '已有同名模型「'+sheet.label.trim()+'」。请在「数据来源」选择已有表，或修改页面名称再新建表。');
          check(rows.length&&rows.every(r=>r.label.trim()),'请填写字段名称。');
          check(columnsOf(sheet).length,'请至少保留一个显示字段。');
          check(new Set(rows.map(r=>r.key)).size===rows.length&&new Set(rows.map(r=>r.label)).size===rows.length,
            '显示名和字段键需要分别保持唯一。');
          const ledger={source:sheet.source||sheet.alias,columns:columnsOf(sheet).map(r=>r.key)};
          for(const key of ['search','filter','total'])if(config[key])ledger[key]=config[key].key;
          if(config.filter)ledger.chart=config.chart;
          planPresentation(config,ledger,check);
          if(pair&&i===0){
            try{
              const left=columnsOf(sheet).find(c=>c.key===link.sourceField);
              const right=columnsOf(sheets[1]).find(c=>c.key===link.targetField);
              if(!left||!right||left.type!==right.type)throw Error('请在「关联与条件」选择两边已显示、类型一致的字段。');
              if(!link.label.trim())throw Error('请填写明细按钮名称。');
              if(link.jumpWhen)checkJumpRule(link.jumpWhen,columnsOf(sheet),link.sourceField);
            }catch(e){if(active!==2)changeTab(2);throw e;}
            ledger.jump={label:link.label.trim(),sourceField:link.sourceField,targetField:link.targetField,to:sheets[1].id};
            if(link.jumpWhen)ledger.jump.when=structuredClone(link.jumpWhen);
          }
          pages.push({id:sheet.id,label:sheet.label.trim(),ledger});
          if(!sheet.source)drafts.push({name:sheet.label.trim(),alias:sheet.alias,fields:rows.map(({show,...f})=>f)});
        }
        return {pages,...(empty&&appConfig.purpose==='blank'?{purpose:'work'}:{}),...(drafts.length?{models:drafts}:{})};
      }
      if(active===2){
        const fields=(sheet,value)=>options([['','选择关联列'],...columnsOf(sheet).map(r=>[r.key,r.label])],value);
        host.innerHTML=`<div class="ws-form-grid">
          <label>主表 · ${esc(sheets[0].label)}<select id="planFrom">${fields(sheets[0],link.sourceField)}</select></label>
          <label>明细 · ${esc(sheets[1].label)}<select id="planTo">${fields(sheets[1],link.targetField)}</select></label>
          <label>按钮名称<input id="planLinkLabel" maxlength="40" value="${esc(link.label)}" required></label>
          <div id="planLinkSummary"></div></div>`;
        const summary=()=>{
          $('#wsError').textContent='';
          const field=$('#planFrom').selectedOptions[0],target=$('#planTo').selectedOptions[0];
          $('#planLinkSummary').textContent=field.value&&target.value?'点击「'+link.label+'」时，将按选中行的「'+field.text+'」查找「'+target.text+'」相同的明细。':'请为两张表选择关联列。';
        };
        $('#planFrom').onchange=e=>{link.sourceField=e.target.value;summary();};
        $('#planTo').onchange=e=>{link.targetField=e.target.value;summary();};
        $('#planLinkLabel').oninput=e=>{link.label=e.target.value;summary();};
        summary();
        jumpRuleFields(host,link,columnsOf(sheets[0]),()=>{$('#wsError').textContent='';});
        return build;
      }
      const source=models.find(m=>m.id===form.source);
      const config=data(form),rows=config.rows;
      const spec=file?.sheets[active];
      const switchSource=id=>{
        form.source=id;
        if(file?.jump){
          const match=key=>matchKey(key,config,data(form).map||new Map())||'';
          if(active===0){
            link.sourceField=match(link.sourceField);
            if(link.jumpWhen)link.jumpWhen.field=match(link.jumpWhen.field);
          }else link.targetField=match(link.targetField);
        }
        draw();
      };
      if(form.match){
        matchFields(host,form,spec,switchSource);
        return build;
      }
      function chooseSource(id){
        if(!spec||!id)return switchSource(id);
        const source=models.find(m=>m.id===id);
        const bindings=spec.fields.map(f=>{
          const candidates=source.fields.filter(t=>t.type===f.type&&(t.key===f.key||t.label===f.label));
          const to=form.bySource.get(id)?.map.get(f.key)||(candidates.length===1?candidates[0].key:'');
          return {...f,label:f.label+' · '+f.key,to};
        });
        form.match={source,bindings};draw();
      }

      host.innerHTML=`<div class="ws-form-grid">
          <label>页面名称<input id="planTitle" maxlength="40" value="${esc(form.label)}" required></label>
          <label>数据来源<select id="planSource">${options([['','新建同名空表'],...models.map(m=>[m.id,m.name+' · v'+m.revision])],form.source)}</select></label>
        </div>
        ${source?'<p>只绑定已选模型，修改列顺序和显示范围不会改动原表。</p>':`<div class="ws-line plan-paste">
          <input id="planPaste" autocomplete="off" aria-label="粘贴表头" placeholder="在这里粘贴 WPS 或 Excel 表头，只读取第一行">
          <button type="button" class="btn small" id="planUndoHeader" ${form.previous?'':'hidden'}>撤销替换</button></div>`}
        <div class="ws-line" id="planColumnBar"><b>台账字段</b>
          <label class="ws-inline"><input type="checkbox" id="planKeys" ${form.showKeys?'checked':''}>字段键</label></div>
        <div id="planColumns"></div>
        <small id="planInfo" role="status">拖动行首排序，${source?'勾选需要显示的列':'双击单元格编辑'}。取消显示只影响页面，不限制数据权限。</small>
        <div class="ws-form-grid plan-metrics">
          <label>搜索字段<select id="planSearch"></select></label>
          <label>下拉筛选<select id="planFilter"></select></label>
          <label>合计与均值<select id="planTotal"></select></label>
        </div>
        <label class="ws-inline"><input id="planRank" type="checkbox">按筛选字段生成排名图</label>`;
      let refreshPeriod;
      const sync=()=>{
        syncHome();
        for(const [prop,selector] of [['search','#planSearch'],['filter','#planFilter'],['total','#planTotal']]){
          const el=$(selector),eligible=rows.filter(r=>r.show&&(prop!=='total'||r.type==='number'));
          if(!eligible.includes(config[prop]))config[prop]=null;
          el.innerHTML=options([['','不添加'],...eligible.map(r=>[r.key,r.label||'未命名'])],config[prop]?.key||'');
          el.onchange=()=>{config[prop]=eligible.find(r=>r.key===el.value);sync();};
        }
        refreshPeriod?.();
        $('#planRank').disabled=!config.filter||config.layout?.mode==='lanes';
        $('#planRank').checked=!!config.filter&&config.chart&&config.layout?.mode!=='lanes';
      };
      $('#planTitle').oninput=e=>{form.label=e.target.value;sync();};
      $('#planSource').onchange=e=>chooseSource(e.target.value);
      if(spec&&source)$('#planColumnBar').append(act('重新匹配',()=>chooseSource(form.source),'btn small'));
      $('#planKeys').onchange=e=>{form.showKeys=e.target.checked;draw();};
      $('#planRank').onchange=e=>config.chart=e.target.checked;
      const columns=modelFieldColumns(new Set(),!!source).filter(c=>form.showKeys||c.key!=='key');
      if(source)for(const c of columns)c.locked=true;
      columns.push({key:'show',title:'显示',width:54,type:'checkbox'});
      grid=fieldGrid($('#planColumns'),'台账字段',rows,columns,{
        bar:$('#planColumnBar'),ordered:true,change:sync,moved:sync,remove:source?null:()=>true,minimum:form.showKeys?510:364});
      if(!source){
        grid.actions.prepend(act('添加字段',()=>{
          if(rows.length>=50)throw Error('每张表最多 50 列。');
          let n=rows.length+1;
          while(rows.some(r=>r.key==='field_'+n))n++;
          grid.add({key:'field_'+n,label:'',type:'text',show:true});
        },'btn small'));
        $('#planPaste').onpaste=e=>{
          e.preventDefault();
          const line=e.clipboardData.getData('text/plain').split(/[\r\n]/,1)[0];
          const names=line.split(line.includes('\t')?'\t':/[,，]/).map(s=>s.trim());
          if(names.length>50||new Set(names).size!==names.length||names.some(s=>!s||s.length>40||/[<>\x00-\x1f]|\{\{|:\/\//.test(s))){
            $('#wsError').textContent='请粘贴一行不重复的列名，每个 1 至 40 字，最多 50 列。';return;
          }
          const type=s=>/日期|年月日/.test(s)?'date':/^是否/.test(s)?'boolean':
            /金额|合计|数量|单价|价格|总价|收入|成本|费用|余额|营收|销量|评分|服务费/.test(s)?'number':'text';
          form.previous=config;
          form.bySource.set('',make(names.map((label,i)=>({key:'field_'+(i+1),label,type:type(label)}))));
          draw();
          $('#planInfo').textContent='已读取 '+names.length+' 个列名。请核对自动建议的类型和统计字段，数据行未导入。';
        };
        $('#planUndoHeader').onclick=()=>{form.bySource.set('',form.previous);delete form.previous;draw();};
      }
      sync();
      refreshPeriod=layoutControls(host,config,pair,rows);
      return build;
    }

    function draw(){
      if(!forms.has(kind))forms.set(kind,starter());
      const form=forms.get(kind);
      const choices=empty?[['web','工作室网站'],['blog','个人博客']]:[['menu','调整菜单或追加页面']];
      choices.push(['work',empty?'数据工作台':'追加台账页'],['pair','主表与明细']);
      panel('快速搭建','从用途开始，在本机预览后再决定是否暂存。不会自动调用模型或发布。',
        `<div id="planInputs">
          <div class="ws-form-grid">
            <label>用途<select id="planType">${options(choices,kind)}</select></label>
            <label>导航布局<select id="planLayout">${options(layoutsForProject,form.layout)}</select></label>
            <label>打开时显示<select id="planHome"></select></label>
          </div>
          <div id="planFields"></div>
          <div id="planFiles"></div>
        </div>`,'预览方案',()=>review(buildPlan(),draw));
      $('#planType').onchange=e=>{kind=e.target.value;draw();};
      $('#planLayout').onchange=e=>form.layout=e.target.value;
      $('#planHome').onchange=e=>form.home=e.target.value;
      fileBar(form);
      const fields=$('#planFields');
      const read=['work','pair'].includes(kind)?ledgerForm(fields,form):menuForm(fields,form);
      function buildPlan(){
        return {op:'plan_site',layout:form.layout,home:form.home,...read()};
      }
      $('#wsFootTools').append(act('交给 AI 完善',()=>ask(buildPlan()),'btn'));
    }
    draw();
  }
