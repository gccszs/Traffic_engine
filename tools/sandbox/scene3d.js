// The engine stays in plan coordinates. Only lift spans that overlap another
// level, with short approaches on either side. Compute these once per network.
let lastBridgeScene;

function planFace(points, level) {
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
  return {points, level, left:Math.min(...xs), right:Math.max(...xs), bottom:Math.min(...ys), top:Math.max(...ys)};
}

// The WebGL strip is split along a--e. At a bend the two triangles do
// not normally share a plane, so bilinear interpolation can sink a wheel.
function sectionHeight([a,d,e,b],h,k,x,y) {
  const side = (p,q)=>(q[0]-p[0])*(y-p[1])-(q[1]-p[1])*(x-p[0]);
  const diagonal=side(a,e);
  const first=side(d,e)+side(a,d)-diagonal;
  if (first && diagonal*first<=0) return k+(h-k)*side(d,e)/first;
  const second=diagonal+side(e,b)+side(b,a);
  return second ? h+(k-h)*side(b,a)/second : h;
}

// Clip another carriageway or junction to this convex strip in plan view.
// Testing only centerline crossings would miss parallel roads under a bridge.
function sharedArea(strip, other) {
  if (strip.left >= other.right || strip.right <= other.left ||
      strip.bottom >= other.top || strip.top <= other.bottom) return [];
  const cross = (a,b,p) => (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0]);
  const polygon = strip.points;
  const sign = Math.sign(cross(polygon[0],polygon[1],polygon[2]));
  let inside = other.points;
  for (let i=0; i<polygon.length && inside.length; i++) {
    const a = polygon[i], b = polygon[(i+1)%polygon.length], clipped = [];
    let prev = inside.at(-1), d = sign*cross(a,b,prev);
    for (const p of inside) {
      const next = sign*cross(a,b,p);
      if ((d < 0) !== (next < 0)) {
        const t = d/(d-next);
        clipped.push([prev[0]+t*(p[0]-prev[0]),prev[1]+t*(p[1]-prev[1])]);
      }
      if (next >= 0) clipped.push(p);
      prev = p;
      d = next;
    }
    inside = clipped;
  }
  // Touching at an endpoint or along a shared edge is not an overpass.
  return inside.some((p,i) => i>1 && Math.abs(cross(inside[0],inside[i-1],p)) > 1e-6) ? inside : [];
}

// Opposite OSM axes can be closer than the two half widths. Limit how much
// pavement each side extends towards the median, without narrowing lanes.
// Use the tightest section of each link so its offset stays parallel through
// bends. The junction gates below interpolate between successive offsets.
function separateDecks(shifts,lane) {
  const spans=[], landings=[];
  for (const deck of shifts.values()) {
    const {original,half}=deck;
    const padding=half+lane/2;
    for (let i=1;i<original.length;i++) {
      const a=original[i-1], b=original[i], dx=b[0]-a[0], dy=b[1]-a[1];
      const length=Math.hypot(dx,dy);
      spans.push({deck,a,b,dx:dx/length,dy:dy/length,length,
        left:Math.min(a[0],b[0])-padding,right:Math.max(a[0],b[0])+padding,
        bottom:Math.min(a[1],b[1])-padding,top:Math.max(a[1],b[1])+padding});
    }
  }
  // Measure the signed distance only where the two spans run alongside
  // one another. The nearest point may be a vertex on either polyline.
  function gap(s,[x,y]) {
    x-=s.a[0]; y-=s.a[1];
    const along=s.dx*x+s.dy*y;
    return along>=0 && along<=s.length ? s.dx*y-s.dy*x : Infinity;
  }
  function matchEnds(s,t) {
    if (s.a!==s.deck.original[0] || t.b!==t.deck.original.at(-1)) return;
    const a=s.deck.start,b=t.deck.end;
    if (a==null || b==null || a===b) return;
    const dx=t.b[0]-s.a[0],dy=t.b[1]-s.a[1];
    if (Math.abs(dx*s.dx+dy*s.dy)<lane) landings.push([a,b]);
  }
  const nearby=new Set();
  for (const s of spans.sort((a,b)=>a.left-b.left)) {
    for (const t of nearby) {
      if (t.right<s.left) {nearby.delete(t);continue;}
      const a=s.deck, b=t.deck;
      if (a===b || a.level!==b.level || s.top<t.bottom || t.top<s.bottom ||
          s.dx*t.dx+s.dy*t.dy>-.95) continue;
      // End-to-end spans with no common longitudinal interval are unrelated.
      const along=p=>s.dx*(p[0]-s.a[0])+s.dy*(p[1]-s.a[1]);
      if (along(t.a)<=0 || along(t.b)>=s.length) continue;
      const distance=Math.min(gap(s,t.a),gap(s,t.b),gap(t,s.a),gap(t,s.b));
      const width=a.half+b.half;
      if (!(distance>=0 && distance<width+lane)) continue;
      matchEnds(s,t);
      matchEnds(t,s);
      if (distance>=width) continue;
      // Leave a narrow median (about 56 cm for a 3.5 m lane). Never
      // move the inner edge past the native baseline, even for coincident axes.
      const ratio=Math.max(0,distance-.16*lane)/width;
      a.inside=Math.min(a.inside,ratio*a.half);
      b.inside=Math.min(b.inside,ratio*b.half);
    }
    nearby.add(s);
  }
  return landings;
}

