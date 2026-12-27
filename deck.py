"""PhoneDeck - turn an old Android phone into a USB button panel for this PC.

Only the Python standard library is used. Everything listens on 127.0.0.1,
so nothing is reachable from your network; the phone gets in through the
USB cable (adb reverse).
"""
import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8765
HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
DATA = HERE / "data"
ICONS = DATA / "icons"
CONFIG = DATA / "config.json"
WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if WIN else 0
ADB_URL = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ config

def key(label, icon, color, **action):
    return {"label": label, "icon": {"type": "glyph", "v": icon}, "color": color, "action": action}


def default_config():
    return {
        "token": secrets.token_urlsafe(18),
        "rev": 1,
        "settings": {"cols": 5, "rows": 3,
                     "obs": {"host": "127.0.0.1", "port": 4455, "password": ""}},
        "pages": [
            {"id": "main", "name": "Main", "keys": {
                "0": key("YouTube", "play", "red", type="url", target="https://www.youtube.com"),
                "1": key("Steam", "gamepad", "blue", type="open", target="steam://open/main"),
                "2": key("Epic Games", "gamepad", "violet", type="open",
                         target="com.epicgames.launcher://store"),
                "5": key("Previous", "prev", "teal", type="media", target="prev"),
                "6": key("Play / pause", "playpause", "teal", type="media", target="playpause"),
                "7": key("Next", "next", "teal", type="media", target="next"),
                "10": key("Volume down", "voldown", "slate", type="media", target="voldown"),
                "11": key("Mute", "mute", "slate", type="media", target="mute"),
                "12": key("Volume up", "volup", "slate", type="media", target="volup"),
            }},
            {"id": "stream", "name": "Stream", "keys": {
                "0": key("Go live", "live", "red", type="obs", target="ToggleStream"),
                "1": key("Record", "record", "red", type="obs", target="ToggleRecord"),
                "2": key("Pause rec", "pause", "amber", type="obs", target="ToggleRecordPause"),
                "3": key("Save replay", "replay", "violet", type="obs", target="SaveReplayBuffer"),
                "4": key("Virtual cam", "camera", "blue", type="obs", target="ToggleVirtualCam"),
            }},
            {"id": "edit", "name": "Edit", "keys": {
                "0": key("Undo", "undo", "slate", type="hotkey", target="Ctrl+Z"),
                "1": key("Redo", "redo", "slate", type="hotkey", target="Ctrl+Shift+Z"),
                "2": key("Save", "save", "green", type="hotkey", target="Ctrl+S"),
                "5": key("Copy", "copy", "blue", type="hotkey", target="Ctrl+C"),
                "6": key("Paste", "paste", "blue", type="hotkey", target="Ctrl+V"),
                "7": key("Play / pause", "playpause", "teal", type="hotkey", target="Space"),
                "10": key("Mark in", "markin", "amber", type="hotkey", target="I"),
                "11": key("Mark out", "markout", "amber", type="hotkey", target="O"),
                "12": key("Marker", "marker", "green", type="hotkey", target="M"),
            }},
        ],
    }


IDLE_DEFAULT = {"after": 0, "image": "", "dim": 35, "song": True, "video": True, "temp": True}


def clean_idle(v):
    """The idle screen's settings, checked: minutes before it shows (0 = never), a picture
    from data/icons, how dark the picture is made, and what it shows."""
    v = v if isinstance(v, dict) else {}
    out = dict(IDLE_DEFAULT)
    try:
        out["after"] = max(0, min(120, int(v.get("after", 0))))
        out["dim"] = max(0, min(80, int(v.get("dim", 35))))
    except (TypeError, ValueError):
        pass
    img = str(v.get("image") or "")
    if re.match(r"^[0-9a-f]{20}\.(png|jpg|gif|webp)$", img) and (ICONS / img).is_file():
        out["image"] = img
    out["song"] = v.get("song") is not False
    out["video"] = v.get("video") is not False  # a YouTube video playing on the PC plays here too
    out["temp"] = v.get("temp") is not False
    return out


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        ICONS.mkdir(parents=True, exist_ok=True)
        try:
            self.cfg = json.loads(CONFIG.read_text("utf-8"))
        except FileNotFoundError:
            self.cfg = default_config()
            self.save()
        except ValueError:
            backup = CONFIG.with_name("config.damaged-%d.json" % time.time())
            CONFIG.replace(backup)
            log("config.json was damaged. Kept a copy as", backup.name, "and started fresh.")
            self.cfg = default_config()
            self.save()

    def save(self):
        tmp = CONFIG.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cfg, indent=1, ensure_ascii=False), "utf-8")
        os.replace(tmp, CONFIG)

    def update(self, settings, pages):
        cols, rows = int(settings["cols"]), int(settings["rows"])
        if not (2 <= cols <= 8 and 1 <= rows <= 6):
            raise ValueError("Grid must be 2-8 columns and 1-6 rows")
        if not pages or not all(p.get("id") and isinstance(p.get("keys"), dict) for p in pages):
            raise ValueError("At least one page is needed")
        settings = dict(settings, idle=clean_idle(settings.get("idle")))
        with self.lock:
            self.cfg["settings"] = settings
            self.cfg["pages"] = pages
            self.cfg["rev"] += 1
            self.save()
            return self.cfg["rev"]

    def public(self):
        """What the phone sees: looks and page links, no paths or passwords."""
        with self.lock:
            c = self.cfg
            pages = []
            for p in c["pages"]:
                keys = {}
                for slot, k in p["keys"].items():
                    a = k["action"]
                    shown = {"type": a["type"]}
                    if a["type"] in ("page", "obs"):
                        shown["target"] = a.get("target")
                        shown["arg"] = a.get("arg")
                    if a["type"] == "voice":  # what the phone needs to listen; no paths
                        t = a.get("target") or ""
                        shown.update(phrase=a.get("phrase", ""), lang=a.get("lang", ""),
                                     finish=a.get("finish", "none"),
                                     where="say" if a.get("say") else "search" if a.get("search") else
                                     "note" if t == "note" else "app" if t else "here")
                    if a["type"] == "nowplaying":
                        shown["player"] = a.get("player") or ""
                    if a["type"] in ("open", "url"):  # the touchpad opens on the phone after it
                        shown["touch"] = a.get("touch") is not False
                    if a["type"] == "power":  # which one, so the phone can ask the right question
                        shown["target"] = a.get("target") if a.get("target") in POWER else ""
                    if a["type"] == "browser":
                        b = a.get("target") or "chrome"
                        shown["target"] = b if b in BROWSERS else "chrome"
                    keys[slot] = {"label": k["label"], "icon": k["icon"],
                                  "color": k["color"], "action": shown}
                pages.append({"id": p["id"], "name": p["name"], "keys": keys})
            return {"rev": c["rev"], "cols": c["settings"]["cols"],
                    "rows": c["settings"]["rows"], "pages": pages,
                    "idle": clean_idle(c["settings"].get("idle"))}

    def action(self, page, slot):
        k = self.key(page, slot)
        return dict(k["action"]) if k else None

    def key(self, page, slot):
        with self.lock:
            for p in self.cfg["pages"]:
                if p["id"] == page:
                    return p["keys"].get(str(slot))


# ---------------------------------------------------------------- keyboard

VK = {"Ctrl": 0x11, "Shift": 0x10, "Alt": 0x12, "Win": 0x5B,
      "Enter": 0x0D, "Esc": 0x1B, "Tab": 0x09, "Space": 0x20, "Backspace": 0x08,
      "Delete": 0x2E, "Insert": 0x2D, "Home": 0x24, "End": 0x23, "PageUp": 0x21,
      "PageDown": 0x22, "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28,
      "PrintScreen": 0x2C, "Pause": 0x13, "CapsLock": 0x14,
      ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
      "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE, "Plus": 0xBB,
      "Num*": 0x6A, "Num+": 0x6B, "Num-": 0x6D, "Num.": 0x6E, "Num/": 0x6F}
VK.update({chr(c): c for c in range(0x30, 0x3A)})
VK.update({chr(c): c for c in range(0x41, 0x5B)})
VK.update({"F%d" % i: 0x6F + i for i in range(1, 25)})
VK.update({"Num%d" % i: 0x60 + i for i in range(10)})
VK_LOOKUP = {k.lower(): v for k, v in VK.items()}
MEDIA = {"playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
         "mute": 0xAD, "voldown": 0xAE, "volup": 0xAF}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x6F, 0x2C,
            *MEDIA.values()}


def parse_combo(text):
    """'Ctrl+Shift+Z' -> list of virtual-key codes. Splits on + but keeps 'Num+'."""
    parts = [p.strip() for p in re.split(r"(?<!Num)\+", text, flags=re.I) if p.strip()]
    codes = []
    for p in parts:
        code = VK_LOOKUP.get(p.lower())
        if code is None:
            raise ValueError("Unknown key: " + p)
        codes.append(code)
    if not codes:
        raise ValueError("No keys set for this button")
    return codes


if WIN:
    from ctypes import wintypes as W

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                    ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                    ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", W.DWORD), ("u", _U)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)

    def send_inputs(items):
        arr = (INPUT * len(items))()
        for slot, (vk, scan, flags) in zip(arr, items):
            slot.type = 1
            slot.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        sent = user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))
        if sent != len(arr):
            raise OSError("Windows blocked the key press. If the active program runs as "
                          "administrator, start PhoneDeck as administrator too.")

    def _event(vk, up):
        flags = (1 if vk in EXTENDED else 0) | (2 if up else 0)
        return vk, user32.MapVirtualKeyW(vk, 0), flags

    def press_codes(codes):
        for c in codes:
            send_inputs([_event(c, False)])
        time.sleep(0.035)  # games and editors that poll the keyboard need a real hold
        for c in reversed(codes):
            send_inputs([_event(c, True)])

    def type_text(text, newline=(0x0D,), gap=0.015):
        """Types any text. The pause between letters matters: the new Notepad (and other modern
        apps) mixes up letters that arrive faster than about one every 10 ms."""
        for ch in text:
            if ch == "\n":
                press_codes(list(newline))
            elif ch != "\r":
                b = ch.encode("utf-16-le")
                units = struct.unpack("<%dH" % (len(b) // 2), b)
                send_inputs([(0, u, 4) for u in units] + [(0, u, 6) for u in units])
            time.sleep(gap)
        time.sleep(0.1)

    def send_mouse(flags, dx=0, dy=0, data=0):
        """flags: 1 move (relative), 2/4 left down/up, 8/16 right down/up, 0x800 wheel, 0x1000 sideways."""
        i = INPUT()
        i.type = 0
        i.u.mi = MOUSEINPUT(int(dx), int(dy), int(data) & 0xFFFFFFFF, flags, 0, 0)
        if user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT)) != 1:
            raise OSError("Windows blocked the mouse. If the program under it runs as "
                          "administrator, start PhoneDeck as administrator too.")
else:
    def send_mouse(flags, dx=0, dy=0, data=0):
        log("(not Windows) mouse", flags, dx, dy, data)

    def press_codes(codes):
        log("(not Windows) keys", codes)

    def type_text(text, newline=None):
        log("(not Windows) text", text)


# ------------------------------------------------------------------ sounds

class Sounds:
    """Plays mp3/wav in the background through Windows' own player (MCI).

    MCI devices belong to the thread that opened them, so one thread does it all.
    """

    def __init__(self):
        self.jobs = []
        self.cond = threading.Condition()
        self.playing = {}
        if WIN:
            threading.Thread(target=self._run, daemon=True).start()

    def call(self, *job):
        done = threading.Event()
        box = {}
        with self.cond:
            self.jobs.append((job, done, box))
            self.cond.notify()
        if not done.wait(8):
            raise OSError("The sound did not start in time")
        if "error" in box:
            raise OSError(box["error"])

    def toggle(self, path, volume):
        if not os.path.isfile(path):
            raise FileNotFoundError("File not found: " + path)
        if not WIN:
            return log("(not Windows) sound", path, volume)
        self.call("toggle", path, volume)

    def stop_all(self):
        if WIN:
            self.call("stop")

    def _mci(self, cmd):
        buf = ctypes.create_unicode_buffer(260)
        err = self.winmm.mciSendStringW(cmd, buf, 260, None)
        if err:
            msg = ctypes.create_unicode_buffer(260)
            self.winmm.mciGetErrorStringW(err, msg, 260)
            raise OSError(msg.value or "sound error %d" % err)
        return buf.value

    def _close(self, path):
        alias = self.playing.pop(path, None)
        if alias:
            try:
                self._mci("close " + alias)
            except OSError:
                pass

    def _do(self, job):
        if job[0] == "stop":
            for p in list(self.playing):
                self._close(p)
            return
        _, path, volume = job
        if path in self.playing:
            return self._close(path)
        alias = "deck%d" % (time.time_ns() % 10**12)
        short = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(path, short, 1024)
        self._mci('open "%s" type mpegvideo alias %s' % (short.value if n else path, alias))
        try:
            try:
                self._mci("setaudio %s volume to %d" % (alias, max(0, min(100, volume)) * 10))
            except OSError:
                pass
            self._mci("play " + alias)
        except OSError:
            self._mci("close " + alias)
            raise
        self.playing[path] = alias

    def _run(self):
        self.winmm = ctypes.WinDLL("winmm")
        msg = W.MSG()
        while True:
            with self.cond:
                if not self.jobs:
                    self.cond.wait(0.1 if self.playing else None)
                jobs, self.jobs = self.jobs, []
            for job, done, box in jobs:
                try:
                    self._do(job)
                except Exception as e:
                    box["error"] = str(e)
                done.set()
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            for path, alias in list(self.playing.items()):
                try:
                    if self._mci("status %s mode" % alias) == "stopped":
                        self._close(path)
                except OSError:
                    self._close(path)


# --------------------------------------------------------------------- OBS

class ObsError(Exception):
    pass


class Obs:
    """Small obs-websocket v5 client (OBS 28+ has the server built in)."""

    def __init__(self, store):
        self.store = store
        self.sock = None
        self.lock = threading.Lock()
        self.buf = b""
        self.n = 0
        self.wanted_until = 0
        self.state = {"connected": False}
        self.retry_at = 0
        threading.Thread(target=self._poll, daemon=True).start()

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("OBS closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, op, payload):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | op])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        body = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + body)

    def _recv(self):
        data = b""
        while True:
            b0, b1 = self._read(2)
            n = b1 & 127
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            op = b0 & 15
            if op == 8:
                code = struct.unpack(">H", payload[:2])[0] if len(payload) > 1 else 0
                raise ObsError("OBS refused the password. Check it in the editor's OBS settings."
                               if code == 4009 else "OBS closed the connection (%d)" % code)
            if op == 9:
                self._frame(10, payload)
            elif op in (0, 1):
                data += payload
                if b0 & 0x80:
                    return json.loads(data)

    def _connect(self):
        with self.store.lock:
            o = dict(self.store.cfg["settings"]["obs"])
        self.buf = b""
        self.sock = socket.create_connection((o["host"], int(o["port"])), timeout=3)
        k = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(("GET / HTTP/1.1\r\nHost: %s:%s\r\nUpgrade: websocket\r\n"
                           "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n" % (o["host"], o["port"], k)).encode())
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self._read(1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ObsError("That port is not the OBS WebSocket server")
        hello = self._recv()["d"]
        ident = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = hello.get("authentication")
        if auth:
            def h(s):
                return base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()
            ident["authentication"] = h(h(o.get("password", "") + auth["salt"]) + auth["challenge"])
        self._frame(1, json.dumps({"op": 1, "d": ident}).encode())
        if self._recv()["op"] != 2:
            raise ObsError("OBS did not accept the connection")

    def drop(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def request(self, kind, data=None):
        with self.lock:
            try:
                if not self.sock:
                    self._connect()
                self.n += 1
                rid = str(self.n)
                self._frame(1, json.dumps({"op": 6, "d": {"requestType": kind, "requestId": rid,
                                                          "requestData": data or {}}}).encode())
                while True:
                    m = self._recv()
                    if m["op"] == 7 and m["d"]["requestId"] == rid:
                        break
            except ObsError:
                self.drop()
                raise
            except (OSError, ValueError, KeyError):
                self.drop()
                raise ObsError("OBS is not answering. Open OBS and turn on "
                               "Tools > WebSocket Server Settings.")
        st = m["d"]["requestStatus"]
        if not st["result"]:
            raise ObsError(st.get("comment") or "OBS could not do that (code %s)" % st.get("code"))
        return m["d"].get("responseData") or {}

    def press(self, target, arg):
        if target == "SetCurrentProgramScene":
            self.request(target, {"sceneName": arg})
        elif target == "ToggleInputMute":
            self.request(target, {"inputName": arg})
        elif target in ("ToggleStream", "ToggleRecord", "ToggleRecordPause",
                        "SaveReplayBuffer", "ToggleVirtualCam", "ToggleReplayBuffer"):
            self.request(target)
        else:
            raise ObsError("Unknown OBS action")
        self.retry_at = 0

    def _poll(self):
        """Keep live state for the phone, only while a phone is asking and OBS keys exist."""
        while True:
            time.sleep(1)
            now = time.time()
            with self.store.lock:
                acts = [k["action"] for p in self.store.cfg["pages"] for k in p["keys"].values()
                        if k["action"]["type"] == "obs"]
            if not acts or now > self.wanted_until or now < self.retry_at:
                continue
            try:
                rec = self.request("GetRecordStatus")
                live = self.request("GetStreamStatus")
                s = {"connected": True, "recording": rec["outputActive"],
                     "paused": rec.get("outputPaused", False), "live": live["outputActive"],
                     "recTime": rec.get("outputTimecode", ""), "liveTime": live.get("outputTimecode", ""),
                     "scene": self.request("GetCurrentProgramScene").get("currentProgramSceneName"),
                     "muted": []}
                for name in {a.get("arg") for a in acts if a["target"] == "ToggleInputMute"}:
                    try:
                        if self.request("GetInputMute", {"inputName": name})["inputMuted"]:
                            s["muted"].append(name)
                    except ObsError:
                        if not self.sock:
                            raise
                if any(a["target"] == "ToggleVirtualCam" for a in acts):
                    try:
                        s["cam"] = self.request("GetVirtualCamStatus")["outputActive"]
                    except ObsError:
                        if not self.sock:
                            raise
                self.state = s
            except (ObsError, KeyError):
                self.state = {"connected": False}
                self.retry_at = time.time() + 5

    def lists(self):
        scenes = self.request("GetSceneList").get("scenes", [])
        inputs = self.request("GetInputList").get("inputs", [])
        return {"scenes": [s["sceneName"] for s in reversed(scenes)],
                "inputs": [i["inputName"] for i in inputs]}


# ----------------------------------------------------------- opening things

def open_target(target):
    if not target:
        raise ValueError("This button has nothing to open yet")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]+:", target) and not os.path.exists(target):
        raise FileNotFoundError("File not found: " + target)
    if WIN:
        if target.startswith("shell:"):
            subprocess.Popen(["explorer.exe", target])
        elif os.path.isfile(target):
            os.startfile(target, cwd=os.path.dirname(target)) if sys.version_info >= (3, 10) \
                else os.startfile(target)
        else:
            os.startfile(target)
    else:
        log("(not Windows) open", target)


def run_action(a, app):
    t, target = a["type"], a.get("target", "")
    if t == "url":
        if not re.match(r"^https?://", target):
            target = "https://" + target
        open_target(target)
    elif t == "open":
        open_target(target)
    elif t == "sound":
        try:
            app.sounds.toggle(target, int(a.get("volume", 80)))
        except FileNotFoundError:
            raise
        except OSError as e:  # e.g. a format Windows can't play itself
            log("Background playback failed (%s). Opening the default player." % e)
            open_target(target)
    elif t == "stopsounds":
        app.sounds.stop_all()
    elif t == "hotkey":
        press_codes(parse_combo(target))
    elif t == "text":
        type_text(target)
    elif t == "media":
        press_codes([MEDIA[target]])
    elif t == "obs":
        app.obs.press(target, a.get("arg"))
    elif t == "voice":
        raise ValueError("Voice typing starts from the phone: tap the button there.")
    elif t == "browser":
        raise ValueError("The browser remote opens on the phone: tap the button there.")
    elif t == "screenshot":
        return screenshot()
    elif t == "mixer":
        app.winmixer.open(a.get("target") or "settings")
    elif t == "nowplaying":
        raise ValueError("The now playing card opens on the phone: tap the button there.")
    elif t == "power":
        raise ValueError("Power buttons work from the phone, where they ask you first.")
    elif t in ("status", "speedtest", "screen"):
        raise ValueError("This one opens on the phone: tap the button there.")
    else:
        raise ValueError("Unknown button type: " + t)


# --------------------------------------------------------- finding programs

def parse_vdf_paths(text):
    return [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', text)]


def steam_art(root, appid):
    cache = Path(root) / "appcache" / "librarycache"
    for name in ("library_600x900.jpg", "library_capsule.jpg", "header.jpg", "library_header.jpg"):
        flat = cache / ("%s_%s" % (appid, name))
        if flat.is_file():
            return str(flat)
        nested = cache / str(appid)
        if nested.is_dir():
            for hit in nested.rglob(name):
                return str(hit)
    return None


def steam_root():
    if not WIN:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
    except OSError:
        return None


def steam_libraries(root):
    libs = [root]
    try:
        libs += parse_vdf_paths((Path(root) / "steamapps" / "libraryfolders.vdf")
                                .read_text("utf-8", "replace"))
    except OSError:
        pass
    return libs


def steam_install_dir(appid):
    root = steam_root()
    for lib in steam_libraries(root) if root else []:
        try:
            t = (Path(lib) / "steamapps" / ("appmanifest_%s.acf" % appid)).read_text("utf-8", "replace")
        except OSError:
            continue
        m = re.search(r'"installdir"\s+"([^"]+)"', t)
        if m:
            return str(Path(lib) / "steamapps" / "common" / m[1])
    return None


def epic_install_dir(app_name):
    for g in epic_games():
        if g.get("appName") == app_name:
            return g.get("folder")
    return None


def steam_games(root=None):
    root = root or steam_root()
    if not root:
        return []
    libs = steam_libraries(root)
    games = {}
    for lib in libs:
        for f in (Path(lib) / "steamapps").glob("appmanifest_*.acf"):
            try:
                t = f.read_text("utf-8", "replace")
            except OSError:
                continue
            i, n = re.search(r'"appid"\s+"(\d+)"', t), re.search(r'"name"\s+"([^"]+)"', t)
            if i and n and i[1] != "228980":  # 228980 is Steam's shared runtime, not a game
                games[i[1]] = {"name": n[1], "target": "steam://rungameid/" + i[1],
                               "art": steam_art(root, i[1]), "source": "Steam"}
    return sorted(games.values(), key=lambda g: g["name"].lower())


def epic_games(folder=None):
    folder = Path(folder or os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"),
                                         r"Epic\EpicGamesLauncher\Data\Manifests"))
    out = []
    for f in folder.glob("*.item") if folder.is_dir() else []:
        try:
            m = json.loads(f.read_text("utf-8", "replace"))
            if "games" not in [c.lower() for c in m.get("AppCategories", ["games"])]:
                continue
            app = "%3A".join(m[k] for k in ("CatalogNamespace", "CatalogItemId", "AppName"))
            out.append({"name": m["DisplayName"], "source": "Epic Games",
                        "target": "com.epicgames.launcher://apps/%s?action=launch&silent=true" % app,
                        "appName": m["AppName"], "folder": m.get("InstallLocation"),
                        "iconFrom": os.path.join(m.get("InstallLocation", ""),
                                                 m.get("LaunchExecutable", ""))})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda g: g["name"].lower())


def powershell(script, timeout=40):
    enc = base64.b64encode(("$ProgressPreference='SilentlyContinue';"
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script)
                           .encode("utf-16-le")).decode()
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", enc],
                       capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    return r.stdout.decode("utf-8", "replace")


SKIP = re.compile(r"uninstall|readme|release notes|documentation|website|απεγκατάσταση", re.I)


def installed_apps():
    found = {}
    for base in (os.environ.get("ProgramData"), os.environ.get("APPDATA")):
        d = Path(base or "/nonexistent") / "Microsoft/Windows/Start Menu/Programs"
        for f in d.rglob("*") if d.is_dir() else []:
            if f.suffix.lower() in (".lnk", ".url", ".appref-ms") and not SKIP.search(f.stem):
                found.setdefault(f.stem.lower(), {"name": f.stem, "target": str(f),
                                                  "iconFrom": str(f), "source": "Program"})
    if WIN:  # Store apps have no shortcut file
        try:
            rows = json.loads(powershell("Get-StartApps | Select-Object Name,AppID | "
                                         "ConvertTo-Json -Compress") or "[]")
            for r in rows if isinstance(rows, list) else [rows]:
                if "!" in r["AppID"]:
                    t = "shell:AppsFolder\\" + r["AppID"]
                    found.setdefault(r["Name"].lower(), {"name": r["Name"], "target": t,
                                                         "iconFrom": t, "source": "Store app"})
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            log("Could not list Store apps:", e)
    return sorted(found.values(), key=lambda g: g["name"].lower())


# ------------------------------------------------------------------- icons

ICON_PS = r"""
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System; using System.Drawing; using System.Drawing.Imaging; using System.Runtime.InteropServices;
public static class DeckIcon {
 [StructLayout(LayoutKind.Sequential)] struct SIZE { public int cx, cy; }
 [StructLayout(LayoutKind.Sequential)] struct BM { public int type,w,h,stride; public short planes,bpp; public IntPtr bits; }
 [ComImport, Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface IFactory { [PreserveSig] int GetImage(SIZE size, int flags, out IntPtr hbm); }
 [DllImport("shell32.dll", CharSet=CharSet.Unicode, PreserveSig=false)]
 static extern void SHCreateItemFromParsingName(string p, IntPtr c, [In] ref Guid g, [MarshalAs(UnmanagedType.Interface)] out IFactory f);
 [DllImport("gdi32.dll")] static extern int GetObject(IntPtr h, int n, out BM b);
 [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr h);
 public static void Save(string src, string dst) {
  Guid g = new Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b"); IFactory f; IntPtr h;
  SHCreateItemFromParsingName(src, IntPtr.Zero, ref g, out f);
  SIZE s; s.cx = 256; s.cy = 256;
  Marshal.ThrowExceptionForHR(f.GetImage(s, 4, out h));
  try {
   BM b; GetObject(h, Marshal.SizeOf(typeof(BM)), out b);
   if (b.bpp != 32 || b.bits == IntPtr.Zero) { using (Bitmap p = Image.FromHbitmap(h)) p.Save(dst, ImageFormat.Png); return; }
   using (Bitmap o = new Bitmap(b.w, b.h, PixelFormat.Format32bppArgb)) {
    BitmapData d = o.LockBits(new Rectangle(0,0,b.w,b.h), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb);
    byte[] row = new byte[b.w*4];
    for (int y=0; y<b.h; y++) {
     Marshal.Copy(new IntPtr(b.bits.ToInt64() + (long)(b.h-1-y)*b.stride), row, 0, row.Length);
     Marshal.Copy(row, 0, new IntPtr(d.Scan0.ToInt64() + (long)y*d.Stride), row.Length);
    }
    o.UnlockBits(d); o.Save(dst, ImageFormat.Png);
   }
  } finally { DeleteObject(h); }
 }
}
'@
$src=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s'))
$dst=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s'))
try { [DeckIcon]::Save($src,$dst) } catch {
 Add-Type -AssemblyName System.Drawing
 [Drawing.Icon]::ExtractAssociatedIcon($src).ToBitmap().Save($dst,[Drawing.Imaging.ImageFormat]::Png) }
"""

IMAGE_TYPES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"GIF8": ".gif", b"RIFF": ".webp"}


