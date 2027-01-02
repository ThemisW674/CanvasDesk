// Studio-only picker. No collection, file handling or editor controls in a published page.
if(!runOnly)iconDesk=(()=>{
  const endpoint='/icon-library';
  const basic={...menuIcons,refresh:'刷新',expand:'展开',chat:'消息',pages:'页面集',new:'新建',swatch:'主题',nodes:'编排',users:'用户',shield:'权限',
    record:'录制',cut:'剪辑',help:'帮助',practice:'练习',camera:'录屏',folder:'文件夹',menu:'菜单',paint:'配色',sun:'白天',moon:'夜间',
    external:'打开',lesson:'示教',run:'预览',send:'发布',down:'展开',add:'添加',panel:'分栏',search:'搜索',close:'关闭',code:'代码',
    layout:'布局',pointer:'选择',input:'输入',filter:'筛选',note:'备注',value:'数值',text:'文字',database:'数据',link:'连接',plug:'扩展',
    formula:'公式',branch:'流程',check:'完成',export:'导出',copy:'复制',image:'图片'};
  const modes={base:'基础',round:'极简圆角',square:'几何直角',solid:'紧凑实心'};
  const originals=new WeakMap();
  const controls='#deskBrand, #sidebar .desk-fold>summary, #sidebar [data-tool-id], #sidebar [data-shortcut], #studioDock [data-dock-tab], #cmdkBtn, #prefsBtn, #wsPreview, #wsRun, #wsPublish, #wsGuide';
  const sourceKey=b=>b.dataset.shortcut||b.dataset.toolId||
    (b.dataset.dockTab?'dock-'+b.dataset.dockTab:b.matches('summary')?b.parentElement.id:b.id);
  const mark=b=>b.querySelector(':scope > svg,:scope > .ai-mark,:scope > .sb-logo-dot');
  const canEdit=()=>!running()&&(trial||project?.view==='edit'&&canDo('admin'));
  let revision='',problem='',collection={personal:{},packs:[]},last=null;
  function draw(){
    for(const b of $$(controls)){
      const icon=mark(b);
      if(!icon)continue;
      const key=sourceKey(b),value=collection.personal[key];
      if(!originals.has(b)){
        const orig=b.dataset.shortcut&&originals.get(document.getElementById(key));
        originals.set(b,orig||icon.cloneNode(true));
      }
      const original=originals.get(b);
      if(safeSymbol(value)){
        const size=key==='deskBrand'?24:Number(original.getAttribute('width'))||18;
        icon.outerHTML=iconVector(value,size);
        b.dataset.replaced='yes';
      }else if(b.dataset.replaced||b.dataset.shortcut){
        icon.replaceWith(original.cloneNode(true));delete b.dataset.replaced;
      }
    }
  }
  async function read(){
    const info=await studioRequest(endpoint);
    if(info.error)throw Error(info.error);
    revision=info.revision;collection=info.collection||{personal:{},packs:[]};problem='';draw();
  }
  async function store(copy){
    if(problem)throw Error(problem);
    const result=await studioRequest(endpoint,{revision,collection:copy});
    revision=result.revision;collection=copy;draw();
  }
  const notifyError=err=>toast(err.message||'未能保存图标');
  function actionsFor(target){
    const rows=[{label:'更换图标…',run:()=>open(target)}];
    if(last&&(!last.key.startsWith('own-')||collection.packs.some(p=>last.key.startsWith('own-'+p.id.length+'-'+p.id+'-'))))rows.push({label:'使用上次图标',run:()=>Promise.resolve().then(()=>target.apply(last,target.only)).catch(notifyError)});
    if(target.value)rows.push({label:'恢复原图标',run:()=>Promise.resolve().then(()=>target.apply(null)).catch(notifyError)});
    return rows;
  }
  function shellActions(el){
    const b=el.closest(controls);if(!b||!mark(b)||running())return [];
    const id=sourceKey(b);
    if(!id)return [];
    return actionsFor({label:b.getAttribute('aria-label')||b.title||b.textContent.trim(),scope:'个人工具栏',value:collection.personal[id],
      async apply(value){
        const copy=structuredClone(collection);
        if(value)copy.personal[id]=symbolData(value);else delete copy.personal[id];
        await store(copy);toast('个人工具栏已保存');
      }});
  }
  function show(e,items){
    if(!items.length)return false;
    e.preventDefault();e.stopPropagation();
    const rect=e.target.getBoundingClientRect();
    openCtxMenu(e.clientX||rect.left,e.clientY||rect.bottom,items);
    $('#ctxMenu button').focus({preventScroll:true});
    return true;
  }
  function navigation(e){
    const el=e.target.closest('[data-project-mark]');
    if(!el||!canEdit())return false;
    const key=el.dataset.projectMark;
    if(!/^(?:brand|menu-[a-z][a-z0-9_-]{1,63})$/.test(key))return false;
    const target={scope:'项目导航',label:el.title||appConfig.name,value:appConfig.navigationIcons?.[key],async apply(value){
      const icons={...appConfig.navigationIcons};
      if(value)icons[key]=symbolData(value);else delete icons[key];
      await saveApplication({navigationIcons:icons});
    }};
    return show(e,[...actionsFor(target),{label:key==='brand'?'项目设置…':'编辑名称与顺序…',run:key==='brand'?()=>settingsPanel():menuPanel}]);
  }
  function partTarget(b,c){
    const button=b.type==='toolbar';
    return {label:c.label||b.title,scope:button?'项目按钮':'项目指标卡',only:!!c.iconOnly,button,value:c.symbol,
      apply(icon,only){
        const page=activeSchema();
        if(!editMode||!canEdit()||!page.blocks.includes(b)||!(button?b.config.controls:b.config.cards).includes(c))throw Error('页面已变化，请重新选择。');
        const change=(property,value)=>editCanvas(page,{op:'set_property',id:b.id,part:c.id,property,value});
        try{
          if(icon?.key.startsWith('own-'))iconDesk.pending=icon;
          change('iconRef',icon?.key||'-');
          if(button&&icon)change('iconOnly',only?'only':'label');
        }finally{iconDesk.pending=null;}
        commitTraitChange('调整图标');
      }};
  }
  function readSvg(raw,key,name,shape){
    if(/<!|<\?|<(?!\/?(?:svg|path|title)\b)|on\w+\s*=|href\s*=|url\s*\(/i.test(raw))throw Error('只支持 24 × 24 的纯路径 SVG。');
    const svg=new DOMParser().parseFromString(raw,'image/svg+xml').documentElement;
    if(svg.localName!=='svg'||svg.hasAttribute('transform')||svg.getAttribute('viewBox')?.trim().replace(/[\s,]+/g,' ')!=='0 0 24 24'||
       [...svg.querySelectorAll('*')].some(el=>!['path','title'].includes(el.localName)||el.hasAttribute('transform')))throw Error('请用 24 × 24 画板，将图形转换成路径后导入。');
    return {key,name,shape,d:[...svg.querySelectorAll('path')].map(p=>p.getAttribute('d')?.trim()||'').join(' ')};
  }
  function checkPack(pack){
    if(!pack||!/^[a-z][a-z0-9-]{0,21}$/.test(pack.id||'')||typeof pack.name!=='string'||!pack.name.trim()||pack.name.length>40||
       !Array.isArray(pack.items)||pack.items.length<1||pack.items.length>100||new Set(pack.items.map(v=>v?.key)).size!==pack.items.length||
       !pack.items.every(v=>safeSymbol(v)&&/^[a-z][a-z0-9-]{0,31}$/.test(v.key)&&typeof v.name==='string'&&v.name.trim()&&v.name.length<=40))
      throw Error('图标包格式不符。每套最多 100 个不重名的图标，每个路径最多 2048 个字符。');
    if(collection.packs.some(p=>p.id===pack.id))throw Error('此套图标已存在，请先移除旧包或为新包更改 id。');
    return pack;
  }
  async function parse(files,shape,name){
    if(!files.length||files.length>100||files.reduce((n,f)=>n+f.size,0)>1000000)throw Error('请选择 1 至 100 个 SVG 或一个小于 1 MB 的图标包。');
    if(files.length===1&&files[0].name.toLowerCase().endsWith('.json')){
      const {format,...pack}=JSON.parse(await files[0].text());
      if(format!=='canvasdesk.icons.v1')throw Error('请选择 CanvasDesk 图标包。');
      return checkPack(pack);
    }
    if(!files.every(f=>f.name.toLowerCase().endsWith('.svg')))throw Error('请只选择 SVG 或单独选择图标包。');
    const id='set-'+crypto.getRandomValues(new Uint32Array(2)).join('').slice(0,16);
    const items=await Promise.all(files.map(async(f,i)=>readSvg(await f.text(),'item-'+i,f.name.slice(0,-4).slice(0,40).trim(),shape)));
    return checkPack({id,name:name.trim()||items[0].name,items});
  }
  function download(pack){
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([JSON.stringify({format:'canvasdesk.icons.v1',...pack},null,2)],{type:'application/json'}));
    a.download=pack.id+'.cdicons.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  async function open(target=null){
    if(running()||$('#cdIcons'))return;
    const dialog=document.createElement('dialog');dialog.id='cdIcons';dialog.setAttribute('aria-label','图标库');
    dialog.innerHTML='<header><div><strong>图标库</strong><span data-id="scope"></span></div><button class="btn small" data-id="import">导入图标</button>'+
      '<button class="btn small" data-id="close" aria-label="关闭图标库">'+glyph('close')+'</button></header>'+
      '<section data-id="uploader" hidden><input type="text" maxlength="40" placeholder="自定义风格名称" aria-label="自定义风格名称">'+
      '<select aria-label="SVG 风格"><option value="round">圆角描边</option><option value="square">直角描边</option><option value="solid">实心填充</option></select>'+
      '<button class="btn small" data-id="file">选择文件</button><input type="file" accept=".svg,.json" hidden multiple>'+
      '<small>选取 24 × 24 的纯路径 SVG，可多选。也可导入 .cdicons.json 图标包。</small></section>'+
      '<section class="cd-ic-find"><div data-id="families"></div><input type="search" placeholder="搜索图标" aria-label="搜索图标"></section>'+
      '<section data-id="pack" hidden></section><section data-id="grid" aria-label="候选图标"></section>'+
      '<div role="alert"></div><footer><div data-id="sample"></div><label><input type="checkbox"> 仅图标</label>'+
      '<button class="btn small" data-id="reset">恢复默认</button><button class="btn small primary" data-id="apply">应用图标</button></footer>';
    const find=s=>dialog.querySelector(s),el=name=>find('[data-id="'+name+'"]');
    const search=find('[type=search]'),only=find('[type=checkbox]'),notice=find('[role=alert]'),grid=el('grid');
    let chosen=target?.value,busy=false;
    const message=err=>{notice.textContent=err?.message||'';};
    const run=async(fn)=>{
      if(busy)return;busy=true;notice.textContent='';dialog.setAttribute('aria-busy','true');
      try{await fn();}catch(err){message(err);}finally{dialog.removeAttribute('aria-busy');busy=false;}
    };
    el('scope').textContent=target?target.scope+' · '+target.label:'右键工具、项目菜单或积木按钮可直接更换';
    only.checked=!!target?.only;
    only.parentElement.hidden=!target?.button;
    el('apply').hidden=!target;
    el('reset').hidden=!target?.value;
    el('close').onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();
    dialog.oncancel=e=>{if(busy)e.preventDefault();};
    document.body.append(dialog);dialog.showModal();
    try{await read();}catch(err){problem=err.message;message(err);}
    if(!dialog.open)return;
    const families=()=>[...Object.entries(modes).filter(([key])=>key==='base'||studioKit?.icons?.length),
      ...collection.packs.map(p=>['own-'+p.id,p.name])];
    const ownKey=(p,key)=>'own-'+p.id.length+'-'+p.id+'-'+key;
    const all=()=>[...commonSymbols().map(v=>({...v,group:v.key.split('-')[0],name:v.name||basic[v.key.slice(5)]||v.key.slice(5)})),
      ...collection.packs.flatMap(p=>p.items.map(v=>({...v,group:'own-'+p.id,key:ownKey(p,v.key)})))];
    let group=all().find(v=>v.key===chosen?.key)?.group||(studioKit?.icons?.length?'round':'base');
    function preview(){
      const sample=el('sample');sample.innerHTML=iconVector(chosen,23);
      const label=all().find(v=>v.key===chosen?.key)?.name;
      sample.append((chosen?(label||'已保存'):'选择图标')+(target?.button&&!only.checked?' · '+target.label:''));
      el('apply').disabled=!chosen;
      for(const b of grid.querySelectorAll('[data-pick]'))b.setAttribute('aria-pressed',String(b.dataset.pick===chosen?.key));
    }
    function drawPicker(){
      el('families').replaceChildren(...families().map(([key,label])=>{
        const b=elementButton(label,()=>{group=key;drawPicker();},'');
        b.dataset.icons=key;b.setAttribute('aria-pressed',String(group===key));return b;
      }));
      const pack=collection.packs.find(p=>'own-'+p.id===group),info=el('pack');
      info.hidden=!pack;info.replaceChildren();
      if(pack)info.append(document.createTextNode('本机 · '+pack.items.length+' 个图标'),
        elementButton('导出图标包',()=>download(pack)),elementButton('移除这套',event=>{
          const b=event.currentTarget;
          b.textContent='确认移除';
          b.onclick=()=>run(async()=>{
            await store({...collection,packs:collection.packs.filter(p=>p!==pack)});
            if(chosen?.group===group)chosen=target?.value;
            group='base';drawPicker();notice.textContent='已移除。不会更改已使用这些图标的项目。';
          });
        }));
      const term=search.value.toLowerCase().trim();
      grid.replaceChildren();
      for(const v of all().filter(v=>v.group===group&&(v.name+' '+v.key).toLowerCase().includes(term))){
        const b=elementButton('',()=>{chosen=v;preview();},'');b.dataset.pick=v.key;
        b.innerHTML=iconVector(v,24);
        const name=document.createElement('span');name.textContent=v.name;name.title=v.name;b.append(name);
        grid.append(b);
      }
      if(!grid.childElementCount)grid.textContent='此风格没有匹配的图标';
      grid.scrollTop=0;preview();
    }
    el('apply').onclick=()=>run(async()=>{
      if(!chosen)return;
      await target.apply(chosen,only.checked);
      last=chosen;dialog.close();
    });
    el('reset').onclick=()=>run(async()=>{await target.apply(null);dialog.close();});
    el('import').onclick=()=>{el('uploader').hidden=!el('uploader').hidden;};
    const input=find('[type=file]');
    el('file').onclick=()=>{input.value='';input.click();};
    input.onchange=()=>run(async()=>{
      const pack=await parse([...input.files],find('select').value,find('[type=text]').value);
      await store({...collection,packs:[...collection.packs,pack]});
      group='own-'+pack.id;search.value='';el('uploader').hidden=true;
      drawPicker();
    });
    search.oninput=drawPicker;only.onchange=preview;drawPicker();search.focus();
  }
  function init(){
    read().catch(err=>{problem=err.message;});
    document.addEventListener('contextmenu',e=>{
      if(e.defaultPrevented||running()||e.target.closest('input,textarea,[contenteditable]'))return;
      if(!navigation(e))show(e,shellActions(e.target));
    });
    document.addEventListener('keydown',e=>{
      if(running()||e.defaultPrevented)return;
      if((e.key==='ContextMenu'||e.shiftKey&&e.key==='F10')&&e.target.closest(controls+',[data-project-mark]')){
        e.preventDefault();
        const rect=e.target.getBoundingClientRect();
        e.target.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:rect.left+4,clientY:rect.bottom}));
      }
    });
    window.addEventListener('focus',()=>{if(!running()&&!$('#cdIcons'))read().catch(()=>{});});
  }
  const labels=()=>Object.fromEntries([['-','默认'],['personal','个人图标'],...commonSymbols().map(v=>[
    v.key,modes[v.key.split('-')[0]]+' · '+(v.name||basic[v.key.slice(5)]||v.key.slice(5))])]);
  return {init,draw,open,navigation,shellActions,labels,actions:(b,c)=>canEdit()?actionsFor(partTarget(b,c)):[],
    part:(b,c)=>open(partTarget(b,c))};
})();