// Resolve grazing contacts between an approach and a separate parallel
// street. Keep the native route and the lane widths intact. A first pass
// identifies the grades so that ordinary level streets stay in place.
function separateApproaches(scene,shifts,counts,lane) {
  const faces=[], offsets=new Map();
  for (const l of scene.source.links) {
    if (Number(l.layer)) continue;
    const s=scene.sections(l.id);
    for (let i=1;i<s.length;i++) {
      const [a,b,h]=s[i-1], [c,d,z]=s[i];
      const ramp=h!==z;
      if (!ramp && h!==0) continue;
      const dx=c[0]-a[0],dy=c[1]-a[1],len=Math.hypot(dx,dy);
      if (len<1e-5) continue;
      faces.push({...planFace([a,c,d,b],0),l,ramp,h,z,len,dx:dx/len,dy:dy/len});
    }
  }
  for (const [id,node] of scene.nodes) {
    if (node.face && node.z) faces.push({...node.face,joint:id,ramp:false,dx:0,dy:0});
  }
  const active=new Set();
  for (const a of faces.sort((x,y)=>x.left-y.left)) {
    for (const b of active) {
      if (b.right<=a.left) {active.delete(b); continue;}
      if (a.ramp===b.ramp) continue;
      const [grade,flat]=a.ramp?[a,b]:[b,a];
      if (flat.l && (flat.l===grade.l || Math.abs(a.dx*b.dx+a.dy*b.dy)<.94)) continue;
      if ([grade.l.start_junction,grade.l.end_junction].some(j=>j!=null &&
          (j===flat.l?.start_junction || j===flat.l?.end_junction || j===flat.joint))) continue;
      const area=sharedArea(a,b);
      const z=flat.l ? 0 : scene.nodes.get(flat.joint).z;
      if (!area.some(([x,y])=>Math.abs(sectionHeight(grade.points,grade.h,grade.z,x,y)-z)<.015)) continue;
      const movable=f=>f.l&&counts.get(f.l.segment_id)===1&&!shifts.has(f.l.id);
      const move=movable(flat)?flat:grade, fixed=move===flat?grade:flat;
      if (!movable(move)) continue;
      const [x,y]=move.points[0],width=move.l.lanes*lane;
      const lateral=([u,v])=>(u-x)*move.dy-(v-y)*move.dx;
      // Only measure the part of the parallel strip beside this section.
      // Extrapolating a long edge around a bend exaggerates the offset.
      const values=fixed.points.map(p=>{
        if (!fixed.l) return lateral(p);
        const along=(p[0]-x)*move.dx+(p[1]-y)*move.dy;
        const retreat=(Math.max(0,Math.min(move.len,along))-along)/(fixed.dx*move.dx+fixed.dy*move.dy);
        return lateral([p[0]+fixed.dx*retreat,p[1]+fixed.dy*retreat]);
      });
      const min=Math.min(...values),max=Math.max(...values);
      const delta=width-min<max?min-width-lane*.2:max+lane*.2;
      if (Math.abs(delta)>lane*2.25) continue;
      const old=offsets.get(move.l)??0;
      if (Math.abs(delta)>Math.abs(old)) offsets.set(move.l,delta);
    }
    active.add(a);
  }
  for (const [l,delta] of offsets) {
    shifts.set(l.id,{original:distinctPoints(l.points),inside:-delta,half:lane*l.lanes/2});
  }
  return offsets.size;
}

// One-way OSM ways on a divided viaduct describe the carriageway centre.
// Native cells instead use its left edge as the baseline. Reconcile them only
// for display. A shared two-way way already uses the median as its baseline.
function distinctPoints(points) {
  return points.filter(([x,y],i,a)=>!i || x!==a[i-1][0] || y!==a[i-1][1]);
}

