# -*- coding: utf-8 -*-
"""QQ 音乐 QRC 逐字歌词：本地缓存解密与解析（移植 AMLL / qrc2lrc）。"""
import os
import re
import shutil
import sys
import zlib

KEY_1 = b"!@#)(*$%"
KEY_2 = b"123ZXC!@"
KEY_3 = b"!@#)(NHL"

SBOX1 = [14,4,13,1,2,15,11,8,3,10,6,12,5,9,0,7,0,15,7,4,14,2,13,1,10,6,12,11,9,5,3,8,4,1,14,8,13,6,2,11,15,12,9,7,3,10,5,0,15,12,8,2,4,9,1,7,5,11,3,14,10,0,6,13]
SBOX2 = [15,1,8,14,6,11,3,4,9,7,2,13,12,0,5,10,3,13,4,7,15,2,8,15,12,0,1,10,6,9,11,5,0,14,7,11,10,4,13,1,5,8,12,6,9,3,2,15,13,8,10,1,3,15,4,2,11,6,7,12,0,5,14,9]
SBOX3 = [10,0,9,14,6,3,15,5,1,13,12,7,11,4,2,8,13,7,0,9,3,4,6,10,2,8,5,14,12,11,15,1,13,6,4,9,8,15,3,0,11,1,2,12,5,10,14,7,1,10,13,0,6,9,8,7,4,15,14,3,11,5,2,12]
SBOX4 = [7,13,14,3,0,6,9,10,1,2,8,5,11,12,4,15,13,8,11,5,6,15,0,3,4,7,2,12,1,10,14,9,10,6,9,0,12,11,7,13,15,1,3,14,5,2,8,4,3,15,0,6,10,10,13,8,9,4,5,11,12,7,2,14]
SBOX5 = [2,12,4,1,7,10,11,6,8,5,3,15,13,0,14,9,14,11,2,12,4,7,13,1,5,0,15,10,3,9,8,6,4,2,1,11,10,13,7,8,15,9,12,5,6,3,0,14,11,8,12,7,1,14,2,13,6,15,0,9,10,4,5,3]
SBOX6 = [12,1,10,15,9,2,6,8,0,13,3,4,14,7,5,11,10,15,4,2,7,12,9,5,6,1,13,14,0,11,3,8,9,14,15,5,2,8,12,3,7,0,4,10,1,13,11,6,4,3,2,12,9,5,15,10,11,14,1,7,6,0,8,13]
SBOX7 = [4,11,2,14,15,0,8,13,3,12,9,7,5,10,6,1,13,0,11,7,4,9,1,10,14,3,5,12,2,15,8,6,1,4,11,13,12,3,7,14,10,15,6,8,0,5,9,2,6,11,13,8,1,4,10,7,9,5,0,15,14,2,3,12]
SBOX8 = [13,2,8,4,6,15,11,1,10,9,3,14,5,0,12,7,1,15,13,8,10,3,7,4,12,5,6,11,0,14,9,2,7,11,4,1,9,12,14,2,0,6,10,13,15,3,5,8,2,1,14,7,4,10,8,13,15,12,9,0,3,5,6,11]
S_BOXES = [SBOX1,SBOX2,SBOX3,SBOX4,SBOX5,SBOX6,SBOX7,SBOX8]
P_BOX = [16,7,20,21,29,12,28,17,1,15,23,26,5,18,31,10,2,8,24,14,32,27,3,9,19,13,30,6,22,11,4,25]
E_BOX = [32,1,2,3,4,5,4,5,6,7,8,9,8,9,10,11,12,13,12,13,14,15,16,17,16,17,18,19,20,21,20,21,22,23,24,25,24,25,26,27,28,29,28,29,30,31,32,1]
KEY_RND_SHIFT = [1,1,2,2,2,2,2,2,1,2,2,2,2,2,2,1]
KEY_PERM_C = [56,48,40,32,24,16,8,0,57,49,41,33,25,17,9,1,58,50,42,34,26,18,10,2,59,51,43,35]
KEY_PERM_D = [62,54,46,38,30,22,14,6,61,53,45,37,29,21,13,5,60,52,44,36,28,20,12,4,27,19,11,3]
KEY_COMPRESSION = [13,16,10,23,0,4,2,27,14,5,20,9,22,18,11,3,25,7,15,6,26,19,12,1,40,51,30,36,46,54,29,39,50,44,32,47,43,48,38,55,33,52,45,41,49,35,28,31]

