  // Epoch seconds shared by local analysis, proposal checks and workflow receipts.
  function taskTimeline(host,stages,{open=false,focus,select,reason,title='执行耗时',follow=true}={}){
    const trace=document.createElement('details'),head=document.createElement('summary');
    trace.className='cd-timeline';trace.open=open;
    const plot=document.createElement('div'),detail=document.createElement('div');
    plot.className='cd-times';detail.className='cd-time-readout';detail.setAttribute('aria-live','polite');
    trace.append(head,plot,detail);host.append(trace);
    const spans=(stages||[]).filter(s=>Number.isFinite(s.begin));
    if(!spans.length){
      head.textContent=title+' · 未知';detail.textContent='此记录没有分段时间。';return trace;
    }
    const labels={...nodeLabels,queue:'排队',retry:'等待重试',wait:'等待复核',fetch:'读取来源',inspect:'数据校验',snapshot:'保存快照',
      prepare:'准备请求',generate:'生成方案',correct:'重新生成',check:'预演检查',repair:'工具纠偏',review:'等待确认',apply:'应用修改'};
    const names={...runLabels,waiting:'等待中',failed:'未通过',stopped:'已停止',unknown:'未知',conflict:'已失效',rejected:'已驳回'};
    const fmt=dt=>Number.isFinite(dt)&&dt>=0?(dt<.001?'<1 ms':dt<1?Math.round(dt*1000)+' ms':dt<60?dt.toFixed(1)+' 秒':
      dt<3600?Math.floor(dt/60)+' 分 '+Math.floor(dt%60)+' 秒':(dt/3600).toFixed(1)+' 小时'):'未知';
    const date=t=>new Date(t*1000).toLocaleTimeString('zh-CN',{hour12:false})+'.'+String(Math.floor(t*1000)%1000).padStart(3,'0');
    const live=s=>!Number.isFinite(s.end)&&['running','waiting'].includes(s.state);
    const time=(s,now)=>s.end??(follow&&live(s)?now:null);
    let active=Number.isInteger(focus)&&spans[focus]?focus:spans.length-1;
    const total=spans.length,start=Math.min(...spans.map(s=>s.begin));
    const titles=spans.map(s=>(s.attempt>1?'重试 '+(s.attempt-1)+' · ':'')+(s.index?s.index+' ':'')+(labels[s.phase]||'步骤'));
    const bars=spans.map((s,i)=>{
      const row=document.createElement('button'),label=document.createElement('span'),rail=document.createElement('i'),
        bar=document.createElement('i'),elapsed=document.createElement('span');
      row.type='button';row.dataset.phase=s.phase;row.dataset.state=s.state;
      label.textContent=titles[i];row.title=titles[i]+' · '+(names[s.state]||'未知');
      rail.append(bar);row.append(label,rail,elapsed);plot.append(row);
      row.onclick=()=>{active=i;select?.(i);draw();};
      return {row,bar,elapsed};
    });
    function draw(){
      const now=Date.now()/1000,last=spans.at(-1),end=time(last,now);
      const duration=Math.max(.00001,(end??last.begin)-start);
      head.textContent=title+' · '+total+' 段 · '+(end==null?'未知':fmt(end-start))+(live(last)?' · '+(labels[last.phase]||names[last.state]):'');
      if(!trace.open)return;
      spans.forEach((s,i)=>{
        const {row,bar,elapsed}=bars[i],right=time(s,now),width=right==null?null:right-s.begin;
        row.setAttribute('aria-pressed',String(i===active));
        bar.style.left=Math.min(100,Math.max(0,100*(s.begin-start)/duration))+'%';
        bar.style.width=(width==null?0:Math.min(100,100*Math.max(0,width)/duration))+'%';
        elapsed.textContent=fmt(width);
        row.setAttribute('aria-label',row.title+' · '+elapsed.textContent);
      });
      const s=spans[active],until=time(s,now);
      const message=titles[active]+' · '+(names[s.state]||'未知')+'　'+date(s.begin)+' — '+
        (live(s)?'现在':until==null?'未知':date(until))+(reason?.(s,active)?'　'+reason(s,active):'');
      if(detail.textContent!==message)detail.textContent=message;
    }
    trace.addEventListener('toggle',()=>{
      draw();
      if(trace.open&&trace.closest('#aiLog'))trace.scrollIntoView({block:'nearest'});
    });
    draw();
    if(follow&&spans.some(live)){
      const tick=()=>{
        if(!trace.isConnected||trace.closest('dialog:not([open])'))return;
        draw();setTimeout(tick,1000);
      };
      setTimeout(tick,1000);
    }
    return trace;
  }

  // Display only. Claims, approvals and retries remain with the workflow service.
  function taskBoard(menu,host,view={},embed=null){
    const lanes=[['pending','待安排','clock'],['running','执行中','run'],['validating','校验中','search'],
      ['waiting','待确认','users'],['done','已完成','shield']];
    const labels={...runLabels,pending:'已排队',running:'执行中',validating:'校验中',blocked:'队列阻塞'};
    const issue=c=>['blocked','failed','interrupted','rejected'].includes(c.state);
    const small=matchMedia('(max-width:820px)');
    const origin=c=>({event:'上游触发',timer:'定时',manual:'手动'})[c.trigger];
    const caption=c=>c.state==='pending'&&c.attempt?'待重试':c.review?'待我确认':labels[c.state];
    const tag=c=>c.batch?'批次 '+c.batch.slice(0,8):c.upstream?'来自 '+c.upstream:
      c.state==='running'&&c.node?nodeLabels[c.node]:c.created.slice(5,16);
    let stopped=false;
    const mount=()=>!stopped&&host.isConnected&&(!!embed||desk.open);
    const narrow=()=>small.matches||!!embed&&host.clientWidth<790;
    let snapshot,timer,pending=false,offline=false,signature='';
    view.filter??='all';
    host.classList.add('cd-board');
    host.innerHTML=`<div class="ws-line"><nav class="boardFilters" aria-label="筛选任务"></nav>
      <nav class="boardMode ws-tabs" aria-label="显示方式"></nav></div>
      <div class="boardCards"></div><div class="boardDetail"></div><small class="boardLimit"></small>`;
    const stamp=document.createElement('span'),refresh=act('刷新',load);
    stamp.className='boardStamp';
    stamp.title='上次刷新时间 · 北京时间';
    menu.append(stamp,refresh);
    const [filters,mode,grid,detail,limit]=['boardFilters','boardMode','boardCards','boardDetail','boardLimit'].map(k=>host.querySelector('.'+k));
    if(!embed)for(const el of [filters,mode,grid,detail,limit,stamp])el.id=el.classList[0];
    const back=()=>dataCenter('board',view);
    function select(c){
      const prev=detail.querySelector('.cd-timeline'),same=c&&c.key===view.key;
      const expanded=!!(same&&prev?.open);
      const focused=same?view.timing:null;
      if(!same)delete view.timing;
      view.key=c?.key;
      grid.querySelectorAll('button[data-key]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.key===view.key)));
      detail.hidden=!c;
      if(!c)return detail.replaceChildren();
      const note=[c.upstream&&'来自 '+c.upstream, c.created, c.run&&'运行 '+c.run.slice(0,8), c.batch&&'批次 '+c.batch.slice(0,8),
        c.revision&&'v'+c.revision,c.attempt>1&&'第 '+c.attempt+' 次',c.duration!=null&&c.state!=='running'&&c.duration+' 秒'].filter(Boolean);
      const summary=c.state==='pending'?(c.attempt?'上次未完成，等待重新调度':'已加入逐批队列，等待调度'):
        c.state==='blocked'?'连续失败，后续批次暂停。请先检查执行记录。':
        c.state==='waiting'&&snapshot.owner==='preview'?'版本预览仅查看，请到对应运行环境复核':
        c.state==='waiting'?(c.review?(embed?'请在「流程与待办」中查看复核':'核对当前字段和执行过程后确认'):'等待其他复核人员处理'):
        c.state==='interrupted'?'执行中断，请核对上次操作结果':
        c.state==='rejected'?'已驳回，后续步骤停止':
        c.state==='failed'?c.reason||'请打开执行记录查看失败原因':
        c.state==='validating'?'正在检查本批数据质量':
        c.state==='running'?nodeLabels[c.node]||'正在执行':
        c.unchanged?'无新增记录，沿用上次快照':c.count!=null?'已校验并生效 '+c.count+' 条':'已执行完毕';
      const stageLabels={...nodeLabels,fetch:'读取来源',inspect:'数据校验',snapshot:'生效快照'};
      const states={...labels,idle:'未执行',skipped:'已跳过'};
      const stages=(c.stages||[]).map(([type,state])=>{
        const label=stageLabels[type]||'步骤',hint=label+' · '+states[state];
        return `<li data-state="${esc(state)}" title="${esc(hint)}" aria-label="${esc(hint)}">${esc(label)}${state==='skipped'?' · 跳过':''}</li>`;
      }).join('');
      detail.dataset.state=c.state;
      detail.innerHTML=`<div class="board-title"><b>${esc(c.name)}</b><span>${esc(caption(c))}</span></div>
        <small>${esc(note.join(' · '))}</small>
        ${stages?`<ol class="board-track" aria-label="本次流程">${stages}</ol>`:''}
        <div class="board-result"><div><strong>${esc(summary)}</strong>
        ${c.fetched!=null?`<small>${esc([c.day&&'数据日 '+c.day,'取回 '+c.fetched+' 条',c.issues?'异常 '+c.issues+' 项':''].filter(Boolean).join(' · '))}</small>`:''}</div>
        <div class="ws-inline"></div></div>`;
      const current=detail.querySelector('.board-track :is([data-state=running],[data-state=waiting],[data-state=validating],[data-state=failed],[data-state=interrupted],[data-state=rejected])');
      if(current)current.parentNode.scrollLeft=Math.max(0,current.offsetLeft-current.parentNode.offsetLeft-80);
      if(!embed){
        taskTimeline(detail,c.timeline,{open:expanded,focus:focused,select:i=>{view.timing=i;},
          reason:s=>s.state==='failed'?c.reason||'请打开执行详情核对错误。':''});
      }
      const actions=detail.querySelector('.ws-inline');
      if(!embed&&c.run)actions.append(act(c.review?'查看复核':'执行详情',()=>flowPanel(c.run,back,view.timing),c.review?'btn primary xs':'btn xs'));
      if(!embed&&['pending','blocked'].includes(c.state)){
        actions.append(...queueControls({id:c.key,flow_id:c.flowId,state:c.state,run_id:c.run,attempt:c.attempt},snapshot.owner,c.head,load));
      }
    }
    function render(animate=false){
      const all=snapshot.cards;
      const counts=[['all','全部',all],['review','待我确认',all.filter(c=>c.review)],['issues','异常与驳回',all.filter(issue)]];
      const cards=counts.find(([key])=>key===view.filter)[2];
      const layout=view.mode||(narrow()?'list':'board');
      const list=layout==='list'||view.filter!=='all';
      const focused=document.activeElement,focusKey=focused.dataset.key;
      const focusAction=detail.contains(focused)?focused.textContent:null;
      const scroll=[...grid.children].map(el=>el.scrollTop);
      const previous=animate&&!list?boardPositions(grid):null;
      for(const [i,[key,label,items]] of counts.entries()){
        if(!filters.children[i])filters.append(act(label,()=>{view.filter=key;render();},''));
        const button=filters.children[i];
        button.innerHTML=label+'<span>'+items.length+'</span>';
        button.setAttribute('aria-pressed',String(view.filter===key));
      }
      mode.hidden=view.filter!=='all';
      if(!mode.children.length)dataTabs(mode,[['board','分栏'],['list','列表']],layout,key=>{view.mode=key;view.filter='all';render();});
      [...mode.children].forEach((b,i)=>b.setAttribute('aria-pressed',String(i===Number(list))));
      grid.className=list?'board-list':'board-lanes';
      grid.replaceChildren();
      const card=c=>{
        const b=act('',()=>select(c),'board-item');
        b.title=c.name+' · '+c.created;
        b.dataset.key=c.key;b.dataset.state=c.state;
        b.innerHTML=`<b>${esc(c.name)}</b><time>${esc(tag(c))}</time>
          <span>${esc(origin(c))}</span><em>${esc(caption(c))}</em>`;
        return b;
      };
      if(list)grid.append(...cards.map(card));
      else{
        boardColumns(grid,lanes.map(([key,title,icon])=>({key,title,icon,items:cards.filter(c=>c.state===key)})),card);
        const problems=cards.filter(issue);
        if(problems.length){
          const tray=document.createElement('div');
          tray.className='board-problems';
          tray.append(...problems.map(card));grid.append(tray);
        }
      }
      if(!cards.length){
        const empty=document.createElement('div');
        empty.className='board-empty';
        empty.textContent=view.filter==='all'?(embed?'暂无可见任务。':'暂无执行批次。可从「任务」运行已有流程。'):view.filter==='review'?'暂无需要你确认的任务':'暂无异常或驳回记录';
        grid.append(empty);
      }
      const selected=cards.find(c=>c.key===view.key)||cards.find(c=>c.review)||cards.find(c=>c.state!=='done')||cards[0];
      select(selected);
      if(animate)[...grid.children].forEach((el,i)=>{el.scrollTop=scroll[i]||0;});
      for(const b of grid.querySelectorAll('[data-key]')){
        if(b.dataset.key===focusKey)b.focus({preventScroll:true});
      }
      if(!narrow())boardMotion(grid,previous);
      if(focusAction) [...detail.querySelectorAll('button')].find(b=>b.textContent===focusAction)?.focus({preventScroll:true});
      limit.textContent=snapshot.limited?'队列、运行与待确认、近期结果各展示最多 100 条。':'';
    }
    function resized(){if(mount()&&snapshot&&!view.mode)render();}
    const watch=embed?new ResizeObserver(()=>{
      if(snapshot&&!view.mode&&grid.classList.contains('board-list')!==(narrow()||view.filter!=='all'))resized();
    }):new MutationObserver(stop);
    function stop(){
      stopped=true;
      clearTimeout(timer);
      watch.disconnect();
      desk.removeEventListener('close',stop);
      small.removeEventListener('change',resized);
    }
    if(embed)watch.observe(host);
    else{
      watch.observe(panelBody,{childList:true});
      desk.addEventListener('close',stop);
    }
    small.addEventListener('change',resized);
    async function load(){
      if(pending||!mount())return;
      clearTimeout(timer);
      refresh.disabled=pending=true;
      try{
        const data=await projectRequest(embed?'flows/cards'+(embed.flow?'/'+encodeURIComponent(embed.flow):''):'flows/board');
        if(!mount())return;
        snapshot=data;offline=false;
        const env=data.owner==='center'?'开发环境':(data.owner==='runtime'?'独立运行':'版本预览')+' v'+data.version;
        stamp.textContent=env+' · '+data.checkedAt.slice(-8);
        const next=JSON.stringify([data.cards,data.limited]);
        if(signature!==next){render(!!signature);signature=next;}
      }catch(error){
        if(!mount())return;
        signature='';offline=true;snapshot=null;
        stamp.textContent='刷新失败';
        grid.textContent='暂时无法获取任务，请刷新或重新登录。';
        grid.className='board-list';
        mode.hidden=true;
        filters.replaceChildren();mode.replaceChildren();select(null);
        limit.textContent='';
      }finally{
        refresh.disabled=pending=false;
        if(mount()&&embed){
          if(embed.refresh!==0)timer=setTimeout(check,([5,15,60].includes(embed.refresh)?embed.refresh:5)*1000);
        }else if(mount())timer=setTimeout(check,offline?10000:snapshot?.cards.some(c=>['pending','running','validating'].includes(c.state))?1500:4000);
      }
    }
    function check(){
      if(!mount())return stop();
      if(document.hidden)timer=setTimeout(check,4000);
      else load();
    }
    if(embed){queueMicrotask(load);return stop;}
    return load();
  }