const deckLayouts = new WeakMap();
function deckLayout(source) {
  if (deckLayouts.has(source)) return deckLayouts.get(source);
  const lane=source.lane_width??10, counts=new Map(), shifts=new Map();
  for (const l of source.links) counts.set(l.segment_id,(counts.get(l.segment_id)??0)+1);
  for (const link of source.links) {
    if (!source.directed_import || !link.osm?.bridge || !(Number(link.layer)>0) ||
        link.lanes<2 || link.segment_id==null || counts.get(link.segment_id)!==1) continue;
    const original=distinctPoints(link.points);
    if (original.length<2) continue;
    const half=link.lanes*lane/2;
    shifts.set(link.id,{original,half,inside:half,level:Number(link.layer),
      start:link.start_junction,end:link.end_junction});
  }
  const deckLandings=separateDecks(shifts,lane);
  // At a fork, offset a single-lane ramp to the side of the through
  // carriageway if it would otherwise run inside the deck. Keep the same
  // translation for the lane, connector gates, vehicle and inverse picking.
  const mouths=new Map();
  if (source.directed_import) for (const l of source.links) {
    for (const [node,i] of [[l.start_junction,0],[l.end_junction,-1]]) {
      if (node==null || l.points.length<2) continue;
      if (!mouths.has(node)) mouths.set(node,[]);
      mouths.get(node).push({l,i});
    }
  }
  for (const arms of mouths.values()) for (const {l,i} of arms) {
    if (shifts.has(l.id) || !l.osm?.bridge || l.lanes!==1 || counts.get(l.segment_id)!==1) continue;
    for (const {l:other,i:j} of arms) {
      const main=shifts.get(other.id);
      if (!main || main.half<=lane/2 || j!==i || Number(other.layer)!==Number(l.layer)) continue;
      const a=main.original.at(i), b=main.original.at(i?-2:1);
      const dx=b[0]-a[0],dy=b[1]-a[1],norm=Math.hypot(dx,dy);
      const normal=([x,y])=>((x-a[0])*dy-(y-a[1])*dx)*(i?-1:1)/norm;
      const side=normal(l.points.at(i)), next=normal(l.points.at(i?-2:1));
      if (!(side+lane>-main.inside && side<2*main.half-main.inside)) continue;
      const outside=next+lane/2>main.half-main.inside ? 2*main.half-main.inside : -main.inside-lane;
      const original=distinctPoints(l.points);
      if (original.length<2) continue;
      const offset=outside-side;
      shifts.set(l.id,{original,inside:-offset,half:lane/2});
      // A short untagged continuation often reconnects the ramp to a
      // parallel service road. Preserve the gap on that side of the ramp
      // too. Only adjust a one-way feeder with a verified common merge.
      const at=i ? l.start_junction : l.end_junction;
      for (const {l:tail,i:end} of mouths.get(at)??[]) {
        if (end!==i || Number(tail.layer) || tail.points.length!==2) continue;
        const [p,q]=tail.points;
        if (Math.hypot(p[0]-q[0],p[1]-q[1])>lane*8) continue;
        const joint=i ? tail.start_junction : tail.end_junction;
        for (const {l:feeder,i:k} of mouths.get(joint)??[]) {
          if (k===i || feeder===tail || Number(feeder.layer) || counts.get(feeder.segment_id)!==1 ||
              shifts.has(feeder.id)) continue;
          const a=feeder.points.at(k), b=feeder.points.at(k?-2:1);
          const x=a[0]-b[0],y=a[1]-b[1];
          if ((dx*x+dy*y)<.9*norm*Math.hypot(x,y)) continue;
          const original=distinctPoints(feeder.points);
          if (original.length>=2) shifts.set(feeder.id,{original,inside:-offset,half:lane*feeder.lanes/2});
        }
      }
      break;
    }
  }
  // A tunnel's last approach can be tagged as a surface way. Leave
  // room for it beside the continuing one-way carriageway at the portal.
  for (const arms of mouths.values()) for (const {l,i} of arms) {
    if (Number(l.layer) || shifts.has(l.id) || counts.get(l.segment_id)!==1) continue;
    const far=i ? l.start_junction : l.end_junction;
    if (!(mouths.get(far)??[]).some(t=>Number(t.l.layer)<0)) continue;
    for (const {l:other,i:j} of arms) {
      if (i!==j || other===l || Number(other.layer) || shifts.has(other.id) ||
          counts.get(other.segment_id)!==1) continue;
      const a=l.points.at(i), b=l.points.at(i?-2:1);
      const dx=b[0]-a[0],dy=b[1]-a[1],norm=Math.hypot(dx,dy);
      const normal=([x,y])=>((x-a[0])*dy-(y-a[1])*dx)*(i?-1:1)/norm;
      const c=other.points.at(i),d=other.points.at(i?-2:1);
      if (!(norm>0) || dx*(d[0]-c[0])+dy*(d[1]-c[1])<.9*norm*Math.hypot(d[0]-c[0],d[1]-c[1])) continue;
      const gap=normal(c);
      if (!(gap+other.lanes*lane>0 && gap<l.lanes*lane)) continue;
      const outside=normal(d)>0 ? l.lanes*lane : -other.lanes*lane;
      const original=distinctPoints(other.points);
      if (original.length>=2) shifts.set(other.id,{original,inside:gap-outside,half:lane*other.lanes/2});
    }
  }
  const drawLink=link=>{
    const shift=shifts.get(link.id);
    if (!shift) return link;
    const {original,inside,half}=shift;
    const points=roadStripe(original,-inside), deckEdge=roadStripe(original,2*half-inside);
    // Picking and vehicle placement must use corresponding centre lines even
    // when the displayed centre no longer coincides with the OSM axis.
    shift.native=inside===half ? deckEdge : roadStripe(original,half);
    shift.display=inside===half ? original : roadStripe(original,half-inside);
    Object.assign(shift,{points,deckEdge});
    return {...link,points,deckEdge};
  };
  let links=source.links.map(drawLink);
  if (source.directed_import && source.links.some(l=>Number(l.layer))) {
    const probe=bridgeScene({...source,links,deckLandings},-1,true);
    if (separateApproaches(probe,shifts,counts,lane)) links=source.links.map(drawLink);
  }
  const geometry=shifts.size ? {...source,links,deckLandings} : source;
  const mix=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
  const ratio=(x,y,a,b)=>{
    const dx=b[0]-a[0],dy=b[1]-a[1];
    return Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
  };
  function translate(id,x,y,inverse=false) {
    const shift=shifts.get(id);
    if (!shift) return [x,y];
    const {original,points}=shift;
    const line=inverse ? shift.display : shift.native;
    let nearest=Infinity,delta;
    for (let i=1;i<line.length;i++) {
      const t=ratio(x,y,line[i-1],line[i]);
      const [u,v]=mix(line[i-1],line[i],t);
      const d=(x-u)**2+(y-v)**2;
      if (d>=nearest) continue;
      nearest=d;
      const [a,b]=mix(original[i-1],original[i],t), [p,q]=mix(points[i-1],points[i],t);
      delta=inverse ? [a-p,b-q] : [p-a,q-b];
    }
    return [x+delta[0],y+delta[1]];
  }

  // Match the native explicit connector order. Interpolate between the two
  // lane gates: a car changes reference frames gradually as it merges.
  const connectors=new Map();
  if (shifts.size) {
    const byId=new Map(source.links.map(l=>[l.id,l])), affected=new Set();
    for (const id of shifts.keys()) {
      affected.add(byId.get(id).start_junction);
      affected.add(byId.get(id).end_junction);
    }
    const gate=(link,laneId,end)=>{
      const raw=link.points, i=end ? raw.length-1 : 0;
      const a=raw[i],b=raw[i+(end?-1:1)];
      const dx=b[0]-a[0],dy=b[1]-a[1];
      const k=(end?-1:1)*lane*(laneId+.5)/(Math.hypot(dx,dy)||1);
      const p=[a[0]+dy*k,a[1]-dx*k];
      const shift=shifts.get(link.id);
      if (!shift) return [p,p];
      const j=end ? -1 : 0;
      return [p,mix(shift.points.at(j),shift.deckEdge.at(j),(laneId+.5)/link.lanes)];
    };
    for (const l of [...source.links].sort((a,b)=>a.id-b.id)) {
      const node=l.end_junction;
      if (node==null || !affected.has(node)) continue;
      if (!connectors.has(node)) connectors.set(node,[]);
      for (const m of [...(l.movements??[])].sort((a,b)=>a.target-b.target)) {
        const out=byId.get(m.target);
        if (!out || out.start_junction!==node) continue;
        for (const i of m.lanes) for (let j=0;j<out.lanes;j++) {
          connectors.get(node).push([gate(l,i,true),gate(out,j,false)]);
        }
      }
    }
  }
  function vehicle(v) {
    if (!v.in_cross) {
      if (!shifts.has(v.link_id)) return v;
      const [x,y]=translate(v.link_id,v.x,v.y);
      return {...v,x,y};
    }
    const path=connectors.get(v.cross_id)?.[v.cross_lane_id];
    if (!path) return v;
    const [[a,p],[b,q]]=path;
    if (a===p && b===q) return v;
    const t=ratio(v.x,v.y,a,b),[x,y]=mix(p,q,t);
    return {...v,x,y};
  }
  let last,displayed;
  const fleet=cars=>{
    if (!shifts.size) return cars;
    if (last!==cars) {last=cars; displayed=cars.map(vehicle);}
    return displayed;
  };
  const layout={geometry,translate,fleet};
  deckLayouts.set(source,layout);
  return layout;
}

