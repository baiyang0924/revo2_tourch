import json
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import phone_setup as setup


class PhoneSetupTests(unittest.TestCase):
    def test_response_contains_only_endpoint_and_pairing_fields(self):
        profile = setup.make_profile('192.0.2.10', 'operator', 2222)
        token = b'a' * 32
        result = json.loads(setup.reply(setup.QUERY + token, profile, '0123'))
        self.assertEqual(result, {**profile, 'code': '0123', 'nonce': token.decode()})
        for bad in (b'', b'ssh', setup.QUERY + b'z' * 32, setup.QUERY + token + b'x'):
            self.assertIsNone(setup.reply(bad, profile, '0123'))

    def test_effective_config_exports_alias_and_real_port_only(self):
        local = SimpleNamespace(returncode=0, stdout=b'hostname 192.0.2.8\nuser operator\nport 2222\nidentityfile private-path\n')
        with patch.object(setup.subprocess, 'run', return_value=local) as cmd:
            profile = setup.desktop_profile('workbench', 'operator')
        self.assertEqual(cmd.call_args.args[0], ['ssh','-G','operator@workbench'])
        self.assertEqual(profile, setup.make_profile('192.0.2.8', 'operator', 2222))

    def test_rejects_invalid_settings_and_unsupported_proxy(self):
        with self.assertRaises(ValueError):
            setup.make_profile('bad host', 'operator')
        with patch.object(setup.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'proxyjump gateway\n')):
            with self.assertRaises(ValueError):
                setup.desktop_profile('workbench', 'operator')

    def test_live_share_replies_to_phone_and_stops(self):
        stopped = threading.Event()
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        listener.bind(('127.0.0.1', 0))
        endpoint = listener.getsockname()
        profile = setup.make_profile('192.0.2.20', 'operator')
        worker = threading.Thread(target=setup.share, args=(profile, '0123', listener, stopped))
        worker.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as phone:
                phone.settimeout(2)
                token = 'a' * 32
                phone.sendto(setup.QUERY + token.encode('ascii'), endpoint)
                payload, _ = phone.recvfrom(4096)
                self.assertEqual(json.loads(payload), {**profile, 'nonce': token, 'code': '0123'})
        finally:
            stopped.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
