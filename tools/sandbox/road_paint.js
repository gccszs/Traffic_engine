// Road paint is measured in lane widths. All three views use the same
// cross-sections as their pavement. Camera moves never restart a dash pattern.
const planMeshes=new WeakMap();
const materials=new Map([
  ['asphalt','#3e484f'], ['concrete','#717679'], ['concrete:plates','#717679'],
  ['paving_stones','#68655f'], ['gravel','#726857'], ['unpaved','#70634f']
]);

// Keep the material at street level. Higher decks are slightly cooler and
// lighter, underpasses darker. Fractional levels blend on the same ramp mesh.
function pavementColor(link,base,height=Number(link?.layer)||0) {
  const material=materials.get(link?.osm?.surface)??base;
  if (!height) return link?.osm?.tunnel ? '#263440' : material;
  const ground=parseInt(base.slice(1),16);
  const amount=Math.abs(height);
  const weight=Math.min(1,amount);
  const delta=Math.min(30,10*Math.max(0,amount-1));
  const channel=(shift,offset)=>{
    const street=(ground>>shift)&255;
    const level=height>0 ? Math.min(204,street+offset+delta) : Math.max(18,street-18-delta);
    const start=(parseInt(material.slice(1),16)>>shift)&255;
    return Math.round(start+(level-start)*weight);
  };
  const rgb=(channel(16,14)<<16)|(channel(8,18)<<8)|channel(0,22);
  return '#'+rgb.toString(16).padStart(6,'0');
}

// The same height samples drive the orbit mesh and both plan projections.
function roadGradient(link,line,edge,base) {
  const heights=link.heights;
  if (!heights || heights.every(h=>h===heights[0])) return null;
  const at=i=>[(line.at(i)[0]+edge.at(i)[0])/2,(line.at(i)[1]+edge.at(i)[1])/2];
  const [x,y]=at(0),[u,v]=at(-1);
  const dx=u-x,dy=v-y,len=dx*dx+dy*dy;
  if (len<1e-6) return null;
  const gradient=ctx.createLinearGradient(x,y,u,v);
  let last=-1;
  for (const [i,h] of heights.entries()) {
    const [a,b]=at(i);
    const t=Math.min(1,Math.max(0,((a-x)*dx+(b-y)*dy)/len));
    if (t<=last && i!==heights.length-1) continue;
    gradient.addColorStop(t,pavementColor(link,base,h));
    last=t;
  }
  return gradient;
}

function planMesh(geometry) {
  if (planMeshes.has(geometry)) return planMeshes.get(geometry);
  const nodes=new Map(), sections=new Map(), lane=geometry.lane_width??10;
  for (const link of geometry.links) {
    const points=link.points.filter(([x,y],i,a)=>!i||x!==a[i-1][0]||y!==a[i-1][1]);
    if (points.length<2) continue;
    const edge=link.deckEdge??roadStripe(points,(geometry.directed_import?1:-1)*lane*link.lanes);
    const level=Number(link.layer)||0;
    sections.set(link.id,points.map((p,i)=>[p,edge[i],link.heights?.[i]??level]));
    for (const [id,i] of [[link.start_junction,0],[link.end_junction,points.length-1]]) {
      if (id==null) continue;
      if (!nodes.has(id)) nodes.set(id,{links:[],ends:[],z:level});
      const node=nodes.get(id);
      node.z=Math.max(node.z,level);
      node.links.push(link);
      node.ends.push(points[i],edge[i]);
    }
  }
  for (const j of geometry.junctions) {
    const node=nodes.get(j.id);
    if (node) {
      if (j.z!=null && node.links.some(l=>l.heights)) node.z=j.z;
      node.face=planFace(convexHull([...node.ends,[j.x,j.y]]),node.z);
    }
  }
  const mesh=spatialMesh({source:geometry,nodes,sections:id=>sections.get(id)??[]},true);
  planMeshes.set(geometry,mesh);
  return mesh;
}

