(()=>{
'use strict';
const $=id=>document.getElementById(id);
const pack=JSON.parse($('demoData').textContent);
const video=document.querySelector('video')||lessonPlayer($('scene'),pack.timing);
const chapters=[
 ['create','创建项目','从一张空白画布开始','plus',[
   [0,'新建项目','点左上角项目名，进入项目中心，选择「新建项目」。'],
   [2.14,'使用示例数据','选数据工作台和 SQLite，勾选「填入工作台示例数据」再创建。'],
   [6.74,'添加空白画布','点「页面管理 → 新建画布」，命名为「项目跟踪」，选空白自由画布。']
 ],'CanvasDesk 是一款 AI 辅助的低代码应用搭建工具。跟着这 8 步，用示例数据做一张能搜索、能算余额的项目台账。蓝色标出操作位置，虚线表示拖动路径。'],
 ['drop','拖放积木','把表格拖到画布上','blocks',[
   [0,'选择表格','从左侧打开「页面管理 → 积木库」，在右侧选「展示 → 数据表格」。'],
   [1.87,'选择数据源','点右上角「选择连接」，选通用项目台账。'],
   [3.51,'拖入并换样式','把右侧「加入画布」拖到空白处，再从「样式与交互」拖一种样式到表格。']
 ],'同样的拖放手势也可用于已挂载的动效。拖入时松开鼠标的位置决定了目标。'],
 ['move','调整布局','把工具栏放到表格上方','move',[
   [0,'调整高度','向上拖表格底边，把下方空间留给工具栏。'],
   [1.99,'加一个工具栏','点「组合 → 交互与流程 → 交互工具栏」，加入画布后按 Esc。'],
   [4.78,'贴边排列','拖工具栏左上角把手到表格上沿中央，选择「贴边组合为一体」。']
 ],'若只想移动位置，可选「仅调整顺序」。本例保留组合，稍后会连同搜索框一起复用。'],
 ['fields','配置字段','让常用字段一直可见','columns',[
   [0,'打开字段排版','在表格右上角点「字段排版」，找到普通列。'],
   [2,'隐藏不常用的列','取消勾选「负责主体」。隐藏列会保留原始数据。'],
   [3.83,'冻结计划规模','拖住「计划规模」左侧把手，移入上方「左侧冻结列」，点「应用列排版」。']
 ],'左右滚动表格，检查项目名称和计划规模是否留在左侧。列的顺序也可以用同样的手势调整。'],
 ['wire','连接搜索','让搜索框筛选项目台账','wire',[
   [0,'拖出连线','点底部「连线」，从工具栏侧边的加号拖到表格。'],
   [4.12,'指定匹配字段','选「搜索目标表」，匹配字段改为「项目名称」并应用。'],
   [7.09,'用关键词验证','点「完成」，在搜索框输入 035。示例中只剩一条记录。']
 ],'如果工具栏已经自动连到这张表，直接点击蓝色筛选标签即可修改字段。独立练习中的「完成」只在当前页面有效。'],
 ['reuse','复用组合','把搜索框和表格带到另一页','layers',[
   [0,'保存组合','点「搭建画布」，在组合顶部点「保存组合」，命名为「项目检索表」。'],
   [3.93,'换一张画布','新建「月度复盘」，在底栏打开「组合 → 交互与流程 → 我的组合」。'],
   [8.82,'插入副本','点「配置并插入」，核对数据源后插入副本，再保存当前画布。']
 ],'副本保留内部连线，修改副本不会改变原布局。两张表如果共用数据源，数据仍然共享。'],
 ['code','AI 辅助编程','用代码积木试算剩余预算','code',[
   [0,'准备后台计算','点「搭建画布 → 代码 → 自定义代码」，加入空白代码块。填入 Python 函数，校验并热更新。'],
   [9.02,'让 AI 写按钮','切回 JS 前端，描述需求，检查生成的代码。点「运行并热更新积木」，再点「完成」。'],
   [16.96,'勾选并试算','搜索 035，勾选项目，点击「试算余额」。确认后可看到剩余 15.5 万元。']
 ],'AI 返回使用预设示例，后台计算在样例库实际执行。计划 21.5 万元，已落地 6 万元，余额 15.5 万元。使用自己的模型前请先配置接口。'],
 ['publish','发布版本','保存并查看第一个发布版本','send',[
   [0,'先确认已自动保存','确认页面改动已保存，再点右上角「发布」。'],
   [1.91,'选择数据范围','本例用虚构记录，选「带现有数据发布」。只要版式和结构可选「纯净模板」。'],
   [6.46,'核对并打开','核对数据与写入影响，确认发布。在版本管理中点 v1 查看成品。']
 ],'本次发布在本机完成。对外分享前请另行检查手写代码、静态文字和数据范围。']
].map(([key,label,title,icon,steps,hint],i)=>({...pack.timing[i],key,label,title,icon,steps,hint})).concat(pack.timing.slice(8));
let coach;
const icons={
 plus:'M3 6h7l2 3h9v10H3z M12 11v6m-3-3h6',
 blocks:'M3 3h7v7H3z M3 14h7v7H3z M14 14h7v7h-7z M17.5 2l4.5 5-4.5 5L13 7z',
 move:'M12 2v20M2 12h20M8 6l4-4 4 4m-8 12 4 4 4-4M6 8l-4 4 4 4M18 8l4 4-4 4',
 columns:'M3 4h18v16H3z M9 4v16m6-16v16M3 9h18',
 wire:'M4 4h5v5H4zM15 15h5v5h-5zM9 6.5h6a3 3 0 0 1 0 6H8a2.5 2.5 0 0 0 0 5h7',
 layers:'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5M2 17l10 5 10-5',
 code:'M8 6l-6 6 6 6m8-12 6 6-6 6M14 3l-4 18',
 send:'M21 3L3 10l8 3 3 8z M11 13L21 3',
 film:'M4 4h16v16H4z M9.5 8l6 4-6 4z',
 left:'M14 5l-7 7 7 7',right:'M10 5l7 7-7 7',
 play:'M6 4l13 8-13 8z',pause:'M6 4h4v16H6zm8 0h4v16h-4z',
 replay:'M3.5 11a8.5 8.5 0 1 1 2.7 7M3 5v6h6',
 practice:'M3 4h18v16H3zM3 9h18M13 9v11M6.5 14.5l2 2 2.2-3.4',
 repeat:'M4 10V8a3 3 0 0 1 3-3h13m-3-3 3 3-3 3M20 14v2a3 3 0 0 1-3 3H4m3-3-3 3 3 3',
 full:'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5',
 small:'M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5',
 close:'M6 6l12 12M6 18L18 6',minus:'M5 12h14',
 help:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M9 9a3 3 0 1 1 4.2 2.8q-1.2.6-1.2 2M12 17v.1',
 book:'M12 6C9 4 6 4 2 5v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14',
 grip:'M8 5h1m6 0h1m-8 7h1m6 0h1m-8 7h1m6 0h1'
};
const svg=name=>'<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+icons[name]+'"/></svg>';
for(const el of document.querySelectorAll('i[data-icon]'))el.innerHTML=svg(el.dataset.icon);
const zero=n=>String(n).padStart(2,'0');
const clock=t=>Math.floor(t/60)+':'+zero(Math.floor(t%60));
let idx=0,loop=false,all=false,finished=false,step=-1,practice=false,cardMode=new URLSearchParams(location.search).has('card');
const live=cardMode&&window.frameElement?.lessonHost;
const lesson=()=>chapters[idx];
const currentKey=()=>Math.max(0,chapters.findIndex(c=>c.key===location.hash.slice(1)));
function writeHash(){
  const hh='#'+lesson().key;
  if(location.hash!==hh){try{history.replaceState(null,'',hh)}catch{location.hash=hh}}
}
function decode(id){
  const bytes=atob($(id).textContent.trim()),data=new Uint8Array(bytes.length);
  for(let i=0;i<bytes.length;i++)data[i]=bytes.charCodeAt(i);
  $(id).remove();
  return data;
}
if($('videoData')){
  video.src=URL.createObjectURL(new Blob([decode('videoData')],{type:'video/mp4'}));
  video.onerror=()=>{$('fault').hidden=false};
}
if($('returnDesk')){
  $('returnDesk').hidden=parent===window;
  if(window.frameElement?.watchLesson){
    const watch=$('practice').cloneNode(true);
    watch.id='watchHere';
    $('practice').className='flat';
    $('practice').textContent='独立练习';
    $('helpCopy').querySelector('h3').insertAdjacentHTML('afterend','<p>「边看边练」会回到当前画布，操作按项目原有规则保存。「跟我操作」会高亮实际目标，每步停下等你操作。选「自由观看」可连续播放本节。蓝框不代替确认。拖住标题栏可移动小窗。</p><h3>独立练习</h3>');
    $('practice').after(watch);
    watch.onclick=()=>window.frameElement.watchLesson(lesson().key);
  }
  $('returnDesk').onclick=()=>parent.postMessage('canvasdesk:close-guide',location.origin);
}
const group=i=>i<6?'基础操作':i<8?'代码与发布':'进阶操作';
chapters.forEach((c,i)=>{
  if(i===0||i===6||i===8)$('catalog').insertAdjacentHTML('beforeend','<h2>'+group(i)+'</h2>');
  const btn=document.createElement('button');
  btn.innerHTML=svg(c.icon)+'<span>'+c.label+'</span><small>'+c.seconds+'s</small>';
  btn.onclick=()=>go(i,true);$('catalog').append(btn);
  $('topic').add(new Option(zero(i+1)+'　'+c.label,i));
});
function buttons(){
  const on=!video.paused;
  const verb=on?'暂停':finished?'重播':'播放';
  $('play').innerHTML=svg(on?'pause':finished?'replay':'play');
  $('play').setAttribute('aria-label',verb);
  $('central').hidden=on||(!finished&&video.currentTime>lesson().start+.08);
  $('central').setAttribute('aria-label',verb+'演示');
  $('central').innerHTML=svg(finished?'replay':'play');
  $('overview').innerHTML=all?svg('pause')+'停止连播':svg('film')+'完整演示<span>'+clock(chapters.at(-1).start+chapters.at(-1).seconds)+'</span>';
  $('repeat').setAttribute('aria-pressed',String(loop));
}
function progress(){
  const c=lesson(),t=finished?c.seconds:Math.max(0,Math.min(c.seconds,video.currentTime-c.start));
  $('timeline').style.setProperty('--progress',(100*t/c.seconds)+'%');
  $('timeline').value=t;
  $('current').textContent=clock(t);
  const k=c.steps.findLastIndex(a=>a[0]<=t);
  if(live){live.key=c.key;live.offset=t;live.playing=!video.paused;}
  if(k!==step){step=k;for(const el of document.querySelectorAll('[data-index]'))el.toggleAttribute('data-active',Number(el.dataset.index)===step)}
}
function show(i){
  idx=i;step=-1;finished=false;
  const c=lesson();
  $('title').textContent=c.title;
  const sequence=zero(i+1)+' / '+chapters.length.toString().padStart(2,'0');
  if($('sequence').textContent!==sequence)$('sequence').textContent=sequence;
  $('group').textContent=group(i);
  $('topic').value=String(i);
  $('suggest').hidden=true;
  $('timeline').max=c.seconds;
  $('end').textContent=clock(c.seconds);
  $('previous').disabled=i===0;
  $('next').innerHTML=i===chapters.length-1?'第一节'+svg('replay'):'下一节'+svg('right');
  for(const [j,b] of [...$('catalog').querySelectorAll('button')].entries()){
    if(i===j){b.setAttribute('aria-current','step');if(innerWidth<=860&&!practice&&!cardMode)$('catalog').scrollLeft=b.offsetLeft-15}
    else b.removeAttribute('aria-current');
  }
  for(const dest of ['steps','miniSteps']){
    $(dest).replaceChildren();
    c.steps.forEach(([time,name,info],k)=>{
      const btn=document.createElement('button');btn.dataset.index=k;
      btn.innerHTML='<em>'+(k+1)+'</em><span><b>'+name+'</b>'+'<small>'+info+'</small>'+'</span>';
      btn.title=clock(time)+' · '+info;btn.onclick=()=>{all=false;playFrom(time)};
      $(dest).append(btn);
    });
  }
  $('context').textContent=c.hint;
  $('examples').hidden=i!==6;
  $('miniHint').textContent=live
    ? '当前画布 · '+(i===7?'确认发布会创建真实版本':i===6?'动画中的 AI 回复为示例':'修改按原有规则保存')
    : ([0,6,7].includes(i)?'本节需在桌面客户端操作。':'')+(i===6?'AI 部分为示例响应。':i===4?'独立练习中的保存仅在本页有效。':'');
  buttons();progress();
}
function jump(t){
  finished=false;video.currentTime=lesson().start+Math.min(lesson().seconds-.055,Math.max(0,t));
  progress();buttons();
}
function playFrom(t){
  jump(t);
  video.play().catch(e=>{if(e.name!=='AbortError')buttons()});
}
function go(i,begin=false){
  if(i<0||i>=chapters.length)return;
  all=false;video.pause();show(i);writeHash();
  if(begin)playFrom(0);else jump(0);
}
function toggle(){
  if(video.paused&&coach?.replay())return;
  if(video.paused)playFrom(finished?0:video.currentTime-lesson().start);else video.pause();
}
function tick(){
  if(video.seeking||finished)return;
  const c=lesson();
  if(coach?.tick(video.currentTime-c.start)){progress();return;}
  if(video.currentTime>=c.start+c.seconds-.022||video.ended){
    if(loop){playFrom(0);return}
    if(all&&idx<chapters.length-1){show(idx+1);writeHash()}
    else{
      video.pause();finished=true;all=false;
      video.currentTime=c.start+c.seconds-.07;
      buttons();
    }
  }
  progress();
}
let timer;
function update(){
  tick();
  video.draw?.();
  if(!video.paused)timer=requestAnimationFrame(update);
}
video.onplay=()=>{buttons();cancelAnimationFrame(timer);timer=requestAnimationFrame(update)};
video.onpause=()=>{cancelAnimationFrame(timer);buttons();if(live)progress()};
video.ontimeupdate=tick;video.onended=tick;video.onseeked=()=>{progress();buttons()};
$('picture').onclick=$('play').onclick=toggle;
$('timeline').oninput=()=>jump(+$('timeline').value);
$('speed').onchange=()=>{video.playbackRate=+$('speed').value};
$('repeat').onclick=()=>{loop=!loop;all=false;buttons();if(loop&&finished)playFrom(0)};
$('overview').onclick=()=>{if(all){all=false;video.pause();buttons()}else{loop=false;go(0);all=true;playFrom(0)}};
$('replay').onclick=()=>coach?.replay()||playFrom(0);
$('next').onclick=()=>go((idx+1)%chapters.length,true);
$('previous').onclick=()=>go(idx-1,true);
$('topic').onchange=()=>{unfold();if(live)return live.open(chapters[+$('topic').value].key);go(+$('topic').value,true)};
const large=()=>document.fullscreenElement||$('player').classList.contains('expanded');
function zoomLabel(){
  $('wide').innerHTML=svg(large()?'small':'full');
  $('wide').title=large()?'退出放大':'放大演示';
  $('wide').setAttribute('aria-label',$('wide').title);
}
document.addEventListener('fullscreenchange',zoomLabel);
$('wide').onclick=async()=>{
  if(document.fullscreenElement)return document.exitFullscreen();
  if(!large()&&$('player').requestFullscreen){
    try{await $('player').requestFullscreen();return}catch{}
  }
  $('player').classList.toggle('expanded');zoomLabel();
};
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&$('player').classList.contains('expanded')){$('wide').click();return}
  if(e.target.closest('input,textarea,select,button,dialog')||$('modal').open||e.metaKey||e.altKey||e.ctrlKey)return;
  if(e.code==='Space'){e.preventDefault();toggle()}
  if(!live?.guided&&(e.key==='ArrowLeft'||e.key==='ArrowRight')){
    e.preventDefault();jump(video.currentTime-lesson().start+(e.key==='ArrowLeft'?-2:2));
  }
});


