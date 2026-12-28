const assert = require('node:assert/strict');
const { spawn, spawnSync } = require('node:child_process');
const { mkdir, mkdtemp, readFile, rm } = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { test } = require('node:test');
const { chromium } = require('playwright-core');
const checkMesh = require('./check-mesh.cjs');

const root = path.resolve(__dirname, '../..');
const evidence = path.join(root, 'build', 'verification', 'browser');

// Sample the real canvas on both sides of a deck edge, independent of the theme or car artwork.
async function checkLayerOcclusion(page) {
  const result = await page.evaluate(() => {
    const saved = {frame, viewport, mapFitScale, selection, vehiclePoses, layeredView};
    const lower = {id: 101, link_id: 1, speed: 0, x: 0, y: 0};
    const upper = {...lower, id: 102, link_id: 2};
    // Repeated readback on the live canvas can change Edge's rendering
    // backend and dither an unchanged gradient differently between frames.
    const sample = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
    sample.globalCompositeOperation = 'copy';
    const pixel = x => {
      const [px, py] = mapToScreen(x, 0);
      const ratio = window.devicePixelRatio;
      sample.drawImage(map, Math.floor(px * ratio), Math.floor(py * ratio), 1, 1, 0, 0, 1, 1);
      return sample.getImageData(0, 0, 1, 1).data.join(',');
    };
    const pick = x => vehicleAt(mapToScreen(x, 0))?.id ?? null;
    try {
      switchView(false);
      const ground = {id: 1, lanes: 1, points: [[-50, 5], [50, 5]]};
      const bridge = {id: 2, layer: '2', lanes: 1, points: [[-5, -50], [-5, 50]]};
      const render = (vehicles, links = [bridge, ground], junctions = []) => {
        frame = {state: {vehicles}, signals: [], geometry: {directed_import: true, lane_width: 10, links, junctions}};
        viewport = {zoom: 1, x: 0, y: 0};
        vehiclePoses = new Map();
        updateVehiclePoses(frame);
        drawMap();
      };
      selection = {kind: 'vehicle', id: lower.id};
      render([]);
      const deck = pixel(0), inside = pixel(-4), outside = pixel(-6);
      render([lower]);
      const hidden = pixel(0) === deck && pick(0) === null && surfaceAt(mapToScreen(0, 0)).id === bridge.id;
      viewport.zoom = .2 / mapFitScale;
      drawMap();
      const noHiddenHit = pick(-10) === null; // Two CSS pixels from the center, just outside the deck.
      render([{...lower, x: -5}]);
      const partial = pixel(-4) === inside && pixel(-6) !== outside && pick(-4) === null && pick(-6) === lower.id;
      render([upper, lower]);
      const visible = pixel(0) !== deck && pick(0) === upper.id;
      // A layered view lifts the deck and its traffic together, preserving the ground vehicle.
      const snapshot = JSON.stringify(frame);
      switchView(true);
      drawMap();
      const [x,y] = mapToScreen(0,0);
      const elevated = objectToScreen({kind:'vehicle',id:upper.id}, 0, 0);
      const layered = bridgeMarkers.length === 1 && bridgeMarkers[0].id === lower.id &&
        bridgeMarkers[0].center[0] === x && bridgeMarkers[0].center[1] === y &&
        elevated[1] < y && vehicleAt(elevated)?.id === upper.id &&
        surfaceAt(elevated)?.id === bridge.id && JSON.stringify(frame) === snapshot;
      render([{...lower, x: 20}]);
      const cleared = bridgeMarkers.length === 0 && document.querySelector('#bridge-locate').disabled;
      // A long elevated span crosses a wide road. The lifted deck covers a
      // different lane from the plan view. Neither a sprite nor its selection
      // outline may bleed through it, even when only the nose is covered.
      const crossing = [{...bridge, points:[[-5,-250],[-5,250]]},
        {...ground, lanes:8, points:[[-250,45],[250,45]]}];
      const underLift = {...lower, x:-15};
      render([], crossing);
      viewport.zoom = 3/mapFitScale;
      drawMap();
      const solid = pixel(-15), inner = pixel(-19), outer = pixel(-21), fascia = pixel(-9.5);
      const scene = bridgeScene(frame.geometry,-1);
      const localLift = scene.onRoad(2,0,0)[1] > 0 && scene.onRoad(2,0,240)[1] === 240;
      const redraw = vehicles => {
        frame.state = {vehicles};
        updateVehiclePoses(frame);
        drawMap();
      };
      redraw([underLift]);
      const opaque = pixel(-15) === solid && pick(-15) === null &&
        surfaceAt(mapToScreen(-15,0))?.id === bridge.id && bridgeMarkers[0]?.id === lower.id;
      redraw([{...lower,x:-20}]);
      const edge = pixel(-19) === inner && pixel(-21) !== outer && pick(-19) === null && pick(-21) === lower.id;
      redraw([{...lower,x:-9.5}]);
      const side = pixel(-9.5) === fascia && pick(-9.5) === null;
      redraw([{...upper,y:-30},underLift]);
      const stacked = pixel(-15) !== solid && pick(-15) === upper.id && bridgeMarkers[0]?.id === lower.id;
      const parallel = {...bridge, points:[[-100,3],[100,3]]};
      render([lower], [ground,parallel]);
      const parallelLift = bridgeScene(frame.geometry,-1).onRoad(2,0,0)[1] > 0;
      render([lower], [ground,{...bridge,points:[[70,-50],[70,50]]}]);
      const isolated = !bridgeScene(frame.geometry,-1).geometry.links[1].heights;
      // Cars on the outer lane of a rising curve must share its original
      // cross-sections, even when the projection changes the road direction.
      const ramp = {...bridge,lanes:3,points:[[-15,-240],[-15,20],[75,185]]};
      const traffic = [-130,-95,-60,-30,0].map((y,i) => ({...upper,id:201+i,x:13,y,lane_id:2}));
      render(traffic,[ramp,ground]);
      const lifted = bridgeScene(frame.geometry,-1);
      const deckRoad = lifted.geometry.links[0];
      const lane = new Path2D();
      for (const [i,[x,y]] of deckRoad.points.entries()) {
        const [a,b] = deckRoad.deckEdge[i];
        lane.lineTo(x+(a-x)*2/3,y+(b-y)*2/3);
      }
      for (const p of deckRoad.deckEdge.slice().reverse()) lane.lineTo(...p);
      lane.closePath();
      const test = document.createElement('canvas').getContext('2d');
      const onLane = lifted.fleet(traffic).every(v => test.isPointInPath(lane,v.x,v.y));
      switchView(false);
      render([lower], [ground, {...bridge, layer: '-1'}]);
      const tunnel = pick(0) === lower.id && pixel(0) !== deck;
      const split = [ground, {...bridge, points: [[-5,-50], [-5,-6]], end_junction: 7},
        {...bridge, id: 3, points: [[-5,6], [-5,50]], start_junction: 7}];
      const junctions = [{id: 7, x: 0, y: 0}];
      render([lower], split, junctions);
      const junction = pixel(0) === deck && pick(0) === null;
      render([{...upper, in_cross: true, link_id: -1, cross_id: 7}, lower], split, junctions);
      const onDeck = pixel(0) !== deck && pick(0) === upper.id;
      return {hidden, noHiddenHit, partial, visible, layered, cleared, localLift, opaque, edge, side,
        stacked, parallelLift, isolated, onLane, tunnel, junction, onDeck};
    } finally {
      switchView(saved.layeredView);
      ({frame, viewport, mapFitScale, selection, vehiclePoses} = saved);
      drawMap();
    }
  });
  assert.deepEqual(result, {hidden:true, noHiddenHit:true, partial:true, visible:true, layered:true, cleared:true,
    localLift:true, opaque:true, edge:true, side:true, stacked:true, parallelLift:true, isolated:true, onLane:true,
    tunnel:true, junction:true, onDeck:true});
}

