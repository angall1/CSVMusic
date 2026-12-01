# tabs only
import json
import pytest

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWebEngineCore import QWebEnginePage

from csvmusic.ui.spotify_public_scrape import _CAPTURE_SCRIPT


@pytest.mark.parametrize("multiplier,expected_scroll", [(0, 80), (1.4, 230), (-1, 0)])
def test_capture_excludes_numeric_recommendation_and_sidebar_links(qt_application, multiplier, expected_scroll):
	page = QWebEnginePage()
	loop = QEventLoop()
	results = []
	def capture(_ok):
		script = _CAPTURE_SCRIPT.replace("__SHOULD_SCROLL__", "true" if multiplier else "false")
		script = script.replace("__MIN_SCROLL_PX__", "650").replace("__SCROLL_MULTIPLIER__", str(multiplier))
		script = """(() => {
			document.querySelector('.os-viewport').scrollTop = 80;
			const capture = JSON.parse(""" + script + """);
			capture.scrollTop = document.querySelector('.os-viewport').scrollTop;
			capture.viewportHeight = document.querySelector('.os-viewport').clientHeight;
			capture.outerScrollTop = document.querySelector('main').scrollTop;
			return JSON.stringify(capture);
		})()"""
		def done(value):
			results.append(value)
			loop.quit()
		page.runJavaScript(script, 0, done)
	page.loadFinished.connect(capture)
	page.setHtml('''<html><body>
		<aside><div role="row"><a href="https://open.spotify.com/track/sidebar">45</a></div></aside>
		<main style="height:100px;overflow:auto"><h1>Playlist</h1>
		<div class="os-viewport" style="height:200px;overflow:auto"><div data-testid="playlist-tracklist" style="height:2000px;overflow:visible">
		<div role="row"><div role="gridcell" aria-colindex="1">1</div>
		<div role="gridcell"><a href="https://open.spotify.com/track/member">1979</a></div></div>
		<div style="height:4000px"></div></div></div><h2>Recomendaciones</h2><div role="row">
		<a href="https://open.spotify.com/track/recommendation">45</a></div></main>
		</body></html>''')
	deadline = QTimer()
	deadline.setSingleShot(True)
	deadline.timeout.connect(loop.quit)
	deadline.start(10000)
	loop.exec()
	deadline.stop()
	page.deleteLater()
	assert results, "Browser capture timed out"
	tracks = json.loads(results[0])["tracks"]
	assert [(track["id"], track["position"]) for track in tracks] == [("member", 1)]
	result = json.loads(results[0])
	if multiplier > 0:
		expected_scroll = 80 + result["viewportHeight"] * 0.75
	assert abs(result["scrollTop"] - expected_scroll) <= 1
	assert json.loads(results[0])["outerScrollTop"] == 0
