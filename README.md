# 원격 디지털 도어락 (Remote Digital Doorlock)

**컴퓨터운영 기말 디자인 프로젝트 (2026년 2학기)** · **융합시스템공학과 2024026599 정윤재** (개인 단독 수행)

- **장비**: Raspberry Pi (Raspbian 13 Trixie) + Pi Camera Module v2 (`imx219`), Arduino Uno 키트 (SG90 서보모터, 4×4 택트 키패드, 초록/빨강 LED + 220Ω, 5V 수동부저)
- **최종 보고서 (PDF)**: [docs/컴퓨터운영_최종보고서_정윤재.pdf](docs/컴퓨터운영_최종보고서_정윤재.pdf)
- **최종 발표자료 (PPTX · 데모 영상 포함)**: [docs/컴퓨터운영_최종발표_원격도어락_정윤재.pptx](docs/컴퓨터운영_최종발표_원격도어락_정윤재.pptx)
- **Colab 요구사항·진행·최종 노트북**: [docs/원격디지털_도어락_디자인.ipynb](docs/원격디지털_도어락_디자인.ipynb)

| Arduino Uno + 브레드보드 실물 회로 | Raspberry Pi + Pi Camera v2 (`imx219`) |
| :---: | :---: |
| <img src="docs/img/01_arduino_wiring.jpg" width="420" /> | <img src="docs/img/02_rpi_camera.jpg" width="420" /> |

---

## 1. 요구사항 분석 및 구현 완성도 (100%)

| 번호 | 요구사항 | 구현 방식 및 실제 적용 스펙 | 상태 |
|---|---|---|---|
| **R-1** | 사용자 확인 및 모니터링 (실시간 카메라 스트리밍) | Pi Camera v2 (`imx219`) `Picamera2` 640×480 MJPEG (`/stream`) + **Tailscale VPN**으로 LTE 외부 접속 | 완료 (100%) |
| **R-2** | 원격 도어 제어 (잠금 해제 / 잠금) | Flask 로그인 인증(`1234`), `/unlock`·`/lock` API, `pyserial` → SG90 서보 90°/0°, 초록/빨강 LED, **5초 자동 잠금** | 완료 (100%) |
| **R-3** | 상태 알림 및 로깅 | Arduino 실제 결과 이벤트(`EVT:*`) 수신 → SQLite(`doorlock.db`) 저장, 웹 `/logs` 조회, **Telegram Bot** 실시간 푸시 | 완료 (100%) |
| **R-4** | 현장 물리적 제어 (통신 단절 대비) | Arduino 단독 4×4 택트 키패드(`1234#`) 비밀번호 검증, 3회 연속 오입력 시 30초 입력 차단, **Pi USB 분리 상태 단독 개폐** | 완료 (100%) |
| **R-5** | 시스템 간 통신 프로토콜 설계 | HTTP(웹↔Pi) + HTTPS(Pi→Telegram) + **USB Serial UART 9600bps** 텍스트 프로토콜 (`UNLOCK/LOCK/STATUS` ↔ `EVT/STATE/ERR`) | 완료 (100%) |

- 상세 문서: [요구사항 분석](docs/요구사항분석_원격도어락.md) · [진행 상황 보고](docs/진행상황보고_원격도어락.md) · [최종 보고서](docs/최종보고서_원격도어락_정윤재.md)

---

## 2. 시스템 아키텍처 및 역할 분담

```text
 [스마트폰 / 웹 브라우저 (Wi-Fi · LTE)]
        │  ① HTTP (Flask REST API + MJPEG) / Tailscale VPN
        ▼
 [Raspberry Pi (nemopi · Raspbian 13 Trixie)]  ── 두뇌 + 서버 (systemd 자동 실행)
   · Flask 웹서버 (로그인 인증, /unlock, /lock, /logs, /stream)
   · 카메라 스트리밍 (Pi Camera v2 imx219 → Picamera2 640×480 MJPEG)
   · 이벤트 로그 저장 (SQLite doorlock.db)
   · 실시간 푸시 알림 (Telegram Bot API, 비동기 스레드)
        │  ② USB Serial (UART, 9600bps, 8N1, /dev/ttyACM0, 한 줄 = 한 메시지)
        ▼
 [Arduino Uno (ATmega328P)]  ── 물리 제어 + 통신 단절 시 단독 동작
   · SG90 서보모터 = 잠금장치 (0° 잠금 / 90° 열림)
   · 초록 LED(열림) / 빨강 LED(잠김) + 220Ω 저항, 5V 수동부저
   · 4×4 택트 키패드 = 현장 비밀번호 입력 (Pi 없이도 단독 개폐)
```

