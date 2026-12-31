  // The board stores only positions and viewport. Edges always come from backend/inspect.
  function graphEditor({el,bar,report,data,nodes,edges,kinds,workspace,focus,select}){
    const section=el.querySelector('section');
    section.innerHTML=`<div id="cgStage" tabindex="0" aria-label="关系画布，拖动空白平移">
        <div id="cgPlane"><svg></svg></div>
        <div id="cgZoom"></div>
      </div><div id="cgHint" role="status"></div>`;
    const stage=$('#cgStage'),plane=$('#cgPlane'),svg=plane.querySelector('svg'),hint=$('#cgHint');
    const cards=new Map(),pos=new Map(),expanded=new Set(workspace.layout?.expanded);
    let zoom=workspace.layout?.zoom||1,pan=workspace.layout?.pan||[0,0],gesture=null;
    const layout=()=>({positions:Object.fromEntries(pos),pan,zoom,focus:focus.key,expanded:[...expanded].filter(k=>pos.has(k))});
    const state=document.createElement('span');
    let pending=null;
    el.refreshGraph=addFlow=>backendPanel('links',focus.id,{version:workspace.version,layout:layout(),addFlow,unsaved:state.textContent==='布局有改动'});
    const flows=graphFlows(data,inspector,el.refreshGraph);
    const refresh=act('刷新关系',()=>el.refreshGraph());
    const save=act('保存布局',async()=>{
      const current=layout();
      save.disabled=true;
      try{
        const result=await backendRequest('graph-layout',{layout:current,version:workspace.version,confirmed:true});
        workspace.version=result.version;
        workspace.layout=current;
        state.textContent=JSON.stringify(current)===JSON.stringify(layout())?'布局已保存':'布局有改动';
      }finally{save.disabled=false;}
    },'btn primary');
    const view=act('返回查看',()=>backendPanel('links',focus.id));
    bar.replaceChildren(view,act('聚焦上下游',()=>arrange(false)),act('全部节点',()=>arrange(true)),
      act('自动排布',()=>arrange(null)),act('新建流程',flows.create),refresh,state,save);
    state.textContent=workspace.unsaved?'布局有改动':workspace.layout?'已载入布局':'';
    const ratio=act('',()=>scale(1));
    $('#cgZoom').append(act('−',()=>scale(zoom/1.2)),ratio,act('+',()=>scale(zoom*1.2)),act('适应',()=>fit()));
    function transform(changed=true){
      plane.style.transform=`translate(${pan[0]}px,${pan[1]}px) scale(${zoom})`;
      ratio.textContent=Math.round(zoom*100)+'%';
      if(changed)state.textContent='布局有改动';
    }
    function scale(next,x=stage.clientWidth/2,y=stage.clientHeight/2){
      next=Math.max(.1,Math.min(2,next));
      pan=[x-(x-pan[0])*next/zoom,y-(y-pan[1])*next/zoom];
      zoom=next;transform();
    }
    function fit(changed=true){
      const rects=[...cards.values()];
      const x=Math.min(...rects.map(c=>c.offsetLeft)),y=Math.min(...rects.map(c=>c.offsetTop));
      const w=Math.max(...rects.map(c=>c.offsetLeft+c.offsetWidth))-x;
      const h=Math.max(...rects.map(c=>c.offsetTop+c.offsetHeight))-y;
      zoom=Math.max(.1,Math.min(1,(stage.clientWidth-28)/(w+88),(stage.clientHeight-52)/(h+84)));
      pan=[(stage.clientWidth-w*zoom)/2-x*zoom,(stage.clientHeight-36-h*zoom)/2-y*zoom];
      transform(changed);
    }
    function arrange(every,changed=true){
      const shown=every===null?[...pos.keys()].map(k=>nodes.get(k)):
        every?[...nodes.values()]:[...new Set([focus,...focus.refs.flatMap(e=>[e.from,e.to])])];
      pos.clear();
      const groups=[[],[],[]];
      for(const n of shown){
        const side=every===false?(n===focus?1:focus.refs.some(e=>e.from===n)?0:2):
          n.kind==='table'?0:n.kind==='page'?1:2;
        groups[side].push(n);
      }
      let x=0;
      for(const group of groups){
        if(!group.length)continue;
        let y=0;
        for(const n of group){pos.set(n.key,[x,y]);y+=height(n)+28;}
        for(const n of group)pos.get(n.key)[1]-=y/2;
        x+=322;
      }
      redraw();fit(changed);
    }
    const ports=new Map([...nodes.values()].filter(n=>n.kind==='page').map(n=>[n.key,graphPorts(n.id)]));
    function height(n){return 68+(expanded.has(n.key)?(ports.get(n.key)?.length||0)*32:0);}
    function choose(n){
      cards.get(focus.key)?.classList.remove('cg-chosen');
      focus=n;cards.get(n.key)?.classList.add('cg-chosen');select(n);
      hint.textContent=n.name+' · '+n.refs.length+' 处引用　拖动右侧圆点连接目标，点线修改，点页面箭头展开积木。';
      if(pending)hint.textContent='从「'+pending.node.name+'」连接，点选目标节点或左侧目录。Esc 取消。';
    }
    function reveal(n){
      const from=pending;
      cancelLine();
      if(!pos.has(n.key)){
        const [x,y]=pos.get(focus.key);
        let a=x+(n.kind==='table'?-322:322),b=y;
        while([...pos].some(([k,[l,t]])=>Math.abs(l-a)<230&&t+height(nodes.get(k))+12>b&&b+height(n)+12>t))b+=104;
        pos.set(n.key,[a,b]);redraw();fit();
      }else{
        const [l,t]=pos.get(n.key);
        if(zoom<.55||l*zoom+pan[0]<0||(l+208)*zoom+pan[0]>stage.clientWidth||t*zoom+pan[1]<0||(t+68)*zoom+pan[1]>stage.clientHeight){
          zoom=1;pan=[stage.clientWidth/2-l-104,stage.clientHeight/2-t-34];transform();
        }
      }
      choose(n);
      if(from)connect(from,n);
    }
    function place(c,[x,y]){c.style.left=x+'px';c.style.top=y+'px';}
    function redraw(){
      cancelLine();
      cards.forEach(c=>c.remove());cards.clear();
      for(const [key,point] of pos){
        const n=nodes.get(key),c=document.createElement('div');
        c.className='cg-card';c.dataset.key=key;c.dataset.kind=n.kind;
        const head=act('',()=>pending?finish(c):choose(n),'cg-head');
        head.title=n.name;
        head.innerHTML=`<span>${kinds[n.kind]} · ${n.refs.length} 处</span><b>${esc(n.name)}</b>`;
        c.append(head);place(c,point);plane.append(c);cards.set(key,c);
        if(n.kind==='page'){
          const rows=ports.get(n.key);
          const toggle=act(expanded.has(key)?'⌃':'⌄',()=>{
            if(expanded.has(key))expanded.delete(key);
            else expanded.add(key);
            focus=n;
            const below=[...pos].filter(([k,[x,y]])=>k!==key&&Math.abs(x-point[0])<224&&y>=point[1]).sort((a,b)=>a[1][1]-b[1][1]);
            let bottom=point[1]+height(n)+20;
            for(const [k,xy] of below){xy[1]=Math.max(xy[1],bottom);bottom=xy[1]+height(nodes.get(k))+20;}
            redraw();fit();
          },'cg-expand');
          toggle.disabled=!rows.length;
          toggle.title=rows.length?'展开或收起连接位置':'系统页或没有可用的连接位置';
          toggle.setAttribute('aria-label',(expanded.has(key)?'收起':'展开')+n.name+'的积木');
          toggle.setAttribute('aria-expanded',expanded.has(key));c.append(toggle);
          if(expanded.has(key))rows.forEach((port,i)=>{
            const row=document.createElement('div');
            row.className='cg-slot';row.dataset.index=i;
            row.innerHTML='<span>'+esc(port.name)+'</span>';row.title=port.name;
            if(port.view){
              row.querySelector('span').replaceWith(act(port.name,()=>displayBinding(n,port),'cg-display'));
            }
            c.append(row);
            if(port.input||port.output)socket(row,n,port.input?'in':'out',port);
          });
        }
        if(n.kind==='flow'){
          const menu=act('⋯',()=>relations(n),'cg-expand');
          menu.title='查看步骤、运行或复用 '+n.name;menu.setAttribute('aria-label',menu.title);
          c.append(menu);
        }
        if(n.kind==='page'||n.kind==='flow'||data.models.some(m=>n.kind==='table'&&m.id===n.id))socket(c,n,'in');
        if(n.kind==='page'||n.kind==='flow'||n.kind==='table'&&!n.id.startsWith('sys_'))socket(c,n,'out');
        if(n.refs.length){
          const count=act(n.refs.length+' 处',()=>relations(n),'cg-count');
          count.title='查看 '+n.name+' 的全部连接';
          head.querySelector('span').textContent=kinds[n.kind];c.append(count);
        }
      }
      draw();choose(focus);
    }
    function path(x,y,u,v,route=false){
      // Leave titles unobstructed when an edge skips over an intermediate column.
      if(route&&u-x>300){
        const top=Math.min(...[...cards.values()].filter(c=>c.offsetLeft>x&&c.offsetLeft+c.offsetWidth<u)
          .map(c=>c.offsetTop),y,v)-25;
        return 'M'+x+' '+y+' q37 0 37 -20 V'+(top+14)+' q0 -14 14 -14 H'+(u-51)+' q14 0 14 14 V'+(v-20)+' q0 20 37 20';
      }
      // Route a return below its neighbours instead of running through their titles.
      if(route&&u<x+16){
        const bottom=Math.max(...[...cards.values()].filter(c=>c.offsetLeft<=x&&c.offsetLeft+c.offsetWidth>=u)
          .map(c=>c.offsetTop+c.offsetHeight),y,v)+30;
        return 'M'+x+' '+y+' q32 0 32 24 V'+(bottom-16)+' q0 16 -16 16 H'+(u-16)+' q-16 0 -16 -16 V'+(v+24)+' q0 -24 32 -24';
      }
      const d=Math.max(24,(u-x)*.46);
      return `M${x} ${y} C${x+d} ${y} ${u-d} ${v} ${u} ${v}`;
    }
    const bundles=new Map();
    for(const e of edges){
      if(!e.link.flow)continue;
      const key=e.from.key+'>'+e.to.key;
      if(!bundles.has(key))bundles.set(key,[]);
      e.group=bundles.get(key);
      e.group.push(e);
    }
    function draw(){
      const lines=[];
      function anchor(n,card,l){
        const rows=ports.get(n.key);
        if(!expanded.has(n.key)||!rows||l.page!==n.id)return card.offsetTop+34;
        const i=rows.findIndex(p=>p.block===l.block&&p.ctrl===l.controlId&&(p.slot||'')===(l.slot||''));
        return card.offsetTop+(i<0?34:83+i*32);
      }
      edges.forEach((e,i)=>{
        const a=cards.get(e.from.key),b=cards.get(e.to.key);
        if(!a||!b||e.group&&e.group[0]!==e)return;
        const x=a.offsetLeft+a.offsetWidth,y=anchor(e.from,a,e.link),u=b.offsetLeft,v=anchor(e.to,b,e.link);
        const d=path(x,y,u,v,true);
        const color=e.extra?'var(--warn)':e.from.kind==='page'||e.to.kind==='flow'?'var(--purple,#8254c7)':'var(--accent)';
        const tag=e.group?.length>1?e.group.length+' 个步骤':e.link.kind==='完成事件'?'完成后':
          e.link.flow&&Object.hasOwn(e.link,'write')?(e.link.write?'写入':'读取'):'';
        const label=tag&&u-x>=90&&Math.abs(v-y)<12?`<text class="cg-flow-label" x="${(x+u)/2}" y="${(y+v)/2-9}">${tag}</text>`:'';
        lines.push(`<g data-edge="${i}" stroke="${color}"><title>${esc(e.text)}</title>${label}<path class="cg-hit" d="${d}"/><path d="${d}" ${e.extra?'stroke-dasharray="4 4"':''}/><path d="M${u-7} ${v-4}l6 4 -6 4"/></g>`);
      });
      svg.innerHTML=lines.join('');
      svg.querySelectorAll('g').forEach(g=>{
        const e=edges[g.dataset.edge];
        g.onclick=()=>e.group?.length>1?relations(e.to,e.group):inspect(e);
      });
    }
    function socket(parent,node,side,slot){
      const b=act('',()=>{},'cg-socket cg-'+side);
      b.title=(side==='in'?'连入 ':'从这里连出 ')+(slot?.name||node.name);
      b.setAttribute('aria-label',b.title);
      b.endpoint={node,slot};
      b.onclick=e=>{
        if(e.detail)return;
        if(side==='out')startLine(b);
        else if(pending)finish(b);
      };
      parent.append(b);
    }
    function cancelLine(){
      pending=null;stage.querySelector('.cg-pending')?.classList.remove('cg-pending');
    }
    function startLine(b){
      cancelLine();pending=b.endpoint;b.classList.add('cg-pending');choose(pending.node);stage.focus({preventScroll:true});
    }
    function clearPreview(){
      svg.querySelector('.cg-preview')?.remove();
      stage.querySelector('.cg-over')?.classList.remove('cg-over');
    }
    function previewLine(b,e){
      const r=b.getBoundingClientRect(),p=plane.getBoundingClientRect();
      const d=path((r.x+r.width/2-p.x)/zoom,(r.y+r.height/2-p.y)/zoom,(e.clientX-p.x)/zoom,(e.clientY-p.y)/zoom);
      clearPreview();
      svg.insertAdjacentHTML('beforeend',`<path class="cg-preview" d="${d}" stroke="var(--accent)" stroke-dasharray="6 3"/>`);
      document.elementFromPoint(e.clientX,e.clientY)?.closest('.cg-card')?.classList.add('cg-over');
    }
    function finish(target){
      const src=pending,card=target?.closest('.cg-card'),row=target?.closest('.cg-slot');
      cancelLine();clearPreview();choose(focus);
      if(!card)return;
      const dest=nodes.get(card.dataset.key);
      connect(src,dest,row&&ports.get(dest.key)[row.dataset.index]);
    }
    function inspector(title){
      $('#cgInspector')?.remove();
      $('#wsError').textContent='';
      const box=document.createElement('div');box.id='cgInspector';
      box.innerHTML=`<div class="cg-caption"><strong>${esc(title)}</strong></div><div class="cg-fields"></div><div class="cg-foot"></div>`;
      const close=()=>{box.remove();$('#wsError').textContent='';};
      box.firstElementChild.append(act('关闭',close));
      box.onkeydown=e=>{
        if(e.key==='Escape'){e.preventDefault();close();}
        if(e.key==='Enter'&&e.target.matches('input'))e.preventDefault();
      };
      section.append(box);box.querySelector('button').focus({preventScroll:true});
      return {fields:box.children[1],foot:box.lastElementChild,close};
    }
    function relations(n,group){
      choose(n);
      const {fields}=inspector(n.name+' · 连接');
      if(n.kind==='flow'&&!group)flows.overview(n.id,fields);
      for(const e of group||n.refs){
        const b=act('',()=>{
          if(!pos.has(e.from.key))reveal(e.from);
          if(!pos.has(e.to.key))reveal(e.to);
          inspect(e);
        },'cg-relation');
        b.innerHTML=`<b>${esc(e.from.name)} → ${esc(e.to.name)}</b><small>${esc(e.text)}</small>`;
        fields.append(b);
      }
    }
    function inspect(e){
      const l=e.link;
      if(l.flow&&(l.kind==='完成事件'||l.kind==='流程'&&Object.hasOwn(l,'write')))return flows.connect(e.from,e.to,l);
      if(l.board||l.wire||!l.page||!['表格','积木引用','跨页','按钮'].includes(l.kind)){
        const {fields}=inspector('连接详情');
        const hint=l.board?'请到来源页的「设置看板」修改。':'该关系由'+(l.wire?'多步动作':'业务流程')+'管理，请在原步骤中修改。';
        fields.textContent=e.from.name+' → '+e.to.name+' · '+e.text+'。'+hint;
        return;
      }
      connect({node:e.from},e.to,null,l);
    }
    function displayBinding(node,port,source){
      const page=publishedPages[node.id],b=page.blocks.find(i=>i.id===port.block);
      const tables=getTableBlocks(page).filter(t=>t.visible!==false&&t.config.dataSourceId&&(!source||t.config.dataSourceId===source));
      const form=inspector('展示积木 · '+b.title);
      const {fields,foot}=form;
      fields.textContent='通过本页表格共享数据和筛选。';
      const select=document.createElement('select');select.setAttribute('aria-label','关联表格');
      select.innerHTML=options(tables.map(t=>[t.id,t.title+' · '+(DATA_SOURCES[t.config.dataSourceId]?.name||'')]),b.config.targetTableId);
      if(tables.length)fields.append(select);
      else fields.textContent+='请先把数据源连到本页的一张表格。';
      const save=async remove=>{
        const copy=structuredClone(page);
        if(remove){
          const l=collectEffectiveBlockLinks(copy).find(l=>l.toBlockId===b.id&&l.fromBlockId===b.config.targetTableId);
          if(!l||!disconnectBlockLink(copy,l.id,l.fromBlockId,b.id))throw Error('无法定位原连线。');
        }else if(!connectBlocks(copy,select.value,b.id))throw Error('请选择可用的关联表格。');
        await savePage(form,page,copy,(remove?'断开':'更新')+'「'+b.title+'」的表格绑定');
      };
      if(!b.config.unbound&&b.config.targetTableId)foot.append(act('断开连接',()=>save(true),'btn cg-break'));
      if(tables.length)foot.append(act('保存连接',()=>save(false),'btn primary'));
    }
    function connect(src,to,dest,link){
      const from=src.node,source=from.kind==='table'&&to.kind==='page';
      if(from!==to&&(from.kind==='flow'&&['table','flow'].includes(to.kind)||from.kind==='table'&&to.kind==='flow'))
        return flows.connect(from,to);
      if(from===to||!source&&!(from.kind==='page'&&['flow','page'].includes(to.kind))){
        hint.textContent='请将表连到页面或流程，页面连到其他页面或流程，流程连到项目表或另一流程。';return;
      }
      const id=source?to.id:from.id;
      if(source&&dest?.view)return displayBinding(to,dest,from.id);
      const page=publishedPages[id];
      if(!page||page.systemPage||source&&from.id.startsWith('sys_')){
        hint.textContent='系统管理页和受保护数据使用系统定义的绑定。';return;
      }
      const form=inspector(source?'绑定数据源':to.kind==='page'?'跨页联动':'按钮触发流程');
      const commit=(copy,note,target)=>savePage(form,page,copy,note,target);
      graphBinding({form,from,to,page,source,slot:source?dest:src.slot,link,report,data,ports:ports.get('page:'+id),commit});
    }
    async function savePage(form,page,copy,note,to){
      const id=page.id,version=report.versions[id];
      if(dirty||running())throw Error('请先保存当前画布并退出预览。');
      const fresh=await backendRequest('inspect');
      if(pageVersions.get(id)!==version||fresh.versions[id]!==version||
          to?.kind==='page'&&fresh.versions[to.id]!==report.versions[to.id])
        throw Error('页面版本已变化，请关闭面板并刷新关系后重试。');
      if(to?.kind==='flow'&&!fresh.flowIds.includes(to.id))throw Error('流程已变更，请刷新关系。');
      if(!form.fields.isConnected||!desk.open)return;
      if(getTableBlocks(copy).some(t=>tableStates[t.id]?.dirtyEdits?.size&&page.blocks.find(b=>b.id===t.id)?.config.dataSourceId!==t.config.dataSourceId))
        throw Error('请先处理未提交的单元格。');
      if(!confirm(note+'？将保存「'+page.name+'」开发版，不执行动作。'))return;
      if(!await persistPageToBackend(id,copy,note))throw Error('未保存，请刷新关系核对页面版本。');
      await applyGraphPage(id,copy,pageVersions.get(id));
      liveLesson?.hit?.('graphSaved');
      form.close();
      await el.refreshGraph();
      $('#cgHint').textContent='已保存「'+page.name+'」，前端积木与关系图已同步。';
    }
    stage.onwheel=e=>{
      e.preventDefault();
      const r=stage.getBoundingClientRect();
      scale(zoom*Math.exp(Math.max(-.25,Math.min(.25,-e.deltaY*.002))),e.clientX-r.left,e.clientY-r.top);
    };
    stage.onpointerdown=e=>{
      if(e.button!==0||gesture||e.target.closest('#cgZoom,.cg-expand,.cg-count,[data-edge]'))return;
      const socket=e.target.closest('.cg-socket');
      if(socket?.classList.contains('cg-out')){
        gesture={port:socket,x:e.clientX,y:e.clientY};
        stage.setPointerCapture(e.pointerId);
        return;
      }
      if(pending&&e.target.closest('.cg-card')){
        finish(e.target);
        return;
      }
      cancelLine();
      const head=e.target.closest('.cg-head'),card=head?.closest('.cg-card');
      if(!card&&e.target.closest('.cg-card'))return;
      const key=card?.dataset.key;
      gesture={card,key,start:key?pos.get(key):pan,x:e.clientX,y:e.clientY};
      if(key)choose(nodes.get(key));
      stage.setPointerCapture(e.pointerId);
    };
    stage.onpointermove=e=>{
      if(!gesture||!stage.hasPointerCapture(e.pointerId))return;
      if(gesture.port){
        if(!gesture.moved&&Math.hypot(e.clientX-gesture.x,e.clientY-gesture.y)<5)return;
        gesture.moved=true;
        previewLine(gesture.port,e);
        return;
      }
      const {start,x,y,card,key}=gesture,div=card?zoom:1;
      const p=[start[0]+(e.clientX-x)/div,start[1]+(e.clientY-y)/div];
      if(card){pos.set(key,p);place(card,p);draw();}else pan=p;
      transform();
    };
    stage.onpointerup=e=>{
      if(!gesture?.port||!stage.hasPointerCapture(e.pointerId))return;
      const {port,moved}=gesture;
      startLine(port);
      if(moved)finish(document.elementFromPoint(e.clientX,e.clientY));
    };
    stage.onlostpointercapture=()=>{gesture=null;clearPreview();};
    stage.onkeydown=e=>{
      if(e.key==='Escape'&&(pending||gesture?.port)){e.preventDefault();gesture=null;cancelLine();clearPreview();choose(focus);}
    };
    if(workspace.layout)for(const [key,point] of Object.entries(workspace.layout.positions))if(nodes.has(key))pos.set(key,point);
    if(!pos.has(focus.key))arrange(false,false);
    else{redraw();transform(false);}
    if(workspace.addFlow&&nodes.has('flow:'+workspace.addFlow))reveal(nodes.get('flow:'+workspace.addFlow));
    let width=stage.clientWidth,heightPx=stage.clientHeight;
    const resize=new ResizeObserver(()=>{
      if(!el.isConnected){resize.disconnect();return;}
      if(desk.open&&stage.clientWidth&&(width!==stage.clientWidth||heightPx!==stage.clientHeight)){
        width=stage.clientWidth;heightPx=stage.clientHeight;fit(false);
      }
    });
    resize.observe(stage);
    return {reveal};
  }

  // Match the front-end page version before editing its bindings. Never rebase a dirty draft.
  async function applyGraphPage(id,page,version){
    if(version<pageVersions.get(id))return;
    const current=id===curPageId;
    if(current&&dirty)throw Error('本页有未保存的修改，已保留草稿。请先核对页面版本。');
    for(const table of getTableBlocks(page)){
      const key=table.config.dataSourceId;
      if(publishedPages[id]?.blocks.find(b=>b.id===table.id)?.config.dataSourceId===key)continue;
      if(current&&tableStates[table.id]?.dirtyEdits?.size)throw Error('请先处理未提交的单元格。');
      if(key&&!DATA_SOURCES[key]&&!await refreshDataSourceFromBackend(key))throw Error('无法读取绑定源，请刷新项目。');
      if(current)delete tableStates[table.id];
    }
    if(version<pageVersions.get(id))return;
    if(current&&dirty)throw Error('当前画布正在编辑，请核对页面版本。');
    pageVersions.set(id,version);
    publishedPages[id]=page;
    pageStates[id] ||= structuredClone(page.pageState||{});
    if(current){
      if(editMode)draftSchema=structuredClone(page);
      renderCanvas();
      if(editMode&&!$('#studioFloat').hidden)renderStudioBody();
    }
  }

  async function receiveGraphChange(id){
    if(!canDo('admin'))return;
    const graph=desk.open?$('#cdGraph'):null;
    if(graph?.querySelector('#cgInspector')){
      $('#wsError').textContent=(id?'页面':'流程')+'已在另一窗口保存。请取消本次连线并刷新关系图。';
      return;
    }
    if(id){
      const saved=await projectRequest('pages');
      if(!saved.pages[id]||saved.versions[id]<=pageVersions.get(id))return;
      await applyGraphPage(id,saved.pages[id],saved.versions[id]);
    }
    if(graph?.isConnected&&desk.open){
      if(graph.refreshGraph)await graph.refreshGraph();
      else await backendPanel('links',id);
    }
  }

  // Only a saved schema can be changed here. Bindings are not copied into a graph database.
  async function syncGraphPages(report){
    const diff=Object.entries(report.versions).filter(([id,v])=>pageVersions.get(id)!==v);
    if(!diff.length)return;
    const saved=await projectRequest('pages');
    for(const [id,v] of diff){
      if(saved.versions[id]!==v)throw Error('页面版本刚刚变化，请刷新。');
      await applyGraphPage(id,saved.pages[id],v);
    }
  }

  function graphPorts(pageId){
    const page=publishedPages[pageId],ports=[];
    if(!page||page.systemPage)return ports;
    for(const b of page.blocks){
      if(b.visible===false)continue;
      const cfg=b.config||{},block=b.id;
      if(b.type==='fin-grid'&&!cfg.dataSourceId?.startsWith('sys_'))
        ports.push({block,input:true,name:'表格 · '+b.title,current:cfg.dataSourceId});
      if(cfg.pluginId==='core_universal_connector')
        ports.push({block,input:true,name:'接入器 · '+b.title,slot:'adapter',current:cfg.connectorId?'ds_conn_'+cfg.connectorId:''});
      const spec=extensionBlocks.get(b.type)?.parameters;
      for(const [slot,label] of Object.entries(spec?.sources||{})){
        ports.push({block,slot,secondary:true,input:true,name:label+' · '+b.title,current:cfg.sources?.[slot]});
      }
      if(['mini-chart','chart-deck','kpi-group','detail-inspector'].includes(b.type)||extensionBlocks.get(b.type)?.usesTable===true){
        const table=cfg.unbound?null:getTableById(cfg.targetTableId,page);
        ports.push({block,view:true,input:true,name:(b.title||'展示积木')+' ← '+(table?.title||'未连接')});
      }
      if(b.type==='toolbar'){
        ports.push({block,output:true,name:'新增按钮 · '+b.title});
        for(const c of cfg.controls||[]){
          if(c.kind!=='button'||!c.id||bindingFor(page,block,c.id)?.steps?.length)continue;
          if(c.action!=='none'&&!/^(page|flow):/.test(c.action))continue;
          ports.push({block,ctrl:c.id,output:true,name:'按钮 · '+c.label,current:c.action});
        }
      }
    }
    return ports.filter(p=>!p.view&&!p.secondary).concat(ports.filter(p=>p.view||p.secondary));
  }

  function graphBinding({form,from,to,page,source,slot,link,report,data,ports,commit}){
    const {fields,foot}=form;
    function note(text){
      const p=document.createElement('small');p.textContent=text;fields.append(p);return p;
    }
    function field(label,choices,current){
      const host=document.createElement('label'),input=document.createElement(choices?'select':'input');
      host.textContent=label;
      if(choices)input.innerHTML=options(choices,current);
      else{input.value=current;input.maxLength=64;}
      host.append(input);fields.append(host);return input;
    }
    function buttons(change){
      const apply=remove=>async()=>{
        if(foot.inert)return;
        $('#wsError').textContent='';foot.inert=true;
        try{await change(structuredClone(page),remove);}
        finally{foot.inert=false;}
      };
      if(link)foot.append(act('断开连接',apply(true),'btn cg-break'));
      foot.append(act('保存连接',apply(false),'btn primary'));
    }
    note(from.name+' → '+to.name);
    const choices=ports.filter(p=>source?p.input&&!p.view:p.output);
    const owner=link?choices.find(p=>p.block===link.block&&p.ctrl===link.controlId&&(p.slot||'')===(link.slot||'')):slot;
    if(link&&!owner){
      note('该引用由积木的内部参数或系统模板维护。修改单个来源可能使字段映射失效，请在原积木中配置。');return;
    }
    if(!choices.length&&!source&&!page.blocks.some(b=>b.type==='toolbar')){
      choices.push({output:true,name:'新建工具栏并添加按钮'});
    }
    if(!choices.length){
      note(source?'请先在目标页面放入表格或通用接入器。':'页面没有可用的工具栏。');return;
    }
    const selected=choices.includes(owner)?owner:choices[0];
    const pick=field(source?'目标积木':'来源按钮',choices.map((p,i)=>[String(i),p.name]),String(choices.indexOf(selected)));
    if(link)pick.disabled=true;
    const port=()=>choices[pick.value];
    if(source){
      const keys={...report.sources,...report.models,...report.adapters};
      const available=()=>Object.entries(keys).filter(([id])=>port().secondary?DATA_SOURCES[id]&&(!DATA_SOURCES[id].remote||DATA_SOURCES[id].model):port().slot?Object.hasOwn(report.adapters,id):
        !id.startsWith('sys_')&&(!id.startsWith('ds_conn_')||report.mapped.includes(id)));
      const sel=field('数据源',[],from.id);
      const desc=note('');
      pick.onchange=()=>{
        const old=port().current;
        sel.innerHTML=options([['','选择数据源'],...available()],from.id);
        desc.textContent=old?'原绑定为「'+(keys[old]||old)+'」。仅更换这个积木的来源，请核对依赖该表的筛选、公式和动作。':'该积木尚未绑定数据源。';
        if(!sel.value)desc.textContent+=' 当前来源不适用于这个积木。';
      };
      pick.onchange();
      buttons(async(copy,remove)=>{
        const b=copy.blocks.find(b=>b.id===port().block),id=remove?'':sel.value;
        if(!remove&&!available().some(([key])=>key===id))throw Error('请选择可用的数据源。');
        if(port().current===id)throw Error('此积木已经绑定到该来源。');
        if(id&&!port().slot&&!DATA_SOURCES[id]){
          if(!await refreshDataSourceFromBackend(id))throw Error('未能读取来源，请先在数据源中确认配置。');
        }
        if(port().secondary){
          const cfg=b.config,spec=extensionBlocks.get(b.type).parameters;
          (cfg.sources??={})[port().slot]=id;
          if(id)for(const [prop,[label,,optional,role]] of Object.entries(spec.fields)){
            if(role!==port().slot)continue;
            const value=cfg.direction.fields[prop];
            if(optional&&!value||spec.allowId&&value==='id')continue;
            if(!DATA_SOURCES[id].columns.some(c=>c.key===value))throw Error('数据源缺少「'+label+'」所需的字段 '+value+'。请先核对映射。');
          }
          spec.validate?.(cfg.direction.params,cfg.direction.fields,cfg);
        }else bindProjectSource(b,id);
        await commit(copy,remove?'断开「'+b.title+'」的数据源，保留积木':'将「'+b.title+'」绑定到「'+keys[id]+'」');
      });
      return;
    }

    const jump=to.kind==='page', prefix=jump?'page:':'flow:';
    const targets=jump?appMenu().filter(m=>!m.hidden&&m.id!==page.id&&publishedPages[m.id]).map(m=>[m.id,m.label]):
      data.flows.map(f=>[f.id,f.name]);
    const dest=field(jump?'目标页面':'业务流程',[['','请选择'],...targets],to.id);
    const label=field('按钮名称',null,'');
    const tables=getTableBlocks(page).filter(t=>t.visible!==false);
    const table=field('来源表格',[['',jump?'仅跳转':'默认表格'],...tables.map(t=>[t.id,t.title])],'');
    const mapping=document.createElement('div');fields.append(mapping);
    const info=note('');
    let control;
    const changeFields=()=>{
      control.action=prefix+dest.value;
      if(jump){
        if(dest.value)jumpFields(mapping,control,tables.find(t=>t.id===table.value),()=>{});
        else mapping.replaceChildren();
      }
    };
    dest.onchange=table.onchange=()=>{
      clearJump(control);
      changeFields();
    };
    pick.onchange=()=>{
      const selected=port(),original=selected.ctrl&&wireControl(page,selected.block,selected.ctrl);
      control=original?structuredClone(original):{id:'btn_'+crypto.randomUUID().slice(0,10),kind:'button',zone:'row1-right'};
      label.value=control.label||(jump?'查看'+to.name:to.name);
      table.value=original?wireTable(original,page)?.id||'':tables[0]?.id||'';
      if(original?.action!==prefix+dest.value)dest.onchange();else changeFields();
      info.textContent=(!original?'将在来源页新增按钮。':'将修改当前按钮，保留位置和外观。')+
        (jump?'字段筛选只在此次跳转时生效。':'同名字段会从选中行带入流程，运行时仍由操作人确认。');
    };
    pick.onchange();
    buttons(async(copy,remove)=>{
      const selected=port();
      const bar=selected.block?copy.blocks.find(b=>b.id===selected.block):ensureToolbarBlock(copy);
      const ctrl=selected.ctrl?wireControl(copy,bar.id,selected.ctrl):control;
      if(remove){
        ctrl.action='none';ctrl.isWrite=false;
        clearJump(ctrl);
        return commit(copy,'断开「'+ctrl.label+'」的动作，保留按钮');
      }
      if(!label.value.trim()||!dest.value)throw Error('请填写名称并选择目标。');
      if(jump&&control.sourceField&&!table.value)throw Error('请选择来源表格后再传值。');
      if(jump&&control.sourceField&&(!control.jumpTable||!control.targetField||
          [...mapping.querySelectorAll('[data-jump]')].some(s=>!s.value)))throw Error('请补全有效的跨页字段映射。');
      if(!control.sourceField)clearJump(control);
      if(jump&&control.jumpWhen)checkJumpRule(control.jumpWhen,jumpColumns(tables.find(t=>t.id===table.value)),control.sourceField);
      control.label=label.value.trim();control.targetTableId=table.value;
      delete control.unbound;delete control.exceptTables;
      const binding=bindingFor(copy,bar.id,control.id);
      if(binding&&table.value)binding.toBlockId=table.value;
      else if(binding)copy.links=copy.links.filter(l=>l!==binding);
      if(selected.ctrl)bar.config.controls[bar.config.controls.indexOf(ctrl)]=control;
      else bar.config.controls.push(control);
      await commit(copy,'将「'+control.label+'」连接到「'+dest.selectedOptions[0].textContent+'」',{kind:to.kind,id:dest.value});
    });
  }
