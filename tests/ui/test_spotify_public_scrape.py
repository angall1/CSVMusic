from csvmusic.ui.spotify_public_scrape import jittered_scroll_delay_ms, metadata_gap_positions, normalized_capture, ordered_playlist_tracks, recover_single_missing_position


def test_normalized_capture_maps_public_row():
	assert normalized_capture({
		"id": "track-id",
		"position": 7,
		"title": " Song ",
		"artists": ["Artist One", "Artist Two"],
		"album": "Album",
		"cover_url": "https://i.scdn.co/image/cover",
	}) == {
		"id": "track-id",
		"position": 7,
		"title": "Song",
		"artists": "Artist One, Artist Two",
		"album": "Album",
		"cover_url": "https://i.scdn.co/image/cover",
	}


def test_playlist_position_filter_excludes_recommendations_and_orders_rows():
	tracks = [
		{"id": "recommended", "position": None},
		{"id": "second", "position": 2},
		{"id": "outside", "position": 4},
		{"id": "first", "position": 1},
	]
	assert [track["id"] for track in ordered_playlist_tracks(tracks, 3)] == ["first", "second"]


def test_normalized_capture_rejects_missing_identity():
	assert normalized_capture({"title": "Song"}) is None


def test_production_scroll_jitter_centers_on_moderate_interval():
	values = [jittered_scroll_delay_ms(350) for _ in range(100)]
	assert all(322 <= value <= 378 for value in values)


def test_metadata_verification_ignores_recommendations_beyond_reported_total():
	tracks = [
		{"album": "Album", "cover_url": "album-cover"},
		{"album": "Album 2", "cover_url": "album-cover-2"},
		{"album": "", "cover_url": "playlist-cover"},
	]

	assert metadata_gap_positions(tracks, "playlist-cover", reported_total=2) == []


def test_metadata_verification_reports_incomplete_playlist_rows():
	tracks = [
		{"album": "Album", "cover_url": "album-cover"},
		{"album": "", "cover_url": "playlist-cover"},
	]

	assert metadata_gap_positions(tracks, "playlist-cover", reported_total=2) == [2]


def test_single_positionless_final_track_is_recovered():
	existing = {
		str(position): {"id": str(position), "position": position}
		for position in range(1, 53)
	}
	captured = [{"id": "last-track", "position": None, "title": "Final Song"}]

	recovered = recover_single_missing_position(captured, existing, 53)

	assert recovered[0]["position"] == 53


def test_ambiguous_positionless_tracks_are_not_guessed():
	existing = {"1": {"id": "1", "position": 1}}
	captured = [
		{"id": "unknown-a", "position": None},
		{"id": "unknown-b", "position": None},
	]

	recovered = recover_single_missing_position(captured, existing, 2)

	assert all(track["position"] is None for track in recovered)


def test_scan_rewinds_for_internal_gaps_and_bounds_retries(monkeypatch):
	from types import SimpleNamespace
	from unittest.mock import Mock
	from csvmusic.ui import spotify_public_scrape as module
	monkeypatch.setattr(module, "log", lambda message: None)
	missing = {276, 277, *range(376, 391)}
	tracks = {str(i): {"id": str(i), "position": i} for i in range(1, 433) if i not in missing}
	scan = SimpleNamespace(
		running=True, tracks=tracks, reported_total=432, playlist_cover_url="cover",
		capture_requested_scroll=False, last_visible_positions=(), stalled=80,
		next_should_scroll=False, iteration=114, base_scroll_interval_ms=350,
		timer=Mock(), browser_timeout=Mock(), session_id="test", baseline_count=100, scrape_progress=Mock(),
		playlist_name="Classics", status=Mock(), recovery_passes=0,
		_metadata_gap_positions=lambda: [], _stalled_safety_limit=lambda: 80,
		_iteration_safety_limit=lambda: 300, _append_rendered_tracks=Mock(), _finish=Mock(),
	)
	module.SpotifyPublicScrapeDialog._capture_finished(scan, {"tracks": []})
	assert scan.recovery_passes == 1
	assert scan.rewind_pending and scan.next_should_scroll
	assert len(scan.tracks) == 415
	scan._finish.assert_not_called()
	scan.stalled = 80
	module.SpotifyPublicScrapeDialog._capture_finished(scan, {"tracks": []})
	scan._finish.assert_called_once()


def test_invalid_capture_responses_stop_after_bounded_retries(monkeypatch):
	from types import SimpleNamespace
	from unittest.mock import Mock
	from csvmusic.ui import spotify_public_scrape as module
	monkeypatch.setattr(module, "log", lambda message: None)
	scan = SimpleNamespace(running=True, invalid_captures=0, browser_timeout=Mock(), status=Mock(), session_id="test", iteration=0, _finish=Mock())
	for _ in range(4):
		module.SpotifyPublicScrapeDialog._capture_finished(scan, None)
	scan._finish.assert_not_called()
	module.SpotifyPublicScrapeDialog._capture_finished(scan, None)
	scan._finish.assert_called_once()


