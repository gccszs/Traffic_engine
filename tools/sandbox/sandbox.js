const element = id => document.getElementById(id);
const map = element('map');
const ctx = map.getContext('2d');
const trend = element('trend');
const trendCtx = trend.getContext('2d');
const statusLabels = {stopped: '已停止', paused: '已暂停', running: '运行中', error: '引擎异常'};
const stageLabels = {legacy: '固定配时', green: '绿灯', yellow: '黄灯', all_red: '全红', initial_hold: '切换前保留绿灯'};
const colors = {G: '绿灯', Y: '黄灯', R: '红灯'};
const actionLabels = {load: '载入场景', load_job: '载入编译场景', run: '运行', pause: '暂停', step: '单步', stop: '停止', rate: '调整速率', model: '切换模型', demand: '调整入口需求', phase: '请求相位', policy: '切换策略', policy_phase: '策略请求相位', policy_hold: '策略保持当前相位', error: '引擎异常'};
const replayElement = element('replay-data');
const replayData = replayElement ? JSON.parse(replayElement.textContent) : null;
const replayFrames = replayData?.frames;
const vehicleArt = ['car-blue', 'car-gray', 'car-orange'].map(name => {
  const source = replayData ? replayData.asset_urls?.[name] : `/assets/${name}.webp`;
  if (!source) return null;
  const image = new Image();
  image.onload = drawMap;
  image.src = source;
  return image;
});
let vehiclePoses = new Map();
let observations = [];
let frame;
let pending = false;
let online = false;
let selection;
let hitTargets = [];
let signalKey;
let originKey;
let viewport = {zoom: 1, x: 0, y: 0};
let drag;
let suppressClick = false;

function feedback(message) {
  element('feedback').textContent = message;
  element('feedback').hidden = !message;
}

async function readResponse(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function acceptFrame(value) {
  if (frame && value.revision < frame.revision) return;
  if (!frame || frame.scenario !== value.scenario || value.state?.step < frame.state?.step ||
      (!frame.state && value.state)) {
    viewport = {zoom: 1, x: 0, y: 0};
    observations = [];
    vehiclePoses.clear();
  }
  updateVehiclePoses(value);
  if (value.state) addObservation(observations, value);
  frame = value;
  render();
}

function addObservation(samples, value) {
  const {state, metrics} = value;
  const sample = {step: state.step, active: state.active_vehicles, stationary: metrics.stationary};
  if (samples.at(-1)?.step === sample.step) samples[samples.length - 1] = sample;
  else samples.push(sample);
  if (samples.length > 90) samples.shift();
}

function linkHeading(vehicle, links) {
  const points = links.get(vehicle.link_id)?.points ?? [];
  let nearest = Infinity;
  let heading;
  for (let i = 1; i < points.length; i++) {
    const [x0, y0] = points[i - 1], [x1, y1] = points[i];
    if (x0 === x1 && y0 === y1) continue;
    const distance = segmentDistance(vehicle.x, vehicle.y, points[i - 1], points[i]);
    if (distance >= nearest) continue;
    nearest = distance;
    heading = Math.atan2(y0 - y1, x1 - x0);
  }
  return heading;
}

function updateVehiclePoses(value) {
  const next = new Map();
  const links = new Map((value.geometry?.links ?? []).map(link => [link.id, link]));
  for (const vehicle of value.state?.vehicles ?? []) {
    if (!Number.isFinite(vehicle.x) || !Number.isFinite(vehicle.y)) continue;
    const previous = vehiclePoses.get(vehicle.id);
    const dx = vehicle.x - previous?.x;
    const dy = previous?.y - vehicle.y;
    const moved = Math.hypot(dx, dy) > .01;
    const direction = linkHeading(vehicle, links);
    const heading = vehicle.in_cross
      ? (moved ? Math.atan2(dy, dx) : previous?.heading ?? direction)
      : (direction ?? (moved ? Math.atan2(dy, dx) : previous?.heading));
    next.set(vehicle.id, {x: vehicle.x, y: vehicle.y, heading: heading ?? 0});
  }
  vehiclePoses = next;
}

async function command(action, data = {}) {
  if (pending) return;
  pending = true;
  feedback('');
  renderControls();
  try {
    const result = await readResponse(await fetch('/api/command', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action, ...data}), signal: AbortSignal.timeout(30000),
    }));
    if (action === 'load' || action === 'load_job' || action === 'stop') selection = undefined;
    online = true;
    acceptFrame(result);
    return true;
  } catch (error) {
    feedback(error.message);
  } finally {
    pending = false;
    renderControls();
  }
}

