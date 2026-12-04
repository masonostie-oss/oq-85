# Ten 85 table screen (first picture, 2026-12-04)

`docs/ten85_table_first_picture.png` is what the program draws. It is an OWSC program (`ui/table.owsc`) running on the emulator: it sets the palette and the three PPU bases, clears the map, loads a table state from RAM arrays, and draws four mats, the two pile tops, the card in hand, labels and a cursor. The state is a snapshot from the host engine (`art/gen_snapshot.py`, seed 279, four hard bots, eight turns, then you flip a slot), so the screen draws a real game state, not a mock-up. The same drawing code will draw live states once the engine exists.

## Build, run, check
    python3 tools/build_ten85.py table            # art + snapshot + compile -> build/table.img
    python3 emu/oq85_emu.py build/table.img --base 0xA000 --frames 4 --bmp build/table.bmp
    python3 tools/test_ten85_screen.py            # frame must equal the independent Python drawing, pixel for pixel

`table.img` is the tile table (8 KB at `$A000`, the cart window) followed by the program at `$C000`; the emulator loads it at `$A000`. The screen test checks: the 64 x 32 tile map in RAM, the cursor sprite and the parked sprites, the whole 400 x 200 frame composed in Python from the tile table, map, palette and sprite, and that the PPU's tile base points into the cart window.

## Layout (50 x 25 tiles)
| Area | Tiles |
|---|---|
| Your mat, bottom centre: 5 x 2 big cards (4 x 5 tiles, 1 tile gap) | cols 13-36, rows 14-24 |
| Seat 2 (top) mat: 5 x 2 mini cards (2 x 3 tiles, 1 tile gap) | cols 18-31, rows 0-6 |
| Seat 1 (left), seat 3 (right) mats | cols 1-14 and 35-48, rows 6-12 |
| Draw pile top, card in hand, discard top (big cards) | cols 18, 23, 28; rows 8-12; labels row 7, counts row 13 |
| Panels: your points, round, first to 3, turn / key hints | cols 1-12 and 38-49, rows 15-23 |
Face-down slots show the slot's rank on a cream label (slot k is rank k). Wild ranks (Q, K) are orange, dead ranks (J, Joker) grey, an empty slot is a dashed outline. The cursor is one sprite (a down arrow in the gap row above the slot).

## Tiles
204 of 256 used. Ids 0-58 are the font in ASCII order from the space (tile id = char - 32, so tile 0 is the blank felt); then card frames (face, back, empty; big and mini), 14 rank glyphs of 6 tiles each, mini rank rows, back labels and the arrow. `art/gen_art.py` draws everything as pixels, removes duplicate tiles, writes `tiles.bin`, the OWSC constants and tables, and `tilesheet.png`. 16-colour palette (RGB222) is in the same file. One palette in v0 (REV3 palette banks give suit colours later).

## Findings
- The 4bpp tile format and 64-column map are as in the spec; the kit's `put_tile` (32 columns, 2bpp) is the old Pocket layout and is not used here.
- The emulator ran 6 frames of this program in about 1.5 s, much faster than I expected, so the interactive window should be usable once the program has an input loop.
- The program needs the sprite `x_hi` attribute bit for cards past column 255 (the cursor on slots 5 and 10 of the right-hand column).
- Not yet proven on the RTL: the testbench loads only system ROM (see `docs/ROADMAP.md`, known gaps).