async function checkMapSignals(page) {
  const result=await page.evaluate(()=>{
    const saved={frame,viewport,mapFitScale,selection,layeredView,spatialView};
    const a={link_id:1,lane_id:0,x:4.5,y:-5};
    const phase={id:0,approaches:[a],color:'R'};
    const signal={cross_id:2,stage:'fixed',cycle_seconds:12,enabled:false,phases:[phase]};
    const links=[{id:1,lanes:1,points:[[-45,0],[5,0]],end_junction:2},
      {id:2,lanes:1,points:[[15,0],[65,0]],start_junction:2}];
    try {
      const samples=[], multiLane=[];
      selection=undefined;
      for (const view of [0,1,2]) {
        switchView(view>0,view===2);
        orbit.reset();
        frame={geometry:{links,junctions:[{id:2,x:10,y:0}],directed_import:true,lane_width:10},
          state:{vehicles:[]},signals:[]};
        viewport={x:0,y:0,zoom:1};
        drawMap();
        viewport.zoom=3/mapFitScale;
        const sample=()=>{
          drawMap();
          const [x,y]=mapToScreen(5,-5), dpr=ctx.getTransform().a;
          const data=ctx.getImageData((x-9)*dpr,(y-9)*dpr,18*dpr,18*dpr).data;
          const found=new Set();
          for (let i=0;i<data.length;i+=4) {
            const [r,g,b]=[data[i],data[i+1],data[i+2]];
            if (r>220 && g<145 && b<145) found.add('R');
            if (r>220 && g>165 && b<120) found.add('Y');
            if (r<125 && g>210 && b<180) found.add('G');
          }
          return [...found].join('');
        };
        const values=[sample()];
        frame.signals=[signal];
        for (phase.color of ['R','G','Y','R']) values.push(sample());
        frame.signals=[{...signal,stage:'legacy',native_cycle:42}];
        values.push(sample());
        frame.signals=[{...signal,stage:'legacy',cycle_seconds:undefined}];
        values.push(sample());
        frame.signals=[{...signal,enabled:true,stage:'green',cycle_seconds:undefined}];
        values.push(sample());
        samples.push(values);

        // One housing at the midpoint of the three lanes. A colored stop bar
        // would also light up the outer lanes and fail the side samples.
        frame.geometry={...frame.geometry,links:[{...links[0],lanes:3},links[1]]};
        frame.signals=[{...signal,phases:[{...phase,color:'R',
          approaches:[2,0,1].map(lane_id=>({...a,lane_id}))}]}];
        drawMap();
        viewport.zoom=4/mapFitScale;
        drawMap();
        const redAt=(offset)=>{
          const [x,y]=mapToScreen(5,offset), k=ctx.getTransform().a;
          const data=ctx.getImageData((x-13)*k,(y-6)*k,26*k,12*k).data;
          for (let i=0;i<data.length;i+=4) {
            if (data[i]>220 && data[i+1]<145 && data[i+2]<145) return true;
          }
          return false;
        };
        multiLane.push([-4,-15,-26].map(redAt));
      }
      const twin={...a,lane_id:1};
      const grouped=mapSignals([{...signal,phases:[{...phase,approaches:[a,twin,a]}]}]);
      const split=mapSignals([{...signal,phases:[phase,{...phase,id:1,approaches:[twin]}]}]);
      frame.signals=[signal];
      return {samples,multiLane,heads:grouped.map(a=>a.head),centers:split.map(a=>a.centerLane),light:approachLight(1,0),opposite:approachLight(2,0)};
    } finally {
      ({frame,viewport,mapFitScale,selection}=saved);
      switchView(saved.layeredView,saved.spatialView);
      drawMap();
    }
  });
  for (const row of result.samples) assert.deepEqual(row,['','R','G','Y','R','R','','R']);
  for (const row of result.multiLane) assert.deepEqual(row,[false,true,false]);
  assert.deepEqual(result.heads,[false,true]);
  assert.deepEqual(result.centers,[.5,1.5]);
  assert.equal(result.opposite,null);
  assert.equal(result.light.text,'红灯 · 路口 2 · 仿真周期 12 秒');
}

async function checkRoadPaint(page) {
  const result=await page.evaluate(()=>{
    const base={lane_width:3.5,directed_import:true,junctions:[],links:[
      {id:1,lanes:2,points:[[-30,0],[0,0],[30,0]],segment_id:1,osm:{lane_markings:'yes'}},
      {id:2,lanes:2,points:[[30,0],[0,0],[-30,0]],segment_id:1,osm:{lane_markings:'no'}},
      {id:3,lanes:1,points:[[0,-25],[0,25]],layer:1}
    ]};
    const anchor={node:117,point:[-6.25,0],axis:[0,12],links:[1,2]};
    const inspect=(crossings,view)=>{
      const g={...base,crossings}, s=bridgeScene(g,-1);
      const visible=view==='2.5d'?s.geometry:g;
      const mesh=view==='3d'?spatialMesh(s):planMesh(visible);
      const stripes=streetPaint(visible,mesh);
      const zebra=id=>stripes.get(id).filter(m=>m.ink==='zebra');
      const bars=[...zebra(1),...zebra(2)];
      return {count:bars.length,upper:zebra(3).length,
        anchored:bars.every(m=>m.node===117 && m.points.every(([x])=>Math.abs(x+6.25)<=3.5*.46+1e-6)),
        both:zebra(1).length>0 && zebra(2).length>0,
        dividers:stripes.get(1).some(m=>m.ink==='white') && !stripes.get(2).some(m=>m.ink==='white')};
    };
    return ['2d','2.5d','3d'].map(view=>[inspect([],view),inspect([anchor],view),inspect([anchor,anchor],view)]);
  });
  for (const [empty,actual,duplicate] of result) {
    assert.equal(empty.count,0);
    assert.ok(actual.count>0 && actual.upper===0 && actual.anchored && actual.both && actual.dividers);
    assert.deepEqual(duplicate,actual);
  }
  const directions=await page.evaluate(()=>{
    const moves=[{turn:'through',lanes:[0,1,2,3],rule:'keep_right'},{turn:'right',lanes:[3],rule:'keep_right'}];
    const approach={id:1,lanes:4,points:[[-60,0],[0,0]],end_junction:1,movements:moves};
    function inspect(turns, view) {
      const link={...approach,osm:{turns}};
      const g={lane_width:3.5,directed_import:true,junctions:[{id:1,x:5,y:0}],links:[link,
        {id:2,lanes:1,points:[[10,0],[40,0]],start_junction:1}]};
      const scene=bridgeScene(g,-1), visible=view==='2.5d'?scene.geometry:g;
      const mesh=view==='3d'?spatialMesh(scene):planMesh(visible);
      const marks=streetPaint(visible,mesh).get(1);
      const tips=marks.filter(m=>m.ink==='arrow' && m.points.length===3).map(m=>{
        const [,y]=m.points[2], f=-y/3.5, lane=Math.floor(f);
        return [lane,f-lane<.25?'left':f-lane>.75?'right':'through'];
      });
      return {tips,other:marks.filter(m=>m.ink!=='arrow').length};
    }
    return ['2d','2.5d','3d'].map(view=>[
      inspect([],view),inspect([['through'],['right']],view),
      inspect([['left'],['through'],['none'],['through','right']],view),
      [0,3].map(lane=>laneRuleText({...approach,osm:{turns:[]}},lane))
    ]);
  });
  for (const [empty,mismatch,marked,labels] of directions) {
    assert.deepEqual(empty,{tips:[],other:0});
    assert.deepEqual(mismatch,empty);
    assert.deepEqual(marked,{tips:[[0,'left'],[1,'through'],[3,'through'],[3,'right']],other:0});
    assert.deepEqual(labels,['OSM 未标 · 仿真规则 直行','OSM 未标 · 仿真规则 直行＋右转']);
  }
}

