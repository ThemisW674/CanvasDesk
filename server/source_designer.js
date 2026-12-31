  // Shared by source setup, canvas blocks and independent runtimes.
  async function sourcePicker(){
    const sources=(await projectRequest('connectors')).connectors;
    if(!sources.length)throw Error('当前项目没有已保存的接入器。');
    if(sources.length===1)return sourceDesigner(sources[0].id,true);
    panel('接口文档','选择要查看或维护的接入器。','<div id="scPick" class="cd-list"></div>');
    for(const s of sources)$('#scPick').append(act(s.name+' · v'+s.version,()=>sourceDesigner(s.id,true),'btn'));
  }
  async function sourceDesigner(adapterId='',documentsFirst=false,binding=null) {
    if(!canDo('admin'))throw Error('请由项目管理员配置数据源。');
    const editor=project.view==='edit';
    const id=adapterId||'src_'+crypto.randomUUID().slice(0,12);
    const meta=adapterId?await projectRequest('source-docs/open',{id}):null;
    const rec=editor&&meta?(await projectRequest('connectors')).connectors.find(c=>c.id===id):meta;
    if(meta&&(!rec||meta.version!==rec.version))throw Error('配置已经变化，请重新打开。');
    const caps=meta?.channels||await projectRequest('agent/channels',{});
    const example='读取 JSON 的 data.items 数组。code 是债券代码，name 是债券简称，yield 是数值型到期收益率，date 是报价日期。';
    const sample=JSON.stringify({data:{items:[
      {code:'DEMO01',name:'示例债券甲',yield:2.31,date:'2026-01-05'},
      {code:'DEMO02',name:'示例债券乙',yield:2.47,date:'2026-01-05'},
      {code:'DEMO03',name:'示例债券丙',yield:2.58,date:'2026-01-05'}
    ]}},null,2);
    const template={format:'json',path:'data.items',fields:[
      {source:'code',key:'code',label:'债券代码',type:'text'},
      {source:'name',key:'name',label:'债券简称',type:'text'},
      {source:'yield',key:'rate',label:'到期收益率',type:'number'},
      {source:'date',key:'date',label:'报价日期',type:'text'}
    ]};
    const pythonSource=meta&&!meta.mapped;
    const refs=editor&&adapterId&&!pythonSource?(await backendRequest('inspect')).links.filter(l=>l.key==='ds_conn_'+adapterId):[];
    const impact=refs.length?'将更新 '+refs.length+' 处共享引用（'+[...new Set(refs.map(r=>r.name))].slice(0,5).join('、')+'）。':'';
    let prompt=meta?.note||'', provider=caps.cli||!caps.api?'cli':'api';
    let files=meta?.files||[], revision=meta?.revision||0, changed=false, candidates=[];
    const docs=()=>({files,note:prompt});
    const send=(action,extra={})=>projectRequest('source-docs/'+action,{id,revision,version:meta?.version,confirmed:true,...extra});
    async function saveFiles(version){
      const saved=await send('save',{...docs(),version});
      revision=saved.revision;changed=false;
    }
    async function refresh(){
      await refreshDataSourceFromBackend('ds_conn_'+id);
      renderCanvas();
    }
    function start(){
      const title=rec?'接口文档 · '+meta.name:'AI 创建数据源';
      const desc=rec?'接入器 '+id+' · v'+meta.version+(meta.local?' · 本地映射生效':meta.released?' · 此处的更改仅在本应用生效':''):'用自然语言描述数据，或粘贴接口文档。核对字段后再保存。';
      let busy=false, serial=0, extracted=false;
      panel(title,desc,
        `<div class="ws-line"><b>需求与接口说明</b><div class="ws-tabs" id="scChannels"></div></div>
        <div id="scComposer">
          <textarea id="scPrompt" aria-label="数据需求" rows="3" maxlength="4000" autofocus placeholder="描述返回字段，粘贴说明网址，或直接粘贴文件">${esc(prompt)}</textarea>
          <div id="scFiles"></div>
          <div id="scAttach"><label class="ws-inline btn small">＋ 添加附件<input type="file" hidden multiple id="scFile" accept=".md,.markdown,.txt,.csv,.json,.yaml,.yml,.docx"></label>
            <span>粘贴或拖入 · TXT / MD / JSON / YAML / CSV / DOCX</span></div>
        </div>
        <small id="scInfo"></small>
        <div id="scOutgoing" hidden><div class="ws-line"><b>核对发送内容</b><span id="scLimit"></span></div>
          <textarea id="scExcerpt" class="cd-memo" rows="6" maxlength="24000" aria-label="发送给模型的摘录"></textarea>
          <small>仅发送这段文字和固定的字段映射指令。请删除账号、业务数据和认证信息。修改摘录不会更改原件。</small></div>
        <div class="ws-line" id="scActions"></div>
        ${rec?'':'<div class="ws-addon"><div class="ws-line"><b>也可以从这里开始</b><small>以下方式不会调用模型</small></div><div id="scOptions" class="ws-cards"></div></div>'}`,
        '生成字段映射',async()=>{
          if(busy)return;
          if(!prompt.trim()&&!files.length)throw Error('请先填写需求或添加文件。');
          if(files.length||prompt.includes('://')){
            if(!extracted){await inspect();return;}
          }
          const channel=provider==='cli'?'本机 Codex CLI':'模型 API · '+caps.host;
          const doc=extracted?$('#scExcerpt').value.trim():'';
          if(extracted&&!doc)throw Error('请填写经核对的文档摘录。');
          if(!caps[provider])throw Error('请先配置所选模型。');
          if(!confirm('将'+(extracted?'核对后的摘录':'输入框文字')+'发送到'+channel+' 生成字段映射。确认已脱敏？'))return;
          const stamp=serial;
          busy=true;info();
          try{
            const input=extracted?{prompt:'从以下已核对的接口说明提取返回字段。',document:doc}:{prompt};
            const out=await projectRequest(editor?'agent/source':'source-docs/suggest',{...input,provider,confirmed:true});
            if(current()&&stamp===serial)design(out.plan);
          }finally{busy=false;if(current())info();}
        });
      const field=$('#scPrompt'), fileInput=$('#scFile'), composer=$('#scComposer');
      const current=()=>desk.open&&$('#scPrompt')===field;
      function info(){
        const available=caps[provider], check=files.length||prompt.includes('://');
        const channel=available?(provider==='cli'?'本机 Codex CLI':caps.host+' · '+caps.model):provider==='cli'?'未检测到 Codex CLI':'未配置模型 API';
        $('#scInfo').textContent=channel+' · '+(check?'先在本机提取文字，链接不会自动访问。':'仅发送输入框文字，请勿填写凭据。')+
          (pythonSource?' 可试验字段映射，Python 代码保持不变。':'');
        $('#wsApply').textContent=busy?'处理中…':check&&!extracted?'核对发送内容':'生成字段映射';
        $('#wsApply').disabled=busy||(!available&&(!check||extracted));
        for(const b of $('#scChannels').children)b.setAttribute('aria-pressed',String(b.dataset.channel===provider));
      }
      function invalidate(){
        serial++;changed=true;extracted=false;candidates=[];
        $('#scOutgoing').hidden=true;$('#scExcerpt').value='';$('#wsError').textContent='';info();
      }
      if(!meta)field.placeholder=example+' 可直接粘贴文件。';
      field.oninput=()=>{prompt=field.value;invalidate();};
      $('#scExcerpt').oninput=()=>serial++;
      async function inspect(){
        const stamp=serial;
        const data=await projectRequest('source-docs/extract',docs());
        if(!current()||stamp!==serial)return;
        candidates=data.candidates;
        $('#scOutgoing').hidden=false;
        $('#scLimit').textContent=data.truncated?'已选前 24000 字，请核对范围':'可编辑 · 原件留在本机';
        $('#scExcerpt').value=data.excerpt;
        $('#scExcerpt').scrollIntoView({block:'nearest'});
        extracted=true;info();
      }
      function showFiles(){
        const box=$('#scFiles');box.replaceChildren();
        files.forEach((file,i)=>{
          const chip=document.createElement('span');chip.className='sc-file';
          const download=act(file.name,()=>{
            const bytes=Uint8Array.from(atob(file.content),c=>c.charCodeAt(0));
            const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'}));
            a.download=file.name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
          },'');
          download.title='下载原件 · '+file.name;
          const remove=act('×',()=>{files.splice(i,1);invalidate();showFiles();},'');
          remove.setAttribute('aria-label','移除 '+file.name);
          chip.append(download,remove);box.append(chip);
        });
      }
      async function attach(picked){
        if(!picked.length||busy)return;
        const next=[...files];busy=true;info();
        try{
          for(const file of picked){
            if(!file.size||file.size>2097152)throw Error('单个文件须非空且不超过 2 MB。');
            const index=next.findIndex(item=>item.name.toLowerCase()===file.name.toLowerCase());
            if(index<0&&next.length===4)throw Error('最多 4 个附件。');
            if(index>=0&&!confirm('替换同名附件「'+file.name+'」？'))continue;
            const content=await new Promise((resolve,reject)=>{
              const reader=new FileReader();
              reader.onload=()=>resolve(reader.result.split(',')[1]);
              reader.onerror=()=>reject(Error('文件读取失败。'));reader.readAsDataURL(file);
            });
            next[index<0?next.length:index]={name:file.name,content};
          }
          const data=await projectRequest('source-docs/extract',{files:next,note:prompt});
          if(!current())return;
          files=next;invalidate();candidates=data.candidates;showFiles();
        }catch(e){if(current())$('#wsError').textContent=e.message;}
        finally{busy=false;if(current())info();}
      }
      fileInput.onchange=()=>{attach([...fileInput.files]);fileInput.value='';};
      field.onpaste=e=>{
        const pasted=[...e.clipboardData.files];
        if(pasted.length){e.preventDefault();attach(pasted);}
      };
      composer.ondragover=e=>{e.preventDefault();composer.classList.add('over');};
      composer.ondragleave=()=>composer.classList.remove('over');
      composer.ondrop=e=>{e.preventDefault();composer.classList.remove('over');attach([...e.dataTransfer.files]);};
      for(const [key,label] of [['cli','本机 CLI'],['api','模型 API']]){
        const button=act(label,()=>{if(!busy){provider=key;info();}},'');
        button.dataset.channel=key;$('#scChannels').append(button);
      }
      info();showFiles();
      if(rec){
        const actions=$('#scActions');
        actions.append(act('保存接口文档',async()=>{
          if(busy||!confirm('保存当前说明及 '+files.length+' 个原件到本应用？不会修改映射或发送给模型。'))return;
          busy=true;info();
          try{
            await saveFiles(meta.version);
            if(current()){$('#wsDesc').textContent=desc+' · 文档已保存 · 第 '+revision+' 版';toast('已保存接口文档');}
          }finally{busy=false;if(current())info();}
        },'btn small'));
        if(meta.mapped)actions.append(act('查看当前映射',()=>design(meta.plan),'btn small'));
        if(revision)$('#wsDesc').textContent=desc+' · 文档修订 '+revision;
        if(meta.local)actions.append(act('恢复发布配置',async()=>{
          if(!confirm('移除本地映射及本地预览记录，恢复发布时的规则？接口文档将保留。'))return;
          await send('restore');desk.close();await refresh();toast('已恢复发布配置');
        },'btn small'));
        return;
      }
      for(const [title,subtitle,fn] of [
        ['报价示例','3 条虚构记录 · JSON',()=>design(template,true)],
        ['手动映射','粘贴 JSON 或 CSV',()=>design({format:'json',path:'',fields:[{}]})],
        ['Python 接入器','自定义接口与处理逻辑',()=>{desk.close();openPluginImportDlg('connectors');}]
      ]){
        const button=act('',()=>{prompt=$('#scPrompt').value;return fn();},'ws-choice');
        button.innerHTML=`<b>${title}</b><small>${subtitle}</small>`;
        $('#scOptions').append(button);
      }
    }
    function design(plan,demo=false,config=rec){
      let checked=null,previewRevision=0;
      const name=config?.name||(demo?'示例债券报价':'');
      const label=pythonSource?'关闭预览':binding?'保存并绑定':editor?'仅保存规则':meta?.released?'应用到本地':'关闭预览';
      panel(pythonSource?'试验字段映射':rec?'管理数据源 · v'+rec.version:'核对字段映射',pythonSource?
        '可用粘贴的响应测试字段并下载映射。请在接口文档页保存附件，原有 Python 代码保持不变。':!editor?
        (meta.released?'本地修改仅在这份应用生效，可恢复发布配置。':'此处可维护文档和预览字段。保存开发版规则请从搭建页打开同一积木。'):rec?'接入器 '+id+' · 修改规则将生成新版本。旧版本的数据仍供原发布版读取。':'请核对列名和类型。仅保存规则会建立一张有列名的空表。',
        `<div class="ws-line" id="scTop"></div>
        <div class="sc-config">
          <label>数据源名称<input id="scName" maxlength="80" value="${esc(name)}" placeholder="例如 债券报价"></label>
          <label>格式<select id="scFormat">${options([['json','JSON'],['csv','CSV']],plan.format)}</select></label>
          <label>数组路径<input id="scPath" placeholder="顶层数组留空" value="${esc(plan.path)}"></label>
        </div>
        <div class="ws-line" id="scAdd"><b>字段映射</b><small>${matchMedia('(pointer:coarse)').matches?'轻触':'双击'}单元格编辑，改动后请重新预览</small></div>
        <div id="scFields"></div>
        <details id="scRemote" ${config?.endpointUrl?'open':''}><summary>HTTP GET 接口与凭据 · 可选</summary>
          <label>接口地址<input id="scUrl" maxlength="256" placeholder="https://…" value="${esc(config?.endpointUrl||'')}"></label>
          <div class="ws-form-grid"><label>认证头<input id="scHeader" value="${esc(config?.authHeader||'Authorization')}"></label>
          <label>认证值<input id="scSecret" type="password" autocomplete="new-password" placeholder="${rec?.hasSecret?'已保存，留空沿用':'例如 Bearer 加令牌'}"></label></div>
          <label class="ws-inline"><input type="checkbox" id="scClear">清除已保存的凭据</label>
          <small>更换地址或认证头后须重新填写凭据。发布版在运行环境中单独配置。</small>
          <div class="ws-line" id="scGet"></div>
        </details>
        <div class="ws-line"><b>样例数据</b><small>UTF-8 · 上限 300 行，256 KB</small></div>
        <textarea id="scRaw" aria-label="样例数据" class="cd-memo" rows="3" spellcheck="false" placeholder="粘贴响应内容，或从上方接口读取">${demo?esc(sample):''}</textarea>
        <div id="scTest" class="ws-line"><small id="scCount">预览不会写入项目</small></div>
        <div id="scPreview"></div>
        <label class="ws-inline"><input type="checkbox" id="scImport" disabled>同时导入本次预览数据</label>`,
        label,async()=>{
          if(pythonSource||(!editor&&!meta.released)){desk.close();return;}
          if(!checked)throw Error('请先预览当前映射。');
          const name=$('#scName').value.trim(),importRows=$('#scImport').checked;
          if(!name)throw Error('请填写数据源名称。');
          if(!editor){
            if(!confirm('仅在当前发布版应用此映射及 '+checked.rows.length+' 行预览记录。'+(changed?'同时保存说明和附件。':'')+'原发布配置和原库数据保留，确认继续？'))return;
            if(changed||!revision)await saveFiles(meta.version);
            await send('apply',{plan:readPlan(),rawText:checked.rawText});
            desk.close();await refresh();toast('已应用本地映射和记录');return;
          }
          if(!confirm(impact+(binding?binding.note:'')+'保存「'+name+'」的接入规则'+(changed?'及本机接口说明和附件':'')+(importRows?'，并按当前校验及更新规则导入 '+checked.rows.length+' 条记录。':'。本次预览数据不会写入项目。')))return;
          const result=await studioRequest(apiUrl('/api/v1/connectors/'+id),{
            ...settings(),name,adapterKind:'mapped',adapterCode:JSON.stringify(readPlan()),expectedVersion:rec?.version||'',
            confirmed:true,importRows,...(importRows?{rawText:checked.rawText}:{})
          },'PUT');
          let docError='';
          if(changed){
            try{await saveFiles(result.connector.version);}
            catch(error){docError='接入规则已保存，附件保存失败。请重新打开文档。'+error.message;}
          }
          const ds='ds_conn_'+id;
          sourceKinds.set(ds,'connector');
          await refreshRegistryAndConnectors();
          const data=await refreshDataSourceFromBackend(ds);
          renderCanvas();
          if(binding){
            if($('#scFields')!==fields||!desk.open)return toast('接入器已保存，窗口已切换，未绑定');
            try{await binding.bind(ds,data);}
            catch(error){desk.close();throw Error('接入器已保存。'+error.message);}
            if(docError)alert(docError);
            return;
          }
          if($('#scFields')===fields){
            desk.close();dsDlgTab='list';openDataSourceDlg();
          }
          if(docError)return alert(docError);
          toast('已保存 '+name+' · v'+result.connector.version+(data?' · '+(data.total??data.rows.length)+' 行，可在表格中选择':'，请刷新项目'));
        });
      const fields=$('#scFields');
      const settings=()=>({id,endpointUrl:$('#scUrl').value.trim(),authHeader:$('#scHeader').value.trim()||'Authorization',
        secretToken:$('#scSecret').value,clearSecret:$('#scClear').checked});
      const readPlan=()=>({format:$('#scFormat').value,path:$('#scPath').value.trim(),fields:grid.validate()});
      const reset=()=>{
        previewRevision++;checked=null;$('#scPreview').replaceChildren();$('#scCount').textContent='请预览当前映射';
        $('#wsApply').textContent=label;
        $('#scImport').disabled=true;$('#scImport').checked=false;$('#wsError').textContent='';
      };
      const blank=()=>({source:'',key:'',label:'',type:'text'});
      const rows=plan.fields.map(f=>({...blank(),...f}));
      const grid=fieldGrid(fields,'数据源字段映射',rows,[
        {key:'source',title:'原字段',required:true,maxLength:64,placeholder:'code'},
        {key:'key',title:'字段键',required:true,maxLength:40,placeholder:'code',pattern:/^[a-zA-Z][a-zA-Z0-9_]{0,39}$/},
        {key:'label',title:'表格列名',required:true,maxLength:64,placeholder:'代码'},
        {key:'type',title:'类型',options:[['text','文本'],['number','数值']],width:88}
      ],{bar:$('#scAdd'),ordered:true,remove:()=>true,change:reset,moved:reset});
      grid.actions.prepend(act('＋ 添加字段',()=>grid.add(blank())));
      if(impact||binding)$('#scTop').textContent=impact+(binding?.note||'');
      $('#scTop').append(act(rec?'‹ 接口文档':'‹ 返回创建方式',start));
      if(pythonSource){
        $('#scTop').append(act('下载映射 JSON',()=>{
          if(!checked)throw Error('请先预览当前映射。');
          const a=document.createElement('a');
          a.href=URL.createObjectURL(new Blob([JSON.stringify(readPlan(),null,2)],{type:'application/json'}));
          a.download=id+'-mapping.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
        }));
      }
      if(!editor||pythonSource){
        $('#scName').disabled=true;
        $('#scRemote').hidden=true;
        $('#scImport').parentElement.hidden=true;
        $('#scImport').parentElement.style.display='none';
      }else if(candidates.length){
        const urls=document.createElement('select');urls.setAttribute('aria-label','文档中的候选地址');
        urls.innerHTML=options([['','从文档选择 GET 地址…'],...candidates.map(url=>[url,url])],'');
        urls.onchange=()=>{if(urls.value){$('#scUrl').value=urls.value;$('#scSecret').value='';reset();}};
        $('#scRemote').open=true;
        $('#scRemote summary').after(urls);
      }
      if(rec?.history?.length){
        const version=document.createElement('select');version.setAttribute('aria-label','历史配置');
        version.innerHTML=options([['','载入历史配置…'],...rec.history.map((v,i)=>[String(i),'v'+v.version+' · '+v.savedAt])],'');
        version.onchange=()=>{
          if(version.value==='')return;
          const old=rec.history[Number(version.value)];
          design(JSON.parse(old.adapterCode),false,old);
          $('#scTop').append('已载入 v'+old.version+'，保存时生成新版本');
        };
        $('#scTop').append(version);
      }
      $('#scPath').disabled=plan.format==='csv';
      $('#scFormat').onchange=()=>{const csv=$('#scFormat').value==='csv';$('#scPath').disabled=csv;if(csv)$('#scPath').value='';};
      const container=document.createElement('div');
      container.append(...panelBody.childNodes);panelBody.append(container);
      container.addEventListener('input',e=>{
        if(!fields.contains(e.target)&&!['scImport','scName'].includes(e.target.id))reset();
      });
      const preview=async remote=>{
        if(remote&&!confirm('仅向填写的地址发起一次 GET 请求，使用当前认证设置。是否继续？'))return;
        reset();const n=previewRevision;
        $('#scCount').textContent='正在校验…';
        try{
          const result=await projectRequest(editor?'connectors/preview':'source-docs/preview',{
            id,plan:readPlan(),...(remote?{...(editor?settings():{}),fetch:true}:{rawText:$('#scRaw').value})
          });
          if($('#scFields')!==fields||n!==previewRevision)return;
          checked=result;
          if(remote)$('#scRaw').value=result.rawText;
          const cols=readPlan().fields;
          $('#scCount').textContent='通过校验 · '+result.rows.length+' 条，预览前 5 条';
          $('#scPreview').innerHTML=`<table><thead><tr>${cols.map(c=>'<th>'+esc(c.label)+'</th>').join('')}</tr></thead>
            <tbody>${result.rows.slice(0,5).map(row=>'<tr>'+cols.map(c=>'<td>'+esc(String(row[c.key]??'—'))+'</td>').join('')+'</tr>').join('')}</tbody></table>`;
          $('#scImport').disabled=!editor||pythonSource;
          $(editor&&!pythonSource?'#scImport':'#scPreview').scrollIntoView({block:'nearest'});
        }catch(err){
          if($('#scFields')===fields&&n===previewRevision){$('#scCount').textContent='校验未通过';$('#wsError').textContent=err.message;}
        }
      };
      $('#scImport').onchange=()=>{
        $('#wsApply').textContent=binding?($('#scImport').checked?'保存、导入并绑定':'保存并绑定'):$('#scImport').checked?'保存并导入 '+checked.rows.length+' 行':'仅保存规则';
      };
      $('#scTest').prepend(act('预览数据',()=>preview(false),'btn'));
      if(!pythonSource&&(editor||meta.hasEndpoint))$(editor?'#scGet':'#scTest').append(act('从接口读取并预览',()=>preview(true),'btn'));
      if(demo)preview(false);
    }
    if(binding?.copy){
      const src=binding.copy;
      design(JSON.parse(src.adapterCode),false,{name:src.name+' · 副本',endpointUrl:src.endpointUrl,authHeader:src.authHeader});
    }else if(rec&&meta.mapped&&!documentsFirst)design(meta.plan);else start();
  }
