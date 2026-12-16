# environment.json 계약

두 JSON 파일의 첫 `_note`는 사람이 읽는 안내 문자열이다. 기존 파일은 이 필드 없이 열 수 있다. 텍스트 편집기로 `environment.json`을 수정했다면 GUI에서 다시 열고 저장해 `endpoints.json`·`network.sh`·`network-support/`를 함께 갱신한다.

[생성기 역할과 대상 프로젝트 연동 규칙](project-integration.md)을 함께 따른다. 이 문서는 설정 데이터 구조를 정의하며, 대상 프로젝트의 실행 연결점은 생성 폴더의 `network.sh start/check/stop`이다. 프로그램 실행에 필요한 설정 필드만 참조하고 내부 모듈·상태 기록을 연동 API로 사용하지 않는다.

저장 결과는 `environment.json`, `endpoints.json`, `network.sh`, `edit-network.sh`, `ENVIRONMENT.md`, `network-support/`로 구성한다. 실행 배포에는 `network.sh`·`endpoints.json`·`network-support/`가 필요하다. GUI 저장 시 JSON·스크립트·필요한 보조 파일을 함께 갱신한다. 편집 원본은 JSON 하나이며 생성물은 직접 편집하지 않는다. 실행에는 Bash·iproute2·flock·sha256sum·Python 3, 라우팅/NAT에는 iptables가 필요하다.

보조 폴더에는 설정 변경·호스트 주소 충돌 검사용 `check.py`와 생성 표시 `.bjvnet-generated`가 있다. v1에는 공식 QEMU 연결용 `qnx_vm.py`와 그 연결 데이터 `qnx-network.json`, vmxnet3 구성에는 `guest-network.sh`도 생성한다. 생성 파일은 해시로 확인하며, 누락·수정된 파일이 있으면 관리자 인증·망 변경 전에 시작을 거절한다. 별도 내보내기는 `<스크립트 이름>-support/`를 스크립트 옆에 둔다.

JSON만 있는 폴더나 새 폴더에 저장하면 스크립트·가이드·보조 폴더도 생성한다. 기존 가이드는 보존한다. bjVNet 생성 표시가 없는 `network.sh`나 보조 폴더와 충돌하면 JSON을 포함해 저장하지 않는다. 생성 파일의 심볼릭 링크는 따라가지 않는다. 저장 오류가 나면 이미 교체한 파일을 복구한다. 생성 목록에서 제외된 QNX 파일은 정리하고, 보조 폴더의 그 밖의 사용자 파일은 보존한다.

`network.sh start linux|qnx`, `check linux|qnx`, `stop`을 제공한다. `check`는 생성된 접속 정보를 확인하고 편집용 JSON이 있으면 생성 정의와 비교한 뒤 namespace·인터페이스 UP·IPv4/prefix·필수 경로/NAT/forwarding을 읽기 전용 조회한다. 정상이면 `NETWORK_CHECK_OK`와 종료 코드 0, 실패하면 이유와 1을 출력한다. 실행 기록이나 소유권은 요구하지 않으며 상태 폴더를 만들거나 자원·앱·UDP 중계를 변경하지 않는다. 설정 불일치는 GUI에서 다시 읽고 저장해 해결한다. QNX는 호스트만 확인한다. v2는 Linux만 지원한다. 앱·VM을 자동 실행하지 않는다. `NETWORK_READY`는 링크·주소와 필요한 경로·NAT 확인이며 통신 성공과 구분한다. echo는 별도 진단 프로그램이다.

## v2: 자유 Linux 그래프

필수 최상위 키는 `schema_version`, `name`, `nodes`, `ports`, `links`, `layout`이며 `udp_relays`는 선택 사항이다.

```json
{
  "schema_version": 2,
  "name": "two nodes",
  "nodes": {
    "left": {"name": "A", "kind": "namespace", "namespace": "demo-a"},
    "right": {"name": "B", "kind": "namespace", "namespace": "demo-b"}
  },
  "ports": {
    "a": {"node": "left", "name": "net0", "addresses": ["198.18.0.1/30"]},
    "b": {"node": "right", "name": "net0", "addresses": ["198.18.0.2/30"]}
  },
  "links": {"wire": {"kind": "veth", "a": "a", "b": "b"}},
  "layout": {}
}
```

노드는 `namespace` 또는 기존 기본 공간을 의미하는 `host`이다. host의 namespace는 빈 문자열이다. 포트는 선언한 노드와 IPv4/prefix 목록을 참조한다. veth 포트는 peer 하나와 연결한다. 같은 namespace의 포트 이름과 주소 중복을 거절한다. 실행하려면 모든 포트가 연결되어 있어야 한다. 빈 그래프와 연결 중인 그래프도 프로젝트로 저장할 수 있으며, 이때 생성한 스크립트는 시작 시 미완성 이유를 표시하고 관리자 인증·망 변경 전에 종료한다.