async function checkViaductRendering(page) {
  const result=await page.evaluate(()=>{
    const deck=(id,points,start,end,layer=2,lanes=4)=>({
      id,points,lanes,segment_id:id,osm:{bridge:true,way:layer===2?300:id},layer,
      start_junction:start,end_junction:end,movements:[]
    });
    const approach=deck(1,[[-320,0],[-20,0]],null,7);
    const span=deck(2,[[20,0],[64,0]],7,8);
    const beyond=deck(3,[[104,0],[420,0]],8,null);
    const ramp=deck(4,[[-285,-56],[-80,-30],[-20,-21]],9,7,1,1);
    const exit=deck(5,[[104,-21],[171,-32],[360,-56]],8,10,1,1);
    const ground={id:6,lanes:1,points:[[-340,-56],[-300,-56]],end_junction:9};
    const outlet={id:7,lanes:1,points:[[375,-56],[450,-56]],start_junction:10};
    const below={id:8,lanes:2,points:[[-180,-180],[-180,180]]};
    approach.movements=[{target:2,lanes:[0,1,2,3],turn:'through'}];
    ramp.movements=[{target:2,lanes:[0],turn:'through'}];
    const geometry={directed_import:true,lane_width:10,links:[approach,span,beyond,ramp,exit,ground,outlet,below],
      junctions:[{id:7,x:0,y:0},{id:8,x:84,y:0},{id:9,x:-293,y:-56},{id:10,x:370,y:-56}]};
    const snapshot=JSON.stringify(geometry);
    const layout=deckLayout(geometry), scene=bridgeScene(layout.geometry,-1), mesh=spatialMesh(scene);
    const feet=mesh.piers.flatMap(p=>p.legs.map(w=>p.point(w,0)));
    const level=id=>scene.sections(id).map(s=>s[2]);
    const vehicles=layout.fleet([{link_id:2,x:43,y:-5},{in_cross:true,cross_id:7,cross_lane_id:0,x:0,y:-5}]);
    const grouped={...geometry,links:[approach,{...approach,id:100,points:approach.points.slice().reverse()}]};
    const blocked={...geometry,links:[...geometry.links,{id:9,lanes:12,points:[[-450,40],[500,40]]}]};
    const palette=[-1,0,1,2,3].map(z=>pavementColor(null,'#344453',z));
    return {
      levelDeck:[1,2,3].every(id=>level(id).every(h=>h===2)),
      ramps:[4,5].every(id=>{
        const profile=level(id);
        if (id===5) profile.reverse();
        return profile[0]===0 && profile.at(-1)===2 && profile.every((z,i)=>!i || z>=profile[i-1]);
      }),
      centered:vehicles.every(v=>v.y===15 && mesh.contains({...v,lane_id:0},v.x,v.y)),
      drag:layout.translate(2,43,15,true)[1]===-5,
      paired:deckLayout(grouped).geometry===grouped,
      supports:mesh.piers.some(p=>p.legs.length===2) && mesh.piers.some(p=>p.legs.length===1),
      clear:feet.every(([x])=>x<-180 || x>-160) &&
        !spatialMesh(bridgeScene(deckLayout(blocked).geometry,-1)).piers.length,
      onlySpatial:!planMesh(scene.geometry).piers.length && !planMesh(scene.plan).piers.length,
      colors:new Set(palette).size===5 && palette[3]===pavementColor(ramp,'#344453',2),
      unchanged:snapshot===JSON.stringify(geometry)
    };
  });
  for (const [key,value] of Object.entries(result)) assert.equal(value,true,key);
}

async function checkDividedBridges(page) {
  const checks=await page.evaluate(()=>{
    const deck=(id,points,lanes=3,layer=1)=>({
      id,segment_id:id,points,lanes,layer,osm:{bridge:true,way:id},movements:[]
    });
    // Opposite directions with separate OSM nodes, different sampling and
    // a layer change. The two 10.5 m carriageways have only 6 m between axes.
    const a=deck(1,[[0,0],[40,0],[90,0]]), b=deck(2,[[90,6],[0,6]]);
    const c=deck(3,[[110,0],[152,2],[210,7]],3,2);
    const d=deck(4,[[210,13],[162,9],[110,6]],2,2);
    a.end_junction=c.start_junction=7;
    d.end_junction=b.start_junction=8;
    a.movements.push({target:3,lanes:[0,1,2],turn:'through'});
    const geometry={directed_import:true,lane_width:3.5,links:[a,b,c,d],
      junctions:[{id:7,x:100,y:0},{id:8,x:100,y:6}]};
    const original=JSON.stringify(geometry);
    const layout=deckLayout(geometry), scene=bridgeScene(layout.geometry,-1);
    const native=[{link_id:1,lane_id:0,x:40,y:-1.75},{link_id:2,lane_id:0,x:40,y:7.75},
      {in_cross:true,cross_id:7,cross_lane_id:0,x:100,y:-1.75}];
    const cars=layout.fleet(native);
    function clear(mesh,vehicles) {
      const faces=id=>mesh.strips.get(id).slice(1).map(([p,q],i)=>{
        const [u,v]=mesh.strips.get(id)[i];
        return planFace([u,p,q,v],0);
      });
      const side=(a,b,j)=>[...faces(a),...faces(b),planFace(mesh.joints.get(j),0)];
      const other=side(2,4,8);
      return side(1,3,7).every(f=>other.every(g=>!sharedArea(f,g).length)) &&
        vehicles.every(v=>mesh.contains(v,v.x,v.y));
    }
    function unchanged(neighbor) {
      const test=deckLayout({...geometry,links:[a,neighbor]}).geometry.links[0];
      return test.points[0][1]===5.25 && test.deckEdge[0][1]===-5.25;
    }
    // Only one half passes over another street as the divided bridge
    // comes down. Independent landing heights would overlap in 2.5D.
    const landing=bridgeScene(deckLayout({...geometry,links:[
      {...deck(10,[[0,0],[120,0]],2),end_junction:20},
      {...deck(11,[[120,8],[0,8]],2),start_junction:21},
      {id:12,lanes:1,points:[[130,0],[200,0]],start_junction:20},
      {id:13,lanes:1,points:[[200,8],[130,8]],end_junction:21},
      {id:14,lanes:1,points:[[114,-20],[114,1]]}
    ],junctions:[{id:20,x:125,y:0},{id:21,x:125,y:8}]}).geometry,-1);
    return {
      plan:clear(planMesh(scene.plan),cars),
      oblique:clear(planMesh(scene.geometry),scene.fleet(cars)),
      spatial:clear(spatialMesh(scene),cars),
      landings:landing.nodes.get(20).z>0 && landing.nodes.get(20).z===landing.nodes.get(21).z,
      widths:layout.geometry.links.every(link=>link.points.every(([x,y],i)=>{
        const [u,v]=link.deckEdge[i];
        return Math.abs(Math.hypot(u-x,v-y)-link.lanes*3.5)<.01;
      })),
      picking:cars.slice(0,2).every((v,i)=>Math.abs(layout.translate(v.link_id,v.x,v.y,true)[1]-native[i].y)<1e-6),
      independent:unchanged({...b,layer:2}) && unchanged({...b,points:b.points.slice().reverse()}) &&
        unchanged(deck(7,[[200,6],[90,6]])) &&
        unchanged(deck(5,[[90,15],[0,15]])) && unchanged(deck(6,[[40,45],[40,-45]])),
      immutable:original===JSON.stringify(geometry)
    };
  });
  for (const [key,ok] of Object.entries(checks)) assert.ok(ok,'divided bridge '+key);
}

