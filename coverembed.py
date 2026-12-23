# -*- coding: utf-8 -*-
"""转码时给 MP3 / FLAC 嵌入封面。

- MP3：重写 ID3v2 标签，保留原有帧、去掉旧的 APIC，再写入一张 front cover；
- FLAC：重写 metadata 块，去掉旧的 front cover（PICTURE type 3），在 metadata 末尾补一张；
- 封面：优先用独立的大图缓存 cache/cover_big（1500，逐级退到 300）；
  老缓存 / 本地文件自带的封面兜底；都没有时按歌名联网补拉一次大图。
- 任何一步失败只记日志，绝不影响转码本身。只依赖标准库与 lyrics。
"""

from __future__ import annotations

import logging
import os
import re
import socket
import struct
import tempfile
import threading
import urllib.error
import urllib.request

import lyrics

# QQ 音乐封面档位：1500 起，逐级退到 300。实测 1000/1024/1080/1600/1800/2000/2400/3000 都不存在
BIG_COVER_SIZES = (1500, 1200, 800, 500, 300)
_BIG_URL = "https://y.gtimg.cn/music/photo_new/T002R%dx%dM000%s.jpg"
_HEADERS = {"User-Agent": lyrics.UA, "Referer": "https://y.qq.com/"}
_FETCH_TIMEOUT = 8.0
_COPY_CHUNK = 1024 * 1024

_store_lock = threading.Lock()
_default_store = None


def default_store():
    """懒建一个默认的封面缓存（%LOCALAPPDATA%\\TuneFree\\cache）。"""
    global _default_store
    with _store_lock:
        if _default_store is None:
            _default_store = lyrics.LyricStore(lyrics.default_cache_dir())
        return _default_store


def _sniff_mime(data):
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def _read_cover_file(path):
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return data if data and _sniff_mime(data) else None


# -------------------- 封面来源 --------------------
def fetch_big_cover(albummid, timeout=_FETCH_TIMEOUT):
    """按 albummid 从 QQ 音乐取尽量大的封面：1500 → 1200 → 800 → 500 → 300。

    404 说明这个档位没有，继续退；网络错误直接返回 None（不再一级级白等）。
    """
    if not albummid:
        return None
    for size in BIG_COVER_SIZES:
        url = _BIG_URL % (size, size, albummid)
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            logging.debug("获取 %d 封面失败: HTTP %s（%s）", size, e.code, albummid)
            return None
        except (urllib.error.URLError, socket.timeout, OSError) as e:
            logging.debug("获取 %d 封面失败: %s（%s）", size, e, albummid)
            return None
        if data and _sniff_mime(data):
            return data
    return None


def cover_for(track, allow_network=True, store=None):
    """返回这首歌要嵌入的封面字节（JPEG/PNG），没有返回 None。

    顺序：大图缓存 → 联网补一张大图（本地原文件自带的封面优先，不换图）→ 封面兜底。
    """
    if track is None:
        return None
    title = (getattr(track, "title", "") or "").strip()
    artist = (getattr(track, "artist", "") or "").strip()
    name = getattr(track, "name", "") or ""
    if not title and not artist and name:
        try:
            title, artist = lyrics.split_name(name)
        except Exception:
            title, artist = name, ""
    store = store or default_store()

    # 1. 大图缓存
    if title or artist:
        try:
            busy = store.big_cover_path(title, artist)
        except Exception:
            busy = None
        data = _read_cover_file(busy)
        if data:
            return data

    # 2. 原有的封面兜底：scanner 抽出来的封面，或之前缓存的 300 封面
    local = _read_cover_file(getattr(track, "cover_path", "") or "")
    if local is None and (title or artist):
        try:
            local = _read_cover_file(store.cover_path(title, artist))
        except Exception:
            local = None
    # 本地明文原文件自带的封面尊重它，不去网上换一张（output 产物不算本地原文件）
    if local is not None and getattr(track, "is_plain", False) and not getattr(track, "is_out", False):
        return local

    # 3. 联网补大图
    if allow_network:
        data = _fetch_big_for(track, name, title, artist, store)
        if data:
            return data
    return local


def _fetch_big_for(track, name, title, artist, store):
    keyword = name or " ".join(p for p in (title, artist) if p)
    if not keyword:
        return None
    duration = getattr(track, "duration", None) or None
    try:
        cand = lyrics.match(keyword, duration)
    except Exception as e:
        logging.debug("封面在线匹配失败: %s", e)
        cand = None
    if cand is None or not getattr(cand, "albummid", ""):
        return None
    data = fetch_big_cover(cand.albummid)
    if data and (title or artist):
        try:
            store.write_big_cover(title, artist, data)
        except Exception:
            logging.debug("大图缓存写入失败", exc_info=True)
    return data


