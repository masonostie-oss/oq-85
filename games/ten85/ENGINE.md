# Ten 85 rules engine in OWSC (2026-12-04)

`engine/rules.owsc` plays Ten 85 exactly as `ten85_host.py` does (rules: `TEN85_RULES.md`): same moves, same order of every random call, same final position. `engine/prng.owsc` is the random generator (included by rules.owsc). `engine/ten85_engine_test.owsc` is the driver the harness runs.

## Check it
    python3 tools/ten85_harness.py            # frozen vectors: 15 unit, 48 round, 4 match, 8 special   (~15 s)
    python3 tools/ten85_harness.py fuzz 300   # 300 new random rounds and 30 matches, made by the host engine now   (~2 min)
    python3 tools/mutate_ten85.py             # 18 deliberate engine breakages; every one must be caught   (~5 min)
The harness pokes a position into emulator RAM, runs the driver until it halts (`wai`), and compares the turn log (seat, source, steps, won), the winners in play order, the cycle count, the void flag, and the final position (slot states, cards, both piles, random state). No RTL needed.

## What is in it
| Function | Does |
|---|---|
| `deal()` | canonical deck, shuffle, deal seat by seat from the end; the rest is the draw pile |
| `turn_prep()` | start of a turn: both piles empty -> returns 1 (the round is void); draw pile empty -> the discard pile is shuffled into a new draw pile |
| `turn_begin(p, src)` | take the card (src = NONE lets the bot choose); it is now in hand (`t_focus`) |
| `turn_step(p)` | place the card in hand; returns 1 when the turn is over, 0 when another card is now in hand. `t_slot` says which slot changed |
| `turn(p, src)` | all three in a row (the bots, the tests); returns 1 if the round is void |
| `bot_source(p, base)` | the bot's choice of source (error check first, then the random pick) |
| `play_round(starter)` | equal turns: the seats after the first finisher still play; every finisher scores |
| `play_match(first)` | first to 3 with a single leader; a void round is dealt again |
A player's choices are two globals set before the call: `flip_pick` (which hidden slot a flip lifts out) and `pick_slot` (where the next Queen or King goes); NONE = the lowest, an illegal slot also means the lowest, and the bots never set them. The turn comes in three parts so a screen can show it one placement at a time and a player can decide in the middle (play mode, `ui/play.owsc`); the three parts in a row are exactly the old `turn()`, which the frozen vectors confirm. Test hook: `deal_trim` (the next deal keeps only n draw cards).
`log_add(p)` and `rng_seed()` take no arguments: the turn log reads the turn results (`t_src`, `t_steps`, `t_won`) and the seed bytes go into `s0`..`s3` before `rng_seed()` (parameter space was the scarce thing when this was written; the compiler now shares it, see `OWSC_NEEDS.md` item 11).

## State (RAM arrays, names are in the symbol map)
`fs` slot states and `cs` cards (seat * 10 + slot; 255 = no card), `dr` and `ds` the piles (top is the last), `dn` and `sn` their sizes, `thr` per-seat error chance out of 256 (0, 38, 102), `scores`, the turn log `lga`/`lgb` (255 entries), per-round results `r_*` (60 rounds). About 0.7 KB.

## Cost (8 MHz)
A turn about 5,800 cycles on average (0.7 ms); a deal with its shuffle about 157,000 (1.2 frames). Fine for a card game; the bots can think between frames.

## Limits and known edges
- The turn log keeps 255 entries; a stalled round that runs to the 400-cycle limit plays on without logging (the harness checks the overflow flag and the first 255 entries).
- Zero page: the engine alone uses 50 of the 80 bytes (23 global, 27 for the deepest chain of calls) since the compiler's locals overlay (`OWSC_NEEDS.md` item 9). Whole programs: watch mode 55 of 80 (frames end at `$67`), play mode 64 of 80 (`$70`). Parameter slots (`$80-$BF`) are now shared by call chain (`OWSC_NEEDS.md` item 11): play mode uses 12 of 64.
- `play_match` keeps at most 60 rounds, as the host does.
