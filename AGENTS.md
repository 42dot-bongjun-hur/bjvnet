# bjVNet 작업 지침

## 목적

- 독립적인 Linux/QNX 네트워크 GUI 도구다. 특정 응용 프로토콜·서버·시험 도구에 의존하지 않는다.
- 작업 전 README.md, docs/network-examples.md를 읽는다.
- GUI 기본 예제와 신규 프로젝트는 examples/linux-veth의 일반 Linux veth 망이다. examples/linux-qnx-routed는 Linux/QNX 상·하위 망이다. 각 예제의 echo.c는 POSIX C TCP/UDP 통신 확인용 샘플이다.
- Python 3.10+와 PySide6 Qt Widgets를 사용한다. 프로젝트 전용 가상환경에서 검증한다.

## 구현 경계

- 사용자 편집 원본은 environment.json 하나다. GUI 저장 시 network.sh를 함께 갱신한다. 배포 단위는 JSON·network.sh·ENVIRONMENT.md 세 파일이다.
- 네트워크 생성 명령은 v2의 공통 명령 계획과 v1의 templates/network.sh를 사용한다. 같은 명령을 소비 프로젝트나 생성기에 다시 구현하지 않는다.
- bjvnet는 데이터 계약·구성도 모델·명령 계획·네트워크 실행·상태·소유 자원 정리만 담당한다. 응용 서버·프로토콜 판정·프로젝트 빌드 검사는 넣지 않는다.
- network.sh는 start/stop만 제공한다. 관리자 인증은 터미널에서 받는다. 앱·echo 서버·VM을 자동 실행하지 않는다.
- QNX는 호스트 TAP 준비와 QEMU 명령 생성까지다. vmxnet3의 게스트 네트워크 설정은 생성하되 드라이버·이미지·SDK·실제 VM은 프로젝트가 준비한다. 호스트 성공과 게스트 성공을 구분한다.
- Linux namespace의 veth와 QNX 게스트의 TAP 연결을 구분한다. net0/net1은 QEMU 매핑이다. 독립 bridge·라우터 namespace를 임의로 추가하지 않는다.
- JSON은 데이터로 검증한다. 셸로 실행하거나 source해서 읽지 않는다. 변수 출력에는 검증된 키와 셸 인용을 사용한다.
- 파일 구성·실행 기록·현재 관측 상태를 구분한다. 과거 READY나 PID 파일만으로 실행 중이라 하지 않는다. 미조회 대상은 조회하지 않음으로 표시한다.
- 배치는 layout에 저장하며 실행 설정과 분리한다. 표시 모델을 중복 저장하지 않는다.
- 호출만 전달하는 래퍼·별칭·중계 계층을 만들지 않는다. 응집된 기능을 실익 없이 패키지·모듈·인터페이스로 나누지 않는다. 범용 플러그인 프레임워크를 먼저 만들지 않는다.
- 외부 프로젝트는 별도 지시 없이 수정·브랜치 변경·서비스 실행하지 않는다. 기존 자원 소유·정상 종료 계약을 보존한다.

## 검증과 공유

- 일반 회귀 검사와 GUI 시작은 시험망을 자동 기동하지 않는다. 실기동 검사는 scripts/check_network_scripts.py, scripts/check_network.py로 독립 user/net/mount/PID namespace에서 수행한다.
- 명령·주소 확인은 네트워크 준비, echo 원문 일치는 별도 통신 증거다. Linux echo와 QNX 게스트 실기동 결과를 섞지 않는다.
- 생성·이동·GUI 저장·설정 불일치·실패 정리·사용 중인 자원 보존을 필요한 범위에서 검증한다.
- 공유 문서에 개인 경로·사내 URL·과거 작업 로그를 누적하지 않는다. 현재 동작과 실제 검증·남은 범위를 기록한다.
- 명시적 지시 전에는 stage/commit/push/원격 연결·공개 배포를 하지 않는다.