def store_image(data):
    ext = next((e for sig, e in IMAGE_TYPES.items() if data.startswith(sig)), None)
    if not ext:
        raise ValueError("That is not a PNG, JPG, GIF or WebP picture")
    name = hashlib.sha1(data).hexdigest()[:20] + ext
    (ICONS / name).write_bytes(data)
    return name


def shell_icon(source):
    if not WIN:
        return None
    tmp = ICONS / ("tmp-%s.png" % secrets.token_hex(6))

    def b64(s):
        return base64.b64encode(str(s).encode()).decode()
    try:
        powershell(ICON_PS.replace("%s", b64(source), 1).replace("%s", b64(tmp), 1))
        return store_image(tmp.read_bytes()) if tmp.is_file() else None
    finally:
        tmp.unlink(missing_ok=True)


def site_icon(url):
    host = urllib.parse.urlsplit(url if "://" in url else "https://" + url).hostname
    if not host:
        return None
    q = urllib.parse.urlencode({"domain": host, "sz": 128})
    with urllib.request.urlopen("https://www.google.com/s2/favicons?" + q, timeout=8) as r:
        return store_image(r.read(2_000_000))


def make_icon(req):
    """Best icon for a target; None means the editor keeps the drawn one."""
    try:
        if req.get("art") and Path(req["art"]).suffix.lower() in (".jpg", ".png"):
            return store_image(Path(req["art"]).read_bytes())
        if req.get("url"):
            return site_icon(req["url"])
        if req.get("iconFrom"):
            return shell_icon(req["iconFrom"])
    except Exception as e:
        log("No icon found:", e)
    return None


PICKER = """
import sys, tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)
kinds = [('Sounds', '*.mp3 *.wav *.wma *.m4a')] if sys.argv[1] == 'sound' else []
if sys.argv[1] == 'folder':
    p = filedialog.askdirectory(parent=r, title='Choose a folder for this button')
else:
    p = filedialog.askopenfilename(parent=r, title='Choose a file for this button', filetypes=kinds + [('All files', '*.*')])
sys.stdout.buffer.write(p.encode('utf-8'))
"""


def pick_file(kind):
    r = subprocess.run([sys.executable, "-c", PICKER, kind], capture_output=True,
                       creationflags=NO_WINDOW)
    if r.returncode:
        raise OSError("The file window could not open. Paste the file's path instead.")
    p = r.stdout.decode("utf-8")
    return os.path.normpath(p) if p else ""


# ------------------------------------------------- program windows (X button)

# Never closed from the phone: parts of Windows, and PhoneDeck's own helpers.
PROTECTED = {"explorer.exe", "dwm.exe", "csrss.exe", "winlogon.exe", "wininit.exe", "services.exe",
             "lsass.exe", "smss.exe", "svchost.exe", "sihost.exe", "taskhostw.exe", "ctfmon.exe",
             "applicationframehost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
             "searchhost.exe", "textinputhost.exe", "runtimebroker.exe", "fontdrvhost.exe", "adb.exe"}

