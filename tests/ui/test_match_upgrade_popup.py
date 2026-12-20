from types import SimpleNamespace
from csvmusic.ui import library_mode as ui
from csvmusic.core.match_upgrade import match_state


def test_popup_decline_keeps_library_unchanged(monkeypatch):
	track = dict(title="Blue Monday", artists="New Order", downloaded_video_id="old", downloaded_video_title="Fine Time", downloaded_video_publisher="New Order")
	original = dict(track)
	proposal = dict(playlist_id="p", platform="spotify", index=0, state=match_state(track), title="Blue Monday", artists="New Order", old="Fine Time", candidate=dict(videoId="new", title="Blue Monday", author="New Order"))
	saved=[]
	dialog=SimpleNamespace(library_path="library", match_upgrade_library_path="library", download_worker=None, single_download_worker=None, direct_worker=None,
		library={"playlists":[{"id":"p","tracks":[track]}]}, _save=lambda:saved.append(True))
	class Message:
		Question=AcceptRole=RejectRole=0
		def __init__(self,*a):pass
		def setWindowTitle(self,*a):pass
		def setIcon(self,*a):pass
		def setText(self,text):assert "found better matches" in text
		def setInformativeText(self,*a):pass
		def setDetailedText(self,*a):pass
		def addButton(self,*a):return object()
		def exec(self):pass
		def clickedButton(self):return None
	monkeypatch.setattr(ui,"QMessageBox",Message)
	ui.LibraryModeDialog._offer_match_upgrade(dialog,[proposal],[])
	assert track==original
	assert not saved
