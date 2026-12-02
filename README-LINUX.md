# MonoMusic on Linux

These startup notes apply to MonoMusic bundles built from this source checkout. The fork has not published release archives yet.

After building or downloading a MonoMusic release archive, extract it and open a terminal in the extracted `MonoMusic` folder, and run:

```bash
chmod +x MonoMusic yt-dlp
./MonoMusic
```

## Qt reports that the `xcb` platform plugin could not be initialized

MonoMusic uses Qt's graphical desktop integration. On Ubuntu 24.04, Zorin OS 18, and related Debian-based distributions, install the XCB cursor runtime and retry:

```bash
sudo apt update
sudo apt install libxcb-cursor0
```

If Qt lists another missing shared library, inspect the packaged XCB plugin with:

```bash
ldd _internal/PySide6/Qt/plugins/platforms/libqxcb.so | grep "not found"
```

The exact `_internal` path can vary between releases. If the command cannot find the plugin, locate it with:

```bash
find . -name libqxcb.so -print
```

When reporting a startup problem, include the terminal output plus:

```bash
uname -m
cat /etc/os-release
```
