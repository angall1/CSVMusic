from csvmusic.core.library import track_needs_match_review


def test_queued_replacement_is_not_a_second_review_task():
	track = {"low_confidence_review": True, "force_redownload": True}
	assert not track_needs_match_review(track)
	# Keep the original flag so cancelling the replacement restores the review.
	track["force_redownload"] = False
	assert track_needs_match_review(track)


def test_mixed_playlist_counts_only_actionable_reviews():
	tracks = [
		{"low_confidence_review": True},
		{"low_confidence_review": True, "force_redownload": True},
		{"low_confidence_review": False},
	]
	assert sum(track_needs_match_review(t) for t in tracks) == 1
