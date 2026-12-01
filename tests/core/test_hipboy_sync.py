import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from csvmusic.core import hipboy_sync as adapter
from csvmusic.core.device_sync import PortableDevice, _device_kind, sync_device


@pytest.fixture
def card(tmp_path, monkeypatch):
	root = tmp_path / "card"
	(root / "music/Albums/Existing").mkdir(parents=True)
	(root / "hipboy/state").mkdir(parents=True)
	(root / "hipboy/library/b").mkdir(parents=True)
	(root / "hipboy/library/b/complete").write_text("V1\n")
	(root / "hipboy/state/library-current").write_text("b\n")
	(root / "hipboy/state/playback.tsv").write_text("private playback state\n")
	monkeypatch.setattr(adapter, "MP3", lambda path: SimpleNamespace(tags={"TIT2": "Song", "TPE1": "Artist"}, info=SimpleNamespace(sample_rate=44100, length=12.5)))
	return root


def test_detection_requires_card_structure_not_volume_name(tmp_path, card):
	assert _device_kind(card)[0] == "hipboy"
	archive = tmp_path / "HIPBOY"
	(archive / "03_Software").mkdir(parents=True)
	assert _device_kind(archive)[0] == "mass_storage"


def test_nested_playlist_and_source_url_discovery(card):
	folder = card / "music/Albums/Existing"
	(folder / "Song.mp3").write_bytes(b"song")
	(folder / "Mix.m3u8").write_text("Song.mp3\n", encoding="utf-8")
	(folder / "hipboy.json").write_text(json.dumps({"name": "Different title", "sources": {"spotify": {"url": "https://open.spotify.com/playlist/test"}}}))
	catalog = adapter.inspect_playlists(card)
	match = adapter.matching_playlist({"name": "Renamed", "url": "https://open.spotify.com/playlist/test?si=share"}, catalog)
	assert match.relative_folder == "Albums/Existing"
	assert match.track_count == 1


def test_index_retains_ids_order_and_does_not_write_device(card, tmp_path):
	folder = card / "music/Albums/Existing"
	for name in ("first", "second"):
		(folder / f"{name}.mp3").write_bytes(name.encode())
	old = card / "hipboy/library/b"
	(old / "tracks.tsv").write_text("old1\t/music/Albums/Existing/first.mp3\tSong\tArtist\t12.5\nold2\t/music/Albums/Existing/second.mp3\tSong\tArtist\t12.5\n")
	(old / "order.tsv").write_text("1\told2\n1\told1\n")
	before = (card / "hipboy/state/library-current").read_bytes()
	prepared = tmp_path / "prepared"
	report = adapter.build_index(card, prepared)
	assert report["tracks"] == 2
	assert [r[0] for r in adapter.rows(prepared / "tracks.tsv")] == ["old1", "old2"]
	assert [r[1] for r in adapter.rows(prepared / "order.tsv")] == ["old2", "old1"]
	assert (card / "hipboy/state/library-current").read_bytes() == before
	adapter.publish_index(card, prepared, tmp_path / "backup")
	assert adapter.active_index(card) == card / "hipboy/library/a"
	assert (card / "hipboy/state/library-current.bak").read_bytes() == before
	assert (card / "hipboy/state/playback.tsv").read_text() == "private playback state\n"


def test_playlist_paths_cannot_escape_music(card):
	path = card / "music/Albums/Existing/list.m3u8"
	path.write_text("../../../hipboy/state/playback.tsv\n")
	with pytest.raises(ValueError):
		adapter.playlist_entries(path, card / "music")