## v1: Linux/QNX 상·하위 구성

필수 최상위 키는 `schema_version`, `name`, `host`, `nodes`, `network`, `execution`, `layout`이며 `udp_relays`는 선택 사항이다. [Linux/QNX 라우팅 예제](../examples/linux-qnx-routed/environment.json)를 기준으로 한다.

| 위치 | 의미 |
|---|---|
| `host.interface`, `host.windows_ip` | 외부 클라이언트가 접속하는 호스트 NIC와 주소 |
| `nodes.linux`, `nodes.qnx`, `nodes.peer` | Linux 노드·QEMU 프로세스·하위 Peer의 namespace 이름 |
| `network.addresses` | `snat`, `probe`, `dut_up`, `dut_down`, `peer`의 IP/prefix |
| `network.linux` | `router`, `up`, `down`, `peer` veth 끝점 이름 |
| `network.qnx.up/down` | 호스트 TAP, 게스트 NIC 이름, QEMU netdev, 모델, MAC |
| `network.udp_port/tcp_port`, `nat_prefix`, `broadcast_ip` | 네트워크 전달 정책과 관리 chain 이름 |
| `execution.qnx` | QEMU 실행 파일·가속·CPU·메모리·커널·디스크 경로 |

Linux는 기본 호스트 공간과 같은 커널의 namespace를 veth로 연결한다. QNX는 별도 게스트 OS이며 상위 TAP → QEMU netdev → 게스트 NIC, 하위 Peer TAP → QEMU netdev → 게스트 NIC로 연결한다. 중간 bridge를 임의로 추가하지 않는다. net0/net1은 QEMU 매핑 이름으로 게스트 카드 안에 표시한다.

QNX 기동 명령은 참고 출력이다. 이미지와 게스트 초기화는 프로젝트에서 준비한다. vmxnet3 매핑에는 vmx0/vmx1에서 선언한 NIC 이름·IP·호스트 반환 경로를 설정하는 게스트 스크립트를 생성한다. 이 스크립트는 NIC 드라이버를 시작하거나 이미지를 만들지 않는다. 다른 NIC 모델은 호스트 TAP/QEMU 설정을 보존하지만 게스트 초기화 코드는 직접 준비한다.

응용 프로그램의 바이너리·빌드 설정·프로토콜·시험 판정은 이 계약에 포함하지 않는다.

## 접속 정보 출력

선택적 `endpoint_output`은 `endpoints.json`의 대상·형식과 GUI에 표시할 구성 대상을 정한다. GUI의 **환경 편집**에서 **구성 보기·접속 정보 대상**과 **접속 정보 형식**을 선택한 뒤 저장한다. 스크립트의 기동 대상은 환경 스키마가 정한다.

```json
{
  "endpoint_output": {"target": "linux", "version": 1}
}
```