if WIN:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    WNDENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def _fn(f, res, *args):
        f.restype, f.argtypes = res, args
        return f

    _OpenProcess = _fn(kernel32.OpenProcess, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    _CloseHandle = _fn(kernel32.CloseHandle, W.BOOL, W.HANDLE)
    _ImageName = _fn(kernel32.QueryFullProcessImageNameW, W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR,
                     ctypes.POINTER(W.DWORD))
    _Terminate = _fn(kernel32.TerminateProcess, W.BOOL, W.HANDLE, W.UINT)
    _EnumProcesses = _fn(kernel32.K32EnumProcesses, W.BOOL, ctypes.POINTER(W.DWORD), W.DWORD,
                         ctypes.POINTER(W.DWORD))
    _EnumWindows = _fn(user32.EnumWindows, W.BOOL, WNDENUMPROC, W.LPARAM)
    _EnumChildren = _fn(user32.EnumChildWindows, W.BOOL, W.HWND, WNDENUMPROC, W.LPARAM)
    _WindowPid = _fn(user32.GetWindowThreadProcessId, W.DWORD, W.HWND, ctypes.POINTER(W.DWORD))
    _Visible = _fn(user32.IsWindowVisible, W.BOOL, W.HWND)
    _IsWindow = _fn(user32.IsWindow, W.BOOL, W.HWND)
    _GetWindow = _fn(user32.GetWindow, W.HWND, W.HWND, W.UINT)
    _ExStyle = _fn(user32.GetWindowLongW, W.LONG, W.HWND, ctypes.c_int)
    _TitleLen = _fn(user32.GetWindowTextLengthW, ctypes.c_int, W.HWND)
    _Title = _fn(user32.GetWindowTextW, ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int)
    _Foreground = _fn(user32.GetForegroundWindow, W.HWND)
    _SetForeground = _fn(user32.SetForegroundWindow, W.BOOL, W.HWND)
    _RootOwner = _fn(user32.GetAncestor, W.HWND, W.HWND, W.UINT)
    _Post = _fn(user32.PostMessageW, W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    _ClassName = _fn(user32.GetClassNameW, ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int)
    _Assoc = _fn(ctypes.WinDLL("shlwapi").AssocQueryStringW, ctypes.c_long, W.DWORD, W.DWORD, W.LPCWSTR,
                 W.LPCWSTR, W.LPWSTR, ctypes.POINTER(W.DWORD))

    def window_class(h):
        buf = ctypes.create_unicode_buffer(256)
        _ClassName(h, buf, 256)
        return buf.value

    def assoc_exe(ext):
        """The program Windows opens this kind of file with (e.g. vlc.exe for .mp4), or ''."""
        buf, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        if _Assoc(0, 2, ext, None, buf, ctypes.byref(n)) != 0:  # ASSOCSTR_EXECUTABLE
            return ""
        return os.path.basename(buf.value).lower() if buf.value.lower().endswith(".exe") else ""
    _Cloak = _fn(ctypes.WinDLL("dwmapi").DwmGetWindowAttribute, ctypes.c_long, W.HWND, W.DWORD,
                 ctypes.c_void_p, W.DWORD)

    def process_path(pid):
        h = _OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            buf, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
            return buf.value if _ImageName(h, 0, buf, ctypes.byref(n)) else None
        finally:
            _CloseHandle(h)

    def all_pids():
        arr, got = (W.DWORD * 16384)(), W.DWORD()
        _EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(got))
        return list(arr[:got.value // 4])

    def window_pid(h):
        p = W.DWORD()
        _WindowPid(h, ctypes.byref(p))
        return p.value

    def window_title(h):
        n = _TitleLen(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        _Title(h, buf, n + 1)
        return buf.value

    def foreground():
        h = _Foreground()
        return _RootOwner(h, 3) or h if h else None  # GA_ROOTOWNER: dialogs count as their window

    def app_windows():
        """Windows a person would call open, as [(hwnd, {pids}, title)].

        Store apps draw inside ApplicationFrameHost, so those windows also count for the app inside.
        """
        found = []

        def each(h, _):
            if (_Visible(h) and not _GetWindow(h, 4) and not _ExStyle(h, -20) & 0x80
                    and _TitleLen(h)):
                cloaked = ctypes.c_int(0)
                _Cloak(h, 14, ctypes.byref(cloaked), 4)
                if not cloaked.value:
                    found.append(h)
            return True
        cb = WNDENUMPROC(each)
        _EnumWindows(cb, 0)
        out = []
        for h in found:
            pids = {window_pid(h)}
            if (process_path(next(iter(pids))) or "").lower().endswith("\\applicationframehost.exe"):
                def child(c, _):
                    pids.add(window_pid(c))
                    return True
                ccb = WNDENUMPROC(child)
                _EnumChildren(h, ccb, 0)
            out.append((h, pids, window_title(h)))
        return out
else:
    def app_windows():
        return []

    def all_pids():
        return []

    def foreground():
        return None

    def process_path(pid):
        return None

    def window_pid(h):
        return 0

    def window_title(h):
        return ""

    def window_class(h):
        return ""

    def assoc_exe(ext):
        return ""


def spec_matches(spec, path):
    """Does a running program (its .exe path) belong to a button's program?"""
    if not spec or not path:
        return False
    p = path.lower()
    if spec[0] == "exe":
        return p == spec[1]
    if spec[0] == "dir":
        return p.startswith(spec[1]) and not (spec[2] and p[len(spec[1]):].startswith(spec[2]))
    return os.path.basename(p) in spec[1]


LOOKUP_PS = r"""
$q = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s')) | ConvertFrom-Json
$sh = New-Object -ComObject WScript.Shell
$l = @{}; foreach ($p in @($q.lnk)) { if ($p) { try { $l[$p] = $sh.CreateShortcut($p).TargetPath } catch {} } }
$a = @{}; $want = @($q.pfn)
if ($want.Count) { foreach ($k in Get-AppxPackage) { if ($want -contains $k.PackageFamilyName) { $a[$k.PackageFamilyName] = $k.InstallLocation } } }
@{lnk=$l; pfn=$a} | ConvertTo-Json -Compress
"""


def spec_for(target, looked):
    """Work out which program a button's target is, as ('exe', path), ('dir', folder, skip) or
    ('names', {exe names}). None means PhoneDeck can't tell (websites, documents, folders)."""
    low = target.lower()
    if low.endswith(".exe") and os.path.isfile(target):
        return ("exe", os.path.normpath(target).lower())
    if low.endswith(".lnk"):
        dest = looked["lnk"].get(target) or ""
        return spec_for(dest, looked) if dest.lower().endswith(".exe") else None
    if low.endswith(".url") and os.path.isfile(target):
        m = re.search(r"^URL=(.+)$", Path(target).read_text("utf-8", "replace"), re.M)
        return spec_for(m[1].strip(), looked) if m else None
    if low.startswith("shell:appsfolder\\") and "!" in low:
        loc = looked["pfn"].get(target.split("\\", 1)[1].split("!")[0])
        return ("dir", loc.lower().rstrip("\\") + "\\", "") if loc else None
    if low.startswith("steam://"):
        m = re.match(r"steam://(?:rungameid|run)/(\d+)", low)
        if m:
            d = steam_install_dir(m[1])
            return ("dir", d.lower().rstrip("\\") + "\\", "") if d else None
        root = steam_root()  # Steam itself, but not the games inside its folder
        return ("dir", root.lower().rstrip("\\") + "\\", "steamapps\\") if root else None
    if low.startswith("com.epicgames.launcher://"):
        m = re.match(r"com\.epicgames\.launcher://apps/([^?]+)", target, re.I)
        if m:
            d = epic_install_dir(urllib.parse.unquote(m[1]).split(":")[-1])
            return ("dir", d.lower().rstrip("\\") + "\\", "") if d else None
        return ("names", frozenset({"epicgameslauncher.exe", "epicwebhelper.exe"}))
    return None


DESK_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type 'using System; using System.Runtime.InteropServices; public static class PdW { [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l); }'
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::InputEncoding = $utf8; [Console]::OutputEncoding = $utf8
$AE = [System.Windows.Automation.AutomationElement]
$CT = [System.Windows.Automation.ControlType]
$Desc = [System.Windows.Automation.TreeScope]::Descendants
$Kids = [System.Windows.Automation.TreeScope]::Children
$sh = New-Object -ComObject Shell.Application
function Is($ct) { New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $ct) }
function Any-Of($a, $b) { [System.Windows.Automation.OrCondition]::new([System.Windows.Automation.Condition[]]@($a, $b)) }
function By-Class($c) { New-Object System.Windows.Automation.PropertyCondition($AE::ClassNameProperty, $c) }
# Classic message boxes can show their buttons and text as plain panes, so also go by window class.
$isWin = Is $CT::Window; $isBtn = Any-Of (Is $CT::Button) (By-Class 'Button'); $isText = Any-Of (Is $CT::Text) (By-Class 'Static'); $isEdit = Any-Of (Is $CT::Edit) (By-Class 'Edit')
$bar = @('Close', 'Minimize', 'Maximize', 'Restore')  # a window's own title-bar buttons
# A question a program shows while closing: its own dialog window, or a panel inside its window
# (like Notepad's "Do you want to save changes?"). It must have some text and a few buttons.
function Find-Dialog($hwnd, $dlgs) {
  $roots = @()
  foreach ($x in @($dlgs)) { if ($x) { try { $roots += ,@($AE::FromHandle([IntPtr][long]$x), $true) } catch {} } }
  try { $roots += ,@($AE::FromHandle([IntPtr][long]$hwnd), $false) } catch {}
  foreach ($r in $roots) {
    $root = $r[0]
    $cands = @(if ($r[1]) { $root } else { foreach ($w in $root.FindAll($Desc, $isWin)) { if (-not $w.Current.IsOffscreen) { $w } } })
    [array]::Reverse($cands)
    foreach ($d in $cands) {
      $btns = @(foreach ($b in $d.FindAll($Desc, $isBtn)) { $c = $b.Current; if ($c.Name -and $c.IsEnabled -and -not $c.IsOffscreen -and $bar -notcontains $c.AutomationId) { $b } })
      if ($btns.Count -lt 1 -or $btns.Count -gt 6) { continue }
      $names = @($btns | ForEach-Object { $_.Current.Name })
      $texts = @(foreach ($t in $d.FindAll($Desc, $isText)) { $n = $t.Current.Name; if ($n -and $names -notcontains $n -and $n -ne $d.Current.Name) { $n } }) | Select-Object -Unique -First 4
      if (-not $texts) { continue }
      return @{ btns = $btns; names = $names; title = $d.Current.Name; text = (@($texts) -join "`n"); typing = [bool]$d.FindFirst($Desc, $isEdit) }
    }
  }
  return $null
}
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $q = ConvertFrom-Json $line
    if ($q.op -eq 'folders') {
      $r = @{ list = @(foreach ($w in @($sh.Windows())) { try { $p = $w.Document.Folder.Self.Path; if ($p) { @{ hwnd = [long]$w.HWND; path = $p } } } catch {} }) }
    } elseif ($q.op -eq 'quitfolder') {
      $n = 0
      foreach ($w in @($sh.Windows())) { try { if ($w.Document.Folder.Self.Path.TrimEnd('\') -ieq $q.path.TrimEnd('\')) { $w.Quit(); $n++ } } catch {} }
      $r = @{ n = $n }
    } elseif ($q.op -eq 'dialog') {
      $d = Find-Dialog $q.hwnd $q.dlgs
      $r = if ($d) { @{ found = $true; title = $d.title; text = $d.text; buttons = $d.names; typing = $d.typing } } else { @{ found = $false } }
    } elseif ($q.op -eq 'press') {
      $d = Find-Dialog $q.hwnd $q.dlgs
      $b = if ($d) { $d.btns | Where-Object { $_.Current.Name -eq $q.button } | Select-Object -First 1 }
      if (-not $b) { throw 'GONE' }
      $ip = $null
      if ($b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) { $ip.Invoke() }
      else { [void][PdW]::PostMessage([IntPtr][long]$b.Current.NativeWindowHandle, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero) }  # BM_CLICK
      $r = @{ ok = $true }
    } else { throw 'Unknown request' }
  } catch { $r = @{ error = "$($_.Exception.Message)" } }
  [Console]::Out.WriteLine((ConvertTo-Json -InputObject $r -Compress -Depth 6))
  [Console]::Out.Flush()
}
"""

FILE_SKIP = (".exe", ".lnk", ".url", ".bat", ".cmd", ".ps1")
CONSOLES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}  # e.g. PhoneDeck's own window


def look_for(target):
    """What the window of a folder or a file looks like: ('folder', path) or
    ('file', name, name without extension, program). None for programs and links."""
    if not target or re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]+:", target):
        return None
    try:
        if os.path.isdir(target):
            return ("folder", os.path.normcase(os.path.normpath(target)))
        if os.path.isfile(target) and not target.lower().endswith(FILE_SKIP):
            f = Path(target)
            return ("file", f.name.lower(), f.stem.lower(), assoc_exe(f.suffix))
    except OSError:
        pass
    return None


class Programs:
    """Knows which program each button opens, whether it has a window open, and closes it.

    Folders, files and media have no program of their own: for those it remembers the window
    that came up when the button was tapped, and also knows them by their name in a title."""

    def __init__(self, store):
        self.store = store
        self.specs = {}
        self.lock = threading.Lock()
        self.open = []           # "page:slot" of buttons whose program has a window
        self.wanted_until = 0
        self.kick = threading.Event()
        self.looks = {}
        self.owned = {}          # "page:slot" -> windows that came up when that button was tapped
        self.asks = {}           # questions a closing program asked, waiting for the phone
        self.ps = PsHelper(DESK_PS, "the open windows")
        threading.Thread(target=self._run, daemon=True).start()

    def look(self, target):
        if target not in self.looks:
            self.looks[target] = look_for(target)
        return self.looks[target]

    def folders(self):
        try:
            return [(f["hwnd"], os.path.normcase(os.path.normpath(f["path"])))
                    for f in self.ps.ask({"op": "folders"})["list"]]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log("Could not list the open folders:", e)
            return []

    def snapshot(self):
        return {h for h, _, _ in app_windows()}

    @staticmethod
    def dialogs(h, pid):
        """Message boxes of that program, and windows that belong to its window."""
        out = []
        if WIN:
            def each(w, _):
                if w != h and _Visible(w) and (_GetWindow(w, 4) == h or (
                        window_class(w) == "#32770" and window_pid(w) == pid)):
                    out.append(w)
                return True
            cb = WNDENUMPROC(each)
            _EnumWindows(cb, 0)
        return out

    def track(self, key, target, before):
        """After a tap on a folder/file/media button: remember the window it brought up."""
        lk = self.look(target)
        if not WIN or (lk and lk[0] == "folder"):  # folders are found by their path instead
            return

        def watch():
            end = time.time() + 10
            while time.time() < end:
                time.sleep(0.3)
                h = foreground()
                if not h or not _Visible(h) or window_class(h) in CONSOLES:
                    continue
                title = window_title(h).lower()
                named = lk and lk[0] == "file" and (lk[1] in title or lk[2] in title)
                if h not in before or named:
                    path = (process_path(window_pid(h)) or "").lower()
                    if path.endswith("\\explorer.exe") or window_pid(h) == os.getpid():
                        continue  # the taskbar or the desktop, not what was opened
                    self.owned.setdefault(key, set()).add(h)
                    self.kick.set()
                    return
        threading.Thread(target=watch, daemon=True).start()

    def others(self, key, lk, wins, paths, folders):
        """The windows of a folder/file/media button, as [(hwnd, pid, title)]."""
        out, seen = [], set()
        by = {h: (pids, title) for h, pids, title in wins}
        for h in list(self.owned.get(key, ())):
            if not (_IsWindow(h) and _Visible(h)):
                self.owned[key].discard(h)
            elif h not in seen:
                seen.add(h)
                out.append((h, window_pid(h), window_title(h)))
        if lk and lk[0] == "folder":
            for h, path in folders or ():
                if path == lk[1] and h in by and h not in seen:
                    seen.add(h)
                    out.append((h, next(iter(by[h][0])), by[h][1]))
        elif lk and lk[0] == "file" and lk[3]:
            for h, pids, title in wins:
                t = title.lower()
                if h not in seen and (lk[1] in t or re.search(r"(^|\W)%s($|\W)" % re.escape(lk[2]), t)) \
                        and any(os.path.basename((paths.get(p) or "").lower()) == lk[3] for p in pids):
                    seen.add(h)
                    out.append((h, next(iter(pids)), title))
        return out

    def targets(self):
        with self.store.lock:
            return [(p["id"], s, k["action"].get("target") or "") for p in self.store.cfg["pages"]
                    for s, k in p["keys"].items() if k["action"]["type"] in ("open", "voice")]

    def resolve(self, targets):
        with self.lock:
            todo = sorted({t for t in targets if t and t != "note" and t not in self.specs})
            if not todo:
                return
            looked = {"lnk": {}, "pfn": {}}
            lnk = [t for t in todo if t.lower().endswith(".lnk")]
            pfn = [t.split("\\", 1)[1].split("!")[0] for t in todo
                   if t.lower().startswith("shell:appsfolder\\") and "!" in t]
            if WIN and (lnk or pfn):
                q = base64.b64encode(json.dumps({"lnk": lnk, "pfn": pfn}).encode()).decode()
                try:
                    got = json.loads(powershell(LOOKUP_PS.replace("%s", q, 1)) or "{}")
                    looked = {"lnk": got.get("lnk") or {}, "pfn": got.get("pfn") or {}}
                except (OSError, ValueError, subprocess.SubprocessError) as e:
                    log("Could not look up programs:", e)
            for t in todo:
                try:
                    self.specs[t] = spec_for(t, looked)
                except (OSError, ValueError) as e:
                    log("Could not look up", t, e)
                    self.specs[t] = None

    def spec(self, target):
        if target not in self.specs:
            self.resolve([target])
        return self.specs.get(target)

    def windows_of(self, spec):
        paths = {}
        out = []
        for h, pids, title in app_windows():
            for pid in pids:
                if pid not in paths:
                    paths[pid] = process_path(pid)
                if spec_matches(spec, paths[pid]):
                    out.append((h, pid, title))
                    break
        return out

    def _run(self):
        while True:
            self.kick.wait(2)
            self.kick.clear()
            try:
                keys = self.targets()
                self.resolve([t for _, _, t in keys])
                if time.time() > self.wanted_until:
                    continue
                paths, wins = {}, app_windows()
                for pid in {p for _, pids, _ in wins for p in pids}:
                    paths[pid] = process_path(pid)
                keys = [(pg, s, t) for pg, s, t in keys if self._is_open_key(pg, s)]
                need = any(not self.specs.get(t) and (self.look(t) or ("",))[0] == "folder"
                           for _, _, t in keys)
                folders = self.folders() if need else []
                self.open = ["%s:%s" % (pg, s) for pg, s, t in keys
                             if (any(spec_matches(self.specs.get(t), paths.get(p))
                                     for _, pids, _ in wins for p in pids) if self.specs.get(t)
                                 else self.others("%s:%s" % (pg, s), self.look(t), wins, paths, folders))]
            except Exception as e:  # keep watching; one bad lookup must not stop the X buttons
                log("Program watch:", e)

    def _is_open_key(self, page, slot):
        a = self.store.action(page, slot)
        return bool(a) and a["type"] == "open"

    def close(self, target, label, force, key=""):
        spec = self.spec(target)
        if not spec:
            return self.close_other(target, label, force, key)
        if spec[0] == "dir" and len(Path(spec[1]).parts) < 3:
            raise ValueError("PhoneDeck won't close everything in " + spec[1])
        me = os.getpid()
        if not force:
            wins = [w for w in self.windows_of(spec) if w[1] != me]
            if not wins:
                raise ValueError(label + " has no window open.")
            if any(os.path.basename((process_path(w[1]) or "").lower()) in PROTECTED for w in wins):
                raise ValueError("That is part of Windows, so PhoneDeck won't close it.")
            refused = [w for w in wins if not _Post(w[0], 0x0010, 0, 0)]  # WM_CLOSE, like its X
            if len(refused) == len(wins):
                raise OSError(label + " runs as administrator, so Windows won't let PhoneDeck close "
                              "it. Start PhoneDeck as administrator too.")
            return self.after_close(wins, label)
        procs = [(pid, path) for pid in all_pids() if pid != me
                 for path in [process_path(pid)] if spec_matches(spec, path)]
        if not procs:
            raise ValueError(label + " is not running.")
        if any(os.path.basename(p.lower()) in PROTECTED for _, p in procs):
            raise ValueError("That is part of Windows, so PhoneDeck won't close it.")
        ended = 0
        for pid, _ in procs:
            h = _OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
            if h:
                ended += bool(_Terminate(h, 1))
                _CloseHandle(h)
        if not ended:
            raise OSError(label + " runs as administrator, so Windows won't let PhoneDeck end it. "
                          "Start PhoneDeck as administrator too.")
        return {"message": "Ended " + label + "."}

    def close_other(self, target, label, force, key):
        """The X of a folder, file or media button."""
        lk = self.look(target)
        wins_all = app_windows()
        paths = {p: process_path(p) for _, pids, _ in wins_all for p in pids}
        folders = self.folders() if lk and lk[0] == "folder" else []
        wins = self.others(key, lk, wins_all, paths, folders)
        if not wins:
            raise ValueError(label + " has no window open." if lk else
                             "PhoneDeck doesn't know which window %s opened. Tap the button, then "
                             "the X." % label)
        if lk and lk[0] == "folder":
            if force:
                raise ValueError("A folder closes with a tap on the X; there is nothing to force.")
            self.ps.ask({"op": "quitfolder", "path": lk[1]})  # just that folder, not the other tabs
            return {"message": "Closed the %s folder." % label}
        if any(os.path.basename((paths.get(pid) or process_path(pid) or "").lower()) in PROTECTED
               for _, pid, _ in wins):
            raise ValueError("That window is part of Windows, so PhoneDeck won't close it.")
        if force:
            ended = 0
            for pid in {pid for _, pid, _ in wins if pid != os.getpid()}:
                h = _OpenProcess(0x0001, False, pid)
                if h:
                    ended += bool(_Terminate(h, 1))
                    _CloseHandle(h)
            if not ended:
                raise OSError("Windows won't let PhoneDeck end it. Start PhoneDeck as administrator.")
            return {"message": "Ended " + label + "."}
        for h, _, _ in wins:
            _Post(h, 0x0010, 0, 0)  # WM_CLOSE, like the window's own X
        return self.after_close(wins, label)

    def after_close(self, wins, label, answered=False):
        """Wait a moment: closed, or is the program asking something (like "Save changes?")?"""
        live = [(h, pid) for h, pid, _ in wins]
        end = time.time() + 3
        while time.time() < end:
            time.sleep(0.4)
            live = [(h, pid) for h, pid in live if _IsWindow(h) and _Visible(h)]
            if not live:
                return {"message": "Closed %s." % label}
            for h, pid in live:
                try:
                    d = self.ps.ask({"op": "dialog", "hwnd": h, "dlgs": self.dialogs(h, pid)},
                                    timeout=8)
                except (OSError, ValueError) as e:
                    log("Could not read the window's question:", e)
                    d = {}
                if not d.get("found"):
                    continue
                if d.get("typing"):
                    return {"message": "%s is asking something on the PC that needs typing, like a "
                                       "file name. Finish it there." % label}
                now = time.time()
                self.asks = {k: v for k, v in self.asks.items() if v["until"] > now}
                aid = secrets.token_urlsafe(9)
                self.asks[aid] = {"hwnd": h, "pid": pid, "label": label, "wins": wins,
                                  "until": now + 600}
                return {"ask": {"id": aid, "label": label, "title": d.get("title") or label,
                                "text": d.get("text") or "", "buttons": (d.get("buttons") or [])[:6]}}
        if answered:
            return {"message": "%s stays open." % label}
        return {"message": "Closing %s. If it won't close, hold the X to force it." % label}

    def close_at(self, mon, fx, fy):
        """The window under a tap on the mirrored screen: close it like its X (e.g. a popup)."""
        if not WIN:
            raise ValueError("This works on Windows only.")
        ms = monitors()
        m = ms[max(0, min(int(mon), len(ms) - 1))]
        old = _DpiContext(ctypes.c_void_p(-4))
        try:
            pt = W.POINT(m["x"] + int(float(fx) * m["w"]), m["y"] + int(float(fy) * m["h"]))
            h = _fn(user32.WindowFromPoint, W.HWND, W.POINT)(pt)
        finally:
            if old:
                _DpiContext(old)
        h = _RootOwner(h, 2) if h else None  # GA_ROOT: the whole window, not a button inside it
        if not h or window_class(h) in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            raise ValueError("There is no window there, only the desktop or the taskbar.")
        pid = window_pid(h)
        name = os.path.basename((process_path(pid) or "").lower())
        if pid == os.getpid() or (name in PROTECTED and window_class(h) != "CabinetWClass"):
            raise ValueError("That is part of Windows, so PhoneDeck won't close it.")
        label = window_title(h) or "That window"
        if len(label) > 40:
            label = label[:38] + "..."
        _Post(h, 0x0010, 0, 0)  # WM_CLOSE, like its X
        return self.after_close([(h, pid, label)], label)

    def answer(self, aid, button):
        """The phone picked one of the question's buttons: press it on the PC."""
        a = self.asks.pop(aid, None)
        if not a or a["until"] < time.time():
            raise ValueError("That question is gone. Check the PC.")
        try:
            self.ps.ask({"op": "press", "hwnd": a["hwnd"], "dlgs": self.dialogs(a["hwnd"], a["pid"]),
                         "button": str(button)},
                        timeout=8)
        except ValueError:
            raise ValueError("That question is no longer showing on the PC.")
        return self.after_close(a["wins"], a["label"], answered=True)


# ------------------------------------------------------------ voice typing

class NotInFront(OSError):
    pass


def documents_dir():
    if WIN:
        class GUID(ctypes.Structure):
            _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", ctypes.c_ubyte * 8)]
        g = GUID(0xFDD39AD0, 0x238F, 0x46AF,
                 (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        p = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
            try:
                return Path(p.value)
            finally:
                ctypes.windll.ole32.CoTaskMemFree(p)
    return Path.home() / "Documents"


class Voice:
    """One dictation at a time: the phone turns speech into text, the PC types it.

    Text only goes to the window the dictation started in, and only while it is in front.
    """

    IDLE_LIMIT = 120  # seconds without a word before the dictation is forgotten

    def __init__(self, programs):
        self.programs = programs
        self.s = None
        self.lock = threading.Lock()

    def _wait_window(self, test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            h = foreground()
            if h and test(h):
                return h
            time.sleep(0.15)
        return None

    def start(self, a, label):
        target = a.get("target") or ""
        s = {"id": secrets.token_urlsafe(12), "finish": a.get("finish") or "none", "file": None,
             "typed": 0, "seen": time.time(), "label": label}
        if a.get("search"):  # voice search: collect the words, open the results page at the end
            if not re.match(r"^https?://", a["search"]) or "%s" not in a["search"]:
                raise ValueError("This search button needs a web address with %s where the words go.")
            s.update(search=a["search"], text="", hwnd=None)
            with self.lock:
                self.s = s
            host = (urllib.parse.urlsplit(a["search"]).hostname or "the web").replace("www.", "")
            return {"id": s["id"], "window": host, "search": True}
        if target == "note":
            folder = Path(a.get("folder") or documents_dir() / "PhoneDeck notes")
            folder.mkdir(parents=True, exist_ok=True)
            f = folder / time.strftime("Note %Y-%m-%d %H.%M.%S.txt")
            f.write_bytes(b"")  # the file exists, so Ctrl+S later saves without asking for a name
            s["file"] = f
            subprocess.Popen(["notepad.exe", str(f)], creationflags=NO_WINDOW)
            h = self._wait_window(lambda h: f.stem in window_title(h), 10)
            if not h:  # it opened behind another window
                h = next((w for w, _, t in app_windows() if f.stem in t), None)
                if h:
                    _SetForeground(h)
        elif target:
            spec = self.programs.spec(target)
            before = foreground()
            open_target(target)
            if spec:
                h = self._wait_window(lambda h: spec_matches(spec, process_path(window_pid(h))), 15)
                if not h:
                    h = next((w for w, _, _ in self.programs.windows_of(spec)), None)
                    if h:
                        _SetForeground(h)
            else:
                h = self._wait_window(lambda h: h != before, 10) or foreground()
            time.sleep(0.7)  # let the program put the cursor in its text box
        else:
            h = foreground()
        if not h or (WIN and not _IsWindow(h)):
            raise OSError("The window to type into did not open. Try again.")
        s["hwnd"] = h
        with self.lock:
            self.s = s
        return {"id": s["id"], "window": window_title(h) if WIN else ""}

    def _session(self, sid):
        with self.lock:
            s = self.s
        if not s or not secrets.compare_digest(s["id"], str(sid)):
            raise ValueError("This voice typing has ended. Tap the button again.")
        if time.time() - s["seen"] > self.IDLE_LIMIT:
            self.s = None
            raise ValueError("Voice typing stopped after two quiet minutes. Tap the button again.")
        if s.get("search"):
            s["seen"] = time.time()
            return s
        if WIN and not _IsWindow(s["hwnd"]):
            self.s = None
            raise ValueError("The window was closed, so voice typing stopped.")
        if WIN and foreground() != s["hwnd"]:
            raise NotInFront("Paused: click into %s on the PC to carry on."
                             % (window_title(s["hwnd"])[:60] or "the window"))
        if WIN and s["file"] and s["file"].stem not in window_title(s["hwnd"]):
            raise NotInFront("Paused: click the tab \"%s\" in Notepad to carry on." % s["file"].name)
        s["seen"] = time.time()
        return s

    def type(self, sid, text):
        text = str(text)[:4000]
        s = self._session(sid)
        if s.get("search"):
            s["text"] = (s["text"] + text)[:500]
            return
        type_text(text, newline=(0x10, 0x0D))  # Shift+Enter: a new line, even in chat boxes
        s["typed"] += len(text)

    def finish(self, sid, cancel):
        if cancel:
            with self.lock:
                if self.s and self.s["id"] == sid:
                    self.s = None
            return {"message": "Voice typing stopped."}
        s = self._session(sid)
        if s.get("search"):
            with self.lock:
                self.s = None
            q = " ".join(s["text"].split())
            if not q:
                return {"message": "Nothing was said, so nothing was searched."}
            open_target(s["search"].replace("%s", urllib.parse.quote_plus(q)))
            return {"message": "Searching for \u201c%s\u201d" % q[:80]}
        how, f, msg = s["finish"], s["file"], "Done."
        if how in ("save", "saveclose"):
            if f and not s["typed"]:
                msg = "Nothing was said, so no note was kept."
            else:
                time.sleep(0.3)  # let the program catch up with the last words first
                press_codes([0x11, 0x53])  # Ctrl+S
                if f:
                    end = time.time() + 4
                    while time.time() < end and f.stat().st_size == 0:
                        time.sleep(0.15)
                    if f.stat().st_size == 0:
                        raise OSError("Notepad did not save. Your text is still there: save it "
                                      "with Ctrl+S on the PC.")
                    msg = "Saved as %s in %s" % (f.name, f.parent.name)
                else:
                    msg = "Saved."
            if how == "saveclose":
                time.sleep(0.2)
                if foreground() == s["hwnd"] and (not f or f.stem in window_title(s["hwnd"])):
                    press_codes([0x11, 0x57])  # Ctrl+W closes Notepad's tab
                    time.sleep(0.6)
                # Old Notepad has no tabs, so close its window. Never do that to the new Notepad:
                # its window may hold other, unsaved tabs.
                if (f and _IsWindow(s["hwnd"]) and f.stem in window_title(s["hwnd"])
                        and "\\windowsapps\\" not in (process_path(window_pid(s["hwnd"])) or "").lower()):
                    _Post(s["hwnd"], 0x0010, 0, 0)
            if f and not s["typed"]:
                time.sleep(0.5)
                try:
                    if f.stat().st_size == 0:
                        f.unlink()
                except OSError:
                    pass
        elif how == "enter":
            time.sleep(0.3)
            press_codes([0x0D])
            msg = "Sent."
        with self.lock:
            self.s = None
        return {"message": msg}


# ------------------------------------------------------------- screenshots

def known_folder(guid):
    """A Windows special folder (Pictures, Screenshots...) by its id, or None."""
    if not WIN:
        return None
    import uuid
    g = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le)
    p = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) != 0:
        return None
    try:
        return Path(p.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(p)


def screenshots_dir():
    d = known_folder("b7bede81-df94-4682-a7d8-57a52620b86f")  # the folder Win+PrintScreen uses
    if not d:
        d = (known_folder("33e28130-4e1e-4676-835a-98395c3bc3bb") or Path.home() / "Pictures") / "Screenshots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def png_bytes(w, h, bgra):
    rgb = bytearray(w * h * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    row = w * 3
    raw = b"".join(b"\x00" + rgb[i:i + row] for i in range(0, len(rgb), row))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


if WIN:
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT),
                    ("dwFlags", W.DWORD)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                    ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                    ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
                    ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]

    _CursorPos = _fn(user32.GetCursorPos, W.BOOL, ctypes.POINTER(W.POINT))
    _MonitorAt = _fn(user32.MonitorFromPoint, W.HMONITOR, W.POINT, W.DWORD)
    _MonitorInfo = _fn(user32.GetMonitorInfoW, W.BOOL, W.HMONITOR, ctypes.POINTER(MONITORINFO))
    _DpiContext = _fn(user32.SetThreadDpiAwarenessContext, ctypes.c_void_p, ctypes.c_void_p)
    _GetDC = _fn(user32.GetDC, W.HDC, W.HWND)
    _ReleaseDC = _fn(user32.ReleaseDC, ctypes.c_int, W.HWND, W.HDC)
    _MemDC = _fn(gdi32.CreateCompatibleDC, W.HDC, W.HDC)
    _NewBitmap = _fn(gdi32.CreateCompatibleBitmap, W.HBITMAP, W.HDC, ctypes.c_int, ctypes.c_int)
    _Select = _fn(gdi32.SelectObject, W.HGDIOBJ, W.HDC, W.HGDIOBJ)
    _BitBlt = _fn(gdi32.BitBlt, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, W.HDC, ctypes.c_int, ctypes.c_int, W.DWORD)
    _DIBits = _fn(gdi32.GetDIBits, ctypes.c_int, W.HDC, W.HBITMAP, W.UINT, W.UINT,
                  ctypes.c_void_p, ctypes.POINTER(BITMAPINFOHEADER), W.UINT)
    _DeleteObject = _fn(gdi32.DeleteObject, W.BOOL, W.HGDIOBJ)
    _DeleteDC = _fn(gdi32.DeleteDC, W.BOOL, W.HDC)
    _OpenClip = _fn(user32.OpenClipboard, W.BOOL, W.HWND)
    _EmptyClip = _fn(user32.EmptyClipboard, W.BOOL)
    _SetClip = _fn(user32.SetClipboardData, W.HANDLE, W.UINT, W.HANDLE)
    _CloseClip = _fn(user32.CloseClipboard, W.BOOL)
    _GAlloc = _fn(kernel32.GlobalAlloc, W.HGLOBAL, W.UINT, ctypes.c_size_t)
    _GLock = _fn(kernel32.GlobalLock, ctypes.c_void_p, W.HGLOBAL)
    _GUnlock = _fn(kernel32.GlobalUnlock, W.BOOL, W.HGLOBAL)
    _GFree = _fn(kernel32.GlobalFree, W.HGLOBAL, W.HGLOBAL)

    def grab_screen_under_mouse():
        """(width, height, BGRA bytes) of the whole monitor the mouse pointer is on, in real pixels."""
        old = _DpiContext(ctypes.c_void_p(-4))  # per-monitor aware: no blurry scaling
        try:
            pt = W.POINT()
            _CursorPos(ctypes.byref(pt))
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            _MonitorInfo(_MonitorAt(pt, 2), ctypes.byref(info))  # 2: the nearest monitor
            r = info.rcMonitor
            x, y, w, h = r.left, r.top, r.right - r.left, r.bottom - r.top
            screen = _GetDC(None)
            mem = _MemDC(screen)
            bmp = _NewBitmap(screen, w, h)
            try:
                before = _Select(mem, bmp)
                ok = _BitBlt(mem, 0, 0, w, h, screen, x, y, 0x40CC0020)  # SRCCOPY | CAPTUREBLT
                _Select(mem, before)
                head = BITMAPINFOHEADER(40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)  # top-down rows
                buf = ctypes.create_string_buffer(w * h * 4)
                if not ok or _DIBits(mem, bmp, 0, h, buf, ctypes.byref(head), 0) != h:
                    raise OSError("Windows did not allow the screenshot.")
                return w, h, buf.raw
            finally:
                _DeleteObject(bmp)
                _DeleteDC(mem)
                _ReleaseDC(None, screen)
        finally:
            if old:
                _DpiContext(old)

    def copy_image(w, h, bgra):
        """Puts the picture on the clipboard, so Ctrl+V pastes it like after PrintScreen."""
        row = w * 3
        pad = (4 - row % 4) % 4
        bgr = bytearray(w * h * 3)
        bgr[0::3], bgr[1::3], bgr[2::3] = bgra[0::4], bgra[1::4], bgra[2::4]
        rows = [bytes(bgr[i:i + row]) + b"\x00" * pad for i in range(0, len(bgr), row)]
        rows.reverse()  # clipboard pictures are stored bottom row first
        data = bytes(BITMAPINFOHEADER(40, w, h, 1, 24, 0, 0, 0, 0, 0, 0)) + b"".join(rows)
        for _ in range(10):  # another program may have the clipboard open for a moment
            if _OpenClip(None):
                break
            time.sleep(0.05)
        else:
            raise OSError("clipboard busy")
        try:
            _EmptyClip()
            mem = _GAlloc(0x0002, len(data))  # GMEM_MOVEABLE
            if not mem:
                raise OSError("no memory")
            ctypes.memmove(_GLock(mem), data, len(data))
            _GUnlock(mem)
            if not _SetClip(8, mem):  # CF_DIB
                _GFree(mem)
                raise OSError("clipboard refused")
        finally:
            _CloseClip()


def screenshot():
    if not WIN:
        raise ValueError("Screenshots work on Windows only.")
    w, h, bgra = grab_screen_under_mouse()
    folder = screenshots_dir()
    f = folder / time.strftime("Screenshot %Y-%m-%d %H%M%S.png")
    n = 2
    while f.exists():
        f = folder / (time.strftime("Screenshot %Y-%m-%d %H%M%S") + " (%d).png" % n)
        n += 1
    f.write_bytes(png_bytes(w, h, bgra))
    try:
        copy_image(w, h, bgra)
        copied = " and copied (Ctrl+V to paste)"
    except OSError:
        copied = ""
    log("Screenshot saved:", f)
    return "Screenshot saved in %s%s." % (folder.name, copied)


# ---------------------------------------------- browser remote (tabs, mouse)

BROWSERS = {"chrome": ("chrome.exe", "Chrome"), "msedge": ("msedge.exe", "Edge"),
            "brave": ("brave.exe", "Brave")}
# Only these keys can be sent from the remote, and only to the browser.
# ------------------------------------------------------------ screen mirror

if WIN:
    gdiplus = ctypes.WinDLL("gdiplus")
    ole32 = ctypes.WinDLL("ole32")

    class _GUIDB(ctypes.Structure):
        _fields_ = [("b", ctypes.c_ubyte * 16)]

    def _guid(text):
        import uuid
        g = _GUIDB()
        ctypes.memmove(g.b, uuid.UUID(text).bytes_le, 16)
        return g

    class _EncParam(ctypes.Structure):
        _fields_ = [("Guid", _GUIDB), ("NumberOfValues", ctypes.c_ulong), ("Type", ctypes.c_ulong),
                    ("Value", ctypes.c_void_p)]

    class _EncParams(ctypes.Structure):
        _fields_ = [("Count", ctypes.c_uint), ("Parameter", _EncParam * 1)]

    class _GdipStart(ctypes.Structure):
        _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                    ("SuppressBackgroundThread", W.BOOL), ("SuppressExternalCodecs", W.BOOL)]

    class _CursorInfo(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("flags", W.DWORD), ("hCursor", W.HANDLE), ("pt", W.POINT)]

    class _IconInfo(ctypes.Structure):
        _fields_ = [("fIcon", W.BOOL), ("xHotspot", W.DWORD), ("yHotspot", W.DWORD),
                    ("hbmMask", W.HBITMAP), ("hbmColor", W.HBITMAP)]

    MONITORENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)
    _EnumMonitors = _fn(user32.EnumDisplayMonitors, W.BOOL, W.HDC, ctypes.c_void_p, MONITORENUMPROC,
                        W.LPARAM)
    _Stretch = _fn(gdi32.StretchBlt, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                   ctypes.c_int, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.DWORD)
    _StretchMode = _fn(gdi32.SetStretchBltMode, ctypes.c_int, W.HDC, ctypes.c_int)
    _BrushOrg = _fn(gdi32.SetBrushOrgEx, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
    _GetCursorInfo = _fn(user32.GetCursorInfo, W.BOOL, ctypes.POINTER(_CursorInfo))
    _GetIconInfo = _fn(user32.GetIconInfo, W.BOOL, W.HANDLE, ctypes.POINTER(_IconInfo))
    _DrawIcon = _fn(user32.DrawIconEx, W.BOOL, W.HDC, ctypes.c_int, ctypes.c_int, W.HANDLE, ctypes.c_int,
                    ctypes.c_int, W.UINT, W.HANDLE, W.UINT)
    _SetCursorPos = _fn(user32.SetCursorPos, W.BOOL, ctypes.c_int, ctypes.c_int)
    _StreamOnHGlobal = _fn(ole32.CreateStreamOnHGlobal, ctypes.c_long, W.HGLOBAL, W.BOOL,
                           ctypes.POINTER(ctypes.c_void_p))
    _HGlobalOf = _fn(ole32.GetHGlobalFromStream, ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(W.HGLOBAL))
    _GLockS = _fn(kernel32.GlobalLock, ctypes.c_void_p, W.HGLOBAL)
    _GUnlockS = _fn(kernel32.GlobalUnlock, W.BOOL, W.HGLOBAL)
    _Seek = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_ulong,
                               ctypes.POINTER(ctypes.c_ulonglong))
    _Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _GdipFromHBM = _fn(gdiplus.GdipCreateBitmapFromHBITMAP, ctypes.c_int, W.HBITMAP, W.HPALETTE,
                       ctypes.POINTER(ctypes.c_void_p))
    _GdipSave = _fn(gdiplus.GdipSaveImageToStream, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                    ctypes.POINTER(_GUIDB), ctypes.POINTER(_EncParams))
    _GdipDispose = _fn(gdiplus.GdipDisposeImage, ctypes.c_int, ctypes.c_void_p)
    _GdipStartup = _fn(gdiplus.GdiplusStartup, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t),
                       ctypes.POINTER(_GdipStart), ctypes.c_void_p)
    _JPEG = _guid("557CF401-1A04-11D3-9A73-0000F81EF32E")
    _QUALITY = _guid("1D5BE4B5-FA4A-452D-9CDD-5DB35105E7EB")
    _gdip = {"token": None, "lock": threading.Lock()}

    def _gdip_on():
        with _gdip["lock"]:
            if _gdip["token"] is None:
                t, inp = ctypes.c_size_t(), _GdipStart(1, None, False, False)
                if _GdipStartup(ctypes.byref(t), ctypes.byref(inp), None) != 0:
                    raise OSError("Windows' picture encoder did not start.")
                _gdip["token"] = t

    def monitors():
        """The PC's screens, left to right: [{x, y, w, h, primary}] in real pixels."""
        old = _DpiContext(ctypes.c_void_p(-4))
        try:
            out = []

            def each(hm, hdc, rect, _):
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                _MonitorInfo(hm, ctypes.byref(info))
                r = info.rcMonitor
                out.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                            "primary": bool(info.dwFlags & 1)})
                return True
            cb = MONITORENUMPROC(each)
            _EnumMonitors(None, None, cb, 0)
            return sorted(out, key=lambda m: (m["x"], m["y"]))
        finally:
            if old:
                _DpiContext(old)

    def grab_jpeg(mon, width, quality=60):
        """One frame of a screen, shrunk to `width` pixels across, as JPEG bytes (with the pointer)."""
        _gdip_on()
        old = _DpiContext(ctypes.c_void_p(-4))
        try:
            ms = monitors()
            m = ms[max(0, min(int(mon), len(ms) - 1))]
            x, y, w, h = m["x"], m["y"], m["w"], m["h"]
            tw = max(160, min(int(width), w))
            th = max(90, round(h * tw / w))
            screen = _GetDC(None)
            big, small = _MemDC(screen), _MemDC(screen)
            bbig, bsmall = _NewBitmap(screen, w, h), _NewBitmap(screen, tw, th)
            bmp, stream = ctypes.c_void_p(), ctypes.c_void_p()
            try:
                o1 = _Select(big, bbig)
                _BitBlt(big, 0, 0, w, h, screen, x, y, 0x40CC0020)
                ci = _CursorInfo()
                ci.cbSize = ctypes.sizeof(_CursorInfo)
                if _GetCursorInfo(ctypes.byref(ci)) and ci.flags & 1 and \
                        x <= ci.pt.x < x + w and y <= ci.pt.y < y + h:
                    ii = _IconInfo()
                    hx = hy = 0
                    if _GetIconInfo(ci.hCursor, ctypes.byref(ii)):
                        hx, hy = ii.xHotspot, ii.yHotspot
                        for b in (ii.hbmMask, ii.hbmColor):
                            if b:
                                _DeleteObject(b)
                    _DrawIcon(big, ci.pt.x - x - hx, ci.pt.y - y - hy, ci.hCursor, 0, 0, 0, None, 3)
                o2 = _Select(small, bsmall)
                _StretchMode(small, 4)  # HALFTONE: smooth shrinking, small text stays readable
                _BrushOrg(small, 0, 0, None)
                _Stretch(small, 0, 0, tw, th, big, 0, 0, w, h, 0x00CC0020)
                _Select(small, o2)
                _Select(big, o1)
                if _GdipFromHBM(bsmall, None, ctypes.byref(bmp)) != 0:
                    raise OSError("Could not read the screen.")
                if _StreamOnHGlobal(None, True, ctypes.byref(stream)) != 0:
                    raise OSError("no memory")
                q = ctypes.c_ulong(max(20, min(int(quality), 90)))
                params = _EncParams(1)
                params.Parameter[0] = _EncParam(_QUALITY, 1, 4, ctypes.cast(ctypes.byref(q), ctypes.c_void_p))
                if _GdipSave(bmp, stream, ctypes.byref(_JPEG), ctypes.byref(params)) != 0:
                    raise OSError("Could not encode the screen.")
                vt = ctypes.cast(ctypes.cast(stream, ctypes.POINTER(ctypes.c_void_p))[0],
                                 ctypes.POINTER(ctypes.c_void_p))
                size = ctypes.c_ulonglong()
                _Seek(vt[5])(stream, 0, 1, ctypes.byref(size))  # STREAM_SEEK_CUR: bytes written
                hg = W.HGLOBAL()
                _HGlobalOf(stream, ctypes.byref(hg))
                ptr = _GLockS(hg)
                try:
                    data = ctypes.string_at(ptr, size.value)
                finally:
                    _GUnlockS(hg)
                return data, {"w": w, "h": h, "count": len(ms)}
            finally:
                if bmp:
                    _GdipDispose(bmp)
                if stream:
                    vt = ctypes.cast(ctypes.cast(stream, ctypes.POINTER(ctypes.c_void_p))[0],
                                     ctypes.POINTER(ctypes.c_void_p))
                    _Release(vt[2])(stream)
                _DeleteObject(bbig)
                _DeleteObject(bsmall)
                _DeleteDC(big)
                _DeleteDC(small)
                _ReleaseDC(None, screen)
        finally:
            if old:
                _DpiContext(old)

    def click_screen(mon, fx, fy, how):
        """A click at a spot of a screen, given as fractions (0..1) of its width and height."""
        old = _DpiContext(ctypes.c_void_p(-4))
        try:
            ms = monitors()
            m = ms[max(0, min(int(mon), len(ms) - 1))]
            px = m["x"] + min(m["w"] - 1, max(0, int(float(fx) * m["w"])))
            py = m["y"] + min(m["h"] - 1, max(0, int(float(fy) * m["h"])))
            _SetCursorPos(px, py)
        finally:
            if old:
                _DpiContext(old)
        if how == "move":
            return
        down, up = (8, 16) if how == "right" else (2, 4)
        for _ in range(2 if how == "double" else 1):
            send_mouse(down)
            send_mouse(up)
            time.sleep(0.04)
else:
    def monitors():
        return []

    def grab_jpeg(mon, width, quality=60):
        raise ValueError("Screen mirroring works on Windows only.")

    def click_screen(mon, fx, fy, how):
        raise ValueError("Screen mirroring works on Windows only.")


SCREEN_KEYS = {"esc": "Esc", "enter": "Enter", "tab": "Tab", "alttab": "Alt+Tab", "space": "Space",
               "win": "Win"}

TOUCH_KEYS = {"tab": "Tab", "backspace": "Backspace", "delete": "Delete", "f11": "F11"}
REMOTE_KEYS = {"back": "Alt+Left", "forward": "Alt+Right", "reload": "F5", "newtab": "Ctrl+T",
               "closetab": "Ctrl+W", "reopen": "Ctrl+Shift+T", "up": "Up", "down": "Down",
               "left": "Left", "right": "Right", "pgup": "PageUp", "pgdn": "PageDown",
               "enter": "Enter", "esc": "Esc", "space": "Space", "home": "Home", "end": "End"}

# Chrome's tab strip can be read through Windows' accessibility interface (UI Automation).
# PowerShell takes a second to start, so one hidden copy stays open and answers one line at a time.
TABS_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::InputEncoding = $utf8; [Console]::OutputEncoding = $utf8
$AE = [System.Windows.Automation.AutomationElement]
$CTP = $AE::ControlTypeProperty
$isStrip = New-Object System.Windows.Automation.PropertyCondition($CTP, [System.Windows.Automation.ControlType]::Tab)
$isTab = New-Object System.Windows.Automation.PropertyCondition($CTP, [System.Windows.Automation.ControlType]::TabItem)
$isChromeStrip = New-Object System.Windows.Automation.PropertyCondition($AE::ClassNameProperty, 'TabContainer')
$SIP = [System.Windows.Automation.SelectionItemPattern]::Pattern
$Desc = [System.Windows.Automation.TreeScope]::Descendants
$strips = @{}
function Get-Tabs($h) {
  $s = $strips["$h"]
  if ($s) { try { $null = $s.Current.ControlType } catch { $s = $null } }
  if (-not $s) {
    # Chrome's own tab strip, not a web page's tabs ("For you | Following") that come first sometimes
    $w = $AE::FromHandle([IntPtr][long]$h)
    $s = $w.FindFirst($Desc, (New-Object System.Windows.Automation.AndCondition($isStrip, $isChromeStrip)))
    if (-not $s) { $s = $w.FindFirst($Desc, $isStrip) }
    $strips["$h"] = $s
  }
  if (-not $s) { return @() }
  return @($s.FindAll($Desc, $isTab))
}
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $q = ConvertFrom-Json $line
    if ($q.op -eq 'tabs') {
      $wins = @(foreach ($h in $q.hwnds) {
        $tabs = @(foreach ($t in (Get-Tabs $h)) {
          $o = $null; $on = $false
          if ($t.TryGetCurrentPattern($SIP, [ref]$o)) { $on = $o.Current.IsSelected }
          @{ t = $t.Current.Name; on = $on }
        })
        @{ id = $h; tabs = $tabs }
      })
      $r = @{ wins = $wins }
    } elseif ($q.op -eq 'select') {
      $tabs = Get-Tabs $q.hwnd
      if ($q.i -ge $tabs.Count) { throw 'That tab was closed.' }
      $tabs[$q.i].GetCurrentPattern($SIP).Select()
      $r = @{ ok = $true }
    } elseif ($q.op -eq 'url') {
      # The address bar is the window's first text box; app windows (no address bar) give ''.
      $isEdit = New-Object System.Windows.Automation.PropertyCondition($CTP, [System.Windows.Automation.ControlType]::Edit)
      $e = $AE::FromHandle([IntPtr][long]$q.hwnd).FindFirst($Desc, $isEdit)
      $v = ''; $o = $null
      if ($e -and $e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$o)) { $v = $o.Current.Value }
      $r = @{ url = "$v"; n = @(Get-Tabs $q.hwnd).Count }
    } elseif ($q.op -eq 'compose') {
      # A page's message box, by the start of its name (e.g. "Message", "Write your prompt"); it gets the keyboard.
      $isEdit = New-Object System.Windows.Automation.PropertyCondition($CTP, [System.Windows.Automation.ControlType]::Edit)
      $found = $null
      foreach ($e in $AE::FromHandle([IntPtr][long]$q.hwnd).FindAll($Desc, $isEdit)) {
        $n = "$($e.Current.Name)"
        foreach ($p in $q.names) { if ($n.StartsWith([string]$p, [StringComparison]::OrdinalIgnoreCase)) { $found = $e; break } }
        if ($found) { break }
      }
      if ($found) { $found.SetFocus(); $r = @{ ok = $true; name = $found.Current.Name } } else { $r = @{ ok = $false } }
    } elseif ($q.op -eq 'openchat') {
      # Opens one person's chat from a chat list: the row whose "More options for <name>" button names them exactly.
      $w = $AE::FromHandle([IntPtr][long]$q.hwnd); $walk = [System.Windows.Automation.TreeWalker]::ControlViewWalker
      $b = $null
      foreach ($pre in $q.pre) { $b = $w.FindFirst($Desc, (New-Object System.Windows.Automation.PropertyCondition($AE::NameProperty, ([string]$pre + [string]$q.who)))); if ($b) { break } }
      $link = $null
      if ($b) {
        $row = $walk.GetParent($b); $up = 0
        while ($row -and $up -lt 8 -and -not $row.FindFirst($Desc, (New-Object System.Windows.Automation.PropertyCondition($CTP, [System.Windows.Automation.ControlType]::Hyperlink)))) { $row = $walk.GetParent($row); $up++ }
        if ($row) { $link = $row.FindFirst($Desc, (New-Object System.Windows.Automation.PropertyCondition($CTP, [System.Windows.Automation.ControlType]::Hyperlink))) }
      }
      if ($link) { $link.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $r = @{ ok = $true } } else { $r = @{ ok = $false } }
    } elseif ($q.op -eq 'header') {
      # Is the open chat this person's? Their exact name shows outside the chat list (the chat's header).
      $w = $AE::FromHandle([IntPtr][long]$q.hwnd); $walk = [System.Windows.Automation.TreeWalker]::ControlViewWalker
      $ok = $false
      foreach ($e in $w.FindAll($Desc, (New-Object System.Windows.Automation.PropertyCondition($AE::NameProperty, [string]$q.who)))) {
        $x = $walk.GetParent($e); $inList = $false; $up = 0
        while ($x -and $up -lt 25) { $t = $x.Current.ControlType; if ($t -eq [System.Windows.Automation.ControlType]::DataItem -or $t -eq [System.Windows.Automation.ControlType]::ListItem -or $t -eq [System.Windows.Automation.ControlType]::List -or $t -eq [System.Windows.Automation.ControlType]::Tree) { $inList = $true; break }; $x = $walk.GetParent($x); $up++ }
        if (-not $inList) { $ok = $true; break }
      }
      $r = @{ ok = $ok }
    } else { throw 'Unknown request' }
  } catch { $strips = @{}; $r = @{ error = "$($_.Exception.Message)" } }
  [Console]::Out.WriteLine((ConvertTo-Json -InputObject $r -Compress -Depth 6))
  [Console]::Out.Flush()
}
"""

if WIN:
    _Iconic = _fn(user32.IsIconic, W.BOOL, W.HWND)
    _Show = _fn(user32.ShowWindow, W.BOOL, W.HWND, ctypes.c_int)
    _ToTop = _fn(user32.BringWindowToTop, W.BOOL, W.HWND)
    _Attach = _fn(user32.AttachThreadInput, W.BOOL, W.DWORD, W.DWORD, W.BOOL)
    _ThisThread = _fn(ctypes.windll.kernel32.GetCurrentThreadId, W.DWORD)

    def bring_front(h):
        """Windows only lets the program in front pass the focus on, so borrow its input queue."""
        if _Iconic(h):
            _Show(h, 9)  # SW_RESTORE
        if foreground() == h:
            return
        fg = _Foreground()
        other = _WindowPid(fg, None) if fg else 0  # returns the window's thread id
        me = _ThisThread()
        joined = bool(other and other != me and _Attach(me, other, True))
        try:
            _SetForeground(h)
            _ToTop(h)
        finally:
            if joined:
                _Attach(me, other, False)
else:
    def bring_front(h):
        pass


class PsHelper:
    """One hidden PowerShell that stays open and answers one JSON line per question.
    Starting PowerShell takes a second, so it is kept until five quiet minutes have passed."""
    IDLE = 300

    def __init__(self, script, what):
        self.script, self.what = script, what
        self.lock = threading.Lock()
        self.proc = self.lines = None
        self.used = 0
        threading.Thread(target=self._reaper, daemon=True).start()

    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        code = base64.b64encode(self.script.encode("utf-16-le")).decode()
        self.proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, encoding="utf-8", bufsize=1)
        q, p = __import__("queue").Queue(), self.proc

        def read():
            for line in p.stdout:
                q.put(line)
            q.put(None)
        threading.Thread(target=read, daemon=True).start()
        self.lines = q

    def _stop(self):
        if self.proc:
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None

    def _reaper(self):
        while True:
            time.sleep(60)
            with self.lock:
                if self.proc and time.time() - self.used > self.IDLE:
                    self._stop()

    def ask(self, req, timeout=10):
        if not WIN:
            raise ValueError("This works on Windows only.")
        with self.lock:
            self.used = time.time()
            self._start()
            line, end = "", time.time() + timeout  # the first question also waits for PowerShell
            try:
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
                while not line.startswith("{"):
                    line = self.lines.get(timeout=max(0.1, end - time.time()))
                    if line is None:
                        break
                    line = line.strip()
            except Exception:
                line = None
            if not line:
                self._stop()
                raise OSError("Could not read %s. Try again." % self.what)
        r = json.loads(line)
        if "error" in r:
            raise ValueError(r["error"])
        return r


class Remote:
    """Lists and switches the browser's tabs, and works the mouse, for the phone's remote screen."""

    def __init__(self):
        self.ps = PsHelper(TABS_PS, "the browser's tabs")
        self.last = {}  # browser -> the window the remote last worked with

    def _ask(self, req):
        return self.ps.ask(req)

    # -- tabs
    def windows(self, browser):
        exe = "\\" + BROWSERS.get(browser, BROWSERS["chrome"])[0]
        return [h for h, pids, _ in app_windows()
                if any((process_path(p) or "").lower().endswith(exe) for p in pids)]

    def tabs(self, browser):
        wins = self.windows(browser)
        if not wins:
            return {"wins": []}
        fg = foreground()
        r = self._ask({"op": "tabs", "hwnds": wins})
        out = [{"id": w["id"], "front": w["id"] == fg,
                "tabs": [{"t": t.get("t") or "", "on": bool(t.get("on"))} for t in w["tabs"] or []]}
               for w in r["wins"]]
        return {"wins": [w for w in out if w["tabs"]]}

    def select(self, browser, hwnd, i):
        if hwnd not in self.windows(browser):
            raise ValueError("That window was closed.")
        self._ask({"op": "select", "hwnd": hwnd, "i": int(i)})
        bring_front(hwnd)
        self.last[browser] = hwnd

    def open(self, browser):
        exe, name = BROWSERS.get(browser, BROWSERS["chrome"])
        try:
            os.startfile(exe)  # Windows finds the browser through its App Paths entry
        except OSError:
            raise ValueError("Could not find %s on this PC." % name)

    def key(self, browser, name, hwnd=None):
        combo = REMOTE_KEYS.get(name)
        if not combo:
            raise ValueError("Unknown key")
        wins = self.windows(browser)
        if not wins:
            raise ValueError("%s is not open." % BROWSERS.get(browser, BROWSERS["chrome"])[1])
        if foreground() not in wins:  # the keys only ever go to the browser
            h = next((w for w in (hwnd, self.last.get(browser)) if w in wins), wins[0])
            bring_front(h)
            time.sleep(0.15)
            if foreground() not in wins:
                raise ValueError("Could not bring the browser to the front. Tap a tab first.")
        press_codes(parse_combo(combo))

    # -- mouse
    @staticmethod
    def mouse(op, dx=0, dy=0):
        dx, dy = max(-3000, min(3000, int(dx))), max(-3000, min(3000, int(dy)))
        if op == "move":
            send_mouse(1, dx, dy)
        elif op in ("click", "double"):
            for _ in range(2 if op == "double" else 1):
                send_mouse(2)
                send_mouse(4)
        elif op == "right":
            send_mouse(8)
            send_mouse(16)
        elif op == "down":
            send_mouse(2)
        elif op == "up":
            send_mouse(4)
        elif op == "wheel":  # dy > 0 scrolls up, like the wheel turning away from you
            if dy:
                send_mouse(0x800, data=dy)
            if dx:
                send_mouse(0x1000, data=dx)
        else:
            raise ValueError("Unknown mouse action")


# ---------------------------------------- open on phone (a PC message, read on the phone)

# Which phone app shows a page from these sites. The phone falls back to its browser.
PHONE_APPS = [("instagram.com", "com.instagram.android", "Instagram"),
              ("messenger.com", "com.facebook.orca", "Messenger"),
              ("facebook.com", "com.facebook.katana", "Facebook"), ("whatsapp.com", "com.whatsapp", "WhatsApp"),
              ("discord.com", "com.discord", "Discord"), ("viber.com", "com.viber.voip", "Viber")]
# Desktop apps (no address bar), by words in their window title or program name.
TITLE_APPS = [("instagram", "Instagram", "https://www.instagram.com/direct/inbox/", "com.instagram.android"),
              ("messenger", "Messenger", "https://www.messenger.com/", "com.facebook.orca"),
              ("facebook", "Facebook", "https://www.facebook.com/", "com.facebook.katana"),
              ("whatsapp", "WhatsApp", "", "com.whatsapp"), ("discord", "Discord", "", "com.discord"),
              ("viber", "Viber", "", "com.viber.voip")]


def phone_target(url, title, exe):
    """What the phone should open for a page or app that a click opened on the PC."""
    if url:
        if not re.match(r"^[a-z][a-z0-9+.\-]*://", url, re.I):
            url = "https://" + url  # the address bar hides https://
        nxt = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("next")
        if "login" in url.lower() and nxt and nxt[0].startswith("http"):
            url = nxt[0]  # the PC sent it to a login page first: the phone wants the message itself
        m = re.match(r"https?://(?:www\.)?facebook\.com/messages/t/([^/?#]+)", url, re.I)
        if m:  # the Messenger app opens chats by their messenger.com address
            url = "https://www.messenger.com/t/" + m[1]
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        site = next((a for a in PHONE_APPS if host == a[0] or host.endswith("." + a[0])), None)
        if site:
            return {"url": url, "app": site[1], "deep": True, "name": site[2]}
        name = re.sub(r" [-\u2013\u2014] (Google Chrome|Microsoft\u200b? Edge|Brave)$", "", title or "")
        return {"url": url, "app": "", "deep": False, "name": name or host}
    words = (title + " " + os.path.basename(exe or "")).lower()
    for word, name, link, pkg in TITLE_APPS:
        if word in words:
            return {"url": link, "app": pkg, "deep": False, "name": name}
    return None


def to_phone(app, mon, fx, fy):
    """Click a message notification on the PC, see what it opened, put the PC back the way it was
    (the game in front) and tell the phone what to open instead. A new tab it opened is closed."""
    before = foreground()
    browsers = {b: app.remote.windows(b) for b in BROWSERS}
    counts = {}
    hw = [h for ws in browsers.values() for h in ws]
    if hw:
        try:
            counts = {w["id"]: len(w["tabs"] or []) for w in app.remote._ask({"op": "tabs", "hwnds": hw})["wins"]}
        except (OSError, ValueError) as e:
            log("Could not count the tabs:", e)
    click_screen(mon, fx, fy, "left")
    h, end = None, time.time() + 5
    while time.time() < end and not h:
        time.sleep(0.25)
        f = foreground()
        if f and f != before and window_pid(f) != os.getpid() and window_class(f) not in \
                ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd") and \
                os.path.basename((process_path(window_pid(f)) or "").lower()) not in PROTECTED:
            h = f
    if not h:
        raise ValueError("Nothing opened on the PC. Tap the message itself while it shows.")
    exe = process_path(window_pid(h)) or ""
    is_browser = any(exe.lower().endswith("\\" + e) for e, _ in BROWSERS.values())
    url, n, seen, end = "", 0, None, time.time() + 4
    while is_browser and time.time() < end:  # wait for the page's address to settle
        time.sleep(0.4)
        try:
            r = app.remote._ask({"op": "url", "hwnd": h})
        except (OSError, ValueError):
            continue
        u, n = r.get("url") or "", int(r.get("n") or 0)
        if u and u == seen:
            url = u
            break
        seen = u
    url = url or seen or ""
    got = phone_target(url, window_title(h), exe)
    closed = False
    if url and n and n > counts.get(h, 0) and foreground() == h:
        press_codes(parse_combo("Ctrl + W"))  # only a tab the click itself opened
        closed = True
    if before and before != h and ctypes.windll.user32.IsWindow(before):
        time.sleep(0.1)
        bring_front(before)
    if not got:
        raise ValueError("It opened %s on the PC, which the phone can't open." % (window_title(h) or "a window"))
    got["closed"] = closed
    return got


def open_on_phone(app, url, pkg):
    """Open a message in its app on the phone, through the USB cable. Only the known chat apps,
    and only https addresses, so nothing else can be started on the phone this way."""
    if pkg not in {a[1] for a in PHONE_APPS} | {a[3] for a in TITLE_APPS}:
        raise ValueError("PhoneDeck only opens chat apps this way.")
    if url and not re.fullmatch(r"https://[^\s'\"\\]+", url):  # it goes inside '...' on the phone
        raise ValueError("That address can't be opened on the phone.")
    usb = app.usb
    if not usb.adb or not usb.ready:
        raise ValueError("The phone isn't connected by USB right now.")
    s = sorted(usb.ready)[0]
    if url:  # one string, quoted, because the phone's shell reads it again
        _, out = usb.run("-s", s, "shell", "am start -a android.intent.action.VIEW -d '%s' -p %s 2>&1" % (url, pkg))
        if "Error" not in out:
            return
    _, comp = usb.run("-s", s, "shell", "cmd package resolve-activity --brief -c android.intent.category.LAUNCHER " + pkg)
    comp = comp.strip().splitlines()[-1] if comp.strip() else ""
    if "/" not in comp:
        raise ValueError("That app isn't on the phone.")
    _, out = usb.run("-s", s, "shell", "am start -n %s 2>&1" % comp)
    if "Error" in out:
        raise ValueError("The phone did not open the app.")


# ------------------------------------------- the phone as the PC's microphone
# The phone sends its microphone as sound over the cable. PhoneDeck plays it into VB-CABLE's
# "CABLE Input", and Windows apps hear it from "CABLE Output", a microphone. The speakers are
# not touched, so the PC's sound keeps playing from them.

MIC_PS = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::InputEncoding = $utf8; [Console]::OutputEncoding = $utf8
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator { int EnumAudioEndpoints(int flow, int state, out IMMDeviceCollection c); int GetDefaultAudioEndpoint(int flow, int role, out IMMDevice d); }
[ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceCollection { int GetCount(out int n); int Item(int i, out IMMDevice d); }
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice { int Activate(ref Guid i, int c, IntPtr p, out IntPtr o); int OpenPropertyStore(int a, out IPropertyStore s); int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id); }
[ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IPropertyStore { int GetCount(out int c); int GetAt(int i, out PKey k); int GetValue(ref PKey k, out PVar v); }
[StructLayout(LayoutKind.Sequential)] public struct PKey { public Guid fmtid; public int pid; }
[StructLayout(LayoutKind.Sequential)] public struct PVar { public short vt; short a, b, c; public IntPtr p; IntPtr q; }
[ComImport, Guid("f8679f50-850a-41cf-9c72-430f290290c8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IPolicyConfig { int a(); int b(); int c(); int d(); int e(); int f(); int g(); int h(); int i(); int j();
  int SetDefaultEndpoint([MarshalAs(UnmanagedType.LPWStr)] string id, int role); }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDE {}
[ComImport, Guid("870af99c-171d-4f9e-af0d-e63df40c2bc9")] class PolicyClient {}
public static class Mics {
  static string Name(IMMDevice d) { IPropertyStore s; d.OpenPropertyStore(0, out s); var k = new PKey { fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 14 }; PVar v; s.GetValue(ref k, out v); return v.p == IntPtr.Zero ? "" : Marshal.PtrToStringUni(v.p); }
  public static string Default(int role) { var e = (IMMDeviceEnumerator)new MMDE(); IMMDevice d; if (e.GetDefaultAudioEndpoint(1, role, out d) != 0) return ""; string id; d.GetId(out id); return id; }
  public static string Find(string start) { var e = (IMMDeviceEnumerator)new MMDE(); IMMDeviceCollection c; e.EnumAudioEndpoints(1, 1, out c); int n; c.GetCount(out n);
    for (int i = 0; i < n; i++) { IMMDevice d; c.Item(i, out d); if (Name(d).StartsWith(start)) { string id; d.GetId(out id); return id; } } return ""; }
  public static void Set(string id, int role) { int hr = ((IPolicyConfig)new PolicyClient()).SetDefaultEndpoint(id, role); if (hr != 0) throw new Exception("Windows did not change the microphone (" + hr + ")"); }
}
'@
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $q = ConvertFrom-Json $line
    $r = @{ ok = $true }
    if ($q.op -eq 'get') { $r = @{ cable = [Mics]::Find('CABLE Output'); main = [Mics]::Default(0); calls = [Mics]::Default(2) } }
    elseif ($q.op -eq 'set') { foreach ($role in $q.roles) { [Mics]::Set([string]$q.id, [int]$role) } }
  } catch { $r = @{ error = "$($_.Exception.Message)" } }
  [Console]::Out.WriteLine((ConvertTo-Json -InputObject $r -Compress))
}
"""


