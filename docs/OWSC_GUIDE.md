# OWSC for beginners

This guide is for someone who has never written a program for the OQ 85, or maybe never written a program at all. It
goes step by step: each step has a small program you can run, and says what every new piece does. When you want the
exact rules, `docs/OWSC_REFERENCE.md` has them all.

OWSC (Ostie Works Script Code) is the OQ 85's own language. You write a `.owsc` text file; the compiler
(`lang/owsc.py`) turns it into the chip's machine code; **OQ85.exe** runs it, exactly as the real chip would, cycle
for cycle. OWL itself, the OQ 85's operating system, is written in OWSC.

The example programs are in `docs/guide/`. Compile them from the repo folder in WSL; the compiled file lands in the
repo's `build` folder, which Windows sees as `Documents\OQ-85\build`.

## 1. Run your first program

    python3 lang/owsc.py docs/guide/01_colours.owsc --bin -o build/colours.bin

That compiles: it reads the `.owsc` file and writes a 16 KB `.bin` (a ROM image). To run it, drag
`build\colours.bin` onto OQ85.exe (or use **Open a program file...** in it). You should see the whole screen slowly
change colour. Close the window to stop.

Here is the program:

```
// my first OWSC program: the screen slowly changes colour
fn wait_frame() {
    mmio_write(PPU_STAT, 2);                    // clear the "a frame ended" flag
    while (mmio_read(PPU_STAT) & 2) == 0 {      // and wait until it is set again
    }
}

fn main() {
    let colour: u8 = 0;
    mmio_write(PPU_CTRL, $80);                  // turn the display on
    loop {
        poke($8010, colour);                    // palette colour 0 = the backdrop
        colour += 1;
        wait_frame();
        wait_frame();
    }
}
```

What is going on:

- `//` starts a **comment**: everything after it on that line is for people, the compiler skips it.
- `fn wait_frame() { ... }` makes a **function**: a named list of steps you can use again. `main` is special: the
  program starts there.
- `let colour: u8 = 0;` makes a **variable** called `colour` that holds a number. `u8` is its type: a number from 0 to
  255 (one byte). It starts at 0.
- `loop { ... }` repeats what is inside forever.
- `poke(address, value)` writes a byte into the machine. Address `$8010` is the first colour of the palette (numbers
  starting with `$` are hexadecimal). The picture chip shows that colour wherever nothing else is drawn.
- `colour += 1;` adds one. When a `u8` passes 255 it goes back to 0, so the colours cycle round.
- `mmio_write` and `mmio_read` talk to the chip's registers by name: `PPU_CTRL` switches the display, `PPU_STAT` says
  when a frame has been drawn. The screen is drawn 60 times a second, so `wait_frame()` twice makes each colour last
  1/30 of a second.

Try changing `wait_frame();` to appear four times, or start `colour` at 100. Compile and run again.

## 2. Numbers and variables

| Type | Holds | Size |
|---|---|---|
| `u8` | 0 to 255 | 1 byte |
| `i8` | -128 to 127 | 1 byte |
| `u16` | 0 to 65,535 | 2 bytes |
| `i16` | -32,768 to 32,767 | 2 bytes |

Use `u8` when you can: the chip works one byte at a time, so `u8` is the fastest. Use `u16` for things bigger than
255, like a position across the 400-pixel-wide screen.

Numbers can be written `42`, `$2A` (hex) or `%101010` (binary), and a letter in quotes is its character code:
`'A'` is 65.

The one trap: **an 8-bit sum wraps**. If `a` and `b` are both `u8`, then `a + b` is worked out in 8 bits, so 200 + 100
gives 44. When the answer can be big, make one side 16-bit first: `(a as u16) + b`.

A `let` outside every function is a **global**: it keeps its value for the whole program. A `let` inside a function
is a **local**: it is made fresh each time the function runs. Two locals in one function cannot have the same name,
even in different loops.

## 3. Making decisions and repeating

