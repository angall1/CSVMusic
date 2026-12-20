# tabs only
import pathlib

from csvmusic.core.track_output import duplicate_output_rows, expected_track_path, plan_track_outputs


def _track(title: str, artist: str = "Artist") -> dict:
	return {"title": title, "artists": artist, "playlist": "Playlist"}


def test_duplicate_output_rows_maps_repeated_entries_to_first_row(tmp_path: pathlib.Path) -> None:
	tracks = [_track("One"), _track("Two"), _track("One")]

	duplicates = duplicate_output_rows(tracks, tmp_path, "m4a")

	assert duplicates == {2: 0}


def test_duplicate_output_rows_keeps_different_artists_separate(tmp_path: pathlib.Path) -> None:
	tracks = [_track("One", "Artist A"), _track("One", "Artist B")]

	assert duplicate_output_rows(tracks, tmp_path, "mp3") == {}


def test_output_plan_reconciles_playlist_rows_with_physical_files(tmp_path: pathlib.Path) -> None:
	unique_tracks = [_track(f"Song {index}") for index in range(1442)]
	duplicate_tracks = [dict(unique_tracks[index]) for index in range(60)]
	tracks = unique_tracks + duplicate_tracks
	for track in unique_tracks[:1434]:
		path = expected_track_path(track, tmp_path, "m4a")
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(b"audio")

	plan = plan_track_outputs(tracks, tmp_path, "m4a")

	assert plan.total_rows == 1502
	assert plan.unique_file_rows == 1442
	assert len(plan.existing_rows) == 1434
	assert len(plan.queued_rows) == 8
	assert len(plan.duplicate_rows) == 60


def test_output_plan_separates_sanitized_filename_collisions(tmp_path: pathlib.Path) -> None:
	tracks = [_track("Question"), _track("Question\x01")]

	plan = plan_track_outputs(tracks, tmp_path, "mp3")

	assert plan.queued_rows == (0, 1)
	assert plan.duplicate_rows == {}


def test_output_plan_queues_forced_redownload_when_file_exists(tmp_path: pathlib.Path) -> None:
	track = _track("Replace Me")
	path = expected_track_path(track, tmp_path, "m4a")
	path.parent.mkdir(parents=True)
	path.write_bytes(b"old audio")
	track["force_redownload"] = True

	plan = plan_track_outputs([track], tmp_path, "m4a")

	assert plan.existing_rows == ()
	assert plan.queued_rows == (0,)


def test_expected_track_path_supports_optional_number_prefix(tmp_path: pathlib.Path) -> None:
	track = _track("Opening Song")
	track["filename_prefix_number"] = 1
	track["filename_prefix_width"] = 2

	assert expected_track_path(track, tmp_path, "mp3").name == "01- Artist - Opening Song.mp3"


def test_distinct_releases_get_stable_names_and_preserve_old_file(tmp_path):
	tracks = [dict(_track("Song"), sp_id="one", album="Album"), dict(_track("Song"), sp_id="two", album="Single")]
	old = expected_track_path(tracks[0], tmp_path, "mp3")
	old.parent.mkdir()
	old.write_bytes(b"original")
	for track in tracks:
		track["downloaded_path"] = str(old)
	plan = plan_track_outputs(tracks, tmp_path, "mp3")
	assert plan.queued_rows == (0, 1)
	paths = [expected_track_path(track, tmp_path, "mp3") for track in tracks]
	assert paths[0] != paths[1]
	assert all(not track["downloaded_path"] for track in tracks)
	plan_track_outputs(list(reversed(tracks)), tmp_path, "mp3")
	assert paths == [expected_track_path(track, tmp_path, "mp3") for track in tracks]
	assert old.read_bytes() == b"original"


def test_collision_names_are_used_in_m3u(tmp_path):
	from csvmusic.core.downloader import write_m3u
	tracks = [dict(_track("Song"), sp_id="one", album="Album"), dict(_track("Song"), sp_id="two", album="Single")]
	plan_track_outputs(tracks, tmp_path, "mp3")
	manifest = write_m3u(tmp_path, "Playlist", tracks, "mp3")
	lines = manifest.read_text(encoding="utf-8").splitlines()
	for track in tracks:
		assert expected_track_path(track, tmp_path, "mp3").name in lines
