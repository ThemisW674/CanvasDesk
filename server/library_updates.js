  // Project-wide operations only live in the loopback desktop editor.
  libraryUpdates=(()=>{
    const url='/library-updates', home=project?.dedicated;
    const labels={detached:'未挂载',newer:'已用更高版本',current:'已是此版本',installed:'已挂载',
      team:'需在团队项目中确认',custom:'自定义来源',review:'需单独核对'};
    const dlg=document.createElement('dialog');
    dlg.id='kitUpdates';dlg.className='fg-dlg compact-dlg';dlg.dataset.cdSurface='floating';
    dlg.setAttribute('aria-labelledby','kitTitle');
    dlg.innerHTML='<div class="dlg-h"><b id="kitTitle">通用库更新</b><button type="button" class="btn xs" aria-label="关闭通用库更新">✕</button></div>'+
      '<div class="dlg-b"><div id="kitPlan"></div><output role="status" aria-live="polite"></output></div>'+
      '<div class="dlg-f"><button type="button" class="btn" id="kitOnline">检查官方更新</button>'+
      '<button type="button" class="btn" id="kitCancel">取消</button><button type="button" class="btn primary" id="kitApply" hidden></button></div>';
    document.body.append(dlg);
    const body=$('#kitPlan'),status=dlg.querySelector('output'),submit=$('#kitApply'),cancel=$('#kitCancel');
    const close=dlg.querySelector('.dlg-h button'),online=$('#kitOnline');
    let plan=null,busy=false,ticket=0;
    function badges(n){
      $('#prefsBtn').toggleAttribute('data-kit-update',!!n);
      const banner=$('#dirKit');
      if(banner){banner.hidden=!n;banner.textContent='通用库更新 · '+n+' 个项目';}
      for(const b of [prefs,local]){
        b.textContent=(b===local?'统一更新':'通用库更新')+(n?' · '+n:'');
        b.classList.toggle('kit-new',!!n);
      }
    }
    function describe(data){
      plan=data;
      const {rows,version,via,count,skipped}=data;
      const row=r=>'<li><span>'+esc(r.name)+'</span>'+(r.version?'<small>'+esc(r.version)+'</small>':'')+
        (r.code==='update'?'':'<small>'+labels[r.code]+'</small>')+'</li>';
      const same=rows.filter(r=>r.code!=='update');
      body.innerHTML='<div class="kit-version"><span>'+glyph('layers',18)+' '+esc(version||'未发现可用版本')+
        '</span><small>'+esc(via==='local'?'本机签名库':resourceLabel(via)||'')+'</small></div>'+
        (count?'<b>待更新 · '+count+' 个项目</b><ul>'+rows.filter(r=>r.code==='update').map(row).join('')+'</ul>':
          '<b>'+(version?'没有需要统一更新的项目':'可检查官方更新，或在组件管理中导入签名库')+'</b>')+
        (same.length?'<details><summary>保持原样 · '+same.length+' 个项目</summary><ul>'+same.map(row).join('')+'</ul></details>':'')+
        (skipped?'<small>已跳过 '+skipped+' 份未通过校验的本机库。</small>':'')+
        (count?'<p>仅切换开发版通用库，保留参数、数据绑定、内部积木和已发布版本。各项目可单独回退。</p>':'');
      submit.hidden=!count;
      submit.textContent=(data.download?'下载并更新 ':'确认更新 ')+count+' 个项目';
      cancel.textContent=count?'取消':'完成';
    }
    function lock(value){
      busy=value;dlg.setAttribute('aria-busy',String(value));
      for(const b of [submit,cancel,online,close])b.disabled=value;
    }
    async function refresh(show=false,check=false){
      if(home||busy)return;
      const id=++ticket;
      if(show){
        lock(true);status.textContent=check?'正在核对官方签名清单…':'正在核对项目版本…';
        if(!dlg.open)dlg.showModal();
      }
      try{
        let note='';
        if(check){
          try{if((await publicResource({op:'check'})).via==='cache')note='当前使用离线缓存。';}
          catch(e){note=e.message;}
        }
        const data=await studioRequest(url);
        if(id!==ticket)return;
        badges(data.count);
        if(show){describe(data);status.textContent=note;}
      }catch(e){
        if(show){plan=null;submit.hidden=true;body.replaceChildren();status.textContent=e.message;cancel.textContent='关闭';}
      }finally{if(show)lock(false);}
    }
    function open(){
      togglePrefs(false);
      if(home)return window.open(project.home+'#library-updates','_blank','noopener');
      refresh(true);
    }
    // Never reload the page or replace a draft. Keep every other mounted source and its runtime.
    async function syncActive(){
      if(!project||readingFolder)return;
      const before=pinState;
      const state=await studioRequest(location.pathname+'/library');
      if(before!==pinState||readingFolder||state.revision===before.revision||!state.current)return;
      const old=mounted.get(libraryId);
      if((old&&!old.online&&old.handle!=='local')||old?.snapshot.has('private-registry.json')||
        JSON.stringify(state.addons||{})!==JSON.stringify(before.addons||{}))throw Error('挂载来源已变化，请重新打开项目。');
      const source=await fromPin(state.current);
      if(before!==pinState||readingFolder)return;
      const next=new Map(mounted);
      next.set(libraryId,source);
      prepareRuntime(next);
      refreshMountedSources(next);
      pinState=state;folders.set(libraryId,onlineFolder(source));failedMounts.delete(libraryId);
      resetChannel();
      if(mountDialog.open){showMountList();await listLocalLibraries();}
    }
    submit.onclick=async()=>{
      if(busy||!plan?.count||submit.hidden)return;
      lock(true);
      status.textContent=plan.download?'正在下载并验证签名…':'正在核对并切换版本…';
      try{
        const result=await studioRequest(url,{revision:plan.revision,confirm:true});
        badges(0);
        submit.hidden=true;cancel.textContent='完成';
        body.innerHTML='<b>已更新 '+result.updated.length+' 个项目 · '+esc(result.version)+'</b>'+
          '<p>各项目保留了自己的上一版。需要回退时，打开该项目的「组件管理」。</p>';
        status.textContent='';
        if(result.updated.includes(project?.id)){
          try{await syncActive();}catch{status.textContent='项目已更新，请重新打开当前窗口加载新版。';}
        }
        if(mountDialog.open)mountMessage('通用库已更新到 '+result.version+'。');
      }catch(e){
        plan=null;submit.hidden=true;body.replaceChildren();
        // An expired plan can only be submitted again by reviewing and confirming the refreshed scope.
        try{const current=await studioRequest(url);badges(current.count);describe(current);}
        catch{cancel.textContent='关闭';}
        status.textContent=e.message;
      }finally{lock(false);}
    };
    dlg.oncancel=e=>{if(busy)e.preventDefault();};
    close.onclick=cancel.onclick=()=>dlg.close();
    online.onclick=()=>refresh(true,true);
    const prefs=elementButton('通用库更新',open,'btn xs');
    prefs.id='prefsKit';$('#clientUpdate').before(prefs);
    const local=elementButton('统一更新',open,'btn xs');
    local.id='localUpdateAll';$('#localNotice').before(local);
    window.addEventListener('focus',async()=>{
      if(busy||readingFolder||dlg.open)return;
      if(!project){if($('#dirKit')?.closest('dialog[open]'))refresh();return;}
      if(dirty||document.querySelector('dialog[open]'))return;
      try{
        const {revision}=await studioRequest(location.pathname+'/library?revision');
        if(revision!==(pinState.revision||'')){await syncActive();refresh();}
      }catch{ /* No edits depend on an automatic refresh. */ }
    });
    function entry(){
      const b=elementButton('通用库更新',open,'btn small kit-new');
      b.id='dirKit';b.hidden=true;
      $('#dirFind').after(b);
      refresh();
    }
    return {open,entry,refresh};
  })();
