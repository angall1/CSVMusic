from PySide6.QtWidgets import QApplication
from csvmusic.ui import library_mode as ui
from csvmusic.core.library import new_library


def test_refresh_preserves_playlist_scroll_and_selection(monkeypatch, tmp_path):
	library = new_library(output_dir=str(tmp_path))
	library["playlists"] = [{"id":str(i), "platform":"spotify", "name":f"Playlist {i}", "last_scanned_at":"2026-12-10", "tracks":[]} for i in range(50)]
	monkeypatch.setattr(ui.LibraryModeDialog,"_load_or_create",lambda self:library)
	monkeypatch.setattr(ui.LibraryModeDialog,"_save",lambda self:None)
	monkeypatch.setattr(ui.LibraryModeDialog,"_request_image",lambda *a,**k:None)
	monkeypatch.setattr(ui.LibraryModeDialog,"_check_youtube_at_startup",lambda self:None)
	monkeypatch.setattr(ui.LibraryModeDialog,"_check_match_upgrade",lambda self:None)
	monkeypatch.setattr(ui.LibraryModeDialog,"_start_update_check",lambda self:None)
	monkeypatch.setattr(ui,"load_settings",lambda:{"hide_startup_disclaimer":True})
	dialog=ui.LibraryModeDialog()
	try:
		dialog.show()
		QApplication.processEvents()
		dialog.playlist_tree.setCurrentItem(dialog.playlist_tree.topLevelItem(25))
		scroll=dialog.playlist_tree.verticalScrollBar()
		scroll.setValue(scroll.maximum()//2)
		before=scroll.value()
		selected=dialog._selected_ids()
		assert before>0
		dialog._refresh()
		QApplication.processEvents()
		assert scroll.value()==before
		assert dialog._selected_ids()==selected
	finally:
		dialog.close()
