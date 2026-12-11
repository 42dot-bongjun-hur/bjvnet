# 네트워크·echo 검증

기준 예제는 두 Linux namespace의 [Linux veth 예제](../examples/linux-veth/README.md), Linux/QNX 상·하위 네트워크의 [Linux/QNX 라우팅 예제](../examples/linux-qnx-routed/README.md)다. 각 예제 폴더의 `echo.c`로 TCP/UDP 통신을 확인한다. 두 샘플은 Linux/QNX 공용 POSIX C 소스다.

`NETWORK_READY`는 네트워크 구성 관측, `ECHO_READY`는 별도 서버 시작 알림, `ECHO_OK`는 클라이언트의 TCP/UDP 원문 일치 결과다. 서로 다른 증거이며 GUI는 서버 로그를 현재 망 상태로 해석하지 않는다.

## 자동 검사

- 일반 회귀 검사: 데이터 계약, GUI 편집·배치·저장, 생성물 재현, 스크립트 구문, 프로세스 소유와 종료, echo 루프백.
- `scripts/check_network_scripts.py`: 독립 user/net/mount/PID namespace에서 GUI 생성·저장, Linux/QNX 호스트 망, 실제 TCP/UDP echo, 폴더 이동, 설정 불일치 거절, 중복 기동 거절, 사용 중인 namespace 보존, 부분 실패 정리와 forwarding/NAT 반환.
- `scripts/check_network.py`: 격리 환경에서 GUI로 노드·포트·연결을 만들고 실행·통신·연결 변경·재실행·종료를 확인.

두 실기동 검사는 호스트 기본 망이나 외부 프로젝트를 변경하지 않는다. 입력 소스와 외부 namespace가 바뀌지 않았는지도 결과에 기록한다. 보고서는 `build/`에 남긴다.

## QNX와 플랫폼 한계

망 실행 호스트는 Linux이며 Windows에서는 WSL2가 필요하다. Windows 네이티브와 macOS의 망 실행은 지원하지 않는다. QNX는 Linux/QEMU 안의 게스트 대상이며 QNX 호스트용 GUI·실행기를 제공하지 않는다.

QNX는 호스트 TAP·주소·경로·NAT와 QEMU/게스트 네트워크 명령 생성을 검증한다. 실제 QNX 게스트의 echo는 SDK·이미지·드라이버·기동 환경이 필요하다. 현 실행 환경에는 qcc가 없어 QNX 빌드·게스트 부팅·게스트 NIC·echo는 미검증이다. Linux echo 성공을 QNX 성공으로 보고하지 않는다.

실제 외부 Windows 클라이언트 경로도 별도 검증 대상이다. 자동 검사의 외부 NIC는 격리 namespace에 만든 dummy 장치다. Windows 네이티브 GUI와 모니터별 배율 전환은 검증하지 않았다.
