# Chitransh -CraonAI- Assignment
import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path

FORMATS = (
    "mov,matroska,avi,flv,asf,mpegts,mpeg,ogg,mp3,wav,flac,aac,aiff,amr,"
    "gif,png_pipe,jpeg_pipe,webp_pipe,bmp_pipe,tiff_pipe"
)
SAFE_INPUT = ("-protocol_whitelist", "file", "-format_whitelist", FORMATS)

SEGMENT_MIN_SECONDS = 4
SEGMENT_MAX_SECONDS = 12
SILENT_BELOW_DB = -60

FRAME_INTERVAL_SECONDS = 2
SCENE_CHANGE = 0.1
MAX_FRAMES = 150


class MediaError(Exception):
    pass


@dataclass(frozen=True)
class MediaInfo:
    kind: str
    duration: float | None
    has_audio: bool


@dataclass(frozen=True)
class Piece:
    path: Path
    start: float | None
    end: float | None


async def _run(*command: str, timeout: float) -> tuple[str, str]:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(timeout):
            stdout, stderr = await process.communicate()
    except TimeoutError as error:
        raise MediaError("The file took too long to read.") from error
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0:
        raise MediaError("The file is damaged or not a supported format.")
    return stdout.decode(errors="replace"), stderr.decode(errors="replace")


async def _ffmpeg(*args: str, timeout: float = 900) -> tuple[str, str]:
    return await _run("ffmpeg", "-hide_banner", "-nostats", "-y", *args, timeout=timeout)


async def probe(path: Path) -> MediaInfo:
    stdout, _ = await _run(
        "ffprobe", "-v", "error", *SAFE_INPUT,
        "-show_format", "-show_streams", "-of", "json", str(path),
        timeout=30,
    )  # fmt: skip
    data = json.loads(stdout)
    streams = data.get("streams", [])
    video = [
        s
        for s in streams
        if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
    ]
    has_audio = any(s["codec_type"] == "audio" for s in streams)
    if not video and not has_audio:
        raise MediaError("The file has no picture or sound.")

    duration = float(data["format"].get("duration") or 0)
    is_picture = data["format"]["format_name"].endswith("_pipe")
    one_frame = bool(video) and not has_audio and video[0].get("nb_frames") == "1"
    if is_picture or one_frame:
        return MediaInfo("image", None, False)

    if duration <= 0:
        duration = await _measure_duration(path)
    return MediaInfo("video" if video else "audio", duration, has_audio)


async def _measure_duration(path: Path) -> float:
    stdout, _ = await _ffmpeg(
        *SAFE_INPUT, "-i", str(path), "-c", "copy", "-f", "null", "-progress", "pipe:1", "-",
        timeout=120,
    )  # fmt: skip
    times = re.findall(r"out_time_us=(\d+)", stdout)
    if not times or int(times[-1]) == 0:
        raise MediaError("The file has no length, so there is nothing to play.")
    return int(times[-1]) / 1_000_000


async def make_image(source: Path, folder: Path, max_size: int = 1536) -> Piece:
    target = folder / "image.jpg"
    await _ffmpeg(
        *SAFE_INPUT, "-i", str(source), "-frames:v", "1",
        "-vf", _fit(max_size), "-q:v", "3", str(target),
        timeout=60,
    )  # fmt: skip
    if not target.exists():
        raise MediaError("The picture could not be read.")
    return Piece(target, None, None)


