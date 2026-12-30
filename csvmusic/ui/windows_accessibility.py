"""Initialize Windows UI Automation before Qt receives WM_GETOBJECT."""
import sys


def initialize_accessibility() -> None:
	if sys.platform != "win32":
		return
	import ctypes
	from uuid import UUID

	# UIA's first property lookup can make an outgoing COM call. Windows
	# rejects that call during synchronous message dispatch (0x8001010D).
	# Resolve the standard Name property while still outside the event loop.
	try:
		name = UUID("c3a6921b-4a99-44f1-bca6-61187052c431").bytes_le
		ctypes.windll.UIAutomationCore.UiaLookupId(0, name)
	except (AttributeError, OSError):
		# Allow Qt to handle systems without the optional native API.
		return
