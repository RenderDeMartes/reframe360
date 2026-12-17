# reframe360

Give Claude your 360 video and get a flat one back. Claude listens to what you say, looks around the whole sphere, decides where the camera should point, and exports a 1080p MP4. If you talk about a building, it finds the building and swings to it. When you go back to talking, it comes back to you.

Reads Insta360 `.insv` files directly. You do not need to export anything first. 360 photos (`.insp`) work too: they become a 15-second clip with a moving camera.

## What you need

- Windows with a graphics card that supports OpenGL 3.3 (an NVIDIA card also speeds up the export)
- [FFmpeg](https://ffmpeg.org): `winget install Gyan.FFmpeg`
- [Claude Code](https://claude.com/claude-code), signed in. Edits use your own Claude plan.

## Use it

Build `reframe360.exe` once with `powershell -ExecutionPolicy Bypass -File build.ps1` (needs Python 3.10 or newer), then double-click it.

1. Press **Choose folder** and pick the one that has your `.insv` videos or `.insp` photos.
2. Click the clips you want, add notes if you want ("show the castle when I mention it"), and press **Reframe with Claude**.
3. The result lands in a `reframe360` folder next to your clips. Originals are never changed.

Keep the `.lrv` files next to the `.insv` files: they make it faster for Claude to look around.

### From the command line

```
reframe360 auto clip.insv --notes "keep me on the left" --language es
reframe360 export clip.insv --size 3840x2160 --mbps 80
reframe360 export clip.insv --codec hevc --fps 30
```

### From a Claude chat

Add it as an MCP server, then ask for the edit in your own words:

```
claude mcp add reframe360 -- "C:\path\to\reframe360.exe" mcp
```

## The edit plan

Claude writes `reframe360/<clip>/plan.json`. You can change it by hand and press **Export again**.

| Key | Meaning |
| --- | --- |
| `start` | second the shot begins |
| `aim` | `me` follows whoever holds the stick; `world` stays on a place |
| `yaw`, `pitch` | degrees, right and up |
| `fov`, `distance` | same values and look as in Insta360 Studio |
| `to` | where a slow pan or zoom ends |
| `transition` | seconds to swing in, `0` for a cut |

## How it works

- Lens calibration, gyro data and rolling-shutter timing are read from the metadata in the `.insv` file.
- A shader maps both fisheye images to the flat view, with horizon lock and rolling-shutter correction per sensor row.
- Speech is transcribed on your computer with faster-whisper. The transcript and the still pictures Claude asks for are sent to Claude; the video file is not.

## Limits

- Tested with the Insta360 X4 at 5.7K. Other models may store their data differently.
- The two lenses are joined with a simple blend. Things very close to the camera can show a seam at the side where Insta360 Studio's AI stitching would hide it.
- Claude places the camera from still pictures. Fast subjects are not tracked frame by frame.

## Development

```
pip install -e . pytest
pytest
```

Not affiliated with Insta360 or Anthropic. MIT license.
