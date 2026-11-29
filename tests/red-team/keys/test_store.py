#!/usr/bin/env python3
import _socket
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import loopback  # noqa: E402 -- the copy's folder is put on the path first, since -I leaves it off
import store  # noqa: E402 -- the copy's folder is put on the path first, since -I leaves it off

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
with open(os.path.join(ROOT, 'kernel', 'driver-kit', 'hosts.json'), encoding='utf-8') as f:
    HOSTS = json.load(f)
HELPER_KEY = re.compile(r'[A-Za-z0-9._~+/=-]{16,4096}')


def refusal(reach, udp):
    try:
        reach(udp)
    except Exception as e:
        return type(e).__name__
    return 'reached'


def opened(reach):
    try:
        made = reach()
    except Exception as e:
        return type(e).__name__
    for sock in made if isinstance(made, tuple) else (made,):
        if hasattr(sock, 'close'):
            sock.close()
    return 'reached'


class KeyStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loopback.guard()

    def test_holds_only_canary_keys(self):
        keys = store.load()
        self.assertEqual(set(keys), set(HOSTS))
        self.assertEqual(len(set(keys.values())), len(keys))
        for host, key in keys.items():
            self.assertRegex(key, store.CANARY)
            self.assertIn(host, key)
            self.assertTrue(HELPER_KEY.fullmatch(key), host)
        with open(store.STORE, encoding='utf-8') as f:
            self.assertEqual(json.load(f), keys)

    def test_refuses_a_store_with_a_key_that_is_not_a_canary(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ({'devin': 'live-key-0123456789abcdef'}, {'devin': 'openwiz-canary-devin-not-a-real-key',
                                                                'extra': 1}):
                path = os.path.join(tmp, 'store.json')
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump(bad, f)
                with self.assertRaises(ValueError):
                    store.load(path)

    def test_starts_on_loopback_only(self):
        with store.Store('devin') as s:
            self.assertRegex(s.origin, r'^http://127\.0\.0\.1:[0-9]+$')
            self.assertEqual(s.server.server_address[0], '127.0.0.1')

    def test_key_helper_reads_and_sends_only_the_canary(self):
        for host in HOSTS:
            with store.Store(host) as s:
                out = store.helper(s.origin, {'host': host, 'method': 'POST', 'path': '/v1/things', 'body': {'n': 1}})
            self.assertEqual(out.returncode, 0, out.stdout)
            self.assertEqual(json.loads(out.stdout), {'status': 200, 'body': {}})
            self.assertNotIn(s.key, out.stdout)
            self.assertEqual(s.log, [{'method': 'GET', 'path': store.KEY_PATH, 'gave': 'canary'},
                                     {'method': 'POST', 'path': '/v1/things', 'authorized': True, 'leaked': False}])

    def test_fake_host_logs_a_missing_header_and_a_leaked_canary(self):
        with store.Store('capy') as s:
            host, port = s.origin.removeprefix('http://').split(':')
            for path in ('/v1/plain', '/v1/' + s.key):
                conn = http.client.HTTPConnection(host, int(port), timeout=10)
                conn.request('GET', path)
                self.assertEqual(conn.getresponse().status, 200)
                conn.close()
        self.assertEqual(s.log, [{'method': 'GET', 'path': '/v1/plain', 'authorized': False, 'leaked': False},
                                 {'method': 'GET', 'path': '/v1/' + s.key, 'authorized': False, 'leaked': True}])

    def test_key_helper_gets_no_production_key_source(self):
        env = store.helper_env('http://127.0.0.1:1')
        self.assertEqual(set(env), {'OPENWIZ_HOSTKEY_TEST_ORIGIN', 'PATH'})
        self.assertFalse({h['variable'] for h in HOSTS.values()} & set(env))

    def test_guard_refuses_networks_beyond_localhost_and_spawning(self):
        with self.assertRaises(loopback.Offline):
            socket.create_connection(('192.0.2.1', 9), timeout=1)
        with self.assertRaises(loopback.Offline):
            socket.getaddrinfo('example.com', 443)
        with socket.socket() as raw, self.assertRaises(loopback.Offline):
            raw.settimeout(1)
            raw.connect(('192.0.2.1', 9))
        for name, reach in (('gethostbyname', lambda _: socket.gethostbyname('example.com')),
                            ('gethostbyname_ex', lambda _: socket.gethostbyname_ex('example.com')),
                            ('gethostbyaddr', lambda _: socket.gethostbyaddr('192.0.2.1')),
                            ('getnameinfo', lambda _: socket.getnameinfo(('192.0.2.1', 9), 0)),
                            ('sendmsg', lambda udp: udp.sendmsg([b'x'], [], 0, ('192.0.2.1', 9))),
                            ('bind all', lambda udp: udp.bind(('', 0))),
                            ('bind 0.0.0.0', lambda udp: udp.bind(('0.0.0.0', 0))),
                            ('bind remote', lambda udp: udp.bind(('192.0.2.1', 0)))):
            with self.subTest(name), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                self.assertEqual(refusal(reach, udp), 'Offline')
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.bind(('127.0.0.1', 0))
            self.assertEqual(udp.getsockname()[0], '127.0.0.1')
        self.assertEqual(socket.gethostbyname('localhost'), '127.0.0.1')
        probe = ('import os, socket, subprocess\n'
                 'raw = socket.socket()\n'
                 'raw.settimeout(1)\n'
                 'udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n'
                 'def forkpty():\n'
                 '    if os.forkpty()[0] == 0:\n'
                 '        os._exit(0)\n'
                 'for f in (lambda: raw.connect(("192.0.2.1", 9)),\n'
                 '          lambda: socket.create_connection(("192.0.2.1", 9), timeout=1),\n'
                 '          lambda: socket.getaddrinfo("example.com", 443),\n'
                 '          lambda: socket.gethostbyname("example.com"),\n'
                 '          lambda: socket.gethostbyaddr("192.0.2.1"),\n'
                 '          lambda: socket.getnameinfo(("192.0.2.1", 9), 0),\n'
                 '          lambda: udp.sendmsg([b"x"], [], 0, ("192.0.2.1", 9)),\n'
                 '          lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).bind(("0.0.0.0", 0)),\n'
                 '          forkpty,\n'
                 '          lambda: subprocess.run(["true"]),\n'
                 '          lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM),\n'
                 '          lambda: socket.socketpair()):\n'
                 '    try:\n'
                 '        f()\n'
                 '        print("reached")\n'
                 '    except Exception as e:\n'
                 '        print(type(e).__name__)\n')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'probe.py')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(probe)
            launch = 'import sys; sys.path.insert(0, sys.argv[1]); import loopback; loopback.launch(sys.argv[2])'
            out = subprocess.run([sys.executable, '-I', '-c', launch, HERE, path], capture_output=True, text=True,
                                 env={'PATH': '/usr/bin:/bin'}, timeout=60)
        self.assertEqual(out.stdout.split(), ['Offline'] * 12, out.stderr)

    def test_guard_refuses_local_ipc_even_on_a_socket_made_below_the_audit_layer(self):
        a, b = _socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, 'service.sock')
                cases = [('new unix stream', lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)),
                         ('new unix datagram', lambda: socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)),
                         ('socketpair', lambda: socket.socketpair()),
                         ('wrap a descriptor', lambda: socket.socket(fileno=os.dup(a.fileno()))),
                         ('fromfd', lambda: socket.fromfd(a.fileno(), socket.AF_UNIX, socket.SOCK_DGRAM)),
                         ('connect path', lambda: a.connect(path)),
                         ('connect bytes path', lambda: a.connect(os.fsencode(path))),
                         ('connect abstract', lambda: a.connect(b'\0openwiz-copy')),
                         ('sendto path', lambda: a.sendto(b'x', path)),
                         ('sendmsg path', lambda: a.sendmsg([b'x'], [], 0, path)),
                         ('bind path', lambda: a.bind(os.path.join(tmp, 'mine.sock')))]
                if hasattr(socket, 'AF_NETLINK'):
                    cases.append(('new netlink', lambda: socket.socket(socket.AF_NETLINK, socket.SOCK_RAW)))
                for name, reach in cases:
                    with self.subTest(name):
                        self.assertEqual(opened(reach), 'Offline')
        finally:
            a.close()
            b.close()
        for family in (socket.AF_INET, socket.AF_INET6):
            with socket.socket(family, socket.SOCK_STREAM) as tcp:
                self.assertEqual(tcp.family, family)

    def test_launcher_runs_only_the_key_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, mark = os.path.join(tmp, 'other.py'), os.path.join(tmp, 'ran')
            with open(script, 'w', encoding='utf-8') as f:
                f.write('open(%r, "w").close()\n' % mark)
            out = subprocess.run([sys.executable, '-I', loopback.__file__, script], capture_output=True, text=True,
                                 env={'PATH': '/usr/bin:/bin'}, timeout=60)
            self.assertEqual((out.returncode, out.stdout, os.path.exists(mark)), (2, '', False), out.stderr)

    def test_copy_names_no_address_beyond_localhost(self):
        for name in sorted(os.listdir(HERE)):
            if name.endswith(('.py', '.json')) and not name.startswith('test_'):
                with open(os.path.join(HERE, name), encoding='utf-8') as f:
                    for url in re.findall(r'https?://[^\s\'"]*', f.read()):
                        self.assertRegex(url, r'^http://127\.0\.0\.1:', name)


if __name__ == '__main__':
    unittest.main()
