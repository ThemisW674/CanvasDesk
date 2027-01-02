  // Project-center module only. Standalone pages never load the gallery or its submission tools.
  const designHub=(()=>{

    const esc=escapeHtml, hub=document.createElement('dialog');
    const path=project?'/p/'+project.id+'/edit/design-hub':'/design-hub';
    const call=data=>studioRequest(path,data);
    const kinds={template:'工作台设计',issue:'问题 · Issue',request:'功能建议',pr:'合并提案 · PR'};
    const states={waiting:'等待审核',featured:'已展示',withdrawn:'已撤回',returned:'已退回',done:'已处理'};
    const units={filters:'筛选',counts:'指标',team:'分组图表',status:'状态图表',table:'表格',cards:'卡片',note:'说明',placeholder:'占位'};
    const layouts={side:'侧栏',split:'双栏',top:'顶部导航',board:'看板',float:'悬浮',article:'文章'};
    const labels={home:'工作台模板',samples:'积木样板',refs:'设计参考',showcase:'作品广场',mine:'我的提交',review:'审核'};
    const tones=['#141b2c','#394459','#798497','#bbc4d1','#e3e8ee','#f9fafb','#338bce','#4b64bb','#935eac','#34a385','#e3a041','#d6676a'];
    let mountedSamples=[],state,tab='home',reviewer=false,identity='',busy=false;
    hub.id='cdDesignHub';
    hub.setAttribute('aria-label','设计广场');
    hub.innerHTML=`<div class="dh-bar"><b>${glyph('layers',18)}设计广场</b><nav aria-label="广场导航"></nav>
      <button class="dh-x" aria-label="关闭设计广场" type="button" data-hub="close">×</button></div>
      <div class="dh-main" tabindex="-1"></div><div class="dh-foot"><button hidden data-hub="connection"></button>
      <output role="status" aria-live="polite"></output><button type="button" class="btn primary" hidden data-hub="compose">＋ 投稿与反馈</button></div>`;
    document.body.append(hub);
    const $h=sel=>hub.querySelector(sel),main=$h('.dh-main'),status=$h('output');
    function btn(action,title,primary=false,index=''){
      return `<button type="button" data-hub="${action}" data-i="${index}" class="btn small${primary?' primary':''}">${esc(title)}</button>`;
    }
    function loadFile(label,action,accept='.json,application/json'){
      return `<label class="dh-file btn small">${esc(label)}<input type="file" aria-label="${esc(label)}" data-file="${action}" accept="${accept}"></label>`;
    }
    function visibleTab(key){
      if(key==='mine'||key==='review')return state.submissions&&(key!=='review'||reviewer);
      if(key==='showcase')return state.submissions||!!state.connection.peer;
      return ['home','samples','refs'].includes(key);
    }
    function paint(text,tools='',content='',back=false){
      $h('nav').innerHTML=Object.entries(labels).filter(([k])=>visibleTab(k))
        .map(([k,label])=>`<button data-hub="tab" data-key="${k}" aria-pressed="${k===tab}">${label}</button>`).join('');
      const badge=state.demo?'本机演练 · 模拟 AI':state.connection.official?'官方收件箱':state.connection.peer?'投稿 · 已配置收件地址':'投稿 · 仅本机';
      $h('[data-hub=connection]').textContent=badge+' ⓘ';
      $h('[data-hub=connection]').hidden=$h('[data-hub=compose]').hidden=!state.submissions;
      main.innerHTML=`<div class="dh-head">${back?btn('back','‹ 返回'):''}<h2>${esc(text)}</h2><div class="dh-tools">${tools}</div></div>${content}`;
      main.scrollTop=0;
      status.textContent='';
      main.focus({preventScroll:true});
    }
    const sub=t=>`<p class="dh-caption">${esc(t)}</p>`;
    const write=(op,fields={})=>call({op,revision:state.revision,confirm:true,...fields});
    const remote=(op,fields={})=>call({op,peer:state.connection.peer,...fields});
    async function refresh(){
      const next=await call();
      if(next.connection.peer!==state?.connection.peer){reviewer=false;identity='';}
      state=next;mountedSamples=next.kit?.samples||[];
    }
    async function perform(fn){
      if(busy)return;
      busy=true;
      hub.setAttribute('aria-busy','true');
      status.textContent='';
      const t=setTimeout(()=>status.textContent='正在处理…',350);
      try{await fn();}catch(e){status.textContent=e.message||'请检查连接后重试。';}
      finally{clearTimeout(t);if(status.textContent==='正在处理…')status.textContent='';busy=false;hub.removeAttribute('aria-busy');}
    }
    function open(key='home'){
      if(running()||role!=='admin')return;
      closePicker();
      if(!hub.open)hub.showModal();
      return perform(async()=>{
        await refresh();
        importing=!state.origin||(state.demo&&state.origin.via==='builtin');
        await show(key);
      });
    }
    function entry(area,key='home',title='设计广场'){
      if(!area||area.querySelector('[data-studio-link]'))return;
      const b=elementButton(title,()=>open(key),'btn small');
      b.dataset.studioLink=key;area.append(b);
    }
    function family(s){
      const d=presetRegistry[s.preset];
      return d?.family||(d?.kind==='series'?'指标图表':d?.kind==='toolbar'?'交互工具栏':d?.category);
    }
    function matches(item){
      const kind=item.dataset.add;
      const f=item.dataset.family||({'chart-deck':'指标图表',toolbar:'交互工具栏','ui-collection':'图片集合'})[kind];
      return mountedSamples.filter(s=>presetListed(s.preset)&&(family(s)===f||(!f&&item.cdPresets?.includes(s.preset))));
    }
    function drawer(item,gallery){
      const found=matches(item);
      if(!found.length)return;
      const available=activePresetVersions();
      const row=document.createElement('div');row.className='cd-hub-samples';
      row.innerHTML='<b>样板</b>';
      for(const s of found){
        const ok=available[s.preset]===s.version;
        const b=elementButton(s.name+(ok?'':' · 需挂载'),()=>ok?useSample(s):open('samples'),'btn xs');
        b.title=s.desc;
        row.append(b);
      }
      gallery.before(row);
    }
    function useSample(s){
      if(activePresetVersions()[s.preset]!==s.version)throw Error('请先在组件管理挂载对应进阶库。');
      if(hub.open)hub.close();
      if(desk.open)desk.close();
      if(mountDialog.open)mountDialog.close();
      closePicker();
      if(!editMode)enterEditMode(false);
      presetMenu(s.preset,s);
    }
    // A fixed palette and fresh vector geometry, never a screen capture or plug-in renderer.
    function miniature(doc,page=doc.home){
      const night=['midnight_liquid','graphite','navy_workbench'].includes(doc.theme);
      const accent=({classic_blue:'#366bd9',pine:'#0e896a',ios_liquid:'#8254c6',navy_workbench:'#59beea',
        paper:'#ad622d',minimal:'#177e91',graphite:'#edbb72',midnight_liquid:'#98a3ff'})[doc.theme]||'#4079b8';
      const base=night?'#142738':'#fff',weak=night?'#274052':'#e9eef5',ink=night?'#d5e8f6':'#314863';
      const bar=(x,y,w,h,c=ink,r=1.8,opacity=1)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${c}" rx="${r}" opacity="${opacity}"/>`;
      const loop=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join('');
      const rail=['side','split'].includes(doc.layout)?(doc.layout==='split'?40:55):0;
      let svg=bar(0,0,360,166,night?'#0b1d2e':'#f3f6fa',5)+bar(0,0,360,18,base,3)+bar(10,6,7,7,accent)+bar(20,7,30,4,ink)+
        loop(3,i=>bar(75+36*i,8,22,3,i===page?accent:ink,1,i===page?1:.38))+bar(317,5,33,8,accent);
      if(rail)svg+=bar(0,17,rail,149,base,0)+bar(5,25+Math.min(3,page)*15,rail-10,12,accent,3,.15)+
        loop(4,i=>bar(9,29+i*15,4,4,i===page?accent:ink)+bar(17,30+i*15,rail-26,3,ink,1,.54));
      const left=rail+8,w=352-left;
      let row=[],taken=0,rows=[];
      for(const b of doc.pages[page].slice(0,8)){
        if(taken+b.span>12){rows.push(row);row=[];taken=0;}
        row.push(b);taken+=b.span;
      }
      if(row.length)rows.push(row);
      const weights=rows.map(r=>Math.max(...r.map(b=>({counts:25,filters:16,team:45,status:45,table:53,cards:52})[b.kind]||18)));
      const scale=(139-(rows.length-1)*5)/weights.reduce((a,b)=>a+b,0);
      let y=24;
      rows.forEach((blocks,j)=>{
        const h=scale*weights[j];let x=left;
        for(const b of blocks){
          const bw=(w+5)*b.span/12-5,t=b.kind;
          svg+=bar(x,y,bw,h,b.paint?.whole?.bg||base,3);
          if(t==='counts'&&bw>70)svg+=loop(4,i=>{
            const px=x+4+i*bw/4;
            return bar(px,y+h*.18,bw*.11,h*.11,ink,1,.5)+bar(px,y+h*.45,bw*.105,h*.3,ink,1)+
              loop(5,k=>bar(px+bw*(.128+.017*k),y+h*(.78-.09*((i+k)%4+1)),bw*.012,h*.09*((i+k)%4+1),accent,1,.68));
          });
          else if(t==='team'||t==='status'){
            svg+=bar(x+4,y+h*.1,bw*.27,h*.085,ink,1,.7)+loop(t==='status'?4:5,i=>{
              const pos=y+h*(.27+i*.135);
              return bar(x+4,pos,bw*.18,h*.06,ink,1,.3)+bar(x+bw*.29,pos,bw*.61,h*.08,weak)+
                bar(x+bw*.29,pos,bw*(.58-.095*i),h*.08,accent,1.6,1-i*.11);
            });
          }else if(t==='table'||t==='cards'){
            svg+=bar(x,y,bw,h*.19,b.paint?.head?.bg||weak,2)+loop(6,i=>loop(5,k=>bar(x+bw*(.025+i/6),y+h*(.067+k*.18),
              bw*(.065+.015*((i+k)%4)),h*.06,i===2&&k?accent:ink,1.5,k?.38:.6)));
          }else if(t==='filters')svg+=loop(3,i=>bar(x+bw*(.02+i*.2),y+h*.23,bw*.18,h*.56,weak))+bar(x+bw*.8,y+h*.22,bw*.17,h*.56,accent);
          else svg+=bar(x+3,y+h*.29,bw*.7,h*.11,ink,1,.5)+bar(x+3,y+h*.58,bw*.51,h*.1,ink,1,.27);
          x+=bw+5;
        }
        y+=h+5;
      });
      return `<div class="dh-thumb" style="--tint:${accent}"><svg aria-label="第 ${page+1} 页结构示意" viewBox="0 0 360 166">${svg}</svg></div>`;
    }

    const viaNames={github:'官方样板',relay:'GitHub 中转',team:'团队来源',file:'本机文件',builtin:'内置示例',local:'本机已保存'};
    let importing=false, lastFetch;
    function kitBar(){
      return `<button type="button" class="btn small dh-import-btn" data-hub="sources" aria-controls="dhImport"
        aria-expanded="${importing}">导入 ${glyph('down',14)}</button>`;
    }
    function packTitle(){
      const k=state.kit||state.builtin;
      const kind=state.origin?.via||'local';
      const label=kind==='github'&&lastFetch?.revision===state.revision?lastFetch.label:viaNames[kind];
      return (state.kit?k.name:'内置精选')+' · '+(tab==='home'?k.templates.length+' 套模板':k.samples.length+' 个样板')+
        (tab==='home'&&starters().length?' · 附属库 '+starters().length+' 套':'')+(state.kit?'　'+label:'');
    }
    function importer(){
      const mode=state.origin?.via,team=!!state.connection.peer&&!state.connection.official;
      const via=mode==='relay'||(mode==='team'&&team)?mode:'auto';
      const container=document.createElement('section');
      container.id='dhImport';container.hidden=!importing;
      container.setAttribute('aria-label','导入广场内容');
      container.innerHTML=`<div class="dh-choices">
        <button type="button" data-hub="online" aria-controls="dhNetwork" aria-expanded="false">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.5 17a4.5 4.5 0 0 1-.3-8.9 7 7 0 0 1 13.4 1.2 4 4 0 0 1-.1 7.7M12 11v10m-3.5-3.5L12 21l3.5-3.5"/></svg>
          <b>联网获取</b><small>自动选择可用来源</small></button>
        <label class="dh-file">${glyph('folder',20)}<b>手动导入</b><small>选择本机样板文件</small>
          <input type="file" data-file="kit" aria-label="手动导入" accept=".json,application/json"></label>
        <button type="button" data-hub="kit-tools" aria-controls="dhKitTools" aria-expanded="false" aria-label="更多样板操作" title="更多样板操作">•••</button>
      </div><div id="dhNetwork" hidden>
        <div class="dh-tools"><select aria-label="广场网络渠道" id="dhChannel">
          <option value="auto">官方 · 自动</option><option value="github">仅 GitHub</option><option value="relay">指定中转</option>
          ${team?'<option value="team">团队来源</option>':''}</select>
          <input id="dhRelay" aria-label="中转服务地址" type="url" autocomplete="off" spellcheck="false" maxlength="400"
            placeholder="https://gallery.example.org" value="${esc(state.origin?.relay||'')}">
          <span id="dhSource"></span>${btn('fetch-kit','获取并导入',true)}</div>
        <small id="dhPolicy"></small>
      </div><div id="dhKitTools" class="dh-tools" hidden>
        ${state.kit?btn('unmount','移除当前样板'):btn('mount','使用内置样板')}${btn('kit-file','导出当前样板')}
      </div>`;
      $h('.dh-head').after(container);
      const route=$h('#dhChannel');
      route.value=via;
      route.onchange=()=>{
        const manual=route.value==='relay',privateKit=route.value==='team';
        $h('#dhRelay').hidden=!manual;
        $h('#dhSource').textContent=manual?'':privateKit?state.connection.url:'CanvasDesk-Blocks / main / templates / workbenches.cdkit.json';
        $h('#dhSource').hidden=manual;
        $h('#dhPolicy').textContent=manual?'只向可信中转读取同一份 GitHub 样板。填写服务根地址，无需账号或密钥。':
          privateKit?'使用个人邀请读取团队样板。不会提交项目或草稿。':
          route.value==='auto'?'先连接 GitHub，连接失败时自动尝试 jsDelivr。只下载公开样板。':'只连接 GitHub，成功后离线可用。';
        status.textContent='';
      };
      route.onchange();
    }
    function toggleOptions(button){
      const panel=$h('#'+button.getAttribute('aria-controls')),opening=panel.hidden;
      if(panel.id==='dhImport')importing=opening;
      else for(const other of $h('.dh-choices').querySelectorAll('button')){
        other.setAttribute('aria-expanded','false');
        $h('#'+other.getAttribute('aria-controls')).hidden=true;
      }
      panel.hidden=!opening;
      button.setAttribute('aria-expanded',String(opening));
    }
    const starters=()=>state.project&&typeof studioKit!=='undefined'&&studioKit?.templates||[];
    function kits(){
      const k=state.kit||state.builtin;
      const optional=starters().map((t,i)=>
        '<button type="button" class="dh-card" data-hub="studio" data-i="'+i+'">'+miniature(t.design)+
        '<span><strong>'+esc(t.name)+'</strong><small>附属库 · '+t.titles.length+' 页</small></span>'+
        '<span class="dh-caption">'+esc(t.desc)+'</span></button>').join('');
      paint(packTitle(),kitBar(),`<div class="dh-grid dh-tiles">${optional}${k.templates.map((t,i)=>
        `<button type="button" class="dh-card" data-hub="template" data-i="${i}">
          ${miniature(t.design)}<span><strong>${esc(t.name)}</strong><small>${t.titles.length} 页 · ${layouts[t.design.layout]}</small></span>
          <span class="dh-caption">${esc(t.desc)}</span></button>`).join('')||sub('本次只导入了积木样板。')}</div>`);
      importer();
    }
    let selection;
    function template(item,source){
      selection={item,source};
      const doc=item.design,n=doc.pages.flat().length;
      const sizes=doc.pages.map((blocks,i)=>btn('page',item.titles?.[i]||'页面 '+(i+1),doc.home===i,i)).join('');
      paint(item.name,'',`<div class="dh-two"><div><div id="dhPreview"></div>
        <div class="dh-tools" id="dhPages">${sizes}</div><p class="dh-caption" id="dhParts"></p></div>
        <div class="dh-pane">${sub(item.desc)}<b>${doc.pages.length} 页　${n} 个积木　${layouts[doc.layout]}</b>
        <label>新项目名称<input id="dhName" maxlength="60" value="${esc(item.name.slice(0,60))}"></label>
        <details><summary>SQLite · 共享端口，可调整</summary>
          <label>存储<select id="dhDb"><option value="sqlite">SQLite</option><option value="postgresql">PostgreSQL</option></select></label>
          <label>独立端口<input id="dhPort" type="number" placeholder="留空则使用共享端口" min="1024" max="65535"></label>
        </details>
        <label class="dh-check"><input type="checkbox" id="dhDemo">填入 18 条虚构记录</label>
        ${btn('create',source==='builtin'?'使用内置样板新建':'新建独立项目',true)}
        ${sub('结构示意仅供参考。新建项目使用独立空表，原项目保持不变。')}</div></div>`,true);
      drawPage(doc.home);
    }
    function drawPage(i){
      const doc=selection.item.design;
      $h('#dhPreview').innerHTML=miniature(doc,i);
      $h('#dhParts').textContent=doc.pages[i].map(b=>units[b.kind]).join('　·　');
      $h('#dhPages').querySelectorAll('button').forEach((b,j)=>b.classList.toggle('primary',j===i));
    }
    async function create(){
      const {item,source}=selection;
      const name=$h('#dhName').value.trim(),port=$h('#dhPort');
      if(!name||!port.checkValidity())throw Error('请核对名称和端口。');
      if(trial)await writeTrial();
      if(trial&&trialBlocked||!trial&&dirty&&!await flushCanvas())throw Error('请先保留当前画布。');
      if(source==='builtin'){
        const {revision}=await write('mount',{kit:'builtin'});
        state.revision=revision;state.kit=state.builtin;selection.source='kit';
      }
      const gallery=source==='studio'?{studio:item,version:studioKit.revision}:
        source==='shared'?{design:item.design}:{kit:item.id};
      const result=await call({op:'create',project:{gallery,confirm:true,name,revision:state.revision,
        engine:$h('#dhDb').value,port:port.value?Number(port.value):null,demo:$h('#dhDemo').checked}});
      if(trial){trialLeaving=true;clearTimeout(trialTimer);}
      location.assign(result.url+'edit');
    }
    function samples(){
      const list=(state.kit||state.builtin).samples;
      const groups=[...new Set(list.map(family))],available=activePresetVersions();
      paint(packTitle(),kitBar(),`<div class="dh-tools dh-filter">
        <input placeholder="查找样板" type="search" id="dhFind" aria-label="查找样板">
        <select aria-label="积木分类" id="dhFamily"><option value="">全部分类</option>${groups.map(n=>`<option>${esc(n)}</option>`).join('')}</select>
        ${btn('manage','组件管理')}</div><div class="dh-grid dh-many" id="dhSamples"></div>`);
      importer();
      function filter(){
        const category=$h('#dhFamily').value,term=$h('#dhFind').value.toLowerCase().trim();
        $h('#dhSamples').innerHTML=list.map((s,i)=>{
          const f=family(s),ok=available[s.preset]===s.version;
          if(!presetListed(s.preset)||(category&&f!==category)||![s.name,s.desc,f,s.preset].join(' ').toLowerCase().includes(term))return '';
          return `<button data-hub="sample" data-i="${i}" class="dh-card"><small>${esc(f)} · ${s.span} 栅格</small>
            <strong>${esc(s.name)}</strong><span class="dh-caption">${esc(s.desc)}</span>
            <em>${!state.kit?'使用内置样板 ›':ok?'配置预设 ›':'需挂载进阶库 ›'}</em></button>`;
        }).join('')||sub('没有匹配的样板。');
      }
      $h('#dhFind').oninput=$h('#dhFamily').onchange=filter;
      filter();
    }
    function referenceList(){
      const saved=state.refs.map(r=>[r.name,'个人收藏',r.url]);
      return saved.concat(state.references.filter(([, ,url])=>!saved.some(r=>r[2]===url)));
    }
    function refs(){
      const list=referenceList();
      paint('设计参考',btn('new-ref','＋ 添加网址',true),
        `<div class="dh-grid dh-many">${list.map(([name,type,url],i)=>
          `<section class="dh-card"><small>${esc(type)}</small><strong>${esc(name)}</strong>
            <span class="dh-caption">${esc(new URL(url).hostname)}</span><div class="dh-tools">
            ${btn('visit','打开 ↗',false,i)}${btn('copy','复制链接',false,i)}
            ${i<state.refs.length?btn('forget','移除',false,i):''}</div></section>`).join('')}</div>`);
    }
    function connection(){
      const c=state.connection;
      if(c.official){
        paint('官方收件箱','',`<section class="dh-pane"><b>${esc(c.url)}</b>
          ${sub('本机自动生成匿名身份。无需 GitHub 账号。可在「我的提交」查看回执、审核结果和撤回自己的投稿。')}
          ${sub('仅发送你确认的脱敏稿件。断网后会用原稿重试。设计需复检和人工通过才可展示。')}
          ${btn('inbox','查看提交',true)}</section>`,true);
        return;
      }
      paint('团队投稿连接','',`<section class="dh-pane">
        <b>${esc(c.url||'当前仅使用本机')}</b>
        ${sub(c.error||'离线可以浏览样板、创建项目、保存草稿和交换脱敏文件。连接团队后，投稿先交给管理员审核。')}
        ${sub('由管理员提供个人邀请文件。将它放在用户主目录的 .canvasdesk 文件夹，命名为 community.json，再重新打开广场。不要把邀请文件当作投稿上传。')}
        ${sub('团队收件与广场下载分开。要设置 GitHub 中转，在「工作台模板 → 导入 → 联网获取」中选择指定中转。')}
        ${c.peer?btn('inbox','检查连接与权限',true):''}</section>`,true);
    }
    function referenceForm(){
      paint('收藏参考网站','',`<div class="dh-pane">
        <label>名称<input id="dhRef" maxlength="36" placeholder="例如，移动端表格"></label>
        <label>公开网址<input id="dhUrl" maxlength="400" placeholder="https://"></label>
        ${sub('仅保存在本机。请去掉查询参数和个人凭据。')}${btn('save-ref','保存收藏',true)}</div>`,true);
    }
    function download(file,mime,data){
      const a=document.createElement('a');
      a.href=URL.createObjectURL(new Blob([data],{type:mime}));a.download=file;a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
    }
    function fileJSON(file,value){
      download(file,'application/json',JSON.stringify(value,null,2));
    }
    async function copy(text){
      try{await navigator.clipboard.writeText(text);status.textContent='已复制';}
      catch{prompt('复制以下内容',text);}
    }

    // Rebuild a shareable shape in memory. Never stringify the page, form values, model or DOM.
    function shape(scope,imported){
      const selected=scope.startsWith('one-')?scope.slice(4):null;
      const pages=imported?[imported]:scope==='current'?[activeSchema()]:appMenu().filter(m=>!m.hidden&&(!selected||m.id===selected))
        .map(m=>m.id===curPageId?activeSchema():publishedPages[m.id]).filter(Boolean);
      const gap=projectSpacing()||{x:12,y:12};
      const clamp=(n,a,b,def)=>Number.isFinite(n)?Math.min(b,Math.max(a,Math.round(n))):def;
      const colors=(obj,regions)=>{
        const result={};
        for(const name of regions){
          const row={};
          for(const k of ['text','bg','edge']){
            const v=obj?.[name]?.[k];
            if(typeof v==='string'&&/^#[0-9a-f]{6}(?:[0-9a-f]{2})?$/i.test(v))row[k]=v;
          }
          if(Object.keys(row).length)result[name]=row;
        }
        return result;
      };

      const at=pos=>{
        const round=n=>Math.round(n*1000)/1000;
        const out={x:round(pos.x),width:round(pos.width),y:round(pos.y)};
        if(pos.minHeight)out.minHeight=round(pos.minHeight);
        return out;
      };
      const frames=pages.map(page=>{
        const visible=page.blocks.filter(b=>b.visible!==false),groups=[];
        for(const g of page.blockGroups||[]){
          const members=[],weights=[];
          g.members.forEach((id,i)=>{
            const ix=visible.findIndex(b=>b.id===id);
            if(ix>=0){members.push(ix);weights.push(Math.round((g.weights?.[i]||1)*1000)/1000);}
          });
          if(members.length<2)continue;
          const group={members,weights,axis:g.axis,span:g.span||12,view:g.groupView||'inline',strip:!!g.strip};
          const pos=blockPlacement(page,g.id,'g:');
          if(pos)group.at=at(pos);
          groups.push(group);
        }
        const frame={groups,paint:colors(pageColors(page),['canvas','nav','heading','header','footer'])};
        if(page.canvasInsets)frame.insets=Object.fromEntries(pageSides.map(k=>[k,clamp(page.canvasInsets[k],0,4096,0)]));
        return frame;
      });
      return {v:1,frames,layout:appConfig.layout||'side',theme:appConfig.theme||'classic_blue',
        home:Math.max(0,pages.findIndex(p=>p.id===appConfig.home)),gap:[clamp(gap.x,0,32,12),clamp(gap.y,0,32,12)],
        pages:pages.map(page=>{
          const blocks=page.blocks.filter(b=>b.visible!==false);
          return blocks.map(b=>{
            const c=b.config||{};
            const kind=b.type==='fin-grid'?(c.recordView==='cards'?'cards':'table'):
              b.type==='toolbar'?'filters':b.type==='kpi-group'?'counts':b.type==='text-block'?'note':
              ['chart-deck','mini-chart'].includes(b.type)?(c.groupBy==='team'?'team':'status'):'placeholder';
            const unit={kind,span:clamp(b.span,1,12,12)};
            if(b.type==='fin-grid'){
              if(TABLE_PRESETS.some(t=>t.id===c.tablePreset)&&!/^T1[1-4]$/.test(c.tablePreset))unit.skin=c.tablePreset;
              if(['compact','comfortable','standard'].includes(c.density))unit.density=c.density;
              unit.height=clamp(c.height,100,2400,350);
            }else if(['team','status','filters','counts'].includes(kind)){
              if(['team','status'].includes(kind)&&['sum','count','avg'].includes(c.agg))unit.agg=c.agg;
              const target=c.targetTableId||c.controls?.find(v=>v.targetTableId)?.targetTableId;
              const i=blocks.findIndex(t=>t.id===target&&t.type==='fin-grid');
              if(i>=0)unit.target=i;
            }

            if(kind==='filters'&&Array.isArray(c.controls)){
              unit.controls=c.controls.map(control=>{
                const item={mode:control.fieldPicker?'field':control.kind==='button'&&control.action==='clearFilter'?'reset':presetOf(control),
                  zone:['row1-left','row1-right','row2-left','row2-right','more'].includes(control.zone)?control.zone:'row1-left'};
                if(Number.isFinite(control.width))item.width=clamp(control.width,24,960,144);
                if(control.kind==='search'&&control.fieldFrom){
                  const i=blocks.findIndex(b=>b.type==='toolbar'&&b.config?.controls?.some(p=>p.id===control.fieldFrom&&p.fieldPicker));
                  if(i>=0)item.from=[i,blocks[i].config.controls.findIndex(p=>p.id===control.fieldFrom)];
                }
                return item;
              });
            }
            if(kind==='counts'&&c.cards?.length)unit.slots=c.cards.length;
            const pos=blockPlacement(page,b.id);
            if(pos)unit.at=at(pos);
            const style={};
            for(const [k,spec] of Object.entries(blockProperties)){
              if(!spec.appearance||spec.part!=='self'||k==='density')continue;
              const n=c[k];
              if(spec.choices?.includes(n)||(spec.integer&&Number.isInteger(n)&&n>=spec.integer[0]&&n<=spec.integer[1]))style[k]=n;
            }
            if(Object.keys(style).length)unit.style=style;
            const paint=colors(b.paint,['whole','title','head','rows','base','sum','actions','tools','foot',...Object.keys(chartColors)]);
            if(Object.keys(paint).length)unit.paint=paint;
            return unit;
          });
        })};
    }
    function toneMap(values){
      if(!values)return '';
      const canvas=document.createElement('canvas');
      canvas.width=32;canvas.height=18;
      const g=canvas.getContext('2d');
      values.forEach((n,i)=>{g.fillStyle=tones[n];g.fillRect(i%32,Math.floor(i/32),1,1);});
      return `<img alt="截图配色轮廓" class="dh-tones" src="${canvas.toDataURL()}">`;
    }
    async function outline(file){
      if(!file||file.size>8*1024*1024||!['image/jpeg','image/png','image/webp'].includes(file.type))
        throw Error('请选择 8 MB 以内的 PNG、JPEG 或 WebP。');
      const bitmap=await createImageBitmap(file);
      const canvas=document.createElement('canvas');
      canvas.width=32;canvas.height=18;
      const g=canvas.getContext('2d',{willReadFrequently:true});
      g.fillStyle='#fff';g.fillRect(0,0,32,18);
      try{g.drawImage(bitmap,0,0,32,18);}finally{bitmap.close();}
      const pixels=g.getImageData(0,0,32,18).data;
      const rgb=tones.map(t=>t.slice(1).match(/../g).map(n=>parseInt(n,16)));
      return Array.from({length:576},(_,i)=>{
        const errors=rgb.map(t=>t.reduce((sum,n,k)=>sum+(pixels[4*i+k]-n)**2,0));
        return errors.indexOf(Math.min(...errors));
      });
    }
    let draft,approved,outlineData,retained,changes=false;
    function compose(doc){
      changes=!!doc;
      retained=doc?.design;outlineData=doc?.tones;
      const kind=doc?.kind||'template';
      paint(doc?'编辑副本':'投稿与反馈','',`<div class="dh-two"><div class="dh-pane" id="dhForm">
        <label>提交类型<select id="dhType">${Object.entries(kinds).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>
        <label>标题<input id="dhTitle" maxlength="72" value="${esc(doc?.title||'')}" placeholder="简短说明用途或问题"></label>
        <label id="dhBranch">已有的公开分支<input maxlength="120" id="dhHead" placeholder="feature/filters" value="${esc(doc?.head||'')}"></label>
        <label>说明<textarea id="dhNote" maxlength="2600" rows="6" placeholder="写下操作、当前结果和期望效果。请移除真实名称、业务数值及联系方式。">${esc(doc?.note||'')}</textarea></label>
        <div id="dhContribution" class="dh-tools">${loadFile('导入组合或样板','contribute','.cdgroup.json,.cdkit.json,application/json')}<small>仅提取匿名结构</small></div>
        <label>页面结构<select id="dhScope">${retained?'<option value="retain">保留原稿的匿名结构</option>':''}
          <option value="current">当前页面</option><option value="all">全部可见页面</option>
          ${appMenu().filter(m=>!m.hidden&&m.id!==curPageId).map(m=>`<option value="one-${esc(m.id)}">单页 · ${esc(m.label)}</option>`).join('')}
          <option value="none">不附页面</option></select></label>
        <div class="dh-tools">${btn('preview','检查投稿内容',true)}${btn('quick','保存本机草稿')}</div>
        </div><div class="dh-pane"><b>投稿前先本机清理</b>
        ${sub('保留可见布局、组合、控件形态和配色。清除数据、原始文案、字段、代码和数据源。特殊积木保留为占位，业务动作需重新配置。')}
        ${sub('可以粘贴一张截图。原图不保存、不上传，仅生成 32 × 18 的配色轮廓。')}
        <div class="dh-tools">${loadFile('选择截图','image','image/png,image/jpeg,image/webp')}${btn('clear-image','移除配色')}</div>
        <div id="dhOutline"></div>
        ${sub('提交前可请 AI 整理文字，需单独确认。敏感信息请勿填入标题或说明。')}</div></div>`,true);
      $h('#dhType').value=kind;
      function update(){
        const val=$h('#dhType').value;
        $h('#dhBranch').hidden=val!=='pr';
        $h('#dhContribution').hidden=val!=='template';
        const sel=$h('#dhScope');
        sel.querySelector('[value=none]').disabled=val==='template';
        sel.value=val==='template'?(retained?'retain':'current'):'none';
      }
      update();$h('#dhType').onchange=update;
      $h('#dhForm').oninput=()=>changes=true;
      $h('#dhOutline').innerHTML=toneMap(outlineData);
    }
    async function attach(file){
      outlineData=await outline(file);changes=true;
      $h('#dhOutline').innerHTML=toneMap(outlineData);
    }
    async function previewForm(quick){
      const kind=$h('#dhType').value,scope=$h('#dhScope').value;
      const doc={kind,title:$h('#dhTitle').value,note:$h('#dhNote').value};
      if(kind==='pr')doc.head=$h('#dhHead').value;
      if(scope.startsWith('import-'))doc.design=$h('#dhScope').selectedOptions[0].design;
      else if(scope!=='none')doc.design=scope==='retain'?retained:shape(scope);
      if(outlineData)doc.tones=outlineData;
      await inspect(doc);
      if(quick)await save();
    }
    function preview(doc){
      const d=doc.design;
      return `<div class="dh-pane dh-preview">
        ${d?miniature(d):''}
        ${d?`<b>${d.pages.length} 页 · ${d.pages.flat().length} 个积木 · ${layouts[d.layout]}</b>
          ${sub(d.pages.map((row,i)=>'第 '+(i+1)+' 页　'+row.map(b=>units[b.kind]).join(' / ')).join('\n'))}`:''}
        ${toneMap(doc.tones)}
        ${!d&&!doc.tones?sub('纯文字，未附页面或截图。'):''}
        <details><summary>核对完整的脱敏文件</summary><pre>${esc(JSON.stringify(doc,null,2))}</pre></details>
        </div>`;
    }
    function textDoc(doc){
      return `<div class="dh-pane"><small>${kinds[doc.kind]}</small><strong>${esc(doc.title)}</strong>
        ${doc.head?sub('分支　'+doc.head):''}<p>${esc(doc.note)}</p></div>`;
    }
    async function inspect(doc,id){
      const clean=await call({op:'preview',doc});
      draft={...clean,id};changes=!id;
      paint(id?'本机草稿':'检查投稿内容','',`<div class="dh-two"><div>${textDoc(clean.doc)}
        <div class="dh-pane">
          <details><summary>查看 AI 将收到的文字</summary><pre>${esc(JSON.stringify(clean.input,null,2))}</pre></details>
          <div class="dh-tools"><select id="dhProvider" aria-label="起草模型">
            <option value="cli">${state.demo?'模拟 AI':'本机 CLI'}</option>${state.project?'<option value="api">项目模型 API</option>':''}</select>
            ${btn('ai','AI 检查并起草')}</div><div id="dhAi"></div></div>
        <div class="dh-tools">${btn('edit-doc','修改文字')}${btn('export','导出脱敏稿')}${clean.doc.kind!=='template'?btn('local-md','导出 Markdown'):''}${id&&clean.doc.kind==='template'?btn('local-reuse','从草稿新建'):''}
        ${id?(state.connection.peer?btn('send',state.connection.official?(state.pending?.includes(id)?'立即重试':'提交到官方'): '提交到团队',true):btn('connection','离线交付说明')):btn('save','保存并继续',true)}</div>
        ${sub('请检查文字与配色，确认不含内部信息。仅通过复检与人工审核的设计可以展示。')}</div>
        ${preview(clean.doc)}</div>`,true);
    }
    async function save(){
      const {id}=await write('save',{doc:draft.doc});changes=false;
      await refresh();await inspect(draft.doc,id);
      status.textContent='已保存在本机';
    }
    async function suggest(){
      const provider=$h('#dhProvider').value;
      if(!confirm('已核对 AI 将收到的内容？仅发送已清理的标题、描述和页面类型摘要给'+
        (state.demo?'本机模拟模型':provider==='cli'?'本机 CLI 配置的模型':'当前项目配置的模型 API')+'。不会提交稿件。'))return;
      const r=await call({op:'ai',doc:draft.doc,provider,confirm:true});
      approved=r.suggested;
      $h('#dhAi').innerHTML=`<b>${r.verdict==='pass'?'建议稿':'请人工核对'}</b>${sub(r.reason)}
        <strong>${esc(approved.title)}</strong><p>${esc(approved.note)}</p>${btn('adopt','采用建议并预览')}`;
    }

    let scope='mine',remoteDoc=null,remoteRows=[];
    function localDrafts(){
      return `<div class="dh-list">${state.drafts.map(({doc,id},i)=>
        `<div><button data-hub="draft" data-i="${i}"><small>${kinds[doc.kind]}${state.pending?.includes(id)?' · 待发送':''}</small><b>${esc(doc.title)}</b></button>
          ${state.pending?.includes(id)?btn('cancel-send','停止重试',false,i):''}
          ${btn('remove','删除',false,i)}</div>`).join('')||sub('尚无草稿。可以从当前项目投稿，或导入脱敏稿。')}</div>`;
    }
    function submissions(){
      paint('本机草稿 · '+state.drafts.length,loadFile('导入脱敏稿','doc')+
        (state.connection.peer?btn('inbox',state.connection.official?'查看投稿进度':'查看团队提交',true):btn('connection','连接说明')),localDrafts()+
        sub(state.pending?.length?'网络恢复后会重试已确认的稿件。停止重试不会撤回已收到的稿件。':'草稿保存在项目数据目录，未确认的内容不会上传。'));
    }
    function localDesigns(){
      tab='showcase';scope='local';
      const items=state.drafts.map(({doc},i)=>doc.kind!=='template'?'':`<button type="button" class="dh-card" data-hub="draft" data-i="${i}">
        ${miniature(doc.design)}<span><strong>${esc(doc.title)}</strong><small>${doc.design.pages.length} 页 · 未共享</small></span></button>`).join('');
      paint('本机设计 · 未共享',loadFile('导入脱敏稿','doc')+(state.connection.peer?btn('community',state.connection.official?'社区作品':'团队作品'):btn('connection','连接说明')),
        items?'<div class="dh-grid dh-tiles">'+items+'</div>':sub('在「投稿与反馈」保存工作台设计，或导入脱敏稿。即使没有网络，也能在这里预览并新建副本。'));
    }
    async function feed(next,before){
      if(!state.submissions&&next!=='showcase')return show('home');
      if(next==='showcase'&&!state.connection.peer)return localDesigns();
      let info;
      try{info=await remote('list',{scope:next,...(before?{before}:{})});}
      catch(error){
        if(next==='showcase'){
          if(state.submissions)localDesigns();
          else {scope='showcase';paint('作品广场',btn('reload','刷新'),sub('暂时无法连接，请稍后刷新。'));}
        }
        throw error;
      }
      reviewer=info.reviewer;identity=info.actor;scope=next;
      tab=scope==='showcase'?'showcase':scope==='mine'?'mine':'review';
      const review=tab==='review';
      remoteRows=before?remoteRows.concat(info.entries):info.entries;
      paint(({showcase:state.connection.official?'社区作品':'团队作品',mine:'已提交',review:'等待审核',history:'处理记录'})[scope],
        (review?btn('queue','待处理',scope==='review')+btn('history','已处理',scope==='history'):
          scope==='mine'?btn('back','本机草稿'):state.submissions?btn('local-gallery','本机设计'):'')+btn('reload','刷新'),
        `<div class="${scope==='showcase'?'dh-grid dh-tiles':'dh-list'}">${remoteRows.map((r,i)=>{
          const t=new Date(r.created*1000).toLocaleDateString();
          return scope==='showcase'?`<button class="dh-card" data-hub="detail" data-i="${i}">
            ${r.preview?miniature(r.preview):''}<span><strong>${esc(r.title)}</strong><small>${t}</small></span></button>`:
            `<div><button data-hub="detail" data-i="${i}"><small>#${Number(r.id)} · ${esc(kinds[r.kind])}</small><b>${esc(r.title)}</b>
            <small>${state.connection.official?'':esc(states[r.state])+'　'}${t} ›</small>${progress(r)}</button></div>`;
        }).join('')||sub(scope==='showcase'?'暂无已展示的设计。':'暂无记录。')}</div>
        ${info.more?btn('more','继续加载'):''}${state.submissions?sub('当前身份　'+identity+(reviewer?' · 审核员':'')):''}`);
    }
    function progress(r){
      if(!state.connection.official)return '';
      const ended=['returned','withdrawn'].includes(r.state),accepted=['done','featured'].includes(r.state);
      const labels=['已收件','AI 复检','人工审核',states[r.state]||'待处理'];
      const passed=[true,r.verdict==='pass',accepted,accepted];
      return '<div class="dh-progress" role="list">'+labels.map((name,i)=>
        `<span role="listitem" class="${passed[i]?'ok':ended?'stop':''}" aria-label="${esc(name)} · ${passed[i]?'完成':'未完成'}">${esc(name)}</span>`).join('')+'</div>';
    }
    function destination(r){
      if(!state.connection.official)return '';
      const reviewing=r.reviewer&&!r.mine, work=r.doc.kind==='template';
      const items=r.duplicates?.map(item=>'#'+Number(item.id)+' '+(states[item.state]||'')).join('、');
      const related=reviewing&&items?sub('相同标题　'+items):'';
      if(r.number){
        const label=({open:'进行中',closed:'已关闭',merged:'已合并'})[r.upstream]||'待同步';
        return related+`<div class="dh-pane"><b>${esc(r.repo)} #${Number(r.number)} · ${label}</b>${r.mine||r.reviewer?btn('sync','同步状态'):''}</div>`;
      }
      if(!reviewing)return '';
      if(!r.connected)return related+sub('官方收件箱 · GitHub 写入未开启');
      if(r.delivery==='sending')return related+sub('正在核对公开提交，请勿重复创建。')+btn('reconcile','核对 GitHub 回执');
      if(r.verdict!=='pass'||r.state!==(work?'featured':'waiting'))return related;
      const label=work?'提交匿名样板 PR':r.doc.kind==='pr'?'创建草稿 PR':'创建 Issue';
      return related+`<div class="dh-pane">${sub('仅向已授权的公开仓库 '+r.repo+' 提交，合并需另行审核。')}${btn('publish',label)}</div>`;
    }
    async function repositoryAction(op){
      const r=remoteDoc;
      if(op==='publish'&&!confirm('确认向 '+r.repo+' 公开已核对的标题和说明？样板只提交匿名结构，PR 只建草稿，不自动合并。'))return;
      await remote(op,{id:r.id,confirm:true});await detail(r.id);
    }
    async function detail(id){
      const r=await remote('detail',{id});
      remoteDoc=r;
      const {doc,state:phase}=r,review=r.reviewer&&!r.mine;
      const pending=phase==='waiting',featured=phase==='featured',work=doc.kind==='template';
      const share=work&&featured;
      const queue=review&&(pending||featured);
      const meta=(work||state.connection.official)&&pending?(r.verdict==='pass'?' · AI 已复检':r.verdict==='review'?' · AI 建议退回':' · 尚未复检'):'';
      const actions=(share?btn('reuse','用此设计新建',true):'')+
        (r.mine&&(pending||featured)&&!r.delivery?btn('withdraw','撤回'):'')+
        (r.mine&&['returned','withdrawn'].includes(phase)?btn('resubmit','修改后重新投稿'):'');
      paint('#'+id+'　'+states[phase]+meta,btn('reload','‹ 返回列表'),
        `<div class="dh-two"><div>${state.submissions?progress(r):''}${textDoc(doc)}${state.submissions?destination(r):''}
          ${review&&r.author?sub('投稿代号　'+r.author):''}
          ${r.remark?sub('处理意见　'+r.remark):''}<div class="dh-tools">${actions}</div>
          ${queue?`<div class="dh-pane"><label>处理意见<textarea id="dhRemark" maxlength="320" rows="3" placeholder="退回时请填写修改建议"></textarea></label>
            <div class="dh-tools">${(work||state.connection.official)&&pending?btn('check',state.connection.official?'AI 复检':'收件端 AI 复检'):''}${btn('return',featured?'下架':'退回')}
              ${work?(pending&&r.verdict==='pass'?btn('feature','审核通过并展示',true):''):btn('resolve','标记已处理',true)}</div></div>`:''}
          ${!work&&!state.connection.official&&(r.reviewer||r.mine)?`<div class="dh-pane"><b>人工提交到公开仓库</b>
          ${sub('请复核文字后自行提交。实际 PR 需要已有公开分支。未配置仓库时可离线导出正文。')}
          <div class="dh-tools">${btn('markdown','导出 Markdown')}${btn('copy-draft','复制正文')}${state.connection.repo?btn('github','打开 GitHub ↗'):''}</div></div>`:''}
        </div>${preview(doc)}</div>`);
    }
    async function decide(op){
      const id=remoteDoc.id;
      if(op==='check'){
        if(!confirm(state.connection.official?'使用本机审核 CLI 复检脱敏摘要？只向收件箱返回审核结论。':'请先核对文字。确认由收件端调用其配置的 CLI 模型，检查当前投稿的清理文字和匿名结构摘要？'))return;
        const result=await remote('inspect',{id,confirm:true});
        await detail(id);
        status.textContent=result.reason;
        return;
      }
      if(op==='withdraw'){
        if(!confirm('确认撤回这份投稿？已创建的独立副本不受影响。'))return;
        await remote('withdraw',{id,confirm:true});
      }else{
        const nextState={return:'returned',feature:'featured',resolve:'done'}[op],remark=$h('#dhRemark').value.trim();
        if(nextState==='returned'&&!remark)throw Error('请先填写退回原因。');
        if(!confirm(nextState==='featured'?(state.connection.official?'确认无敏感信息并公开展示匿名工作台？':'已人工确认不含敏感内容？将向团队全体成员展示这份工作台设计。'):'确认处理这份投稿并将意见反馈给作者？'))return;
        await remote('decide',{id,state:nextState,remark,confirm:true});
      }
      await feed(scope);
    }
    async function send(){
      const official=state.connection.official;
      if(official&&!confirm('确认将已核对的脱敏稿件发送至 '+state.connection.url+'？仅审核员可查看和复检，设计获批后会公开展示。断网时自动重试，未包含原始项目或截图。'))return;
      if(!official&&!confirm('确认将核对后的稿件提交到 '+state.connection.url+'？团队审核员可查看，设计将在收件端另行调用模型复检。不会发送至 GitHub。'))return;
      const receipt=await write('send',{id:draft.id,peer:state.connection.peer});
      await refresh();tab='mine';scope='mine';
      if(receipt.queued){submissions();status.textContent='待发送 · 联网后自动重试';return;}
      try{await detail(receipt.id);}
      catch{ submissions(); }
      status.textContent=(official?'官方已收件 · #':'团队已收件 · #')+receipt.id;
    }
    function handoff(action){
      const d=action==='local-md'?draft.doc:remoteDoc.doc;
      if(action==='github'){
        const path=d.kind==='pr'?'compare/main...'+d.head:'issues/new';
        if(confirm('即将用浏览器打开 https://github.com/'+state.connection.repo+'/'+path+'。不会自动发送标题、正文或附件。继续？'))
          return remote('repository',{id:remoteDoc.id,confirm:true});
        return;
      }
      const md=['# '+d.title,'',kinds[d.kind],d.head?'来源分支　'+d.head:'','',d.note].join('\n');
      if(action==='copy-draft')return copy(md);
      download('canvasdesk-'+d.kind+'.md','text/markdown;charset=utf-8',md);
    }

    function discard(){
      if(changes&&!confirm('尚未保存这份投稿，确认离开？'))return false;
      changes=false;return true;
    }
    async function show(k){
      if(!visibleTab(k))k='home';
      tab=k;remoteDoc=null;
      if(tab==='mine')await refresh();
      if(tab==='showcase'||tab==='review')return feed(tab);
      ({home:kits,samples,refs,mine:submissions})[k]();
    }
    async function mount(kit,channel){
      if(state.kit&&!confirm(channel||kit?'替换当前样板？已创建的项目和积木保持不变。':'移除当前样板并恢复内置预览？已创建的内容保持不变。'))return;
      let note;
      if(channel){
        const {via,revision}=await write('import-network',channel);
        const label={github:'GitHub 直连',cdn:'jsDelivr 加速',cache:'本地缓存',stale:'本地缓存'}[via];
        lastFetch=label?{revision,label}:null;
        note={cache:'暂时离线 · 继续使用本地内容',builtin:'暂时离线 · 继续使用内置样板',
          stale:'镜像与已保存的版本不同，已保留本地样板。'}[via];
      }else await write('mount',{kit});
      await refresh();importing=false;
      if(editMode)renderStudioBody();
      await show(tab);
      status.textContent=note||(state.kit?'已导入 · 离线可用':'已恢复内置预览');
    }
    async function pick(input){
      const f=input.files[0];input.value='';
      if(!f)return;
      if(input.dataset.file==='image')return attach(f);
      if(f.size>360*1024)throw Error('文件超过 360 KB，请精简后再选。');
      let doc;
      try{doc=JSON.parse(await f.text());}catch{throw Error('请选择有效 JSON 文件。');}
      if(input.dataset.file==='contribute'){
        let choices;
        if(doc?.kind==='composition'){
          const {parts}=await checkGroupFile(doc);
          const design=shape('current',{blocks:parts.blocks,blockGroups:[parts.group]});
          if(design.pages[0].some(b=>b.kind==='placeholder'))throw Error('含未开放的积木。请用公开分支提交实现，勿上传代码包。');
          choices=[{design,name:'组合结构'}];
        }else{
          if(doc?.format!=='canvasdesk.studio-1'||!Array.isArray(doc.templates)||!doc.templates.length||doc.templates.length>48)
            throw Error('请选择 .cdgroup.json 或含工作台的 .cdkit.json 文件。');
          choices=doc.templates;
        }
        const design=choices[0]?.design;
        if(!design)throw Error('样板缺少结构。');
        await call({op:'preview',doc:{kind:'template',title:'结构预检',note:'仅在本机校验',design}});
        const selector=$h('#dhScope');
        selector.querySelectorAll('[value^="import-"]').forEach(option=>option.remove());
        selector.prepend(...choices.map((item,i)=>{
          const option=new Option('导入 · '+(typeof item?.name==='string'?item.name.slice(0,36):'样板 '+(i+1)),'import-'+i);
          option.design=item?.design;
          return option;
        }));
        selector.value='import-0';changes=true;
        status.textContent='已提取 '+choices.length+' 套 · 在页面结构中选择，确认前请预览';return;
      }
      if(input.dataset.file==='kit'){
        if(!doc||typeof doc!=='object'||Array.isArray(doc))throw Error('请导入有效的 .cdkit.json 样板文件。');
        return mount(doc);
      }
      return inspect(doc);
    }
    async function action(button){
      const {hub:key,i,key:next}=button.dataset;
      const url=['copy','visit','forget'].includes(key)?referenceList()[i]?.[2]:null;
      const pack=state?.kit||state?.builtin;
      if(['close','tab','back','connection','compose'].includes(key)&&!discard())return;
      switch(key){
        case 'close':hub.close();break;
        case 'tab':return show(next);
        case 'back':return show(tab);
        case 'sources':case 'online':case 'kit-tools':return toggleOptions(button);
        case 'fetch-kit':{
          const via=$h('#dhChannel').value,channel={via};
          if(via==='relay'){
            channel.relay=$h('#dhRelay').value.trim();
            if(!channel.relay){$h('#dhRelay').focus();throw Error('请填写中转服务地址。');}
          }
          if(via==='team')channel.peer=state.connection.peer;
          return mount(null,channel);
        }
        case 'mount':return mount('builtin');
        case 'unmount':return mount(null);
        case 'kit-file':return fileJSON('canvasdesk.cdkit.json',pack);
        case 'studio':return template(starters()[i],'studio');
        case 'template':return template(pack.templates[i],state.kit?'kit':'builtin');
        case 'page':return drawPage(Number(i));
        case 'create':return create();
        case 'sample':{
          if(!state.kit)await mount('builtin');
          const s=state.kit.samples[i];
          if(activePresetVersions()[s.preset]===s.version)return useSample(s);
          status.textContent='请从组件管理挂载进阶库，再配置此样板。';
          break;
        }
        case 'manage':
          hub.close();if(desk.open)desk.close();
          if(!mountDialog.open)openMountManager();
          break;
        case 'new-ref':return referenceForm();
        case 'save-ref':
          await write('add-ref',{ref:{name:$h('#dhRef').value.trim(),url:$h('#dhUrl').value.trim()}});
          await refresh();return refs();
        case 'forget':
          if(!confirm('移除此收藏？'))return;
          await write('remove-ref',{url});await refresh();return refs();
        case 'copy':return copy(url);
        case 'visit':
          if(confirm('用浏览器打开外部网站？\n'+url))await call({op:'open',url,confirm:true});
          break;
        case 'compose':tab='mine';return compose();
        case 'preview':return previewForm(false);
        case 'quick':return previewForm(true);
        case 'clear-image':outlineData=null;$h('#dhOutline').replaceChildren();changes=true;break;
        case 'edit-doc':return compose(draft.doc);
        case 'ai':return suggest();
        case 'adopt':return inspect(approved);
        case 'save':return save();
        case 'draft':{const d=state.drafts[i];return inspect(d.doc,d.id);}
        case 'publish':case 'sync':case 'reconcile':return repositoryAction(key);
        case 'cancel-send':
          if(!confirm('停止重试并保留草稿？已收件的投稿请到投稿进度里撤回。'))return;
          await write('cancel-send',{id:state.drafts[i].id});await refresh();return submissions();
        case 'remove':
          if(!confirm('删除本机草稿？'))return;
          await write('remove',{id:state.drafts[i].id});await refresh();return submissions();
        case 'local-reuse':
          if(!discard())return;
          return template({name:draft.doc.title,desc:draft.doc.note,design:draft.doc.design},'shared');
        case 'export':return fileJSON('canvasdesk.submission.json',draft.doc);
        case 'send':return send();
        case 'connection':return connection();
        case 'local-gallery':return localDesigns();
        case 'community':return feed('showcase');
        case 'inbox':return feed('mine');
        case 'queue':return feed('review');
        case 'history':return feed('history');
        case 'reload':return feed(scope);
        case 'more':return feed(scope,remoteRows.at(-1).id);
        case 'detail':return detail(remoteRows[i].id);
        case 'return':case 'resolve':case 'feature':case 'withdraw':case 'check':return decide(key);
        case 'reuse':return template({name:remoteDoc.doc.title,desc:remoteDoc.doc.note,design:remoteDoc.doc.design},'shared');
        case 'resubmit':tab='mine';return compose(remoteDoc.doc);
        case 'copy-draft':case 'github':case 'local-md':case 'markdown':return handoff(key);
      }
    }
    hub.addEventListener('cancel',e=>{if(busy||!discard())e.preventDefault();});
    hub.addEventListener('close',()=>{
      main.replaceChildren();changes=false;draft=approved=outlineData=selection=retained=remoteDoc=null;
      remoteRows=[];state=null;reviewer=false;
    });
    hub.addEventListener('keydown',e=>e.stopPropagation());
    hub.addEventListener('click',e=>{
      const button=e.target.closest('button[data-hub]');
      if(button)perform(()=>action(button));
    });
    hub.addEventListener('change',e=>{
      if(e.target.dataset.file)perform(()=>pick(e.target));
    });
    hub.addEventListener('paste',e=>{
      if(!$h('#dhForm')||!e.clipboardData?.files?.length)return;
      e.preventDefault();perform(()=>attach(e.clipboardData.files[0]));
    });
    entry($('#mountGroup')?.parentElement,'samples','积木样板');
    call({op:'samples'}).then(data=>{if(!state)mountedSamples=data.samples;}).catch(()=>{});
    return {open,entry,drawer,matches};
  })();
