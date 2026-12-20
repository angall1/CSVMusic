# tabs only
import pathlib
import hashlib
import json
from dataclasses import dataclass

from csvmusic.core.downloader import sanitize_name


def track_filename_base(track: dict) -> str:
	"""Return the stable output stem, including an optional playlist-position prefix."""
	base = f"{track.get('artists', '')} - {track.get('title', '')}"
	if track.get("output_suffix"):
		base += f" [{track['output_suffix']}]"
	prefix = track.get("filename_prefix_number")
	if prefix not in (None, "", 0, False):
		try:
			position = max(1, int(prefix))
		except (TypeError, ValueError):
			position = 1
		width = max(2, int(track.get("filename_prefix_width") or 2))
		return f"{position:0{width}d}- {base}"
	return base


def expected_track_path(track: dict, out_root: pathlib.Path, fmt: str) -> pathlib.Path:
	playlist_name = track.get("playlist") or "Playlist"
	base = track_filename_base(track)
	return out_root / sanitize_name(playlist_name) / f"{sanitize_name(base)}.{fmt}"


def assign_output_names(tracks: list[dict], out_root: pathlib.Path, fmt: str) -> None:
	"""Disambiguate different recordings without renaming or deleting existing files."""
	groups: dict[str, list[dict]] = {}
	for track in tracks:
		plain = dict(track, output_suffix=None)
		key = str(expected_track_path(plain, out_root, fmt)).casefold()
		groups.setdefault(key, []).append(track)
	for group in groups.values():
		identities = {}
		for track in group:
			identity = next(([field, track[field]] for field in ("sp_id", "youtube_video_id", "apple_music_id", "id", "isrc") if track.get(field)), None)
			if identity is None:
				identity = [track.get(field) or "" for field in ("artists", "title", "album", "duration_ms")]
			digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
			identities.setdefault(digest, []).append(track)
		if len(identities) < 2:
			continue
		for digest, entries in identities.items():
			for track in entries:
				track["output_suffix"] = track.get("output_suffix") or digest
				track["output_collision"] = True
				# Old unsuffixed files cannot prove which recording they contain.
				stored = track.get("downloaded_path")
				plain = expected_track_path(dict(track, output_suffix=None), out_root, fmt)
				if stored and str(pathlib.Path(stored).absolute()).casefold() == str(plain.absolute()).casefold():
					track["downloaded_path"] = None


def duplicate_output_rows(tracks: list[dict], out_root: pathlib.Path, fmt: str) -> dict[int, int]:
	"""Map duplicate row indexes to the first row that owns the same output path."""
	first_by_path: dict[str, int] = {}
	assign_output_names(tracks, out_root, fmt)
	duplicates: dict[int, int] = {}
	for row, track in enumerate(tracks):
		path_key = str(expected_track_path(track, out_root, fmt)).casefold()
		primary = first_by_path.get(path_key)
		if primary is None:
			first_by_path[path_key] = row
		else:
			duplicates[row] = primary
	return duplicates


@dataclass(frozen=True)
class TrackOutputPlan:
	"""Account for every playlist row before a download starts."""
	duplicate_rows: dict[int, int]
	existing_rows: tuple[int, ...]
	queued_rows: tuple[int, ...]

	@property
	def total_rows(self) -> int:
		return len(self.existing_rows) + len(self.queued_rows) + len(self.duplicate_rows)

	@property
	def unique_file_rows(self) -> int:
		return len(self.existing_rows) + len(self.queued_rows)


def plan_track_outputs(tracks: list[dict], out_root: pathlib.Path, fmt: str) -> TrackOutputPlan:
	"""Classify rows as unique existing files, queued files, or shared-file duplicates."""
	duplicates = duplicate_output_rows(tracks, out_root, fmt)
	existing: list[int] = []
	queued: list[int] = []
	for row, track in enumerate(tracks):
		if row in duplicates:
			continue
		if expected_track_path(track, out_root, fmt).exists() and not track.get("force_redownload", False):
			existing.append(row)
		else:
			queued.append(row)
	return TrackOutputPlan(duplicates, tuple(existing), tuple(queued))
