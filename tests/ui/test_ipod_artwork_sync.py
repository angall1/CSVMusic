import inspect
from mutagen.id3 import APIC, ID3
from PySide6.QtGui import QColor, QImage
from csvmusic.core import device_sync as sync
from csvmusic.ui.library_mode import LibrarySettingsDialog
from csvmusic.ui.workers import PipelineWorker, SingleDownloadWorker


def test_sync_repairs_existing_audio_with_cover(tmp_path, monkeypatch):
	control = tmp_path / "player" / "iPod_Control"
	(control / "iTunes").mkdir(parents=True)
	(control / "iTunes" / "iTunesDB").write_bytes(b"previous")
	(control / "Artwork").mkdir()
	(control / "Artwork" / "ArtworkDB").write_bytes(b"old")
	media = control / "Music" / "F00" / "song.mp3"
	media.parent.mkdir(parents=True)
	media.write_bytes(b"existing")
	path = tmp_path / "track.mp3"
	image = QImage(200, 200, QImage.Format_RGB32)
	image.fill(QColor("red"))
	assert image.save(str(tmp_path / "cover.png"))
	tags = ID3()
	tags.add(APIC(mime="image/png", type=3, data=(tmp_path / "cover.png").read_bytes()))
	tags.save(path)
	playlist = {"name": "Mix"}
	monkeypatch.setattr(sync, "ipod_sync_available", lambda: (True, ""))
	monkeypatch.setattr(sync, "settings_path", lambda: tmp_path / "settings.json")
	monkeypatch.setattr(sync, "load_settings", lambda: {"legacy_ipod_mode": True, "legacy_ipod_model": "video"})
	monkeypatch.setattr(sync, "_ready_playlists", lambda _: ([(playlist, [({"title": "Song"}, path)])], []))
	monkeypatch.setattr(sync, "_ipod_helper_path", str)
	monkeypatch.setattr(sync, "MutagenFile", lambda *a, **kw: None)
	def helper(args, input_data):
		assert args[0] == "sync-art-video"
		fields = input_data.decode().strip().split("\t")
		assert len(fields) == 11
		from pathlib import Path
		assert Path(fields[9]).read_bytes() == bytes([255, 0, 0]) * 320 * 320
		stage = Path(args[1]) / "iPod_Control"
		(stage / "Artwork" / "ArtworkDB").write_bytes(b"new")
		(stage / "Artwork" / "F1029_1.ithmb").write_bytes(b"thumb")
		(stage / "iTunes" / "iTunesDB").write_bytes(b"updated")
		return "ARTWORK_WRITTEN\t1"
	monkeypatch.setattr(sync, "_run_ipod_helper", helper)
	device = sync.PortableDevice("Test", control.parent, "ipod_classic", "")
	result = sync.sync_ipod_classic(device, {}, lambda *_: None)
	assert result.tracks_reused == 1
	assert media.read_bytes() == b"existing"
	assert (control / "Artwork" / "ArtworkDB").read_bytes() == b"new"
	assert (control / "Artwork" / "F1029_1.ithmb").read_bytes() == b"thumb"
	assert next((tmp_path / "ipod-backups").glob("*/Artwork/ArtworkDB")).read_bytes() == b"old"


def test_force_download_default_and_opt_out(monkeypatch, tmp_path):
	for worker in (PipelineWorker, SingleDownloadWorker):
		assert inspect.signature(worker).parameters["force_download"].default is True
	for config, expected in (({}, True), ({"force_download_mode": False}, False)):
		monkeypatch.setattr("csvmusic.ui.library_mode.load_settings", lambda: config)
		dialog = LibrarySettingsDialog({"output_dir": str(tmp_path), "format": "mp3"})
		assert dialog.force.isChecked() is expected
		dialog.close()


def test_failed_database_install_rolls_back_artwork(tmp_path, monkeypatch):
	import pytest

	stage, player, backup = (tmp_path / name for name in ("stage", "device", "backup"))
	for root, content in ((stage, b"new"), (player, b"old")):
		(root / "Artwork").mkdir(parents=True)
		(root / "iTunes").mkdir()
		(root / "Artwork" / "ArtworkDB").write_bytes(content)
		(root / "iTunes" / "iTunesDB").write_bytes(content)
	(stage / "Artwork" / "F1029_1.ithmb").write_bytes(b"new")
	replace = sync.os.replace
	def fail_last(source, target):
		if target.name == "iTunesDB":
			raise OSError("simulated failure")
		replace(source, target)
	monkeypatch.setattr(sync.os, "replace", fail_last)
	with pytest.raises(OSError, match="simulated failure"):
		sync._publish_ipod_databases(stage, player, backup)
	assert (player / "Artwork" / "ArtworkDB").read_bytes() == b"old"
	assert (player / "iTunes" / "iTunesDB").read_bytes() == b"old"
	assert not (player / "Artwork" / "F1029_1.ithmb").exists()