# -------------------- 图片尺寸（写 PICTURE 头用） --------------------
_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _image_geometry(data, mime):
    """返回 (宽, 高, 位深)；解析不出来时给 (0, 0, 0)，播放器会自己看图。"""
    try:
        if mime == "image/png":
            if len(data) >= 26 and data[12:16] == b"IHDR":
                w = struct.unpack(">I", data[16:20])[0]
                h = struct.unpack(">I", data[20:24])[0]
                bits = data[24]
                color = data[25]
                channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color, 0)
                return w, h, bits * channels if channels else 0
        elif mime == "image/jpeg":
            i, n = 2, len(data)
            while i + 4 <= n:
                if data[i] != 0xFF:
                    i += 1
                    continue
                while i < n and data[i] == 0xFF:
                    i += 1
                if i >= n:
                    break
                marker = data[i]
                i += 1
                if marker in (0x01, 0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    continue
                if marker == 0xDA:
                    break
                if i + 2 > n:
                    break
                seg_len = (data[i] << 8) | data[i + 1]
                if seg_len < 2:
                    break
                if marker in _SOF_MARKERS and i + 7 <= n:
                    h = (data[i + 3] << 8) | data[i + 4]
                    w = (data[i + 5] << 8) | data[i + 6]
                    return w, h, 24
                i += seg_len
    except Exception:
        pass
    return 0, 0, 0


# -------------------- MP3：ID3v2 APIC --------------------
def _synchsafe(n):
    return bytes(((n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F))


def _read_synchsafe(b):
    return ((b[0] & 0x7F) << 21) | ((b[1] & 0x7F) << 14) | ((b[2] & 0x7F) << 7) | (b[3] & 0x7F)


def _encode_frame(version, fid, payload):
    if version == 4:
        size = _synchsafe(len(payload))
    else:
        size = struct.pack(">I", len(payload))
    return fid + size + b"\x00\x00" + payload


def _parse_id3(f):
    """读 f 开头的 ID3v2.3/v2.4 标签。

    返回 (version 或 None, [(fid, raw_frame)], 标签结束位置)。没标签时返回 (None, [], 0)。
    标签结构看不懂时不猜，直接抛错（调用方记日志并跳过嵌入，文件不动）。
    """
    head = f.read(10)
    if len(head) < 10 or head[:3] != b"ID3":
        return None, [], 0
    ver, flags = head[3], head[5]
    size = _read_synchsafe(head[6:10])
    if ver not in (3, 4):
        raise ValueError("不支持的 ID3v2.%d 标签" % ver)
    if flags & 0x80:
        raise ValueError("ID3 标签带 unsynchronisation，未做处理")
    body = f.read(size)
    if len(body) < size:
        raise ValueError("ID3 标签不完整")
    footer_len = 10 if (flags & 0x10) else 0
    tag_end = 10 + size + footer_len

    pos = 0
    if flags & 0x40:  # 扩展头
        if len(body) < 4:
            raise ValueError("ID3 扩展头不完整")
        if ver == 4:
            pos = _read_synchsafe(body[:4])
        else:
            pos = 4 + struct.unpack(">I", body[:4])[0]
    frames = []
    while pos + 10 <= len(body):
        if body[pos] == 0:  # padding，后面全是 0
            break
        fid = body[pos:pos + 4]
        if not re.match(rb"[A-Z0-9]{4}$", fid):
            break
        if ver == 4:
            fsize = _read_synchsafe(body[pos + 4:pos + 8])
        else:
            fsize = struct.unpack(">I", body[pos + 4:pos + 8])[0]
        end = pos + 10 + fsize
        if fsize <= 0 or end > len(body):
            break
        frames.append((fid, body[pos:end]))
        pos = end
    return ver, frames, tag_end


def embed_mp3_cover(path, cover):
    """给 MP3 写入/替换 APIC 封面（原地原子替换，流式拷贝音频）。成功返回 True。"""
    mime = _sniff_mime(cover)
    if not mime:
        logging.warning("封面不是 JPEG/PNG，跳过给 %s 嵌入", os.path.basename(path))
        return False
    path = str(path)
    folder = os.path.dirname(os.path.abspath(path)) or "."
    tmp = None
    try:
        with open(path, "rb") as f:
            version, frames, tag_end = _parse_id3(f)
            f.seek(tag_end)
            if version is None:
                version = 4                      # 原先没有标签：新建 ID3v2.4
            frames = [item for item in frames if item[0] != b"APIC"]
            # APIC：encoding(0, 有空的 description 所以对 2.3 也合法)、mime、type=3（front cover）、空描述、图片
            payload = b"\x00" + mime.encode("ascii") + b"\x00" + b"\x03" + b"\x00" + cover
            frames.append((b"APIC", _encode_frame(version, b"APIC", payload)))
            body = b"".join(raw for _, raw in frames)
            header = b"ID3" + bytes((version, 0)) + b"\x00" + _synchsafe(len(body))
            fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".",
                                       suffix=".covtmp", dir=folder)
            with os.fdopen(fd, "wb") as out:
                out.write(header)
                out.write(body)
                while True:
                    chunk = f.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
        os.replace(tmp, path)
        tmp = None
        return True
    except Exception as e:
        logging.warning("嵌入 MP3 封面失败（不影响转码）: %s — %s", os.path.basename(path), e)
        return False
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


# -------------------- FLAC：PICTURE --------------------
def _flac_picture_body(cover, mime):
    w, h, depth = _image_geometry(cover, mime)
    mime_b = mime.encode("ascii")
    desc = b""                                   # 空描述
    return (struct.pack(">I", 3)                 # picture type: front cover
            + struct.pack(">I", len(mime_b)) + mime_b
            + struct.pack(">I", len(desc)) + desc
            + struct.pack(">IIII", w, h, depth, 0)  # 宽、高、位深、颜色数
            + struct.pack(">I", len(cover)) + cover)


def embed_flac_cover(path, cover):
    """给 FLAC 写入/替换 front cover PICTURE 块。成功返回 True。"""
    mime = _sniff_mime(cover)
    if not mime:
        logging.warning("封面不是 JPEG/PNG，跳过给 %s 嵌入", os.path.basename(path))
        return False
    path = str(path)
    folder = os.path.dirname(os.path.abspath(path)) or "."
    tmp = None
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"fLaC":
                raise ValueError("不是 FLAC 文件（缺少 fLaC 魔数）")
            blocks = []
            while True:
                hdr = f.read(4)
                if len(hdr) < 4:
                    raise ValueError("FLAC 元数据块不完整")
                last = bool(hdr[0] & 0x80)
                btype = hdr[0] & 0x7F
                blen = int.from_bytes(hdr[1:4], "big")
                body = f.read(blen)
                if len(body) < blen:
                    raise ValueError("FLAC 元数据块被截断")
                blocks.append((btype, body))
                if last:
                    break
            audio_start = f.tell()
            if not blocks or blocks[0][0] != 0:
                raise ValueError("FLAC 缺少 STREAMINFO")

            kept = []
            for btype, body in blocks:
                # 只去掉旧的 front cover，其他图片（比如封底）原样保留
                if btype == 6 and len(body) >= 4 and struct.unpack(">I", body[:4])[0] == 3:
                    continue
                kept.append((btype, body))
            kept.append((6, _flac_picture_body(cover, mime)))

            fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".",
                                       suffix=".covtmp", dir=folder)
            with os.fdopen(fd, "wb") as out:
                out.write(b"fLaC")
                for i, (btype, body) in enumerate(kept):
                    is_last = i == len(kept) - 1
                    head = bytes(((0x80 if is_last else 0) | btype,))
                    out.write(head + len(body).to_bytes(3, "big") + body)
                f.seek(audio_start)
                while True:
                    chunk = f.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
        os.replace(tmp, path)
        tmp = None
        return True
    except Exception as e:
        logging.warning("嵌入 FLAC 封面失败（不影响转码）: %s — %s", os.path.basename(path), e)
        return False
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


