const element = id => document.getElementById(id);
const map = element('map');
const ctx = map.getContext('2d');
const trend = element('trend');
const trendCtx = trend.getContext('2d');
const statusLabels = {stopped: '已停止', paused: '已暂停', running: '运行中', error: '引擎异常'};
const stageLabels = {legacy: '固定配时', green: '绿灯', yellow: '黄灯', all_red: '全红', initial_hold: '切换前保留绿灯'};
const colors = {G: '绿灯', Y: '黄灯', R: '红灯'};
const actionLabels = {move_vehicle: '摆放车辆', load: '载入场景', load_job: '载入编译场景', run: '运行', pause: '暂停', step: '单步', stop: '停止', rate: '调整速率', model: '切换模型', demand: '调整入口需求', phase: '请求相位', policy: '切换策略', policy_phase: '策略请求相位', policy_hold: '策略保持当前相位', error: '引擎异常'};
const replayElement = element('replay-data');
const replayData = replayElement ? JSON.parse(replayElement.textContent) : null;
const replayFrames = replayData?.frames;
if (replayFrames) element('vehicle-drag-hint').hidden = true;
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
let observationEpoch = 0;
let frame;
let pending = false;
let online = false;
let selection;
let hitTargets = [];
let signalKey;
let originKey;
let viewport = {zoom: 1, x: 0, y: 0};
let drag;
let mapProjection;
let suppressClick = false;
let syncBerlinControls = () => {};
let repairReportKey;
let queueHotspot;

function feedback(message) {
  element('feedback').textContent = message;
  element('feedback').hidden = !message;
}

