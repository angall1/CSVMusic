# tabs only
from typing import Dict, List, Optional, Tuple, Set, Literal
import re, time, unicodedata
from ytmusicapi import YTMusic

CONFIDENCE_MIN = 0.6
SEARCH_LIMIT = 12
ALT_SEARCH_LIMIT = 24
RATE_LIMIT_S = 0.35
DURATION_TOLERANCE_RATIO = 0.10
SHORT_TRACK_MAX_SECONDS = 45
SHORT_TRACK_TOLERANCE_SECONDS = 8
SEARCH_RETRY_COUNT = 2
SEARCH_RETRY_SLEEP_S = 0.9

_PENALTY_TERMS = {"cover","sped","slowed","nightcore","8d","reverb","mashup","karaoke","instrumental","demo","tribute","soundalike"}
_VERSION_PATTERNS = {
	"live": r"\blive\b",
	"mono": r"\bmono\b",
	"stereo": r"\bstereo\b",
	"acoustic": r"\bacoustic\b",
	"extended": r"\bextended\b|\blong version\b",
	"remix": r"\bremix(?:ed)?\b|\bmix\b|\bnew york vocal\b",
	"edit": r"\bedit\b|\bradio version\b",
	"single": r"\bsingle version\b|\boriginal single\b|\bu\.?s\.? single\b",
	"dub": r"\bdub\b",
	"rerecorded": r"\bre[ -]?record(?:ed|ing)\b",
	"twelve_inch": r"\b12[\"″]\s*(?:version|mix)\b",
	"remaster": r"\bremaster(?:ed)?\b",
	"album": r"\balbum version\b",
}
_CAST_PENALTY_TERMS = {"cast","original cast","tribute band","musical","orchestra"}

def _norm_text(s: str) -> str:
	text = unicodedata.normalize("NFKC", (s or "").casefold())
	return re.sub(r"\s+", " ", text).strip()

def _toks(s: str) -> set:
	text = _norm_text(s)
	text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
	return {tok for tok in re.findall(r"\w+", text, flags=re.UNICODE) if any(ch.isalnum() for ch in tok)}

def _candidate_artist_text(cand: Dict) -> str:
	if cand.get("artists"):
		try:
			return ", ".join(a.get("name", "") for a in cand["artists"])
		except Exception:
			pass
	return cand.get("author", "") or ""

def _candidate_album_text(cand: Dict) -> str:
	album = cand.get("album")
	if isinstance(album, dict):
		return str(album.get("name") or album.get("title") or "").strip()
	if isinstance(album, str):
		return album.strip()
	return ""

def _candidate_version_markers(cand: Dict) -> Set[str]:
	# YouTube Music may hide a version in the song title while exposing it in
	# the album, such as a clean song title attached to the album "Live Evil".
	title_markers = _version_markers(str(cand.get("title") or ""))
	album = _candidate_album_text(cand)
	album_markers = _version_markers(album)
	# An ordinary album name such as "The Mix-Up" is not remix evidence.
	if not re.search(r"\bremix(?:es|ed)?\b", album, flags=re.I):
		album_markers.discard("remix")
	return title_markers | album_markers

def _artist_names(artists) -> List[str]:
	names: List[str] = []
	if not isinstance(artists, list):
		return names
	for artist in artists:
		if not isinstance(artist, dict):
			continue
		name = (artist.get("name") or "").strip()
		if name:
			names.append(name)
	return names

def _result_author(result: Dict, artists) -> str:
	for key in ("author", "channel", "uploader", "name"):
		value = result.get(key)
		if isinstance(value, str) and value.strip():
			return value.strip()
	artist_names = _artist_names(artists)
	if artist_names:
		return ", ".join(artist_names)
	return ""

def _overlap_ratio(needle: set, haystack: set) -> float:
	return len(needle & haystack) / max(1, len(needle))


