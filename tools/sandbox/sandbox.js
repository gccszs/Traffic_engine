const element = id => document.getElementById(id);
const map = element('map');
const ctx = map.getContext('2d');
const trend = element('trend');
const trendCtx = trend.getContext('2d');
const statusLabels = {stopped: '已停止', paused: '已暂停', running: '运行中', error: '引擎异常'};
const stageLabels = {legacy: '固定配时', fixed: '入口轮换', green: '绿灯', yellow: '黄灯', all_red: '全红', initial_hold: '切换前保留绿灯', draft: '等待引擎初始化'};
const fleetLabels = {car:'小客车', bus:'大客车', truck:'大货车'};
const colors = {G: '绿灯', Y: '黄灯', R: '红灯'};
const actionLabels = {move_vehicle: '摆放车辆', load: '载入场景', load_job: '载入编译场景', run_neighborhood:'选区试跑', load_coach_trial:'载入匝道车型对照', run: '运行', pause: '暂停', step: '单步', stop: '停止', rate: '调整速率', model: '切换跟驰模型', lane_model:'切换换道模型', demand: '调整入口需求', flow_import:'导入入口流量', flow_clear:'撤销入口流量表', flow_change:'切换流量时段', phase: '请求相位', phase_intervene: '临时干预相位', phase_plan: '调整路口配时', signal_import: '更新流向配时方案', phase_resume: '恢复自动配时', policy: '切换策略', policy_phase: '策略请求相位', policy_hold: '策略保持当前相位', error: '引擎异常'};
const replayElement = element('replay-data');
const replayData = replayElement ? JSON.parse(replayElement.textContent) : null;
const replayFrames = replayData?.frames;
const localRecording=replayData?.recording;
let replayOffset=0;
const localIndex=()=>Number(element('timeline').value)-replayOffset;
function loadVehicleArt(name) {
  const source = replayData ? replayData.asset_urls?.[name] : `/assets/${name}.webp`;
  if (!source) return null;
  const image = new Image();
  image.onload = drawMap;
  image.src = source;
  return image;
}
const vehicleArt = ['car-blue', 'car-gray', 'car-orange'].map(loadVehicleArt);
const fleetArt = {bus: loadVehicleArt('bus'), truck: loadVehicleArt('truck')};
// Visible sprite bounds at alpha >= 32, in the original teaching WebPs.
// Crop at draw time so the original files are identical in live and replay.
const fleetCrop = {bus:[54,205,1674,488], truck:[65,132,1661,627]};
let vehiclePoses = new Map();
let observations = [];
const OBJECT_HISTORY_LIMIT = 60;
const APPROACH_CELLS = 60;
let objectFrames = [];
let watchFrames = [], watchRun, watchMode = 'alerts';
let historyVehicleSamples = 0;
const MAX_HISTORY_VEHICLE_SAMPLES = 18000;
const watched = new Map(), watchRows = new Map();
let followVehicle;
const watchColor=item=>compareColors[item.number-1] ??
  ('hsl('+((item.number*137)%360)+' 80% '+(document.documentElement.dataset.skin==='day'?'34%':'73%')+')');
const WATCH_OBJECT_LIMIT = 100;
const greenWatchSteps = 5;
const skinChoices = [...element('skins').querySelectorAll('[data-skin]')];
const skinKey = 'simengpi.sandbox.skin';
let paintColors, compareColors;

function setSkin(id) {
  const choice = skinChoices.find(button => button.dataset.skin === id) ?? skinChoices[0];
  const root = document.documentElement;
  root.dataset.skin = choice.dataset.skin;
  for (const button of skinChoices) button.setAttribute('aria-pressed', String(button === choice));
  element('skin-toggle').title = '切换沙盘主题 · ' + choice.textContent;
  // Resolve CSS tokens once per switch, never in the per-vehicle draw loop.
  const style = getComputedStyle(root);
  const keys = ['map-bg','dot','road','edge','lane','selected','highlight','grid','line','muted','text','info','warning'];
  paintColors = Object.fromEntries(keys.map(key => [key,style.getPropertyValue('--'+key).trim()]));
  compareColors = root.dataset.skin === 'day' ? ['#0062a6','#975100','#7349ab','#02745a'] :
    ['#7bd0ff','#ffd075','#bcadff','#7ee4ae'];
}
let initialSkin;
try { initialSkin = localStorage.getItem(skinKey); } catch {}
setSkin(initialSkin);
for (const button of skinChoices) {
  button.onclick = () => {
    setSkin(button.dataset.skin);
    try { localStorage.setItem(skinKey,button.dataset.skin); }
    catch { element('skin-note').textContent = '浏览器禁止存储，主题只在本页生效。'; }
    drawMap();
    drawTrend();
    if (frame?.state) {
      for (const [key,row] of watchRows) {
        const item = watched.get(key);
        if (item) row.row.style.setProperty('--object-color',watchColor(item));
      }
      renderWatch();
    }
  };
}
let thumbnailCamera, gridVisible = false;
let speedView, speedScaleKey, speedScaleMax = 0;
let observationDownloading = false;
const speedUnits = {kmh:{label:'km/h',factor:3.6}, mph:{label:'mph',factor:3600/1609.344}, mps:{label:'m/s',factor:1}};
const speedUnitSelector = element('speed-unit');
try {
  const preference = localStorage.getItem('simengpi-speed-unit');
  if (Object.hasOwn(speedUnits,preference)) speedUnitSelector.value = preference;
} catch { /* optional preference storage */ }
const selectedSpeedUnit = () => speedUnits[speedUnitSelector.value] ?? speedUnits.kmh;
speedUnitSelector.onchange = () => {
  try { localStorage.setItem('simengpi-speed-unit',speedUnitSelector.value); } catch { /* optional */ }
  if (frame) render();
};
let observationEpoch = 0;
let frame;
let pending = false;
let online = false;
let selection;
let hitTargets = [];
let signalKey;
let originKey;
let viewport = {zoom: 1, x: 0, y: 0};
let mapFitScale;
const initialView = new URLSearchParams(location.search).get('view');
let layeredView = false, spatialView = false;
let bridgeVehicles = [], bridgeMarkers = [], objectToScreen;
function switchView(layered, spatial=false) {
  if (spatial) {
    orbit.renderer ??= createSpatialRenderer();
    if (!orbit.renderer) return spatialFallback();
  }
  spatialView = spatial;
  layeredView = layered || spatial;
  element('view-2d').setAttribute('aria-pressed', String(!layeredView));
  element('view-25d').setAttribute('aria-pressed', String(layeredView && !spatial));
  element('view-3d').setAttribute('aria-pressed', String(spatial));
  element('scene-tools').hidden = !layeredView;
  element('camera-tools').hidden = !spatialView;
  element('vehicle-drag-hint').hidden = layeredView || Boolean(replayFrames);
}
function spatialFallback() {
  switchView(true);
  element('map-edit-status').textContent='3D 需要 WebGL，已切换到 2.5D。';
  if (frame) drawMap();
}
function changeMapView(layered,spatial=false) {
  const anchor = mapProjection?.(map.clientWidth/2,map.clientHeight/2);
  element('map-edit-status').textContent='';
  switchView(layered,spatial);
  if (anchor && spatialView) orbit.focus=anchor;
  drawMap();
  if (anchor && !spatialView && mapToScreen && followVehicle===undefined) {
    const [x,y]=mapToScreen(...anchor);
    viewport.x+=map.clientWidth/2-x;
    viewport.y+=map.clientHeight/2-y;
    drawMap();
  }
}
orbit.reset();
switchView(initialView==='2.5d',initialView==='3d');
element('view-2d').onclick = () => changeMapView(false);
element('view-25d').onclick = () => changeMapView(true);
element('view-3d').onclick = () => changeMapView(true,true);
element('orbit-mode').onclick = () => orbit.setPan(false);
element('pan-mode').onclick = () => orbit.setPan(true);
element('bridge-locate').onclick = () => {
  if (!bridgeVehicles.length) return;
  const i = bridgeVehicles.findIndex(v => selection?.kind === 'vehicle' && v.id === selection.id);
  const vehicle = bridgeVehicles[(i+1) % bridgeVehicles.length];
  const lanePixels = mapFitScale * (frame.geometry.lane_width ?? 10);
  if (!lanePixels) return;
  const focusWidth = Math.max(12, Math.min(22, map.clientHeight / 20));
  viewport.zoom = Math.max(viewport.zoom, focusWidth/lanePixels);
  locateObject({kind:'vehicle', id:vehicle.id});
};
const networkBounds = new WeakMap();

function roadBounds(geometry) {
  if (networkBounds.has(geometry)) return networkBounds.get(geometry);
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const link of geometry.links) {
    const points = link.points.filter(([x,y],i,a) => !i || x !== a[i-1][0] || y !== a[i-1][1]);
    if (points.length < 2) continue;
    const width = link.lanes * (geometry.lane_width ?? 10);
    const edge = roadStripe(points, geometry.directed_import ? width : -width);
    for (const [x,y] of [...points,...edge]) {
      minX = Math.min(minX,x); maxX = Math.max(maxX,x);
      minY = Math.min(minY,y); maxY = Math.max(maxY,y);
    }
  }
  const bounds = {minX,maxX,minY,maxY, cx:(minX+maxX)/2, cy:(minY+maxY)/2};
  networkBounds.set(geometry,bounds);
  return bounds;
}

// Projection and drag commands stay in native coordinates. Only labels use the local origin.
function localXY(x, y) {
  const {cx,cy} = roadBounds(frame.geometry);
  const factor = frame.state.units?.meters_per_coordinate ?? 1;
  return [(x-cx)*factor,(y-cy)*factor];
}
let mapToScreen;
let drag;
let mapProjection;
let suppressClick = false;
let repairReportKey;
let queueHotspot;
let detailsPinned = false;
let eventHistory = [];
let eventHistoryRequest = false;
let eventRenderKey;

function feedback(message) {
  element('feedback').textContent = message;
  element('feedback').hidden = !message;
}

async function readResponse(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

const scenarioPicker = element('scenario');
const mapSource = element('map-source');
let importedScenario = '';

function selectedScenario() {
  if (mapSource.value === 'custom') return importedScenario;
  if (mapSource.value === 'teaching') return scenarioPicker.value;
  return frame?.scenario ?? '';
}

function updateMapControls() {
  const custom = mapSource.value === 'custom';
  scenarioPicker.closest('.scene-select').hidden = mapSource.value !== 'teaching';
  element('map-drawer-toggle').hidden = !custom;
  element('load').hidden = !mapSource.value || (custom && !importedScenario);
  element('load').textContent = custom ? '重新载入' : '载入';
}

// Restoring a session must not choose a map source on the user's behalf.
function rememberScenario(value) {
  if (value?.startsWith('job-')) importedScenario = value;
  else if ([...scenarioPicker.options].some(option => option.value === value)) scenarioPicker.value = value;
  updateMapControls();
}

function acceptFrame(value) {
  const sameSession = frame && frame.session_id === value.session_id;
  if (sameSession && value.revision < frame.revision) return;
  if (sameSession && frame.run_id === value.run_id) {
    if (!Object.hasOwn(value,'geometry') || (frame.geometry && value.geometry)) value.geometry = frame.geometry;
  }
  const reset = !sameSession || frame.scenario !== value.scenario || frame.run_id !== value.run_id || value.state?.step < frame.state?.step ||
      Boolean(frame.state) !== Boolean(value.state);
  if (reset) {
    observationEpoch++;
    viewport = {zoom: 1, x: 0, y: 0};
    mapFitScale = undefined;
    element('formula-status').textContent = '';
    observations = [];
    objectFrames = [];
    watchFrames = [];
    historyVehicleSamples = 0;
    thumbnailCamera = undefined;
    vehiclePoses.clear();
  }
  if (!frame || frame.scenario !== value.scenario || frame.run_id !== value.run_id) rememberScenario(value.scenario);
  updateVehiclePoses(value);
  if (value.state) {
    addObservation(observations, value);
    if (objectFrames.at(-1)?.step === value.state.step) {
      historyVehicleSamples -= objectFrames.pop().vehicles.length;
      watchFrames.pop();
    }
    objectFrames.push(value.state);
    historyVehicleSamples += value.state.vehicles.length;
    watchFrames.push(value);
    while (objectFrames.length>1 && (objectFrames.length>OBJECT_HISTORY_LIMIT || historyVehicleSamples>MAX_HISTORY_VEHICLE_SAMPLES)) {
      historyVehicleSamples -= objectFrames.shift().vehicles.length;
      watchFrames.shift();
    }
  }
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
  const layout = value.geometry?.links && deckLayout(value.geometry);
  const links = new Map((layout?.geometry.links ?? []).map(link => [link.id, link]));
  for (const vehicle of layout?.fleet(value.state?.vehicles ?? []) ?? []) {
    if (!Number.isFinite(vehicle.x) || !Number.isFinite(vehicle.y)) continue;
    const previous = vehiclePoses.get(vehicle.id);
    const dx = vehicle.x - previous?.x;
    const dy = ySign * (vehicle.y - previous?.y);
    const moved = Math.hypot(dx, dy) > .01;
    const direction = linkHeading(vehicle, links, ySign);
    const heading = vehicle.in_cross
      ? (moved ? Math.atan2(dy, dx) : previous?.heading ?? direction)
      : (direction ?? (moved ? Math.atan2(dy, dx) : previous?.heading));
    next.set(vehicle.id, {x: vehicle.x, y: vehicle.y, heading});
  }
  vehiclePoses = next;
}

async function command(action, data = {}) {
  if (pending) return;
  pending = true;
  feedback('');
  if (['model','lane_model','policy','stop'].includes(action)) element('formula-status').textContent = '';
  if (['run', 'stop', 'load', 'load_job', 'run_neighborhood', 'run_berlin', 'load_coach_trial'].includes(action)) element('map-edit-status').textContent = '';
  renderControls();
  try {
    const endpoint = action === 'signal_import' ? '/api/signals/import' : '/api/command';
    const result = await readResponse(await fetch(endpoint, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action, ...data}), signal: AbortSignal.timeout(30000),
    }));
    if (['load', 'load_job', 'run_neighborhood', 'run_berlin', 'load_coach_trial', 'stop'].includes(action)) inspectObject(undefined);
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
  const started = performance.now();
  try {
    if (!pending) {
      const previousOnline = online;
      const query = new URLSearchParams();
      if (previousOnline && frame?.session_id) {
        query.set('after',frame.revision);
        query.set('session',frame.session_id);
        if (frame.geometry && frame.run_id != null) query.set('geometry_run',frame.run_id);
      }
      const response = await fetch(`/api/state?${query}`, {signal: AbortSignal.timeout(20000)});
      const result = response.status === 204 ? null : await readResponse(response);
      if (!pending) {
        online = true;
        if (!previousOnline) frame = undefined;
        if (result && (frame?.revision !== result.revision || frame?.session_id !== result.session_id)) acceptFrame(result);
      }
    }
  } catch {
    online = false;
    renderControls();
  } finally {
    // At 8 steps/s a fixed 160 ms gap always loses frames. Keep one request
    // in flight and allow the green-light detector to reject any real gaps.
    const fast = frame?.mode === 'running' && Number(element('rate').value) >= 8;
    const delay = fast ? Math.max(25, 95 - (performance.now() - started)) : 160;
    setTimeout(poll, document.hidden ? 1000 : delay);
  }
}

function renderControls() {
  const status = replayFrames ? '离线回放' : online ? statusLabels[frame?.mode] : '等待连接';
  if (element('status').textContent !== status) element('status').textContent = status;
  element('status').dataset.mode = replayFrames ? 'replay' : online ? frame?.mode ?? '' : 'offline';
  const running = frame?.mode === 'running';
  speedUnitSelector.disabled = !frame?.state?.units;
  speedUnitSelector.title = speedUnitSelector.disabled ? '当前数据没有可验证的物理量纲' : '只切换显示单位，不改变仿真';
  const loaded = !replayFrames && online && Boolean(frame?.state) && frame.mode !== 'error';
  const trialLocked = Boolean(frame?.coach_trial);
  const trialEnded = trialLocked && frame.state?.step >= frame.coach_trial.duration_steps;
  element('coach-load').disabled = pending || !online;
  element('load').disabled = pending || !online || !selectedScenario();
  element('run').disabled = pending || !loaded || running || trialEnded;
  element('run').hidden = running;
  element('pause').hidden = !running;
  element('pause').disabled = pending || !loaded || !running;
  element('step').disabled = pending || !loaded || running || trialEnded;
  element('stop').disabled = pending || !online || frame?.mode === 'stopped';
  element('lane-model').disabled = element('model').disabled = pending || !loaded || trialLocked;
  element('policy').disabled = pending || !loaded || trialLocked;
  for (const row of element('formula-files').children) {
    const params = frame?.model_params?.[row.dataset.kind];
    row.querySelector('button').disabled = pending || !loaded || trialLocked || running;
    row.querySelector('small').textContent = params ? '已启用 ' +
      Object.entries(params).map(([k,v])=>k+'='+v).join(' · ') : '';
  }
  element('flow-open').disabled = !loaded || trialLocked || running || pending ||
    !frame?.state?.editable_origins?.length;
  element('entry-open').disabled = !loaded || !frame?.state?.editable_origins?.length || trialLocked;
  if(frame && !replayFrames) refreshFlowControls(frame.state?.editable_origins??[]);
  updateDemandLock();
  if (frame?.provider_available && !element('policy').querySelector('[value="jev"]')) {
    element('policy').append(new Option('Jev', 'jev'));
  }
  element('rate').disabled = pending || !online;
  const canExport = online && Boolean(frame?.has_recording ?? frame?.state);
  for (const id of ['export', 'export-data', 'open-replay']) {
    element(id).setAttribute('aria-disabled', String(!canExport));
    element(id).tabIndex = canExport ? 0 : -1;
  }
  element('full-progress').textContent=frame?.state?'第 '+frame.state.step+' 步 · '+frame.state.active_vehicles+' 辆':'';
  const recording = element('recording-status');
  recording.dataset.active = String(!replayFrames && online && running && canExport && !frame?.recording_error);
  recording.title=frame?.recording_error??'自动保存至本地回放库';
  element('open-replay').href='/api/replay.html'+(frame?.recording_id&&!frame.recording_error?'?recording='+frame.recording_id:'');
  recording.textContent = replayFrames ? '录制回放' : !online ? '录制状态未知' : !canExport ? '未录制' :
    frame?.recording_error ? '本地录制中断' : running ? '自动录制中' : frame?.state ? '暂停 · 录制保留' : '录制已保留';
  element('observation-form').querySelector('button').disabled = !canExport || observationDownloading;
  if (frame?.state) {
    element('model').value = frame.state.following_model;
    element('lane-model').value = frame.state.lane_change_model??'A';
    for(const id of ['model','lane-model']){
      const selector=element(id);
      for(const label of element(id+'-help').querySelectorAll('[data-code]'))
        label.classList.toggle('current',label.dataset.code===selector.value);
    }
  }
  if (frame) element('rate').value = frame.rate;
  if (frame) element('policy').value = frame.policy;
  updateProgramControls(loaded && !pending && !trialLocked);
  document.querySelectorAll('[data-signal-save], [data-signal-clear]').forEach(button => {
    button.disabled = pending || (!loaded && !previewSignalContext) || (trialLocked && !previewSignalContext) ||
      button.dataset.available === 'false';
  });
  document.querySelectorAll('[data-phase]').forEach(button => {
    const reason = replayFrames ? '回放是只读的，不能干预实时信号。' :
      trialLocked ? '车型对照锁定信号配时，以便比较同一空当。' :
      previewSignalContext || frame?.state?.step === 0 ? '开跑前可配置配时，临时放行需要引擎先推进一仿真步。' :
      !loaded ? '当前没有可控制的实时场景。' :
      pending ? '正在等待引擎返回上一项操作的结果。' : button.dataset.reason || '';
    button.setAttribute('aria-disabled', String(Boolean(reason)));
    const tooltip = button.nextElementSibling;
    if (tooltip.textContent !== reason) tooltip.textContent = reason;
    if (reason) button.setAttribute('aria-describedby', tooltip.id);
    else button.removeAttribute('aria-describedby');
  });
}

function updateDemandLock() {
  const id = Number(element('origin').value);
  const controlled = frame?.flow_profile?.origins?.includes(id);
  element('apply-demand').disabled = pending || !online || !!replayFrames || frame?.mode !== 'paused' || !!frame?.coach_trial || !!controlled;
  element('demand-rate').disabled = element('apply-demand').disabled;
  element('entry-single-help').textContent = controlled ?
    '该入口由流量表控制。若需单独调整，请先撤销流量表。' :
    '暂停时修改一个入口的发车量，下一步生效。';
}

function setOriginRate() {
  updateDemandLock();
  const id = Number(element('origin').value);
  const origin = frame?.state?.editable_origins.find(item => item.link_id === id);
  element('demand-rate').value = origin?.vehicles_per_minute ?? '';
  const exits = frame?.geometry?.boundary_routes?.[id];
  const details = element('origin-exits');
  details.hidden = !origin || !Array.isArray(exits) || exits.length < 2;
  details.querySelector('p').textContent = details.hidden ? '' : exits.map(exit => 'R' + exit).join('、');
}

let flowPreview, flowKey, flowRevision=0;

function invalidateFlow() {
  flowRevision++;
  flowPreview=null;
  element('flow-file').value='';
  element('flow-preview').textContent='';
  element('flow-apply').disabled=true;
}

