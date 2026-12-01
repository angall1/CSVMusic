"""Adapter for the V1 two-slot music library and V2 FAT scan snapshot."""
from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unicodedata
import uuid

from mutagen.mp3 import MP3


def is_music_card(root: Path) -> bool:
	return (root / "music").is_dir() and (root / "hipboy/state").is_dir() and (
		(root / "hipboy/library").is_dir() or (root / "hipboy/assets/tracks.tsv").is_file()
	)


def confined(root: Path, path: Path) -> Path:
	root, path = root.resolve(), path.resolve()
	if not path.is_relative_to(root):
		raise ValueError("Destination leaves the device music folder.")
	if any(char in str(path) for char in ("\t", "\n", "\r")):
		raise ValueError("Device paths cannot contain tabs or newlines.")
	return path


def active_index(root: Path) -> Path:
	for name in ("library-current", "library-current.bak"):
		pointer = root / "hipboy/state" / name
		if pointer.is_file():
			slot = pointer.read_text(encoding="utf-8").strip()
			if slot in ("a", "b"):
				base = root / "hipboy/library" / slot
				if (base / "complete").is_file():
					if (base / "complete").read_text().strip() != "V1":
						raise ValueError("Unsupported device index version.")
					return base
	return root / "hipboy/assets"


def rows(path: Path) -> list[list[str]]:
	if not path.is_file():
		return []
	return [line.split("\t") for line in path.read_text(encoding="utf-8-sig").splitlines() if line]


def clean(value: object) -> str:
	return str(value).replace("\t", " ").replace("\n", " ").replace("\r", " ")


def _json(path: Path) -> dict:
	if not path.is_file():
		return {}
	value = json.loads(path.read_text(encoding="utf-8-sig"))
	if not isinstance(value, dict):
		raise ValueError(f"Invalid device metadata: {path.name}")
	return value


def walk_music(root: Path) -> list[Path]:
	music = root / "music"
	paths = [music]
	for directory, children, files in os.walk(music, followlinks=False):
		children[:] = sorted(n for n in children if not n.startswith(".") and not (Path(directory) / n).is_symlink())
		for name in children + files:
			if name.startswith("."):
				continue
			path = Path(directory) / name
			if path.is_symlink():
				raise ValueError("Symlinks in the music tree are not supported.")
			if path.is_dir() or path.suffix.lower() in (".mp3", ".m3u", ".m3u8") or name.lower() in ("icon.png", "cover.png", "folder.png"):
				confined(music, path)
				if len(path.relative_to(music).parts) > 17:
					raise ValueError("Device folder nesting exceeds 16 levels.")
				paths.append(path)
				if len(paths) > 5000:
					raise ValueError("Device index exceeds 5000 entries.")
	return sorted(paths, key=lambda p: p.relative_to(root).as_posix())


def playlist_entries(path: Path, music: Path) -> list[Path]:
	if path.stat().st_size > 1024 * 1024:
		raise ValueError(f"Playlist is too large: {path.name}")
	try:
		text = path.read_text(encoding="utf-8-sig")
	except UnicodeDecodeError:
		text = path.read_text(encoding="cp1252")
	entries = []
	for line in text.splitlines():
		line = line.strip().replace("\\", "/")
		if not line or line.startswith("#"):
			continue
		if line.startswith("/") or ":" in line:
			raise ValueError(f"Playlist needs relative offline paths: {path.name}")
		target = confined(music, path.parent / line)
		if not target.is_file() or target.suffix.lower() != ".mp3":
			raise ValueError(f"Missing or unsupported playlist entry in {path.name}: {line}")
		entries.append(target)
	if len(entries) > 8192:
		raise ValueError("Device playlist exceeds 8192 entries.")
	return entries


