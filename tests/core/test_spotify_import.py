import base64
import json

import pytest

from csvmusic.core.spotify_import import (
	SpotifyPlaylistNotFoundError,
	parse_spotify_playlist_id,
	parse_spotify_source,
	parse_spotify_playlist_page,
	parse_spotify_page,
	parse_spotify_embed_page,
	SpotifySource,
	_tracks_from_items,
)


def _page(state):
	encoded = base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii")
	return f'<html><script id="initialState">{encoded}</script></html>'


def _embed_page(entity):
	return f'<html><script id="__NEXT_DATA__">{json.dumps({"props": {"pageProps": {"state": {"data": {"entity": entity}}}}})}</script></html>'


def test_playlist_cover_metadata_ignores_unrelated_images():
	from csvmusic.core.spotify_import import spotify_page_cover
	page = '<img src="https://cdn.cookielaw.org/logo.png"><meta content="https://image-cdn-ak.spotifycdn.com/image/cover?a=1&amp;b=2" property="og:image">'
	assert spotify_page_cover(page) == "https://image-cdn-ak.spotifycdn.com/image/cover?a=1&b=2"
	assert spotify_page_cover('<img src="https://cdn.cookielaw.org/logo.png">') is None


def test_embed_cover_is_kept_when_page_has_more_tracks(monkeypatch):
	from csvmusic.core import spotify_import as module
	page = module.SpotifyPlaylist("id", "Mix", [{}, {}])
	embed = module.SpotifyPlaylist("id", "Mix", [{}], cover_url="https://image-cdn-ak.spotifycdn.com/image/cover")
	monkeypatch.setattr(module, "_fetch_spotify_source_page", lambda *args: page)
	monkeypatch.setattr(module, "_fetch_embed_source_page", lambda *args: embed)
	result = module.fetch_spotify_playlist("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M")
	assert len(result.tracks) == 2
	assert result.cover_url == embed.cover_url


def test_spotify_release_year_handles_known_date_shapes():
	from csvmusic.core.spotify_import import spotify_release_year
	for data in ({"date": {"year": 1973}}, {"release_date": "1973-05-01"}, {"releaseDate": {"isoString": "1973-01-01"}}):
		assert spotify_release_year(data) == 1973
	assert spotify_release_year({"upload_date": "20261120"}) is None
	assert spotify_release_year({"date": "unknown"}) is None


def test_parse_spotify_playlist_id_from_url():
	assert parse_spotify_playlist_id("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc") == "37i9dQZF1DXcBWIGoYBM5M"


def test_parse_spotify_source_from_album_url():
	source = parse_spotify_source("https://open.spotify.com/album/584Igcr5ixQUeE4rHIPN9c?trackId=4iHlEMh9a32EDOoQk2lQGt")

	assert source.type == "album"
	assert source.id == "584Igcr5ixQUeE4rHIPN9c"


@pytest.mark.parametrize("source_type", ["album", "playlist"])
@pytest.mark.parametrize("locale", ["intl-es", "intl-de", "intl-pt"])
def test_parse_localized_spotify_link(source_type, locale):
	source = parse_spotify_source(f"https://open.spotify.com/{locale}/{source_type}/584Igcr5ixQUeE4rHIPN9c?si=abc")
	assert source.type == source_type
	assert source.id == "584Igcr5ixQUeE4rHIPN9c"