const segments=element('flow-segments');
segments.oninput=invalidateFlow;
function addFlowRow(values) {
  const row=document.createElement('fieldset');
  row.innerHTML='<label>路口与入口<select name="link_id"></select></label>'+
    '<label>起始步<input type="number" name="start_step" min="1" placeholder="下一步"></label>'+
    '<label>结束步<input type="number" name="end_step" min="1" placeholder="不限"></label>'+
    '<label>辆/分<input type="number" name="vehicles_per_minute" min="0" max="60" required></label>'+
    '<button type="button">移除</button>';
  const inputs=row.elements;
  for(const origin of frame.state.editable_origins) {
    const link=frame.geometry.links.find(l=>l.id===origin.link_id);
    const name=link?.end_junction==null?'入口':'路口 '+link.end_junction;
    inputs.link_id.add(new Option(name+' · R'+origin.link_id+' '+(link?.road_name || link?.label || ''),origin.link_id));
  }
  const previous=segments.lastElementChild?.elements;
  inputs.link_id.value = values?.link_id ?? (previous?.link_id.value || element('origin').value);
  const timed = frame.state.step === 0;
  const start = Number(previous?.end_step.value || 0) + 1;
  inputs.start_step.disabled = inputs.end_step.disabled = !timed;
  inputs.start_step.value = values ? (values.start_step ?? '') : timed ? start : '';
  inputs.end_step.value = values ? (values.end_step ?? '') : timed ? start + 59 : '';
  inputs.vehicles_per_minute.value = values?.vehicles_per_minute ??
    frame.state.editable_origins.find(o => o.link_id === Number(inputs.link_id.value)).vehicles_per_minute;
  row.querySelector('button').onclick=()=>{row.remove();invalidateFlow();};
  segments.append(row);
}
element('flow-add').onclick = () => { invalidateFlow(); addFlowRow(); };
element('flow-check').onclick=()=>{
  invalidateFlow();
  const rows=[];
  for(const row of segments.children) {
    const values={};
    for(const field of row.elements) {
      if(!field.name)continue;
      if(!field.reportValidity())return;
      if(field.value!=='')values[field.name]=Number(field.value);
    }
    rows.push(values);
  }
  if(!rows.length){element('flow-preview').textContent='请先添加一行流量或导入文件。';return;}
  previewFlow(JSON.stringify(rows));
};
function refreshFlowControls(origins) {
  const profile=frame.flow_profile, active=profile?.origins?.length>0;
  const key=[frame.session_id,frame.run_id,frame.state?.step].join('/');
  if(key!==flowKey) {
    flowKey=key;
    invalidateFlow();
    segments.replaceChildren();
  } else if(active && flowPreview) invalidateFlow();
  element('flow-instructions').textContent = frame.state?.step === 0 ?
    '起止步都留空表示固定流量。分时发车从第 1 步起，含起止步，结束留空表示持续发车。同一入口时段不能重叠，空档恢复原流量。' :
    '仿真开始后，暂停时可修改固定流量。要配置分时发车，请重新载入场景，在第 0 步编辑。';
  const locked=frame.mode!=='paused'||Boolean(frame.coach_trial)||pending;
  element('flow-panel').hidden=active||!origins.length||Boolean(frame.coach_trial);
  element('flow-file').disabled=locked;
  segments.inert = locked;
  element('flow-apply').disabled=locked||!flowPreview;
  element('flow-clear').hidden=element('flow-status').hidden=!active;
  const frozen=profile?.segmented && frame.state?.step>0;
  element('flow-clear').disabled=locked || frozen;
  element('flow-clear').title=frozen?'运行后分段发车已锁定，重新载入场景后可再配置。':'';
  element('flow-add').disabled=element('flow-check').disabled=locked;
  if(active)element('flow-status').textContent=profile.origins.length+' 个入口由流量表控制'+
    (profile.next?' · 第 '+profile.next+' 步切换':' · 持续生效')+(frozen?' · 分段已锁定':'');
}
element('flow-file').onchange=async event=>{
  const file=event.target.files[0];
  flowPreview=null;
  element('flow-apply').disabled=true;
  const revision=++flowRevision;
  if(!file)return;
  try {
    if(file.size>131072)throw new Error('文件不能超过 128 KiB。');
    const source=await file.text();
    if(revision===flowRevision)await previewFlow(source, true);
  } catch(error) { if(revision===flowRevision)element('flow-preview').textContent=error.message; }
};
async function previewFlow(source, imported = false) {
  const revision=++flowRevision, preview=element('flow-preview');
  try {
    const data={run_id:frame.run_id,expected_step:frame.state.step,source};
    const result=await readResponse(await fetch('/api/flow/preview',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}));
    if(revision!==flowRevision)return;
    if (imported) {
      segments.replaceChildren();
      for (const row of result.rows) {
        addFlowRow(result.segmented ? row : {...row, start_step:null, end_step:null});
      }
    }
    flowPreview=data;
    preview.textContent = '校验通过 · ' + result.rows.length + ' 行 · ' +
      new Set(result.rows.map(row => row.link_id)).size + ' 个入口。修改后需重新预览。';
    element('flow-apply').disabled=false;
  } catch(error) { if(revision===flowRevision)preview.textContent=error.message; }
};
element('flow-apply').onclick=async()=>{
  if(!flowPreview||pending)return;
  const data=flowPreview;
  pending=true;
  renderControls();
  try {
    acceptFrame(await readResponse(await fetch('/api/flow/apply',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})));
    feedback('流量表已校验，将在指定仿真步生效。');
  } catch(error) { feedback(error.message); }
  finally {pending=false;renderControls();}
};
element('flow-clear').onclick=()=>command('flow_clear',{run_id:frame.run_id,expected_step:frame.state.step});

function renderDemand() {
  const origins = frame.state?.editable_origins ?? [];
  element('demand-form').hidden = !origins.length;
  element('demand-hint').textContent = !origins.length ? '请载入含可编辑入口的场景。' :
    origins.length + ' 个可调入口 · ' + (frame.flow_profile?.origins?.length ? '流量表生效中' : '暂停后可编辑');
  const key = JSON.stringify([frame.run_id, frame.scenario, origins]);
  if (key === originKey) return;
  originKey = key;
  element('flow-template').href='data:text/csv;charset=utf-8,'+encodeURIComponent(
    'link_id,start_step,end_step,vehicles_per_minute\n'+origins.map(o=>o.link_id+',,,'+o.vehicles_per_minute).join('\n'));
  const picker = element('origin');
  const selected = picker.value;
  picker.replaceChildren(...origins.map(origin => {
    const link = frame.geometry.links.find(link => link.id === origin.link_id);
    const label = link?.road_name || link?.label;
    const exit = frame.geometry.boundary_routes?.[origin.link_id];
    const exits = Array.isArray(exit) ? exit : exit == null ? [] : [exit];
    const target = exits.length > 1 ? exits.length + ' 个出口' : exits.length ? 'R' + exits[0] : '';
    return new Option('R' + origin.link_id + (target ? ' → ' + target : '') + (label ? ' · ' + label : ''), origin.link_id);
  }));
  if (origins.some(origin => String(origin.link_id) === selected)) picker.value = selected;
  setOriginRate();
}

function phaseBlockedReason(junction, phase, step) {
  if (junction.cycle_seconds) return frame.policy === 'fixed' ? '' : '请先选择固定配时策略。';
  if (!(junction.configurable_phases ?? []).includes(phase))
    return '当前路口的相位配置不支持安全临时放行。';
  if (junction.actions.includes(phase)) return '';
  if (junction.stage === 'initial_hold') return '正在保留上一相位的最短绿灯，结束后才会进入安全切换。';
  if (junction.stage === 'yellow') return '正在执行黄灯过渡，结束前不能再次放行。';
  if (junction.stage === 'all_red') return junction.earliest_switch_time < 0 ?
    '全红等待路口内车辆驶离，清空后才能放行。' : '正在执行全红保护，结束前不能再次放行。';
  if (junction.stage === 'green' && junction.earliest_switch_time > step) {
    const remaining = junction.earliest_switch_time - step;
    return `当前相位仍需保持至少 ${remaining} 个仿真步的绿灯。${frame.mode === 'paused' ? '仿真已暂停，运行或单步后才会继续计时。' : ''}`;
  }
  return '引擎此刻未开放这个相位的放行请求。';
}

const signalDialog = element('signal-workbench');
const watchPanel = element('watch-panel');
document.body.append(watchPanel);
let previewSignalContext = null;
let currentScenarioPreview = null;
let scenarioPreviewRequest;
const presetDrafts = new Map();
let floatedFront;

function floatPlacement(panel) {
  if (panel.hidden || (panel.tagName === 'DIALOG' && !panel.open) || panel.classList.contains('tool-wide')) return;
  const desired = panel.floatPosition ?? {x: panel===signalDialog ? innerWidth-530 : 24, y: panel===signalDialog ? 70 : 130};
  const {width,height} = panel.getBoundingClientRect();
  panel.style.left = `${Math.max(8,Math.min(desired.x,innerWidth-width-8))}px`;
  panel.style.top = `${Math.max(8,Math.min(desired.y,innerHeight-height-8))}px`;
}

function setupFloatingPanel(panel) {
  const handle = panel.querySelector('[data-float-handle]');
  try {
    const saved = JSON.parse(localStorage.getItem(`simengpi.tool.position.${panel.id}`) ?? 'null');
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y)) panel.floatPosition = saved;
  } catch {}
  let dragWindow;
  const bringToFront = () => {
    if (floatedFront) delete floatedFront.dataset.front;
    floatedFront = panel;
    panel.dataset.front = 'true';
  };
  panel.addEventListener('pointerdown', bringToFront);
  panel.addEventListener('focusin', bringToFront);
  handle.addEventListener('pointerdown', event => {
    if (event.button !== 0 || event.target.closest('button') || panel.classList.contains('tool-wide')) return;
    const rect = panel.getBoundingClientRect();
    dragWindow = {dx:event.clientX-rect.left,dy:event.clientY-rect.top,id:event.pointerId};
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener('pointermove', event => {
    if (dragWindow?.id !== event.pointerId) return;
    panel.floatPosition = {x:event.clientX-dragWindow.dx,y:event.clientY-dragWindow.dy};
    floatPlacement(panel);
  });
  for (const type of ['pointerup','pointercancel','lostpointercapture']) handle.addEventListener(type, event => {
    if (dragWindow?.id !== event.pointerId) return;
    dragWindow = null;
    const rect = panel.getBoundingClientRect();
    panel.floatPosition = {x:rect.left,y:rect.top};
    try { localStorage.setItem(`simengpi.tool.position.${panel.id}`,JSON.stringify(panel.floatPosition)); } catch {}
  });
  addEventListener('resize', () => floatPlacement(panel));
  return bringToFront;
}

function showWorkbench(panel, toggle, wide) {
  if (panel.open) panel.close();
  panel.classList.toggle('tool-wide', wide);
  panel.style.left = panel.style.top = '';
  toggle.textContent = wide ? '返回悬浮' : '展开大视图';
  toggle.setAttribute('aria-pressed', String(wide));
  if (wide) panel.showModal();
  else { panel.show(); floatPlacement(panel); }
}
function setSignalSize(wide) {
  showWorkbench(signalDialog, element('signal-wide'), wide);
}
const entryDialog = element('entry-workbench');
setupFloatingPanel(entryDialog);
setupFloatingPanel(signalDialog);
element('entry-wide').onclick = () =>
  showWorkbench(entryDialog, element('entry-wide'), !entryDialog.classList.contains('tool-wide'));
element('entry-close').onclick = () => entryDialog.close();
entryDialog.addEventListener('keydown', event => {
  if (event.key === 'Escape') { event.preventDefault(); entryDialog.close(); }
});
setupFloatingPanel(watchPanel);
element('signal-wide').onclick = () => setSignalSize(!signalDialog.classList.contains('tool-wide'));
element('signal-close').onclick = () => signalDialog.close();
signalDialog.addEventListener('close', () => {
  if (!signalDialog.open) { phaseFocus=undefined; drawMap(); }
  if (!signalDialog.open && previewSignalContext) {
    drawScenarioPreview(previewSignalContext.geometry);
    previewSignalContext = null;
    renderSignals(); renderControls();
  }
});
element('signal-open').onclick = () => {
  previewSignalContext = null;
  renderSignals(); renderControls();
  setSignalSize(false);
};
element('watch-wide').onclick = () => {
  const wide = watchPanel.classList.toggle('tool-wide');
  const button = element('watch-wide');
  button.textContent = wide ? '返回悬浮' : '展开大视图';
  button.setAttribute('aria-pressed', String(wide));
  watchPanel.style.left = watchPanel.style.top = '';
  if (!wide) floatPlacement(watchPanel);
};

const programFile = element('program-file');
const programStatus = element('program-status');
function updateProgramControls(ready) {
  const panel = element('program-panel');
  panel.hidden = Boolean(previewSignalContext || replayFrames || !frame?.state ||
    !frame.signals?.some(c => c.cycle_seconds && c.phases.some(p => p.movements?.length)));
  const run = JSON.stringify([frame?.session_id,frame?.run_id]);
  if (panel.dataset.run !== run) {
    programFile.value = '';
    programStatus.textContent = '';
    panel.dataset.run = run;
  }
  if (panel.hidden) return;
  const locked = !ready || frame.mode !== 'paused' || frame.state.step !== 0 || frame.policy !== 'fixed';
  programFile.disabled = locked;
  element('program-apply').disabled = locked || !programFile.files.length;
  element('program-clear').disabled = locked || !frame.signals.some(c => c.program);
}
for (const format of ['csv','json']) element('program-'+format).onclick = () => {
  const rows = signalProgramRows(frame.signals);
  if (!rows.length) return;
  const csv = format === 'csv';
  const content = csv ? '\ufeff'+[Object.keys(rows[0]),...rows.map(Object.values)].map(r=>r.join(',')).join('\r\n')
                      : JSON.stringify(rows,null,2);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([content],{type:csv?'text/csv;charset=utf-8':'application/json'}));
  link.download = 'signal-program.'+format;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};
programFile.onchange = () => { programStatus.textContent = ''; renderControls(); };
async function replaceSignalProgram(file) {
  const {run_id,session_id} = frame;
  try {
    if (file && file.size > 1024*1024) throw Error('请选择不超过 1 MiB 的方案。');
    const source = file ? await file.text() : null;
    if (frame.run_id !== run_id || frame.session_id !== session_id) return;
    const ok = await command('signal_import',{source,run_id,expected_step:0});
    if (frame.run_id !== run_id || frame.session_id !== session_id) return;
    if (!ok) programStatus.textContent = element('feedback').textContent;
    else {
      const count = frame.signals.filter(c=>c.program).length;
      programStatus.textContent = count ? '本次仿真已应用 '+count+' 个路口的流向方案。' : '已恢复导入前的各路口配时。';
    }
  } catch (error) { programStatus.textContent = error.message; }
}
element('program-apply').onclick = () => {
  if (programFile.files.length) replaceSignalProgram(programFile.files[0]);
};
element('program-clear').onclick = () => replaceSignalProgram(null);

const phaseCode=id=>'P'+(id+1);
let phaseFocus;
function phaseDiagram(phase,geometry,ySign) {
  const ns='http://www.w3.org/2000/svg';
  const svg=document.createElementNS(ns,'svg'), sides=new Set();
  svg.setAttribute('viewBox','-32 -32 64 64');
  svg.setAttribute('aria-hidden','true');
  const lines=new Map(geometry.links.map(link=>[link.id,link.points]));
  const bearing=(points,incoming)=>{
    if(!points?.length)return;
    const p=incoming?points.at(-1):points[0];
    for(let i=1;i<points.length;i++){
      const q=incoming?points.at(-1-i):points[i];
      if(q[0]!==p[0]||q[1]!==p[1])return Math.atan2(ySign*(q[1]-p[1]),q[0]-p[0]);
    }
  };
  const path=(d,color)=>{
    const shape=document.createElementNS(ns,'path');
    shape.setAttribute('d',d);shape.setAttribute('stroke',color);shape.setAttribute('fill','none');
    shape.setAttribute('stroke-width','2.7');shape.setAttribute('stroke-linecap','round');svg.append(shape);
  };
  const point=(angle,r,offset=0)=>[Math.cos(angle)*r-Math.sin(angle)*offset,Math.sin(angle)*r+Math.cos(angle)*offset].join(' ');
  const dirs=['东','东南','南','西南','西','西北','北','东北'];
  let incomplete=false;
  const arrows = phase.movements?.length ? phase.movements.map(([link_id,exit_link_id])=>({link_id,exit_link_id})) : phase.approaches;
  for(const a of arrows){
    const incoming=bearing(lines.get(a.link_id),true);
    if(incoming===undefined)continue;
    sides.add(dirs[(Math.round(incoming*4/Math.PI)+8)%8]);
    const outgoing=bearing(lines.get(a.exit_link_id),false);
    const color='var(--accent)';
    if(outgoing===undefined){
      incomplete=true;
      path('M'+point(incoming,27)+' L'+point(incoming,5)+' M'+point(incoming,11,4)+' L'+point(incoming,5)+' L'+point(incoming,11,-4),'var(--info)');
    }else{
      path('M'+point(incoming,27,-3)+' L'+point(incoming,9,-3)+' Q0 0 '+point(outgoing,9,3)+' L'+point(outgoing,25,3)+' M'+point(outgoing,19,-1)+' L'+point(outgoing,25,3)+' L'+point(outgoing,19,7),color);
    }
  }
  const direction = phase.movements?.length ? [...new Set(phase.movements.map(m=>({L:'左转',S:'直行',R:'右转'})[m[2]]))].join('、') :
    ['左转','直行','右转'][phase.direction]??'入口放行';
  const name=[...sides].join('、');
  return {svg,caption:(name?name+'侧 · ':'')+direction,incomplete};
}

// Keep separate phases stationary when they happen to show the same color.
// The center is a fractional lane coordinate, measured from the left edge.
function groupSignalLanes(lanes) {
  const adjacent = (a,i) => lanes.get(`${a.link_id}/${i}`)?.phase === a.phase;
  for (const a of lanes.values()) {
    a.head = !adjacent(a,a.lane_id+1);
    if (!a.head) continue;
    let first = a.lane_id;
    while (first>0 && adjacent(a,first-1)) first--;
    a.centerLane = (first+a.lane_id+1)/2;
  }
}

// "enabled" reports external control. Imported OSM cycles and native
// fixed plans continue to gate traffic even without a manual controller.
function mapSignals(signals) {
  const lanes = new Map();
  for (const j of signals ?? []) {
    const cycle = j.stage === 'fixed' ? j.cycle_seconds : j.native_cycle;
    if (j.enabled === false && !(cycle > 0)) continue;
    for (const phase of j.phases) {
      if (!Object.hasOwn(colors,phase.color)) continue;
      for (const a of phase.approaches) {
        const key = `${a.link_id}/${a.lane_id}`;
        // A shared lane may serve multiple phases. A later red must not hide
        // its active green. Preserve exit-specific colors for the inspector.
        const old = lanes.get(key);
        const light = old && 'RYG'.indexOf(old.color) >= 'RYG'.indexOf(phase.color)
          ? old : {...a, phase, color:phase.color, cross:j.cross_id, cycle};
        if (j.program) {
          light.exits = old?.exits ?? new Map();
          for (const id of a.exit_link_ids) {
            if (!light.exits.has(id) || 'RYG'.indexOf(light.exits.get(id)) < 'RYG'.indexOf(phase.color))
              light.exits.set(id,phase.color);
          }
        }
        lanes.set(key,light);
      }
    }
  }
  groupSignalLanes(lanes);
  return [...lanes.values()];
}

function approachLight(linkId,laneId) {
  const lights = mapSignals(frame.signals).filter(a=>a.link_id===linkId &&
    (laneId == null || a.lane_id===laneId));
  if (!lights.length) return null;
  const {cross,cycle,color} = lights[0];
  if (lights[0].exits) {
    const entries = [...new Map(lights.flatMap(a=>[...a.exits]))];
    const text = entries.map(([id,value])=>'往 R'+id+' '+colors[value]).join('、');
    return {color:entries.every(([,value])=>value===color)?color:null,text:text+' · 路口 '+cross+' · 周期 '+cycle+' 秒'};
  }
  const same = lights.every(a=>a.color===color);
  const label = same ? colors[color] : lights.map(a=>`车道 ${a.lane_id} ${colors[a.color]}`).join('、');
  return {color:same ? color : null,
    text:`${label} · 路口 ${cross}` + (cycle>0 ? ` · 仿真周期 ${cycle} 秒` : '')};
}

function signalCountdown(c,step,policy) {
  if (c.cycle_seconds) {
    if (step < c.cycle_start) return ' · 全红对齐剩余 '+(c.cycle_start-step)+' 秒';
    let elapsed = (step - c.cycle_start) % c.cycle_seconds;
    for (const phase of [...c.phases].sort((a,b) => a.id - b.id)) {
      for (const [label, seconds] of [['绿灯', phase.green], ['黄灯', phase.yellow ?? c.yellow], ['全红', phase.all_red ?? c.all_red]]) {
        if (elapsed < seconds) return ' · ' + phaseCode(phase.id) + ' ' + label + '剩余 ' + (seconds - elapsed) + ' 秒';
        elapsed -= seconds;
      }
    }
    return '';
  }
  if(!Number.isInteger(c.earliest_switch_time)||c.earliest_switch_time<0||c.stage==='legacy'||c.stage==='fixed')return '';
  let deadline=c.earliest_switch_time;
  let label='最早切换还需';
  if(c.stage==='green'){
    const start=deadline-c.min_green, held=c.manual_override;
    if(held && held.phase_id===c.current_phase){
      deadline=Math.max(held.requested_step,start)+held.hold_steps;label='临时保持剩余';
    }else if(policy==='fixed' && c.fixed_plan?.[c.current_phase]){
      deadline=start+c.fixed_plan[c.current_phase];label='计划绿灯剩余';
    }
  }
  return deadline>step?' · '+label+' '+(deadline-step)+' 步':'';
}

