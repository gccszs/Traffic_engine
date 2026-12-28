"""Serve the local traffic sandbox and own one real simulation engine process."""

import argparse
from base64 import b64decode
from binascii import Error as Base64Error
from collections import deque
from copy import deepcopy
import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
import sqlite3
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import threading
from time import monotonic
from urllib.parse import parse_qs, urlsplit
import webbrowser
import xml.etree.ElementTree as ET

from ai_lab import AiLab
from coach_observation import CoachObservation
from berlin_junction import LEFT_WEIGHT, REVIEW_ITEMS, compile_berlin, describe as describe_berlin
from engine_client import EngineClient, EngineError
from decision_provider import JevProvider
from boundary_routes import boundary_options, fetch_boundary_extract, select_routes
from demand_profile import parse_profile
from legacy_roadnet import MAX_MAP_BYTES, inspect_legacy_roadnet
from map_jobs import MapJobs
from osm_roadnet import fetch_ways, search_places, segments, selection as osm_selection
from osm_neighborhood import (DEFAULT_ALLOW_UNMARKED_LEFT, HIGHWAYS, MAX_UPLOAD_BYTES, apply_change,
                              extract_extent, extract_overview, neighborhood, read_extract)
from neighborhood_compile import prepare_gates, configure_signals, repair_cached_lanes
from model_formula import compile_formula, green_seconds
from signal_programs import parse_programs, MAX_BYTES as MAX_PROGRAM_BYTES
from uuid import uuid4
from regional_control import STRATEGIES, BoundedProvider, imported_green, local_phase
from replay import VEHICLE_ASSET_NAMES, render_replay
from replay_library import ReplayLibrary
from roadnet import compile_roadnet, load, repair_junction_gates
from run_archive import RunArchive, TRACE_FIELDS
from traffic_metrics import TrafficMetrics
from screenshot_roadnet import MAX_SCREENSHOT_BYTES, review_screenshot, screenshot_preview


ROOT = Path(__file__).resolve().parents[1]
LEGACY_PRESETS = ROOT / 'tools/legacy_presets'
SHAHE_BOUNDS = (104.092, 30.6732, 104.104, 30.6819)
SHAHE_EXTRACT = ROOT / 'tests/roadnet/shahe.osm.json'
SHAHE_SOURCE = 'OpenStreetMap（环电子科技大学沙河校区 · 离线样例）'
NETWORK_FORMAT = 'simengpi-neighborhood-v1'
DUBOCE_BOUNDS = (-122.4238, 37.7675, -122.421, 37.7704)
DUBOCE_EXTRACT = ROOT / 'tests/roadnet/duboce.osm.json'
DUBOCE_SOURCE = 'OpenStreetMap（离线样例）'
SCENARIOS = {
    "straight": ROOT / "tests/scenarios/basic",
    "junction": ROOT / "tests/signals/scenario",
}
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/sandbox.css": ("sandbox.css", "text/css; charset=utf-8"),
    "/sandbox.js": ("sandbox.js", "text/javascript; charset=utf-8"),
    "/signal_timing.js": ("signal_timing.js", "text/javascript; charset=utf-8"),
    "/scene3d.js": ("scene3d.js", "text/javascript; charset=utf-8"),
    "/road_paint.js": ("road_paint.js", "text/javascript; charset=utf-8"),
    "/spatial.js": ("spatial.js", "text/javascript; charset=utf-8"),
    "/neighborhood.js": ("neighborhood.js", "text/javascript; charset=utf-8"),
    **{f"/assets/{name}.webp": (f"assets/{name}.webp", "image/webp")
       for name in VEHICLE_ASSET_NAMES},
}
# Pin the client to the same checkout as the running Python handlers.
# A git update during a run must not change the request schema on refresh.
CLIENT_FILES = {path: (ROOT / 'tools/sandbox' / filename).read_bytes()
                for path, (filename, _) in STATIC.items() if not path.startswith('/assets/')}
OBSERVATION_FIELDS = {
    'metrics': ('active_vehicles', 'generated', 'exited', 'mean_speed', 'stationary',
                'approach_queue', 'exit_rate_per_minute', 'stopped_vehicle_steps', 'conservation_gap', 'mean_speed_mps'),
    'vehicles': ('id', 'link_id', 'lane_id', 'cell_id', 'speed', 'x', 'y', 'in_cross', 'remaining_cells',
                 'cross_id', 'cross_lane_id', 'cross_cell_id', 'speed_mps', 'display_vehicle_type'),
    'signals': ('cross_id', 'current_phase', 'target_phase'),
}
MAX_REPLAY_FRAMES = 180
MAX_REPLAY_VEHICLE_SAMPLES = 60_000
COACH_TRIAL_STEPS = 240


def invalid_constant(value):
    raise ValueError(f'{value} is not a JSON number')


def legacy_scenarios():
    manifest = LEGACY_PRESETS / 'manifest.json'
    return json.loads(manifest.read_text(encoding='utf-8'))['maps'] if manifest.is_file() else []


def load_geometry(scenario):
    road = ET.parse(scenario / "road.xml").getroot()
    baselines = {
        int(path.findtext("Path_ID")): [tuple(map(float, point.split()))
                                     for point in path.findtext("Points").strip().rstrip(',').split(",")]
        for path in road.findall("Baseline")
    }
    nodes = {(kind, int(node.findtext("Object_ID"))):
             (float(node.findtext("x")), float(node.findtext("y")))
             for kind, tag in (("M", "MarginalPoint"), ("C", "Cross"))
             for node in road.findall(tag)}

    def endpoint(link, name):
        end = link.find(name)
        return end.findtext("Object_Type"), int(end.findtext("Object_ID"))

    def distance2(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b))

    links = []
    for link in road.findall("Link"):
        start, end = endpoint(link, "Link_Start"), endpoint(link, "Link_End")
        points = baselines[int(link.findtext("Path_ID"))]
        # A legacy baseline can be shared by traffic in opposite directions.
        start_xy, end_xy = nodes[start], nodes[end]
        forward = distance2(points[0], start_xy) + distance2(points[-1], end_xy)
        backward = distance2(points[-1], start_xy) + distance2(points[0], end_xy)
        links.append({"id": int(link.findtext("Object_ID")),
                      "label": link.findtext("Object_Label"),
                      "lanes": int(link.findtext("Lane_Number")),
                      "points": points[::-1] if backward < forward and link.findtext('Explicit_Layout') != '1' else points,
                      "start_junction": start[1] if start[0] == "C" else None,
                      "end_junction": end[1] if end[0] == "C" else None})
    return {
        # Neighborhood exports use a uniform metric width. Legacy layouts use drawing units.
        "lane_width": float(road.findtext("Link/Lane_Width", "10")),
        "links": links,
        "junctions": [{"id": int(cross.findtext("Object_ID")),
                       "x": float(cross.findtext("x")),
                       "y": float(cross.findtext("y")),
                       "radius": float(cross.findtext("Cross_Radius"))}
                      for cross in road.findall("Cross")],
    }


def resolve_preset(name, output):
    if isinstance(name, str) and name in SCENARIOS:
        return SCENARIOS[name]
    if name in ('corridor', 'ramp', 'mixed'):
        return compile_roadnet(load(ROOT / f'tests/roadnet/{name}.json'), output)
    if isinstance(name, str) and name.startswith('legacy-'):
        preset_id = name.removeprefix('legacy-')
        if any(row['id'] == preset_id for row in legacy_scenarios()):
            return LEGACY_PRESETS / preset_id
    raise ValueError('未知的预设场景')


def preset_signals(signals):
    """Use native lane/turn validation even before stepping. No live colors or actions in drafts."""
    drafts = []
    for controller in signals:
        if 'configurable_phases' not in controller:
            continue
        draft = {key: controller[key] for key in
                 ('cross_id', 'configurable_phases', 'min_green', 'yellow', 'all_red')}
        phases = []
        for phase in controller['phases']:
            arms = dict.fromkeys(a['link_id'] for a in phase['approaches'])
            phases.append({'id': phase['id'], 'direction': phase['direction'],
                           'approaches': [{'link_id': i} for i in arms], 'color': '?'})
        drafts.append(dict(draft, phases=phases, actions=[], target_phase=-1, stage='draft'))
    return drafts


def validate_phase_plan(plan, supported, minimum, *, imported=False):
    if (len(supported) < (1 if imported else 2) or not isinstance(plan, list) or len(plan) != len(supported)
            or any(not isinstance(row, list) or len(row) != 2
                   or type(row[0]) is not int or type(row[1]) is not int
                   or not minimum <= row[1] <= 300 for row in plan)
            or {row[0] for row in plan} != supported):
        raise ValueError(f'请为每个可配置相位填写 {minimum}–300 步，并确保各相位只出现一次。')
    return dict(plan)


def cycle_timing(controller):
    phases = sorted(controller['phases'], key=lambda p: p['id'])
    return dict(green=[p['green'] for p in phases], yellow=controller['yellow'], all_red=controller['all_red'])


def cycle_boundary(controller, step):
    # Step zero is editable even when the importer has coordinated the offset.
    return step + (controller['cycle_start'] - step) % controller['cycle_seconds'] if step else 0


