<picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/360-reframer-logo-white.svg">
  <img src="brand/360-reframer-logo-black.svg" width="380" alt="360 Reframer">
</picture>

# Film everything. Point the camera later.

A 360 camera keeps the whole scene. 360 Reframer turns it into the shot you wish you had framed. It opens the raw files of an Insta360 camera, stitches both lenses without a visible join, and makes normal video out of them: you choose where to look, or the app follows people, edits the clip on its own, or lets Claude do it.

It runs on your own computer. Your original files are never changed.

## What it does

- **Opens `.insv` and `.insp` files as they come from the camera.** No export from another program first. Finished 360 videos and photos (2:1) from any other camera work too.
- **A join you do not see.** The app measures how far away things are all the way round the join and lines both lenses up there, so nothing shows twice. The cut itself moves to where it is least visible.
- **A real 360 studio.** Look around by dragging and set a view. Right-click to add keyframes, and the camera moves from one view to the next. Add tiny planets and tunnels, change speed, leave parts out, balance the colours. The preview uses the same picture engine as the export, so what you see is what you get.
- **Tracking.** The app finds the people in a clip and knows who holds the camera. Click on anybody, or on a car, a dog or a sign, and the view follows.
- **Automatic edits.** One button gives you a finished vlog, a calm version, or a short with the best moments, in 16:9, 9:16 or any other shape. Works on many clips at once.
- **Claude as your editor.** Write what you want in your own words. Claude listens to what is said, looks around the sphere, and leaves you an edit that you can still change by hand.
- **Exports** up to 4K as H.264 or HEVC, the whole sphere as a 360 video for YouTube, pictures in full quality, and subtitles.

## Install