function streetPaint(geometry,mesh) {
  if (mesh.paint) return mesh.paint;
  const lane=geometry.lane_width??10;
  const paint=new Map(geometry.links.map(l=>[l.id,[]]));
  const walkways=paintCrossings(geometry,mesh,paint);
  const blend=(a,b,t)=>a.map((v,i)=>v+(b[i]-v)*t);
  for (const link of geometry.links) {
    const spans=mesh.strips.get(link.id);
    if (spans.length<2) continue;
    const n=link.lanes;
    const turnsByLane=link.osm?.turns;
    const showArrows=link.end_junction!=null && turnsByLane?.length===n;
    // Lane counts determine pavement width. They do not establish the
    // presence of painted dividers, a stop bar or a yellow centreline.
    const dividers=n>1 && (link.osm ? link.osm.lane_markings==='yes' : !geometry.directed_import);
    if (!showArrows && !dividers) continue;
    const marks=paint.get(link.id);
    const masks=walkways.filter(m=>m.level===(Number(link.layer)||0));
    const clear=points=>{
      const face=planFace(points,0);
      return !masks.some(m=>sharedArea(m,face).length);
    };
    const dist=[0];
    for (let i=1;i<spans.length;i++) {
      const a=spans[i-1][0], b=spans[i][0];
      dist.push(dist[i-1]+Math.hypot(a[0]-b[0],a[1]-b[1])/lane);
    }
    const length=dist.at(-1);
    if (!length) continue;
    // Map a station and a fractional lane number onto the two halves of
    // the deck. Never interpolate a stripe across a bend or a grade break.
    function station(i,d,u) {
      const [a,b,h]=spans[i-1], [c,e,k]=spans[i];
      const t=(d-dist[i-1])/(dist[i]-dist[i-1]), f=u/n;
      const p=blend(blend(a,b,f),blend(c,e,f),t);
      const z=h===k?h:Math.min(Math.max(h,k),Math.max(Math.min(h,k),sectionHeight([a,c,e,b],h,k,...p)));
      return [p[0],p[1],z];
    }
    function strip(i,s,t,left,right,ink,min=5) {
      if (t-s<1e-5) return;
      const p=[station(i,s,left),station(i,t,left),station(i,t,right),station(i,s,right)];
      let pieces=[p];
      const box=planFace(p,0);
      for (const mask of masks) {
        if (box.left>mask.right || box.right<mask.left || box.bottom>mask.top || box.top<mask.bottom) continue;
        pieces=pieces.flatMap(poly=>trimPaint(poly,mask));
      }
      for (const points of pieces) marks.push({ink,min,points});
    }
    if (dividers) {
      const period=2.7, dash=1.12;
      for (let i=1;i<spans.length;i++) {
        const a=dist[i-1], b=dist[i];
        if (b-a<1e-5) continue;
        for (let j=1;j<n;j++) {
          for (let d=Math.floor(a/period)*period;d<b;d+=period) {
            strip(i,Math.max(a,d),Math.min(b,d+dash),j-.022,j+.022,'white',4);
          }
        }
      }
    }
    // A movement permitted by the solver is not evidence of an arrow.
    if (showArrows && length>4.4) {
      // Leave room before the junction and omit arrows that would
      // overlap a recorded crossing.
      const d=length-2.65;
      const i=dist.findIndex(x=>x>=d);
      if (i<1) continue;
      for (let j=0;j<n;j++) {
        const turns=turnsByLane[j];
        if (!turns.length || !turns.every(t=>['through','left','right'].includes(t))) continue;
        const arrows=[];
        const shape=points=>{
          const corners=points.map(([w,s])=>{
            let k=i;
            while (k>1 && d+s<dist[k-1]) k--;
            while (k<dist.length-1 && d+s>dist[k]) k++;
            return station(k,d+s,j+.5+w);
          });
          arrows.push({ink:'arrow',min:10,points:corners});
        };
        const straight=turns.includes('through');
        const neck=straight ? .26 : .05;
        shape([[-.05,-.7],[.05,-.7],[.05,neck],[-.05,neck]]);
        if (straight) shape([[-.156,.22],[.156,.22],[0,.72]]);
        for (const sign of [-1,1]) {
          if (!turns.includes(sign<0?'left':'right')) continue;
          shape([[0,-.05],[sign*.23,-.05],[sign*.23,.05],[0,.05]]);
          shape([[sign*.18,-.15],[sign*.18,.15],[sign*.42,0]]);
        }
        if (arrows.every(m=>clear(m.points))) marks.push(...arrows);
      }
    }
  }
  mesh.paint=paint;
  return paint;
}


