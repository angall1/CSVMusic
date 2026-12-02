# tabs only
import inspect

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from csvmusic.ui.library_mode import LibraryModeDialog, TrackAlternativesDialog
from csvmusic.ui.splash import render_splash_pixmap
from csvmusic.ui.theme import (
	APP_NAME,
	BASE,
	CREATOR_NAME,
	CREATOR_REPO_URL,
	DARK_SIDE_GREETING,
	HIGHLIGHT,
	HIGHLIGHT_TEXT,
	TEXT,
	WINDOW,
	apply_monochrome_theme,
	load_body_font,
	monomusic_mark_pixmap,
)


def _luminance(color) -> float:
	channels = []
	for value in (color.redF(), color.greenF(), color.blueF()):
		channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
	return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(left, right) -> float:
	lighter, darker = sorted((_luminance(left), _luminance(right)), reverse=True)
	return (lighter + 0.05) / (darker + 0.05)


def test_monochrome_theme_is_dark_and_high_contrast() -> None:
	app = QApplication.instance() or QApplication([])
	family = apply_monochrome_theme(app)
	palette = app.palette()

	assert family == load_body_font()
	assert _luminance(WINDOW) < 0.05
	assert _luminance(TEXT) > 0.75
	assert palette.color(QPalette.WindowText) == TEXT
	assert palette.color(QPalette.Base) == BASE
	assert palette.color(QPalette.Highlight) == HIGHLIGHT
	assert palette.color(QPalette.HighlightedText) == HIGHLIGHT_TEXT
	assert _contrast(TEXT, BASE) >= 7.0
	assert _contrast(HIGHLIGHT_TEXT, HIGHLIGHT) >= 7.0
	# Strictly monochrome (R == G == B or near-neutral grayscale)
	for color in (WINDOW, BASE, TEXT, HIGHLIGHT, HIGHLIGHT_TEXT):
		assert max(color.red(), color.green(), color.blue()) - min(color.red(), color.green(), color.blue()) <= 4


def test_alternatives_list_forces_readable_dark_monochrome_colors() -> None:
	source = inspect.getsource(TrackAlternativesDialog.__init__)

	assert "QListWidget { background: #111110; color: #f4f4f1;" in source
	assert "QListWidget::item { background: #111110; color: #f4f4f1;" in source
	assert "QListWidget::item:selected { background: #f4f4f1; color: #0d0d0c;" in source


def test_splash_and_brand_mark_render_cleanly() -> None:
	app = QApplication.instance() or QApplication([])
	mark = monomusic_mark_pixmap(40, inverted=True)
	splash = render_splash_pixmap()

	assert not mark.isNull()
	assert not splash.isNull()
	assert DARK_SIDE_GREETING == "Welcome to the dark side"
	assert APP_NAME == "MonoMusic"
	assert app is not None


def test_library_mode_footer_credits_original_csvmusic_creator() -> None:
	source = inspect.getsource(LibraryModeDialog._build_ui)

	assert "footerBar" in source
	assert CREATOR_REPO_URL in source
	assert "CREATOR_NAME" in source
	assert CREATOR_NAME == "angall1 (Austin Galli)"