function renderSignals() {
  const container = element('signals');
  const preview = previewSignalContext;
  const startup = !replayFrames && !preview && frame?.state?.step === 0;
  const getSignals = () => preview?.signals ?? (startup && frame.startup_signals?.length ? frame.startup_signals : frame?.signals ?? []);
  const signals = getSignals();
  const contextKey = preview ? `preset:${preview.scenario}` : `run:${frame?.run_id}:${startup && frame.startup_signals?.length ? 'setup' : 'active'}`;
  const desired = !preview && selection?.kind === 'junction' ? selection.id : null;
  const key = JSON.stringify([contextKey, signals.map(c => [c.cross_id, c.configurable_phases,
    c.program && [c.program.start_step, c.phases.map(p => p.movements)]])]);
  const current = () => getSignals().find(c => c.cross_id === Number(container.querySelector('select')?.value));
  function showJunction() {
    const junction = current();
    if (!junction) return;
    const form = container.querySelector('.signal-config');
    const imported = Boolean(junction.cycle_seconds);
    const ids = junction.configurable_phases ?? [];
    const phases = imported ? [...junction.phases].sort((a,b) => a.id - b.id) : junction.phases;
    const names = [];
    const savedDraft = preview && presetDrafts.get(preview.scenario)?.get(junction.cross_id);
    const order = savedDraft?.map(row => row[0]) ?? junction.fixed_order ?? [0, 3, 1, 4, 2, 5].filter(id => ids.includes(id));
    phaseFocus=undefined;
    form.replaceChildren();
    if (imported && !replayFrames) {
      container.querySelector('.signal-workbench-body > p').textContent = junction.program ?
        '按文件相位编号依次放行。共用车道只要有一个方向放行就显示绿灯，请查看各流向灯色。' :
        '默认按进口轮换。开跑前立即应用，开跑后在周期起点生效。单周期调整只改变一次绿灯，之后自动恢复。';
    }
    const orderLabel = document.createElement('label');
    const orderInput = document.createElement('input');
    orderInput.type = 'text';
    orderInput.value = order.map(phaseCode).join(', ');
    orderLabel.append('轮转顺序（P 编号，逗号分隔）', orderInput);
    const rows = document.createElement('div');
    rows.className = 'signal-phase-grid';
    const duration = new Map();
    const timing = document.createElement('div');
    timing.className = 'signal-timing';
    const controls = document.createElement('div');
    controls.className = 'signal-actions';
    const makeButton = (label, handler) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.onclick = handler;
      return button;
    };
    const holdLabel = document.createElement('label');
    const hold = document.createElement('input');
    hold.type = 'number'; hold.min = junction.min_green; hold.max = 300; hold.value = 15;
    holdLabel.append(imported ? '单周期调整绿灯（秒）' : '临时绿灯保持（仿真步）', hold);
    for (const phase of phases) {
      const row = document.createElement('div');
      row.className = 'signal-phase-row';
      const label = document.createElement('button');
      label.type='button';
      label.className='signal-phase-title';
      const diagram=phaseDiagram(phase,preview?.geometry??frame.geometry,!preview&&frame.berlin_trial?1:-1);
      const caption=document.createElement('span');
      caption.textContent=phaseCode(phase.id)+' · '+diagram.caption;
      label.append(diagram.svg,caption);
      label.setAttribute('aria-pressed','false');
      label.onclick=()=>{
        const active=label.getAttribute('aria-pressed')!=='true';
        rows.querySelectorAll('.signal-phase-title').forEach(el=>el.setAttribute('aria-pressed','false'));
        label.setAttribute('aria-pressed',String(active));
        const live=frame?.signals?.find(c=>c.cross_id===junction.cross_id)?.phases.find(p=>p.id===phase.id);
        phaseFocus=active&&!preview ? (live??phase).approaches : undefined;
        if(preview)drawScenarioPreview(preview.geometry,active?phase.approaches:[]);
        else drawMap();
      };
      const roads = [...new Set(phase.approaches.map(a => {
        const link = (preview?.geometry ?? frame?.geometry)?.links.find(l=>l.id===a.link_id);
        return imported ? (link?.road_name || link?.label || '进口') + ' · R' + a.link_id : link?.label || '道路 ' + a.link_id;
      }))];
      if (junction.program) {
        roads.splice(0, roads.length, ...phase.movements.map(([a,b,t]) =>
          'R'+a+' → R'+b+' '+({S:'直行',L:'左转',R:'右转'})[t]));
      }
      names.push(roads.join('、'));
      label.title = '点击高亮进口 · 引擎 ID '+phase.id+(diagram.incomplete?' · 蓝箭头仅表示入口，出口未确认':'');
      const roadNames = document.createElement('small');
      roadNames.textContent = 'ID '+phase.id+' · '+(roads.join('、') || '没有关联入口')+(diagram.incomplete?' · 蓝箭头仅示入口':'');
      const state = document.createElement('span');
      state.dataset.phaseState = phase.id;
      const editor = document.createElement('label');
      editor.className = 'signal-duration';
      if (ids.includes(phase.id)) {
        const durationField = document.createElement('input');
        durationField.type = 'number'; durationField.min = junction.min_green; durationField.max = 300;
        durationField.value = savedDraft?.find(row=>row[0]===phase.id)?.[1] ?? junction.fixed_plan?.[phase.id] ?? Math.max(junction.min_green, 10);
        durationField.setAttribute('aria-label', `相位 ${phase.id} 绿灯步数`);
        duration.set(phase.id, durationField);
        editor.append('绿灯步数', durationField);
      } else {
        editor.textContent = '不可配置';
      }
      const intervene = makeButton(imported ? '单周期调整' : '临时放行', async () => {
          if (intervene.getAttribute('aria-disabled') === 'true') return;
          if (!hold.reportValidity() || !hold.value) return;
          await signalCommand('phase_intervene', {phase_id: phase.id, hold_steps: Number(hold.value)},
            imported ? '已提交，仅在一个完整周期内调整该进口绿灯。' : '请求已接受，实际放行以引擎状态为准。');
      });
      intervene.dataset.phase = phase.id;
      intervene.setAttribute('aria-label', imported ? '单周期调整 ' + phaseCode(phase.id) : `临时放行相位 ${phase.id}`);
      const hint = document.createElement('span');
      hint.className = 'phase-tooltip';
      hint.id = `phase-reason-${phase.id}`;
      hint.setAttribute('role', 'tooltip');
      const action = document.createElement('div');
      action.className = 'phase-intervene';
      if (!junction.program) action.append(intervene, hint);
      row.append(label, state, roadNames, editor, action);
      rows.append(row);
    }
    const message = container.querySelector('.signal-feedback');
    message.textContent = '';
    async function signalCommand(action, data, success) {
      if (preview && action === 'phase_plan') {
        if (!presetDrafts.has(preview.scenario)) presetDrafts.set(preview.scenario,new Map());
        const drafts = presetDrafts.get(preview.scenario);
        if (data.plan) drafts.set(junction.cross_id,data.plan);
        else drafts.delete(junction.cross_id);
        try { localStorage.setItem('simengpi.phaseDrafts', JSON.stringify([...presetDrafts].map(([name,plans])=>[name,[...plans]]))); } catch {}
        message.textContent = data.plan ? '预案已保存。下次从场景选择器载入此路网时提交给引擎。' : '已清除该路口预案。';
        renderSignals(); renderControls();
        return true;
      }
      const selectedRun = frame.run_id;
      const ok = await command(action, {cross_id:junction.cross_id, run_id:selectedRun, ...data});
      if (message.isConnected && frame.run_id === selectedRun && current()?.cross_id === junction.cross_id) {
        message.textContent = ok ? success : element('feedback').textContent;
      }
      return ok;
    }
    if (imported) {
      if (!replayFrames && !junction.program) {
        const editor = signalTimingEditor('路口 ' + junction.cross_id, junction.cycle_plan ?? junction.cycle_default, names);
        const save = makeButton('应用固定方案', async () => {
          const value = editor.read();
          if (!value) return;
          await signalCommand('phase_plan', {
            plan:value.green.map((g,i) => [i,g]), yellow:value.yellow, all_red:value.all_red
          }, '已保存到本次仿真。下方相位卡显示实际配时。');
        });
        save.dataset.signalSave = '';
        const clear = makeButton('恢复载入配时', async () => {
          if (await signalCommand('phase_plan', {plan:null}, '已取消自定义方案。') && form.isConnected &&
              current()?.cross_id === junction.cross_id) {
            showJunction();
            renderSignals();
            renderControls();
          }
        });
        clear.dataset.signalClear = '';
        controls.append(save, clear);
        timing.append(holdLabel);
        form.append(editor.panel, controls, timing);
      }
      form.append(rows);
      return;
    }
    const submitPlan = async closeAfter => {
      const raw = orderInput.value.trim().split(/[,，]/).map(v => v.trim());
      const sequence = raw.map(v=>/^P/i.test(v)?Number(v.slice(1))-1:Number(v));
      if (raw.some(v=>!/^P?\d+$/i.test(v)) || sequence.length !== ids.length ||
          new Set(sequence).size !== ids.length || sequence.some(id => !duration.has(id))) {
        message.textContent = '请在轮转顺序中填写所有可配置的相位编号，每个一次。';
        return;
      }
      for (const field of duration.values()) if (!field.reportValidity() || !field.value) return;
      const ok = await signalCommand('phase_plan', {plan:sequence.map(id => [id, Number(duration.get(id).value)])},
        startup ? '本轮预案已保存，将在第一仿真步核验后启用。' : '固定方案已保存到本次仿真，下次安全切换时采用。');
      if (ok && closeAfter && signalDialog.open) signalDialog.close();
    };
    const save = makeButton(preview || startup ? '保存配时预案' : '应用固定方案', () => submitPlan(false));
    const saveClose = makeButton('保存并关闭', () => submitPlan(true));
    save.dataset.signalSave = '';
    saveClose.dataset.signalSave = '';
    const clear = makeButton('清除自定义方案', async () => {
      if (await signalCommand('phase_plan', {plan:null}, '已清除自定义方案。')) {
        orderInput.value = [0,3,1,4,2,5].filter(id => ids.includes(id)).map(phaseCode).join(', ');
        for (const field of duration.values()) field.value = Math.max(junction.min_green, 10);
        updateCycle();
      }
    });
    clear.dataset.signalClear = '';
    controls.append(save, saveClose, clear);
    const cycle = document.createElement('output');
    cycle.className = 'signal-cycle';
    function updateCycle() {
      const values = [...duration.values()];
      const total = values.reduce((sum,field) => sum + field.valueAsNumber + junction.yellow + junction.all_red,0);
      cycle.textContent = values.every(f=>f.value && f.checkValidity())
        ? `方案总周期 ${total} 秒 · 含 ${values.length} 次黄灯和全红，清空延时另计`
        : '请补全各相位绿灯时间';
    }
    if (duration.size) {
      form.append(cycle);
      rows.addEventListener('input',updateCycle);
      updateCycle();
    }
    if (ids.length >= 2) timing.append(orderLabel);
    if (ids.length) timing.append(holdLabel);
    if (timing.childElementCount) form.append(timing);
    form.append(rows);
    if (ids.length >= 2) form.append(controls);
  }
  if (signalKey !== key) {
    signalKey = key;
    container.replaceChildren();
    if (!signals.length) {
      container.textContent = frame?.state?.step === 0 ? '推进一仿真步后查看路口相位。' : '当前场景没有活动信号控制器。';
      if (!preview) {
        element('signal-summary').textContent = container.textContent;
        element('signal-open').disabled = true;
        if (signalDialog.open) signalDialog.close();
      }
      return;
    }
    element('signal-open').disabled = false;
    const label = document.createElement('label');
    const picker = document.createElement('select');
    const previous = container.dataset.selected;
    picker.replaceChildren(...signals.map(c => new Option(`路口 ${c.cross_id}`, c.cross_id)));
    if (signals.some(c=>String(c.cross_id)===previous)) picker.value = previous;
    label.append('选择路口', picker);
    const status = document.createElement('p');
    status.className = 'signal-stage';
    const config = document.createElement('div');
    config.className = 'signal-workbench-body';
    const note = document.createElement('p');
    note.textContent = signals.every(c=>c.cycle_seconds) ? (replayFrames ? '录制的进口配时与灯色' :
      '固定配时下按进口轮换。开跑前立即应用，开跑后在周期起点生效。单周期调整只改变一次绿灯，之后自动恢复。') :
      preview || startup ? '这是开跑前的配时预案，不表示当前灯色。引擎在第一仿真步核验后采用。' :
      '绿灯步数可编辑。黄灯和全红由引擎执行，路口未清空时会延长全红。临时干预结束后恢复自动控制。';
    const defaults = document.createElement('p');
    defaults.textContent = '未设置自定义方案时，输入框是建议值。路口首次接管后，清除自定义方案会采用默认安全轮转。';
    defaults.hidden = signals.every(c=>c.cycle_seconds);
    const form = document.createElement('div');
    form.className = 'signal-config';
    const message = document.createElement('p');
    message.className = 'signal-feedback';
    message.setAttribute('role', 'status');
    config.append(note, form, message, defaults);
    container.append(label, status, config);
    picker.onchange = () => { showJunction(); renderSignals(); renderControls(); if(preview)drawScenarioPreview(preview.geometry);else drawMap(); };
    container.dataset.mapJunction = '';
    showJunction();
  }
  if (!signals.length) return;
  const picker = container.querySelector('select');
  if (String(desired ?? '') !== container.dataset.mapJunction) {
    container.dataset.mapJunction = String(desired ?? '');
    if (signals.some(c=>c.cross_id===desired)) {
      if (picker.value !== String(desired)) { picker.value = desired; showJunction(); }
    }
  }
  container.dataset.selected = picker.value;
  const junction = current();
  const active = junction.phases.filter(p=>p.color==='G').map(p=>p.id);
  const target = junction.stage !== 'green' && junction.target_phase >= 0 ? ` · 等待 ${phaseCode(junction.target_phase)}` : '';
  const strategy = junction.cycle_seconds ? ({custom:'本地信号公式', actuated:'排队感应', pressure:'队列压力'}[frame.policy] ?? '导入路口') :
    preview || startup ? '预配置 · 未开始' : junction.manual_override ? `临时干预 · ${phaseCode(junction.manual_override.phase_id)} / ${junction.manual_override.hold_steps} 步` :
    frame.policy !== 'fixed' ? '自动策略' : junction.fixed_plan ? '自定义固定轮转' :
    junction.managed_fixed ? '默认安全轮转' : '场景原始配时';
  const waiting = junction.stage === 'all_red' && junction.earliest_switch_time < 0 ? ' · 等待路口清空' : '';
  const plan = junction.fixed_plan;
  const currentCycle = junction.cycle_seconds ?? ((preview || startup || frame.policy === 'fixed') && plan
    ? Object.values(plan).reduce((sum,g)=>sum+g+junction.yellow+junction.all_red,0)
    : frame.policy === 'fixed' && !junction.managed_fixed ? junction.native_cycle : null);
  const cycleText = currentCycle ? ` · 总周期 ${currentCycle} 秒` :
    !startup && !preview && frame.policy !== 'fixed' ? ' · 动态周期' : '';
  container.querySelector('.signal-stage').textContent = `${strategy} · ${stageLabels[junction.stage] ?? junction.stage}${active.length ? ' · 绿灯 ' + active.map(phaseCode).join('、') : ''}${target}${waiting} · 黄灯 ${junction.yellow} 步 / 全红至少 ${junction.all_red} 步` + cycleText + (startup||preview?'':signalCountdown(junction,frame.state.step,frame.policy));
  if (junction.program) {
    const info = junction.program;
    const next = info.next_boundary == null ? '' : ' · 下次切换第 '+info.next_boundary+' 步，P1 第 '+info.next_green+' 步放行';
    container.querySelector('.signal-stage').textContent = '流向控制 · 时段起点 '+info.start_step+' 步 · 相位差 '+info.offset+' 秒'+
      cycleText+signalCountdown(junction,frame.state?.step ?? 0,frame.policy)+next;
  } else if (junction.cycle_seconds && !replayFrames) {
    const once = junction.cycle_once;
    const base = junction.cycle_plan ?? junction.cycle_default;
    const pendingPlan = base.yellow !== junction.yellow || base.all_red !== junction.all_red ||
      junction.phases.some(p => p.green !== base.green[p.id]);
    const step = frame.state.step;
    const next = step + junction.cycle_seconds - (step - junction.cycle_start) % junction.cycle_seconds;
    const note = frame.policy !== 'fixed' ? '切换到固定配时后可编辑' :
      once ? phaseCode(once.phase_id) + ' 单周期绿灯 ' + once.hold_steps + ' 秒 · 第 ' + once.effective_step + ' 步生效' :
      pendingPlan ? '待生效 · 第 ' + next + ' 步切换到 ' + signalCycle(base) + ' 秒周期' : junction.cycle_plan ? '自定义方案已生效' : '执行载入配时';
    container.querySelector('.signal-stage').textContent += ' · ' + note;
    for (const input of container.querySelectorAll('input')) input.disabled = frame.policy !== 'fixed';
  }
  if (!preview) element('signal-summary').textContent = `路口 ${junction.cross_id} · ${junction.program ? '流向控制' : startup && !junction.cycle_seconds ? '可预配置' : stageLabels[junction.stage] ?? junction.stage}${target}${waiting}` + cycleText;
  for (const phase of junction.phases) {
    const state = container.querySelector(`[data-phase-state="${phase.id}"]`);
    state.textContent = preview || (startup && !junction.cycle_seconds) ? '未开始' : colors[phase.color] ?? phase.color;
    if (phase.green != null) {
      const red = junction.cycle_seconds - phase.green - (phase.yellow ?? junction.yellow);
      state.closest('.signal-phase-row').querySelector('.signal-duration').textContent =
        '绿灯 '+phase.green+' 秒'+(junction.program?' · 黄灯 '+phase.yellow+' 秒 · 全红 '+phase.all_red+' 秒':'')+(junction.cycle_seconds && red >= 0 ? ' · 红灯 '+red+' 秒 · 绿信比 '+(100 * phase.green / junction.cycle_seconds).toFixed(2)+'%' : '');
    }
    state.className = `signal-color phase-${phase.color}`;
    const button = container.querySelector(`[data-phase="${phase.id}"]`);
    if (button) button.dataset.reason = preview || startup ? '' : phaseBlockedReason(junction, phase.id, frame.state.step);
  }
  for (const save of container.querySelectorAll('[data-signal-save]')) save.dataset.available = Boolean(preview) || frame.policy === 'fixed';
  const clear = container.querySelector('[data-signal-clear]');
  if (clear) clear.dataset.available = preview ? Boolean(presetDrafts.get(preview.scenario)?.has(junction.cross_id)) :
    Boolean(junction.fixed_plan || (frame.policy === 'fixed' && (junction.cycle_plan || junction.cycle_once)));
}

function objectMetric(label, value, wide = false) {
  const row = document.createElement('div');
  if (wide) row.classList.add('is-wide');
  const title = document.createElement('dt'), data = document.createElement('dd');
  title.textContent = label;
  data.textContent = value;
  row.append(title,data);
  return row;
}

function isApproachStop(vehicle) {
  return !vehicle.in_cross && vehicle.speed === 0 &&
    vehicle.remaining_cells >= 0 && vehicle.remaining_cells < APPROACH_CELLS;
}

function laneRuleText(link, lane) {
  if (!link?.osm || link.end_junction==null) return '';
  const names={left:'左转',through:'直行',right:'右转',slight_right:'向右前方',slight_left:'向左前方',
    sharp_left:'急左转',sharp_right:'急右转',reverse:'掉头'};
  const tags=link.osm.turns;
  const recorded=tags.length && tags.length!==link.lanes ? '车道数不匹配' :
    tags[lane]?.filter(t=>t && t!=='none').map(t=>names[t]??t).join('＋') || '未标';
  const moves=link.movements.filter(m=>m.lanes.includes(lane));
  const actual=['left','through','right'].filter(t=>moves.some(m=>m.turn===t)).map(t=>names[t]);
  const label=moves.some(m=>m.rule==='keep_right') ? '仿真规则' : '可通行';
  return `OSM ${recorded} · ${label} ${actual.join('＋')||'无可用转向'}`;
}

function drawLaneBars(link, vehicles) {
  const counts = Array.from({length:link.lanes},()=>({total:0,queued:0}));
  for (const vehicle of vehicles) {
    const lane = counts[vehicle.lane_id];
    if (!lane) continue;
    lane.total++;
    if (isApproachStop(vehicle)) lane.queued++;
  }
  const max = Math.max(1,...counts.map(lane=>lane.total));
  element('selection-lane-bars').replaceChildren(...counts.map((lane,index)=>{
    const li = document.createElement('li'), name = document.createElement('span'), count = document.createElement('span');
    const track = document.createElement('span');
    track.className = 'lane-track';
    track.setAttribute('aria-hidden','true');
    const other = document.createElement('i'), stopped = document.createElement('i');
    other.style.width = `${100 * (lane.total - lane.queued) / max}%`;
    stopped.style.width = `${100 * lane.queued / max}%`;
    track.append(other,stopped);
    name.textContent = `车道 ${index}`;
    count.textContent = `${lane.total} 辆 · 停 ${lane.queued}`;
    count.setAttribute('aria-label',`${lane.total} 辆在道，${lane.queued} 辆在末端静止`);
    li.append(name,track,count);
    const rules=laneRuleText(link,index);
    if (rules) {
      const note=document.createElement('span');
      note.className='lane-rule';
      note.textContent=rules;
      li.append(note);
    }
    return li;
  }));
}

function drawObjectSpeed(series,title,unit) {
  speedView = {series,title,unit};
  renderObjectSpeedPlot();
}

function renderObjectSpeedPlot() {
  if (!speedView || element('selection-speed').hidden) return;
  const {series,title,unit} = speedView;
  const svg = element('selection-speed-plot');
  const stats = element('selection-speed-stats');
  const ns = 'http://www.w3.org/2000/svg';
  const values = series.filter(sample=>Number.isFinite(sample.speed));
  element('selection-speed-title').textContent = title;
  const units = frame?.state?.units;
  element('selection-speed-units').textContent = units ?
    `1 步 = ${units.step_seconds} 秒 · 道路格 ${units.road_cell_m} m · 路口格 ${units.cross_cell_m} m（名义值）` :
    '缺少物理量纲，保留原始格/步。';
  svg.replaceChildren();
  svg.hidden = stats.hidden = !values.length;
  if (!values.length) {
    element('selection-speed-range').textContent = '暂无速度样本';
    return;
  }
  const append = (tag, attrs, text) => {
    const item = document.createElementNS(ns,tag);
    for (const [key,value] of Object.entries(attrs)) item.setAttribute(key,value);
    if (text !== undefined) item.textContent = text;
    svg.append(item);
  };
  const lo = series[0].step, hi = series.at(-1).step;
  const peak = Math.max(...values.map(sample=>sample.speed));
  const key = `${frame?.scenario}/${frame?.run_id}/${selection?.kind}/${selection?.id}/${unit}`;
  if (speedScaleKey !== key || replayFrames) { speedScaleKey = key; speedScaleMax = 0; }
  speedScaleMax = Math.max(speedScaleMax,peak,1);
  const rough = speedScaleMax / 3;
  const base = 10 ** Math.floor(Math.log10(rough));
  const division = base * [1,2,2.5,5,10].find(n=>n*base >= rough);
  const divisions = Math.ceil(speedScaleMax / division);
  const ceiling = division * divisions;
  const width = Math.max(120,svg.clientWidth || 240);
  svg.setAttribute('viewBox',`0 0 ${width} 112`);
  const left = 34, right = width-8, top = 18, bottom = 78;
  const xAt = step=>lo===hi ? (left+right)/2 : left+(right-left)*(step-lo)/(hi-lo);
  const yAt = speed=>bottom-(bottom-top)*speed/ceiling;
  const xy = ({step,speed}) => [xAt(step),yAt(speed)];
  const tick = (x,y,label,anchor='start')=>append('text',{x,y,class:'chart-label','text-anchor':anchor},label);
  tick(2,10,`速度（${unit}）`);
  for(let i=0;i<=divisions;i++){
    const value = i*division, y = yAt(value);
    append('path',{d:`M ${left} ${y} H ${right}`,class:'chart-grid'});
    tick(left-5,y+3,String(Number(value.toPrecision(7))),'end');
  }
  append('path',{d:`M ${left} ${top} V ${bottom} H ${right}`,class:'chart-axis'});
  const middle=Math.round((lo+hi)/2);
  const ticks = lo===hi ? [lo] : width>=180 && middle!==lo && middle!==hi ? [lo,middle,hi] : [lo,hi];
  ticks.forEach(value=>{
    const x=xAt(value);
    append('path',{d:`M ${x} ${bottom} v 3`,class:'chart-axis'});
    tick(x,93,String(value),lo===hi ? 'middle' : value===lo ? 'start' : value===hi ? 'end' : 'middle');
  });
  tick((left+right)/2,108,'仿真步','middle');
  let path='', connected=false;
  for (const sample of series) {
    if (!Number.isFinite(sample.speed)) { connected=false; continue; }
    path += `${connected?'L':'M'} ${xy(sample).join(' ')} `;
    connected=true;
  }
  append('path',{d:path,class:'chart-series'});
  const [cx,cy] = xy(values.at(-1));
  append('circle',{cx,cy,r:2.8,class:'chart-point'});
  const last = values.at(-1).speed, first = values[0].speed;
  const delta = last-first;
  const avg = values.reduce((sum,sample)=>sum+sample.speed,0)/values.length;
  stats.replaceChildren(
    objectMetric(`末次 · 第 ${values.at(-1).step} 步`,last.toFixed(1)),
    objectMetric('样本均值',avg.toFixed(1)),
    objectMetric('最低 / 最高',`${Math.min(...values.map(s=>s.speed)).toFixed(1)} / ${peak.toFixed(1)}`),
    objectMetric('首末变化',values.length>1?`${delta>0?'+':''}${delta.toFixed(1)}`:'—'));
  svg.setAttribute('aria-label',`${title}，从第 ${lo} 到第 ${hi} 步，速度刻度 0–${ceiling} ${unit}，${values.length} 个样本`);
  element('selection-speed-range').textContent = values.length === 1
    ? '仅有 1 个观测点，继续运行后显示走势'
    : `${values.length} 个观测点 · 无速度样本处不连线`;
}

function renderSelectionPreview() {
  const panel = element('selection-preview'), svg = element('selection-preview-map');
  panel.hidden = true;
  if (!selection || !frame?.geometry || !frame.state) return;
  const links = frame.geometry.links;
  const vehicle = selection.kind === 'vehicle' && frame.state.vehicles.find(v=>v.id===selection.id);
  const junction = selection.kind === 'junction' && frame.geometry.junctions.find(j=>j.id===selection.id);
  const link = selection.kind === 'link' ? links.find(l=>l.id===selection.id) : vehicle && links.find(l=>l.id===vehicle.link_id);
  const pin = vehicle ? [vehicle.x,vehicle.y] : junction ? [junction.x,junction.y] : null;
  if (pin ? !pin.every(Number.isFinite) : !link || selection.kind !== 'link') return;
  const points = pin ? [pin] : link.points;
  const minX = Math.min(...points.map(p=>p[0])), maxX = Math.max(...points.map(p=>p[0]));
  const minY = Math.min(...points.map(p=>p[1])), maxY = Math.max(...points.map(p=>p[1]));
  const ySign = frame.berlin_trial ? 1 : -1;
  const key = `${frame.scenario}/${frame.run_id}/${selection.kind}/${selection.id}`;
  const outside = pin && thumbnailCamera && (Math.abs(pin[0]-thumbnailCamera.cx)*thumbnailCamera.scale > 103 ||
    Math.abs(pin[1]-thumbnailCamera.cy)*thumbnailCamera.scale > 40);
  if (thumbnailCamera?.key !== key || outside) {
    thumbnailCamera = {key,cx:(minX+maxX)/2,cy:(minY+maxY)/2,
      scale:Math.min(185/Math.max(maxX-minX,120),68/Math.max(maxY-minY,94))};
  }
  const {cx,cy,scale} = thumbnailCamera;
  const at = ([x,y])=>[110+(x-cx)*scale,47+ySign*(y-cy)*scale];
  const ns = 'http://www.w3.org/2000/svg';
  const shape = (tag, attrs) => {
    const e=document.createElementNS(ns,tag);
    for (const [k,v] of Object.entries(attrs)) e.setAttribute(k,v);
    return e;
  };
  const road = (edge,active) => {
    const clean=edge.points.filter((p,i,a)=>!i || p[0]!==a[i-1][0] || p[1]!==a[i-1][1]);
    if (clean.length<2) return null;
    const stripe=roadStripe(clean.map(at),(frame.geometry.directed_import ? ySign : -ySign)*edge.lanes*(frame.geometry.lane_width ?? 10)*scale/2);
    return shape('polyline',{points:stripe.map(p=>p.join(',')).join(' '),class:(active?'mini-active':'mini-road') + (edge.truncated?' mini-cut':edge.completed?.length?' mini-complete':'')});
  };
  const background=links.filter(l=>l!==link).map(l=>road(l,false)).filter(Boolean);
  const highlight=link&&road(link,true);
  if(highlight)background.push(highlight);
  if(pin){
    const [cx,cy]=at(pin);
    background.push(shape('circle',{cx,cy,r:4.5,class:vehicle?'mini-dot vehicle-coordinate':'mini-dot'}));
  }
  const mark = pin ?? points[Math.floor(points.length/2)];
  const [px,py] = localXY(...mark);
  const unit = frame.state.units ? 'm' : '坐标单位';
  const format = v => (Math.abs(v)<.05 ? 0 : v).toFixed(1);
  const originX = cx-110/scale, originY = cy-ySign*47/scale;
  element('selection-preview-position').textContent =
    `${vehicle?'红点 · ':''}路网坐标（${unit}）：X ${format(px)} · Y ${format(py)}`;
  element('selection-preview-origin').textContent =
    `缩略图左上角对应路网 X ${format(localXY(originX,originY)[0])} · Y ${format(localXY(originX,originY)[1])}。路网中心为 (0, 0)。`;
  svg.replaceChildren(...background);
  svg.setAttribute('aria-label',`${element('selection').textContent}的局部路网`);
  panel.hidden = false;
}