// The same OSM node can belong to two directions or be the split between
// ways. Use its original metric location, never the nearest junction centre.
function paintCrossings(geometry,mesh,paint) {
  const lane=geometry.lane_width??10, seen=new Set(), anchors=new Map();
  const byId=new Map(geometry.links.map(l=>[l.id,l]));
  const masks=[];
  for (const crossing of geometry.crossings??[]) {
    const {point,axis,node,links}=crossing;
    if (seen.has(node)) continue;
    seen.add(node);
    const [x,y]=point;
    for (const id of links) {
      const sections=mesh.strips.get(id), marks=paint.get(id);
      if (!marks || sections.length<2) continue;
      // Duplicate node/way tags at one station describe one crossing.
      if (!anchors.has(id)) anchors.set(id,[]);
      if (anchors.get(id).some(p=>Math.hypot(p[0]-x,p[1]-y)<.25*lane)) continue;
      let index=1,best=Infinity;
      for (let i=1;i<sections.length;i++) {
        const d=segmentDistance(x,y,sections[i-1][0],sections[i][0]);
        if (d<best) {best=d;index=i;}
      }
      const link=byId.get(id);
      const [a,b]=sections[index-1], c=sections[index][0];
      const nx=b[0]-a[0],ny=b[1]-a[1];
      const [u,v]=axis??[nx,ny], length=Math.hypot(u,v);
      if (!length) continue;
      const dx=u/length,dy=v/length;
      const across=(dx*(c[1]-a[1])-dy*(c[0]-a[0]))/Math.hypot(c[0]-a[0],c[1]-a[1]);
      if (!(Math.abs(across)>.45)) continue;
      const sign=Math.sign(dx*nx+dy*ny);
      const width=lane*link.lanes/Math.abs(across);
      const faces=[];
      // A road end may be trimmed back into a junction during compilation.
      // In that case clip to the connected mouth as well, without snapping
      // the marking to the stop line or borrowing another road's surface.
      for (const [j,section] of [[link.start_junction,sections[0]],[link.end_junction,sections.at(-1)]]) {
        const hull=mesh.joints.get(j);
        if (!hull || Math.hypot(section[0][0]-x,section[0][1]-y)>best+lane) continue;
        const face=planFace(hull,section[2]);
        const inside=hull.every(([px,py],i)=>{
          const [qx,qy]=hull[(i+1)%hull.length];
          return (qx-px)*(y-py)-(qy-py)*(x-px)>=-.71*Math.hypot(qx-px,qy-py);
        });
        if (inside || best<=.71) faces.push({face,height:()=>section[2]});
      }
      if (best>.71 && !faces.length) continue;
      for (let i=1;i<sections.length;i++) {
        const [p,q,h]=sections[i-1], [r,s,k]=sections[i];
        if (segmentDistance(x,y,p,r)>width+lane) continue;
        const height=h===k?()=>h:t=>sectionHeight([p,r,s,q],h,k,...t);
        faces.push({face:planFace([p,r,s,q],0),height});
      }
      const pointAt=(s,t)=>[x+dx*s*sign-dy*t,y+dy*s*sign+dx*t];
      const pitch=lane*.255, half=lane*.46;
      const phase=sign*(dx*x+dy*y);
      const start=Math.ceil(phase/pitch-.28)*pitch-phase;
      const bars=[],level=Number(link.layer)||0;
      const footprint=planFace([pointAt(0,-half),pointAt(width,-half),pointAt(width,half),pointAt(0,half)],level);
      const previous=masks.filter(m=>m.level===level && sharedArea(m,footprint).length);
      for (let s=start;s<width;s+=pitch) {
        const l=Math.max(0,s-pitch*.28), r=Math.min(width,s+pitch*.28);
        if (r-l<1e-5) continue;
        const bar=planFace([pointAt(l,-half),pointAt(r,-half),pointAt(r,half),pointAt(l,half)],0);
        // At an oblique gate a road strip can overlap its own junction.
        // Partition this bar between their faces before triangulation.
        const covered=[];
        for (const {face,height} of faces) {
          const poly=sharedArea(face,bar);
          if (!poly.length) continue;
          let pieces=[poly.map(p=>[...p,height(p)])];
          for (const mask of previous) pieces=pieces.flatMap(piece=>trimPaint(piece,mask));
          for (const face of covered) pieces=pieces.flatMap(piece=>trimPaint(piece,face));
          covered.push(face);
          for (const fragment of pieces) {
            const points=fragment.filter(([x,y],i)=>{
              const [u,v]=fragment.at(i-1);
              return Math.hypot(x-u,y-v)>1e-6;
            });
            if (points.length>=3) bars.push({ink:'zebra',node,min:8,points});
          }
        }
      }
      if (bars.length) {
        masks.push(footprint);
        anchors.get(id).push(point);
        marks.push(...bars);
      }
    }
  }
  return masks;
}