def test_empty_scan_emits_error_and_stops_watchdog(qt_application):
	from csvmusic.ui.spotify_public_scrape import SpotifyPublicScrapeDialog
	scan = SpotifyPublicScrapeDialog()
	results = []
	scan.scrape_finished.connect(results.append)
	scan.running = True
	scan.browser_timeout.start()
	scan._finish("No public rows found")
	assert results[0]["error"] == "No public rows found"
	assert not scan.browser_timeout.isActive()
	scan.dispose()


def test_sign_in_wall_explains_private_playlists_and_recovery(qt_application):
	from csvmusic.ui.spotify_public_scrape import SpotifyPublicScrapeDialog
	scan = SpotifyPublicScrapeDialog()
	results = []
	scan.scrape_finished.connect(results.append)
	scan.running = True
	scan.stalled = 39
	scan.capture_requested_scroll = False
	scan._capture_finished({"tracks": [], "signInWall": True})
	message = results[0]["error"]
	assert "may be private" in message
	assert "make it public" in message
	assert "Add CSV" in message
	assert "YouTube account does not grant access" in message
	scan.dispose()


def test_spotify_header_settles_from_108_to_107():
	from csvmusic.ui.spotify_public_scrape import confirmed_playlist_total
	tracks = [{"position": i} for i in range(1, 108)]
	result = {"reportedTotal": 107, "gridRows": 108}
	pending = (None, 0)
	for expected in (108, 108, 107):
		total, pending = confirmed_playlist_total(108, result, tracks, (106, 107), pending)
		assert total == expected
	for rows, visible, override in (
		(tracks[1:], (107,), {}),
		(tracks + [{"position": 108}], (107,), {}),
		(tracks, (106,), {}),
		(tracks, (107,), {"gridRows": 109}),
		(tracks, (107,), {"signInWall": True}),
		(tracks[:-1] + [{"position": 106}], (107,), {}),
	):
		assert confirmed_playlist_total(108, {**result, **override}, rows, visible, (107, 2)) == (108, (None, 0))

def test_stale_total_does_not_rewind_or_mark_complete(qt_application):
	from csvmusic.ui.spotify_public_scrape import SpotifyPublicScrapeDialog
	scan = SpotifyPublicScrapeDialog()
	scan.running = True
	scan.reported_total = 108
	scan.tracks = {f"{i}:song{i}": {"position": i, "id": f"song{i}", "title": "Song", "artists": "Artist", "album": "Album", "cover_url": "art"} for i in range(1, 108)}
	scan.last_visible_positions = (107,)
	results = []
	scan.scrape_finished.connect(results.append)
	for _ in range(8):
		scan.capture_requested_scroll = scan.next_should_scroll
		scan._capture_finished({"tracks": [dict(scan.tracks["107:song107"], artists=["Artist"])], "reportedTotal": 108, "gridRows": 109})
		if results:
			break
	assert len(results) == 1
	assert not results[0]["complete"]
	assert len(results[0]["tracks"]) == 107
	assert results[0]["reported_total"] == 108
	assert scan.recovery_passes == 0
	scan.dispose()


def test_preview_does_not_cap_large_playlist(qt_application, monkeypatch):
	from csvmusic.ui.spotify_public_scrape import SpotifyPublicScrapeDialog
	from types import SimpleNamespace
	for grid, header in ((126, None), (None, None), (126, 100), (101, 100)):
		scan = SpotifyPublicScrapeDialog()
		scan.running = True
		monkeypatch.setattr(scan, "_open_public_page", lambda *_: None)
		rows = [{"track_no": i, "sp_id": str(i), "title": "Song", "artists": "Artist",
			"album": "Album", "cover_url": "art"} for i in range(1, 101)]
		results = []
		scan.scrape_finished.connect(results.append)
		try:
			scan._baseline_finished(True, SimpleNamespace(tracks=rows, total_count=100, warning="preview"), "", "mock")
			assert scan.reported_total is None
			n = 100 if grid == 101 else 101
			scan._capture_finished({"reportedTotal": header, "gridRows": grid, "atEnd": n == 100,
				"tracks": [{"id": str(n), "position": n, "title": "Song", "artists": ["Artist"], "album": "Album", "cover_url": "art"}]})
			assert len(scan.tracks) == n
			if n == 100:
				assert results[0]["complete"]
			else:
				assert not results
				assert scan.reported_total == (125 if grid else None)
		finally:
			scan.running = False
			scan.dispose()
