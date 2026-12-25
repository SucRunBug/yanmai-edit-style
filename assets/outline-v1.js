/* S15. World-space curves shared by template playback and new stills. */
(() => {
  const T=window.TRACK, images={}, canvas=document.getElementById('frame');
  const ctx=canvas.getContext('2d',{alpha:false});
  const sample=document.createElement('canvas');
  sample.width=T.width;sample.height=T.height;
  const p=sample.getContext('2d',{alpha:false});
  window.paperReady=Promise.all(Object.entries(window.PLATES).map(async ([key,src])=>{
    let im=new Image(); im.src=src; await im.decode(); images[key]=im;
  }));
  function shape(d){
    const s=document.createElementNS('http://www.w3.org/2000/svg','path');
    s.setAttribute('d',d);
    return {path:new Path2D(d),length:s.getTotalLength()};
  }
  function roundPath([x,y,w,h],r){
    const l=x,u=y,f=x+w,b=y+h;
    return shape('M'+(l+r)+' '+u+' A'+r+' '+r+' 0 0 0 '+l+' '+(u+r)+' V'+(b-r)+
    ' A'+r+' '+r+' 0 0 0 '+(l+r)+' '+b+' H'+(f-r)+' A'+r+' '+r+' 0 0 0 '+f+' '+(b-r)+
    ' V'+(u+r)+' A'+r+' '+r+' 0 0 0 '+(f-r)+' '+u+' Z');
  }
  const mix=(a,b,f)=>a+(b-a)*f;
  function curve([start,values],t,before=0){
    const n=t-start;
    if(n<0)return before;
    if(n>=values.length-1)return values[values.length-1];
    const j=Math.floor(n); return mix(values[j],values[j+1],n-j);
  }
  function pose(track,t){
    t=Math.min(track.length-1,Math.max(0,t));
    const i=Math.floor(t),a=track[i],b=track[Math.min(track.length-1,i+1)];
    return a.map((v,j)=>mix(v,b[j],t-i));
  }
  function trim(path,r,col,width,cap='round',join='round'){
    if(r<=0)return;
    p.strokeStyle=col;p.lineWidth=width;p.lineCap=cap;p.lineJoin=join;
    if(r<1)p.setLineDash([r*path.length,2*path.length]);
    p.stroke(path.path);p.setLineDash([]);
  }
  const items=T.items.map(a=>({...a,red:shape(a.path),
    line:shape('M'+a.lead.map(pt=>pt.join(' ')).join(' L')),
    frame:a.window&&roundPath(a.window,a.radius),chip:a.plate&&roundPath(a.plate,a.corner)}));
  function label(a,tag,x,y,w,h){
    const src=tag?a.tagArt:a.nameArt;
    if(src){p.drawImage(images[src],x,y,w,h);return}
    const text=tag?a.tag:a.title;
    p.save();
    p.translate(x+w/2,y+h/2);
    p.font='400 '+(h*.94)+'px "PingFang SC","Microsoft YaHei",sans-serif';
    p.textAlign='center';p.textBaseline='alphabetic';
    const m=p.measureText(text);
    const width=m.actualBoundingBoxLeft+m.actualBoundingBoxRight;
    const height=m.actualBoundingBoxAscent+m.actualBoundingBoxDescent;
    p.scale(Math.min(.94,w/Math.max(width,1)),Math.min(1.08,h/Math.max(height,1)));
    p.fillStyle=tag?T.ink:a.ink;
    if(!tag){p.shadowColor=a.shadow;p.shadowBlur=4*T.unit;}
    p.fillText(text,(m.actualBoundingBoxLeft-m.actualBoundingBoxRight)/2,
               (m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2);
    p.restore();
  }
  function role(a,t){
    if(t<a.outline[0] || t>=a.end)return;
    p.save();
    for(const [start,end] of a.hide||[]){
      const fade=4*T.fps/25;
      if(t>=start-fade && t<end+fade)p.globalAlpha=Math.min(1,Math.max(0,(start-t)/fade,(t-end)/fade));
    }
    trim(a.red,curve(a.outline,t),T.stroke,a.weight,'round',a.join);
    if(a.shadow){
      p.save();p.shadowColor=a.shadow;p.shadowBlur=2*T.unit;
      trim(a.line,curve(a.draw,t),a.shadow,a.lineWidth+1.25*T.unit,'butt');p.restore();
    }
    trim(a.line,curve(a.draw,t),a.ink,a.lineWidth,'butt');
    const last=pose(T.frames,t-.5),next=pose(T.frames,t+.5);
    const dx=(next[0]-last[0])*a.ref[0]+next[1]-last[1];
    const dy=(next[0]-last[0])*a.ref[1]+next[2]-last[2];
    const bias=(Math.abs(dy)>3||Math.abs(dx)>3)? .23/pose(T.frames,t)[0]:0;
    p.save();p.translate(dx*bias,dy*bias);
    if(t>=a.dy[0]){
      p.save();p.beginPath();p.rect(...a.clip);p.clip();
      const [x,y,w,h]=a.name;
      label(a,false,x,y+curve(a.dy,t),w,h);
      p.restore();
    }
    if(a.chip && t>=a.colorIn[0]){
      p.save();p.beginPath();p.rect(...a.tagClip);p.clip();
      const offset=curve(a.colorIn,t);
      p.save();p.translate(a.horizontal?offset:0,a.horizontal?0:offset);
      p.fillStyle=T.tag;p.fill(a.chip.path);p.restore();
      if(t>=a.typeIn[0]){
        const off=curve(a.typeIn,t),[x,y,w,h]=a.letters;
        label(a,true,x+(a.horizontal?off:0),y+(a.horizontal?0:off),w,h);
      }
      p.restore();
    }
    p.restore();p.restore();
  }
  function inset(a,t,n){
    if(!a.frame||n<a.border[0]||n>=a.out)return;
    const v=a.views.filter(([on])=>n>=on).at(-1);
    if(v && (!T.flicker || n!==v[0]+1)){
      p.save();p.clip(a.frame.path);
      const image=images[v[1]];
      if(a.crop)p.drawImage(image,...a.crop);
      else{
        const [x,y,w,h]=a.window;
        const s=Math.max(w/image.width,h/image.height);
        p.drawImage(image,x+(w-s*image.width)/2,y+(h-s*image.height)/2,s*image.width,s*image.height);
      }
      p.restore();
    }
    trim(a.frame,curve(a.border,t),T.ink,a.rim,'round');
  }
  function paint(t,n){
    const [s,x,y]=pose(T.frames,t);
    p.setTransform(s,0,0,s,x,y);
    p.imageSmoothingEnabled=true;
    p.imageSmoothingQuality='low';
    if(T.glass){
      const [z,u,v]=pose(T.glass,t);
      p.save();p.transform(z,0,0,z,u,v);
      p.drawImage(images.glass,...T.background);p.restore();
    }
    p.drawImage(images.source,...T.source);
    for(const a of items)role(a,t);
    for(const a of items)inset(a,t,n);
  }
  window.drawFrame=n=>{
    const count=T.samples[n];
    for(let j=0;j<count;j++){
      paint(n+((j+.5)/count-.5)*.5*T.fps/25,n);
      ctx.globalAlpha=1/(j+1);ctx.drawImage(sample,0,0);
    }
    ctx.globalAlpha=1;
    return n;
  };
})();