def _identity_title(title: str) -> str:
	"""Remove release labels without deleting ordinary words from song names."""
	qualifier = r"(?:\d{4}\s+)?(?:remaster(?:ed)?|live|acoustic|extended|radio edit|single version|album version|\d{1,2}[\"″”]\s*(?:mix|version|edit)|original(?: mix| version)?|rerecorded|re-recorded|mono(?: mix| version)?|stereo(?: mix| version)?|official (?:audio|video)|lyrics?)(?:\b.*)?"
	text = _norm_text(title)
	# Guest credits belong to artist identity, not the song's title identity.
	text = re.sub(r"[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+[^\)\]]*[\)\]]", " ", text)
	text = re.sub(r"\s+(?:feat\.?|ft\.?|featuring)\s+.+$", "", text)
	text = re.sub(r"[\(\[]([^\)\]]*)[\)\]]", lambda m: " " if re.fullmatch(qualifier, m[1].strip()) else m[0], text)
	text = re.sub(r"\s+[-–—]\s+" + qualifier + r"$", "", text)
	if len(_toks(text)) >= 3:
		text = re.sub(r"\s+(?:live|acoustic|(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?)$", "", text)
	return text.strip()


def title_matches(track: Dict, cand: Dict) -> bool:
	"""Require song-title evidence before any automatic download."""
	wanted = _toks(_identity_title(track.get("title") or ""))
	actual = _toks(_identity_title(cand.get("title") or ""))
	stopwords = {"the", "a", "an", "and", "of", "to", "in"}
	wanted = wanted - stopwords or wanted
	actual = actual - stopwords or actual
	if not wanted or not actual:
		return False
	return _overlap_ratio(wanted, actual) >= (1.0 if len(wanted) <= 2 else 0.8)



def _lead_artist(artists: str) -> str:
	# Preserve conjunctions in band names. A comma followed by a conjunction
	# inside a name (Earth, Wind & Fire) is ambiguous without structured credits.
	parts = re.split(r"\s*(?:[,;]|\b(?:feat\.?|ft\.?|featuring)\s+)\s*", artists, flags=re.I)
	if len(parts) < 2 or not parts[1] or re.search(r"&|\band\b", parts[1], re.I):
		return ""
	return parts[0].strip()


def _artist_evidence(track: Dict, cand: Dict) -> int:
	"""Return 2 for full credits, 1 for exact lead and title, 0 otherwise."""
	artists = track.get("artists") or ""
	lead = _lead_artist(artists)
	wanted_raw = _toks(re.sub(r"\b(?:feat|ft|featuring)\.?\s+", " ", artists, flags=re.I))
	actual_raw = _toks(_candidate_artist_text(cand))
	wanted = wanted_raw - {"the", "and"} or wanted_raw
	actual = actual_raw - {"the", "and", "topic", "official", "vevo"} or actual_raw
	if not wanted or not actual or (actual & {"tribute", "karaoke", "soundalike"}) - wanted:
		return 0
	primary = _toks(lead) - {"the", "and"} or _toks(lead)
	if primary and not primary <= actual:
		return 0
	title = str(cand.get("title") or "")
	# Bare "with" is ordinary title text in songs like A Horse with No Name.
	# Only treat it as a credit inside parentheses or brackets.
	credits = re.findall(r"(?:[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)|\s(?:feat\.?|ft\.?|featuring))\s+([^\)\]]+)", title, flags=re.I)
	credited = actual | (_toks(" ".join(credits)) - {"the", "and"}) if wanted & actual else actual
	if _overlap_ratio(wanted, credited) >= 0.8:
		return 2
	if not primary or actual != primary or credits:
		return 0
	wanted_title = _identity_title(track.get("title") or "")
	if not wanted_title or _identity_title(title) != wanted_title:
		return 0
	if (_candidate_version_markers(cand) ^ _version_markers(track.get("title") or "")) - {"remaster"}:
		return 0
	return 1


def artist_matches(track: Dict, cand: Dict) -> bool:
	return bool(_artist_evidence(track, cand))


def identity_matches(track: Dict, cand: Dict) -> bool:
	return title_matches(track, cand) and artist_matches(track, cand)

def _contains_non_latin_letters(value: str) -> bool:
	for char in value or "":
		if not char.isalpha():
			continue
		name = unicodedata.name(char, "")
		if "LATIN" not in name:
			return True
	return False


def _version_markers(value: str) -> Set[str]:
	text = _norm_text(value)
	return {marker for marker, pattern in _VERSION_PATTERNS.items() if re.search(pattern, text, flags=re.I)}

def _duration_s(d: Optional[int | str]) -> int:
	try:
		if d is None:
			return 0
		if isinstance(d, str):
			text = d.strip()
			if not text:
				return 0
			if ":" in text:
				total = 0
				for part in text.split(":"):
					total = total * 60 + int(part)
				return total
			return int(float(text))
		return int(d)
	except Exception:
		return 0

