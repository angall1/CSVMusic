import pytest

from csvmusic.core.downloader import _summarize_tool_output
from csvmusic.core.network_errors import is_certificate_error


@pytest.mark.parametrize("error", [
	"[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate",
	"certificate verify failed: self-signed certificate in certificate chain",
])
def test_certificate_failure_has_actionable_trust_guidance(error):
	assert is_certificate_error(error)
	detail = _summarize_tool_output(error, "")
	assert "administrator" in detail
	assert "Do not disable" in detail
	assert "throttl" not in detail


def test_challenge_failure_takes_priority_over_missing_format():
	detail = _summarize_tool_output(
		"WARNING: Signature solving failed: TypeError: a.addOnDisposeCallback is not a function\n"
		"ERROR: Requested format is not available", "", using_cookies=True,
	)
	assert "player challenge failed" in detail
	assert "yt-dlp-ejs" in detail


def test_plain_format_failure_does_not_claim_challenge_failure():
	assert "challenge" not in _summarize_tool_output("ERROR: Requested format is not available", "")
