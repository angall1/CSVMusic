from types import SimpleNamespace

import pytest

from csvmusic.core import playlist_files


def test_cover_is_converted_to_png_and_preserves_existing_on_failure(monkeypatch, tmp_path):
	monkeypatch.setattr(playlist_files, "public_artwork_bytes", lambda url: b"jpeg source")
	monkeypatch.setattr(playlist_files, "ffmpeg_path", lambda: "ffmpeg")
	monkeypatch.setattr(playlist_files.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"\x89PNG\r\n\x1a\nconverted"))
	path = playlist_files.save_playlist_cover(tmp_path, "Classics", "https://example.com/cover")
	assert path == tmp_path / "Classics" / "icon.png"
	assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
	monkeypatch.setattr(playlist_files.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout=b"bad"))
	with pytest.raises(ValueError):
		playlist_files.save_playlist_cover(tmp_path, "Classics", "https://example.com/cover")
	assert path.read_bytes().endswith(b"converted")
