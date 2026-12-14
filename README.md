# <img src="src/bjvnet/gui/bjvnet.png" alt="" width="44" height="44" valign="middle"> bjVNet

[![CI](https://github.com/42dot-bongjun-hur/bjvnet/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/42dot-bongjun-hur/bjvnet/actions/workflows/ci.yml?query=branch%3Amain)

**Design virtual networks. Generate portable scripts.**

Linux/WSL2의 **네트워크 설정 생성기와 설정 뷰어**입니다. namespace·veth와 QNX/QEMU TAP 구성을 편집·시각화하고, 대상 프로젝트가 독립 실행할 네트워크 폴더를 생성합니다. 실제 서버·ECU 모델·VM 실행과 통신·시험 판정은 각 프로젝트에서 관리합니다.

[![bjVNet GUI에서 이미 존재하는 namespace와 UP 상태인 veth 포트를 조회한 화면](docs/images/live-status.png)](docs/images/live-status.png)

Linux veth 예제의 자원을 **상태 확인**으로 조회한 실제 GUI 화면입니다. 왼쪽 목록과 구성도에 namespace 존재 여부·포트 UP/DOWN을 표시하고, 오른쪽에는 현재 주소·종류·조회 시각을 표시합니다. 존재 여부와 UP 표시는 소유·통신 성공과 구분합니다. 이미지를 누르면 확대할 수 있습니다.

처음 사용한다면 [사용자 가이드: 설치부터 GUI 편집·TCP/UDP echo·종료까지 따라 하기](docs/user-guide.md)를 참고하세요.

수업이나 시연에서는 [첫 실행 부트캠프: CMD에서 시작해 통신 확인과 종료까지](docs/bootcamp.md)를 사용하세요. 두 터미널의 역할, 단계별 확인 기준, 진행 멘트와 문제 해결을 담았습니다.

```text
GUI에서 편집·저장 → network.sh start → 프로그램 실행·echo 확인 → 프로그램 종료 → network.sh stop
```

## 설치와 실행

버전을 고정해 사용하려면 [1.0.0 소스 배포](https://github.com/42dot-bongjun-hur/bjvnet/releases/tag/v1.0.0)를 받으세요. 예제 실행에는 GUI 설치가 필요 없습니다.

Python 3.10+와 PySide6 Qt Widgets를 사용합니다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[gui]'
.venv/bin/bjvnet-gui
```

기존 checkout을 업데이트한 뒤에도 `.venv/bin/python -m pip install -e '.[gui]'`를 다시 실행해 의존성과 실행 진입점을 갱신하세요. 실행 명령은 그대로입니다.

wheel에는 Linux 앱 메뉴용 `bjvnet.desktop`과 아이콘을 포함합니다. 데스크톱이 설치 위치를 검색하고 `bjvnet-gui`가 PATH에 있다면 앱 메뉴의 **bjVNet**으로 실행할 수 있습니다.

현재 배포 방식은 **GitHub 소스 + 사용자 가상환경 설치**입니다. pip가 사용자의 패키지 저장소에서 PySide6와 의존성을 설치합니다. bjVNet 패키지에는 Qt/PySide6 바이너리를 포함하지 않으며, 이를 묶은 실행 파일·설치 프로그램·컨테이너는 현재 배포하지 않습니다.

## 지원 환경

네트워크 실행 호스트는 **Linux 전용**입니다. Windows에서는 **WSL2 안에 설치하고 WSLg로 GUI를 실행**합니다. 네트워크 준비에는 Linux network namespace·veth/TAP·iproute2가 필요합니다.

| 환경 | 역할과 지원 범위 |
|---|---|
| Linux / WSL2 | GUI와 네트워크 실행 호스트. 현재 실기동·GUI 검증 환경은 WSL2/WSLg |
| Windows 네이티브 / macOS | 네트워크 실행 미지원. GUI 단독 실행도 미검증 |
| QNX | Linux 호스트의 QEMU 게스트 대상. 호스트 TAP·명령 생성 지원, 실제 게스트 부팅·echo는 미검증 |

echo C 소스는 Linux/QNX 공용이며, Linux에서 빌드·통신을 검증했습니다. QNX 호스트에서 GUI나 네트워크 실행기를 제공하는 것은 아닙니다.

## 프로젝트에서 사용

대상 프로젝트는 생성 폴더와 `network.sh start/check/stop`을 사용합니다. 실행 시 bjVNet 설치·GUI 상주·공유 가상환경은 필요하지 않습니다. 서버·ECU 모델·테스트 프로그램의 설정은 프로젝트가 관리합니다. 네트워크 값이 필요한 앱만 실행기에 `endpoints.json`의 해당 값을 연결합니다. **[생성기 역할과 대상 프로젝트 연동 규칙](docs/project-integration.md)**을 연동과 기능 추가의 기준으로 사용합니다.

GUI의 **프로젝트 폴더 만들기…**로 폴더를 선택하면 프로젝트 파일과 보조 폴더가 생깁니다.

Linux만 쓰는 라우팅 프로젝트는 **환경 편집 → 구성 보기·접속 정보 대상 → Linux만**을 선택하면 구성 화면과 접속 정보에 Linux만 표시됩니다. 접속 정보 v3에서는 NIC 이름을 바꿔도 같은 포트 ID로 이름과 IP를 읽을 수 있습니다. QNX 대상의 VM namespace와 TAP·게스트 NIC·QEMU 매핑도 v3에서 제공합니다. [접속 정보 버전과 전환 방법](docs/project-integration.md#설정-파일과-검증-범위)

```text
my-project/
├── environment.json   # 생성기 설정: GUI에서 수정
├── edit-network.sh     # 편집: 이 폴더의 설정을 GUI에서 열기
├── endpoints.json     # 선택적 앱 입력: 자동 생성 접속 정보
├── network.sh         # 자동 생성: 직접 수정하지 않음
├── ENVIRONMENT.md     # 프로젝트 적용 가이드
└── network-support/   # 자동 생성: 설정 검사·필요한 QNX 보조 파일
```

JSON을 편집·저장하면 스크립트와 보조 파일도 갱신됩니다. JSON만 있는 폴더에 저장하거나 다른 폴더에 `environment.json`으로 저장해도 전체 구성을 준비합니다. 기존 프로젝트 가이드와 직접 작성한 파일은 보존합니다. 생성물은 설정값과 ip/iptables 명령을 읽을 수 있는 Bash와 실제 Python·셸 보조 파일입니다. 실행 환경에는 `network.sh`, `endpoints.json`, `network-support/`를 함께 가져갑니다. GUI에서 수정할 환경에는 `environment.json`도 보관합니다.

`./edit-network.sh`로 이 폴더의 설정을 다시 열 수 있습니다. 설치한 GUI가 PATH에 없으면 `BJVNET_GUI`에 GUI 실행 파일 경로를 지정합니다.

`network-support/check.py`는 설정 변경과 호스트 주소 충돌을 검사합니다. Linux/QNX 구성에는 `qnx_vm.py`와 지원하는 NIC의 `guest-network.sh`도 생성합니다. 시작 전에 보조 파일 누락·변경을 확인하며, 실행 당시 스크립트와 보조 파일을 상태 폴더에 보관하므로 재저장 후에도 기존 망을 종료할 수 있습니다.

```sh
./network.sh start linux
./network.sh check linux  # 읽기 전용 준비 확인: 정상 0, 실패 이유와 1
# 별도로 프로그램 실행·통신 확인
./network.sh stop
```

기본 프로젝트는 두 Linux namespace의 veth 연결입니다. [Linux veth 예제](examples/linux-veth/README.md)를 사용하거나 CLI로 생성합니다.

```sh
.venv/bin/bjvnet init --environment /path/to/project/environment.json --with-script
.venv/bin/bjvnet-gui --environment /path/to/project/environment.json
```

## UDP 방송 중계

GUI의 **UDP 방송 중계… → 중계 추가**에서 대상(`linux`/`qnx`), 수신 namespace·인터페이스, 복제할 IPv4 목적지 목록을 지정하고 저장합니다. 빈 namespace는 호스트입니다. 설정은 같은 `environment.json`의 선택적 `udp_relays`에 기록됩니다. 설정하지 않으면 중계를 실행하지 않습니다.

`network.sh start`가 해당 대상의 중계를 함께 시작하고, `stop`이 자신이 만든 중계 프로세스를 먼저 종료합니다. 프로세스 준비에 실패하면 망도 정리합니다. 모든 UDP 포트의 IPv4 방송을 지정한 유니캐스트 주소들로 복제하며, 복제 시 원래 송신 IP·송수신 포트·내용을 사용합니다. 이후 기존 라우팅/NAT 정책이 적용됩니다. 수신 측의 응답 경로는 프로젝트 망에 준비되어 있어야 합니다.

IPv6·멀티캐스트·분할 IPv4 패킷의 재조립은 지원하지 않습니다. Linux pidfd를 지원하는 커널이 필요합니다. [설정 예와 전달 범위](docs/environment-format.md#udp-방송-중계-선택-설정)를 참고하세요.

## 예제와 검증 범위

| 예제 | 구성 | 통신 확인 |
|---|---|---|
| [Linux veth 예제](examples/linux-veth/README.md) | 자유 Linux 그래프: 두 namespace·veth | TCP/UDP echo |
| [Linux/QNX 라우팅 예제](examples/linux-qnx-routed/README.md) | Linux veth / QNX TAP, 상·하위 링크·라우팅·NAT | Linux 상·하위 echo 검증, QNX 게스트는 별도 실행 |

각 예제 폴더에 통신 확인용 `echo.c`와 실행 방법을 함께 넣었습니다. echo 서버는 받은 데이터를 그대로 돌려주고 클라이언트는 원문과 비교합니다. GUI가 생성하는 프로젝트에는 echo 소스가 포함되지 않으며, 필요하면 예제에서 가져와 별도로 빌드·실행합니다.

`NETWORK_READY`는 링크·주소와 필요한 경로·NAT 확인 결과입니다. `ECHO_OK`는 별도 프로그램으로 송수신한 바이트가 일치했다는 결과입니다. 앱·echo 서버·VM은 사용하는 프로젝트에서 실행합니다.

**QNX 게스트** 화면은 Linux 호스트의 TAP과 QEMU 연결을 편집합니다. 프로젝트는 `python3 network-support/qnx_vm.py -- QEMU [옵션…]`으로 준비된 TAP을 자체 QEMU 명령에 연결할 수 있습니다. vmxnet3 구성의 게스트 NIC·IP 설정도 생성합니다. 실제 게스트에 필요한 QNX 이미지·드라이버·SDK와 사용 목적에 맞는 라이선스는 프로젝트에서 준비합니다. 게스트 부팅·NIC·echo 통신은 아직 검증하지 않았습니다. [QNX 실행 계약](docs/project-integration.md#qnx-vm-연결) · [검증 방법과 한계](docs/network-examples.md) · [QNX 라이선스 안내](https://www.qnx.com/company/howtobuy.html)

## GUI 기능

노드·포트·연결선 작성, 이름·IP·QEMU 설정 더블클릭 편집, 박스 이동·크기·접점·꺾임·정렬·확대/축소, JSON 위치 조회를 지원합니다. 배치와 실행 설정은 분리합니다.

하단 **터미널**은 실제 Bash 셸입니다. 필요하면 명령을 직접 입력해 생성물을 점검할 수 있습니다. 프로젝트에서 망의 시작과 종료는 해당 프로젝트 실행기가 `network.sh`를 호출해 수행합니다. `sudo` 비밀번호도 터미널에서 입력하며, **Ctrl+C**로 실행 중인 명령을 중단합니다. **Ctrl+Shift+C/V**로 복사·붙여넣기하고, **별도 창**으로 외부 터미널도 열 수 있습니다. 망을 시작한 쪽이 프로그램을 먼저 종료한 뒤 `network.sh stop`으로 정리합니다. 하단에서 명령이 실행 중이면 먼저 완료하거나 중단해야 GUI를 닫을 수 있습니다.

[![하단 Bash 터미널에서 프로젝트 파일을 확인하는 bjVNet GUI](docs/images/embedded-terminal.png)](docs/images/embedded-terminal.png)

항상 보이는 **상태 확인**으로 실행 전에도 현재 정의의 namespace·NIC·호스트 TAP을 조회할 수 있습니다. 실행 기록 유무와 관계없이 현재 자원을 관측합니다. 자원 부재는 **없음(미생성)**, 권한이나 명령 문제는 **조회 실패**로 표시합니다. 조회 결과는 파일에 저장하지 않고, 조회 시각과 함께 표시합니다. 설정·실행 상태가 바뀌면 다시 조회해야 합니다. 기존 자원을 자동 인수·종료하지 않으며, QNX 게스트 NIC는 호스트 TAP과 별도로 미조회로 표시합니다.

화면 배율은 Qt 기본 동작을 따르며, 기본 글꼴은 10pt입니다. **Ctrl+1**은 구성도 100%, **Ctrl+0**은 화면에 맞춤입니다.

v2는 자유 Linux namespace/veth 그래프입니다. v1은 Linux/QNX 상·하위 고정 네트워크입니다. 임의 라우트·NAT·bridge·TAP·QEMU를 자유 그래프에서 편집하는 기능은 후속 범위입니다. [환경 파일 계약](docs/environment-format.md)을 참고하세요.

## 코드 구성과 검사

Python의 `src` 구조를 사용합니다. 설치할 코드는 `src/bjvnet/`에 모으고 GUI는 같은 패키지의 `gui/`에 둡니다. 환경 정의·모델·명령 계획·스크립트 생성·네트워크 수명 관리를 공통으로 사용하며 특정 응용 프로토콜이나 서버 빌드에는 의존하지 않습니다.

```text
bjvnet/
├── src/bjvnet/         # 설치되는 Python 패키지·CLI·템플릿
│   └── gui/           # Qt GUI·편집기·구성도·Bash 터미널
├── tests/             # 일반 회귀 검사와 테스트 자료
├── scripts/           # 별도 실기동 검사
├── examples/          # 각 예제에 설정·스크립트·가이드·echo.c
│   ├── linux-veth/    # 두 Linux namespace의 veth 직접 연결
│   └── linux-qnx-routed/ # Linux/QNX 상·하위 망, 라우팅·NAT
├── docs/              # 사용자 가이드·계약·검증 범위·화면
└── .github/workflows/ # GitHub Actions CI
```

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -q
QT_QPA_PLATFORM=wayland .venv/bin/python -m unittest discover -s tests -p '*gui.py' -q
.venv/bin/python scripts/check_network_scripts.py
.venv/bin/python scripts/check_network.py
```

회귀 검사는 실제 시험망을 자동 시작하지 않습니다. 별도 실기동 검사는 독립 user/net/mount/PID namespace에서 GUI 저장·망 기동·TCP/UDP echo·설정 불일치 거절·실패 정리·정상 종료를 확인합니다. `cc`, iproute2, iptables 등 검사 도구가 필요합니다. 결과는 `build/`에 기록하며 호스트 기본 망이나 외부 프로젝트는 수정하지 않습니다.

## 기여와 보안 신고

버그 제보·기능 제안·PR 방법과 개발환경·검사 명령은 [기여 안내](CONTRIBUTING.md)에 정리했습니다. 기본 CI는 PR과 `main` 푸시에서 Linux/Python 3.10 일반 회귀 검사와 패키지 빌드를 수행합니다. 실제 시험망 검사는 별도로 실행하며 패키지는 자동 배포하지 않습니다.

[작은 공개 프로젝트의 CI/CD와 첫 기여](docs/open-source-project.md)는 현재 자동 검사가 사용자에게 주는 도움, 향후 릴리스의 역할, 이 저장소의 구성과 첫 기여 방법을 설명합니다.

취약점은 공개 Issue 대신 [보안 정책](SECURITY.md)의 비공개 신고 경로를 사용해 주세요.

## 라이선스와 의존성

bjVNet의 소스·예제·문서는 [MIT License](LICENSE)로 제공합니다. 코드의 복사본이나 상당 부분을 재배포할 때 저작권·라이선스 고지를 유지하세요. 생성되는 `network.sh`에도 bjVNet 코드의 MIT 고지가 포함됩니다.

PySide6·Shiboken6·Qt 등 외부 의존성에는 각자의 라이선스가 적용됩니다. 현재 GUI는 LGPLv3 옵션으로 사용하며, 사용자 환경에서 별도로 설치합니다. 이 방식도 의존성의 라이선스 조건을 없애지는 않습니다. Qt 등을 함께 묶어 배포하려면 고지·대응 소스 제공·라이브러리 교체 가능성 등을 실제 배포물 기준으로 검토해야 합니다. 배포 방침, 의존성 정보와 라이선스 원문은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 정리했습니다.
