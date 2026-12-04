# Ten 85 rules, v1 (frozen 2026-12-04)

The one-page rules. The host engine `ten85_host.py` is the reference; the OWSC engine must match it move for move on `vectors/`. Changing a rule means changing the host engine, regenerating the vectors, and bumping this version.

## Cards and setup
- 54 cards: 1 to 10 (four each), Jack, Queen, King (four each), 2 Jokers. Suits do not matter.
- 2 to 4 players. Each player gets a **mat of 10 slots**, slot k for rank k (Ace = slot 1 ... 10 = slot 10). Deal 10 cards **face down**, one into each slot. The rest is the **draw pile**; the **discard pile** starts empty.
- **The top of the draw pile is always face up**, and so is the top of the discard pile.
- Slot states: **hidden** (face down), **up** (face up, done), **empty** (its card was lifted out and is in your hand).
- You win a round by getting all 10 slots **up**. **Queens and Kings are wild**; Jacks and Jokers are dead.

## A turn
1. **Take one card** from: the top of the draw pile, the top of the discard pile, or **flip** one of your hidden slots (lift its card out; the slot becomes empty). If the draw pile is empty at the start of your turn, shuffle the discard pile to make a new draw pile (the discard pile is then empty).
2. **Place the card you hold:**
   - **Number card (1 to 10):** it goes in its own slot.
     - Slot hidden: place it face up, pick up the hidden card that was there, and **place that one** (the chain continues).
     - Slot empty: place it face up. **Your turn ends.**
     - Slot up with a natural card (a duplicate): discard it. **Your turn ends.**
     - Slot up with a **wild** (**bump**): put the number there, pick up the wild, and **place the wild**.
   - **Queen or King:** put it face up in any **hidden** slot you choose (if you have none, in any **empty** slot), pick up the hidden card that was there if any, and place that one.
   - **Jack or Joker:** discard it. **Your turn ends.**
3. If all your slots are up, you have **finished**. A card still in your hand goes to the discard pile.

## Ending a round: equal turns
Everybody gets the **same number of turns**. When a player finishes, the players after them in seat order still take their turn for this round. **Everyone who finished scores 1 point.** (Seats before the finisher have already had that turn.) If both piles are empty at the start of a turn, the round is void and is dealt again.

## A match
First to **3 points**, with a **single leader**: after any round in which someone has 3 or more points, if exactly one player has the top score they win; if two or more tie at the top, play another round. The starting seat moves one seat on each round; a void round is replayed from the same seat.

## Bots
Three levels, all seeded and exact. Each decision (take draw, take discard, or flip):
- The score of a card for you: Joker or Jack 0; Queen or King 3 (2 if you have no hidden slot); a number whose slot is hidden 3; empty 2; up with a wild in it 3; up with a natural card 0.
- **Hard:** if both piles score 0 and you have a hidden slot, flip. Otherwise take the draw pile unless the discard scores higher.
- **Medium** and **Easy** make that decision at random 38 / 256 and 102 / 256 of the time (a random legal source). Wilds go to the lowest hidden slot; flips take the lowest hidden slot.

## Randomness (exact, so the games can be replayed)
- Generator: 32-bit shift-right Galois LFSR, polynomial `$80200003`; seed 0 means `$ACE1ACE1`; one byte = 8 shifts, result = the low byte of the state; discard 16 bytes after seeding. Seed from timing (frame counter at button presses).
- Pick 0 to n-1: if n is 1 or less, no byte is used. Otherwise mask = the smallest 2^k-1 that is at least n-1; take a byte, AND with the mask, retry if it is n or more.
- Shuffle (Fisher-Yates): for i from last down to 1: j = pick(i+1); swap cards i and j. The canonical deck is 1 x4, 2 x4, ... 13 x4 (11 Jack, 12 Queen, 13 King), then 2 Jokers (0).
- Deal: seat by seat, slot 1 to 10, taking cards from the end of the shuffled deck; what is left is the draw pile (its top is the last card).
- A bot with an error rate spends one byte per decision on the error check, plus a pick when it errs; Hard spends none.

## Balance (host engine, 20,000 rounds; see `ten85_host.py stats`)
| Check | Result |
|---|---|
| Starter's edge, 1v1 / 4 players | 50.4% (fair 50) / seats 25.0, 26.1, 25.4, 23.6 (fair 25) |
| Ties, 1v1 / 4 players | 10.3% / 22.8% (everyone who finished scores) |
| Hard beats Easy, 1v1 rounds / matches | 60.4% of sole wins / 65.9% of matches |
| Hard beats Medium | 54.2% / 55.5% |
| Round length | 4.6 turns each (1v1), 3.4 (4 players); a match about 4 rounds |