async function poll() {
  try {
    if (!pending) {
      const previousOnline = online;
      const result = await readResponse(await fetch('/api/state', {signal: AbortSignal.timeout(20000)}));
      if (!pending) {
        online = true;
        if (!previousOnline) frame = undefined;
        if (frame?.revision !== result.revision) acceptFrame(result);
      }
    }
  } catch {
    online = false;
    renderControls();
  } finally {
    setTimeout(poll, 120);
  }
}

function renderControls() {
  const status = replayFrames ? '离线回放' : online ? statusLabels[frame?.mode] : '等待连接';
  if (element('status').textContent !== status) element('status').textContent = status;
  element('status').dataset.mode = replayFrames ? 'replay' : online ? frame?.mode ?? '' : 'offline';
  const running = frame?.mode === 'running';
  const loaded = !replayFrames && online && Boolean(frame?.state) && frame.mode !== 'error';
  element('load').disabled = pending || !online;
  element('run').disabled = pending || !loaded || running;
  element('pause').disabled = pending || !loaded || !running;
  element('step').disabled = pending || !loaded || running;
  element('stop').disabled = pending || !online || frame?.mode === 'stopped';
  element('model').disabled = pending || !loaded;
  element('policy').disabled = pending || !loaded;
  element('apply-demand').disabled = pending || !loaded || running;
  if (frame?.provider_available && !element('policy').querySelector('[value="jev"]')) {
    element('policy').append(new Option('Jev', 'jev'));
  }
  element('rate').disabled = pending || !online;
  const canExport = online && (Boolean(frame?.state) || frame?.events.some(event => event.action === 'stop' && event.id > 1));
  element('export').setAttribute('aria-disabled', String(!canExport));
  element('export').tabIndex = canExport ? 0 : -1;
  element('export-data').setAttribute('aria-disabled', String(!canExport));
  element('export-data').tabIndex = canExport ? 0 : -1;
  element('observation-form').querySelector('button').disabled = !canExport;
  if (frame?.state) element('model').value = frame.state.following_model;
  if (frame) element('rate').value = frame.rate;
  if (frame) element('policy').value = frame.policy;
  document.querySelectorAll('[data-phase]').forEach(button => {
    button.disabled = pending || !loaded || running || button.dataset.available === 'false';
  });
}

function setOriginRate() {
  const id = Number(element('origin').value);
  const origin = frame?.state?.editable_origins.find(item => item.link_id === id);
  element('demand-rate').value = origin?.vehicles_per_minute ?? '';
}

function renderDemand() {
  const origins = frame.state?.editable_origins ?? [];
  element('demand-form').hidden = !origins.length;
  element('demand-hint').textContent = !origins.length ? '场景推进一仿真步后可查看入口。' :
    '暂停后可修改到达率，下一仿真步采用新值。';
  const key = JSON.stringify([frame.scenario, origins]);
  if (key === originKey) return;
  originKey = key;
  const picker = element('origin');
  const selected = picker.value;
  picker.replaceChildren(...origins.map(origin => {
    const label = frame.geometry.links.find(link => link.id === origin.link_id)?.label;
    return new Option(label || `道路 ${origin.link_id}`, origin.link_id);
  }));
  if (origins.some(origin => String(origin.link_id) === selected)) picker.value = selected;
  setOriginRate();
}

