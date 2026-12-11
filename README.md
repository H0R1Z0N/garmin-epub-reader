# garmin-epub-reader (HNT-Reader)

An offline EPUB reader for the **Garmin Instinct Crossover** — a last-resort way
to read during a multi-day power outage, on a watch that lasts weeks and is
readable in daylight with no backlight.

> **No prebuilt binaries.** Connect IQ apps can't read loose files from flash at
> runtime, so book text has to be *compiled into* the `.prg`. A built app would
> therefore embed the book — so this repo ships the **toolchain only**. Bring
> your own EPUBs; the companion script bakes them into an app you sideload.

## How it works

Connect IQ is sandboxed (no runtime file listing/reading from flash) and a
single callback that runs too long is killed by a watchdog. So the design does
all the heavy lifting on the PC, at bake time:

1. **`epub2ciq.py`** — parses an EPUB's spine to plain text, converts it to
   ASCII (fancy quotes/dashes/accents simplified), replaces images with a
   `[IMG: name - Cannot display]` marker, and **pre-wraps every line** to the
   display width. The watch does *zero* text wrapping at runtime (that was what
   tripped the watchdog). Output is a generated `BookData.mc` plus text chunks
   as JSON resources, loaded one chunk at a time.
2. **`hnt_reader.py`** — orchestrates a folder of EPUBs: cleans them, bakes,
   builds, and (optionally) deploys. A large series is split across multiple
   apps on volume boundaries so each `.prg` stays within the device limits.

### Device limits that shaped the design
- ~96 KB app RAM; max 254 JSON resources per app; each `.prg` kept ≈≤1.2 MB
  (largest proven to boot ≈1.32 MB); ~24 MB free user storage.
- Round display: text column kept inside the circle; a blank gutter band is
  reserved so no line is drawn over the permanent center hub/axle.

## Reader features (on watch)

- UP / DOWN turn pages; reading position is remembered per book.
- One-line header: time · battery % · page/total · % progress.
- Menu: jump by chapter, invert colors (light↔dark), backlight on/off
  (plus a note that the watch's own *Backlight → Keys = Off* setting is the real
  power saver), library/book picker.
- The analog hands are parked identically on every page so text can be spaced
  around them.

## Usage

```bash
# 1. point it at a folder of EPUBs (recurses); it cleans, bakes, builds
python3 hnt_reader.py            # see the constants / functions at the top

# the Connect IQ project lives in proj/ ; generated book data and text
# resources are written there at bake time (git-ignored).
```

Requires the [Connect IQ SDK](https://developer.garmin.com/connect-iq/sdk/)
(target id `instinctcrossover`) and a developer key. Set `CIQ_SDK` and
`CIQ_KEY` to override the autodetected paths.

## Legal

This is a personal-use format converter for EPUBs **you already own**. It does
not download, locate, or distribute any books, and no book content is included
in this repository.

## License

Code is MIT — see [LICENSE](LICENSE). (Applies to the tooling only; it says
nothing about the books you feed it.)
