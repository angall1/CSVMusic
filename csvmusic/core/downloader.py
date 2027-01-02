# tabs only
import os, pathlib, subprocess, requests, io, contextlib, json, base64, hashlib
from dataclasses import dataclass, replace
from collections.abc import Callable
from typing import Dict, Optional, List
import re, unicodedata
import threading
import tempfile
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3, APIC
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.flac import Picture
from csvmusic.core.paths import ffmpeg_path, ytdlp_path, INTERNAL_YTDLP
from csvmusic.core.log import log
from csvmusic.core.js_runtime import ytdlp_js_runtime_args
from csvmusic.core.subprocess_env import subprocess_kwargs
from csvmusic.core.source_quality import capture_source, store_source

YTM_URL = "https://music.youtube.com/watch?v={vid}"
YT_URL = "https://www.youtube.com/watch?v={vid}"
YOUTUBE_CLIENTS: list[str | None] = ["web_embedded", None, "ios", "tv", "android_vr"]
MP3_SOURCE_FORMAT = "bestaudio/best"
_download_notices = threading.local()


def take_download_notices() -> list[str]:
	"""Return and clear notices from downloads on this worker thread."""
	items = getattr(_download_notices, "items", [])
	_download_notices.items = []
	return items


def _download_notice(message: str) -> None:
	log(message)
	_download_notices.items = getattr(_download_notices, "items", []) + [message]
	callback = getattr(_download_notices, "callback", None)
	if callback is not None:
		callback(message)


@contextlib.contextmanager
def download_notice_handler(callback: Callable[[str], None]):
	"""Deliver recovery notices immediately without sharing state across workers."""
	previous = getattr(_download_notices, "callback", None)
	_download_notices.callback = callback
	try:
		yield
	finally:
		_download_notices.callback = previous


_YOUTUBE_RISK_PATTERNS: tuple[tuple[str, str], ...] = (
	("http error 429", "YouTube returned HTTP 429"),
	("too many requests", "YouTube is rate limiting requests"),
	("this content isn't available, try again later", "YouTube temporarily blocked the session"),
)
_YOUTUBE_LARGE_BATCH_THRESHOLD = 250
_YOUTUBE_EXTREME_BATCH_THRESHOLD = 500

class DownloadError(Exception): pass


class MissingRuntimeError(DownloadError):
	"""Changing tracks or formats cannot repair a missing dependency."""


class VerificationRequired(DownloadError):
	"""Stop all automated attempts until the user verifies with YouTube."""


def is_verification_required(message: str) -> bool:
	text = " ".join(message.lower().replace("’", "'").split())
	return any(marker in text for marker in (
		"confirm you're not a bot", "confirm you are not a bot",
		"verify you're not a bot", "verify you are not a bot", "youtube asked for bot verification",
	))


@contextlib.contextmanager
def verified_retry():
	"""Limit a user-approved retry to one request without public fallbacks."""
	previous = getattr(_download_notices, "single_attempt", False)
	_download_notices.single_attempt = True
	try:
		yield
	finally:
		_download_notices.single_attempt = previous


class AgeRestrictedError(DownloadError):
	"""The selected video needs an eligible authenticated YouTube session."""


def is_age_restriction_error(message: str) -> bool:
	text = message.lower()
	return any(marker in text for marker in (
		"sign in to confirm your age", "this video may be inappropriate for some users",
		"age-restricted", "age restricted", "age_restricted", "confirm your age",
	))


def age_restriction_message(*, using_cookies: bool) -> str:
	if using_cookies:
		return (
			"Age-restricted video. Cookies were used, but YouTube still rejected this result. "
			"Open Settings > YouTube Account, reconnect or refresh your cookies, and test the connection. "
			"Check that this account can play the video on YouTube, then retry or choose another result."
		)
	return (
		"Age-restricted video. Enable cookies in Settings > YouTube Account. "
		"Sign in, enable 'Use this YouTube session for downloads', press Save, then retry. "
		"Cookies can allow access when your account is eligible to watch the video on YouTube."
	)


@dataclass(frozen=True)
class YouTubeMitigationProfile:
	label: str
	track_sleep_s: float = 0.0
	request_sleep_s: float = 0.0
	sleep_interval_s: float = 0.0
	max_sleep_interval_s: float = 0.0
	limit_rate: str | None = None
	warning: str | None = None
	reason: str | None = None

	@property
	def active(self) -> bool:
		return any((
			self.track_sleep_s > 0,
			self.request_sleep_s > 0,
			self.sleep_interval_s > 0,
			self.max_sleep_interval_s > 0,
			bool(self.limit_rate),
		))


YOUTUBE_MITIGATION_NONE = YouTubeMitigationProfile(label="normal")
YOUTUBE_MITIGATION_LARGE_BATCH = YouTubeMitigationProfile(
	label="large-batch",
	track_sleep_s=5.0,
	request_sleep_s=0.75,
	sleep_interval_s=5.0,
	max_sleep_interval_s=10.0,
	limit_rate="1.5M",
	warning="Large YouTube batch detected. Downloads will be paced with randomized waits to reduce rate-limit risk.",
	reason="large playlist size",
)
YOUTUBE_MITIGATION_AGGRESSIVE = YouTubeMitigationProfile(
	label="aggressive",
	track_sleep_s=6.0,
	request_sleep_s=1.25,
	sleep_interval_s=8.0,
	max_sleep_interval_s=15.0,
	limit_rate="900K",
	warning="YouTube reported a request limit. Applying slower download pacing automatically; waiting before retrying may still be necessary.",
	reason="YouTube rate-limit response",
)

_TARGET_LOUDNESS_I = -16.0
_TARGET_TRUE_PEAK_DB = -2.5
_MAX_SAFE_NAME_LENGTH = 140