function renderSignals() {
  const signalData = JSON.stringify(frame.signals);
  if (signalKey === signalData) return;
  signalKey = signalData;
  const container = element('signals');
  container.replaceChildren();
  if (!frame.signals.length) {
    const empty = document.createElement('p');
    empty.textContent = '当前场景没有活动信号控制器。';
    container.append(empty);
  }
  for (const junction of frame.signals) {
    const text = document.createElement('p');
    const target = junction.target_phase >= 0 ? ` · 目标 ${junction.target_phase}` : '';
    text.textContent = `路口 ${junction.cross_id} · ${stageLabels[junction.stage] ?? junction.stage}${target}`;
    const phases = document.createElement('div');
    phases.className = 'phases';
    for (const phase of junction.phases) {
      const button = document.createElement('button');
      const dot = document.createElement('span');
      dot.className = `phase-dot phase-${phase.color}`;
      button.append(dot, `相位 ${phase.id}`);
      button.setAttribute('aria-label', `请求相位 ${phase.id}，当前${colors[phase.color] ?? phase.color}`);
      button.dataset.phase = phase.id;
      button.dataset.available = junction.actions.includes(phase.id);
      button.onclick = () => command('phase', {
        cross_id: junction.cross_id, phase_id: phase.id, expected_step: frame.state.step,
      });
      phases.append(button);
    }
    container.append(text, phases);
  }
}

function renderSelection() {
  const detail = element('selection');
  if (!selection) {
    detail.textContent = '点击地图上的车辆、道路或路口。';
  } else if (selection.kind === 'vehicle') {
    const vehicle = frame?.state?.vehicles.find(item => item.id === selection.id);
    const position = vehicle?.in_cross ? `路口 ${vehicle.cross_id}，通道 ${vehicle.cross_lane_id}` :
      `道路 ${vehicle?.link_id}，车道 ${vehicle?.lane_id}`;
    detail.textContent = vehicle ? `车辆 ${vehicle.id} · ${position} · 速度 ${vehicle.speed.toFixed(1)}（引擎单位）` :
      `车辆 ${selection.id} 已离开当前路网。`;
  } else if (selection.kind === 'link') {
    const link = frame?.geometry?.links.find(item => item.id === selection.id);
    detail.textContent = link ? `道路 ${link.id} · ${link.label} · ${link.lanes} 条车道` : '道路已切换。';
  } else {
    detail.textContent = `路口 ${selection.id} · 相位状态见信号控制。`;
  }
}

function render() {
  const {state, metrics, events} = frame;
  element('tick').textContent = state?.step ?? '—';
  element('active').textContent = state?.active_vehicles ?? '—';
  element('stationary').textContent = state ? metrics.stationary : '—';
  element('speed').textContent = state?.active_vehicles ? metrics.mean_speed.toFixed(1) : '—';
  element('queue').textContent = state ? metrics.approach_queue : '—';
  element('generated').textContent = state ? metrics.generated ?? state.generated_vehicles ?? '—' : '—';
  element('exited').textContent = state ? metrics.exited : '—';
  element('flow').textContent = state && metrics.exit_rate_per_minute != null ? metrics.exit_rate_per_minute.toFixed(1) : '—';
  element('delay').textContent = state ? metrics.stopped_vehicle_steps : '—';
  element('conservation').textContent = state ? metrics.conservation_gap ?? '—' : '—';
  element('map-count').textContent = frame.geometry
    ? `${frame.geometry.links.length} 条路段 · ${frame.geometry.junctions.length} 个路口` : '';
  element('map-message').hidden = Boolean(state);
  if (frame.error) feedback(frame.error);
  renderSignals();
  renderDemand();
  renderControls();
  element('events').replaceChildren(...events.slice().reverse().map(event => {
    const row = document.createElement('li');
    const step = event.step == null ? '' : ` · 第 ${event.step} 步`;
    const receipt = event.receipt ? ` · 指令 ${event.receipt.command_id} 已接受` : '';
    row.textContent = `${actionLabels[event.action] ?? event.action}${step}${receipt}${event.message ? ` · ${event.message}` : ''}`;
    return row;
  }));
  renderSelection();
  drawMap();
  drawTrend();
}

