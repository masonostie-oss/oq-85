## Kernel cost, measured

| Kernel | Shape (inputs x rows) | Cycles per weight in the rows | Including table build and setup | Checked |
|---|---|---|---|---|
| ternary, 4 trits per byte, base-3 byte (no remap) | 48 x 144 | 6.00 | 9.37 | True |
| ternary, 4 trits per byte, 2-bit packing + remap table | 48 x 144 | 7.75 | 11.12 | True |
| int8, MAC accumulate | 48 x 144 | 15.44 | 15.44 | True |
| requant 16-bit to int8, shift 3, saturate, in software | 64 values | 61.9 per value | | True |
| requant through ACC_SAT (decision 31) | 64 values | 25.8 per value | | True |

Table build (ternary, per group of inputs): k=4 (81 entries) 1936 cycles, shared by every row that reads the same input.

## Quick: 3 layers, width 48, feed-forward 128, vocabulary 512, context 32; 107,520 weights

| Matrix (per layer) | Inputs x rows | ternary k=4: cycles / table RAM | k=3 | k=2 | int8 + accumulate |
|---|---|---|---|---|---|
| qkv | 48 x 144 | 64,738 / 3.0 KB | 59,882 / 1.0 KB | 75,226 / 0.5 KB | 106,744 |
| o | 48 x 48 | 37,090 / 3.0 KB | 27,626 / 1.0 KB | 29,722 / 0.5 KB | 35,608 |
| gate+up | 48 x 256 | 96,994 / 3.0 KB | 97,514 / 1.0 KB | 128,314 / 0.5 KB | 189,736 |
| down | 128 x 48 | 95,961 / 8.0 KB | 71,297 / 2.8 KB | 76,265 / 1.2 KB | 89,368 |
| head (once per reply token) | 48 x 512 | 170,735 / 3.0 KB | | | 379,485 |

Attention dot products per layer (measured, int8 + accumulate): 50,896 cycles at 32 tokens of context, 27,184 at 16. Other per-layer work (estimate, requant measured at 62 cycles per value): 55,474 at 32, 51,414 at 16. Head extras (estimate): 8,080.

RAM: K/V cache 9.0 KB; ternary tables, largest matrix: 8.0 KB with k=4 everywhere, 3.0 KB with the RAM-fitting pick (qkv k=3, o k=3, gate+up k=4, down k=3).

| Plan | Reply token, context full | Reply token, context half | Prompt token (no head), context half |
|---|---|---|---|
| ternary, k=4 everywhere (RAM ignored) | 1,382,274 cycles = **5.79 tok/s** | 1,298,958 cycles = **6.16 tok/s** | 1,120,143 cycles = **7.14 tok/s** |
| ternary, tables within 4 KB | 1,265,322 cycles = **6.32 tok/s** | 1,182,006 cycles = **6.77 tok/s** | 1,003,191 cycles = **7.97 tok/s** |
| int8 + accumulate | 1,971,043 cycles = **4.06 tok/s** | 1,887,727 cycles = **4.24 tok/s** | 1,500,162 cycles = **5.33 tok/s** |
| **chosen:** ternary, tables within 4 KB, requant through ACC_SAT | 1,196,112 cycles = **6.69 tok/s** | 1,116,258 cycles = **7.17 tok/s** | 937,443 cycles = **8.53 tok/s** |
| int8 + accumulate, requant through ACC_SAT | 1,901,833 cycles = **4.21 tok/s** | 1,821,979 cycles = **4.39 tok/s** | 1,434,414 cycles = **5.58 tok/s** |

Matrix share of a reply token (ternary within 4 KB, half context): 79%.

## Deep: 5 layers, width 64, feed-forward 176, vocabulary 512, context 32; 263,168 weights

| Matrix (per layer) | Inputs x rows | ternary k=4: cycles / table RAM | k=3 | k=2 | int8 + accumulate |
|---|---|---|---|---|---|
| qkv | 64 x 128 | 78,620 / 4.0 KB | 73,388 / 1.5 KB | 88,764 / 0.8 KB | 123,560 |
| o | 64 x 64 | 54,812 / 4.0 KB | 44,588 / 1.5 KB | 49,020 / 0.8 KB | 61,800 |
| gate+up | 64 x 352 | 161,961 / 4.0 KB | 174,201 / 1.5 KB | 227,881 / 0.8 KB | 339,760 |
| down | 176 x 64 | 146,658 / 11.0 KB | 115,458 / 3.8 KB | 130,490 / 1.8 KB | 162,152 |
| head (once per reply token) | 64 x 512 | 221,481 / 4.0 KB | | | 494,200 |

Attention dot products per layer (measured, int8 + accumulate): 66,336 cycles at 32 tokens of context, 35,456 at 16. Other per-layer work (estimate, requant measured at 62 cycles per value): 68,109 at 32, 64,050 at 16. Head extras (estimate): 8,080.

RAM: K/V cache 10.0 KB; ternary tables, largest matrix: 11.0 KB with k=4 everywhere, 4.0 KB with the RAM-fitting pick (qkv k=3, o k=3, gate+up k=4, down k=3).

| Plan | Reply token, context full | Reply token, context half | Prompt token (no head), context half |
|---|---|---|---|
| ternary, k=4 everywhere (RAM ignored) | 3,112,041 cycles = **2.57 tok/s** | 2,937,346 cycles = **2.72 tok/s** | 2,707,785 cycles = **2.95 tok/s** |
| ternary, tables within 4 KB | 2,878,761 cycles = **2.78 tok/s** | 2,704,066 cycles = **2.96 tok/s** | 2,474,505 cycles = **3.23 tok/s** |
| int8 + accumulate | 4,610,865 cycles = **1.74 tok/s** | 4,436,170 cycles = **1.80 tok/s** | 3,933,890 cycles = **2.03 tok/s** |
| **chosen:** ternary, tables within 4 KB, requant through ACC_SAT | 2,737,461 cycles = **2.92 tok/s** | 2,568,531 cycles = **3.11 tok/s** | 2,338,970 cycles = **3.42 tok/s** |
| int8 + accumulate, requant through ACC_SAT | 4,469,565 cycles = **1.79 tok/s** | 4,300,635 cycles = **1.86 tok/s** | 3,798,355 cycles = **2.11 tok/s** |

Matrix share of a reply token (ternary within 4 KB, half context): 81%.

