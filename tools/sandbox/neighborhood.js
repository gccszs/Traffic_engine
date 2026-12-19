'use strict';

(function setupNeighborhood() {
  const $ = id => document.getElementById('district-' + id);
  const map = $('map');
  if (!map || document.getElementById('import-panel').hidden) return;

  const duboce = [-122.4238, 37.7675, -122.42100, 37.7704];
  const tiles = new Map();
  const box = $('box');
  let center, bounds, zoom = 16, drag, needsFit = false;
  let upload, screenshot, preview, selected, busy = false, previewHitPaths = [];
  const worldSize = () => 256 * 2 ** zoom;

  function world(lon, lat) {
    const sin = Math.sin(Math.max(-85.05, Math.min(85.05, lat)) * Math.PI / 180);
    return [(lon + 180) / 360 * worldSize(), (.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * worldSize()];
  }

  function lonlat(x, y) {
    return [x / worldSize() * 360 - 180, Math.atan(Math.sinh(Math.PI * (1 - 2 * y / worldSize()))) * 180 / Math.PI];
  }

  function origin() {
    const [x, y] = world(...center);
    return [x - map.clientWidth / 2, y - map.clientHeight / 2];
  }

  function updateBounds(next) {
    if (preview?.bounds?.some((value, i) => Math.abs(value - next[i]) > 1e-7)) clearPreview();
    bounds = next;
    $('bounds').value = bounds.map(value => value.toFixed(7)).join(',');
  }

  function viewportPosition() {
    const [x, y] = origin();
    const [left, top] = world(bounds[0], bounds[3]);
    const [right, bottom] = world(bounds[2], bounds[1]);
    return [left - x, top - y, right - x, bottom - y];
  }

  function boxFromViewport(left, top, right, bottom, x, y) {
    const [w, n] = lonlat(x + left, y + top);
    const [e, s] = lonlat(x + right, y + bottom);
    return [w, s, e, n];
  }

  function fit(boundsToFit) {
    const [w, s, e, n] = boundsToFit;
    center = [(w + e) / 2, (s + n) / 2];
    updateBounds([w, s, e, n]);
    needsFit = !map.clientWidth || !map.clientHeight;
    if (needsFit) return;
    for (zoom = 19; zoom > 3; zoom--) {
      const [x, y, a, b] = viewportPosition();
      if (a - x <= map.clientWidth * .72 && b - y <= map.clientHeight * .72) break;
    }
    paintMap();
  }

  function paintMap() {
    if (!map.clientWidth || screenshot) return;
    const [x, y] = origin();
    const span = 2 ** zoom;
    const keep = new Set();
    for (let tx = Math.floor(x / 256); !upload && tx <= Math.floor((x + map.clientWidth) / 256); tx++) {
      for (let ty = Math.floor(y / 256); ty <= Math.floor((y + map.clientHeight) / 256); ty++) {
        if (ty < 0 || ty >= span) continue;
        const id = [zoom, tx, ty].join('/');
        keep.add(id);
        if (!tiles.has(id)) {
          const image = document.createElement('img');
          image.src = ['https://tile.openstreetmap.org', zoom, (tx % span + span) % span, ty + '.png'].join('/');
          image.alt = '';
          image.draggable = false;
          $('tiles').append(image);
          tiles.set(id, image);
        }
        const image = tiles.get(id);
        image.style.left = tx * 256 - x + 'px';
        image.style.top = ty * 256 - y + 'px';
      }
    }
    for (const [id, image] of tiles) {
      if (!keep.has(id)) {
        image.remove();
        tiles.delete(id);
      }
    }

    const canvas = $('overview'), context = canvas.getContext('2d');
    prepareCanvas(canvas, context);
    context.strokeStyle = '#8fadbf';
    context.lineWidth = 1.25;
    for (const road of upload?.overview ?? []) {
      drawLine(context, road.map(([lon, lat]) => {
        const [ax, ay] = world(lon, lat);
        return [ax - x, ay - y];
      }));
    }

    const [left, top, right, bottom] = viewportPosition();
    Object.assign(box.style, {left: left + 'px', top: top + 'px', width: right - left + 'px', height: bottom - top + 'px'});
  }

  function drawLine(context, line) {
    if (line.length < 2) return;
    context.beginPath();
    context.moveTo(...line[0]);
    line.slice(1).forEach(point => context.lineTo(...point));
    context.stroke();
  }

  function shiftZoom(delta, anchor = [map.clientWidth / 2, map.clientHeight / 2]) {
    const next = Math.max(3, Math.min(19, zoom + delta));
    if (zoom === next) return;
    const [x, y] = origin();
    const fixed = lonlat(x + anchor[0], y + anchor[1]);
    zoom = next;
    const [ax, ay] = world(...fixed);
    center = lonlat(ax - anchor[0] + map.clientWidth / 2, ay - anchor[1] + map.clientHeight / 2);
    // Preserve a usable selection when the current rectangle moves fully off screen.
    const [l, t, r, b] = viewportPosition();
    if (r < 20 || l > map.clientWidth - 20 || b < 20 || t > map.clientHeight - 20) recenterBox();
    paintMap();
  }

  function recenterBox() {
    const [x, y] = origin();
    updateBounds(boxFromViewport(map.clientWidth * .27, map.clientHeight * .27, map.clientWidth * .73,
                                 map.clientHeight * .73, x, y));
  }

  map.addEventListener('wheel', event => {
    event.preventDefault();
    if (busy) return;
    const rect = map.getBoundingClientRect();
    shiftZoom(event.deltaY < 0 ? 1 : -1, [event.clientX - rect.left, event.clientY - rect.top]);
  }, {passive: false});

  map.addEventListener('pointerdown', event => {
    if (busy || event.button !== 0 || event.target.closest('button, a')) return;
    const px = event.clientX, py = event.clientY;
    const rect = viewportPosition();
    drag = {px, py, rect, origin: origin(), box: box.contains(event.target), corner: event.target.dataset.corner};
    map.setPointerCapture(event.pointerId);
  });

  map.addEventListener('pointermove', event => {
    if (!drag) return;
    const dx = event.clientX - drag.px, dy = event.clientY - drag.py;
    const [x, y] = drag.origin;
    let [l, t, r, b] = drag.rect;
    if (!drag.box) {
      center = lonlat(x + map.clientWidth / 2 - dx, y + map.clientHeight / 2 - dy);
      // A map pan moves the imagery beneath the same on-screen selection.
      updateBounds(boxFromViewport(l, t, r, b, x - dx, y - dy));
    } else if (drag.corner) {
      if (drag.corner.includes('w')) l = Math.min(r - 16, l + dx);
      else r = Math.max(l + 16, r + dx);
      if (drag.corner.includes('n')) t = Math.min(b - 16, t + dy);
      else b = Math.max(t + 16, b + dy);
      updateBounds(boxFromViewport(l, t, r, b, x, y));
    } else {
      updateBounds(boxFromViewport(l + dx, t + dy, r + dx, b + dy, x, y));
    }
    paintMap();
  });

  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    map.addEventListener(name, () => { drag = undefined; });
  }

  map.addEventListener('keydown', event => {
    if (busy || event.target !== map) return;
    const shifts = {ArrowUp: [0, -60], ArrowDown: [0, 60], ArrowLeft: [-60, 0], ArrowRight: [60, 0]};
    if (event.key === '+' || event.key === '=' || event.key === '-') shiftZoom(event.key === '-' ? -1 : 1);
    else if (shifts[event.key]) {
      const [x, y] = origin(), [dx, dy] = shifts[event.key];
      const [l, t, r, b] = viewportPosition();
      center = lonlat(x + dx + map.clientWidth / 2, y + dy + map.clientHeight / 2);
      updateBounds(boxFromViewport(l, t, r, b, x + dx, y + dy));
      paintMap();
    } else return;
    event.preventDefault();
  });

  $('bounds').addEventListener('input', clearPreview);
  $('bounds').oninvalid = () => { $('bounds').closest('details').open = true; };
  $('plus').onclick = () => shiftZoom(1);
  $('minus').onclick = () => shiftZoom(-1);

  function online() {
    upload = screenshot = undefined;
    $('file').value = $('change').value = $('image').value = '';
    map.hidden = $('form').hidden = false;
    $('online').hidden = true;
    $('feedback').textContent = '';
    clearPreview();
  }

  $('duboce').onclick = () => {
    online();
    fit(duboce);
  };
  $('online').onclick = () => {
    online();
    paintMap();
  };

  function clearPreview() {
    preview = selected = undefined;
    $('quick').textContent = '框选并试跑';
    $('result').hidden = true;
  }

  function asBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error('无法读取本地文件。'));
      reader.onload = () => resolve(reader.result.split(',', 2)[1]);
      reader.readAsDataURL(file);
    });
  }

  async function perform(task) {
    if (busy) return;
    busy = true;
    drag = undefined;
    const controls = ['quick', 'bounds', 'plus', 'minus', 'file', 'change', 'image', 'preview', 'run', 'left', 'duboce', 'online', 'review-save', 'review-join', 'review-clear'];
    controls.forEach(id => { $(id).disabled = true; });
    $('routes').inert = true;
    try {
      await task();
    } catch (error) {
      $('feedback').textContent = error.message;
    } finally {
      busy = false;
      controls.forEach(id => { $(id).disabled = false; });
      $('routes').inert = false;
      if(preview)checkRoutes();else $('run').disabled=true;
      $('quick').textContent = preview ? '按当前配置试跑' : '框选并试跑';
      $('left').disabled = Boolean(screenshot);
    }
  }

  const uploadFile = () => perform(async () => {
    const file = $('file').files[0], change = $('change').files[0];
    if (!file && change) throw new Error('请同时选择此 OSC 更新对应的底图。');
    if (!file) return;
    if (file.size > 32 * 1024 * 1024 || change?.size > 32 * 1024 * 1024) throw new Error('OSM 底图和 OSC 文件各不能超过 32 MiB。');
    clearPreview();
    $('feedback').textContent = '正在读取本地地图…';
    const request = {filename: file.name, data_base64: await asBase64(file)};
    if (change) request.change_base64 = await asBase64(change);
    upload = await apiPost('/api/roadnet/neighborhood/upload', request, 60000);
    screenshot = undefined;
    $('image').value = '';
    $('online').hidden = false;
    $('feedback').textContent = '已读取 ' + file.name + '。可以继续调整选框。';
    fit(upload.selection);
  });

  $('file').onchange = $('change').onchange = uploadFile;

  $('image').onchange = () => perform(async () => {
    const file = $('image').files[0];
    if (!file) return;
    if (file.size > 12 * 1024 * 1024) throw new Error('截图不能超过 12 MiB。');
    clearPreview();
    $('feedback').textContent = '正在提取截图中的道路候选…';
    const bytes = await asBase64(file);
    const data = await apiPost('/api/roadnet/neighborhood/screenshot', {data_base64: bytes}, 60000);
    upload = undefined;
    screenshot = new Image();
    screenshot.onload = paintResult;
    screenshot.src = 'data:' + file.type + ';base64,' + bytes;
    $('file').value = $('change').value = '';
    $('online').hidden = false;
    showPreview(data);
  });

  $('form').onsubmit = event => {
    event.preventDefault();
    if (!screenshot) void perform(previewSelection);
  };

  async function previewSelection() {
    clearPreview();
    $('feedback').textContent = '正在分析选区道路…';
    const data = {selection: $('bounds').value.trim(), allow_left: $('left').checked};
    if (upload) data.upload_id = upload.upload_id;
    const result = await apiPost('/api/roadnet/neighborhood/preview', data, 90000);
    const changed = result.bounds.some((value, i) => Math.abs(value - bounds[i]) > 1e-7);
    if (changed) fit(result.bounds);
    showPreview(result);
  }

  $('left').onchange = () => perform(async () => {
    if (!preview || screenshot) return;
    const id = preview.preview_id;
    clearPreview();
    showPreview(await apiPost('/api/roadnet/neighborhood/preview',
      {preview_id: id, allow_left: $('left').checked}));
  });

  let routeRows=[];
  function assignments(){
    return routeRows.filter(r=>r.dest.value).map(r=>({
      entry:r.entry.id,exit:r.dest.value,rate:r.rate.valueAsNumber
    }));
  }
  function checkRoutes(){
    const active=assignments();
    const valid=active.length && active.some(r=>r.rate>0) &&
      active.every(r=>Number.isInteger(r.rate)&&r.rate>=0&&r.rate<=60);
    $('route-status').textContent=valid?'已启用 '+active.length+' 个入口 · 合计 '+
      active.reduce((sum,r)=>sum+r.rate,0)+' 辆/分':'至少保留一个有流量的可达入口，每分钟 0–60 辆。';
    $('run').disabled=busy||!valid;
    return valid;
  }
  function showRoutes({entries,exits}){
    const byId=new Map(exits.map(e=>[e.id,e]));
    $('boundary-title').textContent=entries.length+' 个候选入口 · '+exits.length+' 个候选出口';
    routeRows=entries.map(entry=>{
      const row=document.createElement('div'),label=document.createElement('button');
      const dest=document.createElement('select'),rate=document.createElement('input');
      label.type='button';
      label.textContent='入 R'+entry.link_id+' · '+entry.name;
      const focus=()=>{
        const edge=preview.roads.flatMap(r=>r.edges).find(e=>e.id===entry.id);
        selected=edge?.points[0];
        paintResult();
      };
      label.onclick=focus;
      dest.setAttribute('aria-label','入口 R'+entry.link_id+' 的出口');
      for(const id of entry.reachable){
        const out=byId.get(id);
        dest.add(new Option('出 R'+out.link_id+' · '+out.name,id));
      }
      dest.add(new Option(entry.reachable.length?'停用此入口':'没有可达出口',''));
      dest.disabled=!entry.reachable.length;
      rate.type='number';rate.min=0;rate.max=60;rate.step=1;rate.value=6;
      rate.disabled=!dest.value;
      rate.setAttribute('aria-label','R'+entry.link_id+' 每分钟车辆');
      dest.onchange=()=>{rate.disabled=!dest.value;checkRoutes();focus();};
      rate.oninput=checkRoutes;
      row.append(label,dest,rate);
      return {row,entry,dest,rate};
    });
    $('routes').replaceChildren(...routeRows.map(r=>r.row));
    checkRoutes();
  }

  function drawBoundaries(ctx,at){
    if(!preview.boundaries)return;
    const inlets=new Map(preview.boundaries.entries.map(e=>[e.id,e]));
    const outlets=new Map(preview.boundaries.exits.map(e=>[e.id,e]));
    const active=assignments();
    ctx.save();
    for(const road of preview.roads)for(const edge of road.edges){
      const line=edge.points.map(at);
      for(const start of [true,false]){
        const tag=(start?inlets:outlets).get(edge.id);
        if(!tag || line.length<2)continue;
        const [x,y]=start?line[0]:line.at(-1);
        const [a,b]=start?line[1]:line.at(-2);
        const theta=Math.atan2(start?b-y:y-b,start?a-x:x-a);
        const enabled=active.some(r=>(start?r.entry:r.exit)===edge.id);
        const dx=Math.cos(theta),dy=Math.sin(theta);
        const px=x+(start?1:-1)*dx*12+dy*6, py=y+(start?1:-1)*dy*12-dx*6;
        ctx.save();
        ctx.translate(px,py);ctx.rotate(theta);
        ctx.fillStyle=start?(enabled?'#53ffe0':'#50817e'):(enabled?'#ffb454':'#a78050');
        ctx.beginPath();ctx.moveTo(8,0);ctx.lineTo(-6,5);ctx.lineTo(-3,0);ctx.lineTo(-6,-5);ctx.closePath();
        ctx.fill();ctx.lineWidth=1;ctx.strokeStyle='#07121a';ctx.stroke();
        ctx.restore();
      }
    }
    ctx.restore();
  }

  $('quick').onclick = () => {
    if (!screenshot && $('form').reportValidity()) void perform(() => startDistrict(true));
  };
  $('run').onclick = () => perform(() => startDistrict(false));

  async function startDistrict(quick) {
    if (pending || !frame || replayFrames) throw new Error('请等待沙盘就绪后再试。');
    if (quick && !['paused', 'stopped'].includes(frame.mode)) {
      throw new Error('请先暂停当前仿真，再试跑新选区。');
    }
    const seed = document.getElementById('seed');
    if (quick && !seed.checkValidity()) throw new Error('请检查顶部随机种子。');
    const guard = {session_id:frame.session_id, expected_revision:frame.revision,
      seed:seed.value === '' ? 723 : seed.valueAsNumber};
    if (!preview && quick) await previewSelection();
    if (!preview || !checkRoutes()) {
      throw new Error('没有有效的入口流量。请扩大选区、检查转向或调整下方出入口。');
    }
    const routes = assignments();
    const active = routes.filter(r => r.rate > 0).length;
    const total = preview.boundaries.entries.length;
    const summary = preview.source + ' · 启用 ' + active + '/' + total + ' 个入口 · ' +
      routes.reduce((sum, r) => sum + r.rate, 0) + ' 辆/分';
    $('feedback').textContent = summary + '。正在编译并由独立引擎检查 60 步…';
    const job = await apiPost('/api/roadnet/neighborhood/compile',
      {preview_id:preview.preview_id, assignments:routes, seed:quick ? guard.seed : 723}, 65000);
    if (pending) throw new Error('沙盘有其他操作，请稍后重试。');
    const ok = quick
      ? await command('run_neighborhood', {job_id:job.job_id, ...guard})
      : await command('load_job', {job_id:job.job_id});
    if (!ok) throw new Error(document.getElementById('feedback').textContent || '载入失败，请重试。');
    $('feedback').textContent = quick ? summary + ' · 已开始试跑。' : '街区已载入，点击运行观察车辆。';
    setDrawer('map', false);
    document.getElementById('live-controls').scrollIntoView({behavior:'smooth'});
  }

  function renderScreenshotReview() {
    $('image-review').hidden = !screenshot || !preview.roads.length;
    if (!screenshot) return;
    for (const id of ['review-road', 'review-from', 'review-to']) {
      const value = $(id).value;
      $(id).replaceChildren(...preview.roads.map(road => new Option(road.name, road.way_id)));
      if ([...$(id).options].some(option => option.value === value)) $(id).value = value;
      else if (id === 'review-to' && $(id).length > 1) $(id).selectedIndex = 1;
    }
    $('review-road').onchange();
  }

  $('review-road').onchange = () => {
    if (!preview) return;
    const id = Number($('review-road').value);
    const road = preview.roads.find(item => item.way_id === id);
    const entry = preview.reviews?.find(item => item.id === id);
    $('review-level').value = entry?.level ?? 'unknown';
    $('review-reverse').checked = entry?.reverse ?? false;
    if (road) selected = road.points[Math.floor(road.points.length / 2)];
    paintResult();
  };

  function submitScreenshotReview(reviews, connections) {
    return perform(async () => {
      const result = await apiPost('/api/roadnet/neighborhood/screenshot-review',
        {preview_id: preview.preview_id, reviews, connections});
      showPreview(result);
    });
  }

  $('review-save').onclick = () => {
    const id = Number($('review-road').value);
    const reviews = (preview.reviews ?? []).filter(item => item.id !== id);
    reviews.push({id, level: $('review-level').value, reverse: $('review-reverse').checked});
    return submitScreenshotReview(reviews, preview.connections ?? []);
  };

  $('review-join').onclick = () => submitScreenshotReview(preview.reviews ?? [], [
    ...(preview.connections ?? []), {from: Number($('review-from').value), to: Number($('review-to').value)}
  ]);
  $('review-clear').onclick = () => submitScreenshotReview(preview.reviews ?? [], []);

  function reportRows() {
    const {roads, junctions, movements, issues} = preview;
    const node = id => junctions.find(junction => junction.id === id)?.point;
    if ($('category').value === 'roads') return roads.map(road => ({
      label: road.name + ' · ' + road.way_id, point: road.points[Math.floor(road.points.length / 2)],
      detail: '道路 ' + (road.road_source ?? '原始数据') + '。层级 ' + road.layer + '（' + road.layer_source +
        '）。方向（' + road.direction_source + '）。' + road.edges.map(edge => (edge.sign === 1 ? '正向' : '反向') +
        ' ' + edge.lanes + ' 车道（' + edge.lane_source + '），' + Math.round(edge.speed_mps * 3.6) +
        ' km/h（' + edge.speed_source + '）').join('；')
    }));
    if ($('category').value === 'turns') return movements.map(move => ({
      label: move.source + ' → ' + move.target,
      detail: ({left: '左转', through: '直行', right: '右转'})[move.turn] + '（' + move.provenance + '）。' +
        (move.reason ?? '接入试跑。'), point: node(move.node)
    }));
    if ($('category').value === 'signals') return junctions.map(junction => ({
      label: '路口 ' + junction.id + ' · ' + junction.arms + ' 条路臂', point: junction.point,
      detail: (junction.signal.tagged ? '原始数据标注信号。' : '此节点无信号标注。') + junction.signal.policy + '（试跑默认值）。' +
        (junction.signal.reason ?? '')
    }));
    return [
      ...issues.map(issue => ({label: issue.id, detail: issue.reason, point: issue.point})),
      ...movements.filter(move => !move.enabled).map(move => ({
        label: move.source + ' → ' + move.target, detail: move.reason, point: node(move.node)
      }))
    ];
  }

  function renderReport() {
    if (!preview) return;
    const rows = reportRows(), fragment = document.createDocumentFragment();
    selected = undefined;
    $('detail').textContent = rows.length ? '' : '此类别无记录。';
    for (const row of rows) {
      const item = document.createElement('li'), button = document.createElement('button');
      button.type = 'button';
      button.textContent = row.label;
      button.setAttribute('aria-pressed', 'false');
      button.onclick = () => {
        $('items').querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
        button.setAttribute('aria-pressed', 'true');
        $('detail').textContent = row.detail;
        selected = row.point;
        paintResult();
      };
      item.append(button);
      fragment.append(item);
    }
    $('items').replaceChildren(fragment);
    paintResult();
  }

  function showPreview(data) {
    preview = data;
    showRoutes(data.boundaries);
    $('result').hidden = false;
    const junctions = data.junctions.filter(j => j.arms >= 3);
    const named = junctions.filter(j => j.named_crossing).length;
    const crossings = named ? named + ' 个具名道路交会点（共 ' + junctions.length + ' 个交会点）' : junctions.length + ' 个交会点';
    $('feedback').textContent = data.roads.length ? '已生成街区预览。' : '选区内没有可接入的道路。';
    $('summary').textContent = [data.source, data.roads.length + ' 段道路', crossings,
      data.movements.filter(move => move.enabled).length + ' 个可用转向',
      data.attribution].filter(Boolean).join(' · ');
    renderReport();
    renderScreenshotReview();
  }

  function paintResult() {
    if (!preview || $('result').hidden) return;
    const canvas = $('result-map'), ctx = canvas.getContext('2d');
    const {width, height} = prepareCanvas(canvas, ctx);
    const all = preview.roads.flatMap(road => road.points);
    if (!all.length && !preview.image_size) return;
    const min = [Infinity, Infinity], max = [-Infinity, -Infinity];
    for (const point of all) for (let i = 0; i < 2; i++) {
      min[i] = Math.min(min[i], point[i]);
      max[i] = Math.max(max[i], point[i]);
    }
    if (preview.image_size) { min[0] = min[1] = 0; [max[0], max[1]] = preview.image_size; }
    const scale = Math.min((width - 30) / Math.max(1, max[0] - min[0]), (height - 30) / Math.max(1, max[1] - min[1]));
    const at = ([x, y]) => [width / 2 + (x - (min[0] + max[0]) / 2) * scale,
                            height / 2 - (y - (min[1] + max[1]) / 2) * scale];
    if (screenshot?.complete && screenshot.naturalWidth && preview.image_size) {
      const [x, y] = at([0, max[1]]);
      ctx.globalAlpha = .55;
      ctx.drawImage(screenshot, x, y, max[0] * scale, max[1] * scale);
      ctx.globalAlpha = 1;
    }
    const after = $('after').checked;
    const junctionPoints = new Map();
    previewHitPaths = [];
    const junctions = new Map(preview.junctions.map(j => [j.id, j]));
    ctx.lineCap = 'butt';
    ctx.lineJoin = 'round';
    const orderedRoads = preview.roads.slice().sort((a, b) => (+a.layer || 0) - (+b.layer || 0));
    for (const road of orderedRoads) {
      previewHitPaths.push({id: road.way_id, points: road.points.map(at)});
      if (!road.edges.length) {
        ctx.strokeStyle = '#908376';
        ctx.lineWidth = 2;
        drawLine(ctx, road.points.map(at));
      }
      for (const edge of road.edges) {
        const baseline = after ? edge.gates ?? edge.points : edge.points;
        const line = baseline.map(at);
        const edgeWidth = 10 * edge.lanes * scale;
        const outer = roadStripe(line, -edgeWidth);
        ctx.fillStyle = road.layer === '0' ? '#40586a' : '#56677b';
        ctx.beginPath();
        ctx.moveTo(...line[0]);
        [...line.slice(1), ...outer.slice().reverse()].forEach(point => ctx.lineTo(...point));
        ctx.closePath();
        ctx.fill();
        ctx.strokeStyle = '#a8c1d0';
        ctx.lineWidth = 1;
        drawLine(ctx, line);
        for (const [key, index] of [[edge.source, 0], [edge.target, line.length - 1]]) {
          const junction = junctions.get(key);
          if (!junction) continue;
          if (!junctionPoints.has(key)) junctionPoints.set(key, []);
          junctionPoints.get(key).push(line[index], outer[index]);
        }
      }
    }
    for (const j of preview.junctions) {
      const point = at(j.point), edge = junctionPoints.get(j.id);
      if (edge?.length >= 3) {
        const outline = convexHull([...edge, point]);
        ctx.fillStyle = '#40586a';
        ctx.beginPath();
        ctx.moveTo(...outline[0]);
        outline.slice(1).forEach(p => ctx.lineTo(...p));
        ctx.fill();
      }
    }
    for (const road of preview.roads) for (const edge of road.edges) {
      const junction = junctions.get(edge.target);
      if (!junction) continue;
      const line = (after ? edge.gates ?? edge.points : edge.points).map(at);
      const outer = roadStripe(line, -10 * edge.lanes * scale);
      ctx.strokeStyle = '#d9e8ed';
      ctx.lineWidth = 1.5;
      drawLine(ctx, [line.at(-1), outer.at(-1)]);
      if (junction.signal.tagged) {
        ctx.beginPath();
        ctx.arc(...outer.at(-1), 3.5, 0, 2 * Math.PI);
        ctx.fillStyle = '#ffd070';
        ctx.fill();
      }
    }
    drawBoundaries(ctx,at);
    if (selected) {
      ctx.beginPath();
      ctx.arc(...at(selected), 8, 0, 2 * Math.PI);
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#ffd070';
      ctx.stroke();
    }
  }

  $('result-map').onclick = event => {
    if (!preview) return;
    const rect = $('result-map').getBoundingClientRect();
    const x = event.clientX - rect.left, y = event.clientY - rect.top;
    let closest, distance = 12;
    for (const road of previewHitPaths) {
      for (let i = 1; i < road.points.length; i++) {
        const [ax, ay] = road.points[i - 1], [bx, by] = road.points[i];
        const dx = bx - ax, dy = by - ay, length2 = dx * dx + dy * dy;
        const t = length2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / length2)) : 0;
        const candidate = Math.hypot(x - ax - t * dx, y - ay - t * dy);
        if (candidate < distance) {
          closest = road.id;
          distance = candidate;
        }
      }
    }
    if (closest === undefined) return;
    if (screenshot) {
      $('image-review').open = true;
      $('review-road').value = closest;
      $('review-road').onchange();
    }
    $('category').value = 'roads';
    renderReport();
    const index = preview.roads.findIndex(road => road.way_id === closest);
    $('items').children[index]?.firstElementChild.click();
  };
  $('category').onchange = renderReport;
  $('after').onchange = paintResult;
  new ResizeObserver(paintResult).observe($('result-map'));
  new ResizeObserver(() => {
    if (needsFit && map.clientWidth && map.clientHeight) fit(bounds);
    else paintMap();
  }).observe(map);
  fit(duboce);
})();
