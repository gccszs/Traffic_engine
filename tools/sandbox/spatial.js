// Orthographic camera. World-space road sections and car bodies share one
// projection and one depth buffer. The 2D canvas only composites the result
// with the HUD so standalone replays need no external assets or libraries.
const orbit = {
  yaw:0, pitch:0, pan:false, renderer:null, pick:null, focus:null,
  reset() { this.yaw=-24; this.pitch=36; this.focus=null; this.setPan(false); },
  setPan(value) {
    this.pan = value;
    element('orbit-mode').setAttribute('aria-pressed',String(!value));
    element('pan-mode').setAttribute('aria-pressed',String(value));
  }
};

function createSpatialRenderer() {
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl',{antialias:true,depth:true,alpha:true});
  if (!gl || !gl.getParameter(gl.DEPTH_BITS)) return null;
  const program = gl.createProgram();
  function shader(type, source) {
    const part = gl.createShader(type);
    gl.shaderSource(part,source);
    gl.compileShader(part);
    gl.attachShader(program,part);
    gl.deleteShader(part);
  }
  shader(gl.VERTEX_SHADER,`
    attribute vec3 position, color;
    uniform vec3 scale;
    varying lowp vec3 tint;
    void main() {
      gl_Position = vec4(position * scale + vec3(-1.,1.,0.),1.);
      tint = color;
    }`);
  shader(gl.FRAGMENT_SHADER,`
    varying lowp vec3 tint;
    uniform lowp float alpha;
    void main() { gl_FragColor = vec4(tint*alpha,alpha); }`);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LEQUAL);
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
  const scale = gl.getUniformLocation(program,'scale');
  const alpha = gl.getUniformLocation(program,'alpha');
  for (const [key,offset] of [['position',0],['color',12]]) {
    const loc = gl.getAttribLocation(program,key);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc,3,gl.FLOAT,false,24,offset);
  }
  let data = new Float32Array(65536), count = 0;
  function vertex([x,y,z],color) {
    data[count++]=x; data[count++]=y; data[count++]=z;
    data[count++]=(color>>16)/255;
    data[count++]=((color>>8)&255)/255;
    data[count++]=(color&255)/255;
  }
  function triangle(a,b,c,color) {
    if (count+18>data.length) {
      const larger = new Float32Array(2*data.length);
      larger.set(data);
      data = larger;
    }
    vertex(a,color); vertex(b,color); vertex(c,color);
  }
  function flush(width,height,depth,shadows) {
    const solid=count/6;
    for (const [a,b,c,d] of shadows) {
      triangle(a,b,c,0x021121);
      triangle(a,c,d,0x021121);
    }
    if (canvas.width!==map.width || canvas.height!==map.height) {
      canvas.width=map.width; canvas.height=map.height;
    }
    gl.viewport(0,0,canvas.width,canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    gl.uniform3f(scale,2/width,-2/height,-1/depth);
    gl.bufferData(gl.ARRAY_BUFFER,data.subarray(0,count),gl.DYNAMIC_DRAW);
    gl.uniform1f(alpha,1);
    gl.drawArrays(gl.TRIANGLES,0,solid);
    if (count/6>solid) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      gl.uniform1f(alpha,.43);
      gl.drawArrays(gl.TRIANGLES,solid,count/6-solid);
      gl.disable(gl.BLEND);
    }
    count=0;
    ctx.drawImage(canvas,0,0,width,height);
  }
  canvas.addEventListener('webglcontextlost', event => {
    event.preventDefault();
    orbit.renderer = null;
    if (spatialView) spatialFallback();
  });
  return {triangle,flush};
}

// Interpolate camera depth at the same triangles sent to WebGL. This avoids
// synchronous pixel reads for every car and works at fractional display scales.
function depthAt(face,x,y) {
  const {a,b,c} = face;
  if (x<face.left || x>face.right || y<face.top || y>face.bottom) return -Infinity;
  const u = ((x-a[0])*(c[1]-a[1])-(y-a[1])*(c[0]-a[0]))/face.det;
  const v = ((b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0]))/face.det;
  if (u<0 || v<0 || u+v>1) return -Infinity;
  return a[2]+u*(b[2]-a[2])+v*(c[2]-a[2]);
}

