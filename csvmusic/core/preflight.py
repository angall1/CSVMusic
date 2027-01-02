# tabs only
from dataclasses import dataclass
import shutil, subprocess, sys
from typing import Dict, List
import pathlib
import os

import requests

from csvmusic.core.paths import ffmpeg_path, ytdlp_path, INTERNAL_YTDLP
from csvmusic.core.js_runtime import detect_js_runtimes, ytdlp_supports_js_runtimes
from csvmusic.core.subprocess_env import subprocess_kwargs

_MACOS = sys.platform.startswith("darwin")
_MACOS_FFMPEG_FALLBACKS = (
	"/opt/homebrew/bin/ffmpeg",
	"/usr/local/bin/ffmpeg",
	"/opt/local/bin/ffmpeg",
)


@dataclass
class PreflightCheckResult:
	errors: List[str]
	warnings: List[str]
	details: Dict[str, str]



def _valid_executable(path: pathlib.Path) -> bool:
	return path.exists() and path.is_file() and os.access(path, os.X_OK)


def _ffmpeg_probe_timeout(path: str) -> int:
	if _MACOS and "_MEI" in path:
		return 60
	return 5


def _run_ffmpeg_version(path: str) -> subprocess.CompletedProcess[str]:
	return subprocess.run(
		[path, "-version"],
		stdout=subprocess.PIPE,
		stderr=subprocess.STDOUT,
		text=True,
		encoding="utf-8",
		errors="replace",
		timeout=_ffmpeg_probe_timeout(path),
		**subprocess_kwargs()
	)


def ffmpeg_supports_mp3(path: str) -> bool:
	"""Return whether an FFmpeg executable exposes the LAME MP3 encoder."""
	try:
		proc = subprocess.run(
			[path, "-hide_banner", "-encoders"],
			stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=_ffmpeg_probe_timeout(path),
			**subprocess_kwargs()
		)
		return proc.returncode == 0 and "libmp3lame" in (proc.stdout or "")
	except Exception:
		return False


def _system_ffmpeg_candidates() -> list[str]:
	candidates: list[str] = []
	which = shutil.which("ffmpeg")
	if which:
		candidates.append(which)
	if _MACOS:
		for fallback in _MACOS_FFMPEG_FALLBACKS:
			if pathlib.Path(fallback).exists():
				candidates.append(fallback)
	seen: set[str] = set()
	unique: list[str] = []
	for candidate in candidates:
		if candidate in seen:
			continue
		seen.add(candidate)
		unique.append(candidate)
	return unique


def _check_yt_dlp(errors: List[str], warnings: List[str], details: Dict[str, str], override: str | None = None) -> None:
	bin_path: str | None = None
	if override:
		over = pathlib.Path(override)
		if _valid_executable(over):
			bin_path = str(over)
		else:
			errors.append(f"yt-dlp override invalid: {override}")
			return
	if bin_path is None:
		try:
			bin_path = ytdlp_path()
		except Exception as exc:
			errors.append(str(exc))
			return
	if bin_path == INTERNAL_YTDLP:
		try:
			from yt_dlp.version import __version__
			details["yt-dlp"] = f"bundled module ({__version__})"
		except Exception as exc:
			warnings.append(f"Failed to query bundled yt-dlp version: {exc}")
		return
	try:
		proc = subprocess.run(
			[bin_path, "--version"],
			stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=5,
			**subprocess_kwargs()
		)
		version = (proc.stdout or "").strip().splitlines()[0] if proc.stdout else "unknown"
		details["yt-dlp"] = f"{bin_path} ({version})"
		if proc.returncode != 0:
			warnings.append("yt-dlp returned a non-zero exit code when checking the version.")
	except Exception as exc:
		warnings.append(f"Failed to query yt-dlp version: {exc}")


