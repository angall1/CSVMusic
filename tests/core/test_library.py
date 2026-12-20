import pathlib

from csvmusic.core.library import (
	add_playlist_urls, clear_redownload_flag, edit_library_track, enabled_tracks, library_status, load_library, merge_playlist_scan,
	import_csv_playlist, new_library, record_library_download_result, rename_library_playlist, save_library,
)
from csvmusic.core.track_output import expected_track_path


URL = "https://open.spotify.com/playlist/611N3KSs459UD5IVPH1ES4"
YOUTUBE_URL = "https://music.youtube.com/playlist?list=PLX9UXSa6UdR8"
APPLE_URL = "https://music.apple.com/us/playlist/disco-essentials/pl.88cf86bb7a8f4b5d9feb7e393e5bbc73"
SPOTIFY_ALBUM_URL = "https://open.spotify.com/album/6IV7472Hni7A1ENilCManS"
YOUTUBE_MUSIC_ALBUM_URL = "https://music.youtube.com/browse/MPREb_exampleAlbum123"
DEEZER_ALBUM_URL = "https://www.deezer.com/us/album/456"
AMAZON_ALBUM_URL = "https://music.amazon.com/albums/B012345678"


def _track(track_id="one", title="Song"):
	return {"id": track_id, "title": title, "artists": "Artist", "album": "Album", "cover_url": "cover.jpg"}


def test_playlist_cap_survives_rescan_and_limits_download_queue():
	library = new_library()
	added, _ = add_playlist_urls(library, [URL])
	added[0]["track_limit"] = 3
	key = "spotify:611N3KSs459UD5IVPH1ES4"
	for ids in (["a", "b", "c", "d", "e"], ["new", "a", "b", "c", "d"]):
		playlist = merge_playlist_scan(library, key, "Liked Songs", [_track(i) for i in ids], reported_total=5)
		assert [t["sp_id"] for t in playlist["tracks"]] == ids[:3]
		assert len(enabled_tracks(library)) == 3
		assert playlist["reported_total"] == 3
		assert playlist["source_total"] == 5
		assert playlist["scan_warning"] is None


def test_track_metadata_edits_survive_rescan():
	library = new_library()
	added, errors = add_playlist_urls(library, [URL])
	assert added and not errors
	playlist_id = "spotify:611N3KSs459UD5IVPH1ES4"
	merge_playlist_scan(library, playlist_id, "Playlist", [_track()])
	library["playlists"][0]["tracks"][0]["last_downloaded_at"] = "2026-01-01T00:00:00+00:00"
	updated = edit_library_track(library, playlist_id, 0, "Correct Title", "Correct Album")
	assert updated.get("force_redownload") is not True
	merge_playlist_scan(library, playlist_id, "Playlist", [_track(title="Scraped Title")])
	rescanned = library["playlists"][0]["tracks"][0]
	assert rescanned["title"] == "Correct Title"
	assert rescanned["album"] == "Correct Album"


def test_library_round_trip_and_add_urls(tmp_path):
	library = new_library("Test", str(tmp_path / "music"))
	added, errors = add_playlist_urls(library, [URL, URL, "invalid"])
	assert len(added) == 1
	assert len(errors) == 1
	path = tmp_path / "library.json"
	save_library(path, library)
	assert load_library(path)["playlists"][0]["id"] == "611N3KSs459UD5IVPH1ES4"


def test_rescan_preserves_download_processing_and_numbering():
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist_id = "spotify:611N3KSs459UD5IVPH1ES4"
	merge_playlist_scan(library, playlist_id, "Playlist", [_track()])
	stored = library["playlists"][0]["tracks"][0]
	metadata = {
		"audio_processing_signature": "normalize=0|volume=4|bass=0|treble=0",
		"filename_prefix_number": 1, "filename_prefix_width": 3,
	}
	stored.update(metadata)
	merge_playlist_scan(library, playlist_id, "Playlist", [_track("two"), _track()])
	rescanned = library["playlists"][0]["tracks"][1]
	assert {key: rescanned[key] for key in metadata} == metadata


def test_spotify_album_is_added_as_album_source():
	library = new_library()
	added, errors = add_playlist_urls(library, [SPOTIFY_ALBUM_URL])
	assert not errors
	assert added[0]["platform"] == "spotify"
	assert added[0]["source_type"] == "album"
	assert added[0]["url"] == SPOTIFY_ALBUM_URL