// A merger's full pavement must meet at the junction elevation. Measure the
// common footprint on both sides of the junction, including the outside of
// bends. A grade starting inside this interval exposes its kerb across traffic.
function landingLength(profile,node,profiles,reverse,lane) {
  if (!node) return 0;
  const {strips,distances}=profile, length=distances.at(-1);
  const surfaces=node.links.map(l=>profiles.get(l.id))
    .filter(p=>p && p!==profile).flatMap(p=>p.strips);
  if (node.face) surfaces.push(node.face);
  // Include the neighbouring hull across a short, flat stub. At a skew
  // merge it can extend back across the next approach.
  for (const l of node.links) {
    const p=profiles.get(l.id);
    if (!p || p===profile || p.distances.at(-1)>4*lane) continue;
    const far=p.ends.find(n=>n && n!==node);
    if (far?.face && far.z===node.z) surfaces.push(far.face);
  }
  let flat=0;
  for (let j=0;j<strips.length;j++) {
    const i=reverse ? strips.length-1-j : j, strip=strips[i];
    const [a,b,c,d]=strip.points;
    const len=distances[i+1]-distances[i];
    const near=reverse ? length-distances[i+1] : distances[i];
    for (const face of surfaces) {
      for (const [x,y] of sharedArea(strip,face)) {
        const t=((x-a[0])*(b[0]-a[0])+(y-a[1])*(b[1]-a[1]))/(len*len);
        const u=((x-d[0])*(c[0]-d[0])+(y-d[1])*(c[1]-d[1]))/
          ((c[0]-d[0])**2+(c[1]-d[1])**2 || 1);
        const along=reverse ? 1-Math.min(t,u) : Math.max(t,u);
        flat=Math.max(flat,near+len*Math.min(1,along));
      }
    }
  }
  return flat ? Math.min(length,flat+lane*.5) : 0;
}

