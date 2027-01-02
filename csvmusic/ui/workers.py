# tabs only
from csvmusic.ui.ipod_profiles import COVER_SIZES
from PySide6.QtCore import QObject, Signal, QThread, Slot
from dataclasses import dataclass, field
import tempfile
import threading
import pathlib, traceback, time, random
import subprocess
import json
import sqlite3
import re, unicodedata
from typing import List, Dict

from ytmusicapi import YTMusic

from csvmusic.core.csv_import import load_csv, tracks_from_csv
from csvmusic.core.url_import import fetch_music_url
from csvmusic.core.log import log
from csvmusic.core.ytmusic_match import find_best, more_candidates, title_matches, RATE_LIMIT_S, CONFIDENCE_MIN
from csvmusic.core.downloader import (
	download_m4a, download_mp3, download_opus, tag_file, yt_thumbnail_bytes, cover_art_url_bytes, write_m3u, sanitize_name,
	youtube_batch_mitigation, build_ytdlp_mitigation_args, detect_youtube_risk,
	YOUTUBE_MITIGATION_NONE, YOUTUBE_MITIGATION_AGGRESSIVE, YouTubeMitigationProfile, AgeRestrictedError, MissingRuntimeError, VerificationRequired, verified_retry
)
from csvmusic.core.paths import ytdlp_path as _resolve_ytdlp, INTERNAL_YTDLP
from csvmusic.core.subprocess_env import subprocess_kwargs
from csvmusic.core.update_check import UpdateInfo, fetch_available_update
from csvmusic.core.track_output import expected_track_path, track_filename_base, assign_output_names
from csvmusic.core.library import library_track_path

_FORCE_FALLBACK_MIN_SCORE = 0.45


class UpdateCheckWorker(QThread):
	sig_done = Signal(bool, object)

	def __init__(self, current_version: str, parent: QObject | None = None):
		super().__init__(parent)
		self.current_version = current_version

	def run(self):
		update: UpdateInfo | None = None
		try:
			update = fetch_available_update(self.current_version)
		except Exception as exc:
			log(f"update check unavailable: {exc}")
			self.sig_done.emit(False, None)
			return
		self.sig_done.emit(True, update)

class MusicURLImportWorker(QThread):
	sig_done = Signal(bool, dict, str)

	def __init__(self, playlist_url: str, parent: QObject | None = None):
		super().__init__(parent)
		self.playlist_url = playlist_url

	def run(self):
		try:
			playlist = fetch_music_url(self.playlist_url)
			self.sig_done.emit(True, {
				"id": playlist.id,
				"name": playlist.name,
				"tracks": playlist.tracks,
				"total_count": playlist.total_count,
				"source_type": playlist.source_type,
				"platform": playlist.platform,
				"warning": playlist.warning,
			}, "")
		except Exception as exc:
			log(f"url import failure: url='{self.playlist_url}' error={exc}")
			self.sig_done.emit(False, {}, str(exc))

def _legacy_cover_size(legacy_options: Dict | None, *, embed_art: bool) -> int:
	if not embed_art:
		return 0
	if not legacy_options or not legacy_options.get("enabled"):
		return 600
	model = legacy_options.get("model")
	if model in COVER_SIZES:
		return COVER_SIZES[model]
	mode = str(legacy_options.get("cover_art_mode") or "standard").lower()
	if mode == "off":
		return 0
	if mode == "small":
		return 300
	if mode == "medium":
		return 450
	return 600


def _track_cover_bytes(track: Dict, video_id: str) -> bytes | None:
	"""Prefer source artwork, but never suppress the YouTube fallback."""
	cover = cover_art_url_bytes(track.get("cover_url"))
	if cover:
		return cover
	return yt_thumbnail_bytes(video_id)

def _legacy_cbr_bitrate(legacy_options: Dict | None) -> int | None:
	if not legacy_options or not legacy_options.get("enabled"):
		return None
	mode = str(legacy_options.get("mp3_mode") or "").lower()
	if mode == "cbr_192":
		return 192
	if mode == "cbr_256":
		return 256
	if mode == "cbr_320":
		return 320
	return None

def _norm_text(text: str) -> str:
	return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", (text or "").casefold())).strip()

def _tokens(text: str) -> set[str]:
	return {tok for tok in re.findall(r"\w+", _norm_text(text), flags=re.UNICODE) if any(ch.isalnum() for ch in tok)}

def _run_yt_dlp_command(cmd: list[str], *, timeout: int) -> subprocess.CompletedProcess[str]:
	if cmd and cmd[0] == INTERNAL_YTDLP:
		stdout_buf: list[str] = []
		stderr_buf: list[str] = []
		try:
			from yt_dlp import main as yt_dlp_main
		except Exception as exc:
			return subprocess.CompletedProcess(cmd, 1, "", f"failed to import yt_dlp module: {exc}")
		import io
		import contextlib
		out = io.StringIO()
		err = io.StringIO()
		with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
			try:
				rc = yt_dlp_main(cmd[1:])
			except SystemExit as exc:
				code = exc.code
				if isinstance(code, int):
					rc = code
				elif code is None:
					rc = 0
				else:
					rc = 1
			except Exception as exc:
				rc = 1
				err.write(str(exc))
		return subprocess.CompletedProcess(cmd, rc, out.getvalue(), err.getvalue())
	return subprocess.run(
		cmd,
		stdout=subprocess.PIPE,
		stderr=subprocess.PIPE,
		text=True,
		encoding="utf-8",
		errors="replace",
		timeout=timeout,
		**subprocess_kwargs()
	)

