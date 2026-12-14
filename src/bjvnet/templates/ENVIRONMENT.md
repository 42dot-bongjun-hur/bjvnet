# 네트워크 프로젝트 사용 가이드

평소 수정할 파일은 **environment.json 하나**입니다. bjVNet으로 편집·저장하면 network.sh와 network-support/의 보조 파일도 함께 갱신됩니다. 프로젝트 폴더 전체를 함께 관리·복사합니다.

| 파일 | 역할 |
|---|---|
| environment.json | 사용자 설정: 노드·NIC·주소·연결, 필요한 경우 QEMU 설정 |
| network.sh | 자동 생성: 네트워크 시작·읽기 전용 확인·종료. 직접 수정하지 않음 |
| ENVIRONMENT.md | 프로젝트 적용 가이드 |
| network-support/check.py | 자동 생성: 설정 변경·호스트 주소 충돌 검사 |
| network-support/qnx_vm.py | Linux/QNX 구성에 생성: 호스트 TAP의 열린 FD를 QEMU에 전달 |
| network-support/guest-network.sh | 지원하는 QNX NIC 구성에 생성: 게스트 주소·경로 설정 |

보조 폴더의 `.bjvnet-generated`는 생성 파일 목록입니다. 생성 파일은 직접 수정하지 않습니다. 별도 스크립트 내보내기는 `<스크립트 이름>-support/`를 함께 생성하므로 두 항목을 같이 옮깁니다.

## 시작과 종료

```sh
./network.sh start linux
./network.sh check linux
# 필요한 프로그램과 통신 검사는 별도로 실행
./network.sh stop
```

Linux/QNX 구성(v1)은 같은 스크립트에서 `start qnx`도 선택할 수 있습니다. 자유 Linux 그래프(v2)는 Linux만 지원합니다. sudo 인증은 터미널에서 받습니다. 실행 시스템에는 Bash·iproute2·flock·sha256sum·Python 3가 필요하며 라우팅/NAT 구성에는 iptables가 필요합니다. GUI와 가상환경은 망 실행 시 필요하지 않습니다.

`./network.sh check linux`는 현재 `environment.json`과 생성 정의의 일치를 확인한 뒤 namespace·인터페이스 UP·IPv4/prefix·필수 경로/NAT/forwarding을 조회합니다. 정상은 `NETWORK_CHECK_OK`와 종료 코드 0, 실패는 이유와 1입니다. 망이나 상태 파일을 변경하지 않으며 패키지 추가 설치 없이 프로젝트 파일만 사용합니다. 설정을 외부에서 바꿨다면 GUI에서 다시 읽고 저장해 생성물을 갱신합니다. QNX는 `check qnx`로 호스트 namespace·TAP·라우팅/NAT만 확인하며 게스트와 앱 통신은 별도입니다.

`NETWORK_READY`는 실제 링크·IPv4와 필요한 경로·NAT hook 확인까지 끝났다는 뜻입니다. **애플리케이션 준비나 통신 성공을 뜻하지 않습니다.** TCP/UDP echo 검사의 `ECHO_OK`는 별도 통신 결과입니다.

QNX는 호스트 TAP을 준비하고 QEMU 참고 명령을 출력합니다. VM은 자동 부팅하지 않습니다. VM 이미지·SDK·드라이버는 사용하는 프로젝트에서 준비합니다. 기본 vmxnet3 매핑의 `guest-network.sh`는 저장 시 보조 폴더에 생성하고, 시작 시 상태 폴더의 `support/`에도 보관합니다. NIC 드라이버와 초기 NIC가 준비된 게스트에서 실행하는 설정 파일이며 OS 부팅을 대신하지 않습니다.

GUI의 **터미널에서 시작/종료**도 같은 스크립트를 하단 Bash 터미널에서 실행합니다. 명령·sudo 비밀번호를 직접 입력할 수 있으며 Ctrl+C로 명령을 중단합니다. GUI를 닫아도 망은 유지되므로 같은 프로젝트의 `network.sh stop`으로 종료합니다.

## GUI 편집

v2는 `nodes`, `ports`, `links`를 편집합니다. v1은 `host`, `nodes`, `network`, `execution.qnx`를 편집합니다. `layout`은 실행 설정과 분리된 화면 배치입니다. 앱 바이너리·특정 프로토콜·시험 판정은 환경 파일의 계약에 포함하지 않습니다.

JSON만 있는 폴더에 저장하거나 다른 폴더에 `environment.json`으로 저장해도 스크립트·가이드·보조 폴더를 준비합니다. 기존 가이드는 보존하며 직접 작성한 `network.sh`나 생성 표시 없는 보조 폴더는 덮어쓰지 않습니다. 저장 실패 시 이미 교체한 파일도 복구합니다. 빈 망이나 연결 중인 망도 저장할 수 있지만, 완성하기 전에는 스크립트 시작이 거절됩니다.

