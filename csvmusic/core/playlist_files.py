"""Optional playlist files, independent of song downloads."""
import os
import pathlib
import subprocess
import tempfile

from csvmusic.core.downloader import sanitize_name
from csvmusic.core.paths import ffmpeg_path
from csvmusic.core.public_artwork import public_artwork_bytes
from csvmusic.core.subprocess_env import subprocess_kwargs


def save_playlist_cover(output_dir: str | pathlib.Path, name: str, url: str) -> pathlib.Path:
	"""Fetch a public cover and atomically save a real PNG in the audio folder."""
	data = public_artwork_bytes(url)
	if not data:
		raise ValueError("Playlist cover is unavailable or could not be downloaded.")
	result = subprocess.run(
		[str(ffmpeg_path()), "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
		 "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
		input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
		**subprocess_kwargs(),
	)
	if result.returncode or not result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
		raise ValueError("Could not convert the playlist cover to PNG.")
	folder = pathlib.Path(output_dir) / (sanitize_name(name) or "Playlist")
	folder.mkdir(parents=True, exist_ok=True)
	target = folder / "icon.png"
	fd, temporary = tempfile.mkstemp(prefix=".cover-", suffix=".png", dir=folder)
	try:
		with os.fdopen(fd, "wb") as stream:
			stream.write(result.stdout)
		os.replace(temporary, target)
	finally:
		pathlib.Path(temporary).unlink(missing_ok=True)
	return target