IP_RULE = [34,42,50,58,2,10,18,26,36,44,52,60,4,12,20,28,38,46,54,62,6,14,22,30,40,48,56,64,8,16,24,32,33,41,49,57,1,9,17,25,35,43,51,59,3,11,19,27,37,45,53,61,5,13,21,29,39,47,55,63,7,15,23,31]
INV_IP_RULE = [37,5,45,13,53,21,61,29,38,6,46,14,54,22,62,30,39,7,47,15,55,23,63,31,40,8,48,16,56,24,64,32,33,1,41,9,49,17,57,25,34,2,42,10,50,18,58,26,35,3,43,11,51,19,59,27,36,4,44,12,52,20,60,28]

M32 = 0xFFFFFFFF


def permute_from_key_bytes(key, table):
    out = 0
    mask = 1 << (len(table) - 1)
    for pos in table:
        word_index = pos >> 5
        bit_in_word = pos & 31
        byte_in_word = bit_in_word >> 3
        bit_in_byte = bit_in_word & 7
        byte_index = word_index * 4 + 3 - byte_in_word
        if (key[byte_index] >> (7 - bit_in_byte)) & 1:
            out |= mask
        mask >>= 1
    return out


def rotate_left_28(value, amount):
    val = value & 0xFFFFFFF0
    shifted = ((val << amount) | (val >> (28 - amount))) & M32
    return shifted & 0xFFFFFFF0


def key_schedule(key, decrypt):
    schedule = [0] * 32
    c = permute_from_key_bytes(key, KEY_PERM_C) << 4
    d = permute_from_key_bytes(key, KEY_PERM_D) << 4
    for i in range(16):
        shift = KEY_RND_SHIFT[i]
        c = rotate_left_28(c, shift)
        d = rotate_left_28(d, shift)
        to_gen = 15 - i if decrypt else i
        sub = 0
        for k, pos in enumerate(KEY_COMPRESSION):
            if pos < 28:
                bit = (c >> (31 - pos)) & 1
            else:
                bit = (d >> (31 - (pos - 27))) & 1
            if bit:
                sub |= 1 << (47 - k)
        high24 = ((sub >> 40) & 0xFF) << 16 | ((sub >> 32) & 0xFF) << 8 | ((sub >> 24) & 0xFF)
        low24 = ((sub >> 16) & 0xFF) << 16 | ((sub >> 8) & 0xFF) << 8 | (sub & 0xFF)
        schedule[to_gen * 2] = high24
        schedule[to_gen * 2 + 1] = low24
    return schedule


def apply_perm(input_bits, rule):
    out = 0
    for i in range(64):
        src = rule[i]
        if (input_bits >> (64 - src)) & 1:
            out |= 1 << (63 - i)
    return out


IP_LEFT = [0] * 2048
IP_RIGHT = [0] * 2048
INV_LEFT = [0] * 2048
INV_RIGHT = [0] * 2048
for byte_pos in range(8):
    for byte_val in range(256):
        inp = byte_val << (56 - byte_pos * 8)
        perm = apply_perm(inp, IP_RULE)
        idx = (byte_pos << 8) | byte_val
        IP_LEFT[idx] = (perm >> 32) & M32
        IP_RIGHT[idx] = perm & M32
        perm = apply_perm(inp, INV_IP_RULE)
        INV_LEFT[idx] = (perm >> 32) & M32
        INV_RIGHT[idx] = perm & M32