function prepareCanvas(canvas, context) {
  const {width, height} = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);
  return {width, height};
}

function drawTrend() {
  const {width, height} = prepareCanvas(trend, trendCtx);
  element('trend-empty').hidden = observations.length > 0;
  if (!observations.length || width <= 52 || height <= 28) {
    element('trend-range').textContent = '';
    return;
  }
  const first = observations[0].step;
  const last = observations.at(-1).step;
  element('trend-range').textContent = `仿真步 ${first}–${last} · ${observations.length} 个观测帧`;
  const maximum = Math.ceil(Math.max(...observations.map(sample => sample.active), 4) / 4) * 4;
  const left = 41, right = width - 16, top = 8, bottom = height - 12;
  trendCtx.font = '11px "Segoe UI", sans-serif';
  trendCtx.textAlign = 'right';
  trendCtx.textBaseline = 'middle';
  for (let line = 0; line <= 4; line++) {
    const y = bottom - line * (bottom - top) / 4;
    trendCtx.beginPath();
    trendCtx.moveTo(left, y);
    trendCtx.lineTo(right, y);
    trendCtx.strokeStyle = '#304256';
    trendCtx.stroke();
    trendCtx.fillStyle = '#a2b7ca';
    trendCtx.fillText(String(line * maximum / 4), left - 6, y);
  }
  for (const [key, color] of [['active', '#6bc4ff'], ['stationary', '#ffd070']]) {
    const points = observations.map(sample => [
      left + (sample.step - first) * (right - left) / Math.max(last - first, 1),
      bottom - (sample[key] ?? 0) * (bottom - top) / maximum,
    ]);
    trendCtx.beginPath();
    trendCtx.moveTo(...points[0]);
    for (const point of points.slice(1)) trendCtx.lineTo(...point);
    trendCtx.strokeStyle = color;
    trendCtx.lineWidth = 2;
    trendCtx.stroke();
    trendCtx.beginPath();
    trendCtx.arc(...points.at(-1), 3, 0, 2 * Math.PI);
    trendCtx.fillStyle = color;
    trendCtx.fill();
  }
}

function stroke(points, width, color, dash = []) {
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  points.slice(1).forEach(point => ctx.lineTo(...point));
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dash);
  ctx.stroke();
}

function circle(x, y, radius, color) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.fillStyle = color;
  ctx.fill();
}

function roadKey(points) {
  const ends = [points[0].join(','), points.at(-1).join(',')];
  return ends.sort().join('|');
}

