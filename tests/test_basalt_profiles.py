import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from llama_gadget import profiles, service
from tests.support import StreamingServer


class BasaltTests(TestCase):
    def setUp(self):
        self.profile = profiles.PROFILES['agent-basalt']

    def test_default_preserves_saved_prompt_keys(self):
        from types import SimpleNamespace
        from llama_gadget.app import Gadget

        self.assertEqual(profiles.DEFAULT_PROFILE, 'agent-basalt')
        app = SimpleNamespace(user='test', profile=self.profile)
        self.assertEqual(Gadget._prompt_key(app), 'test@agent-basalt')
        app.profile = profiles.PROFILES['services']
        self.assertEqual(Gadget._prompt_key(app), 'test')

    def test_conflicts(self):
        p = self.profile
        self.assertEqual(set(p.conflicts), {'agent-gpu0', 'agent-qwen4'})
        for key in p.conflicts:
            self.assertIn(p.key, profiles.PROFILES[key].conflicts)
        self.assertNotIn(p.key, profiles.PROFILES['services'].conflicts)
        self.assertEqual(profiles.PROFILES['services'].engine, 'llama.cpp')

    def test_install_launch_and_config(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / 'basalt'
            p = replace(self.profile, basalt_model=root / self.profile.basalt_model.name)
            with patch.multiple(profiles, BASALT_PROJECT=root, BASALT_BIN=binary), \
                    patch.object(profiles, 'is_active', return_value=False), \
                    patch.object(profiles, '_run_transient') as run:
                run.return_value.returncode = 0
                with self.assertRaisesRegex(RuntimeError, 'basalt doctor'):
                    profiles.start(p)
                binary.touch(mode=0o755)
                with self.assertRaisesRegex(RuntimeError, 'basalt doctor'):
                    profiles.start(p)
                run.assert_not_called()
                p.basalt_model.touch()
                with patch.object(profiles.os, 'replace', wraps=profiles.os.replace) as rename:
                    profiles.start(p)
                    cfg = profiles._write_basalt_config(p)
                    rename.assert_called_once()
                run.assert_called_once_with(p, [binary, 'serve', '--config', cfg],
                                            env={'CUDA_VISIBLE_DEVICES': '0'}, cwd=root)
                self.assertEqual(json.loads(cfg.read_text()), {
                    'version': 2, 'server': {'host': '127.0.0.1', 'port': 8082},
                    'models': [{'model': str(root / 'Qwen4-35B-A3B-Uncensored-v6-Repair-NVFP4.basalt'),
                                'alias': 'qwen4-uncensored', 'gpu': 0, 'kv': 'int8',
                                'max-context': 131072, 'vision': 'dynamic', 'resident-budget-gib': 11}]})

    def test_probe_loading_and_ready(self):
        routes = {'/health': {'loaded': False, 'percent': 91},
                  '/props': {}, '/v1/models': {'data': [{'id': 'qwen4-uncensored'}]}}
        server = StreamingServer([], routes)
        self.addCleanup(server.close)
        with patch.object(service, 'unit_state', return_value='active'):
            self.assertEqual(service.status(server.url, engine='basalt'), 'loading')
            self.assertEqual(service.status(server.url), 'online')
            routes['/health']['loaded'] = True
            self.assertEqual(service.status(server.url, engine='basalt'), 'online')
        self.assertEqual(service.n_ctx(server.url, 'basalt', 131072), 131072)
        routes['/props']['default_generation_settings'] = {'n_ctx': 65536}
        self.assertEqual(service.n_ctx(server.url, 'basalt', 131072), 65536)
        self.assertEqual(service.model_info(server.url, 'basalt'), ('qwen4-uncensored', ''))

    @patch.object(service.subprocess, 'run')
    def test_decimal_temperature_does_not_abort_model_poll(self, run):
        run.return_value.stdout = '0, NVIDIA GeForce RTX 5060 Ti, 3, 15155, 16311, 47.00\n'
        self.assertEqual(service.gpu_stats()[0]['temp'], 47)

    def test_park_and_restore_only_gpu0(self):
        from llama_gadget.app import Gadget
        from types import SimpleNamespace
        from unittest.mock import Mock
        settings = Mock()
        parked = {}
        settings.setValue.side_effect = parked.__setitem__
        settings.value.side_effect = lambda key, default, kind: parked.get(key, default)
        app = SimpleNamespace(settings=settings)
        gpu = profiles.PROFILES['agent-gpu0']
        p = self.profile
        with patch.object(profiles, 'check_install'), patch.object(service, 'status'), \
                patch.object(profiles, 'active_conflicts', side_effect=[[gpu], []]), \
                patch.object(profiles, 'start') as start, patch.object(profiles, 'stop') as stop:
            self.assertFalse(Gadget._toggle_job(app, p, False, p.base_url)[1])
            stop.assert_called_once_with(gpu)
            start.assert_called_once_with(p)
            self.assertFalse(Gadget._toggle_job(app, p, True, p.base_url)[1])
            start.assert_called_with(gpu)
            self.assertFalse(parked['parked_gpu0'])
            self.assertNotIn('parked_services', parked)
