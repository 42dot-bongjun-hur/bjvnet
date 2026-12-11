# Linux / QNX 상·하위 네트워크

이 예제는 응용 프로토콜 없이 호스트 ↔ 대상 노드 ↔ 하위 Peer의 네트워크를 표현합니다. 설정은 [environment.json](environment.json) 하나이며 GUI 저장 시 network.sh도 갱신됩니다. 기본 사용법은 [ENVIRONMENT.md](ENVIRONMENT.md)를 따릅니다.

| 보기 | 상위 링크 | 하위 링크 |
|---|---|---|
| Linux | 호스트 veth-uplink ↔ bjvnet-linux의 veth-up-dut | bjvnet-linux의 veth-down-dut ↔ bjvnet-peer의 veth-downlink |
| QNX | 호스트 TAP tap-uplink → QEMU net0 → 게스트 vmx-uplink | bjvnet-peer의 TAP tap-downlink → QEMU net1 → 게스트 vmx-downlink |

주소는 상위 노드 `198.18.1.1/32`, 하위 노드 `198.18.2.1/24`, Peer `198.18.2.2/24`입니다. 호스트 송신·프로브는 `198.18.0.1/32`, `198.18.0.2/32`이며 TCP/UDP 예제 포트는 7000입니다. 외부 클라이언트 `192.0.2.1`과 host.interface는 사용하는 실제 호스트 환경에 맞춰 GUI에서 변경합니다.

```sh
./examples/platforms/network.sh start linux
./examples/platforms/network.sh stop

./examples/platforms/network.sh start qnx
./examples/platforms/network.sh stop
```

생성 스크립트는 echo 서버와 VM을 자동 실행하지 않습니다. [echo 안내](../echo/README.md)의 동일한 C 소스로 두 OS의 TCP/UDP를 확인합니다. QNX 이미지는 images/qnx-ifs.bin, images/qnx-disk.qcow2 위치를 기본으로 참고하며 프로젝트에 맞게 JSON에서 바꿉니다. 이미지·SDK는 포함하지 않습니다.

Linux 상·하위 echo와 QNX 호스트 TAP 준비·반환은 자동 검증 대상입니다. QNX 게스트의 실제 NIC·echo 통신은 별도 검증 대상입니다.