// A ramp may start above another road before the OSM bridge tag begins.
// Verify the actual mesh, including the walls and the space between cars.
async function checkSpatialJoints(page) {
  const result=await page.evaluate(()=>{
    const network=(links,junctions)=>({links,junctions,lane_width:10,directed_import:true});
    const approach={id:1,lanes:1,points:[[-150,0],[-25,0]],end_junction:1};
    const deck={id:2,lanes:3,points:[[0,0],[170,0]],start_junction:1,layer:1};
    const lower={id:3,lanes:1,points:[[-80,-19],[140,-19]]};
    const joint={id:1,x:-12,y:0};
    const checks=[];
    for (const layer of [1,-1]) {
      const g=network([approach,{...deck,layer},lower],[joint]);
      const snapshot=JSON.stringify(g);
      const scene=bridgeScene(g,-1), mesh=spatialMesh(scene);
      const entry=mesh.strips.get(1), span=mesh.strips.get(2);
      checks.push(entry[0][2]===0 && entry.at(-1)[2]===layer &&
        span[0][2]===layer && scene.nodes.get(1).z===layer);
      checks.push(scene.roadHeight(2,1,-24)===layer && scene.roadHeight(3,1,-24)===0);
      const rim=mesh.outlines.filter(e=>e.kind==='junction');
      checks.push(rim.length===2 && rim.every(({a,b})=>a[0]!==b[0] && a[2]===layer && b[2]===layer));
      checks.push(JSON.stringify(g)===snapshot);
    }
    const fork=bridgeScene(network([approach,
      {id:2,lanes:1,points:[[0,0],[80,30]],start_junction:1,layer:1},
      {id:3,lanes:1,points:[[0,1],[80,-29]],start_junction:1,layer:1},
      {...lower,id:4,points:[[10,-100],[10,100]]}],[joint]),-1);
    const mesh=spatialMesh(fork);
    // Each branch has two exposed edges. The inner ones start at their
    // intersection, not at the mouth of the incoming carriageway.
    const forkEdges=mesh.outlines.filter(e=>e.kind==='link' && (e.id===2 || e.id===3));
    const inner=forkEdges.flatMap(e=>[e.a,e.b]).filter(([x])=>x>5 && x<24);
    checks.push(inner.some(a=>inner.some(b=>a!==b && Math.hypot(a[0]-b[0],a[1]-b[1])<1e-4)));
    const bend=[[0,0],[10,0],[14,6],[0,6]];
    checks.push(Math.abs(sectionHeight(bend,0,1,7,3)-.5)<1e-9 &&
      Math.abs(sectionHeight(bend,0,1,12,3)-1)<1e-9);
    const car=(x,z)=>({v:{x,y:0},z,dx:1,dy:0,length:12,breadth:4,fit:1});
    const pair=fitTrafficBodies([car(0,0),car(8,0),car(0,22)],10);
    checks.push((pair[0].fit+pair[1].fit)*6<8 && pair[2].fit===1);
    // Two approaches can converge to the same coordinates. They must
    // remain separately visible without modifying the original records.
    const parallel=spatialMesh(bridgeScene(network([1,2].map(id=>({
      id,lanes:1,points:[[-100,5],[100,5]]
    })),[]),-1));
    const records=[1,2].map(link_id=>Object.freeze({x:0,y:0,link_id,lane_id:0}));
    checks.push(parallel.depthSlots.get(1)!==parallel.depthSlots.get(2));
    const close=fitTrafficBodies(records.map(v=>({...car(0,0),v})),10,parallel);
    checks.push(close.every((c,i)=>c.source===records[i] && c.fit>.5 &&
      Math.abs(c.v.y)<=2 && parallel.contains(c.v,c.v.x,c.v.y)));
    checks.push(Math.abs(close[0].v.y-close[1].v.y)>2*(close[0].fit+close[1].fit));
    // A very short last segment may reverse the inner edge of a wide
    // approach. The middle of the gate must still be free of sidewalls.
    const elbow=spatialMesh(bridgeScene({
      ...network([{id:1,lanes:3,points:[[0,0],[4,7],[5,8]],end_junction:1},
        {id:2,lanes:3,points:[[20,23],[50,53]],start_junction:1}],
        [{id:1,x:13,y:16}]),lane_width:3.5
    },-1));
    const [a,b]=elbow.strips.get(1).at(-1);
    const mid=a.map((n,i)=>(n+b[i])/2);
    checks.push(elbow.rails.junction.get(1).every(e=>segmentDistance(...mid,e.a,e.b)>.1));
    const cut=bridgeScene(network([
      {...deck,end_junction:null,completed:[{side:1,at_crop:true}]},
      {...lower,points:[[-10,-19],[20,-19]]}
    ],[joint]),-1);
    checks.push(spatialMesh(cut).strips.get(2).at(-1)[2]===1);
    const gateCar=car(0,0);
    Object.assign(gateCar.v,{in_cross:true,cross_id:5});
    const rail={a:[4,-10],b:[4,10]};
    fitTrafficBodies([gateCar],10,{rails:{junction:new Map([[5,[rail]]])}});
    checks.push(gateCar.fit>0 && gateCar.fit*6<4);
    return checks;
  });
  assert.deepEqual(result,Array(17).fill(true));
}

// A narrow off-ramp shares a deck mouth, turns alongside its outside
// lane and then descends to a different street. Exercise the reverse merge too.
async function checkRampMesh(page) {
  for (const reverse of [false,true]) {
    const road=(id,points,start,end,lanes,layer)=>({
      id,segment_id:id,points:reverse?points.map(([x,y])=>[x,-y]).reverse():points,
      lanes,layer,osm:{bridge:!!layer,way:id},movements:[],
      start_junction:reverse?end:start,end_junction:reverse?start:end
    });
    const geometry={lane_width:4,directed_import:true,links:[
      road(1,[[-80,0],[-4,0]],null,10,3,1),
      road(2,[[4,0],[200,0]],10,null,3,1),
      road(3,[[4,-2],[65,-3],[126,-4]],10,11,1,1),
      road(4,[[132,-4],[190,-5]],11,null,1,0)
    ],junctions:[{id:10,x:0,y:0},{id:11,x:129,y:reverse?4:-4}]};
    const result=await page.evaluate(checkMesh,{geometry});
    assert.ok(result.faces>0);
    assert.deepEqual(result.failures,[]);
    assert.deepEqual(result.contacts,[]);
    const heights=await page.evaluate(g=>bridgeScene(deckLayout(g).geometry,-1).sections(3).map(s=>s[2]),geometry);
    assert.equal(heights.at(reverse?-1:0),1);
    assert.equal(heights.at(reverse?0:-1),0);
    assert.ok(heights.some(z=>z>0 && z<1));
    const bad=await page.evaluate(checkMesh,{geometry,frames:[[1,[{
      id:17,link_id:2,lane_id:0,x:50,y:500
    }]]]});
    assert.equal(bad.failures[0].kind,'off_lane');
    // An independent parallel street grazes a ramp before it reaches
    // the ground. Also verify that the detector catches the unshifted case.
    const taper={...geometry,links:[
      road(1,[[-90,0],[-3,0]],null,10,2,1),
      road(2,[[3,0],[100,0]],10,null,2,0),
      road(3,[[-75,-7],[130,-7]],null,null,1,0)
    ],junctions:[{id:10,x:0,y:0}]};
    const raw=await page.evaluate(checkMesh,{geometry:{...taper,
      links:taper.links.map(l=>({...l,segment_id:1}))}});
    assert.ok(raw.contacts.length);
    const adjusted=await page.evaluate(checkMesh,{geometry:taper});
    assert.deepEqual(adjusted.failures,[]);
    assert.deepEqual(adjusted.contacts,[]);
  }
}

