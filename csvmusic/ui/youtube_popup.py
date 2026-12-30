"""Isolated Google-hosted sign-in. No injected scripts or password collection."""
import os
from pathlib import Path
import tempfile
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, QThread, QTimer, QUrl, Signal, Qt
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QVBoxLayout

from csvmusic.core.settings import settings_path
from csvmusic.core.youtube_session import youtube_cookie_text, verify_youtube_session


class SessionVerificationWorker(QThread):
	result = Signal(bool)

	def __init__(self, cookies: str, parent=None):
		super().__init__(parent)
		self.cookies = cookies
		self.verified_text = ""

	def run(self) -> None:
		try:
			with tempfile.TemporaryDirectory(prefix="csvmusic-login-") as folder:
				path = Path(folder) / "cookies.txt"
				fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
				with os.fdopen(fd, "w", encoding="utf-8") as stream:
					stream.write(self.cookies)
				ok = verify_youtube_session(str(path))
				if ok and not self.isInterruptionRequested():
					self.verified_text = self.cookies
				self.result.emit(bool(self.verified_text))
		except Exception:
			self.result.emit(False)
		finally:
			self.cookies = ""


class YouTubePopupDialog(QDialog):
	def __init__(self, parent=None, *, retry_path: Path | None = None, track_name: str = ""):
		super().__init__(parent)
		self.setWindowTitle("Sign in to YouTube — experimental")
		self.resize(620, 760)
		self.retry_path = retry_path
		self.cookie_path = ""
		self.cookies = {}
		self.worker = None
		self.cancelled = False
		layout = QVBoxLayout(self)
		note = QLabel("Sign in on Google's page below. CSVMusic stores only YouTube cookies locally and checks whether YouTube recognizes your login. Google may block this embedded browser; if so, use the fallback in Settings. No verification or security warnings are bypassed.")
		if retry_path is not None:
			self.setWindowTitle("YouTube verification required")
			note.setTextFormat(Qt.PlainText)
			note.setText(
				f"Downloads stopped at {track_name}. Sign in below and complete any checks YouTube shows. "
				"Then choose Verify and retry to try only this song once. The session is temporary. "
				"Signing in does not guarantee access. Cancel to leave the song pending."
			)
		note.setWordWrap(True)
		layout.addWidget(note)
		self.address = QLabel()
		layout.addWidget(self.address)
		self.view = QWebEngineView(self)
		# Unnamed profiles are off-the-record: no normal browser/profile access.
		self.profile = QWebEngineProfile(QApplication.instance())
		self.page = QWebEnginePage(self.profile, self.view)
		self.page.destroyed.connect(self.profile.deleteLater)
		self.view.setPage(self.page)
		layout.addWidget(self.view, 1)
		self.status = QLabel("Waiting for YouTube sign-in…")
		self.status.setWordWrap(True)
		layout.addWidget(self.status)
		self.retry = QPushButton("Verify and retry this song" if retry_path else "Check sign-in again")
		self.retry.setAutoDefault(False)
		self.retry.clicked.connect(self._verify)
		layout.addWidget(self.retry)
		cancel = QPushButton("Cancel" if retry_path else "Cancel / use another method")
		# Enter belongs to the embedded form. Qt otherwise promotes Cancel
		# to the dialog default when the verification button opts out.
		cancel.setAutoDefault(False)
		cancel.clicked.connect(self.reject)
		layout.addWidget(cancel)
		self.timer = QTimer(self)
		self.timer.setSingleShot(True)
		self.timer.setInterval(2500)
		self.timer.timeout.connect(self._verify)
		store = self.profile.cookieStore()
		store.cookieAdded.connect(self._cookie_added)
		store.cookieRemoved.connect(self._cookie_removed)
		self.view.urlChanged.connect(self._url_changed)
		self.view.setFocus(Qt.OtherFocusReason)
		self.view.load(QUrl("https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F&hl=en"))

	def _url_changed(self, url) -> None:
		# Never display query strings, which can contain authentication tokens.
		self.address.setText(f"{url.scheme()}://{url.host()}")
		if url.host() == "www.youtube.com":
			if self.retry_path is None:
				self.timer.start()
			elif self.worker is None:
				self.status.setText("Finished signing in? Choose Verify and retry this song below.")

	def _cookie_added(self, cookie) -> None:
		domain = cookie.domain().lower().lstrip(".")
		if domain != "youtube.com" and not domain.endswith(".youtube.com"):
			return
		name = bytes(cookie.name()).decode("latin-1")
		self.cookies[(cookie.domain(), cookie.path(), name)] = {
			"domain": cookie.domain(), "path": cookie.path(), "name": name,
			"value": bytes(cookie.value()).decode("latin-1"), "secure": cookie.isSecure(),
			"http_only": cookie.isHttpOnly(),
			"expires": 0 if cookie.isSessionCookie() else cookie.expirationDate().toSecsSinceEpoch(),
		}
		if self.retry_path is None and name in ("SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID"):
			self.timer.start()

	def _cookie_removed(self, cookie) -> None:
		self.cookies.pop((cookie.domain(), cookie.path(), bytes(cookie.name()).decode("latin-1")), None)

	def _verify(self) -> None:
		if self.cancelled or self.worker is not None:
			return
		self.timer.stop()
		self.retry.setEnabled(False)
		self.status.setText("Checking the session with YouTube…")
		self.worker = SessionVerificationWorker(youtube_cookie_text(list(self.cookies.values())), self)
		self.worker.finished.connect(self._finished)
		self.worker.start()

	def _finished(self) -> None:
		worker, self.worker = self.worker, None
		worker.deleteLater()
		self.retry.setEnabled(True)
		if self.cancelled:
			worker.verified_text = ""
			super().reject()
			return
		text = worker.verified_text
		worker.verified_text = ""
		if not text:
			self.status.setText("Sign-in is not verified yet. Finish signing in, then retry. If Google says this browser is unsupported, cancel and use the browser or manual-export fallback.")
			return
		path = self.retry_path or settings_path().parent / "youtube-login" / "popup-cookies.txt"
		try:
			path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
			with tempfile.TemporaryDirectory(dir=path.parent, prefix=".csvmusic-") as folder:
				temporary = Path(folder) / "session"
				fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
				with os.fdopen(fd, "w", encoding="utf-8") as stream:
					stream.write(text)
				os.replace(temporary, path)
		except OSError:
			self.status.setText("Login was recognized, but the cookies could not be saved. Check folder permissions and retry.")
			return
		self.cookie_path = str(path)
		self.timer.stop()
		self.view.stop()
		self.accept()

	def reject(self) -> None:
		self.cancelled = True
		self.timer.stop()
		self.view.stop()
		if self.worker is not None:
			self.worker.requestInterruption()
			self.status.setText("Cancelling the session check…")
			return
		super().reject()

	def closeEvent(self, event) -> None:
		self.reject()
		if self.worker is not None:
			event.ignore()
		else:
			event.accept()

	def done(self, result) -> None:
		self.timer.stop()
		self.view.stop()
		self.cookies.clear()
		super().done(result)


