"""Pure-Python ISO/IEC 18004 QR Code generator (Byte mode, ECC Level M, Versions 1-10) -> crisp SVG."""

# (total_data_cw, ec_cw_per_block, group1_blocks, group1_data_cw, group2_blocks, group2_data_cw)
_VERSION_M_SPEC: dict[int, tuple[int, int, int, int, int, int]] = {
    1: (16, 10, 1, 16, 0, 0),
    2: (28, 16, 1, 28, 0, 0),
    3: (44, 26, 1, 44, 0, 0),
    4: (64, 18, 2, 32, 0, 0),
    5: (86, 24, 2, 43, 0, 0),
    6: (108, 16, 4, 27, 0, 0),
    7: (124, 18, 4, 31, 0, 0),
    8: (154, 22, 2, 38, 2, 39),
    9: (182, 22, 3, 36, 2, 37),
    10: (216, 26, 4, 43, 1, 44),
}

_ALIGNMENT_CENTERS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

_VERSION_BITS: dict[int, int] = {
    7: 0x07C94,
    8: 0x085BC,
    9: 0x09A99,
    10: 0x0A4D3,
}

# Precomputed GF(256) log/exp tables with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_val = 1
for _i in range(255):
    _GF_EXP[_i] = _val
    _GF_LOG[_val] = _i
    _val <<= 1
    if _val & 0x100:
        _val ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        next_poly = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            next_poly[j] ^= coeff
            next_poly[j + 1] ^= _gf_mul(coeff, root)
        poly = next_poly
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    buf = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = buf[i]
        if factor != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], factor)
    return buf[len(data):]


def _pick_version(payload_len: int) -> int:
    for version in range(1, 11):
        total_cw = _VERSION_M_SPEC[version][0]
        count_bits = 8 if version <= 9 else 16
        header_bits = 4 + count_bits
        max_bytes = (total_cw * 8 - header_bits) // 8
        if payload_len <= max_bytes:
            return version
    raise ValueError("QR payload exceeds Version 10-M capacity")


def _encode_codewords(payload: bytes, version: int) -> list[int]:
    total_cw, ec_len, g1_cnt, g1_len, g2_cnt, g2_len = _VERSION_M_SPEC[version]
    count_bits = 8 if version <= 9 else 16

    bits: list[int] = []

    def push(value: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((value >> shift) & 1)

    push(0b0100, 4)  # Byte mode indicator
    push(len(payload), count_bits)
    for b in payload:
        push(b, 8)

    cap_bits = total_cw * 8
    terminator = min(4, cap_bits - len(bits))
    bits.extend([0] * terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for bit in bits[i:i + 8]:
            byte_val = (byte_val << 1) | bit
        data_cw.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < total_cw:
        data_cw.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    blocks_data: list[list[int]] = []
    blocks_ec: list[list[int]] = []
    pos = 0
    for cnt, length in ((g1_cnt, g1_len), (g2_cnt, g2_len)):
        for _ in range(cnt):
            blk = data_cw[pos:pos + length]
            pos += length
            blocks_data.append(blk)
            blocks_ec.append(_rs_remainder(blk, ec_len))

    interleaved: list[int] = []
    max_data_len = max(len(b) for b in blocks_data)
    for col in range(max_data_len):
        for blk in blocks_data:
            if col < len(blk):
                interleaved.append(blk[col])
    for col in range(ec_len):
        for blk in blocks_ec:
            interleaved.append(blk[col])
    return interleaved


def _place_function_patterns(version: int, size: int) -> tuple[list[list[int]], list[list[bool]]]:
    grid = [[0] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            reserved[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_mod(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_mod(r, c, 1)
                else:
                    set_mod(r, c, 0)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    centers = _ALIGNMENT_CENTERS[version]
    for cr in centers:
        for cc in centers:
            if (cr == 6 and cc == 6) or (cr == 6 and cc == size - 7) or (cr == size - 7 and cc == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_mod(cr + dr, cc + dc, val)

    for i in range(8, size - 8):
        bit = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            set_mod(6, i, bit)
        if not reserved[i][6]:
            set_mod(i, 6, bit)

    # Format info reservations + dark module
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(size - 8, size):
        reserved[8][i] = True
    for i in range(size - 7, size):
        reserved[i][8] = True
    set_mod(size - 8, 8, 1)

    if version >= 7:
        vbits = _VERSION_BITS[version]
        for idx in range(18):
            bit = (vbits >> idx) & 1
            r = idx // 3
            c = size - 11 + (idx % 3)
            set_mod(r, c, bit)
            set_mod(c, r, bit)

    return grid, reserved


def _format_bits(mask: int) -> int:
    # ECC Level M = 00 -> 5-bit data = (00 << 3) | mask
    data = mask & 0b111
    rem = data << 10
    gen = 0b10100110111
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= gen << (shift - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _apply_format_info(grid: list[list[int]], size: int, mask: int) -> None:
    fmt = _format_bits(mask)
    for i in range(15):
        bit = (fmt >> i) & 1
        # First copy around top-left finder (bit 0 at (8,0)..bit 14 at (0,8) — ISO 18004 reversed: MSB at (8,0))
        bit_msb = (fmt >> (14 - i)) & 1
        if i < 6:
            grid[8][i] = bit_msb
        elif i == 6:
            grid[8][7] = bit_msb
        elif i == 7:
            grid[8][8] = bit_msb
        elif i == 8:
            grid[7][8] = bit_msb
        else:
            grid[14 - i][8] = bit_msb

        # Second copy
        if i < 7:
            grid[size - 1 - i][8] = bit_msb
        else:
            grid[8][size - 15 + i] = bit_msb


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def _penalty(grid: list[list[int]], size: int) -> int:
    score = 0
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if grid[r][c + 1] == v and grid[r + 1][c] == v and grid[r + 1][c + 1] == v:
                score += 3
    return score


def encode_qr_matrix(text: str) -> list[list[int]]:
    payload = text.encode("utf-8")
    version = _pick_version(len(payload))
    size = 17 + 4 * version
    codewords = _encode_codewords(payload, version)
    data_bits = [(cw >> shift) & 1 for cw in codewords for shift in range(7, -1, -1)]

    base_grid, reserved = _place_function_patterns(version, size)

    # Place data bits in upward/downward zigzag
    bit_idx = 0
    upward = True
    c = size - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                col = c + dc
                if not reserved[r][col]:
                    base_grid[r][col] = data_bits[bit_idx] if bit_idx < len(data_bits) else 0
                    bit_idx += 1
        upward = not upward
        c -= 2

    best_grid = None
    best_score = 10**9
    for mask in range(8):
        cand = [row[:] for row in base_grid]
        for r in range(size):
            for col in range(size):
                if not reserved[r][col] and _mask_condition(mask, r, col):
                    cand[r][col] ^= 1
        _apply_format_info(cand, size, mask)
        sc = _penalty(cand, size)
        if sc < best_score:
            best_score = sc
            best_grid = cand
    return best_grid  # type: ignore[return-value]


def render_qr_svg(text: str, module_px: int = 6, quiet_modules: int = 4) -> str:
    matrix = encode_qr_matrix(text)
    n = len(matrix)
    total = (n + 2 * quiet_modules) * module_px
    rects = []
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                x = (c + quiet_modules) * module_px
                y = (r + quiet_modules) * module_px
                rects.append(f'<rect x="{x}" y="{y}" width="{module_px}" height="{module_px}"/>')
    paths = "".join(rects)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="220" height="220" role="img" aria-label="VisionSort QR sign-in code">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<g fill="#18123a">{paths}</g>'
        "</svg>"
    )