def sbox_index(a):
    return (a & 0x20) | ((a & 0x1F) >> 1) | ((a & 1) << 4)


def apply_pbox(inp):
    out = 0
    for i in range(32):
        src = P_BOX[i]
        if inp & (1 << (32 - src)):
            out |= 1 << (31 - i)
    return out


SP = [0] * 512
for sb in range(8):
    for v in range(64):
        four = S_BOXES[sb][sbox_index(v)]
        SP[(sb << 6) | v] = apply_pbox(four << (28 - sb * 4))

EBOX_HIGH = [0] * 1024
EBOX_LOW = [0] * 1024
for chunk in range(4):
    shift = (3 - chunk) * 8
    for bv in range(256):
        inp = bv << shift
        hi = 0
        lo = 0
        for i in range(24):
            bit = (inp >> (32 - E_BOX[i])) & 1
            if bit:
                hi |= 1 << (23 - i)
        for i in range(24, 48):
            bit = (inp >> (32 - E_BOX[i])) & 1
            if bit:
                lo |= 1 << (47 - i)
        EBOX_HIGH[(chunk << 8) | bv] = hi
        EBOX_LOW[(chunk << 8) | bv] = lo


def f_func(state, kh, kl):
    b0 = (state >> 24) & 0xFF
    b1 = (state >> 16) & 0xFF
    b2 = (state >> 8) & 0xFF
    b3 = state & 0xFF
    eh = EBOX_HIGH[b0] | EBOX_HIGH[256 | b1] | EBOX_HIGH[512 | b2] | EBOX_HIGH[768 | b3]
    el = EBOX_LOW[b0] | EBOX_LOW[256 | b1] | EBOX_LOW[512 | b2] | EBOX_LOW[768 | b3]
    xh = eh ^ kh
    xl = el ^ kl
    return (SP[(xh >> 18) & 0x3F] | SP[64 | ((xh >> 12) & 0x3F)] |
            SP[128 | ((xh >> 6) & 0x3F)] | SP[192 | (xh & 0x3F)] |
            SP[256 | ((xl >> 18) & 0x3F)] | SP[320 | ((xl >> 12) & 0x3F)] |
            SP[384 | ((xl >> 6) & 0x3F)] | SP[448 | (xl & 0x3F)])


def des_crypt(inp, sched):
    left = 0
    right = 0
    for i in range(8):
        idx = (i << 8) | inp[i]
        left |= IP_LEFT[idx]
        right |= IP_RIGHT[idx]
    for i in range(15):
        left, right = right, (left ^ f_func(right, sched[i * 2], sched[i * 2 + 1])) & M32
    left = (left ^ f_func(right, sched[30], sched[31])) & M32
    out_l = 0
    out_r = 0
    for i in range(4):
        idx_l = (i << 8) | ((left >> (24 - i * 8)) & 0xFF)
        out_l |= INV_LEFT[idx_l]
        out_r |= INV_RIGHT[idx_l]
        idx_r = ((i + 4) << 8) | ((right >> (24 - i * 8)) & 0xFF)
        out_l |= INV_LEFT[idx_r]
        out_r |= INV_RIGHT[idx_r]
    return bytes([(out_l >> 24) & 0xFF, (out_l >> 16) & 0xFF, (out_l >> 8) & 0xFF, out_l & 0xFF,
                  (out_r >> 24) & 0xFF, (out_r >> 16) & 0xFF, (out_r >> 8) & 0xFF, out_r & 0xFF])


DS = key_schedule(KEY_3, True)
ES = key_schedule(KEY_2, False)
DK1 = key_schedule(KEY_1, True)


def triple_decrypt_block(block):
    t1 = des_crypt(block, DS)
    t2 = des_crypt(t1, ES)
    return des_crypt(t2, DK1)