// The camera must change the visible surface, but never the simulated coordinates.
async function checkSpatialView(page) {
  await checkMapSignals(page);
  await checkRoadPaint(page);
  await checkSpatialJoints(page);
  await checkViaductRendering(page);
  await checkDividedBridges(page);
  await checkRampMesh(page);
  const checkControls = async (view, expected) => {
    await page.locator('#view-' + view).click();
    await page.waitForFunction(({view, expected}) => {
      if (document.getElementById('view-' + view).getAttribute('aria-pressed') !== 'true') return false;
      return ['bridge-locate','orbit-mode','pan-mode'].every((id, i) => {
        const button = document.getElementById(id);
        const box = button.getBoundingClientRect();
        if (!expected[i]) return !box.width && !box.height;
        return box.width > 0 && box.height > 0 &&
          button.contains(document.elementFromPoint(box.x + box.width/2, box.y + box.height/2));
      });
    }, {view, expected});
  };
  await checkControls('3d', [true,true,true]);
  const result=await page.evaluate(()=>{
    const saved={frame,viewport,mapFitScale,selection,vehiclePoses};
    const lower={id:701,link_id:1,x:0,y:0,speed:0,display_vehicle_type:'car'};
    const upper={...lower,id:702,link_id:2,y:-22};
    const links=[{id:1,lanes:10,points:[[-180,50],[180,50]]},
      {id:2,lanes:1,layer:1,points:[[-5,-180],[-5,180]]}];
    try {
      if (!spatialView) return {unavailable:true};
      selection=undefined;
      orbit.yaw=0;
      orbit.pitch=45;
      viewport={x:0,y:0,zoom:1};
      frame={geometry:{links,junctions:[],directed_import:true,lane_width:10},state:{vehicles:[]},signals:[]};
      drawMap();
      viewport.zoom=2/mapFitScale;
      drawMap();
      const [x,y]=mapToScreen(0,0);
      const pixel=()=>ctx.getImageData(x*devicePixelRatio,y*devicePixelRatio,1,1).data.join(',');
      const base=pixel();
      const set=vehicles=>{
        frame.state={vehicles};
        updateVehiclePoses(frame);
        drawMap();
      };
      set([lower]);
      const hidden=base===pixel() && orbit.pick(x,y)?.id===2 && bridgeVehicles[0]?.id===701;
      set([upper,lower]);
      const above=pixel()!==base && orbit.pick(x,y-1)?.id===702;
      const snapshot=JSON.stringify(frame);
      orbit.yaw=90;
      drawMap();
      const revealed=orbit.pick(x,y-1)?.id===701 && bridgeMarkers.some(m=>m.id===701);
      const point=mapProjection(...mapToScreen(21,39));
      const inverse=Math.hypot(point[0]-21,point[1]-39)<1e-6;
      return {hidden,above,revealed,inverse,unchanged:snapshot===JSON.stringify(frame)};
    } finally {
      ({frame,viewport,mapFitScale,selection,vehiclePoses}=saved);
      orbit.reset();
      drawMap();
    }
  });
  assert.deepEqual(result,{hidden:true,above:true,revealed:true,inverse:true,unchanged:true});
  const box=await page.locator('#map').boundingBox();
  const drag=async()=>{
    await page.mouse.move(box.x+box.width*.45,box.y+box.height*.55);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.45+60,box.y+box.height*.55-30,{steps:3});
    await page.mouse.up();
  };
  await drag();
  const angles=await page.evaluate(()=>[orbit.yaw,orbit.pitch]);
  assert.ok(angles[0]!==-24 && angles[1]!==36);
  await page.locator('#pan-mode').click();
  await drag();
  assert.deepEqual(await page.evaluate(()=>[orbit.yaw,orbit.pitch]),angles);
  assert.ok(await page.evaluate(()=>Math.abs(viewport.x)>1));
  await page.locator('#fit-map').click();
  assert.deepEqual(await page.evaluate(()=>[orbit.yaw,orbit.pitch,orbit.pan,viewport.zoom]),[-24,36,false,1]);
  await checkControls('25d', [true,false,false]);
  assert.ok(await page.evaluate(()=>layeredView && !spatialView));
  await checkControls('2d', [false,false,false]);
  assert.ok(await page.evaluate(()=>!layeredView && !spatialView));
}

async function checkResponsiveMap(page) {
  const click = selector => page.locator(selector).click();
  const fitted = () => page.waitForFunction(() => {
    if (!mapToScreen) return false;
    const {width, height, bottom} = map.getBoundingClientRect();
    const {minX, minY, maxX, maxY} = roadBounds(frame.geometry);
    const corners = [mapToScreen(minX, minY), mapToScreen(maxX, maxY)];
    return height >= 200 && bottom <= map.closest('.map-panel').getBoundingClientRect().bottom &&
      corners.every(([x, y]) => x >= 0 && x <= width && y >= 0 && y <= height);
  });
  await click('#detail-drawer-toggle');
  await click('#entry-open');
  const [origin, exits] = await page.evaluate(() =>
    Object.entries(frame.geometry.boundary_routes).find(([, ids]) => Array.isArray(ids) && ids.length > 1));
  await page.selectOption('#origin', origin);
  assert.ok((await page.locator('#origin option:checked').innerText()).includes(exits.length + ' 个出口'));
  await click('#origin-exits summary');
  assert.equal(await page.locator('#origin-exits p').innerText(), exits.map(id => 'R' + id).join('、'));
  await click('#entry-close');
  await click('#map-drawer-toggle');
  for (const [width, height] of [[1024, 625], [700, 640], [390, 720]]) {
    await page.setViewportSize({width, height});
    await fitted();
    assert.ok(await page.locator('#detail-drawer .drawer-content').evaluate(el => el.scrollWidth <= el.clientWidth));
    assert.ok(await page.locator('#demand-form').evaluate(el => el.scrollWidth <= el.clientWidth));
  }
  await page.setViewportSize({width: 1100, height: 850});
  await click('#map-drawer-toggle');
  await click('#detail-drawer-toggle');
  await click('#fit-map');
  const normalScale = await page.evaluate(() => mapFitScale);
  await click('#full-map');
  await page.waitForFunction(scale => mapFitScale > scale, normalScale);
  await fitted();
  const controls = await page.locator('#live-controls').boundingBox();
  const fullMap = await page.locator('#map').boundingBox();
  assert.ok(fullMap.y + fullMap.height <= controls.y);
  await click('#full-map');
  await page.waitForFunction(() => !document.body.classList.contains('map-fullscreen'));
  await fitted();

  const center = () => page.evaluate(() => {
    const {width, height} = map.getBoundingClientRect();
    return mapProjection(width / 2, height / 2);
  });
  await page.locator('#map').hover({position: {x: 40, y: 50}});
  await page.mouse.wheel(0, -300);
  await page.waitForFunction(() => viewport.zoom > 1);
  const before = await center();
  const camera = await page.evaluate(() => ({zoom: viewport.zoom, scale: mapFitScale}));
  await page.setViewportSize({width: 800, height: 620});
  await page.waitForFunction(scale => mapFitScale < scale, camera.scale);
  assert.equal(await page.evaluate(() => viewport.zoom), camera.zoom);
  assert.ok((await center()).every((n, i) => Math.abs(n - before[i]) < 1e-6));
  await click('#fit-map');
  await fitted();
  await page.setViewportSize({width: 1100, height: 850});
}