라우팅 구성에서는 대상에 `all`·`linux`·`qnx`를 지정할 수 있다. 자유 Linux 그래프는 Linux 접속 정보만 출력한다. 생략하면 모든 지원 대상과 기존 형식인 `version: 1`을 사용한다. `version: 2`에서는 실행 위치를 명시하고, `version: 3`에서는 포트 ID와 QNX VM 연결을 제공한다. [접속 정보 형식과 전환 방법](project-integration.md#설정-파일과-검증-범위)

## UDP 방송 중계: 선택 설정

v1·v2 모두 최상위에 선택적 `udp_relays` 목록을 추가할 수 있다. 기본값은 중계 없음이다. GUI의 **UDP 방송 중계…**에서 추가·삭제하고 행의 값을 더블클릭해 수정한다. 적용 후 저장하고 망을 다시 시작한다. 기본 예제는 중계를 켜지 않는다.

다음은 Linux/QNX 라우팅 예제에 추가하는 설정이다. 목적지 주소는 실제 프로젝트에 맞춘다. `target`이 현재 시작 대상인 행만 실행한다. 자유 Linux 그래프(v2)는 `linux`만 허용한다.

```json
"udp_relays": [
  {
    "target": "linux",
    "namespace": "",
    "interface": "veth-uplink",
    "destinations": ["198.18.0.1", "192.0.2.1"]
  },
  {
    "target": "qnx",
    "namespace": "",
    "interface": "tap-uplink",
    "destinations": ["198.18.0.1", "192.0.2.1"]
  }
]
```

`namespace`가 비면 기본 호스트 공간이며, 다른 namespace도 이름으로 지정할 수 있다. 같은 대상·namespace·인터페이스는 한 행에서 여러 목적지를 지정한다. 중계는 해당 Linux 공간의 Ethernet 인터페이스에서 들어온 IPv4 UDP 방송만 복제한다. 수신 인터페이스의 주소 대역에 해당하는 directed broadcast와 `255.255.255.255`를 인식하고, 송신 방향의 프레임·일반 유니캐스트·다른 인터페이스의 패킷은 복제하지 않는다. **UDP 포트나 응용 프로토콜 필터는 없다.**

각 복제 패킷은 원래 송신 IPv4·송수신 UDP 포트·payload를 사용하며 목적지 IP를 지정한 유니캐스트로 바꾼다. TTL은 1 줄이며 만료 패킷은 버린다. 이후 기존 라우팅·방화벽·NAT가 적용되므로 NAT에 의해 최종 송신 주소가 바뀔 수 있다. 응답을 재중계하거나 반환 경로·새 라우트·NAT를 자동 생성하지 않는다. 필요한 반환 경로와 전달 정책은 사용하는 망에서 준비한다.

지원 범위는 송신 IPv4가 지정된 Ethernet의 완전한 비분할 IPv4 UDP datagram이다. 송신 주소가 `0.0.0.0`인 패킷, IPv6·멀티캐스트·조각 재조립·태그가 붙은 Ethernet 프레임의 직접 해석은 지원하지 않는다. IP 헤더를 새로 만들고 IPv4 UDP checksum은 0으로 보내므로 wire 원문 재생 도구가 아니다. QNX에서도 중계 프로세스는 Linux 호스트의 TAP 쪽에서만 실행한다.

설정이 있으면 `network-support/udp_relay.py`와 `udp-relays.json`을 생성한다. 후자는 자동 생성 데이터로 직접 편집하지 않는다. 다른 보조 파일과 함께 해시 확인·동시 저장·실패 복구·실행 당시 사본 보관 대상이며, 설정을 제거하고 저장하면 현재 보조 폴더에서 두 파일을 정리한다. 기존 망은 시작 당시 사본으로 종료한다.

`start`는 인터페이스 UP·종류·목적지 경로와 raw socket 준비를 확인하고 중계를 시작한다. `UDP_RELAY_READY`는 그 기동 시점의 소켓 준비이며 실제 전달 성공이나 계속 실행 중이라는 증거가 아니다. 중계 초기화 실패는 망 기동 실패로 처리한다. `stop`은 pidfd·시작 시각·고유 실행 토큰·부팅/PID/network/mount namespace 기록을 대조해 소유 중계만 정상 종료한다. 사용자가 별도로 실행한 프로그램이 namespace에 남아 있으면 망 삭제는 계속 거절한다. 실행 기록과 중계 오류 로그는 상태 폴더의 `udp-relays/`에 둔다. pidfd를 지원하는 Linux 커널이 필요하다.

## 배치와 실행 기록

`layout`은 보기별 박스 위치·크기, 면 접점, 수동 꺾임, 보기 범위를 저장한다. JSON Pointer의 출처는 이 JSON을 가리킨다. GUI 표시용 모델을 파일에 중복 저장하지 않는다.

**상태 확인**은 현재 편집본이 가리키는 namespace·NIC·호스트 TAP을 읽기 전용으로 조회한다. 관측 결과와 조회 시각은 JSON이나 `layout`에 저장하지 않는다. 실행 설정·보기·파일·실행 단계가 바뀌면 이전 표시를 현재 상태로 재사용하지 않는다. 권한 오류는 부재와 구분하며, QNX 게스트 NIC와 외부 앱은 미조회로 남긴다.

생성 스크립트는 layout을 제외한 설정 해시를 확인한다. 외부 편집으로 달라졌다면 GUI에서 다시 읽고 저장해야 시작할 수 있다. 시작 시 `/run/bjvnet/` 아래 스크립트 경로별 임시 폴더에 소유 기록·network/mount namespace·Bash 사본과 `support/`의 보조 파일 사본을 보관한다. 종료는 현재 보조 파일을 검사하기 전에 저장된 정의로 넘어가므로 원본 JSON·보조 폴더가 손상되거나 GUI에서 수정되어도 정리할 수 있다.

기존 NIC·namespace·route·관리 chain과 충돌하면 시작을 거절한다. 종료는 namespace inode·포트 ifindex 등을 대조하고, namespace에 프로세스가 남아 있으면 삭제를 거절한다. 상태 폴더는 실행 중 이동·삭제하거나 버전 관리하지 않는다. 과거 READY 로그나 PID 파일만으로 실행 중이라고 표시하지 않는다.
