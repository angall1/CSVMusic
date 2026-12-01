from csvmusic.core import library as lib
import pytest


@pytest.mark.parametrize("changes,counts,errors", [
	({"last_scanned_at": None}, {}, {}),
	({"scan_warning": "Incomplete"}, {}, {}),
	({"reported_total": 2}, {}, {}),
	({}, {"missing": 1}, {}),
	({}, {"redownload": 1}, {}),
	({}, {}, {"spotify:attention": 1}),
])
def test_every_non_green_state_precedes_newer_green_playlist(changes, counts, errors):
	attention = {"id": "attention", "last_scanned_at": "yes", "added_at": "2020-01-01", **changes}
	green = {"id": "green", "last_scanned_at": "yes", "added_at": "2026-01-01"}
	assert lib.ordered_playlists({"playlists": [attention, green]}, {"spotify:attention": counts}, errors) == [attention, green]


def test_historical_song_download_dates_order_existing_playlists():
	recent = {"id": "recent", "last_scanned_at": "yes", "tracks": [{"last_downloaded_at": "2026-11-30T12:00:00Z"}]}
	old = {"id": "old", "last_scanned_at": "yes", "added_at": "2026-01-01T00:00:00Z"}
	assert lib.ordered_playlists({"playlists": [recent, old]}) == [recent, old]


def test_unscanned_first_then_latest_added_with_legacy_fallback():
	items = [
		{"name": "old", "last_scanned_at": "yes"},
		{"name": "legacy-new", "last_scanned_at": "yes"},
		{"name": "recent", "last_scanned_at": "yes", "added_at": "2026-11-30T12:00:00Z"},
		{"name": "unscanned", "added_at": "2026-01-01T12:00:00Z"},
	]
	assert [p["name"] for p in lib.ordered_playlists({"playlists": items})] == ["unscanned", "recent", "legacy-new", "old"]
	assert items[0]["name"] == "old"


def test_only_successful_download_updates_playlist_date(monkeypatch, tmp_path):
	monkeypatch.setattr(lib, "_now", lambda: "2026-11-30T12:00:00+00:00")
	path = tmp_path / "library.json"
	track = {"id": "song", "title": "Song", "artists": "Artist"}
	library = lib.new_library(output_dir=str(tmp_path))
	library["playlists"] = [{"id": "mix", "platform": "spotify", "name": "Mix", "added_at": "old", "tracks": [track]}]
	lib.save_library(path, library)
	lib.record_library_download_result(path, "spotify:mix", track, downloaded=False, error="failed")
	assert lib.load_library(path)["playlists"][0]["added_at"] == "old"
	lib.record_library_download_result(path, "spotify:mix", track, downloaded=True)
	assert lib.load_library(path)["playlists"][0]["added_at"] == "2026-11-30T12:00:00+00:00"
