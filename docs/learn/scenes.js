// Shared drawing operations for live desktop playback and offline movie export.
function lessonScenes(canvas){
const W=canvas.width,g=canvas.getContext("2d");
const blue='#2166eb',pale='#eaf2ff',ink='#21314b',muted='#667991',soft='#e3e9f2',line='#d6e0ec',gray='#c5d1e0',white='#fff';
const clamp=x=>Math.max(0,Math.min(x,1));
const ease=x=>clamp(x)**2*(3-2*clamp(x));
const mix=(x,y,t)=>x+(y-x)*t;
const num=x=>String(x).padStart(2,'0');
function rect(x,y,w,h,r,color,stroke=null,lw=1.8,shadow=0){
  g.beginPath();g.roundRect(x,y,w,h,r);
  if(shadow){g.shadowBlur=shadow*1.55;g.shadowOffsetY=shadow*.68;g.shadowColor='#29466a25'}
  if(color){g.fillStyle=color;g.fill()}
  if(shadow){g.shadowBlur=0;g.shadowOffsetY=0;g.shadowColor='transparent'}
  if(stroke){g.strokeStyle=stroke;g.lineWidth=lw;g.stroke()}
}
const panel=(x,y,w,h,r=20)=>rect(x,y,w,h,r,white,line,1.5,14);
const bar=(x,y,w,h=12,c=soft)=>rect(x,y,w,h,h/2,c);
const dot=(x,y,r,c)=>rect(x-r,y-r,r*2,r*2,r,c);
function text(s,x,y,size=23,color=ink,bold=false,align='left',max=1200){
  g.font=(bold?'bold ':'')+size+'px "Hiragino Sans GB","PingFang SC","Microsoft YaHei",sans-serif';
  g.textBaseline='middle';g.textAlign=align;g.fillStyle=color;g.fillText(s,x,y,max);
}
function btn(s,x,y,w,h=44,kind=1,size=22){
  rect(x,y,w,h,11,[white,blue,pale,'#f3f6fa'][kind],kind===0?line:null);
  text(s,x+w/2,y+h/2-1,size,[ink,white,blue,muted][kind],true,'center',w-14);
}
function pathLine(pts,c=blue,w=3){
  g.beginPath();pts.forEach(([x,y],i)=>i?g.lineTo(x,y):g.moveTo(x,y));g.lineWidth=w;g.strokeStyle=c;g.stroke();
}
function check(x,y,on){
  rect(x-12,y-12,24,24,6,on?blue:white,on?blue:gray,2);
  if(on)pathLine([[x-6,y],[x-1,y+5],[x+7,y-5]],white,3.5);
}
function grip(x,y,c=muted){for(let i of [-1,0,1])for(let j of [-1,1])dot(x+4*j,y+8*i,2.4,c)}
function target(x,y,w,h){
  g.setLineDash([8,8]);rect(x,y,w,h,15,'#377fff13',blue,3.2);g.setLineDash([]);
}
function input(x,y,w,s='',active=false){
  rect(x,y,w,48,11,white,active?blue:line,active?3:1.8);
  if(s)text(s,x+17,y+23,22,ink,true,'left',w-34);
  else bar(x+17,y+18,w*.52);
}
function modal(title,x,y,w,h){
  rect(0,0,1320,649,0,'#24365833');panel(x,y,w,h,23);
  text(title,x+26,y+37,28,ink,true);
  text('×',x+w-38,y+35,29,muted);
  bar(x+2,y+69,w-4,1.7);
}
function gridIcon(x,y,c){
  rect(x-14,y-12,28,24,4,null,c,2.6);
  pathLine([[x-12,y-4],[x+12,y-4]],c,2.5);pathLine([[x-4,y-3],[x-4,y+11]],c,2.5);
}
function rows(x,y,w,count,pitch=47){
  for(let i=0;i<count;i++){
    rect(x,y+pitch*i,25,25,7,soft);bar(x+39,y+6,w*(i%2?.47:.63),13,gray);
  }
}
function shell({edit=true,project=false,dock='',publish=false,live=false,save=false,second=false}={}){
  rect(0,0,1320,743,0,'#f6f8fc');
  rect(14,12,212,625,20,white,line);
  if(project)btn('未命名项目  ﹀',26,43,188,54,2,24);
  else{rect(33,44,38,38,11,pale);bar(84,51,111,12,gray);bar(84,72,75,8)}
  if(live){
    btn('项目跟踪',26,123,188,48,second?2:0);btn('月度复盘',26,181,188,48,second?0:2);
  }else{
    ['AI 开发','页面管理','排版外观','数据与组件','项目与中台','录屏示教','使用帮助'].forEach((s,i)=>
      btn(s,26,i===6?575:110+i*55,188,46,0,21));
  }
  bar(264,34,148,16,gray);bar(430,34,48,16);
  bar(978,34,91,14);bar(1084,34,39,14);
  if(publish)btn('发布',1139,17,106,46,2,24);else if(edit||live||project)bar(1158,34,114);
  if(edit){
    panel(346,584,652,55,19);
    const names=['积木','组合','模板','代码','资源','连线'];
    names.forEach((v,i)=>{
      const x=361+i*76;
      if(v===dock)btn(v,x,592,70,39,2,21);
      else text(v,x+35,611,21,muted,false,'center');
    });
    if(save)btn('完成',834,591,150,41,1,21);
    else bar(860,606,102,12,gray);
  }
}
function blank(){
  g.setLineDash([9,9]);rect(262,94,1026,446,22,'#ffffffc0',gray,2);g.setLineDash([]);
  text('＋',774,313,56,gray,true,'center');
}
function table(y,h,{style=false,fields=false,filtered=false,selected=false,amount=false,columns=false}={}){
  const x=262;
  rect(x,y,1026,h,18,white,line,2,6);
  bar(x+24,y+22,142,16,gray);
  if(style)btn('样式与交互',919,y+8,166,44,2);
  else if(fields)btn('字段排版',1125,y+8,142,44,2);
  else bar(1120,y+23,138,12);
  rect(278,y+61,993,47,9,columns?pale:'#f1f4f8');
  const xs=[345,574,795,1008],n=filtered?1:Math.floor((h-112)/48);
  for(let j=0;j<4;j++){
    const col=xs[j];
    if(amount&&j<2)text(j===0?'计划规模':'项目名称',col,y+84,20,blue,true);
    else bar(col,y+77,108,13,columns?(j<2?'#7ea7fa':'#b3c7ed'):gray);
    for(let i=0;i<n;i++){
      const yy=y+133+48*i;
      if(j===0){
        if(selected&&i===0)rect(278,yy-22,992,45,7,pale);
        if(filtered)check(306,yy,selected);
        else dot(306,yy,7,soft);
      }
      if(filtered&&j===1)text('035',col,yy,22,blue,true);
      else bar(col,yy-6,95+((i*3+j*5)%7)*12,12,i%2?soft:'#d9e2ed');
    }
  }
  if(amount)bar(759,y+61,3,h-77,'#88aefe');
}
function toolbar(y,{entry='',handle=false,group=false}={}){
  rect(262,y,1026,94,17,white,line,2,6);
  if(handle){grip(286,y+25,blue);text('工具栏',307,y+24,20,blue,true)}
  if(group){btn('保存组合',910,y+4,145,40,2,21);bar(1092,y+19,150,11)}
  const ty=handle||group?y+42:y+22;
  input(283,ty,313,entry,!!entry);bar(1072,ty+16,81);bar(1171,ty+16,65,12,gray);
}
function libraryHead(title,x=772,w=528){
  panel(x,64,w,506,20);
  text(title,x+24,101,26,ink,true);text('×',x+w-37,99,26,muted);
  bar(x+2,131,w-4,2);
}
function picker(type,level){
  const cx=type==='代码'?624:472;
  const name=level===1?(type==='代码'?'自定义代码':'交互与流程'):type==='代码'?'空白代码块':type==='组合'?'交互工具栏':'我的组合';
  const y=level===1||type==='复用'?445:type==='代码'?481:526;
  panel(cx-136,370,272,201);
  rect(cx-119,385,237,36,9,'#f0f4f9');
  bar(cx-88,399,90,9,gray);
  for(let top of [446,486,526])if(Math.abs(y-top)>19)bar(cx-103,top-6,121,12,gray);
  btn(name,cx-120,y-21,240,42,2,22);
}
function addPanel(name){
  libraryHead('积木库');rows(799,165,173,4,52);
  rect(961,158,2,318,1,line);
  text(name,992,193,24,ink,true);
  rect(988,231,277,105,13,pale);
  if(name==='交互工具栏'){input(1005,264,134);bar(1160,280,84,14,gray)}
  else text('</>',1126,282,43,blue,true,'center');
  btn('＋ 加入画布',985,502,281,53);
}
function newCanvas(t,start,name){
  modal('新建画布',284,17,752,609);
  input(310,103,357,name,t>=start);bar(697,122,214,13,gray);
  for(let i=0;i<6;i++){
    const x=311+i%3*236,y=174+Math.floor(i/3)*192;
    rect(x,y,218,165,15,i===0?pale:'#f4f7fb',i===0?blue:line);
    if(!i){text('＋',x+109,y+55,46,blue,true,'center');text('空白自由画布',x+109,y+122,22,blue,true,'center')}
    else{bar(x+22,y+32,114,15,gray);bar(x+22,y+74,168);bar(x+22,y+110,146)}
  }
}

// Anchors in the simplified 1320-wide workspace, one per verified click or drag endpoint.
const anchors=[
 [[107,67],[366,118],[378,353],[330,432],[964,533],[330,237],[400,124],[410,234]],
 [[330,327],[1208,207],[1113,255],[1113,531],[509,234],[1002,125],[1206,365],[591,283]],
 [[773,493],[773,346],[471,612],[455,446],[455,526],[1113,531],[286,452],[752,111],[837,394]],
 [[1195,248],[362,281],[328,339],[480,177],[937,575]],
 [[776,611],[264,160],[548,317],[745,337],[792,403],[886,491],[895,611],[317,141]],
 [[982,116],[547,184],[874,510],[330,237],[396,123],[418,230],[471,612],[452,445],[452,445],[864,334],[876,510],[894,611]],
 [[622,612],[589,446],[589,482],[1113,531],[1039,175],[904,383],[862,278],[867,463],[862,175],[880,284],[1191,284],[861,463],[1217,531],[315,141],[306,344],[356,486]],
 [[1190,42],[336,320],[331,495],[954,561],[424,389],[85,146]]
];
function gestures(c){
  if(c.id>8)return c.events.map(([t,x,y,kind='tap'])=>({t,x,y,kind}));
  const a=c.events;
  const xy=anchors[c.id-1];
  if(a.length!==xy.length)throw Error('Review anchors for chapter '+c.id);
  const events=a.map((v,i)=>({t:v[0],x:xy[i][0],y:xy[i][1],kind:v[1]}));
  if([1,2,6].includes(c.id)){
    const time={1:6.81,2:.42,6:4.09}[c.id];
    events.splice(events.findIndex(e=>e.t>time),0,{t:time,x:118,y:188,kind:'tap'});
  }
  // The client re-enters edit mode between captures before saving a group or adding code.
  if(c.id===6||c.id===7)events.unshift({t:.42,x:1243,y:42,kind:'tap'});
  // The native confirmation is outside the web view.
  if(c.id===7)events.push({t:21.94,x:833,y:390,kind:'tap'});
  return events;
}
function motionAt(events,t){
  let k=events.findLastIndex(e=>t>=e.t);
  const next=events[k+1],prev=events[k]||{t:0,x:next.x+60,y:next.y+46};
  let {x,y}=prev;
  const dragging=next?.kind==='drop';
  const straight=dragging&&prev.x===next.x;
  const offset=straight?0:-56;
  const midY=next?(prev.y+next.y)/2+offset:0;
  if(next){
    const duration=next.t-prev.t;
    const span=dragging?duration:Math.min(.65,duration*.78);
    const p=ease((t-next.t+span)/span);
    x=mix(prev.x,next.x,p);y=mix(prev.y,next.y,p)+2*p*(1-p)*(dragging?offset:-18);
  }
  return {x,y,prev,next,dragging,midY,k};
}
function dragTrail(m,label){
  if(!m.dragging)return;
  const {prev:a,next:b,x,y}=m;
  g.setLineDash([5,10]);g.beginPath();g.moveTo(a.x,a.y);
  g.quadraticCurveTo((a.x+b.x)/2,m.midY,b.x,b.y);
  g.lineWidth=3;g.strokeStyle='#518bfb';g.stroke();g.setLineDash([]);
  dot(a.x,a.y,6,blue);
  if(!label)return;
  const w=label.length*24+78;
  rect(x-w+24,y-26,w,52,13,blue,null,0,15);
  text(label,x-w+41,y-1,23,white,true);
  grip(x,y,white);
}
function pointer(m,t,total){
  const dt=t-m.prev.t;
  g.save();g.translate(m.x,m.y);
  g.globalAlpha=Math.min(ease(t/.21),ease((total-t)/.38),m.next?1:ease((1.12-dt)/.46));
  if(m.k>=0&&dt<.44){
    const p=dt/.44;
    g.save();g.globalAlpha*=1-p;rect(-12-25*p,-12-25*p,24+50*p,24+50*p,38,'#5492ff33',blue,3);g.restore();
    const s=1-.17*Math.sin(Math.PI*p);g.scale(s,s);
  }
  g.shadowColor='#14274455';g.shadowBlur=7;g.shadowOffsetY=3;
  g.beginPath();g.moveTo(0,0);
  for(const [x,y] of [[2,48],[15,36],[26,56],[37,50],[26,31],[44,28]])g.lineTo(x,y);
  g.closePath();g.fillStyle='#17233a';g.strokeStyle=white;g.lineWidth=3.6;g.fill();g.stroke();g.restore();
}
function typed(s,t,start,len=.52){return s.slice(0,Math.ceil(s.length*clamp((t-start)/len)))}
function flyout(group,label,index,opened){
  const top=110+group*55;
  btn(['','页面管理','','数据与组件','项目与中台'][group],26,top,188,46,2,21);
  if(!opened)return;
  panel(231,top,200,193);
  rows(246,top+15,156,4,45);
  btn(label,239,top+7+45*index,184,41,2,20);
}
function create(t){
  const created=t>=6.04,added=t>=8.97;
  shell({edit:added,project:!created});
  if(added)return blank();
  table(95,370);
  if(t<.94)return;
  if(t<1.94){
    modal('项目中心',142,24,1036,597);
    btn('＋ 新建项目',284,95,165,49,2);
    rows(180,193,258,3,61);bar(509,102,2,463);
  }else if(!created){
    modal('新建项目',277,66,766,523);
    ['数据工作台','博客与知识库','商业网站','自定义项目','后台管理','数据驾驶舱','门户网站','轻量工具'].forEach((name,i)=>
      btn(name,316+i%4*176,160+Math.floor(i/4)*62,162,52,i===0?2:3,21));
    input(316,329,292,typed('项目管理工作台',t,2.83),t>=2.83);
    input(626,329,182,'SQLite');input(826,329,179);
    check(330,432,t>=4.9);text('填入工作台示例数据',361,431,23,ink,true);
    btn('创建并打开',843,507,169,51);
  }else if(t<7.22)flyout(1,'新建画布',1,t>=6.81);
  else newCanvas(t,7.89,typed('项目跟踪',t,7.89,.42));
}
function drop(t,m){
  shell({dock:'积木'});
  if(t<5.46)blank();else table(95,398,{style:true,columns:t>=8.83});
  if(t<.92)flyout(1,'积木库',3,t>=.42);
  if(t>=.92&&t<5.46){
    libraryHead('积木库');
    btn('积木',790,147,116,42,2);bar(940,161,97);bar(1060,161,80);
    bar(945,204,2,328);
    rows(793,226,135,2,44);
    text('展示',795,335,22,muted,true);
    btn('数据表格',783,365,150,48,2);
    text('数据表格',969,213,22,ink,true);
    btn(t>=3.23?'通用项目台账':'选择连接',1101,188,180,43,2,20);
    for(let i=0;i<2;i++){
      rect(970,260+115*i,300,100,14,white,i?line:blue);
      bar(988,276+115*i,112,12,gray);bar(988,307+115*i,253,12,pale);bar(988,334+115*i,215,9);
    }
    if(t>=2.61&&t<3.23){panel(984,237,299,70,14);btn('通用项目台账',995,243,275,49,2)}
    btn(t>=3.23?'＋ 加入画布':'连接数据源后加入',969,505,301,48,t>=3.23?1:3);
    if(m.dragging){target(280,110,461,411);dragTrail(m,'数据表格')}
  }
  if(t>=6.68&&t<8.83){
    libraryHead('组件设置',937,363);
    ['样式库','动效库','动作库'].forEach((s,i)=>btn(s,950+113*i,143,108,42,i?3:2,20));
    text('表格',960,215,22,blue,true);
    for(let j=0;j<4;j++){
      const x=952+(j%2)*166,y=246+Math.floor(j/2)*103;
      rect(x,y,154,90,12,white,j===3?blue:line);
      for(let k=0;k<3;k++)bar(x+13,y+13+23*k,126,12,k?soft:j===3?blue:gray);
    }
    if(m.dragging){target(272,99,640,379);dragTrail(m,'表格样式')}
  }
}
function adjust(t,m){
  shell({dock:t>2.4?'组合':''});
  if(t>=7.35){toolbar(95,{group:true});table(218,325,{columns:true,fields:true});return}
  const bottom=t<.76?493:t<1.78?m.y:346;
  table(95,bottom-95,{columns:true});
  bar(706,bottom-6,134,12,t<2?blue:gray);
  if(t<1.78&&m.dragging)dragTrail(m);
  if(t>=2.48&&t<3.62)picker('组合',t<3.04?1:2);
  if(t>=4.28)toolbar(427,{handle:true});
  if(t>=3.62&&t<4.68){
    addPanel('交互工具栏');
    if(t>=4.28)btn('Esc',1156,80,80,42,2);
  }
  if(t>=5.32&&t<6.45){target(270,91,1000,49);dragTrail(m,'交互工具栏')}
  if(t>=6.45){
    modal('积木贴边组合',354,201,612,251);
    bar(387,305,490);bar(387,332,365);
    btn('仅调整顺序',454,371,187,49,0,21);btn('贴边组合为一体',657,371,278,49);
  }
}
function grouped(){toolbar(95,{group:true});table(218,325,{columns:true,fields:true})}
function fields(t,m){
  shell();grouped();
  if(t>=7.3){table(218,325,{columns:true,fields:true,amount:true});return}
  if(t<1.26)return;
  modal('字段排版',276,19,768,609);
  text('左侧冻结列',313,122,22,muted,true);
  rect(309,150,702,55,11,pale);
  text('项目名称',t>=5.97?590:356,177,22,ink,true);
  if(t>=5.97)btn('计划规模(万)',323,155,176,44,2);
  text('普通列',313,232,18,muted);
  ['负责主体','计划规模(万)','',''].forEach((s,i)=>{
    const y=281+i*58-(i>1&&t>=5.97?58:0);
    if(i===1&&t>=5.97)return;
    grip(328,y,i===1?blue:gray);check(362,y,i||t<3.13);
    if(s)text(s,397,y,23,i?blue:ink,true);else bar(395,y-7,166,14,gray);
    bar(312,y+27,692,2);
  });
  if(m.dragging){target(309,147,702,60);dragTrail(m,'计划规模')}
  btn('应用列排版',825,549,186,51);
}


function wire(t,m){
  const saved=t>=8.08;
  shell({edit:!saved,dock:'连线',save:true});
  toolbar(95,{entry:typed('035',t,9.06,.56)});
  const filtered=t>9.72;
  table(218,325,{amount:true,filtered});
  if(filtered)btn('1 条',1090,227,164,42,2);
  if(t<1.1||saved)return;
  const linked=t>=3.95;
  if(m.dragging||linked){
    const x=linked?548:m.x,y=linked?317:m.y;
    if(!linked)target(258,217,1032,325);
    g.beginPath();g.moveTo(264,160);g.bezierCurveTo(226,237,x-108,y,x,y);g.strokeStyle=blue;g.lineWidth=5;g.stroke();
    dot(x,y,9,blue);
    if(linked)btn('筛选',310,199,95,40,2,20);
  }
  for(let y of [160,390]){
    dot(264,y,18,blue);text('＋',264,y-1,23,white,true,'center');
  }
  if(!linked||t>7.05)return;
  panel(546,232,437,318);
  text('数据连接',575,271,25,ink,true);
  btn('搜索目标表',573,313,377,47,2);
  if(t>=4.97){
    text('匹配字段',573,404,21,muted);
    input(683,378,265,t>=6.12?'项目名称':'全部字段',true);
    btn('应用',813,466,137,49);
  }
}
function comboForm(copy,t){
  modal(copy?'配置并插入':'保存组合',345,67,630,493);
  text(copy?'数据源':'组合名称',372,181,21,muted);
  input(478,158,458,copy?'通用项目台账':typed('项目检索表',t,2.28,.6),!copy&&t>2.28);
  for(let j=0;j<3;j++){
    const y=261+61*j;check(390,y,true);bar(424,y-7,130,13,gray);input(588,y-24,346);
  }
  btn(copy?'插入副本':'确认保存',775,484,170,50);
}
function enterEdit(filtered){
  shell({edit:false,second:!filtered});
  btn('搭建画布',1181,17,121,50,1,21);
  toolbar(95,{entry:filtered?'035':''});
  table(218,325,{amount:true,filtered});
}
function reuse(t){
  if(t<.56)return enterEdit(true);
  const newPg=t>=6.16;
  shell({edit:t<13.28,dock:newPg?'组合':'',save:newPg,second:newPg});
  if(!newPg||t>=11.48){
    if(!newPg||t<13.28)grouped();else{toolbar(95);table(218,321,{columns:true,amount:true})}
  }else blank();
  if(t>=3.76&&t<4.56)flyout(1,'新建画布',1,t>=4.09);
  if(t>=1.35&&t<3.76)comboForm(false,t);
  if(t>=4.54&&!newPg)newCanvas(t,5.08,typed('月度复盘',t,5.08,.48));
  if(t>=7.2&&t<8.67)picker('复用',t<7.91?1:2);
  if(t>=8.67&&t<9.95){
    modal('我的组合',358,204,604,226);
    text('项目检索表',393,332,24,ink,true);
    btn('配置并插入',756,309,178,51);
  }
  if(t>=9.95&&t<11.48)comboForm(true,t);
}
function codePanel(t){
  libraryHead('代码设置');
  const py=t>5.39&&t<10.04;
  btn('JS 前端',788,151,131,46,py?3:2);
  bar(932,168,36,11,gray);
  btn('Python 后端',984,151,166,46,py?2:3);
  bar(1176,167,82,12,gray);
  if(py){
    btn(t>7.24?'校验通过':'AST 安全门禁校验',791,250,225,49,t>7.24?2:0);
  }else{
    input(791,258,301,typed('生成试算按钮',t,10.8,1.09),t>=10.8);
    btn('AI 生成代码',1106,258,173,49,1,21);
  }
  rect(791,324,488,104,12,'#202f49');
  if((py&&t>=6.06)||(!py&&t>=13.43)){
    const span=py?clamp((t-6.06)*4):clamp((t-13.43)*2.4);
    bar(809,344,220*span+1,10,'#84bcff');
    bar(837,373,388*span+1,10,'#deebff');
    bar(837,401,185*span+1,10,'#95d9d7');
  }else text('</>',825,375,28,'#9ab6db');
  btn('运行并热更新积木',790,441,225,45);
  btn('完成',1108,507,173,46,1,21);
}
function code(t){
  if(t<.56)return enterEdit(false);
  const edit=t<16.74;
  shell({second:true,edit,dock:'代码',save:true});
  if(edit){
    grouped();
    if(t>=1.15&&t<3.15)picker('代码',t<2.06?1:2);
    if(t>=3.15&&t<4.16)addPanel('空白代码块');
    if(t>=4.16)codePanel(t);
    return;
  }
  toolbar(95,{entry:typed('035',t,17.93,.58)});
  const selected=t>=19.29;
  table(211,194,{amount:true,filtered:t>18.57,selected});
  panel(262,431,1026,120);
  if(selected){
    btn('试算余额',287,460,155,52);
    text(t<22.14?'21.5 - 6':'剩余 15.5 万元',478,485,30,blue,true);
  }else text('勾选一条记录',291,488,24,muted);
  if(t>=21.21&&t<22.03){
    modal('确认执行后端代码',386,205,548,242);
    bar(418,309,379);btn('确认',757,366,141,48);
  }
}
function publish(t){
  const live=t>=11.83;
  shell({edit:false,publish:!live,live,second:live?t>13.43:true});
  if(live&&t<13.43){
    for(let i=0;i<3;i++){panel(262+i*343,91,315,98);bar(284+i*343,110,133);bar(284+i*343,145,85,21,gray)}
    table(211,356,{columns:true});
  }else{
    toolbar(95);table(212,359,{columns:true,amount:true});
  }
  if(t<1.75||live)return;
  if(t<9.42){
    modal('发布版本',272,41,776,573);
    ['纯净模板','配置版本','带现有数据发布','继续使用原库'].forEach((s,i)=>{
      const y=[173,246,320,394][i],on=i===(t<5.78?0:2);
      rect(302,y-31,715,62,13,on?pale:white,on?blue:line);
      dot(335,y,12,on?blue:gray);dot(335,y,6,white);
      if(i===0||i===2)text(s,368,y,22,on?blue:ink,true);else bar(366,y-6,156);
    });
    check(331,495,t>=7.89);text('已确认数据范围及写入影响',362,493,22,ink,true);
    btn('确认发布',843,537,164,50);
  }else{
    modal('版本管理',306,208,708,272);
    bar(338,314,222,13,gray);btn('v1',372,365,102,48,2,24);bar(504,381,180);
  }
}
const scenes=[create,drop,adjust,fields,wire,reuse,code,publish];
// Keep the desktop frame stationary across all the additional lessons.
function extraScene(key,t,m){
  const effects=key==='style'||key==='action';
  const entry={
    source:['数据源','数据源',3,0],mount:['组件管理','附属组件管理',3,2],
    menu:['菜单管理','菜单管理',1,2],graph:['中台设计','中台设计   /   关系图',4,0]
  }[key];
  shell({edit:key!=='cell',dock:key==='template'?'模板':''});
  if(effects||key==='cell'){
    const w=effects?639:972;
    panel(267,88,w,487);
    bar(301,125,142,14,gray);
    if(effects)btn('样式与交互',710,108,174,44,2);
    const scale=key==='style'&&t>8.13?1+.03*Math.sin((t-8.13)*7):1;
    const dx=(scale-1)*w/2;
    rect(291-dx,179,w-48+2*dx,53,8,key==='style'&&t>=5?blue:pale);
    rows(305,247,w-99,5,48);
    if(key==='cell'){
      if(t>=1.23)input(583,241,174,typed('36',t,3.9),t<4.66);
      if(t>=4.66&&t<6.9)btn('提交入库',940,506,190);
      if(t>=6.9)text('✓ 已提交',967,529,24,blue,true);
      return;
    }
    if(t<(key==='style'?1.05:.82))return;
    libraryHead('组件设置',937,363);
    const mode=key==='action'&&t>=2?2:key==='style'&&t>=6.36?1:0;
    ['样式库','动效库','动作库'].forEach((s,i)=>btn(s,950+113*i,143,108,42,i===mode?2:3,20));
    if(mode===2){
      text('悬停说明',958,215,22,ink,true);
      input(957,239,320,t<3.4?'等待时间':'1 秒');
      input(957,323,320,typed('按月汇总',t,4.7),t>=4.7&&t<6.3);
      btn(t<6.3?'应用到当前对象':'✓ 已应用',957,468,320);
      if(t>8.1)btn('按月汇总',418,202,183,56,1);
    }else{
      for(let j=0;j<3;j++){
        rect(960,241+100*j,312,84,14,white,j?line:blue);
        for(let k=0;k<3;k++)bar(977,254+100*j+20*k,mode?135+60*Math.sin(t*5+k):264,11,k?soft:blue);
      }
      if(m.dragging){target(280,100,610,462);dragTrail(m,mode?'动效':'表格样式')}
    }
    return;
  }
  blank();
  if(key==='template'){
    if(t<1)return;
    if(t<2.5){panel(405,347,296,220);btn('台账模板',420,408,266,52,2);return}
    if(t<3.8){
      libraryHead('模板');rect(819,197,425,241,12,white,line);bar(840,216,379,34,pale);
      rows(845,266,350,3);btn('使用此模板新建',903,493,312);return;
    }
    if(t<7.9){
      modal('从模板新建画布',363,118,592,425);
      input(393,221,530,typed('月度复盘',t,6.4),t>=6);
      btn('使用此模板新建',398,357,518,99,2);
    }else table(108,402,{style:true});
    return;
  }
  const [label,title,group,index]=entry;
  if(key==='mount'&&t>=6.4){
    flyout(1,'积木库',3,t>=7.1&&t<=7.8);
    if(t>7.8){libraryHead('积木库');btn('进阶组件',799,223,212,45,2);rows(813,284,364,4)}
    return;
  }
  if(t<1.2)return flyout(group,label,index,t>=.4);
  modal(title,290,110,730,435);
  if(key==='menu'){
    ['首页','月度复盘','项目表格'].forEach((v,i)=>{
      grip(342,224+i*61);input(373,200+i*61,242,v);
      input(647,200+i*61,313,i===1&&t>=3.6?typed('分析',t,3.6):'未分组',i===1&&t>=3.6&&t<6.8);
    });
    btn(t<6.8?'保存菜单':'✓ 已保存',760,453,200);
  }else if(key==='source'){
    btn('已接入数据源',323,195,228,44,3);
    btn('外部 HTTP 接口',583,195,394,44,t>=2.25?2:0);
    if(t>=2.25){
      input(324,284,650,typed('https://example.org/data',t,3.4),t>=3.4&&t<5);
      if(t>5)text('✓ 测试通过',328,381,22,blue,true);
      btn('测试接口',503,436,187,44,2);btn(t>=7.4?'✓ 已注册':'注册并拉取数据',710,436,263);
    }
  }else if(key==='mount'){
    btn(t>=3.6?'✓ 已挂载':'挂载本机进阶库',655,227,312);bar(329,240,234,20,gray);
    rows(330,335,600,3);
  }else{
    if(t<2.24){btn('编辑关系',780,193,192);rows(345,273,615,4);return}
    btn('数据表',350,275,202,103,2);btn('页面',782,275,180,103,2);
    dot(553,328,13,blue);dot(782,328,13,blue);
    if(m.dragging)dragTrail(m);
    if(t>=5.08)pathLine([[553,328],[782,328]],blue,5);
    if(t>=5.08&&t<7.66){
      panel(575,214,409,292);text('绑定数据源',598,259,24,ink,true);
      input(598,335,356,t>6.4?'数据表格':'选择目标',true);btn('保存连接',737,427,212);
    }
    if(t>=7.66)text('✓ 已同步到页面',554,440,24,blue,true);
  }
}
function caption(c,t){
  let note=c.notes.findLast(([a])=>t>=a)[1];
  if(c.id===3&&t>=4.17&&t<4.78)note='加入画布后按 Esc 收起面板';
  if(c.id===4&&t>=6.28&&t<7.96)note='点击「应用列排版」';
  if(c.id===6&&t<1.5)note='点「搭建画布」，再点组合顶部的「保存组合」';
  if(c.id===6&&t>=3.93&&t<6.4)note='新建「月度复盘」，选择空白自由画布';
  if(c.id===7&&t<2.19)note='点「搭建画布」，从底栏打开「代码」';
  if(c.id===7&&t>=12.3&&t<14.72)note='点击「AI 生成代码」，核对示例响应';
  if(c.id===7&&t>=14.72&&t<16.96)note='运行并热更新，再点「完成」';
  if(c.id===8&&t>=12.09)note='从左侧菜单打开已发布的画布';
  rect(0,653,1320,90,0,white);
  bar(0,651,1320,3);bar(0,651,Math.max(1,1320*t/c.seconds),3,blue);
  btn(num(c.id)+'  '+(c.label||c.title),36,670,163,55,2,27);
  text(note.replaceAll('−','-'),228,696,32,ink,true,'left',1036);
}
function paint(c,t,events){
  g.save();g.scale(W/1320,W/1320);g.lineCap='round';g.lineJoin='round';
  const bind=c.key==='source'&&canvas.hasAttribute('data-bind');
  if(bind){
    c={...c,label:'绑定数据源',notes:[[0,'打开表格的「配置数据源」'],[3,'选择已有的数据源'],[6,'核对后点击「保存并绑定」']]};
    events=[{t:1.8,x:640,y:179,kind:'tap'},{t:4.5,x:856,y:291,kind:'tap'},{t:7.5,x:888,y:454,kind:'tap'}];
  }
  const m=motionAt(events,t);
  if(bind){
    shell({edit:false});panel(260,108,1010,165);
    text('未绑定数据源',305,179,28,muted,true);btn('配置数据源',515,148,218,61,2,26);
    if(t>=1.8){
      modal('配置数据源',364,124,640,392);
      text('选择已有数据源',396,228,24,muted);
      btn(t<4.5?'选择数据源…    ﹀':'项目台账    ﹀',396,260,548,61,2,26);
      btn('保存并绑定',776,426,185,56,t<4.5?3:1,25);
    }
  }else if(c.id>8)extraScene(c.key,t,m);else scenes[c.id-1](t,m);
  pointer(m,t,c.seconds);caption(c,t);g.restore();
}
return {paint,gestures};
}
if(typeof module!=="undefined"&&module.exports)module.exports=lessonScenes;