def test_sample_identity_matches_firmware_algorithm(tmp_path):
	path = tmp_path / "audio.mp3"
	data = bytes(range(256)) * 300
	path.write_bytes(data)
	block = 16384
	expected = hashlib.sha256(b"HIPQ1" + len(data).to_bytes(8, "little") + data[:block] + data[(len(data)-block)//2:(len(data)-block)//2+block] + data[-block:]).hexdigest()[:24]
	assert adapter.sampled_id(path) == expected


def _library(tmp_path):
	folder = tmp_path / "output/Mix"
	folder.mkdir(parents=True)
	path = folder / "Artist - Song.mp3"
	path.write_bytes(b"new-content")
	return {"output_dir": str(folder.parent), "format": "mp3", "device_destinations": {"spotify:mix": "Albums/Mix"}, "playlists": [{"id": "mix", "name": "Mix", "tracks": [{"title": "Song", "artists": "Artist", "playlist": "Mix", "downloaded_path": str(path)}]}]}


def test_sync_and_index_new_nested_playlist(card, tmp_path):
	library = _library(tmp_path)
	device = PortableDevice("Test", card, "hipboy", "test")
	result = sync_device(device, library, lambda *args: None)
	assert result.tracks_copied == 1
	assert (card / "music/Albums/Mix/Artist - Song.mp3").read_bytes() == b"new-content"
	assert adapter.active_index(card) == card / "hipboy/library/a"
	assert adapter.inspect_playlists(card)[0].relative_folder == "Albums/Mix"
	library.pop("device_destinations")
	result = sync_device(device, library, lambda *args: None)
	assert result.tracks_reused == 1
	assert adapter.active_index(card) == card / "hipboy/library/b"


def test_failed_index_rolls_back_audio_and_keeps_active_slot(card, tmp_path, monkeypatch):
	library = _library(tmp_path)
	def fail(*args):
		raise OSError("index failed")
	monkeypatch.setattr(adapter, "build_index", fail)
	with pytest.raises(OSError, match="index failed"):
		sync_device(PortableDevice("Test", card, "hipboy", "test"), library, lambda *args: None)
	assert not (card / "music/Albums/Mix/Artist - Song.mp3").exists()
	assert adapter.active_index(card) == card / "hipboy/library/b"


def test_index_publish_failure_keeps_active_pointer(card, tmp_path, monkeypatch):
	prepared = tmp_path / "prepared"
	adapter.build_index(card, prepared)
	real = adapter._atomic
	def fail(path, data):
		if path.name == "tracks.tsv":
			raise OSError("disconnected")
		real(path, data)
	monkeypatch.setattr(adapter, "_atomic", fail)
	with pytest.raises(OSError):
		adapter.publish_index(card, prepared, tmp_path / "backup")
	assert adapter.active_index(card) == card / "hipboy/library/b"


def test_sync_replaces_same_size_audio_and_restores_on_failure(card, tmp_path, monkeypatch):
	library = _library(tmp_path)
	device = PortableDevice("Test", card, "hipboy", "test")
	sync_device(device, library, lambda *args: None)
	source = Path(library["playlists"][0]["tracks"][0]["downloaded_path"])
	destination = card / "music/Albums/Mix" / source.name
	source.write_bytes(b"alt-content")
	result = sync_device(device, library, lambda *args: None)
	assert result.tracks_copied == 1
	assert destination.read_bytes() == b"alt-content"
	before = (card / "hipboy/state/library-current").read_bytes()
	source.write_bytes(b"bad-content")
	def fail(*args):
		raise OSError("index failed")
	monkeypatch.setattr(adapter, "build_index", fail)
	with pytest.raises(OSError, match="index failed"):
		sync_device(device, library, lambda *args: None)
	assert destination.read_bytes() == b"alt-content"
	assert (card / "hipboy/state/library-current").read_bytes() == before


def test_new_playlist_requires_explicit_destination(card, tmp_path):
	library = _library(tmp_path)
	library.pop("device_destinations")
	with pytest.raises(ValueError, match="Choose a destination"):
		sync_device(PortableDevice("Test", card, "hipboy", "test"), library, lambda *args: None)
	assert not (card / "music/Albums/Mix").exists()


def test_artwork_is_prepared_off_device(card, tmp_path):
	pytest.importorskip("PySide6.QtGui")
	from mutagen.id3 import ID3, APIC
	from PySide6.QtGui import QImage
	from PySide6.QtCore import QBuffer, QIODevice
	image = QImage(40, 40, QImage.Format_RGB32)
	image.fill(0xff000000)
	buffer = QBuffer()
	buffer.open(QIODevice.WriteOnly)
	image.save(buffer, "PNG")
	path = card / "music/Albums/Existing/cover.mp3"
	tags = ID3()
	tags.add(APIC(mime="image/png", type=3, data=bytes(buffer.data())))
	tags.save(path)
	prepared = tmp_path / "prepared"
	report = adapter.build_index(card, prepared)
	assert report["artwork_prepared"] == 1
	identity = adapter.rows(prepared / "tracks.tsv")[0][0]
	for size in (40, 160):
		assert (prepared / f"_artwork/art{size}/{identity[:2]}/{identity}.bin").stat().st_size == size * size // 8
	assert not (card / "hipboy/assets/art40").exists()
