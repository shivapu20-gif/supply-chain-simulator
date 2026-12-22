export default function render({parentElement: root, data, setTriggerValue}) {
  const host=root.querySelector('.atlas')
  if(!host) return
  // Preserve the camera between Streamlit recalculations.
  const state=host.camera ||= {lon:66,lat:33,zoom:1,active:'DC_NLD',spin:false}
  const $=q=>host.querySelector(q)
  const canvas=$('canvas'), ctx=canvas.getContext('2d')
  const {sin,cos,PI,acos,hypot,max,min}=Math, rad=PI/180
  const cyan='#50edff', mint='#5ef5bf', red='#ff656e', gold='#ffc46c'
  const places={
    SUP_CHN:[106.5,30.6,'China supplier'], SUP_JPN:[139.7,35.7,'Japan supplier'],
    SUP_KOR:[127,37.5,'Korea supplier'], OGW_CHN:[121.5,31.2,'China gateway'],
    OGW_SGP:[103.8,1.3,'Singapore gateway'], DGW_NLD:[4.4,51.9,'Dutch gateway'],
    DGW_GBR:[1.3,51,'UK gateway'], DC_NLD:[6.5,53.2,'Dutch depot'],
    DC_DEU:[9,50.1,'German depot'], MKT_FRA:[2.35,48.85,'France market'],
    MKT_GBR:[-2.24,53.48,'UK market'], MKT_DEU:[13.4,52.5,'Germany market']
  }
  const ids=Object.keys(places)
  const vec=([x,y])=>[cos(y*rad)*sin(x*rad),sin(y*rad),cos(y*rad)*cos(x*rad)]
  const V=Object.fromEntries(ids.map(k=>[k,vec(places[k])]))
  function geography(){
    const [mesh,land]=data.earth
    // Sample the land mask once, then rotate the 3D points with the camera.
    const mask=document.createElement('canvas')
    mask.width=1440; mask.height=720
    const m=mask.getContext('2d')
    for(const polygon of land){
      m.beginPath()
      for(const ring of polygon){
        ring.forEach(([x,y],i)=>m[i?'lineTo':'moveTo'](720+x*4,360-y*4))
        m.closePath()
      }
      m.fill('evenodd')
    }
    const pixels=m.getImageData(0,0,1440,720).data,dots=[],grid=[]
    for(let y=-86;y<87;y+=.86)for(let x=-179.9;x<180;x+=.86/cos(y*rad)){
      if(pixels[4*(Math.floor(360-y*4)*1440+Math.floor(720+x*4))+3]>110)dots.push(vec([x,y]))
    }
    for(let x=-180;x<180;x+=15)grid.push(Array.from({length:181},(_,i)=>vec([x,i-90])))
    for(let y=-75;y<=75;y+=15)grid.push(Array.from({length:361},(_,i)=>vec([i-180,y])))
    return {grid,dots,edges:mesh.map(r=>r.map(vec))}
  }
  const geo=host.geo ||= geography()
  const caps=Object.fromEntries(data.nodes.map(n=>[n.node_id,n.capacity_units]))
  const markets=Object.fromEntries(data.markets.map(n=>[n.market,n]))
  const routes=data.flows.map(a=>{
    const u=V[a.source],v=V[a.target],angle=acos(min(1,max(-1,u.reduce((s,k,i)=>s+k*v[i],0))))
    const path=Array.from({length:81},(_,i)=>{
      const t=i/80, scale=(1+sin(PI*t)*min(.24,angle*.18))/sin(angle)
      return u.map((n,j)=>scale*(n*sin((1-t)*angle)+v[j]*sin(t*angle)))
    })
    return {...a,path,off:!a.route_capacity_units||!caps[a.source]||(!caps[a.target]&&!markets[a.target])}
  })
  const fmt=x=>x.toLocaleString('en-GB',{maximumFractionDigits:2})
  const opt=(value,label)=>new Option(label,value)
  const select=$('select')
  select.replaceChildren(...ids.map(k=>opt(k,places[k][2])),...routes.map(a=>opt(a.arc_id,a.arc_id+' · '+places[a.source][2]+' → '+places[a.target][2])))
  let width,height,r,cx,cy,points=[],lines=[],raf,dirty=true,drag=null,paused=false
  const base=document.createElement('canvas'),bg=base.getContext('2d')
  function resize(){
    width=canvas.clientWidth;height=canvas.clientHeight
    const d=min(devicePixelRatio,2)
    for(const surface of [canvas,base]){
      surface.width=width*d;surface.height=height*d
      surface.getContext('2d').scale(d,d)
    }
    dirty=true
  }
  function detail(id){
    state.active=select.value=id
    const route=routes.find(a=>a.arc_id===id),market=markets[id]
    const flows=route?[route]:routes.filter(a=>a.source===id||a.target===id)
    const volume=route?route.flow_units:market?market.delivered_units:flows.reduce((s,a)=>s+(a.source===id?a.flow_units:0),0)
    const limit=route?route.route_capacity_units:market?market.demand_units:caps[id]
    $('.number').textContent=fmt(volume)+' / '+fmt(limit)
    $('.unit').textContent=route?'Flow / capacity · Other plan: '+fmt(data.other[id]):market?'Delivered / demand':'Flow / capacity'
    $('.links').replaceChildren(...flows.map(a=>{
      const el=document.createElement('button')
      el.textContent=a.arc_id+'  '+(a.target===id?'← '+places[a.source][2]:'→ '+places[a.target][2])
      const b=document.createElement('b')
      b.textContent=a.off?'Offline':fmt(a.flow_units)
      b.style.color=a.off?red:a.flow_units>.0001?mint:'#92a9bf'
      el.append(b);el.onclick=()=>detail(a.arc_id)
      return el
    }))
    const action=$('.action')
    const event={SUP_CHN:'China supplier offline',DC_NLD:'Netherlands depot capacity',A09:'Close route A09'}[id]
    action.hidden=!event
    const reset=event===data.event
    action.textContent=reset?'Restore normal operations':id==='DC_NLD'?'Simulate depot disruption':id==='SUP_CHN'?'Disable China supplier':'Close route A09'
    action.onclick=()=>setTriggerValue('scenario',reset?'Normal operations':event)
    dirty=true
  }
  function redraw(){
    cx=width/2;cy=height*.51;r=min(width*.46,height*.435)*state.zoom
    const a=state.lon*rad,b=state.lat*rad,ca=cos(a),sa=sin(a),cb=cos(b),sb=sin(b)
    function project([x,y,z]){
      const f=x*sa+z*ca
      return [cx+r*(x*ca-z*sa),cy-r*(y*cb-f*sb),f*cb+y*sb]
    }
    bg.clearRect(0,0,width,height)
    const circle=(x,y,n)=>{bg.beginPath();bg.arc(x,y,n,0,2*PI)}
    bg.shadowBlur=13;bg.shadowColor='#17618b'
    circle(cx,cy,r)
    const sea=bg.createRadialGradient(cx-r*.38,cy-r*.42,0,cx,cy,r)
    sea.addColorStop(0,'#113759');sea.addColorStop(.8,'#06182e');sea.addColorStop(1,'#103550')
    bg.fillStyle=sea;bg.fill();bg.shadowBlur=0;bg.strokeStyle='#60c9f8';bg.stroke()
    function trace(paths,color,weight){
      bg.beginPath()
      for(const path of paths){
        let prev=false
        for(const v of path){
          const [x,y,z]=project(v)
          if(z>=0)bg[prev?'lineTo':'moveTo'](x,y)
          prev=z>=0
        }
      }
      bg.strokeStyle=color;bg.lineWidth=weight;bg.stroke()
    }
    trace(geo.grid,'#438bbe48',.65)
    bg.fillStyle='#4396be85'
    const size=min(4,r*.008)
    for(const v of geo.dots){
      const [x,y,z]=project(v)
      if(z>0)bg.fillRect(x-size/2,y-size/2,size,size)
    }
    trace(geo.edges,'#64abc9aa',.8)
    lines=[]
    for(const link of [...routes].sort((a,b)=>a.flow_units-b.flow_units)){
      const selected=state.active===link.arc_id,used=link.flow_units>.0001
      const changed=state.delta&&Math.abs(data.other[link.arc_id]-link.flow_units)>.0001
      const color=link.off?red:selected?gold:changed?'#bc99ff':used?cyan:'#7892a975'
      const path=link.path.map(project)
      lines.push({link,path,color})
      bg.beginPath();let prev=false
      for(const [x,y,z] of path){
        const visible=z>=0||hypot(x-cx,y-cy)>r
        if(visible)bg[prev?'lineTo':'moveTo'](x,y)
        prev=visible
      }
      bg.strokeStyle=color;bg.shadowColor=color;bg.shadowBlur=used?7:0
      bg.lineWidth=selected?3:changed?2.8:link.off?2:used?1+link.flow_units/430:.85
      bg.setLineDash(link.off?[6,4]:used?[]:[2,4]);bg.stroke()
    }
    bg.setLineDash([]);bg.shadowBlur=0;points=[]
    for(const id of ids){
      const [x,y,z]=project(V[id]);if(z<0)continue
      const color=!markets[id]&&!caps[id]?red:id==='DC_NLD'&&caps[id]<813?gold:markets[id]?mint:cyan
      points.push({id,x,y,color})
      circle(x,y,5);bg.fillStyle=color;bg.shadowColor=color;bg.shadowBlur=10;bg.fill()
      bg.shadowBlur=0;circle(x,y,2.1);bg.fillStyle='#051223';bg.fill()
      if(id===state.active){circle(x,y,10);bg.strokeStyle=color;bg.lineWidth=1.5;bg.stroke()}
    }
    const tags=[]
    for(const id of [state.active,'DC_NLD','SUP_CHN','OGW_SGP','SUP_JPN','SUP_KOR','MKT_GBR','MKT_FRA','MKT_DEU']){
      const p=points.find(q=>q.id===id);if(!p||tags.some(t=>t.id===id))continue
      if(width<490&&tags.length>=3)break
      bg.font='600 11px system-ui'
      const name=places[id][2],w=bg.measureText(name).width+16
      const x=max(5,min(width-w-5,p.x-w/2)),y=p.y+(id==='OGW_SGP'?27:-38)
      if(y<12||y>height-18||p.x<0||p.x>width||tags.some(t=>Math.abs(t.y-y)<26&&t.x<x+w&&t.x+t.w>x))continue
      tags.push({id,x,y,w});bg.fillStyle='#061426f2';bg.fillRect(x,y-11,w,22)
      bg.fillStyle=p.color;bg.fillText(name,x+8,y+4)
      points.push({id,x:x+w/2,y,w})
    }
    dirty=false
  }
  let last=0
  function animate(now){
    raf=requestAnimationFrame(animate)
    if(paused||width<1||now-last<32)return
    if(state.spin&&!drag){state.lon+=min(60,now-last)*.009;dirty=true}
    last=now
    if(dirty)redraw()
    ctx.drawImage(base,0,0,width,height)
    if(matchMedia('(prefers-reduced-motion: reduce)').matches)return
    for(const {path,link,color} of lines){
      if(link.flow_units<.0001)continue
      const [x,y,z]=path[Math.floor((now/32+Number(link.arc_id.slice(1))*11)%80)]
      if(z<0&&hypot(x-cx,y-cy)<r)continue
      ctx.shadowBlur=9;ctx.shadowColor=color;ctx.fillStyle='white'
      ctx.beginPath();ctx.arc(x,y,2,0,PI*2);ctx.fill()
    }
    ctx.shadowBlur=0
  }
  const spin=on=>{state.spin=on;$('.spin').textContent=on?'Pause':'Spin'}
  function rotate(dx,dy){
    state.lon-=dx*57/r;state.lat=max(-85,min(85,state.lat+dy*57/r));dirty=true
  }
  const zoom=k=>{state.zoom=max(.68,min(15,state.zoom*k));dirty=true}
  const touches=new Map()
  function distance(){const [a,b]=[...touches.values()];return hypot(a[0]-b[0],a[1]-b[1])}
  canvas.onpointerdown=e=>{
    spin(false);canvas.setPointerCapture(e.pointerId)
    touches.set(e.pointerId,[e.offsetX,e.offsetY])
    drag={x:e.offsetX,y:e.offsetY,moved:touches.size>1}
  }
  canvas.onpointermove=e=>{
    if(!drag||!touches.has(e.pointerId))return
    const x=e.offsetX,y=e.offsetY,old=touches.get(e.pointerId)
    const prev=touches.size===2?distance():0
    touches.set(e.pointerId,[x,y])
    if(prev)zoom(distance()/prev)
    else rotate(x-old[0],y-old[1])
    if(hypot(x-drag.x,y-drag.y)>4)drag.moved=true
  }
  canvas.onpointerup=e=>{
    touches.delete(e.pointerId)
    if(drag&&!drag.moved){
      const d=p=>hypot(p.x-e.offsetX,p.y-e.offsetY)
      const p=points.filter(p=>p.w?Math.abs(p.x-e.offsetX)<p.w/2&&Math.abs(p.y-e.offsetY)<11:d(p)<12).sort((a,b)=>d(a)-d(b))[0]
      if(p)detail(p.id)
      else{
        let best=9,id
        for(const {link,path} of lines)for(const [x,y,z] of path){
          const dist=hypot(x-e.offsetX,y-e.offsetY)
          if(z>=0&&dist<best){best=dist;id=link.arc_id}
        }
        if(id)detail(id)
      }
    }
    if(!touches.size)drag=null
  }
  canvas.onpointercancel=()=>{drag=null;touches.clear()}
  canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-max(-150,min(150,e.deltaY))*.0016))}
  canvas.onkeydown=e=>{
    const move={ArrowUp:[0,30],ArrowDown:[0,-30],ArrowLeft:[30,0],ArrowRight:[-30]}[e.key]
    if(move){e.preventDefault();rotate(...move)}
    if(e.key==='+'||e.key==='=')zoom(1.3)
    if(e.key==='-')zoom(.77)
  }
  function view(lon,lat,z){spin(false);Object.assign(state,{lon,lat,zoom:z});dirty=true}
  $('.plus').onclick=()=>zoom(1.4);$('.minus').onclick=()=>zoom(1/1.4)
  $('.reset').onclick=()=>view(66,33,1)
  $('.eu').onclick=()=>view(5,51,7)
  $('.asia').onclick=()=>view(122,23,2)
  $('.spin').onclick=()=>spin(!state.spin)
  select.onchange=()=>{detail(select.value);if(places[state.active])view(...places[state.active].slice(0,2),2.4)
    else {
      const link=routes.find(a=>a.arc_id===state.active)
      const [x,y]=places[link.source], [u,v]=places[link.target]
      view((x+u)/2,(y+v)/2,hypot(x-u,y-v)<18?7:hypot(x-u,y-v)<50?1.9:1)
    }}
  $('.delta').checked=!!state.delta
  $('.delta').onchange=e=>{state.delta=e.target.checked;dirty=true}
  spin(state.spin);detail(state.active);resize()
  const observer=new ResizeObserver(resize);observer.observe(canvas)
  const visibility=new IntersectionObserver(([e])=>paused=!e.isIntersecting);visibility.observe(canvas)
  raf=requestAnimationFrame(animate)
  return ()=>{cancelAnimationFrame(raf);observer.disconnect();visibility.disconnect()}
}
