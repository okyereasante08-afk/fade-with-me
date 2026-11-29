# Spotify Auto-Fader (Windows)

A lightweight Python background utility that automatically ducks Spotify's volume when other apps (YouTube, games, meetings) play audio, then smoothly fades it back in once they stop.

## How It Works
Uses Windows Core Audio APIs (`pycaw` & `comtypes`) to monitor active WASAPI audio sessions, detect peak audio levels from non-Spotify processes, and smoothly interpolate `ISimpleAudioVolume` levels.

## Setup & Usage
bash py -m pip install -r requirements.txt py fader.py   

### 2. Push to a new GitHub repository
Open PowerShell inside your `spotify-auto-fader` folder and run:

```powershell
git init
git add .
git commit -m "Initial commit: Windows Spotify background audio fader"
git branch -M main
git remote add origin https://github.com/<your-username>/spotify-auto-fader.git
git push -u origin main