async function checkObservationDownloads(page) {
  async function download(selector) {
    const [file] = await Promise.all([page.waitForEvent('download'), page.click(selector)]);
    return readFile(await file.path(), 'utf8');
  }
  const html = await download('#export');
  const data = JSON.parse(html.split('id="replay-data">')[1].split('</script>')[0]);
  assert.equal(data.frames.at(-1).state.step, 2);
  assert.equal(data.frames.at(-1).scenario, 'junction');

  const csv = (await download('#export-data')).trim().split(/\r?\n/u);
  assert.match(csv[0], /^step,revision,active_vehicles,/u);
  assert.match(csv.at(-1), /^2,/u);
  await page.click('#observation-panel summary');
  await page.check('#observation-limit-steps');
  await page.fill('#observation-from', '2');
  await page.fill('#observation-to', '1');
  await page.click('#observation-form button');
  assert.match(await page.locator('#observation-feedback').innerText(), /结束步/u);
  await page.fill('#observation-from', '1');
  const filtered = (await download('#observation-form button')).trim().split(/\r?\n/u);
  assert.ok(filtered.length > 1);
  assert.deepEqual(filtered, [csv[0], ...csv.slice(1).filter(line => line.startsWith('1,'))]);
}

async function checkMapPlaceholder(page) {
  assert.equal(await page.locator('#map-source option:checked').innerText(), '地图');
  assert.ok(await page.locator('#scenario').isHidden());
  assert.ok(await page.locator('#load').isHidden());
  assert.ok(await page.locator('#map-drawer-toggle').isHidden());
}

async function checkRouteHighlight(page, kind) {
  const layers = await page.locator('.route-overlay').evaluateAll((canvases,kind) => canvases.map(canvas => {
    const ctx = canvas.getContext('2d');
    const data = ctx.getImageData(0,0,canvas.width,canvas.height).data;
    const [r,g,b] = kind === 'entry' ? [83,255,224] : [255,180,84];
    let colored=0, opaque=0;
    for (let i=0;i<data.length;i+=4) {
      if (data[i+3]) opaque++;
      if (data[i]===r && data[i+1]===g && data[i+2]===b) colored++;
    }
    return {id:canvas.id,colored,opaque};
  }),kind);
  assert.equal(layers.length, 2);
  for (const layer of layers) {
    if (kind) assert.ok(layer.colored>15, 'Missing '+kind+' highlight on '+layer.id);
    else assert.equal(layer.opaque,0,'Highlight left behind on '+layer.id);
  }
}

async function checkTeachingViews(page) {
  await checkMapPlaceholder(page);
  await page.selectOption('#map-source', {label:'真实路网仿真'});
  assert.ok(await page.locator('#scenario').isVisible());
  await page.waitForFunction(() => document.querySelectorAll('#scenario option').length >= 11);
  assert.equal(await page.locator('#scenario optgroup').count(), 0);
  const examples = await page.locator('#scenario option').evaluateAll(options => options.map(o => o.value));
  for (const name of examples) {
    const oldRun = await page.evaluate(() => frame.run_id);
    await page.selectOption('#scenario', name);
    await page.click('#load');
    await page.waitForFunction(([name, oldRun]) => !pending && frame.run_id !== oldRun &&
      frame.scenario === name && frame.state.step === 0, [name, oldRun]);
    await page.click('#view-3d');
    await page.click('#step');
    await page.waitForFunction(() => !pending && frame.state.step === 1);
    const rendered = await page.evaluate(() => {
      const ctx = map.getContext('2d');
      const pixels = ctx.getImageData(0, 0, map.width, map.height).data;
      const colors = new Set();
      for (let i=0; i<pixels.length; i+=64) colors.add(pixels[i]*65536+pixels[i+1]*256+pixels[i+2]);
      return spatialView && typeof orbit.pick === 'function' && frame.geometry.links.length > 0 &&
        colors.size > 10 && document.querySelector('#view-3d').getAttribute('aria-pressed') === 'true';
    });
    assert.ok(rendered, 'Missing 3D road rendering in ' + name);
    await page.locator('#map').screenshot({path:path.join(evidence, name + '-3d.png')});
    await page.click('#view-2d');
  }
}

