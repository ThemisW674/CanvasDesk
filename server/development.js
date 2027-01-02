  // Editor only. All candidates are applied to copies through the same command interpreter as review.
  const reviewDevices={desktop:[1440,900,'桌面'],tablet:[820,1080,'平板'],phone:[390,844,'手机']};
  function reviewFrame(page,title,site,projectColors){
    const frame=document.createElement('iframe');
    frame.inert=true;frame.title=title;
    frame.cdReview=structuredClone(page);
    // Only expose an already verified, explicitly read-only renderer. Do not restore mounts in a review.
    const band=extensionBlocks.get('ui-interval'),kit=mounted.get(band?.sourceId);
    if(kit?.modules&&band?.reviewFilter&&!site){
      frame.cdDisplay={id:kit.id,aliases:kit.aliases?.slice(),css:kit.css,interval:band.reviewFilter,series:band.reviewSeries,choiceSet:band.choiceSet,
        patterns:patternKit?.review,
        motion:motionKit&&{attach:motionKit.attach,rows:motionKit.rows,metric:motionKit.metric},
        paint:studioKit&&{tables:studioKit.tables,cells:studioKit.cells,paintCell:studioKit.paintCell,ring:studioKit.ring,metric:studioKit.metric}};
    }
    if(projectColors)frame.cdPalette=structuredClone(projectColors.next);
    if(site)frame.cdPlan=structuredClone(site);
    frame.src=location.pathname.replace(/\/edit\/?$/,'/run')+'#layout-review';
    return frame;
  }

  async function reviewSizes(frames,measure,active){
    const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
    for(let n=0;n<150&&!frames.every(f=>f.cdReady);n++){
      if(!active())return;
      if(frames.some(f=>f.cdUnavailable))return;
      await wait(80);
    }
    if(!active()||!frames.every(f=>f.cdReady))return;
    const views={};
    for(const key of ['phone','tablet','desktop']){
      const [w,h]=reviewDevices[key];
      for(const f of frames){f.style.width=w+'px';f.style.height=h+'px';f.style.visibility='hidden';}
      // Resize can trigger responsive re-render and a fresh query. Wait for stable geometry.
      let last='';
      for(let n=0;n<40;n++){
        await wait(n?80:210);
        if(!active())return;
        if(frames.some(f=>!f.contentDocument||!f.cdReady||!f.cdSettled?.(w,h)))continue;
        const pair=frames.map(f=>measure(f.contentDocument)),sample=JSON.stringify(pair);
        if(sample===last){views[key]=pair;break;}
        last=sample;
      }
      if(!views[key])return;
    }
    return views;
  }

  // Inspect definitions, not DOM text, business rows or code. The detailed graph stays in the editor.
  const impactKinds={display:'仅改外观',alias:'只改显示列名',hidden:'隐藏列，源字段保留',remove:'移除画布元素，源数据保留',
    binding:'更换绑定',add:'新增积木',filter:'筛选设置',layout:'页面排版',edit:'积木配置',query:'查看引用'};
  // Effects describe what a user will see. A graph edge alone does not imply a write or a label change.
  const effectNames={header:'表头',phone:'手机记录标签',interval:'区间标题与上下限',picker:'字段选择器',
    reference:'按字段取值，改名不改计算',results:'表格结果',ranking:'图表重算',totals:'统计卡重算',
    detail:'详情刷新',selection:'勾选工具',spacing:'每屏行数',confirm:'点击应用后筛选',release:'松手即筛选',
    hiddenInput:'筛选字段可能不可用',source:'共用来源，未修改流程'};
  function affectedParts(groups,changes,selected,context={}){
    const {pages=[],links=[],selection=[],origin=curPageId}=context;
    const pool=new Map([...pages,...groups.map(g=>g.before)].map(p=>[p.id,p]));
    const indexes=new Map();
    const forPage=id=>{
      if(indexes.has(id))return indexes.get(id);
      const page=pool.get(id);
      if(!page)return;
      const blocks=new Map(page.blocks.filter(b=>!selection.length||selection.includes(b.id)).map(b=>[b.id,b]));
      const wires=collectEffectiveBlockLinks(page).filter(l=>blocks.has(l.fromBlockId)&&blocks.has(l.toBlockId));
      const info={page,blocks,wires};
      indexes.set(id,info);return info;
    };
    const title=b=>b?.title||b?.type||'积木';
    const result=[];
    for(const i of selected){
      const c=changes[i],pid=c.page||origin,group=groups.find(g=>g.id===pid),info=forPage(pid);
      if(!group||!info)continue;
      const {page,blocks,wires}=info;
      const b=blocks.get(c.id)||group.page.blocks.find(x=>x.id===c.id);
      const config=b?.config||{},property=c.property;
      const kind=c.op==='inspect'?'query':c.op==='delete_block'?'remove':
        c.op==='connect'||property==='targetTableId'?'binding':
        property==='fieldLabel'?'alias':property==='fieldVisible'&&c.value==='hide'?'hidden':
        property==='rangeApply'||property==='rangeStep'||property==='patternView'&&patternKit?.filters.includes(c.value)?'filter':
        c.op.startsWith('add_')?'add':['set_color','set_motion','set_palette','set_density','copy_style'].includes(c.op)||
        blockProperties[property]?.appearance?'display':c.op==='canvas_insets'||c.op==='place_block'?'layout':'edit';
      let field='';
      if(b?.type==='fin-grid'){
        if(c.op==='inspect'||blockProperties[property]?.part==='field')field=c.part;
        else if(property==='partStyle')field=c.part.replace(/^(?:head|cell|sum|ref)_/,'')!==c.part?c.part.replace(/^[^_]+_/,''):'';
        else if(c.region?.startsWith('column:'))field=c.region.slice(7);
      }
      const fieldName=field&&(config.fieldLabels?.[field]||presetFields(b).find(x=>x.key===field)?.label||field);
      const root=c.scope==='project'?'整个项目':[page.name||pid,b&&title(b),fieldName||c.region&&chartColors[c.region]].filter(Boolean).join(' › ');
      const references=new Map(),related=new Set(),sources=new Set(),unknown=new Set(),effects=new Map();
      const note=(code,target=b)=>{
        if(target&&target.visible!==false)effects.set(code+'|'+target.id,{code,target:title(target),id:target.id});
      };
      const next=group.page.blocks.find(x=>x.id===c.id);
      if(field&&kind==='alias'&&next&&!next.config.hidden?.includes(field)){note('header');note('phone');}
      if(kind==='filter'&&b){
        if(property==='rangeApply')note(c.value==='release'?'release':'confirm');
        const table=blocks.get(property==='patternView'?patternTable(group.page,next)?.id:next?.config.targetTableId);
        if(table?.type==='fin-grid'){
          note('results',table);
          for(const x of blocks.values()){
            if(x.config?.targetTableId!==table.id)continue;
            if(x.type==='chart-deck'&&x.config.summaryScope==='filtered')note('ranking',x);
            if(x.type==='kpi-group')note('totals',x);
            if(x.type==='detail-inspector')note('detail',x);
          }
        }
      }
      if(property==='selectionTools')note('selection');
      if(c.op==='set_density'||property==='density')note('spacing');
      const add=(type,id,path,exact=false)=>{
        const key=type+'|'+id+'|'+path;
        if(!references.has(key))references.set(key,{type,path,exact});
      };
      const binding=block=>{
        if(block?.type==='fin-grid'&&block.config?.dataSourceId)sources.add(block.config.dataSourceId);
      };
      binding(b);binding(blocks.get(config.targetTableId));
      if(config.targetTableId&&!blocks.has(config.targetTableId)&&!selection.length)unknown.add('目标表不可用');
      const ownsField=(cfg,key)=>key&&[
        cfg.groupBy,cfg.metricField,cfg.dateField,cfg.rowField,cfg.colField,cfg.valueField,cfg.scopeField,
        ...Object.values(cfg.direction?.fields||{}),...Object.values(cfg.seriesFields||{}),
        ...(cfg.cards||[]).flatMap(x=>[x.field,x.metricField,x.peer,x.valueField]),
        ...(cfg.controls||[]).flatMap(x=>[x.fieldKey,x.sourceField,x.targetField,x.jumpWhen?.field])
      ].includes(key);
      const tag={toolbar:'工具栏','fin-grid':'表格','chart-deck':'图表','mini-chart':'图表','kpi-group':'统计卡','ui-interval':'区间筛选'};
      const neighbors=new Set();
      function attached(other,w={}){
        if(!other||other.id===c.id)return;
        binding(other);
        const cfg=other.config||{};
        const direct=!!field&&(ownsField(cfg,field)||[w.field,w.sourceField,w.targetField].includes(field));
        if(field&&['alias','hidden'].includes(kind)){
          const band=other.type==='ui-interval'&&cfg.targetTableId===c.id&&cfg.direction?.fields?.amount===field;
          const picker=cfg.controls?.some(ctrl=>ctrl.fieldPicker&&controlsTable(ctrl,c.id));
          if(kind==='hidden'&&(band||picker)){note('hiddenInput',other);unknown.add('请复核隐藏列与筛选绑定');}
          if(kind==='alias'){
            if(band)note('interval',other);
            if(picker)note('picker',other);
            if(direct&&['chart-deck','kpi-group'].includes(other.type))note('reference',other);
          }
        }
        neighbors.add(other.id);
        if(direct)related.add(other.id);
        if(other.type==='custom-code'||cfg.controls?.some(x=>x.customJs))unknown.add('自定义代码需核对');
      }
      if(c.target)attached(blocks.get(c.target));
      let wireCount=0;
      for(const w of wires){
        if(w.fromBlockId!==c.id&&w.toBlockId!==c.id)continue;
        wireCount++;attached(blocks.get(w.fromBlockId===c.id?w.toBlockId:w.fromBlockId),w);
      }
      for(const x of blocks.values()){
        const f=x.config;
        if(f?.targetTableId===c.id||f?.searchSource===c.id||config.targetTableId===x.id||
          f?.controls?.some(v=>v.targetTableId===c.id))attached(x);
      }
      for(const id of neighbors){
        const other=blocks.get(id);
        add(related.has(id)?'字段引用':'相连',id,(tag[other.type]===title(other)?'':(tag[other.type]||'积木')+' · ')+title(other),related.has(id));
      }
      if(b?.type==='custom-code'||config.controls?.some(x=>x.customJs))unknown.add('自定义代码需核对');
      if(field&&config.formulaCols?.length)unknown.add('公式引用需核对');
      if(!selection.length){
        for(const view of pool.values()){
          if(c.scope==='project'){
            add('页面',view.id,view.name+(view.colorSet?' · 已有页面配色':' · 跟随上级'));
            continue;
          }
          if(!b&&view.id===pid&&['display','layout'].includes(kind)){
            for(const x of view.blocks)add('本页',x.id,title(x)+(x.colorSet||x.paint?' · 保留局部颜色':''));
          }
          for(const x of view.blocks){
            const cfg=x.config||{};
            if(view.id!==pid&&sources.has(cfg.dataSourceId))add('共用数据',view.id+x.id,view.name+' › '+title(x));
            if(cfg.styleMaster?.id===c.id&&cfg.styleMaster.page===pid)add('样式引用',view.id+x.id,view.name+' › '+title(x));
            for(const ctrl of cfg.controls||[]){
              if(ctrl.action==='page:'+pid&&ctrl.jumpTable===c.id)
                add('跨页',view.id+x.id,view.name+' › '+(ctrl.label||title(x)),!!field&&ctrl.targetField===field);
              if(view.id===pid&&ctrl.action?.startsWith('page:')&&(x.id===c.id||ctrl.targetTableId===c.id))
                add('跳转',ctrl.id,(ctrl.label||title(x))+' › '+(pool.get(ctrl.action.slice(5))?.name||'目标页待查'));
            }
          }
        }
        for(const ref of links){
          if(ref.flow&&ref.step&&sources.has(ref.key)){
            add('流程',ref.flow+'.'+ref.step,ref.name+' › 第 '+ref.step+' 步'+(ref.write?' · 写入':' · 读取'),
              !!field&&ref.column===field);
          }else if(ref.page===pid&&ref.block===c.id&&ref.kind!=='表格'&&ref.kind!=='跨页'){
            add(ref.kind,ref.key,(ref.control||title(b))+' › '+(ref.label||ref.key));
          }
        }
      }
      if(!['remove','binding'].includes(kind)&&[...references.values()].some(r=>r.type==='流程'))note('source');
      result.push({operation:i,kind,root,field:!!field,wireCount,related:neighbors.size,effects:[...effects.values()],
        references:[...references.values()],unknown:[...unknown]});
    }
    return result;
  }

  function showChangeScope(host,groups,changes,selected,manual=false){
    if(manual||host.cdGroups!==changes)host.cdInspection=null;
    host.cdGroups=changes;
    const marker=host.cdScope=Symbol();
    const wasOpen=manual||host.querySelector('details')?.open;
    host.replaceChildren();host.hidden=!groups.length||!selected.length;
    if(host.hidden)return;
    const root=document.createElement('details'),caption=document.createElement('summary'),lines=document.createElement('div');
    const overview=document.createElement('div');overview.className='cd-impact-summary';host.append(overview);
    root.className='cd-change-scope';root.open=!!wasOpen;root.append(caption,lines);host.append(root);
    const pages=Object.values(publishedPages).filter(p=>p&&pageVersions.has(p.id));
    const draw=(links,notice='')=>{
      const paths=affectedParts(groups,changes,selected,{links,pages});
      const kinds=[...new Set(paths.map(t=>impactKinds[t.kind]))];
      const fields=new Set(paths.filter(t=>t.field).map(t=>t.root));
      const n=new Set(paths.flatMap(t=>t.references.map(r=>r.type+' '+r.path))).size;
      caption.textContent=(manual?'引用范围':'影响范围')+' · '+(manual?groups[0].page.name:kinds.length===1?kinds[0]:groups.length+' 页 · '+paths.length+' 项')+
        (fields.size?' · '+fields.size+' 列':'')+' · '+n+' 处关联';
      lines.replaceChildren();overview.replaceChildren();
      const effects=paths.flatMap(row=>row.effects);
      const list=(label,keys)=>{
        const names=[...new Set(effects.filter(e=>keys.includes(e.code)).map(e=>effectNames[e.code]))];
        if(!names.length)return;
        const line=document.createElement('div'),key=document.createElement('b');
        key.textContent=label;line.append(key,names.join('、'));overview.append(line);
      };
      list('显示变化',['header','phone','interval','picker','spacing','selection','release','confirm']);
      list('筛选后',['results','ranking','totals','detail']);
      list('保留原状',['reference','source']);
      list('需要复核',['hiddenInput']);
      const seen=new Set();
      for(const row of paths){
        if(seen.has(row.root+row.kind))continue;
        seen.add(row.root+row.kind);
        const area=document.createElement('section'),heading=document.createElement('b'),hint=document.createElement('small');
        heading.textContent=row.root;
        hint.textContent=(manual?'仅查看':impactKinds[row.kind])+(row.wireCount?' · 相连 '+row.wireCount+' 条':'')+
          (row.kind==='hidden'?' · 请核对依赖该列的筛选和统计':'');
        area.append(heading,hint);
        const details=row.effects.filter(e=>e.id!==changes[row.operation].id);
        for(const effect of details){
          const extra=document.createElement('small');
          extra.textContent=effect.target+' · '+effectNames[effect.code];area.append(extra);
        }
        if(row.references.length){
          const list=document.createElement('div');list.className='cd-scope-paths';
          const trace=document.createElement('small');trace.hidden=true;trace.setAttribute('role','status');
          const more=row.references.length>8?document.createElement('details'):null;
          if(more){const s=document.createElement('summary');s.textContent='再看 '+(row.references.length-8)+' 处关联';more.append(s);}
          row.references.forEach((r,j)=>{
            const path=document.createElement('button');path.type='button';
            path.textContent=r.type+' › '+r.path;
            path.dataset.direct=String(r.exact);
            path.setAttribute('aria-pressed','false');
            path.onclick=()=>{
              const on=path.getAttribute('aria-pressed')==='true';
              for(const item of lines.querySelectorAll('button'))item.setAttribute('aria-pressed','false');
              for(const sibling of lines.querySelectorAll('[role=status]'))sibling.hidden=true;
              if(!on){
                path.setAttribute('aria-pressed','true');
                const why=r.exact?'字段直接被引用':r.type==='流程'?'读写同一数据源，未确认列级依赖':
                  r.type==='共用数据'?'共用数据源，页面配置独立':r.type==='相连'?'存在积木连线，未确认列级依赖':
                  r.type==='页面'||r.type==='本页'?'沿用上级设置，局部覆盖优先':'有关联配置';
                trace.textContent=row.root+' → '+r.path+'。'+why+'。';
                trace.hidden=false;
              }
            };
            (j<8?list:more).append(path);
          });
          if(more)list.append(more);
          area.append(list,trace);
        }
        if(row.unknown.length){
          const note=document.createElement('small');note.textContent=row.unknown.join(' · ');note.dataset.warn='';area.append(note);
        }
        lines.append(area);
      }
      const note=document.createElement('small');
      note.textContent='关联项供核对，未列为修改项的页面和流程不会被改写。代码内部引用需人工核对。'+notice;
      lines.append(note);
    };
    draw([],'正在核对流程…');
    const latest=()=>host.isConnected&&host.cdScope===marker;
    // Reuse one locally authorized inspection per open review. No graph, source names or payloads go to the model.
    host.cdInspection??=backendRequest('inspect').then(r=>r.links).catch(()=>null);
    host.cdInspection.then(links=>{if(latest())draw(links||[],links?'':'流程关系未能核对。');});
  }
  function inspectFocus(b,field){
    const page=activeSchema(),{body}=compositionDialog('查看关联');
    showChangeScope(body,[{id:page.id,before:page,page}],[{op:'inspect',id:b.id,part:field}],[0],true);
  }

  // Only timings and fixed phase names survive switching from chat to review.
  function developmentClock(before){
    const box=document.createElement('div'),rows=[];
    before.after(box);
    function update(phase,state='done',message=''){
      const last=rows.at(-1),now=Date.now()/1000;
      if(last&&last.end==null){
        if(now>=last.begin)last.end=now;
        last.state=state;
        if(message)last.note=message;
      }
      if(phase)rows.push({phase,begin:now,state:phase==='review'?'waiting':'running'});
      const open=!!box.firstChild?.open;
      box.replaceChildren();
      taskTimeline(box,rows,{open,title:'AI 耗时',reason:s=>s.note});
    }
    return {rows,update,remove:()=>box.remove()};
  }

  function developmentTools({read,compare,measure,siteGroups,getPage}){
    const labels={pageAccent:'同页强调色不同，请核对局部配色',titleLine:'同排标题未对齐',titleLevel:'标题与正文或同排标题层级不一致',presetState:'请核对样式库的状态示例',invalid:'无法执行',unchanged:'没有有效变化',overflow:'页面横向溢出',clipped:'内容可能裁切',
      partClip:'精修部位出现裁切',partOverlap:'卡片内部文字重叠',partAbsent:'三屏均未显示目标部位',
      phoneRows:'手机首屏完整记录减少',cellCut:'新增字段截断',rowUnchanged:'行高未发生变化',noRows:'缺少记录，行高待核对',
      contrast:'表头对比度低于 4.5∶1',noContrast:'表头对比度需人工核对',binding:'原有连线或数据绑定发生变化',overlap:'积木重叠',unsupported:'需单独验证',unavailable:'预览未就绪',deferred:'请在排版预览中单独检查'};
    function findings(view,selection){
      const issues=[];
      if(!selection?.length&&view.overflowX>2)issues.push({code:'overflow',pixels:view.overflowX});
      for(const b of view.blocks){
        if(!b.visible||selection?.length&&!selection.includes(b.id))continue;
        for(const code of ['clipped','overlap','unsupported'])if(b[code])issues.push({code,id:b.id});
      }
      return issues;
    }
    // Compare effective connections, including implicit toolbar / metric bindings.
    function impact(groups){
      const impact={added:0,removed:0,rebound:0};
      const key=l=>JSON.stringify([l.fromBlockId,l.toBlockId,l.controlId,l.peerId,l.relation,l.trigger]);
      for(const {before,page} of groups){
        const counts=new Map();
        for(const link of collectEffectiveBlockLinks(before)){
          const id=key(link);counts.set(id,(counts.get(id)||0)+1);
        }
        for(const link of collectEffectiveBlockLinks(page)){
          const id=key(link);
          if(counts.get(id))counts.set(id,counts.get(id)-1);
          else impact.added++;
        }
        for(const count of counts.values())impact.removed+=count;
        for(const table of before.blocks.filter(b=>b.type==='fin-grid'&&b.config.dataSourceId)){
          const next=page.blocks.find(b=>b.id===table.id);
          if(next?.config.dataSourceId!==table.config.dataSourceId)impact.rebound++;
        }
      }
      return impact;
    }
    function protect(groups){
      const diff=impact(groups);
      if(diff.removed||diff.rebound)throw Error('已开启连接保护，不能移除已有连线或更换数据绑定。');
    }
    function describeImpact(diff){
      return '新增连线 '+diff.added+' 条，移除 '+diff.removed+' 条，改绑或移除数据表 '+diff.rebound+' 个';
    }
    function inspectGrid(report,page,device,id,before,after,ops){
      if(!ops.length||!before||!after)return;
      const key={page,device,id},warn=code=>report.issues.push({...key,code});
      const property=k=>ops.some(c=>c.op==='set_property'&&c.property===k);
      const head=ops.some(c=>c.op==='set_color'&&c.region==='head'||
        c.property==='partStyle'&&c.part.startsWith('head_')&&(c.value?.color||c.value?.background));
      const density=property('density')||ops.some(c=>c.op==='set_density');
      const sameTable=before.view==='table'&&after.view==='table';
      const row={...key,before,after};
      report.visual.push(row);
      if(sameTable){
        if(density&&(!before.height||!after.height))warn('noRows');
        else if(density&&before.density!==after.density&&before.height===after.height)warn('rowUnchanged');
        if(after.cut.some(n=>!before.cut.includes(n)))warn('cellCut');
        if(head&&after.ratio===undefined)warn('noContrast');
        else if(head&&after.ratio<4.5)warn('contrast');
      }
      if(device==='phone'&&property('recordView')&&!property('phoneView')&&before.view==='summary'&&
          after.view==='cards'&&after.shown<before.shown)warn('phoneRows');
    }
    // Measure peers locally. No labels, row values or CSS are sent to a model.
    function pageMetrics(doc,view){
      const css=n=>doc.defaultView.getComputedStyle(n);
      const base=css(doc.querySelector('#canvasGrid')).getPropertyValue('--accent').trim().toLowerCase();
      return view.blocks.filter(r=>r.visible&&!r.unsupported).map(r=>{
        const el=doc.querySelector('#canvasGrid [data-block-id="'+CSS.escape(r.id)+'"]');
        const title=el.querySelector('[data-refine=title],.block-head-lite h3,.cu-head small,.cu-dist-head strong');
        const body=el.querySelector('tbody td[data-paint-col],.cu-dist-meta,.block-body p');
        const accent=css(el.querySelector('.fin-chart-box,.chart-bars')||el).getPropertyValue('--accent').trim().toLowerCase();
        const item={id:r.id,y:r.y,accent,base};
        if(title?.offsetHeight){
          const style=css(title);
          item.size=parseFloat(style.fontSize);
          item.top=Math.round(title.getBoundingClientRect().top-el.getBoundingClientRect().top);
          if(body?.offsetHeight)item.inverted=item.size+1<parseFloat(css(body).fontSize)&&
            Number(style.fontWeight)<=Number(css(body).fontWeight);
        }
        return item;
      });
    }
    function pageFindings(metrics,ops){
      const issues=[],colors=ops.filter(c=>c.op==='set_palette'&&c.scheme!=='inherit');
      const ids=new Set(colors.map(c=>c.id));
      const coordinated=ids.size>1||ops.filter(c=>c.property==='patternStyle').length>1;
      const first=metrics.find(m=>ids.has(m.id)&&m.accent);
      const global=colors.some(c=>c.scope==='page'||c.scope==='project');
      const accent=global||!first?metrics[0]?.base:first.accent;
      for(const m of metrics){
        if((global||coordinated)&&accent&&m.accent&&m.accent!==accent)issues.push({id:m.id,code:'pageAccent'});
        if(!m.size)continue;
        const peer=metrics.find(r=>r!==m&&r.size&&Math.abs(r.y-m.y)<=2);
        if(m.inverted||peer&&Math.abs(m.size-peer.size)>2)issues.push({id:m.id,code:'titleLevel'});
        if(peer&&Math.abs(m.top-peer.top)>6)issues.push({id:m.id,code:'titleLine'});
      }
      return issues;
    }
    function pageRepairs(report,canvas,changes,intent){
      const fixes=[],drop=new Set();
      if(!/整页|全页|整个页面|全局|统一|whole page/i.test(intent)||canvas.selection?.length||
         /只改|只调|仅改|仅调整|不动|不改|不变|保留.*(?:色|字号|位置)|不同色|分色|only|except/i.test(intent))return {fixes,drop};
      for(const r of report.issues){
        if(!['pageAccent','titleLine','titleLevel'].includes(r.code))continue;
        const b=getPage(r.page)?.blocks.find(x=>x.id===r.id);
        if(!b||b.config.designLock==='on')continue;
        const ops=changes.filter(c=>(c.page||canvas.page)===r.page);
        if(r.code!=='pageAccent'){
          // Withdraw just the proposed title override, never reset a saved style.
          for(const c of ops)if(c.id===r.id&&c.property==='partStyle'&&c.part==='title'&&
            !/标题.*(?:\d|偏移|增大|缩小)|字号.*\d|font.*\d/i.test(intent))drop.add(c);
          continue;
        }
        if(!/整页|全页|整个页面|全局|whole page/i.test(intent))continue;
        const schemes=new Set(ops.filter(c=>c.op==='set_palette').map(c=>c.scheme));
        if(schemes.size!==1||schemes.has('inherit')||b.colorSet||b.chartPalette||b.paint&&Object.keys(b.paint).length||
           ops.some(c=>c.id===b.id&&['set_color','set_palette'].includes(c.op))||
           fixes.some(c=>c.id===r.id&&(c.page||canvas.page)===r.page))continue;
        fixes.push({op:'set_palette',id:r.id,scheme:[...schemes][0],scope:'block',...(r.page===canvas.page?{}:{page:r.page})});
      }
      return {fixes,drop};
    }
    function visualStatus(report){
      const notes=[];
      if(report.refined?.length){
        const shown=report.refined.filter(r=>r.visible).length;
        notes.push('局部可见 '+shown+' / '+report.refined.length+' 处');
      }
      for(const {before:a,after:b,device} of report.visual||[]){
        const name=reviewDevices[device][2];
        if(device==='phone'&&b.view!=='table'&&(a.shown||b.shown))notes.push(name+'首屏 '+a.shown+' → '+b.shown+' 条');
        else if(device==='desktop'&&b.view==='table'){
          if(b.height&&a.height!==b.height)notes.push(name+'行高 '+a.height+' → '+b.height+' px');
          if(b.ratio!=null&&a.ratio!==b.ratio)notes.push('表头对比度 '+b.ratio+'∶1');
        }
      }
      return [...new Set(notes)].slice(0,4).join(' · ');
    }
    // One local pass, no model retry. Never replace an explicit phone layout, text colour or locked target.
    function repairs(report,canvas,changes,intent){
      const fixes=[];
      for(const r of report.issues){
        if(!['phoneRows','contrast'].includes(r.code))continue;
        const page=getPage(r.page),b=page?.blocks.find(b=>b.id===r.id),layout=page?.deviceLayouts?.phone;
        if(!b||b.config.designLock==='on'||b.type!=='fin-grid')continue;
        const ops=changes.filter(c=>(c.page||canvas.page)===r.page&&c.id===r.id);
        const target={id:r.id,...(ops[0]?.page?{page:r.page}:{})};
        if(r.code==='contrast'&&ops.some(c=>c.property==='partStyle'&&c.part.startsWith('head_')))continue;
        if(r.code==='phoneRows'){
          const explicitMobile=/手机|移动端|小屏|全端|所有设备|mobile|phone|all devices/i.test(intent)&&
            !/(?:手机|移动端|小屏).{0,8}(?:不变|不改|保持|保留|原样|摘要)|(?:不改|不动|保留|保持).{0,6}(?:手机|移动端|小屏)/.test(intent);
          if(explicitMobile||layout?.mode==='keep'||layout?.items?.some(i=>i.key==='b:'+r.id&&i.view)||
             b.config.phoneView&&b.config.phoneView!=='auto')continue;
          fixes.push({...target,op:'set_property',part:'self',property:'phoneView',value:'summary'});
        }else{
          if(!ops.some(c=>c.op==='set_color'&&c.region==='head'&&c.channel==='bg')||
             ops.some(c=>c.op==='set_color'&&c.region==='head'&&c.channel==='text')||b.paint?.head?.text||
             /只改|仅改|仅调整|文字颜色|字色|不改文字|only|foreground|text colou?r/i.test(intent))continue;
          const color=report.visual.find(x=>x.page===r.page&&x.device===r.device&&x.id===r.id)?.after.ink;
          if(color&&!fixes.some(c=>c.id===r.id&&c.page===target.page&&c.op==='set_color'))
            fixes.push({...target,op:'set_color',region:'head',channel:'text',color});
        }
      }
      return fixes.length+changes.length<=20?fixes:[];
    }
    async function preflight(canvas,changes,active,update=()=>{},goals=[],visualOnly=false){
      const report={issues:[],checked:[],skipped:[],existing:0,sizes:[],visual:[]};
      if(!active())throw Error('任务已停止');
      let draft;
      try{
        if(changes[0]?.op==='plan_demo'){
          await projectRequest('agent/review',{state:canvas,changes});
          await projectRequest('flows/demonstrations',{mode:'draft',case:{steps:changes[0].steps}});
          report.checked=[...new Set(changes[0].steps.map(s=>s.page))];
          report.reason='已验证示教定义。未查询数据，未执行流程。';
          return report;
        }
        if(changes[0]?.op==='plan_site'){
          const plan=await projectRequest('agent/review',{state:canvas,changes});
          report.site=true;
          draft={groups:siteGroups(canvas,changes[0],plan),skipped:[]};
          if(!draft.groups.length&&!goals.length)return report;
        }else draft=compare({changes},changes.map((_,i)=>i));
      }
      catch(e){
        report.issues.push({code:'invalid',operation:e.operation});
        report.reason=e.message;
        return report;
      }
      return inspectDraft(canvas,changes,draft,report,active,update,goals,visualOnly);
    }
    async function inspectDraft(canvas,changes,draft,report,active,update,goals,visualOnly){
      report.skipped=[...draft.skipped];
      if(!draft.groups.length){report.issues.push({code:'unchanged'});return report;}
      report.impact=impact(draft.groups);
      if(!report.site&&changes.length){
        report.changeScope=affectedParts(draft.groups,changes,changes.map((_,i)=>i).filter(i=>!draft.skipped.has(i)),
          {origin:canvas.page,selection:canvas.selection}).map(({operation,kind,related,wireCount,unknown,effects})=>
          ({operation,kind,related,wireCount,manual:!!unknown.length,effects:[...new Set(effects.map(e=>e.code))]}));
      }
      if(report.impact.removed||report.impact.rebound)report.issues.push({code:'binding'});
      // Render only visible saved pages or locally generated destinations. Never open a browser tab, navigate or simulate a click.
      for(const [index,group] of draft.groups.entries()){
        if(!active())throw Error('任务已停止');
        const page=group.id;
        if(index>=4){report.issues.push({page,code:'deferred'});continue;}
        if(!group.site&&(!pageVersions.has(page)||!appMenu().some(m=>m.id===page&&!m.hidden))){
          report.issues.push({page,code:'unavailable'});continue;
        }
        update('检查第 '+(index+1)+' / '+Math.min(4,draft.groups.length)+' 页 · '+group.before.name);
        const host=document.createElement('div');
        host.inert=true;host.setAttribute('aria-hidden','true');
        host.style.cssText='position:fixed;top:0;left:-16000px;width:1440px;height:900px;overflow:hidden;pointer-events:none;visibility:hidden';
        const frames=[reviewFrame(group.before,'调整前',group.site),reviewFrame(group.page,'建议稿',group.site,group.projectColors)];
        for(const f of frames){f.style.cssText='width:1440px;height:900px;position:absolute;border:0';host.append(f);}
        document.body.append(host);
        let views;
        const ops=changes.filter(c=>(c.page||canvas.page)===page&&c.op==='set_property'&&c.property==='partStyle');
        const applied=changes.filter(c=>(c.page||canvas.page)===page);
        try{views=await reviewSizes(frames,doc=>{
          const view=measure(doc,true,ops);
          view.peers=pageMetrics(doc,view);
          if(report.rendered&&doc===frames[1].contentDocument)view.rendered=renderedChecks(doc,group.page,applied);
          return view;
        },active);}
        finally{host.remove();}
        if(!active())throw Error('任务已停止');
        if(!views){report.issues.push({page,code:'unavailable'});continue;}
        report.checked.push(page);
        if(studioKit?.checkSamples){
          const subset=group.page.blocks.filter(b=>!canvas.selection?.length||canvas.selection.includes(b.id));
          const samples=studioKit.checkSamples(subset);
          if(samples.count)(report.samples??=[]).push({page,...samples});
          if(samples.failed)report.issues.push({page,code:'presetState'});
        }
        for(const [device,[before,after]] of Object.entries(views)){
          for(const result of after.rendered||[])report.rendered.push({...result,device,page});
          for(const op of ops){
            const read=v=>v.blocks.find(b=>b.id===op.id)?.refined?.[op.part];
            const prev=read(before),next=read(after);
            const ref={page,id:op.id,operation:changes.indexOf(op),device};
            (report.refined??=[]).push({...ref,visible:!!next?.visible,size:next?.size,oldSize:prev?.size});
            if(next?.overlap&&!prev?.overlap)report.issues.push({...ref,code:'partOverlap'});
            if(next?.clipped&&!prev?.clipped||prev?.visible&&!next?.visible)report.issues.push({...ref,code:'partClip'});
          }
          const existing=findings(before,canvas.selection);
          const prior=pageFindings(before.peers,applied);
          if(after.peers.length>1)report.pageChecked=true;
          for(const issue of pageFindings(after.peers,applied)){
            if(canvas.selection?.length&&!canvas.selection.includes(issue.id))continue;
            if(prior.some(i=>i.code===issue.code&&i.id===issue.id)){report.existing++;continue;}
            report.issues.push({...issue,device,page});
          }
          for(const b of after.blocks){
            if(canvas.selection?.length&&!canvas.selection.includes(b.id))continue;
            const old=before.blocks.find(x=>x.id===b.id);
            inspectGrid(report,page,device,b.id,old?.grid,b.grid,changes.filter(c=>c.id===b.id&&(c.page||canvas.page)===page));
            if(!old||old.width!==b.width||old.height!==b.height||old.stageHeight!==b.stageHeight){
              report.sizes.push({page,device,id:b.id,width:b.width||0,height:b.height||0,stageHeight:b.stageHeight||0,
                oldWidth:old?.width||0,oldHeight:old?.height||0,oldStageHeight:old?.stageHeight||0});
            }
          }
          for(const issue of findings(after,canvas.selection)){
            if(issue.code!=='unsupported'&&existing.some(prev=>prev.id===issue.id&&prev.code===issue.code&&
                (prev.pixels||0)>=(issue.pixels||0))){report.existing++;continue;}
            report.issues.push({...issue,device,page});
          }
        }
      }
      for(const r of report.refined||[])if(r.device==='desktop'&&!report.refined.some(t=>t.operation===r.operation&&t.visible))
        report.issues.push({page:r.page,id:r.id,operation:r.operation,code:'partAbsent'});
      const visible=draft.groups.filter(g=>report.checked.includes(g.id));
      if(visible.length&&!visualOnly){
        update('验证搜索、筛选、统计、跳转和表格读写');
        report.business=await businessAcceptance(canvas,visible,getPage,active);
        if(goals.length){
          report.goals=goals;
          for(const k of goals){
            const cases=report.business.filter(r=>r.kind===k);
            if(!cases.length){
              const incomplete=visible.length!==draft.groups.length;
              const repair=!incomplete&&!canvas.appearanceOnly&&!canvas.selection?.length&&(!report.site||canvas.structure?.data)&&
                (report.site?['search','filter','rank','jump']:['search','metric','write']).includes(k);
              report.issues.push({code:repair?'need_'+k:'missing',kind:k});
            }
          }
        }
      }
      return report;
    }
    // Only booleans and fixed check IDs leave the frame. Never include cell text in an Agent receipt.
    function renderedChecks(doc,page,ops){
      const checks=[],find=id=>doc.querySelector('#canvasGrid [data-block-id="'+CSS.escape(id)+'"]');
      const check=(id,code,ok)=>checks.push({id,code,status:ok==null?'skip':ok?'pass':'fail'});
      for(const op of ops){
        if(op.op==='set_palette'&&op.scope==='page'&&page.colorSet){
          const accent=doc.defaultView.getComputedStyle(doc.querySelector('#canvasGrid')).getPropertyValue('--accent').trim();
          check(op.id,'pagePalette',accent.toLowerCase()===page.colorSet.colors.accentColor.toLowerCase());
        }
        const block=page.blocks.find(b=>b.id===op.id),root=find(op.id);
        if(!block||block.visible===false||!root?.offsetWidth||root.hasAttribute('data-unsupported'))continue;
        if(op.property==='patternMotion'){
          const attached=root.dataset.spMotion===op.value||op.value==='focus-rail'&&root.hasAttribute('data-cd-feedback');
          check(op.id,'patternMotion',op.value==='inherit'?!root.dataset.spMotion:attached);
        }
        if(['patternStyle','patternAction'].includes(op.property)){
          const key=op.property==='patternStyle'?'spStyle':'spAction';
          check(op.id,op.property,(root.dataset[key]||'inherit')===op.value);
        }
        if(op.op==='set_palette'&&op.scope==='block'&&block.colorSet){
          const accent=doc.defaultView.getComputedStyle(root).getPropertyValue('--accent').trim().toLowerCase();
          check(op.id,'palette',accent===block.colorSet.colors.accentColor.toLowerCase());
        }
        if((op.op==='set_density'||op.property==='density')&&block.type==='fin-grid'){
          const table=root.querySelector('.fg-table');
          check(op.id,'density',table?table.dataset.density===(block.config.density||'standard'):null);
        }
        if(op.op==='set_motion'&&op.part==='self'&&block.style?.feedback?.hover){
          const available=doc.defaultView.frameElement.cdDisplay?.motion?.attach;
          check(op.id,'motion',available?root.hasAttribute('data-cd-feedback'):null);
        }
        if(op.property==='fieldLabel'&&op.value){
          const table=root.querySelector('.fg-table');
          const index=[...root.querySelectorAll('col')].findIndex(c=>c.dataset.key===op.part);
          const label=table?.tHead?.rows[table.tHead.rows.length-1]?.cells[index]?.querySelector('[data-sort-label]')?.textContent;
          if(doc.querySelector('#appShell').dataset.screen==='phone'){
            const cell=table?.querySelector('tbody tr[data-row-id]')?.cells[index];
            check(op.id,'phoneLabel',cell?cell.dataset.label===op.value:null);
          }else check(op.id,'header',label==null?null:label===op.value);
          for(const b of page.blocks){
            if(b.type!=='ui-interval'||b.config.targetTableId!==op.id||b.config.direction?.fields?.amount!==op.part)continue;
            const caption=find(b.id)?.querySelector('.cu-dist-meta span');
            if(b.visible!==false)check(b.id,'intervalLabel',caption?caption.textContent.startsWith(op.value+' · '):null);
          }
        }
        if(op.property==='rangeView'&&op.value!=='plain'){
          const shape=root.querySelector('.cu-dist-fill');
          check(op.id,'rangeShape',shape?!!shape.querySelector(op.value==='line'?'polyline':'rect'):null);
        }
        if(op.property==='rangeApply'){
          const band=root.querySelector('.cu-dist');
          check(op.id,'rangeApply',band?band.dataset.apply===op.value:null);
        }
      }
      return checks;
    }

    // Re-read the exact acknowledged revision; do not replay the patch onto the now edited page.
    async function verifySaved(job,active,progress){
      const {canvas,changes,groups,application}=job;
      const stable=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?
        Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
      const readSaved=async()=>{
        const {pages,versions}=await projectRequest('pages');
        if(!active()||groups.some(g=>versions[g.id]!==g.version))return;
        if(application){
          const config=await studioRequest(location.pathname+'/application');
          if(config.revision!==application.revision)return;
          if(stable(config.colorSet||null)!==stable(application.colorSet||null)||config.home!==application.home||
            stable(config.menu)!==stable(application.menu))throw Error('项目设置与审核内容不一致');
        }
        for(const g of groups){
          if(!pages[g.id]||stable(g.page)!==stable(pages[g.id]))throw Error('回读页面与审核内容不一致');
        }
        return pages;
      };
      const pages=await readSaved();
      if(!pages)return;
      progress('核对三种屏幕');
      const draft={groups:groups.map(g=>({...g,page:pages[g.id]})),skipped:new Set()};
      const report=await inspectDraft(canvas,changes,draft,{issues:[],checked:[],skipped:[],existing:0,sizes:[],visual:[],rendered:[]},
        active,progress,[],false);
      if(active()&&await readSaved())return report;
    }

    function summary(result){
      if(result.site&&!result.issues.length&&!result.checked.length)return '菜单与首页已通过结构校验，本次没有新增页面。';
      const count=result.checked.length;
      const flags=[];
      if(result.corrections?.length)flags.push('本机已复检 · '+result.corrections.join('、'));
      if(result.site)flags.push('整站结构');
      if(result.pageChecked)flags.push('整页一致性检查');
      if(count)flags.push(count+' 页 × 3 种屏幕');
      if(result.skipped.length)flags.push('跳过 '+result.skipped.length+' 项重复设置');
      if(result.existing)flags.push('保留 '+result.existing+' 项原有提示');
      flags.push(result.issues.length?result.issues.length+' 项需核对':'未发现新增排版问题');
      if(result.business?.length)flags.push('业务验收 '+businessSummary(result.business));
      return flags.join('　·　');
    }
    function describe(host,report){
      const heading=document.createElement('b');heading.textContent=summary({...report,business:null});host.append(heading);
      const status=visualStatus(report);
      if(status){const p=document.createElement('p');p.textContent=status;host.append(p);}
      if(report.goals?.length){
        const unmet=report.goals.filter(k=>!report.business.some(r=>r.kind===k&&r.status==='pass'));
        const p=document.createElement('p');
        p.textContent='必验项满足 '+(report.goals.length-unmet.length)+' / '+report.goals.length+
          (unmet.length?'　未满足 '+unmet.map(k=>businessKinds[k]).join('、'):'');
        host.append(p);
      }
      if(report.samples?.length){
        const line=document.createElement('p');
        const total=report.samples.reduce((v,r)=>v+r.count,0),bad=report.samples.reduce((v,r)=>v+r.failed,0);
        line.textContent='预设样例 · '+(total-bad)+' / '+total+' 项通过 · 正常、加载、空白、无匹配、失败';
        host.append(line);
      }
      if(report.business?.length)describeBusiness(host,report.business);
      if(report.impact){
        const p=document.createElement('p');p.textContent=describeImpact(report.impact);host.append(p);
      }
      for(const r of report.issues.slice(0,16)){
        const p=document.createElement('p');
        p.textContent=[r.page,reviewDevices[r.device]?.[2],r.id,Number.isInteger(r.operation)?'第 '+(r.operation+1)+' 项':'',
          r.kind?'变更页未检出'+businessKinds[r.kind]:labels[r.code],r.pixels?r.pixels+' px':''].filter(Boolean).join(' · ');
        host.append(p);
      }
      if(report.sizes?.length){
        const details=document.createElement('details'),title=document.createElement('summary');
        title.textContent='尺寸变化 · '+report.sizes.length+' 项';details.append(title);
        for(const row of report.sizes.slice(0,40)){
          const p=document.createElement('p');
          p.textContent=reviewDevices[row.device][2]+' · '+row.page+' / '+row.id+'　'+row.oldWidth+' × '+row.oldHeight+' → '+row.width+' × '+row.height+' px'+
            (row.stageHeight!==row.oldStageHeight?'　数据区 '+row.oldStageHeight+' → '+row.stageHeight+' px':'');
          details.append(p);
        }
        host.append(details);
      }
      if(report.reason){const why=document.createElement('p');why.textContent=report.reason;host.append(why);}
    }
    function repairable(result,protectedLinks=true){
      return result.issues.filter(r=>r.code.startsWith('need_')||['invalid','overflow','clipped','overlap'].includes(r.code)||protectedLinks&&r.code==='binding').slice(0,24);
    }
    function resultCard(dev){
      const box=document.createElement('section');
      box.className='cd-node cd-task-result';
      const summaryLine=document.createElement('small');
      summaryLine.textContent=dev.destination+(dev.calls?'　·　'+dev.calls+' 次调用':'')+'　·　仅预演，尚未写入';
      box.append(summaryLine);
      describe(box,dev.report);
      if(!dev.log?.length)return box;
      const history=document.createElement('details'),title=document.createElement('summary');
      title.textContent='查看开发过程';history.append(title);
      for(const entry of dev.log){
        const line=document.createElement('p');line.textContent=entry;history.append(line);
      }
      box.append(history);
      return box;
    }

    // Confirm an immutable sending scope before the first request. Model I/O never applies a proposal.
    // Chat and the detailed developer tools must validate and preview the same candidate.
    async function evaluate(task,canvas,here,record,stage,intent='',clock){
      const ensure=()=>{if(!here())throw Error('画布或授权已变化，已停止本次开发。');};
      let candidate=null,issues=[],calls=0,answer=null;
      try{
        record('已确认范围 · '+task.pages.length+' 页，最多 '+task.limit+' 次调用');
        for(let round=1;round<=task.limit;round++){
          ensure();stage(1);calls=round;
          clock?.update(round===1?'generate':'correct');
          record(round===1?'正在生成提案…':'正在根据检查结果修正…');
          let plan=await projectRequest('agent/task-step',{task:task.task,confirmed:true,revision:canvas.revision,round,issues});
          ensure();
          if(plan.problem){
            clock?.update(null,'failed',plan.problem);
            record('第 '+round+' 次校验未通过 · '+plan.problem);
            if(round<task.limit)continue;
            break;
          }
          if(!plan.changes.length){answer=plan;record(plan.answer||'没有可执行的修改。');break;}
          clock?.update('check');
          stage(2);record('结构校验通过 · '+plan.changes.length+' 项操作');
          let report=await preflight(canvas,plan.changes,here,record,task.goals);
          ensure();
          const {fixes,drop}=pageRepairs(report,canvas,plan.changes,intent);
          fixes.push(...repairs(report,canvas,plan.changes,intent));
          const adjusted=plan.changes.filter(c=>!drop.has(c)).concat(fixes);
          if((fixes.length||drop.size)&&adjusted.length&&adjusted.length<=20&&!report.issues.some(r=>['invalid','binding','unavailable','deferred'].includes(r.code))){
            clock?.update('repair');
            record('优先调用本机工具纠偏，重新检查三种屏幕…');
            try{
              const changes=adjusted;
              await projectRequest('agent/review',{state:canvas,changes});
              ensure();
              const next=await preflight(canvas,changes,here,record,task.goals);
              ensure();
              if(next.checked.length===report.checked.length&&next.skipped.length===report.skipped.length&&
                 next.issues.length<report.issues.length&&!next.issues.some(r=>fixes.some(c=>c.id===r.id&&
                   (c.page||canvas.page)===r.page&&r.code===(c.op==='set_color'?'contrast':'phoneRows')))&&
                 next.issues.every(r=>report.issues.some(p=>
                   p.code===r.code&&p.id===r.id&&p.page===r.page&&p.device===r.device&&(p.pixels||0)>=(r.pixels||0)))&&
                 preservesBusiness(report.business,next.business)){
                next.corrections=[...fixes,...drop].map(c=>{
                  if(drop.has(c))return '保留原有标题排版';
                  if(c.op==='set_palette')return '统一积木强调色';
                  const match=r=>r.page===(c.page||canvas.page)&&r.id===c.id;
                  const color=c.op==='set_color',label=color?'提高表头文字对比度':'手机保留摘要卡';
                  const issue=report.issues.find(r=>match(r)&&r.code===(color?'contrast':'phoneRows'));
                  const read=run=>run.visual.find(r=>match(r)&&r.device===issue?.device)?.after;
                  const a=read(report),b=read(next);
                  if(!a||!b)return label;
                  return label+'（初稿 '+(color?a.ratio+' → '+b.ratio:a.shown+' → '+b.shown+' 条')+'）';
                });
                next.corrections=[...new Set(next.corrections)];
                report=next;
                plan={...plan,changes,answer:[plan.answer,'本机纠偏建议 · '+next.corrections.join('、')].filter(Boolean).join(' ')};
                record('本机复检通过 · '+next.corrections.join('、'));
              }else record('复检未改善，保留原建议。');
            }catch(e){ensure();record('未采用纠偏建议 · '+e.message);}
          }
          record(summary(report));
          if(report.reason)record(report.reason);
          issues=repairable(report,task.protect);
          clock?.update(null,issues.length?'failed':'done',issues.length?summary(report):'');
          if(task.protect&&issues.some(r=>r.code==='binding')){
            record('已拦截 · '+describeImpact(report.impact)+'。如需更改原有绑定，请先关闭连接保护。');
            continue;
          }
          if(!report.issues.some(r=>r.code==='invalid'||r.code==='unchanged')){
            if(!candidate||(issues.length<repairable(candidate.report,task.protect).length&&
                  candidate.report.checked.every(id=>report.checked.includes(id))&&
                  issues.every(i=>!i.code.startsWith('need_')||candidate.report.issues.some(c=>c.code===i.code))&&
                  candidate.report.issues.filter(i=>i.code.startsWith('need_')&&!issues.some(r=>r.code===i.code))
                    .every(i=>report.business?.some(r=>r.kind===i.kind&&r.status==='pass'))&&
                  preservesBusiness(candidate.report.business,report.business)&&
                  report.issues.length<candidate.report.issues.length)){
              candidate={plan,report};
            }
          }
          if(!issues.length)break;
        }
      }catch(error){
        clock?.update(null,'failed',error.message);
        if(here())record(error.message);
      }
      clock?.update(candidate?'review':null,answer||candidate?'done':'failed');
      return {candidate,calls,answer};
    }

    function open({canvas,provider,prompt,previous,inputs={},valid,back,finish}){
      panel('AI 开发','先在临时画布试做。核对结果后，由你选择要应用的修改。',
        `<div id="devTask">
          <ol id="devSteps"><li>确认范围</li><li>生成方案</li><li>预演检查</li><li>人工审核</li></ol>
          <section class="cd-node" id="devInput">
            <label>${previous?'补充要求':'本次需求'}<textarea id="devPrompt" maxlength="4000" class="cd-memo" rows="3"
              placeholder="例如，将台账改为紧凑显示，在上方添加一个搜索框。"></textarea></label>
            <div id="devOptions">
              <label class="ws-option"><input id="devRepair" type="checkbox" ${provider==='cli'?'checked':''}>允许自动修正一次</label>
              <label class="ws-option"><input id="devProtect" type="checkbox" checked>保留原有连线和数据绑定</label>
              <label class="ws-option"><input id="devDelete" type="checkbox" ${canvas.selection?.length||canvas.appearanceOnly||canvas.structure?'disabled':''}>允许建议删除整块</label>
            </div>
            <details id="devGoals"><summary>业务必验项 · 可选</summary>
              <small>默认检查已有功能。勾选后，受检变更页合计每类至少要有一项通过。表格读写仅验证数据层。</small>
              <div class="ws-line">${Object.keys(businessKinds).filter(k=>k!=='action').map(k=>`<label class="ws-option"><input type="checkbox" value="${k}" ${previous?.dev?.goals?.includes(k)?'checked':''}>${businessKinds[k]}</label>`).join('')}</div>
            </details>
            <small>授权修正后可补齐缺项，修复无效操作、连接保护冲突或新增排版问题。仅附检查项与上轮有效操作。已有业务失败由你复核，修改不会自动应用。</small>
          </section>
          <section class="cd-node" id="devScope">
            <b id="devRoute"></b><p id="devCount"></p><small id="devNotice"></small>
            <details><summary>核对将发送的文字和结构</summary><pre class="cd-code" id="devPayload"></pre></details>
          </section>
          <section class="cd-node" id="devProgress" role="status" aria-live="polite" hidden></section>
        </div>`);
      const host=$('#devTask'),progress=$('#devProgress'),input=$('#devInput');
      const q=$('#devPrompt'),repair=$('#devRepair'),keep=$('#devProtect'),remove=$('#devDelete'),steps=[...host.querySelectorAll('li')];
      const route=$('#devRoute'),count=$('#devCount'),notice=$('#devNotice'),payload=$('#devPayload');
      if(inputs.images){
        const refs=document.createElement('div');refs.className='ai-refs';refs.id='devImages';
        for(const url of inputs.images){
          const img=document.createElement('img');img.src=url;img.alt='本轮参考图';refs.append(img);
        }
        if(inputs.imageReference){
          const {mode,marks,target}=inputs.imageReference;
          const b=canvas.blocks.find(b=>b.id===target);
          refs.append((mode==='style'?'仅换样式':'按图修改')+(b?' · '+(b.title||b.type):'')+(marks.length?' · '+marks.length+' 处批注':' · 整张图'));
          keep.checked=true;keep.disabled=remove.disabled=true;
        }
        $('#devOptions').before(refs);
      }
      let packet=null,epoch=0,busy=false,timer=null,stopped=false;
      q.value=prompt;
      const versions=Object.fromEntries([canvas,...(canvas.extraPages||[])]
        .filter(p=>pageVersions.has(p.page)).map(p=>[p.page,pageVersions.get(p.page)]));
      const prior=previous?.changes.filter((_,i)=>!previous.excluded?.includes(i));
      if(prior?.some(c=>c.op==='delete_block')&&!remove.disabled)remove.checked=true;
      const here=()=>!stopped&&desk.open&&host.isConnected&&valid()&&read().revision===canvas.revision;
      const log=[];
      function stage(i){
        steps.forEach((node,n)=>{node.dataset.state=n<i?'done':n===i?'active':'';});
      }
      function record(message){
        log.push(message);progress.hidden=false;
        const line=document.createElement('p');line.textContent=message;progress.append(line);
      }
      function release(task){
        if(task)projectRequest('agent/task-cancel',{task}).catch(()=>{});
      }
      function dispose(){
        if(stopped)return;
        stopped=true;epoch++;clearTimeout(timer);
        desk.removeEventListener('close',dispose);window.removeEventListener('pagehide',dispose);
        release(packet?.task);packet=null;
        host.querySelector('#devImages')?.replaceChildren();
      }
      desk.addEventListener('close',dispose);
      window.addEventListener('pagehide',dispose);
      const exit=act(previous?'返回原提案':'返回助手',()=>{dispose();return back(q.value);},'btn');
      const launch=act('开始试做',run,'btn primary');
      launch.id='devStart';exit.id='devBack';
      $('#wsFootTools').append(exit,launch);
      function invalidate(){
        release(packet?.task);packet=null;epoch++;clearTimeout(timer);
        launch.disabled=true;route.textContent='正在准备发送范围…';count.textContent='';payload.textContent='';
        notice.textContent='尚未发送给模型。';
      }
      function prepare(){
        if(busy||stopped)return;
        stage(0);invalidate();
        const goals=Array.from(host.querySelectorAll('#devGoals input:checked'),el=>el.value);
        $('#devGoals summary').textContent='业务必验项 · '+(goals.length?goals.map(k=>businessKinds[k]).join('、'):'可选');
        if(!q.value.trim()){route.textContent='请先填写本次需求';return;}
        const current=epoch;
        timer=setTimeout(async()=>{
          try{
            const data=await projectRequest('agent/task-prepare',{provider,prompt:q.value,state:canvas,versions,...inputs,
              goals,
              repair:repair.checked,protect:keep.checked,allowDelete:remove.checked,prior});
            if(current!==epoch||!here()){release(data.task);return;}
            packet=data;
            route.textContent=data.destination+'　·　最多 '+data.limit+' 次调用';
            const blocks=data.pages.reduce((n,p)=>n+p.blocks,0);
            count.textContent=data.pages.length+' 页　·　'+blocks+' 个积木　·　首轮约 '+data.chars.toLocaleString()+' 字符';
            const scope=[canvas.shareProperties?'含文字与字段':'不含静态正文',canvas.appearanceOnly?'仅外观':'',
              canvas.shareBrief?'含项目规范':'',canvas.shareResources?'含模型与流程摘要':'',
              canvas.structure?'含菜单与首页':'',canvas.structure?.data?'含所选表定义':'',
              prior?'含上轮勾选的操作':'',data.allowDelete?'允许提案整块删除':'不允许删除整块'];
            const files=inputs.images?'每次调用会附上你选择的 '+inputs.images.length+' 张图片，返回助手可移除。':'不附截图。';
            notice.textContent=scope.filter(Boolean).join('，')+'。不附台账记录和脚本。'+files+'请检查自行填写的内容。';
            payload.textContent=data.messages.map(m=>m.content).join('\n\n');
            launch.disabled=false;
          }catch(error){
            if(current===epoch)route.textContent=error.message;
          }
        },220);
      }
      q.oninput=repair.onchange=keep.onchange=remove.onchange=$('#devGoals').onchange=prepare;
      prepare();

      async function run(){
        if(!packet||busy||!here())throw Error('画布已变化，请返回后重新开始。');
        const task=packet;
        busy=true;input.inert=true;launch.disabled=true;
        progress.replaceChildren();log.length=0;
        exit.textContent='停止任务';
        const clock=developmentClock(progress);
        const {candidate,calls}=await evaluate(task,canvas,here,record,stage,q.value,clock);
        if(stopped)return;
        if(candidate&&here()){
          stage(3);
          if(candidate.plan.round<calls)record('未得到更好的方案，保留上轮可预览的结果。');
          dispose();
          finish({...candidate.plan,dev:{timeline:clock.rows,calls,goals:task.goals,protect:task.protect,report:candidate.report,destination:task.destination,log,provider}},q.value);
          return;
        }
        record('未应用任何更改。可调整需求后重试。');
        busy=false;input.inert=false;exit.textContent=previous?'返回原提案':'返回助手';
        if(here())prepare();else{invalidate();route.textContent='页面已变化，请返回重新读取。';}
      }
    }
    return {preflight,verifySaved,visualStatus,labels,protect,impact,describeImpact,evaluate,open,resultCard};

  }