def test_parse_spotify_playlist_page_tracks():
	state = {
		"entities": {
			"items": {
				"spotify:playlist:37i9dQZF1DXcBWIGoYBM5M": {
					"__typename": "Playlist",
					"id": "37i9dQZF1DXcBWIGoYBM5M",
					"name": "Today",
					"content": {
						"totalCount": 1,
						"items": [
							{
								"itemV2": {
									"data": {
										"__typename": "Track",
										"name": "Song",
										"uri": "spotify:track:1234567890abcdef",
										"duration": {"totalMilliseconds": 123000},
										"albumOfTrack": {
											"name": "Album",
											"coverArt": {
												"sources": [
													{"url": "small.jpg", "width": 64},
													{"url": "large.jpg", "width": 640},
												]
											},
										},
										"artists": {
											"items": [
												{"profile": {"name": "Artist One"}},
												{"profile": {"name": "Artist Two"}},
											]
										},
										"externalIds": {"isrc": "USABC1234567"},
									}
								}
							}
						],
					},
				}
			}
		}
	}

	playlist = parse_spotify_playlist_page(_page(state), "37i9dQZF1DXcBWIGoYBM5M")

	assert playlist.name == "Today"
	assert playlist.total_count == 1
	assert playlist.tracks == [
		{
			"title": "Song",
			"artists": "Artist One, Artist Two",
			"advanced": {"primary_artist": "Artist One", "artist_names": "Artist One; Artist Two"},
			"album": "Album",
			"playlist": "Today",
			"isrc": "USABC1234567",
			"sp_id": "1234567890abcdef",
			"duration_ms": 123000,
			"year": None,
			"cover_url": "large.jpg",
			"track_no": 1,
			"disc_no": 1,
		}
	]


def test_playlist_rows_ignore_album_track_numbers_for_position():
	def item(track_id: str, title: str, album_track_number: int) -> dict:
		return {"itemV2": {"data": {
			"__typename": "Track",
			"name": title,
			"uri": f"spotify:track:{track_id}",
			"trackNumber": album_track_number,
			"artists": {"items": [{"profile": {"name": "Artist"}}]},
		}}}

	tracks = _tracks_from_items([
		item("1111111111111111", "Album Opener A", 1),
		item("2222222222222222", "Album Opener B", 1),
	], "Playlist")

	assert [track["track_no"] for track in tracks] == [1, 2]


def test_parse_spotify_playlist_page_missing_playlist_message():
	state = {"entities": {"items": {}}}

	with pytest.raises(SpotifyPlaylistNotFoundError, match="Could not find playlist. Is it public\\?"):
		parse_spotify_playlist_page(_page(state), "37i9dQZF1DXcBWIGoYBM5M")


def test_parse_spotify_playlist_page_warns_when_partial():
	state = {
		"entities": {
			"items": {
				"spotify:playlist:37i9dQZF1DXcBWIGoYBM5M": {
					"__typename": "Playlist",
					"id": "37i9dQZF1DXcBWIGoYBM5M",
					"name": "Long Playlist",
					"content": {
						"totalCount": 2,
						"items": [
							{
								"itemV2": {
									"data": {
										"__typename": "Track",
										"name": "Song",
										"uri": "spotify:track:1234567890abcdef",
										"artists": {"items": [{"profile": {"name": "Artist"}}]},
									}
								}
							}
						],
					},
				}
			}
		}
	}

	playlist = parse_spotify_playlist_page(_page(state), "37i9dQZF1DXcBWIGoYBM5M")

	assert "Spotify only let CSVMusic load 1 of 2 playlist tracks from this link" in playlist.warning
	assert "the missing tracks will be skipped" in playlist.warning
	assert "Open TuneMyMusic from CSVMusic" in playlist.warning
	assert "Export the playlist as a CSV file" in playlist.warning
	assert "Back in CSVMusic, choose CSV File and load that CSV" in playlist.warning


def test_parse_spotify_playlist_page_warns_when_exactly_100_tracks():
	items = []
	for index in range(100):
		items.append({
			"itemV2": {
				"data": {
					"__typename": "Track",
					"name": f"Song {index}",
					"uri": f"spotify:track:{index:016d}",
					"artists": {"items": [{"profile": {"name": "Artist"}}]},
				}
			}
		})
	state = {
		"entities": {
			"items": {
				"spotify:playlist:37i9dQZF1DXcBWIGoYBM5M": {
					"__typename": "Playlist",
					"id": "37i9dQZF1DXcBWIGoYBM5M",
					"name": "Possibly Capped",
					"content": {
						"totalCount": 100,
						"items": items,
					},
				}
			}
		}
	}

	playlist = parse_spotify_playlist_page(_page(state), "37i9dQZF1DXcBWIGoYBM5M")

	assert len(playlist.tracks) == 100
	assert "Spotify only let CSVMusic load 100 playlist tracks from this link" in playlist.warning
	assert "If the original playlist has more tracks than this" in playlist.warning
	assert "Open TuneMyMusic from CSVMusic" in playlist.warning