class _WaveFmt(ctypes.Structure):
    _fields_ = [("tag", ctypes.c_ushort), ("ch", ctypes.c_ushort), ("rate", ctypes.c_uint32), ("bps", ctypes.c_uint32),
                ("align", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("extra", ctypes.c_ushort)]


class _WaveHdr(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("size", ctypes.c_uint32), ("rec", ctypes.c_uint32), ("user", ctypes.c_size_t),
                ("flags", ctypes.c_uint32), ("loops", ctypes.c_uint32), ("next", ctypes.c_void_p), ("res", ctypes.c_size_t)]


class _WaveCaps(ctypes.Structure):
    _fields_ = [("mid", ctypes.c_ushort), ("pid", ctypes.c_ushort), ("ver", ctypes.c_uint), ("name", ctypes.c_wchar * 32),
                ("formats", ctypes.c_uint32), ("ch", ctypes.c_ushort), ("res", ctypes.c_ushort), ("support", ctypes.c_uint32)]


class PhoneMic:
    """Plays the phone's microphone into VB-CABLE, and while it is on makes CABLE Output the
    PC's default microphone (put back as it was afterwards, also after a crash)."""
    RESTORE = DATA / "phonemic-restore.json"

    def __init__(self):
        self.lock = threading.RLock()
        self.wave = None
        self.bufs, self.pending, self.rate = [], b"", 48000
        self.owner = None
        self.prev = None
        self.ps = PsHelper(MIC_PS, "the microphones")
        if WIN:
            self.mm = ctypes.WinDLL("winmm")
            h, hp = ctypes.c_void_p, ctypes.POINTER(_WaveHdr)
            self.mm.waveOutOpen.argtypes = [ctypes.POINTER(h), ctypes.c_uint, ctypes.POINTER(_WaveFmt), ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint32]
            for f in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
                getattr(self.mm, f).argtypes = [h, hp, ctypes.c_uint]
            self.mm.waveOutReset.argtypes = self.mm.waveOutClose.argtypes = [h]
            self.mm.waveOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(_WaveCaps), ctypes.c_uint]
            threading.Thread(target=self._left_over, daemon=True).start()

    def _left_over(self):  # PhoneDeck stopped while the phone was the microphone: put it back
        try:
            prev = json.loads(self.RESTORE.read_text("utf-8"))
        except (OSError, ValueError):
            return
        try:
            self._put_back(prev)
            log("Put the PC's microphone back as it was before the phone mic.")
        except (OSError, ValueError) as e:
            log("Phone mic:", e)

    def cable(self):
        for i in range(self.mm.waveOutGetNumDevs()):
            c = _WaveCaps()
            if self.mm.waveOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)) == 0 and c.name.startswith("CABLE Input"):
                return i
        return None

    def start(self, owner, rate, switch):
        if not WIN:
            raise ValueError("This works on Windows only.")
        with self.lock:
            dev = self.cable()
            if dev is None:
                raise ValueError("VB-CABLE is not installed on the PC. It is free from vb-audio.com/Cable.")
            self._close()
            self.rate = rate if rate in (16000, 22050, 24000, 32000, 44100, 48000) else 48000
            f = _WaveFmt(1, 1, self.rate, self.rate * 2, 2, 16, 0)
            h = ctypes.c_void_p()
            if self.mm.waveOutOpen(ctypes.byref(h), dev, ctypes.byref(f), 0, 0, 0) != 0:
                raise ValueError("Could not open CABLE Input on the PC.")
            self.wave, self.owner = h, owner
        if switch and self.prev is None:
            r = self.ps.ask({"op": "get"})
            if not r.get("cable"):
                raise ValueError("CABLE Output was not found among the PC's microphones.")
            self.prev = {"main": r.get("main") or "", "calls": r.get("calls") or ""}
            self.RESTORE.write_text(json.dumps(self.prev), "utf-8")
            self.ps.ask({"op": "set", "id": r["cable"], "roles": [0, 1, 2]})
            log("Phone mic on: CABLE Output is the PC's microphone.")

    def feed(self, owner, data):
        with self.lock:
            if owner != self.owner or not self.wave:
                return False
            self._reap()
            queued = sum(len(b) for _, b in self.bufs)
            if queued > self.rate * 2 * 0.3:  # more than 0.3 s behind: drop, so the delay stays short
                return True
            if not self.bufs:  # nothing playing: wait for 60 ms so small hiccups don't click
                self.pending += data
                if len(self.pending) < self.rate * 2 * 0.06:
                    return True
                data, self.pending = self.pending, b""
            b = ctypes.create_string_buffer(data, len(data))
            hd = _WaveHdr(ctypes.cast(b, ctypes.c_void_p), len(data))
            self.mm.waveOutPrepareHeader(self.wave, ctypes.byref(hd), ctypes.sizeof(hd))
            self.mm.waveOutWrite(self.wave, ctypes.byref(hd), ctypes.sizeof(hd))
            self.bufs.append((hd, b))
            return True

    def _reap(self):
        keep = []
        for hd, b in self.bufs:
            if hd.flags & 1:  # WHDR_DONE
                self.mm.waveOutUnprepareHeader(self.wave, ctypes.byref(hd), ctypes.sizeof(hd))
            else:
                keep.append((hd, b))
        self.bufs = keep

    def _close(self):
        if self.wave:
            self.mm.waveOutReset(self.wave)
            for hd, _ in self.bufs:
                self.mm.waveOutUnprepareHeader(self.wave, ctypes.byref(hd), ctypes.sizeof(hd))
            self.mm.waveOutClose(self.wave)
        self.wave, self.bufs, self.pending, self.owner = None, [], b"", None

    def stop(self, owner=None):
        with self.lock:
            if owner is not None and owner != self.owner:
                return
            self._close()
            prev, self.prev = self.prev, None
        if prev:
            try:
                self._put_back(prev)
                log("Phone mic off: the PC's microphone is back as it was.")
            except (OSError, ValueError) as e:
                log("Phone mic:", e)

    def _put_back(self, prev):
        if prev.get("main"):
            self.ps.ask({"op": "set", "id": prev["main"], "roles": [0, 1]})
        if prev.get("calls"):
            self.ps.ask({"op": "set", "id": prev["calls"], "roles": [2]})
        self.RESTORE.unlink(missing_ok=True)


