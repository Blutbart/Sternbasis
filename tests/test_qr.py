"""QR-Code: Aufbau, Fehlerkorrektur und Größen. Der Leser hier liest den Code zurück, ohne den Erzeuger zu benutzen."""
import hashlib
import unittest

from thebrain import qr

# Je Größe: (Prüfzeichen je Block, Datenzeichen der Blöcke), Stufe M, aus der Norm ISO/IEC 18004
BLOCKS = {1: (10, [16]), 2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2), 6: (16, [27] * 4),
          7: (18, [31] * 4), 8: (22, [38] * 2 + [39] * 2), 9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44])}
ALIGN = {2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
MASKS = [lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3,
         lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3, lambda r, c: (r * c % 2 + r * c % 3) % 2,
         lambda r, c: ((r + c) % 2 + r * c % 3) % 2]


def function_cells(version):
    n = 17 + 4 * version
    cells = {(r, c) for r in range(9) for c in range(9)} | {(r, c) for r in range(9) for c in range(n - 8, n)}
    cells |= {(r, c) for r in range(n - 8, n) for c in range(9)} | {(6, k) for k in range(n)} | {(k, 6) for k in range(n)}
    marks = ALIGN.get(version, [])
    for a in marks:
        for b in marks:
            if (a, b) not in ((6, 6), (6, marks[-1]), (marks[-1], 6)):
                cells |= {(a + y, b + x) for y in range(-2, 3) for x in range(-2, 3)}
    if version >= 7:
        cells |= {(r, c) for r in range(6) for c in range(n - 11, n - 8)} | {(r, c) for r in range(n - 11, n - 8) for c in range(6)}
    return cells


def times(a, b):
    out = 0
    while b:
        out ^= a if b & 1 else 0
        a = (a << 1) ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return out


def read(rows):
    n = len(rows)
    version = (n - 17) // 4
    bits = [int(rows[8][c]) for c in (0, 1, 2, 3, 4, 5, 7)] + [int(rows[8][8])] + [int(rows[7][8])] + [int(rows[r][8]) for r in (5, 4, 3, 2, 1, 0)]
    form = int("".join(map(str, bits)), 2) ^ 0b101010000010010
    second = [int(rows[r][8]) for r in range(n - 1, n - 8, -1)] + [int(rows[8][c]) for c in range(n - 8, n)]
    if bits != second:
        raise ValueError("Die beiden Formatangaben sind verschieden.")
    if form >> 13:
        raise ValueError("Falsche Stufe der Fehlerkorrektur.")
    mask, blocked = MASKS[form >> 10 & 7], function_cells(version)
    stream, up, col = [], True, n - 1
    while col > 0:
        col -= col == 6
        for r in (range(n - 1, -1, -1) if up else range(n)):
            for c in (col, col - 1):
                if (r, c) not in blocked:
                    stream.append(int(rows[r][c]) ^ (mask(r, c) == 0))
        up, col = not up, col - 2
    words = [int("".join(map(str, stream[k:k + 8])), 2) for k in range(0, len(stream) // 8 * 8, 8)]
    ec, sizes = BLOCKS[version]
    blocks, rest = [[] for _ in sizes], iter(words)
    for k in range(max(sizes)):
        for b, size in zip(blocks, sizes):
            if k < size:
                b.append(next(rest))
    data = [w for b in blocks for w in b]
    for _ in range(ec):
        for b in blocks:
            b.append(next(rest))
    for b in blocks:                     # Reed-Solomon: Jede Auswertung an einer Nullstelle muss 0 ergeben
        root = 1
        for _ in range(ec):
            total = 0
            for w in b:
                total = times(total, root) ^ w
            if total:
                raise ValueError("Die Prüfzeichen passen nicht.")
            root = times(root, 2)
    text = "".join(f"{w:08b}" for w in data)
    head = 8 if version < 10 else 16
    if text[:4] != "0100":
        raise ValueError("Keine Bytes.")
    count = int(text[4:4 + head], 2)
    body = text[4 + head:4 + head + 8 * count]
    return bytes(int(body[k:k + 8], 2) for k in range(0, len(body), 8)).decode("utf-8")


class QrTests(unittest.TestCase):
    def test_every_size_can_be_read_back(self):
        sizes = set()
        for length in (1, 14, 15, 26, 27, 42, 43, 62, 63, 84, 85, 106, 107, 122, 123, 152, 153, 180, 181, 213):
            text = ("http://mac.local:27246/#" + "Zeichen-0123456789-" * 12)[:length]
            rows = qr.rows(text)
            sizes.add((len(rows) - 17) // 4)
            self.assertEqual(read(rows), text, length)
        self.assertEqual(sizes, set(range(1, 11)))

    def test_umlauts(self):
        self.assertEqual(read(qr.rows("http://büro-mac.local/")), "http://büro-mac.local/")

    def test_too_long(self):
        with self.assertRaisesRegex(ValueError, "zu lang"):
            qr.rows("x" * 214)

    def test_same_picture_as_checked_with_a_foreign_reader(self):
        """Dieses Muster haben zwei fremde Programme (OpenCV, jsQR) richtig gelesen. Ändert es sich, neu prüfen."""
        rows = qr.rows("http://mac.local:27246/#koppeln=ABCD-EFGH")
        self.assertEqual(hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16], CHECKED)


CHECKED = "6cf6f9852d8e0f06"

if __name__ == "__main__":
    unittest.main()