@dataclass
class _VerificationRequest:
	title: str
	path: pathlib.Path
	finished: threading.Event = field(default_factory=threading.Event)
	accepted: bool = False


class _DownloadThread(QThread):
	verification_requested = Signal(object)

	def __init__(self, parent=None):
		super().__init__(parent)
		self.verification_seen = False
		self.runtime_failure = ""
		self.verification_requested.connect(self._show_verification)

	@Slot(object)
	def _show_verification(self, request: _VerificationRequest) -> None:
		# QThread objects live on the creator (GUI) thread.
		try:
			from csvmusic.ui.youtube_popup import sign_in_dialog
			if getattr(self, "_stop", False) or self.isInterruptionRequested():
				return
			dialog = sign_in_dialog(self.parent(), retry_path=request.path, track_name=request.title)
			try:
				request.accepted = bool(dialog.exec() and dialog.cookie_path)
			finally:
				dialog.deleteLater()
		finally:
			request.finished.set()

	def _ask_verification(self, request: _VerificationRequest) -> bool:
		if self.parent() is None or getattr(self, "_stop", False) or self.isInterruptionRequested():
			return False
		self.verification_requested.emit(request)
		request.finished.wait()
		return request.accepted and not getattr(self, "_stop", False) and not self.isInterruptionRequested()

	def _tag_export(self, path: pathlib.Path, track: dict, cover: bytes | None) -> None:
		track["exported_metadata"] = tag_file(
			path, track, cover if self.embed_art else None,
			advanced_metadata=self.advanced_metadata, offline_metadata=self.offline_metadata,
			ffmpeg_bin=self.ffmpeg_path_override,
			cover_size=_legacy_cover_size(self.legacy_options, embed_art=self.embed_art),
			trim_borders=bool(self.legacy_options.get("enabled")),
		) or {}

	def _with_verification(self, title, operation):
		try:
			return operation()
		except MissingRuntimeError as exc:
			self.runtime_failure = str(exc)
			raise
		except VerificationRequired:
			self.verification_seen = True
		try:
			return self._retry_verified(title, operation)
		except VerificationRequired:
			raise
		except Exception as exc:
			raise VerificationRequired("Could not complete the verification step. Automatic retries stopped.") from exc

	def _retry_verified(self, title, operation):
		with tempfile.TemporaryDirectory(prefix="csvmusic-verify-") as folder:
			request = _VerificationRequest(title, pathlib.Path(folder) / "session.txt")
			if not self._ask_verification(request) or not request.path.is_file():
				raise VerificationRequired("YouTube verification required. No retry was made.")
			original = self.cookies_file
			try:
				self.cookies_file = str(request.path)
				with verified_retry():
					return operation()
			except VerificationRequired as exc:
				raise VerificationRequired("YouTube still requires verification. No more retries.") from exc
			except Exception as exc:
				raise VerificationRequired(f"Single retry failed: {str(exc).replace(str(request.path), '[temporary session]')}") from exc
			finally:
				self.cookies_file = original