def ws_frames(f):
    """Read WebSocket frames from the phone: yields (opcode, payload)."""
    while True:
        h = f.read(2)
        if len(h) < 2:
            return
        op, n = h[0] & 15, h[1] & 127
        if n == 126:
            n = struct.unpack(">H", f.read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", f.read(8))[0]
        if n > 1_000_000:
            return
        mask = f.read(4) if h[1] & 128 else b""
        data = f.read(n)
        if len(data) < n:
            return
        if mask and n:
            m = (mask * (n // 4 + 1))[:n]
            data = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")
        yield op, data


def ws_send(sock, op, data=b""):
    sock.sendall(bytes([0x80 | op, len(data)]) + data if len(data) < 126 else
                 bytes([0x80 | op, 126]) + struct.pack(">H", len(data)) + data)


# ------------------------------------------- touchpad for what a button opened

def touch_window(app, a):
    """The window a button opened: its program's window (one in front if any), or for a website
    the browser's. None when PhoneDeck can't tell (a folder, a file): then the keys go to the
    window in front, like an ordinary keyboard."""
    fg = foreground()
    if a["type"] == "url":
        wins = [w for b in BROWSERS for w in app.remote.windows(b)]
    else:
        spec = app.programs.spec(a.get("target") or "")
        wins = [h for h, _, _ in app.programs.windows_of(spec)] if spec else []
    if not wins:
        return None, False
    return (fg if fg in wins else wins[0]), True


def touch(app, k, op, req):
    a = k["action"]
    if op in ("move", "click", "double", "right", "down", "up", "wheel"):
        app.remote.mouse(op, req.get("dx") or 0, req.get("dy") or 0)
        return {"ok": True}
    h, known = touch_window(app, a)
    if op == "info":
        title = re.sub(r" [-\u2013\u2014] (Google Chrome|Microsoft\u200b? Edge|Brave)$", "", window_title(h) if h else "")
        return {"title": title[:80], "found": known, "front": bool(h) and foreground() == h}
    if op not in ("key", "type", "front"):
        raise ValueError("Unknown request")
    if h and foreground() != h:  # keys and typing only go to what the button opened
        bring_front(h)
        time.sleep(0.15)
        if foreground() != h:
            raise ValueError("Could not bring %s to the front. Click it with the touchpad first." % (k["label"] or "it"))
    if op == "front":
        if not h:
            raise ValueError("%s has no window open right now." % (k["label"] or "It"))
        return {"ok": True}
    if op == "type":
        text = str(req.get("text") or "")[:1000]
        if text:
            type_text(text, newline=(0x10, 0x0D))
        return {"ok": True}
    combo = TOUCH_KEYS.get(str(req.get("key"))) or REMOTE_KEYS.get(str(req.get("key")))
    if not combo:
        raise ValueError("Unknown key")
    press_codes(parse_combo(combo))
    return {"ok": True}


# ------------------------------------------- "Say it": what was said goes where the phone picks

SAY_SEARCH = {"google": "https://www.google.com/search?q=%s", "youtube": "https://www.youtube.com/results?search_query=%s",
              "spotify": "https://open.spotify.com/search/%s", "images": "https://www.google.com/search?tbm=isch&q=%s",
              "wikipedia": "https://en.wikipedia.org/w/index.php?search=%s"}
# Chat programs already open on the PC (website or desktop app), by a word in their window title,
# and the start of the name of their message box.
SAY_CHATS = {"discord": ("Discord", "discord"), "messenger": ("Messenger", "messenger"),
             "instagram": ("Instagram", "instagram")}
MESSAGE_BOX = ["Message", "\u039c\u03ae\u03bd\u03c5\u03bc\u03b1", "Aa", "Type a message", "Write a message", "Send a message"]
CLAUDE_BOX = ["Write your prompt", "Reply to Claude", "How can I help", "\u0393\u03c1\u03ac\u03c8\u03c4\u03b5"]
SAY_TO = set(SAY_SEARCH) | set(SAY_CHATS) | {"type", "send", "claude", "note"}


def _browser_exe(h):
    exe = (process_path(window_pid(h)) or "").lower()
    return any(exe.endswith("\\" + e) for e, _ in BROWSERS.values())


def _wait_front(test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        h = foreground()
        if h and test(h):
            return h
        time.sleep(0.2)
    return None


def _compose(app, h, names, seconds):
    """Put the keyboard in a page's message box; True only if it is there and its window is in front."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            if app.remote._ask({"op": "compose", "hwnd": h, "names": names}).get("ok"):
                time.sleep(0.25)
                return foreground() == h
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    return False


def _type_send(text, enter=True):
    type_text(text, newline=(0x10, 0x0D))  # Shift+Enter: a new line, not "send", in chat boxes
    if enter:
        time.sleep(0.25)
        press_codes([0x0D])


def say_to(app, to, text):
    """Sends what was said where the phone picked. Returns the message the phone shows."""
    text = " ".join(str(text).replace("\r", "").split(" ")).strip()[:4000]
    if not text:
        raise ValueError("Nothing was said.")
    if to not in SAY_TO:
        raise ValueError("PhoneDeck can't send it there.")
    short = text if len(text) <= 60 else text[:57] + "..."
    if to in SAY_SEARCH:
        open_target(SAY_SEARCH[to].replace("%s", urllib.parse.quote_plus(" ".join(text.split()))))
        return "Searching %s for \u201c%s\u201d" % ({"youtube": "YouTube", "images": "Google Images"}.get(to, to.capitalize()), short)
    if to == "note":
        folder = documents_dir() / "PhoneDeck notes"
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / time.strftime("Note %Y-%m-%d %H.%M.%S.txt")
        f.write_text(text + "\n", encoding="utf-8")
        return "Saved as %s in %s" % (f.name, folder.name)
    if to in ("type", "send"):
        h = foreground()
        if not h or window_pid(h) == os.getpid() or \
                os.path.basename((process_path(window_pid(h)) or "").lower()) in PROTECTED:
            raise ValueError("Click into the window you want on the PC first.")
        _type_send(text, enter=to == "send")
        return ("Sent in " if to == "send" else "Typed in ") + (window_title(h)[:50] or "the window in front")
    if to == "claude":
        open_target("https://claude.ai/new")
        h = _wait_front(lambda h: _browser_exe(h) and "claude" in window_title(h).lower(), 12)
        if not h or not _compose(app, h, CLAUDE_BOX, 10):
            raise ValueError("Claude did not open in the browser. Is claude.ai signed in?")
        _type_send(text)
        return "Asked Claude: \u201c%s\u201d" % short
    name, word = SAY_CHATS[to]
    before = foreground()
    h = next((w for w, _, t in app_windows() if word in t.lower()), None)
    if not h:
        raise ValueError("Open %s on the PC first, in the chat you want." % name)
    bring_front(h)
    time.sleep(0.4)
    if foreground() != h or not _compose(app, h, MESSAGE_BOX, 4):
        if before and before != h:
            bring_front(before)
        raise ValueError("Couldn't find %s's message box. Open the chat you want in %s on the PC "
                         "(as the tab in front)." % (name, name))
    _type_send(text)
    time.sleep(0.3)
    if before and before != h and _IsWindow(before):
        bring_front(before)
    return "Sent in %s: \u201c%s\u201d" % (name, short)


def reply_on_pc(app, m, text):
    """Answers a Messenger/Facebook or Instagram message through the website on the PC: opens the
    chat list in a new tab, opens the chat of the person who wrote (found by their exact name), and
    types the answer only if that chat's header shows their name and its message box is there.
    Then the tab closes and the window that was in front (a game) comes back."""
    text = str(text).strip()[:4000]
    who = (m.get("from") or "").strip()
    if not text:
        raise ValueError("Nothing was said.")
    if not who or len(who) > 80:
        raise ValueError("PhoneDeck doesn't know who wrote this, so it won't guess.")
    insta = m["app"] == "Instagram"
    url = "https://www.instagram.com/direct/inbox/" if insta else "https://www.messenger.com/"
    site = "instagram.com" if insta else "messenger.com"
    before = foreground()
    counts = {}
    try:
        hw = [w for b in BROWSERS for w in app.remote.windows(b)]
        if hw:
            counts = {w["id"]: len(w["tabs"] or []) for w in app.remote._ask({"op": "tabs", "hwnds": hw})["wins"]}
    except (OSError, ValueError) as e:
        log("Could not count the tabs:", e)
    open_target(url)
    h = _wait_front(lambda h: _browser_exe(h), 10)
    sent, why = False, "the chat list did not open"
    try:
        if h:
            end = time.time() + 12
            opened = False
            while time.time() < end and not opened:  # the list fills in as the page loads
                time.sleep(0.6)
                try:
                    opened = app.remote._ask({"op": "openchat", "hwnd": h, "who": who,
                                              "pre": ["More options for ", "Conversation with ", ""]}).get("ok")
                except (OSError, ValueError):
                    pass
            why = "no chat with %s was found" % who
            if opened:
                ok, end = False, time.time() + 8
                while time.time() < end and not ok:
                    time.sleep(0.6)
                    try:
                        ok = app.remote._ask({"op": "header", "hwnd": h, "who": who}).get("ok")
                    except (OSError, ValueError):
                        pass
                why = "the chat that opened isn't %s's" % who
                if ok and _compose(app, h, MESSAGE_BOX, 6):
                    u = ""
                    try:
                        u = app.remote._ask({"op": "url", "hwnd": h}).get("url") or ""
                    except (OSError, ValueError):
                        pass
                    if site in u.lower():
                        _type_send(text)
                        sent = True
                        time.sleep(1.2)  # let the website send it before the tab closes
                elif ok:
                    why = "the message box wasn't found"
    finally:
        if h and foreground() == h:
            n = 0
            try:
                n = len(app.remote._ask({"op": "tabs", "hwnds": [h]})["wins"][0]["tabs"] or [])
            except (OSError, ValueError, IndexError, KeyError):
                pass
            if n and n > counts.get(h, 0):
                press_codes(parse_combo("Ctrl + W"))  # only the tab PhoneDeck opened
        if before and before != h and _IsWindow(before):
            time.sleep(0.15)
            bring_front(before)
    if not sent:
        raise ValueError("Not sent: %s on the PC (%s). Open it on the phone instead." % (why, site))
    return "Sent to %s" % who


# ------------------------------------------- message bubbles (Facebook and Instagram only)

WPN_DB = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Notifications/wpndatabase.db"


class Messages:
    """Reads Facebook, Messenger and Instagram notifications from Windows' own notification list,
    so the phone can show them as chat bubbles. Nothing is changed on the PC, and only these three
    are read. Windows keeps notifications there even when it hides them during a game."""
    KEEP = 6 * 3600

    def __init__(self):
        self.items = []         # newest last
        self.dismissed = set()
        self.last = None        # highest notification id seen
        self.rev = 0
        self.lock = threading.Lock()
        if WIN and WPN_DB.is_file():
            threading.Thread(target=self._run, daemon=True).start()

    @staticmethod
    def kind(handler, launch, attribution):
        """Which of the three a notification is from, by the app or the website that sent it."""
        where = (launch + " " + attribution).lower()
        h = handler.lower()
        for site, name in (("instagram", "Instagram"), ("messenger", "Messenger"), ("facebook", "Facebook")):
            if site + ".com" in where or site in h:
                return name
        return None

    def _read(self, first):
        import sqlite3
        import xml.etree.ElementTree as ET
        db = sqlite3.connect("file:%s?mode=ro" % WPN_DB.as_posix(), uri=True, timeout=2)
        try:
            if self.last is None:  # start with the last half hour, so a fresh start shows recent ones
                self.last = (db.execute("select max(Id) from Notification").fetchone()[0] or 0)
                since = (time.time() + 11644473600 - 1800) * 1e7
                rows = db.execute("select n.Id, h.PrimaryId, n.ArrivalTime, n.Payload from Notification n "
                                  "join NotificationHandler h on h.RecordId = n.HandlerId "
                                  "where n.Type = 'toast' and n.ArrivalTime > ?", (since,)).fetchall()
            else:
                rows = db.execute("select n.Id, h.PrimaryId, n.ArrivalTime, n.Payload from Notification n "
                                  "join NotificationHandler h on h.RecordId = n.HandlerId "
                                  "where n.Type = 'toast' and n.Id > ?", (self.last,)).fetchall()
        finally:
            db.close()
        new = []
        for nid, handler, when, payload in sorted(rows):
            self.last = max(self.last, nid)
            try:
                x = ET.fromstring(payload if isinstance(payload, (bytes, str)) else bytes(payload))
            except ET.ParseError:
                continue
            texts = [t for t in x.iter("text")]
            attribution = " ".join(t.text or "" for t in texts if t.get("placement") == "attribution")
            name = self.kind(handler or "", x.get("launch") or "", attribution)
            if not name:
                continue
            lines = [(t.text or "").strip() for t in texts if not t.get("placement")]
            lines = [l for l in lines if l]
            if not lines:
                continue
            img = next((i.get("src") or "" for i in x.iter("image")
                        if i.get("placement") == "appLogoOverride"), "")
            new.append({"id": nid, "app": name, "from": lines[0], "text": "\n".join(lines[1:]),
                        "at": int((when or 0) / 1e7 - 11644473600), "pic": self.picture(img)})
        return new

    @staticmethod
    def picture(src):
        """The sender's photo, which Chrome and Edge keep next to the notification."""
        if not src.lower().startswith("file:///"):
            return ""
        p = Path(urllib.parse.unquote(src[8:]))
        try:
            if p.parent.name != "Notification Resources" or not p.is_file() or p.stat().st_size > 1_500_000:
                return ""
            data = p.read_bytes()
        except OSError:
            return ""
        mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg" if data[:2] == b"\xff\xd8" else \
            "image/webp" if data[8:12] == b"WEBP" else ""
        return "data:%s;base64,%s" % (mime, base64.b64encode(data).decode()) if mime else ""

    def _run(self):
        first = True
        while True:
            try:
                new = self._read(first)
                first = False
                with self.lock:
                    cut = time.time() - self.KEEP
                    self.items = [i for i in self.items + new if i["at"] > cut][-30:]
                    if new:
                        self.rev += 1
            except Exception as e:  # the list is busy for a moment now and then
                log("Messages:", e)
            time.sleep(1.5)

    def list(self):
        with self.lock:
            return [dict(i, url=self.link(i)[0], pkg=self.link(i)[1]) for i in self.items
                    if i["id"] not in self.dismissed]

    @staticmethod
    def link(i):
        """Where it opens on the phone: chats in Messenger or Instagram's inbox, others in the app."""
        chat = re.search(r"messag|μήνυμ|sent you|σου έστειλε", i["from"] + " " + i["text"], re.I)
        if i["app"] == "Instagram":
            return ("https://www.instagram.com/direct/inbox/" if chat or not i["text"] else
                    "https://www.instagram.com/"), "com.instagram.android"
        if i["app"] == "Messenger" or chat:
            return "https://www.messenger.com/", "com.facebook.orca"
        return "https://www.facebook.com/notifications", "com.facebook.katana"

    def dismiss(self, mid):
        with self.lock:
            if mid == "all":
                self.dismissed |= {i["id"] for i in self.items}
            else:
                self.dismissed.add(int(mid))
            self.rev += 1

    def get(self, mid):
        with self.lock:
            return next((i for i in self.items if i["id"] == int(mid)), None)


# ------------------------------------------------- now playing (media card)

# Windows keeps a list of what is playing (Spotify, YouTube in Chrome...) with its title and
# picture: the same list as the media box beside the volume flyout. The master volume comes from
# Windows' audio service. Both are reached from a hidden PowerShell, like the tab list.
MEDIA_PS = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::InputEncoding = $utf8; [Console]::OutputEncoding = $utf8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); if (-not $task.Wait(3000)) { throw 'Windows did not answer in time.' }; $task.Result }
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IInputStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$Props = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$readAll = [System.IO.WindowsRuntimeStreamExtensions].GetMethod('AsStreamForRead', [type[]]@([Windows.Storage.Streams.IInputStream]))
try {
  Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface IAudioEndpointVolume { int f(); int g(); int h(); int i(); int SetMasterVolumeLevelScalar(float fLevel, Guid ctx); int j(); int GetMasterVolumeLevelScalar(out float pfLevel); int k(); int l(); int m(); int n(); int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, Guid ctx); int GetMute([MarshalAs(UnmanagedType.Bool)] out bool pbMute); }
[Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface IAudioSessionManager2 { int f(); int g(); int GetSessionEnumerator(out IAudioSessionEnumerator e); }
[Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface IAudioSessionEnumerator { int GetCount(out int n); int GetSession(int i, out IAudioSessionControl2 s); }
[Guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface IAudioSessionControl2 { int GetState(out int s); int GetDisplayName([MarshalAs(UnmanagedType.LPWStr)] out string n); int a(); int b(); int c(); int d(); int e(); int f(); int g();
  int GetSessionIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string s); int GetSessionInstanceIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string s); int GetProcessId(out uint pid); [PreserveSig] int IsSystemSoundsSession(); }
[Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface ISimpleAudioVolume { int SetMasterVolume(float l, ref Guid ctx); int GetMasterVolume(out float l); int SetMute([MarshalAs(UnmanagedType.Bool)] bool m, ref Guid ctx); int GetMute([MarshalAs(UnmanagedType.Bool)] out bool m); }
public class PdApp { public string Id; public string Name; public string Path; public int Vol; public bool Muted; }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface IMMDevice { int Activate(ref Guid id, int clsCtx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); }
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown), ComImport]
interface IMMDeviceEnumerator { int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorCom { }
public static class PdVolume {
  static object Act(Guid g) { var e = (IMMDeviceEnumerator)(new MMDeviceEnumeratorCom()); IMMDevice d; Marshal.ThrowExceptionForHR(e.GetDefaultAudioEndpoint(0, 1, out d)); object o; Marshal.ThrowExceptionForHR(d.Activate(ref g, 23, IntPtr.Zero, out o)); return o; }
  static IAudioEndpointVolume Ep() { return (IAudioEndpointVolume)Act(typeof(IAudioEndpointVolume).GUID); }
  // Each program that plays sound has one or more audio sessions; the mixer shows one row per program.
  static System.Collections.Generic.List<object[]> Sessions() {
    var list = new System.Collections.Generic.List<object[]>();
    IAudioSessionEnumerator en; Marshal.ThrowExceptionForHR(((IAudioSessionManager2)Act(typeof(IAudioSessionManager2).GUID)).GetSessionEnumerator(out en));
    int n; en.GetCount(out n);
    for (int i = 0; i < n; i++) {
      IAudioSessionControl2 s; en.GetSession(i, out s); int st; s.GetState(out st); if (st == 2) continue;
      string id, name = null, path = null; uint pid; s.GetProcessId(out pid);
      if (s.IsSystemSoundsSession() == 0) { id = "system"; name = "System sounds"; }
      else {
        try {
          var p = System.Diagnostics.Process.GetProcessById((int)pid); id = p.ProcessName.ToLowerInvariant();
          try { path = p.MainModule.FileName; name = p.MainModule.FileVersionInfo.FileDescription; } catch { }
          if (String.IsNullOrEmpty(name)) name = p.ProcessName;
        } catch { continue; }
      }
      list.Add(new object[] { id, name, path, (ISimpleAudioVolume)s });
    }
    return list;
  }
  public static PdApp[] Apps() {
    var seen = new System.Collections.Generic.Dictionary<string, PdApp>(); var order = new System.Collections.Generic.List<PdApp>();
    foreach (var x in Sessions()) {
      string id = (string)x[0]; if (seen.ContainsKey(id)) continue;
      float v; bool m; var vol = (ISimpleAudioVolume)x[3]; vol.GetMasterVolume(out v); vol.GetMute(out m);
      var a = new PdApp { Id = id, Name = (string)x[1], Path = (string)x[2], Vol = (int)Math.Round(v * 100), Muted = m }; seen[id] = a; order.Add(a);
    }
    return order.ToArray();
  }
  public static void SetApp(string id, int level, bool toggleMute) {
    Guid ctx = Guid.Empty; bool first = true, target = false;
    foreach (var x in Sessions()) {
      if ((string)x[0] != id) continue; var vol = (ISimpleAudioVolume)x[3];
      if (toggleMute) { if (first) { bool m; vol.GetMute(out m); target = !m; first = false; } vol.SetMute(target, ref ctx); }
      else { vol.SetMasterVolume(level / 100f, ref ctx); if (level > 0) vol.SetMute(false, ref ctx); }
    }
  }
  public static float Get() { float v; Marshal.ThrowExceptionForHR(Ep().GetMasterVolumeLevelScalar(out v)); return v; }
  public static void Set(float v) { Marshal.ThrowExceptionForHR(Ep().SetMasterVolumeLevelScalar(v, Guid.Empty)); }
  public static bool Muted() { bool m; Marshal.ThrowExceptionForHR(Ep().GetMute(out m)); return m; }
  public static void Mute(bool m) { Marshal.ThrowExceptionForHR(Ep().SetMute(m, Guid.Empty)); }
}
'@
} catch { }
Add-Type -AssemblyName System.Drawing
$icons = @{}
function Icon($path) {
  if (-not $path) { return $null }
  if (-not $icons.ContainsKey($path)) {
    $icons[$path] = $null
    try {
      $bmp = [System.Drawing.Icon]::ExtractAssociatedIcon($path).ToBitmap(); $ms = New-Object IO.MemoryStream
      $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png); $icons[$path] = 'data:image/png;base64,' + [Convert]::ToBase64String($ms.ToArray())
    } catch { }
  }
  return $icons[$path]
}
$last = $null
function Pick($prefer) {
  $all = @($mgr.GetSessions())
  if ($prefer) { $all = @($all | Where-Object { $_.SourceAppUserModelId -like "*$prefer*" }) }
  if (-not $all.Count) { return $null }
  $playing = @($all | Where-Object { [int]$_.GetPlaybackInfo().PlaybackStatus -eq 4 })
  $pool = if ($playing.Count) { $playing } else { $all }
  $same = @($pool | Where-Object { $_.SourceAppUserModelId -eq $script:last })
  if ($same.Count) { return $same[0] }
  if (-not $playing.Count) { $c = $mgr.GetCurrentSession(); if ($c -and ($pool | Where-Object { $_.SourceAppUserModelId -eq $c.SourceAppUserModelId })) { return $c } }
  return $pool[0]
}
function Art($p) {
  if (-not $p.Thumbnail) { return $null }
  $st = Await ($p.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
  $ms = New-Object IO.MemoryStream; $readAll.Invoke($null, @($st)).CopyTo($ms)
  if ($ms.Length -eq 0 -or $ms.Length -gt 3000000) { return $null }
  $type = if ($st.ContentType) { $st.ContentType } else { 'image/png' }
  return "data:$type;base64," + [Convert]::ToBase64String($ms.ToArray())
}
function Volume($r) {
  try { $r.vol = [math]::Round([PdVolume]::Get() * 100); $r.muted = [PdVolume]::Muted() } catch { $r.vol = $null }
}
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $q = ConvertFrom-Json $line
    $r = @{ ok = $true }
    if ($q.op -eq 'now') {
      $s = Pick $q.prefer
      if ($s) {
        $script:last = $s.SourceAppUserModelId
        $p = Await ($s.TryGetMediaPropertiesAsync()) $Props
        $info = $s.GetPlaybackInfo(); $tl = $s.GetTimelineProperties(); $c = $info.Controls
        $playing = [int]$info.PlaybackStatus -eq 4
        $dur = ($tl.EndTime - $tl.StartTime).TotalSeconds
        $pos = ($tl.Position - $tl.StartTime).TotalSeconds
        if ($playing -and $dur -gt 0) { $pos += ([DateTimeOffset]::Now - $tl.LastUpdatedTime).TotalSeconds }
        if ($pos -gt $dur) { $pos = $dur }; if ($pos -lt 0) { $pos = 0 }
        $key = "$($s.SourceAppUserModelId)|$($p.Title)|$($p.Artist)|$($p.AlbumTitle)"
        $r = @{ app = $s.SourceAppUserModelId; title = $p.Title; artist = $p.Artist; album = $p.AlbumTitle; playing = $playing
                pos = [math]::Round($pos, 1); dur = [math]::Round($dur, 1); next = $c.IsNextEnabled; prev = $c.IsPreviousEnabled
                seek = ($c.IsPlaybackPositionEnabled -and $dur -gt 0); key = $key }
        if ($key -ne $q.have) {
          $a = $null; try { $a = Art $p } catch { }
          if ($a) { $r.art = $a } else { $r.key = $key + '|no picture yet' }
        }
      } else { $r = @{ none = $true } }
      Volume $r
    } elseif ($q.op -in 'toggle', 'next', 'prev', 'seek') {
      $s = Pick $q.prefer
      if (-not $s) { throw 'NONE' }
      if ($q.op -eq 'toggle') { $null = Await ($s.TryTogglePlayPauseAsync()) ([bool]) }
      elseif ($q.op -eq 'next') { $null = Await ($s.TrySkipNextAsync()) ([bool]) }
      elseif ($q.op -eq 'prev') { $null = Await ($s.TrySkipPreviousAsync()) ([bool]) }
      else { $tl = $s.GetTimelineProperties(); $null = Await ($s.TryChangePlaybackPositionAsync([long](($tl.StartTime + [TimeSpan]::FromSeconds([double]$q.pos)).Ticks))) ([bool]) }
    } elseif ($q.op -eq 'mixer') {
      try {
        $have = @($q.have)
        $r.apps = @(foreach ($a in [PdVolume]::Apps()) {
          $o = @{ id = $a.Id; name = $a.Name; vol = $a.Vol; muted = $a.Muted }
          if ($have -notcontains $a.Id) { $o.icon = Icon $a.Path }
          $o
        })
      } catch { $r.apps = $null }
      Volume $r
    } elseif ($q.op -eq 'appvol') { [PdVolume]::SetApp([string]$q.id, [int]$q.v, $false) }
    elseif ($q.op -eq 'appmute') { [PdVolume]::SetApp([string]$q.id, 0, $true) }
    elseif ($q.op -eq 'vol') { [PdVolume]::Set([float]([double]$q.v / 100)); if ($q.v -gt 0) { [PdVolume]::Mute($false) } }
    elseif ($q.op -eq 'mute') { [PdVolume]::Mute(-not [PdVolume]::Muted()) }
    else { throw 'Unknown request' }
  } catch { $r = @{ error = "$($_.Exception.Message)" } }
  [Console]::Out.WriteLine((ConvertTo-Json -InputObject $r -Compress -Depth 4))
  [Console]::Out.Flush()
}
"""

PLAYER_NAMES = (("chrome", "Chrome"), ("msedge", "Edge"), ("spotify", "Spotify"),
                ("firefox", "Firefox"), ("308046b0af4a39cb", "Firefox"), ("brave", "Brave"),
                ("zunemusic", "Media Player"), ("vlc", "VLC"), ("discord", "Discord"),
                ("opera", "Opera"), ("foobar", "foobar2000"), ("itunes", "iTunes"))


def player_name(aumid):
    a = (aumid or "").lower()
    for part, name in PLAYER_NAMES:
        if part in a:
            return name
    return re.sub(r"\.exe$", "", (aumid or "").split("!")[-1].split("\\")[-1], flags=re.I) or "The PC"


class Media:
    """What is playing on the PC, its controls, and the volume, for the phone's media card."""
    KEYS = {"toggle": "playpause", "next": "next", "prev": "prev",
            "volup": "volup", "voldown": "voldown", "volmute": "mute"}

    def __init__(self, remote=None):
        self.ps = PsHelper(MEDIA_PS, "what is playing")
        self.remote = remote
        self.yt = {}  # "title|channel" -> (video id or "", when looked up)
        self.yt_lock = threading.Lock()

    def now(self, have="", prefer=""):
        r = self.ps.ask({"op": "now", "have": str(have or ""), "prefer": prefer}, timeout=15)
        if not r.get("none"):
            r["player"] = player_name(r.get("app"))
            if r["player"] in ("Chrome", "Edge", "Brave", "Opera"):
                yt = self.youtube(r.get("title") or "", r.get("artist") or "", r.get("dur") or 0)
                if yt:
                    r["yt"] = yt  # the phone plays the same video, silent, in step with the PC
        return r

    # -- YouTube: which video plays, so the phone can show it too
    YT_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})")

    def youtube(self, title, channel, dur=0):
        """The video id of a YouTube tab playing this title, or None. Looked up in the background
        once per video (the browser's tab names, then the address bar), so polling stays quick."""
        title = title.strip()
        if not title or not self.remote:
            return None
        k = title + "|" + channel
        with self.yt_lock:
            hit = self.yt.get(k)
            if hit and (hit[0] or time.time() - hit[1] < 20):
                return hit[0] or None
            self.yt[k] = ("", time.time())  # looking; ask again in a while if nothing is found
            if len(self.yt) > 200:
                self.yt.clear()
        threading.Thread(target=self._find, args=(k, title, channel, dur), daemon=True).start()
        return None

    def _find(self, k, title, channel, dur):
        vid = ""
        try:
            vid = self._from_tabs(title, channel, dur) or ""
        except (OSError, ValueError) as e:
            log("Could not look for the YouTube video:", e)
        with self.yt_lock:
            self.yt[k] = (vid, time.time())

    def _from_tabs(self, title, channel, dur):
        low = title.lower()
        for b in BROWSERS:
            wins = self.remote.windows(b)
            if not wins:
                continue
            for w in self.remote._ask({"op": "tabs", "hwnds": wins})["wins"]:
                for t in w["tabs"] or []:
                    name = (t.get("t") or "").lower()
                    if low not in name or "youtube" not in name:
                        continue
                    if t.get("on"):  # the tab in front: its address bar has the video's address
                        m = self.YT_ID.search(self.remote._ask({"op": "url", "hwnd": w["id"]}).get("url") or "")
                        if m:
                            return m[1]
                    return self._search(title, channel, dur)  # a tab behind others: find the video by its name
        return None  # no YouTube tab plays it (another site, or a music app)

    @staticmethod
    def _search(title, channel, dur=0):
        """YouTube's own search, for a video playing in a tab that is not in front. A result
        wins with exactly this title, or with this channel and this length (YouTube may show
        a translated title). Nothing is sent but the title and channel."""
        q = urllib.parse.urlencode({"search_query": (title + " " + channel).strip()})
        rq = urllib.request.Request("https://www.youtube.com/results?" + q, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/131.0 Safari/537.36"})
        try:
            with urllib.request.urlopen(rq, timeout=8) as f:
                html = f.read(3_000_000).decode("utf-8", "replace")
        except OSError as e:
            log("YouTube search failed:", e)
            return None
        same = lambda x, y: re.sub(r"\s+", " ", x).strip().lower() == re.sub(r"\s+", " ", y).strip().lower()
        text = lambda m: json.loads('"' + m[1] + '"') if m else ""
        for chunk in html.split('"videoRenderer":{"videoId":"')[1:30]:
            vid, chunk = chunk[:11], chunk[:6000]
            if not re.fullmatch(r"[\w-]{11}", vid):
                continue
            try:
                t = text(re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', chunk))
                by = text(re.search(r'"longBylineText":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', chunk))
                ln = re.search(r'"lengthText":\{.{0,200}?"simpleText":"([\d:]+)"', chunk)
            except ValueError:
                continue
            secs = 0
            for part in (ln[1].split(":") if ln else []):
                secs = secs * 60 + int(part)
            if same(t, title) or (channel and same(by, channel) and dur and ln and abs(secs - dur) <= 3):
                return vid
        return None  # better no video than the wrong one

    def mixer(self, have=()):
        return self.ps.ask({"op": "mixer", "have": [str(h) for h in have][:100]})

    def app(self, op, req):
        if op == "appvol":
            self.ps.ask({"op": "appvol", "id": str(req["id"]), "v": max(0, min(100, int(req["v"])))})
        else:
            self.ps.ask({"op": "appmute", "id": str(req["id"])})

    def do(self, op, req, prefer=""):
        if op in ("volup", "voldown", "volmute"):  # when the exact volume is out of reach
            return press_codes([MEDIA[self.KEYS[op]]])
        try:
            if op in ("toggle", "next", "prev"):
                self.ps.ask({"op": op, "prefer": prefer})
            elif op == "seek":
                self.ps.ask({"op": "seek", "pos": max(0.0, float(req["pos"])), "prefer": prefer})
            elif op == "vol":
                self.ps.ask({"op": "vol", "v": max(0, min(100, int(req["v"])))})
            elif op == "mute":
                self.ps.ask({"op": "mute"})
            else:
                raise ValueError("Unknown media action")
        except ValueError as e:
            if str(e) == "NONE" and op in self.KEYS:  # nothing open: the media key wakes the last player
                return press_codes([MEDIA[self.KEYS[op]]])
            if str(e) == "NONE":
                raise ValueError("Nothing is playing on the PC.")
            raise


# Windows' own mixer, opened next to the phone's mixer screen. Closed again only if PhoneDeck opened it.
MIXERS = {"settings": ("ms-settings:apps-volume", "systemsettings.exe"), "classic": ("sndvol.exe", "sndvol.exe")}


# ------------------------------------------------------------ power

POWER = {"lock": ("Lock", "Locked the PC."), "sleep": ("Sleep", "The PC is going to sleep."),
         "restart": ("Restart", "Restarting the PC."), "shutdown": ("Shut down", "Shutting down the PC."),
         "signout": ("Sign out", "Signing out.")}


def power(op):
    """Lock, sleep, restart, shut down or sign out. Programs with unsaved work may still ask."""
    if op not in POWER:
        raise ValueError("Unknown power action")
    if not WIN:
        log("(not Windows) power", op)
        return POWER[op][1]
    if op == "lock":
        if not user32.LockWorkStation():
            raise OSError("Windows did not lock.")
        return POWER[op][1]

    def later():  # after the phone got its answer
        time.sleep(1.5)
        if op == "sleep":
            ctypes.WinDLL("powrprof").SetSuspendState(False, False, False)
        else:
            subprocess.Popen(["shutdown.exe", {"restart": "/r", "shutdown": "/s", "signout": "/l"}[op]]
                             + ([] if op == "signout" else ["/t", "0"]), creationflags=NO_WINDOW)
    threading.Thread(target=later, daemon=True).start()
    return POWER[op][1]


# ------------------------------------------------------------ PC status

if WIN:
    pdh = ctypes.WinDLL("pdh")

    class _PdhVal(ctypes.Structure):
        _fields_ = [("CStatus", W.DWORD), ("pad", W.DWORD), ("v", ctypes.c_double)]

    class _PdhItem(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar_p), ("val", _PdhVal)]

    class _MemStatus(ctypes.Structure):
        _fields_ = [("dwLength", W.DWORD), ("dwMemoryLoad", W.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    _PdhOpen = _fn(pdh.PdhOpenQueryW, ctypes.c_long, W.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p))
    _PdhAdd = _fn(pdh.PdhAddEnglishCounterW, ctypes.c_long, ctypes.c_void_p, W.LPCWSTR, ctypes.c_size_t,
                  ctypes.POINTER(ctypes.c_void_p))
    _PdhCollect = _fn(pdh.PdhCollectQueryData, ctypes.c_long, ctypes.c_void_p)
    _PdhArray = _fn(pdh.PdhGetFormattedCounterArrayW, ctypes.c_long, ctypes.c_void_p, W.DWORD,
                    ctypes.POINTER(W.DWORD), ctypes.POINTER(W.DWORD), ctypes.c_void_p)
    _MemInfo = _fn(ctypes.windll.kernel32.GlobalMemoryStatusEx, W.BOOL, ctypes.POINTER(_MemStatus))
    _Ticks = _fn(ctypes.windll.kernel32.GetTickCount64, ctypes.c_ulonglong)


class Status:
    """CPU, memory, graphics card, disk and network, read about once a second while a phone shows them."""

    COUNTERS = {"cpu": r"\Processor Information(*)\% Processor Utility",
                "perf": r"\Processor Information(_Total)\% Processor Performance",
                "idle": r"\PhysicalDisk(_Total)\% Idle Time",
                "dread": r"\PhysicalDisk(_Total)\Disk Read Bytes/sec",
                "dwrite": r"\PhysicalDisk(_Total)\Disk Write Bytes/sec",
                "down": r"\Network Interface(*)\Bytes Received/sec",
                "up": r"\Network Interface(*)\Bytes Sent/sec",
                "gpu": r"\GPU Engine(*)\Utilization Percentage",
                "pcpu": r"\Process(*)\% Processor Time",
                "pmem": r"\Process(*)\Working Set - Private"}

    def __init__(self):
        self.lock = threading.Lock()
        self.snap = None
        self.wanted_until = 0
        self.wake = threading.Event()
        self.smi = shutil.which("nvidia-smi")
        self.cores = os.cpu_count() or 1
        self.name, self.base_mhz = "", 0
        if WIN:
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                    self.name = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
                    self.base_mhz = int(winreg.QueryValueEx(k, "~MHz")[0])
            except OSError:
                pass
        threading.Thread(target=self._run, daemon=True).start()

    def get(self):
        self.wanted_until = time.time() + 8
        self.wake.set()
        end = time.time() + 3
        while self.snap is None and time.time() < end:
            time.sleep(0.1)
        if self.snap is None:
            raise OSError("Could not read the PC's status yet. Try again.")
        return self.snap

    @staticmethod
    def _array(c):
        size, count = W.DWORD(0), W.DWORD(0)
        _PdhArray(c, 0x8200, ctypes.byref(size), ctypes.byref(count), None)  # DOUBLE | NOCAP100
        if not size.value:
            return {}
        buf = ctypes.create_string_buffer(size.value)
        if _PdhArray(c, 0x8200, ctypes.byref(size), ctypes.byref(count), buf) != 0:
            return {}
        items = ctypes.cast(buf, ctypes.POINTER(_PdhItem))
        return {items[i].name: items[i].val.v for i in range(count.value) if items[i].val.CStatus in (0, 1)}

    def _gpu_smi(self):
        try:
            out = subprocess.run([self.smi, "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,"
                                  "memory.total,power.draw,fan.speed,clocks.gr", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=4, creationflags=NO_WINDOW).stdout
            f = [x.strip() for x in out.splitlines()[0].split(",")]
            num = lambda x: float(x) if re.match(r"^[\d.]+$", x) else None
            return {"name": f[0], "temp": num(f[1]), "pct": num(f[2]), "mem_used": num(f[3]),
                    "mem_total": num(f[4]), "power": num(f[5]), "fan": num(f[6]), "mhz": num(f[7])}
        except (OSError, IndexError, subprocess.SubprocessError):
            return None

    def _run(self):
        if not WIN:
            return
        q, cs = None, {}
        tick = 0
        while True:
            if time.time() > self.wanted_until:
                self.snap = None
                self.wake.wait(30)
                self.wake.clear()
                continue
            try:
                if q is None:
                    q = ctypes.c_void_p()
                    _PdhOpen(None, 0, ctypes.byref(q))
                    for k, path in self.COUNTERS.items():
                        c = ctypes.c_void_p()
                        if _PdhAdd(q, path, 0, ctypes.byref(c)) == 0:
                            cs[k] = c
                    _PdhCollect(q)
                    time.sleep(1)
                _PdhCollect(q)
                v = {k: self._array(c) for k, c in cs.items()}
                snap = self._build(v, tick % 2 == 0 or not self.snap)
                self.snap = snap
            except Exception as e:  # keep going; a missing counter must not stop the others
                log("PC status:", e)
            tick += 1
            time.sleep(1)

    def _build(self, v, slow):
        cpu = v.get("cpu", {})
        cores = sorted(((k, x) for k, x in cpu.items() if "," in k and not k.endswith("_Total")),
                       key=lambda kv: [int(n) for n in kv[0].split(",")])
        perf = next(iter(v.get("perf", {}).values()), 0)
        m = _MemStatus()
        m.dwLength = ctypes.sizeof(_MemStatus)
        _MemInfo(ctypes.byref(m))
        eng = {}
        for k, x in v.get("gpu", {}).items():
            t = re.search(r"engtype_(\w+)", k)
            if t:
                eng[t[1]] = eng.get(t[1], 0) + x
        old = self.snap or {}
        gpu = self._gpu_smi() if (slow and self.smi) else old.get("gpu")
        if gpu is None:
            gpu = {"name": "", "pct": None}
        gpu = dict(gpu, pct=min(100.0, max(eng.values()))) if eng else gpu
        nets = [(k, v.get("down", {}).get(k, 0), v.get("up", {}).get(k, 0)) for k in v.get("down", {})]
        if slow:
            procs = {}
            for k, x in v.get("pcpu", {}).items():
                n = k.split("#")[0]
                if n not in ("_Total", "Idle"):
                    pr = procs.setdefault(n, [0.0, 0.0])
                    pr[0] += x / self.cores
                    pr[1] += v.get("pmem", {}).get(k, 0)
            top = sorted(procs.items(), key=lambda kv: -kv[1][0])[:6]
            procs = [{"name": n, "cpu": round(a, 1), "mem": round(b)} for n, (a, b) in top]
            drives = []
            for i in range(26):
                d = "%s:\\" % chr(65 + i)
                if ctypes.windll.kernel32.GetLogicalDrives() >> i & 1 and ctypes.windll.kernel32.GetDriveTypeW(d) == 3:
                    try:
                        u = shutil.disk_usage(d)
                        drives.append({"name": d[:2], "used": u.used, "total": u.total})
                    except OSError:
                        pass
        else:
            procs, drives = old.get("procs", []), old.get("drives", [])
        return {"cpu": {"pct": round(cpu.get("_Total", 0), 1), "name": self.name,
                        "mhz": round(self.base_mhz * perf / 100) if self.base_mhz else None,
                        "cores": [round(min(100, x)) for _, x in cores]},
                "mem": {"used": m.ullTotalPhys - m.ullAvailPhys, "total": m.ullTotalPhys},
                "gpu": gpu,
                "disk": {"pct": round(max(0, 100 - next(iter(v.get("idle", {}).values()), 100)), 1),
                         "read": next(iter(v.get("dread", {}).values()), 0),
                         "write": next(iter(v.get("dwrite", {}).values()), 0)},
                "drives": drives,
                "net": {"down": sum(n[1] for n in nets), "up": sum(n[2] for n in nets),
                        "adapters": [{"name": n[0], "down": n[1], "up": n[2]} for n in
                                     sorted(nets, key=lambda n: -(n[1] + n[2]))][:3]},
                "procs": procs, "uptime": _Ticks() // 1000, "at": time.time()}


# ------------------------------------------------------------ speed test

class SpeedTest:
    """Measures the PC's internet with Cloudflare's free speed test server."""

    HOST = "speed.cloudflare.com"

    def __init__(self):
        self.lock = threading.Lock()
        self.s = {"phase": "idle"}
        self.last = None
        self.wait = 0

    def state(self):
        with self.lock:
            return dict(self.s, last=self.last)

    def start(self):
        with self.lock:
            if self.s["phase"] in ("ping", "down", "up"):
                return
            self.s = {"phase": "ping", "progress": 0, "live": 0}
            self.wait = 0
        threading.Thread(target=self._run, daemon=True).start()

    def _set(self, **kw):
        with self.lock:
            self.s.update(kw)

    def _conn(self):
        import http.client
        return http.client.HTTPSConnection(self.HOST, timeout=10)

    def _run(self):
        try:
            res = {}
            c = self._conn()
            try:
                c.request("GET", "/meta", headers={"User-Agent": "PhoneDeck",
                                                   "Referer": "https://speed.cloudflare.com/"})
                meta = json.loads(c.getresponse().read() or b"{}")
                colo = meta.get("colo") if isinstance(meta.get("colo"), dict) else {}
                res.update(isp=meta.get("asOrganization") or "",
                           server="%s (%s)" % (colo.get("city"), colo.get("iata")) if colo.get("city") else "")
            except (OSError, ValueError):
                c.close()
                c = self._conn()
            pings = []
            for i in range(10):
                t = time.perf_counter()
                c.request("GET", "/__down?bytes=0", headers={"User-Agent": "PhoneDeck"})
                c.getresponse().read()
                if i:  # the first one also sets up the connection
                    pings.append((time.perf_counter() - t) * 1000)
                self._set(progress=i / 10)
            c.close()
            pings.sort()
            res["ping"] = round(pings[len(pings) // 2], 1)
            res["jitter"] = round(sum(abs(a - b) for a, b in zip(pings, pings[1:])) / max(1, len(pings) - 1), 1)
            self._set(**res)
            res["down"] = self._measure("down", 7)
            self._set(down=res["down"])
            res["up"] = self._measure("up", 6)
            res["at"] = time.time()
            with self.lock:
                self.s.update(res, phase="done", progress=1, live=0)
                self.last = dict(res)
        except Exception as e:
            log("Speed test:", e)
            if self.wait:
                self._set(phase="error", error="Cloudflare's speed test asks for a break after many tests in a row. "
                                               "Try again in about %d minutes." % max(1, round(self.wait / 60)))
            else:
                self._set(phase="error", error="Could not reach the speed test server. Is the PC online?")

    def _measure(self, way, seconds):
        """Four connections at once for a few seconds; the first second is left out (warming up)."""
        self._set(phase=way, progress=0, live=0)
        got, lock, stop = [0], threading.Lock(), threading.Event()
        start = time.time()

        def worker():
            while not stop.is_set():
                c = self._conn()
                try:
                    if way == "down":
                        c.request("GET", "/__down?bytes=25000000", headers={"User-Agent": "PhoneDeck"})
                        r = c.getresponse()
                        if r.status == 429:  # the server wants a break between tests
                            self.wait = int(r.getheader("Retry-After") or 600)
                            stop.set()
                            return
                        if r.status != 200:
                            raise OSError("server said %s" % r.status)
                        while not stop.is_set():
                            b = r.read(65536)
                            if not b:
                                break
                            with lock:
                                got[0] += len(b)
                    else:
                        size, chunk = 25_000_000, b"\0" * 65536
                        c.putrequest("POST", "/__up")
                        c.putheader("Content-Type", "application/octet-stream")
                        c.putheader("Content-Length", str(size))
                        c.putheader("User-Agent", "PhoneDeck")
                        c.endheaders()
                        sent = 0
                        while sent < size and not stop.is_set():
                            n = min(len(chunk), size - sent)
                            c.send(chunk[:n])
                            sent += n
                            with lock:
                                got[0] += n
                        if not stop.is_set():
                            c.getresponse().read()
                except OSError:
                    if not stop.is_set():
                        time.sleep(0.3)
                finally:
                    c.close()
        threads = [threading.Thread(target=worker, daemon=True) for _ in range(4)]
        for t in threads:
            t.start()
        marks, warm = [], None
        while time.time() - start < seconds and not stop.is_set():
            time.sleep(0.25)
            now = time.time()
            with lock:
                total = got[0]
            marks.append((now, total))
            if warm is None and now - start >= 1:
                warm = (now, total)
            old = next((m for m in marks if now - m[0] <= 1.0), marks[0])
            live = (total - old[1]) * 8 / max(0.25, now - old[0]) / 1e6
            self._set(live=round(live, 1), progress=min(1, (now - start) / seconds))
        stop.set()
        if self.wait:
            raise OSError("rate limited")
        end = marks[-1]
        if not warm or end[1] <= warm[1]:
            raise OSError("no data moved")
        return round((end[1] - warm[1]) * 8 / (end[0] - warm[0]) / 1e6, 1)


class WinMixer:
    def __init__(self):
        self.opened = None

    def windows(self, kind):
        exe = "\\" + MIXERS[kind][1]
        return [h for h, pids, _ in app_windows()
                if any((process_path(p) or "").lower().endswith(exe) for p in pids)]

    def open(self, kind):
        if kind not in MIXERS:
            return
        was_open = bool(self.windows(kind))
        if kind == "classic":
            subprocess.Popen(["sndvol.exe"])
        else:
            os.startfile(MIXERS[kind][0])
        self.opened = None if was_open else kind

    def close(self):
        kind, self.opened = self.opened, None
        if kind and WIN:
            for h in self.windows(kind):
                _Post(h, 0x10, 0, 0)  # WM_CLOSE, like its own X button


# --------------------------------------------------------------- USB (adb)

class Usb:
    def __init__(self):
        self.status = "starting"
        self.ready = set()
        self.adb = None
        self.last = None      # last device list shown in the window
        self.stuck = 0        # checks in a row without a usable phone

    def find_adb(self):
        local = os.environ.get("LOCALAPPDATA", "")
        for c in (HERE / "platform-tools" / "adb.exe", shutil.which("adb"),
                  Path(local) / "Android/Sdk/platform-tools/adb.exe",
                  os.path.join(os.environ.get("ANDROID_HOME", ""), "platform-tools", "adb.exe")):
            if c and Path(c).is_file():
                return str(c)
        return self.download_adb() if WIN else None

    def download_adb(self):
        self.status = "downloading"
        log("Downloading Google's USB tool (adb) from dl.google.com, one time only...")
        z = HERE / "platform-tools.zip"
        with urllib.request.urlopen(ADB_URL, timeout=60) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(HERE)
        z.unlink()
        return str(HERE / "platform-tools" / "adb.exe")

    def run(self, *args):
        r = subprocess.run([self.adb, *args], capture_output=True, timeout=25,
                           creationflags=NO_WINDOW)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def watch(self):
        said = None
        while True:
            try:
                if not self.adb:
                    self.adb = self.find_adb()
                    if not self.adb:
                        self.status = "no-adb"
                        return
                self.tick()
            except Exception as e:
                self.status = "error"
                if str(e) != said:
                    log("USB:", e)
                    said = str(e)
                time.sleep(7)
            time.sleep(3)

    def recover(self, states):
        """The phone is missing or its link is stuck: try gentle fixes, then stronger ones."""
        self.stuck += 1
        if states and self.stuck in (2, 5):
            log("The link to the phone is stuck. Reconnecting it.")
            self.run("reconnect", "offline")
        elif self.stuck == 3:
            log("Restarting the USB tool.")
            self.run("kill-server")
            self.run("start-server")
        elif self.stuck == 7 and WIN and HERE not in Path(self.adb).parents:
            # An old adb elsewhere on the PC is a common reason for "offline" or no phone.
            log("Trying Google's current USB tool instead of", self.adb)
            old, new = self.adb, self.download_adb()
            subprocess.run([old, "kill-server"], capture_output=True, timeout=25,
                           creationflags=NO_WINDOW)
            self.adb = new

    def tick(self):
        _, out = self.run("devices")
        devs = {l.split("\t")[0]: l.split("\t")[1].strip() for l in out.splitlines() if "\t" in l}
        if devs != self.last:
            self.last = devs
            log("USB tool:", self.adb)
            log("Phones it sees:", ", ".join("%s (%s)" % d for d in devs.items()) or "none")
        ok = {s for s, st in devs.items() if st == "device"}
        if ok or "unauthorized" in devs.values():
            self.stuck = 0
        else:
            self.recover(devs)
        self.ready &= ok
        port = "tcp:%d" % PORT
        for s in ok:
            _, have = self.run("-s", s, "reverse", "--list")
            if port not in have:
                if self.run("-s", s, "reverse", port, port)[0]:
                    raise OSError("the phone refused the link")
            if s not in self.ready:
                self.ready.add(s)
                log("Phone connected. Opening the deck on it.")
                # The application id makes Chrome reuse PhoneDeck's tab instead of adding one each time.
                self.run("-s", s, "shell", "am", "start", "-a", "android.intent.action.VIEW",
                         "-d", "http://localhost:%d/" % PORT,
                         "--es", "com.android.browser.application_id", "phonedeck")
        self.status = ("connected" if ok else
                       "unauthorized" if "unauthorized" in devs.values() else
                       "offline" if devs else "waiting")


# -------------------------------------------------------------- web server

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml",
        ".webmanifest": "application/manifest+json"}
HOSTS = {"localhost:%d" % PORT, "127.0.0.1:%d" % PORT}


class App:
    def __init__(self):
        self.store = Store()
        self.sounds = Sounds()
        self.obs = Obs(self.store)
        self.usb = Usb()
        self.programs = Programs(self.store)
        self.voice = Voice(self.programs)
        self.remote = Remote()
        self.media = Media(self.remote)
        self.winmixer = WinMixer()
        self.status = Status()
        self.mic = PhoneMic()
        self.speed = SpeedTest()
        self.messages = Messages()
        self.phone_seen = 0


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app = None

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", ctype="application/json", cache="no-store"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """Stop websites you visit from pressing buttons: only our own pages may call in."""
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in HOSTS and (
            origin is None or origin.replace("http://", "") in HOSTS)

    def is_editor(self):
        return secrets.compare_digest(self.headers.get("X-Deck-Token") or "",
                                      self.app.store.cfg["token"])

    def phone_mic(self):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        k = self.app.store.key(q.get("page", ""), q.get("slot", ""))
        if (not self.headers.get("Origin") or self.headers.get("Upgrade", "").lower() != "websocket"
                or not self.headers.get("Sec-WebSocket-Key")):
            return self.reply(400, {"error": "Not a WebSocket"})
        if not k or k["action"]["type"] != "phonemic":
            return self.reply(400, {"error": "That button is no longer a phone mic button"})
        mic, owner = self.app.mic, object()
        try:
            mic.start(owner, int(q.get("rate") or 48000), k["action"].get("switch") is not False)
        except (OSError, ValueError) as e:
            log("Phone mic:", e)
            return self.reply(409, {"error": str(e)})
        accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] +
                                                "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True
        self.connection.settimeout(20)  # the phone sends sound, or a small "still here" when muted
        try:
            for op, data in ws_frames(self.rfile):
                if op == 2 and not mic.feed(owner, data):
                    break  # another phone mic took over
                if op == 9:
                    ws_send(self.connection, 10, data[:125])
                if op == 8:
                    ws_send(self.connection, 8)
                    break
        except (OSError, struct.error):
            pass
        finally:
            mic.stop(owner)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {"error": "Not allowed"})
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/deck":
            return self.reply(200, self.app.store.public())
        if path == "/api/mic":  # the phone's microphone, as a WebSocket
            return self.phone_mic()
        if path == "/api/state":
            now = time.time()
            self.app.obs.wanted_until = now + 6
            if self.headers.get("X-Deck") == "phone":
                self.app.phone_seen = now
                self.app.programs.wanted_until = now + 6
            return self.reply(200, {"rev": self.app.store.cfg["rev"], "obs": self.app.obs.state,
                                    "sounds": len(self.app.sounds.playing),
                                    "open": self.app.programs.open, "msgs": self.app.messages.rev})
        if path == "/api/config":
            if not self.is_editor():
                return self.reply(401, {"error": "Open the editor from the PhoneDeck window"})
            c = self.app.store.cfg
            return self.reply(200, {"settings": c["settings"], "pages": c["pages"]})
        if path == "/api/usb":
            return self.reply(200, {"usb": self.app.usb.status,
                                    "phone": time.time() - self.app.phone_seen < 8})
        if path.startswith("/icons/"):
            root, rel = ICONS, path[7:]
        else:
            root, rel = WEB, {"/": "deck.html", "/edit": "edit.html"}.get(path, path[1:])
        f = root / rel
        if not re.match(r"^[\w.\-]+$", rel) or not f.is_file():
            return self.reply(404, {"error": "Not found"})
        self.reply(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"),
                   "max-age=31536000" if root is ICONS else "no-cache")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 12_000_000:
            self.close_connection = True
            return self.reply(413, {"error": "That file is too big"})
        raw = self.rfile.read(n)
        if not self.allowed() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, {"error": "Not allowed"})
        app, path = self.app, self.path
        try:
            req = json.loads(raw)
            if path == "/api/press":
                a = app.store.action(req["page"], req["slot"])
                if not a:
                    raise ValueError("That button no longer exists")
                follow = a["type"] == "open" and not app.programs.spec(a.get("target") or "")
                before = app.programs.snapshot() if follow else None
                msg = run_action(a, app)
                if follow:  # a folder, file or media: remember its window for the X
                    app.programs.track("%s:%s" % (req["page"], req["slot"]), a.get("target") or "",
                                       before)
                return self.reply(200, {"ok": True, "message": msg} if msg else {"ok": True})
            if path == "/api/close":
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != "open":
                    raise ValueError("That button no longer opens a program")
                r = app.programs.close(k["action"].get("target") or "", k["label"] or "It",
                                       bool(req.get("force")), "%s:%s" % (req["page"], req["slot"]))
                app.programs.kick.set()
                return self.reply(200, r)
            if path == "/api/close/answer":
                r = app.programs.answer(req.get("id") or "", req.get("button") or "")
                app.programs.kick.set()
                return self.reply(200, r)
            if path == "/api/voice/start":
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != "voice":
                    raise ValueError("That button no longer does voice typing")
                return self.reply(200, app.voice.start(dict(k["action"]), k["label"]))
            if path == "/api/say":  # a "Say it" button: the words, and where the phone picked
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != "voice" or not k["action"].get("say"):
                    raise ValueError("That button is no longer a Say it button")
                to = str(req.get("to") or "")
                if to.startswith("reply:"):
                    m = app.messages.get(to[6:])
                    if not m:
                        raise ValueError("That message is gone.")
                    msg = reply_on_pc(app, m, req.get("text") or "")
                    app.messages.dismiss(m["id"])
                    return self.reply(200, {"message": msg})
                return self.reply(200, {"message": say_to(app, to, req.get("text") or "")})
            if path == "/api/voice/type":
                app.voice.type(req["id"], req["text"])
                return self.reply(200, {"ok": True})
            if path == "/api/voice/finish":
                return self.reply(200, app.voice.finish(req["id"], bool(req.get("cancel"))))
            if path == "/api/media":  # only works while a now playing button exists
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != "nowplaying":
                    raise ValueError("That button no longer shows what is playing")
                op, a = req.get("op"), k["action"]
                prefer = re.sub(r"[^\w.\-]", "", a.get("player") or "")[:40]  # follow only this player
                if op == "now":
                    return self.reply(200, app.media.now(req.get("have"), prefer))
                if op == "open":  # e.g. a Spotify button opens Spotify when tapped
                    if a.get("open"):
                        try:
                            open_target(a["open"])
                        except OSError:
                            raise ValueError("Could not open %s on this PC." % (k["label"] or "it"))
                    return self.reply(200, {"ok": True})
                app.media.do(op, req, prefer)
                return self.reply(200, {"ok": True})
            if path in ("/api/power", "/api/status", "/api/speedtest", "/api/screen"):
                kind = path[5:]
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != kind:
                    raise ValueError("That button changed. Reload the page.")
                a, op = k["action"], req.get("op")
                if kind == "power":
                    if req.get("confirm") is not True:  # the phone asks first; nothing happens without it
                        raise ValueError("Confirm on the phone first.")
                    return self.reply(200, {"message": power(a.get("target") or "")})
                if kind == "status":
                    return self.reply(200, app.status.get())
                if kind == "speedtest":
                    if op == "start":
                        app.speed.start()
                    return self.reply(200, app.speed.state())
                if op == "monitors":
                    return self.reply(200, {"monitors": monitors()})
                if op == "frame":
                    data, _ = grab_jpeg(req.get("mon") or 0, req.get("w") or 1280, req.get("q") or 60)
                    return self.reply(200, data, "image/jpeg", "no-store")
                if op == "click":
                    how = req.get("how") if req.get("how") in ("left", "right", "double", "move") else "left"
                    click_screen(req.get("mon") or 0, req["x"], req["y"], how)
                    return self.reply(200, {"ok": True})
                if op == "key":
                    combo = SCREEN_KEYS.get(req.get("key"))
                    if not combo:
                        raise ValueError("Unknown key")
                    press_codes(parse_combo(combo))
                    return self.reply(200, {"ok": True})
                if op == "closeat":
                    return self.reply(200, app.programs.close_at(req.get("mon") or 0, req["x"], req["y"]))
                if op == "tophone":
                    return self.reply(200, to_phone(app, req.get("mon") or 0, req["x"], req["y"]))
                if op == "phoneapp":
                    open_on_phone(app, req.get("url") or "", req.get("app") or "")
                    return self.reply(200, {"ok": True})
                if op == "scroll":
                    send_mouse(0x800, data=max(-1200, min(1200, int(req.get("d") or 0))))
                    return self.reply(200, {"ok": True})
                raise ValueError("Unknown screen action")
            if path == "/api/messages":  # message bubbles; POST, so other websites can't read them
                op = req.get("op")
                if op == "dismiss":
                    app.messages.dismiss(req.get("id"))
                elif op == "reply":  # voice reply, typed into the chat on the PC
                    m = app.messages.get(req.get("id"))
                    if not m:
                        raise ValueError("That message is gone.")
                    msg = reply_on_pc(app, m, req.get("text") or "")
                    app.messages.dismiss(m["id"])
                    return self.reply(200, {"items": app.messages.list(), "rev": app.messages.rev, "message": msg})
                elif op == "open":
                    m = app.messages.get(req.get("id"))
                    if not m:
                        raise ValueError("That message is gone.")
                    url, pkg = app.messages.link(m)
                    open_on_phone(app, url, pkg)
                    app.messages.dismiss(m["id"])
                return self.reply(200, {"items": app.messages.list(), "rev": app.messages.rev})
            if path == "/api/mixer":  # only works while a volume mixer button exists
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != "mixer":
                    raise ValueError("That button is no longer a volume mixer")
                op = req.get("op")
                if op == "open":
                    try:
                        app.winmixer.open(k["action"].get("target") or "settings")
                    except OSError as e:
                        log("Could not open the Windows mixer:", e)
                if op in ("open", "state"):
                    return self.reply(200, app.media.mixer(req.get("have") or []))
                if op == "close":
                    app.winmixer.close()
                elif op in ("appvol", "appmute"):
                    app.media.app(op, req)
                elif op in ("vol", "mute", "volup", "voldown", "volmute"):
                    app.media.do(op, req)
                else:
                    raise ValueError("Unknown mixer action")
                return self.reply(200, {"ok": True})
            if path == "/api/idle":  # what the idle screen shows: the song, and how warm the PC is
                idle = clean_idle(app.store.cfg["settings"].get("idle"))
                if not idle["after"]:
                    raise ValueError("The idle screen is turned off in the editor")
                out = {}
                if idle["song"]:
                    try:
                        out["song"] = app.media.now(req.get("have"))
                        if not idle["video"]:
                            out["song"].pop("yt", None)
                    except (OSError, ValueError):
                        out["song"] = {"none": True}
                if idle["temp"]:
                    try:
                        st = app.status.get()
                        g = st.get("gpu") or {}
                        out["pc"] = {"cpu": st["cpu"]["pct"], "gpu": g.get("pct"), "temp": g.get("temp")}
                    except (OSError, KeyError):
                        out["pc"] = None
                return self.reply(200, out)
            if path == "/api/touch":  # the touchpad for what an open or website button opened
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] not in ("open", "url"):
                    raise ValueError("That button no longer opens anything")
                return self.reply(200, touch(app, k, str(req.get("op") or ""), req))
            if path == "/api/remote":  # only works while a browser remote button exists
                k = app.store.key(req["page"], req["slot"])
                if not k or k["action"]["type"] != "browser":
                    raise ValueError("That button is no longer a browser remote")
                b, op, rm = k["action"].get("target") or "chrome", req.get("op"), app.remote
                if op == "tabs":
                    return self.reply(200, rm.tabs(b))
                if op == "select":
                    rm.select(b, int(req["win"]), int(req["tab"]))
                elif op == "key":
                    rm.key(b, str(req.get("key")), req.get("win"))
                elif op == "open":
                    rm.open(b)
                else:
                    rm.mouse(op, req.get("dx") or 0, req.get("dy") or 0)
                return self.reply(200, {"ok": True})
            if not self.is_editor():
                return self.reply(401, {"error": "Open the editor from the PhoneDeck window"})
            if path == "/api/save":
                before = app.store.cfg["settings"]["obs"]
                rev = app.store.update(req["settings"], req["pages"])
                if before != req["settings"]["obs"]:
                    with app.obs.lock:
                        app.obs.drop()
                    app.obs.retry_at = 0
                app.programs.kick.set()
                return self.reply(200, {"rev": rev})
            if path == "/api/find":
                kind = req["kind"]
                items = installed_apps() if kind == "apps" else steam_games() + epic_games()
                return self.reply(200, {"items": items})
            if path == "/api/icon":
                return self.reply(200, {"icon": make_icon(req)})
            if path == "/api/upload":
                return self.reply(200, {"icon": store_image(base64.b64decode(req["data"]))})
            if path == "/api/pick":
                return self.reply(200, {"path": pick_file(req["kind"])})
            if path == "/api/obs":
                return self.reply(200, app.obs.lists())
            if path == "/api/checkkeys":
                parse_combo(req["target"])
                return self.reply(200, {"ok": True})
            self.reply(404, {"error": "Not found"})
        except NotInFront as e:
            self.reply(409, {"error": str(e)})
        except (ObsError, OSError, ValueError, KeyError) as e:
            msg = "Missing " + str(e) if isinstance(e, KeyError) else str(e)
            log("Problem:", msg)
            self.reply(400, {"error": msg})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not WIN  # on Windows this flag would let two copies share the port


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    app = App()
    Handler.app = app
    edit_url = "http://localhost:%d/edit#%s" % (PORT, app.store.cfg["token"])
    try:
        srv = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        log("PhoneDeck is already running. Opening its editor.")
        webbrowser.open(edit_url)
        return
    threading.Thread(target=app.usb.watch, daemon=True).start()
    log("PhoneDeck is running. Keep this window open (minimise it if you like).")
    log("Editor:", edit_url)
    if "--no-browser" not in sys.argv:
        webbrowser.open(edit_url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.mic.stop()  # give the PC its own microphone back


if __name__ == "__main__":
    main()
