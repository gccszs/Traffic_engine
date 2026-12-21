"""Temporary scenarios and optional embedded Python controls over engine stdin."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
EXE = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
sys.path.insert(0, str(ROOT / 'tools'))
import engine_client
import roadnet


@contextmanager
def engine_session(scenario, *, seed, controls, source):
    """Run the built-in model when controls is empty, using the same seed and inputs."""
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        fixture = ROOT / 'tests' / scenario
        if fixture.suffix == '.json':
            roadnet.compile_roadnet(roadnet.load(fixture), directory)
        else:
            for name in ('road.xml', 'od.xml'):
                shutil.copyfile(fixture / name, directory / name)

        command = engine_client.engine_command(EXE, directory, seed=seed)
        plugin = directory / 'plugins' / 'test_model'
        if controls:
            plugin.mkdir(parents=True)
            manifest = {
                'name': plugin.name, 'file': 'model.py', 'enable_main': True,
                'control': {kind: {'call': call, 'enable': True, 'frequency': 1}
                            for kind, call in controls.items()},
            }
            (plugin / f'{plugin.name}.json').write_text(json.dumps(manifest), encoding='utf-8')
            (plugin / 'model.py').write_text(source, encoding='utf-8')
            command.remove('--noplugin')
            command.extend(['--plugin', str(plugin.parent)])
            if home := os.environ.get('SIMENGPI_TEST_PYHOME'):
                command.extend(['--pyhome', home])

        with patch.object(engine_client, 'engine_command', return_value=command):
            client = engine_client.EngineClient(EXE, directory)
        with client:
            for kind in controls:
                client._send('setmainplugin', {'ConType': kind, 'Name': plugin.name})
                reply = client._wait(
                    lambda event: event.get('result') in ('setmainplugin_ok', 'setmainplugin_err'),
                    time.monotonic() + client.timeout, waiting_for=f'setmainplugin {kind}')
                if reply['result'] != 'setmainplugin_ok':
                    raise AssertionError(f'Cannot activate {kind} in {plugin.name}: {reply}\n'
                                         + '\n'.join(client.logs.copy()))
            client.get_state(initialize=True)
            yield client, plugin
        if client.proc.returncode != 0:
            raise AssertionError(f'Engine exited with {client.proc.returncode} for {scenario}\n'
                                 + '\n'.join(client.logs))
