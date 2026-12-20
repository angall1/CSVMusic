# tabs only
import hashlib
import json

from csvmusic.core.ytmusic_match import (
	CONFIDENCE_MIN, _score, _candidate_artist_text, _candidate_version_markers,
	_version_markers, identity_matches,
)

MATCH_UPGRADE_VERSION = 1


def match_state(track: dict) -> str:
	fields = ("title", "artists", "downloaded_video_id", "downloaded_video_title",
		"downloaded_video_publisher", "preferred_video_id", "preferred_selection_locked",
		"accepted_match_fingerprint", "force_redownload")
	return hashlib.sha256(json.dumps([track.get(k) for k in fields], ensure_ascii=False).encode()).hexdigest()


def downloaded_candidate(track: dict) -> dict:
	return {"videoId": track.get("downloaded_video_id"), "title": track.get("downloaded_video_title"),
		"author": track.get("downloaded_video_publisher")}


def needs_match_upgrade(track: dict) -> bool:
	if (track.get("preferred_selection_locked") or track.get("force_redownload")
		or track.get("accepted_match_fingerprint") or not track.get("downloaded_video_id")):
		return False
	candidate = downloaded_candidate(track)
	if not candidate["title"] or not candidate["author"]:
		return False
	extra_versions = _candidate_version_markers(candidate) - _version_markers(track.get("title") or "") - {"remaster"}
	return not identity_matches(track, candidate) or bool(extra_versions)


def better_match(track: dict, candidate: dict) -> bool:
	current = downloaded_candidate(track)
	# Removing a rerecording label is not proof of the original recording.
	# Keep these same-song cases for manual review instead of auto-rematching.
	if (identity_matches(track, current)
		and "rerecorded" in _candidate_version_markers(current)
		and "rerecorded" not in _version_markers(track.get("title") or "")):
		return False
	return bool(candidate.get("videoId") and candidate["videoId"] != track.get("downloaded_video_id")
		and needs_match_upgrade(track) and identity_matches(track, candidate)
		and _score(track, candidate) >= CONFIDENCE_MIN
		and _score(track, candidate) > _score(track, downloaded_candidate(track)) + 0.10)


def apply_match_upgrade(track: dict, original_state: str, candidate: dict) -> bool:
	"""Queue an approved replacement only if the user has not changed the row."""
	if match_state(track) != original_state or not better_match(track, candidate):
		return False
	track["preferred_video_id"] = candidate["videoId"]
	track["preferred_video_label"] = f"{candidate.get('title') or ''} — {_candidate_artist_text(candidate)}"
	track["youtube_video_title"] = candidate.get("title")
	track["youtube_video_author"] = _candidate_artist_text(candidate)
	track["preferred_selection_locked"] = True
	track["force_redownload"] = True
	return True
