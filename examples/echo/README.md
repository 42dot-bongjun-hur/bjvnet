# TCP/UDP echo 진단

[echo.c](echo.c)는 Linux와 QNX에서 같은 소스로 빌드하는 작은 POSIX C 프로그램입니다. 받은 바이트를 TCP 스트림과 UDP 데이터그램으로 그대로 돌려줍니다. 앱 프로토콜·SDK·GUI 런타임에 의존하지 않습니다.

## Linux 골든 예제

저장소 루트에서 빌드하고 망을 준비합니다.

```sh
mkdir -p build/echo
cc -std=c99 -Wall -Wextra -O2 examples/echo/echo.c -o build/echo/echo
./examples/golden/network.sh start linux
```

한 터미널에서 서버를 실행합니다.

```sh
sudo ip netns exec bjvnet-net-b ./build/echo/echo server 198.18.0.2 7000
```

다른 터미널에서 확인합니다.

```sh
sudo ip netns exec bjvnet-net-a ./build/echo/echo check 198.18.0.2 7000 'hello network'
```

두 전송 방식에서 원문이 일치하면 `ECHO_OK tcp+udp payload matched`와 종료 코드 0을 출력합니다. 연결 실패·시간 초과·원문 불일치는 0이 아닌 종료 코드입니다. echo 서버는 최대 16개의 TCP 연결을 다루며 테스트용 소규모 진단에 사용합니다.

서버 터미널에서 Ctrl+C로 종료한 다음 망을 반환합니다.

```sh
./examples/golden/network.sh stop
```

## Linux 상·하위 링크

[platforms 예제](../platforms/README.md)를 시작한 후 `bjvnet-linux`에서 `server 0.0.0.0 7000`을 실행합니다. 호스트의 `check 198.18.1.1 7000`, `bjvnet-peer` namespace의 `check 198.18.2.1 7000`으로 상위와 하위 링크를 각각 확인합니다.

## QNX 게스트

QNX SDP를 준비하고 대상 아키텍처에 맞는 qcc 환경에서 빌드합니다.

```sh
qcc -std=c99 -Wall -Wextra echo.c -o echo-qnx -lsocket
```

QNX의 소켓 라이브러리 링크 옵션은 [QNX Linking your modules](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/devel_LINKINGYOUR.html)를 참고하세요. 컴파일러 타깃과 바이너리는 사용하는 게스트 OS·아키텍처에 맞춰 준비합니다.

호스트에서 `examples/platforms/network.sh start qnx`를 실행하고 출력된 QEMU 명령으로 준비한 VM을 별도로 부팅합니다. 기본 예제의 vmxnet3 드라이버와 vmx0/vmx1이 준비된 게스트에, 같은 JSON에서 생성한 설정과 echo 바이너리를 전달합니다.

```sh
.venv/bin/bjvnet command guest-network \
  --environment examples/platforms/environment.json > build/echo/guest-network.sh
```

게스트에서 최초 네트워크 설정을 적용하고 서버를 실행합니다.

```sh
sh guest-network.sh
./echo-qnx server 0.0.0.0 7000
```

설정 스크립트는 기존 드라이버의 vmx0/vmx1을 JSON의 NIC 이름으로 바꾸고 IP·netmask·호스트 반환 경로를 적용합니다. 드라이버를 시작하거나 이미지를 만들지 않으며, route add를 포함하므로 초기 설정 시 한 번 실행합니다.

호스트에서 `./build/echo/echo check 198.18.1.1 7000`, 하위 Peer에서 같은 프로그램의 `check 198.18.2.1 7000`으로 확인합니다. 종료는 게스트 echo 서버 → VM → 호스트 `network.sh stop` 순서입니다.

**현재 검증:** Linux 빌드·TCP/UDP echo·정상 종료. **미검증:** QNX 빌드·게스트 부팅·게스트 echo. qcc·QNX 이미지·SDK는 이 저장소에 포함하지 않습니다.