def test_youtube_music_album_is_added_as_album_source():
	library = new_library()
	added, errors = add_playlist_urls(library, [YOUTUBE_MUSIC_ALBUM_URL])
	assert not errors
	assert added[0]["platform"] == "youtube_music"
	assert added[0]["source_type"] == "album"


def test_deezer_and_amazon_albums_are_added_as_album_sources():
	library = new_library()
	added, errors = add_playlist_urls(library, [DEEZER_ALBUM_URL, AMAZON_ALBUM_URL])
	assert not errors
	assert [(item["platform"], item["source_type"]) for item in added] == [
		("deezer", "album"),
		("amazon_music", "album"),
	]


def test_csv_is_imported_directly_and_refreshes_same_library_playlist(tmp_path):
	path = tmp_path / "Road Trip.csv"
	path.write_text(
		"Track name,Artist name,Playlist name,Cover URL\n"
		"First Song,First Artist,Road Trip,https://example.com/first.jpg\n",
		encoding="utf-8",
	)
	library = new_library()

	playlist, created = import_csv_playlist(library, path)

	assert created is True
	assert playlist["platform"] == "csv"
	assert playlist["name"] == "Road Trip"
	assert playlist["last_scanned_at"]
	assert playlist["tracks"][0]["cover_url"] == "https://example.com/first.jpg"
	playlist["tracks"][0]["enabled"] = False
	path.write_text(
		"Track name,Artist name,Playlist name,Cover URL\n"
		"First Song,First Artist,Road Trip,https://example.com/first.jpg\n"
		"Second Song,Second Artist,Road Trip,https://example.com/second.jpg\n",
		encoding="utf-8",
	)

	refreshed, created = import_csv_playlist(library, path)

	assert created is False
	assert len(library["playlists"]) == 1
	assert len(refreshed["tracks"]) == 2
	assert refreshed["tracks"][0]["enabled"] is False
	assert refreshed["last_diff"] == {"added": 1, "removed": 0, "unchanged": 1}


def test_add_youtube_music_and_regular_youtube_playlist_urls():
	library = new_library()
	added, errors = add_playlist_urls(library, [
		YOUTUBE_URL,
		"https://www.youtube.com/playlist?list=PLanother123",
		YOUTUBE_URL,
	])

	assert errors == []
	assert [item["platform"] for item in added] == ["youtube_music", "youtube"]
	assert added[0]["url"] == YOUTUBE_URL


def test_add_apple_music_playlist_url():
	library = new_library()
	added, errors = add_playlist_urls(library, [APPLE_URL, APPLE_URL])

	assert errors == []
	assert len(added) == 1
	assert added[0]["platform"] == "apple_music"
	assert added[0]["id"] == "pl.88cf86bb7a8f4b5d9feb7e393e5bbc73"
	assert added[0]["url"] == APPLE_URL


def test_youtube_scan_preserves_video_as_download_match():
	library = new_library()
	add_playlist_urls(library, [YOUTUBE_URL])
	playlist = merge_playlist_scan(
		library,
		"youtube_music:PLX9UXSa6UdR8",
		"YouTube Mix",
		[{"youtube_video_id": "video123", "title": "Song", "artists": "Artist"}],
	)

	assert playlist["tracks"][0]["preferred_video_id"] == "video123"
	assert enabled_tracks(library, {"youtube_music:PLX9UXSa6UdR8"})[0]["library_playlist_id"] == "youtube_music:PLX9UXSa6UdR8"


def test_manual_file_resolves_old_error_but_not_requested_replacement(tmp_path):
	from csvmusic.core.library import has_unresolved_download_error
	track = dict(_track(), playlist="Mix", last_error="Old download failure")
	assert has_unresolved_download_error(track, tmp_path, "mp3")
	path = tmp_path / "manual.mp3"
	path.write_bytes(b"audio")
	track["downloaded_path"] = str(path)
	assert not has_unresolved_download_error(track, tmp_path, "mp3")
	track["force_redownload"] = True
	assert has_unresolved_download_error(track, tmp_path, "mp3")