function mapSelectionNote(name, meta = '') {
  const note = element('map-selection-note');
  note.hidden = !name;
  if (!name) return;
  const title = element('map-selection-name'), summary = element('map-selection-meta');
  if (title.textContent !== name) title.textContent = name;
  if (summary.textContent !== meta) summary.textContent = meta;
  summary.hidden = !meta;
}

function renderSelection() {
  updateWatchButton();
  const laneAlert=element('selection-lane-alert'), focus=selection?.laneFocus;
  laneAlert.hidden=!focus || !frame?.state;
  if (focus) laneAlert.textContent=`道路 ${focus.link_id} · 车道 ${focus.lane_id} · ${focus.reason === 'downstream' ?
    '下游堵满（定位时出口入口格已占用）' : focus.reason === 'green_wait' ? '绿灯亮了仍未放行（定位时观测）' : '末端静止（定位时观测）'}`;
  const detail = element('selection'), metrics = element('selection-metrics');
  const laneChart = element('selection-lanes'), speedChart = element('selection-speed');
  speedView = undefined;
  metrics.hidden = laneChart.hidden = speedChart.hidden = element('selection-preview').hidden = true;
  const history = replayFrames
    ? replayFrames.slice(Math.max(0, localIndex()-OBJECT_HISTORY_LIMIT+1),
        localIndex()+1).map(sample=>sample.state).filter(Boolean)
    : objectFrames;
  const units = frame?.state?.units;
  const display = units ? selectedSpeedUnit() : {factor:1,label:'道路格/步'};
  const formattedSpeed = speed => Number.isFinite(speed) ? (speed*display.factor).toFixed(1) : '暂无';
  if (!selection) {
    mapSelectionNote('');
    detail.textContent = '点击地图上的车辆、道路或路口。';
  } else if (selection.kind === 'vehicle') {
    const vehicle = frame?.state?.vehicles.find(item => item.id === selection.id);
    if (!vehicle) {
      mapSelectionNote(`车辆 ${selection.id}`, '已离开当前路网');
      detail.textContent = `车辆 ${selection.id} 已离开当前路网。`;
      return;
    }
    const fleetName = fleetLabels[vehicle.display_vehicle_type];
    const vehicleName = vehicle.name ? `${vehicle.name} · UID ${vehicle.id}` :
      fleetName ? `${fleetName} · UID ${vehicle.id}` : `车辆 ${vehicle.id}`;
    detail.textContent = vehicleName;
    const position = vehicle.in_cross ? `路口 ${vehicle.cross_id} · 通道 ${vehicle.cross_lane_id}` :
      `道路 ${vehicle.link_id} · 车道 ${vehicle.lane_id}`;
    const rawSpeed = v=>units ? v?.speed_mps : v && v.in_cross===vehicle.in_cross ? v.speed : undefined;
    const vehicleSpeed = rawSpeed(vehicle);
    const series = history.map(state=>({step:state.step,speed:rawSpeed(state.vehicles.find(v=>v.id===vehicle.id))}));
    const previous = series.findLast(p=>p.step < frame.state.step && Number.isFinite(p.speed));
    const acceleration = previous && (vehicleSpeed-previous.speed) /
      ((frame.state.step-previous.step)*(units?.step_seconds ?? 1));
    const speedLabel = !units && vehicle.in_cross ? '路口格/步' : display.label;
    mapSelectionNote(vehicleName, `${position} · ${formattedSpeed(vehicleSpeed)} ${speedLabel}`);
    const [localX,localY] = localXY(vehicle.x,vehicle.y);
    const coordinates = Number.isFinite(vehicle.x) && Number.isFinite(vehicle.y) ?
      `X ${localX.toFixed(1)} · Y ${localY.toFixed(1)}` : '暂无坐标';
    const light = !vehicle.in_cross && approachLight(vehicle.link_id,vehicle.lane_id);
    const held = vehicle.remaining_cells===0 && light && ['R','Y'].includes(light.color);
    const waitReason = {
      boundary_queue: '路网入口等待下游排队缓解',
      downstream: '等候下游车道腾出空间',
      storage: '等待下游队列腾出安全空位',
      turn_lane: '等待可用转向车道',
      reserved: '下游空位已预留',
      conflict: '避让相交或合流车辆'
    }[vehicle.junction_wait];
    const waitingFor = (vehicle.receiving_link_id >= 0 ? ' · R'+vehicle.receiving_link_id : '') +
      (vehicle.blocking_vehicle_id >= 0 ? ' · 前车 '+vehicle.blocking_vehicle_id : '');
    metrics.replaceChildren(...(fleetName ? [objectMetric('演示车型', fleetName)] : []),
      objectMetric('当前位置',position,true),objectMetric(units?'路网坐标（m）':'路网坐标',coordinates,true),
      objectMetric(`速度（${speedLabel}）`,formattedSpeed(vehicleSpeed)),objectMetric(units?'加速度（m/s²，估算）':'格/步²（估算）',
        Number.isFinite(acceleration)?acceleration.toFixed(2):'暂无'),
      objectMetric('观测状态',vehicle.speed === 0 ?
        (vehicle.in_cross ? '路口内静止' : held ? `停在进口，当前为${colors[light.color]}` : waitReason ? waitReason+waitingFor : '停车，原因未判定') :
        (vehicle.in_cross ? '通过路口' : '在路段行驶'),true));
    if (light) metrics.append(objectMetric('前方进口信号',light.text,true));
    const rules=!vehicle.in_cross && laneRuleText(frame.geometry.links.find(l=>l.id===vehicle.link_id),vehicle.lane_id);
    if (rules) metrics.append(objectMetric('所在车道转向',rules,true));
    metrics.hidden = speedChart.hidden = false;
    drawObjectSpeed(series.map(sample=>({...sample,speed:sample.speed*display.factor})),'单车速度趋势',speedLabel);
  } else if (selection.kind === 'link') {
    const link = frame?.geometry?.links.find(item => item.id === selection.id);
    detail.textContent = link ? `道路 ${link.id} · ${link.road_name ?? link.label} · ${link.lanes} 条车道` : '道路已切换。';
    if (!link || !frame?.state) { mapSelectionNote(''); return; }
    if (link.osm) {
      const structure=link.osm.tunnel?'隧道':link.osm.bridge?'桥梁':Number(link.layer)?'道路':'地面道路';
      detail.textContent += `（${link.osm.lane_source}） · ${structure} · 层级 ${link.layer} · OSM ${link.osm.way}`;
    }
    const onLink = v=>!v.in_cross && v.link_id===link.id;
    const vehicles = frame.state.vehicles.filter(onLink);
    const description = cropDescription(link);
    if (description) detail.textContent += ' · ' + description;
    mapSelectionNote(link.label ? `道路 ${link.id} · ${link.road_name ?? link.label}` : `道路 ${link.id}`,
      `${link.lanes} 条车道 · 在道 ${vehicles.length} 辆` + (link.truncated ? ' · 边界待核实，仅驶出' : link.completed?.length ? ' · 原路补全' : ''));
    const mean = list => list.length ? list.reduce((sum,v)=>sum+(units?v.speed_mps:v.speed),0)/list.length : NaN;
    const average = mean(vehicles);
    metrics.replaceChildren(objectMetric('在道车辆',`${vehicles.length} 辆`),
      objectMetric('末端静止',`${vehicles.filter(isApproachStop).length} 辆`),
      objectMetric(`平均速度（${display.label}）`,formattedSpeed(average),true));
    const outCount = frame.state.exits_by_link?.[link.id];
    if (outCount != null) metrics.append(objectMetric('本出口累计驶离',outCount+' 辆',true));
    const light=approachLight(link.id);
    if (light) metrics.append(objectMetric('末端进口信号',light.text,true));
    const anchors=frame.geometry.crossings?.filter(c=>c.links.includes(link.id));
    if (anchors?.length) metrics.append(objectMetric('OSM 人行横道节点',anchors.map(c=>c.node).join('、'),true));
    metrics.hidden = laneChart.hidden = speedChart.hidden = false;
    drawLaneBars(link,vehicles);
    drawObjectSpeed(history.map(state=>({step:state.step,speed:mean(state.vehicles.filter(onLink))*display.factor})),
      '路段平均速度趋势',display.label);
  } else {
    const junction = frame?.state && frame.geometry?.junctions.find(item => item.id === selection.id);
    mapSelectionNote(junction ? `路口 ${junction.id}` : '', junction?.label ?? '');
    detail.textContent = `路口 ${selection.id} · 相位状态见信号控制。`;
  }
  renderSelectionPreview();
}

const watchKey = target => target ? `${target.kind}:${target.id}` : '';

function watchTarget() {
  if (!selection || !frame?.state) return undefined;
  const found = selection.kind === 'vehicle' ? frame.state.vehicles.find(v=>v.id===selection.id) :
    selection.kind === 'link' && frame.geometry?.links.find(link=>link.id===selection.id);
  if (!found) return undefined;
  return {kind:selection.kind,id:selection.id,title:selection.kind==='link' ?
    (found.label || `道路 ${found.id}`) : `车辆 ${found.id}`};
}

function updateWatchButton() {
  const button = element('watch-object'), target = watchTarget();
  const active = watched.has(watchKey(target));
  button.hidden = !target;
  button.textContent = active ? '取消跟踪' : '加入跟踪';
  button.setAttribute('aria-pressed', String(active));
}

function showWatch(open) {
  const panel=element('watch-panel');
  panel.hidden=!open;
  element('watch-open').setAttribute('aria-expanded',String(open));
  if (open) { renderWatch(); floatPlacement(panel); }
}

function forgetWatch(key) {
  if(key==='vehicle:'+followVehicle)followVehicle=undefined;
  watched.delete(key);
  watchRows.get(key)?.row.remove();
  watchRows.delete(key);
  saveWatchSettings();
  updateWatchButton();
  renderWatch();
  drawMap();
}

function saveWatchSettings() {
  if (!watchRun || replayFrames) return;
  try { sessionStorage.setItem('simengpi.watch',JSON.stringify({run:watchRun,items:[...watched.values()],mode:watchMode})); } catch {}
}

function nextWatchNumber() {
  const used = new Set([...watched.values()].map(item=>item.number));
  let number=1;
  while(used.has(number))number++;
  return number;
}

element('watch-object').onclick=()=>{
  const target=watchTarget(), key=watchKey(target);
  if(!target)return;
  if(watched.has(key)){forgetWatch(key);return;}
  if(watched.size >= WATCH_OBJECT_LIMIT) {
    feedback(`同一轮最多跟踪 ${WATCH_OBJECT_LIMIT} 个对象，请先移除不再需要的跟踪。`);
    return;
  }
  watched.set(key,{...target,number:nextWatchNumber(),compare:false});
  saveWatchSettings();
  updateWatchButton();
  if(element('watch-panel').hidden)showWatch(true);
  else renderWatch();
  drawMap();
};
element('watch-open').onclick=()=>showWatch(element('watch-panel').hidden);
element('watch-close').onclick=()=>{saveWatchSettings();showWatch(false);element('watch-open').focus({preventScroll:true});};
for(const view of ['alerts','all','compare']){
  element(`watch-${view}`).onclick=()=>{watchMode=view;saveWatchSettings();renderWatch();};
}

function trackSamples() {
  const at=localIndex();
  return replayFrames ? replayFrames.slice(Math.max(0,at-OBJECT_HISTORY_LIMIT+1),at+1) : watchFrames;
}

// A watch hint is an observed vehicle still standing near a stop line while
// that lane was green at every sampled simulation boundary. It is not a
// diagnosis of spillback, and gaps or paused repositioning invalidate it.
function greenWindow(samples) {
  const window=samples.slice(-(greenWatchSteps+1));
  if(window.length!==greenWatchSteps+1 || window.some((f,i)=>!f.state ||
      (i>0 && f.state.step!==window[i-1].state.step+1) ||
      f.events?.some(event=>event.action==='move_vehicle' && event.step===f.state.step))) return [];
  return window;
}

function observedGreenStops(samples) {
  const window=greenWindow(samples);
  if (!window.length) return [];
  const green=window.map(f=>new Set((f.signals??[]).flatMap(c=>c.phases.filter(p=>p.color==='G')
    .flatMap(p=>p.approaches.map(a=>`${a.link_id}/${a.lane_id}`)))));
  const slots=window.map(f=>new Map(f.state.vehicles.filter(isApproachStop).map(v=>[v.id,v])));
  return [...slots.at(-1).values()].filter(v=>window.every((_,i)=>{
    const past=slots[i].get(v.id);
    return past?.link_id===v.link_id && past.lane_id===v.lane_id && past.cell_id===v.cell_id &&
      green[i].has(`${v.link_id}/${v.lane_id}`);
  }));
}

function watchIncidents(samples, current) {
  if (!current?.state) return [];
  const blocked=new Map((current.signals??[]).flatMap(c=>c.phases.flatMap(p=>
    p.approaches.filter(a=>a.downstream_entry_blocked===true)
      .map(a=>[`${a.link_id}/${a.lane_id}`,a]))));
  const incidents=observedGreenStops(samples).map(vehicle=>({vehicle,reason:'green_wait'}));
  const byVehicle=new Map(incidents.map(incident=>[incident.vehicle.id,incident]));
  for(const vehicle of current.state.vehicles.filter(isApproachStop)){
    const approach=blocked.get(`${vehicle.link_id}/${vehicle.lane_id}`);
    if(approach)byVehicle.set(vehicle.id,{vehicle,reason:'downstream',approach});
  }
  return [...byVehicle.values()];
}

function traceLink(kind,id) {
  const step=frame?.state?.step ?? frame?.trace_last_step;
  if (replayFrames || !frame?.trace_available || !Number.isInteger(frame.run_id) || !Number.isInteger(step))return null;
  const params=new URLSearchParams({kind,run:frame.run_id,to_step:step});
  if(id!==undefined)params.set('id',id);
  return '/api/trace.csv?'+params.toString();
}

function makeWatchRow(key, item) {
  const row=document.createElement('li'), compare=document.createElement('label'), check=document.createElement('input');
  const label=document.createElement('span'), locate=document.createElement('button'), state=document.createElement('span');
  const remove=document.createElement('button');
  const alerts=document.createElement('div'), trace=document.createElement('a');
  alerts.className='watch-lane-alerts';
  trace.className='button-link watch-trace';
  trace.textContent=item.kind==='vehicle'?'车辆全程 CSV':'本路段全程 CSV';
  trace.download='';
  check.type='checkbox';
  check.setAttribute('aria-label',`对比道路 ${item.title}`);
  compare.className='compare-check';
  compare.append(check,label);
  locate.type=remove.type='button';
  locate.className='watch-locate';
  remove.className='watch-remove';
  remove.textContent='移除';
  remove.setAttribute('aria-label',`移除跟踪 ${item.title}`);
  locate.textContent=`#${item.number} · ${item.title}`;
  locate.onclick=()=>locateObject({kind:item.kind,id:item.id});
  remove.onclick=()=>forgetWatch(key);
  check.onchange=()=>{item.compare=check.checked;saveWatchSettings();renderWatch();};
  state.className='watch-state';
  const follow=document.createElement('button');
  follow.type='button';
  follow.className='watch-follow';
  follow.hidden=item.kind!=='vehicle';
  follow.onclick=()=>{
    followVehicle=followVehicle===item.id?undefined:item.id;
    if(followVehicle!==undefined)locateObject({kind:'vehicle',id:item.id});
    renderWatch();drawMap();
  };
  const preview=document.createElement('canvas'), spark=document.createElement('canvas');
  preview.width=108;preview.height=60;spark.width=240;spark.height=68;
  const stats=document.createElement('div'), reading=document.createElement('strong');
  stats.className='watch-stats';
  stats.append(preview,reading,spark);
  row.style.setProperty('--object-color',watchColor(item));
  row.append(compare,locate,state,stats,follow,trace,remove,alerts);
  element('watch-list').append(row);
  return {row,compare,check,label,locate,state,alerts,trace,follow,preview,spark,reading,stats};
}

// Index the bounded history once per refresh, regardless of how many objects are tracked.
function watchReadings(samples) {
  return samples.slice(-36).map(({state})=>{
    const values=new Map();
    for(const v of state.vehicles){
      const speed=state.units?v.speed_mps:v.speed;
      const key='vehicle:'+v.id, road='link:'+v.link_id;
      if(watched.has(key))values.set(key,{sum:speed,count:1,v});
      if(!v.in_cross&&watched.has(road)){
        const entry=values.get(road)??{sum:0,count:0,stopped:0};
        entry.sum+=speed;entry.count++;entry.stopped+=Number(v.speed===0);
        values.set(road,entry);
      }
    }
    return {step:state.step,values};
  });
}

function renderWatchCard(row,item,key,readings,vehicle,departed) {
  const unit=frame.state?.units?selectedSpeedUnit():{factor:1,label:'格/步'};
  const last=readings.at(-1), entry=last?.values.get(key);
  row.stats.hidden=!frame.state;
  if(!frame.state)return;
  if(item.kind==='vehicle'&&!vehicle&&row.lastSeen&&!replayFrames){
    row.reading.textContent='末次观测 · 第 '+row.lastSeen.step+' 步\n'+(row.lastSeen.speed*unit.factor).toFixed(1)+' '+unit.label;
    return;
  }
  const color=watchColor(item);
  const mini=row.preview.getContext('2d');
  mini.clearRect(0,0,108,60);
  if(item.kind==='vehicle'){
    if(vehicle)row.lastSeen={step:last.step,speed:entry.sum};
    const type=vehicle?.display_vehicle_type;
    const img=fleetArt[type]??vehicleArt[Math.abs(item.id)%vehicleArt.length];
    if(img?.naturalWidth){
      const crop=fleetCrop[type]??[0,0,img.naturalWidth,img.naturalHeight];
      const scale=Math.min(98/crop[2],46/crop[3]);
      mini.drawImage(img,...crop,54-crop[2]*scale/2,30-crop[3]*scale/2,crop[2]*scale,crop[3]*scale);
    }
  }else{
    const points=frame.geometry.links.find(l=>l.id===item.id)?.points??[];
    if(points.length){
      const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
      const x=Math.min(...xs),y=Math.min(...ys),dx=Math.max(...xs)-x,dy=Math.max(...ys)-y;
      const zoom=Math.min(92/Math.max(1,dx),46/Math.max(1,dy));
      mini.beginPath();mini.strokeStyle=color;mini.lineWidth=6;mini.lineCap='round';
      points.forEach(([a,b])=>mini.lineTo(54+zoom*(a-x-dx/2),30+(frame.berlin_trial?1:-1)*zoom*(b-y-dy/2)));
      mini.stroke();
    }
  }
  const stats=entry?(entry.sum/entry.count*unit.factor).toFixed(1)+' '+unit.label:'—';
  row.reading.textContent=item.kind==='vehicle'?(departed?'当前帧不在网':stats+'\n'+(vehicle.in_cross?'路口 '+vehicle.cross_id:'R'+vehicle.link_id+' · 车道 '+vehicle.lane_id)):
    '均速 '+stats+'\n'+(entry?.count??0)+' 辆 · 静止 '+(entry?.stopped??0);
  const series=readings.map(r=>{
    const v=r.values.get(key);
    return {step:r.step,value:v?v.sum/v.count*unit.factor:NaN};
  });
  const chart=row.spark.getContext('2d');
  chart.clearRect(0,0,240,68);
  if(!series.length)return;
  const peak=Math.max(1,...series.map(s=>s.value||0)), start=series[0].step;
  chart.strokeStyle=color;chart.fillStyle=color;chart.lineWidth=3;
  chart.beginPath();
  let previous;
  for(const {step,value} of series){
    if(!Number.isFinite(value))continue;
    const x=5+230*(step-start)/Math.max(1,last.step-start), y=39-34*value/peak;
    if(previous===step-1)chart.lineTo(x,y);else chart.moveTo(x,y);
    chart.fillRect(x-2,y-2,4,4);
    previous=step;
  }
  chart.stroke();
  chart.fillStyle=paintColors.muted;chart.font='19px sans-serif';
  chart.fillText(start+'–'+last.step+' 步',4,64);
  row.spark.title='速度范围 0–'+peak.toFixed(1)+' '+unit.label+' · 仿真步 '+start+'–'+last.step;
  row.spark.setAttribute('aria-label',row.spark.title);
}

let compareRequest, compareSnapshot;
function comparisonSamples(items,samples) {
  if(replayFrames||!frame?.state||!online)return samples;
  const links=items.map(item=>item.id).join(','), end=frame.state.step;
  const key=[frame.session_id,frame.run_id,links,end,frame.revision].join('/');
  if(compareSnapshot?.key===key)return compareSnapshot.samples;
  if(compareRequest?.key!==key){
    compareRequest?.controller.abort();
    const controller=new AbortController();
    compareRequest={key,controller};
    const query=new URLSearchParams({links,end,run:frame.run_id});
    fetch('/api/road-means?'+query,{signal:controller.signal}).then(readResponse).then(result=>{
      if(compareRequest?.key!==key||frame.run_id!==result.run||frame.state?.step!==end||replayFrames)return;
      compareSnapshot={key,samples:result.rows.map(state=>({state}))};
      if(!watchPanel.hidden&&watchMode==='compare')renderWatch();
    }).catch(()=>{}); // live samples remain available while offline
  }
  return samples;
}

