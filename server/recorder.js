  // Available only inside the editor. No global desktop, camera or microphone capture.
  function recordBounds(projectOnly){
    const proof=$('#layoutTrial[open] .lt-proof');
    let {left,top,right,bottom}=projectOnly?(proof||$('#appShell')).getBoundingClientRect():
      {left:0,top:$('#topbar').getBoundingClientRect().bottom,right:innerWidth,bottom:innerHeight};
    if(projectOnly&&proof){
      const clip=proof.parentElement.getBoundingClientRect();
      left=Math.max(left,clip.left);right=Math.min(right,clip.right);
      top=Math.max(top,clip.top);bottom=Math.min(bottom,clip.bottom);
    }
    const x=Math.max(0,left),y=Math.max(0,top),w=Math.min(innerWidth,right)-x,h=Math.min(innerHeight,bottom)-y;
    if(w<48||h<48)throw Error('未找到可见的项目画面。');
    return {x:x/innerWidth,y:y/innerHeight,w:w/innerWidth,h:h/innerHeight};
  }
  async function recordSource(){
    const native=window.webkit?.messageHandlers?.canvasRecorder;
    if(native){
      const key=await native.postMessage({action:'start'});
      return {
        async draw(ctx,crop,rect){
          const result=await native.postMessage({action:'frame',key,...crop});
          const binary=atob(result),data=new Uint8Array(binary.length);
          for(let i=0;i<binary.length;i++)data[i]=binary.charCodeAt(i);
          const bitmap=await createImageBitmap(new Blob([data],{type:'image/jpeg'}));
          try{ctx.drawImage(bitmap,...rect);}finally{bitmap.close();}
        },
        close:()=>native.postMessage({action:'stop',key}).catch(()=>{})
      };
    }
    const media=navigator.mediaDevices;
    const handle=crypto.randomUUID();
    media.setCaptureHandleConfig({handle,permittedOrigins:[location.origin]});
    let stream;
    const close=()=>{
      stream?.getTracks().forEach(t=>t.stop());
      media.setCaptureHandleConfig({handle:'',permittedOrigins:[]});
    };
    try{
      stream=await media.getDisplayMedia({audio:false,video:{displaySurface:'browser',frameRate:12,cursor:'never'},
        preferCurrentTab:true,selfBrowserSurface:'include',surfaceSwitching:'exclude',monitorTypeSurfaces:'exclude'});
      const track=stream.getVideoTracks()[0];
      function check(){
        if(track.readyState!=='live')throw Error('录屏已结束。');
        if(track.getSettings().displaySurface!=='browser'||track.getCaptureHandle?.()?.handle!==handle)
          throw Error('请只共享当前 CanvasDesk 标签页。');
      }
      check();
      const video=document.createElement('video');video.muted=true;video.playsInline=true;
      video.srcObject=stream;await video.play();
      return {
        draw(ctx,{x,y,w,h},rect){
          check();
          const vw=video.videoWidth,vh=video.videoHeight;
          if(!vw||!vh||track.muted)throw Error('当前窗口不可见。');
          ctx.drawImage(video,x*vw,y*vh,w*vw,h*vh,...rect);
        },
        close(){video.pause();video.srcObject=null;close();},
        track
      };
    }catch(e){close();throw e;}
  }

  function recordSeconds(ms){return (ms/1000).toFixed(1)+' 秒';}
  // Only normalized coordinates and operation kinds live here. Never store field contents.
  function movieTrack(clip){
    const shots=[],points=[],labels={click:'点击',input:'输入',drag:'拖动',scroll:'滚动'};
    let down,previous;
    function add(kind,time,end,x,y,spanX=0,spanY=0){
      const last=shots.at(-1);
      if(last&&last.kind!=='drag'&&kind!=='drag'&&time-last.end<1300&&
          (kind===last.kind||kind==='input'&&last.kind==='click')&&
          Math.hypot((x-last.x)*clip.width,(y-last.y)*clip.height)<82){
        last.end=end;last.kind=kind;
        if(kind==='click')last.taps++;
        return;
      }
      shots.push({kind,start:time,end,x,y,spanX,spanY,taps:1});
    }
    function release(time){
      if(!down)return;
      const {start,left,right,top,bottom}=down;
      const drag=(right-left)*clip.width>8||(bottom-top)*clip.height>8;
      add(drag?'drag':'click',start,time,(left+right)/2,(top+bottom)/2,right-left,bottom-top);
      down=null;
    }
    for(const e of clip.events){
      const {time,x,y,kind}=e;
      if(kind==='break'){
        release(time);previous=null;points.push(e);continue;
      }
      if(kind==='down'){
        release(time);
        down={start:time,left:x,right:x,top:y,bottom:y};
      }
      if(down){
        down.left=Math.min(down.left,x);down.right=Math.max(down.right,x);
        down.top=Math.min(down.top,y);down.bottom=Math.max(down.bottom,y);
      }
      if(kind==='up')release(time);
      if(kind==='input'||kind==='scroll'){
        if(!down)add(kind,time,time,x,y);
        if(kind==='input')continue;
      }
      const click=kind==='down'?time:previous?.click;
      points.push(previous={x,y,time,pressed:!!down,click});
    }
    release(clip.length);
    for(const s of shots){
      s.name=s.kind==='click'&&s.taps>1?'连续点击':labels[s.kind];
      s.limit=Math.max(1,Math.min(2.4,1/(s.spanX+.16),1/(s.spanY+.2)));
    }
    // One shared activity mask drives local compression and model eligibility.
    let i=0,pressed=false;
    const frames=clip.frames.map((frame,k)=>{
      const until=clip.frames[k+1]?.time??clip.length;
      let active=pressed;
      while(i<clip.events.length&&clip.events[i].time<until){
        const e=clip.events[i++];
        active=true;
        if(e.kind==='down')pressed=true;
        if(e.kind==='up'||e.kind==='break')pressed=false;
      }
      return {...frame,active};
    });
    return {shots,points,frames};
  }

  function recordParts(clip,track){
    const parts=Array.from({length:Math.max(1,Math.ceil(clip.length/2000))},(_,i)=>({
      duration:Math.min(2000,clip.length-2000*i),actions:0,changes:0
    }));
    for(const [i,f] of track.frames.entries()){
      const part=Math.floor(f.time/2000),p=parts[part];
      p.actions=Math.min(255,p.actions+f.actions);
      p.changes+=Number(f.change);
      if(f.active){
        const end=track.frames[i+1]?.time??clip.length;
        for(let j=part;j*2000<end;j++)parts[j].actions=Math.max(1,parts[j].actions);
      }
    }
    return parts;
  }

  // Keep the original clock on every interval so edits can return to the same action.
  function movieTimeline(clip,track,state){
    const spans=[];
    let length=0;
    for(const [i,f] of track.frames.entries()){
      let start=Math.max(state.start,f.time);
      const end=Math.min(state.end,track.frames[i+1]?.time??clip.length);
      while(start<end){
        const part=Math.floor(start/2000),until=Math.min(end,(part+1)*2000),mode=state.parts[part];
        if(mode!=='cut'){
          const hold=(until-start)/(mode==='fast'?2:1);
          const last=spans.at(-1);
          const idle=!f.active&&!f.actions&&!f.change;
          if(state.smart&&idle&&last?.idle&&last.part===part){
            const extra=Math.max(0,Math.min(hold,650-last.hold));
            last.hold+=extra;last.end=until;length+=extra;
          }else{
            spans.push({start,end:until,at:length,hold,part,idle,image:f.image});
            length+=hold;
          }
        }
        start=until;
      }
    }
    const at=t=>{
      const s=spans.find(s=>s.end>t);
      return s?s.at+Math.max(0,(t-s.start)/(s.end-s.start))*s.hold:length;
    };
    const shots=[];
    for(const [id,s] of track.shots.entries()){
      const start=at(s.start),end=at(s.end);
      if(end===start&&!spans.some(r=>r.start<=s.start&&r.end>s.start))continue;
      const edit=state.shots[id],zoom=Math.min(s.limit,edit.zoom);
      const half=.5/zoom,bound=v=>Math.min(1-half,Math.max(half,v));
      shots.push({id,start,end,zoom,x:bound(s.x),y:bound(s.y+.035),enabled:state.auto&&edit.enabled,caption:edit.caption});
    }
    const full={zoom:1,x:.5,y:.5};
    function camera(t,index){
      const prev=shots[index-1],next=shots[index];
      const a=prev?.enabled?prev:full,b=next?.enabled?next:full;
      const start=prev?Math.min(prev.end+720,prev.end+((next?.start??length)-prev.end)*.3):0;
      const end=next?.start??Math.min(length,start+600);
      if(t<=start||end<=start)return a;
      if(t>=end)return b;
      if(end-start>1350&&prev&&next){
        if(t<start+550)return blend(a,full,(t-start)/550);
        if(t<end-650)return full;
        return blend(full,b,(t-end+650)/650);
      }
      const duration=Math.min(end-start,680);
      return blend(a,b,Math.max(0,1-(end-t)/duration));
    }
    function blend(a,b,u){
      const v=u*u*(3-2*u),mix=k=>a[k]+(b[k]-a[k])*v;
      return {x:mix('x'),y:mix('y'),zoom:mix('zoom')};
    }
    const frames=[];
    let cursor=0,index=0,floor=state.start,prior;
    for(const s of spans){
      if(prior!==s.start)floor=s.start;
      prior=s.end;
      const count=Math.max(1,Math.round(s.hold/50));
      for(let i=0;i<count;i++){
        const time=s.start+(s.end-s.start)*i/count,t=s.at+s.hold*i/count;
        while(cursor<track.points.length&&track.points[cursor].time<=time)cursor++;
        while(index<shots.length&&shots[index].start<=t)index++;
        const p=track.points[cursor-1],next=track.points[cursor],shot=shots[index-1];
        let point=null;
        if(p&&p.time>=floor&&p.kind!=='break'){
          const u=next&&next.kind!=='break'&&next.time<state.end&&
            state.parts[Math.floor(next.time/2000)]!=='cut'&&next.time-p.time<165?(time-p.time)/(next.time-p.time):0;
          point={x:u?p.x+(next.x-p.x)*u:p.x,y:u?p.y+(next.y-p.y)*u:p.y,
            click:state.ring&&(p.pressed||p.click>=floor&&time-p.click<330)};
        }
        const caption=state.captions&&shot&&t<shot.end+1150?shot.caption:'';
        let view=camera(t,index);
        if(point&&view.zoom>1){
          // Follow movement near the crop edge, even with no click or visual change.
          const half=.5/view.zoom,safe=half*.88;
          const follow=(center,pos)=>Math.max(half,Math.min(1-half,
            Math.max(pos-safe,Math.min(pos+safe,center))));
          view={zoom:view.zoom,x:follow(view.x,point.x),y:follow(view.y,point.y)};
        }
        const hold=s.hold/count;
        frames.push({image:s.image,time,point,view,caption,hold,until:t+hold});
      }
    }
    return {frames,length,at,shots};
  }

  function beginTake(source,projectOnly,onFinish){
    const crop=recordBounds(projectOnly),initialW=crop.w*innerWidth,initialH=crop.h*innerHeight;
    const scale=Math.min(1,1440/initialW,1080/initialH);
    const canvas=document.createElement('canvas'),mini=document.createElement('canvas');
    canvas.width=2*Math.round(initialW*scale/2);canvas.height=2*Math.round(initialH*scale/2);
    mini.width=96;mini.height=56;
    const ctx=canvas.getContext('2d',{alpha:false}),thumb=mini.getContext('2d',{willReadFrequently:true});
    const clip={width:canvas.width,height:canvas.height,length:0,frames:[],events:[],bytes:0};
    const tray=document.createElement('div');tray.id='recordTray';tray.setAttribute('role','group');
    tray.innerHTML=`<i></i><output>00:00</output><button id="recordPause">暂停</button>
      <button id="recordStop" title="结束录制　⌘ / Ctrl + Shift + .">结束</button>`;
    document.body.append(tray);
    const start=performance.now(),abort=new AbortController();
    let paused=0,rest=0,stopped=false,timer,last,projection,actions=0,version=0,inFlight=false;
    const elapsed=()=>Math.max(0,Math.round((paused||performance.now())-start-rest));
    function finish(message='',leave=false){
      if(stopped)return;
      stopped=true;abort.abort();clearTimeout(timer);clearInterval(clock);
      source.close();tray.remove();document.body.classList.remove('cd-recording');
      if(!clip.frames.length||leave){onFinish(null,message,leave);return;}
      clip.length=Math.min(90000,Math.max(300,elapsed(),clip.frames.at(-1).time+1));
      onFinish(clip,message,false);
    }
    const sensitive=()=>[document,$('#layoutTrial[open] iframe')?.contentDocument].some(doc=>
      doc&&Array.from(doc.querySelectorAll('input[type=password],[data-record-private]'))
        .some(el=>el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden'));
    function pause(message=''){
      if(paused||stopped)return;
      clip.events.push({kind:'break',time:elapsed()});
      paused=performance.now();version++;clearTimeout(timer);
      tray.dataset.paused='yes';$('#recordPause').textContent='继续';
      if(message)toast(message);
    }
    async function tick(){
      if(paused||stopped)return;
      if(sensitive())return pause('出现凭据输入区，已暂停录制。');
      inFlight=true;
      const generation=version;
      const now=elapsed(),begun=performance.now();
      if(now>=90000)return finish('录制已达到 90 秒。');
      try{
        const bounds=recordBounds(projectOnly),w=bounds.w*innerWidth,h=bounds.h*innerHeight;
        const zoom=Math.min(canvas.width/w,canvas.height/h);
        const rect=[(canvas.width-w*zoom)/2,(canvas.height-h*zoom)/2,w*zoom,h*zoom];
        projection={bounds,rect};
        observe($('#layoutTrial[open] iframe')?.contentDocument);
        ctx.fillStyle='#edf0f4';ctx.fillRect(0,0,canvas.width,canvas.height);
        await source.draw(ctx,bounds,rect);
        if(stopped||paused||generation!==version)return;
        if(sensitive())return pause('出现凭据输入区，已暂停录制。');
        thumb.drawImage(canvas,0,0,mini.width,mini.height);
        const current=thumb.getImageData(0,0,mini.width,mini.height).data;
        let diff=0;
        if(last)for(let k=0;k<current.length;k+=4){
          if(Math.abs(current[k]-last[k])+Math.abs(current[k+1]-last[k+1])+Math.abs(current[k+2]-last[k+2])>22)diff++;
        }
        const change=!last||diff>=5;
        if(change)last=current;
        const image=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.92));
        if(stopped||paused||generation!==version)return;
        if(!image)throw Error('无法处理当前画面。');
        clip.frames.push({image,time:clip.frames.length?now:0,actions,change});actions=0;
        clip.bytes+=image.size;
        if(clip.bytes>=60*1024*1024)return finish('已达到 60 MB 本机缓存上限。');
        timer=setTimeout(tick,Math.max(5,100-(performance.now()-begun)));
      }catch(e){if(!stopped&&!paused)finish(e.message||'录屏已中断。');}
      finally{inFlight=false;if(!stopped&&!paused&&generation!==version)timer=setTimeout(tick,125);}
    }
    function watch(target,type,callback){target.addEventListener(type,callback,{capture:true,signal:abort.signal});}
    let dragging=false;
    function track(e){
      if(e.type==='pointercancel'&&dragging)return;
      if(e.type==='dragend'){
        if(dragging&&!paused)clip.events.push({kind:'break',time:elapsed()});
        dragging=false;return;
      }
      if(e.type==='drop'||e.type==='pointerdown')dragging=false;
      if(e.type==='dragstart')dragging=true;
      if(paused||tray.contains(e.target)||stopped||!projection)return;
      const frame=e.target.ownerDocument?.defaultView?.frameElement;
      const box=frame?.getBoundingClientRect();
      const typing=e.type==='input';
      const target=typing&&e.target.getBoundingClientRect();
      const px=typing?target.left+target.width/2:e.clientX;
      const py=typing?target.top+target.height/2:e.clientY;
      const clientX=box?box.left+px*box.width/frame.clientWidth:px;
      const clientY=box?box.top+py*box.height/frame.clientHeight:py;
      const {bounds,rect}=projection;
      const x=(clientX/innerWidth-bounds.x)/bounds.w,y=(clientY/innerHeight-bounds.y)/bounds.h;
      if(x<0||x>1||y<0||y>1){
        if(clip.events.length&&clip.events.at(-1).kind!=='break')clip.events.push({kind:'break',time:elapsed()});
        return;
      }
      const time=elapsed();
      const kind={pointerdown:'down',pointermove:'move',pointerup:'up',pointercancel:'break',wheel:'scroll',
        dragstart:'move',dragover:'move',drop:'up',input:'input'}[e.type];
      const last=clip.events.at(-1);
      if(last?.kind===kind&&(kind==='move'||kind==='scroll')&&time-last.time<12)return;
      clip.events.push({time,kind,x:(rect[0]+x*rect[2])/canvas.width,y:(rect[1]+y*rect[3])/canvas.height});
      if(kind==='down'||kind==='scroll')actions++;
    }
    const watched=new WeakSet();
    function observe(doc){
      if(!doc||watched.has(doc))return;
      watched.add(doc);
      for(const type of ['pointermove','pointerdown','pointerup','pointercancel','wheel','input','dragstart','dragover','drop','dragend'])watch(doc,type,track);
    }
    observe(document);
    watch(document,'keydown',e=>{
      if((e.metaKey||e.ctrlKey)&&e.shiftKey&&e.code==='Period'){
        e.preventDefault();e.stopImmediatePropagation();finish();return;
      }
      if(!paused&&!e.repeat&&!tray.contains(e.target))actions++;
    });
    watch(document,'visibilitychange',()=>{if(document.hidden)pause('已暂停录屏。');});
    watch(window,'pagehide',()=>finish('',true));
    if(source.track)watch(source.track,'ended',()=>finish('共享已结束。'));
    $('#recordPause').onclick=()=>{
      if(!paused)return pause();
      if(sensitive())return toast('请先关闭凭据输入区。');
      rest+=performance.now()-paused;paused=0;delete tray.dataset.paused;$('#recordPause').textContent='暂停';
      actions=0;last=null;if(!inFlight)tick();
    };
    $('#recordStop').onclick=()=>finish();
    const clock=setInterval(()=>{
      const seconds=Math.floor(elapsed()/1000);
      tray.querySelector('output').textContent=[Math.floor(seconds/60),seconds%60].map(n=>String(n).padStart(2,'0')).join(':');
      if(seconds>=90||performance.now()-start>=175000)finish('已达到本次录屏时限。');
    },250);
    document.body.classList.add('cd-recording');
    tick();
    return finish;
  }

  function setupRecorder(host,tool){
    const button=tool(host,'cdRecord','record','项目录屏',()=>open());
    button.setAttribute('aria-haspopup','dialog');
    if(typeof teachOnly==='function'&&canDo('admin')){
      tool(host,'deskTeach','pointer','操作示教',()=>{if(!recording&&!$('#teachFinish'))teachOnly();});
    }
    const edit=tool(host,'deskClip','cut','剪辑与导出',()=>open());
    edit.disabled=true;edit.title='先录制一段视频';
    const style=document.createElement('style');
    style.textContent=`
      #recordTray{position:fixed;left:50%;top:8px;transform:translateX(-50%);display:flex;gap:8px;align-items:center;
        z-index:2147483000;background:#192535ed;border-radius:18px;padding:5px 10px;color:white;box-shadow:0 5px 12px #00112022;font-size:12px}
      #recordTray i{width:8px;height:8px;border-radius:50%;background:#ff565e}
      #recordTray[data-paused] i{background:#ffc251}
      #recordTray output{font:12px ui-monospace,monospace}
      #recordTray button{border:0;padding:4px 6px;color:white;background:#ffffff24;border-radius:9px;font-size:12px;cursor:pointer}
      #recordTray button:hover{background:#ffffff44}
      .cd-recording #cdRecord{color:#d62e44}
      #cdRecord[data-clip]::after{content:'';position:absolute;bottom:0;border-radius:50%;width:4px;height:4px;background:var(--accent)}
      #cdRecord{position:relative}
      #movieDesk{margin:auto;max-width:none;max-height:94dvh;width:min(450px,96vw);padding:20px;background:var(--surface);
        border:0;color:var(--ink);font-size:13px;line-height:1.5;border-radius:20px;box-shadow:0 26px 90px #11294444;overflow:auto}
      #movieDesk::backdrop{background:#08132661;backdrop-filter:blur(6px)}
      #movieDesk.editor{width:min(1010px,96vw);padding:15px 18px}
      #movieDesk :is(h2,h3,p){margin:0}
      #movieDesk h2{font-size:17px;font-weight:650}
      #movieDesk h3{font-size:13px;font-weight:600}
      #movieDesk p,#movieDesk small{font-size:12px;color:var(--muted);line-height:1.65}
      #movieDesk button,#movieDesk select{font-size:12px;cursor:pointer;white-space:nowrap}
      #movieDesk select{padding:6px;border:0;background:var(--surface-alt);color:inherit;border-radius:8px;min-width:0}
      #movieDesk input{cursor:pointer;accent-color:var(--accent);min-width:0;margin:0}
      #movieDesk input[type=range]{flex:1}
      #movieDesk .mv-options{display:grid;gap:9px;margin:16px 0}
      #movieDesk .mv-options label{padding:12px;background:var(--surface-alt);border-radius:13px;display:flex;align-items:center;gap:10px;cursor:pointer}
      #movieDesk .mv-options label:has(input:checked){box-shadow:0 0 0 1.5px var(--accent) inset}
      #movieDesk .mv-options small{display:block}
      #movieDesk :is(.mv-flex,header,footer){display:flex;align-items:center;gap:10px;flex-wrap:wrap}
      #movieDesk label{display:inline-flex;align-items:center;gap:6px;font-size:12px}
      #movieDesk header{margin-bottom:10px}
      #movieDesk footer{margin-top:12px}
      #movieDesk .mv-end{margin-left:auto}
      #movieDesk .mv-col{display:flex;flex-direction:column;gap:12px;min-width:0}
      #movieDesk .mv-edits{height:0;min-height:124px;flex:1;overflow:auto;display:flex;flex-direction:column;gap:5px}
      #movieDesk .mv-cut{display:flex;align-items:center;gap:6px;background:var(--surface-alt);border-radius:9px;padding:6px}
      #movieDesk .mv-cut button{border:0;background:none;color:var(--ink);font-variant-numeric:tabular-nums;flex:1;text-align:left}
      #movieDesk .mv-cut button small{display:block;font-size:11px}
      #movieDesk .mv-cut [data-mode=cut]{color:var(--bad)}
      #movieDesk .mv-cut select{background:var(--surface)}
      #movieDesk output{font-variant-numeric:tabular-nums;font-size:12px;color:var(--muted)}
      #movieDesk [role=status]{font-size:12px;color:var(--muted);flex:1;min-width:128px}
      #movieDesk a{color:var(--accent);text-underline-offset:3px;font-size:12px}
      #movieDesk .mv-summary{font-weight:500;font-size:12px;padding:4px 9px;background:var(--surface-alt);border-radius:12px}
      #movieDesk [hidden]{display:none!important}
      #movieDesk .mv-side{padding:12px;border-radius:15px;background:var(--surface-alt)}
      #movieDesk .mv-side .mv-col{flex:1}
      #movieDesk .mv-side .mv-cut{background:var(--surface);padding:6px 9px}
      #movieDesk .mv-side .mv-cut button{padding:2px 0}
      #movieDesk .mv-tabs{display:flex;gap:3px;padding:3px;background:color-mix(in srgb,var(--ink) 6%,transparent);border-radius:10px}
      #movieDesk .mv-tabs button{flex:1;color:var(--muted);background:none;border:0;border-radius:8px;padding:6px}
      #movieDesk .mv-tabs [aria-pressed=true]{color:var(--ink);font-weight:600;background:var(--surface);box-shadow:0 1px 3px #18264810}
      #movieDesk .mv-shot:has([aria-current=true]){background:color-mix(in srgb,var(--accent) 13%,var(--surface))}
      #movieDesk .mv-shot [aria-current=true]{color:var(--accent);font-weight:600}
      #movieDesk .mv-shot button{min-width:0;overflow:hidden}
      #movieDesk .mv-shot :is(span,small){display:block;text-overflow:ellipsis;overflow:hidden}
      #movieDesk .mv-shot input{appearance:none;width:28px;height:17px;border-radius:10px;flex:none;padding:2px;background:color-mix(in srgb,var(--muted) 35%,transparent)}
      #movieDesk .mv-shot input:checked{background:var(--accent)}
      #movieDesk .mv-shot input::before{content:'';display:block;width:13px;height:13px;border-radius:50%;background:white;box-shadow:0 1px 3px #0002}
      #movieDesk .mv-shot input:checked::before{transform:translateX(11px)}
      #movieDesk .mv-shot input:disabled{opacity:.5}
      #movieDesk .mv-shot output{font-size:11px}
      #movieDesk .mv-adjust label{display:flex;gap:8px}
      #movieDesk .mv-adjust input[type=text]{margin-top:9px;box-sizing:border-box;width:100%;padding:7px 10px;border:0;border-radius:9px;background:var(--surface);color:var(--ink);cursor:text;font-size:12px}
      #movieDesk .mv-track{position:relative;background:var(--surface-alt);border-radius:7px;height:26px;cursor:pointer;touch-action:none}
      #movieDesk .mv-rail{position:absolute;inset:0;overflow:hidden}
      #movieDesk .mv-rail button{position:absolute;top:1px;bottom:1px;color:var(--accent);background:color-mix(in srgb,var(--accent) 14%,var(--surface));border:0;border-radius:6px;padding:0 3px;font-size:11px;overflow:hidden;min-width:0;text-overflow:ellipsis}
      #movieDesk .mv-rail button[aria-current=true]{color:white;background:var(--accent)}
      #movieDesk .mv-rail button[data-off=true]{opacity:.48}
      #movieDesk .mv-track i{position:absolute;top:-4px;bottom:-2px;left:0;width:2px;background:#ff523d;pointer-events:none}
      #movieDesk .mv-track i:before{content:'';position:absolute;background:inherit;width:9px;height:8px;left:-3.5px;border-radius:2px 2px 5px 5px}
      #movieDesk .mv-actions{display:flex;align-items:center;gap:8px}
      #movieDesk .mv-actions .btn{display:inline-flex;gap:6px;align-items:center;justify-content:center;height:32px;border-radius:10px;padding:0 13px}
      #movieDesk #movieClose{flex:none}
      #movieDesk .mv-grid{display:grid;grid-template-columns:60px minmax(0,1fr);gap:14px}
      #movieDesk.detailed{width:min(1180px,96vw)}
      #movieDesk.detailed .mv-grid{grid-template-columns:60px minmax(0,1fr) 270px}
      #movieDesk nav{display:flex;flex-direction:column;gap:8px}
      #movieDesk .mv-tool{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:4px;min-height:57px;line-height:1.3;
        font-size:11px;font-weight:500;color:var(--muted);background:transparent;border:0;border-radius:12px;padding:6px 4px}
      #movieDesk .mv-tool:hover{background:var(--surface-alt);color:var(--ink)}
      #movieDesk .mv-tool:is([aria-pressed=true],[aria-expanded=true]){color:var(--accent);background:color-mix(in srgb,var(--accent) 13%,var(--surface))}
      #movieDesk #movieTheme{min-height:38px;width:44px;font-size:10px;gap:1px;padding:3px}
      #movieDesk #movieAgain{margin-top:auto}
      #movieDesk .mv-main{justify-content:center;align-self:start}
      #movieDesk .mv-main>canvas{background:#111824;width:100%;height:auto;max-height:60dvh;object-fit:contain;display:block;border-radius:12px}
      #movieDesk:has(#movieRange:not([hidden])) .mv-main>canvas{max-height:calc(60dvh - 60px)}
      #movieDesk .mv-playbar{flex-wrap:nowrap;gap:14px}
      #movieDesk #moviePlay{flex:none;width:32px;height:32px;display:grid;place-items:center;border-radius:50%;border:0;background:var(--ink);color:var(--surface)}
      #movieDesk #moviePlay svg{fill:currentColor}
      #movieDesk #movieTime{white-space:nowrap;font-variant-numeric:tabular-nums}
      #movieDesk .mv-trim{margin:2px 0 7px;position:relative;height:42px;overflow:hidden;border-radius:8px;background:var(--surface-alt)}
      #movieDesk .mv-trim canvas{width:100%;height:100%;opacity:.8}
      #movieDesk .mv-trim i{position:absolute;inset:0;border:2px solid var(--accent);border-radius:8px;box-shadow:0 0 0 1200px #07122180;pointer-events:none}
      #movieDesk .mv-trim input{position:absolute;inset:0;appearance:none;background:none;pointer-events:none;width:100%;height:100%;border:none;padding:0}
      #movieDesk .mv-trim input::-webkit-slider-thumb{appearance:none;pointer-events:auto;cursor:ew-resize;height:42px;width:16px;border-radius:6px;background:linear-gradient(white,white) center/2px 16px no-repeat var(--accent)}
      #movieDesk .mv-trim input::-moz-range-thumb{pointer-events:auto;cursor:ew-resize;height:42px;width:16px;border:0;border-radius:6px;background:linear-gradient(white,white) center/2px 16px no-repeat var(--accent)}
      #movieDesk #movieUntrim{padding:4px 9px}
      #movieDesk #movieSettings label{cursor:pointer}
      #movieDesk #movieDiscard{color:var(--bad)}
      #movieDesk #movieSave{background:var(--accent);color:var(--accent-contrast);text-decoration:none;border-radius:10px;padding:7px 14px}
      #movieDesk.editor footer:has([role=status]:empty){display:none}
      @media(max-width:850px){
        #movieDesk.detailed .mv-grid{grid-template-columns:60px minmax(0,1fr)}
        #movieDesk .mv-side{grid-column:2}
        #movieDesk.detailed .mv-main>canvas{max-height:36dvh}
      }
      @media(max-width:620px){
        #movieDesk.editor{padding:12px}
        #movieDesk.editor .mv-grid{grid-template-columns:minmax(0,1fr);gap:10px}
        #movieDesk.editor nav{flex-direction:row;justify-content:space-evenly;gap:3px}
        #movieDesk.editor nav button{flex:1;min-height:48px;gap:2px}
        #movieDesk .mv-side{grid-column:auto}
        #movieDesk.editor header{gap:5px}
        #movieDesk .mv-summary{order:1;flex-basis:100%;background:transparent;padding:0}
        #movieDesk .mv-actions{gap:3px}
        #movieDesk .mv-actions .btn{padding:0 8px;font-size:11px}
        #movieDesk .mv-actions .btn svg,#movieDesk #movieRange small{display:none}
        #movieDesk .mv-col{gap:9px}
        #movieDesk .mv-playbar{gap:7px}
        #movieDesk #movieTime{font-size:11px}
        #movieDesk h2{font-size:15px}
      }
    `;
    document.head.append(style);
    let clip,recording=false,stop,disposed=false;
    function open(retry=false){
      if(recording){stop?.();return;}
      if($('#teachFinish'))return;
      if($('#movieDesk'))return;
      const dlg=document.createElement('dialog');dlg.id='movieDesk';dlg.dataset.cdSurface='floating';
      dlg.setAttribute('aria-labelledby','movieTitle');document.body.append(dlg);
      dlg.addEventListener('close',()=>dlg.remove(),{once:true});
      if(clip&&retry!==true){
        editRecording(dlg,clip,()=>{clip=null;delete button.dataset.clip;edit.disabled=true;edit.title='先录制一段视频';},()=>open(true));
        dlg.showModal();return;
      }
      const native=!!window.webkit?.messageHandlers?.canvasRecorder;
      const separate=native&&project?.dedicated;
      const available=!separate&&(native||!!(navigator.mediaDevices?.getDisplayMedia&&navigator.mediaDevices?.setCaptureHandleConfig));
      dlg.innerHTML=`<header><h2 id="movieTitle">项目录屏</h2><button class="icon-btn mv-end" id="movieClose" aria-label="关闭">${glyph('close')}</button></header>
        ${available?`<p>录完自动聚焦、压缩停顿，可直接导出 GIF 或视频。</p>
        <div class="mv-options">
        <label><input type="radio" name="range" value="project" checked><span><b>只录项目</b><small>跟随画布范围，适合演示最终效果</small></span></label>
        <label><input type="radio" name="range" value="studio"><span><b>搭建工作区</b><small>包含侧栏、工具和弹窗，隐藏顶部工具条</small></span></label></div>
        <p>${native?'只记录当前窗口内选定的区域。':'授权时只选当前标签页。'}录屏不含声音。请避开敏感信息，分享前核对画面。最多 90 秒或 60 MB，关闭页面后清除。</p>
        <footer><span role="status">结束快捷键　⌘ / Ctrl + Shift + .</span><button class="btn primary" id="movieStart">开始录制</button></footer>`:
        separate?`<p>此窗口使用独立端口。请先保存未完成的编辑，再从项目中心打开同一项目进行录屏。</p>
          <footer><a class="btn mv-end" target="_blank" rel="noopener" href="${esc(project.home+'p/'+project.id+'/edit')}">从项目中心打开</a></footer>`:
        `<p>此窗口不支持单独录制项目。请在本机 Chrome 或 Edge 中打开下方地址，再点「项目录屏」。未保存的编辑请先保存。</p>
          <div class="mv-options"><input readonly aria-label="本机搭建地址" value="${esc(location.origin+location.pathname)}"></div>
          <footer><button class="btn mv-end" id="copyMovieURL">复制搭建地址</button></footer>`}`;
      if(typeof teachOnly==='function'&&canDo('admin')){
        const group=document.createElement('div');group.className='mv-flex';group.style.marginTop='12px';
        const teach=act('操作示教',()=>{dlg.close();teachOnly();});
        teach.id='teachStart';
        group.append(teach,act('我的示教',()=>{dlg.close();return demoLibrary();}));
        if(available){
          const sync=document.createElement('label');sync.className='mv-flex mv-end';
          sync.innerHTML='<input type="checkbox" id="movieTeach">录屏时同时示教';
          group.append(sync);
        }
        dlg.append(group);
      }
      $('#movieClose').onclick=()=>dlg.close();
      dlg.showModal();
      if(separate)return;
      if(!available){
        $('#copyMovieURL').onclick=async()=>{
          try{await navigator.clipboard.writeText(location.origin+location.pathname);$('#copyMovieURL').textContent='已复制';}
          catch{dlg.querySelector('input').select();}
        };
        return;
      }
      $('#movieStart').onclick=async e=>{
        const start=e.currentTarget,projectOnly=dlg.querySelector('input:checked').value==='project';
        const teach=dlg.querySelector('#movieTeach')?.checked;
        let source;
        start.disabled=true;
        try{
          recordBounds(projectOnly);
          source=await recordSource();
          if(!dlg.open||disposed){source.close();return;}
          dlg.close();recording=true;
          // A newly shared tab may still hold the setup sheet in the first video frame.
          await new Promise(r=>setTimeout(r,300));
          if(disposed||document.hidden){source.close();recording=false;return;}
          const lesson=teach?watchDemonstration():null;
          stop=beginTake(source,projectOnly,async(take,message,leave)=>{
            recording=false;stop=null;
            if(lesson){
              try{
                const demo=await lesson();
                if(take&&!leave)take.demo=demo;
              }catch(err){if(!leave)toast(err.message);}
            }
            if(leave)return;
            if(!take){toast(message||'没有录到画面。');return;}
            clip=take;clip.message=message;button.dataset.clip='yes';edit.disabled=false;edit.title='剪辑与导出';
            requestAnimationFrame(()=>{if(!disposed)open();});
          });
        }catch(error){
          source?.close();start.disabled=false;recording=false;
          const msg=error.name==='NotAllowedError'?'未授权录制，请只选择当前标签页。':error.message||'录屏不可用。';
          if(dlg.open)dlg.querySelector('[role=status]').textContent=msg;else toast(msg);
        }
      };
    }
    window.addEventListener('pagehide',()=>{disposed=true;clip=null;delete button.dataset.clip;$('#movieDesk')?.close();});
    window.addEventListener('pageshow',()=>{disposed=false;});
  }

  function editRecording(dlg,clip,discard,retake){
    const track=movieTrack(clip),segments=recordParts(clip,track),type=movieFormat(),end=clip.length;
    const fmt=ms=>(ms/1000).toFixed(1);
    const ai=!!project&&canDo('admin')&&typeof insight==='function';
    const defaults=()=>({start:0,end,pointer:true,ring:true,smart:true,auto:true,captions:false,repeat:true,size:clip.width,selected:0,
      shots:track.shots.map(s=>({zoom:Math.min(Math.floor(s.limit*20)/20,s.kind==='drag'?1.6:1.8),enabled:true,
        caption:s.kind==='drag'?'拖动调整':s.kind==='input'?'输入内容':s.kind==='scroll'?'滚动查看':s.name==='连续点击'?'连续点击':'点击选择'})),
      parts:segments.map(()=>''),provider:ai?aiDefaults().provider:'cli'});
    let state=clip.edits||defaults();
    const sizes=[...new Set([720,1080,clip.width].map(w=>Math.min(w,clip.width)))];
    dlg.classList.add('editor');
    const scissors='<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M8 8l12 12M8 16 20 4"/></svg>';
    dlg.innerHTML=`<header><h2 id="movieTitle">录屏预览</h2><span class="mv-summary"></span>
      <div class="mv-actions mv-end">
        <button id="movieTheme" class="mv-tool"></button>
        <button class="btn" id="movieGIF">${glyph('export',15)} GIF</button>
        <button class="btn primary" id="movieVideo" title="导出视频　⌘ / Ctrl + E" ${type?'':'hidden'}>${glyph('export',15)} 导出 ${type?.includes('mp4')?'MP4':'WebM'}</button>
        <button class="icon-btn" id="movieClose" aria-label="收起剪辑" title="收起剪辑">${glyph('close')}</button>
      </div></header>
      <div class="mv-grid">
        <nav aria-label="录屏工具">
          <button class="mv-tool" id="movieAuto" title="自动聚焦操作区域，缩短静止等待">${glyph('bolt',19)}自动剪辑</button>
          <button class="mv-tool" id="movieTrim" aria-expanded="false" aria-controls="movieRange">${scissors}裁剪</button>
          <button class="mv-tool" id="movieMore" aria-expanded="false" aria-controls="movieDetail">${glyph('tune',19)}更多</button>
          <button class="mv-tool" id="movieAgain" title="重新录制">${glyph('refresh',18)}重录</button>
        </nav>
        <div class="mv-col mv-main">
          <canvas width="${clip.width}" height="${clip.height}" aria-label="录屏预览"></canvas>
          <div class="mv-flex mv-playbar"><button id="moviePlay" autofocus aria-label="播放"></button>
            <input id="movieSeek" type="range" min="0" step="1" aria-label="预览进度"><output id="movieTime"></output></div>
          <div id="movieRange" hidden>
            <div class="mv-trim">
              <canvas width="960" height="48" aria-hidden="true"></canvas><i></i>
              <input name="start" type="range" min="0" max="${end}" step="1" aria-label="裁剪起点">
              <input name="end" type="range" min="0" max="${end}" step="1" aria-label="裁剪终点">
            </div>
            <div class="mv-flex"><output></output><small>拖动两端保留需要的部分</small>
              <button class="btn xs mv-end" id="movieUntrim">恢复全长</button></div>
          </div>
          <div class="mv-track" aria-label="镜头时间线" hidden><div class="mv-rail"></div><i></i></div>
        </div>
        <div class="mv-col mv-side" id="movieDetail" hidden>
        <div class="mv-tabs"><button data-panel="shots">镜头 · ${track.shots.length}</button><button data-panel="parts">片段 · ${segments.length}</button><button data-panel="settings">设置</button></div>
        <div class="mv-col" id="movieShots">
          <div class="mv-tabs"><button id="movieOriginal">原始画面</button><button id="movieFocus">自动聚焦</button></div>
          <div class="mv-edits">${track.shots.map((s,i)=>`<div class="mv-cut mv-shot">
            <button data-shot="${i}"><span>${i+1}　${s.name}</span><small>${fmt(s.start)} 秒</small></button>
            <output></output><input type="checkbox" role="switch" aria-label="启用镜头 ${i+1}" data-enable="${i}"></div>`).join('')||
            '<p>没有检测到项目内的点击、滚动或输入。可在「片段」调整时长。</p>'}</div>
          <div class="mv-adjust" ${track.shots.length?'':'hidden'}>
            <label><span id="movieScale"></span><input name="zoom" type="range" min="1" max="2.4" step="0.05"><output></output></label>
            <input type="text" name="caption" aria-label="当前镜头字幕" placeholder="输入当前镜头字幕" maxlength="24" autocomplete="off">
          </div>
        </div>
        <div class="mv-col" id="movieParts" hidden>
        <small>点击时间查看原片，手动可跳过或加速</small>
        <div class="mv-edits">${segments.map((s,i)=>`<div class="mv-cut">
          <button data-seek="${i}">${fmt(i*2000)} – ${fmt(i*2000+s.duration)} 秒<small>${s.actions?'有操作':'无操作'} · ${s.changes} 次画面变化</small></button>
          <select aria-label="片段 ${i+1}" data-index="${i}"><option value="">保留</option><option value="fast">2 倍速</option><option value="cut">跳过</option></select></div>`).join('')}</div>
        </div>
        <div class="mv-col" id="movieSettings" hidden>
          <label><input type="checkbox" name="smart">压缩停顿</label>
          <label><input type="checkbox" name="pointer">显示指针</label>
          <label><input type="checkbox" name="ring">点击反馈</label>
          <label><input type="checkbox" name="captions">操作字幕</label>
          <label><input type="checkbox" name="repeat">GIF 循环</label>
          <label>导出宽度<select class="mv-end" name="size">${options(sizes.map(s=>[s,s+' px']),state.size)}</select></label>
          <div class="mv-flex"><button class="btn xs" id="movieReset">还原原片</button><button class="btn xs mv-end" id="movieDiscard">丢弃录屏</button></div>
        </div>
        ${ai?`<div class="mv-flex"><select name="provider" aria-label="剪辑模型">${options([['cli','本机 CLI'],['api','模型 API']],state.provider)}</select>
          <button class="btn xs mv-end" id="movieAI">AI 剪辑建议</button></div><p>仅发送时长、次数和动作类型。画面、文字及坐标留在本机。</p>`:'<p>本机处理，不上传录屏。建项并连接模型后可用 AI 剪辑建议。</p>'}
        </div>
      </div>
      <footer><span role="status"></span><button class="btn" id="movieAbort" hidden>停止导出</button>
        <a id="movieSave" hidden>保存文件</a></footer>`;
    const q=s=>dlg.querySelector(s),all=s=>dlg.querySelectorAll(s),input=k=>q(`[name="${k}"]`);
    const output=q('[role=status]'),play=q('#moviePlay'),seek=q('#movieSeek'),save=q('#movieSave');
    const display=q('canvas').getContext('2d',{alpha:false});
    let frames=[],length=0,playhead=0,timer,revision=0,job,file,rendering=false,pending;
    const clearFile=()=>{
      if(file)URL.revokeObjectURL(file);
      file=null;save.hidden=true;save.removeAttribute('href');
    };
    function playIcon(playing){
      play.setAttribute('aria-label',playing?'暂停':'播放');
      play.innerHTML=playing?'<svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 2h4v12H3zm6 0h4v12H9z"/></svg>':glyph('run',16);
    }
    function halt(){cancelAnimationFrame(timer);timer=0;playIcon(false);}
    function clean(){halt();job?.abort();pending=null;clearFile();}
    dlg.addEventListener('close',clean,{once:true});
    dlg.oncancel=e=>{if(job){e.preventDefault();job.abort();}};
    if(typeof demoLibrary==='function'&&canDo('admin')){
      const teach=act(clip.demo?'示教结果':'我的示教',()=>{
        dlg.close();
        return clip.demo?demoReview(clip.demo.spec,clip.demo.params):demoLibrary();
      });
      teach.id='movieDemo';
      if(clip.demo)q('#movieTitle').after(teach);
      else q('#movieSettings').append(teach);
    }
    q('#movieClose').onclick=()=>dlg.close();
    q('#movieDiscard').onclick=()=>{
      if(confirm('丢弃本次录屏？已下载的文件不受影响。')){discard();dlg.close();}
    };
    async function paint(frame){
      pending=frame;
      if(rendering)return;
      rendering=true;
      try{
        while(pending){
          const next=pending;pending=null;
          await moviePaint(display,next,state.pointer);
        }
      }catch{output.textContent='预览失败，请重试。';}finally{rendering=false;}
    }
    function themeLabel(){
      const dark=document.documentElement.dataset.theme==='dark',label=dark?'日间':'夜间';
      q('#movieTheme').innerHTML=glyph(dark?'sun':'moon')+label;
      q('#movieTheme').title='切换到'+label+'模式';
    }
    themeLabel();
    q('#movieTheme').onclick=()=>{$('#themeBtn').click();themeLabel();};
    q('#movieAgain').onclick=()=>{
      if(!confirm('重新录制？新录屏完成后会替换当前录屏。'))return;
      dlg.addEventListener('close',retake,{once:true});dlg.close();
    };
    q('#movieAuto').onclick=()=>{
      state.auto=state.smart=!(state.auto&&state.smart);
      refresh(state.auto?'已开启自动聚焦和停顿压缩。':'已关闭自动聚焦和停顿压缩，保留手动剪辑。');
    };
    async function thumbnails(){
      const canvas=q('.mv-trim canvas'),ctx=canvas.getContext('2d');
      for(let i=0;i<12&&dlg.isConnected;i++){
        const frame=clip.frames.find(f=>f.time>=i*end/12)||clip.frames.at(-1);
        const image=await createImageBitmap(frame.image);
        try{ctx.drawImage(image,i*80,0,80,48);}finally{image.close();}
      }
    }
    function tools(which){
      const more=which==='more',trim=which==='trim';
      q('#movieMore').setAttribute('aria-expanded',more);
      q('#movieTrim').setAttribute('aria-expanded',trim);
      q('#movieDetail').hidden=!more;
      q('.mv-track').hidden=!more||!timeline.shots.length;
      q('#movieRange').hidden=!trim;
      dlg.classList.toggle('detailed',more);
      if(trim&&!q('#movieRange').dataset.loaded){
        q('#movieRange').dataset.loaded='yes';
        thumbnails().catch(()=>{q('.mv-trim canvas').hidden=true;});
      }
    }
    q('#movieMore').onclick=()=>tools(q('#movieDetail').hidden?'more':'');
    q('#movieTrim').onclick=()=>tools(q('#movieRange').hidden?'trim':'');
    q('#movieUntrim').onclick=()=>{state.start=0;state.end=end;refresh();show(0);};
    let timeline;
    function panel(key){
      all('[data-panel]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.panel===key));
      q('#movieShots').hidden=key!=='shots';
      q('#movieParts').hidden=key!=='parts';
      q('#movieSettings').hidden=key!=='settings';
    }
    function select(id,reveal=false){
      if(!track.shots.length)return;
      state.selected=id;
      const edit=state.shots[id],shot=track.shots[id];
      all('[data-shot],[data-marker]').forEach(el=>el.setAttribute('aria-current',+(el.dataset.shot??el.dataset.marker)===id));
      q('#movieScale').textContent=`镜头 ${id+1}`;
      input('zoom').max=Math.floor(shot.limit*20)/20;
      input('zoom').value=edit.zoom;
      input('zoom').nextElementSibling.value=edit.zoom.toFixed(2)+'×';
      input('zoom').disabled=!state.auto||!edit.enabled||shot.limit<1.05;
      if(document.activeElement!==input('caption'))input('caption').value=edit.caption;
      if(reveal){
        const row=q(`[data-shot="${id}"]`).parentNode,list=row.parentNode;
        const item=row.getBoundingClientRect(),box=list.getBoundingClientRect();
        if(item.top<box.top||item.bottom>box.bottom)list.scrollTop+=item.top-box.top-(box.height-item.height)/2;
      }
    }
    function chapter(id){
      halt();panel('shots');
      const s=timeline.shots.find(s=>s.id===id);
      if(s)show(Math.min(length,(s.start+s.end)/2+45));
      else output.textContent='该镜头已被裁剪，可在片段中恢复或调整起止点。';
      select(id,true);
    }
    function rail(){
      const list=timeline.shots;
      q('.mv-rail').innerHTML=list.map(({id,start,end,enabled},i)=>{
        const until=Math.min(length,list[i+1]?.start??length,end+1150),width=(until-start)/length*100;
        const label=`镜头 ${id+1} · ${track.shots[id].name}`;
        return `<button aria-label="${label}" title="${label}" data-marker="${id}" data-off="${!enabled}" style="left:${start/length*100}%;width:${width}%">${width>7?label:width>2?id+1:''}</button>`;
      }).join('');
      all('[data-marker]').forEach(el=>el.onclick=()=>chapter(+el.dataset.marker));
    }
    all('[data-panel]').forEach(el=>el.onclick=()=>panel(el.dataset.panel));
    all('[data-shot]').forEach(el=>el.onclick=()=>chapter(+el.dataset.shot));
    all('[data-enable]').forEach(el=>el.onchange=()=>{
      const id=+el.dataset.enable;
      state.shots[id].enabled=el.checked;
      refresh();chapter(id);
    });
    const strip=q('.mv-track');
    let grip;
    strip.onpointerdown=e=>{
      if(!job&&e.button===0)grip=e.clientX;
    };
    strip.onpointermove=e=>{
      if(grip==null||!e.buttons||job)return;
      if(Math.abs(grip-e.clientX)<4&&!strip.hasPointerCapture(e.pointerId))return;
      strip.setPointerCapture(e.pointerId);
      const box=strip.getBoundingClientRect();
      halt();show(length*(e.clientX-box.left)/box.width);
    };
    strip.onpointerup=strip.onpointercancel=()=>{grip=null;};
    strip.onclick=e=>{
      if(job)return;
      if(e.target.closest('button'))return;
      const box=e.currentTarget.getBoundingClientRect();
      halt();show(length*(e.clientX-box.left)/box.width);
    };
    q('#movieOriginal').onclick=()=>{state.auto=false;refresh();};
    q('#movieFocus').onclick=()=>{state.auto=true;refresh();};
    input('zoom').oninput=()=>{
      state.shots[state.selected].zoom=input('zoom').valueAsNumber;
      refresh();
    };
    input('caption').oninput=()=>{
      state.shots[state.selected].caption=input('caption').value;
      state.captions=true;refresh();
    };
    function exportShortcut(e){
      if(!dlg.open||e.code!=='KeyE'||!(e.metaKey||e.ctrlKey)||e.shiftKey||e.altKey||
          e.target.closest?.('input:not([type=range]),select,textarea,[contenteditable]'))return;
      e.preventDefault();e.stopPropagation();
      if(!e.repeat)encode(!!type);
    }
    window.addEventListener('keydown',exportShortcut,true);
    dlg.addEventListener('close',()=>window.removeEventListener('keydown',exportShortcut,true),{once:true});
    dlg.addEventListener('keydown',e=>{
      if(job||e.target.closest('select,textarea'))return;
      if(e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input'))return;
      if(e.key===' '&&!e.target.closest('button,a')){e.preventDefault();play.click();}
      if(!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();halt();
      const i=frames.findIndex(f=>f.until>playhead);
      show(e.key==='ArrowLeft'?i<0?frames.at(-2)?.until||0:frames[i-2]?.until||0:i<0?length:frames[i].until);
    });
    panel(track.shots.length?'shots':'parts');
    function show(ms,follow=true){
      playhead=Math.min(length,Math.max(0,ms));seek.value=playhead;
      q('#movieTime').textContent=`${fmt(playhead)} / ${fmt(length)} 秒`;
      const f=frames.find(f=>f.until>playhead)||frames.at(-1);
      q('.mv-track i').style.left=(length?playhead/length*100:0)+'%';
      if(follow&&timeline.shots.length){
        const shot=timeline.shots.findLast(s=>s.start<=playhead)||timeline.shots[0];
        if(shot.id!==state.selected)select(shot.id,true);
      }
      if(f)paint(f);else display.clearRect(0,0,clip.width,clip.height);
      return f;
    }
    function refresh(note=''){
      revision++;clip.edits=state;
      halt();clearFile();
      const anchor=playhead>=length&&length?end:frames.find(f=>f.until>playhead)?.time??state.start;
      timeline=movieTimeline(clip,track,state);
      ({frames,length}=timeline);
      rail();
      q('#movieOriginal').setAttribute('aria-pressed',!state.auto);
      q('#movieFocus').setAttribute('aria-pressed',state.auto);
      all('[data-enable]').forEach(el=>{
        const edit=state.shots[+el.dataset.enable];
        el.checked=edit.enabled;el.disabled=!state.auto;
        const id=+el.dataset.enable,row=el.parentElement;
        const shot=timeline.shots.find(s=>s.id===id);
        row.querySelector('small').textContent=shot?`${fmt(shot.start)} 秒 · ${track.shots[id].name}`:'已裁剪';
        const title=edit.caption||track.shots[id].name;
        row.querySelector('span').textContent=`${id+1}　${title}`;
        row.querySelector('button').title=title;
        el.previousElementSibling.value=edit.enabled?edit.zoom.toFixed(2)+'×':'关闭';
      });
      select(state.selected);
      q('#movieAuto').setAttribute('aria-pressed',state.smart&&state.auto);
      q('.mv-track').hidden=q('#movieDetail').hidden||!timeline.shots.length;
      q('#movieRange output').value=`${fmt(state.start)} – ${fmt(state.end)} 秒`;
      q('#movieUntrim').disabled=!state.start&&state.end===end;
      const box=q('.mv-trim i');
      const edge=t=>`calc(${t/end*100}% - ${t/end*16}px)`;
      box.style.left=edge(state.start);box.style.right=edge(end-state.end);
      for(const k of ['start','end']){
        input(k).value=state[k];
      }
      for(const k of ['smart','pointer','ring','captions','repeat'])input(k).checked=state[k];
      input('size').value=state.size;
      all('[data-index]').forEach(el=>{el.dataset.mode=el.value=state.parts[+el.dataset.index];});
      seek.max=Math.ceil(length);q('.mv-summary').textContent=`原片 ${recordSeconds(end)} → ${recordSeconds(length)}`;
      for(const el of [play,seek,q('#movieGIF'),q('#movieVideo')])el.disabled=!length;
      output.textContent=!length?'请至少保留一个片段。':note;
      show(timeline.at(anchor),false);
    }
    function busy(on){
      for(const el of all('button,select,input'))el.disabled=on;
      if(!on){
        select(state.selected);
        q('#movieUntrim').disabled=!state.start&&state.end===end;
        all('[data-enable]').forEach(el=>el.disabled=!state.auto);
      }
      q('#movieAbort').disabled=false;q('#movieAbort').hidden=!on;
    }
    play.onclick=()=>{
      if(timer)return halt();
      playIcon(true);
      const start=performance.now()-(playhead>=length?0:playhead);
      let last;
      function step(){
        const t=performance.now()-start;
        if(!last||last.until<=t)last=show(t);
        else {playhead=t;seek.value=t;q('#movieTime').textContent=`${fmt(t)} / ${fmt(length)} 秒`;}
        if(t>=length)return halt();
        timer=requestAnimationFrame(step);
      }
      step();
    };
    seek.oninput=()=>{halt();show(seek.valueAsNumber);};
    for(const k of ['start','end'])input(k).oninput=()=>{
      const t=input(k).valueAsNumber;
      state[k]=k==='start'?Math.min(t,state.end-200):Math.max(t,state.start+200);
      refresh();show(k==='end'?length:0);
    };
    for(const k of ['smart','pointer','ring','captions','repeat'])input(k).onchange=()=>{state[k]=input(k).checked;refresh();};
    input('size').onchange=()=>{state.size=+input('size').value;refresh();};
    all('[data-index]').forEach(el=>el.onchange=()=>{state.parts[+el.dataset.index]=el.value;refresh();});
    all('[data-seek]').forEach(el=>el.onclick=()=>{
      halt();
      const at=2000*Number(el.dataset.seek);
      paint(clip.frames.find(f=>f.time>=at)||clip.frames.at(-1));
      q('#movieTime').textContent='原片 '+recordSeconds(at);
    });
    q('#movieReset').onclick=()=>{state={...defaults(),smart:false,auto:false,ring:false};refresh('已还原原始画面、时长与所有片段。');show(0);};
    if(ai)q('#movieAI').onclick=async()=>{
      const provider=input('provider').value;
      if(!confirm(`发送 ${segments.length} 段时长、操作次数、画面变化次数与镜头动作类型至${provider==='cli'?'本机 CLI':'已配置的模型 API'}？建议会替换分段选择、为未改过的镜头添加字幕。不会发送画面、文字或坐标。`))return;
      const generation=revision;
      const action=q('#movieAI');action.disabled=true;halt();state.provider=provider;
      output.textContent='正在分析匿名片段摘要…';
      try{
        const shots=track.shots.slice(0,120).map(s=>({kind:s.kind,taps:Math.min(255,s.taps)}));
        const advice=await insight('movie',{segments,shots,confirmed:true,provider,cliModel:aiCLIModel(provider)});
        if(!dlg.open||job||generation!==revision)return;
        let added=0;
        const initial=defaults();
        advice.captions?.forEach((caption,i)=>{
          if(caption&&state.shots[i]?.caption===initial.shots[i]?.caption){
            state.shots[i].caption=caption;added++;
          }
        });
        if(added)state.captions=true;
        state.parts=segments.map((s,i)=>s.actions?'':advice.cut.includes(i+1)?'cut':advice.fast.includes(i+1)?'fast':'');
        refresh(`建议跳过 ${advice.cut.length} 段、加速 ${advice.fast.length} 段，新增 ${added} 条字幕，请播放核对。`);
      }catch(e){if(generation===revision&&!job)output.textContent=e.message;}
      finally{if(!job)action.disabled=false;}
    };
    async function encode(video){
      if(job||!length)return;
      halt();clearFile();busy(true);revision++;
      const canvas=document.createElement('canvas');canvas.width=state.size;
      canvas.height=Math.max(2,2*Math.round(clip.height*state.size/clip.width/2));
      const ctx=canvas.getContext('2d',{alpha:false,willReadFrequently:!video});
      ctx.imageSmoothingQuality='high';
      const progress=n=>output.textContent=`正在本机导出 ${Math.floor(n*100)}%${video?' · 请保持窗口可见':''}`;
      job=new AbortController();progress(0);
      try{
        const fn=video?movieVideo:movieGif;
        const blob=await fn(ctx,frames,state.pointer,progress,job.signal,state.repeat);
        job.signal.throwIfAborted();
        const ext=blob.type.split('/')[1];
        file=URL.createObjectURL(blob);save.download='CanvasDesk-'+Date.now()+'.'+ext;
        save.href=file;save.textContent='保存 '+ext.toUpperCase();save.hidden=false;
        output.textContent=`${canvas.width} × ${canvas.height} · ${(blob.size/1048576).toFixed(2)} MB · 未开始下载时可点右侧保存`;
        save.click();
      }catch(e){output.textContent=job.signal.aborted?'已取消导出，原片仍在。':e.message;}
      finally{
        job=null;busy(false);canvas.width=1;
        if(dlg.open)(save.hidden?play:save).focus({preventScroll:true});
      }
    }
    q('#movieAbort').onclick=()=>job?.abort();
    q('#movieVideo').onclick=()=>encode(true);
    q('#movieGIF').onclick=()=>encode(false);
    refresh(clip.message);
  }