def test_rescan_preserves_selection_and_override():
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one"), _track("two")], reported_total=2)
	playlist["tracks"][0]["enabled"] = False
	playlist["tracks"][1]["preferred_video_id"] = "youtube-id"
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("two"), _track("three")], reported_total=2)
	assert playlist["last_diff"] == {"added": 1, "removed": 1, "unchanged": 1}
	assert playlist["tracks"][0]["preferred_video_id"] == "youtube-id"
	assert [track["sp_id"] for track in enabled_tracks(library)] == ["two", "three"]


def test_library_preserves_repeated_track_occurrences():
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("same"), _track("same")], reported_total=2)

	assert len(playlist["tracks"]) == 2
	assert [track["playlist_occurrence"] for track in playlist["tracks"]] == [1, 2]
	playlist["tracks"][1]["enabled"] = False
	rescanned = merge_playlist_scan(library, "spotify:611N3KSs459UD5IVPH1ES4", "Mix", [_track("same"), _track("same")], reported_total=2)
	assert [track["enabled"] for track in rescanned["tracks"]] == [True, False]


def test_rename_playlist_updates_folder_m3u_tracks_and_survives_rescan(tmp_path):
	library = new_library(output_dir=str(tmp_path))
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Old Mix", [_track("one")])
	old_folder = tmp_path / "Old Mix"
	old_folder.mkdir()
	(old_folder / "Old Mix.m3u8").write_text(
		"#EXTM3U\n#EXTPLAYLIST:Old Mix\nArtist - Song.mp3\n",
		encoding="utf-8",
	)

	renamed, folder = rename_library_playlist(library, "spotify:611N3KSs459UD5IVPH1ES4", "New Mix", tmp_path)

	assert folder == tmp_path / "New Mix"
	assert not old_folder.exists()
	assert (folder / "New Mix.m3u8").read_text(encoding="utf-8").splitlines()[1] == "#EXTPLAYLIST:New Mix"
	assert renamed["tracks"][0]["playlist"] == "New Mix"
	renamed = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Remote Name", [_track("one")])
	assert renamed["name"] == "New Mix"
	assert renamed["tracks"][0]["playlist"] == "New Mix"


def test_rename_playlist_refuses_another_playlist_folder_name(tmp_path):
	library = new_library(output_dir=str(tmp_path))
	add_playlist_urls(library, [URL, "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"])
	library["playlists"][0]["name"] = "First"
	library["playlists"][1]["name"] = "Existing Name"

	try:
		rename_library_playlist(library, "spotify:611N3KSs459UD5IVPH1ES4", "Existing Name", tmp_path)
	except ValueError as exc:
		assert "already uses" in str(exc)
	else:
		raise AssertionError("Expected playlist-name collision to be rejected")


def test_rescan_saves_and_preserves_playlist_cover():
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(
		library,
		"611N3KSs459UD5IVPH1ES4",
		"Mix",
		[_track("one")],
		cover_url="https://i.scdn.co/image/custom-playlist-cover",
	)
	assert playlist["cover_url"] == "https://i.scdn.co/image/custom-playlist-cover"

	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	assert playlist["cover_url"] == "https://i.scdn.co/image/custom-playlist-cover"


def test_library_status_uses_real_output_files(tmp_path):
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one"), _track("two", "Other Song")])
	playlist["tracks"][1]["enabled"] = False
	track = enabled_tracks(library)[0]
	path = expected_track_path(track, pathlib.Path(tmp_path), "m4a")
	path.parent.mkdir(parents=True)
	path.write_bytes(b"audio")
	status = library_status(library, tmp_path, "m4a")
	assert status["totals"] == {"enabled": 2, "downloaded": 1, "missing": 1, "disabled": 0, "redownload": 0, "unique_files": 1, "shared_files": 0}


def test_successful_replacement_clears_redownload_flag(tmp_path):
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	playlist["tracks"][0]["force_redownload"] = True
	path = tmp_path / "library.json"
	save_library(path, library)

	clear_redownload_flag(path, "611N3KSs459UD5IVPH1ES4", playlist["tracks"][0])

	assert load_library(path)["playlists"][0]["tracks"][0]["force_redownload"] is False