def test_parse_spotify_album_page_tracks():
	state = {
		"entities": {
			"items": {
				"spotify:album:584Igcr5ixQUeE4rHIPN9c": {
					"__typename": "Album",
					"id": "584Igcr5ixQUeE4rHIPN9c",
					"name": "Portal 2",
					"coverArt": {
						"sources": [
							{"url": "small.jpg", "width": 64},
							{"url": "large.jpg", "width": 640},
						]
					},
					"tracksV2": {
						"items": [
							{
								"track": {
									"__typename": "Track",
									"name": "Science Is Fun",
									"uri": "spotify:track:5OdZJPQCR624D4yq7UVUNx",
									"duration": {"totalMilliseconds": 156066},
									"trackNumber": 1,
									"discNumber": 1,
									"artists": {
										"items": [
											{"profile": {"name": "Aperture Science Psychoacoustic Laboratories"}}
										]
									},
								}
							}
						],
					},
				}
			}
		}
	}

	album = parse_spotify_page(_page(state), SpotifySource("album", "584Igcr5ixQUeE4rHIPN9c"))

	assert album.source_type == "album"
	assert album.name == "Portal 2"
	assert album.tracks[0]["title"] == "Science Is Fun"
	assert album.tracks[0]["album"] == "Portal 2"
	assert album.tracks[0]["cover_url"] == "large.jpg"


def test_parse_spotify_embed_album_page_tracks():
	entity = {
		"type": "album",
		"id": "584Igcr5ixQUeE4rHIPN9c",
		"title": "Portal 2",
		"coverArt": {"sources": [{"url": "cover.jpg", "width": 640}]},
		"trackList": [
			{
				"uri": "spotify:track:5OdZJPQCR624D4yq7UVUNx",
				"title": "Science Is Fun",
				"subtitle": "Aperture Science Psychoacoustic Laboratories",
				"duration": 156066,
				"entityType": "track",
			}
		],
	}

	album = parse_spotify_embed_page(_embed_page(entity), SpotifySource("album", "584Igcr5ixQUeE4rHIPN9c"))

	assert album.source_type == "album"
	assert album.tracks[0]["title"] == "Science Is Fun"
	assert album.tracks[0]["album"] == "Portal 2"
	assert album.tracks[0]["cover_url"] == "cover.jpg"


def test_parse_spotify_embed_album_visual_identity_artwork():
	entity = {
		"type": "album",
		"id": "584Igcr5ixQUeE4rHIPN9c",
		"title": "Portal 2",
		"visualIdentity": {
			"image": [
				{"url": "small.jpg", "maxWidth": 64, "maxHeight": 64},
				{"url": "large.jpg", "maxWidth": 640, "maxHeight": 640},
			],
		},
		"trackList": [{
			"uri": "spotify:track:5OdZJPQCR624D4yq7UVUNx",
			"title": "Science Is Fun",
			"subtitle": "Aperture Science Psychoacoustic Laboratories",
			"duration": 156066,
			"entityType": "track",
		}],
	}
	album = parse_spotify_embed_page(_embed_page(entity), SpotifySource("album", "584Igcr5ixQUeE4rHIPN9c"))
	assert album.cover_url == "large.jpg"
	assert album.tracks[0]["cover_url"] == "large.jpg"


def test_parse_spotify_embed_preserves_repeated_playlist_tracks():
	item = {
		"uri": "spotify:track:5OdZJPQCR624D4yq7UVUNx",
		"title": "Repeated Song",
		"subtitle": "Artist",
		"duration": 156066,
		"entityType": "track",
	}
	entity = {
		"type": "playlist",
		"id": "37i9dQZF1DXcBWIGoYBM5M",
		"title": "Duplicates",
		"visualIdentity": {"image": [{"url": "playlist-cover.jpg", "maxWidth": 640, "maxHeight": 640}]},
		"trackList": [item, dict(item)],
	}
	playlist = parse_spotify_embed_page(_embed_page(entity), SpotifySource("playlist", "37i9dQZF1DXcBWIGoYBM5M"))

	assert len(playlist.tracks) == 2
	assert [track["track_no"] for track in playlist.tracks] == [1, 2]
	assert playlist.cover_url == "playlist-cover.jpg"
	assert all(track["cover_url"] is None for track in playlist.tracks)