def _track_duration_s(track: Dict) -> int:
	try:
		return int(round((track.get("duration_ms") or 0) / 1000))
	except Exception:
		return 0

def _duration_within_tolerance(track: Dict, cand: Dict) -> bool:
	track_s = _track_duration_s(track)
	cand_s = _duration_s(cand.get("duration_seconds"))
	if track_s <= 0 or cand_s <= 0:
		return True
	if track_s <= SHORT_TRACK_MAX_SECONDS:
		return abs(track_s - cand_s) <= SHORT_TRACK_TOLERANCE_SECONDS
	return abs(track_s - cand_s) <= max(1.0, track_s * DURATION_TOLERANCE_RATIO)

def _score(track: Dict, cand: Dict) -> float:
	# Score title and artist separately so "tribute to ARTIST" in the title
	# does not masquerade as an actual artist match.
	track_title_tokens = _toks(_identity_title(track.get("title","")))
	track_artist_tokens = _toks(track.get("artists",""))
	cand_title = cand.get("title") or ""
	cand_art = _candidate_artist_text(cand)
	cand_title_tokens = _toks(_identity_title(cand_title))
	cand_artist_tokens = _toks(cand_art)
	title_overlap = _overlap_ratio(track_title_tokens, cand_title_tokens)
	# Extra title words can indicate another recording, not harmless release text.
	title_overlap *= 0.5 + 0.5 * min(1.0, len(track_title_tokens) / max(1, len(cand_title_tokens)))
	artist_overlap = _overlap_ratio(track_artist_tokens, cand_artist_tokens)

	# duration (CSV may not have; cand might)
	sp_s = _track_duration_s(track)
	yt_s = _duration_s(cand.get("duration_seconds"))
	if sp_s > 0 and yt_s > 0:
		delta = abs(sp_s - yt_s)
		if delta <= 6:
			d_score = 1.0
		elif delta <= 12:
			d_score = 0.9
		elif delta <= 20:
			d_score = 0.78
		elif delta <= 30:
			d_score = 0.62
		else:
			d_score = 0.45
	else:
		d_score = 0.7  # neutral baseline when no duration available

	# channel boost
	channel = _norm_text(cand.get("author") or "")
	ch_boost = 0.15 if ("topic" in channel or "official" in channel) else 0.0

	# penalties
	titleblob = _norm_text(cand_title + " " + cand_art)
	requested_title = _norm_text(track.get("title") or "")
	requested_versions = _version_markers(requested_title)
	candidate_versions = _candidate_version_markers(cand)
	p_pen = 0.0
	for t in _PENALTY_TERMS:
		if t in titleblob:
			p_pen += 0.10
	version_penalty = 0.0
	if requested_versions:
		for marker in requested_versions - candidate_versions:
			version_penalty += 0.02 if marker == "remaster" else 0.10
		for marker in candidate_versions - requested_versions:
			version_penalty += 0.03 if marker == "remaster" else 0.14
	else:
		# Prefer the ordinary studio/catalog version when Spotify did not ask
		# for a particular variant. Remasters are usually equivalent releases.
		version_penalty += 0.14 * len(candidate_versions - {"remaster"})
	# Versions are preferences, never a substitute for title and artist identity.
	p_pen += min(version_penalty, 0.18)
	if artist_overlap == 0.0:
		for t in _CAST_PENALTY_TERMS:
			if t in titleblob:
				p_pen += 0.18
	if "tribute" in titleblob and artist_overlap < 0.5:
		p_pen += 0.25
	version_boost = (0.14 if requested_versions - {"remaster"} else 0.02) if requested_versions and requested_versions == candidate_versions else 0.0
	total = max(0.0, d_score * 0.35 + title_overlap * 0.35 + artist_overlap * 0.25 + ch_boost + version_boost - p_pen)
	# Duration and artist alone cannot prove translated titles are the same song.
	# Keep these results available for manual selection, but never auto-accept.
	if not identity_matches(track, cand):
		total = min(total, 0.39)
	if cand.get("source") == "videos" and sp_s <= 0 and 0 < yt_s <= SHORT_TRACK_MAX_SECONDS:
		# Without a reference duration, a short promotional clip is not a safe replacement.
		total = min(total, 0.39)
	if _artist_evidence(track, cand) == 1:
		# A missing guest is safe for automatic selection only with corroboration.
		album = _norm_text(track.get("album") or "")
		if sp_s and yt_s:
			if abs(sp_s - yt_s) > 6:
				return min(total, 0.39)
		elif not album or album != _norm_text(_candidate_album_text(cand)):
			return min(total, 0.39)
		return min(total, 0.84)
	return min(total, 0.99)

