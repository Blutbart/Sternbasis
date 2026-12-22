"""QR-Code für die Kopplung von iPhone und iPad, ohne Zusatzpaket (ISO/IEC 18004).

Nur, was die App braucht: Text als Bytes, Fehlerkorrektur Stufe M, Größen 1 bis 10 (höchstens 213 Bytes).
"""
# Je Größe: Prüfzeichen je Block, Datenzeichen je Block
_BLOCKS = ((10, (16,)), (16, (28,)), (26, (44,)), (18, (32,) * 2), (24, (43,) * 2), (16, (27,) * 4), (18, (31,) * 4),
           (22, (38, 38, 39, 39)), (22, (36, 36, 36, 37, 37)), (26, (43, 43, 43, 43, 44)))
_ALIGN = ((), (6, 18), (6, 22), (6, 26), (6, 30), (6, 34), (6, 22, 38), (6, 24, 42), (6, 26, 46), (6, 28, 50))
_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: r * c % 2 + r * c % 3 == 0,
    lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0,
)


def rows(text: str) -> list:
    """Der Code als Zeilen aus „0“ und „1“ (1 = dunkel), ohne den hellen Rand von vier Feldern."""
    data = text.encode("utf-8")
    version = next((v for v in range(1, 11) if len(data) <= _room(v)), 0)
    if not version:
        raise ValueError("Der Text ist zu lang für den QR-Code.")
    words = _with_checks(_words(data, version), version)
    grid, fixed = _frame(version)
    _fill(grid, fixed, words)
    best = min((_masked(grid, fixed, version, k) for k in range(8)), key=_penalty)
    return ["".join("1" if x else "0" for x in row) for row in best]


# --- Daten ---------------------------------------------------------------------------------------------------------
def _count_bits(version: int) -> int:
    return 8 if version < 10 else 16


def _room(version: int) -> int:
    """So viele Bytes passen hinein."""
    return (sum(_BLOCKS[version - 1][1]) * 8 - 4 - _count_bits(version)) // 8


def _words(data: bytes, version: int) -> list:
    size = sum(_BLOCKS[version - 1][1])
    bits = f"0100{len(data):0{_count_bits(version)}b}" + "".join(f"{b:08b}" for b in data)
    bits += "0" * min(4, size * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[k:k + 8], 2) for k in range(0, len(bits), 8)]
    return words + [(0xEC, 0x11)[k % 2] for k in range(size - len(words))]


_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _k in range(255):
    _EXP[_k] = _EXP[_k + 255] = _x
    _LOG[_x] = _k
    _x = _x << 1 ^ (0x11D if _x & 0x80 else 0)


def _checks(block: list, count: int) -> list:
    """Prüfzeichen nach Reed-Solomon: Rest der Teilung durch das Generatorpolynom."""
    poly = [1]
    for k in range(count):
        poly = [a ^ (_EXP[_LOG[b] + k] if b else 0) for a, b in zip([*poly, 0], [0, *poly])]
    rest = [*block, *[0] * count]
    for k in range(len(block)):
        if rest[k]:
            for j, p in enumerate(poly):
                rest[k + j] ^= _EXP[_LOG[rest[k]] + _LOG[p]] if j else 0
            rest[k] = 0
    return rest[-count:]


def _with_checks(words: list, version: int) -> list:
    """Verteilt die Daten auf Blöcke und mischt Daten und Prüfzeichen reihum."""
    count, sizes = _BLOCKS[version - 1]
    blocks, at = [], 0
    for size in sizes:
        blocks.append(words[at:at + size])
        at += size
    checks = [_checks(b, count) for b in blocks]
    mixed = [b[k] for k in range(max(sizes)) for b in blocks if k < len(b)]
    return mixed + [c[k] for k in range(count) for c in checks]