def _check_ffmpeg(errors: List[str], warnings: List[str], details: Dict[str, str], override: str | None = None, *, require_mp3: bool = False) -> None:
	def try_system_fallback(reason: Exception) -> bool:
		for sys_ff in _system_ffmpeg_candidates():
			if sys_ff == details.get("ffmpeg"):
				continue
			try:
				proc = _run_ffmpeg_version(sys_ff)
				if proc.returncode != 0:
					warnings.append(f"System ffmpeg returned a non-zero exit code at {sys_ff}.")
					continue
				if require_mp3 and not ffmpeg_supports_mp3(sys_ff):
					warnings.append(f"System ffmpeg does not include the libmp3lame encoder at {sys_ff}.")
					continue
				details["ffmpeg"] = sys_ff
				warnings.append(f"Bundled ffmpeg failed ({reason}); using system ffmpeg at {sys_ff}.")
				return True
			except Exception as fallback_exc:
				warnings.append(f"System ffmpeg fallback failed at {sys_ff}: {fallback_exc}")
		return False

	try:
		if override:
			ov = pathlib.Path(override)
			if not _valid_executable(ov):
				errors.append(f"ffmpeg override invalid: {override}")
				return
			path = str(ov)
		else:
			path = ffmpeg_path()
		details["ffmpeg"] = path
		proc = _run_ffmpeg_version(path)
		if proc.returncode != 0:
			errors.append("ffmpeg responded with a non-zero exit code. Verify the bundled binary works.")
		elif require_mp3 and not ffmpeg_supports_mp3(path):
			reason = RuntimeError("the libmp3lame encoder is missing")
			if not override and try_system_fallback(reason):
				return
			errors.append(
				"ffmpeg cannot encode MP3 because the libmp3lame encoder is missing. "
				"Install the corrected CSVMusic package or select a full FFmpeg build."
			)
	except Exception as exc:
		if not override and try_system_fallback(exc):
			return
		errors.append(f"ffmpeg unavailable: {exc}")


def _check_network(warnings: List[str], details: Dict[str, str]) -> None:
	url = "https://music.youtube.com"
	try:
		resp = requests.get(url, timeout=5)
		if resp.status_code >= 400:
			warnings.append(f"Network check returned HTTP {resp.status_code} when reaching {url}.")
		else:
			details["network"] = f"{url} OK"
	except Exception as exc:
		warnings.append(f"Could not reach {url}: {exc}")


def _check_js_runtime(errors: List[str], warnings: List[str], details: Dict[str, str], yt_dlp_override: str | None = None) -> None:
	try:
		yt_bin = yt_dlp_override or ytdlp_path()
	except Exception:
		yt_bin = yt_dlp_override
	# Recheck after users repair an installation without restarting the app.
	detect_js_runtimes.cache_clear()
	ytdlp_supports_js_runtimes.cache_clear()
	runtimes = detect_js_runtimes()
	supported = [rt for rt in runtimes if rt.supported]
	if supported:
		details["JavaScript runtime"] = "; ".join(f"{rt.name} {rt.version} ({rt.path})" for rt in supported)
	else:
		if runtimes:
			details["JavaScript runtime"] = "; ".join(f"{rt.name} {rt.version} ({rt.reason})" for rt in runtimes)
		else:
			details["JavaScript runtime"] = "not found"
		errors.append(
			"YouTube downloads require a JavaScript runtime, but no supported runtime was found. "
			"This CSVMusic package should include Deno 2.3+; reinstall the latest release or configure DENO_BIN."
		)
		return
	if not ytdlp_supports_js_runtimes(yt_bin):
		errors.append(
			"A supported JavaScript runtime is installed, but CSVMusic could not confirm that yt-dlp supports runtime selection. "
			"Retry preflight or update to yt-dlp 2026.06.09+ with the default extras."
		)


def run_preflight_checks(yt_dlp_override: str | None = None, ffmpeg_override: str | None = None, *, skip_network: bool = False, require_mp3: bool = False) -> PreflightCheckResult:
	errors: List[str] = []
	warnings: List[str] = []
	details: Dict[str, str] = {}
	_check_yt_dlp(errors, warnings, details, yt_dlp_override)
	_check_ffmpeg(errors, warnings, details, ffmpeg_override, require_mp3=require_mp3)
	_check_js_runtime(errors, warnings, details, yt_dlp_override)
	if not skip_network:
		_check_network(warnings, details)
	return PreflightCheckResult(errors=errors, warnings=warnings, details=details)