function drawVehicle(vehicle, center, selected) {
  const pose = vehiclePoses.get(vehicle.id);
  const index = Math.abs(Number(vehicle.id)) % vehicleArt.length;
  const image = vehicleArt[index];
  const length = 18 * Math.sqrt(Math.min(5, Math.max(.75, viewport.zoom)));
  const width = length / 2;
  const stopped = vehicle.speed === 0;
  ctx.save();
  ctx.translate(...center);
  ctx.rotate(pose?.heading ?? 0);
  if (selected || stopped) {
    ctx.beginPath();
    ctx.roundRect(-length / 2 - 2, -width / 2 - 2, length + 4, width + 4, 3);
    ctx.strokeStyle = selected ? '#fff' : '#ffd070';
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
  if (image?.complete && image.naturalWidth) {
    ctx.drawImage(image, -length / 2, -width / 2, length, width);
  } else {
    ctx.beginPath();
    ctx.roundRect(-length / 2, -width / 2, length, width, 3);
    ctx.fillStyle = ['#6bc4ff', '#bbc7d0', '#f4a365'][index] ?? '#6bc4ff';
    ctx.fill();
    ctx.fillStyle = '#28425a';
    ctx.fillRect(-length * .24, -width * .34, length * .5, width * .68);
    ctx.fillStyle = '#dbe8f1';
    ctx.fillRect(length * .29, -width * .16, length * .08, width * .32);
    ctx.fillStyle = '#ea6a62';
    ctx.fillRect(-length * .43, -width * .22, length * .08, width * .44);
  }
  ctx.restore();
  hitTargets.push({kind: 'vehicle', id: vehicle.id, center, radius: length / 2 + 2});
}

function drawMap() {
  const {width, height} = prepareCanvas(map, ctx);
  hitTargets = [];
  for (let x = 20; x < width; x += 24) {
    for (let y = 20; y < height; y += 24) circle(x, y, .8, '#2a4053');
  }
  if (!frame?.state || !frame.geometry?.links.length) return;
  const {junctions} = frame.geometry;
  const links = frame.geometry.links.filter(link => link.points.length >= 2);
  if (!links.length) return;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const link of links) {
    for (const [x, y] of link.points) {
      minX = Math.min(minX, x);
      maxX = Math.max(maxX, x);
      minY = Math.min(minY, y);
      maxY = Math.max(maxY, y);
    }
  }
  const scale = viewport.zoom * Math.min(Math.max(1, width - 84) / Math.max(maxX - minX, 1),
                                         Math.max(1, height - 84) / Math.max(maxY - minY, 1));
  const at = (x, y) => [width / 2 + viewport.x + (x - (minX + maxX) / 2) * scale,
                         height / 2 + viewport.y - (y - (minY + maxY) / 2) * scale];
  const selected = (kind, id) => selection?.kind === kind && selection.id === id;
  const roadCounts = new Map();
  for (const link of links) {
    const key = roadKey(link.points);
    roadCounts.set(key, (roadCounts.get(key) ?? 0) + 1);
  }
  ctx.lineJoin = 'round';
  for (const link of links) {
    let line = link.points.map(point => at(...point));
    let roadWidth = 16 + 6 * link.lanes;
    if (roadCounts.get(roadKey(link.points)) === 2 && line.length === 2) {
      roadWidth /= 2;
      const dx = line[1][0] - line[0][0], dy = line[1][1] - line[0][1];
      const length = Math.hypot(dx, dy);
      if (length) line = line.map(([x, y]) => [x + dy * roadWidth / (2 * length), y - dx * roadWidth / (2 * length)]);
    }
    stroke(line, roadWidth + 6, '#101821');
    stroke(line, roadWidth + 2, selected('link', link.id) ? '#6bc4ff' : '#7c8d99');
    stroke(line, roadWidth, '#344453');
    if (link.lanes > 1) stroke(line, 1, '#a0aebb', [8, 9]);
    hitTargets.push({kind: 'link', id: link.id, line, radius: roadWidth / 2});
  }
  for (const junction of junctions) {
    const center = at(junction.x, junction.y);
    const radius = Math.max(16, junction.radius * scale);
    if (selected('junction', junction.id)) circle(...center, radius + 2, '#6bc4ff');
    circle(...center, radius, '#344453');
    hitTargets.push({kind: 'junction', id: junction.id, center, radius});
  }
  const lightColors = {G: '#a7ed6a', Y: '#ffd070', R: '#ff6e6d'};
  for (const signal of frame.signals) {
    for (const phase of signal.phases) {
      for (const approach of phase.approaches) {
        const point = at(approach.x, approach.y);
        circle(...point, 5, '#102225');
        circle(...point, 3.5, lightColors[phase.color] ?? '#a9a9a9');
      }
    }
  }
  for (const vehicle of frame.state.vehicles) {
    if (!Number.isFinite(vehicle.x) || !Number.isFinite(vehicle.y)) continue;
    const center = at(vehicle.x, vehicle.y);
    drawVehicle(vehicle, center, selected('vehicle', vehicle.id));
  }
}

function segmentDistance(x, y, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const length2 = dx * dx + dy * dy;
  const t = length2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / length2)) : 0;
  return Math.hypot(x - a[0] - t * dx, y - a[1] - t * dy);
}

