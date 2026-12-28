"""Проверка реального обмена Linux RISC-V и FreeBSD через штатный Quickstart."""

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path('/root/blockpost-interop-20261223')
RUN_ID = 'a7-r3-20261227'
SIDE = ROOT / 'support/interop-side-a7-r3-20261227.py'
QUICKSTART = ROOT / 'support/run-a7-r3-20261227.py'
SSH = ['ssh', '-i', str(ROOT / 'id_ed25519'), '-p', '43860', '-o', 'IdentitiesOnly=yes',
       '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
       '-o', f'UserKnownHostsFile={ROOT}/known_hosts', 'root@10.0.2.2']
PORTS = {'tcp': (43870, 43873), 'wss': (43871, 43874), 'quic': (43872, 43875)}


def call(command, *, remote=False, timeout=180):
    actual = [*SSH, shlex.join(map(str, command))] if remote else list(map(str, command))
    result = subprocess.run(actual, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f'Команда завершилась с кодом {result.returncode}: {result.stdout} {result.stderr}')
    return result.stdout.strip()


def side_args(side, transport):
    linux = side == 'linux'
    port = PORTS[transport][1 if linux else 0]
    directory = ROOT / 'sides' / f'{side}-{transport}-{RUN_ID}'
    app = '/root/blockpost-release-a7f825a-20261227/output/build/unix-app' if linux else str(ROOT / 'gateway/app')
    dotnet = '/usr/bin/dotnet' if linux else str(ROOT / 'runtime/dotnet')
    helper = '/root/blockpost-release-a7f825a-20261227/output/native/BlockPost.Quic' if linux else f'{app}/quic/freebsd-x64/BlockPost.Quic'
    sqlite = '/root/blockpost-release-a7f825a-20261227/output/build/sqlite/linux-riscv64/libsqlite3.so.0' if linux else str(ROOT / 'gateway/deploy/freebsd/libsqlite3.so.0')
    return ['python3', str(SIDE), 'start', '--quickstart', str(QUICKSTART), '--directory', str(directory),
            '--dotnet', dotnet, '--application', f'{app}/BlockPost.Gateway.dll', '--helper', helper,
            '--openssl', '/usr/bin/openssl', '--sqlite', sqlite,
            '--certificate', str(ROOT / (side + '-a7-r3-20261227') / 'carrier.pem'), '--private-key', str(ROOT / (side + '-a7-r3-20261227') / 'carrier.key'),
            '--route', f'route-{side}', '--peer-route', 'route-freebsd' if linux else 'route-linux',
            '--peer-port', str(port), '--transport', transport]


def command(side, transport, request):
    socket_path = ROOT / 'sides' / f'{side}-{transport}-{RUN_ID}' / 'control.sock'
    output = call(['python3', SIDE, 'command', '--socket', socket_path,
                   '--request', json.dumps(request)], remote=side == 'freebsd')
    response = json.loads(output)
    if not response['ok']:
        raise RuntimeError(response['error'])
    return response['result']


def start(side, transport):
    args = side_args(side, transport)
    log = ROOT / f'{side}-{transport}-{RUN_ID}.log'
    process = None
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT='1', DOTNET_CLI_TELEMETRY_OPTOUT='1')
    if side == 'linux':
        with log.open('wb') as output:
            process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    else:
        remote = f'DOTNET_ROOT={shlex.quote(str(ROOT / "runtime"))} DOTNET_PROCESSOR_COUNT=1 nohup {shlex.join(args)} >{shlex.quote(str(log))} 2>&1 </dev/null &'
        call(['sh', '-c', remote], remote=True)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError(f'{side} {transport}: процесс завершился: {log.read_text(errors="replace")}')
        try:
            command(side, transport, {'operation': 'pending'})
            return
        except (RuntimeError, subprocess.SubprocessError, OSError):
            time.sleep(3)
    raise RuntimeError(f'{side} {transport}: шлюз не вышел в готовность; журнал {log}')


def verify(transport):
    started = []
    try:
        print(f'START {transport}', flush=True)
        for side in ('linux', 'freebsd'):
            start(side, transport)
            started.append(side)
        for side in started:
            assert command(side, transport, {'operation': 'enable'}).startswith('BLOCKPOST_LEARNING_ACTIVE')
        for side in started:
            assert command(side, transport, {'operation': 'connect', 'expected': 403}) == 'PASS'
        for side in started:
            assert command(side, transport, {'operation': 'disable'}) == 'BLOCKPOST_LEARNING_DISABLED'
        reports = {side: command(side, transport, {'operation': 'fingerprints'}) for side in started}
        for side, peer in (('linux', 'freebsd'), ('freebsd', 'linux')):
            comparison = command(side, transport, {'operation': 'compare', 'report': reports[peer]})
            assert comparison['peerIncomingFingerprint'] == reports[peer]['localIncomingFingerprint']
            assert comparison['peerOutgoingFingerprint'] == reports[peer]['localOutgoingFingerprint']
            assert {entry['expected']['binding']['direction']: entry['status'] for entry in comparison['peers']} == {'incoming': 'matched', 'outgoing': 'matched'}
        for side, peer in (('linux', 'freebsd'), ('freebsd', 'linux')):
            for name in ('localIncomingFingerprint', 'localOutgoingFingerprint'):
                assert command(side, transport, {'operation': 'approve', 'fingerprint': reports[peer][name]}) == 'BLOCKPOST_LEARNING_APPROVED 1'
        for side in started:
            assert command(side, transport, {'operation': 'connect', 'expected': 200}) == 'PASS'
        print(f'PASS {transport}: взаимная сверка, CONNECT, данные и EOF в обе стороны', flush=True)
    finally:
        failures = []
        for side in reversed(started):
            try:
                command(side, transport, {'operation': 'stop'})
            except Exception as error:
                print(f'Ошибка остановки {side}: {error}', file=sys.stderr, flush=True)
                failures.append(side)
        if failures:
            raise RuntimeError(f'Не удалось штатно остановить стороны: {failures}')


if __name__ == '__main__':
    for selected in ('tcp', 'wss', 'quic'):
        verify(selected)
    print('INTEROP_A7_ALL_TRANSPORTS_OK', flush=True)

    import hashlib
    files = {
        'gateway': Path('/root/blockpost-release-a7f825a-20261227/output/build/unix-app/BlockPost.Gateway.dll'),
        'helper': Path('/root/blockpost-release-a7f825a-20261227/output/native/BlockPost.Quic'),
        'quickstart': QUICKSTART, 'sideHarness': SIDE, 'controller': Path(__file__)}
    report = {'status': 'RISC_A7_FREEBSD_X64_TCP_WSS_QUIC_PASSED',
              'sourceRevision': 'a7f825a6dc2f439be24ab96b843c29aa27185858', 'gatewayVersion': '4.0.0', 'testReadinessSeconds': 60,
              'sha256': {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}}
    (ROOT / 'INTEROP-A7-R3-RESULT-20261227.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)
