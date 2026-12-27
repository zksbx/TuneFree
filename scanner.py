"""扫描输入目录：列出所有加密音频，并尽量补上时长与封面。

封面来自文件内嵌的图片（FLAC PICTURE 块 / Ogg METADATA_BLOCK_PICTURE），
所以既能显示得像 QQ 音乐，又不需要联网。

没有连上 QQ音乐时也能扫描：只列文件名和大小，状态标成「未连接」，
连上之后重新扫描一次就能补齐时长和封面。
"""

from __future__ import annotations

import hashlib
import logging
import os

import lyrics
import metainfo

ENCRYPTED_EXTS = (".mflac", ".mgg")
# 明文格式：本地就能播，不需要解密。只认这三种，不再扩张
PLAIN_EXTS = (".flac", ".ogg", ".mp3")

# 读多少字节去解析元信息：绝大多数封面都在 256KB 以内，不够再补读到 1.5MB
_FIRST_READ = 256 * 1024
_SECOND_READ = 1536 * 1024


class Track:
    __slots__ = ("index", "path", "name", "ext", "size", "kind", "duration",
                 "sample_rate", "channels", "bits", "cover_path", "status", "message",
                 "title", "artist", "plain_ext", "output", "output_size", "is_out",
                 "out_kind", "dupes", "tag_meta", "album", "is_plain", "alts",
                 "plain_variants")

    def __init__(self, path, index=0, name_format="title_artist"):
        self.index = index
        self.path = str(path)
        self.name = os.path.splitext(os.path.basename(self.path))[0]
        self.ext = os.path.splitext(self.path)[1].lower()
        self.size = 0
        self.is_plain = self.ext in PLAIN_EXTS
        if self.ext == ".mflac":
            self.kind = "flac"
        elif self.ext == ".mgg":
            self.kind = "ogg"
        elif self.is_plain:
            self.kind = self.ext.lstrip(".")
        else:
            self.kind = "ogg"
        self.alts = []               # 被去重合并掉的明文路径，播放时可选
        self.duration = 0.0
        self.sample_rate = 0
        self.channels = 0
        self.bits = 0
        self.cover_path = ""
        self.status = "pending"      # pending / ready / local / working / done / failed / skipped
        self.message = ""
        self.title, self.artist = lyrics.split_name(self.name, name_format)
        self.tag_meta = False        # 标题/歌手是否来自文件内标签（而非文件名）
        self.album = ""
        self.plain_ext = self.ext if self.is_plain else (".flac" if self.kind == "flac" else ".ogg")
        self.output = ""
        self.output_size = 0
        self.is_out = False
        self.out_kind = ""           # 输出行才有：mp3 / flac
        self.dupes = 0
        # output 独立成品行的多格式来源：{"flac": path, "ogg": path, "mp3": path}
        self.plain_variants = {}


def find_audio(input_dir, exts, exclude_dirs=()):
    """递归找出指定扩展名的音频，按路径排序（稳定，方便对照）。

    exclude_dirs 里的目录整棵跳过：程序自己的 output 目录不能当成曲库，
    否则转出来的 flac/ogg/mp3 会被当成用户歌曲再列一遍。
    """
    excluded = []
    for d in exclude_dirs:
        if d:
            excluded.append(os.path.normcase(os.path.abspath(d)))
    found = []
    for root, dirs, files in os.walk(input_dir):
        if excluded:
            root_abs = os.path.normcase(os.path.abspath(root))
            kept = []
            for name in dirs:
                full = os.path.normcase(os.path.abspath(os.path.join(root, name)))
                if any(full == ex or full.startswith(ex + os.sep) for ex in excluded):
                    continue
                kept.append(name)
            dirs[:] = kept
        for name in files:
            if os.path.splitext(name)[1].lower() in exts:
                found.append(os.path.join(root, name))
    found.sort(key=lambda p: p.lower())
    return found


def find_encrypted(input_dir, exclude_dirs=()):
    """递归找出所有 .mflac / .mgg。"""
    return find_audio(input_dir, ENCRYPTED_EXTS, exclude_dirs)


def find_plain(input_dir, exclude_dirs=()):
    """递归找出所有明文 .flac / .ogg / .mp3。"""
    return find_audio(input_dir, PLAIN_EXTS, exclude_dirs)


# QQ 音乐下不同音质会在文件名后加后缀：_SQ / _HQ / _LQ / _H / _M ...
_QUALITY_SUFFIX = ("_dolby", "_atmos", "_sq", "_hq", "_lq", "_zq", "_h", "_m")


