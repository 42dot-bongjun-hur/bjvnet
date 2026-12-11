# bjVNet 첫 실행 부트캠프

Windows CMD에서 시작해 GUI로 네트워크를 저장하고, 두 Linux 노드의 TCP/UDP 통신을 확인한 뒤 모두 종료하는 실습입니다. 설치 시간을 제외하고 약 30분을 예상합니다.

**실습 목표:** 파일에 저장한 구성, 현재 네트워크 상태, 실제 통신 결과를 각각 확인할 수 있습니다.

```text
CMD → WSL → GUI 편집·저장 → network.sh start
    → echo 서버 → echo 클라이언트 → 서버 종료 → network.sh stop → GUI 종료
```

| 사용할 창 | 역할 |
|---|---|
| 터미널 A | 첫 CMD에서 WSL 진입. GUI 열기, 네트워크 시작·확인·종료, echo 클라이언트 |
| 터미널 B | 두 번째 CMD에서 같은 WSL 배포판 진입. echo 서버 실행·종료 |
| bjVNet GUI | 구성 편집·저장, 현재 자원 조회 |

이 문서는 저장소 위치를 `~/bootcamp/bjvnet`으로 가정합니다. 이미 다른 위치에 설치했다면 이후의 `cd ~/bootcamp/bjvnet`을 실제 위치로 바꾸세요. 코드 블록 위의 **Windows CMD**, **WSL 터미널 A/B**를 확인하고 입력합니다.

설치·프로젝트 폴더 선택·파일 확인·echo 결과에는 실제 실습 캡처를 넣었습니다. 개인 경로와 홈 폴더 이름은 가렸으며 명령과 실행 결과는 그대로 유지했습니다. 실습 캡처를 누르면 원래 크기로 볼 수 있습니다.

## 0. 진행 전 준비