function drawWatchComparison(items,samples) {
  const svg=element('watch-chart'), summary=element('watch-chart-summary');
  svg.replaceChildren();
  const legend=element('watch-legend');
  legend.replaceChildren();
  svg.toggleAttribute('hidden',items.length<2);
  if(items.length<2){
    summary.textContent='勾选至少两条已跟踪道路（最多四条）。';
    return;
  }
  samples=comparisonSamples(items,samples);
  const metric=frame?.state?.units ? selectedSpeedUnit() : {label:'道路格/步',factor:1};
  const data=items.map(item=>samples.map(({state})=>{
    if(state.means)return {step:state.step,speed:state.means[item.id]*metric.factor};
    const vehicles=state.vehicles.filter(v=>!v.in_cross&&v.link_id===item.id);
    return {step:state.step,speed:vehicles.length ? vehicles.reduce((sum,v)=>sum+
      (state.units?v.speed_mps:v.speed),0)*metric.factor/vehicles.length : NaN};
  }));
  const valid=data.flat().filter(p=>Number.isFinite(p.speed));
  svg.toggleAttribute('hidden',!valid.length);
  items.forEach((item,i)=>{
    const entry=document.createElement('span'), value=data[i].at(-1)?.speed;
    entry.style.color=watchColor(items[i]);
    entry.textContent='#'+item.number+' · R'+item.id+'  '+(Number.isFinite(value)?value.toFixed(1)+' '+metric.label:'暂无样本');
    legend.append(entry);
  });
  if(!valid.length){summary.textContent='还没有可对比的车辆速度样本。';return;}
  const lo=samples[0].state.step, hi=samples.at(-1).state.step;
  const peak=Math.max(1,...valid.map(p=>p.speed)), tickStep=Math.ceil(peak/3);
  const max=tickStep*3, w=Math.max(150,svg.clientWidth), left=31,right=w-10;
  svg.setAttribute('viewBox',`0 0 ${w} 112`);
  const xy=({step,speed})=>[lo===hi?(left+right)/2:left+(right-left)*(step-lo)/(hi-lo),80-62*speed/max];
  const node=(tag,attrs,text)=>{
    const o=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))o.setAttribute(k,v);
    if(text!==undefined)o.textContent=text;
    svg.append(o);
  };
  const label=(x,y,text,align='start')=>node('text',{x,y,'text-anchor':align,class:'chart-label'},text);
  label(3,10,`速度（${metric.label}）`);
  for(let i=0;i<=3;i++){
    const y=80-i*62/3;
    node('path',{d:`M${left} ${y}H${right}`,class:'chart-axis',opacity:i===0?1:.4});
    label(left-4,y+3,i*tickStep,'end');
  }
  label(left,94,lo);
  if(lo!==hi)label(right,94,hi,'end');
  label((left+right)/2,108,'仿真步','middle');
  data.forEach((series,i)=>{
    let line='', previous;
    for(const p of series){
      if(!Number.isFinite(p.speed)){previous=undefined;continue;}
      const linked=previous!==undefined && p.step===previous+1;
      line+=`${linked?'L':'M'}${xy(p).join(' ')} `;previous=p.step;
    }
    node('path',{d:line,stroke:watchColor(items[i]),class:'watch-line'});
    for(const [index,p] of series.entries()) {
      if(!Number.isFinite(p.speed) || (Number.isFinite(series[index-1]?.speed) && series[index-1].step===p.step-1 &&
          Number.isFinite(series[index+1]?.speed) && series[index+1].step===p.step+1))continue;
      const [cx,cy]=xy(p);node('circle',{cx,cy,r:2,fill:watchColor(items[i])});
    }
  });
  svg.setAttribute('aria-label',`${items.map(i=>i.title).join('、')}，第 ${lo} 至 ${hi} 步平均速度，单位 ${metric.label}`);
  summary.textContent=`第 ${lo}–${hi} 步 · 同一速度刻度 · 空路段或无采样处不连线`;
}

function renderWatch() {
  const token=frame ? `${frame.session_id}/${frame.scenario}/${frame.run_id}` : undefined;
  if(watchRun!==token){
    followVehicle=undefined;
    watched.clear();watchRows.clear();watchRun=token;
    element('watch-list').replaceChildren();
    if (token && !replayFrames) {
      watchMode='alerts';
      try {
        const saved=JSON.parse(sessionStorage.getItem('simengpi.watch') ?? 'null');
        if (saved?.run === token && Array.isArray(saved.items)) {
          for (const item of saved.items.slice(0,WATCH_OBJECT_LIMIT)) {
            if (['vehicle','link'].includes(item.kind) && Number.isInteger(item.id) &&
                Number.isInteger(item.number)) watched.set(watchKey(item),item);
          }
          if (['alerts','all','compare'].includes(saved.mode)) watchMode=saved.mode;
        }
      } catch {}
    }
  }
  updateWatchButton();
  const state=frame?.state, samples=trackSamples();
  const hints=state && frame.signals?.length ? watchIncidents(samples,frame) : [];
  renderRoadOverview(samples, hints);
  const rows=[...watched.entries()].map(([key,item])=>{
    const vehicle=item.kind==='vehicle' && state?.vehicles.find(v=>v.id===item.id);
    const matches=hints.filter(({vehicle:v})=>item.kind==='vehicle' ? v.id===item.id : v.link_id===item.id);
    return {key,item,vehicle,matches};
  });
  const count=rows.filter(r=>r.matches.length).length;
  element('watch-open').textContent=`跟踪 ${watched.size}${count?` · 异常 ${count}`:''}`;
  if(element('watch-panel').hidden)return;
  element('watch-all').textContent='全部 '+watched.size;
  element('watch-alerts').textContent='异常 '+count;
  element('watch-count').textContent=`${watched.size} 个 · ${count} 个观测提示`;
  const networkTrace=traceLink('network');
  element('watch-network-export').hidden=!networkTrace;
  if(networkTrace)element('watch-network-export').href=networkTrace;
  for(const view of ['alerts','all','compare'])element(`watch-${view}`).setAttribute('aria-pressed',String(view===watchMode));
  const compared=rows.map(r=>r.item).filter(item=>item.kind==='link'&&item.compare);
  const readings=rows.length?watchReadings(samples):[];
  for(const {key,item,vehicle,matches} of rows){
    const row=watchRows.get(key) ?? makeWatchRow(key,item);
    watchRows.set(key,row);
    const departed = Boolean(state && item.kind==='vehicle' && !vehicle);
    row.row.hidden = watchMode==='alerts' ? !matches.length && !departed : watchMode==='compare' && item.kind!=='link';
    if(departed && followVehicle===item.id)followVehicle=undefined;
    row.follow.disabled=!vehicle;
    row.follow.textContent=item.kind==='vehicle'&&followVehicle===item.id?'停止跟随':'跟随视角';
    row.follow.setAttribute('aria-pressed',String(followVehicle===item.id));
    if(!row.row.hidden)renderWatchCard(row,item,key,readings,vehicle,departed);
    row.compare.hidden=watchMode!=='compare';
    row.check.checked=item.compare;
    row.check.disabled=!item.compare && compared.length>=compareColors.length;
    row.label.textContent=item.compare?'●':'对比';
    row.label.style.color=watchColor(item);
    row.locate.disabled=!state || item.kind==='vehicle'&&!vehicle;
    row.state.dataset.alert=String(matches.length>0);
    const trace=traceLink(item.kind==='vehicle'?'vehicle':'road',item.id);
    row.trace.hidden=!trace;
    if(trace)row.trace.href=trace;
    row.state.textContent=matches.length ? `${new Set(matches.map(m=>m.vehicle.lane_id)).size} 条车道有提示` :
       !state ? '当前已停止' : departed ? '已离网' :
       vehicle ? (vehicle.speed===0?'停车 · 未判为异常':'行驶中') : '无当前异常提示';
    const lanes = new Map();
    for(const match of matches){
      const lane=match.vehicle.lane_id;
      if(!lanes.has(lane) || match.reason==='downstream')lanes.set(lane,match);
    }
    const digest=JSON.stringify([...lanes].map(([lane,m])=>[lane,m.vehicle.link_id,m.reason,m.approach?.exit_link_id]));
    if(row.alertKey!==digest){
      row.alertKey=digest;
      row.alerts.replaceChildren(...[...lanes].map(([lane,m])=>{
        const button=document.createElement('button');
        button.type='button';
        button.textContent=`车道 ${lane} · ${m.reason==='downstream' ? '下游堵满' : '绿灯亮了仍未放行'}`;
        button.title=m.reason==='downstream' ? `引擎确认：下游道路 ${m.approach.exit_link_id} 的对应出口车道入口格全部占用` :
          `该车在入口末端连续绿灯静止至少 ${greenWatchSteps} 步，原因未确认`;
        button.onclick=()=>locateObject({kind:item.kind,id:item.id,
          laneFocus:{link_id:m.vehicle.link_id,lane_id:lane,reason:m.reason}});
        return button;
      }));
    }
  }
  element('watch-hint').textContent=!rows.length ? '先选中车辆或道路，再点「加入跟踪」。' :
    watchMode==='alerts' ? (count?'点具体车道定位。下游堵满需要引擎的出口占用证据。': '已跟踪对象暂无异常提示，仍可切到「全部」定位或导出。') :
    watchMode==='compare' ? '勾选道路做同轴对比，不会改变主图的当前选中对象。' : '';
  element('watch-comparison').hidden=watchMode!=='compare' || !compared.length;
  if(watchMode==='compare' && compared.length)drawWatchComparison(compared,samples);
  if(watchMode!=='compare'||compared.length<2){compareRequest?.controller.abort();compareRequest=undefined;}
}

function setDrawer(which, open) {
  if (which === 'map' && replayFrames) return;
  if (which === 'map' && open && element('district-studio')?.open) element('district-studio').dispatchEvent(new Event('dock'));
  element(`${which}-drawer`).hidden = !open;
  element(`${which}-drawer-toggle`).setAttribute('aria-expanded', String(open));
}

function inspectObject(target) {
  selection = target;
  setDrawer('detail', Boolean(target) || detailsPinned);
  renderSelection();
  renderCoachObservation();
  if (frame) { renderSignals(); renderControls(); }
  drawMap();
}

function locateObject(target) {
  if(!target||target.kind!=='vehicle'||target.id!==followVehicle)followVehicle=undefined;
  inspectObject(target);
  if (!target) return;
  // A deliberate locate action may move the camera. Merely opening a drawer cannot.
  requestAnimationFrame(() => {
    if (selection !== target || !frame?.state) return;
    const points = target.kind === 'vehicle' ? frame.state.vehicles.filter(v => v.id === target.id).map(v => [v.x,v.y]) :
      target.kind === 'link' ? frame.geometry.links.find(link => link.id === target.id)?.points :
      frame.geometry.junctions.filter(j => j.id === target.id).map(j => [j.x,j.y]);
    if (!points?.length) {
      element('map-edit-status').textContent = '该对象当前不在沙盘中。';
      return;
    }
    const [x,y] = points[Math.floor((points.length - 1) / 2)];
    const [endX,endY] = points[Math.ceil((points.length - 1) / 2)];
    if (![x,y,endX,endY].every(Number.isFinite)) return;
    drawMap();
    if (!mapToScreen) return;
    const [px,py] = objectToScreen(target,(x+endX)/2,(y+endY)/2);
    viewport.x += map.clientWidth / 2 - px;
    viewport.y += map.clientHeight / 2 - py;
    drawMap();
    element('map-title').scrollIntoView({block:'nearest'});
  });
}
element('selection-locate').onclick = () => locateObject(selection);

function setupDrawers() {
  for (const which of ['map','detail']) {
    const toggle = element(`${which}-drawer-toggle`);
    const close = element(`${which}-drawer-close`);
    const drawer = element(`${which}-drawer`);
    const dismiss = () => {
      if (which === 'detail') {
        detailsPinned = false;
        element('detail-pin').setAttribute('aria-pressed','false');
        element('detail-pin').textContent = '固定';
        inspectObject(undefined);
      } else setDrawer(which,false);
      if (!toggle.closest('[hidden]')) toggle.focus();
      else map.focus();
    };
    close.onclick = dismiss;
    toggle.onclick = () => {
      if (drawer.hidden) setDrawer(which,true);
      else dismiss();
    };
    drawer.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); dismiss(); }
    });
  }
  element('detail-pin').onclick = () => {
    detailsPinned = !detailsPinned;
    element('detail-pin').setAttribute('aria-pressed',String(detailsPinned));
    element('detail-pin').textContent = detailsPinned ? '取消固定' : '固定';
  };
  if (!replayFrames) {
    element('map-import-slot').append(element('import-panel'));
    element('export-open').onclick = () => element('export-dialog').showModal();
    const showHash = () => {
      if (location.hash === '#import-panel') {
        setDrawer('map',true);
        requestAnimationFrame(() => element(location.hash.slice(1))?.scrollIntoView({block:'nearest'}));
      }
    };
    window.addEventListener('hashchange',showHash);
    showHash();
  }
}

// Match the existing engine observation: stopped outside the junction and
// within the last 60 cells of a directed road segment (not queue length in metres).
// Keep the monitor in the live document. Switching views must not recreate the
// canvas, start a second data stream, or clear the user's current camera.
const viewButtons = [...document.querySelectorAll('[data-pane]')];
let currentPane = 'control-history';
function showPane(id) {
  currentPane = id;
  for (const button of viewButtons) {
    const active = button.dataset.pane === id;
    button.setAttribute('aria-pressed', String(active));
    element(button.dataset.pane).hidden = !active;
  }
  element('events-toggle').hidden = id !== 'control-history';
  if (id === 'road-overview' && frame) renderWatch();
  if (id === 'metrics-panel') drawTrend();
}
for (const button of viewButtons) {
  button.setAttribute('aria-controls', button.dataset.pane);
  button.onclick = () => {
    showPane(button.dataset.pane);
    if (currentPane === 'coach-observations') renderCoachObservation();
  };
}
element('status-incidents').onclick = () => showPane('road-overview');
element('peak-jump').onclick = () => element('queue-locate').click();

function showSettings(open) {
  element('run-settings').hidden = !open;
  element('setup-toggle').setAttribute('aria-expanded', String(open));
}
element('setup-toggle').onclick = () => showSettings(element('run-settings').hidden);
element('flow-open').onclick = element('entry-open').onclick = () => {
  showSettings(false);
  showWorkbench(entryDialog, element('entry-wide'), false);
  if (!element('flow-panel').hidden && !segments.childElementCount) element('flow-add').click();
  floatPlacement(entryDialog);
};

const formulaTemplates = {
  signal: ['信号策略', `# 每相位绿灯秒数，结果限制为 5–300 秒。导入路口在周期开始时采样。
# phase 为相位编号，green 为默认秒数，approaches 为相位数，queue 为排队车辆数。
extra = 2
def signal(phase, green, approaches, cross_id, step, queue):
    return green + min(20, queue * extra)
`],
  following: ['跟驰模型', `# 返回下一步速度。输入为当前速度、前方净距、前车速度和限速，单位与引擎一致。
accel = 1.8
headway = 1.5
def following(speed, gap, leader_speed, limit):
    return min(limit, min(speed + accel, gap / headway))
`],
  lane_change: ['换道模型', `# 返回换道评分，正值才尝试。gain 为本车加速度增益，其余为原车道和目标车道后车的增益。
# gap 和 rear_gap 为前后净距（米），speed 为米/秒，urgency 为路线要求的换道紧迫度。
politeness = 0.4
threshold = 0.2
def lane_change(gain, old_gain, rear_gain, gap, rear_gap, speed, urgency):
    return gain + politeness * (old_gain + rear_gain) + urgency - threshold
`],
};
for (const [kind,[name,template]] of Object.entries(formulaTemplates)) {
  const row = document.createElement('div'), button = document.createElement('button');
  const file = document.createElement('input'), link = document.createElement('a');
  row.dataset.kind = kind;
  file.type = 'file'; file.accept = '.py'; file.hidden = true;
  button.type = 'button'; button.textContent = '上传'+name;
  button.onclick = () => file.click();
  link.download = kind+'.py'; link.textContent = '下载示例';
  link.setAttribute('aria-label','下载'+name+'示例');
  link.href = 'data:text/plain;charset=utf-8,'+encodeURIComponent(template);
  file.onchange = async () => {
    const selected = file.files[0], status = element('formula-status');
    file.value = '';
    if (!selected || !frame?.state) return;
    const run_id = frame.run_id, expected_step = frame.state.step;
    try {
      if (!/\.py$/i.test(selected.name) || selected.size > 4096) throw new Error('请选择不超过 4 KB 的 .py 文件。');
      const source = await selected.text();
      const ok = await command('formula',{kind,source,run_id,expected_step});
      status.textContent = ok ? name+'已启用 · '+selected.name +
        (kind === 'signal' ? '。导入路口在周期开始时更新。' : '') : element('feedback').textContent;
    } catch (error) { status.textContent = error.message; }
  };
  row.append(button,link,file,document.createElement('small'));
  element('formula-files').append(row);
}
element('setup-close').onclick = () => {
  showSettings(false);
  element('setup-toggle').focus();
};
document.addEventListener('click', event => {
  if (!event.target.closest('#run-settings, #setup-toggle') ||
      event.target.closest('#coach-open, #scenario-preview-open, a[href="#experiment-panel"]')) showSettings(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !element('run-settings').hidden) {
    event.preventDefault();
    element('setup-close').click();
  }
});
for (const link of document.querySelectorAll('a[href="#experiment-panel"]')) {
  link.onclick = event => {
    event.preventDefault();
    element('experiment-dialog').showModal();
  };
}
function renderRoadOverview(samples, hints) {
  const state = frame?.state;
  const lanes = new Map();
  const affected = new Set();
  const monitored = frame?.signals?.some(c => c.phases.some(p => p.approaches.length));
  const continuous = monitored && greenWindow(samples).length > 0;
  for (const hint of hints) {
    const v = hint.vehicle;
    const key = v.link_id + '/' + v.lane_id;
    affected.add(v.link_id);
    if (!lanes.has(key) || hint.reason === 'downstream') lanes.set(key, hint);
  }
  const summary = element('status-incidents');
  summary.querySelector('strong').textContent = affected.size || (continuous ? '0' : '—');
  summary.classList.toggle('has-alerts', affected.size > 0);
  const coverage = !state ? '尚未载入场景' : !monitored ? '无可监测的信号车道' :
    continuous ? '信号车道连续绿灯 ' + greenWatchSteps + ' 步仍未移动，或引擎确认下游堵满' :
    '连续观测不足 ' + (greenWatchSteps + 1) + ' 帧，仅报告已确认的下游堵满';
  summary.title = coverage + '。点击查看路段和车道';
  if (currentPane !== 'road-overview') return;
  element('road-coverage').textContent = coverage + '。末端 ' + APPROACH_CELLS + ' 格的静止车辆按车道统计，含正常等灯。';
  const rows = new Map();
  for (const v of state?.vehicles ?? []) {
    if (!isApproachStop(v)) continue;
    const key = v.link_id + '/' + v.lane_id;
    if (!rows.has(key)) rows.set(key, {link:v.link_id, lane:v.lane_id, count:0, hint:lanes.get(key)});
    rows.get(key).count++;
  }
  const sorted = [...rows.values()].sort((a,b) => Number(!!b.hint) - Number(!!a.hint) ||
    b.count - a.count || a.link - b.link || a.lane - b.lane);
  const list = element('road-list');
  const existing = new Map([...list.children].map(node => [node.dataset.lane, node]));
  if (list.firstChild?.nodeType === Node.TEXT_NODE) list.replaceChildren();
  const max = Math.max(1, ...sorted.map(row => row.count));
  for (const [i, row] of sorted.entries()) {
    const {link, lane, hint, count} = row;
    const key = link + '/' + lane;
    let button = existing.get(key);
    if (!button) {
      button = document.createElement('button');
      button.dataset.lane = key;
      button.append(document.createElement('b'), document.createElement('span'), document.createElement('strong'));
      button.onclick = () => locateObject({kind:'link', id:link,
        laneFocus:{link_id:link, lane_id:lane, reason:button.dataset.reason}});
    }
    existing.delete(key);
    button.dataset.reason = hint?.reason ?? '';
    button.children[0].textContent = '道路 ' + link + ' · 车道 ' + lane;
    button.children[1].textContent = hint?.reason === 'downstream' ? '下游堵满' :
      hint ? '绿灯亮了仍未放行' : '末端静止';
    button.children[2].textContent = count + ' 辆';
    button.style.setProperty('--load', 100 * count / max + '%');
    if (list.children[i] !== button) list.insertBefore(button, list.children[i] ?? null);
  }
  for (const button of existing.values()) button.remove();
  if (!sorted.length) list.textContent = state ? '暂无路段末端静止车辆' : '载入场景后开始观测';
}

