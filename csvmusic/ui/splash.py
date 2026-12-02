# tabs only
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSplashScreen

from csvmusic.ui.theme import (
	APP_NAME,
	CREATOR_NAME,
	DARK_SIDE_GREETING,
	load_body_font,
	load_mono_font,
	monomusic_mark_pixmap,
)
from csvmusic.version import APP_VERSION


def render_splash_pixmap(width: int = 560, height: int = 310) -> QPixmap:
	"""Render MonoMusic's dark monochrome initialization splash screen."""
	pixmap = QPixmap(width, height)
	pixmap.fill(QColor("#0d0d0c"))

	painter = QPainter(pixmap)
	painter.setRenderHint(QPainter.Antialiasing)

	# Outer hairline frame matching Songvista's inverse aesthetic
	painter.setPen(QPen(QColor("#2c2c29"), 1.5))
	painter.setBrush(QColor("#111110"))
	painter.drawRoundedRect(QRectF(1, 1, width - 2, height - 2), 14, 14)

	# Subtle concentric orbital rings echoing Songvista's hero art
	center = QPointF(width * 0.5, height * 0.44)
	for radius, alpha in ((150, 14), (205, 10), (265, 7)):
		painter.setPen(QPen(QColor(244, 244, 241, alpha), 1.0))
		painter.setBrush(Qt.NoBrush)
		painter.drawEllipse(center, radius, radius)

	body_family = load_body_font()
	mono_family = load_mono_font()

	# Kicker pill
	kicker_font = QFont(mono_family, 8)
	kicker_font.setLetterSpacing(QFont.AbsoluteSpacing, 1.4)
	painter.setFont(kicker_font)
	painter.setPen(QColor("#8e8e88"))
	painter.drawText(QRectF(0, 28, width, 20), Qt.AlignCenter, f"INITIALIZING  ·  v{APP_VERSION}")

	# Centered MonoMusic mark + wordmark
	mark = monomusic_mark_pixmap(44, inverted=True)
	mark_x = int((width - 44) / 2)
	painter.drawPixmap(mark_x, 62, mark)

	wordmark_font = QFont(body_family, 24, QFont.Bold)
	wordmark_font.setLetterSpacing(QFont.AbsoluteSpacing, -0.8)
	painter.setFont(wordmark_font)
	painter.setPen(QColor("#f4f4f1"))
	painter.drawText(QRectF(0, 116, width, 40), Qt.AlignCenter, "monomusic.")

	# Required initialization greeting
	greeting_font = QFont(body_family, 13, QFont.Medium)
	painter.setFont(greeting_font)
	painter.setPen(QColor("#d4d4ce"))
	painter.drawText(QRectF(0, 162, width, 30), Qt.AlignCenter, DARK_SIDE_GREETING)

	# Thin monochrome progress accent bar
	bar_w = 180
	bar_x = (width - bar_w) / 2
	painter.setPen(Qt.NoPen)
	painter.setBrush(QColor("#262624"))
	painter.drawRoundedRect(QRectF(bar_x, 212, bar_w, 3), 1.5, 1.5)
	painter.setBrush(QColor("#f4f4f1"))
	painter.drawRoundedRect(QRectF(bar_x, 212, bar_w * 0.62, 3), 1.5, 1.5)

	# Subtle divider + attribution footer
	painter.setPen(QPen(QColor("#242422"), 1.0))
	painter.drawLine(QPointF(36, height - 46), QPointF(width - 36, height - 46))

	footer_font = QFont(mono_family, 8)
	painter.setFont(footer_font)
	painter.setPen(QColor("#787872"))
	painter.drawText(
		QRectF(24, height - 38, width - 48, 22),
		Qt.AlignCenter,
		f"{APP_NAME.upper()}  ·  BASED ON CSVMUSIC BY {CREATOR_NAME.upper()}",
	)

	painter.end()
	return pixmap


class MonoMusicSplashScreen(QSplashScreen):
	def __init__(self):
		super().__init__(render_splash_pixmap(), Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
		self.setAttribute(Qt.WA_TranslucentBackground, False)