def base_stem(name):
    """去掉音质后缀的花名：「保留 - 郭顶_H」→「保留 - 郭顶」。"""
    text = (name or "").lower()
    while True:
        for suffix in _QUALITY_SUFFIX:
            if text.endswith(suffix) and len(text) > len(suffix):
                text = text[:-len(suffix)]
                break
        else:
            return text


def dedupe(tracks):
    """同一首歌下过多个音质时只留一份：优先无损 .mflac，其次文件更大的。

    明文副本被并掉时记到保留曲目的 alts 上，播放时可以手动选它。
    """
    kept = {}
    order = []
    for track in tracks:
        key = base_stem(track.name)
        old = kept.get(key)
        if old is None:
            kept[key] = track
            order.append(key)
            continue
        if (track.kind == "flac", track.size) > (old.kind == "flac", old.size):
            track.dupes = old.dupes + 1
            merged = list(old.alts)
            if old.is_plain:
                merged.append(old.path)
            track.alts = merged + [p for p in track.alts if p != track.path]
            kept[key] = track
        else:
            old.dupes += 1
            if track.is_plain:
                old.alts.append(track.path)
            old.alts.extend(p for p in track.alts if p not in old.alts)
    result = [kept[key] for key in order]
    for track in result:
        if track.dupes and not track.message:
            track.message = "另有 %d 个低音质副本，已忽略" % track.dupes
    return result


def _cover_cache_path(cover_dir, src_path, mtime):
    key = f"{os.path.abspath(src_path)}|{int(mtime)}".encode("utf-8", "replace")
    digest = hashlib.md5(key).hexdigest()[:16]
    return os.path.join(cover_dir, f"c{digest}.img")


def _save_cover(cover_dir, src_path, mtime, data, mime):
    if not data:
        return ""
    try:
        os.makedirs(cover_dir, exist_ok=True)
        target = _cover_cache_path(cover_dir, src_path, mtime)
        if not os.path.exists(target):
            with open(target, "wb") as f:
                f.write(data)
        return target
    except OSError as e:
        logging.debug("封面缓存写入失败: %s", e)
        return ""


def fill_meta(track, session, cover_dir):
    """读文件头/尾补上时长与封面。失败只记 message，不抛异常。"""
    try:
        mtime = os.path.getmtime(track.path)
    except OSError:
        mtime = 0

    head = session.read_head(track.path, _FIRST_READ)
    info = metainfo.parse_head(head)
    if info is not None and not info.cover and track.size > _FIRST_READ:
        bigger = session.read_head(track.path, min(track.size, _SECOND_READ))
        info2 = metainfo.parse_head(bigger)
        if info2 is not None and info2.cover:
            info = info2

    if info is None:
        track.status = "failed"
        track.message = "读不出音频信息，文件可能没下载完整"
        return track

    track.kind = info.kind or track.kind
    track.plain_ext = ".flac" if track.kind == "flac" else ".ogg"
    # 文件头里有标签就用标签：比按文件名猜「歌手 - 歌名」可靠，
    # 也省得用户为了命名格式在设置里来回切。文件名只在没标签时兜底。
    track.album = info.album or ""
    if info.title or info.artist:
        track.tag_meta = True
        if info.title:
            track.title = info.title
        if info.artist:
            track.artist = info.artist
    track.duration = info.duration
    track.sample_rate = info.sample_rate
    track.channels = info.channels
    track.bits = info.bits
    if info.cover:
        track.cover_path = _save_cover(cover_dir, track.path, mtime, info.cover, info.cover_mime)

    if not track.duration and info.kind in ("ogg", "opus") and info.sample_rate:
        try:
            tail = session.read_tail(track.path, 64 * 1024)
            track.duration = metainfo.ogg_duration_from_tail(tail, info.sample_rate)
        except Exception:
            pass

    track.status = "ready"
    return track


def _local_read(path, limit):
    try:
        with open(path, "rb") as f:
            return f.read(limit)
    except OSError:
        return b""


def _local_tail(path, limit):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > limit:
                f.seek(size - limit)
            return f.read()
    except OSError:
        return b""