function bridgeScene(geometry, ySign, sectionsOnly=false) {
  if (lastBridgeScene?.source === geometry && lastBridgeScene.ySign === ySign) return lastBridgeScene;
  const lane = geometry.lane_width ?? 10;
  const rise = 1.5 * lane;
  const project = (x,y,z=0) => [x - .5*rise*z, y - ySign*rise*z];
  const nodes = new Map(), profiles = new Map(), faces = [];
  const test = document.createElement('canvas').getContext('2d');

  for (const link of geometry.links) {
    const level = Number(link.layer) || 0;
    const points = distinctPoints(link.points);
    if (points.length < 2) continue;
    const edge = link.deckEdge ?? roadStripe(points, (geometry.directed_import ? 1 : -1) * lane * link.lanes);
    for (const [id,i] of [[link.start_junction,0], [link.end_junction,points.length-1]]) {
      if (id == null) continue;
      if (!nodes.has(id)) nodes.set(id, {level, shared:level, z:0, ends:[], links:[]});
      const node = nodes.get(id);
      node.level = Math.max(node.level, level);
      if (Math.abs(level) < Math.abs(node.shared)) node.shared = level;
      node.ends.push(points[i], edge[i]);
      node.links.push(link);
    }
    const distances = [0], strips = [];
    for (let i=1; i<points.length; i++) {
      distances.push(distances.at(-1)+Math.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]));
      const strip = planFace([points[i-1],points[i],edge[i],edge[i-1]],level);
      strip.link=link;
      faces.push(strip);
      strips.push(strip);
    }
    profiles.set(link.id, {points, edge, level, distances, strips, spans:[],
      ends:[nodes.get(link.start_junction),nodes.get(link.end_junction)]});
  }

  for (const j of geometry.junctions) {
    const node = nodes.get(j.id);
    if (!node) continue;
    // Continue a ramp across a tag change or a fork with one ground stem.
    // An independent through road at a multi-way junction must stay flat.
    const ground = node.links.filter(l=>!Number(l.layer));
    const elevated = node.links.filter(l=>Number(l.layer));
    node.transition = ground.length===1 && elevated.length>0 && elevated.every(l=>
      (l.end_junction===j.id)!==(ground[0].end_junction===j.id) &&
      Math.sign(l.layer)===Math.sign(elevated[0].layer));
    // A continuing viaduct sets the elevation of a merge or fork. Taking
    // the minimum tag of all arms creates a dip at every lower ramp.
    if (elevated.length && !ground.length && elevated.every(l=>l.osm?.bridge && Number(l.layer)>0)) {
      const through = elevated.filter(a=>a.end_junction===j.id && elevated.some(b=>
        b.start_junction===j.id && Number(a.layer)===Number(b.layer) &&
        (a.osm.way===b.osm.way || a.movements?.some(m=>m.target===b.id && m.turn==='through'))));
      if (through.length) node.shared=Math.max(...through.map(l=>Number(l.layer)));
      else if (elevated.length===2 && elevated.some(l=>l.start_junction===j.id) &&
               elevated.some(l=>l.end_junction===j.id)) {
        // Across a tag change keep the shorter span level. The longer
        // neighbour has room to absorb the grade without an abrupt step.
        const length=l=>profiles.get(l.id).distances.at(-1);
        node.shared=Number(elevated.slice().sort((a,b)=>length(a)-length(b))[0].layer);
      }
      node.z=node.shared;
    }
    const hull = convexHull([...node.ends,[j.x,j.y]]);
    if (hull.length >= 3) {
      node.face = planFace(hull,node.shared);
      node.face.node=node;
      faces.push(node.face);
    }
  }
  const overlaps = (face,other) => Math.sign(face.level)*(face.level-other.level) > 0 ? sharedArea(face,other) : [];
  const run = 9*lane; // approach length per unit of layer height
  for (const node of nodes.values()) {
    if (node.shared && node.face && faces.some(f => overlaps(node.face,f).length)) node.z = node.shared;
    if (!node.transition || !node.face) continue;
    const level = node.links.map(l=>Number(l.layer)).filter(Boolean).sort((a,b)=>Math.abs(a)-Math.abs(b))[0];
    // The wide end of a taper can still cover a parallel road. Only extend
    // the deck onto its own approach, never onto the road passing below it.
    const footprint = {...node.face,level};
    if (faces.some(f=>f!==node.face && overlaps(footprint,f).length &&
        !node.links.some(l=>profiles.get(l.id).strips.includes(f)))) node.z = level;
  }
  for (const link of geometry.links) {
    const profile = profiles.get(link.id);
    if (!profile?.level) continue;
    const {points,level,distances,strips,spans} = profile;
    const ramp = run*Math.abs(level);
    for (const [i,strip] of strips.entries()) {
      const [x,y] = points[i], [a,b] = points[i+1], len = distances[i+1]-distances[i];
      for (const other of faces) {
        if (Math.sign(level)*(level-other.level)<=0) continue;
        // Two incident mouths and their common hull do not constitute
        // an independent crossing, even when a bridge tag ends at the gate.
        if (other.node?.links.includes(link) || (other.link &&
            [link.start_junction,link.end_junction].some(id=>id!=null &&
              (id===other.link.start_junction || id===other.link.end_junction)))) continue;
        const area = sharedArea(strip,other);
        if (!area.length) continue;
        const along = area.map(([u,v]) => distances[i]+((u-x)*(a-x)+(v-y)*(b-y))/len);
        spans.push([Math.max(0,Math.min(...along)-lane),Math.min(distances.at(-1),Math.max(...along)+lane)]);
      }
    }
    for (const [id,d] of [[link.start_junction,0],[link.end_junction,distances.at(-1)]]) {
      const node = nodes.get(id);
      if (!node || !spans.length) continue;
      const gap = Math.min(...spans.map(([a,b])=>Math.max(0,a-d,d-b)));
      if (gap>ramp) continue;
      if (node.shared) node.z = node.shared;
      else if (node.transition && Math.abs(node.z)<Math.abs(level)*(1-gap/ramp)) node.z = level*(1-gap/ramp);
    }
  }
  // At paired bridge ends only one carriageway may cover a lower road.
  // Share its clearance before limiting approach grades. Different heights
  // here would project one carriageway across the median in the oblique view.
  for (const [i,j] of geometry.deckLandings??[]) {
    const a=nodes.get(i), b=nodes.get(j);
    if (a?.transition && b?.transition && a.links.length===2 && b.links.length===2)
      a.z=b.z=Math.max(a.z,b.z);
  }
  // A short approach cannot take a full storey of rise in a few metres.
  // Keep clearance at the crossing and share the remaining grade with the
  // next flat junction. Compute all requests before applying any of them.
  const approaches = new Map();
  for (const link of geometry.links) {
    const profile=profiles.get(link.id);
    if (!profile || profile.level) continue;
    const a=nodes.get(link.start_junction), b=nodes.get(link.end_junction);
    if (!a || !b || Boolean(a.z)===Boolean(b.z)) continue;
    const [raised,flat]=a.z ? [a,b] : [b,a];
    const length=profile.distances.at(-1);
    if (length>=run*Math.abs(raised.z)) continue;
    const height=Math.min(Math.abs(raised.z),Math.max(.40,length/run));
    approaches.set(raised,Math.sign(raised.z)*height);
    const remaining=height-length/(run*.7);
    if (remaining>.04 && flat.links.every(l=>!Number(l.layer)) && !approaches.has(flat)) {
      approaches.set(flat,Math.sign(raised.z)*remaining);
    }
  }
  for (const [node,z] of approaches) node.z=z;
  // Some mapped approach links lie entirely inside a neighbouring lane
  // or junction. Share its elevation and move the grade onto the next
  // segment, instead of forcing the whole drop into the last few metres.
  for (const link of geometry.links) {
    const p=profiles.get(link.id);
    const a=nodes.get(link.start_junction), b=nodes.get(link.end_junction);
    if (!p || !a || !b || a.z===b.z) continue;
    if (p.level && p.distances.at(-1)<4*lane && p.strips.every(s=>faces.some(f=>
        f.link && f.level===p.level && f.link!==link &&
        !a.links.includes(f.link) && !b.links.includes(f.link) && sharedArea(s,f).length))) {
      if (a.transition && b.z===p.level) a.z=b.z;
      if (b.transition && a.z===p.level) b.z=a.z;
    }
    const length=p.distances.at(-1);
    const left=landingLength(p,a,profiles,false,lane), right=landingLength(p,b,profiles,true,lane);
    if (!left && !right || length-left-right>=Math.min(run*Math.abs(a.z-b.z),length*.3)) continue;
    if (p.level && a.z===p.level && a.z*b.z>0) b.z=a.z;
    else if (p.level && b.z===p.level && a.z*b.z>0) a.z=b.z;
    else if (a.transition!==b.transition) {
      if (a.transition) a.z=b.z;
      else b.z=a.z;
    } else if (a.links.length===2 && b.links.length>2) a.z=b.z;
    else if (b.links.length===2 && a.links.length>2) b.z=a.z;
  }
  const junctions = geometry.junctions.map(j => {
    const z = nodes.get(j.id)?.z ?? 0, [x,y] = project(j.x,j.y,z);
    return {...j,x,y,z};
  });
  const links = geometry.links.map(link => {
    const profile = profiles.get(link.id);
    if (!profile) return link;
    const {points,edge,level,distances,spans} = profile;
    const length = distances.at(-1);
    const startNode = nodes.get(link.start_junction), endNode = nodes.get(link.end_junction);
    const boundary = (d,other) => {
      if (!level) return 0;
      if (link.osm?.bridge && other>0 && (other===level ||
          (other>level && length<run*(other-level)))) return other;
      // A crop is not the foot of a bridge. Its continuation may still
      // run above the neighbouring carriageway beyond the visible edge.
      if (link.completed?.some(c=>c.at_crop && c.side===(d===0?0:1)) &&
          (spans.length || other)) return level;
      if (spans.some(([a,b])=>Math.max(0,a-d,d-b)<run*Math.abs(level))) return level;
      return length<run*Math.abs(other) ? other : 0;
    };
    const start = startNode?.z ?? boundary(0,endNode?.z);
    const end = endNode?.z ?? boundary(length,startNode?.z);
    if (!spans.length && !start && !end) return link;
    // Keep clearance throughout the crossing. Blending the whole profile
    // back to zero at each OSM split used to cut through the lower road.
    const knots = new Set(distances);
    let height = d => start+(end-start)*d/length;
    if (start!==end && (!level || Math.max(start,end)>=level && Math.min(start,end)<=level)) {
      let left=landingLength(profile,startNode,profiles,false,lane);
      let right=landingLength(profile,endNode,profiles,true,lane);
      const available=length-Math.min(length*.25,lane);
      if (left+right>available) {
        const scale=available/(left+right);
        left*=scale;
        right*=scale;
      }
      if (level && spans.length) {
        const limit=length-Math.min(length*.5,run*Math.abs(start-end));
        const first=Math.min(...spans.map(s=>s[0])), last=Math.max(...spans.map(s=>s[1]));
        if (level===start) left=Math.max(left,Math.min(available-right,last,limit));
        if (level===end) right=Math.max(right,Math.min(available-left,length-first,limit));
      }
      const reach=Math.min(length-left-right,run*Math.abs(start-end));
      if (!level && start*end<0 && length>run*(Math.abs(start)+Math.abs(end))) {
        // An approach can lead directly from an overpass into a tunnel.
        // Return to street level between the two independent grades.
        const drop=run*Math.abs(start)*.75, climb=run*Math.abs(end)*.75;
        knots.add(drop);
        knots.add(length-climb);
        height=d=>start*Math.max(0,1-d/drop)+end*Math.max(0,1-(length-d)/climb);
      } else {
        if (!level && start===0) left=length-right-reach;
        else if (!level && end===0) right=length-left-reach;
        const grade=length-left-right;
        for (let i=0;i<=12;i++) {
          const d=left+grade*i/12;
          if (d>0 && d<length && !distances.some(k=>Math.abs(k-d)<1e-6)) knots.add(d);
        }
        height=d=>{
          if (d<=left) return start;
          if (d>=length-right) return end;
          const t=(d-left)/grade;
          return start+(end-start)*t*t*(3-2*t);
        };
      }
    } else if (start===end && start===level) {
      height=()=>level;
    } else if (spans.length) {
      const first = Math.min(...spans.map(s=>s[0])), last = Math.max(...spans.map(s=>s[1]));
      const climb = Math.min(length*.5,Math.abs(level-start)*run);
      const drop = Math.min(length*.5,Math.abs(level-end)*run);
      const from = Math.min(length*.4,landingLength(profile,startNode,profiles,false,lane));
      const to = Math.min(length*.4,landingLength(profile,endNode,profiles,true,lane));
      const a = Math.max(from,start===0 ? first-climb : 0);
      const b = Math.min(length-to,end===0 ? last+drop : length);
      const left = Math.min(a+climb,Math.max(first,climb*.8));
      const right = Math.max(b-drop,Math.min(last,length-drop*.8));
      for (const d of [a,left,right,b]) knots.add(d);
      height = d => {
        if (d<=a) return start;
        if (d>=b) return end;
        if (d<left) return start+(level-start)*(d-a)/(left-a);
        if (d>right) return end+(level-end)*(b-d)/(b-right);
        return level;
      };
    }
    const elevated = [], deckEdge = [], heights = [], stations = [...knots].sort((a,b)=>a-b);
    const mix = (a,b,t) => [a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])];
    const sections = [];
    let i = 1;
    for (const d of stations) {
      while (distances[i] < d) i++;
      const t = (d-distances[i-1])/(distances[i]-distances[i-1]), z = height(d);
      // Lift both original edges. Offsetting an already inclined line rotates
      // the lane out from underneath its cars and leaves gaps at junctions.
      const a = mix(points[i-1],points[i],t), b = mix(edge[i-1],edge[i],t);
      sections.push([a,b,z]);
      elevated.push(project(...a,z));
      deckEdge.push(project(...b,z));
      heights.push(z);
    }
    profile.sections = sections;
    profile.heightAt = (x,y) => {
      // Resolve the longitudinal position within this link's own carriageway.
      // At a bend the inner and outer edges can have very different lengths.
      let best = Infinity, along = 0;
      for (let i=1; i<points.length; i++) {
        const [a,b] = points[i-1], dx = points[i][0]-a, dy = points[i][1]-b;
        const width = (edge[i-1][0]-a)*dy-(edge[i-1][1]-b)*dx;
        const across = width ? ((x-a)*dy-(y-b)*dx)/width : 0;
        const fraction = Math.max(0, Math.min(1,across));
        const near = mix(points[i-1],edge[i-1],fraction), far = mix(points[i],edge[i],fraction);
        const u = far[0]-near[0], v = far[1]-near[1];
        const t = Math.max(0,Math.min(1,((x-near[0])*u+(y-near[1])*v)/(u*u+v*v || 1)));
        const error = (x-near[0]-u*t)**2+(y-near[1]-v*t)**2;
        if (error < best) {
          best = error;
          along = distances[i-1]+t*(distances[i]-distances[i-1]);
        }
      }
      let k = 1;
      while (k<stations.length-1 && stations[k]<along) k++;
      const [a,b,h]=sections[k-1], [d,e,z]=sections[k];
      if (h===z) return h;
      const value=sectionHeight([a,d,e,b],h,z,x,y);
      return Math.max(Math.min(h,z),Math.min(Math.max(h,z),value));
    };
    return {...link, points:elevated, deckEdge, heights};
  });
  // The orbit camera uses the same longitudinal stations before oblique projection.
  const sections = id => {
    const profile = profiles.get(id);
    if (!profile) return [];
    return profile.sections ??= profile.points.map((a,i) => [a,profile.edge[i],0]);
  };
  if (sectionsOnly) return {source:geometry,sections,nodes};
  const roadHeight = (id,x,y) => profiles.get(id)?.heightAt?.(x,y) ?? 0;
  const onRoad = (id,x,y) => project(x,y,roadHeight(id,x,y));
  const onJunction = (id,x,y) => project(x,y,nodes.get(id)?.z);
  const byId = new Map(links.map(link => [link.id,link]));
  // Lifting the deck can reveal one lane and cover a different one. Keep the
  // union of both views so a vehicle cannot disappear when the view changes.
  function masks(lifted) {
    const covers = [], ends = new Map();
    function add(points,level) {
      if (points.length<3) return;
      const path = new Path2D();
      for (const point of points) path.lineTo(...point);
      path.closePath();
      covers.push({...planFace(points,level),path});
    }
    for (const link of links) {
      const profile = profiles.get(link.id);
      if (!profile) continue;
      const raised = lifted && link.heights;
      const line = raised ? link.points : profile.points, edge = raised ? link.deckEdge : profile.edge;
      add([...line,...edge.slice().reverse()],profile.level);
      if (raised && profile.level>0) {
        for (const side of [line,edge]) add(bridgeSide(side,link.heights,lane,ySign),profile.level);
      }
      for (const [id,i] of [[link.start_junction,0],[link.end_junction,line.length-1]]) {
        if (id == null) continue;
        if (!ends.has(id)) ends.set(id,[]);
        ends.get(id).push(line[i],edge[i]);
      }
    }
    for (const j of lifted ? junctions : geometry.junctions) {
      if (ends.has(j.id)) add(convexHull([...ends.get(j.id),[j.x,j.y]]),nodes.get(j.id).level);
    }
    return (x,y,level) => covers.some(c => c.level>level && x>=c.left && x<=c.right &&
      y>=c.bottom && y<=c.top && test.isPointInPath(c.path,x,y));
  }
  const inPlan = masks(false), inScene = masks(true);
  const vehicleLevel=v=>{
    if (v.in_cross) return nodes.get(v.cross_id)?.level??0;
    const profile=profiles.get(v.link_id);
    if (!profile) return 0;
    const h=profile.heightAt?.(v.x,v.y)??0;
    return Math.max(profile.level,Math.floor(h+1e-6));
  };
  let previous, projected;
  function fleet(vehicles) {
    if (vehicles === previous) return projected;
    projected = vehicles.map(v => {
      const layer = vehicleLevel(v);
      const [x,y] = v.in_cross ? onJunction(v.cross_id,v.x,v.y) : onRoad(v.link_id,v.x,v.y);
      const under = inPlan(v.x,v.y,layer) || inScene(x,y,layer);
      const displayed = {...v,x,y,under,level:layer};
      if (!v.in_cross) displayed.sceneHeading = linkHeading(displayed,byId,ySign);
      return displayed;
    });
    previous = vehicles;
    return projected;
  }
  const crossings=geometry.crossings?.map(c=>({...c,point:onRoad(c.links[0],...c.point)}));
  const plan={...geometry,links:geometry.links.map(link=>{
    const profile=profiles.get(link.id);
    if (!profile?.heightAt) return link;
    return {...link,points:profile.sections.map(s=>s[0]),deckEdge:profile.sections.map(s=>s[1]),
      heights:profile.sections.map(s=>s[2])};
  }),junctions:geometry.junctions.map(j=>({...j,z:nodes.get(j.id)?.z??0}))};
  lastBridgeScene = {source:geometry, plan, geometry:{...geometry,links,junctions,crossings}, ySign, onRoad, onJunction, fleet,
    sections, roadHeight, nodes, inPlan, vehicleLevel};
  return lastBridgeScene;
}

