"""The video writer reports an ffmpeg that fails after the last frame."""
import shutil
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

import video_upscale_pipeline as vup
from inference_realesrgan_video import COLOR_LABEL_FILTER, Writer


def process(status):
    return subprocess.Popen(
        [sys.executable, "-c", f"import sys; sys.stdin.buffer.read(); sys.exit({status})"],
        stdin=subprocess.PIPE)


def writer(video_status, lossless_status=None):
    instance = Writer.__new__(Writer)  # the ffmpeg processes stand in for __init__'s
    instance.stream_writer = process(video_status)
    instance.lossless_writer = None if lossless_status is None else process(lossless_status)
    return instance


def test_clean_exits_close_quietly():
    writer(0, 0).close()


def test_failed_lossless_writer_is_raised_after_both_close():
    instance = writer(0, 3)
    with pytest.raises(RuntimeError, match="lossless diagnostic writer .* status 3"):
        instance.close()
    assert instance.stream_writer.returncode == 0


def test_failed_video_writer_is_raised_without_a_diagnostic():
    with pytest.raises(RuntimeError, match="video writer .* status 1"):
        writer(1).close()


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg tools required")
def test_encoded_video_carries_the_color_labels_and_their_matrix(tmp_path):
    assert COLOR_LABEL_FILTER == vup.COLOR_LABEL_FILTER
    args = SimpleNamespace(outscale=1, out_pix_fmt="yuv444p", preset="ultrafast", crf=0,
                           ffmpeg_bin="ffmpeg", lossless_output=None)
    path = tmp_path / "red.mp4"
    # Taller than 576 lines, where a guess from the size would pick BT.709.
    video = Writer(args, None, 720, 960, str(path), 30)
    red = np.zeros((720, 960, 3), np.uint8)
    red[..., 2] = 255
    for _ in range(3):
        video.write_frame(red)
    video.close()
    vup.check_output_color_tags(str(path), "writer")
    planes = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                             "-pix_fmt", "yuv444p", "-"], capture_output=True, check=True).stdout
    # Full red is Y=81 in SMPTE 170M and Y=63 in BT.709.
    assert abs(planes[0] - 81) <= 1
