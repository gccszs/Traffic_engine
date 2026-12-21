"""Package the verified, local Windows sandbox without installing dependencies."""

import argparse
import hashlib
import json
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'build/x64/Release'
VERIFY = ROOT / 'build/verification'


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_member(bundle, name, data):
    entry = zipfile.ZipInfo(name, (2026, 11, 23, 0, 0, 0))
    bundle.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def package(output, dependencies):
    exe = BIN / 'SimulationEngine.exe'
    report = json.loads((VERIFY / 'results.json').read_text(encoding='utf-8-sig'))
    if (report['ExecutableSha256'].casefold() != sha256(exe) or not report['Checks']
            or any(check['Status'] != 'PASS' for check in report['Checks'])):
        raise RuntimeError('The release executable must match a passing verification report')
    files = [ROOT / name for name in ('BUILD.md', 'CONTROL_API.md', 'start-sandbox.ps1', 'open-sandbox.cmd')]
    files += list((ROOT / 'tools').glob('*.py')) + list((ROOT / 'tools').glob('*.md'))
    files += [file for file in (ROOT / 'tools/sandbox').rglob('*') if file.is_file()]
    presets = ROOT / 'tools/legacy_presets'
    if presets.is_dir():
        files += [presets / 'manifest.json', *presets.glob('*/road.xml'), *presets.glob('*/od.xml')]
    files += list((ROOT / 'docs/rebuild').glob('*.md'))
    files += list((ROOT / 'docs/rebuild/images').glob('*.png'))
    files += [ROOT / 'docs/rebuild/examples' / name for name in ('coach-trace.csv', 'coach-report.json')]
    files += [ROOT / 'tools/berlin_junction.json', ROOT / 'output/pdf/SimEngPI-system-manual.pdf']
    files += list((ROOT / 'tests/roadnet').glob('*.json'))
    for scenario in ('tests/scenarios/basic', 'tests/signals/scenario'):
        files.extend((ROOT / scenario / name) for name in ('od.xml', 'road.xml'))
    files += [exe, *BIN.glob('*.dll')]
    files += [VERIFY / 'results.json']
    experiments = VERIFY / 'rebuild-experiments.json'
    presets = VERIFY / 'bundled-presets.json'
    report_experiments = json.loads(experiments.read_text(encoding='utf-8'))
    report_presets = json.loads(presets.read_text(encoding='utf-8'))
    if (report_experiments['engine_sha256'] != sha256(exe)
            or len(report_experiments['results']) != 28
            or any(item['steps'] != 200 for item in report_experiments['results'])):
        raise RuntimeError('The package requires all default native experiments on the release executable')
    if (report_presets['executable_sha256'] != sha256(exe)
            or len(report_presets['results']) != 6
            or any(item['status'] != 'passed' or item['last_step'] != 120 for item in report_presets['results'])):
        raise RuntimeError('The package requires all six bundled presets to run 120 steps')
    files += [experiments, presets]
    files += [VERIFY / f'{check["Name"]}.log' for check in report['Checks'] if check.get('Log')]
    dependency_share = dependencies / 'share'
    notices = sorted(dependency_share.glob('*/copyright'))
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(staging, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            manifest = {}
            for artifact in sorted(files):
                name = artifact.relative_to(ROOT).as_posix()
                data = artifact.read_bytes()
                write_member(bundle, name, data)
                manifest[name] = hashlib.sha256(data).hexdigest()
            for notice in notices:
                name = f'THIRD_PARTY/{notice.parent.name}.txt'
                data = notice.read_bytes()
                write_member(bundle, name, data)
                manifest[name] = hashlib.sha256(data).hexdigest()
            write_member(bundle, 'SHA256.json', (json.dumps(manifest, indent=2) + '\n').encode('utf-8'))
        with zipfile.ZipFile(staging) as bundle:
            corrupt = bundle.testzip()
            if corrupt:
                raise RuntimeError(f'Corrupt archive member: {corrupt}')
        staging.replace(output)
    finally:
        staging.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/SimEngPI-Windows-x64.zip')
    parser.add_argument('--dependencies', type=Path, default=ROOT / 'vcpkg_installed/x64-windows')
    args = parser.parse_args()
    package(args.output, args.dependencies.resolve())
    print(args.output.resolve())
