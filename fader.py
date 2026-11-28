import argparse
import threading
import time
from comtypes import CoInitialize, CoUninitialize
from PIL import Image, ImageDraw
import pystray
from pycaw.pycaw import AudioUtilities, IAudioMeterInformation, ISimpleAudioVolume


class SpotifyFader:
    def __init__(self, duck_vol=0.15, normal_vol=1.0, fade_time=0.75, hold_time=1.5):
        self.duck_vol = duck_vol
        self.normal_vol = normal_vol
        self.fade_steps = 15
        self.step_delay = fade_time / self.fade_steps
        self.hold_time = hold_time
        self.enabled = True
        self.running = True
        self.ducked = False

    def get_audio_sessions(self):
        spotify_vols = []
        other_is_playing = False

        for session in AudioUtilities.GetAllSessions():
            if not session.Process:
                continue
            name = session.Process.name().lower()
            vol = session._ctl.QueryInterface(ISimpleAudioVolume)
            meter = session._ctl.QueryInterface(IAudioMeterInformation)

            is_spotify = ("spotify" in name) or (
                session.DisplayName and "spotify" in session.DisplayName.lower()
            )

            if is_spotify:
                spotify_vols.append(vol)
            elif meter.GetPeakValue() > 0.01:
                other_is_playing = True

        return spotify_vols, other_is_playing

    def fade_to(self, volumes, target):
        for vol in volumes:
            current = vol.GetMasterVolume()
            if abs(current - target) < 0.02:
                continue
            step = (target - current) / self.fade_steps
            for i in range(1, self.fade_steps + 1):
                vol.SetMasterVolume(max(0.0, min(1.0, current + step * i)), None)
                time.sleep(self.step_delay)

    def monitor_loop(self):
        CoInitialize()
        last_noise_time = 0
        try:
            while self.running:
                if not self.enabled:
                    if self.ducked:
                        vols, _ = self.get_audio_sessions()
                        self.fade_to(vols, self.normal_vol)
                        self.ducked = False
                    time.sleep(0.25)
                    continue

                spotify_vols, other_playing = self.get_audio_sessions()

                if other_playing:
                    last_noise_time = time.time()
                    if not self.ducked and spotify_vols:
                        self.fade_to(spotify_vols, self.duck_vol)
                        self.ducked = True
                elif self.ducked and (time.time() - last_noise_time > self.hold_time):
                    if spotify_vols:
                        self.fade_to(spotify_vols, self.normal_vol)
                    self.ducked = False

                time.sleep(0.15)
        finally:
            vols, _ = self.get_audio_sessions()
            self.fade_to(vols, self.normal_vol)
            CoUninitialize()


def create_icon(active=True):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (30, 215, 96, 255) if active else (110, 110, 110, 255)
    draw.ellipse((4, 4, 60, 60), fill=bg)
    # Draw 3 mini equalizer bars
    draw.rectangle((20, 26, 25, 44), fill="white")
    draw.rectangle((30, 18, 35, 44), fill="white")
    draw.rectangle((40, 29, 45, 44), fill="white")
    return img


def main():
    parser = argparse.ArgumentParser(description="Windows Spotify Auto-Fader")
    parser.add_argument("--duck", type=float, default=0.15, help="Ducked volume (0.0-1.0)")
    parser.add_argument("--fade", type=float, default=0.75, help="Fade duration in seconds")
    parser.add_argument("--hold", type=float, default=1.5, help="Silence delay before restore")
    args = parser.parse_args()

    fader = SpotifyFader(duck_vol=args.duck, fade_time=args.fade, hold_time=args.hold)
    worker = threading.Thread(target=fader.monitor_loop, daemon=True)
    worker.start()

    def toggle_enabled(icon, item):
        fader.enabled = not fader.enabled
        icon.icon = create_icon(fader.enabled)

    def quit_app(icon, item):
        fader.running = False
        worker.join(timeout=2.0)
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(
            "Auto-Fade Enabled",
            toggle_enabled,
            checked=lambda item: fader.enabled,
        ),
        pystray.MenuItem("Quit", quit_app),
    )

    icon = pystray.Icon("SpotifyFader", create_icon(True), "Spotify Auto-Fader", menu)
    icon.run()


if __name__ == "__main__":
    main()
