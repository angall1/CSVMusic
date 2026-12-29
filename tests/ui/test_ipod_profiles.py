import pytest
from PySide6.QtGui import QImage, QPainter, QColor
from mutagen.id3 import ID3

from csvmusic.core.downloader import tag_file
from csvmusic.ui.ipod_profiles import PROFILES
from csvmusic.ui.library_mode import LibrarySettingsDialog
from csvmusic.ui.workers import _legacy_cover_size, _legacy_cbr_bitrate


def test_profile_selection(monkeypatch, tmp_path):
	settings = {}
	monkeypatch.setattr("csvmusic.ui.library_mode.load_settings", settings.copy)
	monkeypatch.setattr("csvmusic.ui.library_mode.save_settings", settings.update)
	library = {"output_dir": str(tmp_path), "format": "mp3"}
	dialog = LibrarySettingsDialog(library)
	assert dialog.ipod_model.isHidden()
	dialog.legacy_ipod.setChecked(True)
	assert not dialog.ipod_model.isHidden()
	for key, _, size, rate in PROFILES:
		dialog.ipod_model.setCurrentIndex(dialog.ipod_model.findData(key))
		options = {"enabled": True, "model": key, "mp3_mode": dialog.legacy_mp3.currentData()}
		assert _legacy_cover_size(options, embed_art=True) == size
		assert _legacy_cover_size(options, embed_art=False) == 0
		assert _legacy_cbr_bitrate(options) == rate
		options["enabled"] = False
		assert _legacy_cover_size(options, embed_art=True) == 600
		assert _legacy_cbr_bitrate(options) is None
	dialog.legacy_mp3.setCurrentIndex(dialog.legacy_mp3.findData("cbr_320"))
	dialog._save()
	reopened = LibrarySettingsDialog(library)
	assert reopened.ipod_model.currentData() == "touch"
	assert reopened.legacy_mp3.currentData() == "cbr_320"


@pytest.mark.parametrize("border", ["black", "white"])
def test_video_embedded_art(tmp_path, border):
	image = QImage(300, 300, QImage.Format_RGB32)
	image.fill(QColor(border))
	painter = QPainter(image)
	painter.fillRect(30, 0, 240, 300, QColor("red"))
	painter.end()
	source = tmp_path / "art.png"
	assert image.save(str(source))
	path = tmp_path / "track.mp3"
	ID3().save(path)
	size = _legacy_cover_size({"enabled": True, "model": "video"}, embed_art=True)
	tag_file(path, {"title": "Test"}, source.read_bytes(), cover_size=size, trim_borders=True)
	cover = QImage.fromData(ID3(path).getall("APIC")[0].data)
	assert cover.width() == cover.height() == 200
	for x in (0, 199):
		color = cover.pixelColor(x, 100)
		assert color.red() > 240 and color.green() < 15
