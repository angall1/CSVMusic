import subprocess
import shutil
from pathlib import Path

import pytest
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus

from csvmusic.core import advanced_metadata as tags
from csvmusic.core.csv_import import load_csv, tracks_from_csv
from csvmusic.core.downloader import tag_file


def test_exportify_features_preserve_zero_and_missing_values(monkeypatch, tmp_path):
	path = tmp_path / "Mix.csv"
	path.write_text("Track Name,Artist Name(s),Genres,Tempo,Key,Mode,Energy,Valence,Time Signature,Explicit,Popularity,Added By\nExample,Artist,Rock,121.8,0,0,0,0.65,4,False,0,private\n")
	track = tracks_from_csv(load_csv(path))[0]
	monkeypatch.setattr(tags, "_apple_genre", lambda *_: pytest.fail("already has genre"))
	values = tags.collect(track)
	assert not {"genre_source", "popularity", "explicit", "playcount", "primary_artist_monthly_listeners"} & values.keys()
	assert values["initial_key"] == "Cm" and values["bpm"] == "122"
	assert values["energy"] == "0"
	assert values["time_signature"] == "4"
	assert "private" not in values.values() and "danceability" not in values


def test_apple_fallback_checks_identity_and_runtime(monkeypatch):
	class Result:
		def raise_for_status(self):
			pass

		def json(self):
			base = {"artistName": "America", "trackName": "Ventura Highway", "trackTimeMillis": 212000}
			return {"results": [
				dict(base, artistName="Tribute", primaryGenreName="Wrong"),
				dict(base, trackTimeMillis=245000, primaryGenreName="Wrong"),
				dict(base, trackName="Ventura Highway (Live)", primaryGenreName="Wrong"),
				dict(base, primaryGenreName="Rock"),
			]}
	monkeypatch.setattr(tags.requests, "get", lambda *a, **k: Result())
	monkeypatch.setattr(tags, "_apple_next", 0)
	tags._apple_genre.cache_clear()
	try:
		values = tags.collect({"artists": "America, George Martin", "title": "Ventura Highway", "duration_ms": 211680})
		assert values["genre"] == "Rock" and "genre_source" not in values
	finally:
		tags._apple_genre.cache_clear()


def test_public_data_and_offline_fallback(monkeypatch):
	extra = tags.spotify_fields({"explicit": False, "artists": [{"name": "Example", "genres": ["Jazz"]}],
		"albumOfTrack": {"date": {"year": 2001, "month": 2, "day": 1}}, "audio_features": {"tempo": 90}})
	def unavailable(*args):
		raise TimeoutError
	monkeypatch.setattr(tags, "_public_track", unavailable)
	monkeypatch.setattr(tags, "_apple_genre", unavailable)
	track = {"title": "Track", "artists": "Example", "advanced": extra, "sp_id": "a" * 22}
	values = tags.collect(track)
	assert values["release_date"] == "2001-02-01" and values["genre"] == "Jazz" and "explicit" not in extra
	assert values["bpm"] == "90" and values["spotify_uri"].endswith(track["sp_id"])
	assert "genre" not in tags.collect(dict(track, advanced={}))


@pytest.mark.parametrize("extension", ["mp3", "m4a", "opus"])
def test_offline_tag_roundtrip(extension, tmp_path, monkeypatch):
	bundled = Path("resources/ffmpeg/windows/ffmpeg.exe")
	import sys
	ffmpeg = str(bundled) if sys.platform == "win32" and bundled.is_file() else shutil.which("ffmpeg")
	if not ffmpeg:
		pytest.skip("FFmpeg unavailable")
	path = tmp_path / ("fixture." + extension)
	subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
		"-t", "0.5", str(path)], check=True, timeout=15)
	track = {"artists": "Artist", "title": "Test", "album": "Album", "isrc": "USABC1234567",
		"advanced": {"genre": "Rock", "genre_source": "CSV", "popularity": 80, "playcount": 10, "primary_artist_monthly_listeners": 200, "tempo": "120.2", "energy": "0.8",
			"key": "9", "mode": "0", "release_date": "2001-04-03", "album_artist": "Band"}}
	with monkeypatch.context() as m:
		m.setattr(tags, "collect", lambda *_: pytest.fail("disabled"))
		tag_file(path, track, None)
	tag_file(path, track, None, advanced_metadata=True)
	if extension == "mp3":
		audio = ID3(path)
		assert audio.version[1] == 3
		assert str(audio["TDRC"]).startswith("2001")
		assert str(audio["TXXX:CAMELOT"]) == "8A"
		assert str(audio["TCON"]) == "Rock" and str(audio["TBPM"]) == "120"
		assert str(audio["TKEY"]) == "Am" and str(audio["TXXX:ENERGY"]) == "0.8"
		assert "TXXX:GENRE_SOURCE" not in audio
	elif extension == "m4a":
		audio = MP4(path)
		assert audio["\xa9gen"] == ["Rock"] and audio["tmpo"] == [120]
		assert audio["----:com.apple.iTunes:ENERGY"] == [b"0.8"]
		assert "----:com.apple.iTunes:GENRE_SOURCE" not in audio
	else:
		audio = OggOpus(path)
		assert audio["genre"] == ["Rock"] and audio["bpm"] == ["120"]
		assert audio["initialkey"] == ["Am"] and audio["energy"] == ["0.8"]
		assert "genre_source" not in audio

def test_dj_metrics_survive_library_rescan_and_retry_csv(tmp_path, monkeypatch):
	from csvmusic.core import library
	from csvmusic.core.csv_import import write_skipped_csv
	monkeypatch.setattr(tags.requests, "get", lambda *a, **k: pytest.fail("unexpected lookup"))
	data = library.new_library(output_dir=str(tmp_path))
	key = "611N3KSs459UD5IVPH1ES4"
	library.add_playlist_urls(data, ["https://open.spotify.com/playlist/" + key])
	raw = {"id": "example", "title": "Track", "artists": "Artist", "advanced": {"artist_names": "Artist; Guest"}}
	library.merge_playlist_scan(data, key, "Mix", [raw])
	db = tmp_path / "library.json"
	library.save_library(db, data)
	track = library.enabled_tracks(data)[0]
	track["exported_metadata"] = {"tempo": "123.4", "initial_key": "C", "camelot": "8B",
		"release_date": "1972-02-01", "bass_fraction": "0.15", "genre": "Rock", "explicit": "False"}
	library.record_library_download_result(db, key, track, downloaded=True)
	data = library.load_library(db)
	library.merge_playlist_scan(data, key, "Mix", [raw])
	out = tmp_path / "export.csv"
	library.export_csv(out, data)
	imported = tracks_from_csv(load_csv(out))[0]
	retry = write_skipped_csv(tmp_path / "retry.csv", [{"track": imported}])
	for row in (imported, tracks_from_csv(load_csv(retry))[0]):
		assert row["artists"] == "Artist" and row["year"] == 1972
		for field, value in track["exported_metadata"].items():
			if field != "explicit":
				assert row["advanced"][field] == value
		assert "explicit" not in row["advanced"]
