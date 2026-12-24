<p align="center">
  <img src="docs/img/tunefree-avatar.png" width="112" alt="TuneFree icon">
</p>

<h1 align="center">TuneFree</h1>

<p align="center"><b>Encrypted QQ Music downloads, converted to universal audio in one click</b></p>

<p align="center">
  <code>.mflac</code> / <code>.mgg</code> &nbsp;→&nbsp; <b>MP3</b> / <b>FLAC</b>
</p>

<p align="center">
  <a href="README.md">中文</a> ·
  <a href="docs/tunefree.en.html">Website &amp; docs</a> ·
  <a href="#downloads">Download</a> ·
  <a href="https://wwbtj.lanzoup.com/TuneFree-new">Lanzou mirror</a> ·
  <a href="https://github.com/Dora-z/TuneFree_Mac">macOS version</a>
</p>

<p align="center">
  <img src="https://img.shields.io/github/v/release/zksbx/TuneFree?color=2ea043&label=release" alt="Release">
  <img src="https://img.shields.io/badge/downloads-3.6k%2B-3b82f6" alt="Downloads">
  <img src="https://img.shields.io/github/stars/zksbx/TuneFree?color=e3b341" alt="Stars">
  <img src="https://img.shields.io/github/license/zksbx/TuneFree?color=8957e5" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-6e7781" alt="Platform">
  <img src="https://img.shields.io/badge/macOS-maintained%20by%20Dora--z-8957e5" alt="macOS version">
</p>

<p align="center">
  <a href="#features">⚡ Features</a> ·
  <a href="#screenshots">🖼 Screenshots</a> ·
  <a href="#quick-start">🚀 Quick start</a> ·
  <a href="#how-it-compares">⚖️ Compare</a> ·
  <a href="#downloads">⬇️ Downloads</a> ·
  <a href="#docs">📚 Docs</a> ·
  <a href="#feedback">💬 Feedback</a>
</p>

---

![Main window](docs/img/readme-main.png)

![Immersive page](docs/img/readme-immersive.png)

## Features

**Core**

| | Capability | Detail |
|---|---|---|
| 🔓 | **Encrypted → universal** | `.mflac` → `FLAC` / `MP3`, `.mgg` → `OGG` / `MP3`; batch mode walks subfolders |
| 🎚 | **320k out of the box** | 320k MP3 by default; keep the decrypted lossless files; **decrypt only** stops after restoring files |
| 💾 | **Output folder anywhere** | `output` inside the music folder by default, or one pinned directory; earlier files are still recognised, nothing converts twice |
| 🖼 | **Embedded cover / delete source** | Writes cover art into tags; optionally removes the encrypted source only after the output is usable |
| ⏯ | **Resume** | Multi-threaded encoding; an interrupted run skips what is already done |

**Interface**

| | Capability |
|---|---|
| 🎨 | Paper-textured light / dark themes plus up to three custom colour schemes; UI and lyric font sizes adjustable |
| 🎧 | Library playback: double-click to preview, player bar with cover and two lyric lines; switch between the MP3 / FLAC / OGG copies of a track |
| 🎼 | Immersive page: cover and progress on the left, lyrics on the right, **line / karaoke** modes; falls back to line mode when no QRC word timing exists |
| 🗂 | Format pills: `MFLAC` / `MGG` not decrypted, `FLAC` / `OGG` decrypted, `MP3` converted — one click filters, live counts, plus an artist filter |
| 🪟 | Mini player: small always-on-top window with lyrics and progress that remembers where you put it |
| ⌨️ | Global media keys (play/pause, next, previous) plus in-app shortcuts |
| 🔔 | Tray mode: closing the window keeps a conversion running, with a dialog and system notification when done |
| 📥 | Drag and drop: drop a folder onto the window to start scanning |

**Quality of life**

| | Capability |
|---|---|
| 🏷 | Tags first: `TITLE` / `ARTIST` win over noisy file names |
| 🎵 | Plain `FLAC` / `OGG` / `MP3` files already in the folder show up in the library and play immediately; the app's own `output` is never treated as songs |
| ⚡ | Chunked decryption (4MB read / 4MB write) keeps memory flat; the runner probes free address space and pauses with a message before QQ Music runs out |
| 🔄 | Update check with in-place upgrade that keeps colours, font sizes and options; Lanzou first (direct in mainland China), GitHub as mirror |
| 📖 | Help and Support fall back to the bundled guide when there is no network |
| 🔒 | Offline: apart from the update check it contacts no server at all |

