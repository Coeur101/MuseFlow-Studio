"""本地抽帧近重复检查，仅判断视觉近似，不预测平台审核。"""
from functools import lru_cache
from pathlib import Path
import subprocess

from .video_ops import probe_video, summarize_video

SAMPLES = 12
FRAME_SIZE = 16 * 16 * 3


@lru_cache(maxsize=256)
def _samples(path: Path, mtime_ns: int, size: int) -> tuple[bytes, ...]:
    # 时间与文件大小参与缓存键，重生成覆盖原路径时重新取样。
    duration = summarize_video(probe_video(path))["duration"]
    if duration <= 0:
        raise ValueError("无法读取视频时长")
    proc = subprocess.run([
        "ffmpeg", "-v", "error", "-i", str(path), "-an",
        "-vf", f"fps={SAMPLES / duration},scale=16:16:flags=area",
        "-frames:v", str(SAMPLES), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ], capture_output=True, timeout=60, check=True)
    if len(proc.stdout) < FRAME_SIZE * (SAMPLES - 1):
        raise ValueError("查重采样帧数不足")
    return tuple(proc.stdout[i:i + FRAME_SIZE] for i in range(0, len(proc.stdout), FRAME_SIZE))


def sample(path: Path) -> tuple[bytes, ...]:
    stat = path.stat()
    return _samples(path, stat.st_mtime_ns, stat.st_size)


def check_similarity(video: Path, reference: str, history: list[str]) -> dict:
    frames = sample(video)
    result = {"checked": 0, "skipped": 0, "duplicate": False, "matched": 0, "source": ""}
    seen = set()
    for idx, name in enumerate([reference, *history]):
        if not name:
            continue
        path = Path(name).resolve()
        if path in seen or (idx and path == video.resolve()):
            continue
        seen.add(path)
        try:
            other = sample(path)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if not idx:
                raise RuntimeError("原片查重失败，请检查参考视频") from exc
            result["skipped"] += 1
            continue
        # 相同相对时间的低分辨率 RGB 平均绝对误差，允许轻微压缩差异。
        matched = sum(sum(abs(x - y) for x, y in zip(a, b)) <= 8 * FRAME_SIZE
                      for a, b in zip(frames, other))
        result["checked"] += 1
        if matched > result["matched"]:
            result.update(matched=matched, source="原片" if not idx else "历史视频", filename=path.name)
        if matched >= 10:
            result["duplicate"] = True
            break
    return result