def test_parse_spotify_embed_playlist_warns_when_exactly_100_tracks():
	entity = {
		"type": "playlist",
		"id": "37i9dQZF1DXcBWIGoYBM5M",
		"title": "Possibly Capped",
		"trackCount": 100,
		"trackList": [
			{
				"uri": f"spotify:track:{index:016d}",
				"title": f"Song {index}",
				"subtitle": "Artist",
				"duration": 180000,
				"entityType": "track",
			}
			for index in range(100)
		],
	}

	playlist = parse_spotify_embed_page(_embed_page(entity), SpotifySource("playlist", "37i9dQZF1DXcBWIGoYBM5M"))

	assert len(playlist.tracks) == 100
	assert "Spotify only let CSVMusic load 100 playlist tracks from this link" in playlist.warning
	assert "If the original playlist has more tracks than this" in playlist.warning
	assert "Open TuneMyMusic from CSVMusic" in playlist.warning

@pytest.mark.parametrize("error_type", ["empty", "unavailable"])
def test_embed_is_attempted_when_normal_page_fails(monkeypatch, error_type):
	from csvmusic.core import spotify_import as module
	def fail(*args):
		if error_type == "empty":
			raise module.SpotifyImportError("Spotify loaded the playlist, but no playable tracks were found.")
		raise module.SpotifyPlaylistNotFoundError("Could not find playlist")
	embed = module.SpotifyPlaylist("id", "Recovered", [{"title": "Song"}], total_count=1)
	monkeypatch.setattr(module, "_fetch_spotify_source_page", fail)
	monkeypatch.setattr(module, "_fetch_embed_source_page", lambda *args: embed)
	assert module.fetch_spotify_playlist("37i9dQZF1DXcBWIGoYBM5M") is embed


def test_original_error_is_preserved_when_both_sources_fail(monkeypatch):
	from csvmusic.core import spotify_import as module
	def fail(*args):
		raise module.SpotifyImportError("specific failure")
	monkeypatch.setattr(module, "_fetch_spotify_source_page", fail)
	monkeypatch.setattr(module, "_fetch_embed_source_page", lambda *args: None)
	with pytest.raises(module.SpotifyImportError, match="specific failure"):
		module.fetch_spotify_playlist("37i9dQZF1DXcBWIGoYBM5M")


def test_retry_keeps_best_partial_result(monkeypatch):
	from csvmusic.core import spotify_import as module
	results = iter([module.SpotifyPlaylist("id", "Mix", [{}, {}], warning="partial"), module.SpotifyPlaylist("id", "Mix", [{}], warning="partial"), module.SpotifyPlaylist("id", "Mix", [{}], warning="partial")])
	monkeypatch.setattr(module, "_fetch_spotify_source_page", lambda *args: next(results))
	monkeypatch.setattr(module, "_fetch_embed_source_page", lambda *args: None)
	monkeypatch.setattr(module.time, "sleep", lambda *args: None)
	assert len(module.fetch_spotify_playlist("37i9dQZF1DXcBWIGoYBM5M").tracks) == 2


def test_browser_baseline_uses_partial_result_without_refetching(monkeypatch):
	from unittest.mock import Mock
	from csvmusic.core import spotify_import as module
	partial = module.SpotifyPlaylist("id", "Mix", [{}], warning="partial")
	page = Mock(return_value=partial)
	embed = Mock(return_value=None)
	monkeypatch.setattr(module, "_fetch_spotify_source_page", page)
	monkeypatch.setattr(module, "_fetch_embed_source_page", embed)
	assert module.fetch_spotify_playlist("37i9dQZF1DXcBWIGoYBM5M", retry_partial=False) is partial
	page.assert_called_once()
	embed.assert_called_once()