def try_decrypt(data):
    if len(data) % 8:
        return None
    out = bytearray()
    for i in range(0, len(data), 8):
        out += triple_decrypt_block(data[i:i + 8])
    return bytes(out)


QMC1_BOX = bytes([
    0x77,0x48,0x32,0x73,0xDE,0xF2,0xC0,0xC8,0x95,0xEC,0x30,0xB2,0x51,0xC3,0xE1,0xA0,
    0x9E,0xE6,0x9D,0xCF,0xFA,0x7F,0x14,0xD1,0xCE,0xB8,0xDC,0xC3,0x4A,0x67,0x93,0xD6,
    0x28,0xC2,0x91,0x70,0xCA,0x8D,0xA2,0xA4,0xF0,0x08,0x61,0x90,0x7E,0x6F,0xA2,0xE0,
    0xEB,0xAE,0x3E,0xB6,0x67,0xC7,0x92,0xF4,0x91,0xB5,0xF6,0x6C,0x5E,0x84,0x40,0xF7,
    0xF3,0x1B,0x02,0x7F,0xD5,0xAB,0x41,0x89,0x28,0xF4,0x25,0xCC,0x52,0x11,0xAD,0x43,
    0x68,0xA6,0x41,0x8B,0x84,0xB5,0xFF,0x2C,0x92,0x4A,0x26,0xD8,0x47,0x6A,0x7C,0x95,
    0x61,0xCC,0xE6,0xCB,0xBB,0x3F,0x47,0x58,0x89,0x75,0xC3,0x75,0xA1,0xD9,0xAF,0xCC,
    0x08,0x73,0x17,0xDC,0xAA,0x9A,0xA2,0x16,0x41,0xD8,0xA2,0x06,0xC6,0x8B,0xFC,0x66,
    0x34,0x9F,0xCF,0x18,0x23,0xA0,0x0A,0x74,0xE7,0x2B,0x27,0x70,0x92,0xE9,0xAF,0x37,
    0xE6,0x8C,0xA7,0xBC,0x62,0x65,0x9C,0xC2,0x08,0xC9,0x88,0xB3,0xF3,0x43,0xAC,0x74,
    0x2C,0x0F,0xD4,0xAF,0xA1,0xC3,0x01,0x64,0x95,0x4E,0x48,0x9F,0xF4,0x35,0x78,0x95,
    0x7A,0x39,0xD6,0x6A,0xA0,0x6D,0x40,0xE8,0x4F,0xA8,0xEF,0x11,0x1D,0xF3,0x1B,0x3F,
    0x3F,0x07,0xDD,0x6F,0x5B,0x19,0x30,0x19,0xFB,0xEF,0x0E,0x37,0xF0,0x0E,0xCD,0x16,
    0x49,0xFE,0x53,0x47,0x13,0x1A,0xBD,0xA4,0xF1,0x40,0x19,0x60,0x0E,0xED,0x68,0x09,
    0x06,0x5F,0x4D,0xCF,0x3D,0x1A,0xFE,0x20,0x77,0xE4,0xD9,0xDA,0xF9,0xA4,0x2B,0x76,
    0x1C,0x71,0xDB,0x00,0xBC,0xFD,0x0C,0x6C,0xA5,0x47,0xF7,0xF6,0x00,0x79,0x4A,0x11,
])


def qmc1_decrypt(data):
    out = bytearray(len(data))
    for i, b in enumerate(data):
        o = i % 0x7FFF if i > 0x7FFF else i
        out[i] = b ^ QMC1_BOX[(o * o + 27) & 0xFF]
    return bytes(out)


def strip_offset_prefix(data):
    head = data[:64]
    nl = head.find(b"\n")
    if nl >= 0 and data[:nl].startswith(b"[offset:"):
        return data[nl + 1:]
    return data


def inflate_any(data):
    for skip in range(0, 9):
        for wbits in (15, -15):
            try:
                plain = zlib.decompress(data[skip:], wbits)
                return skip, wbits, plain
            except Exception:
                pass
    return None

