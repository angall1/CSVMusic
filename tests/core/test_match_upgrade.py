from csvmusic.core import ytmusic_match as matching
from csvmusic.core.match_upgrade import apply_match_upgrade, match_state, needs_match_upgrade


def candidate(title, artist, video_id="right", **extra):
	return dict(title=title, author=artist, videoId=video_id, source="music", **extra)


def test_wrong_artist_never_becomes_confident_from_duration_and_title():
	track = {"title": "Off The Grid", "artists": "Beastie Boys", "duration_ms": 180000}
	wrong = candidate("Off the Grid", "Moon", duration_seconds=180)
	right = candidate("Off the Grid", "Beastie Boys", duration_seconds=190)
	assert matching._score(track, wrong) < matching.CONFIDENCE_MIN
	assert matching._score(track, right) > matching._score(track, wrong)


def test_the_mix_up_album_is_not_a_remix_penalty():
	track = {"title": "Off The Grid", "artists": "Beastie Boys"}
	right = candidate("Off The Grid", "Beastie Boys", album={"name": "The Mix-Up"})
	assert "remix" not in matching._candidate_version_markers(right)
	assert matching._score(track, right) >= matching.CONFIDENCE_MIN


def test_tribute_artist_containing_original_name_is_not_original_artist():
	track = {"title": "I Fought the Law", "artists": "The Clash"}
	assert not matching.artist_matches(track, candidate("I Fought The Law", "The Clash Tribute Band"))


def test_artist_words_in_title_do_not_rescue_wrong_catalog_artist():
	track = {"title": "Take The Long Way Home - Remastered 2010", "artists": "Supertramp"}
	for bad in (candidate("Take The Long Way Home", "Roger Hodgson"), candidate("Karaoke - Take The Long Way Home - Supertramp", "Karaoke")):
		assert matching._score(track, bad) < matching.CONFIDENCE_MIN
	assert matching._score(track, candidate("Take The Long Way Home", "Supertramp")) >= matching.CONFIDENCE_MIN


def test_exact_identity_video_precedes_wrong_artist_music_in_manual_search(monkeypatch):
	track = {"title": "Song", "artists": "Artist"}
	wrong = candidate("Song", "Other", "wrong")
	right = candidate("Song", "Artist", "right")
	right["source"] = "videos"
	monkeypatch.setattr(matching, "YTMusic", lambda: None)
	monkeypatch.setattr(matching, "_rank_candidates", lambda *a, **k: [wrong, right])
	assert matching.more_candidates(track)[0]["videoId"] == "right"


def test_dub_and_rerecorded_variants_are_detected():
	for suffix in ("Dub", "Re-Recorded", '12" Version'):
		track = {"title": "Little Lies", "artists": "Fleetwood Mac"}
		assert matching._score(track, candidate("Little Lies", "Fleetwood Mac")) > matching._score(track, candidate(f"Little Lies ({suffix})", "Fleetwood Mac"))


def test_matching_mono_mix_words_cannot_hide_wrong_song():
	track = {"title": "Till the End of the Day - Mono Mix", "artists": "The Kinks"}
	wrong = candidate("Till Death Us Do Part (Mono Mix)", "The Kinks")
	assert not matching.title_matches(track, wrong)
	assert matching._score(track, wrong) < matching.CONFIDENCE_MIN


def test_remaster_label_does_not_outrank_clean_title_with_different_recording():
	track = {"title": "Nineteen Hundred And Eighty Five - 2010 Remaster", "artists": "Paul McCartney, Wings"}
	plain = candidate("Nineteen Hundred And Eighty Five", "Paul McCartney, Wings")
	alternate = candidate('Nineteen Hundred And Eighty Five (From "One Hand Clapping" Soundtrack / Remastered 2010)', "Paul McCartney, Wings")
	assert matching._score(track, plain) > matching._score(track, alternate)


def test_unknown_duration_does_not_auto_select_short_promotional_video():
	track = {"title": "Fox on the Run - Single Version", "artists": "Sweet"}
	clip = candidate('Fox On The Run - Exclusive "Record Store Day" 2017 Edition!', "Official Sweet Channel", duration_seconds=42)
	clip["source"] = "videos"
	assert matching._score(track, clip) < matching.CONFIDENCE_MIN


def test_feature_credits_satisfy_guest_artist_without_weakening_primary_artist():
	track = {"title": "Troublemaker (feat. Flo Rida)", "artists": "Olly Murs, Flo Rida"}
	right = candidate("Troublemaker (feat. Flo Rida)", "Olly Murs")
	assert matching.identity_matches(track, right)
	assert matching._score(track, right) >= matching.CONFIDENCE_MIN
	assert not matching.artist_matches(track, candidate("Troublemaker (feat. Olly Murs, Flo Rida)", "Unknown Cover Band"))


def test_with_and_feat_are_equivalent_credits_not_title_mismatches():
	track = {"title": "Boogie Wonderland (with The Emotions)", "artists": "Earth, Wind & Fire, The Emotions"}
	assert matching.identity_matches(track, candidate("Boogie Wonderland (feat. The Emotions)", "Earth, Wind & Fire"))


def test_artist_named_the_the_is_not_empty_after_normalization():
	track = {"title": "This Is the Day", "artists": "The The"}
	assert matching.identity_matches(track, candidate("This Is the Day", "The The"))
	assert not matching.artist_matches(track, candidate("This Is the Day", "The Clash"))


def test_accented_credit_matches_unaccented_catalog_credit():
	track = {"title": "The Shade of the Mango Tree", "artists": "Luiz Bonfá"}
	assert matching.identity_matches(track, candidate("The Shade of the Mango Tree", "Luiz Bonfa"))


def test_omitted_rerecording_label_is_not_automatic_proof_of_original():
	from csvmusic.core.match_upgrade import better_match
	track = dict(title="You Spin Me Round", artists="Dead Or Alive", downloaded_video_id="old", downloaded_video_title="You Spin Me Round (Re-Recorded)", downloaded_video_publisher="Dead Or Alive")
	assert needs_match_upgrade(track)
	assert not better_match(track, candidate("You Spin Me Round", "Dead Or Alive"))


def bad_track():
	return dict(title="Blue Monday", artists="New Order", downloaded_video_id="old", downloaded_video_title="Fine Time", downloaded_video_publisher="New Order")


def test_approved_upgrade_queues_replacement_without_overwriting_download_history():
	track = bad_track()
	assert apply_match_upgrade(track, match_state(track), candidate("Blue Monday", "New Order"))
	assert track["force_redownload"]
	assert track["preferred_video_id"] == "right"
	assert track["downloaded_video_id"] == "old"


def test_locked_accepted_and_changed_rows_are_not_rematched():
	for field in ("preferred_selection_locked", "accepted_match_fingerprint", "force_redownload"):
		track = bad_track()
		track[field] = True
		assert not needs_match_upgrade(track)
	track = bad_track()
	original = match_state(track)
	track["title"] = "Changed"
	assert not apply_match_upgrade(track, original, candidate("Blue Monday", "New Order"))
