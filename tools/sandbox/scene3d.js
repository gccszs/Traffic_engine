// Oblique projection for inspecting stacked roads. This is display geometry only.
// The simulation, recorded trajectories and coordinate readouts stay in the original plane.
let lastBridgeScene;

function bridgeScene(geometry, ySign) {
  if (lastBridgeScene?.source === geometry && lastBridgeScene.ySign === ySign) return lastBridgeScene;
  const lane = geometry.lane_width ?? 10;
  // Preserve the original XY plane. Only nonzero layers are displaced.
  const rise = 3 * lane;
  const project = (x, y, z = 0) => [x - .5 * rise * z, y - ySign * rise * z];
  const nodes = new Map(), profiles = new Map(), covers = [];
  const test = document.createElement('canvas').getContext('2d');

  // Test the original plan footprint, before lifting a deck or changing the camera.
  function cover(points, level) {
    if (points.length < 3) return;
    const path = new Path2D();
    let left = Infinity, right = -Infinity, bottom = Infinity, top = -Infinity;
    for (const [x,y] of points) {
      path.lineTo(x,y);
      left = Math.min(left,x); right = Math.max(right,x);
      bottom = Math.min(bottom,y); top = Math.max(top,y);
    }
    path.closePath();
    covers.push({path, level, left, right, bottom, top});
  }

  for (const link of geometry.links) {
    const level = Number(link.layer) || 0;
    const points = link.points.filter(([x,y],i,a) => !i || x !== a[i-1][0] || y !== a[i-1][1]);
    if (points.length < 2) continue;
    const edge = roadStripe(points, (geometry.directed_import ? 1 : -1) * lane * link.lanes);
    cover([...points, ...edge.slice().reverse()], level);
    for (const [id,i] of [[link.start_junction,0], [link.end_junction,points.length-1]]) {
      if (id == null) continue;
      if (!nodes.has(id)) nodes.set(id, {level, z:level, ends:[]});
      const node = nodes.get(id);
      node.level = Math.max(node.level, level);
      // A bridge meets its approach at one shared height. XY crossings have distinct IDs.
      if (Math.abs(level) < Math.abs(node.z)) node.z = level;
      node.ends.push(points[i], edge[i]);
    }
    profiles.set(link.id, {points, level});
  }

  const junctions = geometry.junctions.map(j => {
    const node = nodes.get(j.id);
    if (node) cover(convexHull([...node.ends, [j.x,j.y]]), node.level);
    const [x,y] = project(j.x,j.y,node?.z);
    return {...j, x, y};
  });
  const links = geometry.links.map(link => {
    const profile = profiles.get(link.id);
    if (!profile) return link;
    const {points, level} = profile;
    const start = nodes.get(link.start_junction)?.z ?? level;
    const end = nodes.get(link.end_junction)?.z ?? level;
    const distances = [0];
    for (let i=1; i<points.length; i++) {
      distances.push(distances.at(-1) + Math.hypot(points[i][0]-points[i-1][0], points[i][1]-points[i-1][1]));
    }
    const length = distances.at(-1), ramp = Math.min(length * .4, 5 * rise);
    const height = d => level + (start-level)*Math.max(0,1-d/ramp) + (end-level)*Math.max(0,1-(length-d)/ramp);
    // Split long straight spans at the ends of the approaches as well as at OSM bends.
    const elevated = [], heights = [];
    function add(x,y,d) {
      const z = height(d);
      elevated.push(project(x,y,z));
      heights.push(z);
    }
    add(points[0][0],points[0][1],0);
    for (let i=1; i<points.length; i++) {
      const [x,y] = points[i-1], [a,b] = points[i];
      for (const d of [ramp, length-ramp]) {
        if (level === start && level === end || d <= distances[i-1] || d >= distances[i]) continue;
        const t = (d-distances[i-1])/(distances[i]-distances[i-1]);
        add(x+(a-x)*t,y+(b-y)*t,d);
      }
      add(a,b,distances[i]);
    }
    profile.at = (x,y) => {
      if (level === start && level === end) return project(x,y,level);
      let best = Infinity, along = 0;
      for (let i=1; i<points.length; i++) {
        const [a,b] = points[i-1], dx=points[i][0]-a, dy=points[i][1]-b;
        const t = Math.min(1, Math.max(0, ((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy)));
        const delta = (x-a-t*dx)**2+(y-b-t*dy)**2;
        if (delta < best) {
          best = delta;
          along = distances[i-1]+t*(distances[i]-distances[i-1]);
        }
      }
      return project(x,y,height(along));
    };
    return {...link, points:elevated, heights};
  });
  const onRoad = (id,x,y) => profiles.get(id)?.at(x,y) ?? project(x,y);
  const onJunction = (id,x,y) => project(x,y,nodes.get(id)?.z);
  const byId = new Map(links.map(link => [link.id,link]));
  let previous, projected;
  function fleet(vehicles) {
    if (vehicles === previous) return projected;
    projected = vehicles.map(v => {
      const layer = (v.in_cross ? nodes.get(v.cross_id) : profiles.get(v.link_id))?.level ?? 0;
      const under = covers.some(c => c.level > layer && v.x >= c.left && v.x <= c.right &&
        v.y >= c.bottom && v.y <= c.top && test.isPointInPath(c.path,v.x,v.y));
      const [x,y] = v.in_cross ? onJunction(v.cross_id,v.x,v.y) : onRoad(v.link_id,v.x,v.y);
      const displayed = {...v,x,y,under,level:layer};
      if (!v.in_cross) displayed.sceneHeading = linkHeading(displayed,byId,ySign);
      return displayed;
    });
    previous = vehicles;
    return projected;
  }
  lastBridgeScene = {source:geometry, geometry:{...geometry,links,junctions}, ySign, rise, onRoad, onJunction, fleet};
  return lastBridgeScene;
}

function drawBridgeSides(roads, rise, lanePixels) {
  const thickness = Math.min(10, lanePixels*.3);
  const spacing = Math.max(55, lanePixels * 18);
  for (const {line,edge,link} of roads) {
    if (!(Number(link.layer)>0)) continue;
    let gap = spacing / 2;
    for (let i=1; lanePixels >= 3 && i<line.length; i++) {
      const len = Math.hypot(line[i][0]-line[i-1][0],line[i][1]-line[i-1][1]);
      for (; gap < len; gap += spacing) {
        const t = gap / len;
        const z = link.heights[i-1]*(1-t) + link.heights[i]*t;
        if (z < .5) continue;
        const [x,y] = [0,1].map(k => ((line[i-1][k]+edge[i-1][k])*(1-t)+(line[i][k]+edge[i][k])*t)/2);
        const column = [[x+.5*z*rise,y+z*rise],[x,y]];
        stroke(column, lanePixels*.46, '#253d52');
        stroke(column, lanePixels*.26, '#537189');
      }
      gap -= len;
    }
    for (const side of [line,edge]) {
      const lower = side.map(([x,y]) => [x+.5*thickness,y+thickness]);
      fillPolygon([...side, ...lower.reverse()], '#263d51');
    }
  }
}

// Keep the indicator visible even when a second elevated span covers the projected car.
function drawBridgeMarkers(vehicles, at, lanePixels, width, height) {
  const markers = [];
  ctx.save();
  ctx.setLineDash([]);
  for (const v of vehicles) {
    const center = at(v.x,v.y), [x,y] = center;
    if (x < -20 || y < -20 || x > width+20 || y > height+20) continue;
    const active = selection?.kind === 'vehicle' && selection.id === v.id;
    const size = vehicleDimensions(lanePixels, v.display_vehicle_type);
    const radius = Math.max(2, size.length / 2);
    if (size.length < 6) {
      circle(x,y,radius+.8,'#092d39');
      circle(x,y,radius,'#44f5d2');
    } else {
      ctx.save();
      ctx.translate(x,y);
      ctx.rotate(v.sceneHeading ?? vehiclePoses.get(v.id)?.heading ?? 0);
      ctx.beginPath();
      ctx.roundRect(-radius-1,-size.width/2-1,size.length+2,size.width+2,size.width*.35);
      ctx.fillStyle = coveredAt(center,v.level) ? '#28dabd' : '#44f5d244';
      ctx.fill();
      ctx.lineWidth = 3; ctx.strokeStyle = '#06212b'; ctx.stroke();
      ctx.lineWidth = 1.5; ctx.strokeStyle = '#44f5d2'; ctx.stroke();
      ctx.restore();
    }
    if (active) {
      ctx.beginPath();
      ctx.arc(x,y,radius+3,0,2*Math.PI);
      ctx.lineWidth = 1.6; ctx.strokeStyle = '#ffba51'; ctx.stroke();
    }
    markers.push({kind:'vehicle',id:v.id,center,radius:Math.max(4,radius+1)});
  }
  ctx.restore();
  return markers;
}