function drawSpatialMap(scene,width,height) {
  const renderer = orbit.renderer;
  const {geometry,state} = frame;
  const {cx,cy,minX,maxX,minY,maxY} = roadBounds(geometry);
  const lane = geometry.lane_width ?? 10, rise = 2.2*lane;
  const yaw = orbit.yaw*Math.PI/180, pitch = orbit.pitch*Math.PI/180;
  const c = Math.cos(yaw), s = Math.sin(yaw), sin = Math.sin(pitch), cos = Math.cos(pitch);
  const heading = ([x,y,z=0]) => {
    const dx = x-cx, dy = (y-cy)*scene.ySign, forward = s*dx+c*dy;
    return [c*dx-s*dy,forward*sin-z*cos,forward*cos+z*sin];
  };
  // Keep the full network in frame on resize, even after a quarter turn.
  let extentX=lane, extentY=lane, extentZ=lane;
  for (const link of geometry.links) {
    for (const [a,b,z] of scene.sections(link.id)) {
      for (const p of [a,b]) {
        const [x,y,depth]=heading([...p,z*rise]);
        extentX=Math.max(extentX,Math.abs(x));
        extentY=Math.max(extentY,Math.abs(y));
        extentZ=Math.max(extentZ,Math.abs(depth));
      }
    }
  }
  const fit = Math.min(width/(2*extentX+lane*2),height/(2*extentY+lane*2))*.93;
  if (drag?.orbit && drag.orbit.zoomed) viewport.zoom=drag.orbit.scale/fit;
  if (mapFitScale && fit!==mapFitScale) {
    viewport.x*=fit/mapFitScale;
    viewport.y*=fit/mapFitScale;
  }
  mapFitScale=fit;
  const scale=fit*viewport.zoom, pixels=lane*scale;
  const indicator=element('zoom-level');
  indicator.textContent=Math.round(viewport.zoom*100)+'%';
  indicator.title='每车道约 '+pixels.toFixed(1)+' 屏幕像素';
  element('camera-angle').textContent='俯角 '+Math.round(orbit.pitch)+'°';
  const nodeHeight = id => (scene.nodes.get(id)?.z ?? 0)*rise;
  const roadHeight = (id,x,y) => scene.roadHeight(id,x,y)*rise;
  const carHeight = v => v.in_cross ? nodeHeight(v.cross_id) : roadHeight(v.link_id,v.x,v.y);
  if (followVehicle!==undefined && !drag) {
    const v=state.vehicles.find(v=>v.id===followVehicle);
    if (v) orbit.focus=[v.x,v.y,carHeight(v)];
    else followVehicle=undefined;
  }
  if (orbit.focus) {
    const [x,y]=heading(orbit.focus);
    viewport.x=-x*scale; viewport.y=-y*scale;
    orbit.focus=null;
  }
  const ox=width/2+viewport.x, oy=height/2+viewport.y;
  const project = point => {
    const [x,y,z]=heading(point);
    return [ox+x*scale,oy+y*scale,z];
  };
  mapToScreen=(x,y,z=0)=>project([x,y,z]).slice(0,2);
  mapProjection=(x,y,z=0)=>{
    const u=(x-ox)/scale, v=((y-oy)/scale+z*cos)/sin;
    return [cx+c*u+s*v,cy+scene.ySign*(c*v-s*u)];
  };
  objectToScreen=(target,x,y)=>{
    if (target.kind==='link') return mapToScreen(x,y,roadHeight(target.id,x,y));
    if (target.kind==='junction') return mapToScreen(x,y,nodeHeight(target.id));
    const v=state.vehicles.find(v=>v.id===target.id);
    return mapToScreen(x,y,v?carHeight(v):0);
  };
  drawSpatialGround(width,height,scale*sin,geometry,{cx,cy,minX,minY,maxX,maxY});

  const faces=[], covers=[], shadows=[], byId=new Map(), ends=new Map();
  const hasTunnels=geometry.links.some(link=>Number(link.layer)<0);
  const visible = p => p[0]>=-pixels*2 && p[0]<=width+pixels*2 && p[1]>=-pixels*2 && p[1]<=height+pixels*2;
  function triangle(a,b,c,color,target) {
    if (!target) { renderer.triangle(a,b,c,color); return; }
    const det=(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
    if (Math.abs(det)<1e-9) return;
    const face={a,b,c,det,target,left:Math.min(a[0],b[0],c[0]),right:Math.max(a[0],b[0],c[0]),
      top:Math.min(a[1],b[1],c[1]),bottom:Math.max(a[1],b[1],c[1])};
    if (target.kind!=='vehicle' && (target.level>0 || hasTunnels)) covers.push(face);
    if (face.left>width || face.top>height || face.right<0 || face.bottom<0) return;
    faces.push(face);
    renderer.triangle(a,b,c,color);
  }
  function quad(a,b,c,d,color,target) {
    triangle(a,b,c,color,target);
    triangle(a,c,d,color,target);
  }
  const mix=(a,b,t)=>a.map((n,i)=>n+(b[i]-n)*t);
  const chosen=(kind,id)=>selection?.kind===kind && selection.id===id;
  const asphalt=parseInt(paintColors.road.slice(1),16);
  const deck=0x496783, active=0x197996;
  const roads=geometry.links.map(link=>{
    const sections=scene.sections(link.id);
    const target={kind:'link',id:link.id,level:Number(link.layer)||0};
    const edges=sections.map(([a,b,z])=>[project([...a,z*rise]),project([...b,z*rise])]);
    byId.set(link.id,{link,edges,target});
    if (edges.length) {
      for (const [id,pair] of [[link.start_junction,edges[0]],[link.end_junction,edges.at(-1)]]) {
        if (id==null) continue;
        if (!ends.has(id)) ends.set(id,[]);
        ends.get(id).push(...pair);
      }
    }
    return {link,sections,edges,target};
  });
  for (const j of geometry.junctions) {
    const level=scene.nodes.get(j.id)?.level ?? 0, z=nodeHeight(j.id);
    const center=project([j.x,j.y,z]);
    const points=ends.get(j.id)??[];
    if (points.length<3 && j.radius>0) {
      for (let i=0;i<20;i++) points.push(project([j.x+j.radius*Math.cos(i*Math.PI/10),j.y+j.radius*Math.sin(i*Math.PI/10),z]));
    }
    const hull=convexHull([...points,center]), target={kind:'junction',id:j.id,level};
    for (let i=2;i<hull.length;i++) triangle(hull[0],hull[i-1],hull[i],chosen('junction',j.id)?active:z>0?deck:asphalt,target);
  }
  const mark = (a,b,w,color) => {
    const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
    if (!len) return;
    const side=(p,k)=>[p[0]+k*dy*w/len,p[1]-k*dx*w/len,p[2]+lane*.006];
    quad(side(a,-.5),side(a,.5),side(b,.5),side(b,-.5),color);
  };
  const focusLanes=[selection?.laneFocus,...(phaseFocus??[])].filter(Boolean);
  const shadow = ([x,y],h) => project([x+h*rise*.32,y+h*rise*.19,lane*.01]);
  for (const {link,sections,edges,target} of roads) {
    const selected=chosen('link',link.id);
    const color=selected?active:link.truncated?0x654880:link.completed?.length?0x22595a:null;
    let dash=0;
    for (let i=1;i<edges.length;i++) {
      const [a,b]=edges[i-1], [d,e]=edges[i];
      const h=sections[i-1][2], k=sections[i][2], raised=Math.max(h,k)>0;
      quad(a,d,e,b,color??(raised?deck:asphalt),target);
      for (const focus of focusLanes) {
        if (link.id!==focus.link_id || !Number.isInteger(focus.lane_id)) continue;
        const near=focus.lane_id/link.lanes, far=(focus.lane_id+1)/link.lanes;
        quad(mix(a,b,near),mix(d,e,near),mix(d,e,far),mix(a,b,far),0x287e87);
      }
      if (raised) {
        const [a0,b0]=sections[i-1], [d0,e0]=sections[i];
        shadows.push([shadow(a0,h),shadow(d0,k),shadow(e0,k),shadow(b0,h)]);
        const lower=(p,z)=>{
          const drop=Math.min(1,z)*lane*.34;
          return [p[0],p[1]+drop*cos*scale,p[2]-drop*sin];
        };
        for (const [p,q] of [[a,d],[b,e]]) {
          const left=lower(p,h), right=lower(q,k);
          quad(p,q,right,left,0x213b53,target);
          if (pixels>4) mark(left,right,Math.max(.7,pixels*.05),0x34546d);
        }
      }
      const len=Math.hypot(d[0]-a[0],d[1]-a[1],(d[2]-a[2])*scale);
      if (Math.min(a[0],b[0],d[0],e[0])>width || Math.max(a[0],b[0],d[0],e[0])<0 ||
          Math.min(a[1],b[1],d[1],e[1])>height || Math.max(a[1],b[1],d[1],e[1])<0) continue;
      const border=selected?0x65eeff:link.completed?.length?0x56dcb8:raised?0xb8d6e6:0x8297a9;
      if (pixels>.65 || selected) {
        const w=selected?2:Math.max(.46,pixels*.048);
        mark(a,d,w,border);
        mark(b,e,w,border);
      }
      if (pixels>4 && len>0) {
        for (let n=1;n<link.lanes;n++) {
          const left=mix(a,b,n/link.lanes), right=mix(d,e,n/link.lanes);
          for (let t=-dash;t<len;t+=pixels*2.35) {
            const end=Math.min(len,t+pixels*1.23);
            if (end>0) mark(mix(left,right,Math.max(0,t)/len),mix(left,right,end/len),Math.max(.55,pixels*.03),0xa1b6c6);
          }
        }
        dash=(dash+len)%(pixels*2.35);
      }
    }
  }
  const phases=frame.signals.flatMap(j=>j.phases);
  for (const phase of phases) for (const a of phase.approaches) {
    const road=byId.get(a.link_id), end=road?.edges.at(-1);
    if (!end || pixels<2) continue;
    const fraction=1/road.link.lanes;
    mark(mix(...end,a.lane_id*fraction),mix(...end,(a.lane_id+1)*fraction),
      Math.max(1.5,pixels*.16),({G:0xa7ed6a,Y:0xffd070,R:0xff716d})[phase.color]??0xaaaaaa);
  }

  const fleetScale=queueSpriteScale(state.vehicles,lane);
  const pins=[], vehiclePoints=new Map();
  const levelOf=v=> (v.in_cross ? scene.nodes.get(v.cross_id) : byId.get(v.link_id)?.target)?.level ?? 0;
  for (const v of state.vehicles) {
    if (!Number.isFinite(v.x) || !Number.isFinite(v.y)) continue;
    const level=levelOf(v), z=carHeight(v), target={kind:'vehicle',id:v.id,level};
    const base=project([v.x,v.y,z]), pin=base.slice(0,2);
    const size=vehicleDimensions(lane*fleetScale,v.display_vehicle_type);
    const native=frame.coach_trial && state.units && v.body_length_m ? v.body_length_m/state.units.meters_per_coordinate : 0;
    const length=native||size.length, breadth=native?Math.min(lane*.56,length*.39):size.width;
    const roof=breadth*(v.display_vehicle_type==='car' ? .71 : .86);
    const top=project([v.x,v.y,z+roof]);
    const occluded=covers.some(f=>f.target.level>level && depthAt(f,top[0],top[1])>top[2]);
    if (occluded || scene.inPlan(v.x,v.y,level)) {
      bridgeVehicles.push(v);
      if (visible(pin)) pins.push({...target,x:pin[0],y:pin[1]});
    }
    if (!visible(base)) continue;
    vehiclePoints.set(v.id,{center:pin,occluded});
    const selected=chosen('vehicle',v.id);
    const pose=vehiclePoses.get(v.id);
    let angle=pose?.heading;
    // A replay may start inside a junction, with no previous pose. Use a
    // connected approach until actual motion provides a heading.
    if (v.in_cross && angle==null) {
      let nearest=Infinity;
      for (const link of geometry.links) {
        const start=link.start_junction===v.cross_id;
        if (!start && link.end_junction!==v.cross_id) continue;
        const sections=scene.sections(link.id);
        if (sections.length<2) continue;
        const [a,b]=start?sections[0]:sections.at(-1);
        const d=segmentDistance(v.x,v.y,a,b);
        if (d>=nearest) continue;
        nearest=d;
        const [u,w]=start?sections.slice(0,2):sections.slice(-2);
        angle=Math.atan2((w[0][1]-u[0][1])*scene.ySign,w[0][0]-u[0][0]);
      }
    }
    angle??=0;
    const dx=Math.cos(angle),dy=Math.sin(angle)*scene.ySign;
    const grade=v.in_cross?0:(roadHeight(v.link_id,v.x+dx*length/2,v.y+dy*length/2)-
      roadHeight(v.link_id,v.x-dx*length/2,v.y-dy*length/2))/length;
    const point=(u,w,h)=>{
      const along=(u-(native ? .5 : 0))*length, across=w*breadth;
      return project([v.x+along*dx-across*dy,v.y+along*dy+across*dx,z+along*grade+h*roof]);
    };
    const box=(rear,front,half,h)=>[point(rear,-half,h),point(front,-half,h),point(front,half,h),point(rear,half,h)];
    const stopped=v.speed===0, body=selected?0x42f5d1:stopped?0xffc460:0x59c6ff;
    const detail=length*scale>4 || selected;
    if (!detail) {
      quad(...box(-.5,.5,.5,.84),body,target);
      continue;
    }
    const bottom=box(-.5,.5,.5,.055), belt=box(-.5,.5,.5,.56);
    const cab=v.display_vehicle_type==='car'?box(-.40,.27,.46,.56):belt;
    const cap=v.display_vehicle_type==='car'?box(-.29,.16,.39,1):box(-.48,.42,.46,1);
    for (let i=0;i<4;i++) {
      const j=(i+1)%4;
      quad(bottom[i],bottom[j],belt[j],belt[i],i===0?body:selected?0x22b099:stopped?0xd78035:0x3081be,target);
      quad(cab[i],cab[j],cap[j],cap[i],i===1?0x9dcee4:0x173750,target);
    }
    quad(...belt,body,target);
    quad(...cap,selected?0x99ffe4:stopped?0xffdb8e:0xa5e3ff,target);
    if (length*scale>10) {
      for (const sign of [-1,1]) {
        mark(point(-.5,sign*.42,.40),point(-.5,sign*.2,.40),1.6,0xff524a);
        mark(point(.5,sign*.42,.40),point(.5,sign*.2,.40),1.6,0xfaffef);
      }
    }
    if (!occluded) hitTargets.push({...target,center:pin,halfLength:length*scale/2});
  }

  renderer.flush(width,height,extentZ+4*lane,shadows);
  function nearestFace(x,y) {
    let nearest=null, depth=-Infinity;
    for (const face of faces) {
      const d=depthAt(face,x,y);
      if (d!==-Infinity && d>=depth) { depth=d; nearest=face.target; }
    }
    return {target:nearest,depth};
  }
  orbit.pick=(x,y)=>nearestFace(x,y).target;
  const centerDepth=nearestFace(width/2,height/2).depth;
  const centerZ=Number.isFinite(centerDepth)?centerDepth*cos+viewport.y/scale*sin:0;
  orbit.anchor=[...mapProjection(width/2,height/2,centerZ),centerZ];
  element('bridge-count').textContent=bridgeVehicles.length;
  element('bridge-locate').disabled=!bridgeVehicles.length;
  const tracked = [];
  for (const item of watched.values()) {
    const obj=item.kind==='vehicle'?vehiclePoints.get(item.id):null;
    if (obj && !obj.occluded) tracked.push({id:item.id,x:obj.center[0],y:obj.center[1]});
  }
  if (watched.size) drawWatchBadges(new Map([...byId].filter(([,r])=>r.edges.length).map(([id,r])=>
    [id,{line:r.edges.map(e=>e[0]),edge:r.edges.map(e=>e[1]),level:r.target.level}])),
    (x,y)=>[x,y],width,height,()=>0,tracked);
  bridgeMarkers=drawBridgeMarkers(pins,(x,y)=>[x,y],pixels,width,height);
}

function drawSpatialGround(width,height,scale,geometry,{cx,cy,minX,minY,maxX,maxY}) {
  ctx.save();
  const corners=[[0,0],[width,0],[width,height],[0,height]].map(p=>mapProjection(...p));
  if (gridVisible) {
    const factor=frame.state.units?.meters_per_coordinate??1;
    const requested=Number(element('map-grid-spacing').value)/factor;
    const gap=requested*Math.max(1,Math.ceil(22/(scale*requested)));
    for (let axis=0;axis<2;axis++) {
      const origin=axis?cy:cx;
      const start=Math.min(...corners.map(p=>p[axis])), end=Math.max(...corners.map(p=>p[axis]));
      for (let n=Math.ceil((start-origin)/gap);n<=(end-origin)/gap;n++) {
        const t=origin+n*gap;
        const pair=axis?[[minX,t],[maxX,t]]:[[t,minY],[t,maxY]];
        stroke(pair.map(p=>mapToScreen(...p)),n===0?1.5:1,paintColors.grid+(n===0?'b0':'45'));
      }
    }
    const note=element('map-grid-note');
    note.textContent='地面网格 · '+Math.round(gap*factor)+(frame.state.units?' m':' 单位');
    note.hidden=false;
  } else {
    // A sparse plane of points gives a reference for the height and rotation.
    const spacing=2**Math.ceil(Math.log2(21/scale));
    const lo=corners.map(p=>p[0]), hi=corners.map(p=>p[1]);
    const startX=Math.floor((Math.min(...lo)-cx)/spacing), endX=Math.ceil((Math.max(...lo)-cx)/spacing);
    const startY=Math.floor((Math.min(...hi)-cy)/spacing), endY=Math.ceil((Math.max(...hi)-cy)/spacing);
    ctx.fillStyle=paintColors.dot;
    for (let i=startX;i<=endX;i++) for (let j=startY;j<=endY;j++) {
      const [x,y]=mapToScreen(cx+i*spacing,cy+j*spacing);
      ctx.fillRect(x,y,1.35,1.35);
    }
  }
  const size=geometry.district?.complete_edges && geometry.district.reference_size;
  if (size) {
    const [x,y]=size;
    stroke([[0,0],[x,0],[x,y],[0,y],[0,0]].map(p=>mapToScreen(...p)),1.2,paintColors.grid+'aa',[6,5]);
  }
  ctx.restore();
}
