  async function modelHistory(m){
    const model={id:m.id,revision:m.revision};
    const {history}=await backendRequest('schema/review',model);
    panel('结构历史',m.name+' · 当前 v'+m.revision+' · 恢复只变更字段定义，记录保留。','<div id="schemaList" class="cd-list"></div>');
    const list=$('#schemaList');
    if(!history.length)list.textContent='尚未变更字段结构。';
    for(const r of history){
      infoRow(list,r.name+' · v'+r.revision,r.created,act('比较',async()=>{
        const change={...model,target:r.revision},p=await backendRequest('schema/review',change);
        const note=[p.rows+' 条记录保留',p.hidden.length?'暂时隐藏 '+p.hidden.join('、'):'没有列会隐藏',
          p.added.length?'恢复 '+p.added.join('、'):'',p.renamed.length?'改名 '+p.renamed.join('、'):'',
          p.references.length?'需要核对 '+p.references.slice(0,8).join('、'):''].filter(Boolean).join('\n');
        if(p.blockers.length)throw Error('请先处理以下依赖 · '+p.blockers.join('、'));
        if(!confirm(note+'\n恢复为 v'+r.revision+' 的定义并生成新版本？'))return;
        await backendRequest('schema/rollback',{...change,confirmed:true});
        await loadProjectSource(m.id);renderCanvas();await modelPanel();
      }));
    }
    $('#wsFootTools').append(act('返回',modelPanel));
  }

  // Model relations and explicitly named read APIs share the same projected fields.
  async function contractCenter(){
    const {items}=await backendRequest('contracts');
    panel('关联视图与 API','关联视图可加入画布。接口沿用当前应用的登录、字段、数据范围和导出权限。',
      '<div class="ws-line" id="contractBar"></div><div id="contracts" class="cd-list"></div>');
    $('#contractBar').append(act('关联两张表',()=>contractDesign('view',{},items)),act('创建只读接口',()=>contractDesign('api',{},items),'btn primary small'));
    for(const item of items){
      const api=item.kind==='api',buttons=[act('调整',()=>contractDesign(item.kind,item,items))];
      if(api&&item.enabled)buttons.push(act('试读',async()=>{
        const v=await projectRequest('services/'+item.slug,{size:1});
        toast('可读取 '+v.total+' 条 · v'+v.version);
      }));
      if(!api)buttons.push(act('加入画布',async()=>{
        sourceKinds.set(item.id,'relation');await loadProjectSource(item.id);
        desk.close();addSourceTable(item);
      }));
      infoRow($('#contracts'),item.name+' · v'+item.revision,api?(item.enabled?'GET / POST ':'未启用 ')+'/api/v1/services/'+item.slug:
        (item.join==='inner'?'仅匹配':'保留主表')+' · '+item.parentKey+' → '+item.detailKey+' · '+item.columns.length+' 列',...buttons);
    }
    if(!items.length)$('#contracts').textContent='先选两张表建立关联，或直接将一张表中的指定字段开放为只读查询。';
    $('#wsFootTools').append(act('数据模型',modelPanel));
  }

  async function contractDesign(kind,item,items){
    const api=kind==='api',[{models},feeds]=await Promise.all([projectRequest('models'),datasetInfo()]);
    const sources=[...models,...feeds.map(s=>({...s,id:s.source}))];
    if(api)for(const view of items.filter(v=>v.kind==='view'))sources.push({...view,fields:view.columns.map(k=>({key:k,label:k}))});
    if(sources.length<(api?1:2))throw Error(api?'先添加数据模型或数据集。':'至少需要两个模型或映射数据集。');
    const source=(id,title,idx)=>`<label>${title}<select name="${id}">${options(sources.map(s=>[s.id,s.name]),item[id]||sources[idx].id)}</select></label>`;
    panel(api?'只读 API':'关联视图',api?'只输出勾选字段。开发环境可试读，发布时固定定义。':'唯一侧必须无重复或空键。两侧分别检查权限，原始记录不变。',
      `<div class="ws-form-grid"><label>名称<input name="title" required maxlength="60" value="${esc(item.name||'')}"></label>${api?
      `<label>接口路径尾段<input name="slug" required maxlength="40" value="${esc(item.slug||'')}" ${item.id?'readonly':''} placeholder="summary"></label>
       ${source('source','数据来源',0)}<label>单页上限<input name="limit" type="number" min="1" max="500" required value="${item.limit||50}"></label>
       <label class="ws-inline"><input type="checkbox" name="enabled" ${item.enabled?'checked':''}>启用查询</label>`:
      `<label>保留记录<select name="join">${options([['left','保留全部主表记录'],['inner','只保留匹配项']],item.join)}</select></label>
       ${source('parent','主表',0)}${source('detail','明细',1)}
       <label>主表关联键<select name="parentKey"></select></label><label>明细关联键<select name="detailKey"></select></label>
       <label>唯一侧<select name="one">${options([['parent','主表 · 一对多'],['detail','明细 · 多对一']],item.one)}</select></label>`}
      </div><div id="projection"></div><p id="contractCount" role="status"></p>`,'确认保存',async()=>{
        const value=read(),check=await backendRequest('contracts/preview',value);
        if(!confirm((api?'输出 '+check.fields.length+' 列':'当前可见 '+check.count+' 条')+'，确认保存这份定义？'))return;
        await backendRequest('contracts/save',{...value,confirmed:true});await contractCenter();
      });
    const form=deskForm.elements,cols=[];
    function fields(){
      cols.length=0;
      for(const side of api?['source']:['parent','detail']){
        const src=sources.find(s=>s.id===form.namedItem(side).value);
        if(!api)form.namedItem(side+'Key').innerHTML=options(src.fields.map(f=>[f.key,f.label]),item[side+'Key']);
        for(const f of src.fields){
          const key=(api?'':side==='parent'?'p_':'d_')+f.key;
          cols.push({key,name:src.name,field:f.label,show:item.columns?.includes(key)??!api});
        }
      }
      const root=$('#projection');root.replaceChildren();
      fieldGrid(root,'输出字段',cols,[{key:'show',title:'输出',type:'checkbox',width:60},{key:'name',title:'来源',locked:true},
        {key:'field',title:'显示名',locked:true},{key:'key',title:'输出键',locked:true}],{minimum:384,change:reset});
      reset();
    }
    function reset(){$('#contractCount').textContent='';}
    function read(){
      const v=Object.fromEntries(new FormData(deskForm));
      return {...v,kind,name:v.title,id:item.id,revision:item.revision,columns:cols.filter(c=>c.show).map(c=>c.key),
        limit:Number(v.limit),enabled:v.enabled==='on'};
    }
    for(const name of api?['source']:['parent','detail'])form.namedItem(name).onchange=fields;
    fields();
    $('#projection').parentElement.querySelector('.ws-form-grid').addEventListener('change',reset);
    $('#wsFootTools').append(act('返回',contractCenter),act('预览检查',async()=>{
      const r=await backendRequest('contracts/preview',read());
      $('#contractCount').textContent=(api?'查询接口':r.count+' 条记录')+' · '+r.fields.length+' 列';
    }));
  }