function selectCode(python){
  $('code').textContent=python?pack.py:pack.js;
  $('code').scrollTop=0;
  $('copy').textContent='复制代码';
  $('python').setAttribute('aria-pressed',String(python));
  $('javascript').setAttribute('aria-pressed',String(!python));
}
function openInfo(code){
  video.pause();
  $('modalTitle').textContent=code?'预算试算 · 示例代码':'关于这份指南';
  $('helpCopy').hidden=code;
  $('codeCopy').hidden=!code;
  if(code)selectCode(true);
  $('modal').showModal();
}
$('about').onclick=()=>openInfo(false);
$('examples').onclick=()=>openInfo(true);
$('dismiss').onclick=()=>$('modal').close();
$('python').onclick=()=>selectCode(true);
$('javascript').onclick=()=>selectCode(false);
$('copy').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('code').textContent);
    $('copy').textContent='已复制';
  }catch{
    const sel=getSelection();
    sel.selectAllChildren($('code'));
    $('copy').textContent='已选中，请手动复制';
  }
};

const card=$('card'),handle=$('handle');
function moveTo(x,y){
  card.style.left=Math.max(8,Math.min(x,innerWidth-card.offsetWidth-8))+'px';
  card.style.top=Math.max(60,Math.min(y,innerHeight-card.offsetHeight-8))+'px';
}
function unfold(){
  $('cardBody').hidden=false;
  $('fold').innerHTML=svg('minus');
  $('fold').setAttribute('aria-label','折叠教学窗');
  if(practice&&!document.body.classList.contains('docked'))moveTo(card.offsetLeft,card.offsetTop);
}
function openCard(){
  card.hidden=false;
  if(practice){card.removeAttribute('style');document.body.classList.add('docked')}
  unfold();
}
handle.onpointerdown=e=>{
  if(!practice||e.button!==0||e.target.closest('button,select'))return;
  const x=e.clientX-card.offsetLeft,y=e.clientY-card.offsetTop;
  handle.setPointerCapture(e.pointerId);
  handle.onpointermove=ev=>{
    document.body.classList.remove('docked');
    card.style.bottom='auto';
    moveTo(ev.clientX-x,ev.clientY-y);
  };
};
handle.onlostpointercapture=()=>{handle.onpointermove=null};
window.addEventListener('resize',()=>{if(practice&&!card.hidden&&!document.body.classList.contains('docked'))moveTo(card.offsetLeft,card.offsetTop)});
$('fold').onclick=()=>{
  if($('cardBody').hidden)return unfold();
  video.pause();
  document.body.classList.remove('docked');
  $('cardBody').hidden=true;
  $('fold').innerHTML=svg('plus');
  $('fold').setAttribute('aria-label','展开教学窗');
};
$('hideCard').onclick=()=>{video.pause();card.hidden=true;document.body.classList.remove('docked')};
$('floatOpen').onclick=()=>{if(document.body.classList.contains('docked'))$('hideCard').click();else openCard()};
function movePlayer(dest){
  const resume=!video.paused;
  video.pause();
  $(dest).append($('player'));
  if(resume)video.play().catch(buttons);
}
$('practice').onclick=()=>{
  practice=true;all=false;
  $('studio').hidden=false;
  $('home').inert=document.querySelector('.mast').inert=true;
  document.body.classList.add('locked');
  if(!$('workspace').hasAttribute('srcdoc')){
    // Use the trusted, offline builder in the same file for native drag-and-drop.
    // Embedded and hosted copies keep the cross-origin sandbox.
    if(location.protocol==='file:'&&window===top)$('workspace').removeAttribute('sandbox');
    $('workspace').srcdoc=new TextDecoder().decode(decode('practiceData'));
  }
  if(!idx)go(1);
  movePlayer('miniSpace');
  openCard();buttons();
};
$('back').onclick=$('homeLink').onclick=()=>{
  if(cardMode){location.search='';return}
  practice=false;
  document.body.classList.remove('locked','docked');
  $('home').inert=document.querySelector('.mast').inert=false;
  movePlayer('playerSpace');
  card.hidden=$('studio').hidden=true;
  $('practice').focus();
};
window.addEventListener('message',e=>{
  if(!practice||e.source!==$('workspace').contentWindow)return;
  if(e.data?.learn==='help'){openCard();return}
  const i=chapters.findIndex(c=>c.key===e.data?.learn);
  if(i<0)return;
  $('suggest').hidden=i===idx&&!card.hidden&&!$('cardBody').hidden;
  $('suggest').textContent='看「'+chapters[i].label+'」';
  $('suggest').onclick=()=>{openCard();go(i,true)};
});
window.addEventListener('hashchange',()=>{if(idx!==currentKey())go(currentKey())});
if(cardMode){
  document.body.classList.add('mini');
  movePlayer('miniSpace');
  openCard();
}
if(live){
  document.body.classList.add('live');
  handle.onpointerdown=e=>{
    if(e.button!==0||e.target.closest('button,select'))return;
    let x=e.screenX,y=e.screenY;
    handle.setPointerCapture(e.pointerId);
    handle.onpointermove=ev=>{
      live.move(ev.screenX-x,ev.screenY-y);
      x=ev.screenX;y=ev.screenY;
    };
  };
  $('fold').title='最小化';$('fold').onclick=()=>{video.pause();live.fold()};
  $('hideCard').setAttribute('aria-label','关闭教学窗');
  $('hideCard').title='关闭教学窗';$('hideCard').onclick=()=>{video.pause();live.close(true)};
  $('homeLink').onclick=()=>live.guide();
  window.playLesson=()=>{
    const {key,playing,offset}=live;
    go(chapters.findIndex(c=>c.key===key));
    coach.reset();
    if(!live.guided){if(playing)playFrom(offset);else jump(offset);}
  };
  coach=lessonCoach(live,$,playFrom,video,lesson);
  window.playLesson();
  return;
}
show(currentKey());
if(new URLSearchParams(location.search).has('practice'))$('practice').click();
if(video.readyState)jump(0);else video.addEventListener('loadedmetadata',()=>jump(0),{once:true});
})();