map.addEventListener('click', event => {
  if (suppressClick) return;
  const x = event.offsetX, y = event.offsetY;
  selection = hitTargets.findLast(target => target.center ?
    Math.hypot(x - target.center[0], y - target.center[1]) <= target.radius :
    target.line.slice(1).some((point, index) => segmentDistance(x, y, target.line[index], point) <= target.radius));
  renderSelection();
  drawMap();
});
map.addEventListener('pointerdown', event => {
  if (event.button !== 0) return;
  suppressClick = false;
  drag = {x: event.clientX, y: event.clientY, mapX: viewport.x, mapY: viewport.y};
  map.setPointerCapture(event.pointerId);
});
map.addEventListener('pointermove', event => {
  if (!drag) return;
  const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
  if (Math.hypot(dx, dy) < 4 && !suppressClick) return;
  suppressClick = true;
  viewport.x = drag.mapX + dx;
  viewport.y = drag.mapY + dy;
  drawMap();
});
for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  map.addEventListener(event, () => { drag = undefined; });
}
map.addEventListener('wheel', event => {
  if (!frame?.state) return;
  event.preventDefault();
  const zoom = Math.min(8, Math.max(.5, viewport.zoom * Math.exp(-event.deltaY * .001)));
  const ratio = zoom / viewport.zoom;
  const dx = event.offsetX - map.clientWidth / 2;
  const dy = event.offsetY - map.clientHeight / 2;
  viewport = {zoom, x: dx - (dx - viewport.x) * ratio, y: dy - (dy - viewport.y) * ratio};
  drawMap();
}, {passive: false});

new ResizeObserver(drawMap).observe(map);
new ResizeObserver(drawTrend).observe(trend);
element('fit-map').onclick = () => { viewport = {zoom: 1, x: 0, y: 0}; drawMap(); };
element('load').onclick = () => {
  const seedInput = element('seed');
  if (!seedInput.reportValidity()) return;
  const data = {scenario: element('scenario').value};
  if (seedInput.value !== '') data.seed = seedInput.valueAsNumber;
  command('load', data);
};
for (const action of ['run', 'pause', 'stop']) element(action).onclick = () => command(action);
element('step').onclick = () => command('step', {count: 1});
element('rate').onchange = event => command('rate', {rate: Number(event.target.value)});
element('model').onchange = event => command('model', {model: event.target.value});
element('policy').onchange = event => command('policy', {policy: event.target.value});
element('origin').onchange = setOriginRate;
element('demand-form').onsubmit = event => {
  event.preventDefault();
  command('demand', {link_id: Number(element('origin').value),
                     vehicles_per_minute: element('demand-rate').valueAsNumber,
                     expected_step: frame.state.step});
};

async function apiPost(path, data, timeout = 30000) {
  return readResponse(await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data), signal: AbortSignal.timeout(timeout),
  }));
}

function setupObservationExport() {
  const kind = element('observation-kind');
  kind.onchange = () => { element('observation-id-row').hidden = kind.value === 'metrics'; };
  element('observation-form').onsubmit = event => {
    event.preventDefault();
    const start = element('observation-from');
    const end = element('observation-to');
    const id = element('observation-id');
    if (start.value !== '' && end.value !== '' && end.valueAsNumber < start.valueAsNumber) {
      feedback('结束步必须大于或等于起始步。');
      return;
    }
    feedback('');
    const params = new URLSearchParams({kind: kind.value});
    if (start.value !== '') params.set('from_step', start.value);
    if (end.value !== '') params.set('to_step', end.value);
    if (kind.value !== 'metrics' && id.value !== '') params.set('id', id.value);
    const link = document.createElement('a');
    link.href = '/api/observations.csv?' + params.toString();
    link.download = `traffic-${kind.value}.csv`;
    link.click();
  };
}