- **역할 분담 원칙**: 판단·통신·저장은 Raspberry Pi, 물리 제어·현장 비밀번호 검증은 Arduino Uno.
- **실제 동작 기반 응답**: 서버가 명령 전송 직후 성공을 반환하지 않고, Arduino의 실제 동작 결과(`EVT:문 열림:<출처>`)를 수신한 뒤 응답(2초 타임아웃 시 504).

### Arduino Uno 확정 핀 배치 ([arduino/doorlock/doorlock.ino](arduino/doorlock/doorlock.ino))

| 부품 | Arduino 핀 | 역할 및 비고 |
|---|---|---|
| 4×4 키패드 행 (`R1~R4`) | `D9, D8, D7, D6` | 현장 비밀번호 입력 (`S1=1, S5=4, S15=#, S13=*`) |
| 4×4 키패드 열 (`C1~C4`) | `D5, D4, D3, D2` | M-F 점퍼선 8핀 직결 |
| SG90 서보모터 | `D10` (`5V`, `GND`) | 잠금장치 (0° 잠금 / 90° 열림) |
| 초록 LED (열림) / 빨강 LED (잠김) | `D11` / `D12` | 각 `220Ω` 저항 직렬 연결 |
| 5V 수동부저 | `A0` (디지털 출력) | `tone()` 입력음 · 열림음 · 오입력 경고음 |

### UART 텍스트 프로토콜 (`9600bps`, `8N1`, UTF-8, `\n` 구분)

| 방향 | 메시지 | 의미 |
|---|---|---|
| Pi → Arduino | `UNLOCK` / `LOCK` / `STATUS` | 잠금 해제 / 잠금 / 현재 상태 요청 |
| Arduino → Pi | `EVT:문 열림:<출처>` | 실제 열림 보고 (`REMOTE`, `KEYPAD`) |
| Arduino → Pi | `EVT:문 닫힘:<출처>` | 실제 닫힘 보고 (`REMOTE`, `AUTO`) |
| Arduino → Pi | `EVT:비번 오류:KEYPAD` / `EVT:입력 차단:KEYPAD` | 오입력 및 3회 연속 오류 30초 차단 보고 |
| Arduino → Pi | `STATE:LOCKED` / `STATE:UNLOCKED` / `ERR:UNKNOWN` | 상태 응답 및 미정의 명령 예외 처리 |

---

## 3. 실물 검증 결과 및 데모 영상 (7 / 7 통과)

| 요구사항 | 시험 항목 | 실측 결과 | 판정 | 데모 영상 |
|---|---|---|---|---|
| R-1 · R-2 | LTE 로그인 · 실시간 영상 · 원격 개폐 | Wi-Fi 해제 후 LTE+Tailscale 접속 → 로그인(`1234`) → `imx219` 실시간 영상 + `[열기]`/`[잠그기]` + 5초 자동 잠금 | 통과 ✅ | [00_lte_login_basic_demo.mp4](demo_videos/00_lte_login_basic_demo.mp4) |
| R-1 · R-3 | 실시간 영상 및 웹 출입 로그 갱신 | 원격·키패드·자동 잠금 이벤트가 웹 `최근 기록`에 실시간 반영 | 통과 ✅ | [01_lte_remote_stream.mp4](demo_videos/01_lte_remote_stream.mp4) |
| R-3 | Telegram 푸시 · SQLite 로그 | 원격·키패드·자동잠금·오류·차단 전 이벤트 3초 내 푸시 및 `/logs` 일치 기록 | 통과 ✅ | [02_telegram_lockout_logs.mp4](demo_videos/02_telegram_lockout_logs.mp4) |
| R-4 | 키패드 개폐 · 3회 입력 차단 | `1234#` 정상 개폐(`22:43:49`→`22:43:54`), 오입력 3회(`22:45:22~32`) 시 30초 차단 | 통과 ✅ | [03_keypad_hardware.mp4](demo_videos/03_keypad_hardware.mp4) |
| R-4 | **Pi 분리 단독 동작 (핵심)** | Raspberry Pi USB 완전 분리, Arduino 단독 전원으로 키패드 개폐·자동 잠금 | 통과 ✅ | [04_standalone_no_pi.mp4](demo_videos/04_standalone_no_pi.mp4) |
| R-5 | UART 명령 단위 시험 | `STATUS→STATE:LOCKED`, `UNLOCK→EVT:문 열림:REMOTE`, `LOCK→EVT:문 닫힘:REMOTE`, `abc→ERR:UNKNOWN` | 통과 ✅ | 시리얼 실측 통과 |

| LTE 실시간 스트림 (잠김) | 원격/키패드 열림 · 로그 | Telegram 푸시 배너 | Telegram 전체 이력 |
| :---: | :---: | :---: | :---: |
| <img src="docs/img/03_lte_web_stream.jpg" width="190" /> | <img src="docs/img/04_web_open_logs.jpg" width="190" /> | <img src="docs/img/05_telegram_push.jpg" width="190" /> | <img src="docs/img/06_telegram_history.jpg" width="190" /> |