TAG_RE = re.compile(r"\((\d+),(\d+)(?:,(\d+))?\)")



# ---------------- 本地 QRC 缓存 ----------------

QRC_DIR = os.path.join(os.environ.get("APPDATA", ""),
                       "Tencent", "QQMusic", "QQMusicCache", "QQMusicLyricNew")
_CACHE = {}
_PUNCT = re.compile(r"[\s\-_·、,，.。!！?？'\"“”‘’()（）\[\]【】]")


def norm(text):
    return _PUNCT.sub("", (text or "").lower())


def qrc_files():
    try:
        names = os.listdir(QRC_DIR)
    except OSError:
        return []
    return [n for n in names if n.lower().endswith(".qrc")]


def name_parts(fname):
    base = fname[:-8] if fname.lower().endswith("_qm.qrc") else fname[:-4]
    parts = [p.strip() for p in base.split(" - ")]
    artist = parts[0] if parts else ""
    song = parts[1] if len(parts) > 1 else ""
    try:
        dur = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        dur = 0
    return artist, song, dur


def find_qrc(title, artist, duration=None):
    """按歌名/歌手在本地 QQ 音乐歌词缓存里找 QRC。找不到返回 None。"""
    t, a = norm(title), norm(artist)
    if not t or not a:
        return None
    best, best_score = None, -1.0
    try:
        want = float(duration or 0)
    except (TypeError, ValueError):
        want = 0.0
    for fname in qrc_files():
        f_artist, f_song, f_dur = name_parts(fname)
        fs, fa = norm(f_song), norm(f_artist)
        if not fs or not fa:
            continue
        if fs != t and fs not in t and t not in fs:
            continue
        if fa != a and fa not in a and a not in fa:
            continue
        score = 2.0
        if fs == t:
            score += 2.0
        if fa == a:
            score += 2.0
        if want and f_dur:
            score += max(0.0, 3.0 - abs(want - f_dur) / 5.0)
        if score > best_score:
            best, best_score = os.path.join(QRC_DIR, fname), score
    return best


def parse_qrc(text):
    """QRC XML 文本 -> [[行起始ms, 行时长ms, [[字, 字起始ms, 字时长ms], ...]], ...]"""
    i = text.find("<Lyric_1")
    if i < 0:
        return []
    j = text.find('LyricContent="', i)
    if j < 0:
        return []
    j += len('LyricContent="')
    k = text.find('"', j)
    if k < 0:
        return []
    lines = []
    for raw in text[j:k].split("\n"):
        m = re.match(r"^\[(\d+),(\d+)\](.*)$", raw)
        if not m:
            continue
        start, dur, body = int(m.group(1)), int(m.group(2)), m.group(3)
        words = []
        pos = 0
        for wm in TAG_RE.finditer(body):
            seg = body[pos:wm.start()]
            if seg:
                words.append([seg, int(wm.group(1)), int(wm.group(2))])
            pos = wm.end()
        tail = body[pos:]
        if tail.strip():
            words.append([tail, start, dur])
        if words:
            lines.append([start, dur, words])
    return lines


def load_qrc(path):
    try:
        raw = open(path, "rb").read()
    except OSError:
        return []
    data = strip_offset_prefix(qmc1_decrypt(raw))
    if not data or len(data) % 8:
        return []
    got = inflate_any(try_decrypt(data))
    if not got:
        return []
    return parse_qrc(got[2].decode("utf-8", "replace"))


def qrc_for(title, artist, duration=None):
    """带缓存地找并解析 QRC；没有就返回 []。"""
    key = (title or "", artist or "", int(duration or 0))
    if key in _CACHE:
        return _CACHE[key]
    lines = load_saved(title, artist)
    if not lines:
        path = find_qrc(title, artist, duration)
        lines = load_qrc(path) if path else []
    if len(_CACHE) > 60:
        _CACHE.clear()
    _CACHE[key] = lines
    return lines