function setupRoadnetImport() {
  const form = element('import-form');
  const file = element('import-file');
  const load = element('import-load');
  const message = element('import-feedback');
  const inspect = form.querySelector('button');
  let jobId;
  file.onchange = () => {
    jobId = undefined;
    load.hidden = true;
    message.textContent = '';
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const source = file.files[0];
    if (!source || inspect.disabled) return;
    jobId = undefined;
    load.hidden = true;
    inspect.disabled = file.disabled = true;
    message.textContent = '正在检查路网…';
    try {
      if (source.size > 4 * 1024 * 1024) throw new Error('路网文件须小于或等于 4 MiB。');
      const bytes = new Uint8Array(await source.arrayBuffer());
      const chunks = [];
      for (let offset = 0; offset < bytes.length; offset += 8192) {
        chunks.push(String.fromCharCode(...bytes.subarray(offset, offset + 8192)));
      }
      const result = await apiPost('/api/roadnet/inspect', {data_base64: btoa(chunks.join(''))});
      if (result.status === 'compiled') {
        jobId = result.job.job_id;
        load.hidden = false;
        message.textContent = '路网已通过检查并编译，可载入当前沙盘。';
      } else if (result.status === 'preview') {
        message.textContent = `已读取 ${result.map.links.length} 条路段和 ${result.map.nodes.length} 个节点。此地图需要匹配的 OD 配置才能运行。`;
      } else {
        message.textContent = result.issues.map(issue => issue.message).join('；');
      }
    } catch (error) {
      message.textContent = error.message;
    } finally {
      inspect.disabled = file.disabled = false;
    }
  };
  load.onclick = async () => {
    if (!jobId || pending) return;
    load.disabled = true;
    try {
      if (await command('load_job', {job_id: jobId})) {
        element('live-controls').scrollIntoView({behavior: 'smooth'});
      } else {
        message.textContent = element('feedback').textContent;
      }
    } finally {
      load.disabled = false;
    }
  };
}

