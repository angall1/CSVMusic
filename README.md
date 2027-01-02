# CSVMusic

<table align="center">
  <tr>
	<td colspan="2"><img src="resources/readme-library-mode.png" alt="CSVMusic 1.7.7 Library Mode showing playlists and downloaded songs" width="860" /></td>
  </tr>
</table>

<h2 align="center"><a href="https://buymeacoffee.com/agalli">☕ Enjoying CSVMusic? Buy me a coffee</a></h2>

**Convert playlists and albums from music links or CSV exports into fully tagged audio files.**

CSVMusic accepts playlist and album links from supported music services, or a playlist exported as CSV from TuneMyMusic, and automatically:
- Finds the best match on YouTube Music
- Downloads the audio
- Adds metadata such as artist, album, and artwork
- Outputs ready-to-use **M4A** or **MP3** files, with optional native **Opus** output
- Optionally creates `.m3u` / `.m3u8` playlists

---

# Download

Troubleshooting download or startup failures: see [download and security diagnostics](#download-and-security-diagnostics).

Go here:
https://github.com/angall1/CSVMusic/releases/tag/v1.7.17

Download one of the following based on your OS:

### Windows
https://github.com/angall1/CSVMusic/releases/download/v1.7.17/CSVMusic-windows.zip

### macOS (Apple Silicon)
Requires macOS 12 Monterey or newer.

https://github.com/angall1/CSVMusic/releases/download/v1.7.17/CSVMusic-macos-arm64.zip

### macOS (Intel)
Requires macOS 12 Monterey or newer. Big Sur (11) is not supported by the bundled Qt 6.8 runtime; changing the app's minimum-version metadata will not make it compatible. See [Qt's supported platforms](https://doc.qt.io/qt-6.8/supported-platforms.html).

https://github.com/angall1/CSVMusic/releases/download/v1.7.17/CSVMusic-macos-intel.zip

### Linux
https://github.com/angall1/CSVMusic/releases/download/v1.7.17/CSVMusic-linux.zip

### Download and security diagnostics

- **YouTube player challenge / formats unavailable:** v1.7.11 uses yt-dlp **2026.11.23**, which fixes the cookie-enabled extraction failure reproduced with 2026.10.26. Source users should reinstall the project dependencies (`python -m pip install -e .`). Updating only the Python package will not replace a separately configured yt-dlp executable; check the executable selected in Advanced settings too.
- **TLS certificate verification failed:** a school or workplace proxy may require an administrator-approved CA certificate. Try a trusted network without that proxy or ask the network administrator for the correct trust configuration. Do not disable TLS verification. For the Requests-based search client, an administrator-provided PEM CA bundle can be selected through `REQUESTS_CA_BUNDLE`; this is not a universal setting for every bundled tool.
- **Missing / no search results:** Missing means no local audio file has been found. Repeated empty search results do not prove throttling. A direct YouTube link selected in Song Settings bypasses search; download failures after that need the specific extraction error from the log.
- **Login passes but an age-restricted track fails:** the connection test verifies login only. Confirm the account can play that specific video in YouTube. Use **Settings > YouTube Account > Reconnect / refresh YouTube session**, enable the session for downloads, and save. Account eligibility and access restrictions still apply.
- **Windows Defender or Smart App Control:** keep protection enabled. Report the exact detection name, affected filename, app version, and SHA-256 hash, without private paths or cookies. v1.7.11 disables UPX and publishes `SHA256SUMS.txt` for release archives; hashes help identify a file but do not prove it is safe. Detection of a specific executable still requires investigation and, where appropriate, [submission to Microsoft for analysis](https://www.microsoft.com/en-us/wdsi/filesubmission). An unsigned app's Smart App Control block is distinct from a malware verdict; these changes do not guarantee either warning disappears.

Extract the ZIP before running the app. If your desktop does not launch the files directly, open a terminal in the extracted folder and run:

```bash
chmod +x CSVMusic yt-dlp
./CSVMusic
```

If Linux reports that the Qt `xcb` platform plugin could not be initialized, install the commonly required cursor runtime and retry:

```bash
sudo apt update
sudo apt install libxcb-cursor0
```

Additional Linux diagnostics are included in `README-LINUX.md` inside the release archive.

To run CSV downloads headless on a home server or NAS (Docker, amd64/arm64), see [`README-DOCKER.md`](README-DOCKER.md).

If launch fails, copy the terminal output along with `uname -m` and the contents of `/etc/os-release` when reporting the problem.

---

# Python Wheel / Source Install

Install the wheel with `python -m pip install CSVMusic-*.whl`, or install a source checkout with `python -m pip install -e .`.
Then launch CSVMusic with either:

```text
csvmusic
python -m csvmusic
```

Python installations still require a supported graphical desktop environment for the Qt interface. Android, Andronix, and other phone-hosted Linux environments are not currently supported or tested.

---

# What's New In 1.7.17

- **Advanced metadata** is optional and off by default. Enable it in audio settings to add DJ tags to new MP3, M4A and Opus files. Local analysis samples up to 30 seconds to estimate BPM, key, Camelot code, beat regularity, brightness, bass and level changes. Estimates can be missing or inaccurate.
- **Faster offline tagging** keeps imported tags and skips extra Spotify and Apple lookups. With online lookups enabled, missing genre can be matched by sending title and artist to Apple's public catalog. Library CSV exports keep available DJ fields. Existing files stay unchanged.
- **Spotify playlist links** no longer treat a 100-track preview as a confirmed total. Rescan affected playlists to capture additional public rows. Spotify may still limit what is visible while signed out.
- **Windows iPod sync** checks for WSL and Ubuntu before staging the device database. Windows errors are readable and the setup link opens Microsoft's guide. Mac-formatted iPods should continue to sync on their usual Mac.
- **YouTube runtime detection** checks alternate installed runtimes when the first one is outdated or broken. Missing runtime errors stop desktop retries and explain how to repair the installation. A successful cookie check only confirms sign-in.

<details>
<summary>Changes in v1.7.16</summary>

- **Song matching** now searches by lead artist as well as full credits. It checks the title and timing or album when guest credits are missing. Titles like "A Horse with No Name" keep their original meaning.
- **YouTube verification** pauses downloads when a check is required. Complete the check in the sign-in window and choose **Verify and retry this song** for one retry. Enter stays in the sign-in form. Windows runs sign-in separately to protect the library if the browser crashes.
- **Spotify scans** avoid repeated rescans when the reported playlist count differs from the available tracks.
- **CSV imports** support semicolon separators and preserve text such as leading zeros and the artist name NA.
- **USB folder sync** verifies replacement audio before overwriting an existing file. Playlist files also use staged writes.
- **Windows startup** initializes accessibility support before the first window opens to avoid a Qt exception.

</details>

<details>
<summary>Changes in v1.7.15</summary>

- **Album art on iPod video and classic** now syncs through the iPod artwork database. CSVMusic generates thumbnails from embedded MP3 and M4A covers and checks that it can read them back before copying them to the player.
- **Existing playlists** synced by v1.7.14 may show as changed once. Sync them again to add artwork. Tracks that already contain a cover can keep their existing audio.
- **Force Download** for low-confidence matches defaults to on. A saved preference to leave it off is respected.

For a fifth-generation iPod, select **iPod compatibility mode → iPod video (5th / 5.5)**. Keep **Embed album artwork** enabled for new downloads. Back up your player first and try a small playlist. Classic iPod sync is experimental. Use the Mac that normally syncs a Mac-formatted iPod.

</details>

<details>
<summary>Changes in v1.7.14</summary>


- **iPod compatibility mode** adds model presets for cover size and adjustable MP3 bitrate. For iPod video (5th or 5.5 generation), try 200×200 artwork and 192 kbps MP3. Export a fresh track to apply the settings.
- **Artwork** trims matching black or white borders in compatibility mode. Library and sync previews work even when artwork export is off.
- **Playlist sync** detects re-encoded files even when the track list stays the same. Older classic iPod and USB playlists may appear changed once. Sync only the playlists you want to update.
- **Match review** lets you review suggested replacements and keeps uncertain recording versions available for manual review.

Classic iPod sync is experimental. Back up your device and test a small playlist first. Windows classic iPod sync requires WSL with Ubuntu.

</details>

<details>
<summary>Changes in v1.7.13</summary>

This release includes the new scan fixes and the major changes from v1.7.11 and v1.7.12.

- **Spotify scanning:** Try public-page, embed, and browser capture independently. Added browser timeouts, clearer failure summaries, and protection against late responses from cancelled scans. Incomplete rescans retain existing songs and saved alternatives until a complete scan confirms removals.
- **Downloads:** Updated yt-dlp to **2026.11.23**, removed search initialization from direct YouTube downloads, and improved certificate/proxy and player-challenge errors. Unscanned playlists now prompt for a scan instead of incorrectly saying everything is downloaded.
- **YouTube accounts:** Added **Reconnect / refresh YouTube session** and clearer checks distinguishing account sign-in from access to individual videos.
- **Artwork and metadata:** Improved large Spotify playlist capture and custom playlist covers, prevented playlist art from replacing song artwork, and improved existing-file matching and release-year metadata.
- **Library controls:** Added playlist search, a compact download time estimate, and a Download-button cue for missing songs. Playlists needing attention stay above complete playlists, ordered within each group by recent addition or successful download.
- **Download settings:** Reorganized the settings, added optional playlist cover export as `icon.png`, and added a song-count limit prompt for Liked Songs. Includes multi-playlist CSV import and playlist regeneration without redownloading audio.
- **Update checks:** Check on every startup; failed checks no longer count as successful checks.
- **Headless and packaging:** Included the Docker/headless workflow, disabled UPX, verified downloaded yt-dlp binaries against upstream checksums, and added release checksums. Dependency downloads now avoid expired cached links.

**Known limitations:** macOS 12 or newer is required. Big Sur support and the reported Defender detection remain unresolved; packaging changes do not establish that an antivirus detection is a false positive. The exact playlist from issue #107 has not been provided for live reproduction.

</details>

<details>
<summary>Combined changes in v1.7.11 and v1.7.12</summary>

Combined changes from **v1.7.11 and v1.7.12**:

- **Downloads:** Updated yt-dlp to **2026.11.23** and fixed direct YouTube selections depending on search initialization. Improved certificate/proxy and player-challenge errors, and stop repeated batch retries after certificate failures.
- **YouTube account:** Added **Reconnect / refresh YouTube session** and clearer checks that distinguish signing in from access to a particular video.
- **Spotify scanning and artwork:** Improved large-playlist capture, fixed custom playlist cover selection, and prevented playlist covers from appearing as individual song artwork.
- **Library navigation:** Added playlist search and keep playlists needing attention above complete playlists. Within those groups, sort by the most recent addition or successful download.
- **Download controls:** Added a compact estimated-time display and a flashing Download button for missing tracks. Reorganized settings, added optional playlist cover export as `icon.png`, and prompt for a song-count limit when adding Liked Songs.
- **Files and metadata:** Improved existing-file matching, playlist regeneration without redownloading audio, release-year metadata, multi-playlist CSV imports, and audio compatibility controls.
- **Updates:** Check for updates on every startup; failed checks no longer count as successful checks.
- **Headless use:** Included the Docker/headless workflow and its validation fixes.
- **Release packaging:** Disabled UPX, verify downloaded yt-dlp binaries against upstream checksums, and publish `SHA256SUMS.txt`. These changes do not establish that an antivirus detection is a false positive.

**Known limitations:** macOS 12 or newer is required. Big Sur support and the reported Defender detection remain unresolved.

</details>

<details>
<summary>What's New In 1.7.10</summary>

- Updated bundled yt-dlp to **2026.10.26** for current YouTube compatibility.
- Automatically retry a signed-in media download once without cookies when YouTube returns HTTP 403. Saved account settings remain enabled; the fallback may not provide Premium formats.
- Display recovery progress in Download Activity and the download log without an extra popup.
- Distinguish rate limits, media access denial, bot verification, account restrictions, and player-challenge failures with actionable errors. A plain HTTP 403 no longer triggers generic throttling mode.
- Preserve age/login restrictions and report the actual error if the public retry also fails. Large-batch pacing is now described as a precaution rather than a detected rate limit.

</details>

<details>
<summary>What's New In 1.7.9</summary>

- Fixed localized Spotify album and playlist links, including `/intl-es/` URLs (#86).
- Prevented unrelated recommendations and numeric song titles from being captured as playlist rows (#85).
- Recognize existing accented filenames across equivalent Unicode encodings during library rescans. This addresses a reproduced missing-file case related to #84; the original download failure remains unconfirmed.
- Age-restricted downloads now explain how to enable cookies in **Settings → YouTube Account**, save, and retry. If cookies are already enabled, the error suggests reconnecting and checking account eligibility. The batch continues with the next song.
- Added optional YouTube account sign-in, connection checks, and browser/manual-cookie fallbacks. Selected sessions remain enabled throughout downloads.
- Added YouTube source-quality indicators, clearer iPod MP3 encoding controls, a playlist-folder shortcut, and a scrollable rescan summary.
- Corrected JavaScript runtime arguments passed to yt-dlp.

</details>

<details>
<summary>What's New In 1.7.8</summary>

- #77: Apple Music imports now follow the public catalog's pagination when the page stops at 300 tracks. If pagination fails, the partial-import warning remains. No account login is required.
- #78: Rescans preserve filename numbering and audio-processing metadata. Older numbered files can be recovered when the filename match is unambiguous.
- #80: Downloads request full-size Spotify album artwork instead of embedding the tiny playlist-row thumbnail; the original URL remains a fallback. Existing audio files are not automatically retagged.
- #81: **Scan Unscanned** scans only playlists without a completed scan timestamp.
- #83: Settings → Advanced now exposes optional browser cookies and Netscape cookies files directly in Library Mode. Cookies are off by default, can contain account credentials, and do not guarantee protection from rate limits.
- Restored installed Comic Sans as the default body font, with bundled Comic Neue as the fallback on systems without it.
- #76/#82: macOS builds use an explicit native architecture and Monterey-compatible Qt 6.8.3. Release checks now extract the final ZIP, verify its signature, and exercise Qt/WebEngine startup. These changes still need native Apple Silicon/Intel build verification and a Monterey test; the ARM startup report is not yet confirmed resolved. The bundled media tools and experimental iPod helper also require verification on Monterey.

</details>

<details>
<summary>What's New In 1.7.7</summary>

## iPod compatibility mode

Enable **iPod compatibility mode** in either desktop settings screen, then select a model. Keep **Embed album artwork** on for color models. Choosing a model suggests an MP3 constant bitrate. You can still select VBR or another rate. AAC settings stay unchanged. Use MP3 for broad compatibility, especially with early firmware. These are export presets and do not add device sync support.

| Model | Square JPEG side (pixels) | Suggested MP3 kbps |
| --- | ---: | ---: |
| Monochrome iPod 1–4, mini, shuffle | No art | 192 |
| photo / color | 140 | 192 |
| video 5 / 5.5 | 200 | 192 |
| classic 6 / 7 | 320 | 256 |
| nano 1–2 | 100 | 192 |
| nano 3 | 320 | 192 |
| nano 4–5 | 240 | 192 |
| nano 6 | 240 | 192 |
| nano 7 | 320 | 256 |
| touch | 600 | 256 |

The targets through nano 5 and classic use the largest square cover entries in [libgpod’s artwork tables](https://github.com/fadingred/libgpod/blob/master/src/itdb_device.c#L404-L562). Those entries describe device thumbnails. Sync software can generate several sizes from one embedded image. The nano 6, nano 7 and touch settings are practical estimates. Apple does not specify a mandatory embedded JPEG size in the audio specs below.

The recommended bitrates balance file size and quality. Published MP3 ranges vary at the low end. Examples include 32–320 kbps for [mini](https://support.apple.com/en-by/112317) and [color](https://savagetaylor.com/til/47.html), 16–320 for [video](https://savagetaylor.com/til/41.html), [nano 2](https://support.apple.com/en-ca/112309) and [classic 120 GB](https://support.apple.com/en-me/112321), and 8–320 for [late classic](https://support.apple.com/en-bh/112601), [nano 7](https://support.apple.com/en-ae/112039), [shuffle 4](https://support.apple.com/en-mo/112422) and [touch 5](https://support.apple.com/en-us/112021). These examples also support MP3 VBR. Other generations in a group share a preset without assuming identical limits.

Compatibility mode trims matching near-black or near-white bars before center cropping. This may crop intentional frames. Re-export one affected track and sync it again to refresh the device thumbnail. Existing files and device caches are unchanged by switching models.

## Syncing a revised playlist

After re-exporting a playlist, open Sync and let the audio check finish. For classic iPods and CSVMusic USB playlists, **CHANGED** includes changes to the exported bytes, even with the same titles, track order and file sizes. The check compares local files with the last synced fingerprints. Older playlists without fingerprints need one sync to establish them. Settings alone do not re-encode existing audio. Source builds need the updated ipod-sync helper.

The library and sync screens display the playlist image or a track cover when available. These previews work independently of embedding artwork and saving icon.png. On the device tab they show the matching library preview, not an image read back from the device.

## Library downloads, matching, and portable-player sync

- Added an optional numbered filename prefix (`01-`, `02-`, and so on), disabled by default, with matching M3U/M3U8 paths.
- Added **Download All**, which processes only missing tracks across the library and clearly identifies the playlists contributing work.
- Existing downloads are reprocessed when enabled equalizer settings change, while replacing a selected alternative removes the superseded local file.
- Improved YouTube Music matching for official translated titles with compatible durations and version markers.
- Fixed low-contrast alternative results on Linux and macOS desktop themes.
- Portable-player sync now checks playlist counts, order, and stable track identities; new or changed playlists are prioritized and selected by default.
- Fixed older iPod syncs falsely marking every playlist as changed, while preserving verification for explicitly selected alternatives.
- Reused iPod tracks now receive stable CSV Music identity metadata, playlist order is preserved, and helper processes remain hidden on Windows.
- Improved sync progress, selection locking, missing-helper guidance, and the download activity layout.

</details>

[Older updates and downloads](https://github.com/angall1/CSVMusic/releases)

---

# How It Works

1. Open the app. Library Mode is the default interface.
2. Paste a supported public playlist or album link, or click **Add CSV...** for a compatible CSV export.
3. Scan the added playlist, review any warnings or low-confidence matches, and select it.
4. Click **Download**, confirm the output settings, then click **Start Download**.

## Library Mode

Library Mode keeps multiple public Spotify, Apple Music, YouTube Music, and YouTube playlists in one persistent local catalog:

1. Paste a public playlist or album URL into **Add to library**, then click the green add button. Repeat for additional playlists; duplicate links are ignored.
2. Use **Rescan All** or the refresh button beside one playlist. Spotify uses the public-page scanner; other supported sources load public metadata directly.
3. Select a playlist and review its song states. Yellow entries need review; red entries still need downloading.
4. Click **Download**, configure the shared output folder and format, then click **Start Download**.
5. Use **Sync** if you want to copy selected completed playlists to a supported portable player.

Settings → Advanced includes **Force L/R stereo** for MP3 downloads. It is off by default, preserving LAME’s automatic joint stereo. Enable it for a specific compatibility need or preference; it does not guarantee better quality and does not re-encode existing files. The saved choice also applies to downloads in the legacy window.

After a failed first download, rescanning recognizes a readable matching local audio file and clears the old failure. Explicit replacement requests remain queued. For a song with an existing file and a saved error or replacement request, choose **Use existing file / cancel replacement** to accept that file. This preserves your selected YouTube match for future downloads.

Release years are imported when provided by the source and written to MP3, M4A, and Opus tags. Rescans preserve an already known year when the source omits it. Unknown years remain blank; upload dates are not used as release dates. To update existing files, rescan and redownload the affected tracks.

CSV files can contain multiple named playlists. **Add CSV** creates a separate library entry for each playlist; downloads and M3U files stay in separate playlist folders. Re-importing refreshes the same entries, and rescanning one entry reads only its named playlist. Tracks are not deduplicated across playlists.

**Settings → Advanced → Disable AAC perceptual noise substitution (PNS)** is off by default. Enable it for M4A compatibility with older players: new downloads are re-encoded at 256 kbps / 44.1 kHz. Existing files require an explicit redownload. M4A downloads are staged so a failed conversion leaves the previous file intact.

With playlist writing enabled, **Download** rebuilds M3U8/M3U files even when no audio needs downloading. Complete rescans refresh their order and membership. Missing audio is omitted, and existing numbered filenames are preserved.

Signed-in YouTube requests that report an unavailable format can retry once without cookies, with a visible notice. Saved account settings stay enabled; account-only/Premium formats may be unavailable on the public retry. Login restrictions and rate-limit errors do not trigger this fallback.

The library is saved locally as `library.json` in CSVMusic's settings folder by default. **Save As...** can create a portable library file. Rescanning preserves track selections and manual YouTube corrections while reporting added and removed tracks.

For standalone development testing, launch only the Library Mode window with:

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m csvmusic.library_mode_ui
```

macOS or Linux:

```bash
./.venv/bin/python -m csvmusic.library_mode_ui
```

To fix a wrong download, select the track, click **Set YouTube Match...**, and paste the correct YouTube or YouTube Music video URL. That track is queued for replacement, and the replacement flag clears after a successful download. **Toggle Redownload** can also replace a track while retaining automatic matching.

CSV import is a standalone import method and can be used at any time. It is also useful when a service link is private, unsupported, incomplete, or cannot expose every track:

1. Click **Choose...** next to **Source**.
2. Select **CSV File**.
3. Use the TuneMyMusic link in that window if you need to create a CSV:
   - Choose the original music service as the source.
   - Paste the same playlist link, or connect the service if TuneMyMusic asks.
   - Export to file as a **CSV file**.
4. Load the CSV, choose an output folder, and click **Start**.

If a song cannot be matched confidently:
- It will show up highlighted in yellow.
- Click **Alternatives** to pick a better result.
- Use **Listen** to preview a candidate in your browser.

---

# What You Get

- Audio files with:
  - Correct artist/title
  - Album info
  - Embedded artwork
- Optional playlist files:
  - `.m3u`
  - `.m3u8`

Everything is ready to drop into iTunes, a phone, an MP3 player, or a local music library.

---

# Important Notes

- Keep all files in the extracted folder together.
- The packaged app includes:
  - `ffmpeg`
  - `yt-dlp`
  - `yt-dlp-ejs`
  - Deno
- Some antivirus software may flag bundled download/processing tools. These are usually false positives.
- Your CSV stays local. Direct links are fetched only to read public playlist or album metadata.
- YouTube Music / YouTube is contacted to search and download audio.
- Cookies are optional, but may help with age-restricted or sign-in-only videos.
- Current YouTube extraction requires a supported JavaScript runtime. Packaged releases include Deno and the needed `yt-dlp` extras; source installs should use `pip install -e .` and provide Deno 2.3+ or Node 22+.
- Private playlists or pages that hide track data may not import directly. If that happens, export a CSV from TuneMyMusic and load that instead.
- Spotify's public website can change without notice. Library Mode uses an experimental browser-based scanner for public playlists; review any incomplete-scan warning before downloading. TuneMyMusic CSV import remains available as an independent import method.

---

# Supported Sources

Direct link import supports public playlist or album pages from:
- Spotify
- Apple Music
- YouTube Music
- YouTube playlists
- SoundCloud sets
- Deezer
- Amazon Music, when the page exposes public track data

CSV import supports any service TuneMyMusic can export, including most other music platforms.

### Spotify Web API metadata test

An experimental metadata-only importer is available for testing Spotify Web API access. It retrieves playlist and track metadata and prints the normalized result as JSON. It does not save the access token.

For the guided graphical test, run:

```powershell
.\.venv\Scripts\python.exe -m csvmusic.spotify_api_test_ui
```

The graphical test is a four-page wizard:

1. Configure the Spotify Developer Dashboard, copy the callback URL, and check the callback port.
2. Enter the public Client ID, sign in with Spotify, and verify API access.
3. Search and sort your playlists, then select any number with checkboxes or **Check All**. Nothing is selected by default.
4. Load the selected playlists and click each playlist to expand its returned tracks.

Authentication uses Authorization Code with PKCE and never requires the Client Secret. The command-line procedure below remains available for troubleshooting.

Spotify currently exposes playlist items through Web API only when the signed-in user owns or collaborates on that playlist. Followed public playlists still appear in the user's playlist list, so the wizard automatically falls back to Spotify's public page metadata when Web API returns this access restriction. Fallback playlists are labeled in the results and may be partial when Spotify's public page does not expose every track.

An additional unsigned-browser experiment can render and scroll a public playlist without Spotify credentials:

```powershell
.\.venv\Scripts\python.exe -m csvmusic.spotify_public_scrape_ui
```

It uses a temporary, non-persistent browser profile and captures only track rows Spotify renders publicly. Spotify may display a sign-in wall or stop exposing additional rows, so this does not guarantee a complete playlist.

#### One-time Spotify setup

1. Sign in to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard). Spotify currently requires a Premium account for Development Mode apps.
2. Select **Create app**. A suggested name is `CSVMusic Local Test`.
3. Enter `CSVMusic playlist metadata test` as the description.
4. Add `http://127.0.0.1:3000/callback` as the redirect URI. The current command-line test does not receive this callback, but registering it prepares the app for the planned desktop PKCE login.
5. In **Which API/SDKs are you planning to use?**, check **Web API** only. Leave **Web Playback SDK**, **Ads API**, **Android**, and **iOS** unchecked. CSVMusic only needs Web API access to request playlist and track metadata; it does not use Spotify playback, advertising, or mobile SDKs.
6. Accept Spotify's terms and create the app. Spotify's official [app setup documentation](https://developer.spotify.com/documentation/web-api/concepts/apps) explains each field.
7. Keep the app's **Client Secret** private. Do not add it to this repository, settings, or a packaged EXE. The eventual desktop integration will use [Authorization Code with PKCE](https://developer.spotify.com/documentation/web-api/tutorials/code-pkce-flow), which requires only the public Client ID in the application.

#### Get a temporary token for this test

1. Open Spotify's [Get Playlist Items reference](https://developer.spotify.com/documentation/web-api/reference/get-playlists-items).
2. Sign in and use its **Try it** authorization control to create a user access token. If testing a private playlist, authorize `playlist-read-private`.
3. Copy only the generated access-token value. Do not paste the 32-character **Client ID** from the app settings: it identifies your app but cannot authorize an API request. Never paste the **Client Secret**. Spotify access tokens normally expire after one hour; see Spotify's [access-token documentation](https://developer.spotify.com/documentation/web-api/concepts/access-token).
4. In PowerShell, from the CSVMusic repository, set the token for the current terminal and run the importer:

```powershell
$env:SPOTIFY_ACCESS_TOKEN = "your-access-token"
.\.venv\Scripts\python.exe -m csvmusic.fetch_spotify_api "https://open.spotify.com/playlist/PLAYLIST_ID"
```

Replace `PLAYLIST_ID` with the playlist link or paste the complete Spotify playlist URL between the quotes. Under Spotify's current Development Mode rules, the signed-in user must own or collaborate on the playlist. A `401` means the token is missing or expired; a `403` generally means the user or app cannot access that playlist.

Remove the token from the terminal when finished:

```powershell
Remove-Item Env:SPOTIFY_ACCESS_TOKEN
```


## Advanced metadata for offline DJ apps

Turn on **Advanced metadata** in the audio settings before exporting. It defaults to off. New MP3, M4A and Opus files carry their own tags, so a player can read them offline. Existing files stay unchanged. Players differ in which custom tags they display.

CSVMusic looks up public Spotify track metadata using the track ID. If genre is missing, it sends the artist and title to Apple's iTunes Search API. It checks the recording title, artist and duration or album before accepting a genre. Lookups take extra time. Missing fields stay blank when a catalog is unavailable.

| Group | Fields when supplied |
| --- | --- |
| Credits | Title, genre, artists, primary artist, separate artist names, album artist, composer, label, copyright |
| Release | Album, album type, release date and precision, disc, track number, original album track number, total tracks, reference duration in milliseconds |
| Catalog | Spotify track ID and URI, artist IDs, album ID, ISRC, UPC, EAN |
| Playlist | Name, Spotify playlist ID, position and date added |
| DJ | Tempo, rounded BPM, numeric key and mode, musical key, time signature, loudness, energy, danceability, valence, acousticness, instrumentalness, liveness and speechiness |

Public Spotify pages typically omit audio features. Import a CSV with columns such as Tempo, Key, Mode, Energy and Danceability to include those values. Imported tempo and musical key take priority over local estimates. Numeric key and mode use Spotify notation, so key 9 with mode 0 becomes Am. Tempo retains the decimal value alongside the standard rounded BPM tag.

For faster exports, enable **Skip online metadata lookups**. This keeps imported fields and local analysis and skips extra Spotify and Apple catalog requests. Audio acquisition and artwork settings are separate.

Advanced metadata uses FFmpeg and NumPy to inspect up to 30 seconds around the middle of the file. It skips clips shorter than eight seconds. It estimates tempo (roughly 65–180 BPM), key, mode, Camelot code, beat regularity, bass power fraction (30–200 Hz), brightness (spectral centroid), sample RMS level and the range between the 10th and 90th percentile of frame levels. These describe a mono sample at 11,025 Hz. Sample level is not whole-track LUFS. Weak or ambiguous beat and key estimates can be missing. Songs with changing tempo or key can yield misleading results.

Library CSV exports include available imported fields and the measurements saved after successful exports. Skipped-track CSV files keep those fields for retries. Command-line users can pass `--advanced-metadata` to `python -m csvmusic.download_csv` or use `--offline-metadata` to skip extra catalog requests.

Custom fields use uppercase names with underscores such as SPOTIFY_TRACK_ID, DURATION_MS and TIME_SIGNATURE. They are ID3 user text frames in MP3, iTunes freeform fields in M4A, and Vorbis comments in Opus. Artwork has its own setting.
