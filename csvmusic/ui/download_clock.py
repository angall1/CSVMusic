"""Compact alarm-clock display for approximate download time."""
import pathlib
import zipfile

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QFontDatabase, QPainter, QPainterPath, QColor
from PySide6.QtWidgets import QFrame, QLabel, QHBoxLayout, QSizePolicy


def _clock_font() -> str:
	# Optional local font: its personal/non-profit license is not a bundled asset.
	try:
		with zipfile.ZipFile(pathlib.Path.home() / "Downloads" / "open-24-display.zip") as archive:
			info = archive.getinfo("Open 24 Display St.ttf")
			if info.file_size > 2_000_000:
				return "Courier New"
			font_id = QFontDatabase.addApplicationFontFromData(archive.read(info))
		families = QFontDatabase.applicationFontFamilies(font_id)
		if families:
			return families[0]
	except (OSError, KeyError, zipfile.BadZipFile):
		pass
	return QFontDatabase.systemFont(QFontDatabase.FixedFont).family()


class ClockDigits(QLabel):
	"""Use glyph bounds because display fonts can extend outside font metrics."""
	def _glyphs(self):
		path = QPainterPath()
		path.addText(0, 0, self.font(), self.text())
		return path

	def sizeHint(self):
		return QSize(max(86, int(self._glyphs().boundingRect().width()) + 8), 30)

	def paintEvent(self, event):
		path = self._glyphs()
		bounds = path.boundingRect()
		if bounds.isEmpty():
			return
		painter = QPainter(self)
		painter.setRenderHint(QPainter.Antialiasing)
		scale = min(1.0, (self.width() - 6) / bounds.width(), (self.height() - 6) / bounds.height())
		painter.translate(self.width() / 2, self.height() / 2)
		painter.scale(scale, scale)
		painter.translate(-bounds.center())
		painter.fillPath(path, QColor("#f4f4f1"))


class DownloadClock(QFrame):
	def __init__(self, parent=None):
		super().__init__(parent)
		self.setObjectName("downloadClock")
		self.setStyleSheet("#downloadClock { background: #0d0d0c; border: 1px solid #2e2e2b; border-radius: 7px; } QLabel { background: transparent; border: none; color: #f4f4f1; }")
		layout = QHBoxLayout(self)
		layout.setContentsMargins(8, 2, 8, 2)
		layout.setSpacing(6)
		heading = QLabel("EST. TIME")
		heading.setAlignment(Qt.AlignCenter)
		heading.setStyleSheet("color: #969690; font-size: 10px; letter-spacing: 1px;")
		layout.addWidget(heading)
		self.digits = ClockDigits("--:--:--")
		self.digits.setAlignment(Qt.AlignCenter)
		self.family = _clock_font()
		self.digits.setStyleSheet(f'font-family: "{self.family}"; font-size: 22px; color: #f4f4f1; padding: 4px 3px;')
		self.digits.setFixedHeight(30)
		layout.addWidget(self.digits)
		self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
		self.hide()

	def update_estimate(self, estimate) -> None:
		self.digits.setText(estimate.clock_text())
		status = estimate.text()
		self.setToolTip(status)
		self.setAccessibleName("Estimated download time remaining")
		self.setAccessibleDescription(status)
		self.show()

	def clear(self) -> None:
		self.hide()
