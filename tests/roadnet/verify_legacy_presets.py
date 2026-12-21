"""Exercise the six teaching maps against the local engine with traceable OD inputs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))

from engine_client import EngineClient, EngineError
from legacy_roadnet import inspect_legacy_roadnet
from roadnet import load, row


MAP_SOURCE = Path('teaching-api/src/main/resources/teaching-maps')
FIXTURES = Path('docs/verification')
PRESETS = {
    'single-intersection-four-lane-v1': (
        '单十字路口（单向四车道）', 'live-plugin-20261028/run-configuration.json'),
    'three-intersection-corridor-four-lane-v1': (
        '三路口直线走廊（单向四车道）', 'map-runtime-20261028/corridor-idm-adaptive-configuration.json'),
    'six-intersection-four-lane-v2': (
        '六路口弯曲路网（单向四车道）', 'map-runtime-20261028/six-four-lane-idm-adaptive-configuration.json'),
    'six-intersection-two-lane-v1': (
        '六路口弯曲路网（单向双车道）', 'map-runtime-20261028/six-original-configuration.json'),
    'junctions-and-roundabout-four-lane-v1': (
        '路口与环岛路网（单向四车道）', 'map-runtime-20261028/roundabout-original-configuration.json'),
    'nine-intersection-mixed-lane-v1': ('九路口路网（单向三/四车道）', None),
}
SIGNAL_FIELDS = dict(cross_id='crossID', cycle_time='cycleTime', ew_left='ewLeft',
                     ew_straight='ewStraight', sn_left='snLeft', sn_straight='snStraight')


def link_signature(link, fields):
    return tuple(link[field] for field in fields)


def check_snapshot(info, road):
    fields = ('Object_ID', 'Road_ID', 'Path_ID', 'Lane_Number', 'Is_Origin', 'Is_Dest')
    snapshot = info['map_json']
    links = road.findall('Link')
    actual = [tuple(int(entry.findtext(field)) for field in fields) for entry in links]
    expected = [link_signature(entry, fields) for entry in snapshot['Link']]
    if actual != expected:
        raise ValueError('Captured map link records differ from the preset')
    for xml_link, json_link in zip(links, snapshot['Link']):
        for end in ('Link_Start', 'Link_End'):
            xml_endpoint = (xml_link.findtext(f'{end}/Object_Type'), int(xml_link.findtext(f'{end}/Object_ID')))
            json_endpoint = link_signature(json_link[end], ('Object_Type', 'Object_ID'))
            if xml_endpoint != json_endpoint:
                raise ValueError('Captured map endpoints differ from the preset')
    geometry = [entry.findtext('Points').rstrip(',') for entry in road.findall('Baseline')]
    if geometry != [entry['Points'].rstrip(',') for entry in snapshot['Baseline']]:
        raise ValueError('Captured map geometry differs from the preset')


def wizard_defaults(road):
    links = road.findall('Link')
    origin_ids = [int(link.findtext('Object_ID')) for link in links
                  if link.findtext('Is_Origin') == '1' and link.findtext('Link_Start/Object_Type') == 'M']
    destination_ids = [int(link.findtext('Object_ID')) for link in links
                       if link.findtext('Is_Dest') == '1' and link.findtext('Link_End/Object_Type') == 'M']
    signals = [dict(cross_id=int(controller.findtext('Cross_ID')), cycle_time=60,
                    ew_left=15, ew_straight=15, sn_left=15, sn_straight=15)
               for controller in road.findall('Controller')]
    return dict(road_num=len(links) // 2, lane_num=int(links[0].findtext('Lane_Number')),
                controller_num=len(signals), follow_model=1, change_lane_model=1, sg=signals,
                flows=[dict(road_id=origin, policy=1, demand=5, extra=1) for origin in origin_ids],
                od=[dict(orgin_id=origin, dist=[dict(dest=dest, percent=1 / len(destination_ids))
                                             for dest in destination_ids]) for origin in origin_ids])


def write_config(config, path, road_count):
    od = ET.Element('Data')
    for tag, value in (('roadNum', road_count), ('laneNum', config['lane_num']),
                       ('controllerNum', config['controller_num']), ('vehicleFollowModelNum', config['follow_model']),
                       ('vehicleChangeLaneModelNum', config['change_lane_model'])):
        ET.SubElement(od, tag).text = str(value)
    for flow in config['flows']:
        row(od, 'flow', roadID=flow['road_id'], policy=flow['policy'], demand=flow['demand'], extra=flow['extra'])
    od_matrix = ET.SubElement(od, 'OD')
    for origin in config['od']:
        record = row(od_matrix, 'orgin', orginID=origin['orgin_id'])
        for dest in origin['dist']:
            row(record, 'dist', dest=dest['dest'], percent=dest['percent'])
    sg = ET.SubElement(od, 'SG')
    for signal in config['sg']:
        row(sg, 'signal', **{tag: signal[field] for field, tag in SIGNAL_FIELDS.items()})
    ET.indent(od)
    ET.ElementTree(od).write(path, encoding='utf-8', xml_declaration=True)


def validate_pair(config, defaults):
    if [flow['road_id'] for flow in config['flows']] != [entry['orgin_id'] for entry in config['od']]:
        raise ValueError('Captured flow/OD row order differs')
    if {flow['road_id'] for flow in config['flows']} != {flow['road_id'] for flow in defaults['flows']}:
        raise ValueError('Captured origins differ from the preset')
    if [entry['cross_id'] for entry in config['sg']] != [entry['cross_id'] for entry in defaults['sg']]:
        raise ValueError('Captured signal order differs from the preset')
    dest_ids = {dest['dest'] for dest in defaults['od'][0]['dist']}
    for origin in config['od']:
        if {dest['dest'] for dest in origin['dist']} != dest_ids:
            raise ValueError('Captured destinations differ from the preset')


def runtime(exe, scenario, steps, expected_signals):
    client = EngineClient(exe, scenario, timeout=15, seed=723)
    try:
        initial = client.get_state(limit=1)
        state = client.step(steps)
        if state['step'] - initial['step'] != steps or not state['paused'] or not state['at_step_boundary']:
            raise EngineError('Step count or final boundary differs from the request')
        if state['generated_vehicles'] != state['active_vehicles'] + state['exited_vehicles']:
            raise EngineError('Generated vehicles must equal active plus exited vehicles')
        if not state['generated_vehicles']:
            raise EngineError('No vehicles were generated during the probe')
        signals = sorted(controller['cross_id'] for controller in client.get_signals()['signals'])
        if signals != expected_signals:
            raise EngineError(f'Signal IDs differ: expected {expected_signals}, got {signals}')
        return dict(status='passed', first_step=initial['step'], last_step=state['step'],
                    generated=state['generated_vehicles'], exited=state['exited_vehicles'],
                    signal_ids=signals, following_model=state['following_model'])
    except (EngineError, KeyError, TypeError) as error:
        return dict(status='failed', error=str(error), engine_log=list(client.logs))
    finally:
        client.close()


def verify_preset(args, map_id, title, capture):
    map_path = MAP_SOURCE / f'{map_id}.xml'
    source = (args.legacy / map_path).read_bytes()
    inspect_legacy_roadnet(source)
    road = ET.fromstring(source)
    defaults = wizard_defaults(road)
    report = dict(map_id=map_id, title=title, map_source=map_path.as_posix(), map_sha256=sha256(source).hexdigest())
    config = defaults
    if capture:
        capture = FIXTURES / capture
        info = load(args.legacy / capture)['simInfo']
        check_snapshot(info, road)
        config = info['fixed_od']
        report['config_source'] = capture.as_posix()
        report['config_provenance'] = 'captured_fixed_od'
    else:
        report['config_source'] = 'frontend/src/views/SimSteps/PISteps.vue'
        report['config_provenance'] = 'reconstructed_wizard_defaults'
    validate_pair(config, defaults)
    source_count, native_count = config['road_num'], len(config['flows'])
    expected_signals = sorted(signal['cross_id'] for signal in config['sg'])
    report['source_road_num'] = source_count
    report['native_road_num'] = native_count
    report['source_follow_model'] = config['follow_model']
    report['source_lane_change_model'] = config['change_lane_model']
    with TemporaryDirectory(prefix='preset-', dir=args.output.parent) as temporary:
        scenario = Path(temporary)
        (scenario / 'road.xml').write_bytes(source)
        write_config(config, scenario / 'od.xml', source_count)
        report['original'] = runtime(args.exe, scenario, args.steps, expected_signals)
        if native_count != source_count:
            write_config(config, scenario / 'od.xml', native_count)
            report['native'] = runtime(args.exe, scenario, args.steps, expected_signals)
        else:
            report['native'] = report['original']
        config_bytes = (scenario / 'od.xml').read_bytes()
    return report, source, config_bytes


def publish(directory, artifacts):
    catalog = []
    for report, road, config in artifacts:
        output = directory / report['map_id']
        output.mkdir(parents=True, exist_ok=True)
        (output / 'road.xml').write_bytes(road)
        (output / 'od.xml').write_bytes(config)
        keys = ('title', 'config_provenance', 'map_source', 'config_source', 'source_road_num', 'native_road_num',
                'map_sha256')
        catalog.append(dict(id=report['map_id'], od_sha256=sha256(config).hexdigest(),
                            **{key: report[key] for key in keys}))
    manifest = dict(schema_version=1, maps=catalog)
    (directory / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--legacy', required=True, type=Path, help='Read-only legacy project root')
    parser.add_argument('--exe', required=True, type=Path, help='Compiled native SimulationEngine.exe')
    parser.add_argument('--output', required=True, type=Path, help='JSON report path in this project')
    parser.add_argument('--publish', type=Path, help='Write verified map assets and manifest into this directory')
    parser.add_argument('--steps', default=120, type=int)
    args = parser.parse_args()
    if not 1 <= args.steps <= 10000:
        parser.error('--steps must be between 1 and 10000')
    if not args.exe.is_file():
        parser.error('--exe must name a compiled engine')
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    results, artifacts = [], []
    for map_id, (title, capture) in PRESETS.items():
        try:
            report, road, config = verify_preset(args, map_id, title, capture)
            artifacts.append((report, road, config))
        except (ValueError, OSError, KeyError, TypeError, IndexError, ET.ParseError) as error:
            report = dict(map_id=map_id, native=dict(status='failed', error=str(error)))
        results.append(report)
        print(f"{map_id}: {report['native']['status']}", flush=True)
    result = dict(executable_sha256=sha256(args.exe.read_bytes()).hexdigest(), requested_steps=args.steps,
                  results=results)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    if any(item['native']['status'] != 'passed' for item in results):
        return 1
    if args.publish:
        publish(args.publish, artifacts)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