# --- Bild ------------------------------------------------------------------------------------------------------------
def _frame(version: int) -> tuple:
    """(Felder, feste Felder): Ecken, Taktlinien, Ausrichtung und Platz für die Angaben zum Format."""
    n = 17 + 4 * version
    grid, fixed = [[False] * n for _ in range(n)], [[False] * n for _ in range(n)]

    def put(r, c, dark):
        if 0 <= r < n and 0 <= c < n:
            grid[r][c], fixed[r][c] = dark, True

    for k in range(n):
        put(6, k, k % 2 == 0)
        put(k, 6, k % 2 == 0)
    for top, left in ((0, 0), (0, n - 7), (n - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                ring = max(abs(r - 3), abs(c - 3))
                put(top + r, left + c, ring != 2 and ring != 4)
    marks = _ALIGN[version - 1]
    for a in marks:
        for b in marks:
            if not fixed[a][b] or (a, b) not in ((6, 6), (6, marks[-1]), (marks[-1], 6)):
                for r in range(-2, 3):
                    for c in range(-2, 3):
                        put(a + r, b + c, max(abs(r), abs(c)) != 1)
    for k in range(9):               # Format, steht später an jeder Maske
        for r, c in ((8, k), (k, 8)):
            if not fixed[r][c]:
                put(r, c, False)
    for k in range(8):
        put(8, n - 1 - k, False)
        put(n - 1 - k, 8, k == 7)    # das Feld neben der unteren Ecke ist immer dunkel
    if version >= 7:
        info = version << 12 | _rest(version << 12, 0x1F25)
        for k in range(18):
            dark = bool(info >> k & 1)
            put(k // 3, n - 11 + k % 3, dark)
            put(n - 11 + k % 3, k // 3, dark)
    return grid, fixed


def _rest(value: int, generator: int) -> int:
    while value.bit_length() >= generator.bit_length():
        value ^= generator << value.bit_length() - generator.bit_length()
    return value


def _fill(grid: list, fixed: list, words: list) -> None:
    """Legt die Zeichen in Doppelspalten im Zickzack ab, von rechts unten an."""
    n, bits = len(grid), iter("".join(f"{w:08b}" for w in words))
    columns = [c for c in range(n - 1, 6, -2)] + [5, 3, 1]
    for k, right in enumerate(columns):
        for r in (range(n) if k % 2 else range(n - 1, -1, -1)):
            for c in (right, right - 1):
                if not fixed[r][c]:
                    grid[r][c] = next(bits, "0") == "1"


def _masked(grid: list, fixed: list, version: int, mask: int) -> list:
    n, turn = len(grid), _MASKS[mask]
    out = [[x != (not fixed[r][c] and turn(r, c)) for c, x in enumerate(row)] for r, row in enumerate(grid)]
    info = (mask << 10 | _rest(mask << 10, 0x537)) ^ 0x5412     # Stufe M hat die Kennung 00
    near = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    far = [(n - 1 - k, 8) for k in range(7)] + [(8, n - 8 + k) for k in range(8)]
    for k in range(15):
        dark = bool(info >> 14 - k & 1)
        for r, c in (near[k], far[k]):
            out[r][c] = dark
    return out


def _penalty(grid: list) -> int:
    """Strafpunkte der Norm: je gleichmäßiger das Muster, desto leichter liest es die Kamera."""
    n, points = len(grid), 0
    for lines in (grid, list(zip(*grid))):
        for line in lines:
            text = "".join("1" if x else "0" for x in line)
            run, last = 0, ""
            for ch in text + " ":
                if ch == last:
                    run += 1
                    continue
                points += run - 2 if run >= 5 else 0
                run, last = 1, ch
            points += 40 * sum(text.startswith(("10111010000", "00001011101"), k) for k in range(n - 10))
    for r in range(n - 1):
        for c in range(n - 1):
            points += 3 * (grid[r][c] == grid[r + 1][c] == grid[r][c + 1] == grid[r + 1][c + 1])
    dark = sum(map(sum, grid)) * 100 / (n * n)
    return points + 10 * int(abs(dark - 50) / 5)
