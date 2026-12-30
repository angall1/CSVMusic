#!/usr/bin/env bash
# Intel Homebrew no longer ships bottles. Reuse the pinned runtime libraries
# from the last Intel release, but always compile the current helper source.
set -euo pipefail
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
root="resources/ipod/darwin-x86_64"
mkdir -p "$root"/{lib,bin,licenses} "$work/gpod"
curl -fsSL --retry 3 -o "$work/intel.zip" https://github.com/angall1/CSVMusic/releases/download/v1.7.13/CSVMusic-macos-intel.zip
echo "2762588594564f92dd1ba9477398204e2ffcb78836b40c228ac98fc09324d211  $work/intel.zip" | shasum -a 256 -c -
unzip -jo "$work/intel.zip" "CSVMusic.app/Contents/Frameworks/$root/lib/*.dylib" -d "$root/lib"
curl -fsSL --retry 3 -o "$work/src.tar.bz2" https://downloads.sourceforge.net/project/gtkpod/libgpod/libgpod-0.8/libgpod-0.8.3.tar.bz2
echo "638a7959d04e95f1e62abad02bd33702e4e8dfef98485ac7d9d50395c37e955d  $work/src.tar.bz2" | shasum -a 256 -c -
tar -xjf "$work/src.tar.bz2" -C "$work"
cp "$work/libgpod-0.8.3/src/itdb.h" "$work/gpod/"
cp "$work/libgpod-0.8.3/COPYING" "$root/licenses/libgpod-COPYING.txt"
# Restore relative library paths outside the previous PyInstaller app.
for lib in "$root"/lib/*.dylib; do
  chmod u+w "$lib"
  args=(-id "@rpath/$(basename "$lib")")
  while read -r dep; do
    name="$(basename "$dep")"
    if [[ -f "$root/lib/$name" && "$name" != "$(basename "$lib")" ]]; then
      args+=(-change "$dep" "@loader_path/$name")
    fi
  done < <(otool -L "$lib" | awk 'NR > 2 {print $1}')
  install_name_tool "${args[@]}" "$lib"
  codesign --force --sign - "$lib"
done
cc -DIPOD_INTEL_RUNTIME csvmusic/core/ipod_sync_helper.c -o "$root/bin/ipod-sync" -I"$work" \
  $(pkg-config --cflags glib-2.0) "$root/lib/libgpod.4.dylib" "$root/lib/libglib-2.0.0.dylib" \
  "$root/lib/libgdk_pixbuf-2.0.0.dylib" "$root/lib/libgobject-2.0.0.dylib" \
  -Wl,-rpath,@executable_path/../lib
{ "$root/bin/ipod-sync" 2>&1 || true; } | grep -q "Usage:"
