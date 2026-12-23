"""Is a lossless file really lossless? The maths, run as a helper of its own (``python -m codetta.core.spectrum``).

A FLAC made from an MP3 or an AAC plays fine and says "lossless", but the lossy step leaves marks:

- **A cliff.** Encoders throw away the highest sounds, so the spectrum stops dead at one height (about 16 kHz
  for an MP3 at 128 kbps, 19 at 256, 20 at 320), where a recording fades out by itself. ``cliff()`` averages
  the louder half of the song and finds the steepest drop.
- **A grid.** AAC keeps the high sounds, but works in blocks of 1024 samples and rounds what's in them. Cut the
  song into the same blocks at the same place and that rounding shows, as many values near zero; one sample to
  either side and it's gone. ``grid()`` tries all 1024 places and says how far the best one stands out.

Neither is proof. A producer can put an MP3 beat in a real master, and a master can be cut off on purpose, so
``core/sourcecheck.py`` turns the numbers into careful words.

It's a separate program because it needs numpy: Codetta itself never loads it, and the memory it takes
(about 150 MB) goes back when a song is done. Prints one line of JSON, or writes a picture.
"""

from __future__ import annotations

import io
import json
import subprocess  # nosec B404: runs only ffmpeg, never a shell
import sys

import numpy as np

from codetta.core.loudness import INPUT_LIMITS

SECONDS = 300  # of the song looked at: plenty, and it keeps a two-hour mix from filling the memory
N, M, H = 2048, 1024, 512  # a window, an AAC block, half a block
MOMENTS = 240  # windows averaged for the cliff
FRAMES = 24  # loud blocks looked at for the grid
SHORT = 10  # seconds: less than this says nothing
QUIET = -20.0  # dB in the middle of the spectrum: under this there's nothing to judge


