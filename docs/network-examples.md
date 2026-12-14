# 네트워크·echo 검증

기준 예제는 두 Linux namespace의 [Linux veth 예제](../examples/linux-veth/README.md), Linux/QNX 상·하위 네트워크의 [Linux/QNX 라우팅 예제](../examples/linux-qnx-routed/README.md)다. 각 예제 폴더의 `echo.c`로 TCP/UDP 통신을 확인한다. 두 샘플은 Linux/QNX 공용 POSIX C 소스다.

`NETWORK_READY`는 네트워크 구성 관측, `ECHO_READY`는 별도 서버 시작 알림, `ECHO_OK`는 클라이언트의 TCP/UDP 원문 일치 결과다. 서로 다른 증거이며 GUI는 서버 로그를 현재 망 상태로 해석하지 않는다.

## 자동 검사

기본 [GitHub Actions CI](../.github/workflows/ci.yml)는 Ubuntu 24.04/Python 3.10에서 일반 회귀 검사와 소스·wheel 빌드 및 메타데이터 검사를 수행한다. 별도 가상환경에 wheel을 설치한 뒤 저장소 밖에서 CLI·GUI·프로젝트 템플릿을 확인한다. GUI 검사는 Qt offscreen을 사용한다. CI는 시험망을 기동하거나 패키지를 배포하지 않는다. 실기동 검사는 아래 두 스크립트로 별도 실행한다.

- 일반 회귀 검사: 데이터 계약, GUI 편집·배치·저장, 보조 파일을 포함한 생성물 재현, 스크립트 구문, 프로세스 소유와 종료, echo 루프백. 보조 파일 누락·수정·충돌·심볼릭 링크, 저장 실패 복구, 불필요해진 QNX 생성물 정리도 확인한다.
- 터미널 회귀 검사: 실제 PTY 입력·TTY 판별·비밀번호 무표시·Ctrl+C, 공백·따옴표가 있는 경로와 인자, 조회 정의의 임시 사본과 결과 전달·정리. 일반 검사는 네트워크를 시작하지 않는다.
- 상태 관측 회귀 검사: 실행 기록 없는 자원 조회, 권한 오류·부재 구분, 주소·종류 불일치, 미저장 편집본 조회와 응답 지연 시 폐기, QNX 호스트·게스트 구분.
- `scripts/check_network_scripts.py`: 독립 user/net/mount/PID namespace에서 GUI 생성·저장, Linux/QNX 호스트 망, 실제 TCP/UDP echo, 폴더 이동, 설정 불일치 거절, 중복 기동 거절, 사용 중인 namespace 보존, 부분 실패 정리와 forwarding/NAT 반환.
- `scripts/check_network.py`: 격리 환경에서 GUI로 만든 노드·포트·연결을 외부 실행기에서 기동하고, GUI 조회·통신·재실행·종료를 확인.

두 실기동 검사는 호스트 기본 망이나 외부 프로젝트를 변경하지 않는다. 입력 소스와 외부 namespace가 바뀌지 않았는지도 결과에 기록한다. 보고서는 `build/`에 남긴다.

`scripts/check_network_scripts.py`는 스크립트로 만든 기존 망을 GUI 하단 터미널의 읽기 전용 상태 명령으로 조회한다. 기동 전 부재·기동 후 UP·DOWN 전환·주소 불일치·종료 후 부재와 QNX TAP/게스트 구분을 확인한다. `scripts/check_network.py`는 생성한 `network.sh`로 외부에서 망을 준비하고 GUI의 현재 자원 표시와 비교한다. GUI를 닫은 뒤에도 외부 실행기에서 준비 확인과 망 종료가 가능해야 한다.

스크립트 실기동 검사는 보조 파일 누락 시 망 변경 전 거절, 실행 당시 보조 파일 사본 보관, 현재 JSON 손상·보조 폴더 누락 후에도 기존 망 종료를 확인한다. 재생성한 스크립트로 이전 실행을 종료하는 경우와 프로젝트 폴더 전체 이동도 포함한다.

UDP 중계 실기동도 `scripts/check_network_scripts.py`에 포함한다. 독립된 세 namespace에서 서로 다른 UDP 포트, 빈 데이터·바이너리 데이터, 두 목적지 복제, 원래 송신 IP·포트와 일반 라우팅 응답을 확인한다. 유니캐스트·다른 수신 인터페이스·송신 방향 제외, 다른 PID 보존, 두 번째 중계 시작 실패 시 첫 중계와 망 롤백, 중계 설정 제거·JSON 손상 후 실행 당시 사본으로 종료, 별도 앱이 남았을 때 망 보존·재시도도 검증한다. Linux veth와 QNX 호스트 TAP의 중계 시작·종료를 확인하며 QNX 게스트 방송 송신은 미검증이다.

## 생성 스크립트로 준비 확인

`./network.sh check linux` 또는 `check qnx`는 접속 정보 해시와 편집용 JSON이 있을 때 그 일치 여부, namespace·인터페이스 UP·IP/prefix와 필수 경로/NAT/forwarding을 읽기 전용으로 확인한다. 성공 0, 실패 이유와 1이며 상태 기록·GUI·추가 패키지 설치에 의존하지 않는다. QNX는 호스트만 확인하며 통신 성공은 echo 등으로 별도 확인한다.

## 실행 전 현재 자원 조회

GUI의 **상태 확인** 또는 다음 CLI를 사용한다. GUI는 자원 부재를 `없음(미생성)`, 권한 부족이나 명령 오류를 `조회 실패`로 표시한다. CLI는 기존 JSON 상태 `missing`과 `unavailable`을 반환한다.

```sh
.venv/bin/bjvnet status --environment examples/linux-veth/environment.json
.venv/bin/bjvnet status --environment examples/linux-qnx-routed/environment.json --target qnx
```

결과의 실행기·소유 기록과 `observation`의 현재 정의 기반 관측은 별개다. 실행기가 없더라도 기존 자원은 관측할 수 있다. 존재·UP·주소 일치만으로 소유권, 앱 준비나 통신 성공을 판정하지 않는다. GUI는 network/mount namespace가 다른 응답과 조회 도중 실행 설정이 달라진 응답을 현재 구성에 적용하지 않는다. 조회는 수동이며 결과에 조회 시각을 표시한다.

## QNX와 플랫폼 한계

망 실행 호스트는 Linux이며 Windows에서는 WSL2가 필요하다. Windows 네이티브와 macOS의 망 실행은 지원하지 않는다. QNX는 Linux/QEMU 안의 게스트 대상이며 QNX 호스트용 GUI·실행기를 제공하지 않는다.

QNX는 호스트 TAP·주소·경로·NAT와 QEMU/게스트 네트워크 명령 생성을 검증한다. 격리 환경에서 GUI로 이름과 MAC을 바꾼 생성 폴더를 사용해, 부팅 전 정지 상태의 QEMU에 두 TAP을 연결하고 캡처 파일 생성과 QMP 종료를 확인했다. QEMU가 실행되는 동안에는 망 종료를 거절했고 QEMU 종료 후에는 망이 정리됐다. 실제 QNX 빌드·게스트 부팅·게스트 NIC·echo는 미검증이다. SDK·이미지·드라이버·기동 환경이 필요하다.

실제 외부 Windows 클라이언트 경로도 별도 검증 대상이다. 자동 검사의 외부 NIC는 격리 namespace에 만든 dummy 장치다. Windows 네이티브 GUI는 검증하지 않았다.