function renderQueueHotspot(state) {
  const counts = new Map();
  for (const v of state?.vehicles ?? []) {
    if (isApproachStop(v)) {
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
  const peakButton = element('peak-jump');
  peakButton.hidden = !link;
  peakButton.title = label.title + '，点击定位到地图';
  if (link) peakButton.textContent = '排队最多 · 道路 ' + link.id + ' / ' + peak[1] + ' 辆';
}

element('queue-locate').onclick = () => {
  if (queueHotspot === undefined) return;
  locateObject({kind:'link', id:queueHotspot});
};

function renderEvents() {
  const toggle = element('events-toggle');
  const expanded = toggle.getAttribute('aria-expanded') === 'true';
  const live = frame?.events ?? [];
  const source = expanded ? [...new Map([...eventHistory,...live].map(event=>[event.id,event])).values()] : live;
  const keys = new Set(['load','load_job','run_neighborhood','load_coach_trial','run_berlin','run','pause','stop','phase','phase_intervene','phase_plan','signal_import','phase_plan_rejected','phase_resume','policy_phase',
    'model','lane_model','formula','demand','flow_import','flow_clear','flow_change','move_vehicle','error','experiment_prepared','experiment_completed','berlin_left_policy']);
  const rows = (expanded ? source : source.filter(event=>keys.has(event.action)).slice(-3)).slice().reverse();
  const key = JSON.stringify([expanded, frame?.run_id, Boolean(frame?.state), rows]);
  if (key === eventRenderKey) return;
  eventRenderKey = key;
  element('event-empty').hidden = rows.length > 0;
  element('events').replaceChildren(...rows.map(event => {
    const row = document.createElement('li');
    const receipt = event.receipt ?? {};
    const step = event.step == null ? '' : ` · 第 ${event.step} 步`;
    let action = actionLabels[event.action] ?? event.action;
    if (event.action === 'formula') action = '启用本地' + (formulaTemplates[receipt.kind]?.[0] ?? '公式');
    let target;
    if (event.action === 'move_vehicle' && receipt.vehicle_id != null) {
      target = {kind:'vehicle', id:receipt.vehicle_id};
      action = `车辆 ${receipt.vehicle_id} 已移至道路 ${receipt.link_id}`;
    } else if (receipt.cross_id != null) {
      target = {kind:'junction', id:receipt.cross_id};
      action += ` · 路口 ${receipt.cross_id}`;
    } else if (receipt.link_id != null) {
      target = {kind:'link', id:receipt.link_id};
      action += ` · 道路 ${receipt.link_id}`;
    }
    row.classList.toggle('event-warning', event.action === 'error' || event.action === 'phase_plan_rejected');
    const caption = `${action}${step}${event.message ? ' · ' + event.message : ''}`;
    if (target && frame?.state && event.run_id != null && event.run_id === frame.run_id) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = caption;
      button.onclick = () => locateObject(target);
      row.append(button);
    } else row.textContent = caption;
    return row;
  }));
}

element('events-toggle').onclick = async event => {
  const toggle = event.currentTarget;
  const open = toggle.getAttribute('aria-expanded') !== 'true';
  toggle.setAttribute('aria-expanded',String(open));
  toggle.textContent = open ? '收起记录' : '展开记录';
  element('control-history').classList.toggle('is-expanded',open);
  renderEvents();
  if (!open || replayFrames || eventHistoryRequest) return;
  eventHistoryRequest = true;
  try {
    const history = await readResponse(await fetch('/api/events?after=0', {signal:AbortSignal.timeout(5000)}));
    eventHistory = history.events;
    renderEvents();
  } catch {
    // The recent records already present in the snapshot remain visible.
  } finally { eventHistoryRequest = false; }
};

function render() {
  const {state, metrics, events} = frame;
  const trial = frame.berlin_trial;
  element('berlin-map-note').hidden = !trial;
  if (trial) element('berlin-map-summary').textContent = '柏林试跑 · 正交示意路网 · 车道连接和配时为演示 · 缺标左转：' +
    (trial.allow_unmarked_left ? '试跑允许（推断）' : '试跑默认禁用');
  const report = frame.geometry?.junction_repair;
  const directedImport = frame.geometry?.directed_import;
  const repairNote = element('junction-repair-note');
  const repairedIds = [...new Set(report?.modified.map(item => item.junction_id) ?? [])];
  const repaired = repairedIds.length, skipped = report?.skipped.length ?? 0;
  repairNote.hidden = !state || !(repaired || skipped);
  const reportKey = JSON.stringify([directedImport, report]);
  if (reportKey !== repairReportKey) {
    repairReportKey = reportKey;
    element('junction-repair-summary').textContent = [
      repaired ? `已自动整理 ${repaired} 个路口的车道端点（仿真接缝）` : '',
      skipped ? (directedImport ? `${skipped} 处短路段缩小了退距` : `${skipped} 个路口未调整`) : '',
    ].filter(Boolean).join(' · ');
    const labels = {unsupported_topology:'不是受支持的四臂路口', unsupported_geometry:'曲线、共享基线或几何不明确',
      insufficient_approach_length:'车道长度不足'};
    const items = [...repairedIds.map(id => `路口 ${id} 已按相邻车道宽度调整接缝`),
      ...(report?.skipped ?? []).map(item => directedImport
        ? `节点 ${item.junction_id} 的路段 ${item.path_id} 较短，已缩小接缝退距`
        : `路口 ${item.junction_id}：${labels[item.reason] ?? '无法可靠判定'}，保留原始几何`)];
    element('junction-repair-list').replaceChildren(...items.map(text => {
      const li = document.createElement('li');
      li.textContent = text;
      return li;
    }));
  }
  element('tick').textContent = state?.step ?? '—';
  element('active').textContent = state?.active_vehicles ?? '—';
  element('status-step').textContent = element('tick').textContent;
  element('status-active').textContent = element('active').textContent;
  element('stationary').textContent = state ? metrics.stationary : '—';
  const speedDisplay = selectedSpeedUnit();
  const hasRoadOnly = state?.vehicles?.length > 0 && state.vehicles.every(v=>!v.in_cross);
  element('speed-label').textContent = state?.units ? `平均速度（${speedDisplay.label}）` :
    hasRoadOnly ? '平均速度（道路格/步）' : '平均速度';
  element('speed').textContent = state?.units
    ? Number.isFinite(metrics.mean_speed_mps) ? (metrics.mean_speed_mps*speedDisplay.factor).toFixed(1) : '—'
    : hasRoadOnly ? metrics.mean_speed.toFixed(1) : '—';
  element('status-speed').textContent = element('speed').textContent;
  element('status-stationary').textContent = element('stationary').textContent;
  element('status-speed').parentElement.hidden = !state?.units;
  element('queue').textContent = state ? metrics.approach_queue : '—';
  element('generated').textContent = state ? metrics.generated ?? state.generated_vehicles ?? '—' : '—';
  element('exited').textContent = state ? metrics.exited : '—';
  const routes=frame?.geometry?.boundary_routes;
  element('trip-counts').hidden=!(routes && state?.exits_by_link);
  if (!element('trip-counts').hidden) {
    const same=Object.entries(routes).reduce((sum,[id,dst])=>
      sum+([].concat(dst).includes(Number(id)) ? state.exits_by_link[id]??0 : 0),0);
    element('trip-exits').textContent=same+' / '+(state.exited_vehicles-same);
  }
  element('flow').textContent = state && metrics.exit_rate_per_minute != null ? metrics.exit_rate_per_minute.toFixed(1) : '—';
  element('delay').textContent = state ? metrics.stopped_vehicle_steps : '—';
  element('conservation').textContent = state ? metrics.conservation_gap ?? '—' : '—';
  const linkLabel = directedImport ? '条有向路段' : '条路段';
  const nodeLabel = directedImport ? '个连接节点' : '个路口';
  element('map-count').textContent = state && frame.geometry
    ? `${frame.geometry.links.length} ${linkLabel} · ${frame.geometry.junctions.length} ${nodeLabel}` : '';
  element('map-message').hidden = Boolean(state);
  const district = state && frame.geometry?.district;
  showCropKey('map', district?.completed_roads, district?.truncated_roads);
  element('district-live').hidden = !district;
  element('district-note').hidden = !district;
  if (district) {
    const origins = state.editable_origins.filter(o=>o.vehicles_per_minute>0);
    const flow = origins.reduce((sum,o)=>sum+o.vehicles_per_minute,0);
    element('district-live').textContent = [
      district.complete_edges ? '虚线为原选框' : district.center_only === true ? '中心路网' : district.center_only === false ? '保留至边缘' : '',
      district.internal ? '内部起终点（试跑推断）' : '启用 '+origins.length+'/'+district.entries+' 个入口',
      flow+' 辆/分',
      district.screenshot && (district.automatic ? '方向、连接和比例为图像推断' : '截图连接按人工核对'),
      district.attribution
    ].filter(Boolean).join(' · ');
    element('district-note').textContent = [
      district.source, district.complete_edges && '沿原路补全',
      district.named ? district.named+' 个具名交会点' : '',
      '种子 '+(state.seed ?? '随机'), '流量与配时为试跑设置',
      district.allow_left != null && '缺标左转'+(district.allow_left?'试跑允许':'试跑禁用'),
      !district.screenshot && '仿真规则在缺标时将左转分配到最左车道，右转分配到最右车道。点选道路可核对各车道。'
    ].filter(Boolean).join(' · ');
  }
  element('fleet-note').hidden = !frame.coach_trial && !state?.vehicles.some(vehicle => vehicle.display_vehicle_type);
  element('fleet-note').textContent = frame.coach_trial ?
    '实体车型对照 · 车头坐标来自引擎 · 黄框为合流等待 · 青色尾标表示车尾仍占合流口' :
    '混合车型演示 · 小客车 / 大客车 / 大货车 · 仅外观，不改变跟驰与占格';
  element('map-notes').hidden = !district && repairNote.hidden && element('fleet-note').hidden;
  element('map-notes-title').textContent = frame.coach_trial ? '实体车型 · 查看合流标记' :
    [district && '街区说明', !element('fleet-note').hidden && '混合车型仅外观', repaired && ('自动整理 ' + repaired + ' 处'),
      skipped && (skipped + (directedImport ? ' 处缩小退距' : ' 处未调整'))].filter(Boolean).join(' · ');
  if (frame.error) feedback(frame.error);
  renderSignals();
  renderDemand();
  renderControls();
  renderQueueHotspot(state);
  renderEvents();
  renderWatch();
  renderSelection();
  renderCoachObservation();
  drawMap();
  drawTrend();
}

let coachObservationKey;
const coachCarSelect = element('coach-observe-car');
const coachTailLabels = {not_arrived:'尚未入网', approach:'接近合流口', inside:'车头在连接道内',
  tail_occupies:'车头已进入出口，车尾仍占口', cleared:'车尾已清空', exited:'已离网'};
const coachStreamLabel = (link, trial) => link === trial.ramp ? '匝道' : link === trial.main ? '主线' : '未知入口';
const coachMetric = (value, unit) => Number.isFinite(value) ? `${value.toFixed(1)} ${unit}` : '—';

function coachChart(svg, samples, step, field, title, unit) {
  const ns = 'http://www.w3.org/2000/svg';
  svg.replaceChildren();
  const put = (tag, attrs, value) => {
    const child = document.createElementNS(ns, tag);
    for (const [name,value] of Object.entries(attrs)) child.setAttribute(name, value);
    if (value != null) child.textContent = value;
    svg.append(child);
  };
  const lo = samples[0]?.step ?? step;
  const hi = Math.max(lo+1,samples.at(-1)?.step ?? step);
  const valid = samples.filter(s=>Number.isFinite(s[field]));
  const cap = Math.max(1, Math.ceil(Math.max(0,...valid.map(s=>s[field]))));
  const x = t=>38+(t-lo)/(hi-lo)*301;
  const y = v=>84-v/cap*57;
  const text = (a,b,s) => put('text',{x:a,y:b,fill:'var(--muted)','font-size':10},s);
  text(9,15,`${title}（${unit}）`);
  for (const tick of [0,cap/2,cap]) {
    put('line',{x1:38,y1:y(tick),x2:339,y2:y(tick),stroke:'var(--line)'});
    text(8,y(tick)+4,`${tick}`);
  }
  text(37,103,`${lo}`);
  text(307,103,`${hi} 步`);
  const cursor = x(step);
  put('line',{x1:cursor,x2:cursor,y1:23,y2:86,stroke:'var(--warning)','stroke-dasharray':'3 3'});
  if (!valid.length) { text(106,62,'这辆车暂无有效采样'); return; }
  let path='', previous;
  for (const sample of valid) {
    const a=x(sample.step), b=y(sample[field]);
    path += `${previous===sample.step-1?'L':'M'}${a},${b} `;
    if (previous!==sample.step-1) put('circle',{cx:a,cy:b,r:1.4,fill:'var(--info)'});
    previous=sample.step;
  }
  put('path',{d:path,fill:'none',stroke:'var(--info)','stroke-width':1.8});
}

function renderCoachObservation() {
  const trial=frame?.coach_trial, state=frame?.state, obs=state?.coach_merge;
  const panel=element('coach-observations');
  const tab = document.querySelector('[data-pane="coach-observations"]');
  const availableTrial = Boolean(trial && obs);
  if (availableTrial && tab.hidden) showPane('coach-observations');
  if (!availableTrial && currentPane === 'coach-observations') showPane('control-history');
  tab.hidden = !availableTrial;
  if (!availableTrial || panel.hidden) return;
  const history=(replayFrames ?? watchFrames).filter(f=>f.run_id===frame.run_id && f.state?.coach_merge);
  const available = new Map();
  for (const sample of history) for (const v of sample.state.vehicles) available.set(v.id,v);
  for (const v of state.vehicles) available.set(v.id,v);
  const subject = obs.subject_id >= 0 ? obs.subject_id :
    history.find(f=>f.state.coach_merge.subject_id>=0)?.state.coach_merge.subject_id;
  const key=`${frame.session_id}/${frame.run_id}`;
  let chosen = coachObservationKey===key ? coachCarSelect.value : '';
  coachObservationKey=key;
  const selectionId = selection?.kind==='vehicle' ? selection.id : null;
  if (selectionId != null && available.has(selectionId)) chosen=String(selectionId);
  if (!chosen || !available.has(Number(chosen))) chosen = available.has(subject) ? String(subject) : String(available.keys().next().value ?? '');
  const optionIds=[...available.keys()].sort((a,b)=>a-b);
  if (coachCarSelect.dataset.ids !== `${key}/${optionIds.join(',')}`) {
    coachCarSelect.dataset.ids=`${key}/${optionIds.join(',')}`;
    coachCarSelect.replaceChildren(...(optionIds.length ? optionIds.map(id=>{
      const v=available.get(id);
      return new Option(`${id===subject?'目标车 · ':''}车辆 ${id} · ${coachStreamLabel(v.origin_link_id,trial)}`,id);
    }) : [new Option('暂无车辆','')]));
  }
  coachCarSelect.value=chosen;
  coachCarSelect.disabled=!optionIds.length;
  const active=state.vehicles.find(v=>chosen!=='' && v.id===Number(chosen));
  const samples=history.map(f=>{
    const v=f.state.vehicles.find(car=>chosen!=='' && car.id===Number(chosen));
    return {step:f.state.step,net_gap_m:v?.net_gap_m,braking_mps2:v?.braking_mps2};
  });
  const round = trial.vehicle==='coach'?'长途大客车':'轿车对照';
  element('coach-observe-label').textContent =
    `${trial.stream==='ramp'?'匝道并入':'主线行驶'} · ${round} · 种子 ${trial.seed} · 第 ${state.step}/${trial.duration_steps} 步`;
  element('coach-tail-state').textContent = `${coachTailLabels[obs.tail_state] ?? '—'}${obs.tail_clear_step==null?'':` · 第 ${obs.tail_clear_step} 步`}`;
  element('coach-wait-count').textContent = `${obs.waiting.length} 辆`;
  element('coach-gap-now').textContent = coachMetric(active?.net_gap_m,'m');
  element('coach-speed-now').textContent = coachMetric(active?.speed_mps,'m/s');
  element('coach-brake-now').textContent = coachMetric(active?.braking_mps2,'m/s²');
  element('coach-wait-label').textContent = obs.waiting.length ? '正在等合流空当，点击车辆可定位。' : '本步没有记录到合流空当等待。';
  element('coach-waiting').replaceChildren(...obs.waiting.map(item=>{
    const row=document.createElement('li'), btn=document.createElement('button');
    btn.type='button';
    btn.textContent=`车辆 ${item.id} · ${coachStreamLabel(item.origin_link_id,trial)} · ${item.blocker_id==null?'接收空间不足':`等待车辆 ${item.blocker_id} 车尾清空`}`;
    btn.onclick=()=>locateObject({kind:'vehicle',id:item.id});
    row.append(btn);
    return row;
  }));
  coachChart(element('coach-gap-chart'),samples,state.step,'net_gap_m','净车距','m');
  coachChart(element('coach-brake-chart'),samples,state.step,'braking_mps2','制动幅度','m/s²');
  element('coach-replay-download').hidden=Boolean(replayFrames);
  const link=chosen!=='' && traceLink('vehicle',Number(chosen));
  element('coach-vehicle-export').hidden=!link;
  if (link) element('coach-vehicle-export').href=link;
  const cleared = replayFrames?.findIndex(f=>f.state?.coach_merge?.tail_clear_step===f.state.step) ?? -1;
  const firstWait = replayFrames?.findIndex(f=>f.state?.coach_merge?.waiting.some(v=>v.blocker_id===subject)) ?? -1;
  // The same-origin follower may roll through without a hard refusal.
  // Select it as the subject enters the connector, even with no same-link gap.
  const approach = replayFrames?.findIndex(f=>f.state?.coach_merge?.tail_state==='inside') ?? -1;
  const follower = replayFrames?.[approach]?.state.vehicles.find(v=>
    v.origin_link_id===trial[trial.stream] && v.origin_ordinal===2);
  element('coach-jump-approach').hidden = !follower;
  element('coach-jump-approach').onclick = () => {
    if (!follower) return;
    const timeline=element('timeline');
    timeline.value=approach+replayOffset;
    timeline.dispatchEvent(new Event('input'));
    locateObject({kind:'vehicle',id:follower.id});
  };
  for (const [id,idx] of [['coach-jump-tail',cleared],['coach-jump-wait',firstWait]]) {
    const button=element(id);
    button.hidden=idx<0;
    button.onclick=()=>{
      const timeline=element('timeline');
      timeline.value=idx+replayOffset;
      const waiters=replayFrames[idx].state.coach_merge.waiting;
      const target=id==='coach-jump-tail'?subject:(waiters.find(v=>v.blocker_id===subject) ?? waiters[0])?.id;
      if (target!=null) coachCarSelect.value=String(target);
      timeline.dispatchEvent(new Event('input'));
      if (target!=null) locateObject({kind:'vehicle',id:target});
    };
  }
}
coachCarSelect.onchange=()=>{
  if (selection?.kind==='vehicle') inspectObject(undefined);
  renderCoachObservation();
};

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
  const left = 41, right = width - 20, top = 8, bottom = height - 23;
  trendCtx.font = '11px "Segoe UI", sans-serif';
  trendCtx.textAlign = 'right';
  trendCtx.textBaseline = 'middle';
  for (let line = 0; line <= 4; line++) {
    const y = bottom - line * (bottom - top) / 4;
    trendCtx.beginPath();
    trendCtx.moveTo(left, y);
    trendCtx.lineTo(right, y);
    trendCtx.strokeStyle = paintColors.line;
    trendCtx.stroke();
    trendCtx.fillStyle = paintColors.muted;
    trendCtx.fillText(String(line * maximum / 4), left - 6, y);
  }
  trendCtx.fillStyle = paintColors.muted;
  const divisions = Math.min(last - first, Math.max(1, Math.floor((right-left)/90)));
  for (let i = 0; i <= divisions; i++) {
    const step = first + Math.round((last-first)*i / Math.max(1,divisions));
    const x = left + (step-first)*(right-left) / Math.max(1,last-first);
    trendCtx.textAlign = i === divisions ? 'right' : i ? 'center' : 'left';
    trendCtx.fillText(String(step), x, bottom+13);
  }
  for (const [key, color] of [['active', paintColors.info], ['stationary', paintColors.warning]]) {
    const points = observations.map(sample => [
      left + (sample.step - first) * (right - left) / Math.max(last - first, 1),
      bottom - (sample[key] ?? 0) * (bottom - top) / maximum,
    ]);
    trendCtx.beginPath();
    trendCtx.moveTo(...points[0]);
    for (let i=1; i<points.length; i++) {
      if (observations[i].step === observations[i-1].step + 1) trendCtx.lineTo(...points[i]);
      else trendCtx.moveTo(...points[i]);
    }
    trendCtx.strokeStyle = color;
    trendCtx.lineWidth = 2;
    trendCtx.stroke();
    trendCtx.beginPath();
    for (const [i, point] of points.entries()) {
      if (observations[i+1]?.step === observations[i].step+1) continue;
      trendCtx.moveTo(...point);
      trendCtx.arc(...point, 3, 0, 2 * Math.PI);
    }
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
  const path = new Path2D();
  path.moveTo(...points[0]);
  for (let i = 1; i < points.length; i++) path.lineTo(...points[i]);
  path.closePath();
  ctx.fillStyle = color;
  ctx.fill(path);
  return path;
}

function vehicleDimensions(lanePixels, type) {
  const [length, width] = type === 'bus' ? [1.16, .36] : type === 'truck' ? [1.38, .53] : [.68, .33];
  return {length: lanePixels * length, width: lanePixels * width};
}

const queueScaleCache = new WeakMap();
function queueSpriteScale(vehicles, laneWidth) {
  const cached = queueScaleCache.get(vehicles);
  if (cached?.laneWidth === laneWidth) return cached.common;
  const lanes = new Map();
  let common = 1;
  for (const vehicle of vehicles) {
    if (![vehicle.x, vehicle.y].every(Number.isFinite)) continue;
    const cell = vehicle.in_cross ? vehicle.cross_cell_id : vehicle.cell_id;
    if (!Number.isInteger(cell) || cell < 0) continue;
    const key = vehicle.in_cross ? `j/${vehicle.cross_id}/${vehicle.cross_lane_id}` : `r/${vehicle.link_id}/${vehicle.lane_id}`;
    if (!lanes.has(key)) lanes.set(key, []);
    lanes.get(key).push({vehicle, cell});
  }
  for (const lane of lanes.values()) {
    lane.sort((a,b) => a.cell-b.cell);
    for (let i=1; i<lane.length; i++) {
      const a = lane[i-1].vehicle, b = lane[i].vehicle;
      const gap = Math.hypot(a.x-b.x, a.y-b.y);
      if (gap <= 0) continue; // Coincident engine coordinates cannot be separated visually without moving the points.
      const diameter = vehicle => {
        const size = vehicleDimensions(laneWidth, vehicle.display_vehicle_type);
        return Math.hypot(size.length, size.width);
      };
      common = Math.min(common, gap*1.72/(diameter(a)+diameter(b)));
    }
  }
  queueScaleCache.set(vehicles,{laneWidth,common});
  return common;
}

function drawVehicle(vehicle, center, selected, lanePixels, level, preview = false, nativeLength = null) {
  const pose = vehiclePoses.get(vehicle.id);
  const index = Math.abs(Number(vehicle.id)) % vehicleArt.length;
  const type = vehicle.display_vehicle_type;
  const image = type === 'truck' || type === 'bus' ? fleetArt[type] : vehicleArt[index];
  const nominal = nativeLength ? {length:nativeLength,width:lanePixels*.56} : vehicleDimensions(lanePixels, type);
  const ready = image?.complete && image.naturalWidth && image.naturalHeight && nominal.length >= 7;
  let length = nominal.length, width = nominal.width, source;
  if (ready) {
    source = fleetCrop[type] ?? [0,0,image.naturalWidth,image.naturalHeight];
    if (nativeLength) width=Math.min(width,length*source[3]/source[2]);
    else {
      const fit = Math.min(length / source[2], width / source[3]);
      length = source[2] * fit;
      width = source[3] * fit;
    }
  } else if (nativeLength) {
    width=Math.min(width,length*.39);
  }
  const stopped = vehicle.speed === 0;
  ctx.save();
  // Road markings can leave a dash pattern on the shared canvas context.
  ctx.setLineDash([]);
  ctx.translate(...center);
  if (preview) ctx.globalAlpha = .75;
  const heading = vehicle.sceneHeading ?? pose?.heading ?? 0;
  ctx.rotate(heading);
  if (nativeLength) ctx.translate(-length/2,0);
  if (source) {
    ctx.drawImage(image, ...source, -length / 2, -width / 2, length, width);
  } else {
    ctx.fillStyle = stopped ? '#ffd070' : '#6bc4ff';
    ctx.beginPath();
    ctx.roundRect(-length / 2, -width / 2, length, width, width * .22);
    ctx.fill();
  }
  if (selected || vehicle.merge_wait_now || (stopped && length >= 7)) {
    const pad = Math.min(selected ? 1.5 : .6, length*.095);
    ctx.beginPath();
    ctx.roundRect(-length / 2 - pad, -width / 2 - pad, length + 2 * pad, width + 2 * pad, width * .3);
    ctx.strokeStyle = vehicle.merge_wait_now ? '#ffbf62' : selected ? '#8adeff' : '#ffd070';
    ctx.lineWidth = selected ? 1.25 : .8;
    ctx.stroke();
  }
  if (nativeLength && vehicle.tail_in_merge) {
    ctx.beginPath();
    ctx.arc(-length/2,0,3.3,0,Math.PI*2);
    ctx.fillStyle='#66f5e5'; ctx.fill();
  }
  ctx.restore();
  const hitCenter = nativeLength ? [center[0]-Math.cos(heading)*length/2,center[1]-Math.sin(heading)*length/2] : center;
  if (!preview) hitTargets.push({kind: 'vehicle', id: vehicle.id, level,
    center:hitCenter, heading, halfLength:length / 2, halfWidth:width / 2});
}

const lightColors = {R:'#ff615d',Y:'#ffcc43',G:'#49ef94'};

// Anchor each housing to its lane group, with no leader or colored road stripe.
// In crowded projections collapse the whole housing to a single lens in place.
function drawSignalHeads(context,heads,pixels) {
  if (!heads.length) return;
  const radius = Math.min(3.75,1.65+pixels*.09);
  const width = 8.4*radius, height = 3.55*radius;
  const compact = new Set();
  const overview = pixels < 8;
  if (!overview) {
    const ordered = heads.slice().sort((a,b)=>a.point[0]-b.point[0]);
    for (let i=0; i<ordered.length; ++i) {
      const a=ordered[i];
      for (let j=i-1; j>=0; --j) {
        const b=ordered[j];
        if (a.point[0]-b.point[0] > width+3) break;
        if (Math.abs(a.point[1]-b.point[1]) < height+3) {
          compact.add(a.cross);
          compact.add(b.cross);
        }
      }
    }
  }
  context.save();
  const disc=(x,y,r,ink)=>{
    context.beginPath();
    context.arc(x,y,r,0,2*Math.PI);
    context.fillStyle=ink;
    context.fill();
  };
  for (const head of heads) {
    const {point:[x,y],color}=head;
    const active=lightColors[color];
    if (overview || compact.has(head.cross)) {
      const r=Math.min(3.3,Math.max(1.6,pixels*.58));
      disc(x,y,r+1.15,'#08131c');
      disc(x,y,r,active??'#afc1cd');
      continue;
    }
    context.beginPath();
    context.roundRect(x-width/2,y-height/2,width,height,height*.44);
    context.fillStyle='#0b151e';
    context.fill();
    context.strokeStyle='#97afbf';
    context.lineWidth=1;
    context.stroke();
    for (const [i,lamp] of ['R','Y','G'].entries()) {
      const cx=x+(i-1)*2.55*radius;
      if (lamp===color) {
        disc(cx,y,radius*1.28,active+'42');
        disc(cx,y,radius,active);
      } else disc(cx,y,radius*.87,active?'#354653':'#8298a6');
    }
  }
  context.restore();
}

function drawCoordinateGrid(width,height,scale,ySign) {
  const factor = frame.state.units?.meters_per_coordinate ?? 1;
  const unit = frame.state.units ? 'm' : '坐标单位';
  const requested = Number(element('map-grid-spacing').value);
  if (!(requested>0 && scale>0 && factor>0)) return;
  const gap = requested * Math.max(1,Math.ceil(29*factor/(scale*requested)));
  const {cx,cy} = roadBounds(frame.geometry);
  const [x0,y0] = localXY(...mapProjection(0,0));
  const [x1,y1] = localXY(...mapProjection(width,height));
  const paint = (px,py,value,isX) => {
    ctx.beginPath();
    if (isX) { ctx.moveTo(px,0); ctx.lineTo(px,height); }
    else { ctx.moveTo(0,py); ctx.lineTo(width,py); }
    ctx.lineWidth = value===0 ? 1.5 : 1;
    ctx.strokeStyle = paintColors.grid + (value===0 ? 'b0' : '54');
    ctx.stroke();
    const label = String(value);
    if ((isX && px>30 && px+ctx.measureText(label).width+4<width) || (!isX && py>=24 && py<height-24)) {
      const x=isX?px+3:4, y=isX?13:py-3;
      ctx.strokeStyle=paintColors['map-bg']; ctx.lineWidth=3;
      ctx.strokeText(label,x,y);
      ctx.fillText(label,x,y);
    }
  };
  ctx.save();
  ctx.setLineDash([]);
  ctx.font='11px "Segoe UI", sans-serif';
  ctx.fillStyle=paintColors.text;
  const lead = start => Math.ceil(start/gap)*gap;
  for(let x=lead(x0);x<=x1;x+=gap)paint(mapToScreen(cx+x/factor,cy)[0],0,x,true);
  for(let y=lead(Math.min(y0,y1));y<=Math.max(y0,y1);y+=gap)paint(0,mapToScreen(cx,cy+y/factor)[1],y,false);
  const [ox,oy] = mapToScreen(cx,cy);
  ctx.strokeStyle=paintColors['map-bg']; ctx.lineWidth=3;
  ctx.strokeText('(0, 0)',ox+5,oy-5);
  ctx.fillText('(0, 0)',ox+5,oy-5);
  ctx.restore();
  const note = element('map-grid-note');
  note.hidden = false;
  const label = `路网中心 (0, 0) · ${gap} ${unit} · X 向右、Y 向${ySign===1?'下':'上'}` +
    (gap!==requested?`（缩小视图：设定间距 ${requested} ${unit}）`:'');
  if(note.textContent!==label)note.textContent=label;
}

function drawWatchBadges(roads,at,width,height,vehicleLevel,fleet) {
  if (!watched.size) return;
  const vehicles = new Map(fleet.map(v=>[v.id,v]));
  ctx.save();
  ctx.setLineDash([]);
  ctx.font='bold 10px "Segoe UI", sans-serif';
  ctx.textAlign='center';
  ctx.textBaseline='middle';
  const occupied=[];
  for(const item of watched.values()){
    const vehicle = item.kind==='vehicle' && vehicles.get(item.id);
    const road = item.kind==='link' && roads.get(item.id);
    const anchor = vehicle && Number.isFinite(vehicle.x) && Number.isFinite(vehicle.y) ? at(vehicle.x,vehicle.y) :
      road ? [
        (road.line[0][0]+road.line.at(-1)[0]+road.edge[0][0]+road.edge.at(-1)[0])/4,
        (road.line[0][1]+road.line.at(-1)[1]+road.edge[0][1]+road.edge.at(-1)[1])/4
      ] : null;
    if (!anchor || coveredAt(anchor, vehicle ? vehicleLevel(vehicle) : road.level)) continue;
    const [px,py]=anchor;
    const offset=[[12,-13],[12,14],[-14,-13],[-14,14],[0,-32],[0,32]].find(([dx,dy])=>
      px+dx>=12&&py+dy>=9&&px+dx<width-12&&py+dy<height-9&&
      !occupied.some(([ax,ay])=>Math.hypot(ax-px-dx,ay-py-dy)<21));
    if(!offset)continue;
    const x=px+offset[0],y=py+offset[1];
    ctx.beginPath();ctx.moveTo(px,py);ctx.lineTo(x,y);
    ctx.strokeStyle=watchColor(item);ctx.lineWidth=1;ctx.stroke();
    occupied.push([x,y]);
    const text=String(item.number),half=Math.max(8,ctx.measureText(text).width/2+3);
    ctx.beginPath();
    ctx.roundRect(x-half,y-7,half*2,14,4);
    ctx.fillStyle=paintColors['map-bg']; ctx.fill();
    ctx.strokeStyle=watchColor(item); ctx.lineWidth=2; ctx.stroke();
    ctx.fillStyle=paintColors.text; ctx.fillText(text,x,y);
  }
  ctx.restore();
}

function drawVehicleCoordinates(points) {
  if (!points.length) return;
  ctx.save();
  ctx.setLineDash([]);
  ctx.lineWidth = 1.7;
  ctx.strokeStyle = '#fff2ef';
  ctx.fillStyle = '#ff343f';
  for (const [x,y] of points) {
    ctx.beginPath();
    ctx.arc(x,y,3.3,0,2*Math.PI);
    ctx.fill();
    ctx.stroke();
  }
  ctx.restore();
}

function syncCoordinateGrid() {
  const enabled = Boolean(frame?.state);
  const toggle = element('map-grid-toggle'), spacing = element('map-grid-spacing');
  toggle.disabled = !enabled;
  spacing.disabled = !enabled || !gridVisible;
  const unit = frame?.state?.units ? ' m' : ' 单位';
  if (spacing.dataset.unit !== unit) {
    spacing.dataset.unit = unit;
    for (const option of spacing.options) option.textContent=option.value+unit;
  }
}
element('map-grid-toggle').onclick = () => {
  gridVisible=!gridVisible;
  element('map-grid-toggle').setAttribute('aria-pressed',String(gridVisible));
  syncCoordinateGrid();
  drawMap();
};
element('map-grid-spacing').onchange = drawMap;

function cropFill(road) {
  if (road.truncated) return '#644c86';
  return road.completed?.length ? '#235957' : null;
}

function cropDescription(road) {
  if (road.truncated) return '边界待核实 · 仅驶出。' + (road.cut_reason ? road.cut_reason + '。' : '');
  return (road.completed ?? []).map(end =>
    (end.reentry ? '已核实原路出框后再次入框' : '沿原路补全 ' + end.length_m + ' m 至 OSM 节点 ' + end.node) +
    (end.at_crop ? '，车辆在选框边缘进出，框外路段不计入行程。' : '。')).join('');
}

function showCropKey(prefix, completed, truncated) {
  const complete = element(prefix + '-completed');
  const cut = element(prefix + '-truncated');
  complete.hidden = !completed;
  cut.hidden = !truncated;
  const action = prefix === 'map' ? '点击逐段定位。' : '';
  if (completed) {
    complete.textContent = '原路补全 ' + completed;
    complete.title = action + '按物理路段计数。虚线为原选框，绿色表示已沿原路补全，较远的端点在框边收发车。';
  }
  if (truncated) {
    cut.textContent = '边界待核实 ' + truncated;
    cut.title = action + '紫色路段不能生成来车，已在路网上的车辆仍可驶出。按物理路段计数。';
  }
}

// Each click advances one physical segment even when it has two directions.
function locateBoundaryRoad(kind) {
  const roads = new Map();
  for (const link of frame?.geometry?.links ?? []) {
    if (link[kind] && !roads.has(link.segment_id)) roads.set(link.segment_id,link);
  }
  if (!roads.size) return;
  const current = selection?.kind === 'link' && frame.geometry.links.find(link=>link.id===selection.id);
  const links = [...roads.values()];
  const i = current ? links.findIndex(link=>link.segment_id===current.segment_id) : -1;
  locateObject({kind:'link',id:links[(i+1) % links.length].id});
}
element('map-completed').onclick = () => locateBoundaryRoad('completed');
element('map-truncated').onclick = () => locateBoundaryRoad('truncated');

function drawCropFrame(context, project, size) {
  if (!size) return;
  const [x,y] = project([0,0]);
  const [right,top] = project(size);
  context.save();
  context.setLineDash([6,5]);
  context.lineWidth = 1.2;
  context.strokeStyle = paintColors.grid + 'aa';
  context.strokeRect(x,y,right-x,top-y);
  context.restore();
}

function drawMap() {
  syncCoordinateGrid();
  const {width, height} = prepareCanvas(map, ctx);
  hitTargets = [];
  bridgeMarkers = [];
  bridgeVehicles = [];
  orbit.pick = null;
  mapProjection = undefined;
  mapToScreen = undefined;
  element('map-grid-note').hidden = true;
  if (!gridVisible && !spatialView) {
    for (let x = 20; x < width; x += 24) {
      for (let y = 20; y < height; y += 24) circle(x, y, .8, paintColors.dot);
    }
  }
  const ySign = frame?.berlin_trial ? 1 : -1;
  const layout = frame?.geometry?.links && deckLayout(frame.geometry);
  const profile = layout?.geometry.links.length && (layeredView || layout.geometry.directed_import)
    ? bridgeScene(layout.geometry,ySign) : null;
  const scene = layeredView ? profile : null;
  const cars = layout && frame.state ? layout.fleet(frame.state.vehicles) : [];
  if (spatialView && scene && frame.state && width && height) {
    drawSpatialMap(scene,width,height,layout,cars);
    return;
  }
  const geometry = scene?.geometry ?? profile?.plan ?? layout?.geometry;
  const fleet = scene ? scene.fleet(cars) : cars;
  if (layeredView) {
    bridgeVehicles = fleet?.filter(v => v.under) ?? [];
    element('bridge-count').textContent = bridgeVehicles.length;
    element('bridge-locate').disabled = !bridgeVehicles.length;
  }
  if (!frame?.state || !geometry?.links.length) return;
  const links = geometry.links.filter(link => link.points.length >= 2);
  if (!links.length) return;
  const laneWidth = geometry.lane_width ?? 10;
  const margin = Math.max(...links.map(link => link.lanes)) * laneWidth;
  const {minX,maxX,minY,maxY} = roadBounds(frame.geometry);
  const projected = scene ? roadBounds(geometry) : null;
  const extraX = projected ? Math.max(0, minX-projected.minX, projected.maxX-maxX) : 0;
  const extraY = projected ? Math.max(0, minY-projected.minY, projected.maxY-maxY) : 0;
  if (!width || !height) return;
  const padding = Math.min(26, width * .05, height * .05);
  const fitScale = Math.min((width - 2 * padding) / (maxX - minX + 2 * (margin+extraX)),
                            (height - 2 * padding) / (maxY - minY + 2 * (margin+extraY)));
  // Pan is stored in screen pixels. Keep the same network point at the center on resize.
  if (mapFitScale && mapFitScale !== fitScale) {
    const ratio = fitScale / mapFitScale;
    viewport.x *= ratio;
    viewport.y *= ratio;
  }
  mapFitScale = fitScale;
  const scale = viewport.zoom * mapFitScale;
  const lanePixels = scale * laneWidth;
  const zoomIndicator = element('zoom-level');
  zoomIndicator.textContent = `${Math.round(viewport.zoom * 100)}%`;
  zoomIndicator.title = `相对全图视角 · 每车道约 ${lanePixels.toFixed(1)} 屏幕像素`;
  const stripeSign = geometry.directed_import ? ySign : -ySign;
  if(followVehicle!==undefined && !drag){
    const tracked=fleet.find(v=>v.id===followVehicle);
    if(tracked){
      viewport.x=-(tracked.x-(minX+maxX)/2)*scale;
      viewport.y=-ySign*(tracked.y-(minY+maxY)/2)*scale;
    }else followVehicle=undefined;
  }
  const at = (x, y) => [width / 2 + viewport.x + (x - (minX + maxX) / 2) * scale,
                       height / 2 + viewport.y + ySign * (y - (minY + maxY) / 2) * scale];
  mapToScreen = at;
  objectToScreen = (target,x,y) => {
    if (target.kind==='link') [x,y]=layout.translate(target.id,x,y);
    if (!scene && target.kind!=='vehicle') return at(x,y);
    if (target.kind === 'link') return at(...scene.onRoad(target.id,x,y));
    if (target.kind === 'junction') return at(...scene.onJunction(target.id,x,y));
    const car = fleet.find(v=>v.id===target.id);
    return car ? at(car.x,car.y) : mapToScreen(x,y);
  };
  if (geometry.district?.complete_edges) drawCropFrame(ctx, ([x,y])=>at(x,y), geometry.district.reference_size);
  mapProjection = (x, y) => [(x - width / 2 - viewport.x) / scale + (minX + maxX) / 2,
                            ySign * (y - height / 2 - viewport.y) / scale + (minY + maxY) / 2];
  const selected = (kind, id) => selection?.kind === kind && selection.id === id;
  const approaches = mapSignals(frame.signals);
  const stopByLink = new Map(approaches.map(approach => [approach.link_id, [approach.x, approach.y]]));
  const roads = new Map(), junctions = new Map(), layers = new Map();
  function layerAt(level) {
    if (!layers.has(level)) layers.set(level, {level, roads:[], junctions:[], vehicles:[], approaches:[], highlights:[]});
    return layers.get(level);
  }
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
    const edge = link.deckEdge ? link.deckEdge.map(p => at(...p)) : roadStripe(line, stripeSign * link.lanes * lanePixels);
    const stripe = lane => {
      if (!link.deckEdge) return roadStripe(line, stripeSign * lane * lanePixels);
      const f = lane / link.lanes;
      return line.map(([x,y],i) => [x+(edge[i][0]-x)*f,y+(edge[i][1]-y)*f]);
    };
    const level = Number(link.layer) || 0;
    const road = {link, line, edge, level, stripe};
    roads.set(link.id, road);
    layerAt(level).roads.push(road);
    for (const [id, i] of [[link.start_junction, 0], [link.end_junction, line.length - 1]]) {
      if (id == null) continue;
      // Only actual shared endpoints form a deck. A crossing in XY cannot raise a ground junction.
      if (!junctions.has(id)) junctions.set(id, {level, edges:[]});
      const node = junctions.get(id);
      node.level = Math.max(node.level, level);
      node.edges.push(line[i], edge[i]);
    }
  }
  for (const junction of geometry.junctions) {
    const node = junctions.get(junction.id);
    layerAt(node?.level ?? 0).junctions.push({junction, edges:node?.edges ?? []});
  }
  // Inside a junction the engine reports link_id = -1, including on elevated decks.
  const vehicleLevel = v => scene ? v.level : profile ? profile.vehicleLevel(v) :
    (v.in_cross ? junctions.get(v.cross_id) : roads.get(v.link_id))?.level ?? 0;
  for (const v of fleet) layerAt(vehicleLevel(v)).vehicles.push(v);
  for (const approach of approaches) {
    const road = roads.get(approach.link_id);
    if (road && approach.head && approach.lane_id<road.link.lanes) {
      const point = road.stripe(approach.centerLane).at(-1);
      if (point[0]>=-20 && point[0]<=width+20 && point[1]>=-10 && point[1]<=height+10)
        layerAt(road.level).approaches.push({point,color:approach.color,cross:approach.cross});
    }
  }
  function highlight(focus, fill, color) {
    const road = roads.get(focus?.link_id), lane = focus?.lane_id;
    if (road && Number.isInteger(lane) && lane >= 0 && lane < road.link.lanes) {
      layerAt(road.level).highlights.push({road, lane, fill, color});
    }
  }
  highlight(selection?.laneFocus, 'rgba(255,191,99,.24)', '#ffc071');
  for (const approach of phaseFocus ?? []) highlight(approach, 'rgba(84,237,224,.31)', '#60e6de');

  ctx.lineJoin = 'round';
  ctx.lineCap = 'butt';
  // Keep one fleet scale across levels, even as vehicles enter or leave a bridge.
  const vehicleLanePixels = lanePixels * queueSpriteScale(frame.state.vehicles, laneWidth);
  const spriteMargin = Math.max(9,vehicleLanePixels);
  const coordinates = [];
  const ordered = [...layers.values()].sort((a,b) => a.level - b.level);
  const mesh=planMesh(geometry);
  const paint=lanePixels>=3?streetPaint(geometry,mesh):null;
  const surface=color=>planAsphalt(color,lanePixels,at(0,0));
  const marking=(points,ink)=>fillPolygon(points.map(p=>at(...p)),roadCSS[ink]);
  const visibleRoad=(a,b,margin)=>Math.min(a[0],b[0])<=width+margin && Math.max(a[0],b[0])>=-margin &&
    Math.min(a[1],b[1])<=height+margin && Math.max(a[1],b[1])>=-margin;
  const rimLayer=rim=>(rim.kind==='link'?roads:junctions).get(rim.id)?.level??0;
  const junctionPaths=new Map();
  for (const layer of ordered) {
    const {level} = layer;

    if (level>0 && lanePixels>=3) for (const edge of mesh.borders) {
      if (rimLayer(edge)===level && Math.max(edge.a[2],edge.b[2])>0 && visibleRoad(at(...edge.a),at(...edge.b),lanePixels)) deckShadow(edge,at,lanePixels);
    }
    if (scene && level > 0) drawBridgeSides(layer.roads, lanePixels);
    // Paint the next deck over the whole lower scene, including partially covered vehicles.
    for (const {junction, edges} of layer.junctions) {
      const center = at(junction.x, junction.y);
      const color=pavementColor(null,paintColors.road,junction.z??level);
      const fill = surface(selected('junction', junction.id) ? paintColors.selected : color);
      let path;
      if (edges.length >= 3) path = fillPolygon(convexHull([...edges, center]), fill);
      else if (junction.radius > 0) {
        path = new Path2D();
        path.arc(...center, junction.radius * scale, 0, 2 * Math.PI);
        ctx.fillStyle = fill;
        ctx.fill(path);
      }
      junctionPaths.set(junction.id,path);
      hitTargets.push({kind:'junction', id:junction.id, level, path, center,
        radius: Math.max(5, ...edges.map(p => Math.hypot(p[0] - center[0], p[1] - center[1])))});
    }
    for (const {link, line, edge, stripe} of layer.roads) {
      const active = selected('link', link.id);
      const solid=active?paintColors.selected:link.truncated?'#594f6e':null;
      const gradient=solid ? null : roadGradient(link,line,edge,paintColors.road);
      const roadFill=solid??pavementColor(link,paintColors.road,link.heights?.[0]);
      const path=fillPolygon([...line,...edge.slice().reverse()],gradient??surface(roadFill));
      if (link.truncated) {
        for (const end of [link.start_junction == null ? 0 : null, link.end_junction == null ? line.length-1 : null]) {
          if (end != null) stroke([line[end],edge[end]], 3, '#e5c7ff', [4,2]);
        }
      }
      hitTargets.push({kind: 'link', id: link.id, level, path, line: stripe(link.lanes / 2),
        radius: link.lanes * lanePixels / 2});
    }

    if (level===0) for (const {id,pivot,arc} of mesh.corners) {
      const center=at(...pivot);
      if (!visibleRoad(center,center,lanePixels)) continue;
      const path=fillPolygon([pivot,...arc].map(p=>at(...p)),surface(selected('junction',id)?paintColors.selected:paintColors.road));
      // One hit target per junction, including the rounded approaches.
      junctionPaths.get(id)?.addPath(path);
    }
    for (const rim of mesh.borders) {
      if (rimLayer(rim)!==level) continue;
      const a=at(...rim.a),b=at(...rim.b);
      if (!visibleRoad(a,b,lanePixels)) continue;
      const link=rim.kind==='link' ? roads.get(rim.id)?.link : null;
      const active=selected(rim.kind,rim.id);
      const ink=edgeInk(link,active,level>0);
      if (lanePixels>=7) roadside(rim,laneWidth,lanePixels,ink,marking,true);
      else stroke([a,b],active?2.6:Math.min(1.15,.58+.08*lanePixels),roadCSS[ink]);
    }
    if (paint) for (const road of layer.roads) {
      const {line,link}=road;
      if (!line.some((p,i)=>i && visibleRoad(line[i-1],p,(link.lanes+1)*lanePixels))) continue;
      for (const stripe of paint.get(link.id)??[]) {
        if (lanePixels>=stripe.min) marking(stripe.points,stripe.ink);
      }
    }

    if (gridVisible && layer === ordered.at(-1)) drawCoordinateGrid(width,height,scale,ySign);
    for (const {road, lane, fill, color} of layer.highlights) {
      const near = road.stripe(lane);
      const far = road.stripe(lane + 1);
      fillPolygon([...near, ...far.slice().reverse()], fill);
      stroke(near, 2, color);
      stroke(far, 2, color);
    }
    for (const vehicle of layer.vehicles) {
      if (!Number.isFinite(vehicle.x) || !Number.isFinite(vehicle.y)) continue;
      const confirmed = at(vehicle.x, vehicle.y);
      const inspected = selected('vehicle', vehicle.id);
      const moving = drag?.vehicle?.id === vehicle.id && drag.preview;
      const center = moving ? drag.preview : confirmed;
      if ((inspected || watched.has(`vehicle:${vehicle.id}`)) && confirmed[0]>=-5 && confirmed[0]<=width+5 &&
          confirmed[1]>=-5 && confirmed[1]<=height+5) coordinates.push({point:confirmed, level});
      if (center[0]<-spriteMargin || center[0]>width+spriteMargin ||
          center[1]<-spriteMargin || center[1]>height+spriteMargin) continue;
      const nativeLength = frame.coach_trial && frame.state.units && vehicle.body_length_m ?
        vehicle.body_length_m / frame.state.units.meters_per_coordinate * scale : null;
      const subject=frame.coach_trial && vehicle.id===frame.state.trial_vehicle_id;
      drawVehicle(vehicle, center, moving || inspected || subject, nativeLength ? lanePixels : vehicleLanePixels,
        level, Boolean(moving), nativeLength);
    }
    drawSignalHeads(ctx,layer.approaches,lanePixels);
  }
  drawWatchBadges(roads,at,width,height,vehicleLevel,fleet);
  // Fixed-size markers can be wider than the entire deck at overview scale.
  drawVehicleCoordinates(coordinates.filter(({point,level}) => !coveredAt(point, level)).map(({point}) => point));
  if (scene) {
    bridgeMarkers = drawBridgeMarkers(bridgeVehicles, at, lanePixels, width, height);
  }
}

