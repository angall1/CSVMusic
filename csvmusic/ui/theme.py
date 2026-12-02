# tabs only
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPainterPath, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

from csvmusic.core.log import log


APP_NAME = "MonoMusic"
DARK_SIDE_GREETING = "Welcome to the dark side"
CREATOR_NAME = "angall1 (Austin Galli)"
CREATOR_REPO_URL = "https://github.com/angall1/CSVMusic"
CREATOR_ISSUES_URL = "https://github.com/angall1/CSVMusic/issues"

# Opposite monochrome palette to Songvista's light paper (#f4f4f1 / #171717) theme.
WINDOW = QColor("#0d0d0c")
PANEL = QColor("#161615")
SURFACE = QColor("#161615")
SURFACE_ALT = QColor("#1e1e1c")
SURFACE_HOVER = QColor("#262624")
TEXT = QColor("#f4f4f1")
MUTED_TEXT = QColor("#969690")
SOFT_TEXT = QColor("#6b6b66")
DISABLED_TEXT = QColor("#666661")
BASE = QColor("#121211")
ALTERNATE_BASE = QColor("#1a1a18")
BORDER = QColor("#2a2a28")
BORDER_STRONG = QColor("#42423e")
HIGHLIGHT = QColor("#f4f4f1")
HIGHLIGHT_TEXT = QColor("#0d0d0c")
TOOLTIP_BASE = QColor("#1c1c1a")
LINK = QColor("#f4f4f1")
VISITED_LINK = QColor("#b8b8b2")


def load_body_font() -> str:
	available = set(QFontDatabase.families())
	for candidate in ("Inter", "SF Pro Text", "Helvetica Neue", "Segoe UI", "DejaVu Sans"):
		if candidate in available:
			log(f"Application body font loaded: {candidate}")
			return candidate
	fallback = QFontDatabase.systemFont(QFontDatabase.GeneralFont).family() or "Sans Serif"
	log(f"Using system body font: {fallback}")
	return fallback


def load_mono_font() -> str:
	available = set(QFontDatabase.families())
	for candidate in ("SF Mono", "Menlo", "Consolas", "JetBrains Mono", "DejaVu Sans Mono"):
		if candidate in available:
			return candidate
	return QFontDatabase.systemFont(QFontDatabase.FixedFont).family() or "Monospace"


def _load_body_font() -> str:
	return load_body_font()


def monomusic_mark_pixmap(size: int = 32, *, inverted: bool = True) -> QPixmap:
	"""Draw the geometric vista-waveform mark matching Songvista's emblem."""
	pixmap = QPixmap(size, size)
	pixmap.fill(Qt.transparent)
	painter = QPainter(pixmap)
	painter.setRenderHint(QPainter.Antialiasing)
	scale = size / 40.0
	painter.scale(scale, scale)

	bg = QColor("#f4f4f1") if inverted else QColor("#181818")
	fg = QColor("#0d0d0c") if inverted else QColor("#ffffff")
	dot = QColor("#f4f4f1") if inverted else QColor("#ffffff")

	painter.setPen(Qt.NoPen)
	painter.setBrush(bg)
	painter.drawRoundedRect(QRectF(0, 0, 40, 40), 10, 10)

	# Geometric vista silhouette (M7 24 16 9l7 13 5-7 7 12H7v-3Z)
	path = QPainterPath()
	path.moveTo(7, 24)
	path.lineTo(16, 9)
	path.lineTo(23, 22)
	path.lineTo(28, 15)
	path.lineTo(35, 27)
	path.lineTo(7, 27)
	path.closeSubpath()
	painter.setBrush(fg)
	painter.drawPath(path)

	painter.setBrush(dot)
	painter.drawEllipse(QPointF(12, 29), 3, 3)
	painter.drawEllipse(QPointF(29, 9), 3, 3)
	painter.end()
	return pixmap


def monomusic_icon(size: int = 64) -> QIcon:
	return QIcon(monomusic_mark_pixmap(size, inverted=True))


