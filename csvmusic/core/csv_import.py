# tabs only
import csv, pathlib, os, tempfile
from typing import Union, List, Dict, Optional
import pandas as pd

# Canonical column names we expect (case-insensitive matching supported)
_CANON = {
	"track name": "Track name",
	"artist name": "Artist name",
	"artist names": "Artist name",
	"album": "Album",
	"album name": "Album",
	"playlist name": "Playlist name",
	"isrc": "ISRC",
	"spotify - id": "Spotify - id",
	"track uri": "Spotify - id",
	"release date": "Release date",
	"cover url": "Cover URL",
	"artwork url": "Cover URL",
	# Optional/ignored if missing:
	"type": "Type",
	"duration ms": "Duration (ms)",
	"duration (ms)": "Duration (ms)",
	"track number": "Track number",
	"track no": "Track number",
	"disc number": "Disc number",
	"disc no": "Disc number",
}

# Minimum set required to build track entries. External IDs and ISRC are useful
# hints when present, but downloads only need title/artist/playlist metadata.
_REQUIRED = ["Track name", "Artist name", "Playlist name"]
_OPTIONAL_TEXT = ["Album", "ISRC", "Spotify - id", "Release date", "Cover URL"]

def _read_csv_robust(path: pathlib.Path) -> pd.DataFrame:
	"""
	Try a few reasonable ways to read the CSV (handles BOM, comma/semicolon, fallback engine).
	"""
	errs = []
	fallback = None
	for kwargs in (
		{"encoding": None, "sep": ","},
		{"encoding": "utf-8-sig", "sep": ","},
		{"encoding": None, "sep": ";"},
		{"encoding": "utf-8-sig", "sep": ";"},
		{"encoding": "utf-8", "sep": ",", "engine": "python"},
		{"encoding": "utf-8-sig", "sep": ",", "engine": "python"},
	):
		try:
			frame = pd.read_csv(path, dtype=str, keep_default_na=False, **kwargs)
			# A wrong separator can parse successfully as a single column.
			if {"Track name", "Artist name"}.issubset(_normalize_headers(frame).columns):
				return frame
			if fallback is None:
				fallback = frame
		except Exception as e:
			errs.append(f"{kwargs}: {e}")
	if fallback is not None:
		return fallback
	raise ValueError("Failed to read CSV with multiple strategies:\n" + "\n".join(errs))

def _normalize_headers(df: pd.DataFrame) -> pd.DataFrame:
	"""
	Return a copy of df with standardized column names per _CANON.
	Matches case-insensitively and tolerates minor spacing/punctuation differences.
	"""
	def norm(s: str) -> str:
		return "".join(ch for ch in s.strip().lower() if ch.isalnum() or ch.isspace()).replace("  ", " ")
	# Build reverse lookup from normalized header → canonical
	reverse = {}
	for k, v in _CANON.items():
		reverse[norm(k)] = v

	renames = {}
	for col in df.columns:
		key = norm(str(col))
		if key in reverse:
			renames[col] = reverse[key]
	# apply
	out = df.copy()
	if renames:
		out = out.rename(columns=renames)
	return out

def load_csv(path: Union[str, pathlib.Path]) -> pd.DataFrame:
	"""
	Load the CSV and normalize headers.
	Raises FileNotFoundError or ValueError on problems.
	"""
	p = pathlib.Path(path)
	if not p.exists():
		raise FileNotFoundError(str(p))
	df = _read_csv_robust(p)
	df = _normalize_headers(df)
	if "Playlist name" not in df.columns:
		df["Playlist name"] = p.stem
	else:
		df["Playlist name"] = df["Playlist name"].fillna("").astype(str)
		playlist_names = df["Playlist name"].str.strip()
		df.loc[playlist_names == "", "Playlist name"] = p.stem

	# Check required columns (we intentionally do NOT require "Type")
	missing = [c for c in _REQUIRED if c not in df.columns]
	if missing:
		raise ValueError(f"CSV missing required columns: {missing}")

	# Normalize key columns to strings (avoid NaN weirdness later)
	for c in _REQUIRED:
		df[c] = df[c].astype(str).fillna("").str.strip()
	for c in _OPTIONAL_TEXT:
		if c in df.columns:
			df[c] = df[c].astype(str).fillna("").str.strip()

	# If present, normalize optional columns
	if "Type" in df.columns:
		df["Type"] = df["Type"].astype(str).fillna("").str.strip().str.lower()
	if "Duration (ms)" in df.columns:
		# Best-effort numeric
		df["Duration (ms)"] = pd.to_numeric(df["Duration (ms)"], errors="coerce").fillna(0).astype(int)
	for column in ("Track number", "Disc number"):
		if column in df.columns:
			df[column] = pd.to_numeric(df[column], errors="coerce").fillna(0).astype(int)

	# Distinct playlists must not collapse into the same output folder.
	from csvmusic.core.downloader import sanitize_name
	folders: dict[str, str] = {}
	for name in list_playlists(df):
		folder = sanitize_name(name).casefold()
		if folder in folders and folders[folder] != name:
			raise ValueError(f"Playlist names '{folders[folder]}' and '{name}' produce the same output folder. Rename one before importing.")
		folders[folder] = name

	return df