def _run(cmd: list[str]) -> int:
	proc = _run_capture(cmd)
	if proc.returncode != 0:
		err = (proc.stderr or "").strip()
		out = (proc.stdout or "").strip()
		log(f"yt-dlp command failed rc={proc.returncode} cmd={' '.join(cmd)} stderr={err[:500]} stdout={out[:200]}")
	return proc.returncode

def _run_capture(cmd: list[str]) -> subprocess.CompletedProcess[str]:
	return subprocess.run(
		cmd,
		stdout=subprocess.PIPE,
		stderr=subprocess.PIPE,
		text=True,
		encoding="utf-8",
		errors="replace",
		**subprocess_kwargs()
	)

def _run_ytdlp_module(args: list[str]) -> tuple[int, str, str]:
	stdout_buf = io.StringIO()
	stderr_buf = io.StringIO()
	try:
		from yt_dlp import main as yt_dlp_main
	except Exception as exc:
		return 1, "", f"failed to import yt_dlp module: {exc}"
	with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
		try:
			rc = yt_dlp_main(args)
		except SystemExit as exc:
			code = exc.code
			if isinstance(code, int):
				rc = code
			elif code is None:
				rc = 0
			else:
				rc = 1
		except Exception as exc:
			return 1, stdout_buf.getvalue(), f"{stderr_buf.getvalue()}\n{exc}".strip()
	return int(rc or 0), stdout_buf.getvalue(), stderr_buf.getvalue()

def _summarize_tool_output(stderr: str, stdout: str, *, using_cookies: bool = False) -> str:
	def _clean_lines(text: str) -> list[str]:
		lines: list[str] = []
		for raw in text.splitlines():
			line = raw.strip()
			if not line:
				continue
			if line.startswith("[download]") or line.startswith("\r[download]"):
				continue
			lines.append(line)
		return lines
	lines = _clean_lines(stderr) + _clean_lines(stdout)
	if not lines:
		return "no diagnostic output"
	full_text = " | ".join(lines)
	lower_full = full_text.lower()
	from csvmusic.core.network_errors import is_certificate_error, certificate_error_message
	if is_certificate_error(full_text):
		return certificate_error_message()
	if is_age_restriction_error(full_text):
		return age_restriction_message(using_cookies=using_cookies)
	if "http error 429" in lower_full or "too many requests" in lower_full:
		return "YouTube rate limit (HTTP 429 / too many requests). Stop repeated retries and wait before trying again."
	if is_verification_required(lower_full):
		return "YouTube asked for bot verification. Automatic retries stopped."
	if "no supported javascript runtime could be found" in lower_full:
		return "YouTube could not start a supported JavaScript runtime. Update or reinstall the complete CSVMusic package with bundled Deno 2.3+, or install Node 22+. Restart CSVMusic after repair. The cookie test only checks sign-in."
	if any(marker in lower_full for marker in ("signature solving failed", "n challenge solving failed", "nsig extraction failed", "addon disposecallback", "addondisposecallback")):
		return "YouTube player challenge failed. Update CSVMusic/yt-dlp and its yt-dlp-ejs dependency, and check the JavaScript runtime. This can hide audio formats; changing MP3 quality will not fix it."
	if "requested format is not available" in lower_full:
		return "Requested audio format is not available for this result."
	if "private video" in lower_full or "members-only" in lower_full or "members only" in lower_full:
		return "Account access required. Check that your signed-in YouTube account can play this private or members-only video, or choose another result."
	if "login required" in lower_full or "login_required" in lower_full:
		return "YouTube sign-in required. Reconnect in Settings > YouTube Account and test the session."
	if "http error 403" in lower_full:
		return (
			"YouTube denied the media request (HTTP 403). This does not establish a rate limit. "
			+ ("Reconnect in Settings > YouTube Account, or try another result. " if using_cookies else "Update yt-dlp or try another result. ")
		)
	error_lines = [line for line in lines if line.lower().startswith("error:") or " error:" in line.lower()]
	warning_lines = [line for line in lines if line.lower().startswith("warning:") or " warning:" in line.lower()]
	interesting = (error_lines[-2:] or warning_lines[-2:] or lines[-3:])
	msg = " | ".join(interesting)
	msg = re.sub(r"\s+", " ", msg).strip()
	return msg[:280]


def youtube_batch_mitigation(track_count: int, *, using_cookies: bool) -> YouTubeMitigationProfile:
	if track_count >= _YOUTUBE_EXTREME_BATCH_THRESHOLD:
		return replace(YOUTUBE_MITIGATION_AGGRESSIVE, warning="Very large YouTube batch. Extra pacing enabled as a precaution; no rate limit has been detected.", reason="large playlist size")
	if track_count >= _YOUTUBE_LARGE_BATCH_THRESHOLD:
		return YOUTUBE_MITIGATION_LARGE_BATCH
	return YOUTUBE_MITIGATION_NONE


def youtube_risk_acknowledgement(profile: YouTubeMitigationProfile) -> str | None:
	"""Build the shared user acknowledgement shown by every download interface."""
	if not profile.warning:
		return None
	message = profile.warning
	if profile.reason:
		message += f"\n\nReason: {profile.reason.capitalize()}."
	message += (
		"\n\nDownloading this batch requires repeated YouTube API, search, and media requests. "
		"YouTube may rate-limit the connection, require bot verification, temporarily block requests, "
		"or restrict the account/IP being used. CSVMusic cannot guarantee that throttling will prevent a block."
		"\n\nAutomatic randomized delays and reduced request/download rates will be enabled. "
		"Large playlists can take a long time and should not be restarted repeatedly."
		"\n\nDo you understand these risks and want to continue?"
	)
	return message


