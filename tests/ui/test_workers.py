import pathlib

from csvmusic.ui import workers


def test_playlist_files_rebuilt_without_search_or_download(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	track = dict(worker.tracks_override[0], album="Album")
	path = tmp_path / "Test Playlist" / "custom name.mp3"
	path.parent.mkdir()
	path.write_bytes(b"existing audio")
	track["downloaded_path"] = str(path)
	worker.tracks_override = []
	worker.m3u_tracks_override = [track]
	worker.write_m3u8 = True
	monkeypatch.setattr(workers, "YTMusic", lambda: (_ for _ in ()).throw(AssertionError("Must not search")))
	results = []
	worker.sig_done.connect(lambda message, *args: results.append(message))
	worker.run()
	assert results == ["Playlist files updated. No song downloads needed."]
	manifest = path.parent / "Test Playlist.m3u8"
	assert "custom name.mp3" in manifest.read_text(encoding="utf-8")
	manifest.write_text("old removed song.mp3", encoding="utf-8")
	worker.run()
	assert "old removed song.mp3" not in manifest.read_text(encoding="utf-8")
	assert path.read_bytes() == b"existing audio"


def test_certificate_error_stops_batch_after_first_search(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	worker.tracks_override *= 5
	calls = []
	warnings = []
	results = []
	def fail():
		calls.append(True)
		raise RuntimeError("CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate")
	monkeypatch.setattr(workers, "YTMusic", fail)
	worker.sig_warning.connect(warnings.append)
	worker.sig_track_result.connect(lambda row, payload: results.append(payload))
	worker.run()
	assert len(calls) == len(results) == 1
	assert "administrator" in warnings[0]
	assert "Do not disable" in results[0]["error"]


def test_pipeline_preserves_age_error_and_continues_next_track(monkeypatch, tmp_path):
	from csvmusic.core.downloader import AgeRestrictedError, age_restriction_message
	worker = _pipeline(tmp_path, force_download=True)
	worker.tracks_override.append(dict(worker.tracks_override[0], title="Next song"))
	monkeypatch.setattr(worker, "_force_download_candidates", lambda track, options: options)
	worker.row_indices = [0, 1]
	results = []
	calls = []
	worker.sig_track_result.connect(lambda row, payload: results.append(payload))
	monkeypatch.setattr(workers, "YTMusic", lambda: object())
	monkeypatch.setattr(workers, "find_best", lambda _yt, _track: _low_confidence_result())
	monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
	monkeypatch.setattr(worker, "_ordered_force_candidates", lambda *args: [{"videoId": "restricted"}, {"videoId": "other"}])
	message = age_restriction_message(using_cookies=False)
	def fail(video_id, *args):
		calls.append(video_id)
		raise AgeRestrictedError(message)
	monkeypatch.setattr(worker, "_download_with_profile", fail)
	worker.run()
	assert calls == ["restricted", "restricted"]
	assert len(results) == 2
	assert all(result["downloaded"] is False and result["error"] == message for result in results)


def _pipeline(tmp_path: pathlib.Path, *, force_download: bool, fmt: str = "mp3", disable_aac_pns: bool = False) -> workers.PipelineWorker:
	return workers.PipelineWorker(
		csv_path="",
		out_dir=str(tmp_path),
		playlist="Test Playlist",
		fmt=fmt,
		write_m3u8=False,
		write_m3u_plain=False,
		embed_art=False,
		yt_dlp_path=None,
		ffmpeg_path_override=None,
		cookies_browser=None,
		cookies_file=None,
		force_download=force_download,
		tracks_override=[{
			"title": "Complicated",
			"artists": "Avril Lavigne",
			"playlist": "Test Playlist",
			"duration_ms": 244000,
		}],
		row_indices=[0],
		disable_aac_pns=disable_aac_pns,
	)


def _low_confidence_result():
	option = {
		"videoId": "test-video",
		"title": "Complicated",
		"author": "Avril Lavigne",
		"source": "music",
		"score": 0.4,
	}
	return None, 0.4, [option]


def test_force_download_uses_best_low_confidence_candidate(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=True)
	results = []
	finished = []
	worker.sig_track_result.connect(lambda row, payload: results.append((row, payload)))
	worker.sig_done.connect(lambda message, done, skipped, failed: finished.append((message, done, skipped, failed)))

	monkeypatch.setattr(workers, "YTMusic", lambda: object())
	monkeypatch.setattr(workers, "find_best", lambda _yt, _track: _low_confidence_result())
	monkeypatch.setattr(workers, "yt_thumbnail_bytes", lambda _video_id: None)
	monkeypatch.setattr(workers, "tag_file", lambda *_args, **_kwargs: None)
	monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)

	def fake_download(_video_id, destination, base_name, _profile):
		path = destination / f"{base_name}.mp3"
		path.write_bytes(b"audio")
		return path

	monkeypatch.setattr(worker, "_download_with_profile", fake_download)
	worker.run()

	assert len(results) == 1
	assert results[0][1]["downloaded"] is True
	assert results[0][1]["forced_match"] is True
	assert results[0][1]["match"]["videoId"] == "test-video"
	assert len(finished[0][1]) == 1
	assert finished[0][2] == []
	assert finished[0][3] == []


def test_low_confidence_candidate_is_skipped_without_force(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	results = []
	finished = []
	worker.sig_track_result.connect(lambda row, payload: results.append((row, payload)))
	worker.sig_done.connect(lambda message, done, skipped, failed: finished.append((message, done, skipped, failed)))

	monkeypatch.setattr(workers, "YTMusic", lambda: object())
	monkeypatch.setattr(workers, "find_best", lambda _yt, _track: _low_confidence_result())
	monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
	worker.run()

	assert len(results) == 1
	assert results[0][1]["skipped"] is True
	assert results[0][1]["downloaded"] is False
	assert finished[0][1] == []
	assert len(finished[0][2]) == 1
	assert finished[0][3] == []


def test_track_volume_gain_is_added_to_global_processing(tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	worker.audio_processing = {"enabled": True, "normalize": True, "volume_gain": 2, "bass_gain": 1}
	worker._set_track_audio_processing({"audio_volume_gain": -5})

	assert worker._active_audio_processing == {
		"enabled": True,
		"normalize": True,
		"volume_gain": -3,
		"bass_gain": 1,
	}


def test_track_volume_gain_enables_processing_without_global_equalizer(tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	worker._set_track_audio_processing({"audio_volume_gain": 4})

	assert worker._active_audio_processing["enabled"] is True
	assert worker._active_audio_processing["volume_gain"] == 4


def test_library_artwork_falls_back_to_youtube_thumbnail(monkeypatch):
	track = {"cover_url": "https://example.invalid/cover.jpg", "library_path": "library.json"}
	monkeypatch.setattr(workers, "cover_art_url_bytes", lambda _url: None)
	monkeypatch.setattr(workers, "yt_thumbnail_bytes", lambda video_id: f"thumbnail:{video_id}".encode())

	assert workers._track_cover_bytes(track, "video-123") == b"thumbnail:video-123"


def test_source_artwork_is_preferred_over_youtube_thumbnail(monkeypatch):
	monkeypatch.setattr(workers, "cover_art_url_bytes", lambda _url: b"source-art")
	monkeypatch.setattr(workers, "yt_thumbnail_bytes", lambda _video_id: b"youtube-art")

	assert workers._track_cover_bytes({"cover_url": "https://example.test/cover.jpg"}, "video-123") == b"source-art"


def test_preferred_music_link_records_song_title_instead_of_url(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	worker.tracks_override[0]["preferred_video_id"] = "selected-video"
	worker.tracks_override[0]["preferred_video_label"] = "https://music.youtube.com/watch?v=selected-video"
	results = []
	worker.sig_track_result.connect(lambda _row, payload: results.append(payload))
	def fail_search_initialization():
		raise AssertionError("A direct link must not initialize the search service")
	monkeypatch.setattr(workers, "YTMusic", fail_search_initialization)
	monkeypatch.setattr(workers, "cover_art_url_bytes", lambda _url: None)
	monkeypatch.setattr(workers, "yt_thumbnail_bytes", lambda _video_id: None)
	monkeypatch.setattr(workers, "tag_file", lambda *_args, **_kwargs: None)
	monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)

	def fake_download(_video_id, destination, base_name, _profile):
		path = destination / f"{base_name}.mp3"
		path.write_bytes(b"audio")
		return path

	monkeypatch.setattr(worker, "_download_with_profile", fake_download)
	worker.run()

	assert results[0]["downloaded"] is True
	assert results[0]["match"]["title"] == "Complicated"


def test_redownload_rewrites_m3u_from_complete_existing_manifest(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=True)
	current = worker.tracks_override[0]
	current["preferred_video_id"] = "replacement-video"
	current["preferred_video_label"] = "Replacement Video"
	existing = {
		"title": "Existing Song",
		"artists": "Artist",
		"playlist": "Test Playlist",
	}
	playlist_dir = tmp_path / "Test Playlist"
	playlist_dir.mkdir()
	existing_path = playlist_dir / "07- Artist - Existing Song.mp3"
	existing_path.write_bytes(b"existing")
	existing["downloaded_path"] = str(existing_path)
	worker.m3u_tracks_override = [existing, current]
	worker.write_m3u8 = True
	written = []
	monkeypatch.setattr(workers, "YTMusic", lambda: object())
	monkeypatch.setattr(workers, "cover_art_url_bytes", lambda _url: None)
	monkeypatch.setattr(workers, "yt_thumbnail_bytes", lambda _video_id: None)
	monkeypatch.setattr(workers, "tag_file", lambda *_args, **_kwargs: None)
	monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
	monkeypatch.setattr(workers, "write_m3u", lambda _root, _name, tracks, _ext, **_kwargs: written.append(list(tracks)) or (playlist_dir / "Test Playlist.m3u8"))

	def fake_download(_video_id, destination, base_name, _profile):
		path = destination / f"{base_name}.mp3"
		path.write_bytes(b"replacement")
		return path

	monkeypatch.setattr(worker, "_download_with_profile", fake_download)
	worker.run()

	assert [[track["title"] for track in tracks] for tracks in written] == [["Existing Song", "Complicated"]]
	assert written[0][0]["playlist_media_path"] == str(existing_path)


def test_pipeline_forwards_stereo_preference(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=False)
	worker.force_lr_stereo = True
	calls = []
	monkeypatch.setattr(workers, "download_mp3", lambda *args, **kwargs: calls.append(kwargs))
	worker._download_with_profile_impl("video", tmp_path, "song", workers.YOUTUBE_MITIGATION_NONE)
	assert calls[0]["force_lr_stereo"] is True


def test_batch_and_single_workers_forward_m4a_pns_setting(monkeypatch, tmp_path):
	from unittest.mock import Mock

	download = Mock(return_value=tmp_path / "track.m4a")
	monkeypatch.setattr(workers, "download_m4a", download)
	monkeypatch.setattr(workers, "_track_cover_bytes", lambda *_: None)
	monkeypatch.setattr(workers, "tag_file", lambda *args, **kwargs: None)
	batch = _pipeline(tmp_path, force_download=False, fmt="m4a", disable_aac_pns=True)
	batch._download_with_profile("video", tmp_path, "track", workers.YOUTUBE_MITIGATION_NONE)
	single = workers.SingleDownloadWorker(
		0, batch.tracks_override[0], {"videoId": "video"}, str(tmp_path), "m4a",
		False, None, None, None, None, disable_aac_pns=True,
	)
	single.run()
	assert [call.kwargs["disable_aac_pns"] for call in download.call_args_list] == [True, True]


def test_force_download_rejects_unrelated_title(monkeypatch, tmp_path):
	worker = _pipeline(tmp_path, force_download=True)
	track = worker.tracks_override[0]
	wrong = {"videoId": "wrong", "title": "Another Song", "author": "Avril Lavigne - Topic", "source": "music", "score": 0.39}
	assert worker._force_download_candidates(track, [wrong]) == []
	monkeypatch.setattr(workers, "YTMusic", lambda: object())
	monkeypatch.setattr(workers, "find_best", lambda *_args: (None, 0.39, [wrong]))
	monkeypatch.setattr(workers.time, "sleep", lambda *_args: None)
	monkeypatch.setattr(worker, "_download_with_profile", lambda *_args: pytest.fail("Unrelated song must not download"))
	results = []
	worker.sig_track_result.connect(lambda row, result: results.append(result))
	worker.run()
	assert results[0]["skipped"]
	assert not results[0]["downloaded"]


def test_verification_stops_batch_and_limits_retry_to_original_song(monkeypatch, tmp_path):
	for choice in ("cancel", "blocked", "success"):
		worker = _pipeline(tmp_path, force_download=True)
		worker.cookies_file = "original"
		worker.tracks_override[0].update(title="Test", artists="Artist", preferred_video_id="original-id")
		worker.tracks_override.append(dict(worker.tracks_override[0], title="Other", preferred_video_id="other-id"))
		worker.row_indices = [0, 1]
		calls, prompts, results = [], [], []
		worker.sig_track_result.connect(lambda row, payload: results.append(payload))
		monkeypatch.setattr(worker, "_ordered_force_candidates", lambda *args: [{"videoId": "original-id"}, {"videoId": "fallback"}])
		monkeypatch.setattr(workers, "_track_cover_bytes", lambda *_: None)
		monkeypatch.setattr(workers, "tag_file", lambda *a, **kw: None)
		def prompt(request):
			prompts.append(request)
			if choice == "cancel":
				return False
			request.path.write_text("mock session")
			return True
		def operation(vid, folder, base, profile):
			calls.append(vid)
			if len(calls) == 1 or choice == "blocked":
				raise workers.VerificationRequired("YouTube asked for bot verification.")
			assert worker.cookies_file == str(prompts[0].path)
			path = folder / "test.mp3"
			path.write_bytes(b"test")
			return path
		monkeypatch.setattr(worker, "_ask_verification", prompt)
		monkeypatch.setattr(worker, "_download_with_profile", operation)
		worker.run()
		assert calls == ["original-id"] * (1 if choice == "cancel" else 2)
		assert len(prompts) == 1 and not prompts[0].path.exists()
		assert worker.cookies_file == "original"
		assert len(results) == 1 and results[0]["downloaded"] == (choice == "success")


def test_worker_prompts_on_gui_thread_and_waits_for_confirmation(monkeypatch, tmp_path, qt_application):
	from PySide6.QtCore import QEventLoop, QTimer, QThread
	from PySide6.QtWidgets import QWidget
	from csvmusic.ui import youtube_popup
	parent = QWidget()
	worker = _pipeline(tmp_path, force_download=True)
	worker.setParent(parent)
	worker.tracks_override[0]["preferred_video_id"] = "test-id"
	seen = []
	class Prompt:
		def __init__(self, owner, retry_path, track_name):
			seen.append((owner, QThread.currentThread(), retry_path))
			self.cookie_path = str(retry_path)
		def exec(self):
			pathlib.Path(self.cookie_path).write_text("mock session")
			return 1
		def deleteLater(self):
			pass
	monkeypatch.setattr(youtube_popup, "sign_in_dialog", Prompt)
	calls = []
	def operation(*args):
		calls.append(worker.cookies_file)
		raise workers.VerificationRequired("blocked")
	monkeypatch.setattr(worker, "_download_with_profile", operation)
	loop = QEventLoop()
	worker.finished.connect(loop.quit)
	QTimer.singleShot(5000, loop.quit)
	worker.start()
	loop.exec()
	assert worker.wait(1000)
	assert len(seen) == 1 and seen[0][:2] == (parent, qt_application.thread())
	assert calls == [None, str(seen[0][2])]
	assert not seen[0][2].exists()


def test_advanced_metadata_reaches_export_and_library_payload(tmp_path, monkeypatch):
	worker = _pipeline(tmp_path, force_download=False)
	worker.advanced_metadata = True
	worker.offline_metadata = True
	track = {"title": "Example", "artists": "Artist"}
	def tag(path, meta, cover, **kwargs):
		assert kwargs["advanced_metadata"] and kwargs["offline_metadata"]
		return {"tempo": "110.5", "camelot": "8B"}
	monkeypatch.setattr(workers, "tag_file", tag)
	worker._tag_export(tmp_path / "example.mp3", track, None)
	assert track["exported_metadata"] == {"tempo": "110.5", "camelot": "8B"}