def _clean_title_artist(title: str, artists: str) -> str:
	# Basic collapse of whitespace and stray separators for searching
	q = f"{title} {artists}".strip()
	q = re.sub(r"\s+", " ", q)
	q = q.replace(" - ", " ")
	q = q.replace("–", " ").replace("—", " ")
	return q.strip()

def _strip_noise(title: str) -> str:
	# Remove common bracketed qualifiers that hurt search recall
	# e.g., (feat. ...), [Official Video], (Live), etc.
	s = re.sub(r"[\(\[][^\)\]]*[Ff]eat[^\)\]]*[\)\]]", " ", title)
	s = re.sub(r"[\(\[][Oo]fficial[^\)\]]*[\)\]]", " ", s)
	s = re.sub(r"[\(\[][Ll]ive[^\)\]]*[\)\]]", " ", s)
	s = re.sub(r"[\(\[][Rr]emix[^\)\]]*[\)\]]", " ", s)
	# Remove any empty brackets left behind
	s = re.sub(r"[\(\)\[\]]", " ", s)
	return re.sub(r"\s+", " ", s).strip()

def _query_variants(track: Dict) -> List[str]:
	"""
	Generate a small set of search queries to improve recall across
	"&" vs "and", hyphens, and bracketed noise.
	Order variants from most specific to broader fallbacks.
	"""
	title = track.get("title", "") or ""
	artists = track.get("artists", "") or ""
	isrc = track.get("isrc")

	base_title = title
	clean_title = _strip_noise(_identity_title(base_title))
	base = _clean_title_artist(base_title, artists)
	clean = _clean_title_artist(clean_title, artists)

	variants: List[str] = []
	if isrc:
		variants.append(f"{isrc} {clean}")

	variants.append(base)
	if clean != base:
		variants.append(clean)

	lead = _lead_artist(artists)
	if lead:
		variants.append(_clean_title_artist(clean_title or base_title, lead))

	# Swap common conjunction styles
	if "&" in base:
		variants.append(base.replace("&", "and"))
	if re.search(r"\band\b", base, flags=re.I):
		variants.append(re.sub(r"\band\b", "&", base, flags=re.I))

	# Hyphen to space (already mostly handled in _clean_title_artist)
	if "-" in base:
		variants.append(base.replace("-", " "))

	# Deduplicate while preserving order
	seen: Set[str] = set()
	out: List[str] = []
	for q in variants:
		qq = re.sub(r"\s+", " ", q).strip()
		if qq and qq not in seen:
			seen.add(qq)
			out.append(qq)
	return out

SearchSource = Literal["music", "videos", "all"]


def _search_filter(yt: YTMusic, q: str, search_filter: str, limit: int) -> List[Dict]:
	res = yt.search(q, filter=search_filter, limit=limit) or []
	cands: List[Dict] = []
	source = "music" if search_filter == "songs" else "videos"
	for r in res:
		vid = r.get("videoId")
		if not vid:
			continue
		artists = r.get("artists")
		author = _result_author(r, artists)
		cands.append({
			"videoId": vid,
			"title": r.get("title"),
			"artists": artists if search_filter == "songs" else None,
			"author": author,
			"channel": author,
			"duration_seconds": _duration_s(r.get("duration_seconds") or r.get("duration")),
			"album": r.get("album"),
			"source": source,
		})
	return cands


def _search(yt: YTMusic, q: str, limit: int = SEARCH_LIMIT, source_mode: SearchSource = "all") -> List[Dict]:
	cands: List[Dict] = []
	if source_mode in ("music", "all"):
		cands.extend(_search_filter(yt, q, "songs", limit))
	if source_mode in ("videos", "all"):
		cands.extend(_search_filter(yt, q, "videos", limit))
	return cands


