"""Actionable network diagnostics without weakening certificate verification."""


def is_certificate_error(error: object) -> bool:
	text = str(error).lower()
	return any(marker in text for marker in (
		"certificate_verify_failed", "certificate verify failed",
		"unable to get local issuer certificate", "self-signed certificate",
	))


def certificate_error_message() -> str:
	return (
		"TLS certificate verification failed. A school/work proxy or missing trusted CA may be responsible. "
		"Try a trusted network without that proxy, or ask your administrator for the approved CA certificate setup. "
		"Reconnecting YouTube or changing audio quality will not fix certificate trust. "
		"Do not disable certificate verification."
	)