def detect_youtube_risk(detail: str) -> str | None:
	text = (detail or "").lower()
	for pattern, reason in _YOUTUBE_RISK_PATTERNS:
		if pattern in text:
			return reason
	return None


def build_ytdlp_mitigation_args(profile: YouTubeMitigationProfile | None) -> list[str]:
	if not profile or not profile.active:
		return []
	args: list[str] = []
	if profile.request_sleep_s > 0:
		args += ["--sleep-requests", f"{profile.request_sleep_s:g}"]
	if profile.sleep_interval_s > 0:
		args += ["--sleep-interval", f"{profile.sleep_interval_s:g}"]
	if profile.max_sleep_interval_s > 0:
		args += ["--max-sleep-interval", f"{profile.max_sleep_interval_s:g}"]
	if profile.limit_rate:
		args += ["--limit-rate", profile.limit_rate]
	return args

def _strip_cookie_args(cmd: list[str]) -> list[str]:
	new: list[str] = []
	skip_next = False
	for i, tok in enumerate(cmd):
		if skip_next:
			skip_next = False
			continue
		if tok == "--cookies":
			skip_next = True
			continue
		if tok.startswith("--cookies="):
			continue
		if tok == "--cookies-from-browser":
			skip_next = True
			continue
		if tok.startswith("--cookies-from-browser="):
			continue
		new.append(tok)
	return new

def _should_retry_without_cookies(stderr: str, stdout: str) -> bool:
	text = f"{stderr or ''}\n{stdout or ''}".lower()
	if (
		"sign in to confirm" in text
		or "login required" in text
		or "login_required" in text
		or "precondition check failed" in text
	):
		return False
	return any(phrase in text for phrase in (
		"requested format is not available",
		"only images are available for download",
		"signature solving failed",
		"n challenge solving failed",
		"nsig extraction failed",
		"unable to extract initial player response",
		"unable to download api page",
		"video unavailable",
		"this content isn't available",
		"this video is unavailable",
	))

def _cmd_uses_cookies(cmd: list[str]) -> bool:
	return any(
		tok in ("--cookies", "--cookies-from-browser")
		or tok.startswith("--cookies=")
		or tok.startswith("--cookies-from-browser=")
		for tok in cmd
	)

def _run_ytdlp(cmd: list[str]) -> int:
	return _run_ytdlp_detail(cmd)[0]


def _run_ytdlp_detail(cmd: list[str]) -> tuple[int, str]:
	capture_source("")
	cmd = cmd[:1] + ["--no-simulate", "--print", "after_move:%(.{id,format_id,acodec,vcodec,abr,tbr})j"] + cmd[1:]
	# Retry a cookie-related media denial or unavailable format once publicly.
	if cmd and cmd[0] == INTERNAL_YTDLP:
		rc, stdout, stderr = _run_ytdlp_module(cmd[1:])
	else:
		proc = _run_capture(cmd)
		rc, stdout, stderr = proc.returncode, proc.stdout or "", proc.stderr or ""
	if rc == 0:
		capture_source(stdout)
		return 0, ""
	raw_error = f"{stderr}\n{stdout}".lower()
	if is_verification_required(raw_error):
		raise VerificationRequired("YouTube asked for bot verification. Automatic retries stopped.")
	if "no supported javascript runtime could be found" in raw_error and not is_age_restriction_error(raw_error):
		raise MissingRuntimeError(_summarize_tool_output(stderr, stdout, using_cookies=_cmd_uses_cookies(cmd)))
	if getattr(_download_notices, "single_attempt", False):
		raise DownloadError(_summarize_tool_output(stderr, stdout, using_cookies=_cmd_uses_cookies(cmd)))
	if (
		_cmd_uses_cookies(cmd)
		and ("unable to download video data: http error 403" in raw_error or "requested format is not available" in raw_error)
		and not is_age_restriction_error(raw_error)
		and not any(marker in raw_error for marker in (
			"sign in", "login required", "login_required", "private video",
			"members-only", "members only", "http error 429", "too many requests", "precondition check failed",
		))
	):
		reason = "requested format is unavailable" if "requested format is not available" in raw_error else "media request returned HTTP 403"
		_download_notice(f"Signed-in YouTube {reason}. Retrying this video once without cookies; saved account settings are unchanged.")
		public_cmd = _strip_cookie_args(cmd) + ["--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--no-continue"]
		if public_cmd[0] == INTERNAL_YTDLP:
			public_rc, public_out, public_err = _run_ytdlp_module(public_cmd[1:])
		else:
			public_proc = _run_capture(public_cmd)
			public_rc, public_out, public_err = public_proc.returncode, public_proc.stdout or "", public_proc.stderr or ""
		if public_rc == 0:
			capture_source(public_out)
			_download_notice("Download recovered without cookies. Account-only/Premium formats may be unavailable for this download.")
			return 0, ""
		_download_notice("The public retry also failed; the saved YouTube session remains enabled.")
		if is_verification_required(public_err + public_out):
			raise VerificationRequired("YouTube asked for bot verification. Automatic retries stopped.")
		if is_age_restriction_error(public_err + public_out):
			raise AgeRestrictedError(age_restriction_message(using_cookies=True))
		public_detail = _summarize_tool_output(public_err, public_out, using_cookies=False)
		if "no supported javascript runtime could be found" in (public_err + public_out).lower():
			raise MissingRuntimeError(public_detail)
		detail = f"Signed-in {reason}; automatic retry without cookies also failed. " + public_detail
		log(f"yt-dlp recovery failed: {detail}")
		return public_rc, detail
	detail = _summarize_tool_output(stderr, stdout, using_cookies=_cmd_uses_cookies(cmd))
	log(f"yt-dlp failed rc={rc}: {detail}")
	if is_age_restriction_error(detail):
		# Preserve the actionable error instead of masking it with later client,
		# format, or search failures (or downloading a different video).
		raise AgeRestrictedError(detail)
	return rc, detail


