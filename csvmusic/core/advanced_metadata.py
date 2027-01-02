"""Optional offline music tags. Only explicitly supported fields enter files."""
from functools import lru_cache
import math
import re
import threading
import time

import requests

FEATURES = ("tempo", "key", "mode", "time_signature", "danceability", "energy",
	"valence", "acousticness", "instrumentalness", "liveness", "speechiness", "loudness")
FIELDS = FEATURES + ("genre", "album_artist", "album_id", "artist_ids", "release_date",
	"album_type", "label", "copyright", "album_track_number",
	"total_tracks", "composer", "added_at",
	"primary_artist", "artist_names", "release_date_precision",
	"upc", "ean", "playlist_position", "spotify_playlist_id")


ANALYSIS_FIELDS = ("beat_regularity", "sample_rms_dbfs", "sample_level_range_db",
	"bass_fraction", "brightness_hz", "initial_key", "camelot")
CSV_FIELDS = tuple(key for key in FIELDS + ANALYSIS_FIELDS if key != "release_date")


def export_fields(track: dict) -> dict:
	"""Use saved measurements without reanalyzing files or accessing the network."""
	values = {**(track.get("exported_metadata") or {}), **(track.get("advanced") or {})}
	return _clean({key: values.get(key) for key in CSV_FIELDS + ("release_date",)})


def _items(data):
	if isinstance(data, dict):
		data = data.get("items")
	return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _id(data):
	return str(data.get("id") or data.get("uri") or "").split(":")[-1]


def _clean(values):
	return {key: str(value).replace("\x00", "").strip()[:2048] for key, value in values.items()
		if isinstance(value, (str, int, float)) and str(value).strip().lower() not in ("", "nan", "none", "null", "<na>")}


def spotify_fields(data: dict) -> dict:
	album = data.get("albumOfTrack") or data.get("album")
	album = album if isinstance(album, dict) else {}
	artists = _items(data.get("artists")) or _items(data.get("firstArtist")) + _items(data.get("otherArtists"))
	names = [str(a.get("name") or (a.get("profile") or {}).get("name") or "") for a in artists]
	codes = album.get("external_ids") or {}
	genres = []
	for obj in [data, album, *artists]:
		value = obj.get("genres")
		if isinstance(value, list):
			genres.extend(v for v in value if isinstance(v, str))
	date = album.get("release_date")
	parts = album.get("date")
	if not date and isinstance(parts, dict) and parts.get("year"):
		date = "-".join(str(parts[k]).zfill(2) for k in ("year", "month", "day") if parts.get(k))
	features = data.get("audio_features") or data.get("audioFeatures")
	features = features if isinstance(features, dict) else data
	return _clean({
		"primary_artist": next(iter(names), ""), "artist_names": "; ".join(filter(None, names)),
		"release_date_precision": album.get("release_date_precision"),
		"upc": codes.get("upc"), "ean": codes.get("ean"),
		"genre": "; ".join(dict.fromkeys(genres)),
		"album_artist": ", ".join(str(a.get("name") or (a.get("profile") or {}).get("name") or "") for a in _items(album.get("artists"))),
		"artist_ids": "; ".join(filter(None, (_id(a) for a in artists))), "album_id": _id(album),
		"album_type": album.get("album_type") or album.get("type"), "release_date": date,
		"label": album.get("label"), "total_tracks": album.get("total_tracks"),
		"album_track_number": data.get("trackNumber") or data.get("track_number"),
		"copyright": " / ".join(str(c.get("text") or "") for c in _items(album.get("copyrights") or album.get("copyright"))),
		**{key: features.get(key) for key in FEATURES},
	})


def csv_fields(row) -> dict:
	aliases = {"genres": "genre", "bpm": "tempo", "record_label": "label", "album_artists": "album_artist",
		"track_number": "album_track_number", "album_artist_name_s": "album_artist", "album_artist_names": "album_artist",
		"album_uri": "album_id", "artist_uri_s": "artist_ids", "loudness_db": "loudness", "added_at": "added_at"}
	values = {}
	for name, value in row.items():
		key = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
		key = aliases.get(key, key)
		if key in FIELDS + ANALYSIS_FIELDS:
			values[key] = value
	return _clean(values)


@lru_cache(maxsize=512)
def _public_track(track_id: str) -> dict:
	from csvmusic.core.spotify_import import _extract_initial_state
	response = requests.get("https://open.spotify.com/track/" + track_id, timeout=(3, 5))
	response.raise_for_status()
	state = _extract_initial_state(response.text)
	data = state["entities"]["items"]["spotify:track:" + track_id]
	from csvmusic.core.spotify_import import _duration_ms
	album = data.get("albumOfTrack") or {}
	return {**spotify_fields(data), **_clean({"album": album.get("name"), "duration_ms": _duration_ms(data) or None})}