참가자마다 WSL2와 WSLg, Ubuntu, Python 3.10 이상이 준비되어 있어야 합니다. WSL 설치부터 필요하다면 [사용자 가이드의 환경 준비](user-guide.md#1-linux-실행-환경-준비하기)를 먼저 마칩니다. WSLg의 GUI 지원 조건은 [Microsoft 안내](https://learn.microsoft.com/en-us/windows/wsl/tutorials/gui-apps)를 참고하세요.

각자 자신의 PC에서 진행합니다. 같은 WSL 배포판을 여러 참가자가 함께 쓴다면 이 실습의 namespace 이름이 겹칩니다. 진행자는 분리된 실습 환경을 준비하거나 참가자별 이름과 명령을 먼저 맞춰 주세요.

진행자는 시연 전에 GUI 표시, 관리자 인증, C 컴파일러, 기존 실습망 유무를 확인합니다. 종료에는 망을 만든 프로젝트의 스크립트와 소유 기록이 필요합니다.

## 1. CMD에서 WSL로 들어가기

**Windows CMD — 첫 번째 창:**

```cmd
wsl --list --verbose
```

사용할 Ubuntu의 `VERSION`이 `2`인지 확인합니다. 별표(`*`)가 붙은 기본 배포판이 사용할 Ubuntu라면 다음을 입력합니다.

```cmd
wsl
```

다른 배포판을 선택해야 한다면 `wsl -d Ubuntu-22.04`처럼 목록의 정확한 이름으로 들어갑니다. 이후 터미널 B에서도 같은 배포판을 선택합니다. [WSL 명령 안내](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)

**확인:** `C:\...>` 형태의 CMD 프롬프트가 Linux 셸 프롬프트로 바뀝니다. 이 창을 **터미널 A**로 사용합니다.

## 2. 설치하고 GUI 열기

처음 설치하는 참가자만 다음을 **WSL 터미널 A**에서 실행합니다. 이미 설치했다면 이 블록을 건너뜁니다.

```bash
sudo apt update
sudo apt install -y git python3 python3-venv iproute2 iptables util-linux build-essential \
  libegl1 libopengl0 libxkbcommon0 libxcb-cursor0
mkdir -p ~/bootcamp
cd ~/bootcamp
git clone https://github.com/42dot-bongjun-hur/bjvnet.git
cd bjvnet
python3 -m venv .venv
```

[![공개 저장소를 복제하고 Python 가상환경 .venv를 만든 터미널](images/bootcamp/clone-and-venv.png)](images/bootcamp/clone-and-venv.png)

저장소 복제가 끝난 뒤 `bjvnet` 폴더로 들어가 `.venv`를 만든 화면입니다.

모든 참가자가 **WSL 터미널 A**에서 실행합니다.

```bash
cd ~/bootcamp/bjvnet
.venv/bin/python -m pip install -e '.[gui]'
mkdir -p build/first-network build/echo
pwd
.venv/bin/bjvnet-gui &
```

[![editable 설치로 bjVNet과 PySide6 의존성을 설치한 터미널](images/bootcamp/install-gui.png)](images/bootcamp/install-gui.png)

`Successfully installed`에서 `bjvnet`, `PySide6-Essentials`, `shiboken6` 설치 완료를 확인합니다. 버전과 다운로드 출력은 설치 시점에 따라 달라질 수 있습니다.

`pwd`에 표시된 저장소 경로를 기억합니다. GUI에서 실습 폴더를 선택할 때 사용합니다. `&`는 GUI를 열어 둔 채 터미널 A에 다음 명령도 입력할 수 있게 합니다. 설치 명령은 의존성과 실행 진입점을 갱신하며, 이후 실행은 `.venv/bin/bjvnet-gui`입니다.

`sudo`가 묻는 비밀번호는 Ubuntu 사용자 비밀번호입니다. 입력 중 글자가 표시되지 않는 것은 정상입니다. GUI 의존성은 사용자 가상환경에 별도로 설치합니다. 배포 방식은 [의존성 고지](../THIRD_PARTY_NOTICES.md)를 참고하세요.

**확인:** GUI에 `Node A`, `Node B`, 두 `net0` 사이의 연결선이 보입니다. 창을 여는 것만으로 실제 네트워크가 만들어지지는 않습니다.

![Linux veth 기본 예제를 연 bjVNet GUI](images/linux-veth-overview.png)

진행 멘트: “지금 보는 것은 파일에 정의한 네트워크입니다. 실제 자원 생성과 통신 확인은 다음 단계에서 따로 진행합니다.”

## 3. GUI에서 내 프로젝트 저장하기

1. **Linux veth 예제 열기**를 누릅니다.
2. **프로젝트 예제 만들기…**를 누릅니다.
3. 2단계의 저장소 경로 안에서 `build/first-network` 폴더를 선택합니다. 폴더 선택창에서는 직접 절대 경로로 이동해도 됩니다.
4. 상단 **환경 정의 파일**이 이 폴더의 `environment.json`으로 바뀌었는지 확인합니다.
5. 노드 박스를 조금 움직이고 **Ctrl+S**를 누릅니다. **설정 다시 읽기**를 눌러 위치가 유지되는지 확인합니다.

[![프로젝트 폴더 선택창에서 build 아래 first-network를 선택한 GUI](images/bootcamp/select-project-folder.png)](images/bootcamp/select-project-folder.png)

**프로젝트 예제 만들기…**의 폴더 선택 화면입니다. `first-network`를 선택하고 **Choose**를 눌러 프로젝트를 만듭니다.

첫 실습에서는 IP와 namespace 이름을 바꾸지 않습니다. 터미널 A에서 저장 결과도 확인합니다.

```bash
ls build/first-network
```

[![ls 명령으로 ENVIRONMENT.md, environment.json, network.sh 세 파일을 확인한 터미널](images/bootcamp/project-files.png)](images/bootcamp/project-files.png)

위 캡처는 보조 폴더 도입 전에 기본 파일을 확인한 화면입니다. 현재는 실행에 필요한 `network-support/`도 함께 생성됩니다.

**확인:** `environment.json`, `network.sh`, `ENVIRONMENT.md`, `network-support/`가 있습니다. 편집 원본은 JSON 하나이며, GUI 저장 시 스크립트와 보조 파일도 갱신됩니다. 생성 파일은 직접 편집하지 않습니다. 다른 위치로 옮길 때는 보조 폴더도 함께 복사합니다.

| 노드 | namespace | 인터페이스 | IPv4/prefix |
|---|---|---|---|
| Node A | `bjvnet-net-a` | `net0` | `198.18.0.1/30` |
| Node B | `bjvnet-net-b` | `net0` | `198.18.0.2/30` |

이전에 진행한 실습 파일이나 망이 남아 있다면 진행자와 확인한 뒤 이어갑니다. 다른 도구의 자원을 지워서 이름 충돌을 해결하지 않습니다.

## 4. 네트워크 시작과 현재 상태 확인

**WSL 터미널 A:**

```bash
cc -std=c99 -Wall -Wextra -O2 examples/linux-veth/echo.c -o build/echo/echo
./build/first-network/network.sh start linux
```

컴파일 오류가 없고 시작 출력에 다음 문구가 있으면 다음으로 진행합니다. 시작 명령이 끝난 뒤에도 네트워크는 유지됩니다.

```text
NETWORK_READY · 네트워크 구성 확인 완료 · 통신/앱 미검증
```

현재 주소를 직접 조회합니다.

```bash
sudo ip -n bjvnet-net-a -br addr show dev net0
sudo ip -n bjvnet-net-b -br addr show dev net0
```

**확인:** 각각 `198.18.0.1/30`, `198.18.0.2/30`이 표시됩니다.

GUI에서도 **상태 확인**을 누릅니다. 관리자 인증이 필요하면 GUI 하단 **터미널**의 `sudo` 프롬프트에 비밀번호를 입력합니다. 입력 문자는 화면에 표시되지 않습니다.

![현재 namespace와 UP 포트, 주소를 조회한 GUI](images/live-status.png)

**확인:** 조회에 성공하면 namespace는 **존재**, 포트는 **UP**으로 표시됩니다. 주소와 조회 시각도 확인합니다. **조회 불가**는 **없음**과 다르며, **UP**만으로 통신 성공을 판단하지 않습니다.

이번 실습은 터미널 A의 `network.sh`로 시작하고 종료합니다. GUI의 **터미널에서 시작/종료**도 같은 스크립트를 하단 Bash에서 실행하므로 어느 쪽에서 종료해도 됩니다. 이미 시작한 망을 중복 시작하지 않습니다. 하단 터미널에는 명령을 직접 입력할 수 있으며, **별도 창**으로 외부 터미널도 열 수 있습니다. 상태 조회는 기존 자원을 인수하지 않습니다.

진행 멘트: “실제 namespace와 주소까지 준비됐습니다. 이제 별도 프로그램으로 데이터를 주고받아 보겠습니다.”

## 5. 두 번째 CMD에서 echo 서버 실행하기

새 CMD 창을 엽니다. **Windows CMD — 두 번째 창:**

```cmd
wsl
```

1단계에서 배포판을 직접 지정했다면 여기서도 같은 `wsl -d ...` 명령을 사용합니다. 이 창을 **터미널 B**로 사용합니다.

**WSL 터미널 B:**

```bash
cd ~/bootcamp/bjvnet
sudo ip netns exec bjvnet-net-b ./build/echo/echo server 198.18.0.2 7000
```

**확인:** 다음 문구가 보입니다.

```text
ECHO_READY tcp+udp
```

서버가 실행되는 동안 이 터미널은 기다리는 상태가 됩니다. 그대로 두고 터미널 A로 돌아갑니다. echo 서버는 받은 데이터를 그대로 돌려주는 예제 프로그램이며 네트워크 스크립트가 자동 실행하지 않습니다.

## 6. TCP/UDP 통신 확인하기

**WSL 터미널 A:**

```bash
sudo ip netns exec bjvnet-net-a ./build/echo/echo check 198.18.0.2 7000 'hello bjVNet'
echo $?
```

**확인:** 다음 문구와 종료 코드 `0`이 나옵니다.

```text
ECHO_OK tcp+udp payload matched
0
```

[![왼쪽 터미널 A의 ECHO_OK와 종료 코드 0, 오른쪽 터미널 B의 ECHO_READY](images/bootcamp/echo-success.png)](images/bootcamp/echo-success.png)

왼쪽은 클라이언트인 터미널 A, 오른쪽은 서버인 터미널 B입니다. 서버가 실행 중인 상태에서 클라이언트의 `ECHO_OK`와 종료 코드 `0`을 확인한 실제 화면입니다.

Node A가 보낸 바이트를 Node B가 TCP와 UDP로 그대로 돌려줬다는 결과입니다. 메시지를 바꿔 한 번 더 실행해도 됩니다.

| 확인한 것 | 이번 실습의 근거 |
|---|---|
| 파일 구성 | GUI 다시 읽기, 기본 파일과 보조 폴더 |
| 현재 네트워크 구성 | `NETWORK_READY`, 현재 `ip` 조회와 GUI 관측 |
| 실제 TCP/UDP 통신 | 현재 서버를 대상으로 실행한 클라이언트의 `ECHO_OK` |

진행 멘트: “이제 실제 통신도 확인했습니다. 망이 준비됐다는 결과와 통신이 성공했다는 결과를 구분해 기억하세요.”

## 7. 서버 → 네트워크 → GUI 순서로 종료하기

먼저 **터미널 B에서 Ctrl+C**를 누릅니다. `ECHO_STOPPED`가 출력되고 Linux 프롬프트로 돌아왔는지 확인합니다.

그다음 **WSL 터미널 A**에서 실행합니다.

```bash
./build/first-network/network.sh stop
ip netns list
```

**확인:** `NETWORK_STOPPED`가 출력되고 목록에서 `bjvnet-net-a`, `bjvnet-net-b`가 사라집니다. 다른 namespace가 있다면 그대로 남아 있을 수 있습니다. GUI의 **상태 확인**을 다시 눌러 부재를 확인해도 됩니다.

서버나 다른 프로세스가 namespace 안에 남아 있으면 망 종료를 거절합니다. 자신이 실행한 프로그램을 먼저 종료하고 `stop`을 다시 실행합니다. 실행 중인 망의 `.network.state/`를 삭제하거나 프로젝트 폴더를 이동하지 않습니다.

GUI를 닫습니다. GUI 종료만으로 망이 정리되지는 않으므로 위의 `network.sh stop`을 먼저 완료합니다. 하단 터미널에서 명령이 실행 중이면 완료하거나 Ctrl+C로 중단한 뒤 닫습니다. 마지막으로 각 WSL 터미널에 입력합니다.

```bash
exit
```

Windows CMD로 돌아오면 창을 닫습니다. 실습 파일은 다음 실행을 위해 남겨 둡니다.

## 진행 중 막혔을 때

| 증상 | 다음 행동 |
|---|---|
| Linux 명령을 CMD가 알아듣지 못함 | `wsl`로 들어간 상태인지 확인합니다. |
| 경로나 `.venv`를 찾지 못함 | 두 터미널이 같은 배포판과 실제 저장소 경로를 사용하는지 확인합니다. 기존 설치 위치가 다르면 `cd` 경로를 바꿉니다. |
| GUI가 열리지 않음 | WSL2/WSLg 준비와 설치 오류를 확인합니다. [환경 준비](user-guide.md#1-linux-실행-환경-준비하기)를 참고합니다. |
| `cc`를 찾지 못함 | Ubuntu의 `build-essential` 설치를 확인합니다. |
| 필수 보조 파일이 없거나 변경됐다고 나옴 | `network-support/`를 함께 복사했는지 확인합니다. GUI에서 JSON을 열고 다시 저장해 보조 파일을 갱신합니다. |
| GUI 상태 조회에 관리자 인증이 안 됨 | 하단 터미널의 `sudo` 프롬프트를 확인하고 비밀번호를 입력합니다. 다른 명령이 실행 중이면 완료하거나 Ctrl+C로 중단한 뒤 다시 조회합니다. 별도의 polkit 인증 agent는 필요하지 않습니다. |
| `기존 namespace` 또는 `이미 시작` | 기존 망을 만든 프로젝트와 진행자를 확인합니다. 해당 프로젝트의 `network.sh stop`으로 정리하며 다른 자원을 임의로 삭제하지 않습니다. |
| echo가 실패함 | 터미널 B의 `ECHO_READY`, 현재 주소, 목적지 `198.18.0.2`와 포트 `7000`을 확인합니다. |
| `namespace 프로세스를 먼저 종료하세요` | 터미널 B 서버를 Ctrl+C로 종료합니다. 필요하면 `sudo ip netns pids bjvnet-net-b`로 남은 PID를 확인하고 자신의 프로그램을 종료한 뒤 `stop`을 다시 실행합니다. |

[![echo 클라이언트가 ECHO_FAILED tcp/udp connection, timeout or payload mismatch를 출력한 터미널](images/bootcamp/echo-failure.png)](images/bootcamp/echo-failure.png)

통신 실패 시 볼 수 있는 출력입니다. `ECHO_FAILED`는 연결 실패·시간 초과·원문 불일치를 묶어 알리므로 이 화면만으로 원인을 확정할 수 없습니다. 서버의 현재 실행 여부와 주소·포트를 확인한 뒤 클라이언트를 다시 실행합니다.

## 실습 마무리

참가자는 다음을 직접 설명하고 확인합니다.

- GUI를 열거나 저장하는 것과 실제 네트워크 시작은 어떻게 다른가요?
- `NETWORK_READY`, 포트 `UP`, `ECHO_OK`는 각각 무엇을 확인했나요?
- echo 서버를 먼저 종료한 뒤 같은 프로젝트의 `network.sh stop`으로 망을 정리했나요?

진행자는 종료 확인까지 실습 범위에 포함합니다. `ECHO_OK`가 나왔어도 namespace가 남았다면 종료 단계를 마칩니다.

다음 실습은 [주소를 바꾸고 재실행하기](user-guide.md#8-주소를-바꾸고-다시-실행하기), [빈 화면에서 직접 그리기](user-guide.md#9-빈-화면에서-직접-그리기)입니다. 이번 실습은 Linux veth 통신이며 QNX 게스트 검증 결과와 구분합니다. [검증 범위](network-examples.md)와 [공개 프로젝트·첫 기여 안내](open-source-project.md)도 참고하세요.
