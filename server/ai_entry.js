  // Editor only. Keep the endpoint and credential in the project's existing AI settings.
  let openAIEntry;
  const aiPreference='canvasdesk.ai.entry'+scope;
  const aiDefaults=()=>stored(aiPreference,{});
  const aiCLIModel=provider=>provider==='cli'?aiDefaults().cliModel:undefined;
  function aiSetup(source,done){
    const cfg=backendState.aiConfig||{},previous=aiDefaults();
    panel('连接你的 AI','选择一个常用的服务，或导入已有的连接配置。保存时不会调用模型。',
      `<div id="aiSetup">
        <div class="ai-routes" role="group" aria-label="默认接入方式">
          <label><input type="radio" name="route" value="cli">本机 Codex CLI</label>
          <label><input type="radio" name="route" value="api">模型 API</label>
          <label><input type="radio" name="route" value="workbuddy">外部 Agent</label>
        </div>
        <section data-channel="cli">
          <b>沿用本机 Codex 账号</b>
          <div class="ws-line"><small id="aiProbe" role="status"></small><button type="button" class="btn small" id="aiDetect">重新检测</button></div>
          <label>模型<input id="aiCLIModel" maxlength="100" list="aiModels" placeholder="留空使用 Codex 默认模型" value="${esc(previous.cliModel||'')}"></label>
          <small>调用可能联网，失败后不会自动改用其他服务。</small>
        </section>
        <section data-channel="api">
          <b>连接兼容 OpenAI 的服务或代理</b>
          <label>接口地址<input id="aiBase" type="url" value="${esc(cfg.baseUrl||'')}" placeholder="https://example.com/v1" autocomplete="off" spellcheck="false"></label>
          <div class="ws-form-grid">
            <label>模型<input id="aiModel" list="aiModels" maxlength="160" value="${esc(cfg.model||'')}" placeholder="选择或填写模型 ID" spellcheck="false"></label>
            <label>API Key<input id="aiKey" type="password" autocomplete="new-password" placeholder="按服务要求填写"></label>
          </div>
          <small id="aiKeyHint"></small>
          <small>支持 Chat Completions 和 Responses。密钥保存在当前项目的本机配置中，费用由服务商决定。</small>
        </section>
        <section data-channel="workbuddy">
          <b>使用 WorkBuddy、Codex 等 MCP 客户端</b>
          <p>在外部客户端选择模型并添加连接器。这里先写需求，再选择只读或允许提案，单独授权连接。</p>
          <small>授权前不会共享画布。图片输入请使用支持视觉的 CLI 或 API。</small>
        </section>
        <datalist id="aiModels"><option value="gpt-5"><option value="gpt-4.1"></datalist>
        <input type="file" id="aiImportFile" accept=".json,application/json" hidden>
        <small id="aiImportHint" role="status"></small>
      </div>`,'保存并继续',async()=>{
        const provider=routes.value,cliModel=$('#aiCLIModel').value.trim();
        if(provider==='cli'){
          if(!ready)throw Error('请先完成本机检测，或选择其他接入方式。');
          if(cliModel&&!/^[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,99}$/.test(cliModel))throw Error('请填写有效的模型 ID。');
        }
        if(provider==='api'){
          const baseUrl=base.value.trim(),model=$('#aiModel').value.trim(),apiKey=$('#aiKey').value.trim();
          let url;
          try{url=new URL(baseUrl);}catch{}
          if(!url||!['http:','https:'].includes(url.protocol)||url.username||url.password||url.search||url.hash)
            throw Error('请填写完整的 HTTP(S) 接口地址，密钥单独填写。');
          if(!model)throw Error('请填写模型 ID。');
          const result=await projectRequest('ai/config',{baseUrl,model,apiKey,enabled:true});
          backendState.aiConfig=result.config;
          if(!setup.isConnected||!desk.open)return;
          $('#aiKey').value='';
        }
        if(!setup.isConnected||!desk.open)return;
        remember(aiPreference,{provider,cliModel:provider==='cli'?cliModel:previous.cliModel||''});
        await done(provider);
      });
    const setup=$('#aiSetup'),routes=deskForm.elements.route,base=$('#aiBase'),submit=$('#wsApply'),detect=$('#aiDetect');
    const fileInput=$('#aiImportFile'),hint=$('#aiImportHint');
    const importBtn=act('导入配置',()=>fileInput.click(),'btn');
    importBtn.id='aiImport';$('#wsFootTools').append(importBtn);
    fileInput.onchange=async()=>{
      const file=fileInput.files[0];fileInput.value='';
      if(!file)return;
      hint.textContent='';
      try{
        if(file.size>16384)throw Error();
        const data=JSON.parse(await file.text());
        if(!setup.isConnected||!desk.open)return;
        const provider=data.provider||(data.baseUrl?'api':'');
        if(!['cli','api','workbuddy'].includes(provider)||Object.keys(data).some(k=>!['provider','baseUrl','model'].includes(k))
          ||(data.model!=null&&typeof data.model!=='string'))throw Error();
        if(provider==='api'){
          if(typeof data.baseUrl!=='string'||!data.model?.trim()||data.model.length>160)throw Error();
          const url=new URL(data.baseUrl);
          if(!['http:','https:'].includes(url.protocol)||url.username||url.password||url.search||url.hash)throw Error();
          base.value=data.baseUrl;$('#aiModel').value=data.model;$('#aiKey').value='';keyHint();
        }else if(provider==='cli')$('#aiCLIModel').value=data.model||'';
        routes.value=provider;change();
        hint.textContent='已填入配置，请核对后保存。密钥请单独填写。';
      }catch{
        hint.textContent='请选择 16 KB 内的 JSON 文件，例如 {"baseUrl":"https://example.com/v1","model":"模型名"}。请移除密钥或命令。';
      }
    };
    let ready=false,checked=false;
    function keyHint(){
      let same=false;
      try{same=cfg.hasApiKey&&new URL(cfg.baseUrl).origin===new URL(base.value).origin;}catch{}
      $('#aiKeyHint').textContent=same?'同一服务已保存密钥，留空沿用。':'切换服务地址时不会转发原密钥。';
    }
    setup.oninput=()=>{$('#wsError').textContent='';};
    base.oninput=keyHint;keyHint();
    async function probe(){
      checked=true;ready=false;detect.disabled=submit.disabled=true;
      const hint=$('#aiProbe');
      hint.textContent='正在检查本机版本与只读调用能力…';
      try{
        const status=await projectRequest('agent/task-doctor',{});
        ready=status.ready;hint.textContent=[status.version,status.reason].filter(Boolean).join(' · ');
      }catch(error){hint.textContent=error.message;}
      finally{
        detect.disabled=false;
        if(setup.isConnected&&routes.value==='cli')submit.disabled=!ready;
      }
    }
    function change(){
      $('#wsError').textContent='';
      const provider=routes.value;
      for(const area of setup.querySelectorAll('[data-channel]')){
        area.hidden=area.dataset.channel!==provider;
        for(const el of area.querySelectorAll('input'))el.disabled=area.hidden;
      }
      submit.disabled=provider==='cli'&&!ready;
      if(provider==='cli'&&!checked)probe();
    }
    detect.onclick=probe;
    routes.value=source;
    setup.querySelector('.ai-routes').onchange=change;
    change();
    desk.addEventListener('close',()=>{const key=setup.querySelector('#aiKey');if(key)key.value='';},{once:true});
  }

  const aiInputMarkup=`
    <section id="aiCompose">
      <label for="aiQuestion">这次想搭建或调整什么？</label>
      <textarea autofocus rows="3" maxlength="4000" class="cd-memo" id="aiQuestion"
        placeholder="描述需求，粘贴参考图或网址，也可以直接说出来…"></textarea>
      <div id="aiRefs" class="ai-refs"></div>
      <div class="ai-input-tools">
        <input type="file" id="aiFiles" accept="image/png,image/jpeg,image/webp" multiple hidden>
        <button type="button" class="btn small" id="aiAttach">＋ 图片</button>
        <button type="button" class="btn small" id="aiMic" aria-pressed="false">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M9 21h6"/></svg>
          <span>语音输入</span>
        </button>
        <small id="aiInputStatus" role="status"></small>
      </div>
      <small id="aiLinks" hidden></small>
    </section>`;

  // Count exact sample colors and suppress close shades from JPEG compression.
  function imageColors(image,[x,y,right,bottom]=[0,0,1000,1000]){
    const c=document.createElement('canvas');c.width=c.height=48;
    const ctx=c.getContext('2d'),w=image.naturalWidth/1000,h=image.naturalHeight/1000;
    ctx.imageSmoothingEnabled=false;
    ctx.drawImage(image,x*w,y*h,(right-x)*w,(bottom-y)*h,0,0,48,48);
    const pixels=ctx.getImageData(0,0,48,48).data,tones=new Map();
    for(let i=0;i<pixels.length;i+=4){
      const rgb=(pixels[i]<<16)|(pixels[i+1]<<8)|pixels[i+2];
      tones.set(rgb,(tones.get(rgb)||0)+1);
    }
    const colors=[];
    for(const [rgb] of [...tones].sort((a,b)=>b[1]-a[1])){
      if(colors.some(v=>[0,8,16].every(n=>Math.abs(((v>>n)&255)-((rgb>>n)&255))<16)))continue;
      colors.push(rgb);
      if(colors.length===4)break;
    }
    return colors.map(v=>'#'+v.toString(16).padStart(6,'0'));
  }

  // Work in image coordinates, never canvas pixels. Only the boxes and text accompany the original JPEG.
  function aiImageNotes(url,reference,scope,save){
    const dlg=document.createElement('dialog');
    dlg.id='aiImageNotes';dlg.dataset.cdSurface='floating';dlg.setAttribute('aria-labelledby','aiImageTitle');
    dlg.innerHTML=`<header><strong id="aiImageTitle">截图批注</strong>
        <label>应用到<select id="aiImageTarget"></select></label></header>
      <div id="aiImageStage"><div id="aiImageFrame">
        <img draggable="false" alt="本次上传的参考图">
        <button type="button" id="aiImagePad" aria-label="拖动框选，或用方向键定位后按回车标记"></button>
        <div id="aiImageBoxes"></div>
      </div></div>
      <div id="aiImageEdit">
        <nav aria-label="切换批注"></nav>
        <textarea maxlength="240" rows="2" placeholder="这里想借鉴什么？留空由 AI 判断"></textarea>
        <button type="button" class="btn small" id="aiImageDelete">删除此处</button>
      </div>
      <footer><small role="status"></small><span id="aiImageColors" aria-label="取样颜色"></span><button type="button" class="btn" id="aiImageCancel">取消</button>
        <button type="button" class="btn primary" id="aiImageDone">完成</button></footer>`;
    const el=s=>dlg.querySelector(s),stage=el('#aiImageStage'),frame=el('#aiImageFrame'),image=el('img');
    const pad=el('#aiImagePad'),boxes=el('#aiImageBoxes'),target=el('select'),edit=el('#aiImageEdit');
    const text=el('textarea'),list=el('nav'),hint=el('small'),marks=structuredClone(reference.marks);
    target.add(new Option(scope.label,''));
    for(const b of scope.targets)target.add(new Option(b.title||b.type,b.id));
    target.value=reference.target;target.disabled=!scope.targets.length&&!reference.target;
    let at=marks.length-1,drag=null,cursor=[500,500];
    function place(node,[x,y,r,b]){
      Object.assign(node.style,{left:x/10+'%',top:y/10+'%',width:(r-x)/10+'%',height:(b-y)/10+'%'});
    }
    function swatches(){
      if(!image.naturalWidth)return;
      el('#aiImageColors').replaceChildren(...imageColors(image,marks[at]?.box).map(color=>{
        const dot=document.createElement('i');dot.style.background=color;dot.title=color;return dot;
      }));
    }
    function draw(focus=false){
      swatches();boxes.replaceChildren();list.replaceChildren();edit.hidden=!marks.length;
      hint.textContent=marks.length===8?'已标记 8 处，可删除后重选':marks.length?
        '已标记 '+marks.length+' / 8 处 · 可继续框选':'拖动框选或点按标记，留空参考整图';
      marks.forEach(({box},i)=>{
        const choose=()=>{at=i;draw(true);};
        const rect=document.createElement('div');place(rect,box);
        const label='批注 '+(i+1);
        const pin=act(String(i+1),choose,'ai-image-pin');
        pin.setAttribute('aria-label',label);pin.tabIndex=-1;
        pin.style.left='clamp(12px,'+box[0]/10+'%,100% - 12px)';
        pin.style.top='clamp(12px,'+box[1]/10+'%,100% - 12px)';
        const tab=act(String(i+1),choose,'ai-image-pin');
        tab.setAttribute('aria-label',label);tab.setAttribute('aria-pressed',String(at===i));
        if(at===i){pin.classList.add('current');rect.classList.add('current');}
        boxes.append(rect,pin);list.append(tab);
      });
      text.value=marks[at]?.text||'';text.setAttribute('aria-label','第 '+(at+1)+' 处批注');
      if(focus)(marks.length?text:pad).focus({preventScroll:true});
    }
    const clamp=x=>Math.max(0,Math.min(1000,Math.round(x)));
    function point(e){
      const r=pad.getBoundingClientRect();
      return [clamp(1000*(e.clientX-r.left)/r.width),clamp(1000*(e.clientY-r.top)/r.height)];
    }
    function add([x,y,r,b]){
      if(marks.length>=8)return;
      // A tap is a small region. Keep even corner taps inside the image.
      if(r-x<6){x=clamp(x-40);r=clamp(r+40);}
      if(b-y<6){y=clamp(y-40);b=clamp(b+40);}
      marks.push({box:[x,y,r,b],text:''});at=marks.length-1;
      draw(!matchMedia('(pointer:coarse)').matches);
    }
    pad.onpointerdown=e=>{
      if(drag||!e.isPrimary||e.button!==0||marks.length>=8)return;
      e.preventDefault();pad.setPointerCapture(e.pointerId);
      const [x,y]=point(e),node=document.createElement('div');
      node.className='current';boxes.append(node);
      drag={id:e.pointerId,node,box:[x,y,x,y]};place(node,drag.box);
    };
    pad.onpointermove=e=>{
      if(drag?.id!==e.pointerId)return;
      const [x,y]=point(e),[l,t,r,b]=drag.box;
      drag.box=[Math.min(l,x),Math.min(t,y),Math.max(r,x),Math.max(b,y)];
      place(drag.node,drag.box);
    };
    pad.onpointerup=e=>{
      if(drag?.id!==e.pointerId)return;
      pad.onpointermove(e);
      const box=drag.box;drag=null;add(box);
    };
    function stopDrag(){drag?.node.remove();drag=null;}
    pad.onlostpointercapture=pad.onpointercancel=stopDrag;
    pad.onkeydown=e=>{
      if(['Enter',' '].includes(e.key)){e.preventDefault();if(!e.repeat)add([...cursor,...cursor]);return;}
      if(!['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();
      const axis=['ArrowUp','ArrowDown'].includes(e.key)?1:0;
      cursor[axis]=clamp(cursor[axis]+(['ArrowLeft','ArrowUp'].includes(e.key)?-25:25));
      pad.style.setProperty('--x',cursor[0]/10+'%');pad.style.setProperty('--y',cursor[1]/10+'%');
    };
    text.oninput=()=>{marks[at].text=text.value;};
    el('#aiImageDelete').onclick=()=>{marks.splice(at,1);at=Math.min(at,marks.length-1);draw(true);};
    el('#aiImageCancel').onclick=()=>dlg.close();
    el('#aiImageDone').onclick=()=>{
      if(target.selectedIndex<0){hint.textContent='原目标不可用，请重新选择。';return;}
      dlg.close();save({...reference,marks,target:target.value});
    };
    function fit(){
      if(!image.naturalWidth)return;
      stopDrag();
      const scale=Math.min(stage.clientWidth/image.naturalWidth,stage.clientHeight/image.naturalHeight);
      frame.style.width=image.naturalWidth*scale+'px';frame.style.height=image.naturalHeight*scale+'px';
    }
    const observer=new ResizeObserver(fit);
    dlg.onclose=()=>{observer.disconnect();dlg.remove();};
    document.body.append(dlg);draw();dlg.showModal();
    image.onload=()=>{stage.style.aspectRatio=image.naturalWidth+' / '+image.naturalHeight;fit();swatches();};
    image.src=url;observer.observe(stage);
    return dlg;
  }

  function aiComposer(q,channel,images,scope,initial=null){
    const root=$('#aiCompose'),files=$('#aiFiles'),attach=$('#aiAttach'),mic=$('#aiMic');
    const refs=$('#aiRefs'),links=$('#aiLinks'),status=$('#aiInputStatus');
    const live=()=>q.isConnected&&desk.open&&!q.disabled;
    let preparing=false,recognition=null;
    const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
    const dictation=/Mac|iPhone|iPad/.test(navigator.platform)?'请在输入框中按系统听写快捷键或麦克风键。':
      /Win/.test(navigator.platform)?'请在输入框中按 Win + H 听写。':'请使用系统键盘的听写功能。';
    function update(){
      const urls=q.value.match(/https?:\/\/[^\s<>，。！？、）]+/gi)||[];
      links.hidden=!urls.length;
      const domains=urls.map(url=>{try{return new URL(url).hostname;}catch{return '地址不完整';}});
      links.textContent=urls.length?'参考网址 · '+[...new Set(domains)].join('、')+'。只发送文字，不自动访问。需要参考外观时请附图。':'';
    }
    function append(text){
      if(!live()||!text)return;
      if(q.value.length+text.length-q.selectionEnd+q.selectionStart>q.maxLength){
        status.textContent='超出 4000 字，请缩短内容后重试。';return;
      }
      q.setRangeText(text,q.selectionStart,q.selectionEnd,'end');
      q.dispatchEvent(new Event('input',{bubbles:true}));
    }
    let editor,reference=initial;
    const prompt=()=>q.value.trim()||(!images.length?'':reference?.mode==='style'?
      '参考图片的配色、留白与层级，调整已有积木的样式。':reference?.mode==='edit'&&scope().hasBlocks?
      '对照参考图调整当前页面，优先使用已有积木。':'参考所附图片的布局和样式，搭建可编辑的页面。');
    function draw(){
      refs.replaceChildren();
      const external=channel.value==='workbuddy',single=images.length===1;
      if(!single)reference=null;
      const range=single?scope():null;
      if(single&&!reference)reference={mode:range.fixed||'style',target:'',marks:[]};
      if(reference&&range.fixed==='style')reference.mode='style';
      attach.disabled=external||preparing;
      for(const [index,url] of images.entries()){
        const tile=document.createElement('div');tile.className='ai-ref-tile';
        const image=document.createElement('img');image.src=url;image.alt='参考图 '+(index+1);
        const remove=act('×',()=>{images.splice(index,1);draw();q.focus();},'ai-remove');
        remove.setAttribute('aria-label','移除'+image.alt);remove.disabled=preparing;
        tile.append(remove);refs.append(tile);
        if(!single||external){tile.append(image);continue;}
        const open=()=>{
          if(!live()||preparing||editor?.open)return;
          editor=aiImageNotes(url,reference,scope(),value=>{
            if(!live()||images[0]!==url)return;
            reference=value;draw();$('#aiMarkImage')?.focus({preventScroll:true});
          });
          editor.addEventListener('close',()=>{editor=null;},{once:true});
        };
        const thumb=act('',open,'ai-ref-thumb');thumb.append(image);thumb.tabIndex=-1;
        thumb.setAttribute('aria-label','打开截图批注');tile.append(thumb);
        const mode=document.createElement('select');mode.id='aiImageMode';mode.setAttribute('aria-label','参考方式');
        mode.add(new Option('仅换样式','style'));mode.add(new Option('按图修改','edit'));mode.value=reference.mode;
        mode.disabled=range.fixed===reference.mode||preparing;
        mode.onchange=()=>{reference.mode=mode.value;root.dispatchEvent(new Event('references'));};
        const count=reference.marks.length;
        const mark=act(count?'批注 '+count+' 处':'圈选批注',open,'btn small');
        mark.id='aiMarkImage';mark.disabled=preparing;
        refs.append(mode,mark);
        if(range.sample&&!reference.marks.length){
          const sample=act('本机取样',()=>{
            if(!live()||preparing||images[0]!==url)return;
            const done=()=>{images.length=0;reference=null;draw();};
            openDesignPanel('image',url,{ids:reference.target?[reference.target]:range.ids,done,
              suggest:changes=>{
                const text='仅参考这些本机取样参数，生成原生调整提案：'+JSON.stringify(changes);
                if(!live()||q.value.length+text.length+1>q.maxLength)throw Error('输入内容过长，请精简后再试。');
                done();q.value+=(q.value?'\n':'')+text;q.dispatchEvent(new Event('input',{bubbles:true}));
              }});
          },'btn small');
          sample.id='aiLocalSample';refs.append(sample);
        }
        if(reference.target){
          const b=range.targets.find(b=>b.id===reference.target),label=document.createElement('small');
          label.textContent=b?'仅改「'+(b.title||b.type)+'」':'请重新选择目标';refs.append(label);
        }
      }
      root.dispatchEvent(new Event('references'));
      if(!recognition)status.textContent=external?'外部 Agent 仅转交文字，请在客户端附图。':preparing?'正在本机处理图片…':
        images.length?images.length+(root.closest('#aiChat')?' / 3 张 · 请先遮挡隐私信息。':' / 3 张 · 将发送整图，请先遮挡隐私信息。'):root.closest('#aiChat')?'':'可粘贴网址和最多 3 张图片。系统或浏览器识别语音时可能联网。';
    }
    async function add(list){
      if(!list.length||!live())return;
      if(attach.disabled){status.textContent=preparing?'正在处理，请稍后重试。':'当前方式不支持图片。';return;}
      if(reference?.marks.length||reference?.target){status.textContent='本图已指定区域或目标，请单独发送。';return;}
      if(images.length+list.length>3){status.textContent='一次最多附 3 张参考图。';return;}
      preparing=true;draw();
      const added=[];
      try{
        for(const file of list){
          if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>8*1024*1024)
            throw Error('请选择单张 8 MB 以内的 PNG、JPEG 或 WebP 图片。');
          const image=new Image();image.src=URL.createObjectURL(file);
          try{await image.decode();}catch{throw Error('无法读取图片，请重新选择。');}
          finally{URL.revokeObjectURL(image.src);}
          if(!live())return;
          const canvas=document.createElement('canvas'),scale=Math.min(1,1600/Math.max(image.width,image.height));
          canvas.width=Math.max(1,Math.round(image.width*scale));canvas.height=Math.max(1,Math.round(image.height*scale));
          const ctx=canvas.getContext('2d');
          ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
          ctx.drawImage(image,0,0,canvas.width,canvas.height);
          const encoded=canvas.toDataURL('image/jpeg',.86);
          if(!encoded.startsWith('data:image/jpeg;base64,'))throw Error('图片处理失败，请缩小后重试。');
          added.push(encoded);
        }
        if([...images,...added].reduce((n,url)=>n+url.length,0)>4*1024*1024)
          throw Error('处理后图片合计超过 3 MB，请减少张数或裁剪图片。');
        if(channel.value==='workbuddy')throw Error('已切换接入方式，请重新选择图片。');
        images.push(...added);
        preparing=false;draw();
      }catch(error){preparing=false;draw();status.textContent=error.message;}
    }
    files.onchange=()=>{add([...files.files]);files.value='';};
    attach.onclick=()=>files.click();
    q.addEventListener('input',update);
    q.onpaste=e=>{
      const list=[...e.clipboardData.files];
      if(!list.length)return;
      e.preventDefault();
      append(e.clipboardData.getData('text/plain'));add(list);
    };
    root.ondragover=e=>{if(e.dataTransfer.types.includes('Files'))e.preventDefault();};
    root.ondrop=e=>{
      if(!e.dataTransfer.files.length)return;
      e.preventDefault();e.stopPropagation();add([...e.dataTransfer.files]);
    };
    function stop(){
      if(!recognition)return;
      const active=recognition;recognition=null;
      mic.setAttribute('aria-pressed','false');mic.querySelector('span').textContent='语音输入';
      active.abort();
    }
    mic.title='语音输入 · 系统或浏览器识别时可能联网';
    mic.onclick=()=>{
      q.focus();
      if(recognition){recognition.stop();return;}
      if(!Speech){status.textContent=dictation;return;}
      try{
        const r=recognition=new Speech();
        r.lang='zh-CN';r.continuous=false;
        r.onresult=e=>{
          if(recognition!==r||!live())return;
          for(let i=e.resultIndex;i<e.results.length;i++)if(e.results[i].isFinal)append(e.results[i][0].transcript);
          if(status.textContent.startsWith('正在听'))status.textContent='已转成文字，请核对后再发送。';
        };
        r.onerror=e=>{
          if(recognition!==r)return;
          status.textContent=(e.error==='not-allowed'?'没有麦克风或语音权限。':'未能识别语音。')+dictation;
        };
        r.onend=()=>{if(recognition===r){
          recognition=null;mic.setAttribute('aria-pressed','false');mic.querySelector('span').textContent='语音输入';
          if(status.textContent.startsWith('正在听'))status.textContent='未听到内容，请重试。';
        }};
        r.start();mic.setAttribute('aria-pressed','true');mic.querySelector('span').textContent='停止';
        status.textContent='正在听… 结束后可编辑文字，语音不会自动发送给模型。';
      }catch{stop();status.textContent=dictation;}
    };
    function dispose(){
      observer.disconnect();desk.removeEventListener('close',dispose);window.removeEventListener('pagehide',dispose);
      stop();editor?.close();reference=null;refs.replaceChildren();images.length=0;
    }
    const observer=new MutationObserver(()=>{if(!q.isConnected)dispose();});
    observer.observe(panelBody,{childList:true});
    desk.addEventListener('close',dispose);window.addEventListener('pagehide',dispose);
    update();draw();
    return {
      draw,prompt,add,
      restore(inputs){
        if(!inputs?.images||!q.isConnected)return;
        images.splice(0,images.length,...inputs.images);reference=inputs.imageReference;draw();
      },
      clear(){images.length=0;q.value='';update();draw();},
      payload(){
        if(preparing||recognition)throw Error('请等图片处理或语音输入结束后再继续。');
        if(!images.length)return {};
        if(channel.value==='workbuddy')throw Error('请先移除参考图，外部 Agent 仅支持转交文字。');
        if(!reference)return {images:[...images]};
        const range=scope();
        if(range.fixed&&reference.mode!==range.fixed||reference.target&&!range.targets.some(b=>b.id===reference.target))
          throw Error('修改范围已变化，请重新核对参考方式和目标。');
        const image=refs.querySelector('img');
        if(!image?.naturalWidth)throw Error('请等参考图加载后再发送。');
        const imageReference=structuredClone(reference);
        imageReference.colors=imageColors(image);
        for(const mark of imageReference.marks)mark.colors=imageColors(image,mark.box);
        return {images:[...images],imageReference};
      }
    };
  }

  // Match one adjustment only. Compound requests still use the reviewed proposal path.
  function layoutIntent(text,blocks){
    if(!text||text.length>120)return;
    const clean=s=>s.normalize('NFKC').replace(/[\s「」“”]/g,'');
    let s=clean(text).replace(/^(?:请|麻烦|帮我|我想|能不能|能否|可以|把|将|让|给)+/,'').replace(/[吧吗呢。!？?]+$/,'');
    const name=blocks.map(b=>clean(b.title||'')).filter(t=>t&&s.startsWith(t)&&t.length>1).sort((a,b)=>b.length-a.length)[0];
    const kind=!name&&!/^积木(?:间距|之间)/.test(s)&&s.match(/^(?:(?:当前|选中|这个|这张|这块)的?)?(表格|数据表|图表|指标卡|积木|模块)/);
    const type=({'表格':'fin-grid','数据表':'fin-grid','图表':'chart-deck','指标卡':'kpi-group'})[kind?.[1]];
    s=s.slice(name?.length||kind?.[0]?.length||0).replace(/^的/,'')
      .replace(/[一二两三四五六七八九十](?=列|像素)/g,n=>String('〇一二三四五六七八九十'.indexOf(n==='两'?'二':n)));
    const area=s.match(/^(?:(全局|整个项目|项目|积木之间|积木|页面)的?)?(左右|上下|左侧?|右侧?|上方?|下方?|横向|纵向|水平|垂直)?(外边距|边距|边界|留白|内容内距|内边距|内距|间距|间隔|宽度)?/);
    const [,scope,side,metric]=area;
    const adjust=s.slice(area[0].length).match(/^(?:各|再|稍微|稍|略微|往|向)*(调宽|加宽|变宽|宽|调大|增大|增加|加大|放宽|拉宽|放大|大|加|调窄|变窄|窄|缩窄|收窄|缩小|调小|小|减小|减少|减|调|调整|设置|改|设)?(?:一?点儿?|一些|一下|些|一点点)?(?:(到|至|为)?(\d{1,4})(px|像素|列)?)?$/i);
    if(!adjust)return;
    const [,verb='',to,n,unit]=adjust;
    if(!metric&&!side&&!/宽|窄/.test(verb)&&unit!=='列')return;
    const sign=/宽|增|加|大/.test(verb)?1:/窄|小|减/.test(verb)?-1:0;
    if(!sign&&n==null)return;
    const absolute=!!to||!sign;
    const candidates=name?blocks.filter(b=>clean(b.title||'')===name):blocks.filter(b=>!type||b.type===type);
    let keys;
    if(metric==='间距'||metric==='间隔'){
      if(/横|水平/.test(side))keys=['x'];
      else if(/纵|垂直/.test(side))keys=['y'];
      else if(!side)keys=['x','y'];
    }else if(metric==='内距'||metric==='内边距'||metric==='内容内距')keys=['inset'];
    else if(side||metric==='边距'||metric==='外边距'||metric==='留白'){
      const sides={左:'spaceLeft',右:'spaceRight',上:'spaceTop',下:'spaceBottom'};
      keys=Array.from(side||'左右',s=>sides[s]).filter(Boolean);
    }else if(metric!=='边界')keys=['span'];
    return {keys,candidates,scope,side,explicit:!!(name||kind),named:!!name,unit,absolute,sign,amount:n==null?null:+n,text};
  }

  // Mentions are plain, editable text. Build this list locally; inserting a reference never grants access.
  function attachReferences(view,q,describe){
    const add=act('@',()=>{if(menu.hidden)open();else close();},'btn');
    add.id='aiMention';add.title='引用页面、积木、数据源或选用技能';
    add.setAttribute('aria-label',add.title);
    $('#aiAttach').after(add);
    const menu=document.createElement('div');menu.id='aiMentions';menu.hidden=true;
    menu.setAttribute('role','listbox');menu.setAttribute('aria-label','引用与技能');view.append(menu);
    add.setAttribute('aria-controls',menu.id);add.setAttribute('aria-expanded','false');
    let index=0,anchor=0;
    function close(){
      menu.hidden=true;menu.replaceChildren();q.removeAttribute('aria-activedescendant');add.setAttribute('aria-expanded','false');
    }
    function highlight(i){
      const buttons=[...menu.children];if(!buttons.length)return;
      index=(i+buttons.length)%buttons.length;
      buttons.forEach((btn,n)=>btn.setAttribute('aria-selected',String(n===index)));
      q.setAttribute('aria-activedescendant',buttons[index].id);
      buttons[index].scrollIntoView({block:'nearest'});
    }
    function open(match){
      if(q.disabled)return;
      anchor=q.selectionStart-(match?.[0].length||0);
      const search=match?.[1].toLowerCase()||'';
      menu.replaceChildren();
      const items=describe();
      items.sort((a,b)=>(a[0]==='技能')-(b[0]==='技能'));
      for(const [kind,title,value] of items){
        if(search&&!(kind+title+value).toLowerCase().includes(search))continue;
        const btn=act('',()=>{
          const text=value+' ';
          if(q.value.length+text.length-(q.selectionEnd-anchor)>q.maxLength)return toast('输入内容过长。');
          close();q.setRangeText(text,anchor,q.selectionEnd,'end');
          q.focus({preventScroll:true});q.dispatchEvent(new Event('input',{bubbles:true}));
        },'');
        btn.setAttribute('role','option');btn.id='aiRef'+menu.childElementCount;
        const tag=document.createElement('span'),name=document.createElement('b');
        tag.textContent=kind;name.textContent=title;btn.title=value;btn.append(tag,name);menu.append(btn);
      }
      if(!menu.childElementCount)return close();
      menu.style.bottom=Math.max(8,$('#aiPrompt').offsetHeight-3)+'px';
      menu.hidden=false;add.setAttribute('aria-expanded','true');
      q.focus({preventScroll:true});highlight(0);
    }
    q.addEventListener('input',e=>{
      const match=q.value.slice(0,q.selectionStart).match(/(?<![a-zA-Z0-9_.-])@([^\s@「」\[\]]{0,32})$/);
      if(match&&!e.isComposing)open(match);else close();
    });
    q.addEventListener('keydown',e=>{
      if(menu.hidden||e.isComposing||e.keyCode===229)return;
      if(!['ArrowUp','ArrowDown','Escape','Enter','Tab'].includes(e.key)){
        if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key))close();
        return;
      }
      e.preventDefault();e.stopImmediatePropagation();
      if(e.key==='Escape')close();
      else if(e.key==='Enter'||e.key==='Tab')menu.children[index]?.click();
      else highlight(index+(e.key==='ArrowUp'?-1:1));
    },true);
    view.addEventListener('pointerdown',e=>{if(!menu.contains(e.target)&&!add.contains(e.target))close();});
    q.addEventListener('blur',e=>{if(e.relatedTarget&&!menu.contains(e.relatedTarget)&&e.relatedTarget!==add)close();});
    return active=>{close();add.disabled=active;};
  }

  // Ephemeral conversation. A model may request a kind of choice, never its contents.
  function aiChatPanel({provider,model,origin,configure,send,stop,review,local,imageScope,references}){
    panel('AI 辅助开发','',
      `<section id="aiChat">
        <div id="aiLog" role="log" aria-live="polite" aria-label="本次对话">
          <div id="aiWelcome">
            <span class="ai-mark" aria-hidden="true">AI</span>
            <b>想在「${esc(origin)}」做点什么？</b>
            <p>描述想法，或粘贴图片和网址。改动会先给你预览。</p>
          </div>
        </div>
        <div id="aiPrompt">
          <div id="aiGrant" hidden></div>
          ${aiInputMarkup}
          <small id="aiPrivacy"></small>
        </div>
      </section>`);
    const view=$('#aiChat'),log=$('#aiLog'),welcome=$('#aiWelcome'),q=$('#aiQuestion'),grant=$('#aiGrant');
    const images=[],composer=aiComposer(q,{value:provider},images,imageScope);
    const settings=act(model,()=>{
      if(!images.length||confirm('进入接入设置会移除参考图和批注，继续？'))configure();
    },'ai-service');
    settings.id='aiSettings';settings.title='接入设置';settings.setAttribute('aria-label','接入设置 · '+model);
    settings.innerHTML='<span>'+esc(model)+'</span>'+glyph('down',13);
    $('#wsTitle').append(settings);
    $('#aiPrivacy').textContent=provider==='workbuddy'?'下一步选择授权范围，暂不共享画布。':
      '发送本页结构与最近 3 轮对话至 '+model+'，不含台账记录。';
    const privacy=$('#aiPrivacy').textContent;
    q.rows=2;q.placeholder=provider==='workbuddy'?'写下想交给外部 Agent 的任务…':'描述需求，或直接提问…';
    const attach=$('#aiAttach'),mic=$('#aiMic');
    attach.title='添加图片，也可直接粘贴或拖入';attach.setAttribute('aria-label','添加图片');
    attach.innerHTML='<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="4"/><circle cx="8.5" cy="9" r="1.2"/><path d="m4 17 5-4 3 2 4-4 5 5"/></svg>';
    attach.hidden=provider==='workbuddy';
    mic.setAttribute('aria-label','语音输入');
    const submit=act('',()=>busy?stop():send(),'ai-submit');
    const lockReferences=attachReferences(view,q,references);
    submit.id='aiChatSend';view.querySelector('.ai-input-tools').append(submit);
    let busy=false,choice=null;
    function ready(){
      q.style.height='auto';q.style.height=Math.min(150,Math.max(62,q.scrollHeight))+'px';
      submit.disabled=!busy&&!composer.prompt();
      const native=!busy&&!images.length&&local(q.value);
      $('#aiPrivacy').textContent=images.length?'发送整图、批注和授权结构至 '+model+'，请使用支持识图的模型。':native?.bundle||native?.impact?'项目助手 · 先在本机核对范围。':native?.collection?'采集任务 · 先选来源，核对后再发送。':native?'本机标尺 · 不调用模型，确认后才应用。':privacy;
      submit.title=busy?'停止生成':native?.bundle||native?.impact?'打开项目助手':native?.collection?'打开采集编排':native?'打开本机标尺':provider==='workbuddy'?'选择授权范围':'发送并预演';
      submit.setAttribute('aria-label',submit.title);
    }
    function lock(active){
      busy=active;lockReferences(active);
      q.disabled=active;settings.disabled=active||!!review;
      for(const el of [mic,attach,$('#aiRefs'),grant,log])el.inert=active;
      submit.innerHTML=active?'■':'<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20V4M5 11l7-7 7 7"/></svg>';
      ready();
      if(!active)q.focus({preventScroll:true});
    }
    q.addEventListener('input',ready);
    $('#aiCompose').addEventListener('references',ready);
    q.onkeydown=e=>{
      if(e.key!=='Enter'||e.shiftKey||e.isComposing||e.keyCode===229||matchMedia('(pointer:coarse)').matches)return;
      e.preventDefault();if(!e.repeat&&!busy)submit.click();
    };
    function message(side,text){
      welcome.hidden=true;
      const node=document.createElement('div');node.className='ai-say '+side;node.textContent=text;
      log.append(node);scroll();return node;
    }
    function scroll(){log.scrollTop=log.scrollHeight;}
    function select(text,items,decline){
      choice?.remove();
      choice=document.createElement('div');choice.id='aiClarify';
      if(text){
        const hint=document.createElement('p');hint.textContent=text;choice.append(hint);
      }
      if(items.length>4){
        const list=document.createElement('select');
        list.setAttribute('aria-label','选择已有对象');
        list.add(new Option('请选择…',''));
        items.forEach(([label],i)=>list.add(new Option(label,String(i))));
        list.onchange=()=>{if(list.value!==''){choice.remove();items[Number(list.value)][1]();}};
        choice.append(list);
      }else for(const [label,select] of items){
        choice.append(act(label,()=>{choice.remove();select();},'btn small'));
      }
      if(items.length)choice.append(act('暂不选择',()=>{choice.remove();decline();},'btn small ai-decline'));
      log.append(choice);scroll();
    }
    function fill(text){
      q.value=text;q.dispatchEvent(new Event('input'));q.focus({preventScroll:true});
    }
    function range(label,reset){
      grant.hidden=!label;grant.replaceChildren();
      if(!label)return;
      grant.append(document.createTextNode(label));
      if(reset)grant.append(act('取消',reset,'ai-clear'));
    }
    function proposal(plan,action){
      $('#aiReview')?.remove();
      const node=message('assistant',plan.answer||'已准备好修改方案。');
      studioKit?.proposal?.(node,plan.changes);
      if(plan.dev?.timeline?.length)taskTimeline(node,plan.dev.timeline,{title:'AI 耗时',reason:s=>s.note});
      const see=act('查看预演与审核 · '+plan.changes.length+' 项',action,'btn primary');
      see.id='aiReview';node.append(see);scroll();review=action;settings.disabled=true;
      q.placeholder='也可以继续补充要求…';
    }
    function sent(text,count,reference){
      choice?.remove();
      message('user',text+(count?'\n已附 '+count+' 张图片':'')+(reference?.marks.length?' · '+reference.marks.length+' 处批注':''));
      composer.clear();ready();
    }
    lock(false);
    return {view,q,composer,lock,scroll,select,message,fill,range,proposal,sent,resize:ready};
  }