def inspect_playlists(root: Path, status=None) -> list:
	from csvmusic.core.device_sync import DevicePlaylist
	if status:
		status("Reading nested music folders and playlist metadata...")
	music = root / "music"
	paths = walk_music(root)
	old_tracks = {row[1]: row for row in rows(active_index(root) / "tracks.tsv") if len(row) == 5}
	result = []
	for folder in (p for p in paths if p.is_dir()):
		mp3s = [p for p in paths if p.parent == folder and p.suffix.lower() == ".mp3"]
		playlists = [p for p in paths if p.parent == folder and p.suffix.lower() in (".m3u", ".m3u8")]
		if not mp3s and not playlists:
			continue
		entries = playlist_entries(playlists[0], music) if playlists else mp3s
		info = _json(folder / "hipboy.json")
		managed = _json(folder / ".csvmusic-sync.json")
		name = str(managed.get("name") or info.get("name") or folder.name)
		url = str(managed.get("source_url") or (info.get("sources", {}).get("spotify") or {}).get("url") or "")
		identities = []
		for path in entries:
			known = managed.get("files", {}).get(path.name, {})
			stat = path.stat()
			if known and known.get("size") == stat.st_size and known.get("mtime_ns") == stat.st_mtime_ns:
				identities.append(known.get("identity") or "unknown")
			else:
				old = old_tracks.get("/" + path.relative_to(root).as_posix())
				identities.append(f"text:{old[3]}|{old[2]}" if old else "unknown")
		result.append(DevicePlaylist(name, len(entries), tuple(identities), folder.relative_to(music).as_posix(), url))
	return result


def matching_playlist(playlist: dict, catalog: list):
	url = str(playlist.get("url") or "").split("?", 1)[0].rstrip("/")
	matches = [p for p in catalog if url and p.source_url.split("?", 1)[0].rstrip("/") == url]
	if not matches:
		name = unicodedata.normalize("NFKC", str(playlist.get("name") or "")).casefold()
		matches = [p for p in catalog if unicodedata.normalize("NFKC", p.name).casefold() == name]
	if len(matches) > 1:
		raise ValueError(f"Multiple device folders match {playlist.get('name')}; choose an unambiguous folder/name before syncing.")
	return matches[0] if matches else None