# -------------------- 给转码调用方的高层入口 --------------------
def embed_mp3_track(path, track, store=None, allow_network=True):
    """取封面并嵌进 MP3。任何异常都不外抛；成功返回 True。"""
    try:
        data = cover_for(track, allow_network=allow_network, store=store)
        if not data:
            logging.info("没有可用封面，跳过给 %s 嵌入封面", os.path.basename(path))
            return False
        ok = embed_mp3_cover(path, data)
        if ok:
            logging.info("已嵌入封面: %s", os.path.basename(path))
        return ok
    except Exception as e:
        logging.warning("嵌入 MP3 封面失败（不影响转码）: %s — %s",
                        os.path.basename(path), e)
        return False


def embed_flac_track(path, track, store=None, allow_network=True):
    """取封面并嵌进 FLAC。任何异常都不外抛；成功返回 True。"""
    try:
        data = cover_for(track, allow_network=allow_network, store=store)
        if not data:
            logging.info("没有可用封面，跳过给 %s 嵌入封面", os.path.basename(path))
            return False
        ok = embed_flac_cover(path, data)
        if ok:
            logging.info("已嵌入封面: %s", os.path.basename(path))
        return ok
    except Exception as e:
        logging.warning("嵌入 FLAC 封面失败（不影响转码）: %s — %s",
                        os.path.basename(path), e)
        return False
