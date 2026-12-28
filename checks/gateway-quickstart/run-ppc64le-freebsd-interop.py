"""Run unchanged accepted interop cases with PowerPC fixture/path bindings."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import traceback

root=Path('/var/tmp/bpi-r22')
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
os.umask(0o077)
os.environ.update(DOTNET_ROOT='/opt/blockpost-dotnet/10.0.16',DOTNET_PROCESSOR_COUNT='1',
                  DOTNET_CLI_TELEMETRY_OPTOUT='1',TMPDIR=str(root/'tmp'))
os.environ.pop('MONO_ENV_OPTIONS',None)
# Ревизия и идентификатор прогона задаются вызывающей стороной; протокол не меняется.
parser=argparse.ArgumentParser()
parser.add_argument('--source-revision',required=True)
parser.add_argument('--run-id',required=True)
arguments=parser.parse_args()
if not re.fullmatch(r'[0-9a-f]{40}',arguments.source_revision):
    raise SystemExit('--source-revision must be 40 lowercase hex characters')
if not re.fullmatch(r'[A-Za-z0-9_-]{1,24}',arguments.run_id):
    raise SystemExit('--run-id must be 1..24 ASCII letters, digits, underscore or hyphen')
source_revision=arguments.source_revision
run_id=arguments.run_id
original=root/'support/controller-original-r3.py'
spec=importlib.util.spec_from_file_location('accepted_interop_controller',original)
suite=importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)
suite.ROOT=root
suite.RUN_ID=run_id
suite.SIDE=root/'support/side-r30.py'
suite.QUICKSTART=root/'support/quickstart-existing-60s.py'
suite.SSH=['ssh','-i',str(root/'id_ed25519'),'-p','43860','-o','IdentitiesOnly=yes',
           '-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
           '-o','UserKnownHostsFile='+str(root/'known_hosts'),'root@10.0.2.2']

def bound_side_args(side,transport):
    linux=side=='linux'
    direct=transport=='quic'
    app=root/'gateway/app'
    helper=app/'quic'/('linux-ppc64le' if linux else 'freebsd-x64')/'BlockPost.Quic'
    sqlite=app/'libsqlite3.so.0' if linux else Path('/root/blockpost-interop-20261223/gateway/deploy/freebsd/libsqlite3.so.0')
    directory=root/'sides'/f'{side}-{transport}-{suite.RUN_ID}'
    dotnet=Path('/opt/blockpost-dotnet/10.0.16/dotnet') if linux else root/'runtime/dotnet'
    peer_host=('10.0.3.16' if linux else '10.0.3.15') if direct else '10.0.2.2'
    peer_port=19003 if direct else suite.PORTS[transport][1 if linux else 0]
    certificate_directory=root/(side+('-'+run_id if direct else '-p-r22'))
    return ['python3',str(suite.SIDE),'start','--quickstart',str(suite.QUICKSTART),
        '--directory',str(directory),'--dotnet',str(dotnet),
        '--application',str(app/'BlockPost.Gateway.dll'),'--helper',str(helper),
        '--openssl','/usr/bin/openssl','--sqlite',str(sqlite),
        '--certificate',str(certificate_directory/'carrier.pem'),
        '--private-key',str(certificate_directory/'carrier.key'),
        '--route','route-'+side,'--peer-route','route-freebsd' if linux else 'route-linux',
        '--peer-host',peer_host,'--peer-port',str(peer_port),'--transport',transport]

suite.side_args=bound_side_args
report={'status':'RUNNING_EXISTING_FREEBSD_X64_INTEROP_CASES','sourceRevision':source_revision,
        'runtimeRevision':'72a8a42daf48641706d57a83cb7c1b6f5e2eb8fe','target':'linux-ppc64le',
        'peer':'FreeBSD15.1 x64','testCasesChanged':False,'testReadinessSeconds':60,
        'protocolTimeoutsChanged':False,'quicNetwork':'isolated point-to-point NIC; exact peer /32',
        'linuxRuntimePrefix':'/opt/blockpost-dotnet/10.0.16','transports':[]}
def save():
    (root/'RESULT-R30.json').write_text(json.dumps(report,indent=2)+'\n')
try:
    save()
    # Точная строка source=<revision> в --version Linux helper до протокольных случаев.
    linux_helper=root/'gateway/app/quic/linux-ppc64le/BlockPost.Quic'
    linux_helper_version=subprocess.check_output([str(linux_helper),'--version'],text=True)
    if f'source={source_revision}' not in linux_helper_version.splitlines():
        raise AssertionError('Linux helper --version is missing the exact source=<revision> line')
    report['linuxHelperVersion']=linux_helper_version
    save()
    for transport in ('tcp','wss','quic'):
        suite.verify(transport)
        report['transports'].append({'transport':transport,'status':'PASS'})
        save()
    report.update(status='POWER_LINUX_FREEBSD_X64_TCP_WSS_QUIC_PASSED',
        inputs={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (original,suite.SIDE,suite.QUICKSTART,Path(__file__))})
    save()
    print(json.dumps(report),flush=True)
except Exception:
    report.update(status='FAILED',error=traceback.format_exc())
    save()
    raise