class WindowsSignInDialog(QDialog):
	"""Keep native WebEngine failures outside the library process."""

	def __init__(self, parent=None, *, retry_path: Path | None = None, track_name: str = ""):
		super().__init__(parent)
		self.cookie_path = ""
		self.destination = retry_path or settings_path().parent / "youtube-login" / "popup-cookies.txt"
		self.setWindowTitle("CSVMusic - YouTube sign-in")
		layout = QVBoxLayout(self)
		self.status = QLabel("Complete sign-in in the separate YouTube window. If it stops responding, cancel here.")
		self.status.setWordWrap(True)
		layout.addWidget(self.status)
		cancel = QPushButton("Cancel")
		cancel.setAutoDefault(False)
		cancel.clicked.connect(self.reject)
		layout.addWidget(cancel)
		self.browser = QProcess(self)
		self.browser.setStandardOutputFile(QProcess.nullDevice())
		self.browser.setStandardErrorFile(QProcess.nullDevice())
		self.browser.finished.connect(self._ended)
		self.browser.errorOccurred.connect(self._error)
		env = QProcessEnvironment.systemEnvironment()
		env.insert("CSVMUSIC_RETRY_PATH", str(retry_path or ""))
		env.insert("CSVMUSIC_RETRY_TITLE", track_name.replace("\x00", "")[:300])
		self.browser.setProcessEnvironment(env)
		args = [] if getattr(sys, "frozen", False) else ["-B", "-m", "csvmusic"]
		if args:
			self.browser.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
		self.browser.setProgram(sys.executable)
		self.browser.setArguments([*args, "--youtube-sign-in"])
		self.cancelling = False
		QTimer.singleShot(0, self, self._start)

	def _start(self) -> None:
		if self.isVisible():
			self.browser.start()

	def _error(self, error) -> None:
		if error == QProcess.FailedToStart:
			self.status.setText("The sign-in window could not start. Cancel and try again.")

	def _ended(self, code, status) -> None:
		if self.cancelling or (status == QProcess.NormalExit and code == 1):
			super().reject()
		elif status == QProcess.NormalExit and code == 0 and self.destination.is_file():
			self.cookie_path = str(self.destination)
			self.accept()
		else:
			self.status.setText("The sign-in window stopped unexpectedly. Cancel and try again or use Firefox in Settings.")

	def reject(self) -> None:
		if self.browser.state() != QProcess.NotRunning:
			self.cancelling = True
			self.browser.terminate()
			QTimer.singleShot(2000, self.browser, self.browser.kill)
			return
		super().reject()


def run_sign_in() -> int:
	path = os.environ.pop("CSVMUSIC_RETRY_PATH", "")
	title = os.environ.pop("CSVMUSIC_RETRY_TITLE", "")
	dialog = YouTubePopupDialog(retry_path=Path(path) if path else None, track_name=title)
	result = dialog.exec()
	dialog.deleteLater()
	from PySide6.QtCore import QCoreApplication, QEvent
	QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
	QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
	return 0 if result == QDialog.Accepted else 1


def sign_in_dialog(parent=None, **kwargs) -> QDialog:
	dialog_type = WindowsSignInDialog if sys.platform == "win32" else YouTubePopupDialog
	return dialog_type(parent, **kwargs)
