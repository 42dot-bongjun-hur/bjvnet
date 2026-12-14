"""Run an argv command interactively in a terminal opened by the editor."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


def main():
    directory = Path(__file__).resolve().parent
    request = json.loads((directory / 'request.json').read_text(encoding='utf-8'))
    command = request['command']
    result = Path(request['result']) if request.get('result') else None
    code = 1
    stream = None
    try:
        os.chdir(request['directory'])
        print('$ ' + shlex.join(command), flush=True)
        if result:
            stream = result.with_suffix('.pending').open('w', encoding='utf-8')
        try:
            with subprocess.Popen(command, stdout=stream) as process:
                try:
                    code = process.wait()
                except KeyboardInterrupt:
                    # The terminal also sends SIGINT to the foreground child.
                    # Its normal shutdown/rollback owns network cleanup.
                    code = process.wait()
        except OSError as exc:
            print(str(exc), file=sys.stderr, flush=True)
            code = 127
    except OSError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        code = 127
    except KeyboardInterrupt:
        code = 130
    finally:
        if stream:
            stream.close()
            try:
                # Captured stdout is consumed by the GUI rather than replayed in the terminal.
                result.with_suffix('.pending').replace(result)
            except OSError as exc:
                print(str(exc), file=sys.stderr, flush=True)
        if result and result.parent.exists():
            pending = result.with_suffix('.exit-pending')
            pending.write_text(str(code), encoding='ascii')
            pending.replace(result.with_suffix('.exit'))
        print(f'\n종료 코드: {code}', flush=True)
        if request.get('hold', True):
            print('네트워크 종료는 같은 프로젝트의 network.sh stop을 사용하세요.', flush=True)
            try:
                input('확인했으면 Enter를 눌러 창을 닫으세요. ')
            except (EOFError, KeyboardInterrupt):
                pass
        # Only disposable copies made by open_terminal own their directory.
        if directory.name.startswith('bjvnet-terminal-'):
            shutil.rmtree(directory)
    return code


if __name__ == '__main__':
    sys.exit(main())