| 4×4 키패드 현장 입력 · 3회 차단 | 라즈베리파이 USB 분리 단독 동작 |
| :---: | :---: |
| <img src="docs/img/07_keypad_test.jpg" width="380" /> | <img src="docs/img/08_standalone_no_pi.jpg" width="380" /> |

---

## 4. 프로젝트 진행 문제점 및 해결 노력

| # | 단계 | 발생 문제점 | 해결 방법 |
|---|---|---|---|
| 1 | 설계 | 하드웨어 작업 전 서버 검증 어려움 | 가상 Arduino 모드(`python3 app.py --mock`)를 구현해 프로토콜·인증·로그 사전 검증 |
| 2 | 설계 | 명령 전송과 실제 물리 동작 불일치 | 명령 전송 후 Arduino의 `EVT:*` 응답을 최대 2초 대기 후 반환(미응답 시 504) |
| 3 | 설계 | `delay(5000)` 사용 시 키패드·시리얼 블로킹 | `millis()` 비차단 타이머로 자동 잠금 및 30초 차단 구현 |
| 4 | 설계 | 영상 스트리밍·알림 전송으로 인한 지연 | Flask `threaded=True`, 시리얼 읽기 및 Telegram 전송을 독립 백그라운드 스레드로 분리 |
| 5 | 실물 | 4×4 PCB 키패드 `S15(#)`·`S3` 미인식 | `D2~D9` 핀 쌍 전수 스캔 진단 스케치로 `R4(D6)`·`C3(D3)` 접촉 불량 특정 후 점퍼선 교체·재결합 |
| 6 | 실물 | Apple Silicon Mac `avr-gcc` 빌드 오류 | Rosetta 2 설치 후 `arduino-cli` AVR 컴파일·업로드 정상화 |
| 7 | 실물 | Pi OS 13 (Trixie) PEP 668 및 `picamera2` 충돌 | `apt`(`python3-flask`, `python3-opencv`) 시스템 패키지 설치로 `picamera2`와 충돌 없이 통합 |
| 8 | 운용 | 전원 재인가 시 서버 중지 & 영상 코덱 호환성 | `systemd` 서비스(`doorlock.service`) 부팅 자동 실행 등록, 데모 영상 HEVC → H.264 변환 |

---

## 5. 실행 방법

### Arduino Uno
1. `Keypad` (Mark Stanley) 및 `Servo` 라이브러리 설치
2. [arduino/doorlock/doorlock.ino](arduino/doorlock/doorlock.ino) 업로드

### Raspberry Pi
```bash
sudo apt update && sudo apt install -y python3-flask python3-serial python3-requests python3-opencv
cd pi
TG_TOKEN="<YOUR_BOT_TOKEN>" TG_CHAT_ID="<YOUR_CHAT_ID>" python3 app.py
# 하드웨어 없이 가상 시험: python3 app.py --mock --no-camera
```

---

## 6. AI 활용 내역 및 핵심 최종 프롬프트

설계·코드 초안 단계에서 **Claude** (Anthropic), 실물 배선 안내·디버깅·라즈베리파이 배포·문서화 단계에서 **Antigravity** (Google Gemini)를 활용하였다.

1. **요구사항 분석 및 설계**
   > "원격 디지털 도어락 요구사항 5가지를 라즈베리파이(서버)와 아두이노(물리 제어)로 역할을 나눠 분석하고, 각 요구사항의 구현 방향과 확인 방법을 표로 정리해줘."
2. **펌웨어 · 서버 구현 및 가상 시험**
   > "요구사항 분석 문서의 Serial 프로토콜(UNLOCK/LOCK/STATUS, EVT/STATE/ERR)대로 Arduino 펌웨어와 Flask 서버를 작성하고, 하드웨어 없이 시험할 수 있는 가상 Arduino 모드를 추가해줘."
3. **실물 배선 · 키패드 진단 · 라즈베리파이 배포**
   > "아두이노 키트 구성품 기준으로 브레드보드 배선을 단계별 이미지로 안내해주고, 4x4 키패드 핀 인식 오류를 진단한 뒤 라즈베리파이 카메라 스트리밍·텔레그램 알림·Tailscale 외부 접속까지 연동해줘."
4. **최종 보고서 및 발표자료 제작**
   > "실물 검증 데모 영상(LTE 원격 제어·카메라 스트리밍, 텔레그램 푸시 알림·로그, 키패드 3회 입력 차단, Pi 분리 통신 단절 단독 동작)을 바탕으로 최종 보고서와 발표 PPT를 제작해줘."
