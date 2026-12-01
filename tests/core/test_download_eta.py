from csvmusic.core.download_eta import DownloadETA


def test_eta_adapts_to_speed_and_finishes():
	now = [0]
	eta = DownloadETA(10, clock=lambda: now[0])
	assert "estimating" in eta.text()
	assert eta.clock_text() == "--:--:--"
	now[0] = 60
	eta.update(1, 10)
	assert "9 min" in eta.text()
	assert eta.clock_text() == "00:09:00"
	now[0] = 70
	eta.update(2, 10)
	assert "4 min" in eta.text()
	eta.update(10, 10)
	assert "Finishing" in eta.text()
	assert eta.clock_text() == "--:--:--"


def test_stalls_and_duplicate_progress_do_not_reset_measurements():
	now = [0]
	eta = DownloadETA(5, clock=lambda: now[0])
	now[0] = 30
	eta.update(1, 5)
	now[0] = 180
	eta.update(1, 5)
	assert len(eta.samples) == 1
	assert "slower" in eta.text()
	assert "8 min" in eta.text()