// Subtract a convex crosswalk footprint from a paint polygon. Keep the
// outside slices and their interpolated deck heights, not the overlap.
function trimPaint(points,mask) {
  const face=planFace(points,0);
  if (!sharedArea(mask,face).length) return [points];
  const keep=[];
  let inside=points;
  const edges=mask.points;
  const sign=Math.sign(edges.reduce((a,[x,y],i)=>{
    const [u,v]=edges[(i+1)%edges.length];
    return a+x*v-y*u;
  },0));
  for (let i=0;i<edges.length && inside.length>=3;i++) {
    const [x,y]=edges[i], [u,v]=edges[(i+1)%edges.length];
    const side=p=>sign*((u-x)*(p[1]-y)-(v-y)*(p[0]-x));
    const outside=[],next=[];
    let a=inside.at(-1), d=side(a);
    for (const b of inside) {
      const e=side(b);
      if ((d<0)!==(e<0)) {
        const p=a.map((c,j)=>c+(b[j]-c)*d/(d-e));
        outside.push(p);
        next.push(p);
      }
      (e<0?outside:next).push(b);
      d=e; a=b;
    }
    if (outside.length>=3) keep.push(outside);
    inside=next;
  }
  return keep;
}

// Dark rubber wear, concrete shoulders and reflective paint share a
// restrained palette so the moving/stopped vehicle colours stay legible.
const roadInk={
  white:0xd3d8d2, arrow:0xe1e4dc, zebra:0xcaced0,
  tunnel:0x475d71,
  curb:0x919994, gutter:0x252f34, rail:0xc1c9c8, lip:0x59676a, joint:0x606b6c,
  completed:0x47c5a4, truncated:0xd2a8ef, active:0x58f4ff
};
const roadCSS=Object.fromEntries(Object.entries(roadInk).map(([k,c])=>[k,'#'+c.toString(16).padStart(6,'0')]));
const edgeInk=(link,selected,raised)=>selected?'active':link?.truncated?'truncated':
  link?.completed?.length?'completed':link?.osm?.tunnel?'tunnel':raised?'rail':'curb';

// Cast the shadow outside each exposed edge, never across the driving
// surface. In plan view this distinguishes an underpass from a connector.
function deckShadow(edge,at,lanePixels) {
  const [u,v]=edge.normal, reach=Math.min(32,lanePixels*.69);
  const a=at(...edge.a),b=at(...edge.b),dx=u*reach,dy=-v*reach;
  const shade=ctx.createLinearGradient(a[0],a[1],a[0]+dx,a[1]+dy);
  shade.addColorStop(0,'rgba(1,8,16,.8)');
  shade.addColorStop(.38,'rgba(1,8,16,.45)');
  shade.addColorStop(1,'rgba(1,8,16,0)');
  fillPolygon([a,b,[b[0]+dx,b[1]+dy],[a[0]+dx,a[1]+dy]],shade);
}

// Round the inside of a ground-level street corner. Only join a junction
// to its own approach. Never bridge a gap, cross a deck or move a lane.
function streetCorners(outlines,nodes,lane) {
  const borders=outlines.map(e=>({...e})), corners=[];
  const joints=joinKerbs(borders);
  for (const joint of joints.values()) {
    if (joint.length!==2) continue;
    const [[a,i],[b,j]]=joint;
    const node=a.kind==='junction'?a:b.kind==='junction'?b:null;
    if (!node || a.kind===b.kind || a.a[2] || a.b[2] || b.a[2] || b.b[2]) continue;
    if (!nodes.get(node.id)?.links.some(l=>l.id===(a===node?b:a).id)) continue;
    const p=i==='start'?'a':'b', q=j==='start'?'a':'b';
    const pivot=a[p], u=a[p==='a'?'b':'a'], v=b[q==='a'?'b':'a'];
    const length=r=>Math.hypot(r[0]-pivot[0],r[1]-pivot[1]);
    const outward=(r,n)=>((r[0]-pivot[0])*n[0]+(r[1]-pivot[1])*n[1])/length(r);
    if (outward(v,a.normal)<.2 || outward(u,b.normal)<.2) continue;
    const trim=Math.min(.95*lane,.44*length(u),.44*length(v));
    if (trim<.1*lane) continue;
    const cut=r=>r.map((x,k)=>pivot[k]+(x-pivot[k])*trim/length(r));
    const start=a[p]=cut(u), end=b[q]=cut(v);
    const arc=[start];
    for (let step=1;step<=6;step++) {
      const t=step/6;
      const point=start.map((x,k)=>(1-t)**2*x+2*t*(1-t)*pivot[k]+t*t*end[k]);
      borders.push({a:arc.at(-1),b:point,kind:'junction',id:node.id,sign:p==='b'?a.sign:-a.sign});
      arc.push(point);
    }
    corners.push({id:node.id,pivot,arc});
  }
  if (corners.length) joinKerbs(borders);
  return {borders,corners};
}

