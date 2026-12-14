# Linux / QNX 상·하위 라우팅·NAT 네트워크

이 예제는 응용 프로토콜 없이 호스트 ↔ 대상 노드 ↔ 하위 Peer의 네트워크를 표현합니다. 설정은 [environment.json](environment.json) 하나이며 GUI 저장 시 network.sh와 network-support/의 보조 파일도 갱신됩니다. 실행 배포에는 `network.sh`, [endpoints.json](endpoints.json), `network-support/`를 함께 사용합니다. GUI로 수정할 때는 이 폴더에서 `./edit-network.sh`를 실행해 `environment.json`을 엽니다. 기본 사용법은 [ENVIRONMENT.md](ENVIRONMENT.md)를 따릅니다.

| 보기 | 상위 링크 | 하위 링크 |
|---|---|---|
| Linux | 호스트 veth-uplink ↔ bjvnet-linux의 veth-up-dut | bjvnet-linux의 veth-down-dut ↔ bjvnet-peer의 veth-downlink |
| QNX | 호스트 TAP tap-uplink → QEMU net0 → 게스트 vmx-uplink | bjvnet-peer의 TAP tap-downlink → QEMU net1 → 게스트 vmx-downlink |

이 예제의 `endpoints.json`은 Linux와 QNX 접속 정보 v3을 제공합니다. 노드의 `ports`는 이름을 바꿔도 같은 ID로 접근할 수 있습니다. QNX VM의 Linux namespace와 상·하위 TAP ↔ 게스트 NIC 매핑은 `qnx.vm`에서 읽습니다. Linux 배포용 접속 정보만 필요하면 **환경 편집 → 구성 보기·접속 정보 대상 → Linux만**을 선택해 저장합니다.

주소는 상위 노드 `198.18.1.1/32`, 하위 노드 `198.18.2.1/24`, Peer `198.18.2.2/24`입니다. 호스트 송신·프로브는 `198.18.0.1/32`, `198.18.0.2/32`이며 TCP/UDP 예제 포트는 7000입니다. 처음 배치할 때만 GUI **환경 편집**에서 실행 호스트의 NIC와 외부 클라이언트 IP를 확인합니다. 샘플 값은 `host.interface=eth0`, `host.windows_ip=192.0.2.1`입니다. 값을 바꾸면 저장해 생성물을 갱신합니다. 앱이 쓸 주소와 포워딩 포트는 `endpoints.json`에 대상별로 표시됩니다.

생성 스크립트는 echo 서버와 VM을 자동 실행하지 않습니다. 이 폴더의 [echo.c](echo.c)로 두 OS의 TCP/UDP를 확인합니다. QNX 이미지와 VM 옵션은 VM을 실행하는 프로젝트가 지정합니다. 이미지·SDK는 포함하지 않습니다.

Linux 상·하위 echo와 QNX 호스트 TAP 준비·반환은 자동 검증 대상입니다. QNX 게스트의 실제 NIC·echo 통신은 별도 검증 대상입니다.

## 선택적 UDP 방송 중계