```
if score > 9 {
    level = 2;
} else if score > 4 {
    level = 1;
} else {
    level = 0;
}

while lives != 0 {          // repeat while the condition is true
    play_round();
}

for i in 0..8 {             // i = 0, 1, 2, ... 7 (the end is left out)
    draw_star(i);
}

for i in 1..=10 {           // 1 to 10, the end included
    total += i;
}
```

Comparisons are `==` (equal; one `=` alone means "store"), `!=` (not equal), `<`, `<=`, `>`, `>=`. Join them with
`&&` (and) and `||` (or). `break` leaves a loop early; `continue` skips to its next round.

## 4. Buttons, tiles and the map

    python3 lang/owsc.py docs/guide/02_smiley.owsc --bin -o build/smiley.bin

then drag `build\smiley.bin` onto OQ85.exe.

A smiley face sits in the middle of the screen; the arrow keys Left and Right move it.

The screen is made of **tiles**: little 8 x 8 pictures. The **map** says which tile goes where: 64 columns by 32 rows
of tile numbers, of which 50 x 25 are on the screen. To draw, you make tiles once, then write tile numbers into the
map.

```
data smile = [
    $00, $11, $11, $00,
    $01, $11, $11, $10,
    $11, $21, $12, $11,
    ...
];
```

`data` makes a **table**: numbers kept in the ROM, read with `smile[0]`, `smile[1]` and so on. A tile is 32 bytes:
8 rows of 4 bytes, and each byte holds two pixels (each hex digit is one pixel's colour number, 0 to 15). Here 0 is the
background, 1 the face and 2 the eyes and mouth: you can almost see the face in the numbers.

```
fn put_tile(col: u8, row: u8, tile: u8) {
    poke($7000 + (row as u16) * 64 + col, tile);
}
```

The map starts at `$7000`, one byte per tile, 64 per row: so the tile at column `col`, row `row` is at
`$7000 + row * 64 + col`. `row as u16` makes the sum 16-bit (see the trap in step 2).

The setup at the start of `main` tells the picture chip where things are (tiles at `$4000`, the map at `$7000`,
sprites at `$7800`), copies the face into tile 1 (tile 0 stays empty: the background), sets three colours, puts tile 1
on the map and switches the display on with the background (`$84`).

Then, every frame, it reads the buttons: `mmio_read(PAD_STATE)` gives one bit per button.

| Bit value | Button |
|---|---|
| 1 | Up |
| 2 | Down |
| 4 | Left |
| 8 | Right |
| 16 | A |
| 32 | B |
| 64 | Select |
| 128 | Start |

`(held & LEFT) != 0` asks "is the Left bit on?". `&` keeps only the bits that are on in both numbers. Giving numbers a
name with `const LEFT = 4;` makes the program easier to read.

## 5. Structs, pointers and sprites

    python3 lang/owsc.py docs/guide/03_ball.owsc --bin -o build/ball.bin

then drag `build\ball.bin` onto OQ85.exe.

A red ball bounces round the screen. It is a **sprite**: a tile that can sit anywhere, on top of the map, moved by
changing four bytes (its y, its x, its tile and its attributes) at `$7800`.

```
struct Ball { x: u16, y: u8, dx: i8, dy: i8 }
let ball: Ball;
```

A **struct** puts several values together under one name: `ball.x`, `ball.dx`. `dx` and `dy` are `i8` because the
ball moves left (negative) as well as right.

```
fn step(b: *Ball) {
    b.x = b.x + b.dx;
    ...
}
...
step(&ball);
```

`*Ball` means "the address of a Ball" (a **pointer**), and `&ball` gives that address. The function changes the ball
you hand it, not a copy. With two balls you could call `step(&ball1)` and `step(&ball2)`.

```
let oam: u8[4] @ $7800;
```

`u8[4]` is an **array** of 4 bytes; `@ $7800` puts it at that exact address, where sprite 0 lives. Writing `oam[0]`
moves the sprite. The screen is 400 pixels wide but a byte stops at 255, so a sprite's x has a ninth bit in its
attributes (bit 4): that is the `((ball.x >> 8) as u8 & 1) << 4` line.

## 6. Words on the screen, and the system ROM

    python3 tools/owsc_run.py docs/guide/04_words.owsc

then drag `build\run\04_words.owp` onto OQ85.exe. (It goes in as the board ROM, in OWL's place; click **Built-in**
next to Board ROM to get OWL back.)

The OQ 85 has a system ROM (the "OQ System", the part that tests the machine at power-on and starts OWL). It also
offers routines programs can call: the font, the memory card, the clock. `tools/owsc_run.py` packs your program to run the
real way: the system ROM boots, then your program runs in OWL's place, so those routines are there.

```
extern fn font_load(page: u8 in r4) @ $C020;
```

`extern fn` describes a routine that is not in your program: where it is (`$C020`, entry 3 of the system ROM's jump
table) and which register each value goes in. `font_load($40)` copies the 64-character font into tiles 0 to 63 at
`$4000`. The font has the characters from space (code 32) to `_` (code 95) in order, so the tile for a character is
its code minus 32.

```
fn print(col: u8, row: u8, s: *u8) {
    let i: u8 = 0;
    while s[i] != 0 {
        put_tile(col + i, row, s[i] - 32);
        i += 1;
    }
}
...
print(10, 10, "HELLO FROM OWSC!");
```

A **string** in quotes is kept in ROM with a 0 after its last letter; in the program it is a pointer to its first
letter (`*u8`). `s[i]` reads letter number `i`; the loop stops at the 0. The font has capital letters only.

## 7. Bigger programs

- **Several files.** `include "draw.owsc";` pastes another file in at that line. `import "kit.owsc" as kit;` uses a
  file as a module: its functions are called `kit.draw(...)`, so names in different files never clash.
- **Programs OWL starts** are built with `--program --base $8100 --ram-base $0E00` and packed as an `.owp` cart image
  (see `tools/build_ten85.py` for a whole game).
- **OWL keeps your place.** A program OWL started can save 32 bytes (where the player is, the score) and get them back
  next time, even after the machine was off. The memory card keeps one record per program:

```
extern fn save_place(rec: u16 in p0) -> u8 @ $C040;
extern fn load_place(rec: u16 in p0) -> u8 @ $C048;
let place: u8[32] @ $0E00;

fn main() {
    if load_place(&place[0] as u16) == 0 {
        place[0] = 1;                           // nothing saved yet: start at level 1
    }
    ...
    save_place(&place[0] as u16);               // when the player leaves or reaches a new level
}
```

Both answer 1 when it worked and 0 when there is no memory card with a profile (a guest).

## 8. When something goes wrong

The compiler names the line. The usual causes:

| It says | What to do |
|---|---|
| `unknown identifier 'x'` | a typo, or `x` is used before its `let` (functions may be used before they are written, variables may not) |
| `duplicate name 'x'` | two locals in one function with the same name: rename one |
| `expects 2 args` | the call gives a different number of values than the function takes |
| `calls itself` or `call each other in a loop` | a function calls itself (directly or through others): OWSC has no recursion, use a loop |
| `a < b < c` is an error | write `a < b && b < c` |

And when it compiles but does the wrong thing:

- A number came out small or strange: an 8-bit sum wrapped (step 2). Use `as u16`.
- A local "forgot" its value: locals start fresh on every call. Make it a global.
- `x & 1 == 0` is read as `(x & 1) == 0` (good), but add brackets anyway: the next reader will thank you.
- Nothing on the screen: did you switch the display on (`PPU_CTRL`) and set the tile, map and sprite places?

To see what the compiler made, leave out `--bin`: it prints the assembly. `--map map.json` lists where every variable
and table went.

## 9. Where next

- `docs/OWSC_REFERENCE.md`: every rule of the language, the grammar, what each operation costs.
- `owl/owl.owsc` and `owl/ov/`: OWL itself, a large real program (a resident core and pages swapped in and out).
- `games/ten85/`: a whole card game.
