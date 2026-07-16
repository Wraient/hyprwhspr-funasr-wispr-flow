#!/usr/bin/env python3
"""Escape/CapsLock controller for hyprwhspr.

- CAPS LOCK → acts as Escape for apps
- ESCAPE TAP → whisper toggle start/stop
- ESCAPE HOLD → whisper push-to-talk

Only pure keyboards are exclusive-grabbed. All other keys/axes are re-emitted
via a virtual uinput device so typing and multi-device keyboards keep working.
Touchpads/mice are never grabbed.
"""

from __future__ import annotations

import os
import select
import stat
import subprocess
import threading
import time
from pathlib import Path

from evdev import InputDevice, UInput, ecodes, list_devices

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
CTRL = RUNTIME / "hyprwhspr" / "recording_control"
STATUS = RUNTIME / "hyprwhspr" / "recording_status"
HOLD_MS = int(os.environ.get("HYPRWHSPR_ESC_HOLD_MS", "220"))

SKIP_NAME_SUBSTR = (
    "ydotool", "ydotoold", "hyprwhspr", "vicinae", "uinput", "virtual",
    "wtype", "escape-gesture", "consumer", "avrcp", "speaker", "headphone",
    "hdmi", "power", "lid", "video bus", "wireless hotkeys", "hp wmi",
    "pc speaker", "touchpad", "mouse", "trackball", "toad",
)