def _musical_fields(values):
	try:
		bpm = float(values.get("tempo", ""))
		if math.isfinite(bpm) and 1 <= bpm <= 999:
			values["bpm"] = str(round(bpm))
	except ValueError:
		pass
	key, mode = values.get("key", ""), values.get("mode", "").lower()
	if key.isdigit() and 0 <= int(key) < 12 and mode in ("0", "1", "minor", "major"):
		values["initial_key"] = "C Db D Eb E F Gb G Ab A Bb B".split()[int(key)] + ("m" if mode in ("0", "minor") else "")
	elif re.fullmatch(r"[A-G][b#]?m?", key):
		values["initial_key"] = key


_apple_lock = threading.Lock()
_apple_next = 0.0


@lru_cache(maxsize=512)
def _apple_genre(title: str, artists: str, duration: int, album: str) -> str:
	"""Use catalog metadata only. Do not request previews or cover images."""
	from csvmusic.core.ytmusic_match import _identity_title, _lead_artist, _norm_text, _version_markers
	global _apple_next
	lead = _lead_artist(artists) or artists
	with _apple_lock:
		time.sleep(max(0, _apple_next - time.monotonic()))
		_apple_next = time.monotonic() + 3.1
		response = requests.get("https://itunes.apple.com/search", params={
			"term": f"{lead} {title}", "media": "music", "entity": "song", "limit": 15,
		}, timeout=(3, 5))
		response.raise_for_status()
	matches = []
	for item in response.json().get("results", []):
		if _norm_text(item.get("artistName")) not in {_norm_text(artists), _norm_text(lead)}:
			continue
		name = item.get("trackName") or ""
		if _identity_title(name) != _identity_title(title):
			continue
		if (_version_markers(name) ^ _version_markers(title)) - {"remaster"}:
			continue
		same_album = bool(album and _norm_text(item.get("collectionName")) == _norm_text(album))
		length = int(item.get("trackTimeMillis") or 0)
		delta = abs(duration - length) if duration and length else None
		if (delta is None and not same_album) or (delta is not None and delta > 6000):
			continue
		genre = str(item.get("primaryGenreName") or "").strip()
		if genre:
			matches.append((not same_album, delta if delta is not None else 6001, genre))
	return min(matches)[2] if matches else ""


def collect(track: dict, *, online: bool = True) -> dict:
	from csvmusic.core.log import log
	values = {}
	track_id = str(track.get("sp_id") or "")
	if re.fullmatch("[a-zA-Z0-9]{22}", track_id):
		try:
			if online:
				values.update(_public_track(track_id))
		except Exception:
			log("Advanced metadata: public Spotify details unavailable, using imported fields.")
		values["spotify_track_id"] = track_id
		values["spotify_uri"] = "spotify:track:" + track_id
	extra = track.get("advanced") or {}
	values.update(_clean({key: extra.get(key) for key in FIELDS + ANALYSIS_FIELDS}))
	values.update(_clean({key: track.get(key) for key in ("isrc", "playlist", "album")}))
	if track.get("duration_ms"):
		values["duration_ms"] = str(track["duration_ms"])
	if online and not values.get("genre") and track.get("title") and track.get("artists"):
		try:
			genre = _apple_genre(track["title"], track["artists"], int(values.get("duration_ms", 0)), values.get("album", ""))
			if genre:
				values["genre"] = genre
		except Exception:
			log("Advanced metadata: Apple genre unavailable. Keeping other tags.")
	if not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", values.get("release_date", "")):
		values.pop("release_date", None)
	_musical_fields(values)
	return values


def write_tags(audio, kind: str, values: dict) -> None:
	"""Write interoperable tags plus individually searchable extra fields."""
	from mutagen import id3
	standard = {
		"genre": ("TCON", "\xa9gen", "genre"), "album_artist": ("TPE2", "aART", "albumartist"),
		"composer": ("TCOM", "\xa9wrt", "composer"), "copyright": ("TCOP", "cprt", "copyright"),
		"label": ("TPUB", None, "label"), "isrc": ("TSRC", None, "isrc"),
		"bpm": ("TBPM", "tmpo", "bpm"), "initial_key": ("TKEY", None, "initialkey"),
		"album": ("TALB", "\xa9alb", "album"), "release_date": ("TDRC", "\xa9day", "date"),
	}
	for key, value in values.items():
		frame, atom, comment = standard.get(key, (None, None, key))
		name = key.upper()
		if kind == "mp3":
			if frame:
				audio.add(getattr(id3, frame)(encoding=1, text=[value]))
			else:
				audio.add(id3.TXXX(encoding=1, desc=name, text=[value]))
		elif kind == "opus":
			audio[comment] = [value]
		elif atom:
			audio[atom] = [int(value)] if atom == "tmpo" else [value]
		else:
			audio["----:com.apple.iTunes:" + name] = [value.encode("utf-8")]
