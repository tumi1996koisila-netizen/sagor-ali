import os
import sys
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog, QDoubleSpinBox, QComboBox,
    QProgressBar, QTextEdit, QGroupBox, QMessageBox, QFrame
)

APP_NAME = "AIHT Video Speed & Part Maker"
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv"}

def app_root():
    # Works both from source and from a PyInstaller one-folder/one-file build.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent

def find_binary(name):
    candidates = [
        app_root() / name,
        app_root() / "bin" / name,
        Path(sys._MEIPASS) / name if getattr(sys, "_MEIPASS", None) else None,
        Path(sys._MEIPASS) / "bin" / name if getattr(sys, "_MEIPASS", None) else None,
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    return found

def run_capture(command):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "Unknown FFmpeg error")[-3500:])
    return result.stdout.strip()

def probe_duration(ffprobe, filepath):
    out = run_capture([
        ffprobe, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(filepath)
    ])
    duration = float(out)
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("ভিডিওর duration নির্ণয় করা যায়নি।")
    return duration

def atempo_chain(speed):
    # FFmpeg atempo accepts 0.5..2.0 per filter; chain factors for wider speeds.
    factors = []
    remaining = speed
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ",".join(f"atempo={x:.8f}" for x in factors)

class BatchWorker(QThread):
    progress = Signal(int)
    log = Signal(str)
    done = Signal(bool, str)

    def __init__(self, files, output_dir, temp_dir, ffmpeg, ffprobe, speed, part_seconds):
        super().__init__()
        self.files = files
        self.output_dir = Path(output_dir)
        self.temp_dir = Path(temp_dir)
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.speed = speed
        self.part_seconds = part_seconds
        self._stop = False

    def stop(self):
        self._stop = True

    def execute_ffmpeg(self, cmd, duration, label):
        # Parse FFmpeg's machine-readable progress output.
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1
        )
        last_percent = -1
        try:
            for line in proc.stdout:
                if self._stop:
                    proc.terminate()
                    break
                line = line.strip()
                if line.startswith("out_time_ms="):
                    try:
                        seconds = int(line.split("=", 1)[1]) / 1_000_000
                        pct = max(0, min(100, int(seconds / duration * 100)))
                        if pct != last_percent:
                            self.log.emit(f"{label}: {pct}%")
                            last_percent = pct
                    except ValueError:
                        pass
                elif line.startswith("progress=") and line.endswith("end"):
                    break
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
        if self._stop:
            raise InterruptedError("ব্যবহারকারী প্রসেসিং বন্ধ করেছেন।")
        if code != 0:
            raise RuntimeError(f"FFmpeg কাজ করতে পারেনি (exit code {code})।")

    def run(self):
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            self.temp_dir.mkdir(parents=True, exist_ok=True)
            total = len(self.files)
            for index, source in enumerate(self.files):
                if self._stop:
                    raise InterruptedError("প্রসেসিং বন্ধ করা হয়েছে।")
                source = Path(source)
                self.log.emit(f"\n[{index+1}/{total}] শুরু: {source.name}")
                duration = probe_duration(self.ffprobe, source)
                sped_duration = duration / self.speed
                safe_stem = source.stem
                work_file = self.temp_dir / f"{safe_stem}_speed_work.mp4"
                # Speed up/slow down video and audio into a temporary MP4.
                video_filter = f"setpts=PTS/{self.speed:.8f}"
                audio_filter = atempo_chain(self.speed)
                cmd = [
                    self.ffmpeg, "-y", "-i", str(source),
                    "-filter:v", video_filter, "-filter:a", audio_filter,
                    "-map", "0:v:0", "-map", "0:a?",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", "-progress", "pipe:1", "-nostats",
                    str(work_file)
                ]
                self.execute_ffmpeg(cmd, sped_duration, f"Speed {source.name}")
                actual_duration = probe_duration(self.ffprobe, work_file)
                part_count = max(1, math.ceil(actual_duration / self.part_seconds))
                self.log.emit(f"ভিডিও প্রস্তুত: {actual_duration:.1f} সেকেন্ড | মোট {part_count}টি পার্ট")
                for part_index in range(part_count):
                    if self._stop:
                        raise InterruptedError("প্রসেসিং বন্ধ করা হয়েছে।")
                    start = part_index * self.part_seconds
                    length = min(self.part_seconds, max(0.01, actual_duration - start))
                    out_dir = self.output_dir / safe_stem
                    out_dir.mkdir(parents=True, exist_ok=True)
                    output = out_dir / f"{safe_stem}_part_{part_index+1:03d}.mp4"
                    split_cmd = [
                        self.ffmpeg, "-y", "-ss", f"{start:.3f}", "-i", str(work_file),
                        "-t", f"{length:.3f}", "-map", "0:v:0", "-map", "0:a?",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", "-progress", "pipe:1", "-nostats",
                        str(output)
                    ]
                    self.execute_ffmpeg(split_cmd, length, f"Part {part_index+1}/{part_count}")
                    self.log.emit(f"সেভ হয়েছে: {output}")
                try:
                    work_file.unlink(missing_ok=True)
                except Exception:
                    pass
                self.progress.emit(int((index + 1) / total * 100))
            self.done.emit(True, "সব ভিডিও সফলভাবে প্রসেস হয়েছে।")
        except InterruptedError as e:
            self.done.emit(False, str(e))
        except Exception as e:
            self.done.emit(False, f"ত্রুটি: {e}")

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 850)
        self.worker = None
        self.input_path = str(app_root() / "Input")
        self.output_path = str(app_root() / "Output")
        self.temp_path = str(app_root() / "Temp")
        for folder in ("Input", "Output", "Temp"):
            (app_root() / folder).mkdir(parents=True, exist_ok=True)
        self.files = []
        self.build_ui()
        self.input_edit.setText(self.input_path)
        self.setStyleSheet(self.stylesheet())
        self.refresh_tools()

    def stylesheet(self):
        return """
        QWidget { background:#0b1220; color:#e8edf7; font-family:'Segoe UI'; font-size:10pt; }
        QMainWindow { background:#080e19; }
        QGroupBox { border:1px solid #51472c; border-radius:10px; margin-top:14px; padding:14px 10px 10px 10px; color:#e9c75b; font-weight:600; }
        QGroupBox::title { subcontrol-origin:margin; left:14px; padding:0 7px; }
        QLineEdit, QDoubleSpinBox, QComboBox { background:#202a3a; border:1px solid #596274; border-radius:7px; padding:8px; color:#fff; min-height:22px; }
        QPushButton { background:#202a3a; border:1px solid #8c7840; border-radius:8px; padding:9px 14px; color:#f5e6b0; }
        QPushButton:hover { background:#344158; }
        QPushButton:disabled { color:#788294; border-color:#394354; }
        QPushButton#start { background:#07543f; border:1px solid #1da879; font-weight:700; }
        QPushButton#stop { background:#34312a; border:1px solid #9a8547; }
        QProgressBar { border:1px solid #5c543c; border-radius:7px; text-align:center; background:#202a3a; height:20px; }
        QProgressBar::chunk { background:#10a875; border-radius:6px; }
        QTextEdit { background:#060b14; border:1px solid #39465b; border-radius:8px; color:#b9c8dd; padding:8px; }
        QLabel#brand { color:#e8c34f; font-size:22pt; font-weight:800; }
        QLabel#sub { color:#aebbd0; }
        """
    def build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setSpacing(12)
        header = QHBoxLayout()
        brand_col = QVBoxLayout()
        title = QLabel("⚡ AIHT Video Speed & Part Maker")
        title.setObjectName("brand")
        sub = QLabel("Batch video speed control & automatic splitting — AIHT Automation")
        sub.setObjectName("sub")
        brand_col.addWidget(title)
        brand_col.addWidget(sub)
        header.addLayout(brand_col)
        header.addStretch()
        info = QLabel("AIHT AUTOMATION\nWindows Desktop Edition")
        info.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        info.setStyleSheet("color:#e8c34f;font-weight:600;")
        header.addWidget(info)
        layout.addLayout(header)

        paths = QGroupBox("📁  Paths")
        grid = QGridLayout(paths)
        self.input_edit = QLineEdit()
        self.output_edit = QLineEdit(self.output_path)
        self.temp_edit = QLineEdit(self.temp_path)
        self.ffmpeg_edit = QLineEdit()
        self.ffprobe_edit = QLineEdit()
        self.add_path_row(grid, 0, "Input Folder", self.input_edit, self.choose_input)
        self.add_path_row(grid, 1, "Output Folder", self.output_edit, self.choose_output)
        self.add_path_row(grid, 2, "Temp Folder", self.temp_edit, self.choose_temp)
        self.add_path_row(grid, 3, "ffmpeg.exe", self.ffmpeg_edit, self.choose_ffmpeg)
        self.add_path_row(grid, 4, "ffprobe.exe", self.ffprobe_edit, self.choose_ffprobe)
        layout.addWidget(paths)

        settings = QGroupBox("⚙  Settings")
        sgrid = QGridLayout(settings)
        sgrid.addWidget(QLabel("Speed Multiplier"), 0, 0)
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 8.0)
        self.speed.setSingleStep(0.25)
        self.speed.setValue(1.25)
        self.speed.setSuffix("x")
        self.speed.setDecimals(2)
        sgrid.addWidget(self.speed, 0, 1)
        speed_row = QHBoxLayout()
        for value in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]:
            b = QPushButton(f"{value}x")
            b.clicked.connect(lambda checked=False, v=value: self.speed.setValue(v))
            speed_row.addWidget(b)
        sgrid.addLayout(speed_row, 1, 0, 1, 2)

        sgrid.addWidget(QLabel("Part Duration"), 2, 0)
        self.part = QComboBox()
        self.part.setEditable(True)
        self.part.addItems(["30 seconds", "1 minute", "2 minutes", "5 minutes", "10 minutes", "30 minutes"])
        self.part.setCurrentText("1 minute")
        sgrid.addWidget(self.part, 2, 1)
        hint = QLabel("Custom duration লিখতে পারেন: যেমন 45 seconds / 3 minutes")
        hint.setStyleSheet("color:#9eabc0;")
        sgrid.addWidget(hint, 3, 0, 1, 2)
        layout.addWidget(settings)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("▶  Start Processing")
        self.start_btn.setObjectName("start")
        self.start_btn.clicked.connect(self.start_processing)
        self.stop_btn = QPushButton("■  Stop")
        self.stop_btn.setObjectName("stop")
        self.stop_btn.clicked.connect(self.stop_processing)
        self.stop_btn.setEnabled(False)
        actions.addWidget(self.start_btn)
        actions.addWidget(self.stop_btn)
        layout.addLayout(actions)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Processing log এখানে দেখা যাবে...")
        layout.addWidget(self.log, 1)
        footer = QLabel("Developed by AIHT Automation  |  Keep this window open during processing")
        footer.setStyleSheet("color:#8190a8;")
        layout.addWidget(footer)

    def add_path_row(self, grid, row, label, edit, callback):
        grid.addWidget(QLabel(label), row, 0)
        grid.addWidget(edit, row, 1)
        btn = QPushButton("Browse")
        btn.clicked.connect(callback)
        grid.addWidget(btn, row, 2)

    def choose_input(self):
        path = QFileDialog.getExistingDirectory(self, "Select Input Folder")
        if path:
            self.input_path = path
            self.input_edit.setText(path)

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if path: self.output_edit.setText(path)

    def choose_temp(self):
        path = QFileDialog.getExistingDirectory(self, "Select Temp Folder")
        if path: self.temp_edit.setText(path)

    def choose_ffmpeg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select ffmpeg.exe", "", "Executable (*.exe)")
        if path: self.ffmpeg_edit.setText(path)

    def choose_ffprobe(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select ffprobe.exe", "", "Executable (*.exe)")
        if path: self.ffprobe_edit.setText(path)

    def refresh_tools(self):
        ffmpeg = find_binary("ffmpeg.exe")
        ffprobe = find_binary("ffprobe.exe")
        if ffmpeg: self.ffmpeg_edit.setText(ffmpeg)
        if ffprobe: self.ffprobe_edit.setText(ffprobe)

    def duration_seconds(self):
        text = self.part.currentText().strip().lower()
        presets = {
            "30 seconds": 30, "1 minute": 60, "2 minutes": 120,
            "5 minutes": 300, "10 minutes": 600, "30 minutes": 1800
        }
        if text in presets: return presets[text]
        import re
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(s|sec|seconds?|m|min|minutes?)\s*", text)
        if not match:
            raise ValueError("Part Duration: 30 seconds, 1 minute অথবা 45 seconds-এর মতো লিখুন।")
        value = float(match.group(1))
        if value <= 0: raise ValueError("Part Duration শূন্যের বেশি হতে হবে।")
        return value * (60 if match.group(2).startswith("m") else 1)

    def start_processing(self):
        if self.worker and self.worker.isRunning():
            return
        input_dir = self.input_edit.text().strip()
        output_dir = self.output_edit.text().strip()
        temp_dir = self.temp_edit.text().strip()
        ffmpeg = self.ffmpeg_edit.text().strip() or find_binary("ffmpeg.exe")
        ffprobe = self.ffprobe_edit.text().strip() or find_binary("ffprobe.exe")
        if not input_dir or not Path(input_dir).is_dir():
            QMessageBox.warning(self, "Input Folder", "একটি সঠিক Input Folder নির্বাচন করুন।")
            return
        if not ffmpeg or not Path(ffmpeg).is_file() or not ffprobe or not Path(ffprobe).is_file():
            QMessageBox.warning(self, "FFmpeg Missing", "ffmpeg.exe এবং ffprobe.exe নির্বাচন করুন। দুটিই প্রয়োজন।")
            return
        self.files = sorted([p for p in Path(input_dir).iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS])
        if not self.files:
            QMessageBox.information(self, "No Videos", "Input Folder-এ কোনো supported video পাওয়া যায়নি।")
            return
        try:
            part_seconds = self.duration_seconds()
        except ValueError as e:
            QMessageBox.warning(self, "Invalid Duration", str(e))
            return
        self.log.clear()
        self.progress.setValue(0)
        self.log.append(f"মোট {len(self.files)}টি ভিডিও পাওয়া গেছে।")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.worker = BatchWorker(
            self.files, output_dir, temp_dir, ffmpeg, ffprobe,
            self.speed.value(), part_seconds
        )
        self.worker.progress.connect(self.progress.setValue)
        self.worker.log.connect(self.log.append)
        self.worker.done.connect(self.processing_done)
        self.worker.start()

    def stop_processing(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.log.append("Stop request পাঠানো হয়েছে...")

    def processing_done(self, success, message):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.log.append("\n" + message)
        if success:
            self.progress.setValue(100)
            QMessageBox.information(self, "Completed", message)
        else:
            QMessageBox.warning(self, "Stopped / Error", message)

def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setFont(QFont("Segoe UI", 10))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