Download the installer from the [latest release](https://github.com/RenderDeMartes/reframe360/releases/latest) and run it. It needs no administrator rights and brings everything along.

Windows may warn about an unknown publisher, because the installer is not signed. Choose **More info**, then **Run anyway**.

You need Windows 10 or 11 and a graphics card with OpenGL 3.3. An NVIDIA, AMD or Intel card with a video encoder makes exports faster.

The first time the app writes down what is said in a clip, it fetches a speech model (480 MB). After that it works without the internet, except for Claude.

## Start

1. Press **Open folder** and choose the folder with your clips. Keep the `.lrv` files next to the `.insv` files: they make looking around faster.
2. Open a clip. The app gets it ready in the background: it lines up both lenses, finds people and listens to what is said.
3. Press **Auto edit**, or drag in the picture and press **Enter** to use that view. Press **?** for all keys.
4. To move the camera, go to another moment, turn the picture, right-click it and choose **Add keyframe here**. Keyframes are the diamonds in the timeline: drag them in time, or right-click one to remove it.
5. Press **Export**. The video is saved in a folder `reframe360` next to your clips.

## With Claude

**In the app.** The tab *Claude* in the studio uses [Claude Code](https://claude.com/claude-code) on your computer, with your own Claude plan.

**From any Claude conversation.** Press **Connect Claude** in the app, then **Connect**. From then on Claude Code knows 360 Reframer, in a terminal and in the Code tab of the Claude app. The same window shows what to copy for other programs. By hand it is one line:

```
claude mcp add --scope user reframe360 -- "C:\...\360 Reframer\reframe360.exe" mcp
```

Then ask: "Open the clip where we walk along the lake, follow the person in the red jacket and make a vertical video." If the app is open, you can watch the edit change.

Claude gets the transcript and the still pictures it asks for. The video itself stays on your computer.

**From your own programs.** Everything the app does is also an HTTP API on this computer. **Connect Claude** shows the address and where to find the key; `GET /api` lists every action.

## Command line

`reframe360.exe` in the program folder does the same without a window:

```
reframe360 auto clip.insv --style highlights --aspect 9:16 --seconds 30
reframe360 claude clip.insv --notes "show the castle when I mention it"
reframe360 export clip.insv --size 1440 --codec hevc
reframe360 export clip.insv --360 --size 2880
```

`reframe360 <command> --help` lists the options.

## The edit plan

Every edit is a small file, `reframe360/<clip>/plan.json`. The studio, Claude and you can all change it.

| Key | Meaning |
| --- | --- |
| `start` | Second the shot begins |
| `aim` | `me` turns with whoever holds the stick, `world` stays on a place, `track` follows a subject (`track` names it) |
| `yaw`, `pitch`, `roll` | Degrees: right, up, clockwise |
| `fov` | Degrees from the top to the bottom of the picture |
| `distance` | `0` is a plain lens, `0.8` the usual 360 look, `1` with `pitch` -90 a tiny planet |
| `straight` | `1` keeps vertical lines straight, for buildings and rooms, `0` keeps the curved look |
| `to`, `keys` | Where a slow move ends, or the keyframes the camera goes through |
| `transition` | Seconds to swing in, `0` for a cut. `goes_on`, after a cut in the middle of a swing: `true` if the swing goes on in this shot |
| `speed`, `skip` | Faster or slower, or left out |

Next to `shots`, a plan can have `aspect` (like `9:16`) and `look` (the colours).

## How it works

- The lens data, gyro and shutter timing come from the file itself. The app then measures the camera's own small errors once, from your footage, and keeps the correction for all clips of that camera.
- For the join, both lenses are compared all the way round, in several moments every second. That gives the distance of everything near the join. The pictures are bent to meet there, their brightness and colour are matched, stray light that only one lens catches is evened out, and the cut takes the path with the smallest difference.
- One shader does the horizon lock, the rolling shutter and the view. It draws both the preview in the page and the export.
- D-FINE recognises people and things, VitTrack follows them, YuNet finds faces, and Whisper writes down the speech. All of them run on your computer.

## Limits

- Tested with the Insta360 X4 at 5.7K. Other cameras may store their data differently.
- Where something very close covers something far away exactly at the join, each lens sees a different background. The cut goes around such places when it can.
- Something that is hidden for a long time may have to be clicked again to be followed.
- Windows only for now.

## Development

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt pytest
venv\Scripts\python -m reframe360
venv\Scripts\python -m pytest
```

`powershell -ExecutionPolicy Bypass -File build.ps1` runs the tests and builds the program and the installer into `dist` (the installer needs [Inno Setup](https://jrsoftware.org/isinfo.php) 6.7 or newer). You need Python 3.12 or newer, and [FFmpeg](https://ffmpeg.org) on the PATH (`winget install Gyan.FFmpeg`); the build takes FFmpeg along.

The tests film a painted ball with a made-up camera, so the join can be checked against a world that is known exactly.

| Where | What |
| --- | --- |
| `clip.py`, `insv.py`, `imu.py`, `lens.py`, `media.py` | Reading clips: files, gyro, lenses, pictures |
| `calibrate.py`, `stitch.py` | The camera's errors, the join |
| `gpu.py`, `look.py`, `web/sphere.glsl` | Drawing views |
| `detect.py`, `track.py`, `attention.py` | People and things, following, where to look |
| `plan.py`, `edit.py`, `auto.py` | The edit plan, changing it, automatic edits |
| `render.py`, `sound.py`, `speech.py`, `spherical.py` | Export, sound, speech, the 360 tag |
| `studio.py`, `server.py`, `jobs.py`, `library.py`, `web/` | The app: actions, web server, background work, clips, page |
| `mcp_server.py`, `guide.py`, `claude.py`, `talk.py` | Claude: tools, instructions, the Claude tab, talking to the running app |
| `packaging/`, `build.ps1` | Program folder and installer |
| `brand/` | The logo for light and dark pages |

MIT licence. The installer contains other programs, models and typefaces, listed in [THIRD-PARTY.md](THIRD-PARTY.md). Not affiliated with Insta360 or Anthropic.
