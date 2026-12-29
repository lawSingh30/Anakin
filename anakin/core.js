'use strict';
(() => {
 const count=1150, dots=[], gold=Math.PI*(3-Math.sqrt(5))
 for(let i=0;i<count;i++){
  const y=1-2*(i+.5)/count, r=Math.sqrt(1-y*y), a=gold*i
  dots.push([r*Math.cos(a),y,r*Math.sin(a),i])
 }
 let previous=0, phase=0, intensity=0, lastCanvas, lastMode
 const reduce=matchMedia('(prefers-reduced-motion: reduce)')
 function paint(now){
  requestAnimationFrame(paint)
  if(document.hidden)return
  const canvas=document.getElementById('particle-core')
  if(!canvas)return
  const mode=canvas.closest('[data-mode]').dataset.mode
  const still=reduce.matches||localStorage.anakinMotion==='off'
  if(still&&canvas===lastCanvas&&mode===lastMode)return
  if(now-previous<32&&canvas===lastCanvas)return
  previous=now
  lastCanvas=canvas;lastMode=mode
  const w=canvas.clientWidth,h=canvas.clientHeight
  if(!w||!h)return
  const d=Math.min(devicePixelRatio||1,1.75)
  if(canvas.width!==Math.round(w*d)||canvas.height!==Math.round(h*d)){
   canvas.width=Math.round(w*d);canvas.height=Math.round(h*d)
  }
  const ctx=canvas.getContext('2d')
  ctx.setTransform(d,0,0,d,0,0)
  ctx.clearRect(0,0,w,h)
  const level={listening:.7,working:1,speaking:.9,review:.35,error:.1,stopped:0,idle:.18}[mode]
  intensity+=(level-intensity)*.08
  if(!still)phase+=.007+intensity*.024
  const time=still?1.3:phase
  const cx=w/2,cy=h/2, radius=Math.min(w*.35,h*.405)
  const glow=ctx.createRadialGradient(cx,cy,0,cx,cy,radius*1.68)
  glow.addColorStop(0,'rgba(54,103,164,.17)')
  glow.addColorStop(.58,'rgba(29,66,117,.11)')
  glow.addColorStop(1,'rgba(8,14,23,0)')
  ctx.fillStyle=glow;ctx.fillRect(0,0,w,h)
  const spin=Math.cos(time), sin=Math.sin(time), tilt=.29
  for(const [x,y,z,i] of dots){
   const depth=z*spin-x*sin, lateral=x*spin+z*sin
   const vertical=y*Math.cos(tilt)-depth*Math.sin(tilt)
   const forward=y*Math.sin(tilt)+depth*Math.cos(tilt)
   const ribbon=Math.sin(8*y+5*lateral+time*3)
   const pulse=1+(.045+intensity*.08)*Math.sin(time*2)+ribbon*(.057+intensity*.092)
   const perspective=1/(1-forward*.24)
   const px=cx+lateral*radius*pulse*perspective, py=cy+vertical*radius*pulse*perspective
   const alpha=.13+Math.max(0,forward)*.45+Math.max(0,ribbon)*.20
   const size=(i%19===0?2.2:1.05)*perspective
   ctx.fillStyle=i%19===0?'rgba(210,235,255,'+Math.min(.95,alpha+.22)+')':'rgba(126,185,241,'+alpha+')'
   ctx.fillRect(px,py,size,size)
  }
 }
 requestAnimationFrame(paint)
})();
