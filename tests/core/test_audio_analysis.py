import numpy as np
import pytest

from csvmusic.core.audio_analysis import RATE, measure, camelot
from csvmusic.core import advanced_metadata


@pytest.mark.parametrize("bpm", [70, 90, 100, 120, 128, 135, 150, 165, 175])
def test_click_tempo(bpm):
	t = np.arange(RATE * 30) / RATE
	x = np.random.default_rng(1).normal(size=len(t)) * np.exp(-60 * (t % (60 / bpm)))
	result = measure(x)
	assert abs(float(result["tempo"]) - bpm) < 0.5
	assert int(result["bpm"]) == bpm
	assert "initial_key" not in result


@pytest.mark.parametrize("tones, expected, wheel", [
	([261.63, 329.63, 392], "C", "8B"), ([220, 261.63, 329.63], "Am", "8A"),
])
def test_sustained_chord_has_key_without_tempo(tones, expected, wheel):
	t = np.arange(RATE * 12) / RATE
	result = measure(sum(0.2 * np.sin(2 * np.pi * t * f) for f in tones))
	assert result["initial_key"] == expected
	assert camelot(expected) == wheel
	assert "bpm" not in result


def test_silence_short_audio_and_unpitched_noise():
	assert not measure(np.zeros(RATE * 30))
	assert not measure(np.ones(RATE * 3))
	values = measure(np.random.default_rng(1).normal(size=RATE * 12))
	assert "bpm" not in values and "key" not in values


def test_local_only_never_requests_catalog(monkeypatch):
	monkeypatch.setattr(advanced_metadata.requests, "get", lambda *a, **k: pytest.fail("network request"))
	track = {"sp_id": "x"*22, "title": "Test", "artists": "Artist", "advanced": {"tempo": "90"}}
	assert advanced_metadata.collect(track, online=False)["bpm"] == "90"
