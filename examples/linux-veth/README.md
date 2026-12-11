# 두 Linux namespace의 veth 연결

Linux namespace 두 개를 veth 하나로 직접 연결하는 기본 예제입니다. GUI의 **Linux veth 예제 열기**와 같은 구성이며, 설정 원본은 [environment.json](environment.json)입니다. GUI 저장 시 `network.sh`와 `network-support/`의 보조 파일도 갱신됩니다. 다른 프로젝트에 가져갈 때는 보조 폴더도 함께 복사합니다.

```text
bjvnet-net-a                                  bjvnet-net-b
net0 · 198.18.0.1/30 ─────── veth ─────── net0 · 198.18.0.2/30
```

프로젝트 적용 방법은 [ENVIRONMENT.md](ENVIRONMENT.md), 처음부터 순서대로 진행하려면 [따라 하기 가이드](../../docs/user-guide.md)를 참고하세요.

## 망 시작과 echo 빌드

아래 명령은 이 예제 폴더에서 실행합니다. Bash·Python 3·iproute2·flock·sha256sum·sudo와 C 컴파일러가 필요합니다.

```sh
cd examples/linux-veth
mkdir -p build
cc -std=c99 -Wall -Wextra -O2 echo.c -o build/echo
./network.sh start linux
```

`NETWORK_READY`가 나오면 링크·주소 구성이 확인된 것입니다. 서버는 아직 시작되지 않았습니다.

## TCP/UDP 통신 확인

[echo.c](echo.c)는 받은 데이터를 그대로 돌려주는 작은 서버와 원문 일치를 검사하는 클라이언트입니다. 이 예제의 통신 확인용 샘플이며 GUI나 응용 프로토콜에 의존하지 않습니다.

위 터미널에서 서버를 시작합니다.

```sh
sudo ip netns exec bjvnet-net-b ./build/echo server 198.18.0.2 7000
```

`ECHO_READY tcp+udp`가 보이면, 다른 터미널도 같은 `examples/linux-veth` 폴더로 이동해 실행합니다.

```sh
sudo ip netns exec bjvnet-net-a ./build/echo check 198.18.0.2 7000 'hello network'
```

TCP와 UDP 모두 보낸 바이트와 응답이 같으면 `ECHO_OK tcp+udp payload matched`와 종료 코드 0이 나옵니다. 연결 실패·시간 초과·원문 불일치는 0이 아닌 종료 코드입니다. 서버는 최대 16개의 TCP 연결을 처리하는 소규모 예제입니다.

## 종료

서버 터미널에서 **Ctrl+C**를 눌러 `ECHO_STOPPED`를 확인한 뒤 망을 종료합니다.

```sh
./network.sh stop
```

서버가 namespace 안에서 동작 중이면 망 종료를 거절합니다. 서버를 먼저 종료하고 다시 시도하세요. 생성 스크립트는 echo 서버를 자동 실행하거나 종료하지 않습니다.
