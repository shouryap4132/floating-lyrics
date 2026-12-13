<div align="center">

<img src="lyrics.ico" alt="Floating Lyrics icon" width="96">

# Floating Lyrics

**Live Spotify lyrics on a frosted glass panel that floats over your desktop.**

[![Download](https://img.shields.io/github/v/release/shouryap4132/floating-lyrics?label=Download%20.exe&style=for-the-badge&color=961e2d)](https://github.com/shouryap4132/floating-lyrics/releases/latest/download/FloatingLyrics.exe)

![Windows 10 and 11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)

<img src="docs/demo.gif" alt="Words lighting up one by one as a line is sung" width="540">

</div>

## Features

- **No sign in.** It reads the current song from Windows media controls, so there is no Spotify account to connect.
- **Click to jump.** Click any line to skip the song to that moment.
- **Word by word highlighting.** Each word fills with a soft sweep and lifts slightly as it is sung.
- **Frosted glass** that takes its colour from the album art.
- **Always on top.** Drag it anywhere, resize it, and it remembers where you left it.
- **One file.** Download the `.exe` and run it. Nothing to install.

<div align="center">
<img src="docs/colours.png" alt="The panel in red, blue and green, matching different album covers" width="100%">
</div>

<sub>Screenshots are drawn by the app using made-up lyrics. The real window blurs whatever is behind it.</sub>

## Get started

1. Download [**FloatingLyrics.exe**](https://github.com/shouryap4132/floating-lyrics/releases/latest/download/FloatingLyrics.exe).
2. Play a song in the Spotify desktop app.
3. Run the `.exe`.

> [!NOTE]
> The app is not code signed, so Windows SmartScreen may warn you the first time. Choose **More info**, then **Run anyway**. If you would rather not trust a download, [build it yourself](#run-or-build-from-source).

To keep it handy, right click the `.exe`, choose **Show more options**, then **Pin to taskbar**. Put the file somewhere permanent first.

## Controls

| Action | How |
| --- | --- |
| Jump to a line | Click it |
| Move | Drag the panel |
| Resize | Drag the bottom right corner |
| Change text size | Mouse wheel |
| Fix early or late lyrics | Right click, then **Lyrics earlier** or **Lyrics later** |
| Pick a fixed colour | Right click, then **Glass colour** |
| Close | Right click, then **Close**, or press `Esc` |

## Where lyrics come from

| Source | When it is used | Setup |
| --- | --- | --- |
| [LRCLIB](https://lrclib.net) | By default | None |
| [Spicy Lyrics](https://developers.spicylyrics.org) (community syncs and Apple Music) | First choice, if you add your own key | Invite only API key |

Some songs have exact word timings. For the rest, only the start of each line is known, so the app estimates each word from its length.

### Optional: Spicy Lyrics

1. Ask for an invite to the [Spicy Lyrics developer platform](https://developers.spicylyrics.org) and create a **Server** application.
2. Right click the panel and choose **Open settings folder**.
3. Save your secret key (it starts with `sl_sk_`) in a file called `spicy_key.txt` in that folder.
4. Close the app and open it again.

Each person needs their own key. Never share it or commit it.

## Privacy

To find lyrics, the song title, artist, album and length are sent to LRCLIB, and to Spicy Lyrics if you added a key. Album art is processed on your PC. There are no accounts, ads or analytics.

The `.exe` keeps its settings in `%APPDATA%\FloatingLyrics`.

## Run or build from source

You need Windows and Python 3.10 or newer.

```powershell
git clone https://github.com/shouryap4132/floating-lyrics.git
cd floating-lyrics
```

Run it (the first launch sets up a virtual environment):

```powershell
.\start.bat
```

Build the `.exe` into `dist\`:

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

## Troubleshooting

- **"Play something on Spotify" stays on screen.** Use the Spotify desktop app on this PC. The web player and playback on other devices are not detected.
- **"No lyrics found".** No source has that song yet.
- **Lyrics are out of step.** Use **Lyrics earlier** or **Lyrics later** in the right click menu.
- **No blur.** Turn on **Transparency effects** in Windows under Settings, Personalisation, Colours.

## Credits

Built with [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPLv3) and [PyWinRT](https://github.com/pywinrt/pywinrt) (MIT). Lyrics by [LRCLIB](https://lrclib.net) and, optionally, [Spicy Lyrics](https://spicylyrics.org) and their contributors.

This is an unofficial project. It is not affiliated with or endorsed by Spotify, Apple, LRCLIB or Spicy Lyrics. Lyrics belong to their songwriters and publishers.

## License

[MIT](LICENSE)
