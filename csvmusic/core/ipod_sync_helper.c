#include <glib.h>
#include <glib-object.h>
#ifdef IPOD_INTEL_RUNTIME
/* The pinned Intel runtime ships the dylib without development headers. */
typedef struct _GdkPixbuf GdkPixbuf;
typedef enum { GDK_COLORSPACE_RGB } GdkColorspace;
extern GdkPixbuf *gdk_pixbuf_new_from_bytes(GBytes *, GdkColorspace, gboolean, int, int, int, int);
#else
#include <gdk-pixbuf/gdk-pixbuf.h>
#endif
#include <glib/gstdio.h>
#include <gpod/itdb.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static void print_error(const char *context, GError *error)
{
	fprintf(stderr, "%s: %s\n", context, error && error->message ? error->message : "unknown error");
	if (error) {
		g_error_free(error);
	}
}

static gint compare_playlist_names(gconstpointer left, gconstpointer right)
{
	const Itdb_Playlist *a = left;
	const Itdb_Playlist *b = right;
	return g_utf8_collate(a && a->name ? a->name : "", b && b->name ? b->name : "");
}

static void sort_playlists_alphabetically(Itdb_iTunesDB *db)
{
	Itdb_Playlist *master = itdb_playlist_mpl(db);
	if (master) {
		db->playlists = g_list_remove(db->playlists, master);
	}
	db->playlists = g_list_sort(db->playlists, compare_playlist_names);
	if (master) {
		db->playlists = g_list_prepend(db->playlists, master);
	}
}

static const char *media_version(const char *comment)
{
	return comment + (g_str_has_prefix(comment, "CSVMusic:art1:") ? strlen("CSVMusic:art1:") : strlen("CSVMusic:"));
}

static gboolean attach_cover(Itdb_Track *track, const char *path)
{
	gchar *pixels = NULL;
	gsize size = 0;
	if (!g_file_get_contents(path, &pixels, &size, NULL) || size != 320 * 320 * 3) {
		g_free(pixels);
		return FALSE;
	}
	GBytes *bytes = g_bytes_new_take(pixels, size);
	GdkPixbuf *image = gdk_pixbuf_new_from_bytes(bytes, GDK_COLORSPACE_RGB, FALSE, 8, 320, 320, 320 * 3);
	g_bytes_unref(bytes);
	if (!image)
		return FALSE;
	gboolean ok = itdb_track_set_thumbnails_from_pixbuf(track, image);
	g_object_unref(image);
	return ok;
}

static Itdb_Track *find_track(Itdb_iTunesDB *db, const char *title, const char *artist, const char *version, GHashTable *previous)
{
	Itdb_Track *replaceable = NULL;
	for (GList *node = db->tracks; node; node = node->next) {
		Itdb_Track *track = node->data;
		if (!track->comment || !g_str_has_prefix(track->comment, "CSVMusic:"))
			continue;
		if (strcmp(media_version(track->comment), version) == 0)
			return track;
		if (!g_hash_table_contains(previous, track))
			continue;
		if (g_ascii_strcasecmp(track->title ? track->title : "", title) != 0 ||
			g_ascii_strcasecmp(track->artist ? track->artist : "", artist) != 0)
			continue;
		/* The destination playlist has already been detached. Preserve any
		   encoding still referenced by a different playlist. */
		gboolean shared = FALSE;
		for (GList *item = db->playlists; item; item = item->next) {
			Itdb_Playlist *other = item->data;
			if (other != itdb_playlist_mpl(db) && g_list_find(other->members, track)) {
				shared = TRUE;
				break;
			}
		}
		if (!shared)
			replaceable = track;
	}
	return replaceable;
}

static int inspect_ipod(const char *mountpoint)
{
	GError *error = NULL;
	Itdb_iTunesDB *db = itdb_parse(mountpoint, &error);
	if (!db) {
		print_error("Could not read the iPod database", error);
		return 2;
	}
	printf("TRACKS\t%u\n", g_list_length(db->tracks));
	for (GList *node = db->playlists; node; node = node->next) {
		Itdb_Playlist *playlist = node->data;
		printf("PLAYLIST\t%s\t%u\n", playlist->name ? playlist->name : "", g_list_length(playlist->members));
		for (GList *member_node = playlist->members; member_node; member_node = member_node->next) {
			Itdb_Track *track = member_node->data;
			if (track->comment && g_str_has_prefix(track->comment, "CSVMusic:")) {
				printf("PLAYLIST_TRACK\t%s\t%s%s\n", playlist->name ? playlist->name : "",
					media_version(track->comment), g_str_has_prefix(track->comment, "CSVMusic:art1:") ? "" : ":pre-art");
			} else {
				printf("PLAYLIST_TRACK\t%s\ttext:%s|%s\n", playlist->name ? playlist->name : "",
					track->artist ? track->artist : "", track->title ? track->title : "");
			}
		}
	}
	itdb_free(db);
	return 0;
}

