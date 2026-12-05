# Ten 85 table screen (first picture, 2026-12-04)

`docs/ten85_table_first_picture.png` is what the program draws. It is an OWSC program (`ui/table.owsc`) running on the emulator: it sets the palette and the three PPU bases, clears the map, loads a table state from RAM arrays, and draws four mats, the two pile tops, the card in hand, labels and a cursor. The state is a snapshot from the host engine (`art/gen_snapshot.py`, seed 279, four hard bots, eight turns, then you flip a slot), so the screen draws a real game state, not a mock-up. The same drawing code draws live states in watch mode (below).

## Build, run, check
    python3 tools/build_ten85.py table            # art + snapshot + compile -> build/table.img
    python3 emu/oq85_emu.py build/table.img --base 0xA000 --frames 4 --bmp build/table.bmp
    python3 tools/test_ten85_screen.py            # frame must equal the independent Python drawing, pixel for pixel

`table.img` is the tile table (8 KB at `$A000`, the cart window) followed by the program at `$C000`; the emulator loads it at `$A000`. The screen test checks: the 64 x 32 tile map in RAM, the parked sprites, the whole 400 x 200 frame composed in Python from the tile table, map, palette and sprite, and that the PPU's tile base points into the cart window.

## Watch mode (2026-12-04): the bots play, drawn live
`ui/watch.owsc` joins the rules engine (`engine/rules.owsc`) and the screen library (`ui/table_lib.owsc`, the drawing code split out of `table.owsc`, which now only draws the fixed snapshot). Four bots play a whole match; after every turn the program redraws the mover's mat, both piles and a "LAST" panel (the card the turn started with, where it came from, FINISHED if the mat was completed), puts a `>` in front of the mover's name, and waits for the picture chip (`PAUSE` frames, polling the vblank flag at `$8001`). A round ends with ROUND OVER and the pips; then the next deal is drawn. When someone leads with 3 points the caption row says `BOT 1 WINS` and the program halts. Seat 0 ("YOU") is a bot here; the draw pile is shown face down (`draw_up = 0`; play mode shows it face up, as rules v1 say).
    python3 tools/build_ten85.py watch [--seed N] [--pause F] [--levels hard,hard,medium,easy]
    python3 emu/oq85_emu.py build/watch.img --base 0xA000 --frames 600 --bmp build/watch.bmp
    python3 tools/ten85_gif.py build/ten85_watch.gif     # the whole match as an animated GIF (needs pillow)
    python3 tools/test_ten85_watch.py                    # checked against the host engine and an independent model of the screen
The settings (seed, pause, bot levels, stop point) are written by the build script into `ui/_watch_cfg.owsc` (generated, not committed). The test builds watch mode with a seed and a stop point (after N turns, after N rounds, or the whole match), runs it to the halt, and compares (1) the game state in RAM with the host engine stepped turn by turn by the test itself, (2) the tile map with `tools/ten85_screen_model.py`, an independent Python drawing of the same state, and (3) the 400 x 200 frame pixel for pixel. Breaking the marker tile or leaving out the mat redraw makes it fail. Cost (measured): a drawn turn takes about 97,000 cycles, of which the engine's move is about 5,800, so the drawing is about 0.7 of a frame (131,000 cycles) and sets the pace; the first deal and full draw take about 600,000 cycles (4.5 frames). An interactive turn will redraw only what changed in the same way.

## Play mode (2026-12-04): you against three bots
`ui/play.owsc` joins the engine, the library and `ui/table_view.owsc` (the seat positions, names, marker, piles, LAST panel and `draw_all` that watch mode and play mode share). Seat 0 is you, on the big mat. The seed comes from the time you take to press A on the title screen (`--fixed-seed` for tests).
    python3 tools/build_ten85.py play [--pace PERCENT] [--levels easy,medium,hard]
    python3 emu/oq85_emu.py build/play.img --base 0xA000 --window     # a window; arrows or WASD move, Z or J is A, X or K is B
The window runs the cycle-exact emulator in pure Python: about 4 frames a second, against 60 on the real chip, so every pause in the game looks several times longer. For playing in the window build with short beats: `python3 tools/build_ten85.py play --pace 20`. Tab toggles fast-forward (8 frames per picture); the bar under the picture shows the speed. A tapped key is held for 2 emulated frames, so a quick tap is not lost between frames (`PadLatch`, tested in `test_toolchain.py`).
    python3 tools/test_ten85_play.py                                   # a whole match played with the pad, about 2 minutes