def sampled_id(path: Path) -> str:
	"""HIPQ1 identity used by the current firmware for newly indexed files."""
	size, block = path.stat().st_size, 16384
	digest = hashlib.sha256(b"HIPQ1" + size.to_bytes(8, "little"))
	with path.open("rb") as stream:
		if size <= block * 3:
			digest.update(stream.read())
		else:
			for offset in (0, (size - block) // 2, size - block):
				stream.seek(offset)
				data = stream.read(block)
				if len(data) != block:
					raise OSError("Short read while generating device track identity.")
				digest.update(data)
	return digest.hexdigest()[:24]


def fat_stamp(path: Path) -> int:
	if sys.platform.startswith("win"):
		# FAT uses local wall time. Windows' FILETIME conversion applies the
		# current bias; datetime.fromtimestamp applies historical DST instead.
		import ctypes
		from ctypes import wintypes
		value = path.stat().st_mtime_ns // 100 + 116444736000000000
		utc = wintypes.FILETIME(value & 0xFFFFFFFF, value >> 32)
		local = wintypes.FILETIME()
		date, clock = wintypes.WORD(), wintypes.WORD()
		kernel = ctypes.windll.kernel32
		if not kernel.FileTimeToLocalFileTime(ctypes.byref(utc), ctypes.byref(local)) or not kernel.FileTimeToDosDateTime(ctypes.byref(local), ctypes.byref(date), ctypes.byref(clock)):
			raise OSError("Could not read FAT timestamp.")
		return (date.value << 16) | clock.value
	date = datetime.datetime.fromtimestamp(path.stat().st_mtime)
	if not 1980 <= date.year <= 2107:
		raise ValueError("File timestamp is outside the FAT date range.")
	return ((date.year - 1980) << 25) | (date.month << 21) | (date.day << 16) | (date.hour << 11) | (date.minute << 5) | (date.second // 2)


def _atomic(path: Path, data: bytes) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	temp = path.with_name(path.name + ".csvmusic-tmp")
	try:
		with temp.open("wb") as stream:
			stream.write(data)
			stream.flush()
			os.fsync(stream.fileno())
		if temp.read_bytes() != data:
			raise OSError("Device write verification failed.")
		os.replace(temp, path)
	finally:
		temp.unlink(missing_ok=True)


def _tsv(rows_data: list) -> bytes:
	return ("".join("\t".join(clean(v) for v in row) + "\n" for row in rows_data)).encode("utf-8")


def _image_bits(image, size: int) -> bytes:
	from PySide6.QtGui import QImage
	from PySide6.QtCore import Qt
	if image.isNull():
		raise ValueError("Unreadable artwork image.")
	image = image.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_Grayscale8)
	pixels = bytes(image.constBits())
	bayer = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
	bits = bytearray(size * size // 8)
	for y in range(size):
		for x in range(size):
			if pixels[y * image.bytesPerLine() + x] * 32 < 255 * (bayer[y % 4][x % 4] * 2 + 1):
				bits[y * (size // 8) + x // 8] |= 1 << (7 - x % 8)
	return bytes(bits)


def _icon(path: Path) -> bytes:
	from PySide6.QtGui import QImage
	return _image_bits(QImage(str(path)), 40)


def _prepare_artwork(root: Path, prepared: Path, tracks: list) -> int:
	from mutagen.id3 import ID3, ID3NoHeaderError
	assets = root / "hipboy/assets"
	converted = 0
	for row in tracks:
		identity = row[0]
		if len(identity) != 24 or any(c not in "0123456789abcdef" for c in identity):
			continue
		missing = [size for size in (40, 160) if not any(p.is_file() and p.stat().st_size == size * size // 8 for p in (
			assets / f"art{size}" / identity[:2] / f"{identity}.bin", assets / f"art{size}/{identity}.bin",
		))]
		if not missing:
			continue
		try:
			pictures = ID3(root / row[1].lstrip("/")).getall("APIC")
		except ID3NoHeaderError:
			continue
		if not pictures:
			continue
		from PySide6.QtGui import QImage
		picture = next((p for p in pictures if p.type == 3), pictures[0])
		image = QImage.fromData(picture.data)
		if image.isNull():
			continue
		for size in missing:
			_atomic(prepared / "_artwork" / f"art{size}" / identity[:2] / f"{identity}.bin", _image_bits(image, size))
		converted += 1
	return converted


def build_index(root: Path, destination: Path, progress=None) -> dict:
	"""Prepare a compatible index off-device; retain IDs and unmodified folder order."""
	paths = walk_music(root)
	music = (root / "music").resolve()
	old = active_index(root)
	old_tracks = {r[1]: r for r in rows(old / "tracks.tsv") if len(r) == 5}
	old_scan = {r[0]: r for r in rows(old / "scan.tsv") if len(r) == 4}
	old_orders = {}
	for row in rows(old / "order.tsv"):
		if len(row) == 2:
			old_orders.setdefault(row[0], []).append(row[1])
	folders = [p.resolve() for p in paths if p.is_dir()]
	songs = [p.resolve() for p in paths if p.suffix.lower() == ".mp3" and p.is_file()]
	if len(folders) > 512 or len(songs) > 4096:
		raise ValueError("Device supports at most 512 folders and 4096 MP3 files.")
	tracks, snapshot, by_path = [], [("V2",)], {}
	for path in paths:
		rel = "/" + path.relative_to(root).as_posix()
		entry = [rel, str(0 if path.is_dir() else path.stat().st_size), str(0 if path.is_dir() else fat_stamp(path)), "1" if path.is_dir() else "0"]
		snapshot.append(entry)
		if path.resolve() not in songs:
			continue
		prior = old_tracks.get(rel)
		if prior and old_scan.get(rel) == entry:
			row = prior
		else:
			media = MP3(path)
			if media.info.sample_rate not in (44100, 48000) or not math.isfinite(media.info.length) or media.info.length <= 0:
				raise ValueError(f"Unsupported MP3 for device: {path.name}")
			tags = media.tags or {}
			title, artist = clean(tags.get("TIT2", path.stem)), clean(tags.get("TPE1", "Unknown artist"))
			identity = prior[0] if prior and prior[2:4] == [title, artist] else sampled_id(path)
			row = [identity, rel, title, artist, f"{media.info.length:.3f}"]
		tracks.append(row)
		by_path[path.resolve()] = row
		if progress:
			progress(len(tracks), len(songs), f"Indexing music: {path.name}")
	groups, orders, assigned = [], {}, {}
	ids = {folder: index - 1 for index, folder in enumerate(folders)}
	for folder in folders:
		members = [by_path[p][0] for p in songs if p.parent == folder]
		prior = next((sequence for sequence in old_orders.values() if members and set(sequence) == set(members)), members)
		orders[folder] = prior
		key = "-"
		cover = next((folder / name for name in ("icon.png", "cover.png", "folder.png") if (folder / name).is_file()), None)
		if cover:
			key = hashlib.sha256(("/music" + ("/" + folder.relative_to(music).as_posix() if folder != music else "")).encode()).hexdigest()[:16]
			_atomic(destination / "icons40" / f"{key}.bin", _icon(cover))
		groups.append([ids[folder], -2 if folder == music else ids[folder.parent], "MUSIC" if folder == music else folder.name, key])
	for path in paths:
		if path.suffix.lower() not in (".m3u", ".m3u8"):
			continue
		entries = playlist_entries(path, music)
		if not entries:
			continue
		folder = path.parent.resolve() if any(p.parent == path.parent.resolve() for p in entries) else Path(os.path.commonpath([str(p.parent) for p in entries]))
		sequence = [by_path[p][0] for p in entries]
		if folder in assigned and assigned[folder] != sequence:
			raise ValueError(f"Conflicting playlists in {folder.name}; keep one authoritative order.")
		assigned[folder] = sequence
		orders[folder] = sequence
	for name, content in (("tracks.tsv", tracks), ("groups.tsv", groups), ("order.tsv", [(ids[f], identity) for f in folders for identity in orders[f]]), ("scan.tsv", snapshot)):
		_atomic(destination / name, _tsv(content))
	if progress:
		progress(0, 1, "Preparing missing embedded artwork...")
	artwork = _prepare_artwork(root, destination, tracks)
	_atomic(destination / "complete", b"V1\n")
	return {"tracks": len(tracks), "folders": len(folders) - 1, "entries": len(paths), "artwork_prepared": artwork}


def publish_index(root: Path, prepared: Path, backup: Path) -> None:
	old = active_index(root)
	slot = "b" if old == root / "hipboy/library/a" else "a"
	destination = root / "hipboy/library" / slot
	if destination.exists():
		shutil.copytree(destination, backup / "previous-inactive-index")
	(destination / "complete").unlink(missing_ok=True)
	for path in prepared.rglob("*"):
		if path.is_file() and path.name != "complete" and "_artwork" not in path.relative_to(prepared).parts:
			_atomic(destination / path.relative_to(prepared), path.read_bytes())
	# Artwork is additive: preserve existing caches and playback history.
	for path in (prepared / "_artwork").rglob("*.bin"):
		_atomic(root / "hipboy/assets" / path.relative_to(prepared / "_artwork"), path.read_bytes())
	_atomic(destination / "complete", b"V1\n")
	pointer = root / "hipboy/state/library-current"
	if pointer.is_file():
		_atomic(pointer.with_name("library-current.bak"), pointer.read_bytes())
	_atomic(pointer, (slot + "\n").encode())


def _hash(path: Path) -> str:
	digest = hashlib.sha256()
	with path.open("rb") as stream:
		for data in iter(lambda: stream.read(1024 * 1024), b""):
			digest.update(data)
	return digest.hexdigest()


def sync_music_card(device, library: dict, progress):
	from csvmusic.core.device_sync import _ready_playlists, _ipod_track_identity, SyncResult
	from csvmusic.core.downloader import sanitize_name
	root = device.root.resolve()
	if not is_music_card(root):
		raise ValueError("Expected music card is no longer mounted.")
	ready, skipped = _ready_playlists(library)
	if not ready:
		return SyncResult(0, 0, 0, tuple(skipped))
	if any(source.suffix.lower() != ".mp3" for _, tracks in ready for _, source in tracks):
		raise ValueError("This music card requires MP3. Download the selected playlists as MP3 before syncing.")
	catalog = inspect_playlists(root)
	plans = []
	for playlist, tracks in ready:
		key = f"{playlist.get('platform') or 'spotify'}:{playlist.get('id')}"
		match = matching_playlist(playlist, catalog)
		rel = match.relative_folder if match else library.get("device_destinations", {}).get(key)
		if rel is None:
			raise ValueError(f"Choose a destination for {playlist.get('name')} before syncing.")
		folder = confined(root / "music", root / "music" / rel)
		if folder == root / "music":
			raise ValueError("Each playlist needs its own folder under the music root.")
		if not match and folder.exists() and any(folder.iterdir()):
			raise ValueError(f"Destination {folder.name} already contains unrelated content; choose another folder.")
		if any(folder == p[1] for p in plans):
			raise ValueError("Two selected playlists cannot share the same destination folder.")
		if len({p.name.casefold() for _, p in tracks}) != len(tracks):
			raise ValueError("Duplicate filenames in a playlist must be resolved before syncing.")
		plans.append((playlist, folder, tracks))
	needed = sum(source.stat().st_size for _, _, tracks in plans for _, source in tracks)
	if shutil.disk_usage(root).free < needed + 32 * 1024 * 1024:
		raise OSError("Not enough free space for a verified sync and recovery backup.")
	backup = root / "music/.hipboy-manager/backups" / ("csvmusic-" + uuid.uuid4().hex)
	backup.mkdir(parents=True)
	changed = []
	def replace(path: Path, data: bytes):
		path = confined(root / "music", path)
		if path not in changed:
			if path.exists():
				target = backup / "files" / path.relative_to(root / "music")
				target.parent.mkdir(parents=True, exist_ok=True)
				shutil.copy2(path, target)
			changed.append(path)
		_atomic(path, data)
	copied = reused = done = 0
	total = sum(len(tracks) for _, _, tracks in plans)
	try:
		for playlist, folder, tracks in plans:
			name = str(playlist.get("name") or "Playlist")
			files, sequence = {}, []
			for track, source in tracks:
				destination = folder / source.name
				progress(done, total, f"Syncing {name}: {source.name}")
				digest = _hash(source)
				if destination.is_file() and _hash(destination) == digest:
					reused += 1
				else:
					replace(destination, source.read_bytes())
					if _hash(destination) != digest:
						raise OSError("Copied audio failed hash verification.")
					copied += 1
				stat = destination.stat()
				files[source.name] = {"identity": _ipod_track_identity(track), "sha256": digest, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
				sequence.append(source.name)
				done += 1
			manifest = ("#EXTM3U\n#PLAYLIST:" + clean(name) + "\n" + "\n".join(sequence) + "\n").encode("utf-8")
			# Rewrite existing adjacent playlists too, avoiding conflicting orders.
			manifests = [p for p in folder.iterdir() if p.suffix.lower() in (".m3u", ".m3u8")]
			for path in manifests or [folder / ((sanitize_name(name) or "Playlist") + ".m3u8")]:
				replace(path, manifest)
			cover = tracks[0][1].parent / "icon.png"
			if cover.is_file():
				replace(folder / "icon.png", cover.read_bytes())
			replace(folder / ".csvmusic-sync.json", json.dumps({"name": name, "source_url": playlist.get("url"), "files": files}, ensure_ascii=False).encode("utf-8"))
		with tempfile.TemporaryDirectory(prefix="csvmusic-index-") as temp:
			prepared = Path(temp)
			build_index(root, prepared, progress)
			progress(1, 1, "Activating verified music index...")
			publish_index(root, prepared, backup)
	except Exception:
		for path in reversed(changed):
			previous = backup / "files" / path.relative_to(root / "music")
			if previous.is_file():
				_atomic(path, previous.read_bytes())
			else:
				path.unlink(missing_ok=True)
		raise
	return SyncResult(len(ready), copied, reused, tuple(skipped))
