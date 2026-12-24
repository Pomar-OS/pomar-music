[🇧🇷 Português](README.md) · 🇺🇸 English

# Pomar Music

Music player and library: albums with artwork, artists, songs, playlists and search, controlled from Control Center and media keys.

Part of **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, which brings the Mac way of working to any computer running Ubuntu 24.04, especially old Macs. Development happens in `pomar-os`; this repository is a copy synced on every release, for anyone who wants to study or reuse just this program. The interface is in Brazilian Portuguese (in Pomar OS this app is called **Música**).

![Music](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/musica.webp)

## What it does

- Recently Added, Artists, Albums and Songs; accent-insensitive search
- Playlists: create, rename, delete and remove tracks; Play Next
- Dragging files in copies them to Música/Artist/Album (the Music folder), with the artwork
- Embedded artwork (MP3, M4A, FLAC, Ogg) or cover.jpg; a fast library that only rereads what changed
- Shows up in Control Center and responds to the media keys (MPRIS)

## Shortcuts

| Shortcut | What it does |
|---|---|
| Space | play/pause |
| ⌘→ / ⌘← | next / previous |
| ⌘↑ / ⌘↓ | volume |
| ⌘N | new playlist |
| ⌘F | search |

## Use

The easiest way is to install the whole of Pomar OS: see the [install guide](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALL.en.md).

To study or run just this program on Ubuntu 24.04 with KDE Plasma 5, the code is in `src/` (with `src/comum/`, the library shared by the apps). Dependencies for each app are listed in step `75-macos.sh` of pomar-os.

The names shown on screen come from the brand package (`src/comum/marca.py`).

## Tests

The `teste_*.py` files run headless (`QT_QPA_PLATFORM=offscreen`) with fake data and services.

## License and authors

GPL-3.0. Created by **Alan Grossi** and **Claude** (Anthropic), 2026.

