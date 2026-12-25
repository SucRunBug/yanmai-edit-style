/* S19 adapter. All coordinates use the 1920×1080 design grid. */
(()=>{
  const T=window.TRACK,D=T.curves,terms=T.terms,cv=document.querySelector('#frame');
  const c=cv.getContext('2d',{alpha:false}),src=new Image(),red='#963a3f',ink='#282422',white='#fdfdfb';
  const clamp=t=>Math.max(0,Math.min(1,t)),mix=(a,b,t)=>a+(b-a)*clamp(t);
  function sample(seq,t,col){
    const at=n=>col==null?seq[n]:seq[n][col],q=clamp(t)*(seq.length-1),i=Math.floor(q);
    return mix(at(i),at(Math.min(i+1,seq.length-1)),q-i);
  }
  function progress(seq,t,col){
    const a=sample(seq,0,col),b=sample(seq,1,col);
    return clamp((sample(seq,t,col)-a)/(b-a));
  }
  function rect(x,y,w,h,color,r=0){
    if(w<=0||h<=0)return;
    c.fillStyle=color;c.beginPath();c.roundRect(x,y,w,h,r);c.fill();
  }
  function mask(x,y,w,h,fn){
    if(w<=0||h<=0)return;
    c.save();c.beginPath();c.rect(x,y,w,h);c.clip();fn();c.restore();
  }
  function font(s){c.font='bold '+s+'px "DIN Condensed","Arial Narrow","Helvetica Neue","PingFang SC",sans-serif'}
  function label(text,x,y,size,width,color,align='center',shadow=0){
    c.save();c.textBaseline='middle';c.textAlign=align;font(size);
    if(shadow){c.fillStyle=white;c.fillText(text,x+shadow,y,width)}
    c.fillStyle=color;c.fillText(text,x,y,width);c.restore();
  }
  const X=1016,baseY=702,available=840;
  const layout=count=>{
    const s=Math.min(1,available/(count*320+(count-1)*84));
    return [320*s,84*s,s];
  };
  function grid(t){
    let [w,g,s]=layout(1);
    for(let i=1;i<terms.length;i++){
      const dt=t-terms[i].cue;
      if(dt<-.52)break;
      const a=progress(D.shrinks[i===2?0:1],(dt+.52)/.52);
      const end=layout(i+1);w=mix(w,end[0],a);g=mix(g,end[1],a);s=w/320;
    }
    return [w,g,s];
  }
  function input(t,invert=false){
    T.labels.forEach((value,i)=>{
      const dt=t-(.32+i*.30),s=sample(D.icon,dt/.25);
      if(dt<0)return;
      const y=585+112*i+(T.labels.length===1?50:0);
      const col=invert?red:white;
      rect(118-27*s,y-27*s,54*s,54*s,col,28*s);
      label(String(i+1),118,y+1,38*s,36*s,invert?white:red);
      if(dt<.1)return;
      const cs=[...value],n=Math.floor(cs.length*clamp((dt-.1)/.29));
      const word=cs.slice(0,n).join('');
      font(63);const scale=Math.min(1,654/c.measureText(value).width);
      const width=c.measureText(word).width*scale;
      if(n)label(word,186,y,63,width,col,'left');
      if(n<cs.length)rect(192+width,y+30,32,6,col);
    });
  }
  function plate(t){
    rect(0,0,1920,1080,'#ebeae7');
    const [l,u,r,b]=T.box,sw=r-l,sh=b-u,s=Math.min(790/sw,456/sh);
    const dx=956*(sample(D.panel,t/.36)/956-1);
    c.save();c.translate(dx,0);rect(0,0,956,1080,red);
    const x=(956-sw*s)/2,y=283-sh*s/2;
    rect(x-3,y-3,sw*s+6,sh*s+6,white);
    c.drawImage(src,l,u,sw,sh,x,y,sw*s,sh*s);
    input(t);c.restore();
  }
  function transfer(t){
    const dt=t-terms[0].cue;
    if(dt<-.18)return;
    const a=terms[0],fly=(dt-.45)/.84;
    const p=progress(D.card,fly,0),v=progress(D.card,fly,1);
    const x=mix(90,X,p),y=mix(mix(495,803,progress(D.drop,(dt+.18)/.46)),630,v);
    const w=mix(722,320,progress(D.card,fly,2)),h=mix(134,72,p);
    const expand=progress(D.icon,(dt-1.29)/.52);
    if(dt<1.81){
      const alpha=1-progress(D.cardAlpha,(dt-1.29)/.52);
      c.save();c.globalAlpha=alpha;rect(x,y,w,h,white,12*(1-p));c.restore();
      if(p>0){c.strokeStyle=red;c.lineWidth=3*p;c.strokeRect(x,y,w,h)}
      if(dt<=.28)mask(x,y,w,h,()=>input(t,true));
      const cy=y+h/2,xx=x+w/2;
      if(y>741||fly>=0){
        const numX=mix(xx-w*.145,xx,expand),unitX=mix(xx+w*.245,xx,expand);
        label(a.value,numX,cy-mix(0,135,expand),mix(h*.81,175,expand),mix(w*.57,316,expand),red,'center',4*expand);
        label(a.unit,unitX,cy,mix(h*.46,44,expand),mix(w*.42,300,expand),red);
      }
      return;
    }
    const [width,,s]=grid(t);
    c.strokeStyle=red;c.lineWidth=3*s;c.strokeRect(X,baseY-72*s,width,72*s);
    label(a.value,X+width/2,baseY-171*s,175*s,width-4,red,'center',4*s);
    label(a.unit,X+width/2,baseY-36*s,44*s,width-12,red);
  }
  function factor(i,t){
    const f=terms[i],dt=t-f.cue;if(dt<-.32)return;
    const [w,g,s]=grid(t),x=X+(w+g)*i,y=baseY-72*s;
    const k=sample(D.icon,(dt+.32)/.32);
    label('×',x-g/2,baseY-166*s,75*s*k,g*.85,ink);
    const masks=D.wipes[i-1];
    let cut=0;
    masks.forEach((path,z)=>{
      const q=(dt+.19-[0,.08,.16][z])/.38;
      cut=progress(path,q);if(cut>0)rect(x+w*(1-cut)+(z===1?3*s:0),y,w*cut,72*s,['#f1c610',white,ink][z]);
    });
    mask(x+w*(1-cut),y,w*cut,72*s,()=>label(f.unit,x+w/2,y+36*s,44*s,w-14,white));
    const rise=progress(D.rise[i-1],dt/.5);
    mask(x-3,305,w+12,y-305,()=>{
      label(f.value,x+w/2,baseY-(171*rise-18*(1-rise))*s,175*s,w-4,ink,'center',4*s);
    });
  }
  function total(t){
    const active=terms.filter(f=>f.show&&t>=f.cue);
    if(!active.length)return;
    const f=active.at(-1),dt=t-f.cue,[w,g]=grid(t);
    const count=terms.filter(f=>f.cue<=t+.32).length;
    const end=X+count*(w+g)-g,span=end-X;
    c.save();c.strokeStyle=red;c.lineWidth=3;c.setLineDash([11,10]);
    mask(X-4,315,(span+8)*clamp((t-active[0].cue)/.44),105,()=>{
      c.beginPath();c.moveTo(X,411);c.lineTo(X,340);c.lineTo(end,340);c.lineTo(end,411);c.stroke();
    });c.restore();
    const prev=active.at(-2),change=progress(D.count,dt/1.12,0);
    let value=f.total,unit=f.totalUnit;
    const suffix=unit.includes('/')?unit.split('/')[1]:null;
    if(prev&&change<1){
      const num=mix(Number(prev.total),Number(f.total),change);
      const precision=Math.max(...[f,prev].map(v=>(v.total.split('.')[1]||'').length));
      value=num.toFixed(precision);
    }
    const lift=progress(D.rise21,dt/.54),mid=X+span/2;
    const us=Math.min(.39*span,Math.max(85,[...unit].length*64));
    font(166);const vs=Math.min(span-us-28,c.measureText(value).width);
    const start=mid-(us+vs+20)/2;
    mask(X-12,74,span+25,239,()=>{
      label(value,start,220+(prev?0:183*(1-lift)),166,vs,red,'left',4);
      label(unit,start+vs+20,239+(prev?0:149*(1-progress(D.rise21,(dt-.09)/.51))),suffix?64:83,us,red,'left',3);
    });
  }
  window.drawFrame=n=>{
    c.setTransform(T.width/1920,0,0,T.height/1080,0,0);
    const t=n/T.fps;plate(t);transfer(t);
    for(let i=1;i<terms.length;i++)factor(i,t);
    total(t);return n;
  };
  src.src=window.PLATES["source.png"];
  window.paperReady=src.decode().then(()=>document.fonts.ready);
})();