def test_redownload_flag_does_not_make_existing_file_missing(tmp_path):
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	playlist["tracks"][0]["force_redownload"] = True
	track = enabled_tracks(library)[0]
	path = expected_track_path(track, pathlib.Path(tmp_path), "m4a")
	path.parent.mkdir(parents=True)
	path.write_bytes(b"audio")

	status = library_status(library, tmp_path, "m4a")["totals"]

	assert status == {"enabled": 1, "downloaded": 1, "missing": 0, "disabled": 0, "redownload": 1, "unique_files": 1, "shared_files": 0}


def test_library_download_error_is_recorded_and_cleared_on_success(tmp_path):
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	path = tmp_path / "library.json"
	save_library(path, library)

	record_library_download_result(path, "spotify:611N3KSs459UD5IVPH1ES4", playlist["tracks"][0], downloaded=False, error="yt-dlp failed")
	failed = load_library(path)["playlists"][0]["tracks"][0]
	assert failed["last_error"] == "yt-dlp failed"
	assert failed["last_error_at"]
	library = load_library(path)
	merge_playlist_scan(library, "spotify:611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	save_library(path, library)
	failed = load_library(path)["playlists"][0]["tracks"][0]
	assert failed["last_error"] == "yt-dlp failed"

	record_library_download_result(
		path,
		"spotify:611N3KSs459UD5IVPH1ES4",
		failed,
		downloaded=True,
		match={"videoId": "video-one", "title": "Actual YouTube Video", "author": "Uploader"},
	)
	completed = load_library(path)["playlists"][0]["tracks"][0]
	assert completed["last_error"] is None
	assert completed["last_downloaded_at"]
	assert completed["downloaded_video_title"] == "Actual YouTube Video"
	assert completed["downloaded_video_publisher"] == "Uploader"


def test_low_confidence_download_review_survives_rescan(tmp_path):
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	path = tmp_path / "library.json"
	save_library(path, library)

	record_library_download_result(
		path,
		"spotify:611N3KSs459UD5IVPH1ES4",
		playlist["tracks"][0],
		downloaded=True,
		match={"videoId": "uncertain", "title": "Possible Match", "author": "Uploader"},
		low_confidence=True,
		confidence=0.41,
	)
	updated = load_library(path)
	assert updated["playlists"][0]["tracks"][0]["low_confidence_review"] is True
	assert updated["playlists"][0]["tracks"][0]["download_confidence"] == 0.41

	merge_playlist_scan(updated, "spotify:611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	rescanned = updated["playlists"][0]["tracks"][0]
	assert rescanned["low_confidence_review"] is True
	assert rescanned["download_confidence"] == 0.41


def test_youtube_alternative_and_downloaded_file_survive_rescan_identity_change(tmp_path):
	library = new_library(output_dir=str(tmp_path / "music"))
	library["format"] = "mp3"
	added, errors = add_playlist_urls(library, [YOUTUBE_URL])
	assert added and not errors
	playlist_id = f"youtube_music:{added[0]['id']}"
	playlist = merge_playlist_scan(
		library, playlist_id, "Video Mix",
		[{"title": "Song", "artists": "Channel", "album": "", "youtube_video_id": "source-video"}],
	)
	track = playlist["tracks"][0]
	track["preferred_video_id"] = "selected-alternative"
	track["preferred_video_label"] = "Selected alternative"
	track["preferred_selection_locked"] = True
	downloaded_file = expected_track_path(track, pathlib.Path(library["output_dir"]), "mp3")
	downloaded_file.parent.mkdir(parents=True)
	downloaded_file.write_bytes(b"audio")
	library_path = tmp_path / "library.json"
	save_library(library_path, library)
	record_library_download_result(
		library_path, playlist_id, track, downloaded=True,
		match={"videoId": "selected-alternative", "title": "Chosen upload", "author": "Uploader"},
	)

	rescanned_library = load_library(library_path)
	merge_playlist_scan(
		rescanned_library, playlist_id, "Video Mix",
		[{"title": "Song", "artists": "Channel", "album": "", "youtube_video_id": "changed-source-video"}],
	)
	rescanned = rescanned_library["playlists"][0]["tracks"][0]

	assert rescanned["preferred_video_id"] == "selected-alternative"
	assert rescanned["preferred_selection_locked"] is True
	assert rescanned["downloaded_video_id"] == "selected-alternative"
	assert pathlib.Path(rescanned["downloaded_path"]) == downloaded_file
	assert library_status(rescanned_library, library["output_dir"], "mp3")["totals"]["missing"] == 0


def test_successful_selected_alternative_removes_superseded_local_file(tmp_path):
	library = new_library(output_dir=str(tmp_path / "music"))
	library["format"] = "mp3"
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "spotify:611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")])
	track = playlist["tracks"][0]
	track["preferred_video_id"] = "new-choice"
	track["preferred_selection_locked"] = True
	old_file = pathlib.Path(library["output_dir"]) / "Mix" / "old-version.mp3"
	old_file.parent.mkdir(parents=True)
	old_file.write_bytes(b"old")
	track["downloaded_path"] = str(old_file)
	new_file = expected_track_path(track, pathlib.Path(library["output_dir"]), "mp3")
	new_file.write_bytes(b"new")
	library_path = tmp_path / "library.json"
	save_library(library_path, library)

	record_library_download_result(
		library_path, "spotify:611N3KSs459UD5IVPH1ES4", track, downloaded=True,
		match={"videoId": "new-choice", "title": "New version", "author": "Artist"},
	)

	assert not old_file.exists()
	assert new_file.exists()


