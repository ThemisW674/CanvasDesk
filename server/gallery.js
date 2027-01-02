// Only authenticated project editors receive this module. The runtime uses image IDs.
if(project?.view==='edit'&&canDo('admin'))imageDesk=(()=>{
  const path='/api/v1/media',link=id=>apiUrl(path+'/'+id);
  const size=n=>n<1024?Math.ceil(n)+' B':n<1048576?Math.ceil(n/1024)+' KB':(n/1048576).toFixed(1)+' MB';
  const pixels=value=>Math.max(1,Math.floor(value));
  async function request(data){
    const result=await apiFetch(path,data?{method:'POST',body:JSON.stringify({...data,confirmed:true})}:{});
    if(!result.ok)throw Error(result.data?.error||'读取项目图库失败，请刷新后重试。');
    return result.data;
  }
  function encode(source){
    const w=source.naturalWidth||source.width,h=source.naturalHeight||source.height;
    if(!w||!h||w*h>40000000)throw Error('请选择小于 4000 万像素的图片。');
    const canvas=document.createElement('canvas'),context=canvas.getContext('2d');
    function fit(limit){
      const scale=Math.min(1,limit/Math.max(w,h));
      canvas.width=pixels(w*scale);canvas.height=pixels(h*scale);
      context.imageSmoothingQuality='high';context.drawImage(source,0,0,canvas.width,canvas.height);
      return canvas.toDataURL('image/png');
    }
    const thumb=fit(184);
    let limit=Math.min(3200,Math.max(w,h),Math.max(w,h)*Math.sqrt(8000000/(w*h)));
    while(limit>0){
      const image=fit(limit);
      if(image.startsWith('data:image/png;base64,')&&image.length<=5592420)return {image,thumb};
      if(limit<480)break;
      limit=Math.floor(limit*.8);
    }
    throw Error('无法处理这张图片，请先缩小尺寸。');
  }
  async function rasterFile(file){
    if(!['image/jpeg','image/webp','image/png'].includes(file.type)||file.size>24*1048576)
      throw Error('请选择小于 24 MB 的 PNG、JPEG 或 WebP。');
    const img=new Image(),url=URL.createObjectURL(file);
    try{
      img.src=url;
      await img.decode();
      return encode(img);
    }finally{URL.revokeObjectURL(url);}
  }
  function renderIllustration(key,color){
    const surface=document.createElement('canvas');
    surface.width=944;surface.height=608;
    const ctx=surface.getContext('2d');ctx.scale(8,8);
    ctx.fillStyle=ctx.strokeStyle=color||'#356dbe';ctx.lineWidth=2;ctx.lineCap=ctx.lineJoin='round';
    for(const v of studioKit.art(key).querySelectorAll('path')){
      const p=new Path2D(v.getAttribute('d'));
      ctx.globalAlpha=Number(v.getAttribute('opacity')||1);
      if(v.getAttribute('fill')==='none')ctx.stroke(p);else ctx.fill(p);
    }
    return encode(surface);
  }
  function insertImage(item){
    if(!editMode)enterEditMode(false);
    if(!editMode||running())throw Error('请进入搭建画布后再试。');
    const id='blk_'+crypto.randomUUID().slice(0,13),piece='layer_'+crypto.randomUUID().slice(0,12);
    const layer={id:piece,kind:'image',mediaId:item.id,alt:item.alt,x:0,y:0,w:100,h:100,contain:true,locked:false};
    const page=activeSchema();
    page.blocks.push({id,type:'layer-canvas',title:'图片',span:12,visible:true,config:{
      layers:[layer],artHeight:Math.max(300,Math.min(1920,Math.round(1440*item.h/item.w))),paper:'#f2f5fa',corner:0
    }});
    selectedBlockId=id;artFocus={page,id,piece};$('#studioFloat').hidden=true;
    markDirty();renderCanvas();renderStudioBody();liveLesson?.hit?.('added:layer-canvas',id);
    requestAnimationFrame(()=>$('#canvasGrid [data-piece="'+piece+'"]')?.scrollIntoView({block:'nearest'}));
  }
  function applyAlbum(block,view,items){
    if(!editMode&&!block)enterEditMode(false);
    const page=activeSchema(),def=extensionBlocks.get('ui-collection');
    if(!editMode||running()||!def||block&&(!page.blocks.includes(block)||block.config.designLock==='on'))
      throw Error('页面或图库已变化，请重新选择。');
    if(view==='source'){
      delete block.config.mediaItems;
    }else{
      if(!items.length||items.length>60)throw Error('请选择 1 至 60 张图片。');
      const preset=presetRegistry[view];
      if(!preset||preset.requires!=='ui-collection'||activePresetVersions(!!block)[view]!==preset.version)
        throw Error('请先挂载图片集合预设。');
      if(!block){
        block=def.create('blk_'+crypto.randomUUID().slice(0,13),'');
        block.config.folderId=def.sourceId;block.title=preset.name;
        block.config.direction.name='项目图库';
        block.config.direction.params.title=preset.settings.title;
        page.blocks.push(block);selectedBlockId=block.id;
      }
      switchVariant(block,view);
      block.config.mediaItems=items.map(({id,alt})=>({mediaId:id,alt}));
    }
    commitTraitChange('更新图片集合');
    requestAnimationFrame(()=>$('#canvasGrid [data-block-id="'+block.id+'"]')?.scrollIntoView({block:'nearest'}));
  }
  async function open({select,action,insert,selected,initial,album}={}){
    if(running()||$('#cdGallery'))return;
    const page=curPageId;
    if(insert){select=insertImage;action='插入图片';}
    const win=document.createElement('dialog');win.id='cdGallery';win.setAttribute('aria-label','项目图库');
    win.innerHTML='<header><div><strong>项目图库</strong><small data-media="size"></small></div>'+
      '<button class="btn small primary" data-media="upload">'+glyph('add',15)+' 上传图片</button>'+
      '<input type="file" accept="image/jpeg,image/png,image/webp" multiple hidden>'+
      '<button class="btn small" data-media="close" aria-label="关闭图库">'+glyph('close',15)+'</button></header>'+
      '<section class="cd-media-top"><nav aria-label="图片来源"></nav><select aria-label="按分组查看"></select>'+
      '<input type="search" placeholder="搜索图片" aria-label="搜索图片"></section>'+
      '<div data-media="notice" role="status"></div>'+
      '<div class="cd-media-body"><div class="cd-media-grid" aria-label="图库列表"></div>'+
      '<section class="cd-media-side" aria-label="图片信息"></section></div>'+
      '<div data-media="queue" hidden></div>'+
      '<footer><select aria-label="插入方式" hidden></select><span>拖入或粘贴 · PNG / JPEG / WebP</span><button class="btn small" data-media="refresh">刷新</button>'+
      '<button class="btn primary" data-media="use"></button></footer>';
    document.body.append(win);win.showModal();
    const $w=s=>win.querySelector(s),el=s=>$w('[data-media="'+s+'"]'),find=$w('[type=search]'),file=$w('[type=file]');
    const grid=$w('.cd-media-grid'),side=$w('.cd-media-side'),folders=$w('select'),use=el('use');
    const info=msg=>el('notice').textContent=msg;
    const globalError=e=>info(e.name==='EncodingError'?'图片解码失败，请检查文件。':e.message||'无法加载图片。');
    let lib={items:[]},tab='all',key=selected,current,busy=false,changed=false;
    const formats=$w('[aria-label="插入方式"]'),queue=el('queue');
    const choices=(album||insert&&blockListed('ui-collection'))&&studioKit&&extensionBlocks.has('ui-collection')?['gallery','carousel','avatar']:[];
    const selectedIds=(album?.config.mediaItems||[]).map(v=>v.mediaId).filter(Boolean);
    if(!album)formats.add(new Option('单张图片','image'));
    for(const id of choices)formats.add(new Option(presetRegistry[id].name,id));
    if(album?.config.mediaItems)formats.add(new Option('还原到原字段或网址','source'));
    if(album)formats.value=album.config.direction.params.view;
    formats.hidden=!choices.length;
    if(album)key=selectedIds[0];
    const multiple=()=>choices.includes(formats.value);
    function order(){
      queue.replaceChildren();queue.hidden=!multiple();
      if(formats.value==='source'){use.disabled=false;use.textContent='还原来源';use.hidden=false;return;}
      if(!multiple())return;
      use.hidden=false;use.disabled=changed||!selectedIds.length&&!current?.art;
      use.textContent=current?.art?'收藏到图库':(album?'应用':'插入')+' · '+selectedIds.length;
      for(const b of grid.querySelectorAll('[data-asset]')){
        const idx=selectedIds.indexOf(b.dataset.asset);
        if(idx===-1)delete b.dataset.position;
        else b.dataset.position=String(idx+1);
      }
      if(!selectedIds.length){queue.textContent='点击图片依次加入，可再点一次取消。最多 60 张。';return;}
      selectedIds.forEach((id,i)=>{
        const holder=document.createElement('span'),label=document.createElement('b');
        const name=lib.items.find(item=>item.id===id)?.name||'图片不可用';
        label.textContent=(i+1)+' · '+name;label.title=name;holder.append(label);
        for(const [ch,cmd,step] of [['‹','前移',-1],['›','后移',1],['×','移除',0]]){
          const button=elementButton(ch,()=>{
            selectedIds.splice(i,1);if(step)selectedIds.splice(i+step,0,id);
            order();queue.children[Math.max(0,i+step)]?.scrollIntoView({block:'nearest',inline:'nearest'});
          },'');
          button.title=cmd+' '+name;button.setAttribute('aria-label',button.title);
          button.disabled=i+step<0||i+step>=selectedIds.length;holder.append(button);
        }
        queue.append(holder);
      });
    }
    formats.onchange=()=>{
      if(!allowReset())return;
      info('');refreshInfo();
    };
    const tabs={all:'全部',free:'未使用',archived:'已归档'};
    if(studioKit?.scenes&&studioKit.art)tabs.kit='状态插图';
    const scenes=()=>Object.entries(studioKit?.scenes||{}).map(([id,[name]])=>({id,name,art:true}));
    const isUsed=id=>activeSchema().blocks.some(b=>(b.type==='layer-canvas'?b.config?.layers:b.config?.mediaItems)?.some(p=>p?.mediaId===id));
    function allowReset(){
      if(!changed)return true;
      info('请先保存图片信息，或点「取消」撤销本次编辑。');return false;
    }
    function image(item,large=false){
      if(item.art)return studioKit.art(item.id);
      const img=new Image();img.loading=large?'eager':'lazy';img.alt='';
      img.src=link(item.id)+(large?'':'/thumb');return img;
    }
    function refreshFolders(){
      const prev=folders.value;
      folders.replaceChildren(new Option('全部分组',''));
      const names=new Set(lib.items.map(item=>item.folder).filter(Boolean));
      for(const name of [...names].sort())folders.add(new Option(name,name));
      if(names.has(prev))folders.value=prev;
      folders.hidden=tab==='kit';
    }
    function update(data){
      lib=data;
      el('size').textContent=project.name+' · '+data.items.length+' 张 · '+size(data.used)+' / '+size(data.limit);
      refreshFolders();
    }
    const run=async(fn)=>{
      if(busy)return;
      busy=true;win.setAttribute('aria-busy','true');info('');
      try{await fn();}catch(err){globalError(err);}finally{win.removeAttribute('aria-busy');busy=false;}
    };
    async function saveImage(data){
      const result=await request({op:'upload',...data});
      update(result);return result;
    }
    async function uploads(files){
      if(!files.length||!allowReset())return;
      if(files.length>12)return info('一次最多添加 12 张图片。');
      await run(async()=>{
        let repeats=0,done=0;
        const errors=[];
        for(const [index,f] of files.entries()){
          info('正在处理 '+(index+1)+' / '+files.length);
          try{
            const bits=await rasterFile(f);
            const result=await saveImage({name:f.name.replace(/\.[^.]+$/,'').replace(/[<>]/g,'').trim().slice(0,72)||'未命名图片',folder:folders.value,...bits});
            if(result.reused)repeats++;
            key=result.id;done++;
          }catch(err){errors.push(f.name+' · '+(err.name==='EncodingError'?'无法读取这张图片':err.message));}
        }
        tab='all';folders.value=find.value='';draw();
        info([done?'已添加 '+(done-repeats)+' 张':'',repeats?'复用已有 '+repeats+' 张':'',...errors.slice(0,2)].filter(Boolean).join(' · '));
      });
    }
    function refreshInfo(){
      const item=current;
      side.replaceChildren();changed=false;formats.disabled=false;
      use.disabled=!item||!!item.archived;
      use.textContent=item?.art?(select?'收藏并'+action:'存入图库'):action||'完成';
      use.hidden=!select&&!item?.art;
      for(const b of grid.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.asset===item?.id));
      order();
      if(!item){side.hidden=true;return;}
      side.hidden=false;
      const frame=document.createElement('div');frame.className='cd-media-frame';frame.append(image(item,true));side.append(frame);
      const sub=document.createElement('small');
      if(item.art){
        sub.textContent=item.name+' · 通用附属库';side.append(sub);return;
      }
      sub.textContent=item.w+' × '+item.h+' · '+size(item.size);side.append(sub);
      const inputs={};
      for(const [k,label,max] of [['name','名称',72],['folder','分组',32],['alt','替代文字',120]]){
        const l=document.createElement('label'),input=document.createElement('input');
        l.textContent=label;input.value=item[k]||'';input.maxLength=max;input.type='text';
        input.setAttribute('aria-label',label);input.readOnly=!!item.archived;inputs[k]=input;
        if(k==='alt')input.placeholder='下次插入时使用';
        input.oninput=()=>{changed=Object.keys(inputs).some(k=>inputs[k].value!==item[k]);buttons.hidden=!changed;formats.disabled=changed;use.disabled=changed;if(!changed)order();};
        l.append(input);side.append(l);
      }
      const buttons=document.createElement('div');buttons.className='cd-media-actions';buttons.hidden=true;
      const mutate=async(op,fields={})=>{
        if(!win.open)return;
        const result=await request({op,id:item.id,revision:item.revision,...fields});
        update(result);changed=false;
        if(op==='restore'||op==='rename'){folders.value='';find.value='';tab='all';}
        if(op==='restore')key=item.id;
        draw();info(({restore:'已还原',rename:'图片信息已保存',archive:'已归档，可从已归档列表还原',delete:'已删除'})[op]);
      };
      buttons.append(elementButton('取消',()=>{info('');refreshInfo();}),elementButton('保存信息',()=>run(()=>
        mutate('rename',Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value.trim()])))),'btn small primary'));
      side.append(buttons);
      const links=document.createElement('div');links.className='cd-media-refs';
      const uses=new Set(item.pages);if(isUsed(item.id))uses.add(curPageId);
      links.textContent=uses.size?'引用页面 · '+[...uses].map(id=>publishedPages[id]?.name||id).join('、'):'暂未引用';
      side.append(links);
      const tools=document.createElement('div');tools.className='cd-media-actions';
      const download=document.createElement('a');
      download.className='btn small';download.href=link(item.id);download.download=item.name+'.png';download.textContent='下载';
      tools.append(download);
      if(!item.archived){
        const archive=elementButton('归档',()=>allowReset()&&run(()=>mutate('archive')));
        archive.disabled=!!uses.size;if(archive.disabled)archive.title='请先解除页面引用';
        tools.append(archive);
      }else{
        const remove=elementButton('删除',()=>{
          remove.textContent='确认永久删除';remove.onclick=()=>run(()=>mutate('delete'));
        });
        tools.append(elementButton('还原',()=>run(()=>mutate('restore'))),remove);
      }
      side.append(tools);
    }
    function draw(){
      refreshFolders();
      $w('nav').replaceChildren(...Object.entries(tabs).map(([v,label])=>{
        const b=elementButton(label,()=>{
          if(!allowReset())return;
          tab=v;key=null;find.value='';info('');draw();
        },'');b.dataset.tab=v;b.setAttribute('aria-pressed',String(v===tab));return b;
      }));
      const term=find.value.trim().toLowerCase();
      const list=(tab==='kit'?scenes():lib.items.filter(i=>(tab==='archived')===!!i.archived&&
        (tab!=='free'||!i.pages.length&&!isUsed(i.id))&&(!folders.value||i.folder===folders.value)))
        .filter(i=>[i.name,i.alt,i.folder].join(' ').toLowerCase().includes(term));
      current=list.find(i=>i.id===key)||list[0];key=current?.id;
      grid.replaceChildren();
      if(!list.length){
        const h=document.createElement('div');h.className='cd-media-empty';
        h.innerHTML='<strong></strong><span></span>';
        h.firstElementChild.textContent=!lib.items.length&&tab==='all'?'项目图库还是空的':'没有匹配的图片';
        h.lastElementChild.textContent=!lib.items.length&&tab==='all'?'上传、拖放或粘贴图片，可在多个页面重复使用。':'试试其他分组或关键词。';
        grid.append(h);
      }
      for(const item of list){
        const b=elementButton('',()=>{
          if(!allowReset())return;
          if(multiple()&&!item.art&&!item.archived){
            const at=selectedIds.indexOf(item.id);
            if(at>=0)selectedIds.splice(at,1);
            else if(selectedIds.length<60)selectedIds.push(item.id);else return info('一次最多 60 张。');
          }
          current=item;key=item.id;info('');refreshInfo();
          if(multiple())queue.scrollLeft=queue.scrollWidth;
        },'');b.title=item.name;b.dataset.asset=item.id;
        const frame=document.createElement('div'),label=document.createElement('span');
        frame.className='cd-media-frame';frame.append(image(item));label.textContent=item.name;b.append(frame,label);grid.append(b);
      }
      refreshInfo();
      const chosen=grid.querySelector('[aria-pressed=true]');
      if(chosen)chosen.scrollIntoView({block:'nearest'});else grid.scrollTop=0;
    }
    el('upload').onclick=()=>{if(allowReset()){file.value='';file.click();}};
    file.onchange=()=>uploads([...file.files]);
    win.addEventListener('paste',e=>{
      const files=[...e.clipboardData.files];
      if(!files.length)return;
      e.preventDefault();e.stopPropagation();uploads(files);
    });
    win.ondragover=e=>{if(e.dataTransfer.types.includes('Files')){e.preventDefault();e.stopPropagation();win.dataset.over='';}};
    win.ondragleave=e=>{if(!win.contains(e.relatedTarget))delete win.dataset.over;};
    win.ondrop=e=>{e.preventDefault();e.stopPropagation();delete win.dataset.over;uploads([...e.dataTransfer.files]);};
    find.oninput=folders.onchange=()=>{if(allowReset())draw();};
    el('refresh').onclick=()=>allowReset()&&run(async()=>{update(await request());draw();});
    el('close').onclick=()=>{if(!busy&&allowReset())win.close();};
    win.oncancel=e=>{if(busy||!allowReset())e.preventDefault();};
    win.onclose=()=>win.remove();
    use.onclick=()=>run(async()=>{
      let item=current;if(changed||running())return;
      if(page!==curPageId)throw Error('页面已切换，请重新选择。');
      if(formats.value==='source'){applyAlbum(album,'source',[]);win.close();return;}
      if(multiple()&&!item?.art){
        const latest=await request(),items=selectedIds.map(id=>latest.items.find(v=>v.id===id));
        if(items.some(v=>!v||v.archived||!lib.items.some(old=>old.id===v.id&&v.revision===old.revision)))
          throw Error('有图片已经更改或归档，请刷新后重新选择。');
        applyAlbum(album,formats.value,items);win.close();return;
      }
      if(!item||item.archived)return;
      if(item.art){
        const saved=await saveImage({name:item.name,folder:'状态插图',alt:item.name,...renderIllustration(item.id,getComputedStyle(side.querySelector('svg')).color)});
        key=saved.id;tab='all';folders.value=find.value='';draw();item=current;
        if(multiple())return info('已存入图库，可直接点击加入。');
      }else{
        // Re-read the revision before attaching an image picked in a second window.
        const next=await request(),latest=next.items.find(i=>i.id===item.id);
        if(!latest||latest.archived||latest.revision!==item.revision){
          update(next);draw();throw Error('所选图片有变动，请核对后重新选择。');
        }
      }
      if(!select)return info('已保存到当前项目。');
      await select(item);win.close();
    });
    use.disabled=true;use.textContent=action||'完成';
    await run(async()=>{update(await request());draw();});
    if(initial)await uploads([initial]);
  }
  async function importLayer(piece){
    if(!/^data:image\/(?:png|jpeg|webp);base64,/i.test(piece.src))return;
    try{
      const blob=await(await fetch(piece.src)).blob();
      await open({initial:new File([blob],'画布图片.'+blob.type.split('/')[1],{type:blob.type})});
    }catch{toast('无法读取图层图片。');}
  }
  return {open,importLayer};
})();