class PipelineWorker(_DownloadThread):
	sig_log = Signal(str)                       # log strings
	sig_warning = Signal(str)                   # warning dialog text
	sig_total = Signal(int)                     # total tracks queued
	sig_match_stats = Signal(int, int)          # matched, skipped
	sig_row_status = Signal(int, str)           # row_index, status text
	sig_progress = Signal(int, int)             # processed, total
	sig_done = Signal(str, list, list, list)    # final message, matched, skipped, failed
	sig_track_result = Signal(int, dict)        # per-track summary

	def __init__(self, csv_path: str, out_dir: str, playlist: str | None,
	             fmt: str,
	             write_m3u8: bool, write_m3u_plain: bool,
	             embed_art: bool,
	             yt_dlp_path: str | None,
	             ffmpeg_path_override: str | None,
	             cookies_browser: str | None,
	             cookies_file: str | None,
	             audio_processing: Dict | None = None,
	             mp3_quality: int = 0,
	             legacy_options: Dict | None = None,
	             force_download: bool = True,
	             tracks_override: List[Dict] | None = None,
	             m3u_tracks_override: List[Dict] | None = None,
	             m3u_output_dir: str | None = None,
	             row_indices: List[int] | None = None,
	             parent: QObject | None = None, *, advanced_metadata: bool = False, offline_metadata: bool = False, disable_aac_pns: bool = False, force_lr_stereo: bool = False,
	             playlist_covers: Dict[str, str] | None = None):
		super().__init__(parent)
		self.csv_path = csv_path
		self.out_dir = pathlib.Path(out_dir)
		self.playlist = playlist
		self.fmt = fmt
		self.disable_aac_pns = disable_aac_pns
		self.write_m3u8 = write_m3u8
		self.write_m3u_plain = write_m3u_plain
		self.embed_art = embed_art
		self.advanced_metadata = advanced_metadata
		self.offline_metadata = offline_metadata
		self.yt_dlp_path = yt_dlp_path
		self.ffmpeg_path_override = ffmpeg_path_override
		self.cookies_browser = cookies_browser
		self.cookies_file = cookies_file
		self.audio_processing = audio_processing or {}
		self._active_audio_processing = dict(self.audio_processing)
		self.mp3_quality = max(0, min(10, int(mp3_quality)))
		self.force_lr_stereo = bool(force_lr_stereo)
		self.legacy_options = legacy_options or {}
		self.force_download = bool(force_download)
		self.tracks_override = tracks_override
		self.m3u_tracks_override = m3u_tracks_override
		self.m3u_output_dir = pathlib.Path(m3u_output_dir) if m3u_output_dir else None
		self.row_indices = row_indices or []
		self.playlist_covers = playlist_covers or {}
		self._stop = False
		self._mitigation = YOUTUBE_MITIGATION_NONE

	def stop(self):
		self._stop = True

	def _save_playlist_files(self, tracks: List[Dict]) -> None:
		from csvmusic.core.library import library_track_path
		by_playlist: dict[str, list[dict]] = {}
		for track in tracks:
			name = self.playlist or track.get("playlist") or "Playlist"
			items = by_playlist.setdefault(name, [])
			path = expected_track_path(track, self.out_dir, self.fmt)
			if not path.is_file():
				path = library_track_path(track, self.out_dir, self.fmt)
			if path.is_file():
				items.append(dict(track, playlist_media_path=str(path)))
		for name, items in by_playlist.items():
			for enabled, suffix, encoding in ((self.write_m3u8, ".m3u8", "utf-8"), (self.write_m3u_plain, ".m3u", "utf-8-sig")):
				if enabled:
					path = write_m3u(self.out_dir, name, items, self.fmt, suffix=suffix, encoding=encoding, playlist_output_dir=self.m3u_output_dir)
					self.sig_log.emit(f"[m3u] wrote: {path}")
		from csvmusic.core.playlist_files import save_playlist_cover
		for name, url in self.playlist_covers.items():
			if self._stop:
				break
			try:
				path = save_playlist_cover(self.out_dir, name, url)
			except Exception as exc:
				self.sig_log.emit(f"[warn] Playlist cover for {name}: {exc}")
			else:
				self.sig_log.emit(f"[cover] wrote: {path}")

	def _download_with_profile(self, vid: str, dest_dir: pathlib.Path, base: str, profile: YouTubeMitigationProfile):
		from csvmusic.core.downloader import take_download_notices, download_notice_handler
		take_download_notices()
		try:
			with download_notice_handler(lambda notice: self.sig_log.emit(f"[recovery] {notice}")):
				return self._download_with_profile_impl(vid, dest_dir, base, profile)
		finally:
			take_download_notices()

	def _download_with_profile_impl(self, vid: str, dest_dir: pathlib.Path, base: str, profile: YouTubeMitigationProfile):
		extra_args: list[str] = []
		if self.cookies_file:
			extra_args += ["--cookies", self.cookies_file]
		elif self.cookies_browser:
			extra_args += ["--cookies-from-browser", self.cookies_browser]
		extra_args += build_ytdlp_mitigation_args(profile)
		if self.fmt == "m4a":
			return download_m4a(
				vid, dest_dir, base, yt_dlp_bin=self.yt_dlp_path, ffmpeg_bin=self.ffmpeg_path_override,
				extra_yt_dlp_args=extra_args or None, audio_processing=self._active_audio_processing,
				disable_aac_pns=self.disable_aac_pns,
			)
		if self.fmt == "opus":
			return download_opus(vid, dest_dir, base, yt_dlp_bin=self.yt_dlp_path, ffmpeg_bin=self.ffmpeg_path_override, extra_yt_dlp_args=extra_args or None)
		return download_mp3(vid, dest_dir, base, yt_dlp_bin=self.yt_dlp_path, ffmpeg_bin=self.ffmpeg_path_override, extra_yt_dlp_args=extra_args or None, audio_processing=self._active_audio_processing, mp3_quality=self.mp3_quality, cbr_bitrate_kbps=_legacy_cbr_bitrate(self.legacy_options), force_lr_stereo=self.force_lr_stereo)

	def _set_track_audio_processing(self, track: Dict) -> None:
		processing = dict(self.audio_processing)
		track_gain = max(-12, min(12, int(track.get("audio_volume_gain", 0) or 0)))
		if track_gain:
			processing["enabled"] = True
			processing["volume_gain"] = int(processing.get("volume_gain", 0) or 0) + track_gain
		self._active_audio_processing = processing

	def _apply_mitigation(self, profile: YouTubeMitigationProfile, reason: str | None = None) -> None:
		if profile.label == self._mitigation.label:
			return
		self._mitigation = profile
		if profile.warning:
			msg = profile.warning
			if reason:
				msg = f"{msg}\n\nDetected: {reason}"
			self.sig_log.emit(f"[warn] {msg}")
			self.sig_warning.emit(msg)

	def _track_pause_s(self) -> float:
		if self._mitigation.track_sleep_s <= 0:
			return RATE_LIMIT_S
		jitter = min(1.0, self._mitigation.track_sleep_s * 0.2)
		return max(RATE_LIMIT_S, random.uniform(self._mitigation.track_sleep_s - jitter, self._mitigation.track_sleep_s + jitter))

	def _is_official_candidate(self, cand: Dict) -> bool:
		source = str(cand.get("source") or "").lower()
		author = str(cand.get("author") or "").lower()
		title = str(cand.get("title") or "").lower()
		if source == "music":
			return True
		return any(term in author for term in ("topic", "official", "vevo")) or "official" in title

	def _candidate_relevant_to_track(self, track: Dict, cand: Dict) -> bool:
		track_artist_tokens = _tokens(track.get("artists", ""))
		track_title_tokens = _tokens(track.get("title", ""))
		cand_author_tokens = _tokens(cand.get("author", ""))
		cand_title_tokens = _tokens(cand.get("title", ""))
		artist_ok = bool(track_artist_tokens & (cand_author_tokens | cand_title_tokens))
		title_overlap = len(track_title_tokens & cand_title_tokens)
		return artist_ok and title_overlap >= max(1, min(2, len(track_title_tokens)))

	def _force_download_candidates(self, track: Dict, options: List[Dict]) -> List[Dict]:
		if not options:
			return []
		pool = [opt for opt in options if title_matches(track, opt) and self._candidate_relevant_to_track(track, opt)]
		official = [opt for opt in pool if self._is_official_candidate(opt)]
		standard = [opt for opt in pool if opt not in official]

		sequence: list[Dict] = []

		def _append_group(group: list[Dict]) -> None:
			if not group:
				return
			sequence.append(group[0])
			if len(group) > 1 and float(group[1].get("score", 0.0) or 0.0) >= _FORCE_FALLBACK_MIN_SCORE:
				sequence.append(group[1])

		_append_group(official)
		_append_group(standard)

		seen: set[str] = set()
		unique: list[Dict] = []
		for opt in sequence:
			vid = opt.get("videoId")
			if not vid or vid in seen:
				continue
			seen.add(vid)
			unique.append(opt)
		return unique

	def _ordered_force_candidates(self, track: Dict, match: Dict | None, options: List[Dict]) -> List[Dict]:
		if not self.force_download:
			return [match] if match else []
		ordered = self._force_download_candidates(track, options)
		if match and match.get("videoId"):
			match_vid = match.get("videoId")
			if not ordered:
				return [match]
			if ordered[0].get("videoId") != match_vid:
				ordered = [match] + [opt for opt in ordered if opt.get("videoId") != match_vid]
		return ordered or ([match] if match else [])

	def _attempt_status_text(self, candidate: Dict, attempt_idx: int, total_attempts: int, *, safe_mode: bool = False) -> str:
		source_label = "official result" if self._is_official_candidate(candidate) else "YouTube result"
		if total_attempts <= 1:
			base = f"Trying {source_label} ({self.fmt})…"
		elif attempt_idx == 1:
			base = f"Trying {source_label} 1/{total_attempts} ({self.fmt})…"
		else:
			base = f"Trying fallback {source_label} {attempt_idx}/{total_attempts} ({self.fmt})…"
		if safe_mode:
			return f"Safe mode: {base[0].lower()}{base[1:]}"
		return base

	def run(self):
		try:
			self.sig_log.emit("[csv] loading…")
			if self.tracks_override is not None:
				tracks = list(self.tracks_override)
			else:
				df = load_csv(self.csv_path)
				tracks = tracks_from_csv(df, self.playlist)
			assign_output_names(tracks, self.out_dir, self.fmt)
			if not tracks:
				self._save_playlist_files(self.m3u_tracks_override or [])
				self.sig_done.emit("Playlist files updated. No song downloads needed.", [], [], [])
				return
			total = len(tracks)
			self.sig_total.emit(total)
			self._mitigation = youtube_batch_mitigation(total, using_cookies=bool(self.cookies_file or self.cookies_browser))
			if self._mitigation.warning:
				self.sig_log.emit(f"[warn] {self._mitigation.warning}")
			self.sig_log.emit("[match] searching on YouTube Music…")
			matched = 0
			skipped_count = 0
			self.sig_match_stats.emit(matched, skipped_count)
			yt = None
			playlist_name = self.playlist or (tracks[0]["playlist"] if tracks else "Playlist")
			if not playlist_name:
				playlist_name = "Playlist"
			safe_playlist = sanitize_name(playlist_name) or "Playlist"
			dest_dir = self.out_dir / safe_playlist
			dest_dir.mkdir(parents=True, exist_ok=True)
			done_tracks: List[Dict] = []
			failed_tracks: List[Dict] = []
			skipped_tracks: List[Dict] = []
			consecutive_search_errors = 0
			consecutive_empty_searches = 0
			search_abort_reason: str | None = None
			processed = 0
			for idx, track in enumerate(tracks):
				row_idx = self.row_indices[idx] if idx < len(self.row_indices) else idx
				if self._stop:
					break
				t = track
				track_playlist_name = self.playlist or t.get("playlist") or playlist_name
				dest_dir = self.out_dir / (sanitize_name(track_playlist_name) or "Playlist")
				dest_dir.mkdir(parents=True, exist_ok=True)
				title = t["title"]
				artists = t["artists"]
				self._set_track_audio_processing(t)
				search_error = None
				options: List[Dict] = []
				match = None
				confidence = 0.0
				try:
					preferred_video_id = str(t.get("preferred_video_id") or "").strip()
					if preferred_video_id:
						preferred_title = str(t.get("youtube_video_title") or t.get("preferred_video_label") or "").strip()
						if preferred_title.startswith(("http://", "https://")):
							preferred_title = title
						match = {
							"videoId": preferred_video_id,
							"title": preferred_title or title,
							"author": t.get("youtube_video_author") or artists,
							"score": 1.0,
						}
						options = [match]
						confidence = 1.0
					else:
						if yt is None:
							yt = YTMusic()
						match, confidence, options = find_best(yt, t)
				except Exception as exc:
					from csvmusic.core.network_errors import is_certificate_error, certificate_error_message
					search_error = certificate_error_message() if is_certificate_error(exc) else str(exc)
				if search_error:
					consecutive_search_errors += 1
					consecutive_empty_searches = 0
				elif not options:
					consecutive_empty_searches += 1
					consecutive_search_errors = 0
				else:
					consecutive_search_errors = 0
					consecutive_empty_searches = 0
				payload = {
					"track": t,
					"options": options,
					"match": match,
					"confidence": confidence,
					"skipped": False,
					"error": None,
					"playlist_name": track_playlist_name,
					"file_path": None,
					"downloaded": False,
					"cover_bytes": None,
					"forced_match": False
				}

				if match is None and self.force_download and options:
					forced_candidates = self._force_download_candidates(t, options)
					match = forced_candidates[0] if forced_candidates else None
				if match is not None and payload["match"] is None:
					confidence = float(match.get("score", confidence or 0.0) or 0.0)
					payload["match"] = match
					payload["confidence"] = confidence
					payload["forced_match"] = True

				if match is None:
					if search_error:
						log(f"match skip: query='{t['title']} {t['artists']}' error={search_error}")
						status = f"Search failed: {search_error[:100]}"
					elif not options:
						status = "Skipped (no search results)"
					else:
						log(f"match skip: query='{t['title']} {t['artists']}' no candidate >= threshold (confidence={confidence:.2f})")
						status = "Skipped (low confidence)"
					payload["skipped"] = True
					payload["error"] = search_error
					reason = search_error or ("No search results" if not options else "No confident match")
					skipped_tracks.append({"track": t, "reason": reason, "options": options})
					self.sig_row_status.emit(row_idx, status)
					processed += 1
					self.sig_progress.emit(processed, total)
					self.sig_track_result.emit(row_idx, payload)
					skipped_count += 1
					self.sig_match_stats.emit(matched, skipped_count)
					if search_error and ("TLS certificate verification failed" in search_error or consecutive_search_errors >= 3):
						search_abort_reason = f"YouTube Music search failed repeatedly: {search_error}"
						self.sig_warning.emit(search_abort_reason)
						break
					if consecutive_empty_searches >= 5:
						search_abort_reason = (
							"YouTube Music returned no results for five tracks in a row. "
							"Search may be unavailable, blocked, or unable to find suitable matches; this alone does not prove throttling. "
							"Stop repeated retries and review the log. You can choose a direct YouTube link in Song Settings to bypass search."
						)
						self.sig_warning.emit(search_abort_reason)
						break
					if not self._stop and idx < total - 1:
						time.sleep(self._track_pause_s())
					continue

				payload["match"] = match
				matched += 1
				self.sig_match_stats.emit(matched, skipped_count)
				vid = match["videoId"]
				low_confidence = payload.get("forced_match") or confidence < CONFIDENCE_MIN
				payload["low_confidence"] = bool(low_confidence)
				if low_confidence:
					self.sig_row_status.emit(row_idx, f"Downloading low-confidence match ({self.fmt})…")
				else:
					self.sig_row_status.emit(row_idx, f"Downloading ({self.fmt})…")
				error_msg = None
				candidate_sequence = self._ordered_force_candidates(t, match, options)
				fallback_attempts_enabled = self.force_download and len(candidate_sequence) > 1

				try:
					base = track_filename_base(t)
					last_err = None
					fp = None
					cover = None
					for attempt_idx, candidate in enumerate(candidate_sequence, start=1):
						vid = candidate["videoId"]
						if fallback_attempts_enabled:
							self.sig_row_status.emit(
								row_idx,
								self._attempt_status_text(candidate, attempt_idx, len(candidate_sequence))
							)
						try:
							fp = self._with_verification(f"{artists} — {title}", lambda: self._download_with_profile(vid, dest_dir, base, self._mitigation))
							self.sig_row_status.emit(row_idx, "Tagging…")
							cover = _track_cover_bytes(t, vid)
							self._tag_export(fp, t, cover)
							payload["match"] = candidate
							break
						except (AgeRestrictedError, MissingRuntimeError, VerificationRequired):
							raise
						except Exception as candidate_exc:
							if self.verification_seen:
								raise
							last_err = str(candidate_exc)
					if fp is None:
						raise RuntimeError(last_err or "Download failed.")
					if low_confidence:
						self.sig_row_status.emit(row_idx, f"Low confidence → {fp.name}")
					else:
						self.sig_row_status.emit(row_idx, f"Done → {fp.name}")
					done_tracks.append(t)
				except Exception as e:
					err = str(e)
					risk_reason = None if self.verification_seen or self.runtime_failure else detect_youtube_risk(err)
					retried = False
					if risk_reason and self._mitigation.label != YOUTUBE_MITIGATION_AGGRESSIVE.label:
						self._apply_mitigation(YOUTUBE_MITIGATION_AGGRESSIVE, risk_reason)
						try:
							self.sig_row_status.emit(row_idx, "Retrying with YouTube safe mode…")
							last_retry_err = None
							fp = None
							cover = None
							for attempt_idx, candidate in enumerate(candidate_sequence, start=1):
								vid = candidate["videoId"]
								if fallback_attempts_enabled:
									self.sig_row_status.emit(
										row_idx,
										self._attempt_status_text(candidate, attempt_idx, len(candidate_sequence), safe_mode=True)
									)
								try:
									fp = self._with_verification(f"{artists} — {title}", lambda: self._download_with_profile(vid, dest_dir, base, self._mitigation))
									self.sig_row_status.emit(row_idx, "Tagging…")
									cover = _track_cover_bytes(t, vid)
									self._tag_export(fp, t, cover)
									payload["match"] = candidate
									break
								except (AgeRestrictedError, MissingRuntimeError, VerificationRequired):
									raise
								except Exception as retry_candidate_exc:
									if self.verification_seen:
										raise
									last_retry_err = str(retry_candidate_exc)
							if fp is None:
								raise RuntimeError(last_retry_err or "Download failed.")
							if low_confidence:
								self.sig_row_status.emit(row_idx, f"Low confidence → {fp.name}")
							else:
								self.sig_row_status.emit(row_idx, f"Done → {fp.name}")
							done_tracks.append(t)
							retried = True
						except Exception as retry_exc:
							err = str(retry_exc)
					if not retried:
						log(f"download failure: playlist='{playlist_name}' track='{artists} — {title}' fmt={self.fmt} error={err}")
						self.sig_row_status.emit(row_idx, f"Fail: {err[:120]}")
						failed_tracks.append({"track": t, "error": err})
						error_msg = err
				finally:
					processed += 1
					self.sig_progress.emit(processed, total)

				payload["error"] = error_msg
				if error_msg is None:
					payload["downloaded"] = True
					payload["file_path"] = str(fp)
					payload["cover_bytes"] = cover
					from csvmusic.core.audio_quality import audio_quality
					quality = audio_quality(fp)
					payload["audio_quality"] = quality
					if quality["low"]:
						self.sig_log.emit(f"[warn] Low YouTube source bitrate: {title} — {quality['codec']} ~{quality['kbps']} kbps")
						self.sig_row_status.emit(row_idx, "Downloaded — low quality")
				self.sig_track_result.emit(row_idx, payload)
				if self.verification_seen or self.runtime_failure:
					break
				if not self._stop and idx < total - 1:
					time.sleep(self._track_pause_s())
				time.sleep(0.02)
			self._save_playlist_files(self.m3u_tracks_override if self.m3u_tracks_override is not None else done_tracks)
			msg = "All tasks finished."
			if self._stop:
				msg = "Stopped (partial results saved)."
			elif self.runtime_failure:
				msg = self.runtime_failure
			elif self.verification_seen:
				msg = error_msg or "Verified retry finished. Only the affected song was retried."
			elif search_abort_reason:
				msg = f"Stopped because search is unavailable. {search_abort_reason}"
			self.sig_done.emit(msg, done_tracks, skipped_tracks, failed_tracks)
		except Exception:
			self.sig_done.emit("Fatal error:\n" + traceback.format_exc(), [], [], [])