def monochrome_palette() -> QPalette:
	palette = QPalette()
	roles = QPalette.ColorRole
	for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
		palette.setColor(group, roles.Window, WINDOW)
		palette.setColor(group, roles.WindowText, TEXT)
		palette.setColor(group, roles.Base, BASE)
		palette.setColor(group, roles.AlternateBase, ALTERNATE_BASE)
		palette.setColor(group, roles.ToolTipBase, TOOLTIP_BASE)
		palette.setColor(group, roles.ToolTipText, TEXT)
		palette.setColor(group, roles.Text, TEXT)
		palette.setColor(group, roles.Button, PANEL)
		palette.setColor(group, roles.ButtonText, TEXT)
		palette.setColor(group, roles.BrightText, QColor("#ffffff"))
		palette.setColor(group, roles.Highlight, HIGHLIGHT)
		palette.setColor(group, roles.HighlightedText, HIGHLIGHT_TEXT)
		palette.setColor(group, roles.Link, LINK)
		palette.setColor(group, roles.LinkVisited, VISITED_LINK)
		palette.setColor(group, roles.PlaceholderText, SOFT_TEXT)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.Window, WINDOW)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.WindowText, DISABLED_TEXT)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.Base, PANEL)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.Text, DISABLED_TEXT)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.Button, PANEL)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.ButtonText, DISABLED_TEXT)
	palette.setColor(QPalette.ColorGroup.Disabled, roles.Highlight, QColor("#3a3a37"))
	palette.setColor(QPalette.ColorGroup.Disabled, roles.HighlightedText, MUTED_TEXT)
	return palette


def retro_palette() -> QPalette:
	return monochrome_palette()


