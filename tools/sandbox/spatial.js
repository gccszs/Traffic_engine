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
    attribute vec3 position, color, road;
    uniform vec3 scale;
    varying lowp vec3 tint;
    varying highp vec3 pavement;
    void main() {
      gl_Position = vec4(position * scale + vec3(-1.,1.,0.),1.);
      tint = color;
      pavement = road;
    }`);
  shader(gl.FRAGMENT_SHADER,`
    precision highp float;
    varying lowp vec3 tint;
    varying highp vec3 pavement;
    uniform float detail;
    uniform lowp float alpha;
    float aggregate(vec2 p) {
      vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));
      q+=dot(q,q.yzx+33.33);
      return fract((q.x+q.y)*q.z)-.5;
    }
    void main() {
      vec3 c=tint;
      if (detail>0. && pavement.z>-.5) {
        vec2 p=pavement.xy;
        float grain=aggregate(floor(p*25.))*.057+aggregate(floor(p*9.))*.022;
        float tracks=0.;
        if (pavement.z>=0.) {
          float distanceToTyre=abs(abs(fract(pavement.z)-.5)-.235);
          tracks=1.-smoothstep(.014,.145,distanceToTyre);
        }
        c+=detail*(grain-.029*tracks);
      }
      gl_FragColor = vec4(c*alpha,alpha);
    }`);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LEQUAL);
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
  const scale = gl.getUniformLocation(program,'scale');
  const alpha = gl.getUniformLocation(program,'alpha');
  const detail = gl.getUniformLocation(program,'detail');
  const stride=9;
  for (const [key,offset] of [['position',0],['color',12],['road',24]]) {
    const loc = gl.getAttribLocation(program,key);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc,3,gl.FLOAT,false,stride*4,offset);
  }
  let data = new Float32Array(65536), count = 0;
  function vertex([x,y,z,u=0,v=0,lateral=-1],color) {
    data[count++]=x; data[count++]=y; data[count++]=z;
    data[count++]=(color>>16)/255;
    data[count++]=((color>>8)&255)/255;
    data[count++]=(color&255)/255;
    data[count++]=u; data[count++]=v; data[count++]=lateral;
  }
  function triangle(a,b,c,color) {
    if (count+3*stride>data.length) {
      const larger = new Float32Array(2*data.length);
      larger.set(data);
      data = larger;
    }
    vertex(a,color??a[6]); vertex(b,color??b[6]); vertex(c,color??c[6]);
  }
  function flush(width,height,depth,shadows,pixels) {
    const solid=count/stride;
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
    gl.uniform1f(detail,Math.min(1,Math.max(0,(pixels-7)/18)));
    gl.bufferData(gl.ARRAY_BUFFER,data.subarray(0,count),gl.DYNAMIC_DRAW);
    gl.uniform1f(alpha,1);
    gl.drawArrays(gl.TRIANGLES,0,solid);
    if (count/stride>solid) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      gl.uniform1f(alpha,.43);
      gl.drawArrays(gl.TRIANGLES,solid,count/stride-solid);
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

// Clip a border against the other surfaces that share its pavement. A fork
// can overlap several strips before its two sides separate. Keeping either
// strip's complete border draws an X and leaves a wall across the lane.
function exposedEdges(surface, surfaces, emit) {
  const {points, heights} = surface;
  const cross = (p,q,r)=>(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);
  const mix = (a,b,t)=>a.map((x,i)=>x+(b[i]-x)*t);
  for (let i=0;i<points.length;i++) {
    if (surface.road && i%2) continue; // internal section across the carriageway
    const j=(i+1)%points.length, a=points[i], b=points[j];
    const length=Math.hypot(b[0]-a[0],b[1]-a[1]);
    if (length<1e-7) continue;
    // Sample just outside this face to distinguish coincident mouths from
    // duplicate faces on the same side of the line.
    const step=surface.sign*1e-6/length;
    const outside=p=>[p[0]+(b[1]-a[1])*step,p[1]-(b[0]-a[0])*step];
    const u=outside(a),v=outside(b);
    let intervals=[[0,1]];
    for (const other of surfaces) {
      let lo=0, hi=1;
      const clip=(x,y)=>{
        if (x<0 && y<0) hi=-1;
        else if (x<0) lo=Math.max(lo,x/(x-y));
        else if (y<0) hi=Math.min(hi,x/(x-y));
      };
      let p=other.points.at(-1);
      for (const q of other.points) {
        clip(other.sign*cross(p,q,u),other.sign*cross(p,q,v));
        if (lo>=hi) break;
        p=q;
      }
      if (lo>=hi) continue;
      const gap=t=>heights[i]+(heights[j]-heights[i])*t-other.height(mix(a,b,t));
      const from=gap(lo), to=gap(hi);
      const start=lo,end=hi;
      lo=0;hi=1;
      clip(.015-from,.015-to);
      clip(.015+from,.015+to);
      if (lo>=hi) continue;
      lo=start+(end-start)*lo;
      hi=start+(end-start)*hi;
      intervals=intervals.flatMap(([x,y])=>hi<=x||lo>=y ? [[x,y]] :
        [[x,lo],[hi,y]].filter(([l,r])=>r-l>1e-6));
      if (!intervals.length) break;
    }
    const point=t=>[...mix(a,b,t),heights[i]+(heights[j]-heights[i])*t];
    for (const [x,y] of intervals) if ((y-x)*length>1e-5) emit(point(x),point(y));
  }
}

// Round flat bends without moving a gate, changing grade or drifting more
// than a small fraction of a lane from the simulated path.
function roundedSections(sections,lane) {
  const result=[];
  const mix=(p,q,t)=>p.map((x,i)=>x+(q[i]-x)*t);
  for (let i=0;i<sections.length;i++) {
    const prev=sections[i-1], next=sections[i+1], cur=sections[i];
    if (!prev || !next || cur[2]!==prev[2] || cur[2]!==next[2]) {
      result.push(cur);
      continue;
    }
    const [x,y]=cur[0], dx=prev[0][0]-x,dy=prev[0][1]-y,ux=next[0][0]-x,uy=next[0][1]-y;
    const a=Math.hypot(dx,dy), b=Math.hypot(ux,uy);
    const bend=Math.hypot(dx/a+ux/b,dy/a+uy/b);
    if (!(bend>.025 && bend<1.55)) {result.push(cur);continue;}
    const trim=Math.min(.45*a,.45*b,lane*1.6);
    const controls=[0,1].map(j=>{
      const start=mix(cur[j],prev[j],trim/a), end=mix(cur[j],next[j],trim/b);
      const mid=mix(start,end,.5);
      const limit=Math.min(1,lane*.16/(Math.hypot(mid[0]-cur[j][0],mid[1]-cur[j][1])||1));
      return [mix(cur[j],start,limit),cur[j],mix(cur[j],end,limit)];
    });
    for(let step=0;step<=4;step++) {
      const t=step/4;
      const pair=controls.map(([p,q,r])=>mix(mix(p,q,t),mix(q,r,t),t));
      result.push([...pair,cur[2]]);
    }
  }
  return result;
}

// Section borders, joint hulls and vehicle contact heights are calculated
// in world coordinates once per network, independent of the camera.
function spatialMesh(scene, plan=false) {
  if (scene.mesh) return scene.mesh;
  const surfaces=[], outlines=[], strips=new Map(), joints=new Map();
  function add(points, heights, kind, id) {
    const face=planFace(points,0);
    const area=points.reduce((sum,[x,y],i)=>{
      const q=points[(i+1)%points.length];
      return sum+x*q[1]-y*q[0];
    },0);
    if (Math.abs(area)<1e-8) return;
    const road=kind==='link';
    const height=road && heights[0]!==heights[1] ?
      p=>sectionHeight(points,heights[0],heights[1],p[0],p[1]) : ()=>heights[0];
    const surface={...face,points,heights,kind,id,road,height,sign:Math.sign(area)};
    // At a tight bend the inside edge can reverse. A convex clip against
    // the entire quad would then leave a false kerb across the open gate.
    // Clip against the same two triangles that WebGL draws instead.
    if (road) {
      const turn=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
      if (points.some((p,i)=>turn(p,points[(i+1)%4],points[(i+2)%4])*area<0)) {
        const [a,b,c,d]=points;
        surface.parts=[[a,b,c],[a,c,d]].map(t=>({...surface,points:t,sign:Math.sign(turn(...t))}))
          .filter(t=>t.sign);
      }
    }
    surfaces.push(surface);
  }
  for (const link of scene.source.links) {
    const lane=scene.source.lane_width??10;
    const sections=plan ? scene.sections(link.id) : roundedSections(scene.sections(link.id),lane);
    // At an open map boundary a vehicle can be half way into the crop.
    // Continue the last cross-section for half a truck, purely as pavement.
    const apron=([a,b,h],[p])=>{
      const dx=a[0]-p[0],dy=a[1]-p[1],t=.8*lane/Math.hypot(dx,dy);
      return [a,b].map(([x,y])=>[x+t*dx,y+t*dy]).concat(h);
    };
    if (!plan && scene.source.directed_import && sections.length>=2) {
      if (link.start_junction===null) sections.unshift(apron(sections[0],sections[1]));
      if (link.end_junction===null) sections.push(apron(sections.at(-1),sections.at(-2)));
    }
    strips.set(link.id,sections);
    for (let i=1;i<sections.length;i++) {
      const [a,b,h]=sections[i-1], [d,e,k]=sections[i];
      add([a,d,e,b],[h,k,k,h],'link',link.id);
    }
  }
  for (const [id,node] of scene.nodes) {
    if (!node.face) continue;
    const points=node.face.points;
    joints.set(id,points);
    add(points,points.map(()=>node.z),'junction',id);
  }
  // Keep the clipping pass local, even on an imported city network.
  const ordered=surfaces.sort((a,b)=>a.left-b.left), nearby=new Set();
  const coplanar=new Map();
  for (const f of ordered) {
    f.candidates=[];
    for (const prev of nearby) {
      if (prev.right+1e-6<f.left) {nearby.delete(prev);continue;}
      if (prev.top+1e-6<f.bottom || f.top+1e-6<prev.bottom) continue;
      if (!plan && f.road && prev.road && f.id!==prev.id &&
          f.heights[0]===f.heights[1] && prev.heights[0]===prev.heights[1] &&
          f.heights[0]===prev.heights[0] && sharedArea(f,prev).length) {
        for (const [a,b] of [[f.id,prev.id],[prev.id,f.id]]) {
          if (!coplanar.has(a)) coplanar.set(a,new Set());
          coplanar.get(a).add(b);
        }
      }
      if (prev.parts) f.candidates.push(...prev.parts);
      else f.candidates.push(prev);
      if (f.parts) prev.candidates.push(...f.parts);
      else prev.candidates.push(f);
    }
    nearby.add(f);
  }
  const rails={link:new Map(),junction:new Map()};
  for (const {kind,id} of surfaces) rails[kind].set(id,[]);
  for (const f of surfaces) exposedEdges(f,f.candidates,(a,b)=>{
    const edge={a,b,kind:f.kind,id:f.id,sign:f.sign};
    outlines.push(edge);
    if (f.road) rails.link.get(f.id).push(edge);
  });
  // Adjacent intersections can have overlapping hulls. An invisible line
  // between them is still a limit for a vehicle belonging to this junction.
  for (const f of surfaces) if (!f.road) {
    const links=scene.nodes.get(f.id).links;
    const mouths=f.candidates.filter(t=>t.road && links.some(l=>l.id===t.id));
    exposedEdges(f,mouths,(a,b)=>rails.junction.get(f.id).push({a,b}));
  }
  // A bumper can already be in the junction while the centre of the
  // vehicle is still on its incoming link (and vice versa).
  const gates=new Map();
  for (const [id,node] of scene.nodes) {
    const edges=rails.junction.get(id)??[];
    gates.set(id,[...edges,...node.links.flatMap(l=>rails.link.get(l.id)??[])]);
  }
  for (const l of scene.source.links) {
    const edges=rails.link.get(l.id);
    if (edges) edges.push(...(rails.junction.get(l.start_junction)??[]),...(rails.junction.get(l.end_junction)??[]));
  }
  rails.junction=gates;
  // Separate OSM approaches can share part of a lane before they meet.
  // Only build the lane footprint when two symbols would almost coincide.
  const lanes=new Map(scene.source.links.map(l=>[l.id,l.lanes])), paths=new Map();
  // Keep ties local. Adjacent patches at a merge may have different OSM
  // materials. Assign distinct depth slots below the markings in consistent
  // lane-count order. Drawing and picking use the same vertices.
  const depthSlots=new Map();
  for (const id of [...coplanar.keys()].sort((a,b)=>lanes.get(a)-lanes.get(b)||a-b)) {
    const used=new Set([...coplanar.get(id)].map(k=>depthSlots.get(k)));
    let slot=0;
    while (used.has(slot)) slot++;
    depthSlots.set(id,slot);
  }
  let test;
  function contains(v,x,y) {
    const key=v.in_cross ? 'j'+v.cross_id : v.link_id+'/'+v.lane_id;
    if (!paths.has(key)) {
      let points=joints.get(v.cross_id);
      if (!v.in_cross) {
        const n=lanes.get(v.link_id), sections=strips.get(v.link_id);
        if (!sections || !(v.lane_id>=0 && v.lane_id<n)) return false;
        const side=i=>sections.map(([a,b])=>a.map((u,k)=>u+(b[k]-u)*i/n));
        points=[...side(v.lane_id),...side(v.lane_id+1).reverse()];
      }
      if (!points?.length) return false;
      const path=new Path2D();
      for (const p of points) path.lineTo(...p);
      path.closePath();
      paths.set(key,path);
    }
    test??=document.createElement('canvas').getContext('2d');
    return test.isPointInPath(paths.get(key),x,y);
  }
  const {borders,corners}=streetCorners(outlines,scene.nodes,scene.source.lane_width??10);
  const piers=plan?[]:bridgePiers(scene,strips,surfaces,corners,scene.source.lane_width??10);
  scene.mesh={strips,joints,outlines,borders,corners,rails,contains,piers,depthSlots};
  return scene.mesh;
}

// The illustrative bodies are wider or longer than some simulation cells.
// Check *nearby* bodies across lanes, junctions and road IDs on the same
// deck. Fit per pair along a separating axis, never move a simulated pose.
// A native coach trial has physical lengths and must retain them.
function fitTrafficBodies(cars,lane,mesh,spread=true) {
  const sorted=cars.slice().sort((a,b)=>a.v.x-b.v.x);
  const extent=(car,x,y)=>.5*(car.length*Math.abs(x*car.dx+y*car.dy)+car.breadth*Math.abs(y*car.dx-x*car.dy));
  const offsets=new Map();
  function offset(car,distance) {
    const {v,dx,dy}=car;
    if (offsets.has(car)) return;
    const point={...v,x:v.x-dy*distance,y:v.y+dx*distance};
    if (mesh.contains(v,point.x,point.y)) offsets.set(car,point);
  }
  for (let i=0;i<sorted.length;i++) {
    const a=sorted[i];
    if (mesh && !a.native) {
      // Minimum distance from the body centre to each exposed edge, in
      // units of half-length and half-width. The minimum of max(|u|,|v|)
      // lies at an endpoint or where the edge crosses either diagonal.
      const {v,dx,dy,length,breadth}=a;
      const edges=v.in_cross ? mesh.rails.junction.get(v.cross_id) : mesh.rails.link.get(v.link_id);
      for (const {a:p,b:q} of edges??[]) {
        const x=p[0]-v.x,y=p[1]-v.y,w=q[0]-v.x,h=q[1]-v.y;
        if (Math.min(x,w)>lane || Math.max(x,w)<-lane || Math.min(y,h)>lane || Math.max(y,h)<-lane) continue;
        const u=2*(x*dx+y*dy)/length, r=2*(y*dx-x*dy)/breadth;
        const du=2*((w-x)*dx+(h-y)*dy)/length, dr=2*((h-y)*dx-(w-x)*dy)/breadth;
        const distance=t=>Math.max(Math.abs(u+t*du),Math.abs(r+t*dr));
        let limit=Math.min(distance(0),distance(1));
        for (const t of [(r-u)/(du-dr),(-r-u)/(du+dr)]) if (t>0 && t<1) limit=Math.min(limit,distance(t));
        if (limit>1e-6) a.fit=Math.min(a.fit,.98*limit);
      }
    }
    for (let j=i+1;j<sorted.length;j++) {
      const b=sorted[j], x=b.v.x-a.v.x, y=b.v.y-a.v.y;
      if (x>lane*2) break;
      if (Math.abs(y)>lane*2 || Math.abs(a.z-b.z)>lane*.75 || a.native || b.native) continue;
      const gap=(u,v)=>Math.abs(u*x+v*y)/(extent(a,u,v)+extent(b,u,v));
      const spacing=Math.max(gap(a.dx,a.dy),gap(-a.dy,a.dx),gap(b.dx,b.dy),gap(-b.dy,b.dx));
      const k=spacing*.88;
      if (spread && mesh?.contains && k<.6 && (a.v.link_id!==b.v.link_id || a.v.in_cross!==b.v.in_cross)) {
        // A lateral adjustment within the original lane keeps symbols legible
        // even when the distance between simulated centres is a few cm.
        const distance=lane*Math.min(.2,(.6-k)*.45);
        const side=Math.sign(a.dy*x-a.dx*y)||1;
        const alignment=a.dx*b.dx+a.dy*b.dy;
        offset(a,side*distance);
        offset(b,(Math.sign(b.dx*y-b.dy*x)||-side*Math.sign(alignment))*distance);
      }
      if (!x && !y) continue;
      if (k<1) {
        a.fit=Math.min(a.fit,k);
        b.fit=Math.min(b.fit,k);
      }
    }
  }
  if (offsets.size) {
    for (const [car,point] of offsets) {
      car.source=car.v;
      car.v=point;
    }
    // Recheck all neighbours and exposed edges after the display adjustment.
    for (const car of cars) car.fit=1;
    return fitTrafficBodies(cars,lane,mesh,false);
  }
  return cars;
}

// Schematic supports, never exported as OSM features or simulation objects.
// All dimensions below are in lane widths. Placement uses the swept road
// polygons, including the full junction hulls, not just their centrelines.
const storeyRise=2.2;
function bridgePiers(scene,strips,surfaces,corners,lane) {
  const supports=[],obstacles=surfaces.flatMap(f=>f.parts??[f]);
  for (const c of corners) {
    const points=convexHull([c.pivot,...c.arc].map(p=>p.slice(0,2)));
    obstacles.push({...planFace(points,0),heights:[0],height:()=>0});
  }
  for (const l of scene.source.links) {
    if (!(Number(l.layer)>0) || !l.osm?.bridge || l.osm.tunnel) continue;
    const sections=strips.get(l.id);
    if (sections.length<2) continue;
    const centers=sections.map(([a,b,z])=>[(a[0]+b[0])/2,(a[1]+b[1])/2,z]);
    const stations=[0];
    for (let i=1;i<centers.length;i++) {
      const [x,y]=centers[i-1],[u,v]=centers[i];
      stations.push(stations.at(-1)+Math.hypot(u-x,v-y));
    }
    const length=stations.at(-1), count=Math.round(length/(10*lane));
    if (!count) continue;
    const bounds=planFace(sections.flatMap(([a,b])=>[a,b]),0);
    const nearby=obstacles.filter(f=>!(f.road && f.id===l.id) && f.right>=bounds.left-lane &&
      f.left<=bounds.right+lane && f.bottom<=bounds.top+lane && f.top>=bounds.bottom-lane);
    const candidate=d=>{
      let i=1;
      while (stations[i]<d) ++i;
      const span=stations[i]-stations[i-1];
      if (span<1e-5) return;
      const t=(d-stations[i-1])/span;
      const mix=(a,b)=>a.map((n,j)=>n+(b[j]-n)*t);
      const [x,y,h]=mix(centers[i-1],centers[i]);
      const height=h*storeyRise;
      if (height<1.85 || Math.abs(centers[i][2]-centers[i-1][2])*lane*storeyRise/span>.13) return;
      const a=mix(sections[i-1][0],sections[i][0]), b=mix(sections[i-1][1],sections[i][1]);
      const width=Math.hypot(b[0]-a[0],b[1]-a[1]);
      if (width<.75*lane) return;
      const nx=(b[0]-a[0])/width, ny=(b[1]-a[1])/width;
      const point=(w,u,z=0)=>[x+lane*(nx*w-ny*u),y+lane*(ny*w+nx*u),lane*z];
      const cap=Math.min(l.lanes,width/lane)*.435;
      const box=(center,w,u)=>planFace([point(center-w,-u),point(center+w,-u),
        point(center+w,u),point(center-w,u)],0);
      // Reject any lower deck too close to the beam. Keep a margin around
      // the whole shaft, and check the wider curved shoulders separately.
      const clear=(area,under)=>nearby.every(f=>{
        const overlap=sharedArea(area,f);
        if (!overlap.length) return true;
        const z=overlap.map(p=>f.height(p)*storeyRise);
        return Math.min(...z)>height+.1 || Math.max(...z)+1.35<under;
      });
      if (!clear(box(0,cap+.08,.4),height-.78)) return;
      if (supports.some(p=>Math.hypot(x-p.x,y-p.y)<lane*3.5)) return;
      for (const legs of l.lanes>=3 ? [[-cap*.61,cap*.61],[0]] : [[0]]) {
        const half=Math.min(.29,cap*.50), flare=Math.min(cap*(legs.length===2 ? .38 : .94),1.08);
        if (legs.every(u=>clear(box(u,half+.29,.58),0) && clear(box(u,flare+.08,.52),height-Math.min(1.6,height*.67))))
          return {id:l.id,x,y,point,height,cap,legs,half,flare,nx,ny};
      }
    };
    for (let i=0;i<count;i++) {
      for (const shift of [0,-.16,.16,-.29,.29]) {
        const pier=candidate((i+.5+shift)*length/count);
        if (pier) {supports.push(pier);break;}
      }
    }
  }
  return supports;
}

// Chamfered shafts flare into the transverse cap. Short bearing blocks
// seat the beam under the slab. These are solid, depth-tested world faces.
function drawPiers(piers,project,quad,byId,visible,pixels,shadows) {
  // Do not submit dozens of faces for a column less than half a pixel wide.
  if (pixels<1) return;
  for (const {id,point,height,cap,legs,half,flare,nx,ny} of piers) {
    const top=project(point(0,0,height)), foot=project(point(0,0));
    if (!visible(top) && !visible(foot) && !visible(project(point(0,0,height/2)))) continue;
    const detail=pixels>=7, target=byId.get(id).target;
    const ring=(center,w,d,z,c=0)=>{
      const corners=c ? [[w-c,d],[-w+c,d],[-w,d-c],[-w,c-d],[c-w,-d],[w-c,-d],[w,c-d],[w,d-c]]
        : [[w,d],[-w,d],[-w,-d],[w,-d]];
      return corners.map(([a,b])=>project(point(center+a,b,z)));
    };
    function band(a,b,shade) {
      for (let i=0;i<a.length;i++) {
        const j=(i+1)%a.length;
        const side=i*2*Math.PI/a.length;
        const light=Math.round(17*((nx-ny)*Math.cos(side)+(nx+ny)*Math.sin(side))*.7);
        const gray=shade+light;
        quad(a[i],a[j],b[j],b[i],(gray<<16)|((gray+7)<<8)|(gray+10),target);
      }
    }
    const bearing=height-.32, beam=height-.69;
    for (const center of legs) {
      const shaft=(z,w,d=.225)=>ring(center,w,d,z,detail ? .055 : 0);
      const head=height-Math.min(1.6,height*.67);
      const base=shaft(0,half), neck=shaft(head,half*.95);
      if (detail) {
        const foot=shaft(.09,half,.24);
        band(shaft(0,half,.24),foot,84);
        band(foot,shaft(.13,half),104);
        const seam=shaft(head*.58,half*.97);
        band(shaft(.13,half),seam,118);
        band(seam,shaft(head*.58+.016,half*.97),96);
        band(shaft(head*.58+.016,half*.97),neck,114);
      } else band(base,neck,104);
      let previous=neck;
      const steps=detail?5:1;
      for (let k=1;k<=steps;k++) {
        const t=k/steps;
        const next=shaft(head+(beam-head)*(2*t-t*t),half*.95+(flare-half*.95)*t*t,.225+.15*t*t);
        band(previous,next,Math.round(109-30*t));
        previous=next;
      }
      shadows.push(ring(center,half+.05,.31,.01));
    }
    const bottom=ring(0,cap*.99,.38,beam), upper=ring(0,cap,.38,bearing);
    quad(...bottom,0x424d55,target);
    band(bottom,upper,100);
    band(upper,ring(0,cap*.92,.29,height-.06),65);
  }
}

function drawSpatialMap(scene,width,height,layout,carsOnMap) {
  const renderer = orbit.renderer;
  const geometry=scene.source, state=frame.state;
  const {cx,cy,minX,maxX,minY,maxY} = roadBounds(geometry);
  const lane = geometry.lane_width ?? 10, rise = storeyRise*lane;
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
    const v=carsOnMap.find(v=>v.id===followVehicle);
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
    if (target.kind==='link') {
      const [u,v]=layout.translate(target.id,x,y);
      return mapToScreen(u,v,roadHeight(target.id,u,v));
    }
    if (target.kind==='junction') return mapToScreen(x,y,nodeHeight(target.id));
    const v=carsOnMap.find(v=>v.id===target.id);
    return v ? mapToScreen(v.x,v.y,carHeight(v)) : mapToScreen(x,y);
  };
  drawSpatialGround(width,height,scale*sin,geometry,{cx,cy,minX,minY,maxX,maxY});

  const mesh=spatialMesh(scene);
  const faces=[], covers=[], shadows=[], byId=new Map(), junctionTargets=new Map();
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
  const tint=(link,h)=>parseInt(pavementColor(link,paintColors.road,h).slice(1),16);
  const active=0x296978;
  const shadow = ([x,y],h) => project([x+h*rise*.32,y+h*rise*.19,lane*.01]);
  // Coplanar patches with different fills otherwise alternate colour by
  // pixel at a merge. Break depth ties for both WebGL and hit testing,
  // below the line markings, without changing the road's elevation.
  const pavement=([x,y],z,bias,lateral=-.25)=>{
    const p=project([x,y,z]);
    return [p[0],p[1],p[2]+lane*.001*bias,(x-cx)/lane,(y-cy)/lane,lateral];
  };
  const roads=geometry.links.map(link=>{
    const sections=mesh.strips.get(link.id);
    const target={kind:'link',id:link.id,level:Number(link.layer)||0};
    const slot=mesh.depthSlots.get(link.id)??0;
    const bias=chosen('link',link.id)?3:(link.truncated?2:link.completed?.length?1:0)+.95*slot/(slot+1);
    const edges=sections.map(([a,b,z])=>{
      const ink=tint(link,link.heights ? z : Number(link.layer)||0);
      const left=pavement(a,z*rise,bias,0),right=pavement(b,z*rise,bias,link.lanes);
      left[6]=right[6]=ink;
      return [left,right];
    });
    byId.set(link.id,{link,edges,target});
    return {link,sections,edges,target};
  });
  drawPiers(mesh.piers,project,quad,byId,visible,pixels,shadows);
  for (const j of geometry.junctions) {
    const level=scene.nodes.get(j.id)?.level ?? 0, z=nodeHeight(j.id);
    const points=mesh.joints.get(j.id)??[];
    if (!points.length && j.radius>0) {
      for (let i=0;i<20;i++) points.push([j.x+j.radius*Math.cos(i*Math.PI/10),j.y+j.radius*Math.sin(i*Math.PI/10)]);
    }
    const hull=points.map(p=>pavement(p,z,chosen('junction',j.id)?3:-1));
    const target={kind:'junction',id:j.id,level};
    junctionTargets.set(j.id,target);
    const shade=z>0 ? points.map(p=>shadow(p,z/rise)) : null;
    for (let i=2;i<hull.length;i++) {
      triangle(hull[0],hull[i-1],hull[i],chosen('junction',j.id)?active:tint(null,z/rise),target);
      if (shade) shadows.push([shade[0],shade[i-1],shade[i],shade[i]]);
    }
  }
  const mark = (a,b,w,color) => {
    const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
    if (!len) return;
    const side=(p,k)=>[p[0]+k*dy*w/len,p[1]-k*dx*w/len,p[2]+lane*.006];
    quad(side(a,-.5),side(a,.5),side(b,.5),side(b,-.5),color);
  };
  const focusLanes=[selection?.laneFocus,...(phaseFocus??[])].filter(Boolean);
  const marking=(points,ink)=>{
    const corners=points.map(([x,y,h])=>{
      const p=project([x,y,h*rise]);
      p[2]+=lane*(ink==='gutter' ? .0034 : ink==='joint'||ink==='lip' ? .0059 : .0048);
      return p;
    });
    for (let i=2;i<corners.length;i++) triangle(corners[0],corners[i-1],corners[i],roadInk[ink]);
  };
  const paint=pixels>=3 ? streetPaint(geometry,mesh) : null;
  for (const {id,pivot,arc} of mesh.corners) {
    const origin=pavement(pivot,0,-1);
    const points=arc.map(p=>pavement(p,0,-1));
    for (let i=1;i<points.length;i++) {
      triangle(origin,points[i-1],points[i],chosen('junction',id)?active:asphalt,junctionTargets.get(id));
    }
  }
  for (const edge of mesh.borders) {
    const {a,b,kind,id}=edge;
    const road=kind==='link' ? byId.get(id) : null;
    const target=road?.target??junctionTargets.get(id);
    const upper=([x,y,h])=>project([x,y,h*rise]);
    const p=upper(a),q=upper(b), raised=Math.max(a[2],b[2])>0;
    if (Math.min(p[0],q[0])>width+pixels || Math.max(p[0],q[0])< -pixels ||
        Math.min(p[1],q[1])>height+pixels || Math.max(p[1],q[1])< -pixels-2) continue;
    if (raised) {
      const lower=(point,h)=>{
        const drop=Math.max(0,Math.min(1,h))*lane*.34;
        return [point[0],point[1]+drop*cos*scale,point[2]-drop*sin];
      };
      const left=lower(p,a[2]), right=lower(q,b[2]);
      if (pixels>7) {
        const near=mix(p,left,.3), far=mix(q,right,.3);
        quad(near,far,right,left,0x303d46,target);
        quad(p,q,far,near,0x758087,target);
      } else quad(p,q,right,left,0x303d46,target);
      if (pixels>4) mark(left,right,Math.max(.7,pixels*.05),0x34546d);
    }
    const selected=chosen(kind,id), ink=edgeInk(road?.link,selected,raised);
    if (pixels>=7) roadside(edge,lane,pixels,ink,marking);
    else mark(p,q,selected?2:Math.min(1.1,.54+pixels*.085),roadInk[ink]);
  }
  for (const {link,sections,edges,target} of roads) {
    const selected=chosen('link',link.id);
    const color=selected?active:link.truncated?0x594f6e:null;
    let onscreen=false;
    for (let i=1;i<edges.length;i++) {
      const [a,b]=edges[i-1], [d,e]=edges[i];
      const h=sections[i-1][2], k=sections[i][2], raised=Math.max(h,k)>0;
      quad(a,d,e,b,color,target);
      for (const focus of focusLanes) {
        if (link.id!==focus.link_id || !Number.isInteger(focus.lane_id)) continue;
        const near=focus.lane_id/link.lanes, far=(focus.lane_id+1)/link.lanes;
        quad(mix(a,b,near),mix(d,e,near),mix(d,e,far),mix(a,b,far),0x287e87);
      }
      if (raised) {
        const [a0,b0]=sections[i-1], [d0,e0]=sections[i];
        shadows.push([shadow(a0,h),shadow(d0,k),shadow(e0,k),shadow(b0,h)]);
      }
      if (Math.min(a[0],b[0],d[0],e[0])<=width+pixels && Math.max(a[0],b[0],d[0],e[0])>=-pixels &&
          Math.min(a[1],b[1],d[1],e[1])<=height+pixels && Math.max(a[1],b[1],d[1],e[1])>=-pixels) onscreen=true;
    }
    if (paint && onscreen) for (const stripe of paint.get(link.id)??[]) {
      if (pixels>=stripe.min) marking(stripe.points,stripe.ink);
    }
  }
  const heads=[];
  for (const a of mapSignals(frame.signals)) {
    const road=byId.get(a.link_id), end=road?.edges.at(-1);
    if (!end) continue;
    if (!a.head || a.lane_id>=road.link.lanes) continue;
    const point=mix(...end,a.centerLane/road.link.lanes);
    if (visible(point) && !covers.some(f=>f.target.level>road.target.level &&
        depthAt(f,point[0],point[1])>point[2])) heads.push({point,color:a.color,cross:a.cross});
  }

  const pins=[], vehiclePoints=new Map(), cars=[];
  const levelOf=scene.vehicleLevel;
  for (const v of carsOnMap) {
    if (!Number.isFinite(v.x) || !Number.isFinite(v.y)) continue;
    const level=levelOf(v), z=carHeight(v), target={kind:'vehicle',id:v.id,level};
    const size=vehicleDimensions(lane,v.display_vehicle_type);
    const native=frame.coach_trial && state.units && v.body_length_m ? v.body_length_m/state.units.meters_per_coordinate : 0;
    const length=native||size.length, breadth=native?Math.min(lane*.56,length*.39):size.width;
    const pose=vehiclePoses.get(v.id);
    let angle=pose?.heading;
    // A replay may start inside a junction, with no previous pose. Use a
    // connected approach until actual motion provides a heading.
    if (v.in_cross && angle==null) {
      let nearest=Infinity;
      for (const link of scene.nodes.get(v.cross_id)?.links??[]) {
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
    cars.push({v,dx,dy,z,length,breadth,native,target,fit:1});
  }
  for (const car of fitTrafficBodies(cars,lane,mesh)) {
    const {v,dx,dy,native,target}=car;
    const z=car.source ? carHeight(v) : car.z;
    const pin=mapToScreen(v.x,v.y,z);
    const selected=chosen('vehicle',v.id);
    // Give queued symbols some separation at very shallow camera angles.
    const ratio=car.fit*(native ? 1 : Math.min(1,.5+sin));
    const length=car.length*ratio, breadth=car.breadth*ratio;
    const roof=breadth*(v.display_vehicle_type==='car' ? .71 : .86);
    let grade=0, bank=0, baseZ=z;
    if (visible(pin) && !v.in_cross && !native) {
      // Fit a rigid plane to all four tyre positions. On a crest or sag a
      // single centre sample can put either bumper through the pavement.
      const contact=(u,w)=>roadHeight(v.link_id,v.x+dx*u-dy*w,v.y+dy*u+dx*w);
      const l=length/2, r=breadth/2;
      const a=contact(-l,-r), b=contact(l,-r), c=contact(l,r), d=contact(-l,r);
      grade=(b+c-a-d)/(2*length);
      bank=(c+d-a-b)/(2*breadth);
      baseZ=Math.max(z,a+l*grade+r*bank,b-l*grade+r*bank,c-l*grade-r*bank,d+l*grade-r*bank);
    }
    const top=project([v.x,v.y,baseZ+roof]);
    const occluded=covers.some(f=>f.target.level>target.level && depthAt(f,top[0],top[1])>top[2]);
    if (occluded || scene.inPlan(v.x,v.y,target.level)) {
      bridgeVehicles.push(car.source??v);
      if (visible(pin)) pins.push({...target,x:pin[0],y:pin[1]});
    }
    if (!visible(pin)) continue;
    vehiclePoints.set(v.id,{center:pin,occluded});
    const point=(u,w,h)=>{
      const along=(u-(native ? .5 : 0))*length, across=w*breadth;
      return project([v.x+along*dx-across*dy,v.y+along*dy+across*dx,baseZ+along*grade+across*bank+h*roof]);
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

  renderer.flush(width,height,extentZ+4*lane,shadows,pixels);
  drawSignalHeads(ctx,heads,pixels);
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