def _failed_local_track(tmp_path):
	library = new_library(output_dir=str(tmp_path))
	library["format"] = "wav"
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track()])
	track = playlist["tracks"][0]
	track["last_error"] = "Sign in to confirm your age"
	track["last_error_at"] = "2026-11-10"
	path = expected_track_path(dict(track, playlist="Mix"), tmp_path, "wav")
	path.parent.mkdir(parents=True)
	import wave
	with wave.open(str(path), "wb") as audio:
		audio.setnchannels(2)
		audio.setsampwidth(2)
		audio.setframerate(44100)
		audio.writeframes(b"\x00" * 4410 * 4)
	return library, playlist, track, path


def test_rescan_accepts_readable_manual_audio_after_failure(tmp_path):
	library, playlist, track, path = _failed_local_track(tmp_path)
	merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track()])
	updated = playlist["tracks"][0]
	assert updated["last_error"] is None
	assert updated["last_error_at"] is None
	assert updated["downloaded_path"] == str(path)
	assert not updated["last_downloaded_at"]
	assert not updated["downloaded_video_id"]
	assert library_status(library, tmp_path, "wav")["totals"]["redownload"] == 0


def test_rescan_preserves_replacement_until_user_accepts_existing_file(tmp_path):
	from csvmusic.core.library import use_existing_track_file
	library, playlist, track, path = _failed_local_track(tmp_path)
	track.update(force_redownload=True, preferred_video_id="replacement", preferred_selection_locked=True)
	merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track()])
	updated = playlist["tracks"][0]
	assert updated["force_redownload"]
	assert updated["last_error"]
	use_existing_track_file(updated, tmp_path, "wav")
	assert not updated["force_redownload"]
	assert updated["last_error"] is None
	assert updated["preferred_video_id"] == "replacement"
	assert not updated["downloaded_video_id"]


def test_rescan_and_acceptance_reject_corrupt_local_audio(tmp_path):
	import pytest
	from csvmusic.core.library import use_existing_track_file
	library, playlist, track, path = _failed_local_track(tmp_path)
	path.write_bytes(b"not audio")
	merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track()])
	updated = playlist["tracks"][0]
	assert updated["last_error"]
	with pytest.raises(ValueError, match="readable audio"):
		use_existing_track_file(updated, tmp_path, "wav")
	assert updated["last_error"]


def test_rescan_keeps_failure_for_previous_download(tmp_path):
	library, playlist, track, path = _failed_local_track(tmp_path)
	track["last_downloaded_at"] = "2026-11-01"
	merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track()])
	assert playlist["tracks"][0]["last_error"]


