"""Observe the GUI's current definition from its interactive terminal."""
import json
import os
from pathlib import Path
import subprocess
import sys

from bjvnet.config import load_environment
from bjvnet.runtime import _observe_configuration


def main(definition, target):
    try:
        document = load_environment(Path(definition))
        ip_command = ('ip',)
        if os.geteuid() != 0:
            authentication = subprocess.run(['sudo', '-v'], timeout=100)
            if authentication.returncode:
                return authentication.returncode
            # Keep Python and the user's package imports in the login account.
            ip_command = ('sudo', '-n', '--', 'ip')
        observation = _observe_configuration(document, target, ip_command=ip_command)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'상태 조회 실패: {exc}', file=sys.stderr)
        return 1
    print('BJVNET_STATUS ' + json.dumps({'observation': observation}, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