def _youtube_clients(cookie_args: list[str]) -> list[str | None]:
	# Let yt-dlp choose cookie-compatible clients and Premium formats.
	return [None] if _cmd_uses_cookies(cookie_args) else YOUTUBE_CLIENTS

_FILENAME_CHAR_MAP = str.maketrans({
	"\\": "＼",
	"/": "／",
	":": "：",
	"*": "＊",
	"?": "？",
	'"': "＂",
	"<": "＜",
	">": "＞",
	"|": "｜",
})

def sanitize_name(name: str) -> str:
	text = unicodedata.normalize("NFC", name or "").translate(_FILENAME_CHAR_MAP)
	text = re.sub(r"[\x00-\x1f]+", "", text)
	text = re.sub(r"\s+", " ", text).strip()
	text = text.rstrip(". ")
	text = text or "_"
	if len(text) <= _MAX_SAFE_NAME_LENGTH:
		return text
	digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]
	prefix_length = _MAX_SAFE_NAME_LENGTH - len(digest) - 1
	return f"{text[:prefix_length].rstrip()}-{digest}"

def _safe(name: str) -> str:
	# Backward-compatible helper kept for internal use
	return sanitize_name(name)

def _filename_starts_with_base(filename: str, base: str) -> bool:
	for form in ("NFC", "NFD", "NFKC", "NFKD"):
		name_norm = unicodedata.normalize(form, filename)
		base_norm = unicodedata.normalize(form, base)
		if name_norm.startswith(base_norm + "."):
			return True
	return False

def _list_downloads(dir: pathlib.Path, base: str) -> list[pathlib.Path]:
	# Find files that start with our sanitized base, allowing Unicode normalization differences.
	return sorted(
		[p for p in dir.iterdir() if p.is_file() and _filename_starts_with_base(p.name, base)],
		key=lambda x: x.stat().st_mtime, reverse=True
	)

def _cleanup_outputs(dir: pathlib.Path, base: str) -> None:
	for p in _list_downloads(dir, base):
		try:
			p.unlink()
		except Exception:
			pass




def _audio_processing_enabled(audio_processing: Dict | None) -> bool:
	if not audio_processing:
		return False
	return (
		bool(audio_processing.get("normalize"))
		or int(audio_processing.get("bass_gain", 0) or 0) != 0
		or int(audio_processing.get("treble_gain", 0) or 0) != 0
		or int(audio_processing.get("volume_gain", 0) or 0) != 0
	)


def _tone_filter_chain(audio_processing: Dict | None) -> list[str]:
	filters: list[str] = []
	bass_gain = int(audio_processing.get("bass_gain", 0) or 0) if audio_processing else 0
	treble_gain = int(audio_processing.get("treble_gain", 0) or 0) if audio_processing else 0
	if bass_gain:
		filters.append(f"bass=g={bass_gain}:f=110:w=0.6")
	if treble_gain:
		filters.append(f"treble=g={treble_gain}:f=6000:w=0.6")
	return filters


def _extract_loudnorm_json(stderr: str) -> Dict | None:
	matches = re.findall(r"\{\s*\"input_i\".*?\}", stderr or "", flags=re.S)
	if not matches:
		return None
	try:
		return json.loads(matches[-1])
	except Exception:
		return None


def _measure_static_normalize_gain(src: pathlib.Path, ffmpeg_bin: str, audio_processing: Dict | None) -> float:
	pre_filters = _tone_filter_chain(audio_processing)
	filter_parts = list(pre_filters)
	filter_parts.append(f"loudnorm=I={_TARGET_LOUDNESS_I}:TP={_TARGET_TRUE_PEAK_DB}:LRA=11:print_format=json")
	proc = _run_capture([
		ffmpeg_bin, "-hide_banner", "-i", str(src), "-vn", "-sn",
		"-af", ",".join(filter_parts),
		"-f", "null", "-"
	])
	stats = _extract_loudnorm_json((proc.stderr or "") + "\n" + (proc.stdout or ""))
	if not stats:
		return 0.0
	try:
		input_i = float(stats.get("input_i"))
		input_tp = float(stats.get("input_tp"))
	except Exception:
		return 0.0
	target_i = _TARGET_LOUDNESS_I
	target_tp = _TARGET_TRUE_PEAK_DB
	gain = target_i - input_i
	peak_limited_gain = target_tp - input_tp
	return min(gain, peak_limited_gain)


def _audio_filter_chain(audio_processing: Dict | None, src: pathlib.Path | None = None, ffmpeg_bin: str | None = None) -> str | None:
	if not _audio_processing_enabled(audio_processing):
		return None
	filters = _tone_filter_chain(audio_processing)
	total_gain = float(int(audio_processing.get("volume_gain", 0) or 0)) if audio_processing else 0.0
	if audio_processing and audio_processing.get("normalize") and src and ffmpeg_bin:
		total_gain += _measure_static_normalize_gain(src, ffmpeg_bin, audio_processing)
	if abs(total_gain) > 0.01:
		filters.append(f"volume={total_gain:.2f}dB")
	limit_linear = 10 ** (_TARGET_TRUE_PEAK_DB / 20.0)
	filters.append(f"alimiter=limit={limit_linear:.3f}:attack=5:release=50:level=disabled:latency=1")
	return ",".join(filters) if filters else None


def _append_audio_filter(args: list[str], audio_processing: Dict | None, src: pathlib.Path | None = None, ffmpeg_bin: str | None = None) -> None:
	filter_chain = _audio_filter_chain(audio_processing, src=src, ffmpeg_bin=ffmpeg_bin)
	if filter_chain:
		args += ["-af", filter_chain]


