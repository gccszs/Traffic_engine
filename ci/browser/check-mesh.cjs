// Run inside the sandbox page with page.evaluate(checkMesh, {geometry, frames}).
// Each frame is [simulationStep, vehicles]. Geometry is audited even without cars.
module.exports = function checkMesh({geometry, frames=[]}) {
  const layout=deckLayout(geometry), scene=bridgeScene(layout.geometry,-1);
  const mesh=spatialMesh(scene), faces=[], failures=[], contacts=[];
  const cross=(a,b,p)=>(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]);
  function triangle(id, joints, points, heights) {
    const [a,b,c]=points, [u,v,w]=heights, det=cross(a,b,c);
    if (Math.abs(det)<1e-7) return;
    const height=p=>u+((v-u)*cross(a,p,c)+(w-u)*cross(a,b,p))/det;
    faces.push({...planFace(points,0),id,joints,height});
  }
  for (const l of geometry.links) {
    const joints=[l.start_junction,l.end_junction].filter(id=>id!=null);
    const s=mesh.strips.get(l.id);
    for (let i=1;i<s.length;i++) {
      const [a,b,h]=s[i-1], [d,e,k]=s[i];
      triangle('R'+l.id,joints,[a,d,e],[h,k,k]);
      triangle('R'+l.id,joints,[a,e,b],[h,k,h]);
    }
    for (const [j,i] of [[l.start_junction,0],[l.end_junction,-1]]) {
      if (j!=null && Math.abs(scene.nodes.get(j).z-s.at(i)[2])>1e-6)
        failures.push({kind:'gate',link:l.id,junction:j});
    }
  }
  for (const [id,hull] of mesh.joints) {
    const z=scene.nodes.get(id).z;
    for (let i=2;i<hull.length;i++) triangle('J'+id,[id],[hull[0],hull[i-1],hull[i]],[z,z,z]);
  }
  // Height difference is affine over the clipped polygon. Its extrema
  // occur at vertices, including intersections between triangle edges.
  const active=new Set(), ranges=new Map();
  for (const a of faces.sort((a,b)=>a.left-b.left)) {
    for (const b of active) {
      if (b.right<=a.left) {active.delete(b);continue;}
      if (a.id===b.id || a.top<=b.bottom || b.top<=a.bottom) continue;
      const overlap=sharedArea(a,b);
      if (!overlap.length) continue;
      const [first,second]=a.id<b.id ? [a,b] : [b,a];
      const pair=first.id+'/'+second.id;
      if (!ranges.has(pair)) ranges.set(pair,{
        pair,joined:b.joints.some(j=>a.joints.includes(j)),min:Infinity,max:-Infinity
      });
      const range=ranges.get(pair);
      for (const p of overlap) {
        const dz=first.height(p)-second.height(p);
        range.min=Math.min(range.min,dz);
        range.max=Math.max(range.max,dz);
      }
    }
    active.add(a);
  }
  for (const r of ranges.values()) {
    if (r.min < -1e-4 && r.max > 1e-4) failures.push({kind:'inversion',...r});
    else if (r.min<.015 && r.max>-.015 && r.max-r.min>.015) {
      // Unconnected tapers can touch at one end without changing order.
      if (r.joined) failures.push({kind:'split_landing',...r});
      else contacts.push(r);
    }
  }
  let vehicles=0;
  const lane=geometry.lane_width??10, byId=new Map(layout.geometry.links.map(l=>[l.id,l]));
  for (const [step,raw] of frames) {
    const cars=layout.fleet(raw).map(v=>{
      vehicles++;
      const angle=linkHeading(v,byId,1)??0;
      const h=v.in_cross ? scene.nodes.get(v.cross_id).z : scene.roadHeight(v.link_id,v.x,v.y);
      const {length,width}=vehicleDimensions(lane,v.display_vehicle_type);
      return {v,dx:Math.cos(angle),dy:Math.sin(angle),length,breadth:width,z:h*lane*storeyRise,fit:1};
    });
    const placed=fitTrafficBodies(cars,lane,mesh).sort((a,b)=>a.v.x-b.v.x);
    for (const [i,a] of placed.entries()) {
      const {v}=a;
      if (!mesh.contains(v,v.x,v.y) || !Number.isFinite(a.z) || !(a.fit>0))
        failures.push({kind:'off_lane',step,id:v.id});
      for (let j=i+1;j<placed.length;j++) {
        const b=placed[j], x=b.v.x-v.x, y=b.v.y-v.y;
        if (x>2*lane) break;
        if (Math.abs(y)>2*lane || Math.abs(a.z-b.z)>.75*lane) continue;
        // Separating axis test on the displayed rectangles, after fitting.
        const radius=(c,u,w)=>.5*c.fit*(c.length*Math.abs(c.dx*u+c.dy*w)+c.breadth*Math.abs(c.dy*u-c.dx*w));
        const gap=(u,w)=>Math.abs(x*u+y*w)+1e-6>=radius(a,u,w)+radius(b,u,w);
        if (![a,b].some(c=>gap(c.dx,c.dy)||gap(-c.dy,c.dx)))
          failures.push({kind:'vehicle_overlap',step,ids:[v.id,b.v.id]});
      }
    }
  }
  return {faces:faces.length,vehicles,failures,contacts};
};