// Only a shallow, solid fascia at raised spans. Include it in picking so a
// click on a deck edge cannot select the vehicle hidden immediately behind it.
function bridgeSide(side, heights, lane, ySign) {
  const lower = side.map(([x,y],i) => {
    const depth = lane*.23 * Math.min(1,heights[i]);
    return [x+.5*depth,y+ySign*depth];
  });
  return [...side,...lower.reverse()];
}
function drawBridgeSides(roads, lanePixels) {
  for (const {line,edge,link,level} of roads) {
    if (!link.heights) continue;
    for (const side of [line,edge]) {
      const path = fillPolygon(bridgeSide(side,link.heights,lanePixels,1), '#213648');
      hitTargets.push({kind:'link',id:link.id,level,path,line:side,radius:0});
    }
  }
}

// An annotation never repaints the vehicle over a higher road. The tip points
// to its projected center, while the clickable badge sits clear of the body.
function drawBridgeMarkers(vehicles, at, lanePixels, width, height) {
  const markers = [];
  const radius = Math.min(5, Math.max(1.8, lanePixels*.32));
  const offset = radius<3 ? 0 : radius+Math.min(12,lanePixels*.45);
  const cars = offset ? hitTargets.filter(t => t.kind==='vehicle') : [];
  function clear(x,y,v) {
    if (x<radius || x>width-radius || y<radius || y>height-radius) return false;
    if (markers.some(m => Math.hypot(x-m.pin[0],y-m.pin[1])<2*radius+1)) return false;
    return !cars.some(t => t.id!==v.id && t.level>=v.level &&
      Math.hypot(x-t.center[0],y-t.center[1]) < t.halfLength+radius+1);
  }
  ctx.save();
  ctx.setLineDash([]);
  for (const v of vehicles) {
    const center = at(v.x,v.y), [x,y] = center;
    if (x < 0 || y < 0 || x > width || y > height) continue;
    const active = selection?.kind === 'vehicle' && selection.id === v.id;
    const color = active ? '#ffba51' : '#44f5d2';
    let pin = center;
    if (offset) {
      // Prefer an empty patch beside a passing upper vehicle.
      pin = [[x,y-offset],[x+offset,y],[x-offset,y],[x,y+offset]].find(p => clear(...p,v))
        ?? [x, y-offset < radius ? y+offset : y-offset];
      const tip = [x+2*(pin[0]-x)/offset,y+2*(pin[1]-y)/offset];
      stroke([pin,tip],2.8,'#09232f');
      stroke([pin,tip],1.2,color);
    }
    circle(...pin,radius+1.1,'#09232f');
    circle(...pin,radius,color);
    if (radius>=3) {
      const [a,b] = pin, r = radius*.52;
      stroke([[a-r,b-r*.35],[a,b+r*.55],[a+r,b-r*.35]],1.5,'#09232f');
    }
    markers.push({kind:'vehicle',id:v.id,center,pin,radius:Math.max(4,radius+1)});
  }
  ctx.restore();
  return markers;
}