def to_lrc(lines):
    """QRC 行转成标准 LRC 文本（给不认逐字的界面兜底）。"""
    out = []
    for start, _dur, words in lines:
        text = "".join(w[0] for w in words).strip()
        if not text:
            continue
        out.append("[%02d:%05.2f]%s" % (start // 60000, (start % 60000) / 1000.0, text))
    return "\n".join(out)


# ---------------- 全局缓存 + 在线获取 ----------------

# 可用 TUNEFREE_QRC_DIR 覆盖（便携环境/自测用）
def _default_dir():
    env = os.environ.get("TUNEFREE_QRC_DIR")
    if env:
        return env
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "TuneFree", "qrc")


GLOBAL_DIR = _default_dir()


def set_dir(path):
    """换成调用方指定的缓存根（一般是 <缓存目录>/qrc）。"""
    global GLOBAL_DIR
    if path:
        GLOBAL_DIR = str(path)


def migrate_legacy():
    """把旧版固定目录（%APPDATA%\\TuneFree\\qrc）里的缓存复制到当前目录。

    只补缺，不覆盖；返回复制了几首。幂等，可以每次启动都跑。
    """
    if os.environ.get("TUNEFREE_QRC_DIR"):
        return 0
    legacy = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                          "TuneFree", "qrc")
    try:
        if os.path.normcase(os.path.abspath(legacy)) == os.path.normcase(os.path.abspath(GLOBAL_DIR)):
            return 0
    except OSError:
        return 0
    if not os.path.isdir(legacy):
        return 0
    try:
        os.makedirs(GLOBAL_DIR, exist_ok=True)
    except OSError:
        return 0
    moved = 0
    for name in os.listdir(legacy):
        if not name.lower().endswith(".qrc"):
            continue
        dst = os.path.join(GLOBAL_DIR, name)
        if os.path.exists(dst):
            continue
        try:
            shutil.copy2(os.path.join(legacy, name), dst)
            moved += 1
        except OSError:
            continue
    if moved:
        _CACHE.clear()
    return moved


def forget_cache():
    """清空内存里的解析缓存（文件删掉后调用）。"""
    _CACHE.clear()
SEARCH_URL = "https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg"
PLAY_URL = "https://u.y.qq.com/cgi-bin/musicu.fcg"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36"
_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def slug(title, artist):
    base = "%s - %s" % (artist or "", title or "")
    base = _ILLEGAL.sub("_", base).strip(" ._")
    return (base or "unknown")[:120]


def global_path(title, artist):
    return os.path.join(GLOBAL_DIR, slug(title, artist) + ".qrc")


def load_saved(title, artist):
    try:
        with open(global_path(title, artist), "r", encoding="utf-8", errors="replace") as fh:
            return parse_qrc(fh.read())
    except OSError:
        return []


def has_saved(title, artist):
    """只判断缓存文件在不在，不解析，适合列表里批量判断。"""
    try:
        return os.path.isfile(global_path(title, artist))
    except OSError:
        return False


def save_xml(title, artist, xml):
    """把解出来的 QRC XML 写进全局缓存；成功返回路径，失败返回 None。"""
    if not xml:
        return None
    try:
        os.makedirs(GLOBAL_DIR, exist_ok=True)
        path = global_path(title, artist)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(xml)
        os.replace(tmp, path)
    except OSError:
        return None
    _CACHE.clear()
    return path


def count_saved():
    try:
        return len([n for n in os.listdir(GLOBAL_DIR) if n.lower().endswith(".qrc")])
    except OSError:
        return 0