class Sandbox:
    def __init__(self, exe, *, data_dir=ROOT / 'build', provider=None, ai_lab=None, replay_dir=None):
        self.exe = exe
        self.provider = BoundedProvider(provider) if provider else None
        self.data_dir = Path(data_dir)
        self.map_jobs = MapJobs(self.data_dir / 'map-jobs')
        self.osm_previews = {}
        self.neighborhood_uploads = {}
        self.neighborhood_previews = {}
        self.ai_lab = ai_lab if ai_lab is not None else AiLab.from_env()
        self.changed = threading.Condition()
        self.engine = None
        self.map_stage = None
        self.scenario = None
        self.geometry = None
        self.state = None
        self.signals = []
        self.mode = "stopped"
        self.rate = 2
        self.revision = 0
        self.error = None
        self.experiment = None
        self.berlin_trial = None
        self.coach_trial = None
        self.coach_observer = None
        self.flow_schedule, self.flow_baseline = {}, {}
        self.flow_segmented = False
        self.events = deque(maxlen=128)
        self.frames = deque()
        self.replay_vehicle_samples = 0
        self.session_id = uuid4().hex
        self.run_id = None
        self.replay_root = Path(replay_dir) if replay_dir else self.data_dir / 'replays'
        self.library = None
        self.recording_id = None
        self.recording_error = None
        self.archive = None
        self.archive_ready = False
        self.traffic = TrafficMetrics()
        self.metrics = {}
        self.demand = {}
        self.policy = 'fixed'
        self.signal_formula = None
        self.model_params = {}
        self.managed_signals = set()
        self.signal_plans = {}
        self.imported_defaults = {}
        self.imported_plans = {}
        self.imported_once = {}
        self.signal_overrides = {}
        self.startup_phases = {}
        self.startup_plans = {}
        self.closed = False
        self.published_frame = self._view()
        self.worker = threading.Thread(target=self._run, name="sandbox-clock")
        self.worker.start()

    def _record(self, action, **data):
        self.events.append({"id": self.events[-1]['id'] + 1 if self.events else 1,
                            "action": action, "run_id":self.run_id, **data})

    @staticmethod
    def _snapshot(engine):
        state = engine.get_state(limit=1000)
        while len(state["vehicles"]) < state["active_vehicles"]:
            page = engine.get_state(offset=len(state["vehicles"]), limit=1000)
            if not page["vehicles"] or page["step"] != state["step"]:
                raise EngineError("Engine did not return a complete vehicle snapshot")
            state["vehicles"].extend(page["vehicles"])
        # A stable, illustrative mix for sandbox inspection. This only annotates
        # snapshots; the native engine does not apply type-specific dynamics.
        for vehicle in state["vehicles"]:
            native_type = vehicle.get('vehicle_type')
            vehicle["display_vehicle_type"] = ('bus' if native_type == 'coach' else 'car') if native_type else (
                {3: 'bus', 7: 'truck'}.get(vehicle["id"] % 12, 'car'))
        return state, engine.get_signals()["signals"]

    def _refresh(self, *, advance=False):
        self.state, self.signals = self._snapshot(self.engine)
        if self.coach_observer:
            self.coach_observer.update(self.state)
        self.metrics, self.demand = self.traffic.read(self.state, self.signals, advance=advance)

    def _advance(self, count):
        if self.experiment:
            count = min(count, self.experiment['duration_steps'] - self.state['step'])
        if self.coach_trial:
            count = min(count, COACH_TRIAL_STEPS-self.state['step'])
        for _ in range(count):
            step = self.state['step'] + 1
            changes = self.flow_schedule.pop(step, {})
            for link, rate in changes.items():
                self.engine.set_demand(link, rate, step-1)
            if changes:
                self._record('flow_change', step=step, rates=changes)
                if not self.flow_schedule and not self.flow_open:
                    self.flow_baseline.clear()
                    self.flow_segmented = False
            self.engine.step(1)
            self._refresh(advance=True)
            if self.startup_plans:
                actual = {item['cross_id']: item for item in self.signals}
                for cross, plan in self.startup_plans.items():
                    controller = actual.get(cross, {})
                    if set(plan) == set(controller.get('configurable_phases', ())) and min(plan.values()) >= controller['min_green']:
                        self.signal_plans[cross] = plan
                        self.managed_signals.add(cross)
                        self._record('phase_plan', step=self.state['step'], receipt={'cross_id':cross})
                    else:
                        self._record('phase_plan_rejected', step=self.state['step'],
                                     message=f'路口 {cross} 的预案与引擎可控相位不一致，保留原配时。')
                self.startup_plans.clear()
            if not self._experiment_finished():
                self._apply_policy()
            else:
                self.mode = 'paused'
                self._record('experiment_completed', step=self.state['step'])
            self.revision += 1
            self._capture()

    def _experiment_finished(self):
        return ((self.experiment is not None and self.state['step'] >= self.experiment['duration_steps']) or
                (self.coach_trial is not None and self.state['step'] >= COACH_TRIAL_STEPS))

    def _formula_duration(self, controller, phase, green):
        cross = controller['cross_id']
        queue = self.demand.get((cross, phase), {}).get('queue', 0)
        count = len(controller.get('configurable_phases') or controller['phases'])
        return green_seconds(self.signal_formula, phase, green, count, cross, self.state['step'], queue)

    def _replace_programs(self, request):
        if (self.mode != 'paused' or self.policy != 'fixed' or self.state['step'] != 0 or
                type(request['run_id']) is not int or request['run_id'] != self.run_id or
                type(request['expected_step']) is not int or request['expected_step'] != 0 or
                not self.imported_defaults):
            raise EngineError('请在当前导入路网的第 0 步暂停并选择固定配时。')
        source = request['source']
        programs = [] if source is None else parse_programs(source, self.signals)
        try:
            receipt = self.engine.set_programs(programs)
        except EngineError as error:
            if 'Conflicting movements' in str(error):
                raise ValueError(f'同相位只允许同一进口、对向左转或对向直行和右转，不能合流到同一出口。{error}') from error
            if 'Periods overlap' in str(error):
                raise ValueError(f'前一时段尚未完成相位差对齐，请延后下一时段。{error}') from error
            raise
        self._refresh()
        return dict(receipt, crosses=[p['cross_id'] for p in programs])

    def _set_imported_plan(self, controller, request):
        if 'program' in controller:
            raise EngineError('此路口由流向方案管理，请先在第 0 步撤销导入。')
        if self.policy != 'fixed':
            raise EngineError('请先选择固定配时策略。')
        cross, step = controller['cross_id'], self.state['step']
        default = self.imported_defaults[cross]
        target = self.imported_plans.get(cross, default)
        when = cycle_boundary(controller, step)
        once = None
        if request['action'] == 'phase_intervene':
            phase, seconds = request['phase_id'], request['hold_steps']
            if (type(phase) is not int or not 0 <= phase < len(default['green'])
                    or type(seconds) is not int or not 5 <= seconds <= 300):
                raise ValueError('请指定受控进口，单周期绿灯为 5–300 秒。')
            if not step:
                raise EngineError('请先推进仿真，再下发单周期调整。')
            once = dict(phase_id=phase, hold_steps=seconds, effective_step=when)
        else:
            plan = request['plan']
            if plan is None:
                if 'yellow' in request or 'all_red' in request:
                    raise ValueError('恢复载入配时时不能同时修改黄灯或全红。')
                target = default
            else:
                ids = list(range(len(default['green'])))
                times = validate_phase_plan(plan, set(ids), 5, imported=True)
                if list(times) != ids:
                    raise ValueError('导入路口按原有相位顺序轮换。')
                target = dict(green=list(times.values()),
                              yellow=request.get('yellow', target['yellow']),
                              all_red=request.get('all_red', target['all_red']))
                if any(type(t) is not int or not 1 <= t <= 30 for t in (target['yellow'], target['all_red'])):
                    raise ValueError('黄灯和全红须为 1–30 秒的整数。')
        timing = dict(target, green=target['green'].copy())
        if once:
            timing['green'][once['phase_id']] = once['hold_steps']
        # Don't publish the new plan if the native engine rejects an immediate change.
        if when == step and self._apply_cycle(controller, timing):
            self._refresh()
        if once:
            self.imported_once[cross] = once
        else:
            self.imported_once.pop(cross, None)
            if request['plan'] is None:
                self.imported_plans.pop(cross, None)
            else:
                self.imported_plans[cross] = target
        return {'cross_id': cross, 'effective_step': when, 'timing': timing}

    def _apply_cycle(self, controller, timing):
        if timing == cycle_timing(controller):
            return False
        self.engine.set_cycle(controller['cross_id'], timing['green'], self.state['step'],
                              yellow=timing['yellow'], all_red=timing['all_red'])
        return True

    def _update_imported_cycles(self):
        step = self.state['step']
        changed = False
        for controller in self.signals:
            cross = controller['cross_id']
            if 'cycle_seconds' not in controller or 'program' in controller or cycle_boundary(controller, step) != step:
                continue
            # Always derive from the saved split, never from last cycle's adaptive extension.
            base = self.imported_plans.get(cross, self.imported_defaults[cross])
            plan = [self._formula_duration(controller, i, green) if self.policy == 'custom'
                    else imported_green(self.policy, green, self.demand[cross, i])
                    for i, green in enumerate(base['green'])]
            once = self.imported_once.get(cross)
            if once and once['effective_step'] == step:
                plan[once['phase_id']] = once['hold_steps']
            elif once:
                self.imported_once.pop(cross)
            if self._apply_cycle(controller, dict(base, green=plan)):
                changed = True
        if changed:
            self._refresh()

    def _validate_signal_takeover(self):
        for controller in self.signals:
            if 'program' in controller:
                raise ValueError('流向方案需要固定配时，请先在第 0 步撤销导入。')
            if 'cycle_seconds' in controller:
                continue
            allowed = set(controller['configurable_phases'])
            # A T-junction can assign lanes to a phase for a missing arm. Only
            # ignore a group if every approach explicitly has no exit (-1).
            phases = [p for p in controller['phases']
                      if any(a.get('exit_link_id') != -1 for a in p['approaches'])]
            missing = [p['id'] for p in phases if p['id'] not in allowed]
            # A continuing automatic policy must be able to reach every movement group.
            if missing or len(phases) == 1:
                ids = ', '.join(str(phase) for phase in (missing or [phases[0]['id']]))
                raise ValueError(f"路口 {controller['cross_id']} 无法安全接管全部放行组，相位 {ids} 不可轮转。")

    def _apply_policy(self):
        self._update_imported_cycles()
        for controller in self.signals:
            if 'cycle_seconds' in controller:
                continue
            step = self.state['step']
            cross = controller['cross_id']
            override = self.signal_overrides.get(cross)
            if override:
                if controller['target_phase'] == override['phase_id']:
                    if controller['stage'] != 'green':
                        continue
                    opened = controller['earliest_switch_time'] - controller['min_green']
                    if step < max(override['requested_step'], opened) + override['hold_steps']:
                        continue
                del self.signal_overrides[cross]
                self._record('phase_resume', step=step, receipt={'cross_id': cross})
            reason = self.policy
            plan = self.signal_plans.get(cross) if self.policy == 'fixed' else None
            if self.policy == 'custom':
                ids = controller.get('configurable_phases', [])
                if len(ids) < 2 or not controller['actions']:
                    continue
                current = controller['current_phase']
                target = ids[(ids.index(current)+1) % len(ids)] if current in ids else ids[0]
                if target not in controller['actions']:
                    continue
                duration = self._formula_duration(controller, current, max(10, controller['min_green']))
                if current in ids and step < controller['earliest_switch_time'] - controller['min_green'] + duration:
                    continue
            elif plan:
                reason = 'junction_fixed'
                current = controller['current_phase']
                order = list(plan)
                target = order[(order.index(current) + 1) % len(order)] if current in plan else order[0]
                if target not in controller['actions'] or target == current:
                    continue
                if current in plan and step < controller['earliest_switch_time'] - controller['min_green'] + plan[current]:
                    continue
            elif self.policy == 'jev':
                target, reason = self.provider.choose(self.state, controller, self.demand)
            else:
                target = local_phase(self.policy, controller, self.demand, step,
                                     managed_fixed=controller['cross_id'] in self.managed_signals)
            if target is None:
                continue
            try:
                receipt = self.engine.request_phase(controller['cross_id'], target, self.state['step'])
            except EngineError as error:
                if self.engine.closed or self.engine.fault or self.engine.proc.poll() is not None:
                    raise
                self._record('policy_hold', step=self.state['step'], message=str(error))
                continue
            self._record('policy_phase', step=step, receipt=receipt, policy_reason=reason)
            if self.policy != 'fixed':
                self.managed_signals.add(controller['cross_id'])
            self._refresh()

    def _library(self):
        with self.changed:
            if self.library is None:
                self.library = ReplayLibrary(self.replay_root)
            return self.library

    def _save_local(self, frame):
        if not self.state or self.recording_error or not self.state['step']:
            return
        try:
            lib = self._library()
            if self.recording_id is None:
                # Skip empty previews. Persist the configured initial frame before step one.
                if not self.frames or self.frames[-1]['state']['step']!=0:
                    raise ValueError('初始帧不可用')
                self.recording_id = uuid4().hex
                lib.capture(self.recording_id,self.frames[-1])
            lib.capture(self.recording_id,frame)
        except (OSError,sqlite3.Error,ValueError):
            self.recording_error = '本地录制中断，请检查目录权限与剩余空间，仍可导出最近片段。'
        frame['recording_id'] = self.recording_id
        frame['recording_error'] = self.recording_error

    def _capture(self):
        frame = self._view()
        self._save_local(frame)
        if self.state:
            if self.frames and self.frames[-1]['state']['step'] == frame['state']['step']:
                self.replay_vehicle_samples -= len(self.frames.pop()['state']['vehicles'])
            self.frames.append(frame)
            self.replay_vehicle_samples += len(self.state['vehicles'])
            window = COACH_TRIAL_STEPS + 1 if self.coach_trial else MAX_REPLAY_FRAMES
            while len(self.frames) > 1 and (len(self.frames) > window or
                                           self.replay_vehicle_samples > MAX_REPLAY_VEHICLE_SAMPLES):
                self.replay_vehicle_samples -= len(self.frames.popleft()['state']['vehicles'])
            if self.archive_ready:
                try:
                    self.archive.put(self.run_id,self.state,self.metrics)
                except (OSError,sqlite3.Error,ValueError):
                    self.archive_ready = False
                    frame['trace_available'] = False
        # The clock replaces payloads at each boundary, never edits a published
        # frame. Live readers can use the last completed frame without waiting on
        # native stepping, snapshot IPC, metrics, or archive I/O.
        self.published_frame = frame

    def replay(self):
        with self.changed:
            frames = list(self.frames)
        if not frames:
            raise FileNotFoundError('There are no recorded simulation frames')
        return render_replay(frames)

    def trace(self, query):
        if set(query)-{'kind','run','id','to_step'} or any(len(v)!=1 for v in query.values()):
            raise ValueError('Invalid trace query')
        kind = query.get('kind',['network'])[0]
        if kind not in TRACE_FIELDS or ('id' in query) != (kind != 'network'):
            raise ValueError('Choose a vehicle, road or network trace')
        if 'run' not in query or 'to_step' not in query:
            raise ValueError('The trace must specify its run and ending step')
        run, end = int(query['run'][0]), int(query['to_step'][0])
        object_id = int(query['id'][0]) if 'id' in query else None
        if min(run,end,object_id if object_id is not None else 0)<0:
            raise ValueError('Trace indices must be nonnegative')
        with self.changed:
            if run != self.run_id:
                raise FileNotFoundError('This run is no longer available')
            if not self.archive_ready:
                raise OSError('The full-run archive is not available')
            if kind == 'road' and not any(link['id']==object_id for link in self.geometry['links']):
                raise FileNotFoundError('Unknown road')
            archive = self.archive
        return kind, object_id, archive.rows(run,end,kind,object_id)

    def road_means(self, query):
        """Aggregate a bounded snapshot outside the simulation lock."""
        if set(query) != {'run','links','end'} or any(len(v)!=1 for v in query.values()):
            raise ValueError('Expected run, links and end')
        run, end = int(query['run'][0]), int(query['end'][0])
        links = {int(i) for i in query['links'][0].split(',')}
        with self.changed:
            if run != self.run_id or not 2 <= len(links) <= 4 or not self.state:
                raise ValueError('请选择本轮的 2–4 条路。')
            if not links.issubset({road['id'] for road in self.geometry['links']}):
                raise ValueError('道路不存在。')
            frames = [f['state'] for f in self.frames if end-179 <= f['state']['step'] <= end]
        rows = []
        for state in frames:
            sums, counts = {}, {}
            field = 'speed_mps' if state.get('units') else 'speed'
            for vehicle in state['vehicles']:
                link = vehicle['link_id']
                if not vehicle['in_cross'] and link in links:
                    sums[link] = sums.get(link,0) + vehicle[field]
                    counts[link] = counts.get(link,0) + 1
            rows.append({'step':state['step'], 'means':{k:sums[k]/counts[k] for k in counts}})
        return {'run':run, 'rows':rows}

    def observations(self, query):
        names = {'kind', 'fields', 'from_step', 'to_step', 'id'}
        if query.keys() - names or any(len(values) != 1 for values in query.values()):
            raise ValueError('Use each observation query parameter at most once')
        options = {name: values[0] for name, values in query.items()}
        kind = options.get('kind', 'metrics')
        if kind not in OBSERVATION_FIELDS:
            raise ValueError('kind must be metrics, vehicles or signals')
        columns = options['fields'].split(',') if 'fields' in options else list(OBSERVATION_FIELDS[kind])
        if len(set(columns)) != len(columns) or set(columns) - set(OBSERVATION_FIELDS[kind]):
            raise ValueError('Unknown or duplicate observation field')
        first = int(options.get('from_step', '0'))
        last = int(options['to_step']) if 'to_step' in options else None
        object_id = int(options['id']) if 'id' in options else None
        if first < 0 or (last is not None and last < first):
            raise ValueError('Invalid observation step range')
        if object_id is not None and (kind == 'metrics' or object_id < 0):
            raise ValueError('id is available for vehicle and signal observations')
        with self.changed:
            frames = list(self.frames)
        rows = []
        for frame in frames:
            state = frame['state']
            step = state['step']
            if step < first or (last is not None and step > last):
                continue
            if kind == 'metrics':
                objects = [{**frame['metrics'], 'active_vehicles': state['active_vehicles']}]
            else:
                objects = state['vehicles'] if kind == 'vehicles' else frame['signals']
            id_field = 'cross_id' if kind == 'signals' else 'id'
            for obj in objects:
                if object_id is None or obj.get(id_field) == object_id:
                    rows.append({'step': step, 'revision': frame['revision'],
                                 **{name: obj.get(name) for name in columns}})
                    if len(rows) > 100_000:
                        raise ValueError('Select a smaller step range or a single vehicle or signal')
        return {'kind': kind, 'scenario': frames[-1]['scenario'] if frames else None,
                'seed': frames[-1]['state'].get('seed') if frames else None,
                'available_steps': [frames[0]['state']['step'], frames[-1]['state']['step']] if frames else None,
                'fields': ['step', 'revision', *columns], 'rows': rows}

    def event_delta(self, after):
        with self.changed:
            earliest = self.events[0]['id'] if self.events else 1
            return {'reset': after < earliest - 1, 'events': [event for event in self.events if event['id'] > after]}

    def configure_ai(self, request):
        lab = AiLab.from_config(request)
        with self.changed:
            self.ai_lab = lab
        return lab.status()

    def preview_osm(self, request):
        if not isinstance(request, dict) or set(request) != {'selection'}:
            raise ValueError('需要地图范围或 OpenStreetMap 链接。')
        bounds = osm_selection(request['selection'])
        candidates = segments(bounds, fetch_ways(bounds))
        preview_id = uuid4().hex
        with self.changed:
            self.osm_previews[preview_id] = bounds, candidates
            if len(self.osm_previews) > 8:
                del self.osm_previews[next(iter(self.osm_previews))]
        return {'preview_id': preview_id, 'bounds': bounds, 'segments': candidates}

    def compile_osm(self, request):
        if (not isinstance(request, dict) or set(request) != {'preview_id', 'segment_id', 'reverse'}
                or not isinstance(request['preview_id'], str) or not isinstance(request['segment_id'], str)
                or type(request['reverse']) is not bool):
            raise ValueError('请选择预览中的道路与方向。')
        with self.changed:
            preview = self.osm_previews.get(request['preview_id'])
        if not preview:
            raise ValueError('地图预览已过期，请重新截取。')
        bounds, candidates = preview
        chosen = next((row for row in candidates if row['id'] == request['segment_id']), None)
        if not chosen:
            raise ValueError('所选路段不在这个范围内。')

        def prove_native(scenario):
            with EngineClient(self.exe, scenario, seed=723) as engine:
                state = engine.step(3)
                if state['step'] != 3 or not state['vehicles']:
                    raise EngineError('实际引擎无法运行该截取路段，请选择另一条道路。')

        return self.map_jobs.submit_osm(bounds, chosen, request['reverse'], prove_native)

    def upload_neighborhood(self, request):
        if (not isinstance(request, dict) or set(request) not in ({'filename', 'data_base64'},
                                                               {'filename', 'data_base64', 'change_base64'})
                or not isinstance(request['filename'], str) or not 1 <= len(request['filename']) <= 255
                or not isinstance(request['data_base64'], str) or not isinstance(request.get('change_base64', ''), str)):
            raise ValueError('需要文件名和 OSM 文件内容。')
        try:
            data = b64decode(request['data_base64'], validate=True)
        except Base64Error as error:
            raise ValueError('文件上传编码无效。') from error
        elements = read_extract(data, request['filename'])
        source = 'OpenStreetMap'
        if 'change_base64' in request:
            try:
                change = b64decode(request['change_base64'], validate=True)
            except Base64Error as error:
                raise ValueError('OSC 上传编码无效。') from error
            elements = apply_change(elements, change)
            source = 'OpenStreetMap（底图 + OSC）'
        extent, initial = extract_extent(elements)
        upload_id = uuid4().hex
        with self.changed:
            self.neighborhood_uploads[upload_id] = elements, source
            if len(self.neighborhood_uploads) > 2:
                del self.neighborhood_uploads[next(iter(self.neighborhood_uploads))]
        return {'upload_id': upload_id, 'extent': extent, 'selection': initial, 'overview': extract_overview(elements)}

    def screenshot_neighborhood(self, request):
        if (not isinstance(request, dict) or 'data_base64' not in request
                or set(request) - {'data_base64', 'crop', 'auto_connect', 'center_only', 'allow_left'}
                or ('allow_left' in request and type(request['allow_left']) is not bool)
                or type(request.get('center_only', True)) is not bool
                or not isinstance(request['data_base64'], str)
                or type(request.get('auto_connect', False)) is not bool
                or ('crop' in request and not isinstance(request['crop'], list))):
            raise ValueError('需要截图文件。')
        try:
            data = b64decode(request['data_base64'], validate=True)
        except Base64Error as error:
            raise ValueError('截图上传编码无效。') from error
        preview = screenshot_preview(data, crop=request.get('crop'), auto_connect=request.get('auto_connect'),
                                     center_only=request.get('center_only', True))
        initial = deepcopy(preview) if preview.get('automatic') else review_screenshot(preview, [], [])
        if initial.get('automatic'):
            initial['allow_unmarked_left'] = request.get('allow_left', DEFAULT_ALLOW_UNMARKED_LEFT)
            if not initial['allow_unmarked_left']:
                for movement in initial['movements']:
                    if movement['turn'] == 'left' and movement['enabled']:
                        movement.update(enabled=False, reason='本次选区已关闭缺标左转。')
        return self.save_neighborhood_preview(None, preview, preview['source'], initial)

    def review_neighborhood_screenshot(self, request):
        if (not isinstance(request, dict) or set(request) != {'preview_id', 'reviews', 'connections'}
                or not isinstance(request['preview_id'], str)):
            raise ValueError('需要截图预览编号、道路审核项和连接。')
        with self.changed:
            entry = self.neighborhood_previews.get(request['preview_id'])
        if entry is None or entry[0] is not None:
            raise ValueError('截图预览已过期，请重新上传。')
        bounds, base, source, _ = entry
        if base.get('automatic'):
            raise ValueError('请关闭自动连接并重新预览，再审核截图端点。')
        preview = review_screenshot(base, request['reviews'], request['connections'])
        return self.save_neighborhood_preview(bounds, base, source, preview)

    def preview_neighborhood(self, request, *, local_elements=None):
        if (not isinstance(request, dict) or set(request) - {'selection', 'upload_id', 'allow_left', 'preview_id', 'preset', 'center_only', 'complete_edges', 'road_types'}
                or type(request.get('complete_edges', False)) is not bool
                or (request.get('complete_edges') and request.get('center_only'))
                or type(request.get('center_only', True)) is not bool
                or ('allow_left' in request and type(request['allow_left']) is not bool)
                or ('preset' in request and request['preset'] not in ('duboce', 'shahe'))
                or {'preset', 'upload_id'} <= request.keys()):
            raise ValueError('需要有效的地图选区和试跑规则。')
        road_types = request.get('road_types')
        if 'road_types' in request and (
                not isinstance(road_types, list) or not 1 <= len(road_types) <= len(HIGHWAYS)
                or any(not isinstance(t, str) or t not in HIGHWAYS for t in road_types)
                or len(set(road_types)) != len(road_types)):
            raise ValueError('请选择至少一种有效的道路等级，不可重复。')
        allow_left = request.get('allow_left', DEFAULT_ALLOW_UNMARKED_LEFT)
        complete_edges = request.get('complete_edges', False)
        center_only = request.get('center_only', not complete_edges)
        if 'preview_id' in request:
            if set(request) - {'preview_id', 'allow_left', 'road_types'} or not isinstance(request['preview_id'], str):
                raise ValueError('需要有效的预览编号。')
            with self.changed:
                previous = self.neighborhood_previews.get(request['preview_id'])
            if previous is None:
                raise ValueError('预览已过期，请重新选区。')
            bounds, elements, source, previous_preview = previous
            if bounds is None:
                raise ValueError('截图没有 OSM 道路等级和原始转向数据。')
            center_only = previous_preview['center_only']
            complete_edges = previous_preview['complete_edges']
            allow_left = request.get('allow_left', previous_preview['allow_unmarked_left'])
            if road_types is None:
                road_types = previous_preview['road_types']
        else:
            bounds = osm_selection(request.get('selection'))
            source = 'OpenStreetMap'
            if local_elements is not None:
                elements = local_elements
                source = 'OpenStreetMap（本地路网）'
            elif request.get('preset') == 'shahe':
                w, s, e, n = SHAHE_BOUNDS
                if not (w <= bounds[0] < bounds[2] <= e and s <= bounds[1] < bounds[3] <= n):
                    raise ValueError('选区超出沙河校区离线样例范围，请切换在线地图。')
                elements = read_extract(SHAHE_EXTRACT.read_bytes(), SHAHE_EXTRACT.name)
                source = SHAHE_SOURCE
            elif 'upload_id' in request:
                if not isinstance(request['upload_id'], str):
                    raise ValueError('文件上传编号无效。')
                with self.changed:
                    upload = self.neighborhood_uploads.get(request['upload_id'])
                if upload is None:
                    raise ValueError('上传已过期，请重新选择文件。')
                elements, source = upload
            else:
                west, south, east, north = DUBOCE_BOUNDS
                inside_sample = (west <= bounds[0] < bounds[2] <= east
                                 and south <= bounds[1] < bounds[3] <= north)
                try:
                    if request.get('preset') == 'duboce' and inside_sample and DUBOCE_EXTRACT.is_file():
                        elements = read_extract(DUBOCE_EXTRACT.read_bytes(), DUBOCE_EXTRACT.name)
                        source = DUBOCE_SOURCE
                    else:
                        elements = fetch_ways(bounds, topology=True)
                except OSError:
                    try:
                        elements = fetch_boundary_extract(bounds)
                        source = 'OpenStreetMap（在线边界数据）'
                    except (OSError,ValueError):
                        if not inside_sample or not DUBOCE_EXTRACT.is_file():
                            raise
                        elements = read_extract(DUBOCE_EXTRACT.read_bytes(), DUBOCE_EXTRACT.name)
                        source = DUBOCE_SOURCE
        preview = neighborhood(elements, bounds, source=source, allow_left=allow_left,
                               center_only=center_only, complete_edges=complete_edges, road_types=road_types)
        preview['allow_unmarked_left'] = allow_left
        result = self.save_neighborhood_preview(bounds, elements, source, preview)
        if source in (DUBOCE_SOURCE, SHAHE_SOURCE) and 'preview_id' not in request:
            result['overview'] = extract_overview(elements)
        return result

    def save_neighborhood_preview(self, bounds, elements, source, preview):
        prepare_gates(preview)
        preview_id = uuid4().hex
        with self.changed:
            self.neighborhood_previews[preview_id] = bounds, elements, source, preview
            if len(self.neighborhood_previews) > 4:
                del self.neighborhood_previews[next(iter(self.neighborhood_previews))]
        return dict(preview, preview_id=preview_id, boundaries=boundary_options(preview))

    def restore_neighborhood(self, document):
        # Rebuild from source data. Never trust compiled paths, job IDs or cached previews in a file.
        options = document.get('options')
        elements = document.get('elements')
        if (not isinstance(options, dict) or set(options) != {
                'selection', 'allow_left', 'road_types', 'complete_edges', 'center_only'}
                or not isinstance(elements, list) or not elements
                or not all(isinstance(item, dict) for item in elements)):
            raise ValueError('本地路网缺少有效的选区、规则或道路数据。')
        try:
            preview = self.preview_neighborhood(options, local_elements=elements)
            settings = {key: document[key] for key in ('seed', 'assignments', 'signals') if key in document}
            job = self.compile_neighborhood(dict(settings, preview_id=preview['preview_id']))
        except (TypeError, AttributeError, KeyError, IndexError, OverflowError) as error:
            raise ValueError('本地路网数据损坏，请重新导出。') from error
        return {'status': job['status'], 'job': job, 'issues': job['issues'], 'seed': settings.get('seed', 723)}

    def compile_neighborhood(self, request, *, download=False):
        if (not isinstance(request, dict) or set(request) - {'preview_id','assignments','seed','signals'}
                or not isinstance(request.get('preview_id'), str)):
            raise ValueError('需要有效的预览编号。')
        with self.changed:
            entry = self.neighborhood_previews.get(request['preview_id'])
        if entry is None:
            raise ValueError('预览已过期，请重新选区。')

        seed = request.get('seed', 723)
        if type(seed) is not int or not 0 <= seed <= 0xffffffff:
            raise ValueError('请填写有效的随机种子。')

        def prove_native(scenario):
            with EngineClient(self.exe, scenario, seed=seed) as engine:
                state = engine.step(60)
                if state['step'] != 60 or not state['generated_vehicles']:
                    raise EngineError('原生引擎未能在街区场景中生成车辆。')

        preview = dict(entry[3], probe_seed=seed, junctions=deepcopy(entry[3]['junctions']))
        configure_signals(preview, request.get('signals', []))
        if 'assignments' in request:
            if not isinstance(request['assignments'], list):
                raise ValueError('出入口配置格式无效。')
            preview = dict(preview, boundary_assignments=request['assignments'])
        if download:
            bounds, elements = entry[:2]
            if bounds is None:
                raise ValueError('仅支持下载框选的路网。')
            select_routes(preview)
            options = {'selection': ','.join(map(str, bounds)), 'road_types': preview['road_types'],
                       'allow_left': preview['allow_unmarked_left'], 'center_only': preview['center_only'],
                       'complete_edges': preview['complete_edges']}
            result = dict(format=NETWORK_FORMAT, options=options, elements=elements, seed=seed,
                          attribution='© OpenStreetMap contributors · ODbL · https://www.openstreetmap.org/copyright',
                          signals=request.get('signals', []))
            if 'assignments' in request:
                result['assignments'] = request['assignments']
            if len(json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()) > MAX_MAP_BYTES:
                raise ValueError('路网文件超过 4 MiB，请缩小框选范围后重试。')
            return result
        return self.map_jobs.submit_neighborhood(preview, prove_native)

    def inspect_roadnet(self, request):
        if not isinstance(request, dict) or set(request) not in ({'text'}, {'data_base64'}):
            raise ValueError('Expected road network file text or base64 bytes')
        field, value = next(iter(request.items()))
        if not isinstance(value, str):
            raise ValueError('Expected road network file content as a string')
        try:
            source = value.encode('utf-8') if field == 'text' else b64decode(value, validate=True)
        except Base64Error:
            raise ValueError('Invalid base64 file data') from None
        if not source or len(source) > MAX_MAP_BYTES:
            raise ValueError('The road network file must contain up to 4 MiB of data')
        start = source.removeprefix(b'\xef\xbb\xbf').lstrip()
        if start.startswith(b'{'):
            candidate = json.loads(start.decode('utf-8'), parse_constant=invalid_constant)
            if isinstance(candidate, dict) and candidate.get('format') == NETWORK_FORMAT:
                return self.restore_neighborhood(candidate)
            job = self.map_jobs.submit({'candidate': candidate})
            return {'status': job['status'], 'job': job, 'issues': job['issues']}
        if start.startswith((b'<', b'\xff\xfe', b'\xfe\xff')):
            return {'status': 'preview', 'map': inspect_legacy_roadnet(source),
                    'issues': [{'message': 'A matching OD configuration is required to run a legacy XML map.'}]}
        raise ValueError('Expected legacy XML or structured roadnet JSON content')

    def prepare_experiment(self, request):
        if (not isinstance(request, dict) or set(request) != {'draft', 'variant_id', 'seed', 'confirmed'}
                or request['confirmed'] is not True):
            raise ValueError('Confirm a draft, variant_id and seed before preparing it')
        validated = self.ai_lab.validate(request['draft'])
        if validated['status'] != 'ready_for_review':
            raise ValueError('; '.join(validated['errors']))
        draft, seed = validated['draft'], request['seed']
        variant = next((item for item in draft['variants'] if item['id'] == request['variant_id']), None)
        if variant is None or type(seed) is not int or seed not in draft['seeds']:
            raise ValueError('Choose a variant and seed from the draft')
        candidate = dict(draft['roadnet'])
        candidate['demands'] = [
            {**demand, 'vehicles_per_minute': round(demand['vehicles_per_minute'] * variant['demand_scale'])}
            for demand in candidate['demands']
        ]
        job = self.map_jobs.submit({'candidate': candidate})
        if job['status'] != 'compiled':
            raise ValueError(job['issues'][0]['message'])
        scenario = self.map_jobs.artifact(job['job_id'], 'road.xml').parent
        with self.changed:
            if self.closed:
                raise EngineError('Sandbox is shutting down')
            self._load('job-' + job['job_id'], scenario, seed, variant=variant)
            self.experiment = {'title': draft['title'], 'kind': draft['experiment_kind'],
                               'duration_steps': draft['duration_steps'], 'seed': seed,
                               'variant': variant, 'metrics': draft['metrics']}
            self.revision += 1
            self._record('experiment_prepared', step=0, experiment=self.experiment)
            self._capture()
            self.changed.notify_all()
            return self._view()

    def _fail(self, error):
        self.mode = "error"
        self.error = str(error)
        self._record("error", message=self.error)
        if self.engine:
            self.engine.close()
            self.engine = None
        self.revision += 1
        self.published_frame = self._view()

    def _run(self):
        last_step_time = 0.0
        with self.changed:
            while not self.closed:
                self.changed.wait_for(lambda: self.closed or self.mode == "running")
                if self.closed:
                    break
                # Count native work and recording in the requested interval.
                # If a step runs long, still yield briefly for pending commands.
                delay = max(.005, 1 / self.rate - last_step_time)
                if self.changed.wait(timeout=delay) or self.mode != "running":
                    last_step_time = 0.0
                    continue
                start = monotonic()
                try:
                    self._advance(1)
                except (EngineError, OSError) as error:
                    self._fail(error)
                finally:
                    last_step_time = monotonic() - start

    def _view(self):
        return {"revision": self.revision, "session_id": self.session_id, "scenario": self.scenario, "mode": self.mode,
                "map_api_version": 2,
                "run_id":self.run_id, "has_recording":bool(self.frames or self.state),
                "recording_id":self.recording_id, "recording_error":self.recording_error,
                "trace_available":self.archive_ready,
                "trace_last_step":self.state['step'] if self.state else self.frames[-1]['state']['step'] if self.frames else None,
                "flow_profile": {"origins": list(self.flow_baseline), "next": min(self.flow_schedule, default=None),
                                 "segmented": self.flow_segmented},
                "rate": self.rate, "geometry": self.geometry, "state": self.state,
                "policy": self.policy, "model_params": dict(self.model_params), "provider_available": self.provider is not None,
                "experiment": self.experiment, "berlin_trial": self.berlin_trial, "coach_trial": self.coach_trial,
                "startup_signals": [{**item, 'fixed_plan': self.startup_plans.get(cross),
                                     'fixed_order': list(self.startup_plans[cross]) if cross in self.startup_plans else None}
                                    for cross,item in self.startup_phases.items()] if self.state and self.state['step'] == 0 else [],
                "signals": [{**item, 'fixed_plan': self.signal_plans.get(item['cross_id']),
                             'cycle_plan': self.imported_plans.get(item['cross_id']),
                             'cycle_default': self.imported_defaults.get(item['cross_id']),
                             'cycle_once': self.imported_once.get(item['cross_id']),
                             'fixed_order': list(self.signal_plans[item['cross_id']])
                             if item['cross_id'] in self.signal_plans else None,
                             'manual_override': self.signal_overrides.get(item['cross_id']),
                             'managed_fixed': item['cross_id'] in self.managed_signals}
                            for item in self.signals], "error": self.error,
                "events": list(self.events)[-12:], "metrics": self.metrics}

    def view(self, *, after=None, session=None, geometry_run=None):
        frame = self.published_frame
        same_session = session == frame['session_id']
        if same_session and after == frame['revision']:
            return None
        result = dict(frame)
        if same_session and geometry_run is not None and geometry_run == frame['run_id']:
            result.pop('geometry')
        return result

    def command(self, request):
        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            raise ValueError("Expected an action object")
        action = request["action"]
        fields = {"load": {"scenario"}, "run": set(), "pause": set(), "stop": set(),
                  "step": {"count"}, "rate": {"rate"}, "model": {"model"}, "lane_model": {"model","run_id"}, "policy": {"policy"},
                  "load_job": {"job_id"},
                  "formula": {"kind", "source", "run_id", "expected_step"},
                  "run_neighborhood": {"job_id", "session_id", "expected_revision", "seed"},
                  "load_coach_trial": {"stream", "vehicle", "seed"},
                  "run_berlin": {"flow", "reviewed", "allow_unmarked_left"},
                  "berlin_left_policy": {"allow_unmarked_left"},
                  "signal_import": {"source", "run_id", "expected_step"},
                  "flow_import": {"source", "run_id", "expected_step"},
                  "flow_clear": {"run_id", "expected_step"},
                  "demand": {"link_id", "vehicles_per_minute", "expected_step"},
                  "phase": {"cross_id", "phase_id", "expected_step"},
                  "phase_intervene": {"cross_id", "phase_id", "run_id", "hold_steps"},
                  "phase_plan": {"cross_id", "run_id", "plan"},
                  "move_vehicle": {"vehicle_id", "x", "y", "expected_step", "expected_revision"}}
        optional = {"seed", "phase_plans"} if action == 'load' else {"seed"} if action == 'load_job' else set()
        if action == 'phase_plan':
            optional = {'yellow', 'all_red'}
        if action not in fields or set(request) - {"action"} - optional != fields[action]:
            raise ValueError("Invalid action or fields")
        with self.changed:
            if self.closed:
                raise EngineError("Sandbox is shutting down")
            receipt = self._command(action, request)
            self.revision += 1
            self._record(action, step=self.state["step"] if self.state else None,
                         **({"receipt": receipt} if receipt else {}))
            self._capture()
            self.changed.notify_all()
            return self._view()

    def _command(self, action, request):
        if action == 'load_coach_trial':
            stream, vehicle, seed = (request[key] for key in ('stream','vehicle','seed'))
            if stream not in ('ramp','main') or vehicle not in ('car','coach'):
                raise ValueError('请选择客车来源和对照车型。')
            if type(seed) is not int or not 0 <= seed <= 0xffffffff:
                raise ValueError('对照种子必须是 0–4294967295 的整数。')
            scenario = resolve_preset('ramp', self.data_dir/'scenarios'/'coach-trial')
            return self._load('ramp', scenario, seed, coach={'stream':stream,'vehicle':vehicle})
        if self.coach_trial and action in ('formula','model','lane_model','signal_import','flow_import','flow_clear','demand','policy','phase','phase_intervene','phase_plan','move_vehicle'):
            raise ValueError('对照模式锁定车流、配时和车辆位置。普通匝道模式可自行调参。')
        if action == 'run_berlin':
            flow, reviewed, allow = (request[key] for key in ('flow', 'reviewed', 'allow_unmarked_left'))
            if (flow not in ('quick', 'review') or type(allow) is not bool or not isinstance(reviewed, list)
                    or not all(isinstance(item, str) for item in reviewed)
                    or sorted(reviewed) != (sorted(REVIEW_ITEMS) if flow == 'review' else [])):
                raise ValueError('请选择快速试跑，或在审核模式下确认全部三类推断。')
            scenario = self.data_dir / 'scenarios' / 'berlin-trial' / uuid4().hex
            provenance = compile_berlin(scenario, allow)
            self._load('berlin-trial', scenario, 2026)
            self.berlin_trial = {**provenance, 'flow': flow, 'reviewed': reviewed}
            self.mode = 'running'
            return
        if action == 'berlin_left_policy':
            allow = request['allow_unmarked_left']
            if type(allow) is not bool:
                raise ValueError('请选择缺标左转的试跑规则。')
            if self.berlin_trial is None or self.engine is None or self.state is None:
                raise ValueError('请先启动柏林路口试跑。')
            unknown = [a['origin_link'] for a in self.berlin_trial['approaches'] if a['left_source'] == 'not_mapped']
            receipt = {}
            if unknown and allow != self.berlin_trial['allow_unmarked_left']:
                receipt = self.engine.set_trial_left(unknown, LEFT_WEIGHT if allow else 0, self.state['step'])
                self._refresh()
            self.berlin_trial = {**self.berlin_trial, 'allow_unmarked_left': allow}
            return {**receipt, 'affected_approaches': len(unknown), 'allow_unmarked_left': allow}
        if action in ('load', 'load_job', 'run_neighborhood'):
            quick = action == 'run_neighborhood'
            if quick:
                # The preview and native probe run outside this lock. A stale
                # completion must never replace a newer or running scene.
                if (self.mode not in ('paused', 'stopped') or request['session_id'] != self.session_id
                        or type(request['expected_revision']) is not int
                        or request['expected_revision'] != self.revision):
                    raise ValueError('沙盘状态已变化。请先暂停当前仿真，再从选区试跑。')
                if type(request['seed']) is not int or not 0 <= request['seed'] <= 0xffffffff:
                    raise ValueError('请输入 0 到 4294967295 之间的整数种子。')
            if action != 'load':
                job_id = request['job_id']
                if not isinstance(job_id, str):
                    raise ValueError('Invalid map job ID')
                name = 'job-' + job_id
                scenario = self.map_jobs.artifact(job_id, 'road.xml').parent
                if quick:
                    manifest = scenario / 'manifest.json'
                    compiled = json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}
                    source = compiled.get('provenance', {})
                    if (compiled.get('profile') != 'osm-neighborhood-v1'
                            or not ('allow_unmarked_left' in source or source.get('image_size'))
                            or source.get('probe_seed') != request['seed']):
                        raise ValueError('请使用相同种子重新验证街区选区。')
            else:
                name = request['scenario']
                scenario = resolve_preset(name, self.data_dir / 'scenarios' / name) if isinstance(name, str) and name in ('corridor','ramp','mixed') else resolve_preset(name, None)
            self._load(name, scenario, request.get('seed'), startup_plans=request.get('phase_plans'))
            if quick:
                self.mode = 'running'
        elif action == "stop":
            self._stop()
        elif action == "rate":
            rate = request["rate"]
            if type(rate) is not int or rate not in (1, 2, 4, 8):
                raise ValueError("Rate must be 1, 2, 4 or 8")
            self.rate = rate
        elif action == 'policy':
            policy = request['policy']
            if policy == 'jev' and self.provider is None:
                raise ValueError('Jev is not configured')
            if policy not in (*STRATEGIES, 'jev'):
                raise ValueError('Unknown signal policy')
            if policy != 'fixed':
                self._validate_signal_takeover()
            self.policy = policy
            self.imported_once.clear()
            self.signal_formula = None
            self.model_params.pop('signal', None)
            if self.engine:
                self._update_imported_cycles()
        else:
            if not self.engine:
                raise EngineError("Load a scenario first")
            if action == "run":
                if self._experiment_finished():
                    raise EngineError('This experiment has reached its configured duration')
                self.mode = "running"
            elif action == "pause":
                self.mode = "paused"
            elif action == "step":
                count = request["count"]
                if self.mode != "paused":
                    raise EngineError("Pause before stepping")
                if type(count) is not int or not 1 <= count <= 100:
                    raise ValueError("Step count must be an integer from 1 to 100")
                if self._experiment_finished():
                    raise EngineError('This experiment has reached its configured duration')
                try:
                    self._advance(count)
                except (EngineError, OSError) as error:
                    self._fail(error)
                    raise
            elif action == 'formula':
                if (self.mode != 'paused' or type(request['run_id']) is not int or request['run_id'] != self.run_id
                        or type(request['expected_step']) is not int or request['expected_step'] != self.state['step']):
                    raise EngineError('请暂停并在当前场景重新上传。')
                kind = request['kind']
                expr, params = compile_formula(kind, request['source'])
                if kind == 'signal':
                    self._validate_signal_takeover()
                    self.signal_formula, self.policy = expr, 'custom'
                    self.imported_once.clear()
                    self._update_imported_cycles()
                else:
                    self.engine.set_formula(kind, expr, self.state['step'])
                    self._refresh()
                self.model_params[kind] = params
                return {'kind': kind, 'parameters': params}
            elif action == "lane_model":
                if request['run_id'] != self.run_id:
                    raise EngineError('当前场景已更换。')
                receipt = self.engine.set_lane_change(request['model'], self.state['step'])
                self.model_params.pop('lane_change', None)
                self._refresh()
                return receipt
            elif action == "model":
                receipt = self.engine.set_following(request["model"], self.state["step"])
                self.model_params.pop('following', None)
                self._refresh()
                return receipt
            elif action == 'move_vehicle':
                if self.mode != 'paused':
                    raise EngineError('请先暂停仿真，再拖动车辆。')
                if type(request['expected_revision']) is not int or request['expected_revision'] != self.revision:
                    raise EngineError('仿真状态已变化，请重新拖动车辆。')
                receipt = self.engine.move_vehicle(request['vehicle_id'], request['x'], request['y'],
                                                   request['expected_step'])
                self._refresh()
                return receipt
            elif action in ('flow_import', 'flow_clear'):
                if (self.mode != 'paused' or request['run_id'] != self.run_id
                        or request['expected_step'] != self.state['step']):
                    raise EngineError('请暂停并重新预览当前场景。')
                if action == 'flow_import':
                    if self.flow_baseline:
                        raise ValueError('请先撤销上一份流量表。')
                    rows, self.flow_schedule, self.flow_baseline, self.flow_segmented = parse_profile(
                        request['source'], self.state)
                    self.flow_open = any(row['end_step'] is None for row in rows)
                    return {'rows':len(rows), 'origins':list(self.flow_baseline)}
                if self.flow_segmented and self.state['step'] > 0:
                    raise ValueError('分段发车已锁定，请重新载入场景后再配置。')
                self.flow_segmented = False
                for link, rate in self.flow_baseline.items():
                    self.engine.set_demand(link, rate, self.state['step'])
                self.flow_baseline, self.flow_schedule = {}, {}
                self._refresh()
            elif action == 'demand':
                if type(request['link_id']) is not int:
                    raise ValueError('入口编号需为整数。')
                if request['link_id'] in self.flow_baseline:
                    raise ValueError('该入口由流量表控制，请先撤销流量表。')
                if self.mode != 'paused':
                    raise EngineError('Pause before editing demand')
                receipt = self.engine.set_demand(request['link_id'], request['vehicles_per_minute'], request['expected_step'])
                self._refresh()
                return receipt
            elif action == 'signal_import':
                return self._replace_programs(request)
            elif action in ('phase_intervene', 'phase_plan'):
                if type(request['run_id']) is not int or request['run_id'] != self.run_id:
                    raise EngineError('场景已更换，请重新选择路口。')
                if type(request['cross_id']) is not int:
                    raise ValueError('路口编号无效。')
                cross = request['cross_id']
                controller = next((item for item in self.signals if item['cross_id'] == cross), None)
                if controller and 'cycle_seconds' in controller:
                    return self._set_imported_plan(controller, request)
                if 'yellow' in request or 'all_red' in request:
                    raise ValueError('该路口不支持修改黄灯或全红时长。')
                if action == 'phase_plan' and self.state['step'] == 0 and cross in self.startup_phases:
                    plan = request['plan']
                    supported = set(self.startup_phases[cross]['configurable_phases'])
                    if plan is None:
                        self.startup_plans.pop(cross, None)
                    else:
                        if self.policy != 'fixed':
                            raise EngineError('请先选择固定配时策略。')
                        self.startup_plans[cross] = validate_phase_plan(plan, supported, 5)
                    return {'cross_id':cross,'plan':plan}
                if not controller:
                    raise ValueError('这个路口没有信号控制器。')
                supported = set(controller.get('configurable_phases', ()))
                minimum = controller['min_green']
                if action == 'phase_plan':
                    plan = request['plan']
                    if plan is None:
                        self.signal_plans.pop(cross, None)
                    else:
                        if self.policy != 'fixed':
                            raise EngineError('请先选择固定配时策略。')
                        self.signal_plans[cross] = validate_phase_plan(plan, supported, minimum)
                        self.managed_signals.add(cross)
                    return {'cross_id': cross, 'plan': plan}
                target, hold = request['phase_id'], request['hold_steps']
                if type(target) is not int or target not in supported or type(hold) is not int or not minimum <= hold <= 300:
                    raise ValueError(f'请选择受支持的相位，保持时间为 {minimum}–300 步。')
                if target not in controller['actions']:
                    raise EngineError('正处于安全过渡或最短绿灯保护，请稍后再请求。')
                step = self.state['step']
                receipt = self.engine.request_phase(cross, target, step)
                self.signal_overrides[cross] = {'phase_id': target, 'hold_steps': hold, 'requested_step': step}
                self.managed_signals.add(cross)
                self._refresh()
                return receipt
            else:
                if self.mode != "paused":
                    raise EngineError("Pause before requesting a signal phase")
                cross = request["cross_id"]
                receipt = self.engine.request_phase(cross, request["phase_id"], request["expected_step"])
                if self.signal_overrides.pop(cross, None) is not None:
                    self._record('phase_resume', step=self.state['step'], receipt={'cross_id': cross})
                self._refresh()
                return receipt
        return None

    def _load(self, name, scenario, seed, *, variant=None, startup_plans=None, coach=None):
        timeout = 60 if os.name == 'posix' and os.environ.get('SIMENGPI_WINE') else 15
        stage, engine = None, None
        traffic = TrafficMetrics()
        try:
            report_path = scenario / 'manifest.json'
            compiled = json.loads(report_path.read_text(encoding='utf-8')) if report_path.is_file() else {}
            road = ET.parse(scenario / 'road.xml')
            report = repair_junction_gates(road.getroot())
            if report['modified'] or repair_cached_lanes(road.getroot(), compiled):
                self.data_dir.mkdir(parents=True, exist_ok=True)
                stage = TemporaryDirectory(prefix='junction-repair-', dir=self.data_dir)
                prepared = Path(stage.name)
                road.write(prepared / 'road.xml', encoding='utf-8', xml_declaration=True)
                copyfile(scenario / 'od.xml', prepared / 'od.xml')
                scenario = prepared
            geometry = load_geometry(scenario)
            geometry['junction_repair'] = report if report['modified'] else compiled.get('junction_repair', report)
            engine = EngineClient(self.exe, scenario, timeout=timeout, seed=seed)
            engine.get_state(initialize=True)
            draft_phases = {}
            if not name.startswith('job-'):
                drafts = preset_signals(engine.get_signals()['signals'])
                draft_phases = {c['cross_id']: c for c in drafts}
            proposed = {}
            if startup_plans is not None:
                if not isinstance(startup_plans, list) or len(startup_plans) > len(draft_phases):
                    raise ValueError('开跑前配时方案格式无效。')
                for entry in startup_plans:
                    if (not isinstance(entry,list) or len(entry)!=2 or type(entry[0]) is not int
                            or entry[0] not in draft_phases or entry[0] in proposed):
                        raise ValueError('预案中的路口编号无效或重复。')
                    cross, plan = entry
                    proposed[cross] = validate_phase_plan(plan, set(draft_phases[cross]['configurable_phases']), 5)
            if compiled.get('profile') == 'osm-neighborhood-v1':
                geometry['directed_import'] = True
                provenance = compiled['provenance']
                if 'allow_unmarked_left' in provenance or provenance.get('image_size'):
                    geometry['district'] = {
                        'source':provenance['source'], 'attribution':provenance.get('attribution'),
                        'named':sum(1 for j in provenance['junctions'] if j['arms'] >= 3 and j.get('named_crossing')),
                        'entries':len(boundary_options(provenance)['entries']),
                        'allow_left':provenance.get('allow_unmarked_left'),
                        'internal':compiled.get('trial_internal_od', False),
                        'center_only':provenance.get('center_only'),
                        'complete_edges':provenance.get('complete_edges', False),
                        'reference_size':provenance.get('reference_size'),
                        'completed_roads':sum(bool(r.get('completed')) for r in provenance['roads']),
                        'truncated_roads':sum(bool(r.get('truncated')) for r in provenance['roads']),
                        'screenshot':bool(provenance.get('image_size')),
                        'automatic':provenance.get('automatic', False),
                    }
                ids = compiled['edge_ids']
                geometry['boundary_routes'] = {
                    ids[origin]: [ids[key] for key in dest] if isinstance(dest, list) else ids[dest]
                    for origin, dest in compiled['destinations'].items()}
                roads_by_link = {ids[edge['id']]: (i, road, edge)
                                 for i, road in enumerate(provenance['roads']) for edge in road['edges']}
                # Routing permissions include simulation defaults. Never use
                # these as the source of physical turn markings.
                moves = {link['id']: [] for link in geometry['links']}
                for move in provenance['movements']:
                    if move['enabled']:
                        moves[ids[move['source']]].append(dict(target=ids[move['target']], turn=move['turn'],
                            lanes=move['lanes'], rule=move.get('lane_rule')))
                crossings = {}
                for link in geometry['links']:
                    link['segment_id'], road, edge = roads_by_link[link['id']]
                    tags = road.get('tags', {})
                    if tags.get('highway') and not provenance.get('image_size'):
                        link['osm'] = dict(way=road['way_id'], surface=tags.get('surface'),
                                           bridge=tags.get('bridge') not in (None, 'no'),
                                           tunnel=tags.get('tunnel') not in (None, 'no'),
                                           lane_source=edge.get('lane_source'), lane_markings=tags.get('lane_markings'),
                                           turns=edge.get('lane_turns', []))
                        link['movements'] = moves[link['id']]
                    for marking in road.get('crossings', []):
                        crossing = crossings.setdefault(marking['node'], {**marking, 'links': []})
                        crossing['links'].append(link['id'])
                    link['layer'] = road['layer']
                    link['truncated'] = bool(road.get('truncated'))
                    link['road_name'] = road['name']
                    if link['truncated']:
                        link['cut_reason'] = road.get('cut_reason') or '截图选区边缘截断'
                    if road.get('completed'):
                        link['completed'] = road['completed']
                geometry['crossings'] = list(crossings.values())
            trial, coach_observer = None, None
            if coach:
                edge = compiled['edge_ids']
                main, ramp, outlet = (edge[key] for key in ('west_to_merge','ramp_to_merge','merge_to_east'))
                receipt = engine.configure_coach_trial(main=main, ramp=ramp, outlet=outlet,
                    target=ramp if coach['stream']=='ramp' else main, ordinal=1, coach=coach['vehicle']=='coach')
                trial = {**coach,'seed':seed,'main':main,'ramp':ramp,'outlet':outlet,
                         'cross_id':receipt['cross_id'],'outlane':receipt['outlane'],
                         'duration_steps':COACH_TRIAL_STEPS}
                coach_observer = CoachObservation()
            state, signals = self._snapshot(engine)
            if coach_observer:
                coach_observer.update(state)
            if variant:
                engine.set_following(variant['model'], state['step'])
                state, signals = self._snapshot(engine)
            metrics, demand = traffic.read(state, signals)
            self._stop()
        except Exception:
            if engine:
                engine.close()
            if stage:
                stage.cleanup()
            raise
        self.engine = engine
        self.map_stage = stage
        self.state, self.signals = state, signals
        self.coach_trial, self.coach_observer = trial, coach_observer
        self.scenario, self.geometry = name, geometry
        self.run_id = self.revision + 1
        self.recording_id = self.recording_error = None
        try:
            if self.archive is None:
                self.archive = RunArchive(self.data_dir)
            self.archive.begin()
            self.archive_ready = True
        except (OSError,sqlite3.Error):
            self.archive_ready = False
        self.mode, self.error = 'paused', None
        self.frames.clear()
        self.replay_vehicle_samples = 0
        self.traffic, self.metrics, self.demand = traffic, metrics, demand
        self.policy = variant['policy'] if variant else 'fixed'
        self.signal_formula = None
        self.model_params.clear()
        self.managed_signals.clear()
        self.signal_plans.clear()
        self.imported_defaults = {c['cross_id']: cycle_timing(c) for c in signals if 'cycle_seconds' in c}
        self.imported_plans.clear()
        self.imported_once.clear()
        self.signal_overrides.clear()
        self.startup_phases, self.startup_plans = draft_phases, proposed
        return trial

    def _stop(self):
        if self.engine:
            self.engine.close()
            self.engine = None
        if self.map_stage:
            self.map_stage.cleanup()
            self.map_stage = None
        self.state, self.signals = None, []
        self.model_params.clear()
        self.signal_formula = None
        self.policy = 'fixed'
        self.startup_phases, self.startup_plans = {}, {}
        self.metrics = {}
        self.experiment = None
        self.berlin_trial = None
        self.coach_trial = None
        self.coach_observer = None
        self.flow_schedule, self.flow_baseline = {}, {}
        self.flow_segmented = False
        self.mode, self.error = "stopped", None

    def close(self):
        with self.changed:
            self.closed = True
            self._stop()
            self.changed.notify_all()
        self.worker.join()
        if self.archive:
            self.archive.close()
        if self.library:
            self.library.close()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def send_payload(self, status, payload, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        try:
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Switching previews cancels the previous request. A second
            # error response on that same socket would fail as well.
            self.close_connection = True

    def send_json(self, status, value):
        self.send_payload(status, json.dumps(value, allow_nan=False).encode(), "application/json")

    def valid_host(self):
        port = self.server.server_port
        public_port = getattr(self.server, 'public_port', port)
        return self.headers.get('Host') in {f'{host}:{value}' for host in ('127.0.0.1', 'localhost')
                                           for value in (port, public_port)}

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        sandbox = self.server.sandbox
        if not self.valid_host():
            self.send_json(403, {"error": "Use the loopback server URL"})
        elif path == "/api/state":
            query = parse_qs(url.query)
            try:
                after = int(query['after'][0]) if 'after' in query else None
                geometry_run = int(query['geometry_run'][0]) if 'geometry_run' in query else None
            except ValueError:
                self.send_json(400, {'error':'无效的状态版本'})
            else:
                view = sandbox.view(after=after, session=query.get('session',[None])[0], geometry_run=geometry_run)
                if view is None:
                    self.send_payload(204, b'', 'application/json')
                else:
                    self.send_payload(200, json.dumps(view, allow_nan=False, separators=(',',':')).encode(), 'application/json')
        elif path == '/api/roadnet/berlin':
            self.send_json(200, describe_berlin())
        elif path == '/api/scenarios':
            self.send_json(200, {'legacy': legacy_scenarios()})
        elif path == '/api/scenario-preview':
            query = parse_qs(url.query)
            try:
                if set(query) != {'scenario'} or len(query['scenario']) != 1:
                    raise ValueError('请选择一个预设场景。')
                name = query['scenario'][0]
                with TemporaryDirectory(prefix='sandbox-preset-') as tmp:
                    output = Path(tmp) / 'preset'
                    if name == 'berlin-trial':
                        compile_berlin(output)
                        scenario = output
                    else:
                        scenario = resolve_preset(name, output)
                    geometry = load_geometry(scenario)
                    # An isolated, paused step-zero preview must never modify the active run.
                    signals = []
                    if ET.parse(scenario / 'road.xml').find('Controller') is not None:
                        with EngineClient(sandbox.exe, scenario) as preview:
                            preview.get_state(initialize=True)
                            signals = preset_signals(preview.get_signals()['signals'])
                    self.send_json(200, {'scenario':name, 'geometry':geometry, 'signals':signals})
            except (ValueError, ET.ParseError, OSError, EngineError) as error:
                self.send_json(400, {'error':str(error)})
        elif path == '/api/ai/status':
            self.send_json(200, sandbox.ai_lab.status())
        elif path == '/api/events':
            try:
                after = int(parse_qs(url.query).get('after', ['0'])[0])
                if after < 0:
                    raise ValueError('after must be nonnegative')
            except ValueError as error:
                self.send_json(400, {'error': str(error)})
            else:
                self.send_json(200, sandbox.event_delta(after))
        elif path in ('/api/replays','/api/replays/window','/api/replays/export'):
            query = parse_qs(url.query)
            key = query.get('id',[''])[0]
            try:
                library = sandbox._library()
                if path.endswith('window'):
                    self.send_json(200,library.window(key,int(query.get('step',['0'])[0])))
                elif path.endswith('export'):
                    lines = library.export(key)
                    head = next(lines)
                    self.send_response(200)
                    self.send_header('Content-Type','application/x-ndjson')
                    self.send_header('Content-Disposition','attachment; filename="simulation.jsonl"')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Connection','close')
                    self.end_headers()
                    self.close_connection = True
                    try:
                        self.wfile.write(head)
                        for line in lines:
                            self.wfile.write(line)
                    finally:
                        lines.close()
                else:
                    self.send_json(200,{'records':library.catalog(),'directory':str(library.root)})
            except ValueError as error:
                self.send_json(400,{'error':str(error)})
            except (sqlite3.Error,OSError):
                if not path.endswith('export'):
                    self.send_json(503,{'error':'无法读取本地回放库。'})
        elif path == '/api/replay.html':
            try:
                key = parse_qs(url.query).get('recording',[''])[0]
                payload = (render_replay([],recording=sandbox._library().metadata(key)) if key
                           else sandbox.replay()).encode('utf-8')
            except (ValueError,sqlite3.Error,OSError) as error:
                self.send_json(404, {'error': str(error)})
            else:
                self.send_payload(200, payload, 'text/html; charset=utf-8')
        elif path == '/api/road-means':
            try:
                self.send_json(200, sandbox.road_means(parse_qs(url.query)))
            except ValueError as error:
                self.send_json(400, {'error': str(error)})
        elif path == '/api/trace.csv':
            self.send_trace(sandbox, parse_qs(url.query, keep_blank_values=True))
        elif path in ('/api/observations', '/api/observations.csv'):
            try:
                result = sandbox.observations(parse_qs(url.query, keep_blank_values=True))
            except ValueError as error:
                self.send_json(400, {'error': str(error)})
            else:
                if path.endswith('.csv'):
                    output = StringIO(newline='')
                    writer = csv.DictWriter(output, result['fields'])
                    writer.writeheader()
                    writer.writerows(result['rows'])
                    self.send_payload(200, output.getvalue().encode('utf-8'), 'text/csv; charset=utf-8')
                else:
                    self.send_json(200, result)
        elif path.startswith('/api/v1/map-jobs/'):
            self.get_map_job(path.removeprefix('/api/v1/map-jobs/').split('/'))
        elif path in STATIC:
            filename, content_type = STATIC[path]
            try:
                payload = CLIENT_FILES.get(path)
                if payload is None:
                    payload = (ROOT / "tools/sandbox" / filename).read_bytes()
            except FileNotFoundError:
                self.send_json(404, {"error": "Asset not found"})
            else:
                self.send_payload(200, payload, content_type)
        else:
            self.send_json(404, {"error": "Unknown endpoint"})

    def send_trace(self, sandbox, query):
        rows = None
        try:
            kind, object_id, rows = sandbox.trace(query)
            first = next(rows,None)
        except ValueError as error:
            self.send_json(400, {'error':str(error)})
            return
        except FileNotFoundError as error:
            self.send_json(404, {'error':str(error)})
            return
        except (OSError,sqlite3.Error) as error:
            self.send_json(503, {'error':str(error)})
            return
        try:
            if first is None:
                self.send_json(404, {'error':'No samples were recorded for the requested object'})
                return
            suffix = f'-{object_id}' if object_id is not None else ''
            self.send_response(200)
            self.send_header('Content-Type','text/csv; charset=utf-8')
            self.send_header('Content-Disposition',f'attachment; filename="traffic-{kind}{suffix}-trace.csv"')
            self.send_header('Cache-Control','no-store')
            self.send_header('Connection','close')
            self.end_headers()
            self.close_connection = True
            output = StringIO(newline='')
            writer = csv.DictWriter(output, TRACE_FIELDS[kind], extrasaction='ignore')
            writer.writeheader()
            writer.writerow(first)
            for row in rows:
                writer.writerow(row)
                if output.tell() >= 65536:
                    self.wfile.write(output.getvalue().encode('utf-8'))
                    output.seek(0)
                    output.truncate(0)
            self.wfile.write(output.getvalue().encode('utf-8'))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            rows.close()

    def get_map_job(self, parts):
        jobs = self.server.sandbox.map_jobs
        try:
            if len(parts) == 1:
                self.send_json(200, jobs.get(parts[0]))
            elif len(parts) == 3 and parts[1] == 'artifacts':
                file = jobs.artifact(parts[0], parts[2])
                self.send_payload(200, file.read_bytes(), 'application/json' if file.suffix == '.json' else 'application/xml')
            else:
                raise FileNotFoundError('Unknown map job route')
        except FileNotFoundError as error:
            self.send_json(404, {'error': str(error)})

    def do_POST(self):
        origin = self.headers.get("Origin")
        if not self.valid_host() or (origin and origin != f"http://{self.headers['Host']}"):
            self.send_json(403, {"error": "Use the loopback server URL"})
            return
        path = urlsplit(self.path).path
        if path == '/api/replays/import':
            if self.headers.get_content_type()!='application/x-ndjson':
                self.send_json(415,{'error':'请选择 JSONL 全程回放。'})
                return
            try:
                result = self.server.sandbox._library().load(self.rfile,int(self.headers.get('Content-Length',0)))
                self.send_json(200,result)
            except (ValueError,RecursionError,OverflowError,sqlite3.Error,OSError) as error:
                self.send_json(400,{'error':str(error)})
            return
        if path not in ('/api/replays','/api/signals/import','/api/flow/preview', '/api/flow/apply', '/api/command', '/api/v1/map-jobs', '/api/ai/config', '/api/ai/test', '/api/ai/suggest',
                        '/api/ai/validate', '/api/ai/prepare', '/api/roadnet/inspect',
                        '/api/roadnet/osm/preview', '/api/roadnet/osm/compile', '/api/roadnet/places',
                        '/api/roadnet/neighborhood/upload', '/api/roadnet/neighborhood/preview',
                        '/api/roadnet/neighborhood/compile', '/api/roadnet/neighborhood/export',
                        '/api/roadnet/neighborhood/screenshot',
                        '/api/roadnet/neighborhood/screenshot-review'):
            self.send_json(404, {"error": "Unknown endpoint"})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "Use application/json"})
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = {'/api/command': 16 * 1024, '/api/signals/import': 2 * MAX_PROGRAM_BYTES + 1024,
                     '/api/roadnet/inspect': 2 * MAX_MAP_BYTES,
                     '/api/roadnet/neighborhood/upload': 8 * ((MAX_UPLOAD_BYTES + 2) // 3) + 2048,
                     '/api/roadnet/neighborhood/screenshot': 4 * ((MAX_SCREENSHOT_BYTES + 2) // 3) + 2048}.get(path, 256 * 1024)
            if not 1 <= size <= limit:
                raise ValueError(f'Expected a JSON body of 1 to {limit} bytes')
            request = json.loads(self.rfile.read(size), parse_constant=invalid_constant)
            sandbox = self.server.sandbox
            if path == '/api/command':
                result = sandbox.command(request)
            elif path == '/api/signals/import':
                if not isinstance(request, dict) or request.get('action') != 'signal_import':
                    raise ValueError('请选择信号方案。')
                result = sandbox.command(request)
            elif path == '/api/replays':
                active = sandbox.recording_id if sandbox.state else None
                result = sandbox._library().change(request,active)
            elif path in ('/api/flow/preview','/api/flow/apply'):
                if not isinstance(request, dict) or set(request) != {'source','run_id','expected_step'}:
                    raise ValueError('流量文件格式无效。')
                if path.endswith('/preview'):
                    with sandbox.changed:
                        if (not sandbox.state or sandbox.mode != 'paused' or sandbox.coach_trial
                                or request['run_id'] != sandbox.run_id or request['expected_step'] != sandbox.state['step']):
                            raise ValueError('请暂停普通场景后预览。')
                        rows, _, _, segmented = parse_profile(request['source'], sandbox.state)
                        result = {'rows': rows, 'segmented': segmented}
                else:
                    result = sandbox.command(dict(action='flow_import', **request))
            elif path == '/api/v1/map-jobs':
                result = sandbox.map_jobs.submit(request)
            elif path == '/api/ai/test':
                result = AiLab.from_config(request).test_connection()
            elif path == '/api/ai/config':
                result = sandbox.configure_ai(request)
            elif path == '/api/ai/suggest':
                result = sandbox.ai_lab.suggest(request)
            elif path == '/api/ai/prepare':
                result = sandbox.prepare_experiment(request)
            elif path == '/api/roadnet/osm/preview':
                result = sandbox.preview_osm(request)
            elif path == '/api/roadnet/osm/compile':
                result = sandbox.compile_osm(request)
            elif path == '/api/roadnet/inspect':
                result = sandbox.inspect_roadnet(request)
            elif path == '/api/roadnet/places':
                result = search_places(request)
            elif path == '/api/roadnet/neighborhood/upload':
                result = sandbox.upload_neighborhood(request)
            elif path == '/api/roadnet/neighborhood/preview':
                result = sandbox.preview_neighborhood(request)
            elif path == '/api/roadnet/neighborhood/export':
                result = sandbox.compile_neighborhood(request, download=True)
            elif path == '/api/roadnet/neighborhood/compile':
                result = sandbox.compile_neighborhood(request)
            elif path == '/api/roadnet/neighborhood/screenshot':
                result = sandbox.screenshot_neighborhood(request)
            elif path == '/api/roadnet/neighborhood/screenshot-review':
                result = sandbox.review_neighborhood_screenshot(request)
            else:
                if not isinstance(request, dict) or set(request) != {'draft'}:
                    raise ValueError('Expected a draft object')
                result = sandbox.ai_lab.validate(request['draft'])
        except (ValueError, RecursionError) as error:
            self.send_json(400, {"error": str(error)})
        except EngineError as error:
            self.send_json(409, {"error": str(error)})
        except FileNotFoundError as error:
            self.send_json(404, {"error": str(error)})
        except (OSError,sqlite3.Error) as error:
            self.send_json(503, {"error": str(error)})
        else:
            self.send_json(201 if path == '/api/v1/map-jobs' else 200, result)

    def log_message(self, format, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    default_dir = Path(os.environ['LOCALAPPDATA'])/'SimEngPI'/'replays' if os.getenv('LOCALAPPDATA') else ROOT/'build'/'replays'
    parser.add_argument('--replay-dir', type=Path, default=default_dir, help='Directory for persistent local replays')
    parser.add_argument('--container', action='store_true', help='Listen on the container network for loopback port publishing')
    parser.add_argument('--public-port', type=int, help='Additional loopback Host port when published by Docker')
    parser.add_argument("--exe", type=Path, default=ROOT / "build/x64/Release/SimulationEngine.exe")
    parser.add_argument('--jev', action='store_true', help='Allow the explicitly selected Jev strategy to call the cloud')
    parser.add_argument('--open-browser', action='store_true', help='Open the system browser after startup')
    parser.add_argument('--demo-berlin', action='store_true', help='Start the bundled Berlin intersection trial')
    args = parser.parse_args()
    if args.public_port is not None and (not args.container or not 1 <= args.public_port <= 65535):
        parser.error('--public-port requires --container and a port from 1 to 65535')
    if not args.exe.is_file():
        parser.error("Build SimulationEngine.exe with ./build.ps1 first")
    if args.jev and not os.environ.get('TYPESAFE_API_KEY'):
        parser.error('--jev requires TYPESAFE_API_KEY')
    bind = '0.0.0.0' if args.container else '127.0.0.1'
    try:
        server = ThreadingHTTPServer((bind, args.port), Handler)
    except OSError as error:
        parser.exit(1, f'Could not listen on {bind}:{args.port}: {error}\n')
    with server:
        server.public_port = args.public_port or server.server_port
        sandbox = Sandbox(args.exe, provider=JevProvider() if args.jev else None, replay_dir=args.replay_dir)
        server.sandbox = sandbox
        try:
            sandbox.command({'action':'run_berlin', 'flow':'quick', 'reviewed':[], 'allow_unmarked_left':False}
                            if args.demo_berlin else {'action':'load', 'scenario':'straight'})
            url = f"http://127.0.0.1:{server.server_port}/"
            print(f"Traffic sandbox: {url}", flush=True)
            if args.open_browser:
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            sandbox.close()


if __name__ == "__main__":
    main()
