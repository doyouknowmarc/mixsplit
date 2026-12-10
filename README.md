# MixSplit

Turn long YouTube music mixes into one MP3 per song, leave out the songs you already have, and copy
everything to a USB stick that Windows, macOS and car radios can read.

![MixSplit web interface](docs/screenshot.png)

I built this to fill a Christmas USB stick from a handful of two-hour YouTube compilations.
The fiddly parts turned out to be the interesting ones:

- **Finding the tracklist.** MixSplit uses YouTube chapters first, then timestamps in the
  description, then a tracklist a viewer posted in the top comments. You can edit it before cutting.
- **Cutting cleanly.** Hand-made timestamps are often a few seconds off, so every cut is moved to the
  nearest quiet gap (within ±5 s) found with ffmpeg's `silencedetect`.
- **Mixes that loop.** Many compilations replay the playlist after the last song. The last track is
  ended at the first quiet gap instead of running for another hour. Timestamps after the end of the
  video are skipped and reported.
- **Duplicates.** “Let It Snow!” and “Let It Snow! Let It Snow!”, “Mary's Boy Child” and
  “Marys Boychild”, “Herbei, o ihr Gläub'gen” and “… Gläubigen” are the same song. The first copy in
  your library wins; the others are left out (you can tick them back in). Different languages are
  kept apart on purpose: “Stille Nacht” is not a duplicate of “Silent Night”.
- **No tracklist? Cut it yourself.** The cut editor shows the whole mix as a waveform. Click to
  listen, double-click to cut, drag a cut to move it, name the songs, save. MixSplit suggests cut
  points where the audio dips well below its surroundings: crossfaded mixes rarely have real
  silence, but they almost always get quieter between songs. Suggestions are ranked; a slider sets
  how many you see, and *Next ›* plays a few seconds around the next one so you can judge it by ear.
- **The wrong audio track.** Some uploads carry thirty dubbed language tracks, and the one tagged
  “original” was chopped into 3 s of music and 7 s of silence. MixSplit asks yt-dlp for the track
  YouTube plays by default instead.
- **Windows-safe sticks.** File names are made legal for FAT32/exFAT, the stick's file system is
  checked, and macOS's hidden `._` files are not copied.

## Requirements

- macOS (the USB part uses `diskutil`; downloading and splitting work anywhere)
- Python 3.10+ (standard library only)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [ffmpeg](https://ffmpeg.org): `brew install yt-dlp ffmpeg`

## Use it

```bash
git clone https://github.com/doyouknowmarc/mixsplit && cd mixsplit
python3 -m mixsplit serve
```

The web interface opens at http://127.0.0.1:8765. On a Mac you can also double-click `MixSplit.command`.

1. **Add a mix:** paste a link and press *Find tracklist*. Check the preview: start, length, title,
   duplicates and notes (looped tail, entries after the end). Then *Download & split*.
   With no tracklist, *Download only* keeps the whole mix and opens the cut editor.
2. **Library:** play any song to check a cut, open *Edit cuts* to fix or set cuts by hand, or remove
   an album.
3. **USB stick:** pick the stick and the albums, then *Copy to stick*. Songs already there are skipped.

### Command line

```bash
python3 -m mixsplit add "https://www.youtube.com/watch?v=…"                 # tracklist found automatically
python3 -m mixsplit add "https://…" --tracklist songs.txt --album "Classics"  # your own tracklist
python3 -m mixsplit list -v                                                   # library, with duplicates
python3 -m mixsplit usb                                                       # list sticks
python3 -m mixsplit usb /Volumes/XMAS                                         # copy every album
```

A tracklist is any text where lines start with a time: `0:00 Song`, `[00:02:29] - 02 Song`,
`[2:21](https://youtube.com/…) Song` and `1. 4:21 – Song` all work.

### Cut editor keys

| Key / action | Does |
| --- | --- |
| Click | Play from there (click a dashed suggestion to accept it) |
| Double-click, <kbd>C</kbd> | Cut here (snaps to a quiet gap within 5 s if *Snap* is on) |
| Drag a cut | Move it |
| <kbd>Delete</kbd> | Remove the selected cut |
| <kbd>N</kbd> | Listen to the next suggestion |
| <kbd>Space</kbd>, <kbd>←</kbd> <kbd>→</kbd> | Play/pause, skip 5 s (<kbd>Shift</kbd>: 30 s, <kbd>Alt</kbd>: nudge the selected cut 0.1 s) |
| Scroll, <kbd>Shift</kbd>+scroll | Zoom, move along |

## Where files go

```
~/Music/MixSplit/            (set MIXSPLIT_LIBRARY or --library to change)
  Video/<album>.mp4          the downloaded video (optional)
  Audio/<album>.mp3          the whole mix as one MP3 (LAME VBR V0)
  Songs/<album>/01 - X.mp3   one file per song, tagged with title, album and track number
  library.json               cut points and duplicate decisions
  .cache/                    waveform and suggested cuts per mix
```

Songs are cut from the MP3 without re-encoding, so splitting again is quick and lossless.

## The stick isn't readable on Windows?

Windows can't read sticks formatted as APFS or Mac OS Extended. Reformatting as FAT32 **erases the stick**:

```bash
diskutil list external                                   # find the stick, e.g. /dev/disk4
diskutil eraseDisk FAT32 MUSIC MBRFormat /dev/disk4
```

FAT32 allows files up to 4 GB, which songs never reach. For sticks larger than 32 GB, `ExFAT` works too.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

## Please note

Downloading from YouTube is against YouTube's terms of service unless YouTube offers a download
button for that video, and most music is protected by copyright. Use MixSplit for music you are
allowed to copy, and keep the copies for your own use. The web interface listens on 127.0.0.1 only.

## License

MIT © Marc Kroll