static int find_tracks(const char *mountpoint, const char *query)
{
	GError *error = NULL;
	Itdb_iTunesDB *db = itdb_parse(mountpoint, &error);
	if (!db) {
		print_error("Could not read the iPod database", error);
		return 2;
	}
	gchar *needle = g_utf8_strdown(query, -1);
	for (GList *node = db->tracks; node; node = node->next) {
		Itdb_Track *track = node->data;
		gchar *title = g_utf8_strdown(track->title ? track->title : "", -1);
		if (strstr(title, needle)) {
			printf("TRACK_DETAIL\t%s\t%s\t%u\t%d\t%s\t%s\n",
				track->title ? track->title : "", track->artist ? track->artist : "", track->size,
				track->tracklen, track->comment ? track->comment : "", track->ipod_path ? track->ipod_path : "");
			for (GList *playlist_node = db->playlists; playlist_node; playlist_node = playlist_node->next) {
				Itdb_Playlist *playlist = playlist_node->data;
				if (g_list_find(playlist->members, track)) {
					printf("MEMBER_OF\t%s\n", playlist->name ? playlist->name : "");
				}
			}
		}
		g_free(title);
	}
	g_free(needle);
	itdb_free(db);
	return 0;
}

static int delete_playlist(const char *mountpoint, const char *playlist_name)
{
	GError *error = NULL;
	Itdb_iTunesDB *db = itdb_parse(mountpoint, &error);
	if (!db) {
		print_error("Could not read the iPod database", error);
		return 2;
	}
	Itdb_Playlist *playlist = itdb_playlist_by_name(db, (gchar *)playlist_name);
	if (!playlist || playlist == itdb_playlist_mpl(db)) {
		fprintf(stderr, "Playlist not found or cannot be deleted: %s\n", playlist_name);
		itdb_free(db);
		return 3;
	}
	itdb_playlist_remove(playlist);
	if (!itdb_write(db, &error)) {
		print_error("Could not write the iPod database", error);
		itdb_free(db);
		return 4;
	}
	printf("DELETED\t%s\n", playlist_name);
	itdb_free(db);
	return 0;
}

