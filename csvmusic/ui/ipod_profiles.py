"""Embedded JPEG targets and suggested MP3 rates. See README for sources."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

BITRATE_ROLE = Qt.UserRole + 1

# Stable key, display name, square pixels, suggested CBR in kbps.
PROFILES = (
	("video", "iPod video (5th / 5.5)", 200, 192),
	("classic", "iPod classic (6th / 7th)", 320, 256),
	("photo", "iPod photo / color (4th)", 140, 192),
	("mono", "iPod (1st–4th, monochrome)", 0, 192),
	("mini", "iPod mini (1st–2nd)", 0, 192),
	("shuffle", "iPod shuffle (1st–4th)", 0, 192),
	("nano12", "iPod nano (1st–2nd)", 100, 192),
	("nano3", "iPod nano (3rd)", 320, 192),
	("nano45", "iPod nano (4th–5th)", 240, 192),
	("nano6", "iPod nano (6th)", 240, 192),
	("nano7", "iPod nano (7th)", 320, 256),
	("touch", "iPod touch (all)", 600, 256),
)
COVER_SIZES = {key: size for key, _, size, _ in PROFILES}


def model_picker() -> QComboBox:
	combo = QComboBox()
	combo.setAccessibleName("iPod model")
	combo.addItem("Select iPod model (custom settings)", "custom")
	for key, name, size, rate in PROFILES:
		art = f"{size}×{size}" if size else "no artwork"
		combo.addItem(f"{name} — {art}", key)
		combo.setItemData(combo.count() - 1, f"cbr_{rate}", BITRATE_ROLE)
	combo.setToolTip("Choosing a model sets the embedded cover size and suggests an adjustable MP3 bitrate. AAC is unchanged.")
	return combo


def suggest_bitrate(model: QComboBox, bitrate: QComboBox) -> None:
	index = bitrate.findData(model.currentData(BITRATE_ROLE))
	if index >= 0:
		bitrate.setCurrentIndex(index)
