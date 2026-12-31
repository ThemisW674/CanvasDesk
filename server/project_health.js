  // The directory opens existing editors. A link never saves, runs, approves or retries anything.
  async function openProjectTool(target){
    if(!canDo('admin'))return;
    if(target==='intelligence')return intelligencePanel();
    if(target==='diagnose')return backendPanel('issues');
    if(target==='backend')return backendPanel('links');
    if(target==='graph-edit')return backendPanel('links','',await backendRequest('graph-layout'));
    if(target==='adminset')return adminTemplates();
    if(target==='models')return modelPanel();
    if(target==='sources')return openDataSourceDlg();
    if(target==='connectors')return openPluginImportDlg('connectors');
    if(target==='library')return openMountManager();
    if(target==='system')return systemPanel();
    if(target==='flows')return flowPanel();
    if(target==='tasks'||target==='datasets')return dataCenter(target);
    const match=target.match(/^(template|system|run|flow|preset)=([\w-]+)$/);
    if(!match)return;
    const [,type,key]=match;
    if(type==='run')return flowPanel(key);
    if(type==='template'||type==='system'){
      if(!Object.hasOwn(systemLists,key)||!sysAllowed(key))throw Error('此管理页不可用。');
      return type==='template'?openNewCanvasDlg('sys_'+key):openSystem(key);
    }
    const data=await projectRequest('flows');
    if(type==='preset'&&['timer','review'].includes(key))return flowDesign(null,data,key);
    const spec=data.flows.find(f=>f.id===key);
    if(!spec)throw Error('未找到流程，请返回项目中心刷新。');
    return flowDesign(spec,data);
  }

  function renderProjectHealth(target,data,view,link){
    const {flows,templates,history,issues,events}=data;
    const failed=history.filter(r=>['failed','interrupted'].includes(r.state));
    const count=issues.length+failed.length+(events?.length||0);
    target.closest('#dirDetail').querySelector('[data-view="issues"] span').textContent=count?' · '+count:'';
    const row=(title,desc,actions='',status='',tone='')=>`<div class="dir-line">
      <div><b>${esc(title)}</b>${desc?`<small>${esc(desc)}</small>`:''}</div>
      ${status?`<span data-tone="${tone}">${esc(status)}</span>`:''}${actions}</div>`;
    const heading=(text,actions='')=>`<h3>${esc(text)}${actions}</h3>`;
    const note=text=>`<p>${esc(text)}</p>`;
    const path=(type,key)=>type+'='+encodeURIComponent(key);
    const names={daily:'每天',weekly:'每周',event:'完成事件',interval:'按间隔',manual:'手动运行'};
    const next=n=>new Date(n*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
    const check=()=>{
      const scheduled=data.scheduled>0;
      const ready=data.scheduler&&data.registered;
      return `<div class="dir-stats"><span><b>${flows.length}</b> 个流程</span><span><b>${data.scheduled}</b> 个定时</span>
        <span><b>${data.running}</b> 个运行中</span><span><b>${data.waiting}</b> 个待复核</span></div>`+
        row('项目数据库',data.models+' 张数据表 · '+data.sources+' 个自定义数据源',link('models','数据模型')+link('sources','数据源'),'可读取','good')+
        row('数据接入器',data.adapters+' 个定义，含内置示例。未请求外部接口。',link('datasets','数据集')+link('connectors','管理接入器'),'仅查配置')+
        row('后端能力',data.services+' 个已启用动作 · '+data.codes+' 个后端代码块',link('library','组件管理'))+
        row('账号与权限',templates.length+' 张已保存管理页',link('system','系统管理'),data.team?'团队模式':'个人模式')+
        row('本机调度',scheduled?(ready?'项目已登记，调度线程在运行。':'请查看错误排查并核对计划。'):'没有启用定时计划。',link('flows','流程与待办'),
          scheduled?(ready?'已登记':'需检查'):'未启用',scheduled?(ready?'good':'warn'):'')+
        heading('项目流程',link('tasks','任务编排中心')+link('flows','流程编排'))+
        (flows.map(f=>row(f.name,f.steps+' 个步骤'+(f.nextAt?' · 下次 '+next(f.nextAt):''),
          link(path('flow',f.id),'编辑流程'),f.paused?'已暂停':names[f.kind])).join('')||note('还没有流程，可到「模板与编辑」选择起点。'))+
        heading('执行记录')+(history.length?history.slice(0,5).map(r=>row(r.name,r.created+' · '+(r.timed?'定时':r.event?'事件':'手动'),
          link(path('run',r.id),'查看详情'),({done:'已完成',waiting:'待复核',running:'运行中',failed:'失败',interrupted:'中断',rejected:'已驳回'})[r.state],
          failed.includes(r)?'warn':'')).join(''):note('暂无执行记录。保存流程后需要手动发起或启用定时计划。'));
    };
    const editors=()=>{
      let html=heading('已保存的管理页',link('adminset','搭建管理后台')+link('system','系统管理'));
      html+=templates.map(t=>row(t.name,systemLists[t.kind]?.[0]||'管理页',link(path('design',t.page),'编辑页面'))).join('')||
        note('尚未创建管理页。选择下方模板，确认后生成可编辑的画布。');
      html+=heading('流程模板',link('flows','全部流程'))+
        row('人工复核','计算使用率，按条件送审并记录结果。',link('preset=review','使用模板'))+
        row('定时统计','汇总本地台账，核对运行时间后再保存。',link('preset=timer','使用模板'));
      for(const [group,items] of [...systemSections].reverse()){
        html+=heading(group);
        for(const [kind,desc] of items){
          const manage=link(path('system',kind),'配置');
          html+=row(sysText(kind),desc,(kind==='audit'||kind==='tasks'||kind==='runs'?link(path('system',kind),'查看'):
            data.team||['params','sources','interfaces'].includes(kind)?manage:'')+link(path('template',kind),'从模板新建'));
        }
      }
      if(!data.team)html+=note('当前为个人模式。成员和权限配置需要在「系统管理」开启团队模式。');
      return html;
    };
    const troubleshoot=()=>{
      const advice={
        collection:'来源或映射已变更，请在任务编排中心重新核对采集规则和授权。',
        paused:'连续三次自动执行失败，已暂停。修正后重新确认计划。',event:'上游流程缺失，请重新选择。',
        source:'绑定的接入器已失效。',page:'跳转页面已不存在。',
        model:'关联的数据表缺失。检查数据模型与字段映射，重新选择数据源。',
        revision:'写入节点引用了旧版数据表。请核对字段映射，重新保存流程。',
        flow:'页面按钮引用的流程不存在。打开画布，重新绑定按钮动作。',
        code:'后台代码积木已变化或移除。确认已保存的页面版本并重新绑定。',
        service:'所需后端动作不可用。检查组件的挂载状态和启用版本。',
        scheduler:'定时计划已启用，但本机未登记项目或调度线程已停止。检查服务和计划。',
        orphan:'有计划找不到对应的流程。请核对存档及流程清单。',
        late:'没有有效的下次时间或已过计划时间超过一分钟。请核对运行记录和调度状态。',
        heartbeat:'任务心跳已过期或缺失。先核对服务和写入结果，再决定是否重试。'
      };
      let html=heading('当前配置与运行异常 · '+issues.length,link('diagnose','AI 排查'));
      html+=issues.map(i=>row((i.name||'任务调度')+(i.step?' · 第 '+i.step+' 步':''),advice[i.reason],
        i.page?link(path('design',i.page),'编辑页面'):i.flow?link(path('flow',i.flow),'编辑流程'):link('flows','检查任务'),
        i.count?i.count+' 个异常':'需处理','warn')).join('')||note('已检查数据表引用、流程绑定、定时登记和任务心跳，未发现异常。');
      html+=heading('历史执行异常 · '+failed.length,link('flows','全部记录'));
      html+=note('与流程面板一致，最多检查 100 条，待复核优先。历史失败不代表当前仍有故障。');
      for(const r of failed){
        const hint=r.state==='interrupted'?'执行中断。先核对上次操作是否已生效。':
          r.zeroDivision?'除数为零。请核对本次输入，或在计算前增加条件判断。':
          ({formula:'核对公式、数值类型与除数。',condition:'核对条件和前一步输出。',summary:'检查统计字段与模型。',record:'核对写入权限、必填项和重复记录。',
            service:'先核对外部服务是否已受理，避免重复提交。',code:'核对代码版本、输入字段及运行限制。',extract:'核对文档内容、必填字段和提取规则。'})[r.node]||'请查看执行详情并核对步骤输入。';
        const edit=flows.some(f=>f.id===r.flow)?link(path('flow',r.flow),'编辑流程'):'';
        html+=row(r.name+(r.step?' · 第 '+r.step+' 步':''),r.created+' · '+hint,link(path('run',r.id),'查看详情')+edit,r.state==='failed'?'执行失败':'已中断','warn');
      }
      html+=heading('操作异常 · 最近 200 次操作',events?link('system=audit','操作日志'):'');
      if(!events)return html+note('无法读取审计记录，请检查权限或审计库。');
      if(!events.length)return html+note('未发现失败或被拒绝的操作。');
      for(const status of new Set(events.map(e=>e.status))){
        const rows=events.filter(e=>e.status===status);
        const hint=({401:'登录状态或账号信息无效',403:'请核对成员岗位和数据权限',409:'数据已变化，请刷新并核对版本'})[status]||
          (status>=500?'请核对后台服务和数据库连接':'请检查请求参数与资源是否有效');
        html+=row('HTTP '+status+' · '+rows.length+' 次',hint+' · 最近 '+rows[0].at);
      }
      return html;
    };
    const html=view==='health'?check():view==='templates'?editors():troubleshoot();
    target.innerHTML=`<div class="dir-health"><small class="dir-time">开发项目 · ${esc(data.checkedAt)}（北京时间）· 只读检查</small>${html}</div>`;
  }

  // Project center only. Never mount another version or execute its code to compare it.
  function versionTools(projects){
    for(const p of projects){
      const actions=panelBody.querySelector('[data-release="'+p.id+'"]')?.parentElement;
      if(!actions)continue;
      const base='/p/'+p.id+'/edit/';
      const back=()=>$('#wsFootTools').append(act('返回版本管理',()=>centerPanel('versions',p.id)));
      actions.append(act('积木依赖',async()=>{
        const result=await studioRequest(base+'dependencies');
        if(!actions.isConnected)return;
        panel('积木依赖',p.name+(result.version?' · 组件库 '+result.version:''),
          '<div class="ws-form-grid"><input type="search" aria-label="搜索积木依赖" placeholder="搜积木、页面或流程"><select aria-label="依赖类型"></select></div><div class="cd-list"></div>');
        back();
        const search=panelBody.querySelector('input'),kind=panelBody.querySelector('select'),list=panelBody.querySelector('.cd-list');
        kind.add(new Option('全部依赖',''));
        kind.add(new Option('仅看异常','!'));
        for(const key of new Set(result.items.map(r=>r.kind)))kind.add(new Option(key,key));
        function render(){
          list.replaceChildren();
          const find=search.value.trim().toLowerCase();
          for(const r of result.items){
            if(kind.value==='!'?!r.problem:kind.value&&kind.value!==r.kind)continue;
            if(![r.owner,r.name,r.kind,r.problem].join(' ').toLowerCase().includes(find))continue;
            const link=document.createElement('a');
            link.textContent=r.page?'打开页面':'查看流程';
            link.className='btn xs';link.href=p.url+'edit#'+(r.page?'page='+encodeURIComponent(r.page):'flows');
            link.target='_blank';link.rel='noopener';
            infoRow(list,r.name,r.kind+' · '+r.owner+(r.problem?' · '+r.problem:''),link);
          }
          if(!list.childElementCount)list.textContent='没有匹配的已保存依赖。';
        }
        kind.onchange=search.oninput=render;render();
      },'btn small'));
      if(p.versions.length<2)continue;
      actions.append(act('版本对比',async()=>{
        panel('版本对比',p.name,
          '<div class="ws-form-grid"><label>基准版本<select></select></label><label>对比版本<select></select></label></div>'+
          '<nav class="ws-tabs" aria-label="变更类型"></nav><div class="cd-list" aria-live="polite"></div>');
        back();
        const [a,b]=panelBody.querySelectorAll('select'),tabs=panelBody.querySelector('nav'),list=panelBody.querySelector('.cd-list');
        for(const v of p.versions)for(const select of [a,b])select.add(new Option('v'+v.version+' · '+publishNames[v.mode],v.version));
        a.selectedIndex=1;
        let ticket=0;
        const refresh=async()=>{
          const revision=++ticket;
          tabs.replaceChildren();list.textContent='正在核对已发布的配置…';
          try{
            const diff=await studioRequest(base+'version-diff',{before:Number(a.value),after:Number(b.value)});
            if(revision!==ticket||!list.isConnected)return;
            const label=(s,kind)=>kind==='数据方式'?publishNames[s]:s;
            function show(state){
              list.replaceChildren();
              for(const button of tabs.children)button.setAttribute('aria-pressed',button.dataset.change===state);
              if(diff.partial)list.append('旧版缺少部分记录，已对比两版均可识别的类别。');
              for(const row of diff.changes){
                if(state&&state!==row.state)continue;
                const title=row.before&&row.after&&row.before!==row.after
                  ?label(row.before,row.kind)+' → '+label(row.after,row.kind):label(row.before||row.after,row.kind);
                infoRow(list,title,row.kind+' · '+row.state);
              }
              if(!diff.changes.length)list.append('已核对的配置一致。');
            }
            for(const state of ['','新增','修改','移除']){
              const n=diff.changes.filter(r=>!state||state===r.state).length;
              if(!n)continue;
              const btn=act((state||'全部')+' '+n,()=>show(state),'');
              btn.dataset.change=state;tabs.append(btn);
            }
            show('');
          }catch(e){if(revision===ticket)list.textContent=e.message;}
        };
        a.onchange=b.onchange=refresh;await refresh();
      },'btn small'));
    }
  }
