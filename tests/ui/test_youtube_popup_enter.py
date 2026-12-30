import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QPushButton

from csvmusic.ui.youtube_popup import YouTubePopupDialog


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
def test_enter_submits_embedded_form_only(qt_application, monkeypatch, tmp_path, key):
	def local_page(view, url):
		view.setHtml("""<title>Ready</title><form onsubmit="document.title='Submitted';return false">
			<input autofocus onfocus="document.title='Focused'"><button type="submit">Continue</button></form>""")
	monkeypatch.setattr(QWebEngineView, "load", local_page)
	dialog = YouTubePopupDialog(retry_path=tmp_path / "session.txt")
	dialog.show()
	dialog.activateWindow()
	dialog.view.setFocus()
	try:
		for _ in range(100):
			QTest.qWait(30)
			if dialog.view.title() == "Focused" and dialog.view.focusProxy():
				break
		assert dialog.view.title() == "Focused"
		assert all(not b.autoDefault() and not b.isDefault() for b in dialog.findChildren(QPushButton))
		dialog.view.setFocus()
		QTest.keyClick(dialog.view.focusProxy(), key)
		for _ in range(100):
			QTest.qWait(30)
			if dialog.view.title() == "Submitted":
				break
		assert dialog.isVisible() and not dialog.cancelled
		assert dialog.view.title() == "Submitted"
		assert dialog.worker is None
	finally:
		dialog.reject()
		dialog.deleteLater()


@pytest.mark.parametrize("mode", ["success", "cancel", "crash"])
def test_isolated_sign_in(qt_application, tmp_path, mode):
	from PySide6.QtCore import QTimer
	from csvmusic.ui.youtube_popup import WindowsSignInDialog
	path = tmp_path / "mock.txt"
	dialog = WindowsSignInDialog(retry_path=path)
	script = """
import sys, os
if sys.argv[1] == "crash":
	os._exit(7)
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from csvmusic.ui import youtube_popup as popup
app = QApplication([])
popup.verify_youtube_session = lambda path: True
popup.youtube_cookie_text = lambda cookies: "offline"
def load(view, url):
	view.setHtml("<title>Offline</title>")
	dialog = view.parent()
	QTimer.singleShot(300, dialog.retry.click if sys.argv[1] == "success" else dialog.reject)
popup.QWebEngineView.load = load
sys.exit(popup.run_sign_in())
"""
	dialog.browser.setArguments(["-B", "-c", script, mode])
	if mode == "crash":
		dialog.browser.finished.connect(lambda *_: dialog.reject())
	QTimer.singleShot(10000, dialog, dialog.reject)
	result = dialog.exec()
	try:
		assert bool(result) == (mode == "success")
		assert path.exists() == (mode == "success")
		if mode == "success":
			assert path.read_text() == "offline"
		if mode == "crash":
			assert "unexpectedly" in dialog.status.text()
	finally:
		dialog.deleteLater()


def test_unwritable_session_folder_allows_retry(qt_application, tmp_path, monkeypatch):
	from csvmusic.ui.youtube_popup import SessionVerificationWorker
	monkeypatch.setattr(QWebEngineView, "load", lambda *_: None)
	blocked = tmp_path / "blocked"
	blocked.write_text("existing")
	dialog = YouTubePopupDialog(retry_path=blocked / "session.txt")
	try:
		dialog.worker = SessionVerificationWorker("", dialog)
		dialog.worker.verified_text = "offline"
		dialog._finished()
		assert "could not be saved" in dialog.status.text()
		assert dialog.retry.isEnabled() and not dialog.cookie_path
		assert blocked.read_text() == "existing"
	finally:
		dialog.reject()
		dialog.deleteLater()
