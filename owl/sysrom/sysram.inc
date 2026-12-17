; OWOS 85 system ROM: the OS's own RAM, the boot info block and the clock chip settings layout (boot ROM v0.1).
; The Platform Contract gives programs $0030-$00EF and $0E00-$7FFF; the OS keeps $0000-$002F and $00F0-$00FF of page 0,
; the stack page $0100-$01FF and $0200-$0DFF.  Everything here is in the OS part.

; ---- page 0 (OS part): boot scratch -------------------------------------------------------------------------------
.equ Z_CODE     $00     ; error code being shown
.equ Z_BAR      $01     ; next column of the self-test bar
.equ Z_SRC      $02     ; card_check: the source being checked
.equ Z_RES      $03     ; card_check: result bits
.equ Z_CART     $04     ; a source holding a good game program (2 top, 1 side), 0 = none (E4 offers it)
.equ Z_T0       $05
.equ Z_T1       $06
.equ Z_BASE     $07     ; card_check: base bank of the program being checked (0 for a card's own header)
.equ Z_RECI     $08     ; card_check: which BI_CARD record to fill (0-2 = the source, 3 = sys_launch)
.equ Z_ENTL     $09     ; sys_launch: entry address and slot B page of the program being started
.equ Z_ENTH     $0A
.equ Z_BPG      $0B

; ---- the boot info block, $0200-$025F: what the boot ROM found, for OWL (board ROM) to act on -------------------
.equ BI         $0200
.equ BI_VER     $0200   ; layout version of this block, 0
.equ BI_FLAGS   $0201   ; [0] cold boot (RAM tested)  [1] clock settings valid  [2] board ROM good (OWL can start)
                        ; [3] side card present  [4] top card present  [7] warm signature was found
.equ BI_PAD     $0202   ; pad 1 buttons held at power-on (PAD_STATE: 7 Start 6 Select 5 B 4 A 3 R 2 L 1 D 0 U)
.equ BI_PAD2    $0203   ; PAD_STATE2 held at power-on (0 OWL, 1 L, 2 R, 3 X, 4 Y)
.equ BI_OPTION  $0204   ; boot option: 0 none, 1 System screen (Start+Select), 2 skip resume (B), 3 start the cart (A),
                        ; 4 safe start (OWL)
.equ BI_SYS     $0205   ; SYS_ID, SYS_REV, SYS_CAPS, SYS_CAPS2 ($0205-$0208)
.equ BI_MAPID   $0209   ; mapper MAP_ID
.equ BI_STATUS  $020A   ; mapper STATUS at boot
.equ BI_ROMVER  $020B   ; system ROM version: major, minor ($020B-$020C)
.equ BI_CONTRACT $020D  ; the Platform Contract version this system ROM keeps (2 from v0.9; 0 before)
.equ BI_IRQ     $020E   ; 2 bytes: the running program's interrupt handler (irq_set, kit entry 80, v0.7), low then
                        ; high; a high byte of 0 means none.  sys_launch and a program's return clear it.
.equ BI_SET     $0210   ; 32 bytes: copy of the clock chip's settings (registers $0E-$2D), valid when BI_FLAGS bit 1
.equ BI_WARM    $0230   ; 4 bytes: "OWL" + $85, written just before the hand-off; found at reset = warm boot
.equ BI_CARD    $0240   ; 4 records of 8 bytes: source 0 board ROM ($0240), 1 side card ($0248), 2 top card ($0250),
                        ; 3 the program sys_launch checked last ($0258)
                        ;   +0 result: [0] present [1] card header good (OWCD, chip $85, checksum)
                        ;              [2] program header good (OWP, chip $85, checksum)  [3] bank 0 checksum good
                        ;              v0.9: [4] needs a newer contract [5] a bigger screen [6] hardware this chip lacks
                        ;   +1 kind (card header $05)  +2 entry low  +3 entry high  +4 slot B page at start
                        ;   +5 program type  +6 size in banks (low, high)
.equ BI_TEXT    $0280   ; 16 bytes of scratch text for the error screen

; ---- the clock chip's battery RAM: device settings (registers $0E-$2D, read into BI_SET at boot) ---------------------
; $0E 'O' ($4F)   $0F layout version 0   $10 flags: [0] setup done [1] logo off [2] chime off [3] 12-hour clock
; $11 volume (0-7, decision 67)   $12 brightness (Pocket)   $13 accent colour (RGB222)   $14 TV scale   $15 overscan x   $16 overscan y
; $17 date format   $18-$2B reserved, 0   $2C-$2D Fletcher-16 over $0E-$2B (sum1, sum2)
.equ RTC_SET_FIRST $0E
.equ RTC_SET_COUNT 32

; ---- screen during boot (program RAM, free until a program starts) ------------------------------------------------
.equ TILE_PAGE  $40     ; tiles at $4000: 64 glyphs (tiles 0-63, ASCII $20-$5F) then the bar tile (64)
.equ MAP_PAGE   $70     ; 64 x 32 map at $7000
.equ OAM_PAGE   $78     ; sprite table at $7800 (sprites stay off)
.equ BAR_TILE   64
.equ BAR_ROW    13
.equ BAR_COL0   13      ; 8 steps x 3 tiles: columns 13-36