GUI에서 **UDP 방송 중계… → 중계 추가**를 선택하면 현재 보기의 호스트 수신 NIC와 호스트·외부 클라이언트 목적지를 기본으로 채웁니다. Linux는 `veth-uplink`, QNX는 호스트의 `tap-uplink`를 사용합니다. 실제 주소를 확인하고 저장하면 `network.sh start/stop`이 중계도 관리합니다. 기본 예제에는 켜져 있지 않습니다. 포트 필터 없이 원래 송수신 포트와 데이터를 복제하며, 응답과 최종 송신 주소는 기존 라우팅/NAT 정책을 따릅니다. [설정 계약과 한계](../../docs/environment-format.md#udp-방송-중계-선택-설정)를 확인하세요.

## Linux echo

아래 명령은 저장소 루트에서 실행합니다. 먼저 `host.interface`와 외부 클라이언트 주소를 실제 환경에 맞게 편집·저장합니다.

```sh
mkdir -p build/echo
cc -std=c99 -Wall -Wextra -O2 examples/linux-qnx-routed/echo.c -o build/echo/echo
./examples/linux-qnx-routed/network.sh start linux
./examples/linux-qnx-routed/network.sh check linux
sudo ip netns exec bjvnet-linux ./build/echo/echo server 0.0.0.0 7000
```

서버의 `ECHO_READY tcp+udp`를 확인한 뒤 다른 터미널도 저장소 루트로 이동해 상위·하위 링크를 각각 확인합니다.

```sh
./build/echo/echo check 198.18.1.1 7000 'upper link'
sudo ip netns exec bjvnet-peer ./build/echo/echo check 198.18.2.1 7000 'lower link'
```

서버가 받은 데이터를 그대로 돌려주고, 클라이언트가 TCP·UDP 각각 원문과 비교합니다. 두 명령에서 `ECHO_OK tcp+udp payload matched`와 종료 코드 0을 확인합니다. 실패·시간 초과·원문 불일치는 0이 아닌 종료 코드입니다.

서버 터미널에서 **Ctrl+C**를 눌러 `ECHO_STOPPED`를 확인한 뒤 망을 종료합니다.

```sh
./examples/linux-qnx-routed/network.sh stop
```

## QNX 게스트 echo

QNX용 echo는 같은 폴더의 소스를 QNX SDP의 대상 아키텍처에 맞는 qcc 환경에서 빌드합니다. 아래 명령은 저장소 루트 기준입니다.

```sh
mkdir -p build/echo
qcc -std=c99 -Wall -Wextra examples/linux-qnx-routed/echo.c -o build/echo/echo-qnx -lsocket
```

소켓 라이브러리 링크 옵션은 [QNX Linking your modules](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/devel_LINKINGYOUR.html)를 참고하세요. 바이너리는 사용하는 게스트 OS·아키텍처에 맞춰 준비합니다.

호스트에서 TAP을 준비합니다. 호스트용 `build/echo/echo`는 앞의 Linux 빌드 명령으로 준비합니다.

```sh
./examples/linux-qnx-routed/network.sh start qnx
./examples/linux-qnx-routed/network.sh check qnx
```

프로젝트가 준비한 IFS와 디스크 이미지의 경로를 지정해 QEMU를 실행합니다. 보조 파일이 두 TAP을 열어 QEMU의 NIC에 연결합니다. [지원하는 QEMU 옵션](../../docs/project-integration.md#qnx-vm-연결)

```sh
sudo -- python3 examples/linux-qnx-routed/network-support/qnx_vm.py -- qemu-system-x86_64 \
  -accel tcg -m 512 -display none -serial stdio \
  -kernel "$ifs_image" -drive "file=$disk_image,if=ide"
```

vmxnet3 드라이버와 vmx0/vmx1이 준비된 게스트에 아래 설정 파일과 `echo-qnx` 바이너리를 전달합니다.

```sh
cp examples/linux-qnx-routed/network-support/guest-network.sh build/echo/guest-network.sh
```

게스트에서 최초 네트워크 설정을 적용하고 서버를 실행합니다.

```sh
sh guest-network.sh
./echo-qnx server 0.0.0.0 7000
```

설정 스크립트는 기존 vmx0/vmx1을 JSON의 NIC 이름으로 바꾸고 IP·netmask·호스트 반환 경로를 적용합니다. 드라이버를 시작하거나 이미지를 만들지 않습니다. route add를 포함하므로 초기 설정 시 한 번 실행합니다.

호스트에서는 앞의 `check 198.18.1.1 7000`, 하위 Peer에서는 `check 198.18.2.1 7000` 명령으로 확인합니다. 종료는 **게스트 echo → VM → 호스트 `network.sh stop`** 순서입니다.

**검증:** Linux 빌드·상하위 TCP/UDP echo·정상 종료, QNX 호스트 TAP·명령 생성. **미검증:** QNX 빌드·게스트 부팅·게스트 NIC·echo. QNX 이미지·SDK는 포함하지 않습니다.
