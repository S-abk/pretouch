# Pretouch

**Batch skin retouching that keeps real skin texture.** Drop in a folder of
portraits and get every one back with blemishes healed, blotches evened, and
uneven tone dodged and burned. Pores, moles and shine stay.

It takes the repetitive first pass off your hands so you can spend your time on
the pictures that need you. It runs on your own computer: your photos are never
uploaded, and your originals are never changed.

![Portrait of a woman in a yellow knit cap, before and after retouching](examples/before_after.jpg)

At full size, the red spot is healed and the pores and fine lines are still there:

![Close-up of the cheek and eye at 100%, before and after retouching](examples/closeup.jpg)

<sub>Default settings, nothing done by hand. Photo:
[Knit cap and neck warmer in complementary colors](https://commons.wikimedia.org/wiki/File:Knit_cap_and_neck_warmer_in_complementary_colors.jpg)
by Tobias ToMar Maier, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), cropped and
retouched with Pretouch. The photographer states that the person shown agreed to
publication under a free licence.</sub>

## What it does

| Step | What changes | What stays |
|---|---|---|
| Healing | Red and raised spots, replaced with real skin from right beside them | Clear moles |
| Smoothing | Bumps and patchy color slightly larger than pores | Pores and fine lines |
| Dodge and burn | Dark patches, including under the eyes | Face shape, the nose, highlights, hard shadows |

Eyes, brows, lips, hair, most beard, nails and jewelry are masked out. There is no
blur filter and no generated skin.

## Get started

Pretouch runs on Python 3.12 to 3.14. The Windows icon offers to install it if it is
missing. On a Mac, get it from [python.org](https://www.python.org/downloads/).
Allow about 8 GB of free memory for a 36-megapixel photo.

**Windows:** download and unzip this repository, then drag photos or whole
folders onto **Drop photos here.bat**. The first run installs what it needs,
which takes a few minutes. If Python is missing, type Y when it offers to
install it. Windows may warn that the file is from an unknown
publisher, because it is not signed.

**Mac (Apple silicon):** open Terminal in this folder and run

    sh setup_mac.command
    venv/bin/python pretouch.py path/to/shoot --compare

**Linux:** install `libegl1` and `libgles2`, then use the Mac commands.

The first run also downloads two small Google models, about 20 MB. After that it
works offline.

## Batch editing

    python pretouch.py shoot_folder
    python pretouch.py monday tuesday -o results --strength 0.5 --compare

- Results go to a `retouched` folder beside the photos.
- One bad photo does not stop the batch. Problems are listed at the end.
- Stop whenever you like. Run it again and it skips finished photos. After
  changing a setting, add `--overwrite` to redo them.
- A 36-megapixel photo took 15 to 20 seconds on a 4-core machine.
- Reads RGB JPEG, PNG, TIFF and common camera raw. Raw and 16-bit files come out
  as 16-bit TIFF. Raw gets a plain conversion, so export 16-bit TIFFs from your
  raw editor to keep your grade.

**Freckles:** the tool cannot reliably tell freckles from blemishes. For freckled
skin use **Drop freckled photos here.bat** or `--keep-freckles`.

| Option | Default | What it does |
|---|---|---|
| `--strength` | 0.7 | Skin smoothing, 0 to 1 |
| `--dodge-burn` | 0.45 | Evening of dark and bright patches, 0 to 1 |
| `--texture` | 1.0 | Pore contrast, 1 is as shot |
| `--keep-freckles` | off | Heal only raised bumps and smooth half as much |
| `--no-heal` | off | Leave blemishes as they are |
| `--no-heal-shine` | off | Leave bumps inside bright shine as they are |
| `--heal-moles` | off | Also remove moles and dark marks |
| `--overwrite` | off | Redo photos that are already finished |
| `--compare` | off | Also write a before and after JPEG |
| `--psd` | off | Also write a layered 8-bit Photoshop file |
| `--mask` | off | Also write the skin mask |

## Photoshop

1. Run `setup_windows.bat` (or `setup_mac.command`) once.
2. On Windows, run `Add to Photoshop.bat` once and allow the permission prompt.
3. Restart Photoshop, open a photo and choose File > Scripts > Pretouch.

For a one-key button, give that menu entry a shortcut in Edit > Keyboard Shortcuts.
Run step 2 again if you move this folder or install a new Photoshop version. On a
Mac, choose File > Scripts > Browse > `Pretouch.jsx` instead.

It adds a Pretouch group with Healing, Skin smoothing, and Dodge and burn
layers. Lower a layer's opacity to taste. Skin smoothing already contains the
healing. On Windows a command window flashes for a moment at the start.

An earlier version of this script worked in Photoshop on Windows. The menu entry
and the hidden command window are new, and have only been run against stand-ins.

## Known limits

- **Look at every result.** This is a first pass, not a finished retouch.
- Tested on 34 portraits: 8 at full resolution and 26 small ones. Heavy acne and
  freckles have not been tested at full resolution.
- Google reports that its skin model is least accurate on the darkest skin tones
  it measured (68% overlap, against 77% overall). Check edges with `--mask`, and
  please report misses.
- White beards can be partly read as skin. Faint dark marks can be healed as
  blemishes. A few bumps stay.
- Faces that are mostly covered are skipped, and listed at the end.
- The Mac setup has not been tested on a real Mac yet.

## Use it kindly

Retouching changes how someone looks. Ask the people in your photos what they want
changed, and lower `--strength` when in doubt.

## Contributing

Bug reports and fixes are welcome. Only share a photo if you own it and the person
in it agreed to it being public. To run the tests, which need no photos or models:

    pip install -r requirements.txt pytest
    python -m pytest

## Licence

[MIT](LICENSE) for the code. The example photos are
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Libraries, models and photos are credited in [THIRD_PARTY.md](THIRD_PARTY.md).
