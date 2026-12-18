"""원격 디지털 도어락 - Raspberry Pi 서버

역할: 웹 페이지(열기/잠그기, 영상, 로그), Arduino와 Serial 통신,
      이벤트 로그(SQLite) 저장, 텔레그램 알림.

실행:
    python3 app.py            # 실제 Arduino (/dev/ttyACM0)
    python3 app.py --mock     # Arduino 없이 가상 Arduino로 시험 (PC에서도 실행 가능)

환경변수 (선택):
    SERIAL_PORT   기본 /dev/ttyACM0
    WEB_PASSWORD  웹 로그인 비밀번호, 기본 1234
    SECRET_KEY    Flask 세션 키
    TG_TOKEN      텔레그램 봇 토큰
    TG_CHAT_ID    알림 받을 채팅 ID
"""

import argparse
import os
import queue
import sqlite3
import threading
import time
from datetime import datetime
from functools import wraps

from flask import (Flask, Response, jsonify, redirect, render_template,
                   request, session, url_for)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "doorlock.db")

SERIAL_PORT = os.environ.get("SERIAL_PORT", "/dev/ttyACM0")
WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "1234")
TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "")

SOURCE_KO = {"REMOTE": "원격", "KEYPAD": "키패드", "AUTO": "자동 잠금"}

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-doorlock")


# ---------------------------------------------------------------- 로그 (SQLite)
db_lock = threading.Lock()


