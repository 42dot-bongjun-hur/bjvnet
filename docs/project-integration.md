# 생성기 역할과 대상 프로젝트 연동 규칙

bjVNet의 1차 목표는 **네트워크 설정 생성기와 설정 뷰어**다. GUI에서 망을 편집·저장하고 구성과 현재 관측 상태를 확인한다. 대상 프로젝트는 생성 폴더를 가져가 자체 실행기로 사용한다. 실행 시 bjVNet 설치·GUI 상주·저장소 접근을 요구하지 않는다.

이 문서는 신규 기능과 대상 프로젝트 연동의 기준이다. JSON 필드는 [환경 파일 계약](environment-format.md), 플랫폼과 실제 검증 범위는 [검증 문서](network-examples.md)를 따른다. 아래의 소비 명령과 책임 경계를 바꾸는 작업은 호환성 변경으로 검토한다.

## 책임 경계

| 담당 | 책임 |
|---|---|
| bjVNet GUI·생성기 | 네트워크 설정 편집·검증·시각화, 생성물 갱신, 수동 현재 자원 조회 |
| 생성한 `network.sh`와 보조 파일 | 설정된 망의 생성·준비 확인·소유 자원 정리, 설정한 UDP 중계의 수명 관리 |
| 생성한 `network-support/qnx_vm.py` | 준비된 TAP을 열고 프로젝트가 넘긴 QEMU 명령에 연결 |
| 대상 프로젝트 실행기 | 서버·ECU 모델·VM의 빌드·기동·준비 확인·정상 종료, 응용 통신과 시험 판정 |
| 실행 호스트 | Linux/WSL2 네트워크 기능, 시스템 도구와 관리자 권한 제공 |

대상 프로젝트의 실행기나 사용자가 생성한 스크립트의 시작·종료를 호출한다. GUI는 설정 저장·생성과 현재 자원 조회를 제공한다. 터미널에서는 사용자가 직접 명령을 입력할 수 있다.

파일 정의·현재 관측·실제 통신 결과를 구분한다. GUI 편집·저장은 생성 파일을 갱신하며 실행 중인 망을 자동 변경하거나 이미 실행된 프로그램을 다른 namespace로 옮기지 않는다. 변경을 실제로 적용할 때는 원래 관리 주체가 앱·기존 망을 종료하고 새 정의로 시작·확인한다. 현재 상태는 수동 조회 시점의 관측이며 파일 그림이나 과거 성공 로그로 대신하지 않는다.

## 배포 단위와 최소 의존성

대상 프로젝트 안에 네트워크 전용 폴더를 두고 전체를 함께 관리한다. 다음 `network/`는 권장 배치이며 고정 폴더 이름은 아니다.

```text
target-project/
├── network/
│   ├── environment.json      # GUI 편집용
│   ├── edit-network.sh        # 이 폴더의 GUI 편집 바로가기
│   ├── endpoints.json        # 실행에 필요한 접속 정보
│   ├── network.sh
│   ├── ENVIRONMENT.md
│   └── network-support/
├── server/
├── ecu-model/
└── scripts/                 # 대상 프로젝트의 기존 실행기
```

- 생성기의 네트워크 설정 원본은 `environment.json` 하나다. 생성 스크립트·보조 파일을 직접 패치하거나 설정을 별도 셸 변수 파일로 복제하지 않는다.
- 편집하는 프로젝트에서는 원본과 생성물을 함께 버전 관리한다. 일부 보조 파일만 골라 복사하지 않으며 bjVNet 저장소·소스 경로·가상환경에 연결하지 않는다.
- 대상 프로젝트 실행 시 bjVNet을 import하거나 pip로 설치하지 않는다. GUI의 Qt·PySide6·pyte도 필요하지 않다.
- Bash·시스템 Python 3·iproute2·coreutils·flock 등 실행 도구와 권한은 필요하다. 라우팅/NAT에는 iptables, UDP 중계에는 Linux pidfd 지원이 필요하다. 상세 조건은 생성된 프로젝트 가이드를 따른다.
- 프로젝트 고유 실행 코드와 앱 설정은 생성 폴더 밖에 둔다. `ENVIRONMENT.md`의 프로젝트별 설명은 저장 시 보존하지만 생성 파일은 갱신 대상이다.

실행만 하는 환경에는 `network.sh`, `endpoints.json`, `network-support/`를 함께 배포한다. 편집 환경에서는 `edit-network.sh`가 설치된 bjVNet GUI에 같은 폴더의 `environment.json`을 전달한다. 편집용 JSON도 배포하면 스크립트가 생성 정의와 일치하는지 확인한다.

