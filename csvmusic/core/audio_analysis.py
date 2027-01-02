"""Bounded local analysis of the middle of an exported audio file."""
from pathlib import Path
import subprocess

import mutagen
import numpy as np

from csvmusic.core.paths import ffmpeg_path
from csvmusic.core.subprocess_env import subprocess_kwargs

RATE = 11025
SECONDS = 30
HOP = 110
NOTES = "C Db D Eb E F Gb G Ab A Bb B".split()


def _tempo(samples: np.ndarray) -> dict:
	# Positive spectral changes capture drum attacks even over sustained notes.
	frames = np.lib.stride_tricks.sliding_window_view(samples, 512)[::HOP]
	magnitude = np.abs(np.fft.rfft(frames * np.hanning(512), axis=1))
	flux = np.maximum(np.diff(np.log1p(magnitude), axis=0), 0).sum(axis=1)
	# Sustained tones can have periodic phase changes without audible attacks.
	if np.max(flux) < 1 or np.percentile(flux, 99) < 2 * np.median(flux):
		return {}
	flux = np.convolve(flux, [0.25, 0.5, 0.25], "same")
	flux -= np.mean(flux)
	if np.std(flux) < 0.01:
		return {}
	corr = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
	corr /= corr[0]
	scale = 60 * RATE / HOP
	lo, hi = round(scale / 180), round(scale / 65)
	peaks = [i for i in range(lo, hi + 1) if corr[i-1] < corr[i] >= corr[i+1]]
	if not peaks:
		return {}
	lag = max(peaks, key=lambda i: corr[i] + 0.35 * corr[2*i])
	# Prefer the faster pulse only if the intervening beats are nearly as strong.
	if lag >= 2 * lo:
		half = max(range(lag//2 - 1, lag//2 + 2), key=lambda i: corr[i])
		if half >= lo and corr[half] >= 0.84 * corr[lag] and corr[half] > max(corr[half-1], corr[half+1]):
			lag = half
	strength = corr[lag]
	if strength < 0.18 or corr[2*lag] < 0.1:
		return {}
	offset = 0.5 * (corr[lag-1] - corr[lag+1]) / (corr[lag-1] - 2*strength + corr[lag+1])
	# Longer intervals reduce rounding errors from the 10 ms analysis hop.
	period = lag + offset
	for beats in (4, 8, 12, 16):
		center = round(period * beats)
		if center + 6 >= len(corr) // 2:
			break
		peak = center - 5 + int(np.argmax(corr[center-5:center+6]))
		if corr[peak] >= max(0.1, strength * 0.35):
			period = peak / beats
	bpm = scale / period
	return {"tempo": f"{bpm:.1f}", "bpm": str(round(bpm)), "beat_regularity": f"{strength:.3f}"}


def _key(power: np.ndarray, hz: np.ndarray) -> dict:
	# Map spectral peaks to pitch classes, then compare major/minor triads
	# and their surrounding scales. Leave ambiguous or unpitched clips blank.
	peaks = (power > np.roll(power, 1)) & (power > np.roll(power, -1)) & (hz >= 65) & (hz <= 1200)
	notes = np.rint(69 + 12*np.log2(hz[peaks] / 440)).astype(int) % 12
	chroma = np.bincount(notes, weights=np.sqrt(power[peaks]), minlength=12)
	if chroma.max() <= 0 or (chroma > 0.12 * chroma.max()).sum() < 3:
		return {}
	chroma /= chroma.sum()
	scores = []
	for mode, weights in enumerate(([5,0,1,4,0,2,0,4,2,0,2,1], [5,0,1,0,4,2,0,4,0,2,0,1])):
		for root in range(12):
			scores.append((float(chroma @ np.roll(weights, root)), root, mode))
	best, runner = sorted(scores, reverse=True)[:2]
	score, root, mode = best
	if score < 2.8 or score - runner[0] < 0.12:
		return {}
	return {"key": str(root), "mode": str(mode), "initial_key": NOTES[root] + ("" if mode else "m")}


def camelot(initial_key: str) -> str:
	minor = initial_key.endswith("m")
	name = initial_key.removesuffix("m")
	name = {"C#":"Db", "D#":"Eb", "F#":"Gb", "G#":"Ab", "A#":"Bb"}.get(name, name)
	if name not in NOTES:
		return ""
	root = NOTES.index(name)
	return str((7 * root + (4 if minor else 7)) % 12 + 1) + ("A" if minor else "B")


def measure(samples: np.ndarray) -> dict:
	samples = samples[:RATE * SECONDS]
	if len(samples) < RATE * 8 or not np.isfinite(samples).all():
		return {}
	samples = samples - samples.mean()
	rms = np.sqrt(np.mean(samples**2))
	if rms < 0.0001:
		return {}
	frames = samples[:len(samples)//4096*4096].reshape(-1, 4096)
	power = np.mean(np.abs(np.fft.rfft(frames * np.hanning(4096), axis=1))**2, axis=0)
	if power.sum() <= 0:
		return {}
	hz = np.fft.rfftfreq(4096, 1/RATE)
	levels = 10*np.log10(np.maximum(np.mean(frames**2, axis=1), 1e-10))
	quiet, loud = np.percentile(levels, [10, 90])
	return {
		"sample_rms_dbfs": f"{20*np.log10(rms):.1f}",
		"sample_level_range_db": f"{loud-quiet:.1f}",
		"bass_fraction": f"{power[(hz >= 30) & (hz < 200)].sum()/power.sum():.3f}",
		"brightness_hz": f"{np.average(hz, weights=np.sqrt(power)):.0f}",
		**(_tempo(samples) if loud - quiet >= 0.5 else {}), **_key(power, hz),
	}


def analyze(path: Path, ffmpeg_bin: str | None = None) -> dict:
	audio = mutagen.File(path)
	length = getattr(getattr(audio, "info", None), "length", 0)
	if 0 < length < 8:
		return {}
	start = max(0, (length - SECONDS) / 2)
	result = subprocess.run([
		ffmpeg_bin or ffmpeg_path(), "-nostdin", "-v", "error", "-threads", "1",
		"-ss", str(start), "-i", str(path), "-map", "0:a:0", "-t", str(SECONDS),
		"-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1",
	], capture_output=True, timeout=4, check=True, **subprocess_kwargs())
	return measure(np.frombuffer(result.stdout, dtype="<f4"))
