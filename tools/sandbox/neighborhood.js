'use strict';

(function setupNeighborhood() {
  const $ = id => document.getElementById('district-' + id);
  const map = $('map');
  if (!map || document.getElementById('import-panel').hidden) return;

  // OSM relation 19816230, WGS84. Keep the selection small enough for a trial.
  const campus = [104.09675, 30.67716, 104.09925, 30.67930];
  const duboce = [-122.4238, 37.7675, -122.42100, 37.7704];
  const tiles = new Map();
  const box = $('box');
  let center, bounds, zoom = 16, drag, needsFit = false;
  let upload, screenshot, crop, preview, selected, presetOverview, preset, busy = false, previewHitPaths = [];
  let junctionHits = [];
  const signalChanges = new Map();
  const worldSize = () => 256 * 2 ** zoom;
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

  const divider = document.getElementById('map-width');
  const drawer = document.getElementById('map-drawer');
  const workspace = drawer.parentElement;
  function resizeDrawer(width) {
    workspace.style.setProperty('--map-drawer-width', Math.round(width) + 'px');
  }
  const studio = $('studio'), stage = $('stage'), panel = stage.parentElement;
  const slot = document.createComment('district-stage');
  stage.before(slot);
  let drawerScroll;
  function refitView() {
    drag = undefined;
    if (screenshot) paintMap();
    else fitView();
  }
  // The non-modal dialog must not inherit the drawer's clipping or hidden state.
  const dock = document.createComment('district-import');
  panel.before(dock);
  document.body.append(studio);
  const bringToFront = setupFloatingPanel(studio);
  let opener;
  function showStudio(wide) {
    if (!studio.open) {
      drawerScroll = drawer.querySelector('.drawer-content').scrollTop;
      opener = wide ? $('expand') : $('float');
      studio.append(stage, panel);
      setDrawer('map', false);
    } else {
      studio.close();
    }
    studio.classList.toggle('tool-wide', wide);
    studio.style.left = studio.style.top = '';
    $('wide').textContent = wide ? '返回悬浮' : '展开大视图';
    $('wide').setAttribute('aria-pressed', String(wide));
    if (wide) studio.showModal();
    else {
      studio.show();
      floatPlacement(studio);
      bringToFront();
    }
    refitView();
    $('wide').focus({preventScroll:true});
  }
  function leaveStudio() {
    if (!studio.open) return;
    studio.close();
    dock.after(panel);
    slot.after(stage);
    needsFit = true;
  }
  function returnToDrawer() {
    leaveStudio();
    setDrawer('map', true);
    refitView();
    drawer.querySelector('.drawer-content').scrollTop = drawerScroll;
    opener.focus({preventScroll:true});
  }
  $('expand').onclick = () => showStudio(true);
  $('float').onclick = () => showStudio(false);
  $('wide').onclick = () => showStudio(!studio.classList.contains('tool-wide'));
  $('collapse').onclick = returnToDrawer;
  $('close').onclick = () => {
    leaveStudio();
    document.getElementById('map-drawer-toggle').focus({preventScroll:true});
  };
  studio.addEventListener('dock', leaveStudio);
  studio.oncancel = event => { event.preventDefault(); returnToDrawer(); };
  studio.onkeydown = event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      returnToDrawer();
    }
  };
  $('fit').onclick = refitView;
  let resizeStart;
  divider.onpointerdown = event => {
    if (event.button !== 0) return;
    resizeStart = [event.clientX, drawer.offsetWidth];
    divider.setPointerCapture(event.pointerId);
  };
  divider.onpointermove = event => {
    if (resizeStart) resizeDrawer(resizeStart[1] + event.clientX - resizeStart[0]);
  };
  divider.onlostpointercapture = () => { resizeStart = undefined; };
  divider.onkeydown = event => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    resizeDrawer(drawer.offsetWidth + (event.key === 'ArrowLeft' ? -32 : 32));
    event.preventDefault();
  };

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
    updateBounds([w, s, e, n]);
    fitView();
  }

  // Only change the camera. Preserve geographic bounds, pending input and preview IDs.
  function fitView() {
    const [w, s, e, n] = bounds;
    center = [(w + e) / 2, (s + n) / 2];
    needsFit = !map.clientWidth || !map.clientHeight;
    if (needsFit) return;
    for (zoom = 19; zoom > 3; zoom--) {
      const [x, y, a, b] = viewportPosition();
      if (a - x <= Math.min(map.clientWidth * .78, map.clientWidth-44) && b - y <= Math.min(map.clientHeight * .78, map.clientHeight-44)) break;
    }
    paintMap();
  }

  function imagePlacement() {
    const {naturalWidth, naturalHeight} = screenshot.image;
    const scale = Math.max(.001, Math.min((map.clientWidth-44) / naturalWidth, (map.clientHeight-44) / naturalHeight));
    return [(map.clientWidth - naturalWidth * scale) / 2, (map.clientHeight - naturalHeight * scale) / 2, scale];
  }

  function placeBox(left, top, width, height) {
    Object.assign(box.style, {left:left+'px', top:top+'px', width:width+'px', height:height+'px'});
    // Shrink expanded targets for tiny crops so their center stays draggable.
    const shortest = Math.min(width,height);
    box.classList.toggle('is-tiny', shortest < 28);
    box.style.setProperty('--hit-pad', -clamp((shortest-30)/2, 0, 15)+'px');
  }

  function paintMap() {
    if (!map.clientWidth) return;
    if (screenshot) {
      const canvas = $('overview'), context = canvas.getContext('2d');
      prepareCanvas(canvas, context);
      const [x, y, scale] = imagePlacement();
      const image = screenshot.image;
      context.drawImage(image, x, y, image.naturalWidth * scale, image.naturalHeight * scale);
      const [l, t, r, b] = crop;
      $('size').textContent = (r-l)+' × '+(b-t)+' px';
      placeBox(x+l*scale, y+t*scale, (r-l)*scale, (b-t)*scale);
      return;
    }
    const [x, y] = origin();
    const span = 2 ** zoom;
    const insidePreset = presetOverview && bounds[0] >= duboce[0] - 1e-7 && bounds[1] >= duboce[1] - 1e-7 &&
      bounds[2] <= duboce[2] + 1e-7 && bounds[3] <= duboce[3] + 1e-7;
    const keep = new Set();
    for (let tx = Math.floor(x / 256); !upload && !insidePreset && tx <= Math.floor((x + map.clientWidth) / 256); tx++) {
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
    for (const road of upload?.overview ?? (insidePreset ? presetOverview : [])) {
      drawLine(context, road.map(([lon, lat]) => {
        const [ax, ay] = world(lon, lat);
        return [ax - x, ay - y];
      }));
    }

    const [left, top, right, bottom] = viewportPosition();
    const [w,s,e,n] = bounds;
    const width = (e-w)*111320*Math.cos((s+n)*Math.PI/360);
    $('size').textContent = '约 '+Math.round(width)+' × '+Math.round((n-s)*111320)+' m';
    placeBox(left, top, right-left, bottom-top);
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
    const [l,t,r,b] = viewportPosition();
    if (r < 20 || l > map.clientWidth-20 || b < 20 || t > map.clientHeight-20)
      center = [(bounds[0]+bounds[2])/2, (bounds[1]+bounds[3])/2];
    paintMap();
  }

  function moveCrop(rect, dx, dy, corner) {
    const {naturalWidth: width, naturalHeight: height} = screenshot.image;
    let [l, t, r, b] = rect;
    if (corner) {
      if (corner.includes('w')) l = clamp(l + dx, 0, r - 40);
      else r = clamp(r + dx, l + 40, width);
      if (corner.includes('n')) t = clamp(t + dy, 0, b - 40);
      else b = clamp(b + dy, t + 40, height);
    } else {
      dx = clamp(dx, -l, width - r);
      dy = clamp(dy, -t, height - b);
      l += dx; r += dx;
      t += dy; b += dy;
    }
    crop = [l, t, r, b].map(Math.round);
    clearPreview();
    paintMap();
  }

  map.addEventListener('wheel', event => {
    if (screenshot || busy) return;
    event.preventDefault();
    const rect = map.getBoundingClientRect();
    shiftZoom(event.deltaY < 0 ? 1 : -1, [event.clientX - rect.left, event.clientY - rect.top]);
  }, {passive: false});

  map.addEventListener('pointerdown', event => {
    if (busy || event.button !== 0 || event.target.closest('button, a')) return;
    const px = event.clientX, py = event.clientY;
    const onBox = box.contains(event.target), corner = event.target.dataset.corner;
    if (screenshot) {
      if (!onBox) return;
      drag = {px, py, rect: crop, scale: imagePlacement()[2], corner};
    } else {
      drag = {px, py, rect: viewportPosition(), origin: origin(), box: onBox, corner};
    }
    map.setPointerCapture(event.pointerId);
  });

  map.addEventListener('pointermove', event => {
    if (!drag || busy) return;
    const dx = event.clientX - drag.px, dy = event.clientY - drag.py;
    if (screenshot) {
      moveCrop(drag.rect, dx / drag.scale, dy / drag.scale, drag.corner);
      return;
    }
    const [x, y] = drag.origin;
    let [l, t, r, b] = drag.rect;
    if (!drag.box) {
      center = lonlat(x + map.clientWidth / 2 - dx, y + map.clientHeight / 2 - dy);
      // A map pan moves the imagery beneath the same on-screen selection.
      updateBounds(boxFromViewport(l, t, r, b, x - dx, y - dy));
    } else if (drag.corner) {
      const minW = Math.min(48, r-l), minH = Math.min(48, b-t);
      if (drag.corner.includes('w')) l = clamp(l+dx, Math.min(l,22), r-minW);
      else r = clamp(r+dx, l+minW, Math.max(r,map.clientWidth-22));
      if (drag.corner.includes('n')) t = clamp(t+dy, Math.min(t,22), b-minH);
      else b = clamp(b+dy, t+minH, Math.max(b,map.clientHeight-22));
      updateBounds(boxFromViewport(l, t, r, b, x, y));
    } else {
      const mx = clamp(dx, Math.min(0,22-l), Math.max(0,map.clientWidth-22-r));
      const my = clamp(dy, Math.min(0,22-t), Math.max(0,map.clientHeight-22-b));
      updateBounds(boxFromViewport(l+mx, t+my, r+mx, b+my, x, y));
    }
    paintMap();
  });

  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    map.addEventListener(name, () => { drag = undefined; });
  }

  map.addEventListener('keydown', event => {
    if (event.target !== map || busy) return;
    const shifts = {ArrowUp: [0, -60], ArrowDown: [0, 60], ArrowLeft: [-60, 0], ArrowRight: [60, 0]};
    if (screenshot) {
      if (!shifts[event.key]) return;
      moveCrop(crop, ...shifts[event.key].map(delta => delta / 6));
      event.preventDefault();
      return;
    }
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

  function explainBorder() {
    const mode = $('border').value;
    $('border-help').textContent = mode === 'complete' ?
      '沿原路追踪至共享节点、端点或下一处入框点。框外超过 150 米、128 个折点或重新入框时，在框边进出。紫色表示缺少可靠通行依据。' :
      mode === 'keep' ? '紫色截断段可驶出，不生成来车。只有完整路段可作为入口。' :
      (screenshot ? '截图没有框外 OSM 节点。' : '') + '移除截断路段，保留靠近中心的连通路网。';
  }

  let osmBorder = $('border').value;
  function imageMode(enabled) {
    const complete = $('border').querySelector('[value="complete"]');
    if (enabled && !complete.disabled) {
      osmBorder = $('border').value;
      $('border').value = 'drop';
    }
    if (!enabled && complete.disabled) $('border').value = osmBorder;
    complete.hidden = complete.disabled = enabled;
    const keep = $('border').querySelector('[value="keep"]');
    keep.hidden = keep.disabled = !enabled;
    explainBorder();
    map.classList.toggle('is-image', enabled);
    $('tiles').hidden = $('coordinate').hidden = $('bounds').disabled = enabled;
    $('image-mode').hidden = !enabled;
    $('type-hint').hidden = enabled;
    const manual = enabled && !$('auto-connect').checked;
    $('border-mode').hidden = $('left-rule').hidden = $('quick').hidden = manual;
    $('hint').hidden = manual;
    map.setAttribute('aria-label', enabled ? '截图框选，方向键移动选框' : '地图框选，方向键平移，加减键缩放');
    $('map-help').textContent = enabled ? '优先使用道路清晰、标注较少的地图。截图按平面双向道路推断，桥隧和单行道请用 OSM 数据核对。' :
      '拖动底图平移，滚轮缩放，拖动选框或四角调整边界。';
  }

  function online() {
    upload = screenshot = undefined;
    preset = presetOverview = undefined;
    imageMode(false);
    $('file').value = $('change').value = $('image').value = '';
    map.hidden = $('form').hidden = false;
    $('online').hidden = true;
    $('feedback').textContent = '';
    clearPreview();
  }

  const places = $('places'), note = $('search-note'), query = $('query');
  let searchRevision = 0;
  function clearSearch() {
    searchRevision++;
    places.replaceChildren();
    note.textContent = '';
    $('find').disabled = false;
  }
  function locate(area, name) {
    if (busy) return;
    clearSearch();
    online();
    fit(area);
    note.textContent = '已定位 · ' + name + '。可拖动选框微调范围。';
  }
  $('home').onclick = () => {
    query.value = '';
    locate(campus, '成都成华区 · 电子科技大学（沙河校区）');
  };
  query.oninput = clearSearch;
  $('search').onsubmit = async event => {
    event.preventDefault();
    if (busy || $('find').disabled) return;
    clearSearch();
    const text = query.value.trim(), revision = searchRevision;
    if (!text) { note.textContent = '请输入地名。'; return; }
    $('find').disabled = true;
    note.textContent = '正在搜索地点…';
    try {
      const result = await apiPost('/api/roadnet/places', {query:text}, 12000);
      if (revision !== searchRevision) return;
      const kinds = {university:'大学', bus_stop:'公交站', station:'车站', school:'学校',
        city:'城市', park:'公园', hospital:'医院', suburb:'街区', administrative:'行政区'};
      for (const place of result.places) {
        const button = document.createElement('button'), address = document.createElement('small');
        const [name, ...parts] = place.label.split(/, */);
        button.type = 'button';
        button.textContent = name + (kinds[place.kind] ? ' · ' + kinds[place.kind] : '');
        address.textContent = parts.join(' · ');
        button.append(address);
        button.onclick = () => {
          if (busy) return;
          const dy = .00107, dx = dy / Math.cos(place.lat * Math.PI / 180);
          query.value = name;
          locate([place.lon-dx, place.lat-dy, place.lon+dx, place.lat+dy], name);
        };
        places.append(button);
      }
      note.textContent = result.places.length ?
        '选择地点切换至在线地图并更新选框，不会启动仿真。' : '未找到地点，请尝试更短的名称或补充城市。';
    } catch (error) {
      if (revision === searchRevision) note.textContent = error.message;
    } finally {
      if (revision === searchRevision) $('find').disabled = false;
    }
  };

  $('duboce').onclick = () => {
    online();
    preset = 'duboce';
    fit(duboce);
    $('form').requestSubmit();
  };
  $('online').onclick = () => {
    online();
    paintMap();
  };

  function clearPreview() {
    if (preview) $('feedback').textContent = '选区或规则已更改，可重新预览或试跑。';
    preview = selected = undefined;
    $('quick').textContent = '框选并试跑';
    $('preview').textContent = '先预览与审核';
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
    clearSearch();
    $('search').inert = $('home').disabled = true;
    drag = undefined;
    const controls = ['quick', 'bounds', 'plus', 'minus', 'file', 'change', 'image', 'preview', 'run', 'left', 'duboce', 'online', 'review-save', 'review-join', 'review-clear', 'auto-connect', 'border', 'start'];
    controls.forEach(id => { $(id).disabled = true; });
    $('edit-types').disabled = $('signals').inert = $('routes').inert = true;
    try {
      if (frame && frame.map_api_version !== 2) {
        throw new Error('地图界面与服务版本不匹配。请使用新版沙盘地址，或保存当前录制后重启沙盘服务并刷新页面。');
      }
      await task();
    } catch (error) {
      $('feedback').textContent = error.message;
    } finally {
      busy = false;
      $('search').inert = $('home').disabled = false;
      controls.forEach(id => { $(id).disabled = false; });
      $('edit-types').disabled = $('signals').inert = $('routes').inert = false;
      if (preview) checkRoutes(); else $('run').disabled = $('start').disabled = true;
      $('quick').textContent = preview ? '按当前配置试跑' : '框选并试跑';
      $('preview').textContent = preview ? '重新预览' : '先预览与审核';
      $('bounds').disabled = Boolean(screenshot);
      $('left').disabled = Boolean(screenshot) && !$('auto-connect').checked;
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
    preset = presetOverview = undefined;
    imageMode(false);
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
    $('feedback').textContent = '正在读取截图…';
    const bytes = await asBase64(file);
    const image = new Image();
    image.src = 'data:' + (file.type || 'image/png') + ';base64,' + bytes;
    try {
      await image.decode();
    } catch {
      throw new Error('无法读取 PNG、JPEG 或 WebP 截图。');
    }
    const {naturalWidth: width, naturalHeight: height} = image;
    if (width < 40 || height < 40 || width * height > 16000000) {
      throw new Error('截图宽和高至少 40 像素，且总像素数不能超过 1600 万。');
    }
    upload = undefined;
    preset = presetOverview = undefined;
    screenshot = {image, bytes};
    crop = [width, height].map(size => Math.min(Math.round(size * .12), Math.floor((size - 40) / 2)));
    crop.push(width - crop[0], height - crop[1]);
    imageMode(true);
    $('file').value = $('change').value = '';
    $('online').hidden = false;
    $('feedback').textContent = '已读取截图。可拖动四角裁剪，预览中心线或直接试跑。';
    paintMap();
  });

  $('auto-connect').onchange = () => {
    imageMode(true);
    clearPreview();
  };
  $('border').onchange = () => { clearPreview(); explainBorder(); };
  $('form').onsubmit = event => {
    event.preventDefault();
    void perform(previewSelection);
  };

  const grades = [
    ['motorway', '高速公路'], ['trunk', '重要干线道路'], ['primary', '主要道路'],
    ['secondary', '次要道路'], ['tertiary', '三级道路'], ['unclassified', '普通通行道路'],
    ['residential', '居住区道路']
  ];
  const typeNames = new Map([
    ...grades, ...grades.slice(0, 5).map(([type, name]) => [type + '_link', name + '连接道']),
    ['living_street', '低速生活道路'], ['service', '服务道路'], ['road', '等级未明确']
  ]);

  async function chooseRoadTypes(data, quick) {
    const counts = data.road_type_counts;
    if (!counts) throw new Error('请重启新版沙盘服务以使用道路等级筛选。');
    if (!Object.keys(counts).length) {
      showPreview(data);
      return false;
    }
    const dialog = $('types'), options = [];
    $('types-roads').replaceChildren();
    $('types-extra').replaceChildren();
    for (const [type, name] of typeNames) {
      const grade = grades.findIndex(([id]) => id === type) + 1;
      const count = counts[type] ?? 0;
      if (!grade && !count) continue;
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = type;
      input.disabled = !count;
      input.checked = !!count && data.road_types.includes(type);
      const code = document.createElement('code'), total = document.createElement('span');
      code.textContent = type;
      total.className = 'way-count';
      total.textContent = count + ' 条';
      label.append(input, (grade ? grade + ' 级 · ' : '') + name, code, total);
      $(grade ? 'types-roads' : 'types-extra').append(label);
      options.push(input);
    }
    $('types-extra-title').hidden = !$('types-extra').childElementCount;
    $('types-help').textContent = '数量按选区内的 OSM 原始道路统计，切分后路段数可能变化。' +
      (data === preview ? '更改等级会重建路网，并重置入口流量和信号设置。' : '');
    $('types-run').hidden = !quick;
    $('types-preview').classList.toggle('primary', !quick);
    const chosen = () => options.filter(input => input.checked).map(input => input.value);
    function update() {
      const total = chosen().reduce((n, key) => n + counts[key], 0);
      $('types-count').textContent = total ? '已选 ' + total + ' 条道路' : '请至少选一类道路';
      $('types-preview').disabled = $('types-run').disabled = !total;
    }
    function select(test) {
      for (const input of options) input.checked = !input.disabled && test(input.value);
      update();
    }
    $('types-all').onclick = () => select(() => true);
    $('types-main').onclick = () => select(type => grades.slice(0, 5).some(([id]) => id === type));
    $('types-connected').onclick = () => select(type => type.endsWith('_link') ||
      grades.slice(0, 6).some(([id]) => id === type));
    $('types-none').onclick = () => select(() => false);
    dialog.onchange = update;
    update();
    dialog.returnValue = 'cancel';
    dialog.showModal();
    await new Promise(resolve => dialog.addEventListener('close', resolve, {once:true}));
    if (!['preview', 'run'].includes(dialog.returnValue)) {
      $('feedback').textContent = '已取消筛选，保留原有选区。';
      return false;
    }
    const types = chosen();
    const changed = data.road_types.length!==types.length || types.some(key=>!data.road_types.includes(key));
    if (changed) {
      $('feedback').textContent = '正在按所选等级重建路网…';
      data = await apiPost('/api/roadnet/neighborhood/preview',
        {preview_id:data.preview_id, road_types:types}, 90000);
    }
    if (data !== preview) showPreview(data);
    return dialog.returnValue === 'run';
  }

  $('edit-types').onclick = () => perform(() => chooseRoadTypes(preview, false));

  async function previewSelection(quick = false) {
    clearPreview();
    if (screenshot) {
      $('feedback').textContent = '正在提取截图选区内的道路…';
      showPreview(await apiPost('/api/roadnet/neighborhood/screenshot',
        {data_base64: screenshot.bytes, crop, auto_connect: $('auto-connect').checked, allow_left: $('left').checked,
         center_only: $('border').value === 'drop'}, 60000));
      return quick;
    }
    $('feedback').textContent = '正在分析选区道路…';
    const data = {selection: $('bounds').value.trim(), allow_left: $('left').checked,
      center_only: $('border').value === 'drop', complete_edges: $('border').value === 'complete'};
    if (upload) data.upload_id = upload.upload_id;
    if (preset) data.preset = preset;
    const result = await apiPost('/api/roadnet/neighborhood/preview', data, 90000);
    if (result.overview) {
      presetOverview = result.overview;
      $('online').hidden = false;
    }
    const changed = result.bounds.some((value, i) => Math.abs(value - bounds[i]) > 1e-7);
    if (changed) fit(result.bounds);
    else paintMap();
    return chooseRoadTypes(result, quick);
  }

  $('left').onchange = () => perform(async () => {
    if (screenshot) { clearPreview(); return; }
    if (!preview) return;
    const id = preview.preview_id;
    clearPreview();
    showPreview(await apiPost('/api/roadnet/neighborhood/preview',
      {preview_id: id, allow_left: $('left').checked}));
  });

  let routeRows=[];
  function assignments(){
    return routeRows.map(({entry, choices, rate}) => ({
      entry: entry.id, exits: choices.filter(input => input.checked).map(input => input.value),
      rate: rate.valueAsNumber
    })).filter(row => row.exits.length);
  }
  function checkRoutes(){
    const active=assignments();
    const enabled=active.filter(r=>r.rate>0);
    const same=enabled.filter(r=>r.exits.includes(r.entry)).length;
    const trips=enabled.reduce((n,r)=>n+r.exits.length,0);
    const valid=active.length && active.some(r=>r.rate>0) &&
      active.every(r=>Number.isInteger(r.rate)&&r.rate>=0&&r.rate<=60);
    $('route-status').textContent=valid?'已启用 '+enabled.length+' 个入口 · 合计 '+
      active.reduce((sum,r)=>sum+r.rate,0)+' 辆/分 · '+new Set(enabled.flatMap(r=>r.exits)).size+' 个出口'+
      ' · 同段 '+same+' 对 · 跨段 '+(trips-same)+' 对':!routeRows.length && preview?.roads.some(road => road.truncated)
      ? '没有可发车的完整道路。请扩大选框。' : '至少保留一个有流量的可达入口，每分钟 0–60 辆。';
    $('run').disabled = $('start').disabled = busy || !valid;
    return valid;
  }
  function showRoutes({entries,exits,internal}){
    const byId=new Map(exits.map(e=>[e.id,e]));
    $('boundary-title').textContent = internal ? '内部起终点 · 试跑推断' :
      entries.length+' 个候选入口 · '+exits.length+' 个候选出口';
    $('route-help').textContent = internal ?
      '没有可达的边界入口，暂从完整路段内部发车。默认使用一个推断终点，可多选轮流前往。' :
      '青色为入口，橙色为出口。每个入口默认 6 辆/分，车辆轮流前往所有勾选的可达出口。展开可多选，清空即停用该入口。' +
      (entries.some(e=>e.isolated) ? '孤立同段行程默认停用，可展开勾选。' : '');
    routeRows=entries.map(entry=>{
      const row=document.createElement('div'),label=document.createElement('button');
      const dest=document.createElement('details'),rate=document.createElement('input');
      label.type='button';
      label.textContent='入 R'+entry.link_id+' · '+entry.name+(entry.isolated?'（孤立同段）':'');
      const focus=()=>{
        const edge=preview.roads.flatMap(r=>r.edges).find(e=>e.id===entry.id);
        selected=edge?.points[0];
        paintResult();
      };
      label.onclick=focus;
      const summary=document.createElement('summary');
      dest.append(summary);
      function checkbox(text, checked) {
        const option=document.createElement('label'), input=document.createElement('input');
        input.type='checkbox';
        input.checked=checked;
        option.append(input,text);
        dest.append(option);
        return input;
      }
      const all=entry.reachable.length>1 ? checkbox('全选',false) : null;
      const choices=entry.reachable.map((id,index)=>{
        const out=byId.get(id);
        const input=checkbox('出 R'+out.link_id+' · '+out.name,!entry.isolated && (!internal || index===0));
        input.value=id;
        return input;
      });
      rate.type='number';rate.min=0;rate.max=60;rate.step=1;rate.value=6;
      rate.setAttribute('aria-label','R'+entry.link_id+' 每分钟车辆');
      function updateExits(){
        const checked=choices.filter(input=>input.checked);
        rate.disabled=!checked.length;
        if(all){
          all.checked=checked.length===choices.length;
          all.indeterminate=!!checked.length && !all.checked;
        }
        summary.textContent=!checked.length?'已停用':checked.length===1?
          '出 R'+byId.get(checked[0].value).link_id:'已选 '+checked.length+'/'+choices.length+' 个出口';
        summary.setAttribute('aria-label','入口 R'+entry.link_id+' 的出口，'+summary.textContent);
      }
      dest.onchange=event=>{
        if(event.target===all) for(const input of choices) input.checked=all.checked;
        updateExits();checkRoutes();focus();
      };
      updateExits();
      rate.oninput=()=>{checkRoutes();paintResult();};
      const unavailable=document.createElement('span');
      unavailable.textContent='没有可达出口';
      row.append(label,choices.length?dest:unavailable,rate);
      return {row,entry,choices,rate};
    });
    $('routes').replaceChildren(...routeRows.map(r=>r.row));
    checkRoutes();
  }

  function drawBoundaries(ctx,at){
    if(!preview.boundaries)return;
    const inlets=new Map(preview.boundaries.entries.map(e=>[e.id,e]));
    const outlets=new Map(preview.boundaries.exits.map(e=>[e.id,e]));
    const active=assignments().filter(r=>r.rate>0);
    const enabledEntries=new Set(active.map(r=>r.entry));
    const enabledExits=new Set(active.flatMap(r=>r.exits));
    ctx.save();
    for(const road of preview.roads)for(const edge of road.edges){
      const line=edge.points.map(at);
      for(const start of [true,false]){
        const tag=(start?inlets:outlets).get(edge.id);
        if(!tag || line.length<2)continue;
        const [x,y]=start?line[0]:line.at(-1);
        const [a,b]=start?line[1]:line.at(-2);
        const theta=Math.atan2(start?b-y:y-b,start?a-x:x-a);
        const enabled=(start?enabledEntries:enabledExits).has(edge.id);
        if (preview.boundaries.internal && !enabled) continue;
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
    if ($('form').reportValidity()) void perform(() => startDistrict(true));
  };
  $('start').onclick = () => perform(() => startDistrict(true));
  $('run').onclick = () => perform(() => startDistrict(false));

  async function startDistrict(quick) {
    if (pending || !frame || replayFrames) throw new Error('请等待沙盘就绪后再试。');
    if (quick && !['paused', 'stopped'].includes(frame.mode)) {
      throw new Error('请先暂停当前仿真，再试跑新选区。');
    }
    const seed = document.getElementById('seed');
    if (!seed.checkValidity()) throw new Error('请检查顶部随机种子。');
    const guard = {session_id:frame.session_id, expected_revision:frame.revision,
      seed:seed.value === '' ? 723 : seed.valueAsNumber};
    if (!preview && quick && !(await previewSelection(true))) return;
    if (!preview || !checkRoutes()) {
      throw new Error('没有有效的入口流量。请扩大选区、检查转向或调整下方出入口。');
    }
    const routes = assignments();
    for (const field of $('signal-list').querySelectorAll('input:enabled')) {
      if (!field.checkValidity()) {
        $('signals').open = true;
        field.reportValidity();
        throw new Error('请检查信号配时，绿灯为 5–300 秒，黄灯和全红为 1–30 秒。');
      }
    }
    const active = routes.filter(r => r.rate > 0).length;
    const total = preview.boundaries.entries.length;
    const originLabel = preview.boundaries.internal ? '内部起终点（试跑推断）' : '启用 ' + active + '/' + total + ' 个入口';
    const summary = preview.source + ' · ' + originLabel + ' · ' +
      routes.reduce((sum, r) => sum + r.rate, 0) + ' 辆/分';
    $('feedback').textContent = summary + '。正在编译并由独立引擎检查 60 步…';
    const job = await apiPost('/api/roadnet/neighborhood/compile',
      {preview_id:preview.preview_id, assignments:routes, signals:[...signalChanges.values()], seed:guard.seed}, 65000);
    if (pending) throw new Error('沙盘有其他操作，请稍后重试。');
    const ok = quick
      ? await command('run_neighborhood', {job_id:job.job_id, ...guard})
      : await command('load_job', {job_id:job.job_id, seed:guard.seed});
    if (!ok) throw new Error(document.getElementById('feedback').textContent || '载入失败，请重试。');
    $('feedback').textContent = quick ? summary + ' · 已开始试跑。' : '街区已载入，点击运行观察车辆。';
    leaveStudio();
    setDrawer('map', false);
    document.getElementById('live-controls').scrollIntoView({behavior:'smooth'});
  }

  function renderScreenshotReview() {
    $('image-review').hidden = !screenshot || preview.automatic || !preview.roads.length;
    if ($('image-review').hidden) return;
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
      detail: (road.tags?.highway ? '道路等级为' + typeNames.get(road.tags.highway) + '（' + road.tags.highway + '）。' : '') +
        cropDescription(road) + '道路 ' + (road.road_source ?? '原始数据') + '。层级 ' + road.layer + '（' + road.layer_source +
        '）。方向（' + road.direction_source + '）。' + road.edges.map(edge => (edge.sign === 1 ? '正向' : '反向') +
        ' ' + edge.lanes + ' 车道（' + edge.lane_source + '），' + Math.round(edge.speed_mps * 3.6) +
        ' km/h（' + edge.speed_source + '）').join('；')
    }));
    if ($('category').value === 'turns') return movements.map(move => ({
      label: move.source + ' → ' + move.target,
      detail: ({left: '左转', through: '直行', right: '右转'})[move.turn] + '（' + move.provenance + '）。' +
        (move.reason ?? (move.lane_rule ? (move.lane_rule === 'osm' ? 'OSM 标注' : '仿真规则') +
          ' · 车道 ' + move.lanes.join('、') + '（从左侧 0 起）' : '接入试跑。')), point: node(move.node)
    }));
    if ($('category').value === 'signals') return junctions.map(junction => ({
      label: '路口 ' + junction.id + ' · ' + junction.arms + ' 条路臂', point: junction.point,
      detail: (junction.signal.tagged ? '原始数据标注信号。' : '此节点无信号标注。') +
        (signalEnabled(junction) ? '已启用入口轮换，配时详见路口红绿灯。' : '无灯，按等待顺序避让冲突，可同时通过互不冲突的车道。')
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

  function signalEnabled(junction) {
    return signalChanges.get(junction.id)?.enabled ?? junction.signal.tagged;
  }

  function renderSignalEditor(data) {
    signalChanges.clear();
    const list = $('signal-list');
    list.replaceChildren();
    $('signals').hidden = !data.junctions.length;
    const summary = () => {
      const count = data.junctions.filter(signalEnabled).length;
      $('signal-summary').textContent = `路口红绿灯 · ${count}/${data.junctions.length} 已启用 · 手动补灯与配时`;
    };
    const links = new Map();
    for (const road of data.roads) {
      for (const edge of road.edges) links.set(edge.id, {id:links.size, name:road.name});
    }
    const incoming = new Map(data.junctions.map(j => [j.id, new Set()]));
    for (const move of data.movements) if (move.enabled) incoming.get(move.node)?.add(move.source);
    data.junctions.forEach((junction, index) => {
      const id = junction.id;
      const defaults = junction.signal;
      const sources = [...incoming.get(id)].filter(src => !defaults.approaches || defaults.approaches.includes(src))
        .sort((a,b) => links.get(a).id - links.get(b).id);
      const count = sources.length;
      const row = document.createElement('div'), locate = document.createElement('button');
      const label = document.createElement('label'), toggle = document.createElement('input');
      const total = document.createElement('output');
      locate.type = 'button';
      locate.textContent = '路口 '+index+' · '+id;
      locate.onclick = () => {
        selected = junction.point;
        paintResult();
        $('result-map').scrollIntoView({block:'nearest'});
      };
      toggle.type = 'checkbox'; toggle.checked = junction.signal.tagged && count > 0;
      toggle.disabled = !count;
      toggle.setAttribute('aria-label','路口 '+index+' 启用红绿灯');
      const nodes = junction.signal.tagged_nodes ?? [];
      label.append(toggle, !junction.signal.tagged ? '未标注 · 补灯' :
        nodes.length && !nodes.includes(id) ? '入口有标注' : '路口有标注');
      if (nodes.length) label.title = 'OSM 信号节点 '+nodes.join('、');
      row.append(locate,label);
      let plan = {green:sources.map(() => defaults.green), yellow:defaults.yellow, all_red:defaults.all_red};
      let editor;
      const update = changed => {
        const enabled = toggle.checked;
        if (enabled && !editor) {
          const labels = sources.map(src => {
            const link = links.get(src);
            return (link.name || '未命名道路') + ' · R' + link.id;
          });
          editor = signalTimingEditor('路口 ' + index, plan, labels, next => {
            plan = next;
            update(true);
          });
          row.append(editor.panel);
        }
        if (editor) {
          editor.panel.hidden = !enabled;
          for (const input of editor.panel.querySelectorAll('input')) input.disabled = !enabled;
        }
        total.hidden = enabled;
        total.textContent = count ? '未设灯' : '没有可用入口';
        if (changed) {
          const change = {id, enabled, green:plan.green[0], yellow:plan.yellow, all_red:plan.all_red};
          if (enabled) change.greens = Object.fromEntries(sources.map((src,i) => [src,plan.green[i]]));
          signalChanges.set(id,change);
          summary();
          if ($('category').value === 'signals') renderReport();
          selected = junction.point;
          paintResult();
        }
      };
      row.append(total);
      toggle.onchange = () => update(true);
      update(false);
      list.append(row);
    });
    summary();
  }

  function showPreview(data) {
    preview = data;
    $('edit-types').hidden = !data.road_type_counts || !Object.keys(data.road_type_counts).length;
    if (!$('edit-types').hidden) {
      const available = Object.keys(data.road_type_counts);
      const active = available.filter(key => data.road_types.includes(key));
      $('edit-types').textContent = '调整道路等级 · ' + (active.length === available.length
        ? '全部 ' + active.length + ' 类' : active.map(key => typeNames.get(key)).join('、'));
    }
    renderSignalEditor(data);
    showRoutes(data.boundaries);
    $('result').hidden = false;
    $('left-help').hidden = Boolean(screenshot);
    const directed = data.roads.reduce((count, road) => count + road.edges.length, 0);
    const named = data.junctions.filter(j => j.arms >= 3 && j.named_crossing).length;
    $('feedback').textContent = directed ? (data.boundaries.internal ? '已生成预览，使用推断的内部起终点。' : '已生成街区预览。') : '选区内没有完整的可用路段，请扩大选框或更换区域。';
    if (data.excluded_ramps?.length) $('feedback').textContent +=
      ' 已排除框内未接入所选道路的匝道（OSM）' + data.excluded_ramps.join('、') + '。';
    if (data.automatic && data.issues.some(issue => issue.kind === 'layer')) {
      $('feedback').textContent += ' 检测到疑似跨层道路，已单独识别。请用 OSM 核对桥隧和匝道。';
    }
    showCropKey('district', data.roads.filter(r=>r.completed?.length).length,
      data.roads.filter(r=>r.truncated).length);
    $('summary').textContent = [data.source, data.complete_edges ? '沿原路补全' : data.center_only === false ? '保留至边缘' : data.center_only ? '中心路网' : '',
      data.roads.length + ' 段道路（' + directed + ' 条有向路段）',
      data.junctions.length + ' 个连接节点', named ? named + ' 个具名道路交会点' : '',
      data.movements.filter(move => move.enabled).length + ' 个可用转向',
      data.attribution].filter(Boolean).join(' · ');
    renderReport();
    renderScreenshotReview();
    const pane = drawer.querySelector('.drawer-content');
    if (pane.clientHeight && $('result-map').getBoundingClientRect().bottom > pane.getBoundingClientRect().bottom) {
      pane.scrollTop += $('feedback').getBoundingClientRect().top - pane.getBoundingClientRect().top - 8;
    }
  }

  // Use the same lane order and OSM node coordinates as the running map.
  // The two preview modes differ only in the trimming at junction gates.
  const previewPaint=new WeakMap();
  function previewMarkings(data,after) {
    if (!previewPaint.has(data)) previewPaint.set(data,new Map());
    const cache=previewPaint.get(data);
    if (cache.has(after)) return cache.get(after);
    const nodes=new Map(data.junctions.map(j=>[j.id,{id:j.id,x:j.point[0],y:j.point[1]}]));
    const markings=new Map(),links=[];
    for (const road of data.roads) for (const edge of road.edges) {
      links.push({id:edge.id,lanes:edge.lanes,layer:road.layer,points:after?edge.gates:edge.points,
        start_junction:nodes.get(edge.source)?.id,end_junction:nodes.get(edge.target)?.id,
        osm:{turns:edge.lane_turns,lane_markings:road.tags?.lane_markings}});
      for (const c of road.crossings??[]) {
        if (!markings.has(c.node)) markings.set(c.node,{...c,links:[]});
        markings.get(c.node).links.push(edge.id);
      }
    }
    const g={lane_width:data.lane_width,directed_import:true,links,
      junctions:[...nodes.values()],crossings:[...markings.values()]};
    const paint=streetPaint(g,planMesh(g));
    cache.set(after,paint);
    return paint;
  }

  function paintResult() {
    if (!preview || $('result').hidden) return;
    const canvas = $('result-map'), ctx = canvas.getContext('2d');
    const {width, height} = prepareCanvas(canvas, ctx);
    const all = preview.roads.flatMap(road => road.points);
    const overlay = $('overlay').checked;
    $('after').disabled = overlay;
    $('legend').hidden = !overlay;
    if (!all.length && !preview.image_size && !preview.reference_size) return;
    const min = [Infinity, Infinity], max = [-Infinity, -Infinity];
    for (const point of all) for (let i = 0; i < 2; i++) {
      min[i] = Math.min(min[i], point[i]);
      max[i] = Math.max(max[i], point[i]);
    }
    const extent = preview.image_size ?? preview.reference_size;
    if (extent) for (let i=0; i<2; i++) {
      min[i] = Math.min(0, min[i]);
      max[i] = Math.max(max[i], extent[i]);
    }
    const scale = Math.min((width - 30) / Math.max(1, max[0] - min[0]), (height - 30) / Math.max(1, max[1] - min[1]));
    const at = ([x, y]) => [width / 2 + (x - (min[0] + max[0]) / 2) * scale,
                            height / 2 - (y - (min[1] + max[1]) / 2) * scale];
    junctionHits = preview.junctions.map(j=>at(j.point));
    if (preview.complete_edges) drawCropFrame(ctx, at, preview.reference_size);
    if (screenshot && preview.image_size) {
      const [x, y] = at([-.5, max[1] - .5]);
      const [l, t, r, b] = crop;
      ctx.globalAlpha = overlay ? .95 : .55;
      ctx.drawImage(screenshot.image, l, t, r - l, b - t, x, y, max[0] * scale, max[1] * scale);
      ctx.globalAlpha = 1;
    }
    if (overlay) {
      ctx.lineCap = ctx.lineJoin = 'round';
      ctx.strokeStyle = '#8898a3';
      ctx.lineWidth = 4;
      for (const path of preview.reference_paths ?? []) drawLine(ctx, path.map(at));
      previewHitPaths = preview.roads.map(road => ({id: road.way_id, segment:road, points: road.points.map(at)}));
      ctx.lineWidth = 2;
      previewHitPaths.forEach((path,i) => {
        const road = preview.roads[i];
        ctx.strokeStyle = road.truncated ? '#d0a0ff' : road.completed?.length ? '#54e0ba' : screenshot ? '#006ec9' : '#56c5ff';
        drawLine(ctx, path.points);
      });
      const heads = [];
      for (const node of preview.junctions) {
        if (signalEnabled(node)) {
          heads.push({point:at(node.point),cross:node.id});
          continue;
        }
        ctx.beginPath();
        ctx.arc(...at(node.point), 3, 0, 2 * Math.PI);
        ctx.fillStyle = '#ffa638';
        ctx.fill();
        ctx.strokeStyle = '#5b3815';
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      drawSignalHeads(ctx,heads,(preview.lane_width??10)*scale);
      if (selected) {
        ctx.beginPath();
        ctx.arc(...at(selected), 8, 0, 2 * Math.PI);
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#d54d48';
        ctx.stroke();
      }
      drawBoundaries(ctx,at);
      return;
    }
    const after = $('after').checked;
    const pixels=(preview.lane_width??10)*scale;
    const paint=!preview.image_size && pixels>=4 ? previewMarkings(preview,after) : null;
    const junctionPoints = new Map(), junctionLevels = new Map();
    previewHitPaths = [];
    const junctions = new Map(preview.junctions.map(j => [j.id, j]));
    ctx.lineCap = 'butt';
    ctx.lineJoin = 'round';
    const orderedRoads = preview.roads.slice().sort((a, b) => (+a.layer || 0) - (+b.layer || 0));
    for (const road of orderedRoads) {
      previewHitPaths.push({id: road.way_id, segment:road, points: road.points.map(at)});
      if (!road.edges.length) {
        ctx.strokeStyle = '#908376';
        ctx.lineWidth = 2;
        drawLine(ctx, road.points.map(at));
      }
      for (const edge of road.edges) {
        const baseline = after ? edge.gates ?? edge.points : edge.points;
        const line = baseline.map(at);
        const edgeWidth = (preview.lane_width ?? 10) * edge.lanes * scale;
        const outer = roadStripe(line, -edgeWidth);
        ctx.fillStyle = cropFill(road) ?? pavementColor(road,'#40586a');
        ctx.beginPath();
        ctx.moveTo(...line[0]);
        [...line.slice(1), ...outer.slice().reverse()].forEach(point => ctx.lineTo(...point));
        ctx.closePath();
        ctx.fill();
        ctx.strokeStyle = road.truncated ? '#d0a0ff' : road.completed?.length ? '#54e0ba' : '#a8c1d0';
        ctx.lineWidth = 1;
        drawLine(ctx, line);
        for (const mark of paint?.get(edge.id)??[]) {
          if (pixels<mark.min) continue;
          ctx.beginPath();
          for (const point of mark.points) ctx.lineTo(...at(point));
          ctx.closePath();
          ctx.fillStyle=roadCSS[mark.ink];
          ctx.fill();
        }
        for (const [key, index] of [[edge.source, 0], [edge.target, line.length - 1]]) {
          const junction = junctions.get(key);
          if (!junction) continue;
          if (!junctionPoints.has(key)) junctionPoints.set(key, []);
          junctionPoints.get(key).push(line[index], outer[index]);
          const level=Number(road.layer)||0;
          junctionLevels.set(key,Math.max(level,junctionLevels.get(key)??level));
        }
      }
    }
    for (const j of preview.junctions) {
      const point = at(j.point), edge = junctionPoints.get(j.id);
      if (edge?.length >= 3) {
        const outline = convexHull([...edge, point]);
        ctx.fillStyle = pavementColor(null,'#40586a',junctionLevels.get(j.id));
        ctx.beginPath();
        ctx.moveTo(...outline[0]);
        outline.slice(1).forEach(p => ctx.lineTo(...p));
        ctx.fill();
      }
    }
    // No live phase in the editor. Show the same housing with neutral lenses.
    const heads = [];
    for (const road of preview.roads) for (const edge of road.edges) {
      const junction = junctions.get(edge.target);
      if (!junction || !signalEnabled(junction) ||
          (junction.signal.approaches && !junction.signal.approaches.includes(edge.id))) continue;
      const line = (after ? edge.gates ?? edge.points : edge.points).map(at);
      heads.push({point:roadStripe(line,-pixels*edge.lanes/2).at(-1),cross:junction.id});
    }
    drawSignalHeads(ctx,heads,pixels);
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
    const junctionIndex = junctionHits.findIndex(([px,py])=>Math.hypot(x-px,y-py) <= 7);
    if (junctionIndex >= 0) {
      selected = preview.junctions[junctionIndex].point;
      $('signals').open = true;
      const row = $('signal-list').children[junctionIndex];
      row.querySelector('button').focus({preventScroll:true});
      row.scrollIntoView({block:'nearest'});
      paintResult();
      return;
    }
    let closest, distance = 12;
    for (const road of previewHitPaths) {
      for (let i = 1; i < road.points.length; i++) {
        const [ax, ay] = road.points[i - 1], [bx, by] = road.points[i];
        const dx = bx - ax, dy = by - ay, length2 = dx * dx + dy * dy;
        const t = length2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / length2)) : 0;
        const candidate = Math.hypot(x - ax - t * dx, y - ay - t * dy);
        if (candidate < distance) {
          closest = road;
          distance = candidate;
        }
      }
    }
    if (closest === undefined) return;
    if (screenshot && !preview.automatic) {
      $('image-review').open = true;
      $('review-road').value = closest.id;
      $('review-road').onchange();
    }
    $('category').value = 'roads';
    renderReport();
    const index = preview.roads.indexOf(closest.segment);
    $('items').children[index]?.firstElementChild.click();
  };
  $('category').onchange = renderReport;
  $('after').onchange = paintResult;
  $('overlay').onchange = paintResult;
  new ResizeObserver(paintResult).observe($('result-map'));
  new ResizeObserver(() => {
    if (!map.clientWidth || !map.clientHeight) return;
    if (!screenshot) {
      const [l,t,r,b] = viewportPosition();
      if (needsFit || l<20 || t<20 || r>map.clientWidth-20 || b>map.clientHeight-20) {
        fitView();
        return;
      }
    }
    paintMap();
  }).observe(map);
  fit(campus);
})();