// Bands follow only exposed boundaries. A median, junction mouth or
// overlapping merge must never acquire a kerb down its middle.
function joinKerbs(outlines) {
  const joins=new Map();
  for (const edge of outlines) {
    const {a,b,sign}=edge;
    const dx=b[0]-a[0], dy=b[1]-a[1], s=sign/Math.hypot(dx,dy);
    edge.normal=[s*dy,-s*dx];
    for (const [key,p] of [['start',a],['end',b]]) {
      const id=p.map(v=>Math.round(v*10000)).join('/');
      if (!joins.has(id)) joins.set(id,[]);
      joins.get(id).push([edge,key]);
      edge[key]=edge.normal;
    }
  }
  for (const joint of joins.values()) {
    if (joint.length!==2) continue;
    const [[a,i],[b,j]]=joint;
    const [u,v]=a.normal, [x,y]=b.normal;
    const divisor=1+u*x+v*y;
    if (divisor>.32) a[i]=b[j]=[(u+x)/divisor,(v+y)/divisor];
  }
  return joins;
}

function roadside(edge,lane,pixels,ink,draw,plan=false) {
  const {a,b,start,end}=edge;
  const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
  const point=(t,w)=>[a[0]+t*dx+w*lane*(start[0]+t*(end[0]-start[0])),
    a[1]+t*dy+w*lane*(start[1]+t*(end[1]-start[1])),a[2]+t*(b[2]-a[2])];
  // Canvas composites layers in draw order. Confine the kerb to its own
  // deck so no outside paint can conceal a vehicle behind the bridge.
  const band=(u,v,key,s=0,t=1)=>{
    if (plan) {
      const inset=w=>w>0 ? (w-width)*.42 : w-.07;
      u=inset(u); v=inset(v);
    }
    draw([point(s,u),point(t,u),point(t,v),point(s,v)],key);
  };
  const width=ink==='rail' ? .105 : .155;
  if (ink==='tunnel') {
    const period=lane*1.55/len;
    for (let t=0;t<1;t+=period) band(-.035,.025,ink,t,Math.min(1,t+.54*period));
    return;
  }
  band(-.068,width,'gutter');
  band(.012,width-.018,ink);
  if (pixels<16) return;
  band(.012,.035,'lip');
  const step=(ink==='rail'?1.8:.64)*lane/len;
  for (let t=step;t<1;t+=step) band(.024,width-.018,'joint',t,Math.min(1,t+.032*lane/len));
}

const asphaltTiles=new Map();
function planAsphalt(color,pixels,origin) {
  if (pixels<6) return color;
  if (!asphaltTiles.has(color)) {
    const tile=document.createElement('canvas');
    tile.width=tile.height=128;
    const material=tile.getContext('2d');
    material.fillStyle=color;
    material.fillRect(0,0,128,128);
    const image=material.getImageData(0,0,128,128);
    let seed=1337;
    for (let i=0;i<image.data.length;i+=4) {
      seed=(Math.imul(1664525,seed)+1013904223)>>>0;
      const grain=(seed>>>28)-8;
      for (let k=0;k<3;k++) image.data[i+k]+=grain;
    }
    material.putImageData(image,0,0);
    asphaltTiles.set(color,ctx.createPattern(tile,'repeat'));
  }
  const pattern=asphaltTiles.get(color);
  pattern.setTransform(new DOMMatrix().translate(...origin.map(Math.round)));
  return pattern;
}
