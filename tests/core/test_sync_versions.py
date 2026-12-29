from csvmusic.core import device_sync as sync


def test_redownload_same_name_order_and_size(tmp_path, monkeypatch):
	source = tmp_path / "out" / "Mix" / "Artist - Song.mp3"
	source.parent.mkdir(parents=True)
	source.write_bytes(b"192 kbps")
	track = {"title": "Song", "artists": "Artist", "downloaded_video_id": "one"}
	playlist = {"name": "Mix", "tracks": [track]}
	library = {"playlists": [playlist], "format": "mp3", "output_dir": str(tmp_path / "out")}
	device = sync.PortableDevice("Player", tmp_path / "usb", "mass_storage", "test")
	progress = lambda *_: None
	sync.sync_mass_storage(device, library, progress)
	catalog = sync.list_device_playlists(device)
	versions = sync.local_playlist_versions(library, catalog)["mix"]
	assert sync.device_playlist_state(playlist, catalog[0], versions) == "CURRENT"
	old = sync.DevicePlaylist("Mix", 1, ("auto:one",))
	assert sync.device_playlist_state(playlist, old, versions) == "CHANGED"
	monkeypatch.setattr(sync, "MutagenFile", lambda *a, **k: None)
	ready, _ = sync._ready_playlists(library)
	assert sync._manifest(ready, playlist).decode().strip().split("\t")[-1] == versions[0]
	source.write_bytes(b"256 kbps")
	new = sync.local_playlist_versions(library, catalog)["mix"]
	assert sync.device_playlist_state(playlist, catalog[0], new) == "CHANGED"
	assert sync._manifest(ready, playlist).decode().strip().split("\t")[-1] == new[0]
	assert sync.sync_mass_storage(device, library, progress).tracks_copied == 1
	assert (device.root / "CSVMusic" / "Mix" / source.name).read_bytes() == b"256 kbps"
	assert sync.device_playlist_state(playlist, sync.list_device_playlists(device)[0], new) == "CURRENT"
	assert sync.sync_mass_storage(device, library, progress).tracks_reused == 1