async function readResponse(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function showLoadedScenario(value) {
  const selector = element('scenario');
  if (value === 'berlin-trial' && ![...selector.options].some(option => option.value === value)) {
    const option = new Option('柏林 Mitte 试跑', value);
    option.disabled = true;
    selector.add(option);
  }
  if (typeof value === 'string' && value.startsWith('job-')) {
    for (const option of Array.from(selector.options)) {
      if (option.value.startsWith('job-') && option.value !== value) option.remove();
    }
    if (![...selector.options].some(option => option.value === value)) selector.add(new Option('已导入路网', value));
  }
  if ([...selector.options].some(option => option.value === value)) selector.value = value;
}

function acceptFrame(value) {
  if (frame && value.revision < frame.revision) return;
  const reset = !frame || frame.scenario !== value.scenario || value.state?.step < frame.state?.step ||
      Boolean(frame.state) !== Boolean(value.state);
  if (reset) {
    observationEpoch++;
    viewport = {zoom: 1, x: 0, y: 0};
    observations = [];
    vehiclePoses.clear();
  }
  if (!frame || frame.scenario !== value.scenario) showLoadedScenario(value.scenario);
  updateVehiclePoses(value);
  if (value.state) addObservation(observations, value);
  frame = value;
  render();
  if (reset && !replayFrames && value.state?.step > 0) restoreTrend(value, observationEpoch);
}

async function restoreTrend(initial, epoch) {
  try {
    const query = new URLSearchParams({kind:'metrics', fields:'active_vehicles,stationary',
      from_step:String(Math.max(0, initial.state.step - 180)), to_step:String(initial.state.step)});
    const history = await readResponse(await fetch('/api/observations?' + query, {signal:AbortSignal.timeout(5000)}));
    if (epoch !== observationEpoch || !frame?.state || history.scenario !== frame.scenario ||
        history.seed !== frame.state.seed) return;
    const samples = new Map(history.rows.filter(row => row.revision <= initial.revision &&
      row.step <= initial.state.step && Number.isFinite(row.active_vehicles) && Number.isFinite(row.stationary))
      .map(row => [row.step, {step:row.step, active:row.active_vehicles, stationary:row.stationary}]));
    for (const sample of observations) samples.set(sample.step, sample);
    observations = [...samples.values()].sort((a,b)=>a.step-b.step).slice(-90);
    drawTrend();
  } catch {
    // Live samples remain available when no prior observations can be loaded.
  }
}

function addObservation(samples, value) {
  const {state, metrics} = value;
  const sample = {step: state.step, active: state.active_vehicles, stationary: metrics.stationary};
  if (samples.at(-1)?.step === sample.step) samples[samples.length - 1] = sample;
  else samples.push(sample);
  if (samples.length > 90) samples.shift();
}

function linkHeading(vehicle, links, ySign) {
  const points = links.get(vehicle.link_id)?.points ?? [];
  let nearest = Infinity;
  let heading;
  for (let i = 1; i < points.length; i++) {
    const [x0, y0] = points[i - 1], [x1, y1] = points[i];
    if (x0 === x1 && y0 === y1) continue;
    const distance = segmentDistance(vehicle.x, vehicle.y, points[i - 1], points[i]);
    if (distance >= nearest) continue;
    nearest = distance;
    heading = Math.atan2(ySign * (y1 - y0), x1 - x0);
  }
  return heading;
}

function updateVehiclePoses(value) {
  const next = new Map();
  const ySign = value.berlin_trial ? 1 : -1;
  const links = new Map((value.geometry?.links ?? []).map(link => [link.id, link]));
  for (const vehicle of value.state?.vehicles ?? []) {
    if (!Number.isFinite(vehicle.x) || !Number.isFinite(vehicle.y)) continue;
    const previous = vehiclePoses.get(vehicle.id);
    const dx = vehicle.x - previous?.x;
    const dy = ySign * (vehicle.y - previous?.y);
    const moved = Math.hypot(dx, dy) > .01;
    const direction = linkHeading(vehicle, links, ySign);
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
  if (['run', 'stop', 'load', 'load_job', 'run_berlin'].includes(action)) element('map-edit-status').textContent = '';
  renderControls();
  try {
    const result = await readResponse(await fetch('/api/command', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action, ...data}), signal: AbortSignal.timeout(30000),
    }));
    if (['load', 'load_job', 'run_berlin', 'stop'].includes(action)) selection = undefined;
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
  element('load').disabled = pending || !online || element('scenario').value === 'berlin-trial';
  syncBerlinControls();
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

// Match the existing engine observation: stopped outside the junction and
// within the last 60 cells of a directed road segment (not queue length in metres).
function renderQueueHotspot(state) {
  const counts = new Map();
  for (const v of state?.vehicles ?? []) {
    if (v.speed === 0 && !v.in_cross && v.remaining_cells >= 0 && v.remaining_cells < 60) {
      counts.set(v.link_id, (counts.get(v.link_id) ?? 0) + 1);
    }
  }
  const peak = [...counts].sort(([aId,a],[bId,b])=>b-a || aId-bId)[0];
  const link = peak && frame.geometry?.links.find(row=>row.id === peak[0]);
  queueHotspot = link ? link.id : undefined;
  const label = element('queue-hotspot');
  label.textContent = !state ? '未载入场景' : !peak ? '暂无路段末端静止车辆' :
    `${link?.label ?? '道路 ' + peak[0]} · ${peak[1]} 辆`;
  label.title = '按各路段末端 60 个仿真单元内的静止车辆计数';
  element('queue-locate').hidden = queueHotspot === undefined;
}

element('queue-locate').onclick = () => {
  if (queueHotspot === undefined) return;
  selection = {kind:'link', id:queueHotspot};
  viewport = {zoom:1,x:0,y:0};
  renderSelection();
  drawMap();
  element('map-title').scrollIntoView({block:'nearest'});
};

function render() {
  const {state, metrics, events} = frame;
  const trial = frame.berlin_trial;
  element('berlin-map-note').hidden = !trial;
  element('berlin-edit-link').hidden = Boolean(replayFrames);
  if (trial) element('berlin-map-summary').textContent = '柏林试跑 · 正交示意路网 · 车道连接和配时为演示 · 缺标左转：' +
    (trial.allow_unmarked_left ? '试跑允许（推断）' : '试跑默认禁用');
  const report = frame.geometry?.junction_repair;
  const repairNote = element('junction-repair-note');
  const repairedIds = [...new Set(report?.modified.map(item => item.junction_id) ?? [])];
  const repaired = repairedIds.length, skipped = report?.skipped.length ?? 0;
  repairNote.hidden = !state || !(repaired || skipped);
  const reportKey = JSON.stringify(report);
  if (reportKey !== repairReportKey) {
    repairReportKey = reportKey;
    element('junction-repair-summary').textContent = [
      repaired ? `已自动整理 ${repaired} 个路口的车道端点和停止线（仿真推断）` : '',
      skipped ? `${skipped} 个路口未调整` : '',
    ].filter(Boolean).join(' · ');
    const labels = {unsupported_topology:'不是受支持的四臂路口', unsupported_geometry:'曲线、共享基线或几何不明确',
      insufficient_approach_length:'车道长度不足'};
    const items = [...repairedIds.map(id => `路口 ${id}：已根据相邻行车道宽度推算停止线位置`),
      ...(report?.skipped ?? []).map(item => `路口 ${item.junction_id}：${labels[item.reason] ?? '无法可靠判定'}，保留原始几何`)];
    element('junction-repair-list').replaceChildren(...items.map(text => {
      const li = document.createElement('li');
      li.textContent = text;
      return li;
    }));
  }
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
  element('map-count').textContent = state && frame.geometry
    ? `${frame.geometry.links.length} 条路段 · ${frame.geometry.junctions.length} 个路口` : '';
  element('map-message').hidden = Boolean(state);
  if (frame.error) feedback(frame.error);
  renderSignals();
  renderDemand();
  renderControls();
  renderQueueHotspot(state);
  element('event-empty').hidden = events.length > 0;
  element('events').replaceChildren(...events.slice().reverse().map(event => {
    const row = document.createElement('li');
    const step = event.step == null ? '' : ` · 第 ${event.step} 步`;
    const receipt = event.action === 'move_vehicle' && event.receipt
      ? ` · 车辆 ${event.receipt.vehicle_id} → 道路 ${event.receipt.link_id}，车道 ${event.receipt.lane_id}`
      : event.receipt?.command_id != null ? ` · 指令 ${event.receipt.command_id} 已接受` : '';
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
  const empty = element('trend-empty');
  empty.hidden = observations.length > 0;
  empty.textContent = frame?.state ? '运行后显示观测走势' : '载入场景后显示观测数据';
  if (!observations.length || width <= 52 || height <= 28) {
    element('trend-range').textContent = '';
    return;
  }
  const first = observations[0].step;
  const last = observations.at(-1).step;
  element('trend-range').textContent = first === last ? `第 ${first} 步 · 现有 1 个观测帧` :
    `仿真步 ${first}–${last} · ${observations.length} 个观测帧`;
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

// Baselines are the left edge of a directed carriageway, not its center.
// In screen coordinates the engine's left normal is (dy, -dx).
function roadStripe(points, offset) {
  return points.map(([x, y], index) => {
    const normal = (a, b) => {
      const dx = b[0] - a[0], dy = b[1] - a[1];
      const length = Math.hypot(dx, dy);
      return length ? [dy / length, -dx / length] : [0, 0];
    };
    const before = index ? normal(points[index - 1], points[index]) : null;
    const after = index + 1 < points.length ? normal(points[index], points[index + 1]) : null;
    const a = before ?? after, b = after ?? before;
    const divisor = 1 + a[0] * b[0] + a[1] * b[1];
    const miter = divisor > .25 ? [(a[0] + b[0]) / divisor, (a[1] + b[1]) / divisor] : b;
    return [x + offset * miter[0], y + offset * miter[1]];
  });
}

function convexHull(points) {
  const turn = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  const half = sorted => {
    const hull = [];
    for (const p of sorted) {
      while (hull.length > 1 && turn(hull.at(-2), hull.at(-1), p) <= 0) hull.pop();
      hull.push(p);
    }
    return hull.slice(0, -1);
  };
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  return [...half(sorted), ...half(sorted.reverse())];
}

function fillPolygon(points, color) {
  if (points.length < 3) return;
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  points.slice(1).forEach(point => ctx.lineTo(...point));
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
}

function vehicleDimensions(lanePixels) {
  return {length: Math.max(2.5, lanePixels * .60), width: Math.max(1, lanePixels * .27)};
}

function drawVehicle(vehicle, center, selected, lanePixels, preview = false) {
  const pose = vehiclePoses.get(vehicle.id);
  const index = Math.abs(Number(vehicle.id)) % vehicleArt.length;
  const image = vehicleArt[index];
  const {length, width} = vehicleDimensions(lanePixels);
  const stopped = vehicle.speed === 0;
  ctx.save();
  ctx.translate(...center);
  if (preview) ctx.globalAlpha = .75;
  ctx.rotate(pose?.heading ?? 0);
  if (image?.complete && image.naturalWidth && length >= 7) {
    ctx.drawImage(image, -length / 2, -width / 2, length, width);
  } else {
    ctx.fillStyle = stopped ? '#ffd070' : '#6bc4ff';
    ctx.beginPath();
    ctx.roundRect(-length / 2, -width / 2, length, width, width * .22);
    ctx.fill();
  }
  if (selected || (stopped && length >= 7)) {
    const pad = selected ? 2 : .6;
    ctx.beginPath();
    ctx.roundRect(-length / 2 - pad, -width / 2 - pad, length + 2 * pad, width + 2 * pad, width * .3);
    ctx.strokeStyle = selected ? '#fff' : '#ffd070';
    ctx.lineWidth = selected ? 1.25 : .8;
    ctx.stroke();
  }
  ctx.restore();
  if (!preview) hitTargets.push({kind: 'vehicle', id: vehicle.id,
    center, radius: Math.max(6, length / 2 + 2)});
}

function signalBar(point, endpoint, previous, lanePixels) {
  const dx = endpoint[0] - previous[0], dy = endpoint[1] - previous[1];
  const length = Math.hypot(dx, dy);
  if (!length) return null;
  const ux = dx / length, uy = dy / length;
  // The engine supplies the center of the last approach cell. Place the
  // marker just across the stop line, clear of waiting vehicle bodies.
  const gap = Math.min(4, lanePixels * .18);
  const span = Math.min(7, lanePixels * .30);
  const x = point[0] + ux * gap, y = point[1] + uy * gap;
  return [[x - uy * span, y + ux * span], [x + uy * span, y - ux * span]];
}

function drawMap() {
  const {width, height} = prepareCanvas(map, ctx);
  hitTargets = [];
  mapProjection = undefined;
  for (let x = 20; x < width; x += 24) {
    for (let y = 20; y < height; y += 24) circle(x, y, .8, '#2a4053');
  }
  const geometry = frame?.geometry;
  if (!frame?.state || !geometry?.links.length) return;
  const links = geometry.links.filter(link => link.points.length >= 2);
  if (!links.length) return;
  const laneWidth = geometry.lane_width ?? 10;
  const margin = Math.max(...links.map(link => link.lanes)) * laneWidth;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const link of links) {
    for (const [x, y] of link.points) {
      minX = Math.min(minX, x);
      maxX = Math.max(maxX, x);
      minY = Math.min(minY, y);
      maxY = Math.max(maxY, y);
    }
  }
  const scale = viewport.zoom * Math.min(Math.max(1, width - 52) / (maxX - minX + 2 * margin),
                                         Math.max(1, height - 52) / (maxY - minY + 2 * margin));
  const lanePixels = scale * laneWidth;
  const ySign = frame.berlin_trial ? 1 : -1;
  const stripeSign = -ySign;
  const at = (x, y) => [width / 2 + viewport.x + (x - (minX + maxX) / 2) * scale,
                       height / 2 + viewport.y + ySign * (y - (minY + maxY) / 2) * scale];
  mapProjection = (x, y) => [(x - width / 2 - viewport.x) / scale + (minX + maxX) / 2,
                            ySign * (y - height / 2 - viewport.y) / scale + (minY + maxY) / 2];
  const selected = (kind, id) => selection?.kind === kind && selection.id === id;
  const approaches = frame.signals.flatMap(junction => junction.phases.flatMap(phase =>
    phase.approaches.map(approach => ({...approach, color: phase.color}))));
  const stopByLink = new Map(approaches.map(approach => [approach.link_id, [approach.x, approach.y]]));
  const roads = new Map();
  const junctionEdges = new Map();
  for (const link of links) {
    const points = link.points.filter((p, i, all) => !i || p[0] !== all[i - 1][0] || p[1] !== all[i - 1][1]);
    if (points.length < 2) continue;
    // Old offline replays do not store directed endpoint metadata. Use the
    // captured approach, when available, to recover its direction.
    const stop = stopByLink.get(link.id);
    if (!('end_junction' in link) && stop &&
        Math.hypot(stop[0] - points[0][0], stop[1] - points[0][1]) <
        Math.hypot(stop[0] - points.at(-1)[0], stop[1] - points.at(-1)[1])) points.reverse();
    const line = points.map(point => at(...point));
    const edge = roadStripe(line, stripeSign * link.lanes * lanePixels);
    roads.set(link.id, {link, line, edge});
    for (const [junction, i] of [[link.start_junction, 0], [link.end_junction, line.length - 1]]) {
      if (junction == null) continue;
      if (!junctionEdges.has(junction)) junctionEdges.set(junction, []);
      junctionEdges.get(junction).push(line[i], edge[i]);
    }
  }

  ctx.lineJoin = 'round';
  ctx.lineCap = 'butt';
  for (const junction of geometry.junctions) {
    const center = at(junction.x, junction.y);
    const edges = junctionEdges.get(junction.id);
    if (edges?.length >= 3) fillPolygon(convexHull([...edges, center]), selected('junction', junction.id) ? '#53758a' : '#344453');
    else if (junction.radius > 0) circle(...center, junction.radius * scale, '#344453');
    hitTargets.push({kind: 'junction', id: junction.id, center,
      radius: Math.max(5, ...((edges ?? []).map(p => Math.hypot(p[0] - center[0], p[1] - center[1]))))});
  }
  for (const {link, line, edge} of roads.values()) {
    fillPolygon([...line, ...edge.slice().reverse()], '#344453');
    const active = selected('link', link.id);
    stroke(line, active ? 1.6 : .75, active ? '#6bc4ff' : '#9eabac');
    stroke(edge, active ? 1.6 : .75, active ? '#6bc4ff' : '#788d9e');
    if (lanePixels >= 2.5) {
      for (let lane = 1; lane < link.lanes; lane++) {
        stroke(roadStripe(line, stripeSign * lane * lanePixels), .55, '#8496a6', [lanePixels * 1.6, lanePixels * 1.3]);
      }
    }
    hitTargets.push({kind: 'link', id: link.id, line: roadStripe(line, stripeSign * link.lanes * lanePixels / 2),
      radius: link.lanes * lanePixels / 2});
  }

  for (const vehicle of frame.state.vehicles) {
    if (!Number.isFinite(vehicle.x) || !Number.isFinite(vehicle.y)) continue;
    const moving = drag?.vehicle?.id === vehicle.id && drag.preview;
    drawVehicle(vehicle, moving ? drag.preview : at(vehicle.x, vehicle.y),
                moving || selected('vehicle', vehicle.id), lanePixels, Boolean(moving));
  }
  const lightColors = {G: '#a7ed6a', Y: '#ffd070', R: '#ff716d'};
  const marked = new Set();
  for (const approach of approaches) {
    const road = roads.get(approach.link_id);
    const key = `${approach.link_id}:${approach.lane_id}`;
    if (!road || marked.has(key) || !Number.isFinite(approach.x) || !Number.isFinite(approach.y)) continue;
    marked.add(key);
    const bar = signalBar(at(approach.x, approach.y), road.line.at(-1), road.line.at(-2), lanePixels);
    if (!bar) continue;
    const thickness = Math.max(1.2, Math.min(4, lanePixels * .22));
    stroke(bar, thickness + 1, '#152731');
    stroke(bar, thickness, lightColors[approach.color] ?? '#a9a9a9');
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
function pointOnMap(event) {
  const bounds = map.getBoundingClientRect();
  return [event.clientX - bounds.left, event.clientY - bounds.top];
}

function vehicleAt(point) {
  let nearest, distance = Infinity;
  for (const target of hitTargets) {
    if (target.kind !== 'vehicle') continue;
    const d = Math.hypot(point[0] - target.center[0], point[1] - target.center[1]);
    if (d <= target.radius && d < distance) { nearest = target; distance = d; }
  }
  return nearest;
}

map.addEventListener('pointerdown', event => {
  if (event.button !== 0 || !event.isPrimary || drag) return;
  suppressClick = false;
  const vehicle = !replayFrames && online && !pending && ['paused', 'running'].includes(frame?.mode)
    ? vehicleAt(pointOnMap(event)) : undefined;
  drag = {pointer: event.pointerId, x: event.clientX, y: event.clientY,
          mapX: viewport.x, mapY: viewport.y, vehicle, scenario: frame?.scenario,
          boundary: frame?.mode === 'paused' ? frame : undefined};
  map.setPointerCapture(event.pointerId);
});
map.addEventListener('pointermove', event => {
  if (!drag || drag.pointer !== event.pointerId) return;
  const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
  if (Math.hypot(dx, dy) < 4 && !suppressClick) return;
  suppressClick = true;
  if (drag.vehicle) {
    const active = drag;
    active.preview = pointOnMap(event);
    if (!active.boundary && !active.paused) {
      element('map-edit-status').textContent = '正在暂停，松手后将车辆放到目标车道。';
      active.paused = command('pause').then(ok => ok && frame?.mode === 'paused' ? frame : undefined);
    }
  } else {
    viewport.x = drag.mapX + dx;
    viewport.y = drag.mapY + dy;
  }
  drawMap();
});
map.addEventListener('pointerup', async event => {
  if (!drag || drag.pointer !== event.pointerId) return;
  const {vehicle, preview, boundary, paused, scenario} = drag;
  drag = undefined;
  if (!vehicle || !preview || !mapProjection) return;
  const [x, y] = mapProjection(...pointOnMap(event));
  selection = vehicle;
  drawMap();
  const snapshot = boundary ?? await paused;
  const status = element('map-edit-status');
  if (!snapshot || snapshot.scenario !== scenario) {
    status.textContent = '未能暂停当前场景，请重新拖动。';
    return;
  }
  if (!snapshot.state?.vehicles.some(item => item.id === vehicle.id)) {
    status.textContent = '这辆车已离开，请选择另一辆。';
    return;
  }
  const moved = await command('move_vehicle', {vehicle_id: vehicle.id, x, y,
    expected_step: snapshot.state.step, expected_revision: snapshot.revision});
  status.textContent = moved ? `车辆 ${vehicle.id} 已放到目标车道。仿真保持暂停。` :
    element('feedback').textContent || '仿真状态正在更新，请重新拖动。';
});
for (const event of ['pointercancel', 'lostpointercapture']) {
  map.addEventListener(event, pointer => {
    if (drag?.pointer !== pointer.pointerId) return;
    drag = undefined;
    element('map-edit-status').textContent = '';
    drawMap();
  });
}
function zoomMap(multiplier, x = map.clientWidth / 2, y = map.clientHeight / 2) {
  if (!frame?.state || drag) return;
  const zoom = Math.min(12, Math.max(.5, viewport.zoom * multiplier));
  const ratio = zoom / viewport.zoom;
  const dx = x - map.clientWidth / 2;
  const dy = y - map.clientHeight / 2;
  viewport = {zoom, x: dx - (dx - viewport.x) * ratio, y: dy - (dy - viewport.y) * ratio};
  drawMap();
}

map.addEventListener('wheel', event => {
  if (!frame?.state) return;
  event.preventDefault();
  zoomMap(Math.exp(-event.deltaY * .001), event.offsetX, event.offsetY);
}, {passive: false});
element('zoom-in').onclick = () => zoomMap(1.75);
element('zoom-out').onclick = () => zoomMap(1 / 1.75);

new ResizeObserver(drawMap).observe(map);
new ResizeObserver(drawTrend).observe(trend);
element('fit-map').onclick = () => { viewport = {zoom: 1, x: 0, y: 0}; drawMap(); };
element('load').onclick = () => {
  const seedInput = element('seed');
  if (!seedInput.reportValidity()) return;
  const scenario = element('scenario').value;
  const imported = scenario.startsWith('job-');
  const data = imported ? {job_id: scenario.slice(4)} : {scenario};
  if (seedInput.value !== '') data.seed = seedInput.valueAsNumber;
  command(imported ? 'load_job' : 'load', data);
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

function setupOsmImport() {
  const source = element('osm-selection'), fetchButton = element('osm-fetch');
  const result = element('osm-result'), picker = element('osm-segment');
  const direction = element('osm-reverse'), loadButton = element('osm-load');
  const message = element('osm-feedback'), canvas = element('osm-preview');
  let preview;
  const paint = () => {
    const context = canvas.getContext('2d');
    const {width, height} = prepareCanvas(canvas, context);
    const selected = preview?.segments.find(item => item.id === picker.value);
    if (!selected) return;
    const points = preview.segments.flatMap(item => item.points);
    const minX = Math.min(...points.map(p => p[0])), minY = Math.min(...points.map(p => p[1]));
    const maxX = Math.max(...points.map(p => p[0])), maxY = Math.max(...points.map(p => p[1]));
    const scale = Math.min(Math.max(1, width-32)/Math.max(1, maxX-minX),
                           Math.max(1, height-32)/Math.max(1, maxY-minY));
    const at = ([x,y]) => [width/2+(x-(minX+maxX)/2)*scale, height/2-(y-(minY+maxY)/2)*scale];
    for (const route of [...preview.segments.filter(item => item !== selected), selected]) {
      const active = route === selected;
      context.beginPath();
      context.moveTo(...at(route.points[0]));
      route.points.slice(1).forEach(p => context.lineTo(...at(p)));
      context.strokeStyle = active ? '#6bc4ff' : '#526779';
      context.lineWidth = active ? 4 : 1.25;
      context.stroke();
    }
    const ends = [selected.points[0], selected.points.at(-1)];
    if (direction.checked) ends.reverse();
    for (const [i, point] of ends.entries()) {
      const [x, y] = at(point);
      context.beginPath();
      context.arc(x, y, 4, 0, 2*Math.PI);
      context.fillStyle = i ? '#ffd070' : '#a7ed6a';
      context.fill();
    }
  };
  const showSelected = () => {
    const item = preview?.segments.find(route => route.id === picker.value);
    if (!item) return;
    direction.disabled = !item.reverse_allowed;
    if (direction.disabled) direction.checked = false;
    element('osm-summary').textContent = item.length_m + ' 米 · ' +
      Math.round(item.speed_mps * 3.6) + ' 千米/小时' + (item.speed_assumption ? '（仿真假设）' : '（地图限速）') +
      ' · 单车道，默认每分钟 12 辆';
    paint();
  };
  source.oninput = () => { preview = undefined; result.hidden = true; message.textContent = ''; };
  picker.onchange = showSelected;
  direction.onchange = paint;
  new ResizeObserver(paint).observe(canvas);
  element('osm-form').onsubmit = async event => {
    event.preventDefault();
    preview = undefined;
    result.hidden = true;
    fetchButton.disabled = source.disabled = true;
    message.textContent = '正在截取 OpenStreetMap 道路…';
    try {
      preview = await apiPost('/api/roadnet/osm/preview', {selection: source.value.trim()}, 30000);
      if (!preview.segments.length) {
        message.textContent = '未找到可导入的 100–4000 米连续路段，请调整范围。';
        return;
      }
      picker.replaceChildren(...preview.segments.map(item => new Option(item.name + ' · ' + item.length_m + ' 米', item.id)));
      direction.checked = false;
      result.hidden = false;
      message.textContent = '亮线是当前选中路段。';
      showSelected();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      fetchButton.disabled = source.disabled = false;
    }
  };
  loadButton.onclick = async () => {
    if (!preview || pending) return;
    loadButton.disabled = fetchButton.disabled = source.disabled = picker.disabled = true;
    message.textContent = '正在用真实引擎验证选中路段…';
    try {
      const job = await apiPost('/api/roadnet/osm/compile',
        {preview_id:preview.preview_id, segment_id:picker.value, reverse:direction.checked});
      if (await command('load_job', {job_id: job.job_id})) {
        message.textContent = '现实路段已载入并暂停，点击运行开始。';
        element('live-controls').scrollIntoView({behavior:'smooth'});
      } else message.textContent = element('feedback').textContent;
    } catch (error) { message.textContent = error.message; }
    finally { loadButton.disabled = fetchButton.disabled = source.disabled = picker.disabled = false; }
  };
}

function setupBerlinImport() {
  const flow = element('berlin-flow'), left = element('berlin-left'), details = element('berlin-details');
  const start = element('berlin-start'), apply = element('berlin-apply');
  const message = element('berlin-feedback'), badge = element('berlin-review-state');
  const checks = [...document.querySelectorAll('.berlin-check')];
  const inputs = checks.map(label => label.querySelector('input'));
  const choseAllow = () => left.value === 'allow';
  let data, busy = false, policy;
  const drawSourceMap = () => {
    const map = element('berlin-source-map'), [lon0,lat0] = data.center;
    const ratio = Math.cos(lat0*Math.PI/180);
    const project = ([lon,lat]) => [(lon-lon0)*ratio, lat0-lat];
    const projected = data.approaches.map(item => item.geometry.map(project));
    const scale = Math.min(137/Math.max(...projected.flat().map(p => Math.abs(p[0]))),
                           67/Math.max(...projected.flat().map(p => Math.abs(p[1]))));
    const node = (tag, attrs, content) => {
      const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
      Object.entries(attrs).forEach(([key,value]) => el.setAttribute(key, value));
      if (content) el.textContent = content;
      return el;
    };
    map.replaceChildren(...projected.flatMap((points,i) => {
      const pixels = points.map(([x,y]) => [160+x*scale,90+y*scale]);
      const [x,y] = pixels[0];
      return [node('polyline', {points:pixels.map(point => point.join(',')).join(' ')}),
              node('text', {x,y:y+(y<90 ? -7 : 15)}, data.approaches[i].side)];
    }), node('circle', {cx:160,cy:90,r:3}));
  };
  syncBerlinControls = () => {
    const trial = frame?.berlin_trial;
    if (trial && policy !== trial.allow_unmarked_left) {
      policy = trial.allow_unmarked_left;
      left.value = policy ? 'allow' : 'deny';
    }
    if (!trial) policy = undefined;
    const review = flow.value === 'review';
    const locked = pending || busy || !online;
    flow.disabled = left.disabled = busy || pending;
    checks.forEach(label => { label.hidden = !review; });
    inputs.forEach(input => { input.disabled = locked; });
    start.textContent = review ? '确认后试跑' : '用当前规则试跑';
    start.disabled = locked || !data || (review && inputs.some(input => !input.checked));
    apply.hidden = !trial;
    apply.disabled = locked || !frame?.state || choseAllow() === trial?.allow_unmarked_left;
    badge.hidden = !trial;
    badge.textContent = trial?.flow === 'review' ? '已审核 · 演示配置' : '未审核 · 演示配置';
  };
  flow.onchange = () => {
    inputs.forEach(input => { input.checked = false; });
    details.open ||= flow.value === 'review';
    syncBerlinControls();
  };
  details.addEventListener('toggle', () => {
    if (!details.open && flow.value === 'review' && inputs.some(input => !input.checked)) details.open = true;
  });
  left.onchange = () => {
    inputs.find(input => input.value === 'turns').checked = false;
    syncBerlinControls();
  };
  inputs.forEach(input => { input.onchange = syncBerlinControls; });
  start.onclick = async () => {
    busy = true;
    message.textContent = '正在编译路口并启动引擎…';
    try {
      const ok = await command('run_berlin', {flow:flow.value, allow_unmarked_left:choseAllow(),
        reviewed:flow.value === 'review' ? inputs.filter(input => input.checked).map(input => input.value) : []});
      message.textContent = ok ? '柏林路口正在试跑。可在此修改规则，无需重启。' : element('feedback').textContent;
      if (ok) element('live-controls').scrollIntoView({behavior:'smooth'});
    } finally {
      busy = false;
      syncBerlinControls();
    }
  };
  apply.onclick = async () => {
    busy = true;
    try {
      const ok = await command('berlin_left_policy', {allow_unmarked_left:choseAllow()});
      const affected = frame?.berlin_trial?.approaches.filter(item => item.left_source === 'not_mapped').length;
      message.textContent = ok ? (affected ? '规则已更新，只影响之后生成的车辆。'
        : '规则已更新。当前四个入口都有左转标注，没有车流因此改变。') : element('feedback').textContent;
    } finally {
      busy = false;
      syncBerlinControls();
    }
  };
  fetch('/api/roadnet/berlin', {signal: AbortSignal.timeout(10000)}).then(readResponse).then(value => {
    data = value;
    drawSourceMap();
    const mapped = data.approaches.filter(item => item.left_source === 'mapped').length;
    element('berlin-coverage').textContent = `${mapped} / ${data.approaches.length} 个主入口有左转标注。已标左转在试跑中保留。`;
    element('berlin-approaches').replaceChildren(...data.approaches.map(item => {
      const li = document.createElement('li'), link = document.createElement('a');
      link.href = 'https://www.openstreetmap.org/way/' + item.way_id;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = `${item.side} · ${item.tags.name}`;
      const labels = {left:'左转', through:'直行', right:'右转', none:'未指定'};
      const turn = item.tags['turn:lanes']?.split('|').map(lane =>
        lane.split(';').map(value => labels[value] ?? value).join('或')).join(' / ');
      li.append(link, ` · 地图车道数 ${item.tags.lanes ?? '未标'} · ${turn ?? '地图未标车道转向'}`);
      return li;
    }));
    syncBerlinControls();
  }).catch(error => { message.textContent = '未能加载柏林路口资料。' + error.message; });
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
  setupOsmImport();
  setupBerlinImport();
  element('scenario').addEventListener('change', renderControls);
  setupObservationExport();
  fetch('/api/scenarios', {signal: AbortSignal.timeout(10000)}).then(readResponse).then(({legacy}) => {
    if (!legacy?.length) return;
    const group = document.createElement('optgroup');
    group.label = '旧版教学实验场景';
    for (const item of legacy) group.append(new Option(item.title, `legacy-${item.id}`));
    element('scenario').append(group);
    if (frame) showLoadedScenario(frame.scenario);
  }).catch(() => {});
  renderControls();
  poll();
}
