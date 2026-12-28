"""Управление одной стороной межсерверной проверки штатным Quickstart."""

import argparse
import importlib.util
import ipaddress
import json
import os
import shutil
import socket
import socketserver
import threading
from pathlib import Path
from types import SimpleNamespace


def load_quickstart(path):
    spec = importlib.util.spec_from_file_location('blockpost_quickstart', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_server(args):
    peer_host = str(ipaddress.IPv4Address(args.peer_host))
    quickstart = load_quickstart(args.quickstart)
    directory = Path(args.directory)
    control = directory / 'control.sock'
    if directory.exists():
        raise RuntimeError(f'Тестовый каталог уже существует: {directory}')
    directory.parent.mkdir(parents=True, exist_ok=True)

    # Сертификаты созданы отдельно штатным OpenSSL и передаются только тестовым ВМ.
    def copy_certificate(_args, certificate, private_key, host=None):
        shutil.copyfile(args.certificate, certificate)
        shutil.copyfile(args.private_key, private_key)
        private_key.chmod(0o400)

    quickstart.create_carrier_certificate = copy_certificate

    class Gateway(quickstart.Gateway):
        def configure_direct(self, *, also_tcp=False):
            config = dict(self.tls)
            if self.use_wss:
                config['wssAddress'] = f'0.0.0.0:{self.wss}'
            elif self.use_quic:
                config['quicAddress'] = f'0.0.0.0:{self.direct}'
            else:
                config['tcpAddress'] = f'0.0.0.0:{self.direct}'
            quickstart.write_json(self.directory / 'direct.json', config)

    options = SimpleNamespace(dotnet=args.dotnet, application=args.application,
                              helper=args.helper, openssl=args.openssl, sqlite=args.sqlite,
                              quic=args.transport == 'quic', wss=args.transport == 'wss')
    direct = 19003 if options.quic else 19001
    with quickstart.Backend() as backend:
        gateway = Gateway(directory, options, backend, args.route, (19004, direct, 19002))
        peer_authority = f'{args.peer_route}.example:443'
        key = 'quic' if options.quic else 'wss' if options.wss else 'tcp'
        scheme = 'quic' if options.quic else 'wss' if options.wss else 'tls'
        suffix = '/blockpost/v1/tunnel' if options.wss else ''
        route = {'authority': peer_authority, 'route': args.peer_route,
                 key: f'{scheme}://{peer_host}:{args.peer_port}{suffix}', 'allowLearning': True}
        quickstart.write_json(directory / 'outbound.json', {'listenPort': gateway.proxy, 'routes': [route]})
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    request = json.loads(self.rfile.readline())
                    operation = request['operation']
                    if operation == 'enable':
                        result = gateway.call('learning', 'enable', '10m', '--from', f'{args.peer_host}/32')
                    elif operation == 'disable':
                        result = gateway.call('learning', 'disable')
                    elif operation == 'fingerprints':
                        result = gateway.report()
                    elif operation == 'pending':
                        result = gateway.pending()
                    elif operation == 'compare':
                        path = directory / 'peer-fingerprints.json'
                        quickstart.write_json(path, request['report'])
                        result = json.loads(gateway.call('learning', 'compare', path))
                    elif operation == 'approve':
                        result = gateway.call('learning', 'approve', request['fingerprint'])
                    elif operation == 'connect':
                        quickstart.connect(gateway, peer_authority, request['expected'])
                        result = 'PASS'
                    elif operation == 'stop':
                        gateway.stop()
                        result = 'STOPPING'
                        threading.Thread(target=self.server.shutdown, daemon=True).start()
                    else:
                        raise ValueError(f'Неизвестная операция: {operation}')
                    response = {'ok': True, 'result': result}
                except Exception as error:
                    response = {'ok': False, 'error': repr(error)}
                self.wfile.write((json.dumps(response) + '\n').encode())

        try:
            gateway.start()
            with socketserver.UnixStreamServer(str(control), Handler) as server:
                os.chmod(control, 0o600)
                print('INTEROP_SIDE_READY', flush=True)
                server.serve_forever()
        finally:
            gateway.stop()


def send_command(args):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(180)
        sock.connect(args.socket)
        stream = sock.makefile('rwb')
        stream.write((args.request + '\n').encode())
        stream.flush()
        response = json.loads(stream.readline())
    print(json.dumps(response))
    if not response['ok']:
        raise SystemExit(1)


parser = argparse.ArgumentParser()
subparsers = parser.add_subparsers(dest='mode', required=True)
start = subparsers.add_parser('start')
for name in ('quickstart', 'directory', 'dotnet', 'application', 'helper', 'openssl', 'sqlite',
             'certificate', 'private-key', 'route', 'peer-route'):
    start.add_argument('--' + name, required=True)
start.add_argument('--peer-host', default='10.0.2.2')
start.add_argument('--peer-port', type=int, required=True)
start.add_argument('--transport', choices=('tcp', 'wss', 'quic'), required=True)
command = subparsers.add_parser('command')
command.add_argument('--socket', required=True)
command.add_argument('--request', required=True)
arguments = parser.parse_args()
run_server(arguments) if arguments.mode == 'start' else send_command(arguments)
