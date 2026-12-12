"""Decode local video and optional local ASR. No remote video or model downloads."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory


def executable(name):
    resolved = shutil.which(str(name))
    if not resolved:
        raise ValueError(f"Cannot find {name}. Install FFmpeg or pass the executable path with --ffmpeg/--ffprobe.")
    return resolved


def duration(video: Path, ffmpeg, ffprobe=None):
    probe = executable(ffprobe) if ffprobe else shutil.which("ffprobe")
    if probe:
        output = subprocess.check_output([probe, "-v", "error", "-show_entries", "format=duration",
                                          "-of", "json", str(video.resolve())], timeout=60)
        seconds = float(json.loads(output)["format"]["duration"])
    else:
        # The regular FFmpeg banner reports duration to the nearest hundredth.
        result = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-i", str(video.resolve())],
                                capture_output=True, timeout=60)
        stamp = re.search(rb"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
        if not stamp:
            raise ValueError("Cannot read duration. Install ffprobe for this input.")
        h, m, s = map(float, stamp.groups())
        seconds = h * 3600 + m * 60 + s
    if not (math.isfinite(seconds) and seconds > 0):
        raise ValueError("Invalid video duration")
    return seconds


def sampling(seconds, adaptive=True):
    if adaptive and seconds > 600:
        edges = [i * seconds / 10 for i in range(10)] + [seconds]
        return 600 / seconds, list(zip(edges, edges[1:]))
    chunks = [(float(t), min(t + 60.0, seconds)) for t in range(0, math.ceil(seconds), 60)]
    if len(chunks) > 1 and chunks[-1][1] - chunks[-1][0] < 5:
        chunks[-2:] = [(chunks[-2][0], seconds)]
    return 1.0, chunks


def sample_frames(video, directory, ffmpeg, start, end, fps, side, prefix="R"):
    """Use FFmpeg frame presentation times, retaining the last frame of the interval."""
    directory.mkdir(parents=True, exist_ok=True)
    graph = (f"setpts=PTS-STARTPTS,scale={side}:{side}:force_original_aspect_ratio=decrease,"
             f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{1/fps:.12g})"
             f"+gte(t,{max(0, end-start-1):.6f})',showinfo")
    with TemporaryDirectory(dir=directory) as scratch:
        result = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-threads", "1",
                                 "-ss", str(start), "-t", str(end - start), "-i", str(video.resolve()),
                                 "-map", "0:v:0", "-an", "-vf", graph, "-fps_mode", "vfr", "-q:v", "3",
                                 "-threads", "1", str(Path(scratch) / "F%07d.jpg")],
                                capture_output=True, timeout=max(300, int((end - start) * 2)))
        if result.returncode:
            raise ValueError("FFmpeg frame decoding failed. Check video track and FFmpeg version.")
        times = [float(x) for x in re.findall(rb"\bn:\s*\d+\s+pts:\s*[-0-9]+\s+pts_time:([-+.0-9eE]+)",
                                               result.stderr)]
        paths = sorted(Path(scratch).glob("F*.jpg"))
        if not times or len(times) != len(paths):
            raise ValueError("Frame files and timestamps do not match")
        selected = [0]
        for i, t in enumerate(times[1:], 1):
            if t - times[selected[-1]] >= 1 / fps - 1e-5:
                selected.append(i)
        if selected[-1] != len(times) - 1:
            selected.append(len(times) - 1)
        frames = {}
        for j, i in enumerate(selected, 1):
            frame_id = f"{prefix}{j}"
            paths[i].replace(directory / f"{frame_id}.jpg")
            frames[frame_id] = round(start + times[i], 6)
    return frames


def transcribe(video, model, seconds):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise ValueError("Install faster-whisper or supply --transcript") from exc
    asr = WhisperModel(str(model), device="cpu", compute_type="int8", cpu_threads=3, local_files_only=True)
    segments, _ = asr.transcribe(str(video), language="ko", beam_size=1, vad_filter=True,
                                 condition_on_previous_text=False)
    result = {}
    for segment in segments:
        if segment.text.strip() and segment.no_speech_prob < .8:
            result[f"T{len(result)+1}"] = [max(0.0, round(segment.start, 3)),
                                            min(seconds, round(segment.end, 3)), segment.text.strip()]
    return result


def checked_transcript(entries, seconds):
    if not isinstance(entries, dict):
        raise ValueError('Transcript needs {"T1":[start_sec,end_sec,text],...}')
    for key, row in entries.items():
        if (not re.fullmatch(r"T[0-9]+", key) or not isinstance(row, list) or len(row) != 3
                or any(type(t) not in (int, float) or not math.isfinite(t) for t in row[:2])
                or not 0 <= row[0] <= row[1] <= seconds or not isinstance(row[2], str)
                or not row[2].strip()):
            raise ValueError("Invalid transcript ID, time or text")
    return entries
