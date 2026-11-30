"""Executable boundary tests. Run after build.ps1; no network or paid API needed."""
import json
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / 'build/x64/Release/SimulationEngine.exe'

class RuntimeTests(unittest.TestCase):
    def run_engine(self, text='', args=()):
        return subprocess.run([str(EXE), '--sid', 'regression', '--noplugin', *args],
                              input=text.encode(), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=15)

    def test_embedded_python_shutdown(self):
        args = [str(EXE), '--sid', 'plugin-regression']
        if home := os.environ.get('SIMENGPI_TEST_PYHOME'):
            args += ['--pyhome', home]
        result = subprocess.run(args,
                                input=b'exit\n', stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))
        self.assertIn(b'Init Plugin Env Over', result.stdout)

    def test_help(self):
        result = self.run_engine(args=('--help',))
        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))
        self.assertIn(b'SimEng', result.stdout)

    def test_blank_and_eof(self):
        result = self.run_engine('\n\n')
        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))

    def test_paused_exit(self):
        result = self.run_engine('pause\nexit\n')
        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))

    def test_invalid_command_recovery(self):
        commands = [
            '{broken',
            json.dumps({'type': 'eng', 'ope': 'setdelay', 'data': {'Delay': 'bad'}}),
            json.dumps({'type': 'eng', 'ope': 'setmaxstep', 'data': {'Step': 2**50}}),
            'setmainplugin',
            'setdelay 10',
            'exit',
        ]
        result = self.run_engine('\n'.join(commands) + '\n')
        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))
        self.assertIn(b'command_err', result.stdout)
        self.assertIn(b'setdelay_ok', result.stdout)

    def test_missing_map_does_not_crash(self):
        result = self.run_engine('start\nexit\n', ('--sfile', '__missing_fixture__'))
        self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))
        self.assertIn(b'command_err', result.stdout)
        self.assertNotIn(b'start_ok', result.stdout)

if __name__ == '__main__':
    unittest.main()
