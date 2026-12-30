"""Exercise a bundled helper against a disposable iPod video database."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main(root: Path) -> None:
	helper = root / "bin" / "ipod-sync"
	library = next((root / "lib").glob("libgpod*.dylib" if sys.platform == "darwin" else "libgpod.so.*"))
	gpod = ctypes.CDLL(str(library))
	gpod.itdb_init_ipod.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p]
	gpod.itdb_init_ipod.restype = ctypes.c_int
	with tempfile.TemporaryDirectory() as temp:
		base = Path(temp)
		mount = base / "player"
		mount.mkdir()
		assert gpod.itdb_init_ipod(os.fsencode(mount), b"MA002", b"Test", None)
		song = base / "test.mp3"
		song.write_bytes(bytes(4096))
		cover = base / "cover.rgb"
		cover.write_bytes(bytes([230, 20, 20]) * 320 * 320)
		fields = [str(song), "Track", "Artist", "Album", "1", "1000", "4096", "192", "44100"]
		def sync(command, extra):
			row = "\t".join(fields + extra + ["auto:test"]) + "\n"
			return subprocess.check_output([helper, command, mount, "Mix"], input=row, text=True)
		sync("sync-versioned", [])
		for _ in range(2):
			output = sync("sync-art-video", [str(cover)])
			assert "ARTWORK_WRITTEN\t1" in output and "COMPLETE\tMix\t0\t1" in output, output
			art = mount / "iPod_Control" / "Artwork"
			assert (art / "ArtworkDB").stat().st_size
			for prefix in ("F1028_", "F1029_"):
				assert any(p.stat().st_size for p in art.glob(prefix + "*.ithmb")), list(art.iterdir())
		assert len(list((mount / "iPod_Control" / "Music").rglob("*.mp3"))) == 1


if __name__ == "__main__":
	main(Path(sys.argv[1]))
