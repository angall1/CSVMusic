# tabs only
import copy

from PySide6.QtCore import QThread, Signal
from ytmusicapi import YTMusic
from csvmusic.core.match_upgrade import better_match, match_state, needs_match_upgrade
from csvmusic.core.ytmusic_match import find_best, RATE_LIMIT_S


class MatchUpgradeWorker(QThread):
	completed = Signal(object, object)

	def __init__(self, library: dict, parent=None):
		super().__init__(parent)
		self.library = copy.deepcopy(library)

	def run(self) -> None:
		proposals, errors = [], []
		try:
			yt = YTMusic()
			for playlist in self.library.get("playlists", []):
				for index, track in enumerate(playlist.get("tracks", [])):
					if self.isInterruptionRequested():
						return
					if not needs_match_upgrade(track):
						continue
					try:
						candidate, _, _ = find_best(yt, track)
						if candidate and better_match(track, candidate):
							proposals.append({"playlist_id": playlist.get("id"), "platform": playlist.get("platform") or "spotify",
								"index": index, "state": match_state(track), "candidate": candidate,
								"title": track.get("title"), "artists": track.get("artists"), "old": track.get("downloaded_video_title")})
					except Exception as exc:
						errors.append(str(exc))
					self.msleep(int(RATE_LIMIT_S * 1000))
		except Exception as exc:
			errors.append(str(exc))
		self.completed.emit(proposals, errors)
