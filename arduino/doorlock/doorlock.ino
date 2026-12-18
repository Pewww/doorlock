// 원격 디지털 도어락 - Arduino Uno 펌웨어
// 역할: 서보(잠금장치), LED, 부저, 4x4 키패드 처리 + Pi와 Serial 통신
// 필요한 라이브러리: Servo(기본 포함), Keypad (Mark Stanley, Alexander Brevig)
//
// 핀 배치
//   키패드 행 R1~R4 : D9, D8, D7, D6
//   키패드 열 C1~C4 : D5, D4, D3, D2
//   서보 신호선     : D10   (전원은 5V/GND, 불안정하면 외부 5V + GND 공통)
//   초록 LED (열림) : D11 (220Ω 저항 경유)
//   빨강 LED (잠김) : D12 (220Ω 저항 경유)
//   부저            : A0
//
// Serial 프로토콜 (9600bps, 한 줄 = 한 메시지, 끝은 \n)
//   Pi -> Arduino : UNLOCK / LOCK / STATUS
//   Arduino -> Pi : EVT:문 열림:<출처>, EVT:문 닫힘:<출처>, EVT:비번 오류:KEYPAD,
//                   EVT:입력 차단:KEYPAD, STATE:LOCKED / STATE:UNLOCKED, ERR:UNKNOWN

#include <Servo.h>
#include <Keypad.h>

const byte PIN_SERVO = 10;
const byte PIN_LED_GREEN = 11;
const byte PIN_LED_RED = 12;
const byte PIN_BUZZER = A0;

const int ANGLE_LOCKED = 0;
const int ANGLE_UNLOCKED = 90;

const unsigned long AUTO_LOCK_MS = 5000;    // 열린 뒤 5초 후 자동 잠금
const unsigned long LOCKOUT_MS = 30000;     // 3회 오류 시 30초 입력 차단
const byte MAX_FAILS = 3;

const char PASSWORD[] = "1234";             // 현장 비밀번호 (데모 후 변경)
const byte MAX_INPUT = 8;

const byte ROWS = 4;
const byte COLS = 4;
char keys[ROWS][COLS] = {
  {'1', '2', '3', 'A'},
  {'4', '5', '6', 'B'},
  {'7', '8', '9', 'C'},
  {'*', '0', '#', 'D'}
};
byte rowPins[ROWS] = {9, 8, 7, 6};
byte colPins[COLS] = {5, 4, 3, 2};
Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

Servo lockServo;

bool unlocked = false;
unsigned long unlockedAt = 0;

char input[MAX_INPUT + 1];
byte inputLen = 0;
byte failCount = 0;
bool lockedOut = false;
unsigned long lockoutAt = 0;

String serialLine = "";

void beep(unsigned int freq, unsigned int ms) {
  tone(PIN_BUZZER, freq, ms);
}

void setLeds() {
  digitalWrite(PIN_LED_GREEN, unlocked ? HIGH : LOW);
  digitalWrite(PIN_LED_RED, unlocked ? LOW : HIGH);
}

// 실제로 상태를 바꾼 뒤에 결과 이벤트를 보낸다 (명령 수신 != 실제 동작)
void openDoor(const char *source) {
  lockServo.write(ANGLE_UNLOCKED);
  unlocked = true;
  unlockedAt = millis();
  setLeds();
  beep(2000, 100);
  Serial.print(F("EVT:문 열림:"));
  Serial.println(source);
}

void closeDoor(const char *source) {
  lockServo.write(ANGLE_LOCKED);
  unlocked = false;
  setLeds();
  beep(1000, 100);
  Serial.print(F("EVT:문 닫힘:"));
  Serial.println(source);
}

void clearInput() {
  inputLen = 0;
  input[0] = '\0';
}

void handleCommand(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;

  if (cmd == "UNLOCK") {
    if (unlocked) {
      unlockedAt = millis();               // 이미 열려 있으면 자동 잠금 시간만 연장
      Serial.println(F("STATE:UNLOCKED"));
    } else {
      openDoor("REMOTE");
    }
  } else if (cmd == "LOCK") {
    if (unlocked) {
      closeDoor("REMOTE");
    } else {
      Serial.println(F("STATE:LOCKED"));
    }
  } else if (cmd == "STATUS") {
    Serial.println(unlocked ? F("STATE:UNLOCKED") : F("STATE:LOCKED"));
  } else {
    Serial.println(F("ERR:UNKNOWN"));
  }
}

void readSerial() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\n') {
      handleCommand(serialLine);
      serialLine = "";
    } else if (c != '\r' && serialLine.length() < 32) {
      serialLine += c;
    }
  }
}

void handleKey(char key) {
  if (lockedOut) return;                   // 차단 중에는 입력 무시

  if (key == '*') {                        // 지우기
    clearInput();
    beep(1500, 30);
    return;
  }

  if (key == '#') {                        // 확인
    if (strcmp(input, PASSWORD) == 0) {
      failCount = 0;
      openDoor("KEYPAD");
    } else {
      failCount++;
      beep(400, 600);
      Serial.println(F("EVT:비번 오류:KEYPAD"));
      if (failCount >= MAX_FAILS) {
        lockedOut = true;
        lockoutAt = millis();
        failCount = 0;
        beep(300, 1500);
        Serial.println(F("EVT:입력 차단:KEYPAD"));
      }
    }
    clearInput();
    return;
  }

  if (key >= '0' && key <= '9' && inputLen < MAX_INPUT) {
    input[inputLen++] = key;
    input[inputLen] = '\0';
    beep(1500, 30);
  }
}

void setup() {
  Serial.begin(9600);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);

  lockServo.attach(PIN_SERVO);
  lockServo.write(ANGLE_LOCKED);
  unlocked = false;
  setLeds();
  clearInput();

  Serial.println(F("STATE:LOCKED"));        // 부팅 직후 현재 상태 알림
}

void loop() {
  readSerial();

  char key = keypad.getKey();
  if (key) handleKey(key);

  // delay() 대신 millis()로 시간을 재서, 기다리는 동안에도 키패드/시리얼이 계속 동작한다
  if (unlocked && millis() - unlockedAt >= AUTO_LOCK_MS) {
    closeDoor("AUTO");
  }
  if (lockedOut && millis() - lockoutAt >= LOCKOUT_MS) {
    lockedOut = false;
    beep(2000, 100);
  }
}