function segmentDistance(x, y, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const length2 = dx * dx + dy * dy;
  const t = length2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / length2)) : 0;
  return Math.hypot(x - a[0] - t * dx, y - a[1] - t * dy);
}

// Use the same boundaries as the fill, including bends and junctions. Canvas
// hit testing takes backing-store coordinates while pointers use CSS pixels.
function surfaceAt([x, y]) {
  const ratio = ctx.getTransform().a;
  return hitTargets.findLast(target => target.path && ctx.isPointInPath(target.path, x * ratio, y * ratio)) ?? null;
}

function coveredAt(point, level) {
  const surface = surfaceAt(point);
  return surface && surface.level > level;
}

map.addEventListener('click', event => {
  if (suppressClick) return;
  const x = event.offsetX, y = event.offsetY;
  const surface = surfaceAt([x,y]);
  let marker, closest = Infinity;
  for (const m of bridgeMarkers) {
    const distance = Math.hypot(x-m.pin[0],y-m.pin[1]);
    if (distance <= m.radius && distance < closest) {
      marker = m;
      closest = distance;
    }
  }
  const target = marker ?? (spatialView ? orbit.pick?.(x,y) : vehicleAt([x,y], surface) ?? surface ?? hitTargets.findLast(target => target.kind === 'vehicle' ? false : target.center ?
    Math.hypot(x - target.center[0], y - target.center[1]) <= target.radius :
    target.line.slice(1).some((point, index) => segmentDistance(x, y, target.line[index], point) <= target.radius)));
  if(!target||target.kind!=='vehicle'||target.id!==followVehicle){followVehicle=undefined;renderWatch();}
  inspectObject(target);
});
function pointOnMap(event) {
  const bounds = map.getBoundingClientRect();
  return [event.clientX - bounds.left, event.clientY - bounds.top];
}

