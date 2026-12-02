# tabs only
if __package__ in (None, ""):
	import sys, pathlib
	sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import builtins, os, sys, time, subprocess, pathlib


def configure_linux_webengine_environment(environment: dict[str, str] | None = None, platform_name: str | None = None) -> None:
	"""Use Chromium software rendering on Linux desktops with fragile GPU drivers."""
	env = environment if environment is not None else os.environ
	platform_value = platform_name if platform_name is not None else sys.platform
	if not platform_value.startswith("linux"):
		return
	flags = str(env.get("QTWEBENGINE_CHROMIUM_FLAGS") or "").split()
	for flag in ("--disable-gpu", "--disable-gpu-compositing"):
		if flag not in flags:
			flags.append(flag)
	env["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags)
	env.setdefault("QT_OPENGL", "software")


def configure_qt_logging(environment: dict[str, str] | None = None) -> None:
	"""Hide Qt's harmless warnings for malformed image ICC metadata."""
	env = environment if environment is not None else os.environ
	rules = [rule.strip() for rule in str(env.get("QT_LOGGING_RULES") or "").split(";") if rule.strip()]
	icc_rule = "qt.gui.icc.warning=false"
	if icc_rule not in rules:
		rules.append(icc_rule)
	env["QT_LOGGING_RULES"] = ";".join(rules)


# These values must be set before importing PySide6/QtWebEngine. The embedded
# Spotify scanner is the only interface that needs Chromium rendering.
configure_linux_webengine_environment()
configure_qt_logging()

# --- Hard block tkinter imports everywhere (some libs import it implicitly) ---
_orig_import = builtins.__import__
def _no_tk_import(name, globals=None, locals=None, fromlist=(), level=0):
	if name in ("tkinter", "_tkinter", "Tkinter") or name.startswith("tkinter."):
		raise ImportError("tkinter disabled")
	return _orig_import(name, globals, locals, fromlist, level)
builtins.__import__ = _no_tk_import  # install ASAP

# --- If a Tk root sneaks in before the block (rare), close its window quickly ---
try:
	import ctypes
	user32 = ctypes.windll.user32
	for _ in range(20):  # up to ~1s
		hwnd = user32.FindWindowW("TkTopLevel", None)
		if hwnd:
			user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
			break
		time.sleep(0.05)
except Exception:
	pass

from PySide6.QtWidgets import QApplication, QSplashScreen
from PySide6.QtGui import QIcon
from PySide6.QtCore import QTimer
from csvmusic.core.paths import ffmpeg_path
from csvmusic.core.log import log
from csvmusic.core.subprocess_env import subprocess_kwargs
from csvmusic.version import APP_VERSION
# Qt WebEngine-backed Library Mode must be imported before QApplication is
# constructed. Importing it afterward can deadlock Qt initialization on
# Windows, leaving only the bootstrap window visible.
from csvmusic.ui.library_mode import LibraryModeDialog
from csvmusic.ui.splash import MonoMusicSplashScreen
from csvmusic.ui.theme import APP_NAME, DARK_SIDE_GREETING, apply_monochrome_theme, monomusic_icon

_WINDOWS = sys.platform.startswith("win")

def probe_ffmpeg() -> None:
	path = ffmpeg_path()
	log(f"ffmpeg resolved to: {path}")
	try:
		subprocess.run(
			[path, "-version"],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=2,
			**subprocess_kwargs()
		)
	except Exception:
		pass

def show_qt_splash(app: QApplication) -> QSplashScreen | None:
	splash = MonoMusicSplashScreen()
	splash.show()
	app.processEvents()
	log(f"Splash shown: {DARK_SIDE_GREETING}")
	# A slow or failed main-window initialization must never leave an
	# always-on-top splash stranded over the desktop.
	QTimer.singleShot(8000, splash.close)
	return splash

def main() -> int:
	app = QApplication(sys.argv)
	app.setApplicationName(APP_NAME)
	if "--smoke-test" in sys.argv:
		# Exercise the packaged Qt plugins and WebEngine without loading the
		# user's library, showing disclaimers, or starting network requests.
		from PySide6.QtWebEngineCore import QWebEnginePage
		from PySide6.QtWidgets import QLabel
		apply_monochrome_theme(app)
		label = QLabel("MonoMusic startup check")
		label.show()
		page = QWebEnginePage()
		page.loadFinished.connect(lambda ok: app.exit(0 if ok else 1))
		QTimer.singleShot(15000, lambda: app.exit(2))
		page.setHtml("<html><body>MonoMusic startup check</body></html>")
		return app.exec()
	apply_monochrome_theme(app)
	if _WINDOWS:
		try:
			import ctypes
			ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MonoMusic.MonoMusic")
		except Exception:
			pass
	app.setWindowIcon(monomusic_icon(128))
	splash = None if "--no-splash" in sys.argv else show_qt_splash(app)

	# Library Mode is the primary application. The legacy window remains
	# available from Library Mode's header and shares the same core modules.
	w = LibraryModeDialog(defer_startup_disclaimer=splash is not None)
	legacy_windows = []

	def _open_legacy_mode() -> None:
		from csvmusic.ui.main_window import MainWindow
		window = MainWindow()
		window.show()
		window.raise_()
		window.activateWindow()
		legacy_windows.append(window)

	w.legacy_mode_requested.connect(_open_legacy_mode)
	w.setWindowIcon(monomusic_icon(128))
	w.setWindowTitle(f"{APP_NAME} — v{APP_VERSION}")

	def _reveal_main_window() -> None:
		w.show()
		w.raise_()
		w.activateWindow()
		if splash is not None:
			splash.finish(w)
		w.run_startup_prompts()

	if splash is not None:
		QTimer.singleShot(1400, _reveal_main_window)
	else:
		_reveal_main_window()
	return app.exec()

if __name__ == "__main__":
	sys.exit(main())