def _spotify_track_id(value: object) -> str | None:
	text = str(value or "").strip()
	if not text or text.casefold() == "nan":
		return None
	if text.casefold().startswith("spotify:track:"):
		return text.rsplit(":", 1)[-1] or None
	return text


def _release_year(value: object) -> int | None:
	text = str(value or "").strip()
	if not text or text.casefold() == "nan":
		return None
	try:
		year = int(text[:4])
	except (TypeError, ValueError):
		return None
	return year if 1000 <= year <= 9999 else None

def list_playlists(df: pd.DataFrame) -> List[str]:
	"""
	Return sorted unique playlist names (non-empty only).
	"""
	if "Playlist name" not in df.columns:
		return []
	pls = df["Playlist name"].dropna().astype(str).map(str.strip)
	return sorted([p for p in pls.unique().tolist() if p != ""])

def _is_valid_track_row(row: pd.Series) -> bool:
	"""
	Heuristic: treat as a track if there's a non-empty Track name.
	We do not rely on source-specific IDs or 'Type' because exports vary.
	"""
	title = str(row.get("Track name", "")).strip()
	return len(title) > 0

def tracks_from_csv(df: pd.DataFrame, playlist: Optional[str] = None) -> List[Dict]:
	"""
	Convert CSV rows to internal track dicts.
	- Optional playlist filter (exact match).
	- Ignores rows that don't look like tracks.
	- Duration is 0 if not provided; downstream matchers can still score by title/artist.
	"""
	from csvmusic.core.advanced_metadata import csv_fields
	work = df
	if playlist:
		work = work[work["Playlist name"] == playlist]

	# Keep only plausible tracks
	mask = work.apply(_is_valid_track_row, axis=1)
	work = work[mask]

	out: List[Dict] = []
	positions: dict[str, int] = {}
	for position, (_, r) in enumerate(work.iterrows(), start=1):
		isrc = str(r.get("ISRC", "")).strip()
		spid = _spotify_track_id(r.get("Spotify - id", ""))
		# duration if present
		if "Duration (ms)" in work.columns:
			try:
				dur_ms = int(r.get("Duration (ms)", 0)) if pd.notna(r.get("Duration (ms)")) else 0
			except Exception:
				dur_ms = 0
		else:
			dur_ms = 0

		playlist_name = str(r.get("Playlist name", "")).strip()
		positions[playlist_name] = positions.get(playlist_name, 0) + 1
		track_no = int(r.get("Track number", 0) or 0) if "Track number" in work.columns else 0
		disc_no = int(r.get("Disc number", 0) or 0) if "Disc number" in work.columns else 0
		extra = csv_fields(r)
		out.append({
			**({"advanced": extra} if extra else {}),
			"title": str(r.get("Track name", "")).strip(),
			"artists": str(r.get("Artist name", "")).strip(),
			"album": str(r.get("Album", "")).strip(),
			"playlist": str(r.get("Playlist name", "")).strip(),
			"isrc": isrc if isrc and isrc.lower() != "nan" else None,
			"sp_id": spid,
			"duration_ms": dur_ms,
			"year": _release_year(r.get("Release date", "")),
			"cover_url": str(r.get("Cover URL", "")).strip() or None,
			"track_no": track_no or positions[playlist_name],
			"disc_no": disc_no or 1,
		})
	return out


SKIPPED_CSV_FIELDS = ["Playlist name", "Track name", "Artist name", "Album", "ISRC", "Spotify - id", "Duration (ms)", "Release date", "Cover URL", "Track number", "Disc number", "Reason"]

def write_skipped_csv(path: Union[str, pathlib.Path], skipped: List[Dict]) -> pathlib.Path:
	"""
	Write tracks that were not downloaded as a CSV that load_csv() can read back,
	so a later run can retry just those rows. Each entry is {"track": dict, "reason": str}.
	"""
	path = pathlib.Path(path)
	# Write beside the destination, then replace: a failed write keeps the old CSV.
	fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".csvmusic-", suffix=".tmp")
	try:
		with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
			_write_skipped_rows(handle, skipped)
		os.replace(temporary, path)
	finally:
		pathlib.Path(temporary).unlink(missing_ok=True)
	return path


def _write_skipped_rows(handle, skipped: List[Dict]) -> None:
	from csvmusic.core.advanced_metadata import CSV_FIELDS, export_fields
	extras = [export_fields(entry.get("track") or {}) for entry in skipped]
	columns = [key for key in CSV_FIELDS if any(key in row for row in extras)]
	writer = csv.DictWriter(handle, fieldnames=SKIPPED_CSV_FIELDS + columns)
	writer.writeheader()
	for entry, row in zip(skipped, extras):
		track = entry.get("track") or {}
		writer.writerow({
			**{key: row.get(key) for key in columns},
			"Playlist name": track.get("playlist") or "",
			"Track name": track.get("title") or "",
			"Artist name": track.get("artists") or "",
			"Album": track.get("album") or "",
			"ISRC": track.get("isrc") or "",
			"Spotify - id": track.get("sp_id") or "",
			"Duration (ms)": track.get("duration_ms") or 0,
			"Release date": row.get("release_date") or track.get("year") or "",
			"Cover URL": track.get("cover_url") or "",
			"Track number": track.get("track_no") or 0,
			"Disc number": track.get("disc_no") or 1,
			"Reason": entry.get("reason") or "",
		})
