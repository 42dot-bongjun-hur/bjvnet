# bjVNet 따라 하기

두 Linux 노드를 GUI로 구성하고, TCP/UDP echo로 통신을 확인하는 안내입니다. 처음에는 기본 예제로 시작하고, 마지막에는 빈 화면에서 같은 망을 직접 그립니다.

진행자와 함께 처음 실행한다면 [CMD 두 창으로 따라 하는 부트캠프](bootcamp.md)를 먼저 사용하세요. 이 가이드는 설치 세부 사항과 주소 변경·직접 그리기까지 이어지는 확장 실습을 제공합니다.

```text
Node A                                      Node B
namespace: bjvnet-net-a                      namespace: bjvnet-net-b
net0 · 198.18.0.1/30 ──────── veth ──────── net0 · 198.18.0.2/30
echo 클라이언트                               echo 서버 · TCP/UDP 7000
```

## 1. Linux 실행 환경 준비하기

Linux 데스크톱 또는 WSL2/WSLg가 준비된 Windows에서 진행합니다. 아래 설치 명령은 Ubuntu 기준입니다. Windows에서는 별도 표시가 있는 PowerShell 명령을 제외하고 **Ubuntu 터미널**에 입력합니다.

WSL이 없다면 관리자 PowerShell에서 다음 명령을 실행하고 재부팅한 뒤, Ubuntu의 Linux 사용자와 비밀번호를 만듭니다.

```powershell
wsl --install
```

이미 설치했다면 PowerShell에서 배포판의 `VERSION`이 `2`인지 확인합니다.

```powershell
wsl --list --verbose
```

