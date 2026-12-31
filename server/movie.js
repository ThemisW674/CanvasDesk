  // The recording is a transient sequence of local stills. Exports use the same edited holds as playback.
  async function moviePaint(context,frame,pointer=true){
    const bitmap=await createImageBitmap(frame.image);
    const {width:w,height:h}=context.canvas;
    const {x:cx,y:cy,zoom}=frame.view||{x:.5,y:.5,zoom:1};
    const left=cx-.5/zoom,top=cy-.5/zoom;
    try{
      context.drawImage(bitmap,left*bitmap.width,top*bitmap.height,bitmap.width/zoom,bitmap.height/zoom,0,0,w,h);
    }finally{bitmap.close();}
    if(frame.caption){
      context.save();
      const size=Math.max(12,Math.round(Math.min(w/39,h/21,30)));
      context.font='600 '+size+'px -apple-system,system-ui,sans-serif';
      const pad=size*.62,bottom=h-size*.72;
      const width=Math.min(w-2*pad,context.measureText(frame.caption).width+2*pad);
      context.fillStyle='rgba(13,24,42,.86)';
      context.beginPath();context.roundRect(pad,bottom-2*size,width,2*size,size*.45);context.fill();
      context.fillStyle='#fff';context.textBaseline='middle';
      context.fillText(frame.caption,pad*2,bottom-size,width-2*pad);
      context.restore();
    }
    if(!pointer||!frame.point)return;
    const {x,y,click}=frame.point;
    const scale=Math.max(.7,w/990);
    context.save();context.translate(w*(x-left)*zoom,h*(y-top)*zoom);context.scale(scale,scale);
    if(click){
      context.fillStyle='#1082ff44';context.strokeStyle='#1479ff';context.lineWidth=2;
      context.beginPath();context.arc(0,0,14,0,2*Math.PI);context.fill();context.stroke();
    }
    context.beginPath();context.moveTo(0,0);context.lineTo(1,17);context.lineTo(5,13);
    context.lineTo(9,20);context.lineTo(12,18);context.lineTo(8,11);context.lineTo(14,11);
    context.closePath();context.strokeStyle='white';context.lineWidth=2;context.stroke();
    context.fillStyle='#15243b';context.fill();context.restore();
  }
  const movieFormat=()=>typeof MediaRecorder==='function'&&HTMLCanvasElement.prototype.captureStream&&
    ['video/mp4;codecs=avc1.42E01E','video/mp4','video/webm;codecs=vp9','video/webm'].find(t=>MediaRecorder.isTypeSupported(t));
  async function movieVideo(context,frames,pointer,progress,signal){
    const mime=movieFormat();
    if(!mime)throw Error('此环境不支持视频编码，可直接导出 GIF。');
    const chunks=[],stream=context.canvas.captureStream(24);
    let writer;
    try{
      writer=new MediaRecorder(stream,{mimeType:mime,videoBitsPerSecond:4600000});
      const done=new Promise(resolve=>writer.onstop=resolve);
      let failed=false;
      writer.ondataavailable=e=>{if(e.data?.size)chunks.push(e.data);};
      writer.onerror=()=>{failed=true;};
      await moviePaint(context,frames[0],pointer);
      writer.start();
      let end=performance.now();
      for(const [i,f] of frames.entries()){
        if(failed||document.hidden)throw Error('视频导出中断，请保持窗口可见或尝试 GIF。');
        signal.throwIfAborted();
        await moviePaint(context,f,pointer);
        end+=f.hold;
        progress((i+1)/frames.length);
        // End the last displayed hold with a paint one frame before stop.
        const last=i===frames.length-1;
        while(end-performance.now()>(last?58:410)){
          await new Promise(r=>setTimeout(r,Math.min(350,end-performance.now()-(last?37:50))));
          signal.throwIfAborted();
          context.drawImage(context.canvas,0,0,1,1,0,0,1,1);
        }
        await new Promise(r=>setTimeout(r,Math.max(0,end-performance.now())));
      }
      if(writer.state!=='inactive')writer.stop();
      await Promise.race([done,new Promise(r=>setTimeout(r,5000))]);
      if(failed||!chunks.length)throw Error('此设备无法保存视频，请改用 GIF。');
      return new Blob(chunks,{type:mime.split(';')[0]});
    }finally{
      if(writer&&writer.state!=='inactive')writer.stop();
      stream.getTracks().forEach(t=>t.stop());
    }
  }

  // Use one palette for the entire GIF so that unchanged text does not flicker.
  const movieBin=(p,i)=>((p[i]&248)<<7)|((p[i+1]&248)<<2)|(p[i+2]>>3);
  async function moviePalette(ctx,frames,signal){
    const count=new Uint32Array(32768),sums=new Uint32Array(32768*3);
    const {width,height}=ctx.canvas;
    const n=Math.min(frames.length,9);
    for(let j=0;j<n;j++){
      signal.throwIfAborted();
      await moviePaint(ctx,frames[Math.round((frames.length-1)*j/Math.max(1,n-1))],false);
      const p=ctx.getImageData(0,0,width,height).data;
      for(let i=0;i<p.length;i+=12){
        const k=movieBin(p,i);count[k]++;
        for(let c=0;c<3;c++)sums[3*k+c]+=p[i+c];
      }
    }
    const colors=[];
    for(let i=0;i<count.length;i++)if(count[i])
      colors.push([0,1,2].map(c=>Math.round(sums[3*i+c]/count[i])).concat(Math.sqrt(count[i])));
    function pack(rows){
      const min=[255,255,255],max=[0,0,0],sum=[0,0,0];
      let weight=0;
      for(const rgb of rows){
        weight+=rgb[3];
        for(let c=0;c<3;c++){
          min[c]=Math.min(min[c],rgb[c]);max[c]=Math.max(max[c],rgb[c]);sum[c]+=rgb[c]*rgb[3];
        }
      }
      const spread=max.map((v,i)=>v-min[i]),range=Math.max(...spread);
      return {rows,weight,channel:spread.indexOf(range),score:range*Math.sqrt(weight),color:sum.map(v=>Math.round(v/weight))};
    }
    const boxes=[pack(colors)];
    while(boxes.length<251){
      let best=0;
      for(let i=1;i<boxes.length;i++)if(boxes[i].score>boxes[best].score)best=i;
      const {rows,weight,channel,score}=boxes[best];
      if(!score)break;
      rows.sort((a,b)=>a[channel]-b[channel]);
      let w=0,k=0;
      while(k<rows.length-1&&w<weight/2)w+=rows[k++][3];
      boxes[best]=pack(rows.slice(0,k));boxes.push(pack(rows.slice(k)));
    }
    const values=boxes.map(box=>box.color).concat([[255,255,255],[0,0,0],[20,121,255],[21,36,59]]);
    const table=new Uint8Array(768),lookup=new Uint8Array(32768);
    values.forEach((c,i)=>table.set(c,i*3));
    for(let bin=0;bin<lookup.length;bin++){
      const r=(bin>>10)*8+4,g=((bin>>5)&31)*8+4,b=(bin&31)*8+4;
      let distance=Infinity;
      for(let i=0;i<values.length;i++){
        const color=values[i];
        const next=(r-color[0])**2*3+(g-color[1])**2*4+(b-color[2])**2*2;
        if(next<distance){lookup[bin]=i;distance=next;}
      }
    }
    return {table,lookup};
  }

  // GIF variable-width code stream. A clear code resets a full 12-bit dictionary.
  function movieCodes(indices){
    const dictionary=new Map(),bytes=new Uint8Array(indices.length*2+32);
    let next=258,bits=9,pending=0,shift=0,len=0;
    function emit(code){
      pending|=code<<shift;shift+=bits;
      while(shift>=8){bytes[len++]=pending&255;pending>>>=8;shift-=8;}
    }
    emit(256);
    let prefix=indices[0];
    for(let i=1;i<indices.length;i++){
      const c=indices[i],pair=prefix*256+c,code=dictionary.get(pair);
      if(code!==undefined){prefix=code;continue;}
      emit(prefix);
      if(next<4096){
        dictionary.set(pair,next++);
        if(next>(1<<bits)&&bits<12)bits++;
      }else{
        emit(256);next=258;bits=9;dictionary.clear();
      }
      prefix=c;
    }
    emit(prefix);
    if(next===(1<<bits)&&bits<12)bits++;
    emit(257);
    if(shift)bytes[len++]=pending&255;
    const blocks=new Uint8Array(len+Math.ceil(len/255)+1);
    for(let start=0,pos=0;start<len;start+=255){
      const size=Math.min(255,len-start);blocks[pos++]=size;
      blocks.set(bytes.subarray(start,start+size),pos);pos+=size;
    }
    return blocks;
  }
  async function movieGif(ctx,frames,pointer,progress,signal,repeat){
    const {width:w,height:h}=ctx.canvas;
    const {table,lookup}=await moviePalette(ctx,frames,signal);
    const chunks=[new TextEncoder().encode('GIF89a'),new Uint8Array([w,w>>8,h,h>>8,247,0,0]),table];
    if(repeat)chunks.push(new Uint8Array([33,255,11]),new TextEncoder().encode('NETSCAPE2.0'),new Uint8Array([3,1,0,0,0]));
    let previous=new Uint8Array(w*h).fill(255),pixels=new Uint8Array(w*h),last,bytes=0;
    let elapsed=0,encoded=0;
    for(const [i,frame] of frames.entries()){
      signal.throwIfAborted();
      await moviePaint(ctx,frame,pointer);
      const p=ctx.getImageData(0,0,w,h).data;
      let left=w,top=h,right=-1,bottom=-1;
      for(let y=0,k=0;y<h;y++){
        for(let x=0;x<w;x++,k++){
          pixels[k]=lookup[movieBin(p,k*4)];
          if(pixels[k]===previous[k])continue;
          if(left>x)left=x;if(right<x)right=x;if(top>y)top=y;bottom=y;
        }
      }
      if(right>=left){
        const dw=right-left+1,dh=bottom-top+1;
        const delta=new Uint8Array(dw*dh);
        for(let y=top,k=0;y<=bottom;y++){
          for(let x=left,index=y*w+x;x<=right;x++,index++,k++)
            delta[k]=pixels[index]===previous[index]?255:pixels[index];
        }
        // Disposal 1 retains the previous image beneath this changed rectangle.
        last=new Uint8Array([33,249,4,5,0,0,255,0,44,left,left>>8,top,top>>8,dw,dw>>8,dh,dh>>8,0,8]);
        const data=movieCodes(delta);bytes+=data.length;
        if(bytes>96*1024*1024)throw Error('GIF 超过 96 MB，请缩短片段、降低尺寸或使用视频。');
        chunks.push(last,data);
        [pixels,previous]=[previous,pixels];
      }
      elapsed+=frame.hold;
      const delay=Math.max(2,Math.round(elapsed/10)-encoded);
      const total=delay+last[4]+256*last[5];last[4]=total;last[5]=total>>8;encoded+=delay;
      progress((i+1)/frames.length);
      if(i%5===0)await new Promise(r=>setTimeout(r,0));
    }
    return new Blob([...chunks,new Uint8Array([59])],{type:'image/gif'});
  }