def monochrome_stylesheet(body_family: str, mono_family: str) -> str:
	return f"""
		QWidget {{
			color: #f4f4f1;
			font-family: "{body_family}", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
		}}
		QDialog, QMainWindow {{
			background: #0d0d0c;
			color: #f4f4f1;
		}}
		QWidget#libraryHeader {{
			background: #141413;
			border: 1px solid #2a2a28;
			border-radius: 10px;
		}}
		QWidget#addPanel, QWidget#downloadPanel, QWidget#bottomPanel,
		QFrame#equalizerSection, QFrame#settingsSection, QFrame#songSettingsSection {{
			background: #161615;
			border: 1px solid #2a2a28;
			border-radius: 10px;
		}}
		QFrame#footerBar {{
			background: #111110;
			border-top: 1px solid #2a2a28;
		}}
		QLabel {{
			background: transparent;
		}}
		QPushButton, QToolButton, QComboBox {{
			background: #1e1e1c;
			color: #f4f4f1;
			border: 1px solid #353532;
			border-radius: 7px;
			padding: 5px 11px;
			min-height: 22px;
			font-weight: 600;
		}}
		QPushButton:hover, QToolButton:hover, QComboBox:hover {{
			background: #282825;
			border-color: #54544e;
		}}
		QPushButton:pressed, QToolButton:pressed {{
			background: #131312;
			border-color: #f4f4f1;
		}}
		QPushButton:checked, QToolButton:checked {{
			background: #f4f4f1;
			color: #0d0d0c;
			border-color: #f4f4f1;
		}}
		QPushButton:disabled, QToolButton:disabled, QComboBox:disabled {{
			background: #151514;
			color: #5d5d58;
			border-color: #242422;
		}}
		QPushButton#primaryAction, QToolButton#primaryAction {{
			background: #f4f4f1;
			color: #0d0d0c;
			border: 1px solid #f4f4f1;
			font-weight: 700;
		}}
		QPushButton#primaryAction:hover, QToolButton#primaryAction:hover {{
			background: #ffffff;
			border-color: #ffffff;
		}}
		QPushButton#primaryAction:pressed, QToolButton#primaryAction:pressed {{
			background: #d8d8d2;
		}}
		QPushButton#primaryAction:disabled, QToolButton#primaryAction:disabled {{
			background: #2b2b28;
			color: #6d6d68;
			border-color: #2b2b28;
		}}
		QComboBox QAbstractItemView {{
			background: #161615;
			color: #f4f4f1;
			border: 1px solid #3e3e3a;
			selection-background-color: #f4f4f1;
			selection-color: #0d0d0c;
		}}
		QLineEdit, QPlainTextEdit, QTextBrowser, QTreeWidget, QListWidget, QTableWidget {{
			background: #111110;
			color: #f4f4f1;
			border: 1px solid #2e2e2b;
			border-radius: 7px;
			padding: 4px 7px;
			selection-background-color: #f4f4f1;
			selection-color: #0d0d0c;
		}}
		QLineEdit:focus, QPlainTextEdit:focus, QTreeWidget:focus, QListWidget:focus {{
			border-color: #8c8c85;
		}}
		QTreeWidget::item, QListWidget::item {{
			padding: 2px;
		}}
		QTreeWidget::item:selected, QListWidget::item:selected {{
			background: #262624;
			color: #ffffff;
			border-radius: 6px;
		}}
		QHeaderView::section {{
			background: #1a1a18;
			color: #c8c8c2;
			border: 1px solid #2a2a28;
			padding: 5px 8px;
			font-family: "{mono_family}", monospace;
			font-size: 9pt;
			font-weight: 600;
		}}
		QProgressBar {{
			background: #111110;
			color: #f4f4f1;
			border: 1px solid #2e2e2b;
			border-radius: 6px;
			text-align: center;
			min-height: 18px;
			font-family: "{mono_family}", monospace;
			font-size: 9pt;
		}}
		QProgressBar::chunk {{
			background: #f4f4f1;
			border-radius: 4px;
		}}
		QTabWidget::pane {{
			border: 1px solid #2a2a28;
			border-radius: 8px;
			background: #161615;
			top: -1px;
		}}
		QTabBar::tab {{
			background: #141413;
			color: #969690;
			border: 1px solid #2a2a28;
			border-bottom: none;
			border-top-left-radius: 7px;
			border-top-right-radius: 7px;
			padding: 7px 16px;
			margin-right: 4px;
			font-weight: 600;
		}}
		QTabBar::tab:selected {{
			background: #f4f4f1;
			color: #0d0d0c;
			border-color: #f4f4f1;
		}}
		QSlider::groove:horizontal {{
			height: 4px;
			background: #2e2e2b;
			border-radius: 2px;
		}}
		QSlider::sub-page:horizontal {{
			background: #f4f4f1;
			border-radius: 2px;
		}}
		QSlider::handle:horizontal {{
			width: 14px;
			height: 14px;
			margin: -5px 0;
			background: #f4f4f1;
			border: 1px solid #0d0d0c;
			border-radius: 7px;
		}}
		QSlider::handle:horizontal:hover {{
			background: #ffffff;
		}}
		QCheckBox, QRadioButton {{
			color: #f4f4f1;
			spacing: 7px;
		}}
		QCheckBox::indicator, QRadioButton::indicator {{
			width: 15px;
			height: 15px;
			border: 1px solid #4a4a45;
			background: #111110;
		}}
		QCheckBox::indicator {{
			border-radius: 4px;
		}}
		QRadioButton::indicator {{
			border-radius: 8px;
		}}
		QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
			background: #f4f4f1;
			border-color: #f4f4f1;
		}}
		QScrollArea {{
			background: transparent;
			border: none;
		}}
		QScrollBar:vertical {{
			background: #111110;
			width: 10px;
			margin: 0;
			border: none;
		}}
		QScrollBar::handle:vertical {{
			min-height: 28px;
			background: #363632;
			border-radius: 5px;
		}}
		QScrollBar::handle:vertical:hover {{
			background: #54544e;
		}}
		QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
		QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
			background: none;
			height: 0px;
		}}
		QScrollBar:horizontal {{
			background: #111110;
			height: 10px;
			margin: 0;
			border: none;
		}}
		QScrollBar::handle:horizontal {{
			min-width: 28px;
			background: #363632;
			border-radius: 5px;
		}}
		QScrollBar::handle:horizontal:hover {{
			background: #54544e;
		}}
		QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
		QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
			background: none;
			width: 0px;
		}}
		QSplitter::handle {{
			background: #232321;
			width: 2px;
		}}
		QMenu {{
			background: #161615;
			color: #f4f4f1;
			border: 1px solid #3e3e3a;
			padding: 4px;
		}}
		QMenu::item {{
			padding: 5px 14px;
			border-radius: 4px;
		}}
		QMenu::item:selected {{
			background: #f4f4f1;
			color: #0d0d0c;
		}}
		QMessageBox {{
			background: #141413;
			color: #f4f4f1;
		}}
		QToolTip {{
			background: #1c1c1a;
			color: #f4f4f1;
			border: 1px solid #3e3e3a;
			padding: 4px 8px;
		}}
	"""


def apply_monochrome_theme(app: QApplication) -> str:
	# Fusion honors QPalette consistently across macOS, Windows, and Linux.
	app.setStyle("Fusion")
	family = load_body_font()
	mono = load_mono_font()
	app.setFont(QFont(family, 10))
	app.setPalette(monochrome_palette())
	app.setStyleSheet(monochrome_stylesheet(family, mono))
	return family


def apply_retro_theme(app: QApplication) -> str:
	return apply_monochrome_theme(app)