def test_multi_csv_refresh_keeps_independent_ids_and_preferences(tmp_path):
	from csvmusic.core.library import import_csv_playlists
	path = tmp_path / "multi.csv"
	path.write_text("Playlist name,Track name,Artist name\nA,Shared,Artist\nB,Shared,Artist\nA,Shared,Artist\n", encoding="utf-8")
	library = new_library()
	results = import_csv_playlists(library, path)
	assert len(results) == 2
	assert len({playlist["id"] for playlist, created in results}) == 2
	first = results[0][0]
	first["tracks"][0]["preferred_video_id"] = "my-choice"
	ids = [playlist["id"] for playlist, _ in results]
	results = import_csv_playlists(library, path)
	assert all(not created for _, created in results)
	assert [playlist["id"] for playlist, _ in results] == ids
	assert results[0][0]["tracks"][0]["preferred_video_id"] == "my-choice"
	assert len(results[0][0]["tracks"]) == 2
	assert not results[1][0]["tracks"][0]["preferred_video_id"]
	path.write_text("Playlist name,Track name,Artist name\nA,Shared,Artist\n", encoding="utf-8")
	assert import_csv_playlists(library, path)[0][0]["id"] == ids[0]


def test_single_csv_can_gain_second_playlist_without_losing_identity(tmp_path):
	from csvmusic.core.library import import_csv_playlists
	path = tmp_path / "multi.csv"
	path.write_text("Playlist name,Track name,Artist name\nA,Song,Artist\n", encoding="utf-8")
	library = new_library()
	old, _ = import_csv_playlist(library, path)
	old_id = old["id"]
	path.write_text("Playlist name,Track name,Artist name\nA,Song,Artist\nB,Song,Artist\n", encoding="utf-8")
	results = import_csv_playlists(library, path)
	assert results[0][0]["id"] == old_id
	assert len(library["playlists"]) == 2


def test_incomplete_rescan_retains_unseen_tracks_and_alternatives():
	library = new_library()
	add_playlist_urls(library, [URL])
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one"), _track("two")], reported_total=2)
	playlist["tracks"][1]["preferred_video_id"] = "chosen-alternative"
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")], reported_total=2, warning="Incomplete scan")
	assert len(playlist["tracks"]) == 2
	assert playlist["tracks"][1]["preferred_video_id"] == "chosen-alternative"
	assert playlist["last_diff"]["removed"] == 0
	assert "Retained 1" in playlist["scan_warning"]
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("one")], reported_total=1)
	assert len(playlist["tracks"]) == 1
	assert playlist["last_diff"]["removed"] == 1


def test_partial_rescan_does_not_duplicate_track_after_source_id_change():
	library = new_library()
	add_playlist_urls(library, [URL])
	merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("old")], reported_total=1)
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", [_track("new")], reported_total=2, warning="Incomplete scan")
	assert len(playlist["tracks"]) == 1
	assert playlist["last_diff"]["removed"] == 0


def test_rescan_flags_downloaded_wrong_title_and_remembers_acceptance(tmp_path):
	from csvmusic.core.library import download_match_fingerprint
	library = new_library()
	library.update(output_dir=str(tmp_path), format="mp3")
	add_playlist_urls(library, [URL])
	key = "611N3KSs459UD5IVPH1ES4"
	source = dict(_track("moon", "C Moon - 2018 Remaster"), artists="Wings")
	playlist = merge_playlist_scan(library, key, "Classics", [source])
	file = tmp_path / "wrong.mp3"
	file.write_bytes(b"existing audio")
	playlist["tracks"][0].update(downloaded_path=str(file), downloaded_video_id="wrong", downloaded_video_title="Daytime Nightime Suffering (2022 Remaster)")
	track = merge_playlist_scan(library, key, "Classics", [source])["tracks"][0]
	assert track["low_confidence_review"]
	assert "does not match" in track["match_review_reason"]
	assert file.read_bytes() == b"existing audio"
	track["accepted_match_fingerprint"] = download_match_fingerprint(track)
	track["low_confidence_review"] = False
	track["match_review_reason"] = None
	track = merge_playlist_scan(library, key, "Classics", [source])["tracks"][0]
	assert not track["low_confidence_review"]
	track["downloaded_video_title"] = "Another Wrong Song"
	assert merge_playlist_scan(library, key, "Classics", [source])["tracks"][0]["low_confidence_review"]


def test_rescan_match_review_respects_manual_choices_and_missing_metadata():
	from csvmusic.core.library import downloaded_match_warning
	track = {"title": "C Moon - 2018 Remaster", "downloaded_video_title": "C Moon (2022 Remaster)"}
	assert downloaded_match_warning(track) is None
	track["downloaded_video_title"] = "Different Title"
	track.update(preferred_selection_locked=True, preferred_video_id="manual", downloaded_video_id="manual")
	assert downloaded_match_warning(track) is None
	track["downloaded_video_id"] = "other"
	assert downloaded_match_warning(track)
	track["downloaded_video_title"] = ""
	assert downloaded_match_warning(track) is None