외부 편집기로 JSON을 수정했다면 GUI에서 다시 읽고 저장합니다. JSON과 생성 기준이 다르거나 보조 파일이 누락·변경됐다면 망 변경 전에 시작을 거절합니다. 화면 배치만 바뀐 경우에는 망 설정 불일치로 취급하지 않습니다.

## 선택적 UDP 방송 중계

GUI의 **UDP 방송 중계…**에서 대상·수신 namespace·인터페이스·유니캐스트 IPv4 목적지를 지정하고 저장합니다. 빈 namespace는 호스트이며 포트 입력은 없습니다. `environment.json`의 `udp_relays`에 저장하고, 필요한 `network-support/udp_relay.py`와 `udp-relays.json`을 생성합니다. `start/stop`이 해당 대상의 소유 중계 프로세스도 함께 시작·종료하고 실패 때 정리합니다. Linux pidfd 지원이 필요합니다.

수신 인터페이스의 IPv4 UDP 방송을 모든 UDP 포트에 대해 복제합니다. 복제 시 송신 IP·두 포트·내용을 유지하며 기존 라우팅/NAT가 이후 적용됩니다. 반환 경로는 사용하는 망에서 준비합니다. IPv6·멀티캐스트·분할 패킷 재조립은 지원하지 않습니다. 중계 준비 로그는 실제 전달 성공이나 현재 실행 상태와 구분합니다.

## 기존 프로젝트와 연결

bjVNet은 네트워크 설정 생성기·뷰어이며, 서버·ECU 모델·VM의 실행은 해당 프로젝트의 기존 실행기가 담당합니다. 실행 시 bjVNet 설치·import·GUI 상주·공유 가상환경을 요구하지 않습니다. 시스템 네트워크 도구와 Python 3는 필요합니다.

프로젝트의 실행 진입점에서 다음 순서를 관리합니다.

1. `network.sh start`의 성공을 확인합니다.
2. `network.sh check`가 0인지 확인합니다.
3. 프로젝트의 프로그램이나 VM을 지정한 namespace·게스트에서 실행합니다.
4. 프로젝트의 앱 준비·통신·기능 검사를 수행합니다.
5. 자신이 실행한 프로그램·VM을 먼저 종료하고 `network.sh stop`을 실행합니다.

이미 준비된 망을 사용하는 프로젝트는 `check` 후 자신의 프로그램만 실행·종료하며 망 종료는 원래 관리 주체에 맡깁니다. `check` 성공은 소유권 인수가 아니고, 실패를 자동 `start`의 근거로 삼지 않습니다. `start` 실패 시 앱을 실행하거나 기존 망을 자동 종료하지 않습니다.

프로그램에 필요한 namespace·NIC·IP는 이 JSON의 필요한 필드만 표준 JSON 처리로 읽을 수 있습니다. 지원하는 스키마와 노드·포트 참조를 명시하고 값 자체를 별도 설정에 복제하지 않습니다. 앱 바이너리·실행 인자·시험 판정은 프로젝트 쪽에서 관리합니다. 출력 문구·내부 보조 파일 인자·상태 파일·PID를 파싱해 공통 실행 계약으로 삼지 않습니다. 명령의 종료 코드와 필요한 네트워크 설정만 사용합니다.

네트워크 생성 코드를 프로젝트 스크립트에 중복 작성하지 않습니다. 실패·중단 때도 같은 종료 순서를 따릅니다. 소유하지 않은 프로세스나 망은 인수하거나 종료하지 않습니다.

실행 중에는 `.<스크립트 이름>.state/`를 이동·삭제하지 않습니다. 이 폴더의 소유 기록과 시작 당시 Bash·보조 파일 사본을 사용해, 현재 JSON이 손상되거나 보조 폴더가 없어져도 원래 망을 종료합니다. namespace에 프로세스가 남아 있으면 종료를 거절합니다.

도구를 업데이트하거나 실행 명령·패키지 이름을 바꾸기 전에는 실행 중인 프로그램·VM과 망을 기존 실행 환경에서 먼저 종료합니다. 업데이트 뒤 기존 JSON을 GUI에서 다시 읽고 저장하면 생성 스크립트도 현재 도구 기준으로 갱신됩니다.

## 새 프로젝트 준비

```sh
bjvnet init --environment /path/to/project/environment.json --with-script
bjvnet-gui --environment /path/to/project/environment.json
```

기본 프로젝트는 두 Linux namespace를 veth로 연결합니다. GUI의 **프로젝트 예제 만들기…**에서도 같은 프로젝트 구성을 생성합니다. 기존 파일은 초기화로 덮어쓰지 않습니다. Linux/QNX 구성은 배포 저장소의 `examples/linux-qnx-routed`를 참고합니다.

생성된 `network.sh`에 포함된 bjVNet 코드에는 MIT 라이선스가 적용되며, 재배포할 때 스크립트 안의 고지를 유지합니다. 사용자 설정 데이터와 별도 응용 프로그램의 라이선스는 해당 프로젝트에서 정합니다.
