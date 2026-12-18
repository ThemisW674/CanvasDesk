  // Only injected by the project editor. Agent changes never write through the MCP transport.
  function setupAgent(){
    if(!canDo('admin'))return;
    const launch=act('Agent 接入',show,'nav-item');
    launch.id='agentOpen';launch.title='Agent 接入';
    const helper=act('AI 助手',assistant,'nav-item');
    helper.id='assistantOpen';helper.title='AI 助手';
    $('#wsActions').append(helper,launch);
    let session=null, pending=null, undo=null, busy=false, fingerprint='', revision='';
    const stamp=()=>JSON.stringify(activeSchema());
    function state(){
      const page=activeSchema(), current=stamp();
      if(current!==fingerprint){
        fingerprint=current;
        revision=crypto.randomUUID();
      }
      return {page:curPageId,title:page.name,revision,editing:editMode,
        sources:[...sourceKinds].filter(([,kind])=>kind==='model').map(([id])=>id).concat('ds_projects'),
        blocks:page.blocks.map(b=>({id:b.id,title:b.title,type:b.type,span:b.span,
          grouped:!!findBlockGroup(page,b.id),source:b.type==='fin-grid'?b.config.dataSourceId:undefined,
          controls:b.type==='toolbar'?b.config.controls.map(c=>({id:c.id,kind:c.kind})):undefined})),
        links:collectEffectiveBlockLinks(page).map(l=>({from:l.fromBlockId,to:l.toBlockId,relation:l.relation,control:l.controlId}))};
    }
    let lastPrompt='',lastPage='',lastProvider='',asking=false;
    async function assistant(){
      if(session){
        show();
        if(!pending&&!undo)$('#agentButtons').append(act('断开并切回内置助手',async()=>{
          await stop();lastProvider='';await assistant();
        },'btn'));
        return;
      }
      const caps=await projectRequest('agent/channels',{});
      if(lastPage!==curPageId){lastPage=curPageId;lastPrompt='';}
      const source=lastProvider||(caps.cli||!caps.api?'cli':'api');
      panel('AI 助手','选择本次使用的助手。将发送你的要求、画布结构和积木接口说明（含已启用的动作名）。不附带台账明细、脚本或数据库配置。',
        `<div class="ws-form-grid">
          <label>调用方式<select id="aiChannel">${options([['cli','本机 Codex CLI'],['api','模型 API'],['workbuddy','WorkBuddy']],source)}</select></label>
          <label>当前画布<b>${esc(activeSchema().name)}</b><small>${activeSchema().blocks.length} 个积木 · ${state().links.length} 条连线</small></label>
        </div>
        <section class="cd-node" id="aiDestination"></section>
        <label>描述你想了解或调整的内容<textarea autofocus rows="4" maxlength="4000" class="cd-memo" id="aiQuestion" placeholder="给第一张表添加搜索框和命中条数卡片，保留现有布局。">${esc(lastPrompt)}</textarea></label>
        <div class="ws-line" id="aiActions"></div>
        <section class="cd-node" role="status" id="aiReply" hidden style="white-space:pre-wrap;overflow-wrap:anywhere"></section>`);
      const channel=$('#aiChannel'),q=$('#aiQuestion'),reply=$('#aiReply'),actions=$('#aiActions');
      q.oninput=()=>{lastPrompt=q.value;};
      function draw(){
        const provider=channel.value;
        lastProvider=provider;
        const target=$('#aiDestination');
        actions.replaceChildren();reply.hidden=true;
        if(provider==='workbuddy'){
          target.innerHTML='<b>让 WorkBuddy 操作画布</b><p>在下一步授权并添加自定义 MCP 连接器。可复制任务到 WorkBuddy，也可用已有的开放平台令牌转交。</p>';
          actions.append(act('接入 WorkBuddy',()=>{show();},'btn primary'));
          return;
        }
        if(provider==='cli'){
          target.innerHTML=caps.cli?'<b>本机已检测到 Codex</b><p>使用 CLI 自身的登录和额度，可能联网。调用失败不会自动切换模型。</p>':
            '<b>没有检测到 Codex CLI</b><p>请安装并登录后重启程序，或切换至模型 API。</p>';
        }else{
          target.innerHTML=caps.api?`<b>${esc(caps.model)} · ${esc(caps.protocol)}</b><p>发送至 ${esc(caps.host)}，费用和数据处理方式由该服务决定。</p>`:
            '<b>尚未配置模型</b><p>请填写接口地址、模型名称及所需的 API Key。</p>';
          actions.append(act('设置模型接口',()=>{desk.close();openAiConfigDlg();},'btn'));
        }
        if(!asking)actions.append(act('AI 编排流程',()=>planFlow(q.value,provider),'btn'));
        for(const [mode,title] of [['question','只回答'],['proposal','生成提案']]){
          const button=act(title,()=>request(mode),mode==='proposal'?'btn primary':'btn');
          button.disabled=!caps[provider]||asking;actions.append(button);
        }
      }
      async function request(mode){
        if(asking||!q.value.trim())throw Error(asking?'请等待本次调用结束。':'请先输入要求。');
        const canvas=state(),provider=channel.value;
        asking=true;channel.disabled=q.disabled=true;draw();
        $('#wsError').textContent='';reply.hidden=false;reply.textContent='正在等待回复…';
        try{
          const result=await projectRequest('agent/ask',{provider,mode,prompt:q.value,state:canvas,confirmed:true});
          if(!desk.open||!reply.isConnected)return;
          if(session||state().revision!==result.revision||canvas.page!==curPageId||role!=='admin')throw Error('画布已变化，请重新发起请求。');
          reply.textContent=result.answer||'未生成可用修改。';
          if(result.changes.length){
            session={mode:'internal',page:curPageId};
            pending={...result,id:crypto.randomUUID()};badge();show();
          }
        }catch(error){
          if(reply.isConnected){reply.hidden=false;reply.textContent=error.message;}
        }finally{
          asking=false;channel.disabled=q.disabled=false;
          actions.querySelectorAll('button').forEach(b=>b.disabled=false);
          if(!reply.isConnected&&$('#aiActions'))$('#aiChannel').onchange();
        }
      }
      channel.onchange=draw;draw();
    }

    function workbuddy(box){
      const details=document.createElement('details');
      details.open=lastProvider==='workbuddy';
      details.innerHTML=`<summary style="cursor:pointer">WorkBuddy 自定义连接器</summary>
        <p>复制上方配置，在 WorkBuddy 的「连接器 → 自定义连接器」中添加。保留已有条目，新建任务时启用此连接器。</p>
        <label>交给 WorkBuddy 的任务<textarea class="cd-memo" rows="3" maxlength="4000" placeholder="查看第一张表及其关联的控件。">${esc(lastPage===curPageId?lastPrompt:'')}</textarea></label>
        <div class="ws-line"></div>
        <details><summary style="cursor:pointer">已有开放平台授权，直接发送</summary>
          <p>通过腾讯开放平台触发 PC 助理，使用其账号权限和额度。发送任务、连接器标识和画布版本，请核对后发送。</p>
          <label>WorkBuddy Open API 访问令牌<input type="password" autocomplete="off" placeholder="仅本次使用，不保存在项目中"></label>
          <div class="ws-line"></div>
        </details><p role="status"></p>`;
      box.append(details);
      const input=details.querySelector('textarea'),token=details.querySelector('input');
      const [manual,remote]=details.querySelectorAll('.ws-line'),status=details.querySelector('[role=status]');
      desk.addEventListener('close',()=>{token.value='';},{once:true});
      async function transfer(copyOnly){
        const prompt=input.value.trim();
        if(!prompt)throw Error('请填写任务。');
        if(!copyOnly&&!token.value.trim())throw Error('请填写访问令牌，或选择「复制任务」。');
        const data={tab:session.tab,revision:state().revision,prompt,confirmed:true,copyOnly};
        if(!copyOnly){data.token=token.value.trim();token.value='';}
        const buttons=details.querySelectorAll('button');
        buttons.forEach(b=>b.disabled=true);status.textContent='正在准备…';
        try{
          const result=await projectRequest('agent/workbuddy',data);
          if(copyOnly){
            try{await navigator.clipboard.writeText(result.message);status.textContent='已复制任务，请粘贴到 WorkBuddy。';}
            catch{const out=document.createElement('textarea');out.readOnly=true;out.className='cd-memo';out.value=result.message;manual.append(out);out.select();status.textContent='请手动复制选中的任务。';}
          }else{
            status.textContent='消息已送达，回复请在 WorkBuddy 查看。画布提案仍需在此审核。';
          }
        }catch(error){status.textContent=error.message;}
        finally{buttons.forEach(b=>b.disabled=false);}
      }
      manual.append(act('复制任务',()=>transfer(true),'btn'));
      remote.append(act('发送给 WorkBuddy',()=>transfer(false),'btn primary'));
    }


    const internal=()=>session?.mode==='internal';
    function badge(){
      const text=pending?'审核提案':undo?'已应用 · 可撤销':session?(session.mode==='read'?'只读':'已连接'):'接入';
      launch.innerHTML=glyph('plug')+'<span class="side-label">Agent '+(internal()?'接入':text)+'</span>';
      helper.innerHTML=glyph('bolt')+'<span class="side-label">AI '+(internal()?text:'助手')+'</span>';
      launch.style.color=pending&&!internal()?'var(--accent)':'';
      helper.style.color=pending&&internal()?'var(--accent)':'';
    }
    function clear(){
      session=pending=undo=null;
      badge();
      if(desk.open&&$('#agentPanel'))show();
    }
    async function stop(){
      const s=session;
      if(s?.tab)await projectRequest('agent/stop',{tab:s.tab});
      if(session===s)clear();
    }
    async function decide(item,decision){
      const s=session;
      if(internal()){
        pending=null;
        if(decision!=='applied')session=null;
        badge();return;
      }
      await projectRequest('agent/decision',{id:item.id,tab:s.tab,decision,state:state()});
      if(session!==s)throw Error('授权已结束，请重新接入。');
      pending=null;badge();
    }
    async function sync(){
      if(!session||busy||document.body.inert)return;
      const s=session;
      busy=true;
      try{
        if(s.page!==curPageId||role!=='admin'||running()){await stop();return;}
        if(internal()&&pending&&pending.revision!==state().revision){
          clear();toast('画布已变化，请重新生成提案。');return;
        }
        if(undo&&(!editMode||stamp()!==undo.after)){
          const item=undo;
          undo=null;
          await decide(item,!editMode&&stamp()===item.after?'saved':'conflict');
        }
        if(!s.tab)return;
        const previous=pending;
        const reply=await projectRequest('agent/sync',{tab:s.tab,state:state()});
        if(session!==s||document.body.inert||pending!==previous)return;
        const changed=reply.pending?.id!==pending?.id;
        if(changed&&reply.pending)toast('Agent 提交了修改建议，请在左侧审核。');
        pending=reply.pending;badge();
        if(changed&&desk.open&&$('#agentPanel'))show();
      }catch(e){if(session===s){clear();toast(e.message);}}
      finally{busy=false;}
    }
    function propose(ops){
      const page=structuredClone(activeSchema()), blocks=page.blocks, notes=[];
      for(const c of ops){
        const b=blocks.find(x=>x.id===c.id), table=blocks.find(x=>x.id===c.target&&x.type==='fin-grid');
        if(c.target&&!table)throw Error('找不到目标表格 '+c.target);
        if(c.op==='rename_page'){notes.push('页面名称改为「'+c.title+'」');page.name=c.title;continue;}
        if(c.op.startsWith('add_')){
          if(b)throw Error('积木编号已存在 '+c.id);
          const item={id:c.id,title:c.title,span:12,visible:true};
          if(c.op==='add_table'){
            if(!state().sources.includes(c.source)||!Object.hasOwn(DATA_SOURCES,c.source))throw Error('请先加载目标数据源。');
            item.type='fin-grid';item.config=makeTableConfig(c.source);
          }else if(c.op==='add_search'){
            item.type='toolbar';
            item.config={controls:[{id:c.id+'_input',kind:'search',label:c.title,placeholder:c.title,zone:'row1-left',width:224}]};
          }else if(c.op==='add_count'){
            item.type='kpi-group';item.span=4;
            item.config={cards:[{id:c.id+'_count',label:c.title,metric:'count',unit:'条',tone:'accent'}]};
          }else if(c.op==='add_chart'){
            item.type='chart-deck';item.span=8;
            item.config=structuredClone(FINANCIAL_CHART_TEMPLATES[0].defaultConfig);
          }else throw Error('此积木暂不支持。');
          blocks.push(item);
          notes.push('添加「'+c.title+'」 · '+item.type+(c.source?' · '+c.source:''));
        }else if(!b)throw Error('找不到积木 '+c.id);
        else if(c.op==='rename'){
          notes.push('「'+b.title+'」改为「'+c.title+'」');b.title=c.title;
        }else if(c.op==='move'||c.op==='resize'){
          if(findBlockGroup(page,b.id))throw Error('请先在画布调整组合中的积木。');
          if(c.op==='move'){
            if(c.position>blocks.length)throw Error('移动位置超出页面范围。');
            blocks.splice(blocks.indexOf(b),1);blocks.splice(c.position-1,0,b);
            notes.push('「'+b.title+'」移至第 '+c.position+' 位');
          }else{
            notes.push('「'+b.title+'」宽度从 '+b.span+' 改为 '+c.span+' 列');b.span=c.span;
          }
        }
        if(table){
          const source=blocks.find(x=>x.id===c.id);
          const controls=source.config.controls;
          const search=source.type==='toolbar'&&controls.length===1&&controls[0].kind==='search';
          if(!search&&!['kpi-group','chart-deck'].includes(source.type))throw Error('仅可连接单搜索框、指标卡和图表。');
          if(!connectBlocks(page,c.id,table.id,search?{controlId:controls[0].id}:{}))throw Error('无法建立连接。');
          notes.push('「'+source.title+'」连接「'+table.title+'」');
        }
      }
      return {page,notes};
    }
    function layout(page){
      return '<div style="display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:5px">'+page.blocks.map(b=>
        `<div class="cd-code" style="padding:7px;grid-column:span ${Math.min(12,Math.max(1,parseInt(b.span)||12))}">${esc(b.title||b.type)}</div>`).join('')+'</div>';
    }
    function show(){
      panel(internal()?'AI 助手 · 修改提案':'Agent 接入',internal()?'应用后仅更新草稿，保存开发版前可以撤销。':'共享当前画布结构与已启用的积木接口说明，30 分钟后到期。切换页面、关闭窗口或退出项目后停止共享。',
        '<div id="agentPanel"></div><div class="ws-line" id="agentButtons"></div>');
      const box=$('#agentPanel'),buttons=$('#agentButtons');
      if(!session){
        box.innerHTML=`<section class="cd-node"><b>${esc(activeSchema().name)}</b><p>共享积木名称、编号、类型、布局、连线和可选数据源编号。台账行、代码、接口配置及凭据不在共享范围内。</p></section>
          <p>支持 WorkBuddy、Codex 等 MCP 客户端。授权后可复制配置。仅连接可信的本机客户端。只读可检查结构，允许提案还可建议调整页面。每次修改需在此审核，再手动保存开发版。</p>`;
        for(const mode of ['read','propose'])buttons.append(act(mode==='read'?'只读连接':'允许提案',async()=>{
          const result=await projectRequest('agent/start',{mode,confirmed:true,state:state()});
          session={...result,mode,page:curPageId};badge();show();
        },mode==='read'?'btn primary':'btn'));
        return;
      }
      if(pending){
        const item=pending;
        try{
          if(state().revision!==item.revision)throw Error('画布已改变，请让 Agent 重新读取。');
          const {page,notes}=propose(item.changes);
          box.innerHTML=`${item.answer?'<section class="cd-node">'+esc(item.answer)+'</section>':''}<b>待审核 · ${notes.length} 项变更</b><ol>${notes.map(n=>'<li>'+esc(n)+'</li>').join('')}</ol>
            <div class="ws-form-grid"><div><small>当前布局</small>${layout(activeSchema())}</div><div><small>建议布局</small>${layout(page)}</div></div>`;
          buttons.append(act('应用到草稿',async()=>{
            if(session?.page!==curPageId||state().revision!==item.revision||item.id!==pending?.id||role!=='admin')throw Error('画布或提案已变化。');
            const wasEditing=editMode,wasDirty=dirty,before=structuredClone(activeSchema());
            document.body.inert=true;
            try{
              await decide(item,'applied');
              if(!editMode)enterEditMode();
              draftSchema=page;markDirty();renderCanvas();
              undo={id:item.id,before,wasEditing,wasDirty,after:stamp()};
              badge();desk.close();toast('修改已应用到草稿，可在左侧撤销。');
            }finally{document.body.inert=false;}
          },'btn primary'));
        }catch(e){box.textContent=e.message;}
        buttons.append(act('拒绝提案',async()=>{
          const local=internal();
          await decide(item,'rejected');
          if(local)await assistant();else show();
        }));
      }else if(undo){
        box.innerHTML='<p>已应用到草稿，尚未保存。你可以在继续修改或保存前撤销这次提案。</p>';
        buttons.append(act('撤销此次修改',async()=>{
          if(!undo||stamp()!==undo.after||!editMode)throw Error('草稿发生了变化，无法直接撤销。');
          const item=undo;
          undo=null;
          draftSchema=item.before;dirty=item.wasDirty;
          if(!item.wasEditing)await exitEditMode(false);
          else{updateFloatChrome();renderCanvas();}
          await decide(item,'undone');desk.close();
        }));
      }else{
        const fn='canvasdesk-'+project.id.slice(0,10);
        const cfg=JSON.stringify({mcpServers:{[fn]:{type:'stdio',...session.config}}},null,2);
        const win=session.config.command.toLowerCase().endsWith('.exe');
        const quote=arg=>"'"+arg.replaceAll("'",win?"''":"'\\''")+"'";
        const command='codex mcp add '+fn+' -- '+[session.config.command,...session.config.args].map(quote).join(' ');
        box.innerHTML=`<section class="cd-node"><b>${esc(activeSchema().name)} · ${session.mode==='read'?'只读':'允许提案'}</b>
          <p>在客户端的本机 MCP 设置中添加下方启动命令和参数。若已接入，直接让 Agent 读取当前画布。</p></section>
          <label>MCP 配置<textarea class="cd-memo" rows="4" readonly>${esc(cfg)}</textarea></label>
          <div id="agentCopy" class="ws-line"></div>
          <details><summary style="cursor:pointer">使用 Codex CLI</summary><p>核对命令后在本机${win?' PowerShell ':'终端'}执行一次，重新打开 Codex 会话。仅添加此项目的工具入口，授权仍由这里控制。</p>
          <textarea class="cd-memo" readonly rows="3">${esc(command)}</textarea></details>
          <small>例如，读取当前画布，为第一张表增加一个搜索框和命中条数卡片。</small>`;
        function copy(label,index){
          return act(label,async()=>{
            const field=box.querySelectorAll('textarea')[index];
            if(index)box.querySelector('details').open=true;
            field.select();
            try{await navigator.clipboard.writeText(field.value);}catch{if(!document.execCommand('copy'))throw Error('请手动复制选中的内容。');}
            toast('已'+label);
          },index?'btn':'btn primary');
        }
        workbuddy(box);
        $('#agentCopy').append(copy(lastProvider==='workbuddy'?'复制 WorkBuddy 配置':'复制 MCP 配置',0),copy('复制 Codex 命令',1));
      }
      if(!internal())buttons.append(act('断开连接',stop));
    }
    badge();
    window.addEventListener('pagehide',()=>{
      if(session?.tab)fetch(apiUrl('/api/v1/agent/stop'),{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({tab:session.tab})}).catch(()=>{});
      session=pending=undo=null;badge();
    });
    setInterval(sync,1500);
  }