def _rank_candidates(
	yt: YTMusic,
	track: Dict,
	limit: int = SEARCH_LIMIT,
	source_mode: SearchSource = "all",
	*,
	enforce_duration: bool = True,
) -> List[Dict]:
	seen_vids: Set[str] = set()
	all_cands: List[Dict] = []
	for q in _query_variants(track):
		cands = _search(yt, q, limit, source_mode)
		for cand in cands:
			vid = cand.get("videoId")
			if not vid or vid in seen_vids:
				continue
			seen_vids.add(vid)
			all_cands.append(cand)

	if enforce_duration:
		within_duration = [cand for cand in all_cands if _duration_within_tolerance(track, cand)]
		has_confident_identity = any(identity_matches(track, cand) and _score(track, cand) >= CONFIDENCE_MIN for cand in within_duration)
		version_requested = bool(_version_markers(track.get("title") or "") - {"remaster"})
		if has_confident_identity or not version_requested:
			all_cands = within_duration
		else:
			# An edit/extended/mono request may have a different duration from
			# the available recording. Retain identity-matching alternatives.
			all_cands = [cand for cand in all_cands if _duration_within_tolerance(track, cand) or identity_matches(track, cand)]

	scored: List[Dict] = []
	for cand in all_cands:
		s = _score(track, cand)
		item = dict(cand)
		item["score"] = s
		item["version_markers"] = sorted(_candidate_version_markers(cand))
		scored.append(item)

	def priority(candidate: Dict) -> tuple[int, int, int, int, float, int]:
		score = float(candidate.get("score", 0.0) or 0.0)
		is_music = 1 if candidate.get("source") == "music" else 0
		# Prefer a confidently matching YouTube Music song over a regular
		# YouTube video. Below the confidence threshold, relevance still wins
		# so a poor music result cannot displace a usable video fallback.
		return (int(identity_matches(track, candidate)), 1 if score >= CONFIDENCE_MIN else 0, _artist_evidence(track, candidate) if score >= CONFIDENCE_MIN else 0, is_music if score >= CONFIDENCE_MIN else 0, score, is_music)

	return sorted(scored, key=priority, reverse=True)

def find_best(yt: YTMusic, track: Dict) -> Tuple[Optional[Dict], float, List[Dict]]:
	options = _rank_candidates(yt, track)
	if not options:
		last_exc: Exception | None = None
		for _ in range(SEARCH_RETRY_COUNT):
			time.sleep(SEARCH_RETRY_SLEEP_S)
			try:
				fresh = YTMusic()
				options = _rank_candidates(fresh, track)
			except Exception as exc:
				last_exc = exc
				continue
			if options:
				break
		if not options and last_exc is not None:
			raise last_exc
	if not options:
		return None, 0.0, []
	best = options[0]
	return (best if best["score"] >= CONFIDENCE_MIN and identity_matches(track, best) else None, best["score"], options)

def more_candidates(track: Dict, exclude_ids: Set[str] | None = None, limit: int = ALT_SEARCH_LIMIT, source_mode: SearchSource = "all") -> List[Dict]:
	exclude = set(exclude_ids or [])
	yt = YTMusic()
	# Alternatives are explicitly user-selected. Keep duration-mismatched results
	# visible while duration scoring still ranks likely versions first.
	options = _rank_candidates(yt, track, limit, source_mode, enforce_duration=False)
	visible = [opt for opt in options if opt.get("videoId") not in exclude]
	# Keep score order within each source, but make the manual browser's source
	# order predictable: YouTube Music first, regular YouTube second.
	return sorted(visible, key=lambda opt: (0 if identity_matches(track, opt) else 1, 0 if opt.get("source") == "music" else 1))

def batch_match(tracks: List[Dict]) -> List[Dict]:
	"""
	Input: list of track dicts (from csv_import.tracks_from_csv)
	Output: list of results with either 'match' or 'skipped': True
	"""
	yt = YTMusic()  # anonymous client; should work for public search endpoints
	results = []
	for t in tracks:
		res = {"track": t, "skipped": False, "match": None, "confidence": 0.0, "options": []}
		try:
			match, conf, options = find_best(yt, t)
			res["confidence"] = conf
			res["options"] = options
			if match is None:
				res["skipped"] = True
			else:
				res["match"] = match
		except Exception as e:
			res["skipped"] = True
			res["error"] = str(e)
		results.append(res)
		time.sleep(RATE_LIMIT_S)
	return results
