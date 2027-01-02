from unittest.mock import patch

from csvmusic.core import js_runtime
from csvmusic.core.js_runtime import JsRuntimeInfo, ytdlp_js_runtime_args


def test_multiple_runtime_paths_parse_separately():
	import yt_dlp
	runtimes = (
		JsRuntimeInfo("Deno", "deno", "C:/Tools/deno.exe", "2.7.14", True),
		JsRuntimeInfo("Node", "node", "C:/Program Files/nodejs/node.exe", "24.16.0", True),
	)
	with patch("csvmusic.core.js_runtime.ytdlp_supports_js_runtimes", return_value=True), \
			patch("csvmusic.core.js_runtime.detect_js_runtimes", return_value=runtimes):
		args = ytdlp_js_runtime_args("yt-dlp")
	parsed = yt_dlp.parse_options(args).ydl_opts["js_runtimes"]
	assert parsed["deno"]["path"] == runtimes[0].path
	assert parsed["node"]["path"] == runtimes[1].path


def test_current_date_version_supports_js_runtimes():
	js_runtime.ytdlp_supports_js_runtimes.cache_clear()
	with patch("csvmusic.core.js_runtime._yt_dlp_version", return_value="2026.08.19"):
		assert js_runtime.ytdlp_supports_js_runtimes("yt-dlp.exe")
	js_runtime.ytdlp_supports_js_runtimes.cache_clear()


def test_version_probe_allows_slow_standalone_startup():
	with patch("csvmusic.core.js_runtime.subprocess.run") as run:
		run.return_value.stdout = "2026.08.19\n"
		assert js_runtime._run_version("yt-dlp.exe") == "2026.08.19"
		assert run.call_args.kwargs["timeout"] == 15


def test_ytdlp_js_runtime_args_enable_supported_node():
	runtime = JsRuntimeInfo("Node", "node", "node", "v24.0.0", True)

	with patch("csvmusic.core.js_runtime.ytdlp_supports_js_runtimes", return_value=True), \
			patch("csvmusic.core.js_runtime.detect_js_runtimes", return_value=(runtime,)):
		assert ytdlp_js_runtime_args("yt-dlp") == ["--js-runtimes", "node:node"]


def test_ytdlp_js_runtime_args_skip_old_ytdlp():
	runtime = JsRuntimeInfo("Node", "node", "node", "v24.0.0", True)

	with patch("csvmusic.core.js_runtime.ytdlp_supports_js_runtimes", return_value=False), \
			patch("csvmusic.core.js_runtime.detect_js_runtimes", return_value=(runtime,)):
		assert ytdlp_js_runtime_args("yt-dlp") == []


def test_ytdlp_js_runtime_args_pass_explicit_deno_path():
	runtime = JsRuntimeInfo("Deno", "deno", "deno", "deno 2.5.0", True)

	with patch("csvmusic.core.js_runtime.ytdlp_supports_js_runtimes", return_value=True), \
			patch("csvmusic.core.js_runtime.detect_js_runtimes", return_value=(runtime,)):
		assert ytdlp_js_runtime_args("yt-dlp") == ["--js-runtimes", "deno:deno"]


def test_invalid_override_does_not_hide_supported_runtime(monkeypatch):
	monkeypatch.setattr(js_runtime.shutil, "which", lambda name: name)
	with patch.object(js_runtime, "_run_version", side_effect=[OSError(), "deno 1.0", "deno 2.9.4"]):
		result = js_runtime._probe_runtime("Deno", "deno", ("broken", "old", "current"), (2, 3, 0))
	assert result.supported and result.path == "current"


def test_missing_runtime_stops_before_retry(monkeypatch):
	import pytest
	from csvmusic.core import downloader
	from types import SimpleNamespace
	calls = []
	def capture(cmd):
		calls.append(cmd)
		return SimpleNamespace(returncode=1, stdout="", stderr="No supported JavaScript runtime could be found. Requested format is not available")
	monkeypatch.setattr(downloader, "_run_capture", capture)
	with pytest.raises(downloader.MissingRuntimeError, match="Deno"):
		downloader._run_ytdlp_detail(["mock", "--cookies", "mock.txt"])
	assert len(calls) == 1
