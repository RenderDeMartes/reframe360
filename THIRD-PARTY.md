# Included in the installer

360 Reframer itself is under the MIT licence (see LICENSE). The installer also contains these programs, models and typefaces, each under its own licence.

| Part | What for | Licence |
| --- | --- | --- |
| [FFmpeg](https://ffmpeg.org) (the program `ffmpeg.exe`, built by [gyan.dev](https://www.gyan.dev/ffmpeg/builds/)) | Writing videos, sound | GPL 3, the text is in `_internal/ffmpeg/LICENSE`, the exact version in `_internal/ffmpeg/README.txt`. Source: https://ffmpeg.org/download.html and https://github.com/FFmpeg/FFmpeg |
| [PyAV](https://github.com/PyAV-Org/PyAV) with FFmpeg's libraries, x264 and x265 | Reading videos | BSD 3-Clause, the libraries GPL. Source: https://github.com/PyAV-Org/pyav-ffmpeg |
| [D-FINE](https://github.com/Peterande/D-FINE) (model `dfine_s_obj2coco`) | Recognising people and things | Apache 2.0 |
| [VitTrack](https://github.com/opencv/opencv_zoo) (model) | Following a subject | Apache 2.0 |
| [YuNet](https://github.com/opencv/opencv_zoo) (model) | Finding faces | MIT |
| [OpenCV](https://opencv.org) | Running VitTrack and YuNet | Apache 2.0 |
| [ONNX Runtime](https://onnxruntime.ai) with DirectML | Running D-FINE on the graphics card | MIT, DirectML under [Microsoft's licence](https://www.nuget.org/packages/Microsoft.AI.DirectML/1.15.4/License) |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [CTranslate2](https://github.com/OpenNMT/CTranslate2) | Writing down what is said | MIT |
| [ModernGL](https://github.com/moderngl/moderngl) | Drawing on the graphics card | MIT |
| [NumPy](https://numpy.org), [SciPy](https://scipy.org) | Computing | BSD 3-Clause |
| [Pillow](https://python-pillow.org) | Pictures | MIT-CMU |
| [pywebview](https://pywebview.flowrl.com), [Python.NET](https://pythonnet.github.io), Microsoft's [WebView2](https://www.nuget.org/packages/Microsoft.Web.WebView2) files | The window | BSD 3-Clause, MIT, BSD 3-Clause |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | Claude's connection | MIT |
| [Python](https://www.python.org) | Everything | PSF |
| [Red Hat Display, Text and Mono](https://github.com/RedHatOfficial/RedHatFont) (typefaces) | All words and numbers in the app | SIL Open Font License 1.1, the text is in `_internal/reframe360/web/red-hat-OFL.txt` |

The licence texts are in `_internal/licences`, with a folder for each Python package. `Apache-2.0.txt` there is for D-FINE, VitTrack and tokenizers.

The speech model (Whisper "small", MIT licence) is downloaded from Hugging Face the first time speech is written down.

Because of FFmpeg, the installer as a whole may be passed on under the conditions of the GPL 3. The source code of 360 Reframer is at https://github.com/RenderDeMartes/reframe360.