def _normalize_to_m4a(src: pathlib.Path, dst: pathlib.Path, ffmpeg_bin: str, video_id: str, audio_processing: Dict | None = None, *, disable_aac_pns: bool = False) -> pathlib.Path:
	"""Write a new M4A in the track's staging directory."""
	args = [ffmpeg_bin, "-y", "-i", str(src), "-vn", "-sn"]
	if not disable_aac_pns and not _audio_processing_enabled(audio_processing):
		proc = _run_capture(args + ["-c:a", "copy", str(dst)])
		if proc.returncode == 0 and dst.is_file():
			return dst

	_append_audio_filter(args, audio_processing, src=src, ffmpeg_bin=ffmpeg_bin)
	args += ["-c:a", "aac"]
	if disable_aac_pns:
		args += ["-b:a", "256k", "-ar", "44100", "-aac_pns", "0"]
	else:
		args += ["-b:a", "192k"]
	proc = _run_capture(args + [str(dst)])
	if proc.returncode == 0 and dst.is_file():
		return dst

	detail = _summarize_tool_output(proc.stderr or "", proc.stdout or "")
	log(f"download_m4a: ffmpeg normalization failed video_id={video_id} src='{src.name}' dst='{dst.name}' rc={proc.returncode}")
	raise DownloadError(f"failed to produce .m4a: {detail}")

def yt_thumbnail_bytes(video_id: str) -> Optional[bytes]:
	# Best-effort cover from YouTube thumbnails
	for quality in ("maxresdefault","sddefault","hqdefault","mqdefault","default"):
		url = f"https://i.ytimg.com/vi/{video_id}/{quality}.jpg"
		try:
			r = requests.get(url, timeout=12)
			if r.status_code == 200 and r.content and len(r.content) > 1024:
				return _square_cover_art_bytes(r.content) or r.content
		except Exception:
			pass
	return None

def cover_art_url_bytes(url: str | None) -> Optional[bytes]:
	"""Fetch and normalize trusted HTTP(S) artwork, with a conservative size cap."""
	if not url or not str(url).lower().startswith(("https://", "http://")):
		return None
	from csvmusic.core.artwork import artwork_download_urls
	for candidate in artwork_download_urls(str(url)):
		cover = _fetch_cover_art_url_bytes(candidate)
		if cover:
			return cover
	return None


def track_cover_bytes(track: Dict, video_id: str) -> Optional[bytes]:
	"""Prefer the track's source artwork (CSV "Cover URL"), falling back to the YouTube thumbnail."""
	from csvmusic.core.public_artwork import public_artwork_bytes
	from csvmusic.core.artwork import artwork_download_urls
	url = track.get("cover_url")
	if url:
		try:
			candidates = artwork_download_urls(str(url))
		except ValueError:
			candidates = []
		for candidate in candidates:
			cover = public_artwork_bytes(candidate)
			if cover:
				return _square_cover_art_bytes(cover) or cover
	return yt_thumbnail_bytes(video_id)


def _fetch_cover_art_url_bytes(url: str) -> Optional[bytes]:
	try:
		r = requests.get(str(url), timeout=12, stream=True)
		if r.status_code != 200 or not str(r.headers.get("content-type") or "").lower().startswith("image/"):
			return None
		content = r.raw.read(10 * 1024 * 1024 + 1)
		if not content or len(content) > 10 * 1024 * 1024:
			return None
		return _square_cover_art_bytes(content) or content
	except Exception:
		return None