def _http(url, data=None, timeout=8):
    import json
    import ssl
    import urllib.request
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    headers = {"User-Agent": UA, "Referer": "https://y.qq.com/"}
    if data is not None:
        headers["Content-Type"] = "application/json"
        headers["Origin"] = "https://y.qq.com"
        req = urllib.request.Request(url, data=data, headers=headers)
    else:
        req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _smartbox(query):
    import urllib.parse
    url = (SEARCH_URL + "?key=%s&format=json&inCharset=utf8&outCharset=utf-8"
           "&notice=0&platform=yqq.json&needNewCode=0" % urllib.parse.quote(query))
    data = _http(url, timeout=6)
    return list((((data.get("data") or {}).get("song") or {}).get("itemlist") or []))


def _match_score(cand, title, artist):
    tn, an = norm(cand.get("name") or ""), norm(cand.get("singer") or "")
    t, a = norm(title), norm(artist)
    if not tn or not t:
        return -1.0
    if tn != t and tn not in t and t not in tn:
        return -1.0
    score = 4.0 if tn == t else 1.0
    if a and an:
        if an == a:
            score += 3.0
        elif a in an or an in a:
            score += 1.0
    return score


def _play_lyric(mid):
    import json
    body = json.dumps({
        "comm": {"ct": 24, "cv": 4747474, "uin": "0", "format": "json", "notice": 0, "need_new_code": 1},
        "req_0": {"module": "music.musichallSong.PlayLyricInfo", "method": "GetPlayLyricInfo",
                  "param": {"lrc_t": 0, "qrc": 1, "qrc_t": 0, "roma": 1, "roma_t": 0,
                            "trans": 1, "trans_t": 0, "needSingingAnnotations": False,
                            "type": 0, "songMID": mid, "songMid": mid}},
    }, ensure_ascii=False).encode()
    data = _http(PLAY_URL, data=body, timeout=8)
    info = (data.get("req_0") or {}).get("data") or {}
    return int(data.get("code") or 0), int(info.get("qrc") or 0), info.get("lyric") or ""


def decrypt_hex(hexstr):
    try:
        raw = bytes.fromhex(hexstr)
    except ValueError:
        return ""
    if not raw or len(raw) % 8:
        return ""
    out = bytearray()
    for i in range(0, len(raw), 8):
        out += triple_decrypt_block(raw[i:i + 8])
    got = inflate_any(bytes(out))
    if not got:
        return ""
    return got[2].decode("utf-8", "replace")


def fetch_online(title, artist, duration=None):
    """联网获取逐字歌词。返回 dict(lines, xml, mid, reason)，reason 空表示成功。"""
    title, artist = (title or "").strip(), (artist or "").strip()
    if not title:
        return {"lines": [], "xml": "", "mid": "", "reason": "没有歌名"}
    cands = []
    try:
        if artist:
            cands = _smartbox("%s %s" % (title, artist))
        if not cands:
            cands = _smartbox(title)
    except Exception as exc:  # 网络/解析都可能出错
        return {"lines": [], "xml": "", "mid": "", "reason": "搜索失败：%s" % exc}
    cands = [c for c in cands if c.get("mid")]
    if not cands:
        return {"lines": [], "xml": "", "mid": "", "reason": "没搜到"}
    cands.sort(key=lambda c: -_match_score(c, title, artist))
    best = cands[0]
    if _match_score(best, title, artist) <= 0:
        return {"lines": [], "xml": "", "mid": best.get("mid") or "", "reason": "名字对不上"}
    mid = best["mid"]
    try:
        code, qrc, lyric = _play_lyric(mid)
    except Exception as exc:
        return {"lines": [], "xml": "", "mid": mid, "reason": "接口失败：%s" % exc}
    if code != 0 or not qrc or not lyric:
        return {"lines": [], "xml": "", "mid": mid,
                "reason": "没有逐字（code=%s qrc=%s）" % (code, qrc)}
    xml = decrypt_hex(lyric)
    lines = parse_qrc(xml) if xml else []
    if not lines:
        return {"lines": [], "xml": "", "mid": mid, "reason": "逐字为空"}
    return {"lines": lines, "xml": xml, "mid": mid, "reason": ""}
