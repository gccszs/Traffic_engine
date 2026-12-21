// The engine stays in plan coordinates. Only lift spans that overlap another
// level, with short approaches on either side. Compute these once per network.
let lastBridgeScene;

function planFace(points, level) {
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
  return {points, level, left:Math.min(...xs), right:Math.max(...xs), bottom:Math.min(...ys), top:Math.max(...ys)};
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

function bridgeScene(geometry, ySign) {
  if (lastBridgeScene?.source === geometry && lastBridgeScene.ySign === ySign) return lastBridgeScene;
  const lane = geometry.lane_width ?? 10;
  const rise = 1.5 * lane;
  const project = (x,y,z=0) => [x - .5*rise*z, y - ySign*rise*z];
  const nodes = new Map(), profiles = new Map(), faces = [];
  const test = document.createElement('canvas').getContext('2d');

  for (const link of geometry.links) {
    const level = Number(link.layer) || 0;
    const points = link.points.filter(([x,y],i,a) => !i || x !== a[i-1][0] || y !== a[i-1][1]);
    if (points.length < 2) continue;
    const edge = roadStripe(points, (geometry.directed_import ? 1 : -1) * lane * link.lanes);
    for (const [id,i] of [[link.start_junction,0], [link.end_junction,points.length-1]]) {
      if (id == null) continue;
      if (!nodes.has(id)) nodes.set(id, {level, shared:level, z:0, ends:[]});
      const node = nodes.get(id);
      node.level = Math.max(node.level, level);
      if (Math.abs(level) < Math.abs(node.shared)) node.shared = level;
      node.ends.push(points[i], edge[i]);
    }
    const distances = [0], strips = [];
    for (let i=1; i<points.length; i++) {
      distances.push(distances.at(-1)+Math.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]));
      const strip = planFace([points[i-1],points[i],edge[i],edge[i-1]],level);
      faces.push(strip);
      strips.push(strip);
    }
    profiles.set(link.id, {points, edge, level, distances, strips, spans:[]});
  }

  for (const j of geometry.junctions) {
    const node = nodes.get(j.id);
    if (!node) continue;
    const hull = convexHull([...node.ends,[j.x,j.y]]);
    if (hull.length >= 3) {
      node.face = planFace(hull,node.shared);
      faces.push(node.face);
    }
  }
  const overlaps = (face,other) => Math.sign(face.level)*(face.level-other.level) > 0 ? sharedArea(face,other) : [];
  for (const node of nodes.values()) {
    if (node.shared && node.face && faces.some(f => overlaps(node.face,f).length)) node.z = node.shared;
  }
  for (const link of geometry.links) {
    const profile = profiles.get(link.id);
    if (!profile?.level) continue;
    const {points,level,distances,strips,spans} = profile;
    const ramp = profile.ramp = 4*rise*Math.abs(level);
    for (const [i,strip] of strips.entries()) {
      const [x,y] = points[i], [a,b] = points[i+1], len = distances[i+1]-distances[i];
      for (const other of faces) {
        const area = overlaps(strip,other);
        if (!area.length) continue;
        const along = area.map(([u,v]) => distances[i]+((u-x)*(a-x)+(v-y)*(b-y))/len);
        spans.push([Math.max(0,Math.min(...along)-lane),Math.min(distances.at(-1),Math.max(...along)+lane)]);
      }
    }
    for (const [id,d] of [[link.start_junction,0],[link.end_junction,distances.at(-1)]]) {
      const node = nodes.get(id);
      if (node && spans.some(([a,b]) => d>=a-ramp && d<=b+ramp)) node.z = node.shared;
    }
  }
  const junctions = geometry.junctions.map(j => {
    const z = nodes.get(j.id)?.z ?? 0, [x,y] = project(j.x,j.y,z);
    return {...j,x,y,z};
  });
  const links = geometry.links.map(link => {
    const profile = profiles.get(link.id);
    if (!profile?.level) return link;
    const {points,edge,level,distances,spans,ramp} = profile;
    const length = distances.at(-1);
    const start = nodes.get(link.start_junction)?.z ?? (spans.some(([a]) => a<=lane) ? level : 0);
    const end = nodes.get(link.end_junction)?.z ?? (spans.some(([,b]) => b>=length-lane) ? level : 0);
    if (!spans.length && !start && !end) return link;
    // Nearby crossings share one approach. At an actual junction every
    // carriageway must end at the same height, including the ground approaches.
    const ranges = [];
    for (const [a,b] of spans.sort((a,b) => a[0]-b[0])) {
      const last = ranges.at(-1);
      if (last && a<=last[1]+2*ramp) last[1] = Math.max(last[1],b);
      else ranges.push([a,b]);
    }
    const run = Math.min(length*.4,ramp);
    const height = d => {
      const left = Math.max(0,1-d/run), right = Math.max(0,1-(length-d)/run);
      let strength = 0;
      for (const [a,b] of ranges) strength = Math.max(strength,1-Math.max(0,a-d,d-b)/ramp);
      return level*strength*(1-left-right) + start*left + end*right;
    };
    const knots = new Set([...distances,run,length-run]);
    for (const [a,b] of ranges) for (const d of [a-ramp,a,b,b+ramp]) {
      if (d>0 && d<length) knots.add(d);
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
      const t = (along-stations[k-1])/(stations[k]-stations[k-1]);
      return heights[k-1]+t*(heights[k]-heights[k-1]);
    };
    return {...link, points:elevated, deckEdge, heights};
  });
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
      const raised = lifted && link.deckEdge;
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
  let previous, projected;
  function fleet(vehicles) {
    if (vehicles === previous) return projected;
    projected = vehicles.map(v => {
      const layer = (v.in_cross ? nodes.get(v.cross_id) : profiles.get(v.link_id))?.level ?? 0;
      const [x,y] = v.in_cross ? onJunction(v.cross_id,v.x,v.y) : onRoad(v.link_id,v.x,v.y);
      const under = inPlan(v.x,v.y,layer) || inScene(x,y,layer);
      const displayed = {...v,x,y,under,level:layer};
      if (!v.in_cross) displayed.sceneHeading = linkHeading(displayed,byId,ySign);
      return displayed;
    });
    previous = vehicles;
    return projected;
  }
  // The orbit camera uses the same longitudinal stations before oblique projection.
  const sections = id => {
    const profile = profiles.get(id);
    if (!profile) return [];
    return profile.sections ??= profile.points.map((a,i) => [a,profile.edge[i],0]);
  };
  lastBridgeScene = {source:geometry, geometry:{...geometry,links,junctions}, ySign, onRoad, onJunction, fleet,
    sections, roadHeight, nodes, inPlan};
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