def _trim_ipod_borders(image):
	"""Remove paired black or white bars before the final square crop."""
	from PySide6.QtCore import Qt
	probe = image.scaled(128, 128, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

	def edge_width(vertical, reverse, white):
		for offset in range(32):
			i = 127 - offset if reverse else offset
			for j in range(4, 124, 3):
				color = probe.pixelColor(i, j) if vertical else probe.pixelColor(j, i)
				rgb = color.getRgb()[:3]
				if (min(rgb) < 245 if white else max(rgb) > 10):
					return offset
		return 0

	def margin(vertical, length):
		for white in (False, True):
			a = edge_width(vertical, False, white)
			b = edge_width(vertical, True, white)
			if min(a, b) >= 2 and abs(a - b) <= 1:
				return round(length * (max(a, b) + 1) / 128)
		return 0

	x = margin(True, image.width())
	y = margin(False, image.height())
	if x or y:
		return image.copy(x, y, image.width() - 2*x, image.height() - 2*y)
	return image


def _square_cover_art_bytes(cover_bytes: bytes, *, size: int = 600, trim_borders: bool = False) -> Optional[bytes]:
	"""
	Normalize embedded artwork to a square JPEG without stretching.
	Some older players assume cover art is square and distort non-square images.
	The image is center-cropped instead of padded so players do not show borders.
	"""
	if not cover_bytes:
		return None
	try:
		from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
		from PySide6.QtGui import QImage
		src = QImage()
		if src.loadFromData(cover_bytes):
			cropped = src.convertToFormat(QImage.Format_RGB32)
			if trim_borders:
				cropped = _trim_ipod_borders(cropped)
			cropped = cropped.scaled(
				size,
				size,
				Qt.KeepAspectRatioByExpanding,
				Qt.SmoothTransformation
			)
			x = max(0, (cropped.width() - size) // 2)
			y = max(0, (cropped.height() - size) // 2)
			cropped = cropped.copy(x, y, size, size)
			out = QByteArray()
			buf = QBuffer(out)
			buf.open(QIODevice.WriteOnly)
			if cropped.save(buf, "JPEG"):
				data = bytes(out)
				if data:
					return data
	except Exception as exc:
		log(f"cover art Qt square normalization skipped: {exc}")
	try:
		ffmpeg_bin = ffmpeg_path()
		proc = subprocess.run(
			[
				ffmpeg_bin,
				"-hide_banner",
				"-loglevel", "error",
				"-f", "image2pipe",
				"-i", "pipe:0",
				"-vf", f"scale={size}:{size}:force_original_aspect_ratio=increase,crop={size}:{size}",
				"-frames:v", "1",
				"-f", "image2pipe",
				"-vcodec", "mjpeg",
				"pipe:1",
			],
			input=cover_bytes,
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			**subprocess_kwargs()
		)
		if proc.returncode == 0 and proc.stdout and len(proc.stdout) > 1024:
			return proc.stdout
	except Exception as exc:
		log(f"cover art square normalization skipped: {exc}")
	return None

def tag_file(path: pathlib.Path, meta: Dict, cover_bytes: Optional[bytes], *, cover_size: int = 600, trim_borders: bool = False, advanced_metadata: bool = False, offline_metadata: bool = False, ffmpeg_bin: str | None = None) -> dict:
	from csvmusic.core.advanced_metadata import collect, write_tags
	extra = {}
	if advanced_metadata:
		try:
			extra = collect(meta, online=not offline_metadata)
		except Exception:
			log("Advanced metadata unavailable. Keeping standard tags.")
		try:
			from csvmusic.core.audio_analysis import analyze, camelot
			measured = analyze(path, ffmpeg_bin)
			if "bpm" in extra:
				measured.pop("tempo", None)
				measured.pop("bpm", None)
			if "initial_key" in extra or "key" in extra:
				for field in ("key", "mode", "initial_key"):
					measured.pop(field, None)
			extra.update(measured)
			wheel = camelot(extra.get("initial_key", ""))
			if wheel:
				extra["camelot"] = wheel
		except Exception:
			log("Local audio analysis unavailable. Keeping imported tags.")
	if cover_bytes and cover_size > 0:
		cover_bytes = _square_cover_art_bytes(cover_bytes, size=cover_size, trim_borders=trim_borders) or cover_bytes
	elif cover_size <= 0:
		cover_bytes = None
	if path.suffix.lower() == ".mp3":
		# ID3 (MP3)
		try:
			_ = EasyID3(path)
		except Exception:
			EasyID3.register_text_key("date", "TDRC")
			audio = EasyID3(); audio.save(path)
		audio = EasyID3(path)
		audio["title"] = meta.get("title","")
		audio["artist"] = meta.get("artists","")
		audio["album"] = meta.get("album","")
		if meta.get("year"): audio["date"] = str(meta["year"])
		if meta.get("track_no"): audio["tracknumber"] = str(meta["track_no"])
		if meta.get("disc_no"): audio["discnumber"] = str(meta["disc_no"])
		audio.save()
		id3 = ID3(path)
		if extra:
			write_tags(id3, "mp3", extra)
		if cover_bytes:
			id3.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover_bytes))
		if cover_bytes or extra:
			id3.save(v2_version=3)
	elif path.suffix.lower() in (".opus", ".ogg"):
		opus = OggOpus(path)
		opus["title"] = [meta.get("title", "")]
		opus["artist"] = [meta.get("artists", "")]
		opus["album"] = [meta.get("album", "")]
		if meta.get("year"): opus["date"] = [str(meta["year"])]
		if meta.get("track_no"): opus["tracknumber"] = [str(meta["track_no"])]
		if meta.get("disc_no"): opus["discnumber"] = [str(meta["disc_no"])]
		if cover_bytes:
			picture = Picture()
			picture.type = 3
			picture.mime = "image/jpeg"
			picture.desc = "Cover"
			picture.data = cover_bytes
			opus["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
		if extra:
			write_tags(opus, "opus", extra)
		opus.save()
	else:
		# MP4/M4A
		mp4 = MP4(path)
		mp4["\xa9nam"] = meta.get("title","")
		mp4["\xa9ART"] = [meta.get("artists","")]
		mp4["\xa9alb"] = [meta.get("album","")]
		if meta.get("year"): mp4["\xa9day"] = [str(meta["year"])]
		if meta.get("track_no"): mp4["trkn"] = [(int(meta["track_no"]), 0)]
		if meta.get("disc_no"): mp4["disk"] = [(int(meta["disc_no"]), 0)]
		if cover_bytes:
			mp4["covr"] = [MP4Cover(cover_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
		if extra:
			write_tags(mp4, "m4a", extra)
		mp4.save()
	return extra


def _extractor_args(client: str | None) -> list[str]:
	if client is None:
		return []
	return ["--extractor-args", f"youtube:player_client={client}"]


def download_m4a(video_id: str, dst_dir: pathlib.Path, base_name: str, *, yt_dlp_bin: str | None = None, ffmpeg_bin: str | None = None, extra_yt_dlp_args: List[str] | None = None, audio_processing: Dict | None = None, disable_aac_pns: bool = False) -> pathlib.Path:
	"""Download M4A, optionally forcing a new AAC encode with PNS disabled."""
	dst_dir.mkdir(parents=True, exist_ok=True)
	dst = dst_dir / (_safe(base_name) + ".m4a")
	with tempfile.TemporaryDirectory(dir=dst_dir, prefix=".csvmusic-") as staging:
		work = pathlib.Path(staging)
		src = _download_m4a_source(video_id, base_name, work, yt_dlp_bin or ytdlp_path(), list(extra_yt_dlp_args or []))
		encoded = _normalize_to_m4a(src, work / "output.m4a", ffmpeg_bin or ffmpeg_path(), video_id, audio_processing, disable_aac_pns=disable_aac_pns)
		store_source(encoded)
		encoded.replace(dst)
	return dst

def _download_m4a_source(video_id: str, base_name: str, work: pathlib.Path, yt_bin: str, cookies_args: list[str]) -> pathlib.Path:
	out_tpl = str(work / "source.%(ext)s")
	js_runtime_args = ytdlp_js_runtime_args(yt_bin)
	primary_base = [
		yt_bin,
		"-f", "ba[ext=m4a]/bestaudio[ext=m4a]/bestaudio",
		"--no-playlist",
		"--force-overwrites",
		"--retries", "5",
		"--fragment-retries", "5",
		"--socket-timeout", "30",
	]
	fallback_base = [
		yt_bin,
		"-f", "bestaudio",
		"--no-continue",
		"--no-playlist",
		"--force-overwrites",
		"--retries", "5",
		"--fragment-retries", "5",
		"--socket-timeout", "30",
	]
	success = False
	last_detail = "no yt-dlp attempts recorded"
	for base_url in (YTM_URL.format(vid=video_id), YT_URL.format(vid=video_id)):
		for client in _youtube_clients(cookies_args):
			extractor_args = _extractor_args(client)
			cmd_primary = primary_base + extractor_args + js_runtime_args + cookies_args + ["-o", out_tpl, base_url]
			rc, detail = _run_ytdlp_detail(cmd_primary)
			if rc == 0:
				success = True
				log(f"download_m4a: primary succeeded video_id={video_id} client={client} url={base_url}")
				break
			last_detail = detail
			log(f"download_m4a: primary failed video_id={video_id} client={client} url={base_url}")
			cmd_fallback = fallback_base + extractor_args + js_runtime_args + cookies_args + ["-o", out_tpl, base_url]
			rc, detail = _run_ytdlp_detail(cmd_fallback)
			if rc == 0:
				success = True
				log(f"download_m4a: fallback succeeded video_id={video_id} client={client} url={base_url}")
				break
			last_detail = detail
			log(f"download_m4a: fallback failed video_id={video_id} client={client} url={base_url}")
		if success:
			break
	if not success:
		search_url = f"ytsearch1:{base_name}"
		for client in _youtube_clients(cookies_args):
			extractor_args = _extractor_args(client)
			cmd_search = primary_base + extractor_args + js_runtime_args + cookies_args + ["-o", out_tpl, search_url]
			rc, detail = _run_ytdlp_detail(cmd_search)
			if rc == 0:
				success = True
				log(f"download_m4a: search fallback succeeded query='{base_name}' client={client}")
				break
			last_detail = detail
			log(f"download_m4a: search fallback failed query='{base_name}' client={client}")
	if not success:
		log(f"download_m4a: all extractor clients failed video_id={video_id} base='{base_name}'")
		raise DownloadError(f"yt-dlp failed for m4a: {last_detail}")

	# What got written?
	cands = [path for path in _list_downloads(work, "source") if path.stem == "source"]
	if not cands:
		raise DownloadError("downloaded file not found")

	return cands[0]

def download_opus(video_id: str, dst_dir: pathlib.Path, base_name: str, *, yt_dlp_bin: str | None = None, ffmpeg_bin: str | None = None, extra_yt_dlp_args: List[str] | None = None) -> pathlib.Path:
	"""Download native Opus audio and remux it into an Ogg Opus container without re-encoding."""
	dst_dir.mkdir(parents=True, exist_ok=True)
	safe_base = _safe(base_name)
	out_tpl = str(dst_dir / (safe_base + ".%(ext)s"))
	_cleanup_outputs(dst_dir, safe_base)
	yt_bin = yt_dlp_bin or ytdlp_path()
	cookies_args = list(extra_yt_dlp_args or [])
	js_runtime_args = ytdlp_js_runtime_args(yt_bin)
	cmd_base = [
		yt_bin,
		"-f", "ba[acodec^=opus]",
		"--no-playlist",
		"--force-overwrites",
		"--retries", "5",
		"--fragment-retries", "5",
		"--socket-timeout", "30",
	]
	success = False
	last_detail = "no yt-dlp attempts recorded"
	for base_url in (YTM_URL.format(vid=video_id), YT_URL.format(vid=video_id)):
		for client in _youtube_clients(cookies_args):
			cmd = cmd_base + _extractor_args(client) + js_runtime_args + cookies_args + ["-o", out_tpl, base_url]
			rc, detail = _run_ytdlp_detail(cmd)
			if rc == 0:
				success = True
				log(f"download_opus: yt-dlp succeeded video_id={video_id} client={client} url={base_url}")
				break
			last_detail = detail
		if success:
			break
	if not success:
		raise DownloadError(f"yt-dlp failed for opus: {last_detail}")
	candidates = _list_downloads(dst_dir, safe_base)
	if not candidates:
		raise DownloadError("downloaded Opus file not found")
	src = candidates[0]
	dst = dst_dir / f"{safe_base}.opus"
	if src == dst:
		store_source(dst)
		return dst
	ffmpeg_bin = ffmpeg_bin or ffmpeg_path()
	proc = _run_capture([ffmpeg_bin, "-y", "-i", str(src), "-map", "0:a:0", "-c:a", "copy", str(dst)])
	detail = _summarize_tool_output(proc.stderr or "", proc.stdout or "")
	if proc.returncode != 0 or not dst.exists():
		raise DownloadError(f"ffmpeg Opus remux failed: {detail}")
	try:
		src.unlink()
	except OSError:
		pass
	store_source(dst)
	return dst

def download_mp3(video_id: str, dst_dir: pathlib.Path, base_name: str, cbr_320: bool = False, *, yt_dlp_bin: str | None = None, ffmpeg_bin: str | None = None, extra_yt_dlp_args: List[str] | None = None, audio_processing: Dict | None = None, mp3_quality: int = 0, cbr_bitrate_kbps: int | None = None, force_lr_stereo: bool = False) -> pathlib.Path:
	dst_dir.mkdir(parents=True, exist_ok=True)
	safe_base = _safe(base_name)
	tmp = dst_dir / (safe_base + ".tmp")
	if tmp.exists():
		try: tmp.unlink()
		except Exception: pass
	_cleanup_outputs(dst_dir, safe_base)
	yt_bin = yt_dlp_bin or ytdlp_path()
	cookies_args: list[str] = list(extra_yt_dlp_args or [])
	js_runtime_args = ytdlp_js_runtime_args(yt_bin)
	cmd_base = [
		yt_bin,
		"-f", MP3_SOURCE_FORMAT,
		"--no-playlist",
		"--force-overwrites",
		"--retries", "5",
		"--fragment-retries", "5",
		"--socket-timeout", "30",
	]
	success = False
	last_detail = "no yt-dlp attempts recorded"
	for base_url in (YTM_URL.format(vid=video_id), YT_URL.format(vid=video_id)):
		for client in _youtube_clients(cookies_args):
			extractor_args = _extractor_args(client)
			cmd = cmd_base + extractor_args + js_runtime_args + cookies_args + ["-o", str(tmp), base_url]
			rc, detail = _run_ytdlp_detail(cmd)
			if rc == 0:
				success = True
				log(f"download_mp3: yt-dlp succeeded video_id={video_id} client={client} url={base_url}")
				break
			last_detail = detail
			log(f"download_mp3: yt-dlp attempt failed video_id={video_id} client={client} url={base_url}")
		if success:
			break
	if not success:
		search_url = f"ytsearch1:{base_name}"
		for client in _youtube_clients(cookies_args):
			extractor_args = _extractor_args(client)
			cmd = cmd_base + extractor_args + js_runtime_args + cookies_args + ["-o", str(tmp), search_url]
			rc, detail = _run_ytdlp_detail(cmd)
			if rc == 0:
				success = True
				log(f"download_mp3: search fallback succeeded query='{base_name}' client={client}")
				break
			last_detail = detail
			log(f"download_mp3: search fallback failed query='{base_name}' client={client}")
	if not success:
		log(f"download_mp3: yt-dlp initial fetch failed video_id={video_id} base='{base_name}'")
		raise DownloadError(f"yt-dlp failed for mp3 temp: {last_detail}")

	# yt-dlp may append extension to .tmp; find it
	src = None
	if tmp.exists():
		src = tmp
	else:
		cands = _list_downloads(dst_dir, safe_base + ".tmp")
		if cands: src = cands[0]
	if not src:
		raise DownloadError("temp file not found")

	dst = dst_dir / (safe_base + ".mp3")
	ffmpeg_bin = ffmpeg_bin or ffmpeg_path()
	args = [ffmpeg_bin, "-y", "-i", str(src)]
	_append_audio_filter(args, audio_processing, src=src, ffmpeg_bin=ffmpeg_bin)
	mp3_quality = max(0, min(10, int(mp3_quality)))
	if cbr_bitrate_kbps is not None:
		args += ["-codec:a","libmp3lame","-b:a", f"{max(96, int(cbr_bitrate_kbps))}k"]
	elif cbr_320:
		args += ["-codec:a","libmp3lame","-b:a","320k"]
	else:
		args += ["-codec:a","libmp3lame","-q:a", str(mp3_quality)]
	if force_lr_stereo:
		args += ["-joint_stereo", "0"]
	args += [str(dst)]
	proc = _run_capture(args)
	rc = proc.returncode
	detail = _summarize_tool_output(proc.stderr or "", proc.stdout or "")
	try: src.unlink()
	except Exception: pass
	if rc != 0 or not dst.exists():
		log(f"download_mp3: ffmpeg transcode failed video_id={video_id} dst='{dst.name}' rc={rc}")
		raise DownloadError(f"ffmpeg mp3 transcode failed: {detail}")
	store_source(dst)
	return dst

def write_m3u(out_dir: pathlib.Path, playlist_name: str, tracks_done: List[Dict], ext: str, *, suffix: str = ".m3u8", encoding: str = "utf-8", playlist_output_dir: pathlib.Path | None = None) -> pathlib.Path:
	media_dir = out_dir / _safe(playlist_name)
	media_dir.mkdir(parents=True, exist_ok=True)
	playlist_dir = pathlib.Path(playlist_output_dir) if playlist_output_dir else media_dir
	playlist_dir.mkdir(parents=True, exist_ok=True)
	fp = playlist_dir / f"{_safe(playlist_name)}{suffix}"
	with fp.open("w", encoding=encoding, errors="ignore") as f:
		f.write("#EXTM3U\n")
		f.write(f"#EXTPLAYLIST:{playlist_name}\n")
		for t in tracks_done:
			title = t["title"]; artists = t["artists"]; album = t["album"]
			from csvmusic.core.track_output import track_filename_base
			base = track_filename_base(t)
			media_path = pathlib.Path(t["playlist_media_path"]) if t.get("playlist_media_path") else media_dir / f"{_safe(base)}.{ext}"
			try:
				rel = pathlib.Path(os.path.relpath(media_path.resolve(), playlist_dir.resolve()))
			except ValueError:
				# Windows cannot make a relative path across different drives.
				rel = media_path.resolve()
			dur = int(round((t.get("duration_ms") or 0)/1000))
			f.write(f"#EXTINF:{dur},{artists} - {title}\n")
			if t.get("isrc"): f.write(f"#EXTISRC:{t['isrc']}\n")
			f.write(f"#EXTALBUM:{album}\n")
			f.write(str(rel.as_posix()) + "\n")
	return fp