## 소비 프로젝트가 호출하는 명령

명령은 스크립트가 있는 폴더를 가리켜 호출한다. 예를 들어 저장소 루트에서 `./network/network.sh check linux`를 실행할 수 있다.

| 명령 | 의미와 소비 규칙 |
|---|---|
| `network.sh start linux` / `start qnx` | 망과 설정된 네트워크 보조 프로세스 준비. 종료 코드 0일 때만 다음 단계로 진행한다. 서버·ECU 모델·VM은 기동하지 않는다. |
| `network.sh check linux` / `check qnx` | 생성된 접속 정보와 편집용 JSON이 있을 때 그 일치 여부, namespace·관리 UP·IPv4/prefix·필수 경로/NAT/forwarding을 읽기 전용 확인. 준비됨은 0, 실패는 이유와 1이다. |
| `network.sh stop` | 해당 생성 폴더가 기록한 망과 중계의 소유 자원만 정리한다. 앱·VM을 먼저 종료한다. 실패 시 이유를 해결한 뒤 같은 명령으로 재시도한다. |

`start`·`stop`은 0을 성공, 0 이외를 실패로 취급한다. 출력 문구는 사람의 진단용이다. `READY`, `NETWORK_CHECK_OK`, 오류 문자열을 파싱해 실행 흐름을 결정하지 않는다. 새로운 JSON 출력·실행 식별값·소비자용 SDK·공통 앱 실행기를 이 계약에 추가하지 않는다.

`check` 성공은 **준비된 망의 관측**이다. 자원의 소유권, 서버·ECU 모델의 준비, UDP 중계의 계속된 생존, QNX 게스트 준비와 실제 통신 성공을 뜻하지 않는다. 앱의 준비 확인과 시험 판정은 대상 프로젝트가 수행한다. 중계의 지속 상태 확인이 필요해져도 소비자가 PID 관리를 복제하지 않고 bjVNet의 네트워크 확인 범위를 검토한다.

## 설정 파일과 검증 범위

| 설정 | 들어가는 값 | 검증 주체 |
|---|---|---|
| bjVNet의 `environment.json` | 망을 만드는 데 필요한 노드·포트·연결·주소·전달 정책과 화면 배치 | bjVNet이 생성에 필요한 형식·참조를 검증한다. 생성 스크립트가 실행 환경과 네트워크 준비 여부를 확인한다. |
| 대상 프로젝트의 기존 실행·테스트 설정 | 서버·ECU 모델·테스트 프로그램의 경로, 인자, 역할, 시험 조건 | 대상 프로젝트가 그 실행에서 실제로 쓸 입력과 준비 상태를 확인한다. |

망의 시작·확인·종료만 호출하는 실행기는 JSON을 직접 읽지 않아도 된다. 앱에 배치나 접속 정보가 필요하면 `endpoints.json`에서 해당 값만 읽는다. 프로젝트가 관리하는 서버와 노드의 연결 관계는 기존 앱 설정에 둔다.

`endpoints.json`은 GUI 저장 시 갱신되는 읽기용 파일이다. `linux` 또는 `qnx`의 `nodes`에서 필요한 노드를 선택한다. 자유 Linux 망은 작성한 노드 ID를 사용하고, 라우팅 예제는 `host`, `dut`, `peer`를 사용한다. 라우팅 구성의 `forwarded_ports`는 망이 외부로 노출하는 TCP·UDP 포트다. 앱 서비스 포트와 시험 값은 프로젝트에서 관리한다.

Linux만 사용하는 라우팅 프로젝트는 **환경 편집 → 구성 보기·접속 정보 대상 → Linux만**을 선택하면 GUI와 접속 정보에 Linux만 표시된다. 두 구성을 보려면 **Linux 및 QNX**를 선택한다. 스크립트가 지원하는 기동 대상은 네트워크 정의가 정한다.

| 접속 정보 형식 | 실행 위치와 포트 |
|---|---|
| `bjvnet-endpoints-v1` | 기존 기본값. `namespace`의 빈 문자열은 호스트, 이름은 Linux namespace, `null`은 QNX 게스트 |
| `bjvnet-endpoints-v2` | `location`의 `host`·`linux_namespace`·`qnx_guest`로 구분. 이름이 있는 Linux namespace에만 `namespace` 필드 제공 |
| `bjvnet-endpoints-v3` | v2와 같은 실행 위치. 노드의 `ports`를 포트 ID로 조회하고 `name`과 IPv4 목록 `addresses`를 읽음. QNX 대상은 `vm`도 제공 |

