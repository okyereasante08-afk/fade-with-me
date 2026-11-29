"""Spotify Auto-Fader (Windows).

Sits in the system tray, watches the Windows audio mixer, and smoothly lowers
Spotify's volume while any other app is making noise. When the noise stops it
fades Spotify back to whatever volume you had before.
"""
import argparse
import json
import os
import threading
import time
from pathlib import Path

import psutil
import pystray
from comtypes import COMError, CoInitialize, CoUninitialize
from PIL import Image, ImageDraw
from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

TICK = 0.05  # seconds between checks / fade steps
STATE_FILE = Path(os.environ.get("APPDATA", Path.home())) / "spotify-auto-fader" / "state.json"


class SpotifyFader:  # pylint: disable=too-many-instance-attributes
    """Background worker that ducks Spotify while other apps are audible."""

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
            self, duck_vol=0.15, fade_time=0.75, hold_time=1.5,
            threshold=0.01, ignore=(), verbose=False):
        self.duck_vol = duck_vol
        self.fade_time = max(fade_time, TICK)
        self.hold_time = hold_time
        self.threshold = threshold
        self.ignore = {name.lower() for name in ignore}
        self.verbose = verbose

        self.enabled = True
        self.ducked = False      # True from "start of duck" until fully restored
        self.saved_vol = 1.0     # Spotify's volume before we touched it
        self._last_noise = float("-inf")
        self._stop = threading.Event()
        self._load_state()

    # ---- crash recovery: remember the original volume on disk -------------
    def _load_state(self):
        """If a previous run died while ducked, restore Spotify on startup."""
        try:
            data = json.loads(STATE_FILE.read_text())
            self.saved_vol = min(1.0, max(0.0, float(data["saved_vol"])))
            self.ducked = True
            print(f"Recovering Spotify volume from last run ({self.saved_vol:.0%}).")
        except (OSError, ValueError, KeyError):
            pass

    def _save_state(self):
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(json.dumps({"saved_vol": self.saved_vol}))
        except OSError:
            pass

    @staticmethod
    def _clear_state():
        try:
            STATE_FILE.unlink()
        except OSError:
            pass

    # ---- audio ------------------------------------------------------------
    def scan(self):
        """Return (spotify volume controls, names of other apps that are audible)."""
        spotify, noisy = [], []
        try:
            sessions = AudioUtilities.GetAllSessions()
        except (COMError, OSError):
            return spotify, noisy

        for session in sessions:
            try:
                if session.Process is None:  # e.g. "System Sounds"
                    continue
                name = session.Process.name().lower()
                if "spotify" in name:
                    spotify.append(session.SimpleAudioVolume)
                elif name not in self.ignore:
                    # pycaw has no public accessor for the peak meter
                    meter = session._ctl.QueryInterface(  # pylint: disable=protected-access
                        IAudioMeterInformation)
                    if meter.GetPeakValue() > self.threshold:
                        noisy.append(name)
            except (psutil.Error, COMError, OSError):
                continue  # process vanished mid-scan
        return spotify, noisy

    def _step_towards(self, volumes, target, dt):
        """Move every volume a little towards target. Returns True once all arrived."""
        span = max(abs(self.saved_vol - self.duck_vol), 0.05)
        step = span / self.fade_time * dt
        arrived = True
        for vol in volumes:
            current = vol.GetMasterVolume()
            if abs(current - target) <= step:
                new = target
            else:
                new = current + step if target > current else current - step
                arrived = False
            if new != current:
                vol.SetMasterVolume(new, None)
        return arrived

    def tick(self, dt):
        """One monitoring step: decide whether to duck, then nudge the volume."""
        spotify, noisy = self.scan()
        now = time.monotonic()

        if noisy:
            if self.verbose and now - self._last_noise > self.hold_time:
                print(f"Ducking because of: {', '.join(sorted(set(noisy)))}")
            self._last_noise = now

        want_duck = self.enabled and (now - self._last_noise < self.hold_time)

        if not spotify:
            return  # Spotify not running; keep state until it comes back

        if want_duck and not self.ducked:
            self.saved_vol = spotify[0].GetMasterVolume()
            self.ducked = True
            self._save_state()

        if not self.ducked:
            return  # not ducking, so we never touch your volume

        target = min(self.duck_vol, self.saved_vol) if want_duck else self.saved_vol
        arrived = self._step_towards(spotify, target, dt)
        if arrived and not want_duck:
            self.ducked = False
            self._clear_state()

    def run(self):
        """Worker thread entry point."""
        CoInitialize()
        last = time.monotonic()
        try:
            while not self._stop.wait(TICK):
                now = time.monotonic()
                dt, last = now - last, now
                try:
                    self.tick(dt)
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    print(f"Fader error (continuing): {exc!r}")
        finally:
            self._restore_now()
            CoUninitialize()

    def _restore_now(self):
        if not self.ducked:
            return
        spotify, _ = self.scan()
        for vol in spotify:
            vol.SetMasterVolume(self.saved_vol, None)
        if spotify:
            self.ducked = False
            self._clear_state()

    def stop(self):
        """Ask the worker to finish (it restores Spotify's volume on the way out)."""
        self._stop.set()


def create_icon(active=True):
    """Draw the tray icon: green when active, grey when paused."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (30, 215, 96, 255) if active else (110, 110, 110, 255)
    draw.ellipse((4, 4, 60, 60), fill=bg)
    # three mini equalizer bars
    draw.rectangle((20, 26, 25, 44), fill="white")
    draw.rectangle((30, 18, 35, 44), fill="white")
    draw.rectangle((40, 29, 45, 44), fill="white")
    return img


def main():
    """Parse arguments, start the worker thread and run the tray icon."""
    parser = argparse.ArgumentParser(description="Windows Spotify Auto-Fader")
    parser.add_argument("--duck", type=float, default=0.15, help="Ducked volume (0.0-1.0)")
    parser.add_argument("--fade", type=float, default=0.75, help="Fade duration in seconds")
    parser.add_argument("--hold", type=float, default=1.5, help="Silence delay before restore")
    parser.add_argument("--threshold", type=float, default=0.01,
                        help="Peak level that counts as playing (raise if too sensitive)")
    parser.add_argument("--ignore", nargs="*", default=[], metavar="EXE",
                        help="Apps that should never trigger ducking, e.g. --ignore discord.exe")
    parser.add_argument("--verbose", action="store_true", help="Print what triggers ducking")
    args = parser.parse_args()

    fader = SpotifyFader(args.duck, args.fade, args.hold,
                         args.threshold, args.ignore, args.verbose)
    worker = threading.Thread(target=fader.run, daemon=True)
    worker.start()

    def toggle_enabled(icon, _item):
        fader.enabled = not fader.enabled
        icon.icon = create_icon(fader.enabled)

    def quit_app(icon, _item):
        fader.stop()
        worker.join(timeout=3.0)
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Auto-Fade Enabled", toggle_enabled,
                         checked=lambda _item: fader.enabled),
        pystray.MenuItem("Quit", quit_app),
    )
    icon = pystray.Icon("SpotifyFader", create_icon(True), "Spotify Auto-Fader", menu)

    print("Spotify Auto-Fader is running. Look for the green icon in the system tray "
          "(click the ^ arrow if it's hidden). Ctrl+C or tray > Quit to stop.")
    try:
        icon.run()
    except KeyboardInterrupt:
        pass
    finally:
        fader.stop()
        worker.join(timeout=3.0)


if __name__ == "__main__":
    main()