class SingleDownloadWorker(_DownloadThread):
	sig_status = Signal(int, str)
	sig_finished = Signal(int, dict)

	def __init__(self, row_idx: int, track: Dict, match: Dict, out_dir: str,
	             fmt: str, embed_art: bool,
	             yt_dlp_path: str | None,
	             ffmpeg_path_override: str | None,
	             cookies_browser: str | None,
	             cookies_file: str | None,
	             audio_processing: Dict | None = None,
	             mp3_quality: int = 0,
	             legacy_options: Dict | None = None,
	             force_download: bool = True,
	             parent: QObject | None = None, *, advanced_metadata: bool = False, offline_metadata: bool = False, disable_aac_pns: bool = False, force_lr_stereo: bool = False):
		super().__init__(parent)
		self.row_idx = row_idx
		self.track = track
		self.match = match
		self.out_dir = pathlib.Path(out_dir)
		self.fmt = fmt
		self.disable_aac_pns = disable_aac_pns
		self.embed_art = embed_art
		self.advanced_metadata = advanced_metadata
		self.offline_metadata = offline_metadata
		self.playlist_name = track.get("playlist") or "Playlist"
		self.yt_dlp_path = yt_dlp_path
		self.ffmpeg_path_override = ffmpeg_path_override
		self.cookies_browser = cookies_browser
		self.cookies_file = cookies_file
		self.audio_processing = audio_processing or {}
		self.mp3_quality = max(0, min(10, int(mp3_quality)))
		self.force_lr_stereo = bool(force_lr_stereo)
		self.legacy_options = legacy_options or {}
		self.force_download = bool(force_download)

	def run(self):
		from csvmusic.core.downloader import download_notice_handler, take_download_notices
		take_download_notices()
		try:
			with download_notice_handler(lambda notice: self.sig_status.emit(self.row_idx, notice)):
				self._run_download()
		finally:
			take_download_notices()

	def _fetch_file(self, vid, dest_dir, base):
		if self.cookies_file:
			cookies_args = ["--cookies", self.cookies_file]
		elif self.cookies_browser:
			cookies_args = ["--cookies-from-browser", self.cookies_browser]
		else:
			cookies_args = None
		if self.fmt == "m4a":
			return download_m4a(
				vid, dest_dir, base, yt_dlp_bin=self.yt_dlp_path, ffmpeg_bin=self.ffmpeg_path_override,
				extra_yt_dlp_args=cookies_args, audio_processing=self.audio_processing,
				disable_aac_pns=self.disable_aac_pns,
			)
		elif self.fmt == "opus":
			return download_opus(vid, dest_dir, base, yt_dlp_bin=self.yt_dlp_path, ffmpeg_bin=self.ffmpeg_path_override, extra_yt_dlp_args=cookies_args)
		else:
			return download_mp3(vid, dest_dir, base, yt_dlp_bin=self.yt_dlp_path, ffmpeg_bin=self.ffmpeg_path_override, extra_yt_dlp_args=cookies_args, audio_processing=self.audio_processing, mp3_quality=self.mp3_quality, cbr_bitrate_kbps=_legacy_cbr_bitrate(self.legacy_options), force_lr_stereo=self.force_lr_stereo)

	def _run_download(self):
		try:
			safe_playlist = sanitize_name(self.playlist_name) or "Playlist"
			dest_dir = self.out_dir / safe_playlist
			dest_dir.mkdir(parents=True, exist_ok=True)

			base = track_filename_base(self.track)
			vid = self.match.get("videoId")
			self.sig_status.emit(self.row_idx, f"Downloading ({self.fmt})…")
			fp = self._with_verification(base, lambda: self._fetch_file(vid, dest_dir, base))
			self.sig_status.emit(self.row_idx, "Tagging…")
			cover = _track_cover_bytes(self.track, vid)
			self._tag_export(fp, self.track, cover)
			self.sig_status.emit(self.row_idx, f"Done → {fp.name}")
			from csvmusic.core.audio_quality import audio_quality
			quality = audio_quality(fp)
			if quality["low"]:
				self.sig_status.emit(self.row_idx, f"Downloaded — low quality ({quality['kbps']} kbps)")
			payload = {
				"audio_quality": quality,
				"track": self.track,
				"match": self.match,
				"file_path": str(fp),
				"downloaded": True,
				"error": None,
				"playlist_name": self.playlist_name,
				"cover_bytes": cover
			}
			self.sig_finished.emit(self.row_idx, payload)
		except Exception as e:
			err = str(e)
			log(f"manual download failure: playlist='{self.playlist_name}' track='{self.track.get('artists','')} — {self.track.get('title','')}' fmt={self.fmt} error={err}")
			self.sig_status.emit(self.row_idx, f"Fail: {err[:120]}")
			payload = {
				"track": self.track,
				"match": self.match,
				"file_path": None,
				"downloaded": False,
				"error": err,
				"playlist_name": self.playlist_name
			}
			self.sig_finished.emit(self.row_idx, payload)