test('sandbox browser workflow', {timeout: 240_000}, async () => {
  await mkdir(evidence, {recursive: true});
  const replayDir = await mkdtemp(path.join(os.tmpdir(), 'simengpi-browser-'));
  const args = ['-u', 'tools/sandbox_server.py', '--port', '0', '--replay-dir', replayDir];
  if (process.env.SIMENGPI_TEST_EXE) args.push('--exe', process.env.SIMENGPI_TEST_EXE);
  const server = spawn('python', args, {cwd: root, stdio: ['ignore', 'pipe', 'inherit']});
  let browser;
  let page;
  const pageErrors = [];
  try {
    const url = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Sandbox startup timed out')), 25000);
      const lines = readline.createInterface({input: server.stdout});
      lines.on('line', line => {
        console.log(line);
        const match = /^Traffic sandbox: (http:\/\/127\.0\.0\.1:\d+\/)$/u.exec(line);
        if (match) {
          clearTimeout(timer);
          resolve(match[1]);
        }
      });
      server.once('error', error => { clearTimeout(timer); reject(error); });
      server.once('exit', code => { clearTimeout(timer); reject(new Error('Sandbox exited: ' + code)); });
    });

    browser = await chromium.launch({channel: 'msedge'});
    page = await browser.newPage({viewport: {width: 1100, height: 850}});
    page.setDefaultTimeout(12000);
    page.on('pageerror', error => pageErrors.push(error.message));
    const berlinRequests = [];
    page.on('request', request => {
      if (new URL(request.url()).pathname === '/api/roadnet/berlin') berlinRequests.push(request.url());
    });
    await page.route('**/*', route =>
      route.request().url().startsWith(url) ? route.continue() : route.abort());

    await page.goto(url);
    const click = selector => page.locator(selector).click();
    const state = () => page.evaluate(() => ({run: frame.run_id, step: frame.state.step, viewport}));
    // The button is initially enabled in HTML, before the first state request finishes.
    const waitForLiveFrame = () => page.waitForFunction(() =>
      typeof frame !== 'undefined' && frame?.state && document.querySelector('#step:enabled') !== null);
    await waitForLiveFrame();
    await checkMapPlaceholder(page);
    await click('#zoom-in');
    const starting = await state();
    await click('#run');
    await page.waitForFunction(() => frame.mode === 'running' && frame.state.step >= 2);
    await click('#skin-toggle');
    await click('button[data-skin="day"]');
    await page.keyboard.press('Escape');
    await click('#pause');
    await page.waitForFunction(() => !pending && frame.mode === 'paused');
    const paused = await state();
    assert.equal(paused.run, starting.run);
    assert.deepEqual(paused.viewport, starting.viewport);
    assert.ok(paused.step > starting.step);
    await page.reload();
    await waitForLiveFrame();
    assert.equal(await page.locator('html').getAttribute('data-skin'), 'day');

    await checkTeachingViews(page);
    await page.selectOption('#scenario','straight');
    await click('#load');
    await page.waitForFunction(() => !pending && frame.scenario === 'straight' && frame.state.step === 0);
    await click('#detail-drawer-toggle');
    await click('#entry-open');
    await page.screenshot({path:path.join(evidence, 'entry-workbench.png')});
    await click('#entry-wide');
    await page.locator('#flow-file').setInputFiles({name:'flow.csv', mimeType:'text/csv',
      buffer:Buffer.from('link_id,start_step,end_step,vehicles_per_minute\n0,1,3,4\n0,4,6,60')});
    await page.locator('#flow-apply:enabled').waitFor();
    assert.equal(await page.locator('#flow-segments fieldset').count(), 2);
    const rate = page.locator('#flow-segments [name=vehicles_per_minute]').first();
    assert.equal(await rate.inputValue(), '4');
    await rate.fill('19');
    assert.ok(await page.locator('#flow-apply').isDisabled());
    await click('#flow-check');
    await click('#flow-apply');
    await page.locator('#flow-clear').waitFor();
    await click('#entry-close');
    await click('#detail-drawer-toggle');
    await click('#step');
    await page.waitForFunction(() => !pending && frame.state.step === 1);
    assert.equal(await page.evaluate(() => frame.state.editable_origins[0].vehicles_per_minute), 19);
    await page.selectOption('#scenario','junction');
    await click('#load');
    await page.waitForFunction(() => !pending && frame.scenario === 'junction');
    await click('#step');
    await page.waitForFunction(() => !pending && frame.state.step === 1);
    await click('#setup-toggle');
    await click('#flow-open');
    const inlet = await page.evaluate(() => frame.state.editable_origins[0].link_id);
    await page.setInputFiles('#flow-file',{name:'fixed.csv',mimeType:'text/csv',
      buffer:Buffer.from('link_id,start_step,end_step,vehicles_per_minute\n'+inlet+',,,8')});
    await page.locator('#flow-apply:enabled').waitFor();
    assert.equal(await page.locator('#flow-segments [name=start_step]').inputValue(), '');
    await rate.fill('12');
    await click('#flow-check');
    await click('#flow-apply');
    await page.locator('#flow-clear').waitFor();
    await click('#entry-close');
    await click('#step');
    await page.waitForFunction(() => !pending && frame.state.step === 2);
    assert.equal(await page.evaluate(() => frame.state.editable_origins[0].vehicles_per_minute), 12);
    const beforeSelection = await state();
    await click('#export-open');
    await page.locator('#export-dialog[open] #export-data').waitFor();
    await page.screenshot({path:path.join(evidence, 'export-dialog.png')});
    await checkObservationDownloads(page);
    await page.keyboard.press('Escape');
    await page.selectOption('#map-source','custom');
    assert.ok(await page.locator('#scenario').isHidden());
    assert.ok(await page.locator('#load').isHidden());
    assert.ok(await page.locator('#map-drawer-toggle').isVisible());
    assert.equal(await page.locator('.district-report, #district-category, #district-items, #district-detail').count(),0);
    assert.equal(await page.locator('#berlin-import, a[href="#berlin-import"]').count(), 0);
    assert.deepEqual(berlinRequests, []);
    assert.equal(await page.locator('#osm-form, #district-image, #district-file, #district-change, #map-export-link').count(), 0);
    assert.equal(await page.locator('#import-panel #import-form').count(), 1);
    await page.screenshot({path:path.join(evidence, 'custom-picker.png')});
    await click('#district-float');
    const allowLeft = page.locator('#district-left');
    assert.ok(await allowLeft.isChecked());
    await allowLeft.uncheck();
    await click('#district-shahe');
    await page.locator('#district-types[open]').waitFor();
    assert.equal(await page.locator('#district-types-roads input').count(), 7);
    assert.ok(await page.locator('#district-types-run').isHidden());
    await click('#district-types-none');
    assert.ok(await page.locator('#district-types-preview').isDisabled());
    await click('#district-types-all');
    await click('#district-types-preview');
    await page.locator('#district-result').waitFor({state: 'visible'});
    assert.match(await page.locator('#district-summary').innerText(), /沙河校区.*315 段道路/u);
    assert.equal(await page.locator('#district-completed').innerText(), '原路补全 39');
    assert.ok(await page.locator('#district-truncated').isVisible());
    await click('#district-signal-summary');
    const timing = page.locator('#district-signal-list .cycle-editor:has(input[aria-label*="P2 "])').first();
    const phases = await timing.locator('strong').count();
    assert.ok(phases >= 2);
    const edit = async (name, value) => {
      const field = timing.locator('input[aria-label$="' + name + '"]');
      await field.fill(String(value));
      await field.press('Tab');
      assert.ok(await field.evaluate(input => input.checkValidity()));
    };
    await edit('周期 / 秒', phases * 30);
    await edit('P1 绿信比 / %', 20);
    const greens = timing.locator('input[aria-label$="绿灯 / 秒"]');
    assert.equal(await greens.first().inputValue(), String(phases * 6));
    const yellow = Number(await timing.locator('input[aria-label$="黄灯 / 秒"]').inputValue());
    await edit('P1 红灯 / 秒', phases * 30 - yellow - 15);
    assert.equal(await greens.first().inputValue(), '15');
    assert.equal(await timing.locator('input[aria-label$="周期 / 秒"]').inputValue(), String(phases * 30));
    await click('#district-signal-summary');
    const row = page.locator('#district-routes > div').filter({hasText: '入 R4 ·'}).first();
    const participate = row.locator('.route-participate');
    await row.locator('button').hover();
    await checkRouteHighlight(page, 'entry');
    await page.screenshot({path:path.join(evidence,'shahe-inlet.png')});
    await row.locator('summary').click();
    const firstExit = row.locator('label[data-route-kind=exit]').first();
    await firstExit.hover();
    await checkRouteHighlight(page, 'exit');
    assert.ok(await firstExit.locator('input').isChecked());
    await page.screenshot({path:path.join(evidence,'shahe-outlet.png')});
    await page.locator('#district-studio-title').hover();
    await checkRouteHighlight(page, null);
    await firstExit.locator('input').focus();
    await checkRouteHighlight(page,'exit');
    await row.locator('summary').click();
    assert.equal(await page.locator('.route-participate:enabled:not(:checked)').count(), 0);
    await page.uncheck('#district-all');
    assert.ok(await page.locator('#district-run').isDisabled());
    await page.check('#district-all');
    await participate.uncheck();
    assert.ok(await row.getByRole('spinbutton').isDisabled());
    assert.ok(await page.locator('#district-all').evaluate(el => el.indeterminate));
    await participate.check();
    await row.locator('summary').click();
    const choices = row.locator('details input');
    assert.equal(await choices.count(), 14);
    assert.ok(await choices.first().isChecked());
    await choices.first().uncheck();
    assert.ok(await row.getByRole('spinbutton').isDisabled());
    await choices.nth(1).check();
    await choices.nth(2).check();
    assert.match(await row.locator('summary').innerText(), /2\/13/u);
    assert.equal(await row.getByRole('spinbutton').inputValue(), '6');
    await choices.first().check();
    await row.locator('summary').click();
    await participate.uncheck();
    await page.screenshot({path:path.join(evidence, 'entry-toggle.png')});
    const savedFile = page.waitForEvent('download');
    await click('#district-download');
    const filePath = await (await savedFile).path();
    assert.ok(filePath);
    await participate.check();
    const bounds = () => page.locator('#district-bounds').inputValue();
    const before = await bounds();
    const box = await page.locator('#district-studio').boundingBox();
    const heading = await page.locator('#district-studio-title').boundingBox();
    await page.mouse.move(heading.x + heading.width / 2, heading.y + heading.height / 2);
    await page.mouse.down();
    await page.mouse.move(heading.x + heading.width / 2 + 50, heading.y + heading.height / 2 + 30, {steps: 6});
    await page.mouse.up();
    assert.equal((await page.locator('#district-studio').boundingBox()).x, box.x + 50);
    await click('#district-wide');
    assert.equal(await bounds(), before);
    assert.ok(await page.locator('#district-result').isVisible());
    await click('#district-edit-types');
    await click('#district-types-none');
    await click('#district-types input[value="secondary"]');
    await click('#district-types input[value="tertiary"]');
    await click('#district-types-preview');
    await page.locator('#district-summary').filter({hasText: '11 段道路'}).waitFor();
    assert.equal(await allowLeft.isChecked(), false);
    await allowLeft.check();
    await page.locator('#district-result').waitFor({state:'visible'});
    await click('#district-edit-types');
    assert.equal(await page.locator('#district-types input:checked').count(), 2);
    await click('#district-types-all');
    await page.keyboard.press('Escape');
    await page.locator('#district-types').waitFor({state:'hidden'});
    assert.match(await page.locator('#district-summary').innerText(), /11 段道路/u);
    await page.uncheck('#district-overlay');
    await page.locator('#district-routes button').first().hover();
    await checkRouteHighlight(page, 'entry');
    await page.locator('#district-studio-title').hover();
    await checkRouteHighlight(page, null);
    await click('#district-wide');
    await click('#district-collapse');
    const drawerEntry = page.locator('#district-routes button').first();
    await drawerEntry.hover();
    await checkRouteHighlight(page, 'entry');
    const visiblePreview = await page.locator('#district-result-map').evaluate(canvas => {
      const r = canvas.getBoundingClientRect();
      return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2) === canvas;
    });
    assert.ok(visiblePreview, 'Preview map scrolled out of the drawer');
    await page.screenshot({path:path.join(evidence,'shahe-drawer.png')});
    assert.equal(await bounds(), before);
    assert.ok(await page.locator('#district-result').isVisible());

    await click('#district-float');
    const handle = await page.locator('#district-box [data-corner="nw"]').boundingBox();
    await page.mouse.move(handle.x + handle.width / 2 - 14, handle.y + handle.height / 2);
    await page.mouse.down();
    await page.mouse.move(handle.x + handle.width / 2 + 1, handle.y + handle.height / 2 + 12, {steps: 5});
    await page.mouse.up();
    assert.notEqual(await bounds(), before);
    assert.equal(await page.locator('#district-result').isVisible(), false);
    await click('#district-shahe');
    await page.locator('#district-types[open]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#district-types').waitFor({state:'hidden'});
    await page.locator('#district-quick:enabled').waitFor();
    assert.equal(await page.locator('#district-result').isVisible(), false);
    assert.equal((await state()).run, beforeSelection.run);

    await click('#local-roadnet summary');
    await page.setInputFiles('#import-file', filePath);
    await click('#import-form button');
    await page.locator('#import-load').waitFor({timeout:30000});
    await click('#import-load');
    await page.waitForFunction(() => !pending && frame.scenario.startsWith('job-'));
    assert.equal(await page.locator('#map-source').inputValue(), 'custom');
    assert.ok(await page.locator('#scenario').isHidden());
    assert.equal(await page.locator('#load').innerText(), '重新载入');
    assert.equal(await page.locator('#scenario option[value^="job-"]').count(),0);
    await click('#detail-drawer-toggle');
    await click('#signal-open');
    await click('#program-panel summary');
    for (const format of ['csv','json']) {
      const download = page.waitForEvent('download');
      await click('#program-'+format);
      const template = await (await download).path();
      const content = await readFile(template,'utf8');
      assert.match(content,/from_link/);
      if (format === 'json') {
        const rows = JSON.parse(content);
        assert.ok(new Set(rows.map(r=>r.cross_id)).size > 1);
        for (const row of rows) row.offset = 2;
        await page.setInputFiles('#program-file',{name:'signals.json',mimeType:'application/json',
          buffer:Buffer.from(JSON.stringify(rows))});
      } else await page.setInputFiles('#program-file',template);
      await click('#program-apply');
      await page.waitForFunction(() => !pending && frame.signals.every(c=>c.program));
      assert.match(await page.locator('#signals .signal-stage').innerText(),/流向控制/);
      if (format === 'json') assert.ok(await page.evaluate(()=>frame.signals.every(c=>c.program.offset===2)));
      await click('#program-clear');
      await page.waitForFunction(() => !pending && frame.signals.every(c=>!c.program));
    }
    await click('#signal-close');
    if (await page.locator('#detail-drawer').isVisible()) await click('#detail-drawer-close');
    const imported = await page.evaluate(() => ({scenario:frame.scenario, run:frame.run_id}));
    await click('#load');
    await page.waitForFunction(old => !pending && frame.run_id !== old.run && frame.scenario === old.scenario, imported);
    assert.equal(await page.locator('#map-source').inputValue(),'custom');
    assert.equal(await page.evaluate(() => frame.state.editable_origins.find(o=>o.link_id===4)?.vehicles_per_minute),0);
    assert.ok(await page.evaluate(() => frame.geometry.links.some(l=>l.id===4)));
    await page.selectOption('#map-source','teaching');
    assert.equal(await page.locator('#scenario option').count(),11);
    await page.selectOption('#map-source','custom');
    await click('#district-quick');
    await click('#district-types-main');
    assert.equal(await page.locator('#district-types input[value="service"]').isChecked(), false);
    assert.equal(await page.locator('#district-types input[value="residential"]').isChecked(), false);
    await click('#district-types-run');
    await page.waitForFunction(() => !pending && frame.mode === 'running' && frame.state.generated_vehicles > 0,
      null, {timeout: 45000});
    await click('#pause');
    await page.waitForFunction(() => !pending && frame.mode === 'paused');
    const live = await state();
    await checkResponsiveMap(page);
    await checkLayerOcclusion(page);
    await checkSpatialView(page);
    await page.goto(url + 'api/replay.html');
    await page.waitForFunction(() => document.querySelector('#replay-return-direct').offsetWidth > 0);
    await checkLayerOcclusion(page);
    await checkSpatialView(page);
    await click('#full-map');
    await page.waitForFunction(() => document.body.classList.contains('map-fullscreen'));
    const replayMap = await page.locator('#map').boundingBox();
    const replayControls = await page.locator('#replay-controls').boundingBox();
    assert.ok(replayMap.y + replayMap.height <= replayControls.y);
    await click('#full-map');
    await page.waitForFunction(() => !document.body.classList.contains('map-fullscreen'));
    await click('#skin-toggle');
    await click('button[data-skin="iris"]');
    await page.keyboard.press('Escape');
    await click('#replay-return-direct');
    await waitForLiveFrame();
    await checkMapPlaceholder(page);
    assert.deepEqual((await state()).run, live.run);
    assert.equal((await state()).step, live.step);
    assert.deepEqual(pageErrors, []);
  } catch (error) {
    if (page) {
      console.error('Camera controls',await page.evaluate(()=>['view-3d','scene-tools','camera-tools','pan-mode'].map(id=>{
        const el=document.getElementById(id);
        if (!el) return {id,missing:true};
        return {id,pressed:el.getAttribute('aria-pressed'),hidden:el.hidden,display:getComputedStyle(el).display,
          rect:el.getBoundingClientRect().toJSON(),parent:el.parentElement.className,
          visibility:getComputedStyle(el).visibility,hit:document.elementFromPoint(
            el.getBoundingClientRect().x+el.offsetWidth/2, el.getBoundingClientRect().y+el.offsetHeight/2)?.id};
      })).catch(()=>null),pageErrors);
      await page.screenshot({path: path.join(evidence, 'failure.png'), fullPage: true, timeout: 5000})
        .catch(screenshotError => console.error(screenshotError));
    }
    throw error;
  } finally {
    await browser?.close();
    if (server.pid && server.exitCode === null) {
      if (process.platform === 'win32') spawnSync('taskkill', ['/pid', String(server.pid), '/t', '/f']);
      else server.kill();
    }
    await rm(replayDir, {recursive: true, force: true, maxRetries: 5, retryDelay: 100});
  }
});