async def cut_audio(source: Path, folder: Path, duration: float) -> list[Piece]:
    align = "aresample=16000:async=1:first_pts=0"
    _, log = await _ffmpeg(
        *SAFE_INPUT, "-i", str(source), "-map", "0:a:0",
        "-af", f"{align},silencedetect=noise=-35dB:d=0.3,volumedetect", "-f", "null", "-",
    )  # fmt: skip
    loudest = re.search(r"max_volume: (-?[\d.]+|-inf) dB", log)
    if not loudest or float(loudest[1]) < SILENT_BELOW_DB:
        return []

    starts = [float(t) for t in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(t) for t in re.findall(r"silence_end: (-?[\d.]+)", log)]
    pauses = list(zip(starts, ends, strict=False))
    cuts = choose_cuts(duration, pauses)

    split = ["-segment_times", ",".join(f"{cut:.3f}" for cut in cuts)] if cuts else []
    await _ffmpeg(
        *SAFE_INPUT, "-i", str(source), "-map", "0:a:0", "-af", align, "-ac", "1",
        "-c:a", "libmp3lame", "-b:a", "48k", "-f", "segment",
        *(split or ["-segment_time", str(duration + 60)]), str(folder / "audio%05d.mp3"),
    )  # fmt: skip
    edges = [0.0, *cuts, duration]
    paths = sorted(folder.glob("audio*.mp3"))
    return [
        Piece(path, start, end) for path, start, end in zip(paths, edges, edges[1:], strict=False)
    ]


def choose_cuts(duration: float, pauses: list[tuple[float, float]]) -> list[float]:
    cuts: list[float] = []
    position = 0.0
    while duration - position > SEGMENT_MAX_SECONDS:
        nearby = [
            (end - start, (start + end) / 2)
            for start, end in pauses
            if SEGMENT_MIN_SECONDS <= (start + end) / 2 - position <= SEGMENT_MAX_SECONDS
        ]
        position = max(nearby)[1] if nearby else position + SEGMENT_MAX_SECONDS
        cuts.append(position)
    return cuts


async def cut_frames(source: Path, folder: Path, duration: float) -> list[Piece]:
    interval = max(FRAME_INTERVAL_SECONDS, duration / (MAX_FRAMES * 0.8))
    pick = (
        f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{interval})"
        f"+gt(scene,{SCENE_CHANGE})'"
    )
    _, log = await _ffmpeg(
        *SAFE_INPUT, "-i", str(source), "-map", "0:V:0",
        "-vf", f"{pick},{_fit(1024)},showinfo", "-fps_mode", "passthrough",
        "-q:v", "4", str(folder / "frame%05d.jpg"),
    )  # fmt: skip
    times = [max(0.0, float(t)) for t in re.findall(r"pts_time:\s*(-?[\d.]+)", log)]
    paths = sorted(folder.glob("frame*.jpg"))
    if not paths or len(paths) != len(times):
        raise MediaError("The video frames could not be read.")

    frames = list(zip(paths, times, strict=True))
    if len(frames) > MAX_FRAMES:
        step = len(frames) / MAX_FRAMES
        frames = [frames[int(i * step)] for i in range(MAX_FRAMES)]
    ends = [time for _, time in frames[1:]] + [max(duration, frames[-1][1])]
    return [Piece(path, start, end) for (path, start), end in zip(frames, ends, strict=True)]


async def cut_range_frames(
    source: Path, folder: Path, start: float, end: float, count: int
) -> list[Piece]:
    length = end - start
    await _ffmpeg(
        "-ss", f"{start:.3f}", "-t", f"{length:.3f}", *SAFE_INPUT, "-i", str(source),
        "-map", "0:V:0", "-vf", f"fps={count / length:.6f}:round=up,{_fit(1536)}",
        "-frames:v", str(count), "-q:v", "3", str(folder / "look%03d.jpg"),
        timeout=60,
    )  # fmt: skip
    step = length / count
    return [
        Piece(path, start + i * step, min(end, start + (i + 1) * step))
        for i, path in enumerate(sorted(folder.glob("look*.jpg")))
    ]


async def cut_range_audio(source: Path, folder: Path, start: float, end: float) -> Piece:
    target = folder / "look.mp3"
    await _ffmpeg(
        "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", *SAFE_INPUT, "-i", str(source),
        "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(target),
        timeout=60,
    )  # fmt: skip
    return Piece(target, start, end)


def _fit(size: int) -> str:
    return (
        f"scale=w='min({size},iw)':h='min({size},ih)'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