class AlternativesFetchWorker(QThread):
	sig_done = Signal(int, list, str)

	def __init__(self, row_idx: int, track: Dict, exclude_ids: set[str] | None = None, parent: QObject | None = None):
		super().__init__(parent)
		self.row_idx = row_idx
		self.track = track
		self.exclude_ids = set(exclude_ids or set())

	def run(self):
		try:
			options = more_candidates(self.track, exclude_ids=self.exclude_ids, source_mode="all")
			self.sig_done.emit(self.row_idx, options, "")
		except Exception as exc:
			log(f"alternatives fetch failure: track='{self.track.get('artists','')} — {self.track.get('title','')}' error={exc}")
			self.sig_done.emit(self.row_idx, [], str(exc))


class YouTubeSessionTestWorker(QThread):
	"""Bounded network check; never returns cookie contents or private account data."""
	sig_done = Signal(bool, str)

	def __init__(self, path: str, parent=None):
		super().__init__(parent)
		self.path = path

	def run(self) -> None:
		from csvmusic.core.youtube_session import validate_cookie_file, verify_youtube_session
		try:
			ok, message = validate_cookie_file(self.path)
			if not ok:
				self.sig_done.emit(False, message)
				return
			if verify_youtube_session(self.path):
				self.sig_done.emit(True, "PASS — YouTube recognizes this signed-in session. Save settings to use it. This checks login only, not age eligibility, download formats, or Premium quality.")
			else:
				self.sig_done.emit(False, "NOT VERIFIED — YouTube did not confirm the login. Reconnect your account; the session may have expired or been revoked.")
		except Exception:
			self.sig_done.emit(False, "CHECK FAILED — Could not verify with YouTube. Check your connection and try again; this does not necessarily mean the cookies are invalid.")