설치와 GUI 지원 조건은 Microsoft의 [WSL 설치](https://learn.microsoft.com/en-us/windows/wsl/install), [WSLg GUI 실행 안내](https://learn.microsoft.com/en-us/windows/wsl/tutorials/gui-apps)를 참고하세요.

Ubuntu 터미널에서 필요한 도구를 설치합니다.

```sh
sudo apt update
sudo apt install -y git python3 python3-venv iproute2 iptables util-linux build-essential \
  libegl1 libopengl0 libxkbcommon0 libxcb-cursor0
python3 --version
```

Python은 3.10 이상이어야 합니다. `build-essential`은 예제 echo 프로그램을 컴파일할 때 사용합니다. `sudo`가 묻는 비밀번호는 Linux 사용자 비밀번호입니다.

## 2. bjVNet 설치하고 열기

아래에서는 저장소를 `~/bootcamp/bjvnet`에 받습니다. 이미 다른 위치에 받았다면 이후 `cd ~/bootcamp/bjvnet`을 실제 저장소 위치로 바꾸세요.

```sh
mkdir -p ~/bootcamp
cd ~/bootcamp
git clone https://github.com/42dot-bongjun-hur/bjvnet.git
cd bjvnet
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[gui]'
mkdir -p build/first-network
.venv/bin/bjvnet-gui
```

SSH 인증을 사용한다면 clone 주소를 `git@github.com:42dot-bongjun-hur/bjvnet.git`으로 바꿀 수 있습니다.

이미 받은 소스를 업데이트했다면 저장소 루트에서 `.venv/bin/python -m pip install -e '.[gui]'`를 다시 실행합니다. 의존성과 실행 진입점을 갱신한 뒤 같은 `.venv/bin/bjvnet-gui` 명령으로 엽니다.

bjVNet은 소스로 배포하며, 위 명령으로 사용자 가상환경에 PySide6와 의존성을 별도 설치합니다. Qt/PySide6를 묶은 실행 파일이나 설치 프로그램은 현재 제공하지 않습니다. bjVNet 코드에는 [MIT 라이선스](../LICENSE), 의존성에는 각자의 라이선스가 적용됩니다. 자세한 배포 방침은 [의존성 고지](../THIRD_PARTY_NOTICES.md)를 참고하세요.

**확인:** GUI에 `Node A`, `Node B`와 두 `net0` 사이의 연결선이 보입니다. 창을 여는 것만으로 실제 네트워크가 시작되지는 않습니다. Python 패키지는 프로젝트의 `.venv`에 설치되므로 별도의 가상환경 활성화 명령은 필요하지 않습니다.

[![Linux veth 예제를 연 bjVNet GUI: 왼쪽 구성 목록, 가운데 두 노드와 연결선, 오른쪽 포트 상세](images/linux-veth-overview.png)](images/linux-veth-overview.png)

포트를 선택하면 오른쪽 **상세**에서 namespace와 설정된 IP를 볼 수 있습니다. 화면의 **실제 실행 상태: 조회하지 않음**은 파일을 읽었으며 현재 망 상태는 아직 조회하지 않았다는 뜻입니다. 이미지를 누르면 확대할 수 있습니다.

## 3. 내 프로젝트 만들기

실제 서버·ECU 모델이 있는 프로젝트에 적용할 때는 [대상 프로젝트 연동 규칙](project-integration.md)을 기준으로 합니다. bjVNet으로 생성 폴더를 준비한 뒤, 해당 프로젝트의 실행기가 `start/check/stop`과 자신의 프로그램 기동·종료를 관리합니다. GUI를 계속 켜둘 필요는 없습니다.

1. GUI에서 **Linux veth 예제 열기**를 누릅니다.
2. **프로젝트 폴더 만들기…**를 누릅니다.
3. 앞에서 만든 `~/bootcamp/bjvnet/build/first-network` 폴더를 선택합니다.
4. 상단 **환경 정의 파일**이 해당 폴더의 `environment.json`으로 바뀌었는지 확인합니다.

폴더에 기본 파일과 실행 보조 폴더가 생깁니다.

```text
build/first-network/
├── environment.json
├── edit-network.sh
├── endpoints.json
├── network.sh
├── ENVIRONMENT.md
└── network-support/
    ├── check.py
    └── .bjvnet-generated
```

평소 수정할 원본은 `environment.json` 하나입니다. GUI에서 **저장** 또는 **Ctrl+S**를 누르면 `network.sh`, 접속 정보 `endpoints.json`, 보조 폴더를 함께 갱신합니다. 생성된 스크립트·보조 파일은 직접 편집하지 않습니다. `ENVIRONMENT.md`는 프로젝트 적용 가이드이며, 이후 GUI 저장에서도 기존 내용을 보존합니다. 보조 파일이 빠지거나 바뀌면 시작을 거절하므로 GUI에서 다시 저장합니다.

프로젝트 폴더의 `./edit-network.sh`로 같은 설정을 다시 열 수 있습니다. `bjvnet-gui`가 PATH에 없다면 `BJVNET_GUI`에 설치한 실행 파일 경로를 지정하세요. [프로젝트별 실행 방법](../src/bjvnet/templates/ENVIRONMENT.md#gui에서-다시-열기)

이 안내는 Git에 포함되지 않는 `build/` 아래에 연습 파일을 만듭니다. 실제 프로젝트에 적용할 때는 원하는 프로젝트 폴더를 선택하고 보조 폴더를 포함한 전체 구성을 함께 관리·복사하세요. 실행 중인 망은 먼저 종료합니다.

**확인:** 두 노드의 namespace는 `bjvnet-net-a`, `bjvnet-net-b`이고 주소는 각각 `198.18.0.1/30`, `198.18.0.2/30`입니다. 이 단계에서는 기본 주소와 namespace 이름을 그대로 둡니다.

실행 전에 **상태 확인**을 누르면 같은 이름의 자원이 이미 있는지 볼 수 있습니다. 필요하면 관리자 인증을 완료합니다. 기존 망이 있다면 그 망을 만든 프로젝트에서 종료하거나 이번 프로젝트의 namespace 이름을 바꿉니다. 조회만으로 기존 망을 인수하거나 삭제하지는 않습니다.

UDP 방송을 다른 수신 주소로 복제해야 한다면 **UDP 방송 중계… → 중계 추가**에서 대상·수신 namespace·인터페이스·IPv4 목적지를 지정합니다. 별도 포트 입력은 없으며 모든 UDP 포트를 복제합니다. 빈 namespace는 호스트입니다. 기본 실습에는 중계가 필요하지 않습니다. [중계 설정과 범위](environment-format.md#udp-방송-중계-선택-설정)를 참고하세요.

[![포트 지정 없이 수신 인터페이스와 목적지를 설정하는 UDP 방송 중계 편집 창](images/udp-relay-settings.png)](images/udp-relay-settings.png)

## 4. GUI 편집과 저장 익히기

1. 구성도에서 `Node A`의 **이름**을 더블클릭합니다.
2. 편집 창에서 표시 이름을 `송신 노드`로 바꾸고 **적용**을 누릅니다.
3. 노드 박스를 드래그해 위치를 옮깁니다.
4. **Ctrl+S**로 저장합니다.
5. **설정 다시 읽기**를 눌러 이름과 배치가 유지되는지 확인합니다.

표시 이름을 바꿔도 namespace 이름은 유지됩니다. 아래 명령은 계속 `bjvnet-net-a`를 사용합니다. 배치는 JSON의 `layout`에 저장되며 실행 설정과 분리됩니다.

화면이 벗어나면 **Ctrl+0**으로 전체 구성을 맞추고, **Ctrl+1**로 구성도 배율을 100%로 되돌립니다. 설정 필드의 원문 위치는 항목을 선택한 뒤 **JSON 위치**에서 확인할 수 있습니다.

## 5. 터미널에서 망 시작하기

GUI는 그대로 두고 **같은 Linux/WSL 배포판의 터미널 두 개**를 더 엽니다. 아래에서는 이를 터미널 A와 B라고 부릅니다. 두 터미널에서 모두 저장소 루트로 이동합니다.

```sh
cd ~/bootcamp/bjvnet
```

터미널 A에서 echo를 빌드하고 망을 시작합니다.

```sh
mkdir -p build/echo
cc -std=c99 -Wall -Wextra -O2 examples/linux-veth/echo.c -o build/echo/echo
./build/first-network/network.sh start linux
```

필요한 관리자 인증은 이 터미널에서 받습니다. 시작에 성공하면 다음 문구가 포함된 출력이 나오고 명령이 끝납니다. 네트워크는 이후에도 유지됩니다.

```text
NETWORK_READY · 네트워크 구성 확인 완료 · 통신/앱 미검증
```

현재 링크와 주소를 직접 조회합니다.

```sh
sudo ip -n bjvnet-net-a -br addr show dev net0
sudo ip -n bjvnet-net-b -br addr show dev net0
```

**확인:** 첫 번째에는 `198.18.0.1/30`, 두 번째에는 `198.18.0.2/30`이 표시됩니다. `NETWORK_READY`는 망 구성 확인 결과입니다. 아직 echo 서버는 실행되지 않았습니다.

GUI에서도 **상태 확인**을 누릅니다. 현재 화면의 정의를 기준으로 조회하므로, 터미널에서 시작한 망도 표시됩니다. 저장하지 않은 편집본도 조회할 수 있으며, 조회 때문에 파일을 저장하거나 망을 실행하지 않습니다.

[![상태 확인으로 namespace 존재 여부와 UP인 포트, 실제 IPv4 주소를 표시한 GUI](images/live-status.png)](images/live-status.png)

| 표시 | 의미 |
|---|---|
| `존재` | 해당 namespace가 존재함. 앱 실행·소유 여부는 미확인 |
| `UP` / `DOWN` | 인터페이스의 관리상 활성 상태. carrier와 TCP/UDP 통신은 별도 확인 |
| `설정 다름` | 실제 인터페이스 주소 또는 종류가 정의와 다름. 상세에서 현재 값을 확인 |
| `없음(미생성)` | 조회 시점에 해당 namespace 또는 인터페이스가 없음 |
| `조회 실패` | 권한 부족·명령 오류·시간 초과로 조회에 실패함 |
| `미조회` / `게스트 미조회` | 아직 조회하지 않았거나 호스트에서 조회하지 않는 대상 |

결과는 실행 기록과 별개로 표시된 시점에 실제로 관측한 값입니다. 조회 명령 전체가 실패하면 상단에 실패 이유를 표시합니다. 외부에서 망이 바뀌면 **상태 확인**을 다시 누르세요. GUI에서 네트워크 설정을 바꾸거나 파일을 다시 읽으면 기존 표시는 지워집니다. QNX 보기의 `호스트 존재`는 QEMU용 호스트 namespace가 있다는 뜻입니다.

망을 시작하고 종료하는 주체는 사용자의 터미널이나 프로젝트 실행기입니다. 생성한 `network.sh start/check/stop`을 호출하고, GUI에서는 설정과 현재 자원을 조회합니다.

하단 터미널에 `pwd`, `ls`, `ip netns list` 같은 명령을 직접 입력할 수 있습니다. 터미널 제목 바로 위 구분선을 위아래로 끌어 높이를 조절합니다. 위쪽 편집 영역이 좁아지면 스크롤할 수 있습니다. **프로젝트 폴더**는 현재 프로젝트 폴더로 이동하며, **새 셸**은 작업이 끝난 셸을 다시 엽니다. **별도 창**은 별도의 터미널 앱을 엽니다. 복사·붙여넣기는 **Ctrl+Shift+C/V**, 실행 중단은 **Ctrl+C**입니다.

[![프로젝트 폴더에서 명령을 입력할 수 있는 하단 Bash 터미널](images/embedded-terminal.png)](images/embedded-terminal.png)

## 6. TCP/UDP echo 확인하기

echo는 서버가 받은 데이터를 그대로 돌려주는 통신 확인 방식입니다. 여기서는 Linux veth 예제에 포함된 `echo.c`를 빌드하고, 망 구성과 별도로 서버와 클라이언트를 실행합니다.

터미널 B에서 서버를 실행합니다. 이 명령은 서버가 종료될 때까지 터미널을 사용합니다.

```sh
sudo ip netns exec bjvnet-net-b ./build/echo/echo server 198.18.0.2 7000
```

서버가 준비되면 다음 문구가 보입니다.

```text
ECHO_READY tcp+udp
```

터미널 A에서 클라이언트를 실행합니다.

```sh
sudo ip netns exec bjvnet-net-a ./build/echo/echo check 198.18.0.2 7000 'hello bjVNet'
```

다음 출력과 종료 코드 0이면 TCP와 UDP 모두 보낸 바이트가 그대로 돌아온 것입니다.

```text
ECHO_OK tcp+udp payload matched
```

| 확인한 것 | 근거 |
|---|---|
| 저장된 파일 구성 | GUI에서 다시 읽은 노드·포트·연결 |
| 현재 네트워크 구성 | `NETWORK_READY`와 `ip` 조회 |
| 실제 TCP/UDP 통신 | echo 클라이언트의 `ECHO_OK` |

이전 실행의 로그는 현재 망 상태를 대신하지 않습니다. 통신을 다시 확인하려면 현재 실행 중인 서버를 대상으로 클라이언트를 실행합니다.

## 7. 서버와 망 종료하기

1. 터미널 B에서 **Ctrl+C**를 눌러 echo 서버를 먼저 종료합니다.
2. `ECHO_STOPPED`가 출력되고 프롬프트로 돌아오는지 확인합니다.
3. 터미널 A에서 망을 종료합니다.

```sh
./build/first-network/network.sh stop
ip netns list
```

**확인:** `NETWORK_STOPPED`가 출력되고, 목록에서 `bjvnet-net-a`, `bjvnet-net-b`가 사라집니다. 다른 도구의 namespace가 있다면 그대로 남아 있을 수 있습니다.

서버나 다른 프로그램이 namespace 안에서 동작 중이면 망 종료를 거절합니다. 자신이 실행한 프로그램을 먼저 종료하고 `stop`을 다시 실행하세요. 실행 중에는 스크립트 경로를 변경하지 않습니다. `/run/bjvnet/`에 보관한 해당 망의 실행 기록은 정상 종료하면 삭제됩니다.

## 8. 주소를 바꾸고 다시 실행하기

7단계까지 마쳐 망을 종료한 상태에서 진행합니다.

1. GUI에서 송신 노드의 `net0` **주소**를 더블클릭합니다.
2. `addresses` 값을 `["198.18.0.5/30"]`으로 바꾸고 **적용**을 누릅니다.
3. `Node B`의 `net0` 주소도 `["198.18.0.6/30"]`으로 바꿉니다.
4. **Ctrl+S**를 누릅니다. 두 주소는 같은 `/30` 망에 속합니다.

주소 편집 창은 JSON 목록을 받으므로 대괄호와 큰따옴표까지 입력합니다.

![포트 주소 편집 창의 addresses에 새 IPv4 주소와 prefix를 JSON 목록으로 입력한 화면](images/edit-port-address.png)

위 화면처럼 값을 입력한 뒤 **적용**으로 구성도에 반영하고, 메인 창에서 **Ctrl+S**로 JSON과 스크립트를 저장합니다.

터미널 A에서 다시 시작합니다.

```sh
./build/first-network/network.sh start linux
sudo ip -n bjvnet-net-a -br addr show dev net0
sudo ip -n bjvnet-net-b -br addr show dev net0
```

터미널 B에서 변경한 주소로 서버를 실행합니다.

```sh
sudo ip netns exec bjvnet-net-b ./build/echo/echo server 198.18.0.6 7000
```

터미널 A에서 확인합니다.

```sh
sudo ip netns exec bjvnet-net-a ./build/echo/echo check 198.18.0.6 7000 'hello after edit'
```

**확인:** 새 주소가 조회되고 `ECHO_OK tcp+udp payload matched`가 출력됩니다. 저장은 파일을 갱신합니다. 실행 중인 망에 새 설정을 적용하려면 프로그램 종료 → 망 종료 → 저장 → 망 시작 순서로 진행합니다.

터미널 B에서 **Ctrl+C**로 서버를 종료한 뒤 터미널 A에서 망을 종료합니다.

```sh
./build/first-network/network.sh stop
```

## 9. 빈 화면에서 직접 그리기

이제 기본 예제를 복사하지 않고 같은 형태를 만듭니다.

1. GUI에서 **새 네트워크**를 누릅니다.
2. **노드 추가**를 눌러 아래 두 노드를 만듭니다. 실행 공간은 **새 Linux namespace**를 선택합니다.

   | 표시 이름 | namespace 이름 |
   |---|---|
   | A | `bjvnet-draw-a` |
   | B | `bjvnet-draw-b` |

3. **포트 추가**로 아래 포트를 만듭니다. 매번 **소속 노드**를 확인합니다.

   | 소속 노드 | 인터페이스 이름 | IPv4/prefix |
   |---|---|---|
   | A | `net0` | `198.18.0.1/30` |
   | B | `net0` | `198.18.0.2/30` |

4. **포트 연결**을 누르고 A의 `net0`, B의 `net0` 카드를 차례로 클릭합니다.
5. 두 포트 사이에 선이 생기면 **실행 계획**에서 `ip` 명령과 namespace 이름을 확인하고 창을 닫습니다.
6. **다른 이름으로 저장…**을 누르고 `~/bootcamp/bjvnet/build`로 이동합니다. 그 안에 `drawn-network` 폴더를 만든 뒤 파일 이름을 `environment.json`으로 저장합니다.

포트 추가 창의 **IPv4/prefix** 칸에는 `198.18.0.1/30`처럼 주소만 입력합니다. 기존 주소를 편집하는 8단계에서는 JSON 목록을 입력합니다.

**확인:** 기본 파일과 보조 폴더가 생기고, 다시 열어도 노드·포트·연결선이 유지됩니다. 빈 망이나 연결 중인 망도 저장할 수 있지만, 연결되지 않은 포트가 있으면 실행이 거절됩니다.

실행·통신·종료는 5~7단계와 같습니다. 스크립트 경로는 `./build/drawn-network/network.sh`, 서버 namespace는 `bjvnet-draw-b`, 클라이언트 namespace는 `bjvnet-draw-a`로 바꾸세요. 서버 주소는 다시 `198.18.0.2`입니다.

## 문제가 생겼을 때

| 증상 | 확인과 조치 |
|---|---|
| GUI가 안 열림 | WSL2/WSLg 또는 Linux 그래픽 세션에서 실행 중인지 확인합니다. SSH 전용 세션에서는 GUI 표시 환경이 별도로 필요합니다. |
| `No module named PySide6` | 저장소 루트에서 `.venv/bin/python -m pip install -e '.[gui]'`를 실행하고 `.venv/bin/bjvnet-gui`로 시작합니다. |
| `설정이 변경됐습니다` | GUI의 **설정 다시 읽기** 후 **저장**으로 스크립트를 갱신합니다. 실행 중이었다면 프로그램과 기존 망을 먼저 종료합니다. |
| `기존 namespace` 또는 `이미 시작` | 같은 예제의 망이 남아 있는지 확인하고 그 망을 만든 프로젝트의 `network.sh stop`을 사용합니다. 다른 도구의 자원은 그대로 두고 자신의 namespace 이름을 바꿉니다. |
| `namespace 프로세스를 먼저 종료하세요` | `sudo ip netns pids bjvnet-net-b` 등으로 PID를 조회하고 자신이 실행한 서버·프로그램을 종료한 뒤 `stop`을 다시 실행합니다. |
| echo 실패 | 서버 터미널에 `ECHO_READY`가 있는지, `ip`로 조회한 현재 IP와 클라이언트 목적지·포트가 같은지 확인합니다. |
| 기존 `network.sh`와 저장 충돌 | 직접 작성한 스크립트는 보존됩니다. **다른 이름으로 저장…**으로 별도 폴더의 `environment.json`에 저장합니다. |
| 저장 파일 이름 오류 | 프로젝트 파일 이름을 `environment.json`으로 지정합니다. |

## QNX와 다음 단계

**QNX 게스트** 화면은 Linux 호스트의 QEMU/TAP 구성을 편집합니다. [Linux/QNX 라우팅 예제](../examples/linux-qnx-routed/README.md)의 v1 구성을 별도 폴더에 복사하고, 호스트 NIC와 주소를 환경에 맞게 편집하세요. 라우팅 구성에서 **환경 편집 → 구성 보기·접속 정보 대상 → Linux만**을 선택하면 QNX 보기를 숨길 수 있습니다. 자유 Linux 그래프는 Linux만 표시합니다.

실제 QNX 게스트 실행에 필요한 이미지·드라이버·SDK와 사용 목적에 맞는 라이선스는 프로젝트에서 준비합니다. [QNX 라이선스 안내](https://www.qnx.com/company/howtobuy.html)

QNX 구성에서 `network.sh start qnx`는 호스트 TAP을 준비하고 QEMU 참고 명령을 출력합니다. 준비한 VM은 사용자가 별도로 부팅합니다. vmxnet3 드라이버와 NIC가 준비된 게스트에는 생성된 `guest-network.sh`를 적용하고, QNX용으로 빌드한 echo를 따로 실행합니다. 종료 순서는 **게스트 echo → VM → 호스트 `network.sh stop`**입니다.

현재 검증 범위는 Linux echo와 QNX 호스트 TAP·명령 생성까지입니다. 실제 QNX 빌드·게스트 부팅·게스트 NIC·echo는 미검증입니다. 이어지는 절차는 [QNX 게스트 echo](../examples/linux-qnx-routed/README.md#qnx-게스트-echo), [검증 범위](network-examples.md), [환경 파일 계약](environment-format.md)을 참고하세요.