static int sync_playlist(const char *mountpoint, const char *playlist_name, gboolean with_art, gboolean video)
{
	GError *error = NULL;
	Itdb_iTunesDB *db = itdb_parse(mountpoint, &error);
	if (!db) {
		print_error("Could not read the iPod database", error);
		return 2;
	}
	Itdb_Playlist *playlist = NULL;
	const Itdb_IpodInfo *model = itdb_device_get_ipod_info(db->device);
	if (video && (!model || model->ipod_generation == ITDB_IPOD_GENERATION_UNKNOWN)
			&& !itdb_device_supports_artwork(db->device)) {
		/* Only the temporary staging tree gets this fallback model. */
		itdb_device_set_sysinfo(db->device, "ModelNumStr", "MA002");
	}
	gboolean supports_art = itdb_device_supports_artwork(db->device);
	if (video && !supports_art) {
		fprintf(stderr, "Device does not report iPod video artwork support. Check the iPod model.\n");
		itdb_free(db);
		return 2;
	}
	GArray *covers = g_array_new(FALSE, FALSE, sizeof(guint));
	GHashTable *previous = g_hash_table_new(g_direct_hash, g_direct_equal);
	while ((playlist = itdb_playlist_by_name(db, (gchar *)playlist_name)) != NULL && playlist != itdb_playlist_mpl(db)) {
		for (GList *member = playlist->members; member; member = member->next)
			g_hash_table_add(previous, member->data);
		itdb_playlist_remove(playlist);
	}
	playlist = itdb_playlist_new(playlist_name, FALSE);
	itdb_playlist_add(db, playlist, -1);

	char *line = NULL;
	size_t capacity = 0;
	unsigned int added = 0;
	unsigned int reused = 0;
	unsigned int failed = 0;
	while (getline(&line, &capacity, stdin) != -1) {
		g_strchomp(line);
		if (!line[0]) {
			continue;
		}
		gchar **field = g_strsplit(line, "\t", with_art ? 11 : 10);
		if (g_strv_length(field) < (with_art ? 11 : 10)) {
			fprintf(stderr, "Invalid manifest row\n");
			failed++;
			g_strfreev(field);
			continue;
		}
		const char *version = field[with_art ? 10 : 9];
		const char *prefix = with_art ? "CSVMusic:art1:" : "CSVMusic:";
		Itdb_Track *track = find_track(db, field[1], field[2], version, previous);
		if (track) {
			guint32 source_size = (guint32)g_ascii_strtoull(field[6], NULL, 10);
			gchar *identity = g_strconcat(prefix, version, NULL);
			gboolean known_different = track->comment && g_str_has_prefix(track->comment, "CSVMusic:") && strcmp(media_version(track->comment), version) != 0;
			if (track->size != source_size || known_different) {
				gchar *destination = itdb_filename_on_ipod(track);
				if (!destination || !itdb_cp(field[0], destination, &error)) {
					print_error(field[0], error);
					error = NULL;
					g_free(destination);
					g_free(identity);
					failed++;
					g_strfreev(field);
					continue;
				}
				g_free(destination);
				g_free(track->title);
				g_free(track->artist);
				g_free(track->album);
				g_free(track->comment);
				track->title = g_strdup(field[1]);
				track->artist = g_strdup(field[2]);
				track->album = g_strdup(field[3]);
				track->comment = identity;
				track->track_nr = atoi(field[4]);
				track->tracklen = atoi(field[5]);
				track->size = source_size;
				track->bitrate = atoi(field[7]);
				track->samplerate = (guint16)atoi(field[8]);
				track->time_modified = time(NULL);
				added++;
				printf("REPLACED\t%s\t%s\n", track->artist, track->title);
			} else {
				g_free(track->comment);
				track->comment = identity;
				track->time_modified = time(NULL);
				reused++;
			}
		} else {
			track = itdb_track_new();
			track->title = g_strdup(field[1]);
			track->artist = g_strdup(field[2]);
			track->album = g_strdup(field[3]);
			track->comment = g_strconcat(prefix, version, NULL);
			track->filetype = g_strdup("MP3 audio file");
			track->track_nr = atoi(field[4]);
			track->tracklen = atoi(field[5]);
			track->size = (guint32)g_ascii_strtoull(field[6], NULL, 10);
			track->bitrate = atoi(field[7]);
			track->samplerate = (guint16)atoi(field[8]);
			track->mediatype = ITDB_MEDIATYPE_AUDIO;
			track->time_added = time(NULL);
			track->time_modified = time(NULL);
			itdb_track_add(db, track, -1);
			itdb_playlist_add_track(itdb_playlist_mpl(db), track, -1);
			if (!itdb_cp_track_to_ipod(track, field[0], &error)) {
				print_error(field[0], error);
				error = NULL;
				itdb_track_remove(track);
				failed++;
				g_strfreev(field);
				continue;
			}
			added++;
		}
		if (with_art && supports_art && strcmp(field[9], "-") != 0) {
			if (!attach_cover(track, field[9])) {
				fprintf(stderr, "Could not attach iPod album artwork.\n");
				failed++;
			}
			guint position = added + reused - 1;
			g_array_append_val(covers, position);
		}
		itdb_playlist_add_track(playlist, track, -1);
		printf("TRACK\t%s\t%s\n", track->artist ? track->artist : "", track->title ? track->title : "");
		g_strfreev(field);
	}
	free(line);
	g_hash_table_destroy(previous);

	if (failed) {
		fprintf(stderr, "Aborting database write because %u track(s) failed\n", failed);
		g_array_free(covers, TRUE);
		itdb_free(db);
		return 3;
	}
	sort_playlists_alphabetically(db);
	if (!itdb_write(db, &error)) {
		print_error("Could not write the iPod database", error);
		g_array_free(covers, TRUE);
		itdb_free(db);
		return 4;
	}
	/* itdb_write can succeed even if the ArtworkDB writer failed. */
	if (covers->len) {
		Itdb_iTunesDB *check = itdb_parse(mountpoint, &error);
		Itdb_Playlist *saved = check ? itdb_playlist_by_name(check, (gchar *)playlist_name) : NULL;
		guint row = 0, index = 0;
		for (GList *node = saved ? saved->members : NULL; node && index < covers->len; node = node->next, row++) {
			if (row != g_array_index(covers, guint, index))
				continue;
			gpointer thumb = itdb_track_get_thumbnail(node->data, -1, -1);
			if (!thumb)
				break;
			g_object_unref(thumb);
			index++;
		}
		if (check)
			itdb_free(check);
		if (index != covers->len) {
			print_error("Could not read back the staged iPod artwork", error);
			g_array_free(covers, TRUE);
			itdb_free(db);
			return 5;
		}
		printf("ARTWORK_WRITTEN\t%u\n", index);
	}
	g_array_free(covers, TRUE);
	printf("COMPLETE\t%s\t%u\t%u\t%u\n", playlist_name, added, reused, g_list_length(playlist->members));
	itdb_free(db);
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 3 && strcmp(argv[1], "inspect") == 0) {
		return inspect_ipod(argv[2]);
	}
	if (argc == 4 && (strcmp(argv[1], "sync") == 0 || strcmp(argv[1], "sync-versioned") == 0)) {
		return sync_playlist(argv[2], argv[3], FALSE, FALSE);
	}
	if (argc == 4 && (!strcmp(argv[1], "sync-art") || !strcmp(argv[1], "sync-art-video"))) {
		return sync_playlist(argv[2], argv[3], TRUE, !strcmp(argv[1], "sync-art-video"));
	}
	if (argc == 4 && strcmp(argv[1], "delete") == 0) {
		return delete_playlist(argv[2], argv[3]);
	}
	if (argc == 4 && strcmp(argv[1], "find") == 0) {
		return find_tracks(argv[2], argv[3]);
	}
	fprintf(stderr, "Usage: %s inspect MOUNTPOINT | sync MOUNTPOINT PLAYLIST < manifest.tsv | delete MOUNTPOINT PLAYLIST\n", argv[0]);
	return 1;
}
