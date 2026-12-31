// Adapt the same lesson clock used by the video controls to local vector drawing.
function lessonPlayer(canvas,timeline){
  const {paint,gestures}=lessonScenes(canvas);
  const events=timeline.map(gestures);
  let position=0,base=0,rate=1,lastFrame=-1;
  const clock=()=>performance.now()/1000;
  return {
    paused:true,readyState:4,
    get currentTime(){return this.paused?position:position+(clock()-base)*rate},
    set currentTime(value){position=value;base=clock();lastFrame=-1;this.draw()},
    set playbackRate(value){this.currentTime=this.currentTime;rate=value},
    async play(){
      if(!this.paused)return;
      this.paused=false;base=clock();this.onplay();
    },
    pause(){
      if(this.paused)return;
      position=this.currentTime;this.paused=true;this.onpause();
    },
    draw(){
      const t=this.currentTime,frame=Math.floor(t*24);
      if(frame===lastFrame)return;
      lastFrame=frame;
      const i=timeline.findLastIndex(c=>t>=c.start);
      const c=timeline[i];
      paint(c,Math.min(t-c.start,c.seconds),events[i]);
    }
  };
}