def db_init():
    with sqlite3.connect(DB_PATH) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS events (
                         id INTEGER PRIMARY KEY AUTOINCREMENT,
                         ts TEXT NOT NULL,
                         event TEXT NOT NULL,
                         source TEXT NOT NULL)""")


def db_add(event, source):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_lock, sqlite3.connect(DB_PATH) as con:
        con.execute("INSERT INTO events (ts, event, source) VALUES (?, ?, ?)",
                    (ts, event, source))
    return ts


def db_recent(limit=50):
    with sqlite3.connect(DB_PATH) as con:
        return con.execute("SELECT ts, event, source FROM events "
                           "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


# ---------------------------------------------------------------- 텔레그램 알림
def notify(text):
    """알림은 별도 스레드에서 보내서 Serial 읽기가 멈추지 않게 한다."""
    print("[알림]", text)
    if not (TG_TOKEN and TG_CHAT_ID):
        return

    def send():
        try:
            import requests
            requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                          data={"chat_id": TG_CHAT_ID, "text": text}, timeout=5)
        except Exception as e:  # 네트워크가 끊겨도 서버는 계속 동작
            print("[알림 실패]", e)

    threading.Thread(target=send, daemon=True).start()


# ---------------------------------------------------------------- 가상 Arduino
class MockArduino:
    """하드웨어 없이 시험하기 위한 가상 Arduino. 실제 펌웨어와 같은 메시지를 돌려준다."""

    def __init__(self):
        self.out = queue.Queue()
        self.unlocked = False
        self.unlocked_at = 0.0
        self.out.put("STATE:LOCKED")
        threading.Thread(target=self._auto_lock, daemon=True).start()

    def _auto_lock(self):
        while True:
            time.sleep(0.2)
            if self.unlocked and time.time() - self.unlocked_at >= 5:
                self.unlocked = False
                self.out.put("EVT:문 닫힘:AUTO")

    def write(self, data):
        cmd = data.decode().strip()
        if cmd == "UNLOCK":
            if self.unlocked:
                self.unlocked_at = time.time()
                self.out.put("STATE:UNLOCKED")
            else:
                self.unlocked, self.unlocked_at = True, time.time()
                self.out.put("EVT:문 열림:REMOTE")
        elif cmd == "LOCK":
            if self.unlocked:
                self.unlocked = False
                self.out.put("EVT:문 닫힘:REMOTE")
            else:
                self.out.put("STATE:LOCKED")
        elif cmd == "STATUS":
            self.out.put("STATE:UNLOCKED" if self.unlocked else "STATE:LOCKED")
        else:
            self.out.put("ERR:UNKNOWN")

    def readline(self):
        try:
            return (self.out.get(timeout=1) + "\n").encode()
        except queue.Empty:
            return b""

    def keypad_open(self):
        """시험용: 키패드로 연 것처럼 이벤트를 만든다."""
        self.unlocked, self.unlocked_at = True, time.time()
        self.out.put("EVT:문 열림:KEYPAD")


# ---------------------------------------------------------------- Serial 담당
class DoorLink:
    """시리얼 포트는 한 프로그램만 열 수 있으므로 이 객체 하나가 포트를 소유한다."""

    def __init__(self, mock=False):
        self.state = "UNKNOWN"
        self.last_line = ""
        self.write_lock = threading.Lock()
        self.changed = threading.Condition()
        if mock:
            self.ser = MockArduino()
        else:
            import serial
            self.ser = serial.Serial(SERIAL_PORT, 9600, timeout=1)
            time.sleep(2)  # 포트를 열면 Arduino가 리셋되므로 부팅을 기다린다
        threading.Thread(target=self._reader, daemon=True).start()
        self.send("STATUS")

    def send(self, cmd):
        with self.write_lock:
            self.ser.write((cmd + "\n").encode())

    def _reader(self):
        while True:
            try:
                raw = self.ser.readline()
            except Exception as e:
                print("[Serial 오류]", e)
                time.sleep(1)
                continue
            line = raw.decode("utf-8", errors="replace").strip()
            if line:
                self._handle(line)

    def _handle(self, line):
        print("[Arduino]", line)
        parts = line.split(":")
        kind = parts[0]
        if kind == "EVT" and len(parts) >= 3:
            event, source = parts[1], parts[2]
            if event == "문 열림":
                self.state = "UNLOCKED"
                icon = "🔓"
            elif event == "문 닫힘":
                self.state = "LOCKED"
                icon = "🔒"
            else:
                icon = "⚠️"
            ts = db_add(event, source)
            notify(f"{icon} {ts[11:]} {event} ({SOURCE_KO.get(source, source)})")
        elif kind == "STATE" and len(parts) >= 2:
            self.state = parts[1]
        with self.changed:
            self.last_line = line
            self.changed.notify_all()

    def command(self, cmd, want_state, timeout=2.0):
        """명령을 보내고, Arduino가 실제 상태를 보고할 때까지 기다린다."""
        with self.changed:
            self.send(cmd)
            ok = self.changed.wait_for(lambda: self.state == want_state, timeout)
        return ok


door = None


# ---------------------------------------------------------------- 카메라
class Camera:
    def __init__(self):
        self.kind = None
        try:
            from picamera2 import Picamera2
            self.cam = Picamera2()
            self.cam.configure(self.cam.create_video_configuration(
                main={"size": (640, 480), "format": "RGB888"}))
            self.cam.start()
            self.kind = "picamera2"
        except Exception:
            try:
                import cv2
                self.cam = cv2.VideoCapture(0)
                if self.cam.isOpened():
                    self.kind = "opencv"
            except Exception:
                pass
        print("[카메라]", self.kind or "없음")

    def frames(self):
        import cv2
        while True:
            if self.kind == "picamera2":
                frame = self.cam.capture_array()
            else:
                ok, frame = self.cam.read()
                if not ok:
                    time.sleep(0.1)
                    continue
            ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if ok:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                       + jpg.tobytes() + b"\r\n")
            time.sleep(0.05)  # 최대 약 20fps


camera = None


# ---------------------------------------------------------------- 웹
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("ok"):
            if request.method == "POST" or request.path.startswith("/api"):
                return jsonify(ok=False, error="로그인이 필요합니다"), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("password") == WEB_PASSWORD:
            session["ok"] = True
            return redirect(url_for("index"))
        error = "비밀번호가 틀렸습니다"
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return render_template("index.html", has_camera=bool(camera and camera.kind))


@app.route("/unlock", methods=["POST"])
@login_required
def unlock():
    ok = door.command("UNLOCK", "UNLOCKED")
    return jsonify(ok=ok, state=door.state), (200 if ok else 504)


@app.route("/lock", methods=["POST"])
@login_required
def lock():
    ok = door.command("LOCK", "LOCKED")
    return jsonify(ok=ok, state=door.state), (200 if ok else 504)


@app.route("/api/status")
@login_required
def status():
    return jsonify(state=door.state)


@app.route("/api/logs")
@login_required
def api_logs():
    return jsonify([{"ts": t, "event": e, "source": SOURCE_KO.get(s, s)}
                    for t, e, s in db_recent()])


@app.route("/logs")
@login_required
def logs():
    return render_template("logs.html", rows=db_recent(100), src=SOURCE_KO)


@app.route("/stream")
@login_required
def stream():
    if not (camera and camera.kind):
        return "카메라 없음", 503
    return Response(camera.frames(),
                    mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/mock/keypad", methods=["POST"])
@login_required
def mock_keypad():
    """가상 모드 전용: 키패드로 연 상황을 흉내낸다."""
    if not isinstance(door.ser, MockArduino):
        return jsonify(ok=False), 404
    door.ser.keypad_open()
    return jsonify(ok=True)


def main():
    global door, camera
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="가상 Arduino 사용")
    parser.add_argument("--no-camera", action="store_true")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    db_init()
    door = DoorLink(mock=args.mock)
    camera = None if args.no_camera else Camera()
    # threaded=True: 영상 스트림이 열려 있어도 버튼 요청을 동시에 처리
    app.run(host="0.0.0.0", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
