  // The web editor may edit local discovery preferences. Only the desktop can confirm a GitHub change.
  curation=(()=>{
    const url='/library-visibility',dlg=document.createElement('dialog');
    dlg.id='kitCuration';dlg.className='fg-dlg';dlg.dataset.cdSurface='floating';
    dlg.setAttribute('aria-labelledby','curationTitle');
    dlg.innerHTML='<div class="dlg-h"><b id="curationTitle">组件精简</b><button type="button" class="btn xs" aria-label="关闭组件精简">✕</button></div>'+
      '<div class="cc-controls"><nav aria-label="可见范围"></nav><select class="sel-in" aria-label="组件分类"></select><input class="sel-in" type="search" aria-label="搜索通用组件" placeholder="名称或编号"></div>'+
      '<div class="cc-list" role="list" aria-label="通用库组件"></div>'+
      '<div class="cc-end"><output role="status" aria-live="polite"></output><div class="cc-controls"></div></div>';
    document.body.append(dlg);
    const list=dlg.querySelector('.cc-list'),search=dlg.querySelector('input'),nav=dlg.querySelector('nav');
    const status=dlg.querySelector('output'),controls=dlg.querySelector('.cc-end .cc-controls');
    const category=dlg.querySelector('select');
    const native=window.__TAURI_INTERNALS__?.invoke&&!project?.dedicated;
    const invoke=(action,key=null)=>window.__TAURI_INTERNALS__.invoke('catalog_admin',{action,key});
    const close=dlg.querySelector('.dlg-h button'),labels=['全部','本机隐藏','已下架'];
    let filter=0,items=[],admin=null,needsLogin=false,busy=false,reading=0;
    function update(next){
      const changed=visibility?.revision!==next.revision||visibility?.policy?.revision!==next.policy?.revision;
      visibility=next;
      if(!changed)return;
      deskTools?.extensions();
      if(mountDialog.open)showAdvanced();
      if(editMode&&sfTab==='blocks')renderStudioBody();
    }
    async function read(sync=false,full=false){
      const ticket=++reading;
      const data=await studioRequest(url+(full?'?items':''),sync?{op:'refresh'}:null);
      if(ticket!==reading)return;
      if(full)items=data.items||[];
      update(data);
      return data.error||data.notice;
    }
    function entries(){
      const all=new Map();
      function add(key,name,group){all.set(key,{key,name,group});}
      for(const item of [...(admin?.items||[]),...items])all.set(item.key,item);
      const m=mounted.get(libraryId)?.catalog;
      if(m){
        for(const g of m.groups||[])for(const id of g.keys){
          const block=extensionBlocks.get(id);
          if(block?.sourceId===libraryId)add('block:'+id,block.name,g.label);
        }
        for(const [id,entry] of folderPacks)if(entry.sourceId===libraryId)add('pack:'+id,entry.pack.name,'通用积木包');
        for(const [kind,rows,group] of [['chart',m.charts,'图表'],['palette',m.colorLibrary,'配色'],
          ['recipe',m.designPresets,'组合预设'],['pattern',m.studioPresets,'积木预设']]){
          for(const p of rows||[])add(kind+':'+p.id,p.name,all.get(kind+':'+p.id)?.group||group);
        }
        for(const [key,p] of Object.entries(m.presets||{}))add('code:'+key,p.name,'代码');
        for(const [key,p] of Object.entries(m.buttonScripts||{}))add('button:'+key,p.name,'按钮脚本');
        for(const key of m.seriesCharts||[])add('series:'+key,FINANCIAL_CHART_TEMPLATES.find(t=>t.id===key)?.name||key,'序列图表');
        for(const [key,info] of Object.entries(m.capabilities||{})){
          if(PLUGIN_REGISTRY[key]&&['table','canvas'].includes(info.section))add('plugin:'+key,PLUGIN_REGISTRY[key].name,'插件');
        }
        if(m.runtime?.example)add('sample:'+m.runtime.example,m.runtime.label,'互动样稿');
      }
      for(const key of [...visibility.hidden||[],...visibility.policy.archived]){
        if(!all.has(key))add(key,key.split(':')[1],'历史组件');
      }
      return Array.from(all.values());
    }
    function draw(){
      const hidden=new Set(visibility.hidden),archived=new Set(visibility.policy.archived);
      const all=entries(),online=new Set(admin?.items.map(x=>x.key));
      const word=search.value.trim().toLowerCase();
      const current=category.value,groups=[...new Set(all.map(i=>i.group))];
      category.replaceChildren(new Option('全部分类',''),...groups.map(g=>new Option(g,g)));
      if(admin)category.add(new Option('仅官方可管 '+online.size,'@official'),1);
      if(groups.includes(current)||current==='@official'&&admin)category.value=current;
      nav.replaceChildren();
      labels.forEach((label,i)=>{
        const count=[all.length,hidden.size,archived.size][i];
        const b=elementButton(label+' '+count,()=>{filter=i;category.value='';search.value='';list.scrollTop=0;draw();},'btn xs');
        b.setAttribute('aria-pressed',String(filter===i));nav.append(b);
      });
      const rows=document.createDocumentFragment();
      for(const {key,name,group} of all){
        const off=archived.has(key),hide=hidden.has(key);
        if(category.value==='@official'?!online.has(key):category.value&&category.value!==group)continue;
        if(filter===1&&!hide||filter===2&&!off||![name,group,key].join(' ').toLowerCase().includes(word))continue;
        const row=document.createElement('div');row.setAttribute('role','listitem');row.dataset.key=key;
        const text=document.createElement('div'),title=document.createElement('b'),note=document.createElement('small');
        title.textContent=name;note.textContent=group+' · '+key+(off?' · 已下架':'')+(hide?' · 本机隐藏':'');
        text.append(title,note);row.append(text);
        if(!off||hide){
          row.append(elementButton(hide?'取消隐藏':'本机隐藏',()=>run(async()=>{
            const data=await studioRequest(url,{revision:visibility.revision,key,hide:!hide});
            update(data);
            return hide?(off?'已取消隐藏，仍处于在线下架状态。':'已取消本机隐藏。'):'本机已隐藏，新建时不再推荐。已有项目不变。';
          }),'btn xs'));
        }
        if(admin&&online.has(key)){
          const b=elementButton(off?'恢复上架':'在线下架',()=>manage(off?'restore':'archive',key),'btn xs');
          b.classList.add(off?'cc-restore':'cc-archive');row.append(b);
        }
        rows.append(row);
      }
      if(!rows.childNodes.length){
        const empty=document.createElement('p');
        empty.textContent=!all.length?'请先导入或挂载通用库，或登录 GitHub 读取官方目录。':'没有符合条件的组件。';
        rows.append(empty);
      }
      list.replaceChildren(rows);
      controls.replaceChildren();
      const badge=document.createElement('small');
      badge.textContent=admin?'@'+admin.account+' · 官方库 '+admin.version:'归档版本 '+(visibility.policy.revision||'—');
      controls.append(badge);
      if(!admin)controls.append(elementButton('同步目录',()=>run(()=>read(true,true)),'btn xs'));
      if(native)controls.append(elementButton(admin?'退出管理':needsLogin?'浏览器授权':'GitHub 管理员登录',
        ()=>manage(admin?'logout':needsLogin?'browser':'login'),'btn xs'));
    }
    async function run(job,message='正在核对目录…'){
      if(busy)return;
      busy=true;close.disabled=true;status.textContent=message;dlg.setAttribute('aria-busy','true');
      list.inert=true;controls.inert=true;
      try{status.textContent=await job()||'仅影响新增和推荐。已使用的积木、绑定和参数保留。';}
      catch(e){status.textContent=e.message||String(e);}
      finally{busy=false;close.disabled=false;list.inert=false;controls.inert=false;dlg.removeAttribute('aria-busy');draw();}
    }
    function manage(action,key){
      run(async()=>{
        let view;
        try{view=await invoke(action,key);}
        catch(e){admin=null;throw e;}
        if(action==='logout'){admin=null;return '已退出本窗口管理，GitHub CLI 登录保留。';}
        if(!view)return '已取消，未更改目录。';
        needsLogin=!!view.needsLogin;
        if(needsLogin)return '请通过浏览器授权 GitHub CLI。授权码会复制到剪贴板。';
        admin=view;
        update({...visibility,policy:view.policy});
        return view.notice||(key?(action==='archive'?'已在线下架。':'已恢复上架。')+'同步目录后生效，个人隐藏设置保留。':
          '在线操作影响所有同步目录的新版客户端。仅修改公开清单，保留组件文件。');
      },action==='browser'?'请在 GitHub 页面粘贴一次性授权码并完成登录…':'请核对系统确认框中的账号和操作…');
    }
    function open(){
      togglePrefs(false);filter=0;search.value='';category.value='';list.replaceChildren();nav.replaceChildren();controls.replaceChildren();
      dlg.showModal();run(()=>read(false,true));
    }
    close.onclick=()=>dlg.close();
    dlg.oncancel=e=>{if(busy)e.preventDefault();};
    dlg.onclose=()=>{
      if(admin)invoke('logout').catch(()=>{});
      admin=null;needsLogin=false;
    };
    search.oninput=category.onchange=()=>{list.scrollTop=0;draw();};
    const local=elementButton('组件精简',open,'btn xs');local.id='localCuration';$('#localNotice').before(local);
    const kit=elementButton('组件精简',open,'btn xs');kit.id='manageCuration';$('#kitTitle').after(kit);
    window.addEventListener('focus',()=>{
      if(!dlg.open&&!busy)read().catch(()=>{});
    });
    return {sync:()=>{if(!busy&&!dlg.open)read(true).catch(()=>{});}};
  })();