def test_full_track_count_with_metadata_warning_is_not_missing_tracks():
	from csvmusic.core.library import playlist_scan_label
	playlist = {"tracks": [{}] * 23, "reported_total": 23, "scan_warning": "Incomplete album metadata. Sign-in wall."}
	assert playlist_scan_label(playlist) == "Album metadata incomplete"
	playlist["scan_captured_count"] = 12
	assert playlist_scan_label(playlist) == "INCOMPLETE SCAN"
	playlist.pop("scan_captured_count")
	playlist["scan_warning"] = "Retained 11 previously scanned tracks until a complete rescan confirms removals."
	assert playlist_scan_label(playlist) == "INCOMPLETE SCAN"
	playlist["scan_warning"] = None
	assert playlist_scan_label(playlist) == ""


def test_review_matches_sort_a_downloaded_playlist_above_green_playlists():
	from csvmusic.core.library import ordered_playlists
	flagged = {"id": "old", "last_scanned_at": "2026-01-01", "added_at": "2026-01-01", "tracks": [{"low_confidence_review": True}]}
	green = {"id": "new", "last_scanned_at": "2026-12-01", "added_at": "2026-12-01", "tracks": [{}]}
	assert ordered_playlists({"playlists": [green, flagged]}) == [flagged, green]


def test_album_metadata_warning_names_only_saved_metadata_gaps():
	from csvmusic.core.library import playlist_scan_details
	playlist = {"reported_total": 2, "tracks": [{"title": "Complete", "album": "Album"}, {"title": "Needs album", "album": ""}], "scan_warning": "2 tracks still have incomplete album metadata."}
	details = playlist_scan_details(playlist)
	assert "This does not mean songs are missing" in details
	assert "Needs album" in details
	assert "Complete" not in details


def test_library_counts_unique_files_and_labels_duplicate_entries(tmp_path):
	from csvmusic.core.library import library_status
	from csvmusic.core.track_output import expected_track_path
	tracks = [{"title": "Song", "artists": "Artist", "playlist": "Test", "sp_id": "same"} for _ in range(2)]
	path = expected_track_path(tracks[0], tmp_path, "mp3")
	path.parent.mkdir()
	path.write_bytes(b"audio")
	library = {"output_dir": str(tmp_path), "format": "mp3", "playlists": [{"id": "test", "name": "Test", "tracks": tracks}]}
	counts = library_status(library, tmp_path, "mp3")["totals"]
	assert counts["downloaded"] == 2
	assert counts["unique_files"] == 1
	assert counts["shared_files"] == 1
	assert tracks[1]["shared_file_row"] == 1
	tracks[1]["sp_id"] = "different-recording"
	counts = library_status(library, tmp_path, "mp3")["totals"]
	assert counts["downloaded"] == 0
	assert counts["missing"] == 2
	assert path.read_bytes() == b"audio"


def test_collision_download_survives_save_and_rescan(tmp_path):
	from csvmusic.core.library import save_library, load_library, record_library_download_result, library_track_path
	library = new_library(output_dir=str(tmp_path))
	library["format"] = "mp3"
	add_playlist_urls(library, [URL])
	rows = [_track("first", "Same Song"), _track("second", "Same Song")]
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", rows)
	tracks = enabled_tracks(library)
	path = expected_track_path(tracks[0], tmp_path, "mp3")
	path.parent.mkdir()
	path.write_bytes(b"new audio")
	database = tmp_path / "library.json"
	save_library(database, library)
	record_library_download_result(database, "611N3KSs459UD5IVPH1ES4", tracks[0], downloaded=True)
	library = load_library(database)
	playlist = merge_playlist_scan(library, "611N3KSs459UD5IVPH1ES4", "Mix", list(reversed(rows)))
	assert library_status(library, tmp_path, "mp3")["totals"]["downloaded"] == 1
	found = next(track for track in playlist["tracks"] if track["sp_id"] == "first")
	assert library_track_path(found, tmp_path, "mp3") == path
