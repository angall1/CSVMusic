from PySide6.QtWidgets import QLabel, QWidget
from PySide6.QtGui import QIcon, QPixmap, QColor
from csvmusic.ui.library_mode import LibraryModeDialog
from csvmusic.ui.device_sync import DeviceSyncDialog


def test_sync_preview_uses_library_art_without_export_or_device(tmp_path):
	class Preview(QWidget):
		_request_playlist_cover = LibraryModeDialog._request_playlist_cover
		_request_image = LibraryModeDialog._request_image
		_apply_cached_image = LibraryModeDialog._apply_cached_image

	class Sync:
		def parent(self):
			return preview

	preview = Preview()
	preview.image_cache = {}
	for name, color in (("playlist", "red"), ("track", "blue")):
		pixmap = QPixmap(32, 32)
		pixmap.fill(QColor(color))
		preview.image_cache["https://example.org/" + name] = QIcon(pixmap)
	target = QLabel()
	target.setFixedSize(32, 32)
	playlist = {"cover_url": "https://example.org/playlist", "tracks": [{"cover_url": "https://example.org/track"}]}
	DeviceSyncDialog._show_playlist_cover(Sync(), playlist, target)
	assert target.pixmap().toImage().pixelColor(0, 0) == QColor("red")
	playlist.pop("cover_url")
	DeviceSyncDialog._show_playlist_cover(Sync(), playlist, target)
	assert target.pixmap().toImage().pixelColor(0, 0) == QColor("blue")
