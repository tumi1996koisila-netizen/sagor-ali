# AIHT Video Speed & Part Maker

Windows desktop batch tool built with Python, PySide6 and FFmpeg.

## Features
- Batch processing of all supported videos in one input folder (100+ is supported; processing is sequential).
- Custom speed from 0.25x to 8x.
- Automatic split after speed conversion.
- Progress bar, processing log and Stop button.
- Dark premium UI.
- Separate output subfolder for each source video.

## Important
- This starter version re-encodes video/audio to MP4 (H.264/AAC), so output quality and processing time depend on source and PC.
- Audio is sped/slowed along with video when the source has audio.
- Files are processed sequentially to reduce RAM usage.
- A stopped task may leave a temporary work file in the Temp folder.
- Use only videos you have the rights to process.
- For best compatibility, use FFmpeg builds that include `libx264` and `ffprobe`.

## 1. Install Python
Install Python 3.11 or 3.12 for Windows from https://www.python.org/downloads/
During setup, tick **Add Python to PATH**.

## 2. Put FFmpeg files in the project
Copy these two files into this folder:
- `ffmpeg.exe`
- `ffprobe.exe`

You can also put them in a `bin` subfolder. Both executables are required.
The uploaded ffmpeg.exe may be used if it is a genuine FFmpeg build, but you still need the matching ffprobe.exe.

## 3. Install dependencies
Open Command Prompt in this project folder and run:

```bat
py -m venv .venv
.venv\Scripts\activate
py -m pip install --upgrade pip
pip install -r requirements.txt
```

## 4. Run the app
```bat
python main.py
```

## 5. Build Windows EXE
Run:
```bat
build_exe.bat
```
The distributable folder will be:
`dist\AIHT Video Speed & Part Maker\`

Copy/share the whole folder, not only the EXE, because FFmpeg and Qt support files are included beside it.
If you prefer a single EXE, edit the build command to use `--onefile`; however, startup is slower and FFmpeg files still need to be bundled correctly.

## Troubleshooting
- **FFmpeg missing:** select both ffmpeg.exe and ffprobe.exe in the app.
- **Unknown encoder libx264:** install a full FFmpeg build that includes libx264.
- **No audio in output:** the source may not contain an audio stream.
- **Very slow processing:** video is re-encoded for reliable cuts. Try a faster preset or lower source resolution.
- **Output file already exists:** it will be overwritten. Back up existing output before processing.

## Notes
This is a working starter implementation, not a digitally signed commercial installer. Test with a few sample videos before processing a large folder.


## Build without installing Python on your PC
See `সহজে_EXE_তৈরির_নির্দেশনা.txt`. The included GitHub Actions workflow builds the Windows app in the cloud and packages FFmpeg automatically.
