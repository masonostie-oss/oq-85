# Ten 85 table screen (first picture, 2026-12-04)

`docs/ten85_table_first_picture.png` is what the program draws. It is an OWSC program (`ui/table.owsc`) running on the emulator: it sets the palette and the three PPU bases, clears the map, loads a table state from RAM arrays, and draws four mats, the two pile tops, the card in hand, labels and a cursor. The state is a snapshot from the host engine (`art/gen_snapshot.py`, seed 279, four hard bots, eight turns, then you flip a slot), so the screen draws a real game state, not a mock-up. The same drawing code will draw live states once the engine exists.

## Build, run, check
    python3 tools/build_ten85.py table            # art + snapshot + compile -> build/table.img
    python3 emu/oq85_emu.py build/table.img --base 0xA000 --frames 4 --bmp build/table.bmp
    python3 tools/test_ten85_screen.py            # frame must equal the independent Python drawing, pixel for pixel

`table.img` is the tile table (8 KB at `$A000`, the cart window) followed by the program at `$C000`; the emulator loads it at `$A000`. The screen test checks: the 64 x 32 tile map in RAM, the parked sprites, the whole 400 x 200 frame composed in Python from the tile table, map, palette and sprite, and that the PPU's tile base points into the cart window.

## Layout (50 x 25 tiles), version 2
The first version (opponents on three sides, labels everywhere, a tiny arrow cursor) was cluttered, so the screen was redone: one row of opponents on top, your mat below, piles to its left, your hand to its right, one gold ring as the cursor, score pips instead of numbers, and only a handful of words.
| Area | Tiles |
|---|---|
| Opponents (seats 1, 2, 3): name and three score pips on row 1, mat of 5 x 2 mini cards (2 x 3 tiles, 1 tile gap) rows 2-8 | cols 1-14, 18-31, 35-48 |
| Caption row: YOU and your pips, whose turn, round | row 10 |
| Your mat: 5 x 2 big cards (4 x 5 tiles, 1 tile gap) | cols 13-36, rows 13-23 |
| Cursor: a gold ring in the one-tile gap round the slot (needs rows 12 and 24 free, cols 12 and 37) | around the target slot |
| Draw pile top and discard top (big cards), label and count under each | cols 1-4 and 7-10, rows 13-20 |
| Card in hand (big card), "IN HAND", "A PLACE" | cols 41-44, rows 13-22 |
Face-down slots show the slot's rank on a cream label (slot k is rank k). Wild ranks (Q, K) are orange, dead ranks (J, Joker) grey, an empty slot is a dashed outline. Score pips: three discs, gold when earned (first to 3 wins). No sprites are used yet (all 32 parked off screen); the ring is tiles, which also makes it easy to erase and redraw.

## Tiles
213 of 256 used. Ids 0-58 are the font in ASCII order from the space (tile id = char - 32, so tile 0 is the blank felt); then card frames (face, back, empty; big and mini), 14 rank glyphs of 6 tiles each, mini rank rows, back labels, the eight ring tiles and two score pips. `art/gen_art.py` draws everything as pixels, removes duplicate tiles, writes `tiles.bin`, the OWSC constants and tables, and `tilesheet.png` (standard library only, no imaging package; `tiles.bin` and the generated `.owsc` files are not committed). 16-colour palette (RGB222) is in the same file. One palette in v0 (REV3 palette banks give suit colours later).

## Findings
- The 4bpp tile format and 64-column map are as in the spec; the kit's `put_tile` (32 columns, 2bpp) is the old Pocket layout and is not used here.
- The emulator ran 6 frames of this program in about 1.5 s, much faster than I expected, so the interactive window should be usable once the program has an input loop.
- A tile ring is a better cursor than an arrow sprite: it is visible at a glance and costs no sprite slots. The sprite `x_hi` bit (x past 255) works in the emulator; the first version used it for the arrow.
- The sprite hardware (32 sprites, 8 per line) is free for what really moves: a flying card, a glow, a pointer on menus.
- Not yet proven on the RTL: the testbench loads only system ROM (see `docs/ROADMAP.md`, known gaps).
