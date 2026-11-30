"""Validate the bundled legacy fixtures without a separate legacy checkout."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from verify_legacy_presets import PRESETS, runtime, sha256

ROOT = Path(__file__).resolve().parents[2]


def main():
    presets = ROOT / 'tools/legacy_presets'
    exe = ROOT / 'build/x64/Release/SimulationEngine.exe'
    maps = json.loads((presets / 'manifest.json').read_text(encoding='utf-8'))['maps']
    ids = [item['id'] for item in maps]
    if len(ids) != len(PRESETS) or set(ids) != set(PRESETS):
        raise ValueError('Bundled preset IDs must match the six legacy presets')
    results = []
    for item in maps:
        scenario = presets / item['id']
        for name, key in [('road.xml', 'map_sha256'), ('od.xml', 'od_sha256')]:
            if sha256((scenario / name).read_bytes()).hexdigest() != item[key]:
                raise ValueError(f'{scenario.name}/{name} differs from its manifest hash')
        expected = sorted(int(signal.findtext('crossID'))
                          for signal in ET.parse(scenario / 'od.xml').findall('./SG/signal'))
        result = runtime(exe, scenario, 120, expected)
        results.append({'map_id': item['id'], **result})
        print(f"{item['id']}: {result['status']}", flush=True)
    output = ROOT / 'build/verification/bundled-presets.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({'executable_sha256': sha256(exe.read_bytes()).hexdigest(),
                                  'results': results}, indent=2) + '\n', encoding='utf-8')
    return int(any(result['status'] != 'passed' for result in results))


if __name__ == '__main__':
    raise SystemExit(main())
