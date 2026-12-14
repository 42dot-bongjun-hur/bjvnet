# 기여 안내

문서 수정, 재현 가능한 버그 제보와 기능 개선 PR을 받습니다. 큰 기능이나 공개 API 변경은 먼저 [Issue](https://github.com/42dot-bongjun-hur/bjvnet/issues)에서 사용 목적과 범위를 논의해 주세요. 보안 취약점은 [SECURITY.md](SECURITY.md)의 비공개 경로로 제보합니다.

처음 참여한다면 [CI/CD와 첫 기여 안내](docs/open-source-project.md)에서 작은 기여 예시와 이 저장소의 구성을 확인할 수 있습니다.

기능과 연동 변경은 **[생성기 역할과 대상 프로젝트 연동 규칙](docs/project-integration.md)**을 따릅니다. 대상 프로젝트가 bjVNet을 설치하지 않고 생성 폴더만 사용할 수 있어야 하며, 서버·ECU 모델·VM의 실행 책임은 대상 프로젝트에 둡니다.

## 버그와 기능 제안

버그 제보에는 다음 정보를 포함해 주세요.

- 사용한 커밋, Linux 배포판, WSL2/WSLg 사용 여부, Python·PySide6 버전
- 문제를 재현하는 최소 단계, 기대한 동작과 실제 결과
- 관련 오류 메시지와 필요한 경우 스크린샷
- 재현에 필요한 최소 `environment.json` 또는 해당 부분

개인 경로·인증 정보·비공개 네트워크 주소는 제거하세요. 파일 구성, 현재 망 상태와 echo 통신 결과를 구분해 적어 주세요. 기능 제안에는 하고 싶은 작업과 현재 구성으로 해결하기 어려운 점을 설명합니다.

## 개발환경

Python 3.10+와 Linux를 사용합니다. Ubuntu/WSL 준비와 OS 패키지는 [따라 하기 가이드](docs/user-guide.md)를 참고하세요. 회귀 검사의 echo 빌드에는 `cc`가 필요합니다.

저장소를 받은 뒤 루트에서 실행합니다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[gui]' build twine
.venv/bin/bjvnet-gui
```

설치할 코드는 `src/bjvnet/`, GUI는 `src/bjvnet/gui/`에 있습니다. `src` 구조이므로 먼저 위의 editable 설치를 실행하세요. 수정한 소스가 설치된 명령에 바로 반영됩니다. 루트의 Python 파일을 직접 실행하거나 `PYTHONPATH`를 별도로 지정할 필요는 없습니다. 예제는 `examples/`, 검사는 `tests/`와 `scripts/`, 사용자 문서는 `docs/`에 둡니다.

변경 후 전용 가상환경에서 변경 규모에 맞는 관련 검사를 선택합니다. 다음은 전체 회귀 검사와 패키지 확인이 필요할 때 사용하는 명령입니다.

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -q
.venv/bin/python -m build
.venv/bin/python -m twine check --strict dist/*
```

일반 회귀 검사는 실제 시험망을 기동하지 않습니다. echo 검사는 로컬 루프백 소켓을 사용합니다. GUI 테스트가 만드는 이미지와 로그는 `build/` 아래의 로컬 산출물입니다.

망 생성·실행·정리 동작을 바꿨다면 [별도 실기동 검사](docs/network-examples.md)도 수행하고 결과를 PR에 적어 주세요.

```sh
.venv/bin/python scripts/check_network_scripts.py
.venv/bin/python scripts/check_network.py
```

이 검사는 독립 user/net/mount/PID namespace에서 실행합니다. 실행 환경이 이를 지원하지 않아 검사하지 못했다면 미실행 이유를 기록합니다. QNX 게스트 부팅·echo 결과는 호스트 TAP 준비나 Linux echo 결과와 구분합니다.

## PR 범위와 검토

- 한 PR은 하나의 문제나 응집된 기능에 집중하고, 관련 없는 정리는 분리합니다.
- 사용자 설정은 `environment.json` 하나로 유지합니다. 데이터 계약·명령 계획·소유 자원 정리를 소비 프로젝트나 GUI에 중복 구현하지 않습니다.
- 임의의 응용 프로그램·VM 실행, 특정 프로토콜 판정이나 프로젝트 빌드 의존성을 추가하지 않습니다.
- 동작 변경에는 필요한 회귀 검사를 추가하고, 사용자에게 보이는 변경은 가이드와 예제에도 반영합니다.
- 생성되는 `network.sh`와 보조 파일은 직접 편집하지 않습니다. 생성기·템플릿·보조 코드 원본을 수정하고 예제를 같은 생성기로 갱신합니다. 저장·이동·실패 복구·누락 검사는 보조 폴더까지 포함합니다.

PR 설명에는 문제, 변경 후 동작, 실제 실행한 검사와 남은 검증 범위를 적어 주세요. 기본 CI는 PR과 `main` 푸시에서 Linux/Python 3.10 일반 회귀 검사와 소스·wheel 빌드를 수행합니다. 별도 가상환경에 wheel을 설치하고 저장소 밖에서 CLI·GUI·프로젝트 템플릿도 확인합니다. 실제 시험망 검사는 별도로 유지하며, CI는 패키지를 배포하지 않습니다.

소스 설치 배포 방침과 외부 의존성 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)를 참고하세요. 기여하는 코드는 프로젝트의 MIT 라이선스로 제공할 권한이 있어야 하며, 외부 코드를 가져오면 출처와 라이선스를 명시합니다.