function vehicleAt(point, surface = surfaceAt(point)) {
  let nearest, distance = Infinity;
  for (const target of hitTargets) {
    if (target.kind !== 'vehicle' || (surface && target.level < surface.level)) continue;
    const dx = point[0] - target.center[0], dy = point[1] - target.center[1];
    const cos = Math.cos(target.heading), sin = Math.sin(target.heading);
    const along = Math.abs(dx * cos + dy * sin), across = Math.abs(-dx * sin + dy * cos);
    if (along > Math.max(4, target.halfLength + 1.5) || across > Math.max(3, target.halfWidth + 1.5)) continue;
    // At low zoom the extra click tolerance can extend beyond the entire bridge.
    if ((along > target.halfLength || across > target.halfWidth) && coveredAt(target.center, target.level)) continue;
    const d = Math.hypot(dx, dy);
    if (!nearest || target.level > nearest.level || (target.level === nearest.level && d < distance)) {
      nearest = target;
      distance = d;
    }
  }
  return nearest;
}

map.addEventListener('contextmenu',event=>{if (spatialView) event.preventDefault();});
map.addEventListener('pointerdown', event => {
  if ((event.button !== 0 && !(spatialView && event.button===2)) || !event.isPrimary || drag) return;
  suppressClick = false;
  const vehicle = !layeredView && !replayFrames && !frame?.coach_trial && online && !pending && ['paused', 'running'].includes(frame?.mode)
    ? vehicleAt(pointOnMap(event)) : undefined;
  drag = {pointer: event.pointerId, x: event.clientX, y: event.clientY,
          mapX: viewport.x, mapY: viewport.y, vehicle, scenario: frame?.scenario,
          boundary: frame?.mode === 'paused' ? frame : undefined};
  if (spatialView && mapProjection && event.button===0 && !event.shiftKey && !orbit.pan) {
    drag.orbit={yaw:orbit.yaw,pitch:orbit.pitch,anchor:orbit.anchor,scale:mapFitScale*viewport.zoom,zoomed:viewport.zoom>1.05};
  }
  map.setPointerCapture(event.pointerId);
});
map.addEventListener('pointermove', event => {
  if (!drag || drag.pointer !== event.pointerId) return;
  const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
  if (Math.hypot(dx, dy) < 4 && !suppressClick) return;
  suppressClick = true;
  if (drag.orbit) {
    orbit.yaw=(drag.orbit.yaw+dx*.38)%360;
    orbit.pitch=Math.min(82,Math.max(14,drag.orbit.pitch+dy*.28));
    orbit.focus=drag.orbit.anchor;
  } else if (drag.vehicle) {
    const active = drag;
    active.preview = pointOnMap(event);
    if (!active.boundary && !active.paused) {
      element('map-edit-status').textContent = '正在暂停，松手后将车辆放到目标车道。';
      active.paused = command('pause').then(ok => ok && frame?.mode === 'paused' ? frame : undefined);
    }
  } else {
    if(followVehicle!==undefined){followVehicle=undefined;renderWatch();}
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
  const point = pointOnMap(event), surface = surfaceAt(point);
  const raw = mapProjection(...point);
  const [x,y] = surface?.kind==='link' ? deckLayout(frame.geometry).translate(surface.id,...raw,true) : raw;
  inspectObject(vehicle);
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
  if (!mapFitScale) drawMap();
  if (!mapFitScale) return;
  const laneWidth = frame.geometry.lane_width ?? 10;
  const maxZoom = Math.max(12, 40 / (mapFitScale * laneWidth));
  const zoom = Math.min(maxZoom, Math.max(.35, viewport.zoom * multiplier));
  if (zoom === viewport.zoom) return;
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
new ResizeObserver(renderObjectSpeedPlot).observe(element('selection-speed-plot'));
new ResizeObserver(()=>{
  if (!element('watch-panel').hidden && watchMode==='compare' && !element('watch-comparison').hidden) {
    drawWatchComparison([...watched.values()].filter(item=>item.kind==='link'&&item.compare),trackSamples());
  }
}).observe(element('watch-chart'));
element('fit-map').onclick = () => { followVehicle=undefined;renderWatch();viewport = {zoom: 1, x: 0, y: 0}; mapFitScale = undefined; orbit.reset(); drawMap(); };
element('coach-open').onclick = () => {
  const panel = element('coach-config');
  panel.hidden = !panel.hidden;
  element('coach-open').setAttribute('aria-expanded',String(!panel.hidden));
};
element('coach-form').onsubmit = async event => {
  event.preventDefault();
  const seed = element('coach-seed');
  if (!seed.reportValidity()) return;
  const ok = await command('load_coach_trial', {stream:element('coach-stream').value,
    vehicle:element('coach-vehicle').value,seed:seed.valueAsNumber});
  if (ok) {
    showScenarioPreview(false);
    element('coach-config').hidden = true;
    element('coach-open').setAttribute('aria-expanded','false');
    element('run').focus({preventScroll:true});
  }
};
element('load').onclick = async () => {
  const seedInput = element('seed');
  if (!seedInput.checkValidity()) { showSettings(true); seedInput.reportValidity(); return; }
  const scenario = selectedScenario();
  if (!scenario) { setDrawer('map', true); return; }
  const imported = scenario.startsWith('job-');
  const data = imported ? {job_id: scenario.slice(4)} : {scenario};
  if (!imported && presetDrafts.get(scenario)?.size) data.phase_plans = [...presetDrafts.get(scenario)];
  if (seedInput.value !== '') data.seed = seedInput.valueAsNumber;
  if (await command(imported ? 'load_job' : 'load', data)) showScenarioPreview(false);
};

function drawScenarioPreview(geometry,focus=[]) {
  const svg = element('scenario-preview-map'), ns = 'http://www.w3.org/2000/svg';
  const roads = geometry.links.filter(link=>link.points.length>1);
  if (!roads.length) { svg.replaceChildren(); return; }
  const points = roads.flatMap(link=>link.points);
  const xmin = Math.min(...points.map(p=>p[0])), xmax = Math.max(...points.map(p=>p[0]));
  const ymin = Math.min(...points.map(p=>p[1])), ymax = Math.max(...points.map(p=>p[1]));
  const scale = Math.min(582/Math.max(20,xmax-xmin), 156/Math.max(20,ymax-ymin));
  const at = (x,y)=>[320+(x-(xmax+xmin)/2)*scale,105-(y-(ymax+ymin)/2)*scale];
  const create = (tag,attrs)=>{
    const item=document.createElementNS(ns,tag);
    for(const [key,value] of Object.entries(attrs)) item.setAttribute(key,value);
    return item;
  };
  svg.replaceChildren(
    ...roads.map(link=>create('polyline',{points:link.points.map(p=>at(...p).join(',')).join(' '),
      stroke:focus.some(a=>a.link_id===link.id)?'#45ffb2':'#84bbdc','stroke-width':Math.min(8,2+link.lanes),fill:'none','stroke-linejoin':'round','stroke-linecap':'round'})),
    ...geometry.junctions.map(j=>{const [cx,cy]=at(j.x,j.y);return create('circle',{cx,cy,r:4,fill:'#e3f4ff',stroke:'#376685'});})
  );
}

async function refreshScenarioPreview() {
  const scenario = selectedScenario();
  const status = element('scenario-preview-status'), config = element('scenario-phase-config');
  scenarioPreviewRequest?.abort();
  const request = new AbortController();
  scenarioPreviewRequest = request;
  currentScenarioPreview = null;
  config.disabled = true;
  element('scenario-preview-map').replaceChildren();
  if (!scenario) { status.textContent = '请先框选或导入路网。'; return; }
  status.textContent = '正在读取路网轮廓…';
  try {
    const url = `/api/scenario-preview?${new URLSearchParams({scenario})}`;
    const result = scenario.startsWith('job-') && frame?.scenario === scenario && frame.geometry ?
      {scenario, geometry:frame.geometry, signals:[]} :
      await readResponse(await fetch(url,{signal:AbortSignal.any([request.signal,AbortSignal.timeout(10000)])}));
    if (request.signal.aborted || selectedScenario() !== scenario) return;
    currentScenarioPreview = result;
    drawScenarioPreview(result.geometry);
    const {links,junctions} = result.geometry;
    const name = scenario.startsWith('job-') ? '自定义路网' : scenarioPicker.selectedOptions[0]?.textContent;
    status.textContent = `${name} · ${links.length} 条路段 / ${junctions.length} 个路口。仅预览，未载入。`;
    config.disabled = scenario === 'berlin-trial' || !result.signals.some(s=>s.configurable_phases.length>=2);
  } catch (error) {
    if (!request.signal.aborted) status.textContent = `暂时无法预览：${error.message}`;
  }
}

function showScenarioPreview(open) {
  element('scenario-preview').hidden = !open;
  element('scenario-preview-open').setAttribute('aria-expanded',String(open));
  if (open) refreshScenarioPreview();
  else scenarioPreviewRequest?.abort();
}
element('scenario-preview-open').onclick = () => showScenarioPreview(element('scenario-preview').hidden);
element('scenario-preview-close').onclick = () => showScenarioPreview(false);
element('scenario-phase-config').onclick = () => {
  if (!currentScenarioPreview) return;
  previewSignalContext = currentScenarioPreview;
  renderSignals(); renderControls(); setSignalSize(true);
};
for (const action of ['run', 'pause', 'stop']) element(action).onclick = () => command(action);
element('step').onclick = () => command('step', {count: 1});
element('rate').onchange = event => command('rate', {rate: Number(event.target.value)});
element('lane-model').onchange = event => command('lane_model',{model:event.target.value,run_id:frame.run_id});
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
  const range = element('observation-limit-steps');
  const start = element('observation-from'), end = element('observation-to'), id = element('observation-id');
  const message = element('observation-feedback');
  const note = text => {message.textContent=text;message.hidden=!text;};
  const help = {
    metrics:'查看每个记录步的在网车辆、停车和流量等总体指标。',
    vehicles:'查看各记录步的车辆位置、车道和速度，可指定车辆 UID。',
    signals:'查看各记录步的控制器相位和信号状态，可指定路口 ID。',
  };
  kind.onchange = () => {
    id.disabled = element('observation-id-row').hidden = kind.value === 'metrics';
    id.value='';
    element('observation-id-label').textContent = kind.value === 'vehicles' ? '车辆 UID（选填）' : '路口 ID（选填）';
    element('observation-kind-help').textContent=help[kind.value];
    note('');
  };
  range.onchange = () => {
    start.disabled = end.disabled = element('observation-step-range').hidden = !range.checked;
    note('');
  };
  element('observation-form').onsubmit = async event => {
    event.preventDefault();
    if (observationDownloading) return;
    if (range.checked && start.value !== '' && end.value !== '' && end.valueAsNumber < start.valueAsNumber) {
      note('结束步必须大于或等于起始步。');
      end.focus();
      return;
    }
    const params = new URLSearchParams({kind: kind.value});
    if (range.checked && start.value !== '') params.set('from_step', start.value);
    if (range.checked && end.value !== '') params.set('to_step', end.value);
    if (!id.disabled && id.value !== '') params.set('id', id.value);
    observationDownloading=true;
    renderControls();
    note('正在准备 CSV…');
    try {
      const response = await fetch('/api/observations.csv?' + params.toString(),{signal:AbortSignal.timeout(20000)});
      if (!response.ok) await readResponse(response);
      const csv = await response.text();
      if (!csv.trimEnd().includes('\n')) {
        note('没有匹配的记录。请扩大仿真步范围，或检查对象编号。');
        return;
      }
      const blob = URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
      const link = document.createElement('a');
      link.href = blob;
      link.download = `traffic-${params.get('kind')}.csv`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(blob),1000);
      note('');
    } catch (error) {
      note('导出失败：' + error.message);
    } finally {
      observationDownloading=false;
      renderControls();
    }
  };
}

function setupRoadnetImport() {
  const form = element('import-form');
  const file = element('import-file');
  const load = element('import-load');
  const message = element('import-feedback');
  const inspect = form.querySelector('button');
  let jobId, seed;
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
      const result = await apiPost('/api/roadnet/inspect', {data_base64: btoa(chunks.join(''))}, 90000);
      if (result.status === 'compiled') {
        jobId = result.job.job_id;
        seed = result.seed;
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
      if (await command('load_job', {job_id: jobId, seed})) {
        if (element('district-studio').open) element('district-studio').dispatchEvent(new Event('dock'));
        setDrawer('map', false);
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
  const config=element('agent-config'), keyField=element('agent-key'), result=element('agent-result');
  const hideKey=()=>{
    keyField.type='password';
    element('agent-reveal').textContent='显示';
    element('agent-reveal').setAttribute('aria-pressed','false');
  };
  element('agent-reveal').onclick=()=>{
    if(keyField.type==='text')return hideKey();
    keyField.type='text';
    element('agent-reveal').textContent='隐藏';
    element('agent-reveal').setAttribute('aria-pressed','true');
  };
  config.oninput=()=>{result.textContent='';};
  element('agent-provider').onchange=event=>{
    element('agent-endpoint').value=event.target.value;
    keyField.value='';
    hideKey();
  };
  element('agent-endpoint').oninput=()=>{element('agent-provider').value='';};
  function apiSettings() {
    return {endpoint:element('agent-endpoint').value.trim(),
      model:element('agent-model').value.trim(),api_key:keyField.value};
  }
  const probe=onSubmit(async()=>{
    hideKey();
    result.textContent='正在测试…';
    try {
      const data=await apiPost('/api/ai/test',apiSettings(),element('agent-timeout').valueAsNumber*1000);
      result.dataset.ok=String(data.connected);
      result.textContent=data.connected?'模型已响应 · 尚未保存':
        '连接失败'+(data.status?' · HTTP '+data.status:'')+'，请核对地址、模型与密钥。';
    } catch {
      result.dataset.ok='false';
      result.textContent='测试失败，请检查输入格式或等待上限。';
    } finally {message.textContent='';}
  });
  element('agent-test').onclick=event=>{if(config.reportValidity())probe(event);};
  config.onsubmit = onSubmit(async () => {
    const key = element('agent-key');
    hideKey();
    const data = await apiPost('/api/ai/config', apiSettings());
    result.dataset.ok='true';
    result.textContent='设置已保存 · 仅当前会话有效';
    key.value = '';
    message.textContent = '模型设置已保存到当前会话。';
    reportStatus(data);
  });
  element('agent-request').onsubmit = onSubmit(async () => {
    const request = {prompt: element('agent-prompt').value.trim()};
    if (draftEditor.value.trim()) request.draft = readDraft();
    showResult(await apiPost('/api/ai/suggest', request, element('agent-timeout').valueAsNumber*1000));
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
      inspectObject(undefined);
      acceptFrame(result);
      confirm.checked = false;
      element('experiment-dialog').close();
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

setupDrawers();

function setupFullscreen() {
  const button=element('full-map'), app=document.documentElement;
  let scroll, nestedStyle;
  const active=()=>document.body.classList.contains('map-fullscreen');
  const apply=value=>{
    if(active()===value)return;
    if(value)scroll=[window.scrollX,window.scrollY];
    document.body.classList.toggle('map-fullscreen',value);
    button.textContent=value?'退出全屏':'全屏沙盘';
    button.setAttribute('aria-pressed',String(value));
    button.title=value?'Esc 返回原工作台':'全屏显示沙盘，Esc 返回';
    if(!value && nestedStyle){window.parent.postMessage('simengpi:unzoom-replay',location.origin);nestedStyle=false;}
    requestAnimationFrame(()=>{
      if(!value && scroll)window.scrollTo(...scroll);
      button.focus({preventScroll:true});
      drawMap();
    });
  };
  const exit=()=>{
    if(document.fullscreenElement===app)document.exitFullscreen().catch(()=>apply(false));
    else apply(false);
  };
  button.onclick=async()=>{
    if(active()){exit();return;}
    apply(true);
    try{
      if(!app.requestFullscreen || !document.fullscreenEnabled)throw new Error('Use window view');
      await app.requestFullscreen();
    }catch{
      if(active()&&window.parent!==window&&location.origin!=='null'){
        nestedStyle=true;
        window.parent.postMessage('simengpi:zoom-replay',location.origin);
      }
    }
  };
  element('full-watch').onclick=()=>showWatch(watchPanel.hidden);
  document.addEventListener('fullscreenchange',()=>apply(document.fullscreenElement===app));
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&active()){
      event.preventDefault();
      event.stopImmediatePropagation();
      exit();
    }
  },true);
}
setupFullscreen();

function setupLiveReplay() {
  const opener = element('open-replay');
  const viewer = element('replay-viewer');
  const replayDocument = element('replay-document');
  const close = () => { if (viewer.open) viewer.close(); };
  const library=element('local-library'), status=element('library-status');
  const launch=url=>{
    if(viewer.open)return;
    viewer.showModal();
    url.searchParams.set('embedded','1');
    replayDocument.src=url.href;
  };
  async function act(task) {
    status.textContent='正在处理…';
    try {await task();await refreshLibrary();}
    catch(error){status.textContent=error.message;}
  }
  function mutate(action,id,name){
    return act(()=>apiPost('/api/replays',{action,id,name}));
  }
  async function refreshLibrary(){
    const data=await readResponse(await fetch('/api/replays'));
    element('library-directory').textContent='存储位置 · '+data.directory;
    element('library-save').disabled=!frame?.recording_id||Boolean(frame?.recording_error);
    status.textContent=frame?.recording_error??(data.records.length?data.records.length+' 条回放':'推进仿真后，第一条记录将显示在这里。');
    element('library-list').replaceChildren(...data.records.map(record=>{
      const row=document.createElement('article'), heading=document.createElement('strong');
      const detail=document.createElement('p'), actions=document.createElement('div');
      heading.textContent=record.name;
      detail.textContent=({auto:'自动保存',archive:'归档',import:'导入'})[record.kind]+' · '+record.scenario+
        ' · 第 0–'+record.last_step+' 步 · '+new Date(record.created/1e6).toLocaleString('zh-CN');
      actions.className='actions';
      const button=(label,action)=>{
        const btn=document.createElement('button');
        btn.textContent=label;btn.onclick=action;actions.append(btn);return btn;
      };
      button('播放',()=>{library.close();launch(new URL('/api/replay.html?recording='+record.id,location.href));});
      const link=document.createElement('a');
      link.className='button-link';link.textContent='导出全程';
      link.download=record.name+'.jsonl';link.href='/api/replays/export?id='+record.id;
      actions.append(link);
      button('重命名',()=>{
        const name=prompt('回放名称',record.name);
        if(name!=null)mutate('rename',record.id,name);
      });
      const remove=button('删除',()=>{
        if(confirm('确认删除本地回放「'+record.name+'」？此操作无法撤销。'))mutate('delete',record.id);
      });
      remove.disabled=Boolean(frame?.state)&&record.id===frame?.recording_id;
      if(remove.disabled)remove.title='请先停止本轮录制。';
      row.append(heading,detail,actions);return row;
    }));
  }
  element('library-close').onclick=()=>library.close();
  element('library-open').onclick=()=>{library.showModal();act(async()=>{});};
  element('library-refresh').onclick=()=>act(async()=>{});
  element('library-save').onclick=()=>{
    const name=prompt('保存当前进度为独立副本',frame.scenario+' · 第 '+(frame.state?.step??frame.trace_last_step)+' 步');
    if(name!=null)mutate('archive',frame.recording_id,name);
  };
  element('library-import').onclick=()=>element('library-file').click();
  element('library-file').onchange=event=>{
    const file=event.target.files[0];
    event.target.value='';
    if(file)act(async()=>readResponse(await fetch('/api/replays/import',{method:'POST',
      headers:{'Content-Type':'application/x-ndjson'},body:file})));
  };
  opener.addEventListener('click', event => {
    if (opener.getAttribute('aria-disabled') === 'true') {
      event.preventDefault();
      return;
    }
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || !viewer.showModal) return;
    event.preventDefault();
    launch(new URL(opener.href));
  });
  element('replay-exit').addEventListener('click', close);
  viewer.addEventListener('close', () => {
    viewer.classList.remove('replay-zoom');
    replayDocument.removeAttribute('src');
    if (opener.getAttribute('aria-disabled') !== 'true') opener.focus({preventScroll:true});
  });
  window.addEventListener('message', event => {
    if(event.origin!==location.origin||event.source!==replayDocument.contentWindow)return;
    if(event.data==='simengpi:exit-replay')close();
    if(event.data==='simengpi:zoom-replay')viewer.classList.add('replay-zoom');
    if(event.data==='simengpi:unzoom-replay')viewer.classList.remove('replay-zoom');
  });
}

if (replayFrames) {
  if (['http:', 'https:'].includes(location.protocol) && location.pathname === '/api/replay.html') {
    const embedded = window.parent !== window && new URLSearchParams(location.search).get('embedded') === '1';
    element('replay-return-direct').hidden = embedded;
    if (embedded) document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        event.preventDefault();
        window.parent.postMessage('simengpi:exit-replay', location.origin);
      }
    });
  }
  element('live-controls').hidden = true;
  element('vehicle-help').hidden = true;
  element('demand-panel').hidden = true;
  element('experiment-panel').hidden = true;
  element('import-panel').hidden = true;
  element('observation-panel').hidden = true;
  element('replay-controls').hidden = false;
  const timeline = element('timeline');
  const play = element('replay-play');
  let timer, reading;
  const show = async () => {
    const step=Number(timeline.value);
    if(reading){reading.abort();reading=undefined;}
    if(localRecording && (!replayFrames[step-replayOffset] || (step===replayOffset&&step>0))){
      const request=reading=new AbortController();
      try{
        const query=new URLSearchParams({id:localRecording.id,step});
        const batch=await readResponse(await fetch('/api/replays/window?'+query,{signal:request.signal}));
        if(request.signal.aborted || Number(timeline.value)!==step)return;
        replayOffset=batch.frames[0].state.step;
        for(const f of batch.frames)f.geometry=batch.geometry;
        replayFrames.splice(0,replayFrames.length,...batch.frames);
        feedback('');
      }catch(error){
        if(request.signal.aborted)return;
        feedback('本地回放读取失败 · '+error.message);
        if(timer)play.onclick();
        return;
      }finally{if(reading===request)reading=undefined;}
    }
    const index = step-replayOffset;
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
  timeline.max = localRecording?.last_step ?? (replayFrames.length-1);
  if(localRecording)element('replay-controls').title=localRecording.name;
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
      if(reading)return;
      if (timeline.value === timeline.max) { play.onclick(); return; }
      timeline.stepUp();
      show();
    }, 250);
  };
  show();
} else {
  setupLiveReplay();
  setupExperimentAgent();
  setupRoadnetImport();
  try {
    for (const [name,plans] of JSON.parse(localStorage.getItem('simengpi.phaseDrafts') ?? '[]'))
      presetDrafts.set(name,new Map(plans));
  } catch {}
  mapSource.value = '';
  updateMapControls();
  mapSource.onchange = () => {
    const studio = element('district-studio');
    if (studio.open) studio.dispatchEvent(new Event('dock'));
    updateMapControls();
    showScenarioPreview(false);
    setDrawer('map', mapSource.value === 'custom');
    renderControls();
  };
  scenarioPicker.addEventListener('change', () => {
    renderControls();
    if (!frame?.state || frame.state.step === 0 || !element('scenario-preview').hidden) showScenarioPreview(true);
  });
  setupObservationExport();
  fetch('/api/scenarios', {signal: AbortSignal.timeout(10000)}).then(readResponse).then(({legacy}) => {
    if (!legacy?.length) return;
    for (const item of legacy) scenarioPicker.add(new Option(item.title, 'legacy-' + item.id));
    if (frame?.scenario?.startsWith('legacy-')) rememberScenario(frame.scenario);
  }).catch(() => {});
  renderControls();
  poll();
}