Pad (`$8040`): Up 1, Down 2, Left 4, Right 8, A 16, B 32.
- **Your turn:** the panel on the right says YOUR TURN and a gold ring sits on the draw pile. Right moves it to the discard pile (if there is one) and then along your hidden slots; Left goes back; Up and Down jump between the two rows. A takes the card under the ring: the draw pile, the discard pile, or **flips the slot** under the ring (you choose which hidden slot).
- **The card in hand** is shown on the right (IN HAND). A number card goes to its own slot by itself, one placement at a time, in beats (below). A Queen or King asks where: the ring sits on your hidden slots (or the empty ones if none is hidden), the panel says A PLACE, A places it. With only one choice there is no question.
- **The bots** play the same way, one placement at a time, with the card in hand shown; then the LAST panel shows what the turn started with and where it came from.
- **Round over:** ROUND OVER and PRESS A under it, the pips are updated; A deals the next round. The winner is shown in the caption row (YOU WIN, BOT 2 WINS) with `A REMATCH  B SETUP` on the row under it (see the next three points).
- Only what changed is redrawn: the slot that changed, the piles, the panel. The ring is tiles, drawn and erased in the gaps around a card.
- **Title (2026-12-05):** three cards (10, 8, 5), TEN 85 and PRESS A. The seed is the time spent waiting here, as before. A opens the setup screen.
- **Setup (2026-12-05):** PLAYERS 2 to 4 and, for each bot that plays, EASY, MEDIUM or HARD (defaults: bot 1 easy, bot 2 medium, bot 3 hard). Up and Down move the `>` between rows, Left and Right change the value (they stop at the ends), A starts. With 3 players the bots sit at the left and the right of the screen and with 2 the bot sits in the middle (`scr()` in `table_lib.owsc`; watch mode always has 4).
- **End of a match:** A is a rematch with the same players (everybody on 0 points, round 1, a new deal; the random generator just keeps running), B goes back to the setup screen first. The program no longer halts.
- **Pacing (2026-12-05):** a placement has three beats. (1) The card in hand is held (0.4 s) so you can read it. (2) It goes down: the hand panel empties and the landing slot shows the card, blinks to its empty outline and back twice (about 0.4 s). (3) The card it uncovered is now in hand and is held (0.43 s). The last placement of a turn is followed by the LAST panel, held 0.5 s. A bot also waits 0.23 s after the `>` marker moves to it, and runs at 70% of all these lengths. The numbers live in `tools/build_ten85.py` (`BEATS`, `BOT_PERCENT`) and become the constants `H_*` and `B_*` in `_play_cfg.owsc`; `--pace 100` is the real-time default, `--pace 20` suits the slow window, `--pace 0` waits for nothing (the tests; the blink is skipped too). `python3 tools/ten85_play_gif.py` records a scripted stretch (your turn, then the bots) as a GIF that plays at the real 60 pictures a second, to judge the beats without the slow window.
- The draw pile's top is **face up**, as rules v1 say (both pile tops are visible, and the bots use them). Watch mode still shows a card back there.
- A button counts only if it was not already down when the program began waiting, so a held button never repeats and a quick tap right after a long animation is not lost behind a stale reading (found by `test_ten85_play.py`).
The test plays a full match on the emulator with random but repeatable choices (including ring detours), has the host engine play the same match first, and at every prompt checks the game state, the ring after every press, the tile map against `ten85_screen_model.py`'s `play_map`, and at a few prompts the whole 400 x 200 picture. Matches are played with 4, 3 and 2 players and end with A (rematch) or B (setup, then A); every end screen, the new deal after it, the title, and the setup screen after every key (a small model of its rules written in the test) are checked. Two different waits on the title give two different valid deals. Build options: `--players N` (without the setup screen) and `--setup` (with `--fixed-seed`). Parameter space is no longer a worry: the compiler shares parameter slots by call chain (play mode uses 12 of 64 bytes, `OWSC_NEEDS.md` item 11).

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
