"""A process-only lifecycle fixture. Never creates network resources."""
import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument('action')
parser.add_argument('--environment')
parser.add_argument('--target')
parser.add_argument('--state-dir', type=Path)
parser.add_argument('--expected-sha256')
parser.add_argument('--events', action='store_true')
parser.add_argument('--record-environment', action='store_true')
args = parser.parse_args()
args.state_dir.mkdir(parents=True, exist_ok=True)
record = args.state_dir / 'fixture-pid'
if args.action == 'start':
    stopping = False
    def stop(signum, frame):
        global stopping
        stopping = True
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    record.write_text(str(os.getpid()))
    if args.record_environment:
        from bjvnet.runtime import _identity
        run = args.state_dir / ('run-fixture-' + str(os.getpid()))
        run.mkdir()
        (run / 'environment.json').write_bytes(Path(args.environment).read_bytes())
        (run / 'owner-token').write_text(os.environ['BJVNET_OWNER_TOKEN'])
        (args.state_dir / 'current-run').write_text(str(run))
        (args.state_dir / 'supervisor.json').write_text(json.dumps({
            'pid': os.getpid(), 'identity': _identity(os.getpid()), 'environment': str(run / 'environment.json'),
            'project_root': os.environ['BJVNET_PROJECT_ROOT'], 'target': args.target,
            'owner_token': os.environ['BJVNET_OWNER_TOKEN']}))
    print('BJVNET_RUN ' + json.dumps({'pid': os.getpid(), 'target': args.target}), flush=True)
    print('프로세스 검사 · 시험망 기동 없음', flush=True)
    while not stopping:
        time.sleep(.01)
    record.unlink(missing_ok=True)
    if args.record_environment:
        (args.state_dir / 'supervisor.json').unlink(missing_ok=True)
    print('STOPPED exit=0', flush=True)
elif args.action == 'stop':
    if (args.state_dir / 'deny-stop').exists():
        print('소유 자원 종료 거부 (fixture)', flush=True)
        sys.exit(1)
    try:
        os.kill(int(record.read_text()), signal.SIGINT)
    except ProcessLookupError:
        record.unlink(missing_ok=True)
    deadline = time.monotonic() + 3
    while record.exists() and time.monotonic() < deadline:
        time.sleep(.01)
    sys.exit(1 if record.exists() else 0)
elif args.action == 'status':
    print('과거 기록: READY initialization complete: (현재 준비 상태의 근거 아님)', flush=True)