class CookiesCheckWorker(QThread):
	# Emits (ok, message)
	sig_done = Signal(bool, str)

	def __init__(self, cookies_browser: str | None, cookies_file: str | None, yt_dlp_path: str | None, parent: QObject | None = None):
		super().__init__(parent)
		self.cookies_browser = cookies_browser
		self.cookies_file = cookies_file
		self.yt_dlp_path = yt_dlp_path

	def run(self):
		try:
			if self.cookies_file:
				from csvmusic.core.youtube_session import validate_cookie_file
				self.sig_done.emit(*validate_cookie_file(self.cookies_file))
				return
			yt = self.yt_dlp_path or _resolve_ytdlp()
			# Firefox profile pre-check: if a concrete profile path is provided, verify cookies DB exists
			ff_signed_in_hint = None
			if self.cookies_browser:
				parts = str(self.cookies_browser).split(":", 1)
				bid = parts[0].strip().lower()
				prof = parts[1].strip() if len(parts) == 2 else None
				if bid == "firefox" and prof:
					try:
						db = pathlib.Path(prof) / "cookies.sqlite"
						if not db.exists():
							self.sig_done.emit(False, "Firefox cookies DB not found for selected profile.")
							return
						conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
						cur = conn.cursor()
						cur.execute(
							"SELECT name FROM moz_cookies WHERE (host LIKE '%youtube.com' OR host LIKE '%google.com') AND name IN (?,?,?,?,?,?,?) LIMIT 1",
							("__Secure-3PSID","__Secure-1PSID","SAPISID","APISID","SID","SSID","HSID")
						)
						ff_signed_in_hint = cur.fetchone() is not None
						conn.close()
					except Exception:
						# Ignore DB probing errors; continue with yt-dlp probing
						pass
			cmd = [yt]
			if self.cookies_file:
				cmd += ["--cookies", self.cookies_file]
			elif self.cookies_browser:
				cmd += ["--cookies-from-browser", self.cookies_browser]
			# Use YouTube homepage extraction to trigger cookie loading without requiring media formats.
			cmd += ["--skip-download", "--flat-playlist", "--playlist-items", "0", "https://www.youtube.com/"]
			proc = _run_yt_dlp_command(cmd, timeout=12)
			if proc.returncode == 0:
				# Even on success, detect cookie DB issues from logs
				stderr = (proc.stderr or ""); stdout = (proc.stdout or "")
				low_all = (stderr + " \n" + stdout).lower()
				if ("cookie" in low_all) and ("could not" in low_all or "not find" in low_all or "no such file" in low_all):
					self.sig_done.emit(False, "Could not find cookies in database. Check profile selection.")
					return
				# Determine signed-in state
				signed_in = False
				account_hint = None
				# No account name probing; keep it lightweight
				if self.cookies_file:
					try:
						with open(self.cookies_file, "r", encoding="utf-8", errors="ignore") as f:
							for line in f:
								line = line.strip()
								if not line or line.startswith("#"):
									continue
								parts = line.split("\t")
								if len(parts) < 7:
									continue
								domain = parts[0].lower()
								name = parts[5]
								if ("youtube.com" in domain or "google.com" in domain) and name in {"__Secure-3PSID","__Secure-1PSID","SAPISID","APISID","SID","SSID","HSID"}:
									signed_in = True
									break
					except Exception:
						pass

				else:
					# For Firefox, prefer the DB hint result; otherwise do a lightweight probe
					if ff_signed_in_hint is not None:
						signed_in = bool(ff_signed_in_hint)
					else:
						signed_in = "found youtube account cookies" in low_all
				msg = "Signed-in cookies detected" if signed_in else "Guest session (no account cookies)"
				self.sig_done.emit(signed_in, msg)
				return
			stderr = (proc.stderr or "")
			low = stderr.lower()
			if self.cookies_browser and ff_signed_in_hint is True and "signature solving failed" in low:
				self.sig_done.emit(True, "Signed-in cookies detected. YouTube signature warnings may still affect some videos.")
				return
			if ("could not copy" in low and "cookie" in low) or ("locked" in low and "cookie" in low):
				self.sig_done.emit(False, "Cookie DB locked. Close browser and retry.")
				return
			if "dpapi" in low or "cryptprotectdata" in low:
				self.sig_done.emit(False, "DPAPI decryption error. Use same Windows user.")
				return
			self.sig_done.emit(False, stderr.strip()[:160] or "Cookie test failed.")
		except subprocess.TimeoutExpired:
			self.sig_done.emit(False, "Cookie test timeout.")
		except Exception as e:
			self.sig_done.emit(False, str(e)[:160])
