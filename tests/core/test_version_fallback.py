from csvmusic.core import ytmusic_match as m


class Catalog:
	def __init__(self, songs):
		self.songs = songs
	def search(self, query, filter, limit):
		return self.songs if filter == "songs" else []


def song(title, video_id="right", artist="The Kinks", seconds=200):
	return dict(title=title, videoId=video_id, artists=[{"name":artist}], duration_seconds=seconds)


def test_dead_end_street_accepts_plain_version_and_rejects_wrong_song():
	track = dict(title="Dead End Street - Mono Mix", artists="The Kinks")
	best, score, _ = m.find_best(Catalog([song("Too Much on My Mind (Stereo Mix)", "wrong"), song("Dead End Street")]), track)
	assert best["videoId"] == "right"
	assert score >= m.CONFIDENCE_MIN


def test_requested_mono_still_beats_stereo_when_both_are_available():
	track = dict(title="Dead End Street - Mono Mix", artists="The Kinks")
	best, _, _ = m.find_best(Catalog([song("Dead End Street (Stereo Mix)", "stereo"), song("Dead End Street (Mono Mix)", "mono")]), track)
	assert best["videoId"] == "mono"


def test_missing_extended_version_can_fall_back_to_same_song_different_duration():
	track = dict(title="Song - Extended Version", artists="Artist", duration_ms=420000)
	best, _, _ = m.find_best(Catalog([song("Song", artist="Artist", seconds=240)]), track)
	assert best["videoId"] == "right"


def test_twelve_inch_label_does_not_block_title_identity():
	track = dict(title='Hot Stuff - 12" Version', artists="Donna Summer")
	best, _, _ = m.find_best(Catalog([song("Hot Stuff", artist="Donna Summer")]), track)
	assert best["videoId"] == "right"