def _mp3_cover(path):
    """读 mp3 第一个 APIC 封面帧，返回 (图片字节, mime)。没有就返回 (b"", "")。

    转换后的 output/mp3 自带内嵌封面，本地读出来就不用等联网。
    """
    try:
        import coverembed
        with open(path, "rb") as fh:
            _version, frames, _tag_end = coverembed._parse_id3(fh)
    except Exception:
        return b"", ""
    for fid, raw in frames:
        if fid != b"APIC" or len(raw) < 14:
            continue
        body = raw[10:]
        enc = body[0]
        mime_end = body.find(b"\x00", 1)
        if mime_end < 0 or mime_end + 2 >= len(body):
            continue
        mime = body[1:mime_end].decode("ascii", "ignore")
        pos = mime_end + 2          # 跳过 mime 的 \0 与 picture type
        if enc in (1, 2):           # UTF-16 描述以双 \0 结尾
            while pos + 1 < len(body):
                if body[pos] == 0 and body[pos + 1] == 0 and (pos - (mime_end + 2)) % 2 == 0:
                    pos += 2
                    break
                pos += 1
        else:
            end = body.find(b"\x00", pos)
            if end < 0:
                continue
            pos = end + 1
        data = body[pos:]
        if data and mime:
            return data, mime
    return b"", ""


def fill_plain_meta(track, cover_dir=""):
    """明文音频：本地读文件头补时长/封面/标签，不依赖 QQ音乐连接。

    读不出来也保持「可播放」状态——浏览器和播放器能直接播，不必拦着。
    """
    try:
        mtime = os.path.getmtime(track.path)
    except OSError:
        mtime = 0

    track.status = "local"
    track.message = "本地文件，可直接播放"
    if track.ext == ".mp3":
        track.duration = metainfo.mp3_duration(track.path)
        data, mime = _mp3_cover(track.path)
        if data:
            track.cover_path = _save_cover(cover_dir, track.path, mtime, data, mime)
        return track

    info = metainfo.parse_head(_local_read(track.path, _FIRST_READ))
    if info is not None and not info.cover and track.size > _FIRST_READ:
        info2 = metainfo.parse_head(_local_read(track.path, min(track.size, _SECOND_READ)))
        if info2 is not None and info2.cover:
            info = info2
    if info is None:
        return track

    track.album = info.album or ""
    if info.title or info.artist:
        track.tag_meta = True
        if info.title:
            track.title = info.title
        if info.artist:
            track.artist = info.artist
    track.duration = info.duration
    track.sample_rate = info.sample_rate
    track.channels = info.channels
    track.bits = info.bits
    if info.cover:
        track.cover_path = _save_cover(cover_dir, track.path, mtime, info.cover, info.cover_mime)
    if not track.duration and info.kind in ("ogg", "opus") and info.sample_rate:
        try:
            track.duration = metainfo.ogg_duration_from_tail(
                _local_tail(track.path, 64 * 1024), info.sample_rate)
        except Exception:
            pass
    return track


def scan(input_dir, session=None, cover_dir=None, on_item=None, on_progress=None,
         dedupe_mode=True, name_format="title_artist", allow_plain=True,
         exclude_dirs=()):
    """扫描目录，返回 Track 列表。

    on_item(track)      —— 每扫完一首（含失败）回调一次，界面可以逐行刷新
    on_progress(done, total) —— 进度
    """
    enc_paths = find_encrypted(input_dir, exclude_dirs)
    plain_paths = find_plain(input_dir, exclude_dirs) if allow_plain else []
    entries = [(p, False) for p in enc_paths] + [(p, True) for p in plain_paths]
    total = len(entries)
    tracks = []
    can_read = session is not None and getattr(session, "connected", False)

    for idx, (path, is_plain) in enumerate(entries, 1):
        track = Track(path, index=idx, name_format=name_format)
        try:
            track.size = os.path.getsize(path)
        except OSError:
            track.size = 0

        if is_plain:
            try:
                fill_plain_meta(track, cover_dir or "")
            except Exception as e:
                track.status = "local"
                track.message = "本地文件，可直接播放"
                logging.debug("读取明文 %s 的信息失败: %s", track.name, e)
        elif can_read:
            try:
                fill_meta(track, session, cover_dir or "")
            except Exception as e:
                track.status = "failed"
                track.message = str(e)
                logging.warning("读取 %s 的信息失败: %s", track.name, e)
        else:
            track.status = "pending"
            track.message = "未连接 QQ音乐，暂时只显示文件名"

        tracks.append(track)
        if on_item is not None:
            try:
                on_item(track)
            except Exception:
                logging.debug("扫描回调出错", exc_info=True)
        if on_progress is not None:
            try:
                on_progress(idx, total)
            except Exception:
                logging.debug("进度回调出错", exc_info=True)

    return dedupe(tracks) if dedupe_mode else tracks