class Controller:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mode = "idle"  # idle | ptt | toggle
        self.esc_down = False
        self.press_t = 0.0
        self.hold_timer: threading.Timer | None = None
        self.ptt_armed = False
        self.suppress_up = False
        self.devices: list[InputDevice] = []
        self.ui: UInput | None = None
        self._stop = threading.Event()
        self._grabbed_paths: set[str] = set()
        self.caps_physically_down = False

    def is_recording(self) -> bool:
        try:
            return STATUS.exists() and STATUS.read_text().strip().lower() == "true"
        except Exception:
            return False

    def _sync_mode_with_status(self) -> None:
        rec = self.is_recording()
        if not rec and self.mode in ("toggle", "ptt") and not self.esc_down:
            self.mode = "idle"
            self.ptt_armed = False
        elif rec and self.mode == "idle":
            self.mode = "toggle"

    def send(self, cmd: str, retries: int = 10) -> bool:
        for attempt in range(retries):
            if not CTRL.exists():
                time.sleep(0.05)
                continue
            try:
                fd = os.open(str(CTRL), os.O_WRONLY | os.O_NONBLOCK)
                try:
                    _, ready, _ = select.select([], [fd], [], 0.5)
                    if not ready:
                        time.sleep(0.05)
                        continue
                    os.write(fd, (cmd + "\n").encode())
                finally:
                    os.close(fd)
                print(f"[escape-gesture] sent {cmd!r} (mode={self.mode})", flush=True)
                return True
            except OSError as e:
                if e.errno in (6, 11, 32) and attempt + 1 < retries:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                print(f"[escape-gesture] send failed: {e}", flush=True)
                return False
            except Exception as e:
                print(f"[escape-gesture] send failed: {e}", flush=True)
                return False
        print(f"[escape-gesture] send failed: FIFO not ready for {cmd!r}", flush=True)
        return False

    def start_rec(self) -> bool:
        if self.is_recording():
            return True
        ok = self.send("start")
        for _ in range(25):
            if self.is_recording():
                return True
            time.sleep(0.02)
        return ok

    def stop_rec(self) -> bool:
        if not self.is_recording():
            return True
        ok = self.send("stop")
        for _ in range(30):
            if not self.is_recording():
                return True
            time.sleep(0.02)
        return ok

    def emit_key(self, code: int, value: int) -> None:
        if self.ui is None:
            if code == ecodes.KEY_ESC and value == 1:
                try:
                    subprocess.run(
                        ["wtype", "-k", "Escape"],
                        check=False, timeout=1,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    pass
            return
        try:
            self.ui.write(ecodes.EV_KEY, code, value)
            self.ui.syn()
        except Exception as e:
            print(f"[escape-gesture] uinput write failed: {e}", flush=True)

    def _cancel_hold_timer(self) -> None:
        if self.hold_timer is not None:
            self.hold_timer.cancel()
            self.hold_timer = None

    def _on_hold_fire(self) -> None:
        with self.lock:
            if not self.esc_down or self.ptt_armed or self.mode == "toggle":
                return
            self.ptt_armed = True
            self.mode = "ptt"
            print("[escape-gesture] HOLD Escape → PTT start", flush=True)
            if not self.start_rec():
                self.mode = "idle"
                self.ptt_armed = False

    def on_esc_down(self) -> None:
        with self.lock:
            if self.esc_down:
                return
            self.esc_down = True
            self.press_t = time.monotonic()
            self.ptt_armed = False
            self.suppress_up = False
            self._sync_mode_with_status()

            if self.mode == "toggle" and self.is_recording():
                print("[escape-gesture] Escape → stop toggle + transcript", flush=True)
                self.stop_rec()
                self.mode = "idle"
                self.suppress_up = True
                self._cancel_hold_timer()
                return

            if self.mode == "toggle" and not self.is_recording():
                self.mode = "idle"

            if self.mode == "ptt":
                return

            if self.mode == "idle" and not self.is_recording():
                self._cancel_hold_timer()
                self.hold_timer = threading.Timer(HOLD_MS / 1000.0, self._on_hold_fire)
                self.hold_timer.daemon = True
                self.hold_timer.start()

    def on_esc_up(self) -> None:
        with self.lock:
            if not self.esc_down:
                return
            self.esc_down = False
            held_ms = (time.monotonic() - self.press_t) * 1000.0
            self._cancel_hold_timer()

            if self.suppress_up:
                self.suppress_up = False
                return

            if self.mode == "ptt" or self.ptt_armed:
                print("[escape-gesture] PTT release → stop + transcript", flush=True)
                self.stop_rec()
                self.mode = "idle"
                self.ptt_armed = False
                return

            if self.mode == "toggle":
                return

            if self.mode == "idle" and not self.is_recording() and held_ms < HOLD_MS:
                print("[escape-gesture] TAP Escape → toggle start", flush=True)
                if self.start_rec():
                    self.mode = "toggle"
                else:
                    self.mode = "idle"
                return

            if self.is_recording() and held_ms < HOLD_MS:
                print("[escape-gesture] TAP Escape → stop + transcript", flush=True)
                self.stop_rec()
                self.mode = "idle"

    def on_caps_down(self) -> None:
        with self.lock:
            if self.caps_physically_down:
                return
            self.caps_physically_down = True
            self._caps_cancel_active = False
            self._sync_mode_with_status()
            # While dictating: CapsLock cancels (discard, no transcript/paste).
            if self.is_recording() or self.mode in ("toggle", "ptt"):
                print("[escape-gesture] CapsLock → CANCEL recording", flush=True)
                self.send("cancel")
                self.mode = "idle"
                self.ptt_armed = False
                self._caps_cancel_active = True
                self._cancel_hold_timer()
                return
            # Idle: CapsLock acts as Escape for apps
            self.emit_key(ecodes.KEY_ESC, 1)

    def on_caps_up(self) -> None:
        with self.lock:
            if not self.caps_physically_down:
                return
            self.caps_physically_down = False
            if getattr(self, "_caps_cancel_active", False):
                self._caps_cancel_active = False
                return
            self.emit_key(ecodes.KEY_ESC, 0)


    def _is_grab_keyboard(self, dev: InputDevice) -> bool:
        """Only grab real typing keyboards. Never touchpads/mice."""
        name = (dev.name or "").lower()
        if any(s in name for s in SKIP_NAME_SUBSTR):
            return False

        caps = dev.capabilities()
        keys = set(caps.get(ecodes.EV_KEY, []))
        abs_axes = caps.get(ecodes.EV_ABS, [])
        rel_axes = caps.get(ecodes.EV_REL, [])

        # Touchpad signature: ABS_MT or ABS_X/Y with button keys only
        abs_codes = {a[0] if isinstance(a, tuple) else a for a in abs_axes}
        if abs_codes & {ecodes.ABS_MT_POSITION_X, ecodes.ABS_MT_POSITION_Y, ecodes.ABS_X, ecodes.ABS_Y}:
            # Keyboard nodes sometimes expose one ABS; require letter keys AND no MT
            if ecodes.ABS_MT_POSITION_X in abs_codes or ecodes.ABS_MT_POSITION_Y in abs_codes:
                return False

        # Must look like a typing keyboard
        letters = {ecodes.KEY_A, ecodes.KEY_S, ecodes.KEY_D, ecodes.KEY_F, ecodes.KEY_R}
        if not letters.issubset(keys):
            return False
        if ecodes.KEY_ESC not in keys and ecodes.KEY_CAPSLOCK not in keys:
            return False

        # If name says mouse/touchpad, skip
        if "mouse" in name or "touchpad" in name or "trackpad" in name:
            return False

        # Prefer devices named keyboard, or AT Translated
        if "keyboard" in name or "at translated" in name:
            return True
        # Allow other letter-key devices without heavy pointer axes
        if len(rel_axes) > 4:
            return False
        return True

    def open_keyboards(self) -> None:
        self.close_devices()

        # Build uinput with a broad key set + common REL so composite boards still work
        key_codes = list(range(ecodes.KEY_ESC, min(ecodes.KEY_MICMUTE, 255) + 1))
        # Ensure common alphas explicitly
        for k in range(ecodes.KEY_Q, ecodes.KEY_P + 1):
            if k not in key_codes:
                key_codes.append(k)
        for k in (ecodes.KEY_A, ecodes.KEY_S, ecodes.KEY_D, ecodes.KEY_F, ecodes.KEY_G,
                  ecodes.KEY_H, ecodes.KEY_J, ecodes.KEY_K, ecodes.KEY_L, ecodes.KEY_Z,
                  ecodes.KEY_X, ecodes.KEY_C, ecodes.KEY_V, ecodes.KEY_B, ecodes.KEY_N,
                  ecodes.KEY_M, ecodes.KEY_R, ecodes.KEY_SPACE, ecodes.KEY_ENTER,
                  ecodes.KEY_BACKSPACE, ecodes.KEY_TAB, ecodes.KEY_LEFTSHIFT,
                  ecodes.KEY_RIGHTSHIFT, ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTCTRL,
                  ecodes.KEY_LEFTALT, ecodes.KEY_RIGHTALT, ecodes.KEY_LEFTMETA,
                  ecodes.KEY_RIGHTMETA, ecodes.KEY_CAPSLOCK, ecodes.KEY_ESC):
            if k not in key_codes:
                key_codes.append(k)

        cap = {
            ecodes.EV_KEY: sorted(set(key_codes)),
            ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y, ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
            ecodes.EV_MSC: [ecodes.MSC_SCAN],
        }
        try:
            self.ui = UInput(cap, name="hyprwhspr-escape-gesture", version=0x3)
        except Exception as e:
            print(f"[escape-gesture] uinput unavailable ({e})", flush=True)
            self.ui = None

        for path in list_devices():
            try:
                dev = InputDevice(path)
            except Exception:
                continue
            if not self._is_grab_keyboard(dev):
                try:
                    dev.close()
                except Exception:
                    pass
                continue
            try:
                dev.grab()
                # non-blocking reads
                os.set_blocking(dev.fd, False)
                self.devices.append(dev)
                self._grabbed_paths.add(dev.path)
                print(f"[escape-gesture] grabbed {dev.path} ({dev.name})", flush=True)
            except Exception as e:
                print(f"[escape-gesture] cannot grab {path} ({dev.name}): {e}", flush=True)
                try:
                    dev.close()
                except Exception:
                    pass

    def close_devices(self) -> None:
        for d in self.devices:
            try:
                try:
                    d.ungrab()
                except Exception:
                    pass
                d.close()
            except Exception:
                pass
        self.devices = []
        self._grabbed_paths.clear()
        if self.ui is not None:
            try:
                self.ui.close()
            except Exception:
                pass
            self.ui = None

    def passthrough(self, event) -> None:
        """Re-emit every event except Esc/Caps key events."""
        if self.ui is None:
            return
        if event.type == ecodes.EV_KEY and event.code in (ecodes.KEY_ESC, ecodes.KEY_CAPSLOCK):
            return
        try:
            self.ui.write(event.type, event.code, event.value)
            # Always syn after key/rel/abs/msc packets so keys like 'r' actually deliver
            if event.type in (ecodes.EV_KEY, ecodes.EV_REL, ecodes.EV_ABS, ecodes.EV_MSC):
                self.ui.syn()
            elif event.type == ecodes.EV_SYN:
                # original SYN already implies sync; still safe
                pass
        except Exception:
            pass

    def loop(self) -> None:
        self.open_keyboards()
        if not self.devices:
            print("[escape-gesture] WARNING: no keyboards grabbed", flush=True)
        print(
            f"[escape-gesture] ready\n"
            f"  CapsLock → cancel while recording / Escape when idle\n"
            f"  Escape TAP  (<{HOLD_MS}ms) → whisper toggle\n"
            f"  Escape HOLD (>={HOLD_MS}ms) → whisper PTT\n"
            f"  devices: {len(self.devices)}",
            flush=True,
        )
        last_rescan = time.monotonic()
        while not self._stop.is_set():
            if not self.devices:
                time.sleep(1.0)
                self.open_keyboards()
                continue
            try:
                r, _, _ = select.select(self.devices, [], [], 1.0)
            except (OSError, ValueError):
                self.open_keyboards()
                continue
            for dev in r:
                try:
                    for event in dev.read():
                        if event.type == ecodes.EV_KEY and event.code == ecodes.KEY_ESC:
                            if event.value == 1:
                                self.on_esc_down()
                            elif event.value == 0:
                                self.on_esc_up()
                            # swallow Esc (not passthrough)
                            continue
                        if event.type == ecodes.EV_KEY and event.code == ecodes.KEY_CAPSLOCK:
                            if event.value == 1:
                                self.on_caps_down()
                            elif event.value == 0:
                                self.on_caps_up()
                            # swallow Caps
                            continue
                        # Everything else, including KEY_R, trackpoint-like REL on keyboards
                        self.passthrough(event)
                except BlockingIOError:
                    continue
                except OSError:
                    try:
                        if dev in self.devices:
                            self.devices.remove(dev)
                        try:
                            dev.ungrab()
                        except Exception:
                            pass
                        dev.close()
                    except Exception:
                        pass

            if time.monotonic() - last_rescan > 5.0:
                last_rescan = time.monotonic()
                with self.lock:
                    self._sync_mode_with_status()
                known = {d.path for d in self.devices}
                for path in list_devices():
                    if path in known:
                        continue
                    try:
                        d = InputDevice(path)
                        ok = self._is_grab_keyboard(d)
                        d.close()
                        if ok:
                            print("[escape-gesture] new keyboard, rescanning", flush=True)
                            self.open_keyboards()
                            break
                    except Exception:
                        pass


def main() -> int:
    c = Controller()
    try:
        c.loop()
    except KeyboardInterrupt:
        pass
    finally:
        c.close_devices()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