## What problem does it solve

Some tracks downloaded in QQ Music come in encrypted containers:

| Extension | What it really is | Typical case |
|---|---|---|
| `.mflac` | encrypted `FLAC` (lossless) | lossless downloads |
| `.mgg` | encrypted `OGG` | some licensed tracks |

Only QQ Music can play these. Copy one to a car stereo, an MP3 player or any other player and all you get is "unsupported format".

TuneFree does something simple: **it calls QQ Music's own decryption function inside the running process**, restores the file to a normal `FLAC`/`OGG`, then converts it to `MP3` with `FFmpeg`.

```
.mflac / .mgg  ──decrypt──▶  .flac / .ogg  ──encode──▶  .mp3
```

## Quick start

1. **Open QQ Music and log in**, keep it running (you don't need to play anything)
2. Double-click `TuneFree.exe`, click the folder button on the left of the title bar and pick the folder holding your `.mflac` or `.mgg` files (or just drag the folder onto the window)
3. Press **Start converting**, wait for the progress to finish, collect the `MP3`s from `output\mp3` (you get a dialog, and a system notification if you enabled it)

Don't want outputs scattered across music folders? Open **Settings → Behaviour → Output folder** and pin one directory, e.g. `D:\Music\TuneFree`. After moving it, files in the old `output` are still recognised, so nothing gets converted twice.

Output files keep the original names, so you can copy them straight onto a phone or car stereo.

## How it compares

| Approach | Decrypts `.mflac` / `.mgg` | Trade-off |
|---|---|---|
| **TuneFree** | ✅ calls QQ Music's own decryption, output is the original lossless | needs QQ Music running and logged in locally; antivirus may flag it |
| Online decryption sites | ⚠️ hit and miss | you upload whole songs to a third party, and it breaks whenever they stop updating |
| Generic converters / players | ❌ don't understand these containers | — |

## Downloads

- **Latest**: GitHub Releases → https://github.com/zksbx/TuneFree/releases/latest
- **Mainland mirror (Lanzou)**: https://wwbtj.lanzoup.com/TuneFree-new
- **Current version `3.2.3`**: library covers fill instantly, the "convert to MP3" button no longer crowds the vinyl badge, header lyrics show on first double-click; conversion progress, delete-after-decrypt, the "done" dialog and listing output-folder tracks are fixed
- Changelogs: the website's history section, or the `发布说明-v*.md` files in this repo
- Package size: `74.31 MB` (`TuneFree-v3.2.3-win64.zip`)

## Update check

The app compares versions on start and offers an in-place upgrade that keeps every setting. Downloads lead with Lanzou (direct in mainland China), GitHub as the mirror.

## Docs

| Document | Where |
|---|---|
| User guide (bundled with the app) | [`使用说明.html`](使用说明.html) |
| Website & online help (Chinese / English) | https://zksbx.github.io/TuneFree/ |
| Release notes | `发布说明-vX.md` |
| Disclaimer / license | [Disclaimer](#disclaimer) and [License](#license) below |

## Requirements

- Windows 10 / 11 (64-bit)
- QQ Music client (logged in — decryption borrows its key)
- **Only the `Standard` / `HQ` / `SQ` quality tiers are supported.** Tracks downloaded as Hi-Res (臻品音质), Master (臻品母带) or Dolby Atmos are not supported and will fail to decrypt.

## Is it a virus? Read this first

Version **v2.0.0** shipped on **2026-06-30** and had been downloaded **3,660 times** on Lanzou by **2026-10-31** (the counter comes from Lanzou's own backend — the author cannot edit it). Thousands of people have installed and used it; something genuinely malicious would not stay quiet that long.

<a href="docs/downloads.png"><img src="docs/downloads.png" alt="Lanzou backend screenshot (2026-10-31): TuneFree-2.0.0.exe, 3,660 downloads" width="640"></a>

Your antivirus will still complain, and that is expected: TuneFree injects code into the QQ Music process with Frida, which is exactly what malware does. The difference is that the entire source is public — you can read every line of what it does.

## FAQ

<details>
<summary><b>"Windows protected your PC" — a blue window blocks it from running</b></summary>

That is SmartScreen's "unknown publisher" warning, not a virus detection — an unsigned exe is blocked the first time, always.

Two ways out:

1. **Before unzipping (recommended)**: right-click the zip → Properties → tick **Unblock** at the bottom of the General tab → Apply, then unzip. The extracted files are no longer marked as "from the internet" and will never prompt again.
2. **Already unzipped**: in the blue window click **More info**, then **Run anyway** at the bottom right. Once per file is enough.

The zip also ships a `!首次运行请看.txt`, but that file is only visible after unzipping, so it documents method 2 only (plus how to whitelist the app when antivirus blocks it).

</details>

<details>
<summary><b>My antivirus flags it as a virus</b></summary>

The app uses Frida to inject code into the QQ Music process — behaviour that looks exactly like malware, so most antivirus products will report it.

Fix: add the TuneFree folder to your antivirus trust list. The source is fully public, you can read every line.

</details>

<details>
<summary><b>"Please make sure the QQ Music client is running, then try again"</b></summary>

Open QQ Music and log in first, then hit start. Decryption borrows the key from the QQ Music process; without it there is no key.

</details>

<details>
<summary><b><code>invalid size</code> or "QQ Music version mismatch"</b></summary>

QQ Music changed its internal function names, so the current build cannot inject into it.

- Downgrade QQ Music to a known-good version, or
- Wait for TuneFree to support the new release (watch Releases)

</details>

<details>
<summary><b>Decryption works, but every MP3 conversion fails</b></summary>

Usually security software is preventing `ffmpeg.exe` from creating files. The app automatically retries through "pipe output + write the file itself", which normally gets through.

If it still fails, add the TuneFree folder to your trust list.

</details>

<details>
<summary><b>A handful of songs simply won't convert</b></summary>

Check the quality tier first. Only **Standard / HQ / SQ** are supported; if a song was downloaded as **Hi-Res (臻品音质), Master (臻品母带) or Dolby Atmos** it carries no normal audio stream, so conversion always fails — re-download it at SQ or lower and retry.

If it is already Standard / HQ / SQ, some files need to be played once in QQ Music first so the full data lands in the local cache, then convert them.

</details>

<details>
<summary><b>Batch conversion errors out or stops after ~100 songs</b></summary>

QQ Music is a 32-bit process with roughly 4GB of address space. Up to 3.1.2 every decrypt allocated a whole song's worth of memory inside that process, so ~100 SQ files exhausted it — and the error that surfaced looked like a file or quality problem.

Since 3.1.3 decryption streams in 4MB chunks (read 4MB, write 4MB, reuse the buffer), so the footprint no longer scales with track size. The runner also probes free address space every ten tracks and pauses with a clear message before things go wrong.

If you see that message: fully quit QQ Music (right-click its tray icon and exit too) → reopen and sign in → hit Start again. Files already converted are skipped.

</details>

<details>
<summary><b>Mac / Linux support?</b></summary>

The **Windows build** is the only official release here — the QQ Music client it injects into exists only on Windows.

The **macOS version** is developed and maintained independently by [Dora-z](https://github.com/Dora-z/TuneFree_Mac). It takes a different approach: no process injection, the decryption algorithm runs locally, and for the newer `musicex` files it reads the local QQ Music login and asks the official API for the per-song key. Source, builds and issue tracker: **[github.com/Dora-z/TuneFree_Mac](https://github.com/Dora-z/TuneFree_Mac)**

Linux is currently unmaintained.

</details>

## Run from source

```bash
# 1. install dependencies
pip install -r requirements.txt

# 2. put ffmpeg.exe in this folder (the app looks for it here)
#    Windows builds: https://www.gyan.dev/ffmpeg/builds/ (pick release essentials)

# 3. launch the GUI
python app.py

# or use the command line (app.py and main.py both work)
python app.py --cli -i "D:\downloads" -o "D:\music" -b 320k
python main.py -i "D:\downloads" -o "D:\music" -b 320k
```

Command-line options:

| Option | Description |
|---|---|
| `-i, --input` | input folder, defaults to the current folder |
| `-o, --output` | output folder, defaults to `./output` |
| `--mp3-dir` / `--flac-dir` | set the `MP3` / `FLAC` output locations separately |
| `-b, --bitrate` | `MP3` bitrate, default `192k` |
| `--keep-flac` | keep the decrypted `FLAC` |
| `--no-mp3` | decrypt only, no encoding: `.mflac` → `FLAC`, `.mgg` → `OGG` (written to `output/ogg` by default) |
| `--force` | rebuild `MP3`s that already exist |
| `-v, --version` | print the version |

## Project layout

| Path | Purpose |
|---|---|
| `app.py` | single entry point: GUI with no args, CLI with `--cli` |
| `TuneFree.py` | main window and every custom-painted widget (PySide6) |
| `_paper_v2.py` | paper themes: palette, QSS, rounded shell and texture painting |
| `_support_content.py` | text for the "Support the author" dialog |
| `miniplayer.py` | mini player window |
| `player.py` / `lyrics.py` | playback wrapper around `QMediaPlayer`, lyric lookup and cache |
| `hotkeys.py` | global media keys (low-level keyboard hook) |
| `main.py` | CLI / backend: inject, decrypt, encode |
| `session.py` / `hook_qq_music.js` | injection helpers and the Frida decryption script (the core) |
| `scanner.py` / `metainfo.py` / `coverart.py` | library scan, tag parsing, cover lookup |
| `coverembed.py` / `converter.py` | cover writing and the `ffmpeg` thread pool |
| `qrc_lyric.py` | `QRC` word-level lyric parsing |
| `version.py` / `version.json` | version and repo URL; update source for mainland users (via jsDelivr) |
| `TuneFree.spec` / `pack.py` | `PyInstaller` spec and the one-command pack script |
| `docs/` | website (static single page, Chinese and English) and README images |
| `发布说明-vX.md` / `发版清单.md` | release notes and the release checklist (Chinese) |

## Contact

- 💬 QQ group: **1067975918**
- 📮 QQ mail: **2505923037@qq.com**
- 🐛 [Open an issue](https://github.com/zksbx/TuneFree/issues)

## Disclaimer

This tool is for **personal study and interoperability** only, used to decrypt music files you legitimately downloaded on this machine so you can play them on devices you own.

Do not redistribute, re-share or use it commercially. Any legal consequences are the user's own.

## License

The code is released under the [MIT License](LICENSE). Fork it, change it, build on it.

One reminder: MIT covers the **code**. It does not loosen the limits on **how you may use it** described in the disclaimer above.

## Credits

| Project / person | Contribution |
|---|---|
| [Frida](https://frida.re/) | process injection |
| [FFmpeg](https://ffmpeg.org/) | audio encoding |
| [music-decryptor](https://github.com/ericjuice/music-decryptor) | where the decryption script started |
| [Unlock Music](https://github.com/unlock-music/unlock-music) | format parsing experience |
| [PyInstaller](https://pyinstaller.org/) | packaging |
| [Dora-z/TuneFree_Mac](https://github.com/Dora-z/TuneFree_Mac) | the macOS version, an independent implementation |
| **Ajing** | reported the memory exhaustion after ~100 batch conversions, which led to chunked decryption in 3.1.3 |
| **GuerGuaZhang** | contributed the exit-code, file-name splitting, tag-priority and decrypt-only changes (PR #7/#8/#9/#10); 3.1.3 adopts the ideas |

## Support & feedback

- 🐛 [Open an issue](https://github.com/zksbx/TuneFree/issues)
- 💬 QQ group: 1067975918
- ☕ [Afdian](https://ifdian.net/a/TuneFree)

<div align="center">

**If it helps you**

TuneFree is free, ad-free, and will never charge you. The code needs maintaining, new versions need releasing, and the update channels need to be kept running; if you find it useful, you're welcome to treat the author to a milk tea so this free project can keep going.

<img src="docs/support.png" width="520" alt="Left: WeChat tip QR, right: Alipay tip QR">

Thank you for your support. A quick [star on GitHub](https://github.com/zksbx/TuneFree) or sharing the tool with someone who needs it helps us just as much.

</div>

## Feedback

- Bugs and error logs: prefer an [issue](https://github.com/zksbx/TuneFree/issues) with `TuneFree_日志.txt` attached
- Quick questions, chat, beta builds: QQ group **1067975918**
- Mail: **2505923037@qq.com**

---

<div align="center">
<sub>TuneFree · decrypted locally · nothing uploaded · no telemetry</sub>
</div>
