# Jumper 85: the greybox (decision 81)

One test level with plain grey blocks, to get the running and jumping right before real art and levels. One player
(Mason, 2026-12-12: "for now, just single player").

## Playing it
| Button | What |
|---|---|
| Left / right | walk |
| B (held) | run |
| A | jump: hold it to jump higher, let go early for a short hop |
| OWL (held) | leave the game (back to OWL) |

- **Floor-sweeper bots** (red) walk back and forth; land on top of one to squash it (hold A as you land to bounce high).
- **Sparks** (yellow) bob up and down and can't be squashed: time your way past.
- **Spikes and pits** send you back too.
- **No lives.** A hit puts you back at the last checkpoint and counts a death.
- **Three checkpoints** (the flags turn green). Each one is saved on the cart's save chip, so leaving with the OWL
  button loses at most the stretch since the last flag. The title then offers **CONTINUE** (that checkpoint, with your
  deaths and time) or **NEW GAME**.
- Reach the **door** at the end: LEVEL CLEAR shows your deaths and time. The title keeps how many times you've cleared
  it and your fewest deaths.
- The sound follows the system volume (Settings). A short music loop plays while you play.

In OQ85.exe: drag `Jumper 85.owp` onto the exe (or put it in Documents\OQ 85\carts\). Saves go to Documents\OQ 85\saves\.

## Files
| File | What |
|---|---|
| `jumper.owsc` | the game (OWSC) |
| `gen_assets.py` | the palette, every tile, the test level, the music and the sound effects; writes `build/` (not committed): `tiles.bin`, `level.bin`, `_jumper_art.owsc`, `tilesheet.png`, `level.png` |
| `DECISION_81.md` | decision 81 (put into `docs/DECISIONS.md` by `tools/jumper85_hookup.py`) |
| `../../tools/build_jumper85.py` | builds `build/jumper85/jumper85.owp` |
| `../../tools/test_jumper85.py` | the cart on the Station with OWL (see below) |

## How it's built
- **The cart:** a kind 3 `.owp` (32 KB ROM plus one bank of save memory), program number 86, version 0.1.0. Pages 0-1
  are the code, run in place at `$8100-$BFFF` (about 10.9 KB of 16 KB used); page 2 is the tile table and page 3 the
  level. The first statement copies both to RAM (tiles to `$4000`, the level to `$2000`) from slot A, like Ten 85.
- **The level:** 320 tile columns x 25 rows (2,560 x 200 pixels, 6.4 screens), kept column by column (25 bytes a
  column). It is drawn in `gen_assets.py` on a grid of 16 x 16 blocks (160 x 12; tile row 0 is always sky; the ground's
  top is y 168) with helpers: `ground`, `gap`, `crates`, `spikes`, `walker`, `spark`, `checkpoint`, the door. `level.png`
  shows the whole level with the enemies and checkpoints marked.
- **Scrolling:** the tile map is 64 columns, the screen 50. As the camera moves, the level column coming into view is
  written into the map column it wraps to, just off the screen's edge, so a column never changes while it shows.
- **Sprites:** 8 x 16 mode. The tech and each enemy are two sprites (16 x 16); a checkpoint flag is two (8 x 32); the
  head-up display (flag and checkpoint number, skull and deaths) is up to six along the top. A shadow table at `$7A00`
  is copied to the sprite table in every vertical blank.
- **Feel** (in 1/16 pixel a frame, top of `jumper.owsc`): walk 1.5 px, run 2.5 px, jump 5.25 px up (5.75 from a run),
  lighter gravity while A is held and rising, 5 frames of coyote time, a 6-frame jump buffer, a forgiving stomp.
  About 2.75 blocks high, about 3 blocks across walking and 5 running.
- **Tiles:** 0-63 the font in ASCII order (tile = char - 32, so tile 0 is the sky), 64-95 solid, 96-97 spikes,
  100-111 scenery (the door, the far wall), 128-199 sprites. `tclass` (generated) gives each tile its class.
- **Save 0** (32 bytes, `game_save` / `game_load`): 0-3 `J85` + version 1, 4 a run is going on, 5 its checkpoint,
  6-7 its deaths, 8 levels cleared, 9-10 fewest deaths in a clear (`$FFFF` none), 11-12 seconds of the run, 31 check
  (`$A5` + the sum of 0-30). Written when a run starts, at every checkpoint, at every death and at the door.

## Tests (`python3 tools/test_jumper85.py`, under a minute with the fast core)
The cart's header and checksums; the level (checkpoints and the door on ground); the title on a new chip; a new run
saved; standing, jumping and landing; the map matching the level; **a bot that plays the whole level with the pad**
(run, jump at gaps, walls, spikes and bots, wait for sparks) and reaches the door, with each checkpoint saved as it is
reached; LEVEL CLEAR and the clear counted; Continue at a saved checkpoint; a death saved and the tech back at the
checkpoint; the OWL button mid-play; a damaged save; the system volume. `tools/test_fast.py cart_jumper85_station`
checks that OQ85.exe's C core runs the cart exactly like the reference emulator.

## Next (not in the greybox)
Real art and palette banks for the tech and enemies, more levels (the cart has room: about 5 KB of code free and the
card can take more pages), a level-select or world map, parallax, music per level, two players. Studio 85 can take the
level format and the helpers in `gen_assets.py` as its first platformer kit.