def decode(ffmpeg: str, path: str, rate: int, seconds: int = SECONDS) -> np.ndarray:
    """The song as 16-bit stereo, (n, 2)."""
    p = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-v", "error", *INPUT_LIMITS, "-i", path, "-map", "0:a:0",
                        "-t", str(seconds), "-ac", "2", "-ar", str(rate), "-c:a", "pcm_s16le", "-f", "s16le", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=600, check=False)
    return np.frombuffer(p.stdout[:len(p.stdout) // 4 * 4], "<i2").reshape(-1, 2)


def base_rate(rate: int) -> int:
    """The rate to judge at: the song's own, or halved until it's CD-like (nothing lossy hides above that)."""
    while rate > 50000:
        rate //= 2
    return rate if rate >= 32000 else 44100


def windows(sound: np.ndarray, count: int) -> np.ndarray:
    """``count`` windows spread over the song: their power, (count, N/2)."""
    starts = np.linspace(0, len(sound) - N, count).astype(int)
    shape = np.hanning(N).astype("f4")
    out = np.empty((count, N // 2), "f4")
    for i in range(0, count, 64):
        cut = np.stack([sound[s:s + N] for s in starts[i:i + 64]]).astype("f4").mean(-1) / 32768
        out[i:i + 64] = np.abs(np.fft.rfft(cut * shape, axis=1)[:, :N // 2]) ** 2
    return out


def db(power):
    return 10 * np.log10(power + 1e-14)


def cliff(sound: np.ndarray, rate: int) -> dict:
    """The steepest drop above 13 kHz, as [dB, Hz], in the average of the loud moments and in their median (a few
    clicks fill in the average; a beat with bright hits fools the median). ``level`` is the middle of the spectrum."""
    power = windows(sound, MOMENTS)
    loud = power[np.argsort(-power[:, 100:700].sum(1))[:MOMENTS // 2]]  # quiet moments have no highs to miss
    hz, mean = rate / N, db(loud.mean(0))

    def band(line: np.ndarray, lo: float, hi: float) -> float:
        return float(line[int(lo / hz):max(int(hi / hz), int(lo / hz) + 1)].mean())

    cliffs = []
    for line in (mean, db(np.median(loud, 0))):
        drop, at = max((band(line, f - 600, f - 50) - band(line, f + 250, f + 800), f)
                       for f in range(13000, int(min(rate / 2 - 850, 21400)), 50))
        cliffs.append([round(drop, 1), at])
    return {"cliffs": cliffs, "level": round(band(mean, 1000, 5000), 1)}


_SINE = np.sin(np.pi * (np.arange(N) + 0.5) / N).astype("f4")
_K = np.cumsum(np.kaiser(M + 1, np.pi * 4))
_KBD = np.sqrt(np.concatenate([_K[:-1] / _K[-1], (_K[:-1] / _K[-1])[::-1]])).astype("f4")
_BEFORE = np.exp(-1j * np.pi * (4 * np.arange(H) + 1) / (4 * M)).astype("c8")
_AFTER = np.exp(-1j * np.pi * np.arange(H) / M).astype("c8")


def mdct(x: np.ndarray) -> np.ndarray:
    """AAC's own transform (2048 windowed samples to 1024 values), through one 512-point FFT."""
    a, b, c, d = x[..., :H], x[..., H:M], x[..., M:M + H], x[..., M + H:]
    u = np.concatenate([-c[..., ::-1] - d, a - b[..., ::-1]], -1)
    y = np.fft.fft((u[..., ::2] + 1j * u[..., ::-1][..., ::2]).astype("c8") * _BEFORE) * _AFTER
    out = np.empty(u.shape, "f4")
    out[..., ::2] = y.real
    out[..., ::-1][..., ::2] = -y.imag
    return out


def grid(sound: np.ndarray, rate: int) -> dict:
    """How far the best of the 1024 places stands out (``peak``), and the ninth best (``crowd``): a real grid is
    one sharp place, where music with a steady pulse only gives a gentle hump of many."""
    size = len(sound)
    if size < N * 40:
        return {"peak": 0.0, "crowd": 0.0}
    loud = np.add.reduceat(np.abs(sound[:, 0].astype("i4") + sound[:, 1]), np.arange(0, size - size % M, M))
    order = np.argsort(-loud[4:-8]) + 4
    half = max(FRAMES, len(order) // 2)
    starts = np.sort(order[:half][::max(1, half // FRAMES)][:FRAMES]) * M
    cut = np.stack([sound[s:s + N + M] for s in starts]).astype("f4")
    lo, hi = int(5000 / (rate / 2) * M), int(15000 / (rate / 2) * M)
    best = (0.0, 0.0)
    # AAC stores left and right, or their middle and side: whichever it did is where the grid shows (right says no more than left).
    for channel in (cut[..., 0], cut.mean(-1), (cut[..., 0] - cut[..., 1]) / 2):
        if np.sqrt((channel ** 2).mean()) < 5:
            continue
        slides = np.lib.stride_tricks.sliding_window_view(channel, N, axis=1)[:, :M]
        for shape in (_SINE, _KBD):  # the two window shapes AAC has
            r = np.concatenate([np.log2(np.abs(mdct(slides[:, i:i + 32] * shape)[..., lo:hi]) + 8).mean((0, 2))
                                for i in range(0, M, 32)])
            mid = np.median(r)
            spread = np.median(np.abs(r - mid)) * 1.4826 + 1e-9
            peak = float((mid - r.min()) / spread)
            if peak > best[0]:
                best = (peak, float((mid - np.partition(r, 8)[8]) / spread))
    return {"peak": round(best[0], 1), "crowd": round(best[1], 1)}


def measure(ffmpeg: str, path: str, rate: int) -> dict:
    at = base_rate(rate)
    sound = decode(ffmpeg, path, at)
    if len(sound) < at * SHORT:
        return {"unsure": "short" if len(sound) else "unreadable"}
    found = cliff(sound, at)
    if found["level"] < QUIET:
        return {"unsure": "quiet"}
    return found | grid(sound, at)


# Dark to bright, like the pictures other audio programs draw.
_STOPS = np.array([(10, 8, 24), (74, 24, 98), (176, 52, 102), (244, 124, 84), (253, 232, 170)], "f4")


def picture(ffmpeg: str, path: str, rate: int, width: int = 1200, height: int = 480) -> bytes:
    """The song's spectrum over time as a WebP: low sounds at the bottom, up to half the file's own rate."""
    from PIL import Image

    sound = decode(ffmpeg, path, min(rate, 192000), 600)
    if len(sound) < N * 2:
        raise ValueError("no sound")
    level = np.clip((db(windows(sound, width)) + 62) / 92, 0, 1).T[::-1]
    steps = np.linspace(0, 1, len(_STOPS))
    rgb = np.stack([np.interp(level, steps, _STOPS[:, i]) for i in range(3)], -1).astype("u1")
    out = io.BytesIO()
    Image.fromarray(rgb).resize((width, height), Image.Resampling.LANCZOS).save(out, "WEBP", quality=82)
    return out.getvalue()


def main(argv: list[str]) -> int:
    what, ffmpeg, rate, path = argv
    if what == "picture":
        sys.stdout.buffer.write(picture(ffmpeg, path, int(rate)))
    else:
        print(json.dumps(measure(ffmpeg, path, int(rate))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