v1·v2 소비자는 기존 버전을 선택해 `interfaces[이름]`을 계속 읽을 수 있다. v3으로 전환할 때 앱의 버전 검사와 조회 경로를 `nodes[노드 ID].ports[포트 ID]`로 함께 바꾼다. GUI에서 **접속 정보 형식 → v3 · 포트 ID와 QNX 연결**을 선택하고 저장한 뒤 같은 저장에서 나온 스크립트·접속 정보·보조 폴더를 배포한다. `environment.json`의 스키마 버전과 접속 정보 버전은 별개다. [편집 설정](environment-format.md#접속-정보-출력)

예를 들어 [Linux 예제](../examples/linux-veth/endpoints.json)의 오른쪽 서버는 `linux.nodes.right.namespace`와 `linux.nodes.right.ports["right-port"]`의 `name`·`addresses`를 읽는다. 이름을 바꿔도 포트를 삭제하거나 ID를 바꾸지 않으면 같은 키를 계속 사용한다. 라우팅 구성의 포트 ID는 호스트 `router`, DUT `up`·`down`, Peer `peer-port`다. 주소 목록에는 IPv4 주소만 제공한다.

[라우팅 예제](../examples/linux-qnx-routed/endpoints.json)의 `qnx.vm.namespace`는 QEMU 프로세스가 실행될 Linux namespace다. 게스트 DUT의 실행 위치는 `qnx.nodes.dut.location`의 `qnx_guest`다. `qnx.vm.links.up`과 `down`은 각각 `tap`·`guest`의 `{node, port}` 참조와 QEMU의 `netdev`·`model`·`mac`을 제공한다. 참조를 `qnx.nodes[node].ports[port]`에서 찾아 현재 TAP이나 게스트 NIC 이름을 얻는다.

## QNX VM 연결

라우팅 구성에서 생성한 공식 호출 형식은 **QNX 연결 CLI v1**이다. 프로젝트에서 다음 명령을 호출한다. 망은 먼저 `network.sh start qnx`로 준비하거나 이미 준비된 망을 `network.sh check qnx`로 확인한다.

```sh
sudo -- python3 ./network/network-support/qnx_vm.py -- qemu-system-x86_64 \
  -accel tcg -m 512 -display none -kernel "$ifs_image" \
  -drive "file=$disk_image,if=ide"
```

`--` 뒤에 QEMU 실행 파일과 옵션을 인자 배열로 전달한다. 프로젝트가 이미지·메모리·CPU·콘솔·로그·모니터·캡처·PID 파일·기동/정상 종료 시점을 관리한다. 기존 `-object filter-dump`에는 `qnx.vm.links[연결 ID].netdev`를 읽어 넘길 수 있다. 프로젝트가 전달하는 `-device`에는 비네트워크 장치만 지정한다. `-net`, `-nic`, `-netdev`, `netdev`나 `mac`을 지정하는 `-device`, `-readconfig`는 받지 않는다. [QEMU 명령 옵션](https://www.qemu.org/docs/master/system/invocation.html)

보조 파일은 기본 Linux 공간에서 상위 TAP을 열고 Peer namespace에서 하위 TAP을 연다. QEMU namespace로 전환한 뒤 생성된 TAP FD·netdev·NIC 모델·MAC을 추가하고 `exec`한다. 연결 준비나 `exec`가 실패하면 열린 FD를 닫는다. `exec` 이후에는 QEMU가 PID·FD와 종료 코드를 관리한다. 생성 폴더와 시스템 Python 3를 사용하며, 호출 시 bjVNet 설치·import와 편집용 JSON은 필요 없다. 현재 배포 파일로 호출하기 전에 망과 배포 파일을 같은 정의로 맞춘다.

기존 직접 TAP 연결 코드는 이 호출로 교체한다. 프로젝트의 캡처에서 netdev를 써야 하면 접속 정보 v3으로 전환한다. VM을 종료한 뒤 기존 규칙대로 망을 정리한다.

## 망의 시작·종료 주체

대상 프로젝트는 실행 전에 다음 두 방식 중 하나를 명시적으로 선택한다. 새 모드 필드나 bjVNet 명령을 만드는 것이 아니라 기존 프로젝트 실행기의 책임을 정하는 규칙이다.

| 방식 | 프로젝트 실행기의 순서 | 망 종료 주체 |
|---|---|---|
| 프로젝트가 망을 준비 | `start` 성공 → 앱·모델/VM 기동 → 앱 준비·시험 → 자신이 띄운 앱·VM 종료 → `stop` | 망을 시작한 프로젝트 실행기 |
| 이미 준비된 망을 사용 | `check` 성공 → 자신의 앱·모델 기동 → 앱 준비·시험 → 자신의 앱·모델 종료 | 원래 망을 관리하는 사용자나 실행기 |

`start` 자체에 준비 확인이 포함된다. 이미 준비된 망을 쓰거나 이후 시점에 상태를 다시 확인하려면 `check`를 호출한다.

`check` 실패를 보고 자동으로 `start`하거나, `check` 성공을 소유권 인수로 해석하지 않는다. `start` 실패 시 앱을 띄우거나 기존 망을 자동 종료하지 않는다. 이미 실행 중이거나 정리가 남은 망은 오류를 확인해 원래 관리 주체가 처리한다.

실패·중단 시에도 앱·VM을 먼저 종료한다. namespace 안에 다른 프로세스가 남았다고 임의로 PID를 죽이거나 NIC·namespace를 직접 삭제하지 않는다. 생성 스크립트는 실제 스크립트 경로별로 `/run/bjvnet/`에 실행 기록을 두고 정상 종료하면 지운다. 실행 중에는 스크립트 이름과 경로를 유지한다. 기존 버전으로 실행 중인 망은 갱신 전에 기존 스크립트로 종료한다. 새 버전은 프로젝트에 남은 `.network.state/`를 읽거나 삭제하지 않는다. GUI를 닫는 일과 망을 종료하는 일은 별개다.

## 의존하지 않을 내부 구현

`network-support/`에서 공식 호출 대상으로 문서화한 `qnx_vm.py`와 게스트 설정용 `guest-network.sh`를 사용할 수 있다. 그 외 보조 파일과 상태 폴더 구조·PID·소켓·실행 사본·내부 환경 변수는 생성기의 구현이다. 보조 폴더를 통째로 배포한다.

QEMU 참고 명령은 사람이 기동 조건을 확인하는 자료다. 자동화에는 위 QNX 연결 CLI를 사용한다.

VM 이미지·SDK·드라이버·앱 바이너리는 생성 폴더에 포함하지 않는다. 해당 파일과 기동 환경은 대상 프로젝트가 준비한다.

도구 CLI는 기존 사용자를 위해 호환 경로를 제공한다. 대상 프로젝트는 생성 폴더의 `network.sh`, 그리고 QNX VM을 연결할 때 위의 QNX 연결 CLI를 호출한다.

## 갱신과 기능 추가 판단

1. 설정을 바꿀 때는 GUI에서 읽고 저장해 생성물을 함께 갱신한다. 대상 프로젝트는 JSON과 생성물 변경을 하나의 변경으로 검토한다. 갱신 과정에서 망을 자동 기동하지 않는다.
2. 도구를 업데이트할 때 대상 프로젝트가 자동으로 최신 생성물을 받지 않는다. 기존 앱·VM·망을 종료한 뒤, 선택한 도구 버전으로 재생성해 차이를 검토한다. 기존 가이드는 보존되므로 새 계약은 이 문서도 확인한다.
3. 기존 JSON 필드나 명령의 의미를 조용히 바꾸지 않는다. 변경이 필요하면 지원 스키마·기존 생성물 영향·이행 방법을 함께 명시한다. v1과 v2는 현재 지원 구성이 다르므로 버전 숫자만 보고 자동 전환하지 않는다.
4. 여러 프로젝트에서 반복되는 네트워크 기능은 생성기에 반영한다. 소비 프로젝트가 같은 네트워크 구성·중계·소유 자원 정리 코드를 다시 만들게 하지 않는다. 새 파일·API는 실제 공유 책임이 있을 때만 추가한다.
5. 지원하지 않는 구성을 사용하려고 가짜 QNX 설정을 채우거나 생성 스크립트를 패치하지 않는다. 현재 v2는 자유 veth 연결이며 자유 라우트/NAT와 Linux 전용 라우팅 구성 확대는 남은 기능이다. QNX 게스트 부팅·통신 역시 검증 완료 범위가 아니다.

문서 변경에는 문서 확인, 동작 변경에는 해당 계약과 실패 경로에 필요한 검사만 수행한다. 전체 검사와 CI 완료 대기는 사용자의 요청을 따른다.