function setupExperimentAgent() {
  const draftEditor = element('agent-draft');
  const preview = element('agent-preview');
  const confirm = element('agent-confirm');
  const variant = element('agent-variant');
  const seed = element('agent-seed');
  const message = element('agent-feedback');
  const errors = element('agent-errors');
  const download = element('agent-download');
  const controls = Array.from(document.querySelectorAll('#experiment-panel button, #experiment-panel input, #experiment-panel select, #experiment-panel textarea'));
  let locked = false;
  let validatedDraft;

  function renderAgentControls() {
    for (const control of controls) control.disabled = locked;
    download.disabled = locked || !validatedDraft;
  }

  function setDraft(draft) {
    validatedDraft = draft;
    preview.hidden = !draft;
    confirm.checked = false;
    if (!draft) return;
    draftEditor.value = JSON.stringify(draft, null, 2);
    variant.replaceChildren(...draft.variants.map(item => new Option(
      `${item.id} · ${item.model} / ${item.policy} · 需求 ×${item.demand_scale}`, item.id)));
    seed.replaceChildren(...draft.seeds.map(item => new Option(String(item), item)));
    element('agent-summary').textContent = `${draft.title} · ${draft.duration_steps} 仿真步`;
  }

  function reportStatus(data) {
    element('agent-status').textContent = data.configured ? '模型已配置' : '待配置模型';
    if (data.configuration_error) message.textContent = '模型配置不完整，请核对 API 地址、模型名称和 API Key。';
  }

  function showResult(data) {
    const ready = data.status === 'ready_for_review';
    if (ready) setDraft(data.draft);
    message.textContent = ready ? '校验通过，可确认载入或继续修改。' : '请检查模型设置或实验方案。';
    const details = Array.isArray(data.errors) ? data.errors : [];
    errors.hidden = !details.length;
    errors.replaceChildren(...details.map(detail => {
      const item = document.createElement('li');
      item.textContent = detail;
      return item;
    }));
  }

  function onSubmit(action) {
    return async event => {
      event.preventDefault();
      if (locked) return;
      locked = true;
      renderAgentControls();
      message.textContent = '处理中…';
      errors.hidden = true;
      try {
        await action();
      } catch (error) {
        message.textContent = error.message;
      } finally {
        locked = false;
        renderAgentControls();
      }
    };
  }

  function readDraft() {
    try {
      return JSON.parse(draftEditor.value);
    } catch {
      throw new Error('实验方案 JSON 格式有误。');
    }
  }

  draftEditor.oninput = () => {
    setDraft(undefined);
    renderAgentControls();
  };
  element('agent-config').onsubmit = onSubmit(async () => {
    const key = element('agent-key');
    const data = await apiPost('/api/ai/config', {
      endpoint: element('agent-endpoint').value.trim(),
      model: element('agent-model').value.trim(), api_key: key.value,
    });
    key.value = '';
    message.textContent = '模型设置已保存到当前会话。';
    reportStatus(data);
  });
  element('agent-request').onsubmit = onSubmit(async () => {
    const request = {prompt: element('agent-prompt').value.trim()};
    if (draftEditor.value.trim()) request.draft = readDraft();
    showResult(await apiPost('/api/ai/suggest', request, 120000));
  });
  element('agent-review').onsubmit = onSubmit(async () => {
    setDraft(undefined);
    showResult(await apiPost('/api/ai/validate', {draft: readDraft()}));
  });
  element('agent-preview').onsubmit = onSubmit(async () => {
    if (!validatedDraft || !confirm.checked || pending) {
      throw new Error('确认当前方案并等待沙盘操作完成。');
    }
    pending = true;
    renderControls();
    try {
      const result = await apiPost('/api/ai/prepare', {
        draft: validatedDraft, variant_id: variant.value, seed: Number(seed.value), confirmed: true,
      });
      online = true;
      selection = undefined;
      acceptFrame(result);
      confirm.checked = false;
      message.textContent = '实验已载入。可在沙盘中运行或单步推进。';
      element('live-controls').scrollIntoView({behavior: 'smooth'});
    } finally {
      pending = false;
      renderControls();
    }
  });
  download.onclick = () => {
    const blob = new Blob([JSON.stringify(validatedDraft, null, 2) + '\n'], {type: 'application/json'});
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'traffic-experiment.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  fetch('/api/ai/status', {signal: AbortSignal.timeout(10000)}).then(readResponse).then(reportStatus)
    .catch(() => { element('agent-status').textContent = '模型设置暂不可用'; });
}

if (replayFrames) {
  element('live-controls').hidden = true;
  element('demand-panel').hidden = true;
  element('experiment-panel').hidden = true;
  element('import-panel').hidden = true;
  element('observation-panel').hidden = true;
  element('replay-controls').hidden = false;
  const timeline = element('timeline');
  const play = element('replay-play');
  let timer;
  const show = () => {
    const index = Number(timeline.value);
    frame = replayFrames[index];
    if (!frame) return;
    const start = Math.max(0, index - 89);
    observations = [];
    vehiclePoses.clear();
    const previous = replayFrames[index - 1];
    if (previous?.state) updateVehiclePoses(previous);
    updateVehiclePoses(frame);
    for (const sample of replayFrames.slice(start, index + 1)) {
      if (sample.state) addObservation(observations, sample);
    }
    timeline.setAttribute('aria-valuetext', String(frame.state.step));
    render();
  };
  timeline.max = replayFrames.length - 1;
  timeline.oninput = show;
  play.onclick = () => {
    if (timer) {
      clearInterval(timer);
      timer = undefined;
      play.textContent = '播放';
      return;
    }
    if (timeline.value === timeline.max) timeline.value = 0;
    show();
    play.textContent = '暂停';
    timer = setInterval(() => {
      if (timeline.value === timeline.max) { play.onclick(); return; }
      timeline.stepUp();
      show();
    }, 250);
  };
  show();
} else {
  setupExperimentAgent();
  setupRoadnetImport();
  setupObservationExport();
  fetch('/api/scenarios', {signal: AbortSignal.timeout(10000)}).then(readResponse).then(({legacy}) => {
    if (!legacy?.length) return;
    const group = document.createElement('optgroup');
    group.label = '旧版教学实验场景';
    for (const item of legacy) group.append(new Option(item.title, `legacy-${item.id}`));
    element('scenario').append(group);
  }).catch(() => {});
  renderControls();
  poll();
}
