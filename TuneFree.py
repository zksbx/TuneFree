import sys
import os
import re
import html
import time
import json
import math
import colorsys
import locale
import shutil
import socket
import subprocess
import zipfile
import threading
import urllib.request
import urllib.parse
import urllib.error
import http.cookiejar
import gzip
import io
import webbrowser
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from PySide6.QtCore import *
from PySide6.QtWidgets import *
from PySide6.QtGui import *
from _paper_v2 import (PALETTE_LIGHT, PALETTE_DARK, OLD_PALETTE, remap_paper,
                       paint_shell, PAPER_QSS, pill_style, make_now_playing_badge, grain_pixmap)


AFDIAN_URL = "https://ifdian.net/a/TuneFree"
SUPPORT_IMG_NAMES = ("赞赏码.png", "docs/support.png", "support.png")


# -------------------- 中文排序 --------------------
def _init_collate():
    """让「歌曲」「歌手」按拼音排，而不是按 Unicode 码位乱序。"""
    for name in ("Chinese_China.54936", "Chinese (Simplified)_China.936", ""):
        try:
            got = locale.setlocale(locale.LC_COLLATE, name)
        except Exception:
            continue
        if got and got.upper() not in ("C", "POSIX"):
            return True
    return False


# 只在导入时设一次 locale，中文排序靠它；结果本身后面用不到
_init_collate()

_COLLATE_CACHE = {}


def collate(text):
    """把字符串转成可比较的排序键（中文按拼音）。"""
    text = text or ""
    hit = _COLLATE_CACHE.get(text)
    if hit is not None:
        return hit
    try:
        key = locale.strxfrm(text)
    except Exception:
        key = text.lower()
    if len(_COLLATE_CACHE) > 20000:
        _COLLATE_CACHE.clear()
    _COLLATE_CACHE[text] = key
    return key


# -------------------- 后端与播放 --------------------
import locale
import logging
import logging.handlers
import metainfo
import tempfile

import lyrics
import qrc_lyric
import main
from player import Player
import scanner
import session as qsession
from hotkeys import MediaKeyHook
from miniplayer import MiniPlayer



# -------------------- 项目信息 --------------------
try:  # 版本号统一放在 version.py，老版本打包里没有这个文件就退回内置值
    from version import (
        VERSION, GITHUB_URL, GITHUB_RELEASES_URL, GITHUB_LATEST_API,
        GITHUB_LATEST_PAGE, VERSION_JSON_URLS, QQ_GROUP, DOWNLOAD_URL,
        SITE_URL, SITE_PRIMARY, SITE_PAGE, LANZOU_URL, LANZOU_PWD,
    )
except Exception:  # pragma: no cover
    VERSION = "3.2.5"
    DOWNLOAD_URL = ""
    LANZOU_URL = ""
    LANZOU_PWD = ""
    SITE_URL = "https://zksbx.github.io/TuneFree/"
    SITE_PRIMARY = SITE_URL
    SITE_PAGE = SITE_PRIMARY.rstrip("/") + "/tunefree.html"
    GITHUB_REPO = "zksbx/TuneFree"
    GITHUB_URL = "https://github.com/" + GITHUB_REPO
    GITHUB_RELEASES_URL = GITHUB_URL + "/releases"
    GITHUB_LATEST_API = "https://api.github.com/repos/" + GITHUB_REPO + "/releases/latest"
    GITHUB_LATEST_PAGE = GITHUB_RELEASES_URL + "/latest"
    VERSION_JSON_URLS = [
        "https://cdn.jsdelivr.net/gh/" + GITHUB_REPO + "@main/version.json",
        "https://raw.githubusercontent.com/" + GITHUB_REPO + "/main/version.json",
    ]
    QQ_GROUP = "1067975918"

# 设置页「使用帮助」打开官网的帮助章节（docs/tunefree.html 里的 #help）
HELP_URL = SITE_PAGE + "#help"

# 赞赏 / 赞助相关（不是下载渠道，别和 DOWNLOAD_URL 混）
AFDIAN_URL = "https://ifdian.net/a/TuneFree"
# 赞赏码图片可能放的几个位置，按顺序找
SUPPORT_IMG_NAMES = ("赞赏码.png", "docs/support.png", "support.png")


# -------------------- 工具函数 --------------------
def app_dir():
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def log_path():
    """日志文件：%LOCALAPPDATA%\\TuneFree\\logs\\tunefree.log（打包前后同一个位置）。"""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "TuneFree", "logs", "tunefree.log")


def setup_logging():
    """把 logging 同时写到文件和控制台；重复调用无副作用。"""
    root = logging.getLogger()
    if any(isinstance(h, logging.FileHandler) for h in root.handlers):
        return log_path()
    path = log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            path, maxBytes=2 * 1024 * 1024, backupCount=1, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
        handler.setLevel(logging.INFO)
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    except Exception:
        pass
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        root.addHandler(logging.StreamHandler())
    logging.info("===== TuneFree %s 启动 =====", VERSION)
    return path


def resource_dirs():
    """找随程序附带的文件（图标、图片、说明）：先看 exe 同级，再看打包出来的 _internal 目录。"""
    dirs = [app_dir()]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        d = Path(meipass)
        if d not in dirs:
            dirs.append(d)
    return dirs


def app_icon():
    """程序图标：ICO 优先（多尺寸，标题栏/任务栏都清晰），没有就退回 PNG。"""
    for base in resource_dirs():
        for name in ("tunefree.ico", "tunefree.png"):
            path = base / name
            if not path.is_file():
                continue
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return None


def make_settings():
    """优先写注册表；注册表写不了时退回 ini 文件，保证主题/路径真的能被记住。"""
    native = QSettings("TuneFree", "TuneFree")
    try:
        native.setValue("_probe", 1)
        native.remove("_probe")
        native.sync()
        if native.status() == QSettings.NoError:
            return native, ""
    except Exception:
        pass

    candidates = [app_dir() / "TuneFree.ini"]
    cfg = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    if cfg:
        candidates.append(Path(cfg) / "TuneFree.ini")
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            alt = QSettings(str(path), QSettings.IniFormat)
            alt.setValue("_probe", 1)
            alt.remove("_probe")
            alt.sync()
            if alt.status() == QSettings.NoError:
                return alt, str(path)
        except Exception:
            continue
    return native, ""


def explain_exit_code(code):
    """把后端异常返回码翻成能照着做的话；已经是人话的消息就原样返回。"""
    try:
        code = int(code)
    except (TypeError, ValueError):
        return str(code or "").strip()
    if code in (4294967283, -13):
        return ("拒绝访问(EACCES)。常见原因：杀毒软件拦下了 ffmpeg.exe，或输出的 .mp3 正被"
                "播放器/网盘同步占用。把 TuneFree 整个文件夹加入杀软白名单再试一次。")
    if code in (4294967295, -1):
        return "后端异常退出，通常是 QQ音乐版本不匹配或注入被拦截，请看日志里的报错行。"
    if code in (4294967294, -2):
        return "找不到文件，可能解密产物被移走，或输入目录路径失效。"
    if code > 2147483647:
        return f"系统层错误(0x{code:08X})，多半是杀毒软件/安全软件拦截了程序运行。"
    return ""


# -------------------- 更新检查 --------------------
def parse_version(text):
    """把 v2.1.2 / 2.1.2-beta 这类字符串换成能比较大小的元组。"""
    nums = re.findall(r"\d+", str(text or ""))
    if not nums:
        return (0,)
    return tuple(int(x) for x in nums[:3])


def _http_json(url, timeout):
    req = urllib.request.Request(url, headers={
        "User-Agent": "TuneFree/" + VERSION,
        "Accept": "application/vnd.github+json, application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def md_to_html(notes):
    """把 Releases 里的 markdown 说明转成弹窗能直接显示的 HTML。

    只覆盖常见写法：标题、列表、粗体、行内代码、链接、代码块、分隔线。
    转义在切分之后做，链接里的 & 之类的字符才不会坏。
    """
    text = (notes or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return ""
    if "<!--" in text:  # issue 模板里的注释标记
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)

    def inline(raw):
        s = html.escape(raw)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', s)
        s = re.sub(r"(?<![\"'>=])(https?://[^\s<]+)", r'<a href="\1">\1</a>', s)
        return s

    blocks = []
    bullet_open = False
    code_open = False
    code_lines = []

    def close_bullet():
        nonlocal bullet_open
        if bullet_open:
            blocks.append("</ul>")
            bullet_open = False

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if code_open:
                blocks.append("<pre>%s</pre>" % html.escape("\n".join(code_lines)))
                code_open = False
                code_lines = []
            else:
                close_bullet()
                code_open = True
            continue
        if code_open:
            code_lines.append(line)
            continue
        s = line.strip()
        if not s:
            close_bullet()
            continue
        if s.startswith("#"):
            close_bullet()
            level = min(3, len(s) - len(s.lstrip("#")))
            blocks.append("<h%d>%s</h%d>" % (level + 1, inline(s.lstrip("#").strip()), level + 1))
            continue
        if s in ("---", "***", "___"):
            close_bullet()
            blocks.append("<hr>")
            continue
        if re.match(r"^[-*+]\s+", s):
            if not bullet_open:
                blocks.append("<ul>")
                bullet_open = True
            blocks.append("<li>%s</li>" % inline(re.sub(r"^[-*+]\s+", "", s)))
            continue
        if re.match(r"^\d+[.)]\s+", s):
            close_bullet()
            blocks.append("<p>%s</p>" % inline(s))
            continue
        close_bullet()
        blocks.append("<p>%s</p>" % inline(s))
    close_bullet()
    if code_open and code_lines:
        blocks.append("<pre>%s</pre>" % html.escape("\n".join(code_lines)))
    return "".join(blocks)


def fetch_latest_release(timeout=4.0):
    """查最新版本，返回 (版本号, 链接, 更新说明)；全都拿不到就返回 None。

    先问 GitHub Releases，连不上再退到 jsDelivr 上的 version.json——
    国内不挂梯子访问 api.github.com 经常超时，备用源是给这种用户兜底的。
    """
    try:
        data = _http_json(GITHUB_LATEST_API, timeout)
        tag = data.get("tag_name") or ""
        if tag:
            return (str(tag).lstrip("vV"),
                    data.get("html_url") or GITHUB_LATEST_PAGE,
                    (data.get("body") or "").strip())
    except Exception:
        pass

    for url in VERSION_JSON_URLS:
        try:
            data = _http_json(url, timeout)
            ver = data.get("version") or ""
            if ver:
                return (str(ver).lstrip("vV"),
                        data.get("url") or GITHUB_LATEST_PAGE,
                        (data.get("notes") or "").strip())
        except Exception:
            continue
    return None


class UpdateChecker(QObject):
    """后台线程里查版本，结果用信号发回界面线程，绝不让界面卡住。"""

    found = Signal(str, str, str)   # 版本号, 链接, 更新说明
    failed = Signal(str)            # 失败原因

    def check(self, timeout=4.0):
        threading.Thread(target=self._run, args=(timeout,), daemon=True).start()

    def _run(self, timeout):
        try:
            info = fetch_latest_release(timeout)
        except Exception as e:  # 兜底，线程里绝不能抛出去
            self.failed.emit(str(e) or "未知错误")
            return
        if info:
            self.found.emit(info[0], info[1], info[2])
        else:
            self.failed.emit("连不上更新服务器")


# -------------------- 自动更新 --------------------
def can_self_update():
    """只有打包后的 exe 才能原地覆盖自己；源码运行就老老实实跳浏览器。"""
    return bool(getattr(sys, "frozen", False)) and os.name == "nt"


# -------------------- 蓝奏云（自动更新优先走这里） --------------------
_LANZOU_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
_LANZOU_ACW_POS = [0x0f, 0x23, 0x1d, 0x18, 0x21, 0x10, 0x1, 0x26, 0xa, 0x9, 0x13, 0x1f,
                   0x28, 0x1b, 0x16, 0x17, 0x19, 0xd, 0x6, 0xb, 0x27, 0x12, 0x14, 0x8,
                   0xe, 0x15, 0x20, 0x1a, 0x2, 0x1e, 0x7, 0x4, 0x11, 0x5, 0x3, 0x1c,
                   0x22, 0x25, 0xc, 0x24]
_LANZOU_ACW_KEY = "3000176000856006061501533003690027800375"


def _lanzou_acw_cookie(arg1):
    """阿里云 ESA 的 acw_sc__v2：arg1 按固定位置重排后与 key 逐字节异或。"""
    q = [""] * len(_LANZOU_ACW_POS)
    for x, y in enumerate(str(arg1)):
        for z, pos in enumerate(_LANZOU_ACW_POS):
            if pos == x + 1:
                q[z] = y
                break
    u = "".join(q)
    if len(u) < 2:
        return ""
    return "".join("%02x" % (int(u[i:i + 2], 16) ^ int(_LANZOU_ACW_KEY[i:i + 2], 16))
                   for i in range(0, len(u) - len(u) % 2, 2))


def fetch_lanzou_zip(version, timeout=15.0):
    """从蓝奏云最新版分享页解析出本版本 zip 的真直链。

    返回 {"url": 真直链, "referer": 调直链用的 fake 页}；分享页里文件名
    不是 TuneFree-v<version>-win64.zip、或任何一步没走通时返回空字符串。
    """
    if not LANZOU_URL:
        return ""
    want = "TuneFree-v%s-win64.zip" % str(version).lstrip("vV")
    base = LANZOU_URL.split("/", 3)
    site = "/".join(base[:3]) if len(base) >= 3 else LANZOU_URL.rstrip("/")
    jar = http.cookiejar.CookieJar()

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    no_redirect = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar), _NoRedirect())

    def _req(url, referer="", data=None, follow=True):
        headers = {"User-Agent": _LANZOU_UA}
        if referer:
            headers["Referer"] = referer
        if data is not None:
            headers["X-Requested-With"] = "XMLHttpRequest"
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            data = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers)
        op = opener if follow else no_redirect
        try:
            with op.open(req, timeout=timeout) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def _text(raw, headers):
        if raw[:2] == b"\x1f\x8b" and (headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
        return raw.decode("utf-8", "replace")

    def _loc(headers):
        for k, v in headers.items():
            if k.lower() == "location":
                return v
        return ""

    try:
        _, raw, hdrs = _req(LANZOU_URL)
        page = _text(raw, hdrs)
        if want.lower() not in page.lower():
            logging.info("蓝奏云分享页里没有 %s，交给 GitHub", want)
            return ""
        m = re.search(r'src="(/fn\?[^"]+)"', page)
        if not m:
            return ""
        _, raw, hdrs = _req(site + m.group(1), referer=LANZOU_URL)
        fn_html = _text(raw, hdrs)
        m_sign = re.search(r"var\s+wp_sign\s*=\s*'([^']*)'", fn_html)
        m_ajax = re.search(r"var\s+ajaxdata\s*=\s*'([^']*)'", fn_html)
        m_fid = re.search(r"ajaxfiles\.php\?file=(\d+)", fn_html)
        if not (m_sign and m_ajax and m_fid):
            return ""
        _, raw, hdrs = _req(
            site + "/ajaxfiles.php?file=" + m_fid.group(1), referer=LANZOU_URL,
            data={"action": "downprocess", "websignkey": m_ajax.group(1),
                  "signs": m_ajax.group(1), "sign": m_sign.group(1),
                  "websign": "", "kd": "1", "ves": "1"})
        info = json.loads(_text(raw, hdrs))
        if str(info.get("zt")) != "1" or not info.get("url"):
            return ""
        dom = str(info.get("dom") or site).rstrip("/")
        fake = dom + "/file/" + str(info.get("url"))

        def _hit():
            status, raw, hdrs = _req(fake, referer=LANZOU_URL, follow=False)
            return status, hdrs, raw

        status, hdrs, raw = _hit()
        loc = _loc(hdrs)
        if loc:
            return {"url": loc, "referer": fake}
        txt = _text(raw, hdrs)
        if "arg1=" in txt and "acw_sc__v2" in txt:
            m = re.search(r"arg1='([0-9A-Fa-f]+)'", txt)
            if not m:
                return ""
            ck = _lanzou_acw_cookie(m.group(1))
            if not ck:
                return ""
            host = urllib.parse.urlparse(fake).hostname or ".lanrar.com"
            try:
                jar.set_cookie(http.cookiejar.Cookie(
                    0, "acw_sc__v2", ck, None, False, host, True, False, "/",
                    True, False, None, True, None, None, {}))
            except Exception:
                pass
            status, hdrs, raw = _hit()
            loc = _loc(hdrs)
            if loc:
                return {"url": loc, "referer": fake}
            txt = _text(raw, hdrs)
        if "网络异常" in txt:
            m_file = re.search(r"'file'\s*:\s*'([^']+)'", txt)
            m_sign = re.search(r"'sign'\s*:\s*'([^']+)'", txt)
            if not (m_file and m_sign):
                return ""
            time.sleep(2)  # 蓝奏云要求等 2 秒，否则返回 ?SignError
            check_api = fake.split("/file/")[0] + "/file/ajax.php"
            _, raw, hdrs = _req(check_api, referer=fake,
                                data={"file": m_file.group(1), "el": "2", "sign": m_sign.group(1)},
                                follow=False)
            try:
                j = json.loads(_text(raw, hdrs))
            except Exception:
                return ""
            direct = str(j.get("url") or "")
            if not direct or "SignError" in direct:
                return ""
            if direct.startswith("/"):
                direct = fake.split("/file/")[0] + direct
            return {"url": direct, "referer": fake}
        return ""
    except Exception:
        logging.info("蓝奏云解析更新包失败", exc_info=True)
        return ""


def fetch_release_zip(version, timeout=6.0):
    """找指定版本的 zip 包地址：GitHub Releases 的 assets 里挑第一个 .zip。"""
    try:
        data = _http_json(GITHUB_LATEST_API, timeout)
    except Exception:
        return ""
    tag = str(data.get("tag_name") or "").lstrip("vV")
    if tag and parse_version(tag) != parse_version(version):
        return ""
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith(".zip"):
            return str(asset.get("browser_download_url") or "")
    return ""


def download_file(url, target, on_progress=None, cancel=None, timeout=30,
                  referer="", user_agent=""):
    """流式下载，边下边报进度；返回 True 表示拿到了完整文件。"""
    headers = {"User-Agent": user_agent or ("TuneFree/" + VERSION)}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            with open(target, "wb") as fh:
                while True:
                    if cancel is not None and cancel():
                        return False
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if on_progress is not None:
                        on_progress(done, total)
    except Exception as e:
        logging.warning("下载更新包失败: %s", e)
        return False
    return done > 0


def stage_update(zip_path, version):
    """把更新包解到临时目录，返回 TuneFree.exe 所在的那层目录。"""
    root = os.path.join(cache_root(), "update", version)
    if os.path.isdir(root):
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            raise ValueError("压缩包损坏：%s" % bad)
        zf.extractall(root)
    if os.path.isfile(os.path.join(root, "TuneFree.exe")):
        return root
    for name in os.listdir(root):
        sub = os.path.join(root, name)
        if os.path.isdir(sub) and os.path.isfile(os.path.join(sub, "TuneFree.exe")):
            return sub
    raise ValueError("更新包里没找到 TuneFree.exe")


def write_update_script(source_dir, target_dir, exe_name="TuneFree.exe"):
    """写一个「等本进程退出后覆盖安装」的 bat，返回脚本路径。

    Windows 不让运行中的 exe 覆盖自己，只能把活交给外部脚本：
    死等本进程 PID 消失 → 再等 exe 真正解锁 → robocopy 覆盖 → 按内容校验 → 启动新版。

    旧版只等 PID 消失就 robocopy，进程刚退或杀毒软件扫包时 TuneFree.exe 还锁着，
    `/R:2` 等 2 秒就跳过：_internal 全换新、exe 还是旧版，脚本照常启动旧 exe，
    用户看到的就是「更新了但版本没变」。现在复制后按内容核对，失败则保留
    TuneFree.exe.new，由程序下次启动补装。
    bat 里有中文路径，必须 GBK + CRLF，否则 cmd 会乱码。
    """
    import tempfile

    pid = os.getpid()
    script = os.path.join(tempfile.gettempdir(), "TuneFree_update_%d.bat" % pid)
    tune = os.path.join(target_dir, exe_name)
    lines = [
        "@echo off",
        "chcp 936 >nul",
        'set "TARGET=%s"' % target_dir,
        'set "SOURCE=%s"' % source_dir,
        'set "TUNE=%s"' % tune,
        "set /a TRIES=0",
        ":wait",
        'tasklist /FI "PID eq %d" 2>nul | find "%d" >nul' % (pid, pid),
        "if not errorlevel 1 (",
        "  timeout /t 1 /nobreak >nul",
        "  goto wait",
        ")",
        ":wait_unlock",
        "set /a TRIES+=1",
        "if %TRIES% GTR 60 goto failed",
        '(call )>>"%TUNE%" 2>nul && goto copy_files',
        "timeout /t 1 /nobreak >nul",
        "goto wait_unlock",
        ":copy_files",
        'robocopy "%SOURCE%" "%TARGET%" /E /IS /IT /R:30 /W:1 /NFL /NDL /NJH /NJS /NC /NS >nul',
        'fc /b "%SOURCE%\\TuneFree.exe" "%TUNE%" >nul 2>&1',
        "if errorlevel 1 goto failed",
        'start "" "%TUNE%"',
        'rd /s /q "%SOURCE%"',
        'start "" /b cmd /c "timeout /t 2 >nul & del /f /q ""%~f0"""',
        "exit /b 0",
        ":failed",
        '> "%TARGET%\\更新未完成.txt" echo TuneFree.exe 被占用，本次更新没换成功。',
        '>> "%TARGET%\\更新未完成.txt" echo 新版已放到 TuneFree.exe.new，下次启动主程序会自动补装。',
        'if exist "%SOURCE%\\TuneFree.exe" copy /y "%SOURCE%\\TuneFree.exe" "%TUNE%.new" >nul 2>&1',
        'start "" "%TUNE%"',
        'start "" /b cmd /c "timeout /t 2 >nul & del /f /q ""%~f0"""',
        "exit /b 1",
    ]
    with open(script, "w", encoding="gbk", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return script


def _apply_pending_update():
    """启动时补装上次没换成的 TuneFree.exe.new。

    Windows 不允许覆盖运行中的 exe，但允许给它改名：先把当前 exe 改名成
    .old，再把 .new 就位，下次启动就是新版。只在打包版生效。
    """
    if not getattr(sys, "frozen", False):
        return False
    exe = Path(sys.executable)
    new = exe.with_name(exe.name + ".new")
    if not new.is_file():
        return False
    old = exe.with_name(exe.name + ".old")
    try:
        if old.exists():
            old.unlink()
    except OSError:
        pass
    try:
        os.rename(exe, old)
        os.replace(new, exe)
    except OSError:
        logging.warning("补装 TuneFree.exe.new 失败", exc_info=True)
        return False
    try:
        (exe.parent / "更新未完成.txt").unlink()
    except OSError:
        pass
    logging.info("已补装更新包：%s", new)
    return True


class UpdateDownloader(QObject):
    """后台把更新包下下来并解压，进度用信号回界面线程。"""

    progress = Signal(int, int)     # 已下载字节, 总字节（0 表示未知）
    stage = Signal(str)             # 当前在干什么
    finished = Signal(bool, str)    # 成功?, 解压后的目录 / 失败原因

    def __init__(self, version, zip_path, parent=None):
        super().__init__(parent)
        self.version = version
        self.zip_path = zip_path
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _try_download(self, url, label, referer="", user_agent=""):
        """下载一个地址（先清掉上次的半成品），再确认拿到的是 zip。"""
        try:
            if os.path.exists(self.zip_path):
                os.remove(self.zip_path)
        except OSError:
            pass
        self.stage.emit("正在从%s下载…" % label)
        ok = download_file(
            url, self.zip_path,
            on_progress=lambda done, total: self.progress.emit(done, total),
            cancel=lambda: self._cancel,
            timeout=45, referer=referer, user_agent=user_agent,
        )
        if ok:
            try:
                with open(self.zip_path, "rb") as fh:
                    ok = fh.read(2) == b"PK"
            except OSError:
                ok = False
        return ok

    def _run(self):
        self.stage.emit("正在查找更新包…")
        ok = False
        had_link = False
        try:
            link = fetch_lanzou_zip(self.version)
        except Exception:
            link = ""
        if link:
            had_link = True
            ok = self._try_download(link["url"], "蓝奏云",
                                    referer=link.get("referer", ""),
                                    user_agent=_LANZOU_UA)
        if self._cancel:
            self.finished.emit(False, "已取消")
            return
        if not ok:
            # 蓝奏云没解析到或下载失败，回退 GitHub Releases
            try:
                zip_url = fetch_release_zip(self.version)
            except Exception:
                zip_url = ""
            if zip_url:
                had_link = True
                ok = self._try_download(zip_url, "GitHub")
            if self._cancel:
                self.finished.emit(False, "已取消")
                return
        if not ok:
            if had_link:
                self.finished.emit(False, "下载失败，检查网络后再试一次")
            else:
                self.finished.emit(False, "找不到安装包地址，可能是网络被挡住了")
            return
        self.stage.emit("正在解压…")
        try:
            source = stage_update(self.zip_path, self.version)
        except Exception as e:
            self.finished.emit(False, str(e) or "解压失败")
            return
        self.finished.emit(True, source)


# -------------------- 样式表 --------------------
LIGHT_STYLESHEET = """
QMainWindow, QWidget#central, QWidget#body { background: #f7f7f4; }

QDialog { background: #ffffff; color: #26251e; }
QDialog QLabel { color: #26251e; }

QFrame#topBar {
    background: #ffffff;
    border-bottom: 1px solid #e6e5e0;
}
QLabel#metaText { color: #807d72; font-size: 9.5pt; }

QPushButton#folderBtn {
    background: #fafaf7;
    border: 1px solid #e6e5e0;
    border-radius: 10px;
    color: #3f3d35;
    padding: 0 12px;
    font-size: 9.5pt;
    text-align: left;
}
QPushButton#folderBtn:hover { background: #ffffff; border-color: #cfcdc4; }

QPushButton#startBtn {
    background: #2f6bff;
    border: none;
    border-radius: 10px;
    color: #ffffff;
    font-size: 10pt;
    font-weight: 600;
    padding: 0 18px;
}
QPushButton#startBtn:hover { background: #2459e0; }
QPushButton#startBtn:pressed { background: #1d49c2; }
QPushButton#startBtn:disabled { background: #c9d5ee; color: #ffffff; }

QPushButton#ghostBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    color: #5a5852;
    font-size: 9.5pt;
    padding: 0 10px;
}
QPushButton#ghostBtn:hover { background: #f1f0ea; color: #26251e; }
QPushButton#ghostBtn:pressed { background: #e9e8e1; }
QPushButton#ghostBtn:checked { background: #fdece5; color: #cf4a12; }
QPushButton#updatePill { background: #fdece5; border: 1px solid #f6d3bf; border-radius: 16px;
    padding: 0 12px; color: #cf4a12; font-size: 11.5px; }
QPushButton#updatePill:hover { background: #f9d8c6; }
QPushButton#updatePill[ready="true"] { background: #e6f4ea; border-color: transparent; color: #2f7d4f; }

QLabel#connPill {
    background: #f4f3ee;
    border: 1px solid #e6e5e0;
    border-radius: 14px;
    color: #807d72;
    font-size: 9pt;
    padding: 3px 10px;
}
QLabel#connPill[ok="true"] { background: #edf5f1; border-color: #cfe6dc; color: #1f8a65; }
QLabel#connPill[ok="false"] { background: #f4f3ee; border-color: #ddd8cb; color: #807d72; }

QComboBox#bitrate, QComboBox#nameFormat {
    background: #ffffff;
    border: 1px solid #e6e5e0;
    border-radius: 10px;
    color: #3f3d35;
    font-size: 9pt;
    padding: 0 6px 0 11px;
    min-width: 74px;
}
QComboBox#bitrate:hover, QComboBox#nameFormat:hover { border-color: #cfcdc4; }
QComboBox#bitrate::drop-down { border: none; width: 16px; }
QComboBox#nameFormat::drop-down { border: none; width: 22px; }
QComboBox#nameFormat::down-arrow { image: url({CARET}); width: 11px; height: 11px; }
QComboBox#bitrate QAbstractItemView, QComboBox#nameFormat QAbstractItemView {
    background: #ffffff;
    border: 1px solid #e6e5e0;
    border-radius: 10px;
    color: #3f3d35;
    outline: 0;
    padding: 4px;
    selection-background-color: #fdece5;
    selection-color: #cf4a12;
}

QTreeWidget#sideTree {
    background: #ffffff;
    border: none;
    border-right: 1px solid #e6e5e0;
    color: #3f3d35;
    font-size: 9.5pt;
    outline: 0;
    padding: 8px 6px;
}
QWidget#listWrap { background: #f7f7f4; }

QListView#trackView {
    background: #ffffff;
    border: none;
    outline: 0;
}
QListView#trackView::item { border: none; }

QFrame#drawer {
    background: #ffffff;
    border-left: 1px solid #e6e5e0;
}
QLabel#drawerTitle { color: #26251e; font-size: 10pt; font-weight: 600; }
QLabel#drawerHint { color: #8b877c; font-size: 8.5pt; }
QLabel#fieldLabel { color: #5a5852; font-size: 9pt; }

QLineEdit#search, QLineEdit#numInput, QSpinBox#numInput {
    background: #fafaf7;
    border: 1px solid #e6e5e0;
    border-radius: 10px;
    color: #26251e;
    font-size: 9.5pt;
    padding: 6px 9px;
    selection-background-color: #26251e;
    selection-color: #ffffff;
}
QLineEdit#search:focus, QSpinBox#numInput:focus { border-color: #b9b5a8; background: #ffffff; }

QCheckBox { color: #4C5052; font-size: 9.5pt; spacing: 8px; padding: 1px 0; }
QCheckBox::indicator {
    margin: 0 1px; width: 16px; height: 16px;
    border: 1px solid #CAC5B8;
    border-radius: 5px;
    background: #FCFAF5;
}
QCheckBox::indicator:hover { border-color: #B3551D; background: #F5E8DC; }
QCheckBox::indicator:pressed { background: #DDBFA8; }
QCheckBox::indicator:checked { background: #B3551D; border-color: #B3551D; image: url({CHECK}); }
QCheckBox::indicator:checked:hover { background: #8D4316; border-color: #8D4316; }
QCheckBox::indicator:disabled { background: #F5F2EA; border-color: #EAE6DB; }
QCheckBox:disabled { color: #959891; }

QPushButton#primaryBtn {
    background: #26251e;
    border: none;
    border-radius: 10px;
    color: #ffffff;
    font-size: 9.5pt;
    font-weight: 600;
    padding: 7px 14px;
}
QPushButton#primaryBtn:hover { background: #3b3930; }
QPushButton#secondaryBtn {
    background: #fafaf7;
    border: 1px solid #e6e5e0;
    border-radius: 10px;
    color: #4a4841;
    font-size: 9.5pt;
    padding: 7px 14px;
}
QPushButton#secondaryBtn:hover { background: #f1f0ea; }

QFrame#playerBar {
    background: #ffffff;
    border-top: 1px solid #e6e5e0;
}
QLabel#nowCover {
    background: #eeece4;
    border-radius: 12px;
}
QFrame#divider { background: #e6e5e0; border: none; }
QLabel#nowTitle { color: #26251e; font-size: 10pt; font-weight: 600; }
QLabel#nowArtist { color: #8b877c; font-size: 8.5pt; }

QPushButton#playBtn {
    background: #26251e;
    border: none;
    border-radius: 20px;
    color: #ffffff;
}
QPushButton#playBtn:hover { background: #3b3930; }
QPushButton#roundBtn {
    background: transparent;
    border: none;
    border-radius: 16px;
    color: #5a5852;
    font-family: "Segoe UI Symbol";
    font-size: 11pt;
}
QPushButton#roundBtn:hover { background: #f1f0ea; color: #26251e; }

QLabel#timeText { color: #8b877c; font-size: 8.5pt; }

QSlider#seek::groove:horizontal, QSlider#volume::groove:horizontal {
    height: 4px;
    background: #e6e5e0;
    border-radius: 2px;
}
QSlider#seek::sub-page:horizontal, QSlider#volume::sub-page:horizontal {
    background: #26251e;
    border-radius: 2px;
}
QSlider#volume::sub-page:horizontal { background: #c9c4b6; }
QSlider#seek::handle:horizontal, QSlider#volume::handle:horizontal {
    width: 12px; height: 12px;
    margin: -4px 0;
    border-radius: 6px;
    background: #ffffff;
    border: 1px solid #b9b5a8;
}
QSlider#seek::handle:horizontal:hover, QSlider#volume::handle:horizontal:hover {
    border-color: #26251e;
}

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px 2px 2px 0;
}
QScrollBar::handle:vertical {
    background: #dbd8ce;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: #c6c2b6; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 0 2px 2px 2px;
}
QScrollBar::handle:horizontal {
    background: #dbd8ce;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* 侧边栏的滚动条：细一点、颜色压下去，别跟导航抢视线 */
QTreeWidget#sideTree QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 4px 2px 4px 0;
    border: none;
}
QTreeWidget#sideTree QScrollBar::handle:vertical {
    background: #d5cfc0;
    border-radius: 3px;
    min-height: 32px;
}
QTreeWidget#sideTree QScrollBar::handle:vertical:hover { background: #b7b0a0; }
QTreeWidget#sideTree QScrollBar::handle:vertical:pressed { background: #a29b8a; }
QTreeWidget#sideTree QScrollBar::add-line:vertical,
QTreeWidget#sideTree QScrollBar::sub-line:vertical { height: 0; background: none; border: none; }
QTreeWidget#sideTree QScrollBar::add-page:vertical,
QTreeWidget#sideTree QScrollBar::sub-page:vertical { background: none; }

QToolTip {
    background: #26251e;
    color: #ffffff;
    border: none;
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 9pt;
}
"""

UI_EXTRA_LIGHT = """
QLabel#selCount { color: #cf4a12; font-size: 8.4pt; font-weight: 600; }
QTreeView::indicator, QTreeWidget::indicator {
    width: 16px; height: 16px; border: 1px solid #CAC5B8; border-radius: 5px; background: #FCFAF5;
}
QTreeView::indicator:hover, QTreeWidget::indicator:hover { border-color: #B3551D; }
QTreeView::indicator:checked, QTreeWidget::indicator:checked {
    background: #B3551D; border-color: #B3551D; image: url({CHECK});
}
QTreeView::indicator:indeterminate, QTreeWidget::indicator:indeterminate {
    background: #959891; border-color: #959891; image: url({DASH});
}
QFrame#optPanel { background: #ffffff; border: 1px solid #e6e5e0; border-radius: 14px; }
QLabel#optTitle { color: #26251e; font-size: 10pt; font-weight: 600; }
QLabel#optHint { color: #8b877c; font-size: 8.4pt; }
QRadioButton { color: #4C5052; font-size: 9.2pt; spacing: 8px; padding: 2px 0; }
QRadioButton::indicator {
    margin: 0 1px; width: 16px; height: 16px; border: 1px solid #CAC5B8; border-radius: 8px; background: #FCFAF5;
}
QRadioButton::indicator:hover { border-color: #B3551D; }
QRadioButton::indicator:checked {
    border: 1px solid #B3551D;
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 #FCFAF5, stop:0.34 #FCFAF5, stop:0.44 #B3551D, stop:1 #B3551D);
}
QRadioButton::indicator:disabled { border-color: #EAE6DB; background: #F5F2EA; }
QRadioButton:disabled { color: #959891; }

QMessageBox { background: #f7f7f4; }
QMessageBox QLabel { color: #26251e; }
QMessageBox QPushButton {
    background: #f2f1ec;
    color: #26251e;
    border: 1px solid #e0ded6;
    border-radius: 8px;
    padding: 6px 18px;
    min-width: 68px;
    min-height: 20px;
}
QMessageBox QPushButton:hover { background: #e9e8e1; }
QMessageBox QPushButton:pressed { background: #dedcd4; }

QMenu {
    background: #ffffff;
    color: #26251e;
    border: 1px solid #e6e5e0;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 7px 18px;
    border-radius: 6px;
    font-size: 9pt;
}
QMenu::item:selected { background: #f2f1ec; }
QMenu::item:disabled { color: #b7b3a7; }
QMenu::separator { height: 1px; background: #efece5; margin: 5px 10px; }

/* 设置页 */
QDialog#settingsDlg { background: #f7f7f4; }
QScrollArea#setScroll { background: transparent; border: none; }
QWidget#setBody { background: transparent; }
QFrame#setCard { background: #ffffff; border: 1px solid #eceae2; border-radius: 12px; }
QLabel#setCap { color: #26251e; font-size: 10pt; font-weight: 600; }
QLabel#setHint { color: #8b877c; font-size: 8.2pt; }
QLabel#setLabel { color: #3f3d35; font-size: 8.8pt; }
QLabel#setValue { color: #8b877c; font-size: 8.8pt; }
QPushButton#schemeChip {
    background: #fafaf7;
    border: 1px solid #e6e5e0;
    border-radius: 9px;
    color: #5a5852;
    font-size: 9pt;
    font-weight: 600;
}
QPushButton#schemeChip:hover { background: #f2f1ec; }
QPushButton#schemeChip:checked {
    background: #fdece5;
    border-color: #f0c9b5;
    color: #cf4a12;
}
QSlider#setSlider::groove:horizontal { height: 4px; background: #eceae2; border-radius: 2px; }
QSlider#setSlider::sub-page:horizontal { background: #cf4a12; border-radius: 2px; }
QSlider#setSlider::handle:horizontal {
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: #ffffff;
    border: 1px solid #cfcdc4;
}
QSlider#setSlider::handle:horizontal:hover { border-color: #cf4a12; }
/* 卡片里的实心小按钮：「检查更新」「使用帮助」得看得出能点 */
QPushButton#setBtn {
    background: #ffffff;
    border: 1px solid #e2e0d8;
    border-radius: 8px;
    color: #3f3d35;
    font-size: 9pt;
    padding: 0 13px;
}
QPushButton#setBtn:hover { background: #faf9f5; border-color: #cfcdc4; color: #26251e; }
QPushButton#setBtn:pressed { background: #f1f0ea; }
QPushButton#setBtn:disabled { color: #b3afa4; border-color: #ecebe4; background: #fbfaf7; }

/* 更新弹窗：说明用小字号，进度条跟设置页滑块一个调子 */
QDialog#updateDlg { background: #ffffff; }
QLabel#updateNotes { color: #26251e; font-size: 9.4pt; }
QTextBrowser#updateNotes { background: transparent; border: none; color: #26251e; font-size: 9.4pt; }
QProgressBar#updateBar { background: #f2f1ec; border: none; border-radius: 3px; }
QProgressBar#updateBar::chunk { background: #cf4a12; border-radius: 3px; }

/* ---- 晨雾：淡蓝渐变页面，侧栏与列表面板是半透明白卡片 ---- */
QWidget#central { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f9fbff, stop:0.55 #eef2f9, stop:1 #e9eefa); }
QFrame#topBar { background: rgba(255, 255, 255, 0.86); border-bottom: 1px solid #e3e7ef; }
QFrame#listWrap { background: rgba(255, 255, 255, 0.90); }
QFrame#playerBar { background: rgba(255, 255, 255, 0.90); border-top: 1px solid #e3e7ef; }
"""

UI_EXTRA_DARK = """
QLabel#sideCap { color: #75797d; font-size: 8.4pt; font-weight: 600; letter-spacing: 1px; }
QFrame#selBar { background: #131d26; border-radius: 8px; }
QLabel#selCount { color: #57c1ff; font-size: 8.4pt; font-weight: 600; }
QPushButton#iconBtn { background: transparent; border: none; border-radius: 9px; color: #9c9c9d; font-size: 12pt; }
QPushButton#iconBtn:hover { background: #17181b; color: #f4f4f6; }
QPushButton#iconBtn:pressed { background: #202224; }
QPushButton#starBtn, QPushButton#supportBtn {
    background: #121212;
    border: 1px solid #242728;
    border-radius: 10px;
    color: #a9aaac;
    font-size: 9.5pt;
    padding: 0 11px;
}
QPushButton#starBtn:hover { background: #1e1a12; border-color: #3b3320; color: #ffc533; }
QPushButton#supportBtn:hover { background: #1e1419; border-color: #3c2229; color: #ff8fa8; }
QLabel#supportTitle { color: #f4f4f6; font-size: 13pt; font-weight: 600; }
QLabel#supportSub { color: #9c9c9d; font-size: 9pt; }
QLabel#supportDesc { color: #cdcdcd; font-size: 9pt; }
QFrame#supportCard { background: #17181b; border: 1px solid #242728; border-radius: 14px; }
QLabel#fieldCap { color: #75797d; font-size: 8pt; }
QLabel#changeHint { color: #5f6367; font-size: 8pt; }
QTreeWidget#sideTree { background: transparent; border: none; outline: none; font-size: 9.2pt; color: #cdcdcd; padding: 2px 0px; }
QTreeWidget#sideTree::branch { background: transparent; border: none; }
QTreeView::indicator, QTreeWidget::indicator {
    width: 16px; height: 16px; border: 1px solid #3B4041; border-radius: 5px; background: #121416;
}
QTreeView::indicator:hover, QTreeWidget::indicator:hover { border-color: #E88C52; }
QTreeView::indicator:checked, QTreeWidget::indicator:checked {
    background: #E88C52; border-color: #E88C52; image: url({CHECK});
}
QTreeView::indicator:indeterminate, QTreeWidget::indicator:indeterminate {
    background: #8B8D86; border-color: #8B8D86; image: url({DASH});
}
QFrame#optPanel { background: #121212; border: 1px solid #242728; border-radius: 14px; }
QLabel#optTitle { color: #f4f4f6; font-size: 10pt; font-weight: 600; }
QLabel#optHint { color: #75797d; font-size: 8.4pt; }
QRadioButton { color: #B3B2AA; font-size: 9.2pt; spacing: 8px; padding: 2px 0; }
QRadioButton::indicator {
    margin: 0 1px; width: 16px; height: 16px; border: 1px solid #3B4041; border-radius: 8px; background: #121416;
}
QRadioButton::indicator:hover { border-color: #E88C52; }
QRadioButton::indicator:checked {
    border: 1px solid #E88C52;
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 #121416, stop:0.34 #121416, stop:0.44 #E88C52, stop:1 #E88C52);
}
QRadioButton::indicator:disabled { border-color: #24292A; background: #202426; }
QRadioButton:disabled { color: #6D706B; }

QMessageBox { background: #0d0d0d; }
QMessageBox QLabel { color: #f4f4f6; }
QMessageBox QPushButton {
    background: #17181b;
    color: #f4f4f6;
    border: 1px solid #262a2e;
    border-radius: 8px;
    padding: 6px 18px;
    min-width: 68px;
    min-height: 20px;
}
QMessageBox QPushButton:hover { background: #202227; }
QMessageBox QPushButton:pressed { background: #2a2d33; }

QMenu {
    background: #141518;
    color: #f4f4f6;
    border: 1px solid #262a2e;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 7px 18px;
    border-radius: 6px;
    font-size: 9pt;
}
QMenu::item:selected { background: #202227; }
QMenu::item:disabled { color: #5f6469; }
QMenu::separator { height: 1px; background: #23262a; margin: 5px 10px; }

/* 设置页 */
QDialog#settingsDlg { background: #07080a; }
QFrame#setHead { background: #0d0d0d; border-bottom: 1px solid #1c1e21; }
QLabel#setTitle { color: #f4f4f6; font-size: 15pt; font-weight: 600; }
QLabel#setSub { color: #9c9c9d; font-size: 8.6pt; }
QScrollArea#setScroll { background: transparent; border: none; }
QWidget#setBody { background: transparent; }
QFrame#setCard { background: #121316; border: 1px solid #1f2226; border-radius: 12px; }
QLabel#setCap { color: #f4f4f6; font-size: 10pt; font-weight: 600; }
QLabel#setHint { color: #9c9c9d; font-size: 8.2pt; }
QLabel#setLabel { color: #d3d4d6; font-size: 8.8pt; }
QLabel#setValue { color: #9c9c9d; font-size: 8.8pt; }
QPushButton#schemeChip {
    background: #17181b;
    border: 1px solid #262a2e;
    border-radius: 9px;
    color: #c7c8ca;
    font-size: 9pt;
    font-weight: 600;
}
QPushButton#schemeChip:hover { background: #1e2024; }
QPushButton#schemeChip:checked {
    background: #14242f;
    border-color: #2b4b60;
    color: #57c1ff;
}
QSlider#setSlider::groove:horizontal { height: 4px; background: #24272b; border-radius: 2px; }
QSlider#setSlider::sub-page:horizontal { background: #57c1ff; border-radius: 2px; }
QSlider#setSlider::handle:horizontal {
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: #d8d9db;
    border: 1px solid #3a3f44;
}
QSlider#setSlider::handle:horizontal:hover { border-color: #57c1ff; }
QFrame#setFoot { background: #0d0d0d; border-top: 1px solid #1c1e21; }
/* 卡片里的实心小按钮：「检查更新」「使用帮助」得看得出能点 */
QPushButton#setBtn {
    background: #16181c;
    border: 1px solid #2a2d31;
    border-radius: 8px;
    color: #e8e8ea;
    font-size: 9pt;
    padding: 0 13px;
}
QPushButton#setBtn:hover { background: #1c1f23; border-color: #3a3f44; color: #ffffff; }
QPushButton#setBtn:pressed { background: #202428; }
QPushButton#setBtn:disabled { color: #5c6065; border-color: #1e2023; background: #101113; }

/* 更新弹窗：说明用小字号，进度条跟设置页滑块一个调子 */
QDialog#updateDlg { background: #0d0d0d; }
QLabel#updateNotes { color: #f4f4f6; font-size: 9.4pt; }
QTextBrowser#updateNotes { background: transparent; border: none; color: #f4f4f6; font-size: 9.4pt; }
QProgressBar#updateBar { background: #17181b; border: none; border-radius: 3px; }
QProgressBar#updateBar::chunk { background: #57c1ff; border-radius: 3px; }

/* ---- 石墨：整窗纯黑，面板是极浅的一层，只用 1px 线分界 ---- */
QWidget#central { background: #000000; }
QFrame#topBar { background: #000000; border-bottom: 1px solid #1b1b1f; }
QFrame#listWrap { background: #0b0b0d; }
QFrame#playerBar { background: #0b0b0d; border-top: 1px solid #1b1b1f; }
"""

DARK_STYLESHEET = """
QMainWindow, QWidget#central, QWidget#body { background: #07080a; }

QDialog { background: #121212; color: #f4f4f6; }
QDialog QLabel { color: #f4f4f6; }

QFrame#topBar {
    background: #0d0d0d;
    border-bottom: 1px solid #1c1e21;
}
QLabel#metaText { color: #9c9c9d; font-size: 9.5pt; }

QPushButton#folderBtn {
    background: #121212;
    border: 1px solid #242728;
    border-radius: 10px;
    color: #cdcdcd;
    padding: 0 12px;
    font-size: 9.5pt;
    text-align: left;
}
QPushButton#folderBtn:hover { background: #17181b; border-color: #34383b; }

QPushButton#startBtn {
    background: #a78bfa;
    border: none;
    border-radius: 10px;
    color: #0b0b0d;
    font-size: 10pt;
    font-weight: 600;
    padding: 0 18px;
}
QPushButton#startBtn:hover { background: #b9a4ff; }
QPushButton#startBtn:pressed { background: #9172f0; }
QPushButton#startBtn:disabled { background: #241d3d; color: #6f6a86; }

QPushButton#ghostBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    color: #a9aaac;
    font-size: 9.5pt;
    padding: 0 10px;
}
QPushButton#ghostBtn:hover { background: #17181b; color: #f4f4f6; }
QPushButton#ghostBtn:pressed { background: #202224; }
QPushButton#ghostBtn:checked { background: #14242f; color: #7fd0ff; }
QPushButton#updatePill { background: #2a1f14; border: 1px solid #4a3620; border-radius: 16px;
    padding: 0 12px; color: #ffb277; font-size: 11.5px; }
QPushButton#updatePill:hover { background: #3a2a1a; }
QPushButton#updatePill[ready="true"] { background: #14242f; border-color: transparent; color: #7fd0ff; }

QLabel#connPill {
    background: #121212;
    border: 1px solid #242728;
    border-radius: 14px;
    color: #9c9c9d;
    font-size: 9pt;
    padding: 3px 10px;
}
QLabel#connPill[ok="true"] { background: #10251c; border-color: #1d4635; color: #59d499; }
QLabel#connPill[ok="false"] { background: #121212; border-color: #2e3134; color: #9c9c9d; }


QWidget#listWrap { background: #07080a; }

QListView#trackView {
    background: #0b0c0e;
    border: none;
    outline: 0;
}
QListView#trackView::item { border: none; }

QLabel#drawerHint { color: #75797d; font-size: 8.5pt; }
QLabel#fieldLabel { color: #a9aaac; font-size: 9pt; }

QLineEdit#search, QLineEdit#numInput, QSpinBox#numInput {
    background: #121212;
    border: 1px solid #242728;
    border-radius: 10px;
    color: #f4f4f6;
    font-size: 9.5pt;
    padding: 6px 9px;
    selection-background-color: #ffffff;
    selection-color: #000000;
}
QLineEdit#search:focus, QSpinBox#numInput:focus { border-color: #3d4145; background: #17181b; }

QCheckBox { color: #B3B2AA; font-size: 9.5pt; spacing: 8px; padding: 1px 0; }
QCheckBox::indicator {
    margin: 0 1px; width: 16px; height: 16px;
    border: 1px solid #3B4041;
    border-radius: 5px;
    background: #121416;
}
QCheckBox::indicator:hover { border-color: #E88C52; background: #33261F; }
QCheckBox::indicator:pressed { background: #5C4331; }
QCheckBox::indicator:checked { background: #E88C52; border-color: #E88C52; image: url({CHECK}); }
QCheckBox::indicator:checked:hover { background: #FFB381; border-color: #FFB381; }
QCheckBox::indicator:disabled { background: #202426; border-color: #24292A; }
QCheckBox:disabled { color: #6D706B; }

QPushButton#primaryBtn {
    background: #ffffff;
    border: none;
    border-radius: 10px;
    color: #000000;
    font-size: 9.5pt;
    font-weight: 600;
    padding: 7px 14px;
}
QPushButton#primaryBtn:hover { background: #e8e8e8; }
QPushButton#secondaryBtn {
    background: #121212;
    border: 1px solid #242728;
    border-radius: 10px;
    color: #cdcdcd;
    font-size: 9.5pt;
    padding: 7px 14px;
}
QPushButton#secondaryBtn:hover { background: #17181b; }

QFrame#playerBar {
    background: #0d0d0d;
    border-top: 1px solid #1c1e21;
}
QLabel#nowCover {
    background: #17181b;
    border-radius: 12px;
}
QFrame#divider { background: #1c1e21; border: none; }
QLabel#nowTitle { color: #f4f4f6; font-size: 10pt; font-weight: 600; }
QLabel#nowArtist { color: #75797d; font-size: 8.5pt; }


QLabel#timeText { color: #75797d; font-size: 8.5pt; }

QSlider#seek::groove:horizontal, QSlider#volume::groove:horizontal {
    height: 4px;
    background: #242728;
    border-radius: 2px;
}
QSlider#seek::sub-page:horizontal, QSlider#volume::sub-page:horizontal {
    background: #57c1ff;
    border-radius: 2px;
}
QSlider#volume::sub-page:horizontal { background: #4a4e52; }
QSlider#seek::handle:horizontal, QSlider#volume::handle:horizontal {
    width: 12px; height: 12px;
    margin: -4px 0;
    border-radius: 6px;
    background: #f4f4f6;
    border: 1px solid #0d0d0d;
}
QSlider#seek::handle:horizontal:hover, QSlider#volume::handle:horizontal:hover {
    background: #ffffff;
}

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px 2px 2px 0;
}
QScrollBar::handle:vertical {
    background: #242728;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: #34383b; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 0 2px 2px 2px;
}
QScrollBar::handle:horizontal {
    background: #242728;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* 侧边栏的滚动条：细一点、颜色压下去，别跟导航抢视线 */
QTreeWidget#sideTree QScrollBar::add-line:vertical,
QTreeWidget#sideTree QScrollBar::add-page:vertical,

QToolTip {
    background: #f4f4f6;
    color: #0d0d0d;
    border: none;
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 9pt;
}
"""
_CHECK_ICON = ""
_DASH_ICON = ""
_CHECK_ICON_DARK = ""
_DASH_ICON_DARK = ""


def cover_pixmap(source, size, dpr=1.0, radius=0):
    """把封面缩到 size 逻辑像素，并按屏幕缩放比给足物理像素。

    以前直接 scaled(size, size) 就完事，125% / 150% 缩放的屏幕上等于拿 36px 的图
    去铺 54 个物理像素，看着发虚；这里按 dpr 渲染再标回逻辑尺寸，画的时候 1:1。
    """
    raw = QPixmap(source) if isinstance(source, str) else source
    if raw is None or raw.isNull():
        return None
    dpr = float(dpr or 1.0)
    target = max(1, int(round(size * dpr)))
    pix = raw.scaled(target, target, Qt.KeepAspectRatioByExpanding,
                     Qt.SmoothTransformation)
    if pix.width() != target or pix.height() != target:
        pix = pix.copy(max(0, (pix.width() - target) // 2),
                       max(0, (pix.height() - target) // 2), target, target)
    if radius:
        pix = round_pixmap(pix, radius * dpr)
    pix.setDevicePixelRatio(dpr)
    return pix


def round_pixmap(pix, radius):
    """把图片裁成圆角，避免在卡片里出现直角白块。"""
    if pix.isNull():
        return pix
    out = QPixmap(pix.size())
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pix.width(), pix.height()), radius, radius)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pix)
    painter.end()
    return out


def check_icon_path(dark=False):
    """把勾选用的对勾画成 PNG 存到缓存目录，QSS 里引用它。

    浅色主题底色是深橙，用白勾；深色主题底色是亮橙，白勾看不清，
    改用接近页面底色的深勾。
    """
    global _CHECK_ICON, _CHECK_ICON_DARK
    if dark:
        if not _CHECK_ICON_DARK:
            _CHECK_ICON_DARK = _glyph_icon("check", "#1A1D1F")
        return _CHECK_ICON_DARK
    if not _CHECK_ICON:
        _CHECK_ICON = _glyph_icon("check")
    return _CHECK_ICON


def dash_icon_path(dark=False):
    """半选态用的一条横线，配色同勾。"""
    global _DASH_ICON, _DASH_ICON_DARK
    if dark:
        if not _DASH_ICON_DARK:
            _DASH_ICON_DARK = _glyph_icon("dash", "#1A1D1F")
        return _DASH_ICON_DARK
    if not _DASH_ICON:
        _DASH_ICON = _glyph_icon("dash")
    return _DASH_ICON


_CARET_ICONS = {}


def caret_icon_path(dark=False):
    """下拉箭头：QSS 没法画三角形，就画成 PNG 让 QSS 引用。"""
    key = "dark" if dark else "light"
    hit = _CARET_ICONS.get(key)
    if hit is not None:
        return hit
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    path = os.path.join(base, "TuneFree", "cache", "caret_%s.png" % key)
    try:
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            pm = QPixmap(22, 22)
            pm.fill(QColor(0, 0, 0, 0))
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor("#9c9c9d" if dark else "#6f6b62"), 2.2)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.drawPolyline([QPointF(6.5, 9.0), QPointF(11.0, 13.4), QPointF(15.5, 9.0)])
            p.end()
            pm.save(path, "PNG")
    except Exception:
        _CARET_ICONS[key] = ""
        return ""
    url = path.replace(os.sep, "/")
    _CARET_ICONS[key] = url
    return url


def _glyph_icon(kind, color="#ffffff"):
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    name = kind if color.upper() == "#FFFFFF" else "%s_%s" % (kind, color.lstrip("#").upper())
    path = os.path.join(base, "TuneFree", "cache", "%s.png" % name)
    try:
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            pm = QPixmap(28, 28)
            pm.fill(QColor(0, 0, 0, 0))
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor(color), 3.4)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            if kind == "check":
                p.drawPolyline([QPointF(7.0, 14.4), QPointF(12.0, 19.4), QPointF(21.0, 9.2)])
            else:
                p.drawLine(QPointF(7.5, 14.0), QPointF(20.5, 14.0))
            p.end()
            # 缓存目录写不进去时宁可返回空、让 QSS 用纯色块兜底，
            # 也不要给 QSS 一个不存在的图片路径（那样勾直接不显示）。
            if not pm.save(path, "PNG"):
                return ""
        elif os.path.getsize(path) <= 0:
            return ""
    except Exception:
        return ""
    return path.replace(os.sep, "/")


# -------------------- 配色 --------------------
PALETTE_BASE = {
    "light": dict(PALETTE_LIGHT),
    "dark": dict(PALETTE_DARK),
}

PALETTE = {name: dict(colors) for name, colors in PALETTE_BASE.items()}

# 沉浸页歌词两色：单独存，不放进 PALETTE_BASE —— 换色时 apply_theme_overrides
# 会拿色板去替换 QSS，纯白色值（#ffffff）混进去会把整张界面的白都改掉。
LYRIC_DEFAULTS = {"on": "#6aa8ff", "off": "#ffffff"}
LYRIC_COLORS = dict(LYRIC_DEFAULTS)

STATUS_TEXT = {
    "pending": "待转换", "ready": "待转换", "working": "处理中",
    "done": "已完成", "failed": "失败", "skipped": "已跳过", "local": "本地",
}

# -------------------- 配色方案 --------------------
SCHEME_SLOTS = 3          # 最多允许用户存几套自定义配色
SCHEME_EDIT_KEYS = ("bg", "panel", "fg", "sub", "line", "accent",
                    "lyric_on", "lyric_off")
SCHEME_EDIT_LABELS = {
    "bg": "背景", "panel": "面板 / 卡片", "fg": "正文",
    "sub": "次要文字", "line": "分割线", "accent": "强调色",
    "lyric_on": "歌词 · 已唱", "lyric_off": "歌词 · 未唱",
}
_SCHEME_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clean_scheme(entry):
    """把一条自定义配色洗干净；结构不对就退回空槽。"""
    if not isinstance(entry, dict):
        return None
    base = entry.get("base")
    if base not in ("light", "dark"):
        return None
    colors = {}
    raw = entry.get("colors")
    if isinstance(raw, dict):
        for name in SCHEME_EDIT_KEYS:
            value = raw.get(name)
            if isinstance(value, str) and _SCHEME_COLOR_RE.match(value):
                colors[name] = value.lower()
    return {"base": base, "colors": colors, "name": str(entry.get("name") or "")}


def load_scheme_slots(settings):
    """读最多 3 套自定义配色；坏掉的槽位当作空位。"""
    slots = []
    raw = settings.value("ui/schemes", "") if settings is not None else ""
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except Exception:
            data = []
        if isinstance(data, list):
            for entry in data[:SCHEME_SLOTS]:
                slots.append(_clean_scheme(entry))
    while len(slots) < SCHEME_SLOTS:
        slots.append(None)
    return slots


def save_scheme_slots(settings, slots):
    data = list(slots[:SCHEME_SLOTS])
    while len(data) < SCHEME_SLOTS:
        data.append(None)
    try:
        settings.setValue("ui/schemes", json.dumps(data, ensure_ascii=False))
        settings.sync()
    except Exception:
        logging.debug("保存自定义配色失败", exc_info=True)


def resolve_scheme(scheme_id, slots):
    """方案 id → (基底 light|dark, 覆盖色)。空槽/坏 id 退回浅色。"""
    if scheme_id in ("light", "dark"):
        return scheme_id, {}
    text = str(scheme_id or "")
    if text.startswith("custom"):
        try:
            index = int(text[6:])
        except (TypeError, ValueError):
            return "light", {}
        if 0 <= index < len(slots) and slots[index]:
            slot = slots[index]
            return slot["base"], dict(slot.get("colors") or {})
    return "light", {}


def _mix_color(front, back, ratio):
    """按比例把 front 混进 back，用来从强调色推浅底。"""
    f, b = QColor(front), QColor(back)
    if not f.isValid() or not b.isValid():
        return ""
    return QColor(
        int(round(f.red() * ratio + b.red() * (1 - ratio))),
        int(round(f.green() * ratio + b.green() * (1 - ratio))),
        int(round(f.blue() * ratio + b.blue() * (1 - ratio))),
    ).name()


def scheme_colors(base, colors):
    """展开自定义颜色：只改强调色时，浅底和选中底色自动跟着调，
    不然会出现「字变绿了、胶囊还是橙的」这种半吊子效果。"""
    out = dict(colors or {})
    accent = out.get("accent")
    if accent:
        panel = PALETTE[base]["panel"]
        out.setdefault("accent_soft", _mix_color(accent, panel, 0.12))
        out.setdefault("sel", _mix_color(accent, panel, 0.07))
    return out


def _split_lyric_colors(colors):
    """把歌词两色从方案色里摘出来：它们不进 PALETTE_BASE，也不参与 QSS 替换。"""
    rest = {}
    lyric = {}
    for key, value in (colors or {}).items():
        if key in ("lyric_on", "lyric_off"):
            lyric[key] = value
        else:
            rest[key] = value
    return rest, lyric


def apply_lyric_colors(colors):
    """歌词两色独立生效；只做 QColor 校验，合法才采纳。"""
    for key, default in LYRIC_DEFAULTS.items():
        value = (colors or {}).get("lyric_" + key) or default
        if _SCHEME_COLOR_RE.match(str(value or "")):
            LYRIC_COLORS[key] = str(value).lower()


_FONT_SIZE_RE = re.compile(r"font-size:\s*([0-9]*\.?[0-9]+)pt")


def scale_qss_fonts(qss, factor):
    """主界面字号整体缩放：QSS 里所有 font-size 一起乘系数。"""
    try:
        factor = float(factor)
    except (TypeError, ValueError):
        return qss
    if abs(factor - 1.0) < 0.005:
        return qss

    def repl(match):
        try:
            size = float(match.group(1)) * factor
        except ValueError:
            return match.group(0)
        return "font-size: %.2fpt" % max(6.0, min(40.0, size))

    return _FONT_SIZE_RE.sub(repl, qss)


def cache_root(settings=None):
    """封面、歌词缓存放在哪。用户换过位置就用他的。"""
    custom = ""
    if settings is not None:
        try:
            custom = str(settings.value("cache/root", "") or "").strip()
        except Exception:
            custom = ""
    if custom:
        return Path(custom)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "TuneFree" / "cache"


def dir_size(path):
    """目录占多大（清缓存时给用户看个数）。"""
    total = 0
    try:
        for name in os.listdir(path):
            full = os.path.join(path, name)
            try:
                total += os.path.getsize(full) if os.path.isfile(full) else dir_size(full)
            except OSError:
                continue
    except OSError:
        return 0
    return total

def _version_key(name):
    """把文件名/目录名里的版本号数字段抽出来排序用，3.1.10 排在 3.1.9 后面。"""
    return tuple(int(p) for p in re.findall(r"\d+", name))


def prune_update_cache(update_dir, keep=2):
    """更新缓存只留最新的 keep 个版本（含刚下好的那个），旧包和旧解压目录都删掉。"""
    try:
        if not update_dir or not os.path.isdir(update_dir):
            return 0
        names = os.listdir(update_dir)
    except OSError:
        return 0
    zips = sorted(
        (n for n in names
         if n.lower().startswith("tunefree-") and n.lower().endswith(".zip")),
        key=_version_key, reverse=True)
    keep_zips = set(zips[:keep])
    keep_vers = {os.path.splitext(n)[0][len("TuneFree-"):] for n in keep_zips}
    removed = 0
    for n in zips:
        if n in keep_zips:
            continue
        try:
            os.remove(os.path.join(update_dir, n))
            removed += 1
        except OSError:
            pass
    for n in names:
        full = os.path.join(update_dir, n)
        if not os.path.isdir(full) or n in keep_vers:
            continue
        if not re.fullmatch(r"\d+(?:\.\d+)+", n):
            continue
        try:
            shutil.rmtree(full, ignore_errors=True)
            removed += 1
        except OSError:
            pass
    return removed


STATUS_STYLE = {
    "pending": ("chip", "pill_fg"),
    "ready": ("chip", "pill_fg"),
    "working": ("accent_soft", "accent"),
    "done": ("ok_soft", "ok"),
    "failed": ("fail_soft", "fail"),
    "skipped": ("chip", "sub"),
    "local": ("ok_soft", "ok"),
}

# 文件名识别格式：文件名里哪一段是歌名、哪一段是歌手
NAME_FORMATS = (
    ("title_artist", "歌名 - 歌手"),
    ("artist_title", "歌手 - 歌名"),
    ("title_only", "只有歌名"),
)

def split_name_by_format(stem, mode):
    """按用户选的文件名格式拆成 (歌名, 歌手)；「只有歌名」时歌手留空。

    具体规则（含尾部 _H 之类的音质后缀处理）统一放在 lyrics.split_name，
    这里只做转发，免得两处逻辑各改一半。
    """
    return lyrics.split_name(stem, mode)

# 列表列宽（表头与 delegate 共用，保证对齐）
COL_COVER = 38      # 封面（其它列宽在 TrackDelegate.columns() 里按行现算）
COL_STATUS = 96     # 转换时的状态文字，画在格式胶囊右侧


# 用户自定义配色：apply_scheme 把选中的方案写进这里，
# apply_theme_overrides 再按内置色板的原值替换 QSS；自绘控件直接读 PALETTE。
_THEME_OVERRIDES = {}


# 旧配色 -> 新配色的字面量映射：QSS 里写死的是上一版色板，
# 这里一次性换成「亮色=晨雾 / 暗色=石墨」的新色，避免手改上千行 QSS。
_LEGACY_LIGHT = {
    "#f7f7f4": "#f3f4f8", "#fafaf7": "#ffffff", "#f4f3ee": "#f5f6f7",
    "#e9e8e1": "#ecedf1", "#eceae2": "#dfe1e6", "#f1f0ea": "#f0f1f5",
    "#f2f1ec": "#f3f4f7", "#f4f4f6": "#f5f6f7", "#faf9f5": "#ffffff",
    "#fdf3ee": "#e9effd", "#e2e0d8": "#dfe1e6", "#ecebe4": "#ecedf1",
    "#fbfaf7": "#ffffff", "#e0dcd1": "#dfe1e6", "#d5cfc0": "#c9d2e0",
    "#b7b0a0": "#aab4c6", "#a29b8a": "#97a2b6", "#26251e": "#14161d",
    "#3f3d35": "#3d4150", "#5a5852": "#5b6270", "#807d72": "#7b8290",
    "#8b877c": "#6b7280", "#6b6860": "#5b6270", "#e6e5e0": "#ecedf1",
    "#cfcdc4": "#dfe1e6", "#dbd8ce": "#ecedf1", "#b9b5a8": "#c3cbd9",
    "#a8a396": "#a3adbd", "#cf4a12": "#2563eb", "#fdece5": "#e9effd",
    "#1f8a65": "#0f9d76", "#edf5f1": "#e4f4f0", "#cfe6dc": "#cfe6dc",
    "#cf2d56": "#e5484d", "#fbe9ee": "#fdecee", "#a86b16": "#b47800",
    "#fbf0dc": "#f6efe0", "#eeece4": "#e9edf5",
}
_LEGACY_DARK = {
    "#07080a": "#0a0a0c", "#0d0d0d": "#16161a", "#121212": "#1c1c21",
    "#1c1e21": "#222226", "#17181b": "#1e1e22", "#131316": "#1c1c20",
    "#0b0c0e": "#101013", "#f4f4f6": "#f4f4f7", "#9c9c9d": "#8f8f9a",
    "#cdcdcd": "#b8b8c0", "#e8e8e8": "#dedee4", "#a9aaac": "#9a9aa2",
    "#d3d3d4": "#c3c3c9", "#57c1ff": "#4c8dff", "#7fd0ff": "#7dd3fc",
    "#14242f": "#1a2439", "#59d499": "#34d399", "#10251c": "#14302a",
    "#1d4635": "#17503a", "#242728": "#1e1e23", "#34383b": "#2a2a30",
    "#3a3f44": "#303036", "#5f6367": "#55555c", "#75797d": "#6b6b73",
    "#5a5852": "#6f6f77", "#3b3930": "#26262c", "#2e3134": "#26262b",
    "#3d4145": "#34343a", "#4a4e52": "#3e3e45", "#2a2c2e": "#242429",
    "#6a6b6c": "#62626a", "#202224": "#1a1a1e", "#303439": "#24242a",
    "#454a50": "#38383f", "#555b62": "#4a4a52", "#23262a": "#1c1c21",
}


def remap_legacy_colors(qss, key):
    """把 QSS 里的旧色值换成新色板（先换基底，自定义配色再覆盖）。"""
    table = _LEGACY_LIGHT if key == "light" else _LEGACY_DARK
    for old, new in table.items():
        qss = qss.replace(old, new)
    return qss


def apply_theme_overrides(qss, key):
    """把 QSS 里内置色板的值换成用户自定义的。"""
    if not _THEME_OVERRIDES:
        return qss
    for name, old in PALETTE_BASE[key].items():
        new = _THEME_OVERRIDES.get((key, name))
        if new and old and new.lower() != old.lower():
            qss = qss.replace(old, new)
    return qss


def apply_titlebar_theme(widget, dark):
    """让 Windows 原生标题栏跟着亮/暗主题走（Win10 1809+）。"""
    try:
        import ctypes

        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE，新旧两版编号
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
        # 只触发重绘，不动位置/大小/Z 序
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0004)
    except Exception:
        logging.debug("设置标题栏主题失败", exc_info=True)


def format_time(seconds):
    """秒数 → 4:30 / 1:02:03。"""
    try:
        total = int(round(float(seconds)))
    except (TypeError, ValueError):
        return "—"
    if total <= 0:
        return "—"
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, sec)
    return "%d:%02d" % (minutes, sec)


def volume_pixmap(level, color, size=18):
    """喇叭图标：0 静音、1-50 单声波、>50 双声波。"""
    dpr = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(1.35)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    body = QPainterPath()
    body.moveTo(3.2, 7.2)
    body.lineTo(5.9, 7.2)
    body.lineTo(8.9, 4.1)
    body.lineTo(8.9, 13.9)
    body.lineTo(5.9, 10.8)
    body.lineTo(3.2, 10.8)
    body.closeSubpath()
    p.drawPath(body)

    if level <= 0:
        p.drawLine(QPointF(11.6, 6.8), QPointF(16.0, 11.2))
        p.drawLine(QPointF(16.0, 6.8), QPointF(11.6, 11.2))
    else:
        p.drawArc(QRectF(8.4, 5.6, 4.4, 6.8), -55 * 16, 110 * 16)
        if level > 50:
            p.drawArc(QRectF(8.4, 3.1, 8.2, 11.8), -55 * 16, 110 * 16)
    p.end()
    return pm


def format_size(num):
    """字节数转成人看的单位。"""
    try:
        num = float(num)
    except (TypeError, ValueError):
        return "—"
    if num <= 0:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return ("%.0f %s" % (num, unit)) if unit == "B" else ("%.1f %s" % (num, unit))
        num /= 1024.0
    return "-"


def _round_rect(painter, rect, radius, color):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(rect, radius, radius)


def _round_outline(painter, rect, radius, color, width=1.0):
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(rect, radius, radius)


def format_pills(track, view="all", select_mode=False, has_mp3=False, has_flac=False,
                 palette=None):
    """这一行「格式」列该显示哪些胶囊。

    三个来源分开说：源文件是什么壳（mflac / mgg）、解出来是什么音频（flac / ogg）、
    有没有转成 MP3。只要磁盘上还在就亮出来 —— 解密不会删源文件，所以转完的歌
    依然该看得见 MFLAC，而不是被 FLAC 顶掉。
    """
    c = palette or PALETTE["light"]
    src_ext = (track.path.rsplit(".", 1)[-1] or "").lower()
    # output 里独立列出来的成品行：flac/ogg/mp3 可能同时都在，
    # 一行里把每个格式都亮出来，而不是只显示优先级最高的那个
    variants = getattr(track, "plain_variants", None)
    if variants and not select_mode and not track.is_out:
        pills = []
        for kind in ("flac", "ogg", "mp3"):
            if kind not in variants:
                continue
            if kind == "mp3":
                pills.append(("MP3", c["accent_soft"], c["accent"]))
            else:
                pills.append((kind.upper(), c["ok_soft"], c["ok"]))
        if pills:
            return pills
    if track.is_out:
        # 选择模式下一行就是一个文件，输出行只说自己是什么
        if getattr(track, "out_kind", "") == "flac":
            kind = track.kind if track.kind in ("flac", "ogg") else "flac"
            soft, ink = ((c["ok_soft"], c["ok"]) if kind == "flac"
                         else (c["ok_soft"], c["ok"]))
            return [(kind.upper(), soft, ink)]
        return [("MP3", c["accent_soft"], c["accent"])]
    if src_ext == "mp3":
        return [("MP3", c["accent_soft"], c["accent"])]

    pills = []
    if src_ext in ("mflac", "mgg"):
        pills.append((src_ext.upper(), c["warn_soft"], c["warn"]))
    if has_flac and not select_mode:
        # 选择模式里无损文件自己占一行，源文件行不再重复挂这个胶囊
        kind = track.kind if track.kind in ("flac", "ogg") else \
            ("flac" if src_ext == "mflac" else "ogg")
        pills.append((kind.upper(), c["ok_soft"], c["ok"]))
    if has_mp3 and not select_mode:
        # 选择模式下 MP3 自己就是一行，源文件行不再重复同一个胶囊
        pills.append(("MP3", c["accent_soft"], c["accent"]))
    if not pills:
        if getattr(track, "is_plain", False):
            # 本地明文文件自己就是能放的音频，用「已完成」同色的胶囊
            pills.append((src_ext.upper() or "?", c["ok_soft"], c["ok"]))
        else:
            pills.append((src_ext.upper() or "?", c["chip"], c["sub"]))

    # 切到某个具体格式后，这一列只留该格式的胶囊
    key = (view or "all").lower()
    if key in ("mflac", "mgg", "flac", "ogg", "mp3"):
        only = [pill for pill in pills if pill[0].lower() == key]
        if not only:
            soft, ink = ((c["warn_soft"], c["warn"]) if key in ("mflac", "mgg")
                         else ((c["ok_soft"], c["ok"]) if key in ("flac", "ogg")
                               else (c["accent_soft"], c["accent"])))
            only = [(key.upper(), soft, ink)]
        return only
    if key == "enc":
        only = [pill for pill in pills if pill[0].lower() in ("mflac", "mgg")]
        if only:
            return only
    return pills


_paper_format_pills_old = format_pills


def format_pills(track, view="all", select_mode=False, has_mp3=False, has_flac=False,
                 palette=None):
    """旧逻辑只决定「显示哪些格式」；颜色换为纸面工作台深/浅两套五类色。"""
    pills = _paper_format_pills_old(track, view, select_mode, has_mp3, has_flac, palette)
    c = palette or PALETTE["light"]
    out = []
    for label, _soft, _ink in pills:
        fg, bg, _border = pill_style(c, label)
        out.append((label, bg, fg))
    return out


# -------------------- 数据模型 --------------------
class TrackModel(QAbstractListModel):
    """把可见的 Track 列表交给 QListView。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def row_of(self, track):
        for i, item in enumerate(self.rows):
            if item is track:
                return i
        return -1

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        track = self.rows[index.row()]
        if role == Qt.UserRole:
            return track
        if role == Qt.DisplayRole:
            return track.title or track.name
        return None

    def ping(self, track):
        """某一行的状态变了，通知视图重画那一行。"""
        row = self.row_of(track)
        if row >= 0:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx)


# -------------------- 列表绘制 --------------------
class TrackDelegate(QStyledItemDelegate):
    """一行一首歌：序号/播放键、封面、歌名歌手、格式胶囊、大小、时长、更多。"""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self._covers = {}

    def palette_of(self):
        return PALETTE["dark" if self.win.is_dark else "light"]

    def _cover(self, track, size):
        path = track.cover_path
        if not path or not os.path.exists(path):
            return None
        dpr = float(self.win.devicePixelRatioF() or 1.0)
        key = (path, size, round(dpr, 2))
        pix = self._covers.get(key)
        if pix is not None:
            return pix
        pix = cover_pixmap(path, size, dpr)
        if pix is not None:
            self._covers[key] = pix
        return pix

    def sizeHint(self, option, index):
        return QSize(0, 56)

    def columns(self, rect, show_check, show_status):
        """把一行切成几块，paint 和鼠标热区共用，免得两处算错。"""
        x = rect.left() + 12
        cols = {}
        if show_check:
            cols["check"] = QRect(x, rect.center().y() - 9, 18, 18)
            x += 18 + 12
        cols["no"] = QRect(x, rect.top(), 38, rect.height())
        x += 38 + 14
        cols["cover"] = QRect(x, rect.center().y() - 20, 40, 40)
        x += 40 + 14
        right = rect.right() - 10
        cols["more"] = QRect(right - 22, rect.top(), 22, rect.height())
        right -= 22 + 14
        cols["dur"] = QRect(right - 64, rect.top(), 64, rect.height())
        right -= 64 + 14
        cols["size"] = QRect(right - 108, rect.top(), 108, rect.height())
        right -= 108 + 14
        cols["pills"] = QRect(right - 196, rect.top(), 196, rect.height())
        right -= 196 + 14
        if show_status:
            cols["status"] = QRect(right - COL_STATUS, rect.top(), COL_STATUS, rect.height())
            right -= COL_STATUS + 10
        cols["meta"] = QRect(x, rect.top(), max(90, right - x), rect.height())
        return cols

    def paint(self, painter, option, index):
        track = index.data(Qt.UserRole)
        if track is None:
            return
        c = self.palette_of()
        rect = option.rect
        scale = getattr(self.win, "font_scale", 1.0)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        inner = QRectF(rect).adjusted(1, 2, -1, -2)
        if selected:
            # 纸面 v2：选中行 = 左侧琥珀条 + 向右淡出的暖色渐变（不是整条实心色块）
            g = QLinearGradient(inner.left(), 0.0, inner.left() + inner.width() * 0.86, 0.0)
            c0 = QColor(c["accent_soft"])
            c0.setAlpha(250)
            c1 = QColor(c["accent_soft"])
            c1.setAlpha(0)
            g.setColorAt(0.0, c0)
            g.setColorAt(1.0, c1)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(g))
            painter.drawRoundedRect(inner, 4, 4)
            bar = QRectF(inner.left() + 4, inner.center().y() - 11, 3, 22)
            _round_rect(painter, bar, 1.5, c["accent"])
        elif hovered:
            _round_rect(painter, inner, 4, c["hover"])

        show_check = bool(getattr(self.win, "select_mode", False))
        show_status = bool(getattr(self.win, "show_status", False))
        cols = self.columns(rect, show_check, show_status)
        mid = rect.center().y()

        if show_check:
            checked = track.path in self.win.checked
            box = QRectF(cols["check"]).adjusted(0.75, 0.75, -0.75, -0.75)
            if checked:
                _round_rect(painter, box, 5, c["accent"])
                pen = QPen(QColor("#ffffff"), 1.8)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawPolyline([QPointF(box.left() + 3.8, box.center().y() + 0.4),
                                      QPointF(box.center().x() - 0.4, box.bottom() - 4.0),
                                      QPointF(box.right() - 3.4, box.top() + 4.6)])
            else:
                _round_outline(painter, box, 5, c["line2"], 1.5)

        # 序号：列表只支持双击播放，行首始终显示序号（不再露出可点的播放圆钮）
        font = painter.font()
        font.setPixelSize(max(9, int(round(11.5 * scale))))
        painter.setFont(font)
        painter.setPen(QColor(c["sub2"]))
        painter.drawText(cols["no"], Qt.AlignRight | Qt.AlignVCenter, str(index.row() + 1))

        # 封面
        cover_rect = cols["cover"]
        cv = self._cover(track, 40)
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(cover_rect), 4, 4)
        painter.setClipPath(clip)
        if cv is not None:
            painter.drawPixmap(cover_rect, cv)
        else:
            grad = QLinearGradient(cover_rect.topLeft(), cover_rect.bottomRight())
            grad.setColorAt(0.0, QColor(c["cover_bg"]))
            grad.setColorAt(1.0, QColor(c["accent_soft"]))
            painter.fillRect(cover_rect, grad)
            font.setPixelSize(max(11, int(round(14 * scale))))
            painter.setFont(font)
            painter.setPen(QColor(c["accent"] if track.kind == "flac" else c["warn"]))
            painter.drawText(cover_rect, Qt.AlignCenter, "♪")
        painter.restore()

        # 歌名 / 歌手
        meta = cols["meta"]
        name = track.title or track.name
        font.setPixelSize(max(10, int(round(13.5 * scale))))
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(c["fg"]))
        title_rect = QRect(meta.left(), mid - 18, meta.width(), 20)
        elided = painter.fontMetrics().elidedText(name, Qt.ElideRight, meta.width())
        painter.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)
        artist = track.artist or ("" if track.is_out else "未知歌手")
        if artist:
            font.setPixelSize(max(9, int(round(11.5 * scale))))
            font.setWeight(QFont.Normal)
            painter.setFont(font)
            painter.setPen(QColor(c["sub"]))
            artist_rect = QRect(meta.left(), mid + 4, meta.width(), 16)
            elided = painter.fontMetrics().elidedText(artist, Qt.ElideRight, meta.width())
            painter.drawText(artist_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)

        # 格式胶囊
        view = getattr(self.win, "filter_kind", "all")
        select_mode = getattr(self.win, "select_mode", False)
        pills = format_pills(track, view, select_mode, self.win.has_mp3(track),
                             self.win.has_flac(track), c)
        font.setPixelSize(max(8, int(round(9.5 * scale))))
        font.setWeight(QFont.DemiBold)
        fam = font.family()
        font.setFamily("Cascadia Mono")
        if not QFontInfo(font).family().lower().startswith("cascadia"):
            font.setFamily("Consolas")
        painter.setFont(font)
        pills_rect = cols["pills"]
        used = 0
        for label, soft, ink in pills:
            w = 14 + painter.fontMetrics().horizontalAdvance(label)
            if used and used + 5 + w > pills_rect.width():
                break
            px = pills_rect.left() + used + (5 if used else 0)
            pill = QRectF(px, mid - 9, w, 18)
            try:
                _pfg, _pbg, _pbd = pill_style(c, label)
            except Exception:
                _pbd = None
            _round_rect(painter, pill, 4, soft)
            if _pbd:
                _round_outline(painter, pill.adjusted(0.5, 0.5, -0.5, -0.5), 4, _pbd, 1.0)
            painter.setPen(QColor(ink))
            painter.drawText(pill, Qt.AlignCenter, label)
            used = px - pills_rect.left() + w
        font.setFamily(fam)

        # 大小 / 时长
        font.setPixelSize(max(9, int(round(11.5 * scale))))
        font.setWeight(QFont.Normal)
        painter.setFont(font)
        painter.setPen(QColor(c["sub"]))
        fkey = getattr(self.win, "filter_kind", "all")
        files = self.win.format_files(track)
        if track.is_out:
            # 选择模式里的无损 / MP3 行本身就是单个文件，不能加「共」
            size_text = format_size(track.output_size or track.size or 0)
        elif fkey in ("mflac", "mgg", "flac", "ogg", "mp3"):
            matched = [item for item in files if item[0] == fkey]
            size_text = format_size(matched[0][2] if matched else 0)
        else:
            # 全部 / 未解密：同名歌曲所有格式加起来，加「共」免得被当成单个文件
            size_text = "共 " + format_size(sum(item[2] for item in files)
                                            or (track.size or 0))
        painter.drawText(cols["size"], Qt.AlignRight | Qt.AlignVCenter, size_text)
        painter.drawText(cols["dur"], Qt.AlignRight | Qt.AlignVCenter,
                         format_time(track.duration))

        # 转换时临时露出的状态文字，就在胶囊右边
        if show_status:
            key = track.status if track.status in STATUS_STYLE else "pending"
            text = STATUS_TEXT.get(key, "待转换")
            color = {"done": c["ok"], "failed": c["fail"], "working": c["accent"],
                     "skipped": c["sub"]}.get(key, c["sub2"])
            font.setPixelSize(max(9, int(round(11.5 * scale))))
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(cols["status"], Qt.AlignRight | Qt.AlignVCenter, text)

        # 行尾更多
        painter.setPen(QPen(QColor(c["accent"] if hovered else c["sub2"]), 1.8))
        painter.setBrush(Qt.NoBrush)
        cx = cols["more"].center().x()
        for iy in (-4, 0, 4):
            painter.drawPoint(QPointF(cx, mid + iy))

        painter.restore()


class TrackView(QListView):
    """列表：双击播放，行首勾选，行尾「⋯」和右键都是同一份菜单。"""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.setObjectName("trackView")
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setItemDelegate(TrackDelegate(window))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_menu)
        self.doubleClicked.connect(self._on_double)
        self._hover_row = -1

    def _cols(self, index):
        rect = self.visualRect(index)
        return self.itemDelegate().columns(rect, bool(self.win.select_mode),
                                          bool(self.win.show_status))

    def _on_double(self, index):
        track = index.data(Qt.UserRole)
        if track is not None:
            self.win.play_track(track)

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        row = self.indexAt(pos).row()
        if row != self._hover_row:
            self._hover_row = row
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover_row != -1:
            self._hover_row = -1
            self.viewport().update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and event.button() == Qt.LeftButton:
            track = index.data(Qt.UserRole)
            cols = self._cols(index)
            pt = event.position().toPoint()
            if track is not None:
                if "check" in cols and cols["check"].adjusted(-6, -8, 8, 8).contains(pt):
                    self.win.toggle_checked(track)
                    return
                if cols["more"].adjusted(-4, -9, 6, 9).contains(pt):
                    self.win.track_menu(track, self.viewport().mapToGlobal(pt))
                    return
        super().mousePressEvent(event)

    def _on_menu(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return
        track = index.data(Qt.UserRole)
        if track is not None:
            self.win.track_menu(track, self.viewport().mapToGlobal(pos))


# -------------------- 顶部表头 --------------------
ROUND_WINDOW_RADIUS = 14


def apply_round_window_mask(widget, radius=ROUND_WINDOW_RADIUS):
    """给无边框顶层窗口准备圆角（保留旧函数名）。

    以前用 setMask(QRegion)：QRegion 只有「在/不在」两种像素，圆角边缘
    必然是阶梯状的 1-bit 锯齿。这里不再设 mask：
      · 主窗 / 沉浸页由自己的 paintEvent 用 QPainterPath.setClipPath 抗锯齿裁切；
      · QDialog / Popup 用 WA_TranslucentBackground + QSS border-radius 抗锯齿。
    这里只负责开启透明底、清掉旧 mask，并记下尺寸键。
    """
    try:
        if widget is None or not isinstance(widget, QWidget) or not widget.isWindow():
            return
        w, h = int(widget.width()), int(widget.height())
        if w < 12 or h < 12:
            return
        key = (w, h, int(radius))
        if getattr(widget, "_round_mask_key", None) == key:
            return
        try:
            widget.setAttribute(Qt.WA_TranslucentBackground, True)
        except Exception:
            pass
        if not widget.mask().isEmpty():
            widget.clearMask()
        widget._round_mask_key = key
        widget.update()
    except Exception:
        pass


class ShellWidget(QWidget):
    """主界面底层：纸面底色 + 网格 + 纸纹 + 页面卡片本体（见 _paper_v2）。"""

    def paintEvent(self, _ev):
        p = QPainter(self)
        try:
            paint_shell(self, p)
        finally:
            p.end()


class ChipButton(QAbstractButton):
    """胶囊筛选块：文字 + 右侧计数，选中时整体染成强调色。

    设计稿里数字是另一个字号和颜色，QSS 做不出来，所以这块自绘。
    """

    def __init__(self, window, text, key, kind="chip", count=None):
        super().__init__(window)
        self.win = window
        self.key = key
        self.kind = kind            # chip / sep / filter
        self.count = count
        self.check_state = 0
        self.select_mode = False
        self._hover = False
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedHeight(30)
        if kind == "sep":
            self.setFixedWidth(18)
            self.setCursor(Qt.ArrowCursor)
        else:
            self.setText(text)
            self.setCheckable(True)
            self.setCursor(Qt.PointingHandCursor)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setToolTip(text if kind != "sep" else "")

    # ---- 尺寸 ----
    def _font(self, px, weight=QFont.Normal):
        f = QFont(self.font())
        f.setPixelSize(max(9, int(round(px * getattr(self.win, "font_scale", 1.0)))))
        f.setWeight(weight)
        return f

    def sizeHint(self):
        if self.kind == "sep":
            return QSize(18, 30)
        fm = QFontMetrics(self._font(12))
        w = 26 + fm.horizontalAdvance(self.text())
        if self.count is not None:
            fm2 = QFontMetrics(self._font(11.5, QFont.DemiBold))
            w += 7 + fm2.horizontalAdvance(str(self.count))
        if self.kind == "filter":
            w += 7 + 14
        if self.kind == "chip" and self.select_mode:
            w += 24
        return QSize(w, 30)

    def minimumSizeHint(self):
        return self.sizeHint()

    checkToggled = Signal(str)

    def set_check_state(self, state):
        state = int(state)
        if state != getattr(self, "check_state", 0):
            self.check_state = state
            self.update()

    def set_select_mode(self, on):
        on = bool(on)
        if on == self.select_mode:
            return
        self.select_mode = on
        self.updateGeometry()
        self.update()

    def _check_rect(self):
        mid = self.height() / 2.0
        return QRectF(13, mid - 9, 18, 18)

    def mousePressEvent(self, ev):
        if self.kind == "chip" and getattr(self, "select_mode", False):
            if self._check_rect().adjusted(-3, -6, 8, 6).contains(ev.position()):
                self.checkToggled.emit(self.key)
                return
        super().mousePressEvent(ev)

    def set_count(self, n):
        if n != self.count:
            self.count = n
            self.updateGeometry()
            self.update()

    def enterEvent(self, _ev):
        self._hover = True
        self.update()

    def leaveEvent(self, _ev):
        self._hover = False
        self.update()

    def _paint_check(self, p, c, chip_on):
        r = self._check_rect()
        state = int(getattr(self, "check_state", 0))
        if state:
            _round_rect(p, r, 5, c["accent"])
            # 勾色跟主题走：浅色主题底色深橙用白勾，深色主题亮橙用页面色深勾
            pen = QPen(QColor(c["page"]), 2.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            if state == 2:
                p.drawLine(QPointF(r.left() + 4, r.center().y()),
                           QPointF(r.right() - 4, r.center().y()))
            else:
                p.drawPolyline([QPointF(r.left() + 3.6, r.center().y() + 0.2),
                                QPointF(r.left() + 6.2, r.center().y() + 3.0),
                                QPointF(r.right() - 3.4, r.center().y() - 3.0)])
        else:
            edge = QColor(c["line2"])
            _round_outline(p, r.adjusted(0.5, 0.5, -0.5, -0.5), 5, edge, 1.0)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = PALETTE["dark" if self.win.is_dark else "light"]
        if self.kind == "sep":
            p.setFont(self._font(12))
            p.setPen(QColor(c["sub2"]))
            p.drawText(self.rect(), Qt.AlignCenter, "│")
            return
        on = self.isChecked()
        if on:
            bg = c["fg"]
        elif self.kind == "filter":
            bg = c["card"]
        elif self._hover:
            bg = _mix_color(c["fg"], c["chip"], 0.05) or c["chip"]
        else:
            bg = c["chip"]
        if bg:
            _round_rect(p, QRectF(self.rect()), 4, bg)
        if on:
            edge = QColor(c["fg"])
            edge.setAlphaF(0.38)
            _round_outline(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, edge, 1)
        elif self.kind == "filter":
            _round_outline(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, c["line"], 1)
        if self.kind == "chip" and self.select_mode:
            self._paint_check(p, c, on)
        x = 37 if (self.kind == "chip" and self.select_mode) else 13
        mid = self.rect().center().y()
        p.setFont(self._font(12, QFont.DemiBold if on else QFont.Normal))
        p.setPen(QColor(c["page"] if on else c["sub"]))
        fm = p.fontMetrics()
        p.drawText(QRect(x, mid - 10, self.width() - x - 13, 20),
                   Qt.AlignLeft | Qt.AlignVCenter, self.text())
        x += fm.horizontalAdvance(self.text()) + 7
        if self.count is not None:
            p.setFont(self._font(11.5, QFont.DemiBold))
            p.setPen(QColor(c["page"] if on else c["fg2"]))
            p.drawText(QRect(x, mid - 10, 40, 20),
                       Qt.AlignLeft | Qt.AlignVCenter, str(self.count))
        if self.kind == "chip" and self.select_mode:
            pass
        if self.kind == "filter":
            # 三横线漏斗图标
            ix = self.width() - 13 - 14
            pen = QPen(QColor(c["accent"] if on else c["fg2"]), 2)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(ix, mid - 4, ix + 14, mid - 4)
            p.drawLine(ix + 3, mid, ix + 11, mid)
            p.drawLine(ix + 5, mid + 4, ix + 9, mid + 4)


class FilterItemDelegate(QStyledItemDelegate):
    """筛选下拉里的一行：勾选框 + 歌手 + 歌数。"""

    def __init__(self, popup):
        super().__init__(popup)
        self.pop = popup

    def sizeHint(self, option, index):
        return QSize(0, 30)

    def paint(self, painter, option, index):
        win = self.pop.win
        c = PALETTE["dark" if win.is_dark else "light"]
        rect = option.rect
        name = index.data(Qt.UserRole + 1) or ""
        count = index.data(Qt.UserRole + 2) or 0
        on = name in self.pop.checked
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if option.state & QStyle.State_MouseOver:
            _round_rect(painter, QRectF(rect.adjusted(0, 1, 0, -1)), 7, c["hover"])
        mid = rect.center().y()
        tick = QRect(rect.left() + 9, mid - 7, 15, 15)
        if on:
            _round_rect(painter, QRectF(tick), 4, c["accent"])
        else:
            _round_outline(painter, QRectF(tick).adjusted(0.5, 0.5, -0.5, -0.5), 4, c["line2"], 1.2)
        if on:
            pen = QPen(QColor("#ffffff"), 1.8)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolyline(QPolygon([QPoint(tick.left() + 3, mid),
                                           QPoint(tick.center().x(), tick.bottom() - 4),
                                           QPoint(tick.right() - 3, tick.top() + 4)]))
        painter.setPen(QColor(c["fg"] if on else c["fg2"]))
        f = painter.font()
        f.setPixelSize(int(round(12 * getattr(win, "font_scale", 1.0))))
        painter.setFont(f)
        fm = painter.fontMetrics()
        text_rect = QRect(tick.right() + 9, rect.top(), rect.width() - tick.right() - 9 - 34, rect.height())
        painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter,
                         fm.elidedText(name, Qt.ElideRight, text_rect.width()))
        painter.setPen(QColor(c["sub2"]))
        f.setPixelSize(int(round(10.5 * getattr(win, "font_scale", 1.0))))
        painter.setFont(f)
        painter.drawText(QRect(rect.right() - 40, rect.top(), 30, rect.height()),
                         Qt.AlignRight | Qt.AlignVCenter, str(count))
        painter.restore()


class FilterPopup(QFrame):
    """chips 行最右的「筛选」下拉：只做歌手筛选，勾完点应用才生效。"""

    applied = Signal(list)

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.setObjectName("filterPop")
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(268)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(0)
        self.search = QLineEdit()
        self.search.setObjectName("fpSearch")
        self.search.setPlaceholderText("搜索歌手")
        self.search.setFixedHeight(30)
        self.search.textChanged.connect(self._filter_rows)
        lay.addWidget(self.search)
        lay.addSpacing(8)
        self.list = QListWidget()
        self.list.setObjectName("fpList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list.setItemDelegate(FilterItemDelegate(self))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        lay.addWidget(self.list)
        lay.addSpacing(10)
        foot = QWidget()
        foot.setObjectName("fpFoot")
        foot_lay = QHBoxLayout(foot)
        foot_lay.setContentsMargins(0, 10, 0, 0)
        foot_lay.setSpacing(8)
        foot_lay.addStretch(1)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("fpBtn")
        self.clear_btn.setFixedHeight(28)
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear)
        foot_lay.addWidget(self.clear_btn)
        self.apply_btn = QPushButton("应用")
        self.apply_btn.setObjectName("fpBtnPrimary")
        self.apply_btn.setFixedHeight(28)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.clicked.connect(self._apply)
        foot_lay.addWidget(self.apply_btn)
        lay.addWidget(foot)
        self.checked = set()
        self.counts = {}
        self.artists = []
        self.list.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.list.viewport() and event.type() == QEvent.MouseButtonRelease:
            item = self.list.itemAt(event.position().toPoint())
            if item is not None:
                name = item.data(Qt.UserRole + 1)
                if name in self.checked:
                    self.checked.discard(name)
                else:
                    self.checked.add(name)
                self.list.viewport().update()
                return True
        return super().eventFilter(obj, event)

    def load(self, artists, counts, checked):
        """artists: 全部歌手（按歌数降序），counts: 名字 -> 歌数。"""
        self.artists = list(artists)
        self.counts = dict(counts)
        self.checked = set(checked)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._fill(self.artists)

    def _fill(self, names):
        self.list.clear()
        for name in names:
            item = QListWidgetItem()
            item.setData(Qt.UserRole + 1, name)
            item.setData(Qt.UserRole + 2, self.counts.get(name, 0))
            item.setToolTip(name)
            self.list.addItem(item)
        rows = max(1, min(len(names), 7))
        self.list.setFixedHeight(rows * 30)
        self.adjustSize()

    def _filter_rows(self, text):
        q = (text or "").strip().lower()
        names = [n for n in self.artists if q in n.lower()] if q else list(self.artists)
        self._fill(names)

    def _clear(self):
        self.checked.clear()
        self.list.viewport().update()

    def _apply(self):
        self.hide()
        self.applied.emit(sorted(self.checked))

    def popup_at(self, anchor):
        self.search.setFocus()
        pos = anchor.mapToGlobal(QPoint(anchor.width() - self.width(), anchor.height() + 8))
        screen = self.win.screen().availableGeometry() if self.win.screen() else None
        if screen is not None:
            pos.setX(max(screen.left() + 8, min(pos.x(), screen.right() - self.width() - 8)))
            pos.setY(max(screen.top() + 8, min(pos.y(), screen.bottom() - self.height() - 8)))
        self.move(pos)
        self.show()
        self.search.setFocus()


class ToolbarBar(QWidget):
    """列表上方那一行：左边列名，右边排序与「选择」。"""

    sortRequested = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("toolbar")
        self.win = window
        self.setFixedHeight(37)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(26, 12, 26, 10)
        lay.setSpacing(0)

        self.cap = QLabel("标题")
        self.cap.setObjectName("toolCap")
        lay.addWidget(self.cap)
        self.caps = []
        for text in ("格式", "大小", "时长"):
            lay.addSpacing(7)
            sep = QLabel("·")
            sep.setObjectName("toolSep")
            lay.addWidget(sep)
            lay.addSpacing(7)
            lk = QLabel(text)
            lk.setObjectName("toolLink")
            lay.addWidget(lk)
            self.caps.append(lk)
        lay.addStretch(1)

        self.sort_box = QWidget()
        self.sort_box.setObjectName("sortBox")
        sort_lay = QHBoxLayout(self.sort_box)
        sort_lay.setContentsMargins(0, 0, 0, 0)
        sort_lay.setSpacing(0)
        self.buttons = {}
        self.seps = []
        for i, (key, text) in enumerate((("title", "按标题"), ("artist", "按歌手"),
                                         ("size", "按大小"))):
            if i:
                sep = QLabel("·")
                sep.setObjectName("toolSep")
                sort_lay.addSpacing(6)
                sort_lay.addWidget(sep)
                sort_lay.addSpacing(6)
                self.seps.append(sep)
            btn = QPushButton(text)
            btn.setObjectName("toolSort")
            btn.setProperty("active", "false")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFlat(True)
            btn.clicked.connect(lambda _=False, k=key: self.sortRequested.emit(k))
            sort_lay.addWidget(btn)
            self.buttons[key] = btn
        lay.addWidget(self.sort_box)
        lay.addSpacing(14)

        self.select_btn = QPushButton("选择")
        self.select_btn.setObjectName("toolSort")
        self.select_btn.setProperty("active", "false")
        self.select_btn.setCursor(Qt.PointingHandCursor)
        self.select_btn.setFlat(True)
        self.select_btn.setCheckable(True)
        self.select_btn.setMinimumWidth(44)
        lay.addWidget(self.select_btn)
        self._lay = lay
        self.all_btn = None
        self.select_bar = None

    def bind_select(self, all_btn, select_bar):
        """选择模式的「全选 / 已选中 N 项 / 删除」挂到这一行右端。"""
        self.all_btn = all_btn
        self.select_bar = select_bar
        self._lay.addSpacing(8)
        self._lay.addWidget(all_btn)
        self._lay.addSpacing(6)
        self._lay.addWidget(select_bar)
        all_btn.hide()
        select_bar.hide()

    def set_select_mode(self, on):
        self.sort_box.setVisible(not on)
        self.select_btn.setText("完成" if on else "选择")
        if self.all_btn is not None:
            self.all_btn.setVisible(bool(on))
        if self.select_bar is not None:
            self.select_bar.setVisible(bool(on))
        # 进入选择模式后「完成」挪到最右，让 全选 / 已选中 / 删除 排成一串
        if on and self._lay.indexOf(self.select_btn) < self._lay.indexOf(self.all_btn):
            self._lay.removeWidget(self.select_btn)
            self._lay.addWidget(self.select_btn)

    def set_status_visible(self, on):
        """状态列现在挂在胶囊行，工具行不用变。"""
        return

    def set_active(self, key):
        for k, btn in self.buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)


# -------------------- 播放器按钮 --------------------
class GlyphButton(QAbstractButton):
    """顶栏小图标按钮：星标 / 支持作者，圆角底 + 自绘图形。"""

    COLORS = {
        # 星标 = 明黄、支持作者 = 珊瑚红；base 为常态填充色，active 为悬停色。
        "star": {"light": ("#DDA12B", "#C68A19", "#FBEFD0"),
                 "dark": ("#F2BD4A", "#FFD166", "#2D2410")},
        "heart": {"light": ("#D4514C", "#BC3F3B", "#FBE8E5"),
                  "dark": ("#FF857A", "#FFA196", "#2C1616")},
        "trash": {"light": ("#8a8578", "#cf2d56", "#fbe9ee"),
                  "dark": ("#a9aaac", "#ff6161", "#2a1618")},
        "refresh": {"light": ("#6f6b62", "#3d3a34", "#efece6"),
                    "dark": ("#b9babd", "#ffffff", "#26262a")},
    }

    def __init__(self, kind, parent=None, size=34):
        super().__init__(parent)
        self.kind = kind
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip("")

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def _shape(self, cx, cy, r):
        path = QPainterPath()
        if self.kind == "star":
            pts = []
            for i in range(10):
                ang = -math.pi / 2 + i * math.pi / 5
                rad = r if i % 2 == 0 else r * 0.44
                pts.append(QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
            path.moveTo(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            path.closeSubpath()
        elif self.kind == "trash":
            lid = QRectF(cx - r * 0.56, cy - r * 0.52, r * 1.12, r * 0.20)
            path.addRoundedRect(lid, r * 0.08, r * 0.08)
            handle = QRectF(cx - r * 0.20, cy - r * 0.74, r * 0.40, r * 0.18)
            path.addRoundedRect(handle, r * 0.06, r * 0.06)
            body = QPainterPath()
            body.moveTo(cx - r * 0.42, cy - r * 0.28)
            body.lineTo(cx + r * 0.42, cy - r * 0.28)
            body.lineTo(cx + r * 0.32, cy + r * 0.78)
            body.lineTo(cx - r * 0.32, cy + r * 0.78)
            body.closeSubpath()
            path.addPath(body)
        elif self.kind == "refresh":
            # 顺时针一段开口圆弧，箭头在 paintEvent 里单独填实心
            ring = QRectF(cx - r * 0.90, cy - r * 0.90, r * 1.80, r * 1.80)
            path.arcMoveTo(ring, 70)
            path.arcTo(ring, 70, 280)
        else:
            path.moveTo(cx, cy + r * 0.95)
            path.cubicTo(cx - r * 1.60, cy - r * 0.10, cx - r * 0.66, cy - r * 1.24, cx, cy - r * 0.38)
            path.cubicTo(cx + r * 0.66, cy - r * 1.24, cx + r * 1.60, cy - r * 0.10, cx, cy + r * 0.95)
            path.closeSubpath()
        return path

    def paintEvent(self, event):
        dark = bool(getattr(self.window(), "is_dark", False))
        base, active, soft = self.COLORS[self.kind]["dark" if dark else "light"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._hover:
            bg_path = QPainterPath()
            bg_path.addRoundedRect(rect, 8, 8)
            p.fillPath(bg_path, QColor(soft))
        color = QColor(active if self._hover else base)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(self.width(), self.height()) * 0.27
        shape = self._shape(cx, cy, r)
        if self.kind in ("trash", "refresh"):
            sp = QPen(color)
            sp.setWidthF(2.0 if self.kind == "refresh" else 1.35)
            sp.setJoinStyle(Qt.RoundJoin)
            sp.setCapStyle(Qt.RoundCap)
            p.setPen(sp)
            p.setBrush(Qt.NoBrush)
            p.drawPath(shape)
            if self.kind == "refresh":
                import math
                th = math.radians(70)
                tx, ty = -math.sin(th), -math.cos(th)    # 切向（屏幕逆时针）
                nx, ny = math.cos(th), -math.sin(th)     # 外法向
                tip = QPointF(cx + r * 0.90 * math.cos(th), cy - r * 0.90 * math.sin(th))
                L, W = r * 0.50, r * 0.33
                arrow = QPainterPath()
                arrow.moveTo(tip)
                arrow.lineTo(tip.x() - tx * L + nx * W, tip.y() - ty * L + ny * W)
                arrow.lineTo(tip.x() - tx * L - nx * W, tip.y() - ty * L - ny * W)
                arrow.closeSubpath()
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawPath(arrow)
        else:
            # 默认就是实心：上方一点高光、下方一点点压暗，避免纯色像贴图。
            grad = QLinearGradient(0, cy - r, 0, cy + r)
            grad.setColorAt(0.0, QColor(color).lighter(114))
            grad.setColorAt(0.58, color)
            grad.setColorAt(1.0, QColor(color).darker(108))
            sp = QPen(QColor(color).darker(118), 0.9)
            sp.setJoinStyle(Qt.RoundJoin)
            p.setPen(sp)
            p.setBrush(QBrush(grad))
            p.drawPath(shape)

class PlayerButton(QAbstractButton):
    """自绘播放器按钮：中间是圆的播放/暂停，两侧是上一首/下一首。"""

    def __init__(self, kind, window, size=32):
        super().__init__(window)
        self.kind = kind
        self.win = window
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def _colors(self):
        return PALETTE["dark" if self.win.is_dark else "light"]

    def paintEvent(self, _event):
        c = self._colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = self.width()
        h = self.height()
        cx, cy = w / 2.0, h / 2.0
        big = self.kind in ("play", "pause")

        if big:
            r = min(w, h) / 2.0 - 1
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["accent"]))
            p.setOpacity(0.86 if self._hover else 1.0)
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.setOpacity(1.0)
            icon = QColor(c["panel"])
            s = r * 0.54
            if self.kind == "play":
                path = QPainterPath()
                path.moveTo(cx - s * 0.62, cy - s)
                path.lineTo(cx + s * 0.92, cy)
                path.lineTo(cx - s * 0.62, cy + s)
                path.closeSubpath()
                pen = QPen(icon, s * 0.42)
                pen.setJoinStyle(Qt.RoundJoin)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                p.setBrush(icon)
                p.drawPath(path)
            else:
                bw = s * 0.44
                p.setPen(Qt.NoPen)
                p.setBrush(icon)
                p.drawRoundedRect(QRectF(cx - s * 0.72, cy - s, bw, s * 2), bw * 0.5, bw * 0.5)
                p.drawRoundedRect(QRectF(cx + s * 0.28, cy - s, bw, s * 2), bw * 0.5, bw * 0.5)
        else:
            r = min(w, h) / 2.0 - 1
            if self._hover:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c["hover"]))
                p.drawEllipse(QPointF(cx, cy), r, r)
            col = QColor(c["accent"] if self._hover else c["fg"])
            col.setAlpha(255 if self._hover else 205)
            s = min(w, h) * 0.20
            bar_w = max(2.0, s * 0.36)
            if self.kind == "prev":
                bar_x = cx - s * 1.00
                base_x = cx + s * 0.66
                tip_x = cx - s * 0.44
            else:
                bar_x = cx + s * 1.00 - bar_w
                base_x = cx - s * 0.66
                tip_x = cx + s * 0.44
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(bar_x, cy - s * 0.92, bar_w, s * 1.84), bar_w / 2, bar_w / 2)
            path = QPainterPath()
            path.moveTo(base_x, cy - s * 0.92)
            path.lineTo(tip_x, cy)
            path.lineTo(base_x, cy + s * 0.92)
            path.closeSubpath()
            pen = QPen(col, s * 0.34)
            pen.setJoinStyle(Qt.RoundJoin)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(col)
            p.drawPath(path)
        p.end()


# -------------------- 播放进度条 --------------------
class SeekSlider(QSlider):
    """点一下轨道就跳到那个位置 —— 只靠拖太费劲，尤其是长歌。"""

    def __init__(self, orientation=Qt.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setCursor(Qt.PointingHandCursor)

    def _value_at(self, x):
        span = max(1.0, float(self.width() - 8))
        ratio = (float(x) - 4.0) / span
        ratio = max(0.0, min(1.0, ratio))
        return int(round(self.minimum() + ratio * (self.maximum() - self.minimum())))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.maximum() > self.minimum():
            self.setValue(self._value_at(event.position().x()))
            self.setSliderDown(True)
            self.sliderMoved.emit(self.value())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            self.sliderMoved.emit(self.value())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.isSliderDown():
            self.setSliderDown(False)
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


# -------------------- 歌词层 --------------------
class LyricPanel(QWidget):
    """覆盖在列表上的沉浸歌词层：大封面 + 逐行滚动歌词。

    滚动与换歌都走 QPropertyAnimation：位置是浮点的（_pos），字号、颜色、
    透明度按「离当前行多远」连续插值，所以切行是滑过去的，不是硬跳。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        # 逐字扫过：line 只按行切换，karaoke 每 33ms 按播放位置重画当前行
        self.lyric_style = "line"          # effective style currently rendered
        self._requested_style = "line"     # style chosen by the user (may be karaoke without qrc)
        self._has_qrc = False              # True only after a real QRC word map has been loaded
        self._style_hint_until = 0.0       # 只在切换/切歌后短暂显示「暂无逐字」
        self._now_ms = 0
        # 扫过进度原来每 48ms 才跳一格（播放器 position 的刷新间隔），
        # 现在改成「收到位置信号时记锚点，之后按墙上时钟外推」，
        # 这样 33ms 一帧都有新进度，颜色是连续走的。
        self._anchor_ms = 0.0      # 最近一次 position 信号的时间
        self._anchor_at = 0.0      # 收到信号时的墙钟
        self._last_signal_at = 0.0
        self._playing = False
        self._smooth_ms = 0.0      # 平滑后的播放位置
        self._cur_rect = QRectF()  # 当前行的绘制区域，扫过时只刷这块
        self._bg_cache = None
        self._bg_key = None
        self._cover_cache = None
        self._cover_key = None
        self._tick_timer = QTimer(self)
        # 只刷当前行之后一帧成本约 0.5ms，可以提到 60fps 让扫过更顺
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_tick)
        self.hide()
        self.lines = []        # [(ms, text)]
        self.trans = []
        self._tr_map = {}
        self._qrc_map = {}     # ms -> [[字, 字起始ms, 字时长ms], ...]，本地 QRC 逐字
        self.active = -1
        self.cover = None
        self.title = ""
        self.artist = ""
        self._pos = 0.0        # 当前滚到第几行（带小数：动画中间态）
        self._fade = 1.0       # 换歌词时的整体淡入
        self._anim = None
        self._fade_anim = None
        self._areas = {}       # 当前帧的可点区域（播放/上一首/下一首/格式/进度/返回）
        self._hot = None
        self._vol_drag = False
        self._vol_pop_until = 0.0   # 拖完音量后 1 秒内仍把数字浮在滑块上方

    # ---- 动画属性 ----
    def _get_pos(self):
        return self._pos

    def _set_pos(self, value):
        self._pos = float(value)
        self.update()

    def _get_fade(self):
        return self._fade

    def _set_fade(self, value):
        self._fade = float(value)
        self.update()

    scrollPos = Property(float, _get_pos, _set_pos)
    fadeLevel = Property(float, _get_fade, _set_fade)

    def _stop_anim(self, anim):
        """停掉旧动画。DeleteWhenStopped 之后 Python 包装可能已经失效，兜一下。"""
        if anim is None:
            return
        try:
            anim.stop()
        except Exception:
            pass

    def _animate_pos(self, target, duration=320):
        self._stop_anim(self._anim)
        anim = QPropertyAnimation(self, b"scrollPos", self)
        anim.setDuration(int(duration))
        anim.setStartValue(float(self._pos))
        anim.setEndValue(float(target))
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QAbstractAnimation.DeleteWhenStopped)
        self._anim = anim

    def _fade_in(self, duration=240):
        self._stop_anim(self._fade_anim)
        self._fade = 0.0
        anim = QPropertyAnimation(self, b"fadeLevel", self)
        anim.setDuration(int(duration))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QAbstractAnimation.DeleteWhenStopped)
        self._fade_anim = anim

    def set_track(self, track, cover_path=""):
        self.title = (track.title or track.name) if track else ""
        self.artist = track.artist if track else ""
        self.lines = []
        self.trans = []
        self._tr_map = {}
        self.active = -1
        self._pos = 0.0
        self._now_ms = 0
        self._anchor_ms = 0.0
        self._anchor_at = 0.0
        self._last_signal_at = 0.0
        self._smooth_ms = 0.0
        self._cur_rect = QRectF()
        self._cover_cache = None
        self._cover_key = None
        self.cover = None
        if cover_path and os.path.exists(cover_path):
            pix = QPixmap(cover_path)
            if not pix.isNull():
                self.cover = pix
        self._qrc_map = {}
        self._has_qrc = False
        self._style_hint_until = time.monotonic() + 2.5
        self._refresh_style()
        self._fade_in(220)
        self.update()
        win = self.window()
        if self.isVisible() and hasattr(win, "_apply_caption"):
            win._apply_caption()

    def set_lyrics(self, lines, trans=None):
        tr = trans
        if isinstance(lines, str) or isinstance(tr, str):
            try:
                import lyrics as lyric_mod
                if isinstance(lines, str):
                    lines = lyric_mod.parse_lrc(lines)
                if isinstance(tr, str):
                    tr = lyric_mod.parse_lrc(tr)
            except Exception:
                lines = []
                tr = []
        self.lines = list(lines or [])
        self.trans = list(tr or [])
        self._tr_map = {}
        self._qrc_map = {}
        self._has_qrc = False
        self._style_hint_until = time.monotonic() + 2.5
        for item in self.trans:
            try:
                self._tr_map[int(item[0])] = item[1]
            except Exception:
                pass
        self.active = -1
        self._stop_anim(self._anim)
        self._anim = None
        self._pos = 0.0
        self._now_ms = 0
        self._anchor_ms = 0.0
        self._anchor_at = 0.0
        self._last_signal_at = 0.0
        self._smooth_ms = 0.0
        self._cur_rect = QRectF()
        self._refresh_style()
        self._fade_in(200)
        self.update()
        self._sync_timer()

    def set_qrc_lines(self, qrc_lines, trans=None):
        """本地 QRC 逐字歌词：[[行起始ms, 行时长ms, [[字, 字起始ms, 字时长ms], ...]], ...]"""
        words_map = {}
        lines = []
        for item in qrc_lines or []:
            try:
                start, words = int(item[0]), item[2]
            except (TypeError, ValueError, IndexError):
                continue
            if not words:
                continue
            text = "".join(str(w[0]) for w in words)
            if not text.strip():
                continue
            lines.append((start, text))
            words_map[start] = words
        if not lines:
            self.set_lyrics([], trans)
            return
        self.set_lyrics(lines, trans)
        self._qrc_map = words_map
        self._has_qrc = True
        self._refresh_style()
        self.update()
        self._sync_timer()

    def current_line(self):
        """当前这句的 (原文, 译文)；没有歌词或还没唱到返回两个空串。"""
        idx = self.active
        if not self.lines or idx < 0 or idx >= len(self.lines):
            return "", ""
        try:
            at, text = self.lines[idx]
            tr = self._tr_map.get(int(at), "")
        except Exception:
            return "", ""
        return (text or "").strip(), (tr or "").strip()

    def set_position(self, ms):
        if not self.lines:
            return
        now = time.monotonic()
        ms = int(ms)
        self._anchor_ms = float(ms)
        self._anchor_at = now
        self._last_signal_at = now
        self._now_ms = int(ms)
        # 拖进度条 / 切歌这类大跳，平滑器直接对齐，免得颜色慢慢追
        if abs(self._smooth_ms - float(ms)) > 500.0:
            self._smooth_ms = float(ms)
        idx = -1
        for i, (at, _text) in enumerate(self.lines):
            if at <= ms:
                idx = i
            else:
                break
        if idx == self.active:
            # 扫过进度交给 _on_tick 外推，这里别再整屏重画
            if self.lyric_style == "karaoke" and idx >= 0 and not self._tick_timer.isActive():
                self.update()
            return
        first = self.active < 0
        self.active = idx
        target = float(max(0, idx))
        if first:
            self._stop_anim(self._anim)
            self._anim = None
            self._pos = target
            self.update()
            return
        # 手动拖很远时别一帧帧滑过去，直接落位；正常播放则平滑滚动
        delta = abs(target - self._pos)
        if delta > 3.2:
            self._stop_anim(self._anim)
            self._anim = None
            self._pos = target
            self.update()
        else:
            self._animate_pos(target, 200 + int(min(delta, 3.0) * 70))

    # ---- 歌词扫动 ----
    def set_playing(self, playing):
        """播放/暂停：暂停时冻住扫过，恢复时从锚点继续走。"""
        playing = bool(playing)
        if playing and not self._playing:
            self._anchor_at = time.monotonic()
        self._playing = playing
        self._sync_timer()

    def _predicted_ms(self):
        """按墙上时钟把最近一次位置信号外推到「现在」。"""
        if not self._playing or not self._anchor_at:
            return self._anchor_ms
        return self._anchor_ms + (time.monotonic() - self._anchor_at) * 1000.0

    def _paint_active_line(self):
        """扫过只需要重画当前行，不碰背景和别的行。"""
        r = self._cur_rect
        if r.isNull() or r.width() <= 0:
            self.update()
            return
        self.update(r.adjusted(-6, -6, 6, 6).toRect())

    def _refresh_style(self):
        """The user can ask for 逐字 even when this song has no QRC file.
        In that case we always fall back to the normal LRC and scroll line by line."""
        req = getattr(self, "_requested_style", "line")
        self.lyric_style = "karaoke" if (req == "karaoke" and getattr(self, "_has_qrc", False)) else "line"

    def set_style(self, style):
        self._requested_style = "karaoke" if style == "karaoke" else "line"
        if self._requested_style == "karaoke":
            self._style_hint_until = time.monotonic() + 2.5
        self._refresh_style()
        self.update()
        self._sync_timer()

    def _sync_timer(self):
        style = getattr(self, "lyric_style", "line")
        want = (style == "karaoke" and self.isVisible() and bool(self.lines)
                and self._playing)
        if want and not self._tick_timer.isActive():
            self._tick_timer.start()
        elif not want and self._tick_timer.isActive():
            self._tick_timer.stop()

    def _on_tick(self):
        if self.lyric_style != "karaoke" or not self.lines:
            self._tick_timer.stop()
            return
        if not self._playing:
            return
        # 播放器 1.6 秒没发位置信号（暂停 API 报错、卡住）就别再外推
        if self._last_signal_at and time.monotonic() - self._last_signal_at > 1.6:
            return
        target = self._predicted_ms()
        if abs(target - self._smooth_ms) > 150.0:
            self._smooth_ms = target
        else:
            self._smooth_ms += (target - self._smooth_ms) * 0.55
        self._now_ms = int(round(self._smooth_ms))
        self._paint_active_line()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync_timer()

    def _paint_karaoke(self, p, rect, text, alpha, start_ms, end_ms=None):
        """当前行：未唱色铺满，再按播放进度裁出已唱部分画前景色。"""
        st = self._stage_colors()
        off = QColor(st["sub"])
        off.setAlphaF(max(0.0, min(1.0, 0.82 * alpha)))
        p.setPen(off)
        p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
        text = text or ""
        if not text or start_ms is None:
            return
        start_ms = int(start_ms)
        if not end_ms or end_ms <= start_ms:
            end_ms = start_ms + 3200
        progress = (float(self._now_ms) - float(start_ms)) / float(end_ms - start_ms)
        if progress <= 0.0:
            return
        progress = min(1.0, progress)
        n = len(text)
        k = int(progress * n)
        frac = progress * n - k
        fm = p.fontMetrics()
        x = float(fm.horizontalAdvance(text[:k]))
        if k < n:
            x += frac * fm.horizontalAdvance(text[k])
        if x <= 0.5:
            return
        on = QColor(st["accent"])
        on.setAlphaF(max(0.0, min(1.0, alpha)))
        p.save()
        p.setClipRect(QRectF(rect.left(), rect.top(), x, rect.height()))
        p.setPen(on)
        p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
        p.restore()

    def _paint_qrc(self, p, rect, text, alpha, words):
        """逐字版扫过：每个字按自己的起止时间推进，字内仍然连续扫。"""
        st = self._stage_colors()
        off = QColor(st["sub"])
        off.setAlphaF(max(0.0, min(1.0, 0.82 * alpha)))
        p.setPen(off)
        p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
        if not words:
            return
        fm = p.fontMetrics()
        now = float(self._now_ms)
        x = 0.0
        for item in words:
            try:
                wt, ws, wd = str(item[0]), float(item[1]), float(item[2])
            except (TypeError, ValueError, IndexError):
                continue
            width = float(fm.horizontalAdvance(wt))
            if now >= ws + wd:
                x += width
            elif now > ws:
                x += width * (now - ws) / max(1.0, wd)
                break
            else:
                break
        if x <= 0.5:
            return
        total = float(fm.horizontalAdvance(text))
        if total > 0:
            x = min(x, max(1.0, total))
        on = QColor(st["accent"])
        on.setAlphaF(max(0.0, min(1.0, alpha)))
        p.save()
        p.setClipRect(QRectF(rect.left(), rect.top(), x, rect.height()))
        p.setPen(on)
        p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
        p.restore()

    # ================= 播放页 =================

    def _play_metrics(self):
        """沉浸页版式：满窗不铺网格纸，顶部细工具条 → 左封面 / 右歌词。"""
        w = max(640, self.width())
        h = max(460, self.height())
        mx = my = 0
        sheet = QRectF(0, 0, w, h)
        inner = int(max(30, round(w * 0.036)))
        head_h = int(max(56, round(h * 0.07)))
        top = int(head_h + max(16, h * 0.028))
        cover = int(max(190, min(h * 0.36, w * 0.30, 380)))
        bottom = int(sheet.bottom() - inner)
        center_y = int((top + bottom) * 0.5)
        # 左侧整列在顶栏和底部内边距之间垂直居中：封面太高会让重心全吊在上半屏。
        # 「暂无逐字歌词」的提示画在切换按钮右侧，不再参与版式计算，
        # 否则切到无逐字的歌时整列会上下跳、小窗里连封面都会缩水。
        avail_h = bottom - top
        block_h = cover + 274
        # 小窗里先把封面收一点，让整列仍完整落在顶栏与底边之间。
        if block_h > avail_h:
            cover = max(190, cover - (block_h - avail_h))
            block_h = cover + 274
        left_x = inner
        gap = int(max(46, round(w * 0.055)))
        right_x = left_x + cover + gap
        right_w = int(sheet.right() - inner - right_x)
        left_top = top + max(0, int((avail_h - block_h) // 2))
        return dict(w=w, h=h, pad=left_x, cover=cover, left_w=cover, gap=gap,
                    right_x=right_x, right_w=right_w, top=top, left_top=left_top, bottom=bottom,
                    center_y=center_y, sheet=sheet, mx=mx, my=my, inner=inner,
                    head_h=head_h)

    def _stage_colors(self):
        """沉浸歌词页的深色舞台：底色与强调色取自当前封面。

        主界面仍按浅/深主题走；这里始终保留暗场，浅色主题下也不变白。
        封面是灰阶、取不到色时退回深色主题的琥珀色。
        """
        cover = getattr(self, "cover", None)
        key = cover.cacheKey() if cover is not None else None
        cached = getattr(self, "_stage_cache", None)
        if cached is not None and getattr(self, "_stage_key", None) == key:
            return cached
        base = dict(PALETTE["dark"])
        base.update({"fg": "#F4EFE6", "fg2": "#D3CEC3",
                     "sub": "#A29D93", "sub2": "#7E7A72"})
        h = None
        if cover is not None and not cover.isNull():
            try:
                img = cover.toImage().scaled(48, 48, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
                sx = sy = sw = ss = vv = 0.0
                for y in range(0, 48, 2):
                    for x in range(0, 48, 2):
                        col = QColor(img.pixel(x, y))
                        hh, satu, val = colorsys.rgb_to_hsv(col.redF(), col.greenF(), col.blueF())
                        if val < 0.12 or satu < 0.10:
                            continue
                        w = satu * min(1.0, 0.25 + val)
                        sx += math.cos(2 * math.pi * hh) * w
                        sy += math.sin(2 * math.pi * hh) * w
                        sw += w
                        ss += satu * w
                        vv += val * w
                if sw > 1e-4:
                    h = (math.atan2(sy, sx) / (2 * math.pi)) % 1.0
                    satu = min(1.0, max(0.0, ss / sw))
                    val = min(1.0, max(0.0, vv / sw))
            except Exception:
                h = None
        if h is not None:
            def hsv(hh, ss_, vv_):
                return QColor.fromHsvF(hh, max(0.0, min(1.0, ss_)), max(0.0, min(1.0, vv_))).name()
            sat = max(0.30, min(0.92, satu))
            base["bg"] = hsv(h, min(0.42, sat * 0.55), 0.075)
            base["page"] = hsv(h, min(0.40, sat * 0.50), 0.125)
            base["panel"] = hsv(h, min(0.38, sat * 0.48), 0.145)
            base["card2"] = hsv(h, min(0.36, sat * 0.46), 0.185)
            base["chip"] = hsv(h, min(0.36, sat * 0.46), 0.175)
            base["hover"] = hsv(h, min(0.36, sat * 0.46), 0.20)
            base["line"] = hsv(h, min(0.32, sat * 0.40), 0.255)
            base["line2"] = hsv(h, min(0.32, sat * 0.42), 0.335)
            base["accent"] = hsv(h, max(0.48, min(0.92, sat * 0.92)), 0.93)
            base["accent2"] = hsv(h, max(0.34, min(0.80, sat * 0.65)), 0.98)
            base["accent_soft"] = hsv(h, min(0.55, sat * 0.55), 0.23)
            base["accent_line"] = hsv(h, min(0.5, sat * 0.6), 0.47)
            base["sel"] = base["accent_soft"]
        self._stage_cache = base
        self._stage_key = key
        return base

    def _paint_backdrop(self, p, rect):
        """封面放大糊成底，再压一层径向暗角 —— 越靠边越黑，字才压得住。

        底色按「尺寸 + 封面」缓存成 QPixmap：扫过时每帧只 blit 一次，
        不再重复做两次 SmoothTransformation 缩放和渐变重绘。
        """
        dpr = self.devicePixelRatioF()
        key = (int(rect.width()), int(rect.height()), self.cover.cacheKey() if self.cover is not None else 0, round(dpr, 2),
               bool(getattr(self.window(), 'is_dark', False)))
        pix = getattr(self, "_bg_cache", None)
        if pix is None or getattr(self, "_bg_key", None) != key:
            pix = QPixmap(max(1, int(rect.width() * dpr)),
                          max(1, int(rect.height() * dpr)))
            pix.setDevicePixelRatio(dpr)
            pix.fill(QColor(self._stage_colors()["bg"]))
            bp = QPainter(pix)
            try:
                self._paint_backdrop_raw(bp, QRectF(0, 0, rect.width(), rect.height()))
            finally:
                bp.end()
            self._bg_cache = pix
            self._bg_key = key
        p.save()
        p.drawPixmap(rect.topLeft(), pix)
        p.restore()

    def _paint_backdrop_raw(self, p, rect):
        """满窗口的深色舞台：底色 + 封面主色晕 + 纸纹，不画外页网格/内嵌纸片。"""
        c = self._stage_colors()
        w, h = int(rect.width()), int(rect.height())
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(rect, QColor(c["bg"]))
        _ac = QColor(c["accent"])
        washes = ((0.84, -0.08, 960, 520, (_ac.red(), _ac.green(), _ac.blue(), 30)),
                  (-0.06, 1.04, 780, 560, (_ac.red(), _ac.green(), _ac.blue(), 12)))
        for fx, fy, sw, sh, rgba in washes:
            g = QRadialGradient(QPointF(w * fx, h * fy), max(sw, sh) / 2.0)
            g.setColorAt(0.0, QColor(*rgba))
            g.setColorAt(1.0, QColor(rgba[0], rgba[1], rgba[2], 0))
            g.setSpread(QRadialGradient.PadSpread)
            p.fillRect(rect, QBrush(g))
        gp = grain_pixmap(True)
        p.save()
        p.setOpacity(0.5)
        p.drawTiledPixmap(0, 0, w, h, gp)
        p.restore()
        p.restore()

    def _pill_size(self, p, label, height=24):
        f = QFont(self.font())
        f.setPixelSize(max(9, int(height * 0.48)))
        f.setWeight(QFont.DemiBold)
        f.setFamily("Consolas")
        p.setFont(f)
        return 14 + p.fontMetrics().horizontalAdvance(label)

    def _draw_pills(self, p, track, x, y, height=24):
        """歌名下面那排格式胶囊：沿用主界面的五种低饱和语义色和描边。"""
        win = self.window()
        c = self._stage_colors()
        items = []
        try:
            files = win.format_files(track) if track is not None else []
        except Exception:
            files = []
        for key, _path, _size in files:
            label = key.upper()
            if label not in items:
                items.append(label)
        if not items:
            items = ["MFLAC"]
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        for label in items:
            w = self._pill_size(p, label, height)
            fg, bg, bd = pill_style(PALETTE["dark"], label)
            p.setPen(QPen(QColor(bd), 1))
            p.setBrush(QColor(bg))
            p.drawRoundedRect(QRectF(x, y, w, height), 4, 4)
            p.setPen(QColor(fg))
            p.drawText(QRectF(x, y, w, height), Qt.AlignCenter, label)
            x += w + 5
        p.restore()
        return x

    def _cover_for(self, w, h):
        """沉浸页大封面按尺寸缓存；扫过每帧重画时不用重新缩放。"""
        if self.cover is None:
            return None
        dpr = self.devicePixelRatioF()
        key = (int(w), int(h), round(dpr, 2))
        if self._cover_cache is not None and self._cover_key == key:
            return self._cover_cache
        self._cover_cache = cover_pixmap(self.cover, int(w), dpr)
        self._cover_key = key
        return self._cover_cache

    def _draw_cover(self, p, rect, radius=18):
        c = self._stage_colors()
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        # 自绘阴影：不挂 QGraphicsDropShadowEffect，免得 grab / 缩放出岔子
        for i, alpha in ((22, 26), (12, 40), (5, 62)):
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(-i, -i + 10, i, i + 10),
                                radius + i, radius + i)
            p.fillPath(path, QColor(0, 0, 0, alpha))
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.setClipPath(path)
        pix = self._cover_for(int(rect.width()), int(rect.height()))
        if pix is not None:
            p.drawPixmap(rect.toRect(), pix)
        else:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(c["card2"]))
            grad.setColorAt(1.0, QColor(c["accent_soft"]))
            p.fillRect(rect, grad)
            f = p.font()
            f.setPointSizeF(26)
            p.setFont(f)
            p.setPen(QColor(c["sub"]))
            p.drawText(rect, Qt.AlignCenter, "\u266a")
        p.restore()

    def _draw_controls(self, p, areas):
        win = self.window()
        c = self._stage_colors()
        playing = False
        try:
            playing = win.player.is_playing()
        except Exception:
            playing = False
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        for kind in ("prev", "next"):
            r = areas[kind]
            cx, cy = r.center().x(), r.center().y()
            s = r.height() * 0.24
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["fg2"]))
            if kind == "prev":
                bar_x, base_x, tip_x = cx - s * 1.05, cx + s * 0.72, cx - s * 0.42
            else:
                bar_x, base_x, tip_x = cx + s * 1.05 - 2.4, cx - s * 0.72, cx + s * 0.42
            p.drawRoundedRect(QRectF(bar_x, cy - s, 2.4, s * 2), 1.2, 1.2)
            path = QPainterPath()
            path.moveTo(base_x, cy - s)
            path.lineTo(tip_x, cy)
            path.lineTo(base_x, cy + s)
            path.closeSubpath()
            p.drawPath(path)
        # main play button: accent circle + page-colour glyph
        r = areas["play"]
        hot = getattr(self, "_hot", None) == "play"
        p.setPen(Qt.NoPen)
        p.setOpacity(0.86 if hot else 1.0)
        p.setBrush(QColor(c["accent"]))
        p.drawEllipse(r.center(), r.width() / 2.0, r.height() / 2.0)
        p.setOpacity(1.0)
        cx, cy = r.center().x(), r.center().y()
        p.setBrush(QColor(c["page"]))
        if playing:
            bw = r.width() * 0.11
            p.drawRoundedRect(QRectF(cx - bw * 2.4, cy - r.height() * 0.15, bw, r.height() * 0.3), bw / 2, bw / 2)
            p.drawRoundedRect(QRectF(cx + bw * 1.4, cy - r.height() * 0.15, bw, r.height() * 0.3), bw / 2, bw / 2)
        else:
            path = QPainterPath()
            s = r.height() * 0.17
            path.moveTo(cx - s * 0.7, cy - s)
            path.lineTo(cx + s, cy)
            path.lineTo(cx - s * 0.7, cy + s)
            path.closeSubpath()
            p.drawPath(path)
        # format button
        fr = areas["fmt"]
        path = QPainterPath()
        path.addRoundedRect(fr, 4, 4)
        p.setPen(QPen(QColor(c["line"]), 1))
        p.setBrush(QColor(c["panel"]))
        p.drawPath(path)
        label = "MP3"
        try:
            cur = (win.fmt_btn.text() or "").replace("\u25be", "").strip()
            if cur:
                label = cur
        except Exception:
            pass
        f = p.font()
        f.setPixelSize(11)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(c["fg2"]))
        p.drawText(fr.adjusted(0, 0, -14, 0), Qt.AlignCenter, label)
        p.setPen(QPen(QColor(c["sub"]), 1.4))
        cx2, cy2 = fr.right() - 11, fr.center().y()
        p.drawLine(QPointF(cx2 - 3, cy2 - 1.6), QPointF(cx2, cy2 + 1.4))
        p.drawLine(QPointF(cx2 + 3, cy2 - 1.6), QPointF(cx2, cy2 + 1.4))
        # play order
        orr = areas.get("order")
        if orr is not None:
            path = QPainterPath()
            path.addRoundedRect(orr, 4, 4)
            hot_order = getattr(self, "_hot", None) == "order"
            p.setPen(QPen(QColor(c["line2"] if hot_order else c["line"]), 1))
            p.setBrush(QColor(c["chip"] if hot_order else c["panel"]))
            p.drawPath(path)
            seq = "顺序"
            try:
                seq = "随机" if win.player.shuffle() else "顺序"
            except Exception:
                pass
            p.setFont(f)
            p.setPen(QColor(c["fg2"]))
            p.drawText(orr, Qt.AlignCenter, seq)
        p.restore()

    def _draw_style_switch(self, p, x, y, limit_right=None):
        """逐行/逐字模式切换：和格式、顺序一起收进左下控件区。"""
        c = self._stage_colors()
        sw, sh = 112, 28
        swr = QRectF(x, y, sw, sh)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(swr, 4, 4)
        p.setBrush(QColor(c["panel"]))
        p.setPen(QPen(QColor(c["line"]), 1))
        p.drawPath(path)
        req = getattr(self, "_requested_style", getattr(self, "lyric_style", "line"))
        for i, (label, key, st) in enumerate((("逐行", "style_line", "line"),
                                               ("逐字", "style_karaoke", "karaoke"))):
            r = QRectF(swr.left() + i * sw / 2.0, swr.top(), sw / 2.0, sh)
            active = (req == st)
            hot = getattr(self, "_hot", None) == key
            if active:
                pp = QPainterPath()
                pp.addRoundedRect(r.adjusted(2, 2, -2, -2), 4, 4)
                p.fillPath(pp, QColor(c["accent"]))
            elif hot:
                pp = QPainterPath()
                pp.addRoundedRect(r.adjusted(2, 2, -2, -2), 4, 4)
                p.fillPath(pp, QColor(c["hover"]))
            fx = QFont(self.font())
            fx.setPixelSize(11)
            fx.setWeight(QFont.Bold if active else QFont.DemiBold)
            p.setFont(fx)
            p.setPen(QColor(c["page"] if active else c["fg2"]))
            p.drawText(r, Qt.AlignCenter, label)
            self._areas[key] = r
        # 「暂无逐字」只在刚切换、刚切歌的 2.5 秒里出现，而且不越过左列右边界，
        # 免得这行字压到右边的歌词上。
        if (req == "karaoke" and not getattr(self, "_has_qrc", False)
                and getattr(self, "_style_hint_until", 0.0) > time.monotonic()):
            fh = QFont(self.font())
            fh.setPixelSize(11)
            p.setFont(fh)
            p.setPen(QColor(c["warn"]))
            hx = x + sw + 10
            avail = 140.0
            if limit_right is not None:
                avail = min(avail, max(0.0, limit_right - hx))
            if avail >= 44:
                p.drawText(QRectF(hx, y + sh / 2.0 - 9, avail, 18),
                           Qt.AlignLeft | Qt.AlignVCenter, "暂无逐字")
        p.restore()

    def _draw_header(self, p, m):
        """满窗沉浸页的顶部细工具条：左箭头返回，右侧最小化/最大化/关闭。"""
        c = self._stage_colors()
        win = self.window()
        sheet = m["sheet"]
        left = sheet.left() + m["inner"]
        right = sheet.right() - m["inner"]
        cy = sheet.top() + m["head_h"] / 2.0
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        # 左上：一个小箭头 = 回到曲库
        back = QRectF(left - 8, cy - 16, 34, 32)
        hot_back = getattr(self, "_hot", None) == "back"
        if hot_back:
            bp = QPainterPath()
            bp.addRoundedRect(back, 5, 5)
            p.fillPath(bp, QColor(c["chip"]))
        pen = QPen(QColor(c["accent"] if hot_back else c["fg2"]), 1.9)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        cx, c0 = back.center().x(), back.center().y()
        p.drawLine(QPointF(cx + 5, c0), QPointF(cx - 5, c0))
        p.drawLine(QPointF(cx - 5, c0), QPointF(cx - 0.5, c0 - 4.5))
        p.drawLine(QPointF(cx - 5, c0), QPointF(cx - 0.5, c0 + 4.5))
        self._areas["back"] = back

        # 右上：窗口三个按钮（和主窗顶栏同一套字形/节奏）
        bw, bh = 32, 28
        close = QRectF(right - bw, cy - bh / 2.0, bw, bh)
        maxr = QRectF(close.left() - bw, close.top(), bw, bh)
        minr = QRectF(close.left() - bw * 2, close.top(), bw, bh)
        self._areas["win_min"] = minr
        self._areas["win_max"] = maxr
        self._areas["win_close"] = close
        hot = getattr(self, "_hot", None)
        for key, r in (("win_min", minr), ("win_max", maxr), ("win_close", close)):
            if hot == key:
                rp = QPainterPath()
                rp.addRoundedRect(r, 5, 5)
                p.fillPath(rp, QColor(c["fail"] if key == "win_close" else c["chip"]))
        for key, r, colr in (("win_min", minr, c["fg2"]), ("win_max", maxr, c["fg2"]),
                             ("win_close", close, c["fail"] if hot == "win_close" else c["fg2"])):
            cx, c0 = r.center().x(), r.center().y()
            pen = QPen(QColor(colr), 1.5)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            if key == "win_min":
                p.drawLine(QPointF(cx - 5, c0), QPointF(cx + 5, c0))
            elif key == "win_max":
                try:
                    maximized = win.isMaximized()
                except Exception:
                    maximized = False
                if maximized:
                    p.drawRoundedRect(QRectF(cx - 5, c0 - 3, 8, 8), 1, 1)
                    p.drawLine(QPointF(cx - 3, c0 - 3), QPointF(cx - 3, c0 - 5))
                    p.drawLine(QPointF(cx - 3, c0 - 5), QPointF(cx + 5, c0 - 5))
                    p.drawLine(QPointF(cx + 5, c0 - 5), QPointF(cx + 5, c0 + 3))
                else:
                    p.drawRoundedRect(QRectF(cx - 5, c0 - 5, 10, 10), 1.5, 1.5)
            else:
                p.drawLine(QPointF(cx - 4, c0 - 4), QPointF(cx + 4, c0 + 4))
                p.drawLine(QPointF(cx + 4, c0 - 4), QPointF(cx - 4, c0 + 4))
        # 顶栏和内容之间只留一条细分隔线
        p.setPen(QPen(QColor(c["line"]), 1))
        p.drawLine(QPointF(left, sheet.top() + m["head_h"] - 1), QPointF(right, sheet.top() + m["head_h"] - 1))
        p.restore()

    def _draw_left(self, p, m, areas):
        win = self.window()
        c = self._stage_colors()
        pad, top, cover = m["pad"], m["left_top"], m["cover"]
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        self._draw_cover(p, QRectF(pad, top, cover, cover))
        y = top + cover + 24
        f = p.font()
        f.setPixelSize(30)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(c["fg"]))
        p.drawText(QRectF(pad, y, m["left_w"], 40), Qt.AlignLeft | Qt.AlignVCenter,
                   self.title or "未在播放")
        y += 40 + 8
        f.setPixelSize(14)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(c["sub"]))
        p.drawText(QRectF(pad, y, m["left_w"], 22), Qt.AlignLeft | Qt.AlignVCenter,
                   self.artist or "")
        y += 22 + 12
        self._draw_pills(p, getattr(win, "_current_track", None), pad, y)
        y += 24 + 20
        # slim progress bar
        dur = 1
        pos = 0
        try:
            dur = max(1, win.player.duration())
            pos = max(0, min(dur, win.player.position()))
        except Exception:
            pass
        ratio = pos / float(dur)
        track = QRectF(pad, y, cover, 4)
        path = QPainterPath()
        path.addRoundedRect(track, 2, 2)
        p.fillPath(path, QColor(c["line"]))
        if ratio > 0:
            fill = QRectF(pad, y, max(4.0, cover * ratio), 4)
            path = QPainterPath()
            path.addRoundedRect(fill, 2, 2)
            p.fillPath(path, QColor(c["accent"]))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["accent"]))
        p.drawEllipse(QPointF(pad + cover * ratio, y + 2), 4.5, 4.5)
        areas["seek"] = QRectF(pad, y - 8, cover, 20)
        y += 4 + 10
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(c["sub"]))
        pos_text = format_time(pos / 1000.0) if pos > 0 else "0:00"
        dur_text = format_time(dur / 1000.0) if dur > 0 else "0:00"
        p.drawText(QRectF(pad, y, 60, 16), Qt.AlignLeft | Qt.AlignVCenter, pos_text)
        p.drawText(QRectF(pad + cover - 60, y, 60, 16),
                   Qt.AlignRight | Qt.AlignVCenter, dur_text)
        y += 16 + 16
        areas["prev"] = QRectF(pad, y + 3, 32, 32)
        areas["play"] = QRectF(pad + 62, y, 38, 38)
        areas["next"] = QRectF(pad + 124, y + 3, 32, 32)
        # 第二排：格式 / 播放顺序 / 歌词模式统一收进左下，坐标按封面列宽走，不侵入右侧歌词。
        ry = y + 50
        areas["fmt"] = QRectF(pad, ry, 76, 28)
        areas["order"] = QRectF(pad + 83, ry, 60, 28)
        self._draw_controls(p, areas)
        self._draw_style_switch(p, pad + 151, ry, limit_right=pad + cover)
        # 第三排：音量。拖动时滑块正上方浮出百分比，停手 1 秒后收起。
        vy = ry + 28 + 26
        vol_w = max(150.0, cover * 0.62)
        vol_rect = QRectF(pad, vy, vol_w, 18)
        areas["volume"] = vol_rect.adjusted(-6, -6, 6, 8)
        self._draw_volume(p, vol_rect)
        p.restore()

    def _draw_volume(self, p, rect):
        """第三排音量条：细轨 + 橙色填充 + 小圆点，拖动时上方浮出百分比。"""
        win = self.window()
        c = self._stage_colors()
        try:
            vol = int(win.volume.value())
        except Exception:
            vol = 80
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        f = p.font()
        f.setPixelSize(11)
        f.setWeight(QFont.Medium)
        p.setFont(f)
        p.setPen(QColor(c["sub"]))
        p.drawText(QRectF(rect.x(), rect.y() - 1, 30, rect.height()),
                   Qt.AlignLeft | Qt.AlignVCenter, "音量")
        track = QRectF(rect.x() + 34, rect.center().y() - 1.5,
                       max(60.0, rect.width() - 34), 3)
        path = QPainterPath()
        path.addRoundedRect(track, 1.5, 1.5)
        p.fillPath(path, QColor(c["line"]))
        ratio = max(0.0, min(1.0, vol / 100.0))
        if ratio > 0:
            fill = QRectF(track.x(), track.y(), max(3.0, track.width() * ratio), 3)
            path = QPainterPath()
            path.addRoundedRect(fill, 1.5, 1.5)
            p.fillPath(path, QColor(c["accent"]))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["accent"]))
        p.drawEllipse(QPointF(track.x() + track.width() * ratio,
                              track.center().y()), 5, 5)
        if time.time() < getattr(self, "_vol_pop_until", 0.0):
            txt = "%d%%" % vol
            bw, bh = 42.0, 20.0
            bx = track.x() + track.width() * ratio - bw / 2.0
            bx = max(track.x(), min(bx, track.right() - bw))
            bubble = QRectF(bx, track.y() - bh - 10, bw, bh)
            path = QPainterPath()
            path.addRoundedRect(bubble, 6, 6)
            p.setPen(QPen(QColor(c["line"]), 1))
            p.setBrush(QColor(c["chip"]))
            p.drawPath(path)
            p.setPen(QColor(c["fg"]))
            p.drawText(bubble, Qt.AlignCenter, txt)
        p.restore()

    def _vol_set(self, x):
        """把点击/拖动位置换算成 0-100 音量；同步托盘滑块，1 秒内保留数字。"""
        win = self.window()
        r = self._areas.get("volume")
        if r is None:
            return
        left = r.x() + 6 + 34.0
        right = r.right() - 6
        if right <= left:
            return
        ratio = max(0.0, min(1.0, (x - left) / (right - left)))
        try:
            win.volume.setValue(int(round(ratio * 100)))
        except Exception:
            return
        self._vol_pop_until = time.time() + 1.0
        self.update()

    def paintEvent(self, event):
        m = self._play_metrics()
        ls = float(getattr(self.window(), "lyric_font_scale", 1.0) or 1.0)
        ls = max(0.8, min(1.6, ls))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), ROUND_WINDOW_RADIUS, ROUND_WINDOW_RADIUS)
        p.setClipPath(clip)
        rect = QRectF(self.rect())
        self._paint_backdrop(p, rect)
        win = self.window()
        c = self._stage_colors()
        self._areas = {}
        self.setMouseTracking(True)
        self._draw_header(p, m)

        # ---- right: lyrics ----
        rx = m["right_x"]
        rw = m["right_w"]
        line_h = 82.0
        center_y = m["center_y"]
        p.setOpacity(max(0.0, min(1.0, self._fade)))
        if self.lines:
            base = max(0.0, float(self._pos))
            for i, (at, text) in enumerate(self.lines):
                off = i - base
                if off < -3.9 or off > 3.9:
                    continue
                d = abs(off)
                alpha = 1.0
                if d > 3.2:
                    alpha = max(0.0, 1.0 - (d - 3.2) / 0.8)
                y = center_y + off * line_h
                cur = d < 0.5
                f = p.font()
                if cur:
                    f.setPixelSize(int(34 * ls))
                    f.setWeight(QFont.Bold)
                    if self.lyric_style == "karaoke":
                        col = QColor(c["fg"])
                        col.setAlphaF(max(0.0, min(1.0, alpha)))
                    else:
                        col = QColor(c["accent"])
                        col.setAlphaF(max(0.0, min(1.0, alpha)))
                else:
                    f.setPixelSize(int(23 * ls))
                    f.setWeight(QFont.DemiBold)
                    col = QColor(c["fg"])
                    dim = max(0.18, 0.56 - 0.12 * max(0.0, d - 0.5))
                    col.setAlphaF(max(0.0, min(1.0, dim * alpha)))
                p.setFont(f)
                p.setPen(col)
                line_rect = QRectF(rx, y - 34, rw, 54)
                if cur:
                    self._cur_rect = QRectF(rx, y - 44, rw, 88)
                if cur and self.lyric_style == "karaoke":
                    next_ms = None
                    if i + 1 < len(self.lines):
                        next_ms = int(self.lines[i + 1][0])
                    words = self._qrc_map.get(int(at))
                    if words:
                        self._paint_qrc(p, line_rect, text, alpha, words)
                    else:
                        self._paint_karaoke(p, line_rect, text, alpha, int(at), next_ms)
                else:
                    p.drawText(line_rect, Qt.AlignLeft | Qt.AlignVCenter, text)
                tr = self._tr_map.get(int(at), "")
                if tr and d < 2.4:
                    f.setPixelSize(int(14 * ls))
                    f.setWeight(QFont.Normal)
                    p.setFont(f)
                    tr_col = QColor(c["sub"])
                    tr_col.setAlphaF(max(0.0, min(1.0, alpha)))
                    p.setPen(tr_col)
                    p.drawText(QRectF(rx, y + 20, rw, 24),
                               Qt.AlignLeft | Qt.AlignTop, tr)
        else:
            f = p.font()
            f.setPixelSize(int(17 * ls))
            p.setFont(f)
            p.setPen(QColor(c["sub"]))
            p.drawText(QRectF(rx, m["top"], rw, m["bottom"] - m["top"]),
                       Qt.AlignLeft | Qt.AlignVCenter, "暂时没有找到这首歌的歌词")
        p.setOpacity(1.0)

        # ---- left ----
        self._draw_left(p, m, self._areas)
        # 外缘细描边：和主窗 / 弹窗同一套圆角边框（clipPath 已做抗锯齿）
        p.setClipping(False)
        p.setPen(QPen(QColor(c["line"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0),
                          ROUND_WINDOW_RADIUS - 0.5, ROUND_WINDOW_RADIUS - 0.5)
        p.end()

    # ---- 播放页点击 ----
    def _emit_seek(self, x):
        m = self._play_metrics()
        ratio = (float(x) - m["pad"]) / max(1.0, float(m["cover"]))
        ratio = max(0.0, min(1.0, ratio))
        win = self.window()
        try:
            dur = win.player.duration()
            if dur:
                win.player.seek(int(dur * ratio))
                self.update()
        except Exception:
            pass

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        if not self._areas:
            self._drag_press = event.globalPosition().toPoint()
            super().mousePressEvent(event)
            return
        self._drag_press = None
        pos = event.position()
        win = self.window()
        areas = self._areas
        if areas.get("back") is not None and areas["back"].contains(pos):
            win.lyric_btn.setChecked(False)
            return
        if areas.get("win_min") is not None and areas["win_min"].contains(pos):
            win.showMinimized()
            return
        if areas.get("win_max") is not None and areas["win_max"].contains(pos):
            win.toggle_max_restore()
            self.update()
            return
        if areas.get("win_close") is not None and areas["win_close"].contains(pos):
            win.close()
            return
        if areas.get("style_line") is not None and areas["style_line"].contains(pos):
            win.set_lyric_style("line")
            return
        if areas.get("style_karaoke") is not None and areas["style_karaoke"].contains(pos):
            win.set_lyric_style("karaoke")
            return
        if areas.get("play") is not None and areas["play"].contains(pos):
            win.player_toggle()
            self.update()
            return
        if areas.get("prev") is not None and areas["prev"].contains(pos):
            win.player_prev()
            self.update()
            return
        if areas.get("next") is not None and areas["next"].contains(pos):
            win.player_next()
            self.update()
            return
        if areas.get("fmt") is not None and areas["fmt"].contains(pos):
            try:
                win.show_format_menu(event.globalPosition().toPoint())
            except Exception:
                win.show_format_menu()
            return
        if areas.get("order") is not None and areas["order"].contains(pos):
            win.toggle_play_order()
            self.update()
            return
        if areas.get("volume") is not None and areas["volume"].contains(pos):
            self._vol_drag = True
            self._vol_set(pos.x())
            return
        if areas.get("seek") is not None and areas["seek"].contains(pos):
            self._emit_seek(pos.x())
            return
        self._drag_press = event.globalPosition().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_press = None
        if self._vol_drag:
            self._vol_drag = False
            QTimer.singleShot(1100, self.update)   # 1 秒后把浮出的数字收掉
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self._areas:
            pos = event.position()
            if not any(r is not None and r.contains(pos) for r in self._areas.values()):
                self.window().toggle_max_restore()
                return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if getattr(self, "_vol_drag", False) and (event.buttons() & Qt.LeftButton):
            self._vol_set(event.position().x())
            return
        press = getattr(self, "_drag_press", None)
        if press is not None and (event.buttons() & Qt.LeftButton):
            if (event.globalPosition().toPoint() - press).manhattanLength() >= QApplication.startDragDistance():
                self._drag_press = None
                wh = self.window().windowHandle()
                if wh is not None:
                    wh.startSystemMove()
                return
        if not self._areas:
            super().mouseMoveEvent(event)
            return
        pos = event.position()
        hot = None
        for key in ("play", "prev", "next", "fmt", "order", "seek", "back", "style_line", "style_karaoke",
                    "volume", "win_min", "win_max", "win_close"):
            r = self._areas.get(key)
            if r is not None and r.contains(pos):
                hot = key
                break
        if hot != getattr(self, "_hot", None):
            self._hot = hot
            self.setCursor(Qt.PointingHandCursor if hot else Qt.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hot = None
        self.setCursor(Qt.ArrowCursor)
        self.update()
        super().leaveEvent(event)

class LyricStrip(QWidget):
    """播放条上方那两行歌词：当前一句压着下一句，扫一眼就知道唱到哪。

    没有歌词时整条收起来，别白占一行高度。
    """

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.setObjectName("lyricStrip")
        self.setFixedHeight(48)
        self.setMinimumWidth(300)
        self.setMaximumWidth(470)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.lines = []
        self.trans = []
        self.index = -1
        self.hide()

    def sync_visibility(self):
        """歌词页开着的时候这条就收起来 —— 两处同时显示同一句歌词没有意义。"""
        btn = getattr(self.win, "lyric_btn", None)
        panel_open = bool(btn is not None and btn.isChecked())
        self.setVisible(bool(self.lines) and not panel_open)

    def clear(self):
        self.lines = []
        self.trans = []
        self.index = -1
        self.sync_visibility()

    def set_lyrics(self, lines, trans=None):
        self.lines = list(lines or [])
        self.trans = list(trans or [])
        self.index = -1
        self.sync_visibility()
        self.update()

    def set_position(self, ms):
        if not self.lines:
            return
        idx = -1
        for i, (at, _text) in enumerate(self.lines):
            if at <= ms:
                idx = i
            else:
                break
        idx = max(0, idx)
        if idx != self.index:
            self.index = idx
            self.update()

    def paintEvent(self, event):
        if not self.lines:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        c = PALETTE["dark" if getattr(self.win, "is_dark", False) else "light"]
        # 这一条夹在页面卡片和播放条中间，铺满底色就成了一条灰带；只画字
        idx = max(0, min(self.index, len(self.lines) - 1))
        pair = []
        for offset in (0, 1):
            i = idx + offset
            if i < len(self.lines):
                pair.append(self.lines[i][1])
        if len(pair) == 1 and idx > 0:
            pair.insert(0, self.lines[idx - 1][1])
        if not pair:
            return

        width = max(120, self.width() - 8)
        x = (self.width() - width) // 2

        font = QFont(self.font())
        font.setPointSizeF(12.5)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        cur = p.fontMetrics().elidedText(pair[0], Qt.ElideRight, width)
        if len(pair) >= 2:
            font.setPointSizeF(9.5)
            font.setWeight(QFont.Normal)
            p.setFont(font)
            nxt = p.fontMetrics().elidedText(pair[1], Qt.ElideRight, width)
            p.setPen(QColor(c["accent"]))
            p.drawText(QRect(x, 1, width, 26), Qt.AlignCenter, cur)
            col = QColor(c["sub"])
            col.setAlpha(205)
            p.setPen(col)
            p.drawText(QRect(x, 27, width, 18), Qt.AlignCenter, nxt)
        else:
            p.setPen(QColor(c["accent"]))
            p.drawText(QRect(x, 11, width, 26), Qt.AlignCenter, cur)


class TaskPanel(QWidget):
    """曲库标题右侧的两条任务进度：解密、转码。

    不再浮在窗口顶层 —— 放在页面里跟着卡片走，颜色从 PALETTE 取，
    切主题自动跟着变，也不抢焦点、不挡操作。
    """

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        # 宽窗放满 372；窄窗让布局把它压到 232，别把徽章和歌词条挤出去
        self.setFixedHeight(52)
        self.setMinimumWidth(232)
        self.setMaximumWidth(372)
        self.resize(372, 52)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.dec_done = 0
        self.dec_total = 0
        self.conv_done = 0
        self.conv_total = 0
        self.note = ""
        self._active = False
        self._done_timer = QTimer(self)
        self._done_timer.setSingleShot(True)
        self._done_timer.timeout.connect(self._hide_done)

    def sizeHint(self):
        return QSize(372, 52)

    def minimumSizeHint(self):
        return QSize(232, 52)

    # ---- 数据 ----
    def begin(self, total=0):
        self.dec_done = 0
        self.dec_total = int(total or 0)
        self.conv_done = 0
        self.conv_total = 0
        self.note = ""
        self._active = True
        self._done_timer.stop()
        self.setVisible(True)
        self.update()

    def set_decrypt(self, done, total=0):
        self.dec_done = int(done or 0)
        if total:
            self.dec_total = int(total)
        self._active = True
        self.setVisible(True)
        self.update()

    def set_convert(self, done, total=0):
        self.conv_done = int(done or 0)
        if total:
            self.conv_total = int(total)
        self._active = True
        self.setVisible(True)
        self.update()

    def say(self, text):
        self.note = text or ""
        self.setToolTip(self.note)
        self.update()

    def finish(self, ok=0, fail=0, skip=0, elapsed=0.0):
        self._active = False
        if self.dec_total:
            self.dec_done = self.dec_total
        if self.conv_total:
            self.conv_done = self.conv_total
        self.note = ""
        self.update()
        self._done_timer.start(3500)

    def _hide_done(self):
        if not self._active:
            self.setVisible(False)

    @property
    def ratio(self):
        return (float(self.dec_done) / self.dec_total) if self.dec_total else 0.0

    # ---- 绘制 ----
    def paintEvent(self, _event):
        c = PALETTE["dark" if getattr(self.host, "is_dark", False) else "light"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        fs = getattr(self.host, "font_scale", 1.0) or 1.0
        width = self.width()

        rows = (
            ("解密", self.dec_done, self.dec_total, c["accent"]),
            ("转码", self.conv_done, self.conv_total, c["ok"]),
        )
        for i, (label, done, total, ink) in enumerate(rows):
            top = i * 27
            lab_font = QFont(self.font())
            lab_font.setPointSizeF(8.8 * fs)
            lab_font.setWeight(QFont.DemiBold)
            p.setFont(lab_font)
            p.setPen(QColor(c["fg2"]))
            p.drawText(QRect(0, top, 44, 17), Qt.AlignLeft | Qt.AlignVCenter, label)

            num_font = QFont(self.font())
            num_font.setPointSizeF(8.6 * fs)
            p.setFont(num_font)
            p.setPen(QColor(c["fg2"] if total and done >= total else c["sub2"]))
            p.drawText(QRect(width - 104, top, 104, 17),
                       Qt.AlignRight | Qt.AlignVCenter, "%d / %d" % (done, total))

            ratio = (float(done) / total) if total else 0.0
            ratio = max(0.0, min(1.0, ratio))
            bar = QRectF(0, top + 20, width, 4)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["chip"]))
            p.drawRoundedRect(bar, 2, 2)
            if ratio > 0:
                p.setBrush(QColor(ink))
                p.drawRoundedRect(QRectF(bar.left(), bar.top(),
                                         max(4.0, bar.width() * ratio), bar.height()), 2, 2)


class NotifyToast(QFrame):
    """屏幕级的轻提示：不抢焦点、不挡鼠标，几秒后自己消失。

    和 ProgressToast 分开，是因为这个只在出错的瞬间露一下脸 ——
    用模态对话框会把用户从手上的操作里拽出来，太重了。
    """

    def __init__(self, host=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint
                         | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput)
        self.host = host
        self._text = ""
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedHeight(48)
        font = QFont(self.font())
        font.setPointSizeF(10.5)
        self.setFont(font)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._set_width(240)

    def _set_width(self, width):
        self.setFixedWidth(max(200, min(860, int(width))))

    def show_message(self, text, duration=3000):
        self._text = text or ""
        fm = QFontMetrics(self.font())
        self._set_width(fm.horizontalAdvance(self._text) + 64)
        self.reposition()
        self.update()
        self.show()
        self.raise_()
        self._timer.start(duration)

    def reposition(self):
        host = self.host
        if host is not None and host.isVisible():
            geo = host.frameGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.top() + int(geo.height() * 0.66)
        else:
            screen = (host.screen() if host is not None else None) or QApplication.primaryScreen()
            geo = screen.availableGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y()
        scr = (host.screen() if host is not None else None) or QApplication.primaryScreen()
        area = scr.availableGeometry()
        x = max(area.left() + 12, min(x, area.right() - self.width() - 12))
        y = max(area.top() + 12, min(y, area.bottom() - self.height() - 12))
        self.move(x, y)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        c = PALETTE["dark" if getattr(self.host, "is_dark", False) else "light"]
        body = QRectF(6, 6, self.width() - 12, self.height() - 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 26))
        p.drawRoundedRect(body.adjusted(0, 2, 0, 2), 12, 12)
        p.setBrush(QColor(c["fg"]))
        p.drawRoundedRect(body, 12, 12)
        p.setPen(QColor(c["panel"]))
        text = p.fontMetrics().elidedText(self._text, Qt.ElideRight, int(body.width()) - 36)
        p.drawText(body, Qt.AlignCenter, text)


# -------------------- 设置页 --------------------
class QrcSyncer(QThread):
    """后台批量补逐字歌词：本地有的跳过，没有的联网拿，2 并发、失败重试一次。"""

    progressed = Signal(int, int, int, int, int)   # done, total, ok, skip, fail
    current = Signal(str)
    all_done = Signal(int, int, int)          # ok, skip, fail
    # 结果统计
    STATE_OK, STATE_SKIP, STATE_FAIL = "ok", "skip", "fail"

    def __init__(self, tracks, retry=1, workers=2, parent=None):
        super().__init__(parent)
        self.tracks = list(tracks)
        self.retry = 1 if retry else 0
        self.workers = max(1, min(4, int(workers)))
        self._stop = False
        self.failed = []                      # [(artist, title, reason)]

    def stop(self):
        self._stop = True

    def _one(self, track):
        title = getattr(track, "title", "") or ""
        artist = getattr(track, "artist", "") or ""
        if not title:
            return self.STATE_FAIL, "没有歌名"
        if self._stop:
            return self.STATE_SKIP, "已取消"
        if qrc_lyric.has_saved(title, artist):
            return self.STATE_SKIP, ""
        self.current.emit("%s - %s" % (artist, title))
        reason = ""
        for attempt in range(self.retry + 1):
            if self._stop:
                return self.STATE_SKIP, "已取消"
            try:
                got = qrc_lyric.fetch_online(title, artist, getattr(track, "duration", 0) or 0)
            except Exception as exc:
                got = {"lines": [], "reason": str(exc)}
            reason = got.get("reason") or ""
            if got.get("lines"):
                if qrc_lyric.save_xml(title, artist, got.get("xml") or ""):
                    return self.STATE_OK, ""
                return self.STATE_FAIL, "缓存写不进去"
            if attempt < self.retry:
                time.sleep(0.4)
        return self.STATE_FAIL, reason or "未知"

    def run(self):
        total = len(self.tracks)
        ok = skip = fail = done = 0
        pool = None
        try:
            pool = ThreadPoolExecutor(max_workers=self.workers)
            futures = {pool.submit(self._one, t): t for t in self.tracks}
            for fut in as_completed(futures):
                if self._stop:
                    for f in futures:
                        f.cancel()
                    break
                try:
                    kind, reason = fut.result()
                except Exception:
                    kind, reason = self.STATE_FAIL, "线程异常"
                if kind == self.STATE_OK:
                    ok += 1
                elif kind == self.STATE_SKIP:
                    skip += 1
                else:
                    fail += 1
                    track = futures[fut]
                    self.failed.append((getattr(track, "artist", ""),
                                        getattr(track, "title", ""), reason))
                done += 1
                self.progressed.emit(done, total, ok, skip, fail)
                time.sleep(0.12)              # 给接口留点间隔
        finally:
            if pool is not None:
                pool.shutdown(wait=False, cancel_futures=True)
        self.all_done.emit(ok, skip, fail)


class DialogTitleBar(QFrame):
    """自绘弹窗标题栏：拖动 + 关闭。"""

    def __init__(self, dialog, title, with_close=True):
        super().__init__(dialog)
        self._dialog = dialog
        self._press = None
        self.setObjectName("dlgBar")
        self.setFixedHeight(42)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 0, 10, 0)
        lay.setSpacing(8)
        t = QLabel(title)
        t.setObjectName("dlgTitle")
        lay.addWidget(t)
        lay.addStretch(1)
        if with_close:
            self.close_btn = QPushButton("×")
            self.close_btn.setObjectName("dlgClose")
            self.close_btn.setFixedSize(30, 30)
            self.close_btn.setCursor(Qt.PointingHandCursor)
            self.close_btn.clicked.connect(self._close)
            lay.addWidget(self.close_btn)

    def _close(self):
        if hasattr(self._dialog, "reject"):
            self._dialog.reject()
        else:
            self._dialog.close()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._press = ev.globalPosition().toPoint()
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press is not None and (ev.buttons() & Qt.LeftButton):
            if (ev.globalPosition().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                wh = self._dialog.windowHandle()
                if wh is not None:
                    wh.startSystemMove()
                return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._press = None
        super().mouseReleaseEvent(ev)


def ask_dialog(parent, title, text, yes_text="确定", no_text="取消",
               default_yes=True, danger=False):
    """Frameless confirm dialog with the same hand-drawn title bar as other dialogs.

    Returns True when the affirmative button was pressed.
    """
    box = QDialog(parent)
    box.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
    box.setAttribute(Qt.WA_TranslucentBackground, True)
    box.setObjectName("updateDlg")
    box.setWindowTitle(title or "提示")
    box.setModal(True)
    box.setMinimumWidth(430)
    outer = QVBoxLayout(box)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    outer.addWidget(DialogTitleBar(box, title or "提示"))
    inner = QVBoxLayout()
    inner.setContentsMargins(24, 16, 24, 20)
    inner.setSpacing(16)
    msg = QLabel(str(text))
    msg.setWordWrap(True)
    msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
    inner.addWidget(msg)
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addStretch(1)
    no = QPushButton(no_text)
    no.setObjectName("ghostBtn")
    no.setMinimumWidth(76)
    no.setFixedHeight(34)
    no.setCursor(Qt.PointingHandCursor)
    no.clicked.connect(box.reject)
    row.addWidget(no)
    yes = QPushButton(yes_text)
    yes.setObjectName("dangerBtn" if danger else "primaryBtn")
    yes.setMinimumWidth(94)
    yes.setFixedHeight(34)
    yes.setCursor(Qt.PointingHandCursor)
    yes.setDefault(default_yes)
    yes.setAutoDefault(True)
    yes.clicked.connect(box.accept)
    row.addWidget(yes)
    inner.addLayout(row)
    outer.addLayout(inner, 1)
    win = parent.window() if parent is not None else None
    if win is not None and hasattr(win, "polish_dialog"):
        win.polish_dialog(box)
    box.setStyleSheet(QApplication.instance().styleSheet() if QApplication.instance() else "")
    if default_yes:
        yes.setFocus()
    accepted = box.exec() == QDialog.DialogCode.Accepted
    box.deleteLater()
    return accepted


class _ClickableFrame(QFrame):
    """整行可点的折叠头：让「作者的话」一行都有点击手感。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_click = None
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover, True)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            cb = self.on_click
            if cb is not None:
                cb()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.on_click is not None:
            self.on_click()
            event.accept()
            return
        super().keyPressEvent(event)


class SupportDialog(QDialog):
    """赞助作者：官网的「赞赏」与「作者的话」本地弹窗，不跳浏览器。

    「作者的话」默认折叠，点击整行展开 / 收起；文字和 8 张配图来自官网。
    """

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setObjectName("supportDlg")
        self.setWindowTitle("支持作者")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.resize(860, 820)
        self._author_open = False
        self._placed = False
        self._build()
        self._apply_theme()

    # ----- 资源 -----
    def _docs_root(self):
        for base in resource_dirs():
            try:
                d = Path(base) / "docs"
                if (d / "support.png").is_file():
                    return d
            except Exception:
                pass
        return Path(__file__).resolve().parent / "docs"

    def _build(self):
        from _support_content import SUPPORT_TITLE, SUPPORT_LEAD, AUTHOR_TITLE, AUTHOR_SUB
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(self, "支持作者"))

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("supportScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll, 1)

        self.body = QWidget(self.scroll)
        self.body.setObjectName("supportBody")
        self.col = QVBoxLayout(self.body)
        self.col.setContentsMargins(26, 20, 26, 26)
        self.col.setSpacing(14)

        card = QFrame(self.body)
        card.setObjectName("supportCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(8)
        lead = QLabel(SUPPORT_LEAD, card)
        lead.setObjectName("supportLead")
        lead.setWordWrap(True)
        lay.addWidget(lead)
        self.support_pic = QLabel(card)
        self.support_pic.setObjectName("supportPic")
        self.support_pic.setAlignment(Qt.AlignCenter)
        pix = QPixmap(str(self._docs_root() / "support.png"))
        if pix.isNull():
            self.support_pic.hide()
        else:
            self.support_pic.setPixmap(pix.scaled(620, 376, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(self.support_pic)
        self.support_tip = QLabel(card)
        self.support_tip.setObjectName("supportTip")
        self.support_tip.setWordWrap(True)
        self.support_tip.setOpenExternalLinks(True)
        self.support_tip.setTextFormat(Qt.RichText)
        self.support_tip.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lay.addWidget(self.support_tip)
        # 联系作者渠道（与官网页脚一致）
        from _support_content import CONTACT_QQ_GROUP, CONTACT_QQ_EMAIL
        contact_row = QHBoxLayout()
        contact_row.setContentsMargins(0, 8, 0, 0)
        contact_row.setSpacing(10)
        contact_label = QLabel("联系作者", card)
        contact_label.setObjectName("supportContactLabel")
        contact_value = QLabel("QQ 群 %s　·　QQ 邮箱 %s" % (CONTACT_QQ_GROUP, CONTACT_QQ_EMAIL), card)
        contact_value.setObjectName("supportContact")
        contact_value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        contact_row.addWidget(contact_label)
        contact_row.addWidget(contact_value)
        contact_row.addStretch(1)
        lay.addLayout(contact_row)
        self.col.addWidget(card)

        self.author_box = QFrame(self.body)
        self.author_box.setObjectName("authorCard")
        al = QVBoxLayout(self.author_box)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(0)
        self.author_head = _ClickableFrame(self.author_box)
        self.author_head.setObjectName("authorHead")
        self.author_head.on_click = self._toggle_author
        hl = QHBoxLayout(self.author_head)
        hl.setContentsMargins(20, 12, 20, 12)
        hl.setSpacing(12)
        self.author_arrow = QLabel("▸", self.author_head)
        self.author_arrow.setObjectName("authorArrow")
        self.author_arrow.setFixedWidth(16)
        self.author_arrow.setAlignment(Qt.AlignCenter)
        hl.addWidget(self.author_arrow)
        tl = QVBoxLayout()
        tl.setSpacing(2)
        at = QLabel(AUTHOR_TITLE, self.author_head)
        at.setObjectName("authorTitle")
        asub = QLabel(AUTHOR_SUB, self.author_head)
        asub.setObjectName("authorSub")
        tl.addWidget(at)
        tl.addWidget(asub)
        hl.addLayout(tl, 1)
        self.author_hint = QLabel("展开", self.author_head)
        self.author_hint.setObjectName("authorHint")
        hl.addWidget(self.author_hint)
        for _lab in (self.author_arrow, at, asub, self.author_hint):
            _lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        al.addWidget(self.author_head)

        self.author_view = QTextBrowser(self.author_box)
        self.author_view.setObjectName("authorView")
        self.author_view.setOpenExternalLinks(True)
        self.author_view.setFrameShape(QFrame.NoFrame)
        self.author_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.author_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.author_view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.author_view.document().setDocumentMargin(0)
        self.author_view.setVisible(False)
        al.addWidget(self.author_view)
        self.col.addWidget(self.author_box)
        self.col.addStretch(1)
        self.scroll.setWidget(self.body)

    def _apply_theme(self):
        from _support_content import SUPPORT_TIP_HTML, author_html
        dark = bool(getattr(self.win, "is_dark", False))
        c = PALETTE["dark" if dark else "light"]
        self.support_tip.setText("<span style='color:%s;'>%s</span>" % (
            c.get("sub", "#6E726D"),
            SUPPORT_TIP_HTML.replace("@@ACCENT@@", c.get("accent", "#B3551D"))))
        docs = self._docs_root()
        self.author_view.document().setBaseUrl(QUrl.fromLocalFile(str(docs) + os.sep))
        self.author_view.document().setDefaultStyleSheet("a { color: %s; }" % c.get("accent", "#B3551D"))
        self.author_view.setHtml(author_html(c))
        self._fit_author()

    def _toggle_author(self):
        self._author_open = not self._author_open
        self.author_view.setVisible(self._author_open)
        self.author_arrow.setText("▾" if self._author_open else "▸")
        self.author_hint.setText("收起" if self._author_open else "展开")
        if self._author_open:
            self._fit_author()
        self.author_view.updateGeometry()
        QTimer.singleShot(0, self._fit_author)

    def _fit_author(self):
        if not self._author_open:
            return
        view = self.author_view
        try:
            w = view.viewport().width() - 2
            if w < 50:
                w = self.body.width() - 60
            if w < 50:
                return
            doc = view.document()
            doc.setTextWidth(w)
            h = int(doc.size().height()) + 28
            if h > 40 and abs(view.height() - h) > 2:
                view.setFixedHeight(min(h, 4000))
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._author_open:
            QTimer.singleShot(0, self._fit_author)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._placed:
            parent = self.parentWidget()
            if parent is not None:
                pg = parent.frameGeometry()
                self.move(pg.center() - self.rect().center())
            self._placed = True
        QTimer.singleShot(0, self._fit_author)


class ConvertDialog(QDialog):
    """「转mp3」小窗：保留源文件 / 码率 / 已存在时怎么办。"""

    def __init__(self, parent, kind, count, bitrate="320k", mp3_dir="", input_dir="",
                 embed_cover=False):
        super().__init__(parent)
        self.kind = kind
        self.count = int(count)
        self.mp3_dir = mp3_dir or ""
        self.input_dir = input_dir or ""
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        if parent is not None:
            self.setGeometry(parent.geometry())
        self.setStyleSheet("QFrame#convVeil { background: rgba(16, 16, 16, 0.34); border-radius: 14px; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        veil = QFrame()
        veil.setObjectName("convVeil")
        root.addWidget(veil)
        outer = QVBoxLayout(veil)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch(1)
        line = QHBoxLayout()
        line.addStretch(1)
        card = QFrame()
        card.setObjectName("optPanel")
        card.setFixedWidth(368)
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(38)
        shadow.setColor(QColor(0, 0, 0, 120))
        shadow.setOffset(0, 10)
        card.setGraphicsEffect(shadow)
        line.addWidget(card, 0, Qt.AlignVCenter)
        line.addStretch(1)
        outer.addLayout(line)
        outer.addStretch(1)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(4)
        title = QLabel("%s 转 MP3" % kind.upper())
        title.setObjectName("optTitle")
        head.addWidget(title)
        head.addStretch(1)
        close_x = QPushButton("×")
        close_x.setObjectName("dlgCloseLight")
        close_x.setFixedSize(24, 24)
        close_x.setCursor(Qt.PointingHandCursor)
        close_x.setToolTip("关闭")
        close_x.clicked.connect(self.reject)
        head.addWidget(close_x)
        lay.addLayout(head)
        hint = QLabel(self._out_hint())
        hint.setObjectName("optHint")
        if self.mp3_dir:
            hint.setToolTip(self.mp3_dir)
        lay.addWidget(hint)
        lay.addSpacing(16)

        self.cb_keep = QCheckBox("保留源文件")
        self.cb_keep.setChecked(True)
        lay.addWidget(self.cb_keep)
        # 说明太长，塞进复选框会被 368px 的卡片裁掉，单独一行换行显示
        self.cb_keep_hint = QLabel("不勾选会在转完后删flac或mgg 勾选不删")
        self.cb_keep_hint.setObjectName("optHint")
        self.cb_keep_hint.setWordWrap(True)
        self.cb_keep_hint.setContentsMargins(24, 2, 0, 0)
        lay.addWidget(self.cb_keep_hint)
        self.cb_embed = QCheckBox("嵌入封面")
        self.cb_embed.setChecked(bool(embed_cover))
        self.cb_embed.setToolTip("给转出来的 MP3 嵌入内嵌封面；已生成的 MP3 可以选择「覆盖」重新生成嵌入封面")
        lay.addWidget(self.cb_embed)
        lay.addSpacing(16)

        cap = QLabel("MP3 码率")
        cap.setObjectName("fieldLabel")
        lay.addWidget(cap)
        lay.addSpacing(8)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        self.rb_bitrate = {}
        self._bitrate_group = QButtonGroup(self)
        known = ("320k", "256k", "192k", "128k")
        pick = bitrate if bitrate in known else "320k"
        for i, (value, text) in enumerate((("320k", "320 kbps · 最高"), ("256k", "256 kbps"),
                                           ("192k", "192 kbps"), ("128k", "128 kbps · 体积小"))):
            rb = QRadioButton(text)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setChecked(value == pick)
            self._bitrate_group.addButton(rb)
            self.rb_bitrate[value] = rb
            grid.addWidget(rb, i // 2, i % 2)
        lay.addLayout(grid)
        lay.addSpacing(16)

        cap2 = QLabel("已存在同名 MP3")
        cap2.setObjectName("fieldLabel")
        lay.addWidget(cap2)
        lay.addSpacing(8)
        row2 = QHBoxLayout()
        row2.setSpacing(22)
        self.rb_skip = QRadioButton("跳过（保留已有文件）")
        self.rb_over = QRadioButton("覆盖")
        self._exist_group = QButtonGroup(self)
        for rb in (self.rb_skip, self.rb_over):
            rb.setCursor(Qt.PointingHandCursor)
            self._exist_group.addButton(rb)
            row2.addWidget(rb)
        self.rb_skip.setChecked(True)
        row2.addStretch(1)
        lay.addLayout(row2)
        skip_hint = QLabel("跳过会保留原MP3文件（码率不变）")
        skip_hint.setObjectName("optHint")
        skip_hint.setWordWrap(True)
        lay.addWidget(skip_hint)
        lay.addSpacing(20)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("ghostBtn")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.setFixedHeight(32)
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        ok = QPushButton("开始转换")
        ok.setObjectName("primaryBtn")
        ok.setCursor(Qt.PointingHandCursor)
        ok.setFixedHeight(32)
        ok.clicked.connect(self.accept)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def _out_hint(self):
        """输出位置那行：能算相对路径就写相对的，太长再截中间。"""
        path = self.mp3_dir
        if not path:
            return "共 %d 个文件 · 输出到 output/mp3" % self.count
        shown = path
        if self.input_dir:
            try:
                rel = os.path.relpath(path, self.input_dir)
                if not rel.startswith(".."):
                    shown = rel.replace("\\", "/")
            except (ValueError, OSError):
                pass
        if len(shown) > 46:
            shown = shown[:16] + "…" + shown[-27:]
        return "共 %d 个文件 · 输出到 %s" % (self.count, shown)

    # ---- 结果 ----
    @property
    def keep_source(self):
        return bool(self.cb_keep.isChecked())

    @property
    def overwrite(self):
        return bool(self.rb_over.isChecked())

    @property
    def bitrate(self):
        for value, rb in self.rb_bitrate.items():
            if rb.isChecked():
                return value
        return "320k"

    @property
    def embed_cover(self):
        return bool(self.cb_embed.isChecked())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


class ConvertWorker(QThread):
    """独立「转mp3」：只转码、不解密，源文件默认一律保留。"""

    tick = Signal(int, int)
    all_done = Signal(int, int, int)

    def __init__(self, jobs, bitrate, overwrite, parent=None, embed_cover=False):
        super().__init__(parent)
        self.jobs = list(jobs)          # [(src, dst, keep_src, track)]
        self.bitrate = main.sanitize_bitrate(bitrate)
        self.overwrite = bool(overwrite)
        self.embed_cover = bool(embed_cover)
        self.stopped = False

    def cancel(self):
        self.stopped = True

    def run(self):
        total = len(self.jobs)
        ok = skip = fail = 0
        done = 0
        lock = threading.Lock()
        ffmpeg = main.ffmpeg_path()

        def one(job):
            nonlocal ok, skip, fail, done
            src, dst, keep_src, track = (tuple(job) + (None,))[:4]
            if self.stopped:
                return
            if os.path.exists(dst) and not self.overwrite:
                state = "skip"
            elif main.converter.convert_to_mp3(
                    src, dst, ffmpeg, self.bitrate,
                    cover_track=(track if self.embed_cover else None)):
                state = "ok"
                if not keep_src:
                    self._drop_source(src)
            else:
                state = "fail"
            with lock:
                if state == "ok":
                    ok += 1
                elif state == "skip":
                    skip += 1
                else:
                    fail += 1
                done += 1
                n = done
            try:
                self.tick.emit(n, total)
            except RuntimeError:
                pass

        workers = max(1, min(4, total))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(one, self.jobs))
        except Exception:
            logging.debug("转码线程池异常", exc_info=True)
        try:
            self.all_done.emit(ok, skip, fail)
        except RuntimeError:
            pass

    @staticmethod
    def _drop_source(src):
        """取消勾选「保留源文件」时才删，而且只删 output 里本程序生成的产物。"""
        try:
            if "output" not in Path(src).parts:
                return
        except Exception:
            return
        main.force_remove(src)


class SettingsDialog(QDialog):
    """配色方案、字号、文件名格式、缓存，都收在这一页。

    改一下立刻生效并落盘，没有「确定 / 取消」——用户不用猜自己到底存没存。
    """

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setObjectName("settingsDlg")
        self.setWindowTitle("设置")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setMinimumSize(660, 560)
        self.resize(780, 700)
        self._building = True
        self.scheme_chips = {}
        self.color_swatches = {}
        self._build()
        self._building = False

    # ---------- 搭界面 ----------
    def _card(self, title, hint=""):
        card = QFrame()
        card.setObjectName("setCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(17, 14, 17, 14)
        lay.setSpacing(9)
        cap = QLabel(title)
        cap.setObjectName("setCap")
        lay.addWidget(cap)
        if hint:
            note = QLabel(hint)
            note.setObjectName("setHint")
            note.setWordWrap(True)
            lay.addWidget(note)
        return card, lay

    NAV_ITEMS = (("look", "\u5916\u89c2"), ("format", "\u8bc6\u522b\u683c\u5f0f"),
                 ("behavior", "\u884c\u4e3a"), ("cache", "\u7f13\u5b58"),
                 ("about", "\u5173\u4e8e"))

    def _make_page(self, cards):
        """一页一个滚动区：卡片竖着排，窗口再矮也不会互相挤。"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setObjectName("setScroll")
        body = QWidget()
        body.setObjectName("setBody")
        col = QVBoxLayout(body)
        col.setContentsMargins(24, 22, 26, 22)
        col.setSpacing(12)
        for card in cards:
            col.addWidget(card)
        col.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _switch_page(self, key):
        keys = [k for k, _label in self.NAV_ITEMS]
        if key not in keys:
            key = keys[0]
        self.stack.setCurrentIndex(keys.index(key))
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == key)

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(self, "设置"))
        root = QHBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        outer.addLayout(root, 1)

        nav = QFrame()
        nav.setObjectName("setNav")
        nav.setFixedWidth(190)
        nav_lay = QVBoxLayout(nav)
        nav_lay.setContentsMargins(16, 22, 14, 18)
        nav_lay.setSpacing(3)
        title = QLabel("\u8bbe\u7f6e")
        title.setObjectName("setNavTitle")
        nav_lay.addWidget(title)
        nav_lay.addSpacing(14)

        self.nav_buttons = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, label in self.NAV_ITEMS:
            btn = QPushButton(label)
            btn.setObjectName("setNavBtn")
            btn.setCheckable(True)
            btn.setFixedHeight(34)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._switch_page(k))
            group.addButton(btn)
            nav_lay.addWidget(btn)
            self.nav_buttons[key] = btn
        nav_lay.addStretch(1)

        done = QPushButton("\u5b8c\u6210")
        done.setObjectName("setDoneBtn")
        done.setFixedHeight(32)
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.close)
        nav_lay.addWidget(done)
        root.addWidget(nav)

        self.stack = QStackedWidget()
        self.stack.setObjectName("setStack")
        pages = (
            ("look", (self._build_scheme_card(), self._build_color_card(),
                      self._build_font_card())),
            ("format", (self._build_name_card(),)),
            ("behavior", (self._build_behavior_card(), self._build_output_card())),
            ("cache", (self._build_cache_card(),)),
            ("about", (self._build_about_card(),)),
        )
        for _key, cards in pages:
            self.stack.addWidget(self._make_page(cards))
        root.addWidget(self.stack, 1)
        self._switch_page("look")

    def _build_scheme_card(self):
        card, lay = self._card(
            "配色方案",
            "浅色、深色是内置的；自定义最多存三套，每套记住自己的底色和颜色。")
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)
        for scheme_id in ("light", "dark", "custom0", "custom1", "custom2"):
            chip = QPushButton("")
            chip.setObjectName("schemeChip")
            chip.setCheckable(True)
            chip.setFixedHeight(34)
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _=False, sid=scheme_id: self._on_scheme(sid))
            self.scheme_chips[scheme_id] = chip
            row_lay.addWidget(chip, 1)
        lay.addWidget(row)
        return card

    def _build_color_card(self):
        card, lay = self._card("自定义颜色", "选一套自定义配色后，点色块就能改颜色。")
        # 内置方案下整块收起来，别让首屏被六个色块占满
        self.color_body = QWidget()
        body_lay = QVBoxLayout(self.color_body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(9)
        grid = QWidget()
        grid_lay = QGridLayout(grid)
        grid_lay.setContentsMargins(0, 0, 0, 0)
        grid_lay.setHorizontalSpacing(10)
        grid_lay.setVerticalSpacing(8)
        for row, key in enumerate(SCHEME_EDIT_KEYS):
            name = QLabel(SCHEME_EDIT_LABELS[key])
            name.setObjectName("setLabel")
            grid_lay.addWidget(name, row, 0)
            swatch = QPushButton("")
            swatch.setObjectName("swatchBtn")
            swatch.setFixedSize(58, 24)
            swatch.setCursor(Qt.PointingHandCursor)
            swatch.setToolTip("点一下换个颜色")
            swatch.clicked.connect(lambda _=False, k=key: self._edit_color(k))
            grid_lay.addWidget(swatch, row, 1)
            value = QLabel("")
            value.setObjectName("setValue")
            grid_lay.addWidget(value, row, 2, 1, 3)
            self.color_swatches[key] = (swatch, value)
        grid_lay.setColumnStretch(2, 1)
        body_lay.addWidget(grid)
        self.color_tip = QLabel("")
        self.color_tip.setObjectName("setHint")
        self.color_tip.setWordWrap(True)
        body_lay.addWidget(self.color_tip)
        self.color_body.setVisible(False)
        lay.addWidget(self.color_body)
        self.color_card = card
        return card

    def _slider_row(self, lay, text, low, high, slot):
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(10)
        name = QLabel(text)
        name.setObjectName("setLabel")
        name.setFixedWidth(88)
        row_lay.addWidget(name)
        slider = QSlider(Qt.Horizontal)
        slider.setObjectName("setSlider")
        slider.setRange(low, high)
        slider.setSingleStep(5)
        slider.setPageStep(10)
        slider.setTracking(False)       # 拖动时不反复重刷，松手才应用
        slider.valueChanged.connect(slot)
        row_lay.addWidget(slider, 1)
        value = QLabel("")
        value.setObjectName("setValue")
        value.setFixedWidth(48)
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row_lay.addWidget(value)
        lay.addWidget(row)
        return slider, value

    def _build_font_card(self):
        card, lay = self._card("字号", "只影响界面显示，不影响导出的文件。")
        self.font_slider, self.font_value = self._slider_row(
            lay, "主界面字号", 85, 135, self._on_font)
        self.lyric_slider, self.lyric_value = self._slider_row(
            lay, "歌词字号", 80, 160, self._on_lyric_font)
        return card

    def _build_name_card(self):
        card, lay = self._card("文件名格式", "决定怎么从文件名里拆出歌名和歌手。")
        self.name_radios = {}
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(18)
        for key, label in NAME_FORMATS:
            rb = QRadioButton(label)
            rb.setObjectName("setRadio")
            rb.setCursor(Qt.PointingHandCursor)
            rb.toggled.connect(lambda on, k=key: self._on_name(on, k))
            self.name_radios[key] = rb
            row_lay.addWidget(rb)
        row_lay.addStretch(1)
        lay.addWidget(row)
        return card

    def _build_behavior_card(self):
        card, lay = self._card("行为", "窗口关闭方式、后台运行、系统通知与媒体键的统一设置。")
        self.behavior_checks = {}
        rows = (
            ("tray", "关闭主窗口时收进系统托盘，转换任务继续在后台执行"),
            ("notice", "转换完成后发送系统通知（窗口处于前台时不发送）"),
            ("hotkeys", "启用全局媒体键：播放 / 暂停、上一首、下一首"),
            ("mini", "启用迷你播放器窗口（显示歌词与播放控制）"),
        )
        for key, text in rows:
            cb = QCheckBox(text)
            cb.setObjectName("setCheck")
            cb.toggled.connect(lambda on, k=key: self._on_behavior(k, on))
            lay.addWidget(cb)
            self.behavior_checks[key] = cb

        # 沉浸页歌词：逐行高亮 / 逐字扫过
        title = QLabel("歌词显示")
        title.setObjectName("setLabel")
        lay.addWidget(title)
        style_row = QWidget()
        style_lay = QHBoxLayout(style_row)
        style_lay.setContentsMargins(0, 0, 0, 0)
        style_lay.setSpacing(18)
        self.lyric_style_radios = {}
        for key, text in (("line", "逐行高亮（默认）"), ("karaoke", "逐字扫过")):
            rb = QRadioButton(text)
            rb.setObjectName("setRadio")
            rb.setCursor(Qt.PointingHandCursor)
            rb.toggled.connect(lambda on, k=key: self._on_lyric_style(on, k))
            self.lyric_style_radios[key] = rb
            style_lay.addWidget(rb)
        style_lay.addStretch(1)
        lay.addWidget(style_row)
        style_tip = QLabel("只影响沉浸播放页；没有时间轴数据的歌仍按逐行显示。")
        style_tip.setObjectName("setHint")
        style_tip.setWordWrap(True)
        lay.addWidget(style_tip)

        # 逐字歌词缓存：批量补齐 + 播放时兜底
        qrc_title = QLabel("逐字歌词")
        qrc_title.setObjectName("setLabel")
        lay.addWidget(qrc_title)
        qrc_row = QWidget()
        qrc_lay = QHBoxLayout(qrc_row)
        qrc_lay.setContentsMargins(0, 0, 0, 0)
        qrc_lay.setSpacing(12)
        self.qrc_label = QLabel("")
        self.qrc_label.setObjectName("setHint")
        qrc_lay.addWidget(self.qrc_label, 1)
        self.qrc_btn = QPushButton("获取逐字歌词")
        self.qrc_btn.setObjectName("ghostBtn")
        self.qrc_btn.setCursor(Qt.PointingHandCursor)
        self.qrc_btn.clicked.connect(lambda: self._on_qrc_fetch(confirm=True))
        qrc_lay.addWidget(self.qrc_btn)
        self.qrc_clear_btn = QPushButton("清空")
        self.qrc_clear_btn.setObjectName("ghostBtn")
        self.qrc_clear_btn.setCursor(Qt.PointingHandCursor)
        self.qrc_clear_btn.clicked.connect(self._on_qrc_clear)
        qrc_lay.addWidget(self.qrc_clear_btn)
        lay.addWidget(qrc_row)
        self.qrc_progress = QProgressBar()
        self.qrc_progress.setRange(0, 100)
        self.qrc_progress.setFixedHeight(6)
        self.qrc_progress.setTextVisible(False)
        self.qrc_progress.hide()
        lay.addWidget(self.qrc_progress)
        self.qrc_tip = QLabel("没有逐字的歌会联网补一份，缓存到用户目录；播放时也会自动补。")
        self.qrc_tip.setObjectName("setHint")
        self.qrc_tip.setWordWrap(True)
        lay.addWidget(self.qrc_tip)
        self.qrc_auto = QCheckBox("播放时自动补齐逐字歌词")
        self.qrc_auto.setObjectName("setCheck")
        self.qrc_auto.toggled.connect(self._on_qrc_auto)
        lay.addWidget(self.qrc_auto)

        self.hotkey_tip = QLabel("")
        self.hotkey_tip.setObjectName("setHint")
        self.hotkey_tip.setWordWrap(True)
        self.hotkey_tip.hide()
        lay.addWidget(self.hotkey_tip)
        return card

    def _on_behavior(self, key, on):
        if self._building:
            return
        win = self.win
        if key == "tray":
            win.ui_tray = bool(on)
            win.settings.setValue("ui/tray", "1" if on else "0")
            if win._tray is not None:
                if on:
                    win._tray.show()
                else:
                    win._tray.hide()
        elif key == "notice":
            win.ui_notice = bool(on)
            win.settings.setValue("ui/notice", "1" if on else "0")
        elif key == "hotkeys":
            win.play_hotkeys = bool(on)
            win.settings.setValue("play/hotkeys", "1" if on else "0")
            if on:
                win._install_media_hook()
            else:
                win._uninstall_media_hook()
            self._refresh_hotkey_tip()
        elif key == "mini":
            if hasattr(win, "mini_btn"):
                win.mini_btn.setChecked(bool(on))
        win.settings.sync()

    def _refresh_hotkey_tip(self):
        tip = getattr(self, "hotkey_tip", None)
        if tip is None:
            return
        error = getattr(self.win, "_media_key_error", "")
        if self.win.play_hotkeys and error:
            tip.setText("媒体键没启用：%s" % error)
            tip.show()
        else:
            tip.hide()

    def _build_output_card(self):
        card, lay = self._card(
            "输出目录",
            "解密、转码出来的文件放在哪。flac / ogg / mp3 三个子文件夹的结构不变，只换外面的根目录。")
        self.out_follow = QRadioButton("跟随歌曲文件夹（默认）：放到 <歌曲文件夹>/output")
        self.out_fixed = QRadioButton("固定目录：所有歌曲都往同一个地方输出")
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, rb in (("follow", self.out_follow), ("fixed", self.out_fixed)):
            group.addButton(rb)
            rb.toggled.connect(lambda on, k=key: self._on_out_mode(k, on))
            lay.addWidget(rb)

        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)
        self.out_path = QLabel("")
        self.out_path.setObjectName("setValue")
        self.out_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.out_path.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row_lay.addWidget(self.out_path, 1)
        self.out_pick = QPushButton("选择…")
        self.out_pick.setObjectName("setBtn")
        self.out_pick.setFixedHeight(30)
        self.out_pick.setCursor(Qt.PointingHandCursor)
        self.out_pick.clicked.connect(lambda: self._pick_out_dir())
        row_lay.addWidget(self.out_pick)
        open_btn = QPushButton("打开")
        open_btn.setObjectName("setBtn")
        open_btn.setFixedHeight(30)
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.clicked.connect(self._open_out_dir)
        row_lay.addWidget(open_btn)
        lay.addWidget(row)

        self.out_tip = QLabel("")
        self.out_tip.setObjectName("setHint")
        self.out_tip.setWordWrap(True)
        lay.addWidget(self.out_tip)
        return card

    def _refresh_out_row(self):
        win = self.win
        mode = win.output_mode()
        root = win.output_root()
        self.out_follow.setChecked(mode == "follow")
        self.out_fixed.setChecked(mode == "fixed")
        show = root or "（还没选歌曲文件夹）"
        self.out_path.setText(show)
        self.out_path.setToolTip(show)
        if mode == "follow":
            self.out_tip.setText("加密文件解到 output/flac、output/ogg，转好的 MP3 在 output/mp3。")
        else:
            self.out_tip.setText(
                "所有歌曲都输出到这里，同样是 flac / ogg / mp3 三个子文件夹；"
                "以前留在歌曲文件夹 output 里的文件也照样能认出来。")

    def _on_out_mode(self, key, on):
        if self._building or not on:
            return
        win = self.win
        win.settings.setValue("ui/out_mode", key)
        win.settings.sync()
        if key == "fixed" and not win.fixed_output_dir():
            self._pick_out_dir(from_radio=True)
            return
        self._refresh_out_row()
        win.apply_output_settings()

    def _pick_out_dir(self, from_radio=False):
        win = self.win
        start = win.fixed_output_dir() or win.input_dir or ""
        folder = QFileDialog.getExistingDirectory(self, "选择输出目录", start)
        base = os.path.abspath(win.input_dir) if win.input_dir else ""
        rejected = False
        if not folder:
            rejected = True
        else:
            folder = os.path.abspath(folder)
            if base and os.path.normcase(folder) == os.path.normcase(base):
                win.notify("输出目录不能就是歌曲文件夹本身，换一个位置吧")
                rejected = True
        if rejected:
            if from_radio:
                self._building = True
                self.out_follow.setChecked(True)
                self._building = False
                win.settings.setValue("ui/out_mode", "follow")
                win.settings.sync()
            self._refresh_out_row()
            return
        win.settings.setValue("ui/out_dir", folder)
        win.settings.setValue("ui/out_mode", "fixed")
        win.settings.sync()
        self._building = True
        self.out_fixed.setChecked(True)
        self._building = False
        self._refresh_out_row()
        win.apply_output_settings()

    def _open_out_dir(self):
        win = self.win
        path = win.output_root()
        if not path:
            win.notify("先选一个歌曲文件夹，或者指定输出目录")
            return
        win.open_path(path)

    def _build_cache_card(self):
        card, lay = self._card("缓存", "封面、歌词都缓存在这里；换位置或清掉都不会动歌。")
        self.cache_label = QLabel("")
        self.cache_label.setObjectName("setValue")
        self.cache_label.setWordWrap(True)
        self.cache_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.cache_label)
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)
        for text, slot in (("更改位置", self._change_cache),
                           ("打开目录", self._open_cache),
                           ("清理缓存", self._clear_cache)):
            btn = QPushButton(text)
            btn.setObjectName("setBtn")
            btn.setFixedHeight(30)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            row_lay.addWidget(btn)
        row_lay.addStretch(1)
        lay.addWidget(row)
        self.cache_size = QLabel("")
        self.cache_size.setObjectName("setHint")
        lay.addWidget(self.cache_size)
        return card

    def _build_about_card(self):
        card, lay = self._card("关于")
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)
        self.version_label = QLabel("TuneFree v%s" % VERSION)
        self.version_label.setObjectName("setValue")
        self.version_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row_lay.addWidget(self.version_label)
        row_lay.addStretch(1)
        self.check_btn = QPushButton("检查更新")
        self.check_btn.setObjectName("setBtn")
        self.check_btn.setFixedHeight(30)
        self.check_btn.setMinimumWidth(92)
        self.check_btn.setCursor(Qt.PointingHandCursor)
        self.check_btn.clicked.connect(self._check_update)
        row_lay.addWidget(self.check_btn)
        lay.addWidget(row)

        # 自动检查更新和使用帮助同一行：左边是个开关，右边是个入口
        opt_row = QWidget()
        opt_lay = QHBoxLayout(opt_row)
        opt_lay.setContentsMargins(0, 0, 0, 0)
        opt_lay.setSpacing(10)
        self.auto_update = QCheckBox("启动时自动检查更新")
        self.auto_update.toggled.connect(self._on_auto_update)
        opt_lay.addWidget(self.auto_update)
        opt_lay.addStretch(1)
        self.help_btn = QPushButton("使用帮助")
        self.help_btn.setObjectName("setBtn")
        self.help_btn.setFixedHeight(30)
        self.help_btn.setCursor(Qt.PointingHandCursor)
        self.help_btn.clicked.connect(self._open_help)
        opt_lay.addWidget(self.help_btn)
        lay.addWidget(opt_row)

        # 手动点「检查更新」后，结果写在这行；平时收起来，别白占一行
        self.check_tip = QLabel("")
        self.check_tip.setObjectName("setHint")
        self.check_tip.setWordWrap(True)
        self.check_tip.setVisible(False)
        lay.addWidget(self.check_tip)
        return card

    # ---------- 回填 ----------
    def _current_custom_index(self):
        scheme = str(getattr(self.win, "scheme", "") or "")
        if scheme.startswith("custom"):
            text = scheme[6:]
            if text.isdigit():
                index = int(text)
                if 0 <= index < len(self.win.scheme_slots) and self.win.scheme_slots[index]:
                    return index
        return -1

    def reload(self):
        self._building = True
        win = self.win
        for scheme_id, chip in self.scheme_chips.items():
            if scheme_id == "light":
                chip.setText("浅色")
            elif scheme_id == "dark":
                chip.setText("深色")
            else:
                index = int(scheme_id[6:])
                slot = win.scheme_slots[index] if index < len(win.scheme_slots) else None
                if slot:
                    chip.setText(slot.get("name") or ("自定义 %d" % (index + 1)))
                else:
                    chip.setText("＋ 自定义 %d" % (index + 1))
            chip.setChecked(win.scheme == scheme_id)

        custom = self._current_custom_index()
        slot = win.scheme_slots[custom] if custom >= 0 else None
        base = slot["base"] if slot else ("dark" if win.is_dark else "light")
        for key, (swatch, value) in self.color_swatches.items():
            picked = (slot.get("colors") or {}).get(key, "") if slot else ""
            if key.startswith("lyric_"):
                color = picked or LYRIC_DEFAULTS[key[6:]]
            else:
                color = picked or PALETTE[base][key]
            swatch.setStyleSheet(
                "QPushButton#swatchBtn { background: %s; border: 1px solid rgba(0,0,0,0.16);"
                " border-radius: 6px; }" % color)
            value.setText(color.upper() + ("" if picked else "   · 默认"))
        self.color_tip.setText("")
        self.color_body.setVisible(bool(slot))
        self.color_card.setVisible(bool(slot))

        self.font_slider.setValue(int(round(win.font_scale * 100)))
        self.font_value.setText("%d%%" % int(round(win.font_scale * 100)))
        self.lyric_slider.setValue(int(round(win.lyric_font_scale * 100)))
        self.lyric_value.setText("%d%%" % int(round(win.lyric_font_scale * 100)))

        for key, rb in self.name_radios.items():
            rb.setChecked(key == win.name_format)
        for key, rb in getattr(self, "lyric_style_radios", {}).items():
            rb.setChecked(key == getattr(win, "lyric_style", "line"))

        path = win.cache_path()
        self.cache_label.setText(path)
        self.cache_label.setToolTip(path)
        self.cache_size.setText("当前占用 %s" % format_size(dir_size(path)))
        self.auto_update.setChecked(
            str(win.settings.value("ui/check_update", "1")) in ("1", "true", "True"))
        values = {
            "tray": win.ui_tray,
            "notice": win.ui_notice,
            "hotkeys": win.play_hotkeys,
            "mini": win.ui_mini,
        }
        for key, cb in getattr(self, "behavior_checks", {}).items():
            cb.setChecked(bool(values.get(key, False)))
        self._refresh_out_row()
        self._refresh_hotkey_tip()
        self.qrc_auto.setChecked(bool(lyrics.AUTO_ONLINE))
        self._refresh_qrc_label()
        self._building = False

    # ---------- 动作 ----------
    def _on_scheme(self, scheme_id):
        if self._building:
            return
        win = self.win
        if scheme_id.startswith("custom"):
            index = int(scheme_id[6:])
            slots = win.scheme_slots
            if not slots[index]:
                slots[index] = {"base": "dark" if win.is_dark else "light",
                                "colors": {}, "name": "自定义 %d" % (index + 1)}
                save_scheme_slots(win.settings, slots)
        win.apply_scheme(scheme_id, animate=False)
        self.reload()
        win.polish_dialog(self)

    def _edit_color(self, key):
        index = self._current_custom_index()
        if index < 0:
            self.win.notify("先选一套自定义配色，再改颜色")
            return
        slot = self.win.scheme_slots[index]
        picked = (slot.get("colors") or {}).get(key)
        if key.startswith("lyric_"):
            current = picked or LYRIC_DEFAULTS[key[6:]]
        else:
            current = picked or PALETTE[slot["base"]][key]
        color = QColorDialog.getColor(
            QColor(current), self, "选择「%s」颜色" % SCHEME_EDIT_LABELS[key])
        if not color.isValid():
            return
        slot.setdefault("colors", {})[key] = color.name()
        save_scheme_slots(self.win.settings, self.win.scheme_slots)
        self.win.apply_scheme(self.win.scheme, animate=False)
        self.reload()
        self.win.polish_dialog(self)

    def _on_font(self, value):
        if self._building:
            return
        self.font_value.setText("%d%%" % value)
        self.win.set_font_scale(value / 100.0)

    def _on_lyric_font(self, value):
        if self._building:
            return
        self.lyric_value.setText("%d%%" % value)
        self.win.set_lyric_font_scale(value / 100.0)

    def _on_name(self, on, key):
        if self._building or not on:
            return
        self.win.set_name_format(key)

    def _on_lyric_style(self, on, key):
        if self._building or not on:
            return
        self.win.set_lyric_style(key)
        if key == "karaoke":
            self._on_qrc_fetch(confirm=True)

    def _on_qrc_auto(self, on):
        if self._building:
            return
        win = self.win
        win.settings.setValue("ui/lyric_auto_qrc", "1" if on else "0")
        win.settings.sync()
        lyrics.AUTO_ONLINE = bool(on)

    def _on_qrc_clear(self):
        if not ask_dialog(
                self, "清空逐字歌词缓存",
                "删除本地已缓存的逐字歌词？\n删除后播放时会重新联网获取。",
                yes_text="清空", no_text="取消", default_yes=False, danger=True):
            return
        removed = self.win.clear_qrc_cache()
        self.qrc_tip.setText("已清空 %d 首逐字缓存。" % removed)
        self._refresh_qrc_label()

    def _refresh_qrc_label(self, done=0, total=0):
        if not hasattr(self, "qrc_label"):
            return
        try:
            saved = qrc_lyric.count_saved()
        except Exception:
            saved = 0
        pool = [t for t in getattr(self.win, "tracks", [])
                if not getattr(t, "is_plain", False)]
        hit = sum(1 for t in pool if qrc_lyric.has_saved(t.title, t.artist))
        if total:
            self.qrc_label.setText(
                "正在获取 %d / %d 首 · 本曲库 %d / %d 首有逐字" % (done, total, hit, len(pool)))
        else:
            self.qrc_label.setText(
                "本曲库 %d / %d 首有逐字 · 全局缓存 %d 首" % (hit, len(pool), saved))

    def _on_qrc_fetch(self, confirm=False):
        win = self.win
        tracks = [t for t in getattr(win, "tracks", [])
                  if not getattr(t, "is_plain", False)]
        if not tracks:
            self.qrc_tip.setText("曲库还是空的，先选一个歌曲文件夹。")
            return
        missing = [t for t in tracks if not qrc_lyric.has_saved(t.title, t.artist)]
        if not missing:
            self.qrc_tip.setText("这个曲库已经全部有逐字歌词了。")
            self._refresh_qrc_label()
            return
        if win.qrc_syncing():
            self.qrc_tip.setText("已经在后台获取了，稍等…")
            return
        if confirm:
            secs = max(1, int(len(missing) * 0.5))
            if not ask_dialog(
                    self, "获取逐字歌词",
                    "将为 %d 首歌曲联网获取逐字歌词（已有缓存的会跳过）。\n"
                    "大约需要 %d 秒，期间可以继续用软件。\n\n现在开始？" % (len(missing), secs),
                    yes_text="开始获取", no_text="稍后", default_yes=True):
                return
        if not win.start_qrc_sync(missing):
            self.qrc_tip.setText("已经在后台获取了，稍等…")
            return
        self.qrc_tip.setText("已开始后台获取…")

    def _change_cache(self):
        self.win.change_cache_dir()
        self.reload()

    def _open_cache(self):
        path = self.win.cache_path()
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)
        except Exception as exc:
            self.win.info("打不开这个目录", str(exc))

    def _clear_cache(self):
        self.win.clear_cache()
        self.reload()

    # ---------- 关于 ----------
    def _check_update(self):
        if self._building:
            return
        self.check_btn.setEnabled(False)
        self.check_btn.setText("检查中…")
        self.check_tip.setText("正在连更新服务器…")
        self.win._settings_check_hook = self._after_check
        self.win.start_update_check(manual=True)

    def _after_check(self, text):
        """检查结束后由主窗口回调：按钮复原，把结果写在下边一行。"""
        self.check_btn.setEnabled(True)
        self.check_btn.setText("检查更新")
        self.check_tip.setText(text or "")
        self.check_tip.setVisible(bool(text))
        self.win.polish_dialog(self)

    def _on_auto_update(self, checked):
        if self._building:
            return
        settings = self.win.settings
        settings.setValue("ui/check_update", "1" if checked else "0")
        settings.sync()

    def _open_help(self):
        if self._building:
            return
        self.win.open_help()

    def closeEvent(self, event):
        # 检查更新还没回来就关了设置页，别把回调留给已销毁的对话框
        win = self.win
        if getattr(win, "_settings_check_hook", None) == self._after_check:
            win._settings_check_hook = None
        super().closeEvent(event)


# 透明顶层窗口的圆角底由 eventFilter 手绘，这里列清楚哪些对象名要画；
# 新加透明 QDialog/QFrame 时记得同时补 _paper_v2.PAPER_QSS 的对应规则。
ROUND_SHEETS = ("settingsDlg", "updateDlg", "supportDlg", "doneDlg",
                "filterPop", "optPanel")
ROUND_SHEET_DIALOGS = ("settingsDlg", "updateDlg", "supportDlg", "doneDlg")


# -------------------- 主窗口 --------------------
class TuneFreeWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        # 透明底 + ShellWidget 的圆角裁切 => 无边框主窗也是圆角
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._tb_press = None
        self.setWindowTitle("TuneFree")
        icon = app_icon()
        if icon is not None:
            self.setWindowIcon(icon)
        self.resize(1180, 780)
        self.setMinimumSize(1060, 620)
        apply_round_window_mask(self)

        self.settings, self._settings_path = make_settings()
        self.is_dark = False
        self.scheme = "light"                 # 当前配色方案：light / dark / custom0-2
        self.scheme_slots = load_scheme_slots(self.settings)
        self.font_scale = 1.0
        self.lyric_font_scale = 1.0           # 歌词字号缩放
        self.filter_popup = None

        self.tracks = []
        self.rows = []
        self.checked = set()
        self._out_rows = {}
        self._removed_sources = set()   # 本次跑动中按设置删掉的加密源，结算时一次性收起
        self._moved_plain = set()       # 本次跑动中挪进输出目录的明文源，结算时重扫对齐
        self._output_tracks = []        # output 里没有源文件对应的明文，也当成歌曲列出来
        self._suppressed_stems = set()  # 删过源的歌，成品行先压住，等下次重新扫描

        self.sort_key = "title"
        self.sort_desc = False
        self.name_format = NAME_FORMATS[0][0]      # 文件名拆分格式，restore_settings 会覆盖
        self.filter_kind = "all"
        self.filter_status = "all"
        self.filter_artist = set()
        self.search_text = ""

        self.select_mode = False
        self.show_status = False
        self._last_auto_refresh = 0.0   # 窗口切回来自动对账，60 秒最多一次
        self.session = None
        self._scan_session = None
        self._attach_thread = None
        self._attach_next_try = 0.0
        self._playlist_tracks = []
        self._tree_syncing = False

        self.input_dir = ""
        self._runner = None
        self._runner_thread = None
        self._conv_thread = None
        self._qrc_syncer = None
        self._lyric_req = None
        self._lyric_cache = {}
        self._current_track = None

        self.bridge = RunnerBridge()
        self.bridge.event.connect(self.on_runner_event)

        self.player = Player(self)
        self.player.trackChanged.connect(self.on_player_track)
        self.player.positionChanged.connect(self.on_position)
        self.player.stateChanged.connect(self.on_player_state)
        self.player.durationChanged.connect(self.on_duration)
        self.player.failed.connect(self.on_player_failed)
        self.player.finished.connect(self.on_player_finished)
        self.player.volumeChanged.connect(self.on_volume)

        self.update_checker = UpdateChecker()
        self.update_checker.found.connect(self.on_update_found)
        self.update_checker.failed.connect(self.on_update_failed)
        # 后台静默更新：下载不挡窗口，就绪后等用户点「重启更新」
        self._update_downloading = False
        self._update_ready_source = ""
        self._update_ready_version = ""
        self._bg_update_exit = False
        self._update_prompt_pending = False

        # 第 11 节那几项：托盘、通知、媒体键、迷你播放器
        self.ui_tray = True
        self.ui_notice = True
        self.play_hotkeys = True
        self.ui_mini = False
        self._tray = None
        self._tray_hint_shown = False
        self._really_quit = False
        self._mini = None
        self._mini_placed = False
        self._media_hook = None
        self._media_key_error = ""
        self._drag_active = False
        self._shortcuts = []
        self._settings_dlg = None
        self._scan_worker = None
        self._scan_token = 0
        self._pending_input = ""
        self._booted = False

        self.setup_ui()
        self._setup_shell()
        self.restore_settings()
        self._apply_behavior_settings()
        self.apply_stylesheet()
        self._check_ready_update()      # 上次后台下好的更新包，直接把「重启更新」摆出来
        self.refresh_view()

        # 每 2 秒确认一次 QQ 音乐还活着：进程被杀了要立刻变回「未连接」
        self.conn_timer = QTimer(self)
        self.conn_timer.setInterval(2000)
        self.conn_timer.timeout.connect(self.check_connection)

        # 转换过程中分类计数一直在变，但每首歌都重建整棵树太重：
        # 攒起来，600ms 内没有新事件才真刷一次
        self._side_refresh_timer = QTimer(self)
        self._side_refresh_timer.setSingleShot(True)
        self._side_refresh_timer.setInterval(600)
        self._side_refresh_timer.timeout.connect(self.flush_side_refresh)
        self.conn_timer.start()

    # ================= 托盘 / 快捷键 / 拖拽 / 媒体键 =================
    def _setup_shell(self):
        """窗口级小功能：托盘、应用内快捷键、拖拽导入。"""
        self._setup_tray()
        self._setup_shortcuts()
        self.setAcceptDrops(True)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    # ---------- 托盘常驻 ----------
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        icon = app_icon() or self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("TuneFree")
        self._tray_menu = QMenu(self)
        self._tray_menu.aboutToShow.connect(self._refresh_tray_menu)
        self._tray_show_act = self._tray_menu.addAction("显示主界面", self._show_from_tray)
        self._tray_play_act = self._tray_menu.addAction("播放 / 暂停", self.player_toggle)
        self._tray_menu.addAction("上一首", self.player_prev)
        self._tray_menu.addAction("下一首", self.player_next)
        self._tray_menu.addSeparator()
        self._tray_menu.addAction("退出 TuneFree", self.quit_app)
        tray.setContextMenu(self._tray_menu)
        tray.activated.connect(self._on_tray_activated)
        tray.hide()
        self._tray = tray

    def _refresh_tray_menu(self):
        if getattr(self, "_tray_show_act", None) is not None:
            self._tray_show_act.setText("隐藏主界面" if self.isVisible() else "显示主界面")
        if getattr(self, "_tray_play_act", None) is not None:
            self._tray_play_act.setText("暂停" if self.player.is_playing() else "播放")

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._show_from_tray()
        elif reason == QSystemTrayIcon.MiddleClick:
            self.player_toggle()

    def _show_from_tray(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self._really_quit = True
        self.close()
        self._quit_loop()

    # ---------- 应用内快捷键 ----------
    def _setup_shortcuts(self):
        self._shortcuts = []
        specs = (
            ("Ctrl+O", self.choose_folder),
            ("Ctrl+F", self.focus_search),
            ("Ctrl+R", self.restart_scan),
            ("Ctrl+,", self.show_settings),
            ("Ctrl+Q", self.quit_app),
            ("F1", self.open_help),
            ("Delete", self._delete_shortcut),
            ("Escape", self._escape_shortcut),
        )
        for seq, slot in specs:
            shortcut = QShortcut(QKeySequence(seq), self)
            shortcut.setContext(Qt.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

    def focus_search(self):
        box = getattr(self, "search_box", None)
        if box is not None:
            box.setFocus(Qt.ShortcutFocusReason)
            box.selectAll()

    def restart_scan(self):
        if self._runner_thread is not None and self._runner_thread.isRunning():
            self.notify("正在转换，等这一轮跑完再重新扫描")
            return
        if self.input_dir and os.path.isdir(self.input_dir):
            self.start_scan()

    def refresh_library(self, manual=False):
        """按本地文件夹重扫一遍列表。返回是否真的启动了扫描。"""
        if self._runner_thread is not None and self._runner_thread.isRunning():
            if manual:
                self.notify("正在转换，等这一轮跑完再刷新")
            return False
        if getattr(self, "_scan_worker", None) is not None:
            if manual:
                self.notify("正在扫描，稍等一下")
            return False
        if self.select_mode:
            if manual:
                self.notify("正在勾选歌曲，先退出选择模式再刷新")
            return False
        if not self.input_dir or not os.path.isdir(self.input_dir):
            if manual:
                self.notify("还没选歌曲文件夹")
            return False
        self.start_scan(block=False)
        return True

    def on_refresh_clicked(self):
        if self.refresh_library(manual=True):
            self.notify("正在按本地最新内容重扫…")

    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self._maybe_auto_refresh()
        super().changeEvent(event)

    def _maybe_auto_refresh(self):
        """用户切回本窗口时顺手对一次账，60 秒内不重复扫。"""
        now = time.monotonic()
        if now - getattr(self, "_last_auto_refresh", 0.0) < 60.0:
            return
        if getattr(self, "_scan_worker", None) is not None:
            return
        if self._runner_thread is not None and self._runner_thread.isRunning():
            return
        if not self.rows:
            return
        self._last_auto_refresh = now
        self.refresh_library(manual=False)

    def _delete_shortcut(self):
        if self.select_mode and self.checked:
            self.delete_selected()

    def _escape_shortcut(self):
        if self.lyric_panel.isVisible():
            if self.lyric_btn.isChecked():
                self.lyric_btn.setChecked(False)
            else:
                self.toggle_lyrics(False)
        elif self.select_mode:
            self.select_btn.setChecked(False)
        elif self._mini is not None and self._mini.isVisible():
            self._close_mini()

    @staticmethod
    def _text_editing():
        widget = QApplication.focusWidget()
        if widget is None:
            return False
        return isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    # ---------- 全局媒体键 ----------
    def on_media_key(self, name):
        if name == "play_pause":
            self.player_toggle()
        elif name == "next":
            self.player_next()
        elif name == "prev":
            self.player_prev()
        elif name == "stop":
            self.player.stop()
            self.on_player_state("stopped")

    def _install_media_hook(self):
        if os.name != "nt":
            self._media_key_error = "只有 Windows 支持全局媒体键"
            return
        if self._media_hook is None:
            hook = MediaKeyHook(self)
            hook.mediaKey.connect(self.on_media_key)
            self._media_hook = hook
        if self._media_hook.install():
            self._media_key_error = ""
        else:
            self._media_key_error = self._media_hook.error() or "媒体键注册失败"

    def _uninstall_media_hook(self):
        if self._media_hook is not None:
            self._media_hook.uninstall()

    def _apply_behavior_settings(self):
        tray = self._tray
        if tray is not None:
            if self.ui_tray:
                tray.show()
            else:
                tray.hide()
        if self.play_hotkeys:
            self._install_media_hook()
        if self.ui_mini and hasattr(self, "mini_btn"):
            self.mini_btn.setChecked(True)

    # ---------- 系统通知 ----------
    def notify_system(self, title, text):
        """托盘气泡通知；托盘不可用时返回 False，调用方可以退回应用内提示。"""
        tray = self._tray
        if tray is not None and tray.isVisible():
            try:
                tray.showMessage(title, text, QSystemTrayIcon.Information, 6000)
                return True
            except Exception:
                pass
        return False

    def _notify_run_done(self, ok, fail, skip, elapsed, paused=False):
        if not self.ui_notice:
            return
        if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
            return          # 人就在窗口前面，完成对话框已经说过了
        if paused:
            self.notify_system("转换已暂停",
                               "QQ音乐内存用满 · 成功 %d · 跳过 %d · 用时 %s"
                               % (ok, skip, format_time(elapsed)))
            return
        text = "成功 %d · 失败 %d · 跳过 %d · 用时 %s" % (ok, fail, skip, format_time(elapsed))
        self.notify_system("转换完成", text)

    # ---------- 拖拽导入文件夹 ----------
    @staticmethod
    def _dropped_folder(mime):
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if os.path.isdir(path):
                return path
            if os.path.isfile(path):
                return os.path.dirname(path)
        return ""

    def dragEnterEvent(self, event):
        if self._dropped_folder(event.mimeData()):
            event.acceptProposedAction()
            self._set_drop_hint(True)

    def dragMoveEvent(self, event):
        if self._dropped_folder(event.mimeData()):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._set_drop_hint(False)

    def dropEvent(self, event):
        self._set_drop_hint(False)
        folder = self._dropped_folder(event.mimeData())
        if not folder:
            return
        event.acceptProposedAction()
        if self._runner is not None:
            self.notify("正在转换，等这一轮跑完再换文件夹")
            return
        self.set_input_dir(folder, block=False)

    def _set_drop_hint(self, on):
        if on == self._drag_active:
            return
        self._drag_active = on
        btn = getattr(self, "folder_btn", None)
        if btn is None:
            return
        btn.setProperty("drop", "true" if on else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        if on:
            btn.setText("松开导入")
        else:
            name = os.path.basename(self.input_dir.rstrip("\\/")) if self.input_dir else ""
            btn.setText(name or "选择存放歌曲的文件夹…")

    # ---------- 迷你播放器 ----------
    def _ensure_mini(self):
        if self._mini is not None:
            return
        mini = MiniPlayer()
        mini.playPauseClicked.connect(self.player_toggle)
        mini.prevClicked.connect(self.player_prev)
        mini.nextClicked.connect(self.player_next)
        mini.restoreRequested.connect(self._restore_from_mini)
        mini.closeRequested.connect(self._close_mini)
        mini.seekRequested.connect(self._mini_seek)
        mini.movedByUser.connect(self._mini_moved)
        self._mini = mini
        self._sync_mini_theme()
        self._sync_mini_all()

    def _place_mini(self):
        """优先回到上次拖动的位置；记的位置已经不在屏幕里就贴右下角。"""
        mini = self._mini
        if mini is None:
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        spot = None
        raw = str(self.settings.value("ui/mini_pos", "") or "")
        if raw:
            try:
                parts = [int(v) for v in raw.split(",")[:2]]
                if len(parts) == 2:
                    spot = QPoint(parts[0], parts[1])
            except Exception:
                spot = None
        if spot is None:
            spot = QPoint(area.right() - mini.width() - 24,
                          area.bottom() - mini.height() - 24)
        else:
            # 屏幕换过或分辨率变了：夹回可见范围
            spot = QPoint(min(max(spot.x(), area.left()), area.right() - mini.width()),
                          min(max(spot.y(), area.top()), area.bottom() - mini.height()))
        mini.move(spot)
        self._mini_placed = True

    def _mini_moved(self, pos):
        try:
            self.settings.setValue("ui/mini_pos", "%d,%d" % (pos.x(), pos.y()))
            self.settings.sync()
        except Exception:
            pass

    def toggle_mini(self, checked):
        self.ui_mini = bool(checked)
        self.settings.setValue("ui/mini", "1" if checked else "0")
        self.settings.sync()
        if checked:
            self._ensure_mini()
            self._sync_mini_all()
            self._mini.show()
            self._place_mini()
            self._mini.raise_()
        elif self._mini is not None:
            self._mini.hide()

    def _restore_from_mini(self):
        self._close_mini()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _close_mini(self):
        if self._mini is not None:
            self._mini.hide()
        if hasattr(self, "mini_btn"):
            self.mini_btn.blockSignals(True)
            self.mini_btn.setChecked(False)
            self.mini_btn.blockSignals(False)
        self.ui_mini = False
        self.settings.setValue("ui/mini", "0")
        self.settings.sync()

    def _mini_seek(self, fraction):
        duration = self.player.duration()
        if duration > 0:
            self.player.seek(int(duration * max(0.0, min(1.0, float(fraction)))))

    def _sync_mini_theme(self):
        mini = self._mini
        if mini is None:
            return
        base = "dark" if self.is_dark else "light"
        colors = dict(PALETTE[base])
        colors["accent2"] = "#7dd3fc" if self.is_dark else "#38bdf8"
        mini.set_theme(colors)

    def _sync_mini_track(self, track):
        if self._mini is not None:
            self._mini.set_lyrics("")
        mini = self._mini
        if mini is None or track is None:
            return
        cover = track.cover_path if track.cover_path and os.path.exists(track.cover_path) else ""
        mini.set_track(track.title or track.name, track.artist or "未知歌手", cover)

    def _sync_mini_playback(self):
        mini = self._mini
        if mini is None:
            return
        mini.set_playback(self.player.is_playing(), self.player.position(), self.player.duration())

    def _sync_mini_all(self):
        if self._mini is None:
            return
        self._sync_mini_track(self._current_track)
        self._sync_mini_playback()

    def _teardown_features(self):
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        if self._media_hook is not None:
            self._media_hook.uninstall()
        if self._mini is not None:
            self._mini.hide()
            self._mini = None
        if self._tray is not None:
            self._tray.hide()

    # ================= 界面搭建 =================
    def setup_ui(self):
        central = ShellWidget()
        central.setObjectName("central")
        central.setAttribute(Qt.WA_StyledBackground, True)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.lyric_strip = LyricStrip(self)

        root.addWidget(self.build_top_bar())

        # 内容全部收进一张圆角页面卡片
        self.page_card = QFrame()
        self.page_card.setObjectName("pageCard")
        self.page_card.setAttribute(Qt.WA_StyledBackground, True)
        card_lay = QVBoxLayout(self.page_card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)
        card_lay.addWidget(self.build_hero())
        card_lay.addWidget(self.build_chips())
        self.toolbar = self.build_toolbar()
        card_lay.addWidget(self.toolbar)
        self.list_wrap = self.build_list_area()
        self.list_wrap.installEventFilter(self)
        card_lay.addWidget(self.list_wrap, 1)

        card_wrap = QWidget()
        card_wrap.setObjectName("cardWrap")
        card_wrap_lay = QHBoxLayout(card_wrap)
        card_wrap_lay.setContentsMargins(18, 4, 18, 8)
        card_wrap_lay.setSpacing(0)
        card_wrap_lay.addWidget(self.page_card)
        root.addWidget(card_wrap, 1)

        root.addWidget(self.build_player_bar())

        self.lyric_panel = LyricPanel(central)
        self.lyric_panel.hide()
        self.lyric_panel.set_style(getattr(self, "lyric_style", "line"))

        self.build_options_panel()

        self._run_total = 0
        self._run_done = 0
        self._run_summary_seen = False
        self.notify_toast = NotifyToast(self)

    def notify(self, text, duration=3000):
        """屏幕中间飘一句提示，不打断手头的操作。"""
        self.notify_toast.show_message(text, duration)

    def toggle_max_restore(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def build_top_bar(self):
        bar = QFrame()
        bar.setObjectName("topBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(64)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(22, 0, 22, 0)
        lay.setSpacing(14)
        self._topbar_lay = lay

        # 品牌：只留名字，不要小方块和版本号
        self.brand_label = QLabel("TuneFree")
        self.brand_label.setObjectName("brandName")
        lay.addWidget(self.brand_label)

        # 文件夹胶囊：直接显示当前目录名，点一下换目录
        self.folder_btn = QPushButton("选择存放歌曲的文件夹…")
        self.folder_btn.setObjectName("folderBtn")
        self.folder_btn.setFixedHeight(36)
        self.folder_btn.setMaximumWidth(330)
        self.folder_btn.setMinimumWidth(180)
        self.folder_btn.setCursor(Qt.PointingHandCursor)
        self.folder_btn.setToolTip("选一个文件夹，程序会列出里面的 .mflac / .mgg 和 FLAC、OGG、MP3，加密的转成 MP3")
        self.folder_btn.clicked.connect(self.choose_folder)
        lay.addWidget(self.folder_btn)

        # 刷新：文件夹在程序外被改过（加歌、删歌、挪走），点一下让列表跟上
        self.refresh_btn = GlyphButton("refresh", self, 34)
        self.refresh_btn.setToolTip("重新扫描歌曲文件夹，与本地实际内容对齐")
        self.refresh_btn.clicked.connect(self.on_refresh_clicked)
        lay.addWidget(self.refresh_btn)

        lay.addStretch(1)

        self.search_box = QLineEdit()
        self.search_box.setObjectName("search")
        self.search_box.setPlaceholderText("搜索歌名、歌手")
        self.search_box.setFixedSize(260, 36)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self.on_search)
        lay.addWidget(self.search_box)

        self.conn_pill = QLabel("● 未连接")
        self.conn_pill.setObjectName("connPill")
        self.conn_pill.setFixedHeight(32)
        self.conn_pill.setAlignment(Qt.AlignCenter)
        self.conn_pill.setToolTip("QQ 音乐注入状态，转码前需要它是绿的")
        lay.addWidget(self.conn_pill, 0, Qt.AlignVCenter)

        # 更新提示：平时藏着；后台下载中显示进度，就绪后变成「重启更新」
        self.update_pill = QPushButton("")
        self.update_pill.setObjectName("updatePill")
        self.update_pill.setFixedHeight(32)
        self.update_pill.setCursor(Qt.PointingHandCursor)
        self.update_pill.setVisible(False)
        self.update_pill.clicked.connect(self.on_update_pill_clicked)
        lay.addWidget(self.update_pill, 0, Qt.AlignVCenter)

        sep1 = QFrame()
        sep1.setObjectName("topSep")
        sep1.setFixedSize(1, 18)
        lay.addWidget(sep1, 0, Qt.AlignVCenter)

        self.settings_btn = QPushButton("设置")
        self.settings_btn.setObjectName("ghostBtn")
        self.settings_btn.setFixedHeight(32)
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.setToolTip("设置")
        self.settings_btn.clicked.connect(self.show_settings)
        lay.addWidget(self.settings_btn)

        self.star_btn = GlyphButton("star", self, 34)
        self.star_btn.setToolTip("如果 TuneFree 帮到了你，去 GitHub 点个 Star")
        self.star_btn.clicked.connect(self.open_github)
        lay.addWidget(self.star_btn)

        self.support_btn = GlyphButton("heart", self, 34)
        self.support_btn.setToolTip("支持作者")
        self.support_btn.clicked.connect(self.open_support)
        lay.addWidget(self.support_btn)
        sep2 = QFrame()
        sep2.setObjectName("topSep")
        sep2.setFixedSize(1, 18)
        lay.addWidget(sep2, 0, Qt.AlignVCenter)

        self.opt_btn = QPushButton("转换选项")
        self.opt_btn.setObjectName("pillBtn")
        self.opt_btn.setFixedHeight(36)
        self.opt_btn.setCursor(Qt.PointingHandCursor)
        self.opt_btn.setToolTip("MP3 品质、是否保留中间文件")
        self.opt_btn.clicked.connect(self.show_options)
        lay.addWidget(self.opt_btn)

        self.start_btn = QPushButton("开始转换")
        self.start_btn.setObjectName("startBtn")
        self.start_btn.setFixedHeight(36)
        self.start_btn.setFixedWidth(132)   # 宽度锁死，文案变化不再让顶栏抖
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.clicked.connect(self.on_start_clicked)
        lay.addWidget(self.start_btn)

        sep3 = QFrame()
        sep3.setObjectName("topSep")
        sep3.setFixedSize(1, 18)
        lay.addWidget(sep3, 0, Qt.AlignVCenter)
        lay.addSpacing(2)
        self.min_btn = QPushButton("\u2013")
        self.max_btn = QPushButton("\u25a1")
        self.close_btn = QPushButton("×")
        for b in (self.min_btn, self.max_btn, self.close_btn):
            b.setFixedSize(30, 28)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            lay.addWidget(b)
        self.min_btn.setObjectName("winBtn")
        self.max_btn.setObjectName("winBtn")
        self.close_btn.setObjectName("winClose")
        self.min_btn.setToolTip("最小化")
        self.max_btn.setToolTip("最大化 / 还原")
        self.close_btn.setToolTip("关闭")
        self.min_btn.clicked.connect(self.showMinimized)
        self.max_btn.clicked.connect(self.toggle_max_restore)
        self.close_btn.clicked.connect(self.close)
        self.topbar = bar
        self.brand_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        bar.installEventFilter(self)
        self._fit_topbar()
        return bar

    def _fit_topbar(self):
        """窄窗下收紧顶栏留白，不能让「未连接」压在搜索框上。"""
        lay = getattr(self, '_topbar_lay', None)
        if lay is None:
            return
        w = int(self.width())
        if w >= 1320:
            spacing, sw, fmin, fmax = 14, 260, 180, 330
        elif w >= 1180:
            spacing, sw, fmin, fmax = 7, 260, 140, 260
        else:
            spacing, sw, fmin, fmax = 6, 150, 150, 200
        if lay.spacing() != spacing:
            lay.setSpacing(spacing)
        sb = getattr(self, 'search_box', None)
        if sb is not None and sb.width() != sw:
            sb.setFixedSize(sw, 36)
        fb = getattr(self, 'folder_btn', None)
        if fb is not None:
            if fb.minimumWidth() != fmin:
                fb.setMinimumWidth(fmin)
            if fb.maximumWidth() != fmax:
                fb.setMaximumWidth(fmax)

    def build_hero(self):
        hero = QWidget()
        hero.setObjectName("pageHero")
        row = QHBoxLayout(hero)
        row.setContentsMargins(26, 20, 26, 0)
        row.setSpacing(18)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        self.hero_eyebrow = QLabel("LOCAL LIBRARY")
        self.hero_eyebrow.setObjectName("heroEyebrow")
        left.addWidget(self.hero_eyebrow)
        self.hero_title = QLabel("我的曲库")
        self.hero_title.setObjectName("heroTitle")
        left.addWidget(self.hero_title)
        left.addSpacing(7)
        self.count_label = QLabel("")
        self.count_label.setObjectName("heroMeta")
        left.addWidget(self.count_label)
        row.addLayout(left, 0)
        row.addSpacing(30)
        row.addStretch(1)
        row.addWidget(self.lyric_strip, 1, Qt.AlignVCenter)
        row.addStretch(1)
        # 任务进度贴着徽章左侧排，右端留白由前面的 stretch 吃掉：
        # 徽章（黑胶）永远贴着右端不动，不再被进度面板整体推走。
        self.task_panel = TaskPanel(self)
        self.task_panel.setVisible(False)
        row.addWidget(self.task_panel, 0, Qt.AlignVCenter)
        row.addSpacing(12)
        # 切到 OGG / FLAC 分类时，标题右侧出现「转mp3」：只转当前分类，单独走
        # 一条转码线程，不碰「开始转换」那套解密流程
        # 放在黑胶徽章左边 —— 它显示/隐藏都不会推挤右上角的徽章
        self.conv_btn = QPushButton("转mp3")
        self.conv_btn.setObjectName("pillBtn")
        self.conv_btn.setFixedHeight(32)
        self.conv_btn.setFixedWidth(96)
        self.conv_btn.setCursor(Qt.PointingHandCursor)
        self.conv_btn.setToolTip("把当前分类里的音频转成 MP3")
        self.conv_btn.setVisible(False)
        self.conv_btn.clicked.connect(self.on_convert_clicked)
        row.addWidget(self.conv_btn, 0, Qt.AlignVCenter)
        row.addSpacing(18)
        self.now_badge = make_now_playing_badge(self)
        row.addWidget(self.now_badge, 0, Qt.AlignVCenter)
        row.addSpacing(24)
        self.hero = hero
        return hero

    def build_chips(self):
        box = QWidget()
        box.setObjectName("chipRow")
        lay = QHBoxLayout(box)
        lay.setContentsMargins(26, 16, 26, 4)
        lay.setSpacing(8)
        self.chips = {}
        self.chip_order = []

        def add(key, text, kind="chip"):
            chip = ChipButton(self, text, key, kind)
            if kind == "sep":
                chip.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            else:
                chip.clicked.connect(lambda _=False, c=chip: self.on_chip_clicked(c))
                chip.checkToggled.connect(self.on_chip_check)
            lay.addWidget(chip)
            self.chips[key] = chip
            self.chip_order.append(chip)
            return chip

        add("all", "全部")
        add("enc", "未解密")
        add("sep1", "", "sep")
        add("mflac", "MFLAC")
        add("mgg", "MGG")
        add("sep2", "", "sep")
        add("flac", "FLAC")
        add("ogg", "OGG")
        add("mp3", "MP3")
        lay.addStretch(1)
        self.filter_chip = add("filter", "筛选", "filter")
        return box

    def build_toolbar(self):
        bar = ToolbarBar(self)
        bar.sortRequested.connect(self.set_sort)
        bar.select_btn.toggled.connect(self.set_select_mode)
        return bar

    def build_list_area(self):
        wrap = QWidget()
        wrap.setObjectName("listWrap")
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # 选择模式的「全选 / 已选中 N 项 / 删除」挂到工具行右端
        self.all_btn = QPushButton("全选")
        self.all_btn.setObjectName("toolSort")
        self.all_btn.setCursor(Qt.PointingHandCursor)
        self.all_btn.clicked.connect(self.toggle_select_all)
        self.all_btn.hide()

        self.select_bar = QWidget()
        sel_lay = QHBoxLayout(self.select_bar)
        sel_lay.setContentsMargins(0, 0, 0, 0)
        sel_lay.setSpacing(6)
        self.sel_count = QLabel("已选中 0 项")
        self.sel_count.setObjectName("selCount")
        sel_lay.addWidget(self.sel_count)
        self.del_btn = QPushButton("删除")
        self.del_btn.setObjectName("toolDanger")
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.setFocusPolicy(Qt.NoFocus)
        self.del_btn.setToolTip("删除选中的歌曲")
        self.del_btn.clicked.connect(self.delete_selected)
        sel_lay.addWidget(self.del_btn)
        self.select_bar.setVisible(False)
        self.toolbar.bind_select(self.all_btn, self.select_bar)

        self.view = TrackView(self)
        self.model = TrackModel(self)
        self.view.setModel(self.model)
        lay.addWidget(self.view, 1)

        self.empty_hint = QLabel("选一个文件夹，这里会列出里面的歌曲")
        self.empty_hint.setObjectName("metaText")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setParent(self.view.viewport())
        self.empty_hint.hide()
        return wrap

    def build_options_panel(self):
        panel = QFrame(self)
        panel.setObjectName("optPanel")
        panel.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        panel.setAttribute(Qt.WA_TranslucentBackground, True)
        panel.setAttribute(Qt.WA_StyledBackground, True)
        panel.setFixedWidth(272)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel("转换选项")
        title.setObjectName("optTitle")
        lay.addWidget(title)
        hint = QLabel("这些设置对下一次点「开始转换」生效")
        hint.setObjectName("optHint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        line = QFrame()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        lay.addWidget(line)

        sub = QLabel("MP3 品质")
        sub.setObjectName("fieldLabel")
        lay.addWidget(sub)

        self.rb_320 = QRadioButton("320 kbps · 高品质")
        self.rb_256 = QRadioButton("256 kbps")
        self.rb_192 = QRadioButton("192 kbps")
        self.rb_128 = QRadioButton("128 kbps · 体积小")
        self.rb_320.setChecked(True)
        for rb in (self.rb_320, self.rb_256, self.rb_192, self.rb_128):
            rb.toggled.connect(self.on_options_changed)
            lay.addWidget(rb)

        line2 = QFrame()
        line2.setObjectName("divider")
        line2.setFixedHeight(1)
        lay.addWidget(line2)

        self.cb_no_mp3 = QCheckBox("只解密，不转码")
        self.cb_no_mp3.setToolTip("解出 FLAC / OGG 就停，不生成 MP3")
        self.cb_keep_flac = QCheckBox("保留解密后的 FLAC")
        self.cb_keep_flac.setToolTip("不勾就只留 MP3，勾上会同时留下中间文件")
        self.cb_force = QCheckBox("重新生成已存在的 MP3 / FLAC")
        self.cb_force.setToolTip("默认跳过已存在的 MP3 / FLAC；勾上会重新解密、重新转码并覆盖已有文件")
        self.cb_embed_cover = QCheckBox("嵌入封面")
        self.cb_embed_cover.setToolTip(
            "转换时把封面嵌进新生成的 MP3 和保留的 FLAC（默认关闭）。\n"
            "已生成的 MP3 / FLAC 可以通过勾选「重新生成已存在的 MP3 / FLAC」重新生成嵌入封面。")
        self.cb_delete_encrypted = QCheckBox("解密后删除加密格式文件")
        self.cb_delete_encrypted.setToolTip(
            "仅删除本次解密成功并得到可用成品后的 .mflac / .mgg 加密源文件。\n"
            "普通 FLAC / OGG / MP3 永远不会删除；删除失败会保留并记录日志。")
        self.cb_no_mp3.stateChanged.connect(self.on_no_mp3_changed)
        for cb in (self.cb_no_mp3, self.cb_keep_flac, self.cb_force, self.cb_embed_cover,
                   self.cb_delete_encrypted):
            cb.stateChanged.connect(self.on_options_changed)
            lay.addWidget(cb)

        self.opt_panel = panel
        return panel

    def show_options(self):
        panel = self.opt_panel
        panel.adjustSize()
        pos = self.opt_btn.mapToGlobal(QPoint(0, self.opt_btn.height() + 6))
        screen = self.screen().availableGeometry() if self.screen() else QRect(pos, panel.size())
        if pos.x() + panel.width() > screen.right():
            pos.setX(screen.right() - panel.width() - 8)
        panel.move(pos)
        panel.show()
        panel.raise_()

    def current_bitrate(self):
        for rb in (getattr(self, "rb_320", None), getattr(self, "rb_256", None),
                   getattr(self, "rb_192", None), getattr(self, "rb_128", None)):
            if rb is not None and rb.isChecked():
                digits = "".join(ch for ch in rb.text() if ch.isdigit())
                return (digits or "320") + "k"
        return "320k"

    def on_no_mp3_changed(self, *_args):
        """只解密模式没有转码中间文件，「保留 FLAC」那一项就没有意义了。"""
        self.cb_keep_flac.setEnabled(not self.cb_no_mp3.isChecked())
        self.on_options_changed()

    def on_options_changed(self, *_args):
        try:
            self.settings.setValue("ui/bitrate", self.current_bitrate())
            self.settings.setValue("ui/keep_flac", "1" if self.cb_keep_flac.isChecked() else "0")
            self.settings.setValue("ui/force", "1" if self.cb_force.isChecked() else "0")
            self.settings.setValue("ui/no_mp3", "1" if self.cb_no_mp3.isChecked() else "0")
            self.settings.setValue("ui/embed_cover", "1" if self.cb_embed_cover.isChecked() else "0")
            self.settings.setValue("ui/delete_encrypted", "1" if self.cb_delete_encrypted.isChecked() else "0")
        except Exception:
            pass

    def update_volume_icon(self, value=None):
        if not hasattr(self, "vol_icon"):
            return
        level = self.volume.value() if value is None else int(value)
        color = PALETTE["dark" if self.is_dark else "light"]["sub"]
        self.vol_icon.setPixmap(volume_pixmap(level, color))

    def build_player_bar(self):
        wrap = QWidget()
        wrap.setObjectName("playerWrap")
        wrap_lay = QHBoxLayout(wrap)
        wrap_lay.setContentsMargins(18, 12, 18, 14)
        wrap_lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("playerBar")
        bar.setFixedHeight(78)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 0, 18, 0)
        lay.setSpacing(16)

        # 左：封面 + 歌名/歌手，固定 230 免得歌名长短把中间挤歪
        now = QWidget()
        now.setFixedWidth(230)
        now_lay = QHBoxLayout(now)
        now_lay.setContentsMargins(0, 0, 0, 0)
        now_lay.setSpacing(11)

        self.now_cover = QLabel()
        self.now_cover.setObjectName("nowCover")
        self.now_cover.setFixedSize(42, 42)
        self.now_cover.setAlignment(Qt.AlignCenter)
        self.now_cover.setText("\u266a")
        self.now_cover.setCursor(Qt.PointingHandCursor)
        self.now_cover.setToolTip("\u70b9\u5f00\u6c89\u6d78\u9875")
        self.now_cover.installEventFilter(self)
        now_lay.addWidget(self.now_cover)

        info = QVBoxLayout()
        info.setSpacing(3)
        info.setContentsMargins(0, 0, 0, 0)
        self.now_title = QLabel("\u672a\u5728\u64ad\u653e")
        self.now_title.setObjectName("nowTitle")
        self.now_artist = QLabel("\u53cc\u51fb\u5217\u8868\u91cc\u7684\u6b4c\u540d\u5f00\u59cb\u64ad\u653e")
        self.now_artist.setObjectName("nowArtist")
        for lbl in (self.now_title, self.now_artist):
            lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        info.addWidget(self.now_title)
        info.addWidget(self.now_artist)
        now_lay.addLayout(info, 1)
        lay.addWidget(now)

        # 中：上一首 / 播放 / 下一首
        self.prev_btn = PlayerButton("prev", self, 30)
        self.prev_btn.setToolTip("\u4e0a\u4e00\u9996")
        self.prev_btn.clicked.connect(self.player_prev)
        self.play_btn = PlayerButton("play", self, 38)
        self.play_btn.setToolTip("\u64ad\u653e / \u6682\u505c")
        self.play_btn.clicked.connect(self.player_toggle)
        self.next_btn = PlayerButton("next", self, 30)
        self.next_btn.setToolTip("\u4e0b\u4e00\u9996")
        self.next_btn.clicked.connect(self.player_next)

        ctrl = QWidget()
        ctrl_lay = QHBoxLayout(ctrl)
        ctrl_lay.setContentsMargins(0, 0, 0, 0)
        ctrl_lay.setSpacing(8)
        ctrl_lay.addWidget(self.prev_btn)
        ctrl_lay.addWidget(self.play_btn)
        ctrl_lay.addWidget(self.next_btn)
        lay.addWidget(ctrl)

        # 右：时间 + 进度
        timeline = QWidget()
        tl = QHBoxLayout(timeline)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(10)
        self.time_cur = QLabel("0:00")
        self.time_cur.setObjectName("timeText")
        self.time_cur.setFixedWidth(34)
        self.time_cur.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.time_total = QLabel("0:00")
        self.time_total.setObjectName("timeText")
        self.time_total.setFixedWidth(34)
        self.time_total.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.seek = SeekSlider(Qt.Horizontal)
        self.seek.setObjectName("seek")
        self.seek.setRange(0, 1000)
        self.seek.sliderMoved.connect(self.on_seek)
        tl.addWidget(self.time_cur)
        tl.addWidget(self.seek, 1)
        tl.addWidget(self.time_total)
        lay.addWidget(timeline, 1)

        # 最右：格式 / 音量 / 迷你 / 歌词
        extra = QWidget()
        ex = QHBoxLayout(extra)
        ex.setContentsMargins(0, 0, 0, 0)
        ex.setSpacing(8)

        self.fmt_btn = QPushButton("MP3 \u25be")
        self.fmt_btn.setObjectName("fmtBtn")
        self.fmt_btn.setFixedHeight(28)
        self.fmt_btn.setCursor(Qt.PointingHandCursor)
        self.fmt_btn.setToolTip("\u5207\u6362\u8fd9\u9996\u6b4c\u7684\u64ad\u653e\u683c\u5f0f")
        self.fmt_btn.clicked.connect(lambda: self.show_format_menu())
        ex.addWidget(self.fmt_btn)

        self.order_btn = QPushButton("顺序")
        self.order_btn.setObjectName("ghostBtn")
        self.order_btn.setFixedHeight(28)
        self.order_btn.setCursor(Qt.PointingHandCursor)
        self.order_btn.setToolTip("播放顺序：顺序播放 / 随机播放（点一下切换）")
        self.order_btn.clicked.connect(self.toggle_play_order)
        ex.addWidget(self.order_btn)

        self.vol_icon = QLabel()
        self.vol_icon.setObjectName("volIcon")
        self.vol_icon.setFixedSize(18, 18)
        self.vol_icon.setToolTip("\u97f3\u91cf")
        ex.addWidget(self.vol_icon)

        self.volume = QSlider(Qt.Horizontal)
        self.volume.setObjectName("volume")
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setFixedWidth(76)
        self.volume.setCursor(Qt.PointingHandCursor)
        self.volume.valueChanged.connect(self.player.set_volume)
        self.volume.valueChanged.connect(self.update_volume_icon)
        self.update_volume_icon()          # 先按当前音量画一次喇叭，不然空标签
        ex.addWidget(self.volume)

        self.mini_btn = QPushButton("\u8ff7\u4f60")
        self.mini_btn.setObjectName("ghostBtn")
        self.mini_btn.setFixedHeight(28)
        self.mini_btn.setCursor(Qt.PointingHandCursor)
        self.mini_btn.setCheckable(True)
        self.mini_btn.setToolTip("\u8ff7\u4f60\u64ad\u653e\u5668\uff1a\u7f29\u6210\u5c0f\u7a97\u6d6e\u5728\u684c\u9762\u89d2\u843d")
        self.mini_btn.toggled.connect(self.toggle_mini)
        ex.addWidget(self.mini_btn)

        self.lyric_btn = QPushButton("\u6c89\u6d78")
        self.lyric_btn.setObjectName("ghostBtn")
        self.lyric_btn.setFixedHeight(28)
        self.lyric_btn.setCursor(Qt.PointingHandCursor)
        self.lyric_btn.setCheckable(True)
        self.lyric_btn.setToolTip("\u6c89\u6d78\u9875\uff1a\u6574\u9875\u5c01\u9762 + \u4e2d\u82f1\u6b4c\u8bcd\uff08Esc \u9000\u51fa\uff09")
        self.lyric_btn.toggled.connect(self.toggle_lyrics)
        ex.addWidget(self.lyric_btn)
        lay.addWidget(extra)

        wrap_lay.addWidget(bar)
        self.player_bar = bar
        return wrap

    # ================= 主题 =================
    def apply_scheme(self, scheme_id, animate=True):
        """切配色方案：浅色 / 深色 / 三套自定义槽。自定义色直接覆盖内置调色板。"""
        base, colors = resolve_scheme(scheme_id, self.scheme_slots)
        colors = scheme_colors(base, colors)
        colors, lyric = _split_lyric_colors(colors)
        if lyric:
            apply_lyric_colors(lyric)
        else:
            base_colors = PALETTE_BASE[base]
            LYRIC_COLORS["on"] = str(colors.get("accent") or base_colors.get("accent") or "#6aa8ff")
            LYRIC_COLORS["off"] = str(colors.get("sub") or base_colors.get("sub") or "#ffffff")
        # 自绘控件（列表、侧栏、歌词、浮窗）读的是 PALETTE，得同步改，
        # 否则会出现「QSS 变绿了、胶囊还是橙的」这种半吊子效果。
        for name, factory in PALETTE_BASE.items():
            PALETTE[name] = dict(factory)
        PALETTE[base].update(colors)
        _THEME_OVERRIDES.clear()
        for name, value in colors.items():
            _THEME_OVERRIDES[(base, name)] = value
        self.scheme = scheme_id
        self.set_theme(base == "dark", animate=animate)
        try:
            self.settings.setValue("ui/scheme", scheme_id)
            self.settings.sync()
        except Exception:
            pass

    def repaint_surfaces(self):
        """自绘控件不走 QSS，换配色后要挨个叫醒它们重画。"""
        for widget in (self.view, self.toolbar, self.lyric_strip, self.lyric_panel):
            if widget is None:
                continue
            target = widget.viewport() if hasattr(widget, "viewport") else widget
            target.update()
        for widget in (getattr(self, "task_panel", None), getattr(self, "notify_toast", None)):
            if widget is not None:
                widget.update()
        shell = self.centralWidget()
        if shell is not None:
            shell.update()

    def set_theme(self, dark, animate=True):
        dark = bool(dark)
        if dark == self.is_dark:
            self.apply_stylesheet()
            self.repaint_surfaces()
            return
        ghost = None
        if animate and self.isVisible():
            try:
                ghost = QLabel(self)
                ghost.setPixmap(self.grab())
                ghost.setGeometry(0, 0, self.width(), self.height())
                ghost.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                ghost.show()
                ghost.raise_()
            except Exception:
                ghost = None
        self.is_dark = dark
        self.apply_stylesheet()
        self.repaint_surfaces()
        self.update_volume_icon()
        if ghost is not None:
            effect = QGraphicsOpacityEffect(ghost)
            ghost.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", ghost)
            anim.setDuration(260)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(ghost.deleteLater)
            anim.start(QAbstractAnimation.DeleteWhenStopped)
        try:
            self.settings.setValue("ui/dark", "1" if self.is_dark else "0")
        except Exception:
            pass

    def apply_stylesheet(self):
        qss = (DARK_STYLESHEET + UI_EXTRA_DARK) if self.is_dark else (LIGHT_STYLESHEET + UI_EXTRA_LIGHT)
        icon = check_icon_path(self.is_dark)
        if icon:
            qss = qss.replace("{CHECK}", icon)
        else:
            qss = qss.replace(" image: url({CHECK});", "").replace("image: url({CHECK});", "")
        dash = dash_icon_path(self.is_dark)
        if dash:
            qss = qss.replace("{DASH}", dash)
        else:
            qss = qss.replace(" image: url({DASH});", "").replace("image: url({DASH});", "")
        caret = caret_icon_path(self.is_dark)
        if caret:
            qss = qss.replace("{CARET}", caret)
        theme_key = "dark" if self.is_dark else "light"
        qss = remap_legacy_colors(qss, theme_key)
        qss = remap_paper(qss, theme_key)
        qss = apply_theme_overrides(qss, theme_key)
        qss = scale_qss_fonts(qss, getattr(self, "font_scale", 1.0))
        # 拖文件夹进来时高亮「歌曲文件夹」按钮
        accent = PALETTE[theme_key]["accent"]
        qss = qss + ('\nQPushButton#folderBtn[drop="true"] { border: 1px solid %s;'
                     ' color: %s; }') % (accent, accent)
        # 新布局的样式：顶栏、页面卡片、工具行、列表底
        fs = getattr(self, "font_scale", 1.0)

        def px(v):
            return max(8, int(round(v * fs)))

        base = PALETTE[theme_key]
        vals = dict(base)
        vals.update({
            "fs_brand": px(21), "fs_ver": px(10), "fs_folder": px(12),
            "fs_search": px(12), "fs_conn": px(11.5), "fs_pill": px(12.5),
            "fs_hero": px(38), "fs_eyebrow": px(10), "fs_meta": px(12),
            "fs_tool": px(11.5), "fs_sel": px(11.5),
            "fs_fp": px(11.5), "fs_fpbtn": px(12),
            "fs_now": px(13), "fs_now2": px(11), "fs_time": px(11),
            "fs_fmt": px(11), "fs_ghost": px(11.5), "fs_cover": px(16),
            "fs_nav": px(12.5), "fs_navtitle": px(19),
            "fs_cap": px(13.5), "fs_hint": px(11.5), "fs_hint2": px(12),
        })
        extra = ("""
QFrame#topBar { background: %(bg)s; border: none; }
QLabel#brandName { color: %(fg)s; font-size: %(fs_brand)spx; font-weight: 700; }
QPushButton#folderBtn { background: %(chip)s; border: 1px solid %(line)s;
    border-radius: 10px; padding: 0 14px; color: %(fg2)s; font-size: %(fs_folder)spx;
    text-align: left; }
QPushButton#folderBtn:hover { border-color: %(accent_line)s; color: %(fg)s; }
QLineEdit#search { background: %(chip)s; border: 1px solid %(line)s; border-radius: 10px;
    padding: 0 12px; color: %(fg)s; font-size: %(fs_search)spx; }
QLineEdit#search:focus { border-color: %(accent)s; background: %(panel)s; }
QLabel#connPill { background: %(chip)s; border: 1px solid %(line)s; border-radius: 16px;
    padding: 0 13px; color: %(sub)s; font-size: %(fs_conn)spx; }
QLabel#connPill[ok="true"] { background: %(ok_soft)s; border-color: transparent; color: %(ok)s; }
QLabel#connPill[ok="false"] { background: %(chip)s; border-color: %(line)s; color: %(sub)s; }
QPushButton#updatePill { background: %(accent_soft)s; border: 1px solid %(accent_line)s;
    border-radius: 16px; padding: 0 12px; color: %(accent)s; font-size: %(fs_conn)spx; }
QPushButton#updatePill:hover { background: %(accent)s; color: #ffffff; }
QPushButton#updatePill[ready="true"] { background: %(ok_soft)s; border-color: transparent; color: %(ok)s; }
QPushButton#pillBtn { background: %(chip)s; border: 1px solid %(line)s; border-radius: 10px;
    padding: 0 16px; color: %(fg2)s; font-size: %(fs_pill)spx; }
QPushButton#pillBtn:hover { border-color: %(accent_line)s; color: %(fg)s; }
QPushButton#startBtn { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 %(accent)s, stop:1 %(accent2)s); border: none; border-radius: 10px;
    color: #ffffff; font-size: %(fs_pill)spx; font-weight: 600; padding: 0 18px; }
QPushButton#startBtn:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 %(accent2)s, stop:1 %(accent)s); }
QPushButton#startBtn:disabled { background: %(chip)s; color: %(sub)s; }
QFrame#pageCard { background: %(page)s; border: 1px solid %(line)s; border-radius: 18px; }
QWidget#pageHero { background: transparent; }
QLabel#heroEyebrow { color: %(accent)s; font-size: %(fs_eyebrow)spx; font-weight: 700; }
QLabel#heroTitle { color: %(fg)s; font-size: %(fs_hero)spx; font-weight: 700; }
QLabel#heroMeta { color: %(sub)s; font-size: %(fs_meta)spx; }
QWidget#toolbar { background: transparent; border-bottom: 1px solid %(line)s; }
QLabel#toolCap { color: %(sub2)s; font-size: %(fs_tool)spx; }
QLabel#toolLink { color: %(fg2)s; font-size: %(fs_tool)spx; }
QLabel#toolSep { color: %(sub2)s; font-size: %(fs_tool)spx; }
QPushButton#toolSort { background: transparent; border: none; color: %(fg2)s;
    font-size: %(fs_tool)spx; padding: 0 2px; }
QPushButton#toolSort:hover { color: %(fg)s; }
QPushButton#toolSort[active="true"] { color: %(accent)s; }
QLabel#selCount { color: %(sub)s; font-size: %(fs_sel)spx; }
QPushButton#toolDanger { background: transparent; border: none; color: %(fail)s;
    font-size: %(fs_sel)spx; padding: 0 4px; }
QPushButton#toolDanger:hover { color: %(fail)s; }
QPushButton#toolDanger:disabled { color: %(sub2)s; }
QWidget#listWrap { background: transparent; }
QListView#trackView { background: transparent; border: none; outline: none; }
QListView#trackView::item { background: transparent; border: none; }
QListView#trackView::item:selected { background: transparent; }
QFrame#filterPop { background: %(card)s; border: 1px solid %(line2)s; border-radius: 14px; }
QLineEdit#fpSearch { background: %(chip)s; border: 1px solid transparent; border-radius: 8px;
    padding: 0 10px; color: %(fg)s; font-size: %(fs_fp)spx;
    selection-background-color: %(accent)s; }
QLineEdit#fpSearch:focus { border: 1px solid %(accent)s; }
QListWidget#fpList { background: transparent; border: none; outline: none; }
QWidget#fpFoot { background: transparent; }
QPushButton#fpBtn { background: %(chip)s; border: none; border-radius: 8px;
    color: %(fg2)s; font-size: %(fs_fpbtn)spx; padding: 0 16px; }
QPushButton#fpBtn:hover { background: %(hover)s; color: %(fg)s; }
QPushButton#fpBtnPrimary { background: %(accent)s; border: none; border-radius: 8px;
    color: #ffffff; font-size: %(fs_fpbtn)spx; padding: 0 16px; }
QPushButton#fpBtnPrimary:hover { background: %(accent_line)s; }
QWidget#playerWrap { background: transparent; }
QFrame#playerBar { background: %(glass)s; border: 1px solid %(line)s; border-radius: 14px; }
QLabel#nowCover { background: %(chip)s; border-radius: 9px; color: %(sub2)s;
    font-size: %(fs_cover)spx; }
QLabel#nowTitle { color: %(fg)s; font-size: %(fs_now)spx; font-weight: 600; }
QLabel#nowArtist { color: %(sub)s; font-size: %(fs_now2)spx; }
QLabel#timeText { color: %(sub)s; font-size: %(fs_time)spx; }
QPushButton#fmtBtn { background: transparent; border: 1px solid %(line)s;
    border-radius: 8px; color: %(fg2)s; font-size: %(fs_fmt)spx; padding: 0 10px; }
QPushButton#fmtBtn:hover { border: 1px solid %(accent_line)s; color: %(accent)s; }
QPushButton#fmtBtn:pressed { background: %(chip)s; }
QPushButton#ghostBtn { background: transparent; border: 1px solid transparent;
    border-radius: 8px; color: %(fg2)s; font-size: %(fs_ghost)spx; padding: 0 10px; }
QPushButton#ghostBtn:hover { background: %(chip)s; color: %(fg)s; }
QPushButton#ghostBtn:checked { background: %(accent_soft)s; color: %(accent)s; }
QSlider#seek::groove:horizontal { height: 4px; background: %(chip)s; border-radius: 2px; }
QSlider#seek::sub-page:horizontal,
QSlider#seek::sub-page:horizontal:hover { border-radius: 2px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 %(accent)s, stop:1 %(accent2)s); }
QSlider#seek::add-page:horizontal { background: transparent; }
QSlider#seek::handle:horizontal { width: 10px; height: 10px; margin: -3px 0;
    border-radius: 5px; background: #ffffff; border: 1px solid rgba(0, 0, 0, 0.14); }
QSlider#seek::handle:horizontal:hover { width: 12px; height: 12px; margin: -4px 0;
    border-radius: 6px; }
QSlider#volume::groove:horizontal { height: 4px; background: %(chip)s; border-radius: 2px; }
QSlider#volume::sub-page:horizontal { background: %(fg2)s; border-radius: 2px; }
QSlider#volume::add-page:horizontal { background: %(chip)s; border-radius: 2px; }
QSlider#volume::handle:horizontal { width: 10px; height: 10px; margin: -3px 0;
    border-radius: 5px; background: #ffffff; border: 1px solid rgba(0, 0, 0, 0.14); }
QFrame#setNav { background: %(card)s; border-right: 1px solid %(line)s; }
QLabel#setNavTitle { color: %(fg)s; font-size: %(fs_navtitle)spx; font-weight: 700; }
QPushButton#setNavBtn { background: transparent; border: none; border-radius: 8px;
    color: %(sub)s; font-size: %(fs_nav)spx; text-align: left; padding: 0 12px; }
QPushButton#setNavBtn:hover { background: %(hover)s; color: %(fg)s; }
QPushButton#setNavBtn:checked { background: %(accent_soft)s; color: %(accent)s; font-weight: 600; }
QPushButton#setDoneBtn { background: %(chip)s; border: 1px solid %(line)s; border-radius: 8px;
    color: %(fg2)s; font-size: %(fs_nav)spx; }
QPushButton#setDoneBtn:hover { border: 1px solid %(accent_line)s; color: %(accent)s; }
QStackedWidget#setStack { background: %(page)s; }
QFrame#setCard { background: %(card)s; border: 1px solid %(line)s; border-radius: 14px; }
QLabel#setCap { color: %(fg)s; font-size: %(fs_cap)spx; font-weight: 700; }
QLabel#setHint { color: %(sub)s; font-size: %(fs_hint)spx; }
QLabel#setLabel { color: %(sub)s; font-size: %(fs_hint2)spx; }
QLabel#setValue { color: %(fg2)s; font-size: %(fs_hint2)spx; }
QPushButton#schemeChip { background: %(chip)s; border: 1px solid transparent;
    border-radius: 10px; color: %(sub)s; font-size: %(fs_hint2)spx; }
QPushButton#schemeChip:hover { background: %(hover)s; color: %(fg)s; }
QPushButton#schemeChip:checked { background: %(accent_soft)s; border: 1px solid %(accent_line)s;
    color: %(accent)s; font-weight: 600; }
QSlider#setSlider::groove:horizontal { height: 4px; background: %(chip)s; border-radius: 2px; }
QSlider#setSlider::sub-page:horizontal { background: %(accent)s; border-radius: 2px; }
QSlider#setSlider::handle:horizontal { width: 13px; height: 13px; margin: -5px 0;
    border-radius: 6px; background: #ffffff; border: 2px solid %(accent)s; }
QPushButton#swatchBtn { border-radius: 8px; border: 1px solid %(line)s; }
""" % vals)
        extra = extra + "\n" + (PAPER_QSS % vals)
        qss = qss + "\n" + extra
        self.setStyleSheet(qss)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)      # 弹窗是独立窗口，得靠全局表才吃到主题
        apply_titlebar_theme(self, self.is_dark)
        self._sync_mini_theme()

    def polish_dialog(self, dlg):
        """弹窗也要跟主题：标题栏 + 强制重刷样式。"""
        apply_titlebar_theme(dlg, self.is_dark)
        dlg.setStyleSheet(QApplication.instance().styleSheet() if QApplication.instance() else "")
        return dlg

    def info(self, title, text):
        box = QDialog(self)
        box.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        box.setAttribute(Qt.WA_TranslucentBackground, True)
        box.setObjectName("updateDlg")
        box.setWindowTitle(title or "提示")
        box.setMinimumWidth(380)
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(box, title or "提示"))
        inner = QVBoxLayout()
        inner.setContentsMargins(22, 12, 22, 18)
        inner.setSpacing(14)
        msg = QLabel(str(text))
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        inner.addWidget(msg)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("知道了")
        ok.setObjectName("primaryBtn")
        ok.clicked.connect(box.accept)
        row.addWidget(ok)
        inner.addLayout(row)
        outer.addLayout(inner, 1)
        self.polish_dialog(box)
        box.exec()

    # ================= 设置 =================
    def restore_settings(self):
        s = self.settings
        self.scheme_slots = load_scheme_slots(s)
        scheme = str(s.value("ui/scheme", "") or "").strip()
        if not scheme:
            # 老版本只存了 ui/dark，这里顺着升级过来
            dark = str(s.value("ui/dark", "0")) in ("1", "true", "True")
            scheme = "dark" if dark else "light"
        base, colors = resolve_scheme(scheme, self.scheme_slots)
        if scheme.startswith("custom"):
            index = scheme[6:]
            if not (index.isdigit() and 0 <= int(index) < len(self.scheme_slots)
                    and self.scheme_slots[int(index)]):
                scheme = base        # 槽位已空，退回它的基底
        self.scheme = scheme
        colors = scheme_colors(base, colors)
        colors, lyric = _split_lyric_colors(colors)
        if lyric:
            apply_lyric_colors(lyric)
        else:
            base_colors = PALETTE_BASE[base]
            LYRIC_COLORS["on"] = str(colors.get("accent") or base_colors.get("accent") or "#6aa8ff")
            LYRIC_COLORS["off"] = str(colors.get("sub") or base_colors.get("sub") or "#ffffff")
        for name, factory in PALETTE_BASE.items():
            PALETTE[name] = dict(factory)
        PALETTE[base].update(colors)
        _THEME_OVERRIDES.clear()
        for name, value in colors.items():
            _THEME_OVERRIDES[(base, name)] = value
        self.is_dark = base == "dark"
        self.font_scale = self._clamp_scale(s.value("ui/font_scale", 1.0), 0.85, 1.35)
        self.lyric_font_scale = self._clamp_scale(s.value("ui/lyric_font_scale", 1.0), 0.8, 1.6)
        self.lyric_style = "karaoke" if str(s.value("ui/lyric_style", "line")) == "karaoke" else "line"
        lyrics.AUTO_ONLINE = str(s.value("ui/lyric_auto_qrc", "1")) != "0"
        if not os.environ.get("TUNEFREE_QRC_DIR"):
            qrc_lyric.set_dir(self.cache_path("qrc"))
            qrc_lyric.migrate_legacy()
        try:
            prune_update_cache(self.cache_path("update"))
            prune_update_cache(os.path.join(str(cache_root()), "update"))
        except Exception:
            pass
        panel = getattr(self, "lyric_panel", None)
        if panel is not None:
            panel.set_style(self.lyric_style)

        mode = str(s.value("ui/name_format", NAME_FORMATS[0][0]))
        valid = [k for k, _ in NAME_FORMATS]
        self.name_format = mode if mode in valid else valid[0]

        bitrate = str(s.value("ui/bitrate", "320k")).strip().lower()
        rb_map = {"320k": self.rb_320, "256k": self.rb_256,
                  "192k": self.rb_192, "128k": self.rb_128}
        picked = rb_map.get(bitrate, self.rb_320)
        picked.setChecked(True)
        self.cb_no_mp3.setChecked(str(s.value("ui/no_mp3", "0")) in ("1", "true", "True"))
        self.cb_keep_flac.setChecked(str(s.value("ui/keep_flac", "0")) in ("1", "true", "True"))
        self.cb_force.setChecked(str(s.value("ui/force", "0")) in ("1", "true", "True"))
        self.cb_embed_cover.setChecked(str(s.value("ui/embed_cover", "0")) in ("1", "true", "True"))
        self.cb_delete_encrypted.setChecked(str(s.value("ui/delete_encrypted", "0")) in ("1", "true", "True"))
        self.cb_keep_flac.setEnabled(not self.cb_no_mp3.isChecked())

        # 第 11 节的行为开关：托盘常驻、完成通知、全局媒体键、迷你播放器
        self.ui_tray = str(s.value("ui/tray", "0")) in ("1", "true", "True")
        self.ui_notice = str(s.value("ui/notice", "1")) in ("1", "true", "True")
        self.play_hotkeys = str(s.value("play/hotkeys", "1")) in ("1", "true", "True")
        self.ui_mini = str(s.value("ui/mini", "0")) in ("1", "true", "True")

        # 播放顺序：顺序 / 随机
        try:
            self.player.set_shuffle(str(s.value("play/shuffle", "0")) in ("1", "true", "True"))
            self._sync_order_btn()
        except AttributeError:
            pass

        last = str(s.value("ui/last_input", ""))
        if last and os.path.isdir(last):
            # 只把路径摆上，扫描留到窗口显示之后（见 showEvent），
            # 否则几百首歌会在窗口出现前干等好几秒
            self._pending_input = last
            self.set_input_dir(last, remember=False, scan=False)

        auto = str(s.value("ui/check_update", "1"))
        if auto in ("1", "true", "True"):
            QTimer.singleShot(1200, lambda: self.start_update_check(manual=False))

    def save_settings(self):
        s = self.settings
        s.setValue("ui/scheme", self.scheme)
        s.setValue("ui/dark", "1" if self.is_dark else "0")
        s.setValue("ui/font_scale", self.font_scale)
        s.setValue("ui/lyric_font_scale", self.lyric_font_scale)
        s.setValue("ui/lyric_style", self.lyric_style)
        s.setValue("ui/lyric_auto_qrc", "1" if lyrics.AUTO_ONLINE else "0")
        s.setValue("ui/bitrate", self.current_bitrate())
        s.setValue("ui/no_mp3", "1" if self.cb_no_mp3.isChecked() else "0")
        s.setValue("ui/keep_flac", "1" if self.cb_keep_flac.isChecked() else "0")
        s.setValue("ui/force", "1" if self.cb_force.isChecked() else "0")
        s.setValue("ui/embed_cover", "1" if self.cb_embed_cover.isChecked() else "0")
        s.setValue("ui/delete_encrypted", "1" if self.cb_delete_encrypted.isChecked() else "0")
        s.setValue("ui/last_input", self.input_dir)
        s.setValue("ui/name_format", self.name_format)
        s.setValue("ui/tray", "1" if self.ui_tray else "0")
        s.setValue("ui/notice", "1" if self.ui_notice else "0")
        s.setValue("play/hotkeys", "1" if self.play_hotkeys else "0")
        s.setValue("ui/mini", "1" if self.ui_mini else "0")
        try:
            s.setValue("play/shuffle", "1" if self.player.shuffle() else "0")
        except AttributeError:
            pass
        s.sync()

    @staticmethod
    def _clamp_scale(value, low, high):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return 1.0
        return max(low, min(high, value))

    # ================= 设置页的入口 =================
    def show_settings(self):
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is None:
            dlg = SettingsDialog(self)
            self._settings_dlg = dlg
        dlg.reload()
        dlg.adjustSize()
        # adjustSize 会把窗口压到内容刚好大小，左导航 + 右卡片的版式得给足宽度
        if dlg.width() < 780 or dlg.height() < 640:
            dlg.resize(max(780, dlg.width()), max(640, dlg.height()))
        geo = self.frameGeometry()
        dlg.move(max(0, geo.center().x() - dlg.width() // 2),
                 max(0, geo.top() + (geo.height() - dlg.height()) // 2))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        self.polish_dialog(dlg)      # 独立窗口吃不到主窗的新样式，得补一次

    def set_name_format(self, mode):
        valid = [k for k, _ in NAME_FORMATS]
        if mode not in valid or mode == self.name_format:
            return
        self.name_format = mode
        try:
            self.settings.setValue("ui/name_format", mode)
            self.settings.sync()
        except Exception:
            pass
        self.retitle_tracks()

    def set_font_scale(self, value, save=True):
        value = self._clamp_scale(value, 0.85, 1.35)
        if abs(value - self.font_scale) < 0.005:
            return
        self.font_scale = value
        self.apply_stylesheet()
        self.view.viewport().update()
        self.refresh_layout_metrics()
        if save:
            try:
                self.settings.setValue("ui/font_scale", value)
                self.settings.sync()
            except Exception:
                pass

    def refresh_layout_metrics(self):
        """字号变了，表头和列表都要重算尺寸。"""
        try:
            self.toolbar.update()
            for chip in getattr(self, "chips", {}).values():
                chip.update()
            self.view.doItemsLayout()
            self.view.viewport().update()
        except Exception:
            pass

    def set_lyric_font_scale(self, value, save=True):
        value = self._clamp_scale(value, 0.8, 1.6)
        if abs(value - self.lyric_font_scale) < 0.005:
            return
        self.lyric_font_scale = value
        self.lyric_panel.update()
        if save:
            try:
                self.settings.setValue("ui/lyric_font_scale", value)
                self.settings.sync()
            except Exception:
                pass

    def set_lyric_style(self, style, save=True):
        """沉浸页歌词的扫动方式：line 逐行高亮 / karaoke 逐字扫过。"""
        style = "karaoke" if style == "karaoke" else "line"
        self.lyric_style = style
        panel = getattr(self, "lyric_panel", None)
        if panel is not None:
            panel.set_style(style)
        if save:
            try:
                self.settings.setValue("ui/lyric_style", style)
                self.settings.sync()
            except Exception:
                pass

    def cache_path(self, *parts):
        root = cache_root(self.settings)
        return str(root.joinpath(*parts)) if parts else str(root)

    def change_cache_dir(self):
        start = self.cache_path()
        path = QFileDialog.getExistingDirectory(self, "选择缓存目录", start)
        if not path:
            return
        try:
            os.makedirs(path, exist_ok=True)
            settings = self.settings
            settings.setValue("cache/root", path)
            settings.sync()
        except Exception as exc:
            self.info("换个位置失败", str(exc))
            return
        if not os.environ.get("TUNEFREE_QRC_DIR"):
            qrc_lyric.set_dir(self.cache_path("qrc"))
            qrc_lyric.migrate_legacy()
        try:
            prune_update_cache(self.cache_path("update"))
        except Exception:
            pass
        self.notify("缓存目录已改到 " + path)

    def clear_cache(self):
        root = cache_root(self.settings)
        if not os.path.isdir(str(root)):
            self.notify("缓存本来就是空的")
            return
        removed = 0
        for name in os.listdir(str(root)):
            if name == "qrc":
                continue              # 逐字歌词单独管理，清缓存时不删
            full = root / name
            try:
                if full.is_dir():
                    shutil.rmtree(str(full), ignore_errors=True)
                else:
                    os.remove(str(full))
                removed += 1
            except OSError:
                continue
        self.notify("已清理 %d 项缓存（逐字歌词缓存保留）" % removed)

    # ================= 文件名格式 =================
    def _apply_name_format(self, tracks):
        for t in tracks or []:
            if getattr(t, "is_out", False) or getattr(t, "tag_meta", False):
                # 标签里已经有歌名/歌手，别再按文件名覆盖
                continue
            title, artist = split_name_by_format(t.name, self.name_format)
            t.title = title
            if artist or self.name_format == "title_only":
                t.artist = artist

    def retitle_tracks(self):
        """按当前格式重算歌名/歌手，然后刷新列表（不动文件、不重新扫描）。"""
        if not self.tracks:
            return
        self._apply_name_format(self.tracks)
        self.refresh_view()

    # ================= 输出目录 =================
    def output_mode(self):
        """输出位置：follow=跟着歌曲文件夹（默认），fixed=固定的自定义目录。"""
        s = getattr(self, "settings", None)
        mode = str(s.value("ui/out_mode", "follow") or "follow").strip() if s is not None else "follow"
        return mode if mode in ("follow", "fixed") else "follow"

    def fixed_output_dir(self):
        """固定的输出目录；没设或设得不对就返回空串（调用方回落到默认位置）。"""
        s = getattr(self, "settings", None)
        raw = str(s.value("ui/out_dir", "") or "").strip() if s is not None else ""
        if not raw:
            return ""
        path = os.path.abspath(raw)
        base = getattr(self, "input_dir", "") or ""
        # 选成歌曲文件夹本身的话，转出来的文件会被当成新歌扫进列表，强制忽略
        if base and os.path.normcase(path) == os.path.normcase(os.path.abspath(base)):
            return ""
        return path

    def output_root(self, input_dir=None):
        """当前的输出根目录（它的下面才是 mp3 / flac / ogg）。空串表示没有可用位置。"""
        base = (input_dir if input_dir is not None else getattr(self, "input_dir", "")) or ""
        if self.output_mode() == "fixed":
            fixed = self.fixed_output_dir()
            if fixed:
                return fixed
        if not base:
            return ""
        return os.path.join(base, "output")

    def output_roots(self, input_dir=None):
        """当前输出根 + 老的 `歌曲目录/output`：老版本转好的文件还得认得出来。"""
        base = (input_dir if input_dir is not None else getattr(self, "input_dir", "")) or ""
        primary = self.output_root(base)
        roots = []
        if primary:
            roots.append(primary)
        legacy = os.path.join(base, "output") if base else ""
        known = {os.path.normcase(r) for r in roots}
        if legacy and os.path.normcase(legacy) not in known:
            roots.append(legacy)
        return roots

    def scan_excludes(self, input_dir=None):
        """扫描要跳过的目录：只跳落在歌曲文件夹里面的输出根（含老的 output）。"""
        base = os.path.abspath(input_dir or getattr(self, "input_dir", "") or "")
        if not base:
            return []
        out = []
        base_key = os.path.normcase(base)
        for root in self.output_roots(base):
            try:
                path = os.path.abspath(root)
                if os.path.normcase(os.path.commonpath([base, path])) == base_key:
                    if path not in out:
                        out.append(path)
            except (ValueError, OSError):
                continue
        return out

    def apply_output_settings(self):
        """设置里换了输出位置：重新认一遍磁盘上的产物，再刷新列表。"""
        try:
            self.mark_existing_outputs()
            self._scan_output_library()
        except Exception:
            pass
        self._lossless_cache = {}
        self.refresh_view()

    # ================= 文件夹 / 扫描 =================
    def choose_folder(self):
        start = self.input_dir or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "选择歌曲文件夹", start)
        if path:
            self.set_input_dir(path, block=False)

    def set_input_dir(self, path, remember=True, scan=True, block=True):
        self.input_dir = os.path.abspath(path)
        name = os.path.basename(self.input_dir.rstrip("\\/")) or self.input_dir
        fm = self.folder_btn.fontMetrics()
        self.folder_btn.setText("▸ " + fm.elidedText(name, Qt.ElideMiddle, 264))
        self.folder_btn.setToolTip(self.input_dir)
        if remember:
            try:
                self.settings.setValue("ui/last_input", self.input_dir)
            except Exception:
                pass
        if scan:
            self.start_scan(block=block)

    def start_scan(self, block=True):
        """扫目录。block=True 时原地扫完（测试和手动重扫用），
        否则丢给后台线程 —— 启动时窗口先出来，列表再慢慢填。
        """
        if not self.input_dir or not os.path.isdir(self.input_dir):
            return
        self._scan_token += 1
        token = self._scan_token
        self.count_label.setText("正在扫描…")
        if block:
            self._scan_sync(token)
            return
        QApplication.processEvents()
        self.start_btn.setEnabled(False)
        self._stop_thread(self._scan_worker, 300)
        worker = ScanWorker(self.input_dir, self.name_format,
                            self.cache_path("covers"), self,
                            exclude_dirs=self.scan_excludes())
        worker.progress.connect(
            lambda done, total, part, t=token: self._on_scan_progress(t, done, total, part))
        worker.finished_scan.connect(
            lambda tracks, ses, err, t=token: self._on_scan_done(t, tracks, ses, err))
        self._scan_worker = worker
        worker.start()

    def _scan_sync(self, token):
        cover_dir = self.cache_path("covers")
        session = getattr(self, "session", None)
        try:
            if session is not None and not session.is_alive():
                session = None
        except Exception:
            session = None
        if session is None:
            try:
                import session as qsession
                session = qsession.QQMusicSession(qsession.default_hook_path())
                if not session.attach():
                    session = None
            except Exception:
                session = None
        try:
            tracks = scanner.scan(self.input_dir, session=session, cover_dir=cover_dir,
                                  name_format=self.name_format,
                                  exclude_dirs=self.scan_excludes())
        except Exception as e:
            self._finish_scan(token, [], session, str(e) or "扫描失败")
            return
        self._finish_scan(token, tracks, session, "")

    def _on_scan_progress(self, token, done, total, part):
        if token != self._scan_token:
            return
        self.count_label.setText("正在扫描… %d / %d" % (done, total))
        if not part:
            return
        # 扫描线程飞快，信号会排一长队；主线程按时间节流，别让列表一直重建
        now = time.perf_counter()
        if done < total and now - getattr(self, "_last_scan_paint", 0.0) < 0.15:
            return
        self._last_scan_paint = now
        self.tracks = list(part)
        self.refresh_view(rebuild_side=False)
        self.count_label.setText("正在扫描… %d / %d" % (done, total))

    def _on_scan_done(self, token, tracks, session, err):
        if token != self._scan_token:
            return
        self._scan_worker = None
        self._finish_scan(token, tracks, session, err)

    def _finish_scan(self, token, tracks, session, err):
        """扫描收尾：结果的落库、封面、勾选、刷新都在主线程做。"""
        if token != self._scan_token:
            return
        if err:
            self.count_label.setText("扫描失败：%s" % err)
            tracks = tracks or []
        if session is not None and getattr(session, "connected", False):
            # 留着这个会话：转码和播放解密都直接复用，省一次注入
            self._scan_session = session
            self.set_conn_state(True, "已连接 QQ 音乐")
            self.session = session
        self.tracks = tracks
        self._removed_sources = set()   # 重新扫描后以磁盘为准，旧的删除记录作废
        self._suppressed_stems = set()
        self.invalidate_lossless()      # 换了目录，缓存里的「有没有无损」全部作废
        self.mark_existing_outputs()
        self._scan_output_library()
        for t in tracks:
            if not t.cover_path:
                cached = self.lookup_cover(t)
                if cached:
                    t.cover_path = cached
        # 磁盘上已经下载过的封面直接挂上，首屏和成品行都不用等联网
        self.fill_cached_covers()
        self.checked = {t.path for t in tracks if t.status != "failed"}
        self.set_status_visible(False)
        self.refresh_view()
        if getattr(self, "_runner", None) is None:
            self.start_btn.setEnabled(True)
        QTimer.singleShot(200, self.load_covers_online)

    def lookup_cover(self, track):
        """看缓存里有没有这张封面（之前下过就不重复请求）。"""
        try:
            hit = self._lyric_cache.get(track.name)
            if hit and hit.get("cover"):
                return hit["cover"]
            return ""
        except Exception:
            return ""

    def mark_existing_outputs(self):
        """之前已经转好的 MP3、已经解密出来的无损文件，都直接认出来。

        输出位置可能是自定义的固定目录，也可能还留在老版本用的 `歌曲目录/output`，
        两个根都认（当前根优先），换过位置也不至于让已转好的文件突然消失。
        """
        self._lossless_names = set()
        if not self.input_dir:
            return
        roots = self.output_roots()
        for root in roots:
            for sub in ("flac", "ogg"):
                sub_dir = os.path.join(root, sub)
                if os.path.isdir(sub_dir):
                    try:
                        self._lossless_names.update(os.listdir(sub_dir))
                    except OSError:
                        pass
        mp3_dirs = [os.path.join(root, "mp3") for root in roots]
        mp3_dirs = [d for d in mp3_dirs if os.path.isdir(d)]
        if not mp3_dirs:
            return
        for track in self.tracks:
            stem = Path(track.path).stem
            mp3 = ""
            for folder in mp3_dirs:
                candidate = os.path.join(folder, stem + ".mp3")
                if os.path.exists(candidate):
                    mp3 = candidate
                    break
            if mp3:
                track.output = mp3
                try:
                    track.output_size = os.path.getsize(mp3)
                except OSError:
                    track.output_size = 0
                if not track.duration:
                    track.duration = metainfo.mp3_duration(mp3)
                if track.status in ("pending", "ready"):
                    track.status = "done"
                    if not track.message:
                        track.message = "已完成"

    def _scan_output_library(self):
        """把 output 里「只剩成品、源文件已经不在」的明文也当成歌曲列出来。

        以前 output 整个目录被扫描排除，源文件一删（或换过曲库目录），
        列表里就只剩加密壳：明明 300 首 mp3 还躺在硬盘上，重启后却看不见。
        这里只补没有同名源的成品；有源的仍挂在源行上（mark_existing_outputs），
        同一首歌不会出现两遍。同一首歌若 flac/ogg/mp3 都在，仍然只占一行：
        主路径按 flac > ogg > mp3 取，其余格式记在 plain_variants 里，
        由「格式」列一起亮出来 —— 否则转好的 MP3 全被同名 FLAC 压住，
        用户会以为 mp3 根本没被扫到。
        """
        self._output_tracks = []
        if not self.input_dir:
            return
        seen = {scanner.base_stem(Path(t.path).stem) for t in self.tracks}
        # 本次会话里刚删掉加密源的歌，成品也别立刻冒出来冒充「还在」
        # （下次重新扫描会清空 _removed_sources，成品自然会回来）
        seen.update(scanner.base_stem(Path(p).stem) for p in self._removed_sources)
        seen.update(self._suppressed_stems)
        rank = {"flac": 0, "ogg": 1, "mp3": 2}
        found = {}      # key -> {kind: full}
        for root in self.output_roots():
            for kind in ("flac", "ogg", "mp3"):
                folder = os.path.join(root, kind)
                if not os.path.isdir(folder):
                    continue
                try:
                    names = os.listdir(folder)
                except OSError:
                    continue
                for name in names:
                    ext = os.path.splitext(name)[1].lower()
                    if ext != "." + kind or name.startswith("."):
                        continue
                    key = scanner.base_stem(os.path.splitext(name)[0])
                    if key in seen:
                        continue
                    found.setdefault(key, {})[kind] = os.path.join(folder, name)
        for key, variants in found.items():
            kind = min(variants, key=lambda k: rank.get(k, 9))
            full = variants[kind]
            track = scanner.Track(full,
                                  name_format=getattr(self, "name_format", "title_artist"))
            track.kind = kind
            track.plain_ext = "." + kind
            track.ext = "." + kind
            track.plain_variants = dict(variants)
            track.is_plain = True       # 本地明文，可直接播放；加密分类会自动排除
            if "mp3" in variants:
                # 让 has_mp3 / 格式筛选认得出这一行也带 MP3
                track.output = variants["mp3"]
            try:
                track.size = os.path.getsize(full)
            except OSError:
                track.size = 0
            # 不传封面缓存目录：几百首没必要为了列表缩略图重新落盘
            scanner.fill_plain_meta(track, "")
            track.message = "输出文件，可直接播放"
            self._output_tracks.append(track)

    def set_conn_state(self, ok, text=""):
        """顶栏连接胶囊。"""
        if hasattr(self, "conn_pill"):
            body = text or ("已连接 QQ 音乐" if ok else "未连接")
            self.conn_pill.setText(("● " if ok else "○ ") + body)
            self.conn_pill.setProperty("ok", "true" if ok else "false")
            style = self.conn_pill.style()
            style.unpolish(self.conn_pill)
            style.polish(self.conn_pill)

    def fill_cached_covers(self):
        """磁盘上已经下载过的封面直接挂到行上：不联网，几百首也就几十毫秒。

        以前列表封面只走两条路：QQ 客户端的图片缓存（`fill_local_covers`）
        和后台逐首联网 `load_for`。前者对本地曲库大多没有，后者串行太慢，
        所以列表里大半行一直空着 —— 而播放条/沉浸页用的是播放时当场拿到的
        `info["cover"]`，所以那边能显示。这里把 `缓存目录/cover` 里现成的
        封面按「歌名 - 歌手」直接对上，先让列表亮起来。
        """
        try:
            import lyrics as lyric_mod
            store = lyric_mod.LyricStore(lyric_mod.default_cache_dir())
        except Exception:
            return 0
        targets = list(self.tracks) + list(getattr(self, "_output_tracks", []))
        changed = 0
        for track in targets:
            if track.cover_path:
                continue
            path = None
            try:
                title, artist = lyric_mod.split_name(track.name)
                path = store.cover_path(title, artist)
                if not path and (track.title or track.artist):
                    path = store.cover_path(track.title, track.artist)
            except Exception:
                path = None
            if path:
                track.cover_path = path
                changed += 1
        if changed:
            self.view.viewport().update()
        return changed

    def fill_local_covers(self):
        """先用 QQ 音乐自己的图片缓存补封面（离线、只读，不写任何文件）。

        以前一次性跑 400 首、每首都要列一遍缓存目录，主线程要卡一秒多；
        现在拆成小批：每批 12 首、间隔 16ms，列表照常能滚，封面一张张补上来。
        """
        empty = [t for t in self.tracks if not t.cover_path]
        if not empty:
            return
        try:
            import coverart as cover_mod
        except Exception:
            return
        self._cover_mod = cover_mod
        self._cover_queue = empty[:400]
        if getattr(self, "_cover_timer", None) is None:
            self._cover_timer = QTimer(self)
            self._cover_timer.timeout.connect(self._cover_step)
        if not self._cover_timer.isActive():
            self._cover_timer.start(16)

    def _cover_step(self):
        queue = getattr(self, "_cover_queue", None) or []
        take, self._cover_queue = queue[:12], queue[12:]
        cover_mod = getattr(self, "_cover_mod", None)
        timer = getattr(self, "_cover_timer", None)
        if not take or cover_mod is None:
            if timer is not None:
                timer.stop()
            return
        changed = False
        for track in take:
            if track.cover_path:
                continue
            try:
                path = cover_mod.find_cover(track.artist, track.album)
            except Exception:
                path = ""
            if path:
                track.cover_path = path
                changed = True
        if changed:
            self.view.viewport().update()
        if not self._cover_queue and timer is not None:
            timer.stop()

    def load_covers_online(self):
        """后台把封面补齐：先吃磁盘缓存，剩下的联网找（4 路并发）。

        以前是单线程逐首 `load_for`，几百首要跑好几分钟，用户等一会儿也看不到
        几张；现在同名的歌只请求一次，结果广播给同一首歌的所有行。
        """
        self.fill_local_covers()
        self.fill_cached_covers()
        pending = [t for t in list(self.tracks) + list(getattr(self, "_output_tracks", []))
                   if not t.cover_path]
        if not pending or getattr(self, "_covers_loading", False):
            return
        groups = {}
        for track in pending:
            groups.setdefault(track.name, []).append(track)
        names = list(groups)
        self._covers_loading = True

        lock = threading.Lock()
        state = {"meta": False}

        def one(name):
            tracks = groups.get(name) or []
            if not tracks:
                return
            try:
                import lyrics as lyric_mod
                info = lyric_mod.load_cover(name, tracks[0].duration)
                cover = info.get("cover")
                cand = info.get("matched")
                new_title = getattr(cand, "title", "") if cand is not None else ""
                new_artist = getattr(cand, "artist", "") if cand is not None else ""
                for track in tracks:
                    if cover and not track.cover_path:
                        track.cover_path = cover
                        self.bridge.event.emit("cover", track)
                    # 文件名里的「谁 - 谁」谁是歌手分不清，联网匹配上了就以匹配结果为准
                    if new_title:
                        artist = new_artist or track.artist
                        if new_title != track.title or artist != track.artist:
                            track.title = new_title
                            track.artist = artist
                            with lock:
                                state["meta"] = True
            except Exception:
                return

        def work():
            from concurrent.futures import ThreadPoolExecutor
            try:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    list(pool.map(one, names))
            finally:
                self._covers_loading = False
                if state["meta"]:
                    self.bridge.event.emit("meta", None)

        threading.Thread(target=work, daemon=True).start()

    # ================= 过滤 / 排序 =================
    @staticmethod
    def has_mp3(track):
        """这首歌有没有已经转出来的 MP3。"""
        return bool(track.output) and track.output.lower().endswith(".mp3") \
            and os.path.isfile(track.output)

    def lossless_path(self, track):
        """解密保留下来的无损文件该在哪 —— 算不出来就返回空串。"""
        if track.is_out or not track.plain_ext:
            return ""
        try:
            stem = Path(track.path).stem
            name = stem + track.plain_ext
            roots = self.output_roots() or [os.path.join(self.input_dir or "", "output")]
            for root in roots:
                for folder in (os.path.join(root, "flac"), os.path.join(root, "ogg")):
                    candidate = os.path.join(folder, name)
                    if os.path.exists(candidate):
                        return candidate
            return os.path.join(roots[0], "flac", name)
        except (OSError, ValueError):
            return ""

    def has_flac(self, track):
        """解出来的无损文件还在不在 —— 直接看磁盘，不信 status。

        run() 里勾了「保留 FLAC」才会留下它，没勾的话解完就删，这一格自然不亮。
        """
        path = self.lossless_path(track)
        if not path:
            return False
        cache = getattr(self, "_lossless_cache", None)
        if cache is None:
            cache = self._lossless_cache = {}
        key = track.path
        if key in cache:
            return cache[key]
        ok = False
        try:
            ok = os.path.isfile(path)
        except (OSError, ValueError):
            ok = False
        cache[key] = ok
        return ok

    def format_files(self, track):
        """这首歌在磁盘上实际存在哪些文件：[(格式, 路径, 字节数)]。"""
        ext = (track.ext or track.path.rsplit(".", 1)[-1] or "").lower().lstrip(".")
        variants = getattr(track, "plain_variants", None)
        if variants:
            out = []
            for kind in ("flac", "ogg", "mp3"):
                path = variants.get(kind)
                if not path:
                    continue
                try:
                    size = os.path.getsize(path)
                except OSError:
                    size = 0
                out.append((kind, path, size))
            if out:
                return out
        if track.is_out:
            size = 0
            try:
                if os.path.isfile(track.path):
                    size = os.path.getsize(track.path)
            except OSError:
                size = 0
            return [(ext, track.path, size or (track.size or 0))]
        files = []
        size = 0
        try:
            if os.path.isfile(track.path):
                size = os.path.getsize(track.path)
        except OSError:
            size = 0
        files.append((ext, track.path, size or (track.size or 0)))
        lp = self.lossless_path(track)
        if lp and self.has_flac(track):
            inner = (os.path.splitext(lp)[1] or "").lstrip(".").lower()
            try:
                inner_size = os.path.getsize(lp)
            except OSError:
                inner_size = 0
            files.append((inner or "flac", lp, inner_size))
        if self.has_mp3(track):
            try:
                mp3_size = os.path.getsize(track.output)
            except OSError:
                mp3_size = track.output_size or 0
            files.append(("mp3", track.output, mp3_size))
        return files

    def context_file(self, track):
        """右键「在文件夹中显示」该跳到哪个文件。"""
        key = self.filter_kind
        if key in ("mflac", "mgg", "flac", "ogg", "mp3"):
            for ext, path, _size in self.format_files(track):
                if ext == key:
                    return path
        return track.path

    def invalidate_lossless(self, track=None):
        """删除 / 转换完成后让「有没有无损」的缓存跟着失效。"""
        cache = getattr(self, "_lossless_cache", None)
        if cache is None:
            return
        if track is None:
            cache.clear()
        else:
            cache.pop(track.path, None)

    def base_rows(self):
        """选择模式一行一个文件；非选择模式一行一首歌。"""
        if self.select_mode:
            return self.all_rows()
        return list(self.tracks) + list(self._output_tracks)

    def is_converted(self, track):
        """这首歌是不是已经解密/转好了（还没动的 mflac、mgg 不算）。"""
        if getattr(track, "is_plain", False):
            return True
        if bool(track.output) or track.status in ("done", "skipped"):
            return True
        # 只解密、没转 MP3 的情况：output/flac、output/ogg 里有文件也算处理过
        names = getattr(self, "_lossless_names", None)
        if names:
            stem = Path(track.path).stem
            return (stem + ".flac") in names or (stem + ".ogg") in names
        return False

    def refresh_view(self, rebuild_side=True):
        rows = self.base_rows()

        kind = self.filter_kind
        if kind == "mp3":
            if self.select_mode:
                rows = [t for t in rows if (t.is_out and t.out_kind == "mp3")
                        or (t.is_plain and not t.is_out and t.kind == "mp3")]
            else:
                rows = [t for t in rows if self.has_mp3(t)
                        or (t.is_plain and t.kind == "mp3")]
        elif kind == "enc":
            # 这一项回答「目录里有几首加密源文件」。解密不删源文件，所以转完也
            # 不该从这儿消失 —— 否则父项数字对不上 mflac + mgg 的和
            rows = [t for t in rows if not t.is_out and not t.is_plain]
        elif kind in ("mflac", "mgg"):
            # 容器分类回答「这堆文件是什么壳」，解没解密都算 —— 否则一解完
            # mgg 就从侧边栏消失，看着像文件丢了
            rows = [t for t in rows if not t.is_out and not t.is_plain
                    and t.path.lower().endswith("." + kind)]
        elif kind in ("flac", "ogg"):
            if self.select_mode:
                # 一行一个文件，这一栏只列真的躺在 output\flac 里的
                rows = [t for t in rows
                        if (t.is_out and t.out_kind == kind and t.kind == kind)
                        or (t.is_plain and not t.is_out and t.kind == kind)]
            else:
                # 只收已经转好的 —— 还躺在 mflac / mgg 里的歌归「未解密」
                # 成品行可能有多种格式（flac + mp3），按 plain_variants 也算命中
                rows = [t for t in rows if not t.is_out
                        and (t.kind == kind
                             or kind in getattr(t, "plain_variants", {}))
                        and self.is_converted(t)]
        if self.filter_status != "all":
            rows = [t for t in rows if self.status_bucket(t) == self.filter_status]
        if self.filter_artist:
            rows = [t for t in rows if (t.artist or "未知歌手") in self.filter_artist]
        if self.search_text:
            q = self.search_text.lower()
            rows = [t for t in rows if q in (t.title or "").lower()
                    or q in (t.artist or "").lower() or q in t.name.lower()]

        rows = self.sorted_rows(rows)
        self.rows = rows
        self.model.set_rows(rows)
        self.toolbar.set_active(self.sort_key)
        self.rebuild_chips()
        self.update_count()
        self.update_empty_hint()
        self._sync_convert_btn()
        self.fill_cached_covers()

    def lossless_row(self, track):
        """解密保留下来的无损文件，在选择模式里也单独占一行。"""
        path = self.lossless_path(track)
        if not path:
            return None
        row = self._out_rows.get(path)
        if row is None:
            row = scanner.Track(path)
            row.is_out = True
            self._out_rows[path] = row
        row.title = track.title
        row.artist = track.artist
        row.name = track.name
        row.kind = track.kind if track.kind in ("flac", "ogg") else "flac"
        row.out_kind = row.kind
        row.ext = track.plain_ext
        row.plain_ext = track.plain_ext
        row.duration = track.duration
        row.sample_rate = track.sample_rate
        row.channels = track.channels
        row.bits = track.bits
        row.cover_path = track.cover_path
        row.status = "done"
        row.message = "已完成"
        try:
            row.size = os.path.getsize(path)
        except OSError:
            row.size = 0
        return row

    def output_row(self, track):
        """把某首歌已生成的 MP3 变成独立的一行（一行 = 一个真实文件）。"""
        mp3 = track.output or ""
        row = self._out_rows.get(mp3)
        if row is None:
            row = scanner.Track(mp3)
            row.is_out = True
            self._out_rows[mp3] = row
        row.title = track.title
        row.artist = track.artist
        row.name = track.name
        row.kind = "mp3"
        row.out_kind = "mp3"
        row.ext = ".mp3"
        row.plain_ext = ".mp3"
        row.duration = track.duration
        row.sample_rate = track.sample_rate
        row.channels = track.channels
        row.bits = track.bits
        row.cover_path = track.cover_path
        row.status = "done"
        row.message = "已完成"
        try:
            row.size = os.path.getsize(mp3)
        except OSError:
            row.size = track.output_size or 0
        return row

    def all_rows(self):
        """一个真实文件一行：源文件、解密出的无损、已生成的 MP3 各占一行。"""
        rows = list(self.tracks) + list(self._output_tracks)
        for track in self.tracks:
            if self.has_flac(track):
                lossless = self.lossless_row(track)
                if lossless is not None:
                    rows.append(lossless)
            if (track.output or "").lower().endswith(".mp3") and os.path.isfile(track.output):
                rows.append(self.output_row(track))
        return rows

    def status_bucket(self, track):
        if getattr(track, "is_plain", False):
            return "done"
        if track.status in ("done", "skipped"):
            return "done"
        if track.status == "failed":
            return "failed"
        return "todo"

    def sorted_rows(self, rows):
        key = self.sort_key

        def sort_key(track):
            if key == "duration":
                return track.duration or 0
            if key == "size":
                return track.size or 0
            if key == "kind":
                return track.kind
            if key == "status":
                return STATUS_TEXT.get(track.status, "")
            return collate(track.title or track.name)

        return sorted(rows, key=sort_key, reverse=self.sort_desc)

    def set_sort(self, key):
        if key == self.sort_key:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_key = key
            self.sort_desc = False
        self.refresh_view()

    def on_search(self, text):
        self.search_text = (text or "").strip()
        self.refresh_view()

    def tracks_for_key(self, key):
        """侧边栏某个分类对应哪些行（随选择模式决定是否拆成单文件）。"""
        rows = self.base_rows()
        if key in ("all", "", "group"):
            return rows
        if key in ("enc", "mflac", "mgg", "flac", "ogg", "mp3"):
            key = "kind:" + key          # 胶囊行直接用裸 key，这里统一收口
        if key.startswith("kind:"):
            value = key.split(":", 1)[1]
            if value == "enc":
                return [t for t in rows if not t.is_out and not t.is_plain]
            if value == "mp3":
                if self.select_mode:
                    return [t for t in rows if (t.is_out and t.out_kind == "mp3")
                            or (t.is_plain and not t.is_out and t.kind == "mp3")]
                return [t for t in rows if self.has_mp3(t)
                        or (t.is_plain and t.kind == "mp3")]
            if value in ("mflac", "mgg"):
                # 和 refresh_view 保持一致：容器分类不看解密状态
                return [t for t in rows if not t.is_out and not t.is_plain
                        and t.path.lower().endswith("." + value)]
            if value in ("flac", "ogg"):
                if self.select_mode:
                    return [t for t in rows
                            if (t.is_out and t.out_kind == value and t.kind == value)
                            or (t.is_plain and not t.is_out and t.kind == value)]
                # 成品行可能是 flac + mp3 双格式，plain_variants 里有的也算命中
                return [t for t in rows if not t.is_out
                        and (t.kind == value
                             or value in getattr(t, "plain_variants", {}))
                        and self.is_converted(t)]
            return [t for t in rows if not t.is_out and t.kind == value]
        if key.startswith("status:"):
            value = key.split(":", 1)[1]
            return [t for t in rows if self.status_bucket(t) == value]
        if key.startswith("artist:"):
            value = key.split(":", 1)[1]
            return [t for t in rows if (t.artist or "未知歌手") == value]
        return []

    def _category_state(self, key, tracks=None):
        """分类的勾选态：0 全不选、1 全选、2 部分选。"""
        if tracks is None:
            tracks = self.tracks_for_key(key)
        if not tracks:
            return 0
        picked = sum(1 for t in tracks if t.path in self.checked)
        if picked == 0:
            return 0
        if picked == len(tracks):
            return 1
        return 2

    def _filter_label(self):
        names = sorted(self.filter_artist)
        if not names:
            return "筛选"
        if len(names) == 1:
            return "筛选 · %s" % names[0]
        return "筛选 · %d 位歌手" % len(names)

    def rebuild_chips(self):
        """刷新胶囊计数、当前选中态，以及选择模式下的整类勾选态。"""
        for key, chip in getattr(self, "chips", {}).items():
            if getattr(chip, "kind", "") == "sep":
                continue
            if key == "filter":
                chip.setText(self._filter_label())
                chip.setChecked(bool(self.filter_artist))
                chip.set_check_state(0)
                continue
            tracks = self.tracks_for_key(key)
            chip.set_count(len(tracks))
            chip.setChecked(self.filter_status == "all" and self.filter_kind == key)
            chip.set_check_state(self._category_state(key, tracks) if self.select_mode else 0)

    def on_chip_clicked(self, chip):
        """点胶囊换筛选条件：单选，一次只留一个。"""
        key = chip.key
        if key == "filter":
            self.open_filter_popup()
            return
        if self.filter_status != "all" or self.filter_artist:
            self.filter_status = "all"
            self.filter_artist = set()
        if key == "all":
            self.filter_kind = "all"
        else:
            self.filter_kind = key
        self.refresh_view(rebuild_side=False)

    def on_chip_check(self, key):
        """选择模式下点胶囊左侧的勾选框：整类勾上或整类取消。"""
        tracks = self.tracks_for_key(key)
        if not tracks:
            return
        if self._category_state(key) == 1:
            self.checked.difference_update(t.path for t in tracks)
        else:
            self.checked.update(t.path for t in tracks)
        for track in tracks:
            self.model.ping(track)
        self.rebuild_chips()
        self.update_select_bar()
        self.update_count()

    def open_filter_popup(self):
        counts = {}
        for t in self.all_rows():
            name = t.artist or "未知歌手"
            counts[name] = counts.get(name, 0) + 1
        names = sorted(counts, key=lambda x: (-counts[x], collate(x)))
        pop = getattr(self, "filter_popup", None)
        if pop is None:
            pop = FilterPopup(self)
            pop.applied.connect(self.apply_artist_filter)
            self.filter_popup = pop
        pop.load(names, counts, self.filter_artist)
        pop.popup_at(self.filter_chip)

    def apply_artist_filter(self, names):
        names = {n for n in (names or []) if n}
        if names == self.filter_artist:
            return
        self.filter_artist = names
        self.filter_kind = "all"
        self.filter_status = "all"
        self.refresh_view(rebuild_side=False)

    def toggle_select_all(self):
        visible = list(self.rows)
        if not visible:
            return
        all_checked = all(t.path in self.checked for t in visible)
        if all_checked:
            self.checked.difference_update(t.path for t in visible)
        else:
            self.checked.update(t.path for t in visible)
        self.all_btn.setText("取消全选" if not all_checked else "全选")
        self.update_select_bar()
        self.rebuild_chips()
        self.model.set_rows(self.rows)
        self.update_count()

    def _sync_side_checks(self):
        """列表里勾选后，胶囊上的整类勾选态要跟着变。"""
        if not self.select_mode:
            return
        self.rebuild_chips()

    def update_select_bar(self):
        """刷新「已选中 N 项」，并决定这条栏要不要露出来。"""
        n = sum(1 for t in self.all_rows() if t.path in self.checked)
        if hasattr(self, "sel_count"):
            self.sel_count.setText("已选中 %d 项" % n)
        if hasattr(self, "select_bar"):
            self.select_bar.setVisible(bool(self.select_mode))
        if hasattr(self, "del_btn"):
            self.del_btn.setEnabled(n > 0)

    def track_menu(self, track, global_pos):
        """行尾「⋯」和右键共用这一份菜单。"""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_StyledBackground, True)
        act_play = menu.addAction("播放")
        act_reveal = menu.addAction("在文件夹中显示")
        menu.addSeparator()
        act_remove = menu.addAction("从列表中移除")
        act_delete = menu.addAction("删除文件…")
        chosen = menu.exec(global_pos)
        if chosen is act_play:
            self.play_track(track)
        elif chosen is act_reveal:
            self.reveal_in_explorer(self.context_file(track))
        elif chosen is act_remove:
            self.remove_track_row(track)
        elif chosen is act_delete:
            self.delete_track_file(track)

    def reveal_in_explorer(self, path):
        path = path or ""
        if not path or not os.path.exists(path):
            self.notify("文件已经不在了")
            return
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path)])
        except OSError:
            self.notify("打不开文件夹")

    def remove_track_row(self, track):
        """只从列表里拿掉，不动磁盘上的文件。"""
        if getattr(track, "is_out", False):
            self._out_rows.pop(track.path, None)
            for src in self.tracks:
                if track.out_kind == "mp3" and src.output and \
                        os.path.normcase(src.output) == os.path.normcase(track.path):
                    src.output = ""
                    src.output_size = 0
                    src.message = ""
                    self.invalidate_lossless(src)
                    src.status = "done" if self.has_flac(src) else "ready"
                elif track.out_kind == "flac" and \
                        os.path.normcase(self.lossless_path(src) or "") == os.path.normcase(track.path):
                    self.invalidate_lossless(src)
                    src.status = "done" if self.has_mp3(src) else "ready"
        else:
            self.tracks = [t for t in self.tracks if t is not track]
            self._playlist_tracks = [t for t in self._playlist_tracks if t is not track]
            # output 里独立列出来的明文行不在 self.tracks 里，得单独摘掉
            self._output_tracks = [t for t in self._output_tracks if t is not track]
        self.checked.discard(track.path)
        self.refresh_view()
        self.update_select_bar()

    def delete_track_file(self, track):
        """单行删除：复用多选删除的确认与善后逻辑。"""
        saved = set(self.checked)
        self.checked = {track.path}
        try:
            self.delete_selected()
        finally:
            self.checked = saved

    def delete_selected(self):
        """删除勾选的项：一项对应一个文件，删的就是这个文件。"""
        targets = [t for t in self.all_rows() if t.path in self.checked]
        if not targets:
            self.info("没有选中", "先在列表里勾选要删除的歌。")
            return

        if not ask_dialog(
                self, "删除文件",
                "请确定删除选中的 %d 项，此操作会删除对应的文件。\n删除后无法恢复。" % len(targets),
                yes_text="删除", no_text="取消", default_yes=False, danger=True):
            return

        removed = set()
        gone = 0
        for track in targets:
            stem = Path(track.path).stem
            candidates = [track.path]
            # output 独立成品行可能是 flac/ogg/mp3 多格式，删就一起删干净，
            # 否则删掉的那行下次刷新又从别的格式冒出来
            variants = getattr(track, "plain_variants", None)
            if variants and not track.is_out:
                candidates = [p for p in variants.values() if p]
            for path in candidates:
                try:
                    if path and os.path.isfile(path):
                        os.remove(path)
                        gone += 1
                except OSError:
                    logging.warning("删除失败：%s", path, exc_info=True)
            if track.is_out:
                handled = False
                for src in self.tracks:
                    if src.output and os.path.normcase(src.output) == os.path.normcase(track.path):
                        src.output = ""
                        src.output_size = 0
                        src.message = ""
                        # 只删了 MP3：解出来的无损还在就仍然算「解过了」，否则退回未解密
                        self.invalidate_lossless(src)
                        src.status = "done" if self.has_flac(src) else "ready"
                        handled = True
                if not handled and getattr(track, "out_kind", "") == "flac":
                    # 删的是解密出来的无损：MP3 还在就还算转好了
                    for src in self.tracks:
                        if os.path.normcase(self.lossless_path(src)) == os.path.normcase(track.path):
                            self.invalidate_lossless(src)
                            src.status = "done" if self.has_mp3(src) else "ready"
            else:
                removed.add(track.path)
                removed.update((getattr(track, "plain_variants", {}) or {}).values())
                for src in self.tracks:
                    if src is track:
                        src.output = ""
                        src.output_size = 0
            logging.info("已删除：%s", stem)

        self.tracks = [t for t in self.tracks if t.path not in removed]
        self.checked.difference_update(removed)
        # output 独立成品行删掉文件后也要从列表消失，不然点播放是个坏链接
        self._output_tracks = [t for t in self._output_tracks
                               if t.path not in removed]
        for track in targets:
            self.checked.discard(track.path)
        self._playlist_tracks = [t for t in self._playlist_tracks if t.path not in removed]
        self._out_rows = {k: v for k, v in self._out_rows.items()
                          if os.path.isfile(k)}
        self.refresh_view()
        self.update_select_bar()
        logging.info("删除完成：%d 首，共移除 %d 个文件", len(targets), gone)

    def set_select_mode(self, on):
        was_on = self.select_mode
        self.select_mode = bool(on)
        if self.select_mode and not was_on:
            self.checked.clear()           # 每次进来都从零开始勾，不继承上一轮的残留
        if hasattr(self, "select_btn") and self.select_btn.isChecked() != self.select_mode:
            self.select_btn.blockSignals(True)
            self.select_btn.setChecked(self.select_mode)
            self.select_btn.blockSignals(False)
        if hasattr(self, "all_btn"):
            self.all_btn.setVisible(self.select_mode)
            self.all_btn.setText("全选")
        if not self.select_mode:
            self._tree_syncing = True
        self.toolbar.set_select_mode(self.select_mode)
        for chip in getattr(self, "chips", {}).values():
            chip.set_select_mode(self.select_mode)
        self.refresh_view()
        self.update_select_bar()

    def set_status_visible(self, on):
        self.show_status = bool(on)
        if hasattr(self, "header"):
            self.toolbar.set_status_visible(self.show_status)
        self.view.viewport().update()


    def check_connection(self):
        """定时确认连接：既发现 QQ 音乐被杀，也发现它刚被打开。"""
        sess = getattr(self, "session", None)
        if sess is None:
            self._try_attach()
            return
        try:
            alive = sess.is_alive()
        except Exception:
            alive = False
        if alive and sess.connected:
            self.set_conn_state(True, "已连接 QQ 音乐")
            return
        self.set_conn_state(False, "未连接")
        # 会话不可用（进程没了，或通道断了）：直接丢掉，下一轮自己重连
        try:
            sess.detach()
        except Exception:
            pass
        if getattr(self, "_scan_session", None) is sess:
            self._scan_session = None
        self.session = None

    def _try_attach(self):
        """没有会话时，发现 QQ 音乐就自己连上去（先开本程序、后开 QQ 音乐也能连上）。"""
        if getattr(self, "_attach_thread", None) is not None:
            return
        if getattr(self, "_runner_thread", None) is not None:
            return  # 正在转换，连接由 Runner 自己管，别抢
        if getattr(self, "_scan_worker", None) is not None:
            return  # 正在扫描，连接由 ScanWorker 自己管，别抢
        if time.time() < getattr(self, "_attach_next_try", 0):
            return  # 刚失败过，退避几秒再试
        try:
            import session as qsession
            running = qsession.qqmusic_running()
        except Exception:
            running = False
        if not running:
            self.set_conn_state(False, "未连接")
            return
        self.set_conn_state(False, "正在连接…")
        thread = AttachThread(self)
        thread.result.connect(self.on_attach_result)
        thread.finished.connect(self._on_attach_finished)
        self._attach_thread = thread
        thread.start()

    def _on_attach_finished(self):
        if self.sender() is self._attach_thread:
            self._attach_thread = None

    def on_attach_result(self, session, message):
        """AttachThread 的结果回到主线程。"""
        if session is None:
            self._attach_next_try = time.time() + 8
            logging.info("自动连接 QQ音乐失败：%s", message or "未知原因")
            self.set_conn_state(False, "未连接")
            return
        self._attach_next_try = 0
        self.session = session
        self._scan_session = session
        self.set_conn_state(True, "已连接 QQ 音乐")
        logging.info("已自动连接到 QQ音乐")
        # 扫描线程自己就是注入的那一方：它还在扫就等它扫完，别在主线程再同步重扫一遍
        if self._scan_worker is not None:
            return
        # 扫描时还没连上时，时长/格式是空的 —— 连上后在后台补一次（不冻界面）；
        # 只有「未连接」留下的 pending 才算，ready 的已经读过元数据了
        if self.input_dir and self.tracks and self._runner_thread is None:
            if any(t.status == "pending" for t in self.tracks):
                QTimer.singleShot(0, lambda: self.start_scan(block=False))

    def open_github(self):
        QDesktopServices.openUrl(QUrl(GITHUB_URL))

    def _local_help_path(self):
        """找程序自带的使用说明.html：打包后在 _internal 或 exe 同级，源码运行在项目目录。"""
        roots = []
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            roots.append(meipass)
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            roots.extend([os.path.join(exe_dir, "_internal"), exe_dir])
        roots.extend([os.path.dirname(os.path.abspath(__file__)), os.getcwd()])
        seen = set()
        for root in roots:
            if not root or root in seen:
                continue
            seen.add(root)
            path = os.path.join(root, "使用说明.html")
            if os.path.isfile(path):
                return path
        return ""

    def _has_network(self):
        """只判断有没有网：能建立 TCP 连接就算有（断网时两个都立刻失败）。"""
        for host in ("www.baidu.com", "zksbx.github.io"):
            try:
                socket.create_connection((host, 443), timeout=1.2).close()
                return True
            except OSError:
                continue
        return False

    def _open_local_help(self, anchor=""):
        path = self._local_help_path()
        if not path:
            self.notify("没找到本地的使用说明")
            return False
        url = QUrl.fromLocalFile(path)
        if anchor:
            url.setFragment(anchor)
        return QDesktopServices.openUrl(url)

    def open_support(self):
        """支持作者：打开本地「赞赏 + 作者的话」弹窗，不再跳官网。"""
        dlg = getattr(self, "_support_dlg", None)
        if dlg is None:
            dlg = SupportDialog(self)
            self._support_dlg = dlg
        else:
            if getattr(dlg, "_author_open", False):
                dlg._toggle_author()
            dlg.scroll.verticalScrollBar().setValue(0)
            dlg._apply_theme()
        self.polish_dialog(dlg)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def open_help(self):
        """使用帮助：有网打开官网帮助章节，断网打开程序自带的使用说明.html。"""
        if self._has_network():
            QDesktopServices.openUrl(QUrl(HELP_URL))
        else:
            self._open_local_help()

    def schedule_side_refresh(self):
        """转换进度推着分类计数走，先攒着；事件密的时候不重建整棵树。"""
        timer = getattr(self, "_side_refresh_timer", None)
        if timer is not None:
            timer.start()

    def flush_side_refresh(self):
        """只重建侧栏和计数，不动列表 —— 转换中重排列表会让人点到别的歌。"""
        timer = getattr(self, "_side_refresh_timer", None)
        if timer is not None:
            timer.stop()
        self.rebuild_chips()
        self.update_count()



    def update_count(self):
        shown = len(self.rows)
        self.count_label.setText("共 %d 首" % shown if self.tracks else "")

    def show_progress(self, text):
        """进度只喂任务面板：按钮只表示开始/停止，文字不再跟着进度跳。"""
        panel = getattr(self, "task_panel", None)
        if panel is None:
            return
        if text:
            panel.say(text)
        panel.setToolTip(text or "")

    def update_empty_hint(self):
        if not self.tracks:
            self.empty_hint.setText("选一个文件夹，这里会列出里面的歌曲")
            self.empty_hint.show()
        elif not self.rows:
            self.empty_hint.setText("没有符合筛选条件的歌曲")
            self.empty_hint.show()
        else:
            self.empty_hint.hide()
        self.empty_hint.setGeometry(self.view.viewport().rect().adjusted(0, 120, 0, 0))

    # ================= 勾选 =================
    def toggle_checked(self, track):
        if track.path in self.checked:
            self.checked.discard(track.path)
        else:
            self.checked.add(track.path)
        self.model.ping(track)
        self.update_count()
        self.update_select_bar()
        self._sync_side_checks()

    def show_track_info(self, track, path=None):
        self.now_title.setText(track.title or track.name)
        badge = getattr(self, "now_badge", None)
        if badge is not None:
            badge.set_track(track)
        if hasattr(self, "fmt_btn"):
            files = self.playable_files(track)
            if files:
                label = files[0][0]
                target = os.path.normcase(path or self.player.current_path() or "")
                if target:
                    for item_label, item_path in files:
                        if os.path.normcase(item_path) == target:
                            label = item_label
                            break
                self.fmt_btn.setText(label + " ▾")
                self.fmt_btn.setEnabled(len(files) > 1)
                self.fmt_btn.setToolTip("切换这首歌的播放格式" if len(files) > 1
                                        else "这首歌只有一种可播放格式")
            else:
                self.fmt_btn.setText("未转换")
                self.fmt_btn.setEnabled(False)
                self.fmt_btn.setToolTip("这首歌还没转出可播放的文件，转好才能播放")
        self.now_artist.setText(track.artist or "未知歌手")
        if track.cover_path and os.path.exists(track.cover_path):
            pix = cover_pixmap(track.cover_path, 46, self.devicePixelRatioF())
            if pix is not None:
                self.now_cover.setPixmap(pix)
        self._sync_mini_track(track)

    def eventFilter(self, obj, event):
        # 所有顶层窗口（主窗、弹窗、浮层）共用同一个圆角裁切
        if event.type() in (QEvent.Show, QEvent.Resize) and isinstance(obj, QWidget) and obj.isWindow():
            apply_round_window_mask(obj)
        # 透明顶层上的 QSS 根背景不会自己绘制：在子控件之前手动画圆角底。
        if event.type() == QEvent.Paint and isinstance(obj, QWidget) and obj.isWindow():
            nm = obj.objectName()
            if nm in ROUND_SHEETS and obj.testAttribute(Qt.WA_TranslucentBackground):
                from _paper_v2 import paint_round_top
                paint_round_top(obj, bool(getattr(self, "is_dark", False)),
                                "dialog" if nm in ROUND_SHEET_DIALOGS else "popup")
        # 无边框窗口：空白顶栏可拖动、双击最大化
        if obj is getattr(self, "topbar", None):
            et = event.type()
            if et == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
                self.toggle_max_restore()
                return True
            if et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._tb_press = event.globalPosition().toPoint()
                return False
            if et == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self._tb_press = None
                return False
            if et == QEvent.MouseMove and self._tb_press is not None and (event.buttons() & Qt.LeftButton):
                if (event.globalPosition().toPoint() - self._tb_press).manhattanLength() >= QApplication.startDragDistance():
                    self._tb_press = None
                    if self.isMaximized():
                        self.showNormal()
                    wh = self.windowHandle()
                    if wh is not None:
                        wh.startSystemMove()
                return True
        # 播放条上的小封面也能点开沉浸页
        if getattr(self, "now_cover", None) is obj \
                and event.type() == QEvent.MouseButtonRelease \
                and event.button() == Qt.LeftButton:
            self.lyric_btn.setChecked(True)
            return True
        if getattr(self, "list_wrap", None) is obj and event.type() == QEvent.Resize:
            if getattr(self, "lyric_panel", None) is not None and self.lyric_panel.isVisible():
                self.lyric_panel.setGeometry(self.lyric_rect())
        # 空格播放 / 暂停：装在 QApplication 上，焦点在列表里也能用；
        # 正在输入文字时不抢空格
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Space \
                and event.modifiers() == Qt.NoModifier and not event.isAutoRepeat():
            if QApplication.activeModalWidget() is None \
                    and QApplication.activeWindow() is self \
                    and not self._text_editing():
                self.player_toggle()
                return True
        return super().eventFilter(obj, event)

    # ================= 开始转换 =================
    # ---------- 转 mp3（OGG / FLAC 分类） ----------
    def _sync_convert_btn(self):
        """只有当前分类是 OGG / FLAC / MGG 且真有文件时，标题右侧才出现「转mp3」。"""
        btn = getattr(self, "conv_btn", None)
        if btn is None:
            return
        kind = self.filter_kind
        btn.setVisible(kind in ("ogg", "flac", "mgg")
                       and bool(self.tracks_for_key("kind:" + kind)))

    def _convert_candidates(self, kind):
        """当前分类里能转 MP3 的源文件：[(src, keep_src, track)]。"""
        rows = self.tracks_for_key("kind:" + kind)
        if self.select_mode:
            rows = [t for t in rows if t.path in self.checked]
        jobs = []
        seen = set()
        for track in rows:
            keep = True
            if track.is_out:
                src = track.path                      # output/flac、output/ogg 里的产物
                keep = False
            elif getattr(track, "is_plain", False):
                src = track.path                      # 本地原文件，永远保留
            else:
                src = self.lossless_path(track)       # 解密产物，按勾选决定留不留
                keep = False
            if not src or src in seen or not os.path.isfile(src):
                continue
            seen.add(src)
            jobs.append((src, keep, track))
        return jobs

    def on_convert_clicked(self):
        kind = self.filter_kind
        if kind not in ("ogg", "flac", "mgg"):
            return
        if self._conv_thread is not None and self._conv_thread.isRunning():
            self.notify("正在转换，等这一轮结束", 2200)
            return
        candidates = self._convert_candidates(kind)
        if not candidates:
            if self.select_mode:
                self.info("还没有勾选歌曲", "先在列表里勾选要转成 MP3 的歌。")
            else:
                self.info("没有可转换的文件", "当前分类里没有 %s 文件。" % kind.upper())
            return
        dlg = ConvertDialog(self, kind, len(candidates), self.current_bitrate(),
                            mp3_dir=os.path.join(self.output_root(), "mp3") if self.output_root() else "",
                            input_dir=self.input_dir or "",
                            embed_cover=self.cb_embed_cover.isChecked())
        if dlg.exec() != QDialog.Accepted:
            return
        # 弹窗里选的码率同步回主界面设置：不然下次再开弹窗又回到旧值，
        # 用户会以为“选了码率但没记住”。
        for value, rb in (("320k", self.rb_320), ("256k", self.rb_256),
                          ("192k", self.rb_192), ("128k", self.rb_128)):
            if value == dlg.bitrate:
                rb.setChecked(True)      # 触发 toggled → on_options_changed 落设置
                break
        mp3_dir = os.path.join(self.output_root(), "mp3") if self.output_root() else ""
        if not mp3_dir:
            self.info("没有输出位置", "先选一个歌曲文件夹，或者在设置里指定一个输出目录。")
            return
        try:
            os.makedirs(mp3_dir, exist_ok=True)
        except OSError as e:
            self.info("建不了输出目录", str(e))
            return
        jobs = []
        for src, keep, track in candidates:
            dst = os.path.join(mp3_dir, Path(src).stem + ".mp3")
            jobs.append((src, dst, keep or dlg.keep_source, track))
        self.set_status_visible(True)
        self.task_panel.begin(0)
        self.task_panel.set_convert(0, len(jobs))
        self.task_panel.say("正在转 MP3")
        self._conv_thread = ConvertWorker(jobs, dlg.bitrate, dlg.overwrite, self,
                                          embed_cover=dlg.embed_cover)
        self._conv_thread.tick.connect(self.on_convert_tick)
        self._conv_thread.all_done.connect(self.on_convert_finished)
        self._conv_thread.start()
        self.notify("开始转换 %d 个文件" % len(jobs), 2000)

    def on_convert_tick(self, done, total):
        self.task_panel.set_convert(done, total)

    def on_convert_finished(self, ok, skip, fail):
        self._conv_thread = None
        self.task_panel.finish(ok, fail, skip)
        self.invalidate_lossless()
        self.mark_existing_outputs()
        self._scan_output_library()
        self.refresh_view()
        bits = ["转好 %d 首" % ok]
        if skip:
            bits.append("跳过 %d 首" % skip)
        if fail:
            bits.append("失败 %d 首" % fail)
        self.notify("，".join(bits), 4000)
        self.hide_status_if_idle()

    def on_start_clicked(self):
        if self._runner_thread is not None and self._runner_thread.isRunning():
            self._runner.cancel()
            self.start_btn.setText("停止中…")
            self.start_btn.setEnabled(False)
            self.task_panel.say("正在停止…")
            return
        if self._scan_worker is not None and self._scan_worker.isRunning():
            self.notify("还在扫描文件夹，等列表出来再开始", 2200)
            return
        if not self.input_dir or not os.path.isdir(self.input_dir):
            self.choose_folder()
            if not self.input_dir:
                return
        # 明文音频也一起处理：转换任务会把它们按格式挪进 flac/ogg/mp3 目录
        pool = [t for t in self.rows if not t.is_out]
        targets = [t for t in pool if t.path in self.checked]
        if not targets:
            targets = pool
        if not targets:
            self.info("没有可转换的歌", "先选一个含有歌曲文件的文件夹。")
            return
        if self.select_mode:               # 开始转换就退回普通视图，别停在挑选状态
            self.set_select_mode(False)

        root = self.output_root()
        if not root:
            self.info("没有输出位置", "先选一个歌曲文件夹，或者在设置里指定一个输出目录。")
            return
        runner = main.Runner(
            self.input_dir,
            flac_dir=os.path.join(root, "flac"),
            mp3_dir=os.path.join(root, "mp3"),
            bitrate=self.current_bitrate(),
            session=getattr(self, "_scan_session", None),
            keep_flac=self.cb_keep_flac.isChecked(),
            no_mp3=self.cb_no_mp3.isChecked(),
            force=self.cb_force.isChecked(),
            embed_cover=self.cb_embed_cover.isChecked(),
            delete_encrypted=self.cb_delete_encrypted.isChecked(),
            on_event=self.emit_event,
        )
        self._runner = runner
        self._runner_thread = RunnerThread(runner, targets, self)
        self._runner_thread.done.connect(self.on_run_finished)
        self._runner_thread.start()

        self.start_btn.setText("停止")
        self.start_btn.setEnabled(True)
        self.opt_btn.setEnabled(False)
        self.set_status_visible(True)

        self._run_total = len(targets)
        self._run_done = 0
        self.task_panel.begin(self._run_total)
        self._run_summary_seen = False

    def emit_event(self, kind, payload):
        self.bridge.event.emit(kind, payload)

    def on_runner_event(self, kind, payload):
        if kind == "log":
            text = payload.get("message") if isinstance(payload, dict) else str(payload)
            if text:
                logging.info(str(text))
            return
        if kind == "conn":
            ok = bool(payload.get("ok"))
            self.conn_pill.setText("已连接 QQ 音乐" if ok else "未连接")
            self.conn_pill.setProperty("ok", "true" if ok else "false")
            self.conn_pill.style().unpolish(self.conn_pill)
            self.conn_pill.style().polish(self.conn_pill)
        elif kind == "items":
            self.tracks = payload
            self.invalidate_lossless()
            self.mark_existing_outputs()
            self._scan_output_library()
            self.refresh_view()
        elif kind == "item":
            track = payload.get("track")
            state = payload.get("state")
            if track is not None:
                if state == "done":
                    track.status = "done"
                elif state == "fail":
                    track.status = "failed"
                    logging.warning("转换失败：%s —— %s", track.name, payload.get("message") or "")
                elif state == "skip":
                    track.status = "skipped"
                else:
                    track.status = "working"
                if state in ("done", "fail", "skip"):
                    self._run_done += 1
                if payload.get("message"):
                    track.message = payload["message"]
                if payload.get("moved_to"):
                    self._moved_plain.add(track.path)
                if state == "done":
                    mp3 = os.path.join(self.output_root() or
                                       os.path.join(self.input_dir or "", "output"),
                                       "mp3", Path(track.path).stem + ".mp3")
                    if not os.path.exists(mp3):
                        # 只解密模式：输出就是解出来的 FLAC / OGG
                        plain = self.lossless_path(track)
                        if plain and os.path.exists(plain):
                            mp3 = plain
                    if os.path.exists(mp3):
                        track.output = mp3
                        try:
                            track.output_size = os.path.getsize(mp3)
                        except OSError:
                            track.output_size = 0
                        if not track.duration and mp3.lower().endswith(".mp3"):
                            track.duration = metainfo.mp3_duration(mp3)
                self.model.ping(track)
                if payload.get("removed"):
                    self._removed_sources.add(track.path)
                self.update_count()
                self.invalidate_lossless(track)   # 刚解出来的无损可能刚落到磁盘上
                if state in ("done", "fail", "skip"):
                    self.schedule_side_refresh()
        elif kind == "progress":
            self.update_progress(payload)
        elif kind == "log":
            msg = payload.get("message", "")
            if msg:
                self.show_progress(msg)
        elif kind == "summary":
            self.on_summary(payload)
        elif kind == "cover":
            self.model.ping(payload)
        elif kind == "meta":
            self.refresh_view()
        elif kind == "lyric":
            # 歌词后台线程回来的结果：第一次播放（缓存未命中）就靠这里应用，
            # 否则要等下一次双击命中缓存才显示
            if isinstance(payload, tuple) and len(payload) == 2:
                track, info = payload
                if track is self._current_track:
                    self.apply_lyrics(track, info)

    def update_progress(self, payload):
        phase = payload.get("phase", "")
        done = payload.get("done", 0)
        total = payload.get("total", 0)
        if total:
            self.show_progress("%s %d/%d" % (phase, done, total))
            if phase == "转码":
                self.task_panel.set_convert(done, total)
            else:
                self.task_panel.set_decrypt(done, total)

    def on_summary(self, summary):
        self.set_status_visible(False)
        self._apply_removed_sources()
        ok = summary.get("ok", 0)
        fail = summary.get("fail", 0)
        skip = summary.get("skip", 0)
        elapsed = summary.get("elapsed", 0)
        paused = bool(summary.get("paused"))
        reason = summary.get("pause_reason", "")
        if paused:
            self.show_progress("已暂停：成功 %d，跳过 %d，用时 %.1f 秒" % (ok, skip, elapsed))
        else:
            self.show_progress("完成：成功 %d，失败 %d，跳过 %d，用时 %.1f 秒" % (ok, fail, skip, elapsed))
        self.task_panel.finish(ok, fail, skip, elapsed)
        self.flush_side_refresh()      # 结算时把侧栏计数一次刷到位
        self.show_completion_dialog(ok, fail, skip, elapsed, paused=paused, reason=reason)
        self._notify_run_done(ok, fail, skip, elapsed, paused=paused)

    def on_run_finished(self):
        self.start_btn.setText("开始转换")
        self.start_btn.setEnabled(True)
        self.opt_btn.setEnabled(True)
        self._runner_thread = None
        self._apply_removed_sources()
        self.flush_side_refresh()      # 中途停止（没 summary）也要把计数补上
        if not getattr(self, "_run_summary_seen", False):
            self.task_panel.finish()       # 中途停止、没等到 summary：别让进度条一直挂着
        self.hide_status_if_idle()
        if self._moved_plain:
            # 明文已经挪进输出目录，输入列表和输出列表都要按磁盘重算一遍
            self._moved_plain.clear()
            self.refresh_library(manual=False)
        # 转换结束、手头空下来了，正好有下好的更新就提醒一次
        if self._update_ready_source:
            if self.isVisible():
                QTimer.singleShot(600, self._maybe_prompt_restart)
            else:
                self._update_prompt_pending = True

    def _apply_removed_sources(self):
        """本次跑动删掉了加密源：转换中不重排，结束后一次把行收掉。"""
        gone = self._removed_sources
        if not gone:
            return
        # 这些歌的成品行也先压住：删源后行要真的「收起」，
        # 不能下一轮刷新又从 output 里冒出来
        self._suppressed_stems.update(scanner.base_stem(Path(p).stem) for p in gone)
        self._removed_sources = set()
        before = len(self.tracks)
        self.tracks = [t for t in self.tracks if t.path not in gone]
        for path in gone:
            self.checked.discard(path)
        if len(self.tracks) == before:
            return
        self._out_rows = {}
        self.invalidate_lossless()
        self.refresh_view()
        self.flush_side_refresh()
        self._qrc_sync_after_run()

    def _qrc_sync_after_run(self):
        """逐字模式下，把这次处理成功的歌的逐字歌词补上。"""
        if getattr(self, "lyric_style", "line") != "karaoke" or not lyrics.AUTO_ONLINE:
            return
        done = [t for t in getattr(self, "tracks", []) if getattr(t, "status", "") == "done"]
        missing = [t for t in done if not qrc_lyric.has_saved(t.title, t.artist)]
        if missing:
            self.start_qrc_sync(missing)

    # ---------- 逐字歌词缓存 ----------
    def qrc_syncing(self):
        syncer = getattr(self, "_qrc_syncer", None)
        return syncer is not None and syncer.isRunning()

    def start_qrc_sync(self, tracks):
        if self.qrc_syncing():
            return False
        tracks = [t for t in tracks if not getattr(t, "is_plain", False)]
        if not tracks:
            return False
        syncer = QrcSyncer(tracks, retry=1, workers=2, parent=self)
        syncer.progressed.connect(self._on_qrc_progress)
        syncer.all_done.connect(self._on_qrc_done)
        self._qrc_syncer = syncer
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None and dlg.isVisible() and hasattr(dlg, "qrc_progress"):
            dlg.qrc_progress.setRange(0, len(tracks))
            dlg.qrc_progress.setValue(0)
            dlg.qrc_progress.show()
        syncer.start()
        return True

    def _on_qrc_progress(self, done, total, ok, skip, fail):
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None and dlg.isVisible() and hasattr(dlg, "qrc_progress"):
            dlg.qrc_progress.setMaximum(max(1, total))
            dlg.qrc_progress.setValue(done)
            dlg._refresh_qrc_label(done, total)

    def _on_qrc_done(self, ok, skip, fail):
        syncer = getattr(self, "_qrc_syncer", None)
        self._qrc_syncer = None
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None and dlg.isVisible() and hasattr(dlg, "qrc_progress"):
            dlg.qrc_progress.hide()
            dlg._refresh_qrc_label()
            if fail:
                dlg.qrc_tip.setText("有 %d 首没拿到，多半是名字对不上或接口暂时没有；可以再点一次重试。" % fail)
            else:
                dlg.qrc_tip.setText("全部完成：新增 %d 首，已有 %d 首。" % (ok, skip))
        if ok:
            panel = getattr(self, "lyric_panel", None)
            track = getattr(self, "_current_track", None)
            if panel is not None and track is not None:
                lines = qrc_lyric.qrc_for(getattr(track, "title", ""), getattr(track, "artist", ""),
                                          getattr(track, "duration", 0))
                if lines:
                    panel.set_qrc_lines(lines, None)
        if fail:
            logging.warning("逐字歌词失败 %d 首（前 5 个：%s）", fail,
                            getattr(syncer, "failed", [])[:5])

    def clear_qrc_cache(self):
        root = qrc_lyric.GLOBAL_DIR
        removed = 0
        if os.path.isdir(root):
            for name in os.listdir(root):
                if not name.lower().endswith(".qrc"):
                    continue
                try:
                    os.remove(os.path.join(root, name))
                    removed += 1
                except OSError:
                    continue
        qrc_lyric.forget_cache()
        return removed

    def hide_status_if_idle(self):
        """解密/转换都结束了就把状态列收起来，别一直占着位置。"""
        busy_run = self._runner_thread is not None and self._runner_thread.isRunning()
        busy_conv = getattr(self, "_conv_thread", None) is not None \
            and self._conv_thread.isRunning()
        if busy_run or busy_conv or not self.show_status:
            return
        self.set_status_visible(False)
        self.refresh_view()

    def show_completion_dialog(self, ok, fail, skip, elapsed, paused=False, reason=""):
        if ok == 0 and fail == 0 and not paused:
            return
        dlg = QDialog(self)
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground, True)
        dlg.setObjectName("doneDlg")     # 透明顶层要具名，QSS 和 eventFilter 才认得它
        dlg.setWindowTitle("任务已暂停" if paused else "处理完成")
        dlg.setMinimumWidth(420)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(dlg, "任务已暂停" if paused else "处理完成"))
        lay = QVBoxLayout()
        lay.setContentsMargins(22, 12, 22, 18)
        lay.setSpacing(10)
        outer.addLayout(lay, 1)

        if paused:
            title = QLabel("QQ音乐的内存用满了，这轮先停下")
        else:
            title = QLabel("全部搞定" if fail == 0 else "处理完成，有 %d 首没成功" % fail)
        font = title.font()
        font.setPointSizeF(12)
        font.setWeight(QFont.DemiBold)
        title.setFont(font)
        lay.addWidget(title)

        info = QLabel("成功 %d · 失败 %d · 跳过 %d · 用时 %.1f 秒" % (ok, fail, skip, elapsed))
        info.setObjectName("metaText")
        lay.addWidget(info)

        if paused:
            detail = QLabel(reason or "QQ音乐的内存用满了（32 位进程地址空间上限约 4GB）。")
            detail.setWordWrap(True)
            detail.setObjectName("drawerHint")
            lay.addWidget(detail)
            tips = QLabel("怎么办：\n"
                          "1. 完全退出 QQ 音乐（任务栏图标也右键退出）\n"
                          "2. 重新打开并登录，回到这里点「开始转换」\n"
                          "3. 已经转换好的文件会自动跳过，不会从头再来")
            tips.setWordWrap(True)
            tips.setObjectName("drawerHint")
            lay.addWidget(tips)
        elif fail:
            reasons = []
            for track in self.tracks:
                if track.status != "failed":
                    continue
                why = explain_exit_code(getattr(track, "message", "") or "")
                if why and why not in reasons:
                    reasons.append(why)
            if reasons:
                detail = QLabel("具体原因：\n" + "\n".join("· " + r for r in reasons[:3]))
                detail.setWordWrap(True)
                detail.setObjectName("drawerHint")
                lay.addWidget(detail)
            tips = QLabel("常见原因，按顺序排查：\n"
                          "1. 音质不支持 —— 只支持标准 / HQ / SQ，臻品音质、臻品母带、杜比全景声解不开\n"
                          "2. 没注入进去 —— 完全退出 QQ 音乐，重新打开并登录后再试\n"
                          "3. 被杀软拦了 —— 把程序所在文件夹加进信任区，压缩包先解压再用\n"
                          "4. 缺密钥（ekey） —— 提示「解密结果不是有效音频」时，"
                          "先把那首歌在 QQ 音乐里播放一遍，再完全退出并重新打开 QQ 音乐重试")
            tips.setWordWrap(True)
            tips.setObjectName("drawerHint")
            lay.addWidget(tips)

        row = QHBoxLayout()
        row.addStretch(1)
        if fail or paused:
            log_btn = QPushButton("打开日志文件")
            log_btn.setObjectName("secondaryBtn")
            log_btn.clicked.connect(lambda: self.open_path(log_path()))
            row.addWidget(log_btn)
        open_btn = QPushButton("打开输出目录")
        open_btn.setObjectName("secondaryBtn")
        open_btn.clicked.connect(
            lambda: self.open_path(self.output_root() or os.path.join(self.input_dir or "", "output")))
        row.addWidget(open_btn)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("primaryBtn")
        close_btn.clicked.connect(dlg.accept)
        row.addWidget(close_btn)
        lay.addLayout(row)
        dlg.exec()

    def open_path(self, path):
        if path and os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ================= 播放 =================
    def play_track(self, track):
        """双击一首歌：能播就播它，不能播就只提示，绝不顺手播别的歌。"""
        files = self.playable_files(track)
        if not files:
            self.notify("这个使不得 请转换后再试")
            return
        # 列表停在某个具体格式上时，优先播这个格式（双击 FLAC 行就放 FLAC）
        prefer = self.filter_kind.upper() if self.filter_kind in ("mp3", "flac", "ogg") else ""
        pick = files[0][1]
        if prefer:
            for label, path in files:
                if label == prefer:
                    pick = path
                    break
        self._current_track = track
        self.show_track_info(track, pick)
        pairs = []
        for item in self.rows:
            item_files = self.playable_files(item)
            if not item_files:
                continue
            choice = item_files[0][1]
            if item is track and prefer:
                for label, path in item_files:
                    if label == prefer:
                        choice = path
                        break
            pairs.append((item, choice))
        if not pairs:
            pairs = [(track, pick)]
        self._playlist_tracks = [p[0] for p in pairs]
        paths = [p[1] for p in pairs]
        self.player.set_playlist(paths)
        try:
            idx = paths.index(pick)
        except ValueError:
            idx = 0
        self.player.play_index(idx)
        self.request_lyrics(track, paths[idx])

    def on_player_track(self, index):
        """上一首 / 下一首 / 自动连播都要把封面、歌名、歌词一起换掉。"""
        tracks = getattr(self, "_playlist_tracks", [])
        track = tracks[index] if 0 <= index < len(tracks) else None
        if track is None:
            return
        self._current_track = track
        self.show_track_info(track, self.player.current_path())
        self.request_lyrics(track, self.player.current_path())
        row = self.model.row_of(track)
        if row >= 0:
            self.view.setCurrentIndex(self.model.index(row, 0))

    def playable_files(self, track):
        """这首歌真正能播的文件：MP3、以及保留下来的 FLAC。加密源文件不算。"""
        files = []
        if track is None:
            return files
        variants = getattr(track, "plain_variants", None)
        if variants:
            for kind in ("flac", "ogg", "mp3"):
                path = variants.get(kind)
                if path and os.path.isfile(path):
                    files.append((kind.upper(), path))
            return files
        if track.is_out:
            # 选择模式下每个输出文件自己就是一行，它的 path 就是那个文件
            lower = track.path.lower()
            if lower.endswith(".mp3") and os.path.isfile(track.path):
                files.append(("MP3", track.path))
            elif lower.endswith(".flac") and os.path.isfile(track.path):
                files.append(("FLAC", track.path))
            elif lower.endswith(".ogg") and os.path.isfile(track.path):
                files.append(("OGG", track.path))
            return files
        if self.has_mp3(track):
            files.append(("MP3", track.output))
        lp = self.lossless_path(track)
        if lp and os.path.isfile(lp):
            ext = (os.path.splitext(lp)[1] or "").lstrip(".").lower()
            files.append((ext.upper() or "FLAC", lp))
        if getattr(track, "is_plain", False) and os.path.isfile(track.path):
            ext = (track.ext or "").lstrip(".").lower()
            files.insert(0, (ext.upper() or "AUDIO", track.path))
        # 去重时被合并掉的明文副本：源文件还在就也列出来，用户想听哪版都行
        for alt in getattr(track, "alts", []):
            if not alt or not os.path.isfile(alt):
                continue
            if any(alt == p for _label, p in files):
                continue
            ext = (os.path.splitext(alt)[1] or "").lstrip(".").lower()
            files.append((ext.upper() or "AUDIO", alt))
        return self._unique_playable_files(files)

    def _unique_playable_files(self, files):
        """同一种格式只留一个来源。

        明文副本、保留下来的无损输出以及 alts 可能指向同一格式的不同文件；
        菜单是「播放格式」而不是文件清单，所以按扩展名标签合并。若当前
        正在播放的正好是被合并的那一个，优先保留它（菜单的勾选才还在），
        其余情况下保留自然顺序里的第一个来源。
        """
        try:
            current = os.path.normcase(os.path.abspath(self.player.current_path() or ""))
        except Exception:
            current = ""

        def norm(path):
            try:
                return os.path.normcase(os.path.abspath(path))
            except (TypeError, ValueError, OSError):
                return os.path.normcase(str(path or ""))

        picked = []
        pos = {}
        seen_paths = set()
        for label, path in files:
            np = norm(path)
            if not np or np in seen_paths:
                continue
            seen_paths.add(np)
            key = (label or "AUDIO").upper()
            idx = pos.get(key)
            if idx is None:
                pos[key] = len(picked)
                picked.append((label, path))
            elif current and np == current and norm(picked[idx][1]) != current:
                picked[idx] = (label, path)
        return picked

    def show_format_menu(self, global_pos=None):
        """只列出能播的格式，选一个换成播放源。"""
        track = self._current_track
        if track is None:
            self.info("没有在播放", "先在列表里双击一首歌。")
            return

        files = self.playable_files(track)
        if not files:
            self.info("没有可播放的文件", "这首歌还没有转出来的 MP3。")
            return
        if len(files) == 1:
            self.info("只有一种格式", "这首歌目前只有 %s 可以播放。\n"
                      "在「转换选项」里打开「保留解密后的 FLAC」，转完后就能在这里切换。" % files[0][0])
            return

        current = os.path.normcase(self.player.current_path() or "")
        menu = QMenu(self)
        for label, path in files:
            try:
                size = format_size(os.path.getsize(path))
            except OSError:
                size = ""
            act = menu.addAction(label + ("\u3000" + size if size else ""))
            if path and os.path.normcase(path) == current:
                act.setCheckable(True)
                act.setChecked(True)
            act.triggered.connect(lambda _=False, p=path: self.switch_play_format(p))
        if global_pos is None:
            global_pos = self.fmt_btn.mapToGlobal(self.fmt_btn.rect().bottomLeft())
        menu.exec(global_pos)

    def switch_play_format(self, path):
        """把当前曲目的播放源换成另一个真实文件。"""
        if not path:
            return
        if self.player.play_file(path):
            logging.info("切换播放源：%s", path)
            if self._current_track is not None:
                self.show_track_info(self._current_track, path)
            self.request_lyrics(self._current_track, path)

    def player_toggle(self):
        if self.player.is_playing():
            self.player.pause()
        else:
            if not self.player.playlist():
                if self.rows:
                    self.play_track(self.rows[0])
                return
            self.player.play()

    def player_prev(self):
        self.player.prev()

    def toggle_play_order(self):
        """顺序 / 随机 一键切换，状态写盘。"""
        try:
            shuffle = bool(self.player.toggle_shuffle())
        except AttributeError:
            shuffle = False
        self._sync_order_btn()
        try:
            self.settings.setValue("play/shuffle", "1" if shuffle else "0")
            self.settings.sync()
        except Exception:
            pass
        self.notify("随机播放" if shuffle else "顺序播放", 1400)

    def _sync_order_btn(self):
        btn = getattr(self, "order_btn", None)
        if btn is None:
            return
        try:
            shuffle = bool(self.player.shuffle())
        except AttributeError:
            shuffle = False
        btn.setText("随机" if shuffle else "顺序")
        btn.setToolTip("当前：%s（点一下切到%s）" % (
            "随机播放" if shuffle else "顺序播放",
            "顺序播放" if shuffle else "随机播放"))

    def player_next(self):
        self.player.next()

    def on_player_state(self, state):
        if hasattr(self, "play_btn"):
            self.play_btn.set_kind("pause" if state == "playing" else "play")
        panel = getattr(self, "lyric_panel", None)
        if panel is not None:
            panel.set_playing(state == "playing")
        if self._mini is not None and self._mini.isVisible():
            self._sync_mini_playback()

    def on_position(self, ms):
        if not self.seek.isSliderDown():
            duration = max(1, self.player.duration())
            self.seek.setValue(int(ms * 1000 / duration))
        self.time_cur.setText(format_time(ms / 1000.0))
        self.time_total.setText(format_time(self.player.duration() / 1000.0))
        self.lyric_panel.set_position(ms)
        self.lyric_strip.set_position(ms)
        if self._mini is not None and self._mini.isVisible():
            self._mini.set_playback(self.player.is_playing(), ms, self.player.duration())
            main, trans = self.lyric_panel.current_line()
            self._mini.set_lyrics(main or trans)

    def on_duration(self, _duration):
        self.on_position(self.player.position())

    def on_seek(self, value):
        duration = self.player.duration()
        if duration:
            self.player.seek(int(duration * value / 1000))

    def on_volume(self, value):
        if self.volume.value() != value:
            self.volume.blockSignals(True)
            self.volume.setValue(value)
            self.volume.blockSignals(False)
            self.update_volume_icon(value)

    def on_player_failed(self, message):
        self.now_artist.setText("播放失败：%s" % message)

    def on_player_finished(self):
        self.player_next()

    # ================= 歌词 =================
    def lyric_rect(self):
        central = self.centralWidget()
        return QRect(0, 0, central.width(), central.height())

    # ---------- 沉浸页：窗口标题栏跟着封面走 ----------
    @staticmethod
    def _caption_rgb(pix):
        if pix is None or pix.isNull():
            return None
        img = pix.scaled(1, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).toImage()
        col = QColor(img.pixel(0, 0))
        # 压到三成再掺一点蓝，白字才立得住，也不会脏成纯黑
        return (min(255, int(col.red() * 0.32) + 10),
                min(255, int(col.green() * 0.32) + 10),
                min(255, int(col.blue() * 0.32) + 12))

    def _apply_caption(self):
        if os.name != "nt":
            return
        rgb = self._caption_rgb(getattr(getattr(self, "lyric_panel", None), "cover", None))
        if rgb is None:
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi
            color = ctypes.c_uint32(rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), ctypes.sizeof(color))
            dark = ctypes.c_int(1)          # 标题文字转白
            dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        except Exception:
            pass

    @staticmethod
    def _system_dark_title():
        """系统本身是不是深色标题栏（决定退出沉浸页时还原成哪一档）"""
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
        except Exception:
            return False

    def _reset_caption(self):
        if os.name != "nt":
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi
            default = ctypes.c_uint32(0xFFFFFFFF)   # 交回系统默认配色
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(default), ctypes.sizeof(default))
            dark = ctypes.c_int(1 if self._system_dark_title() else 0)
            dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        except Exception:
            pass

    def toggle_lyrics(self, checked):
        if checked:
            self.lyric_panel.setGeometry(self.lyric_rect())
            self.lyric_panel.show()
            self.lyric_panel.raise_()
            QTimer.singleShot(0, lambda: self.lyric_panel.setGeometry(self.lyric_rect()))
            if self._current_track is not None:
                self.request_lyrics(self._current_track, self.player.current_path())
            self.lyric_strip.sync_visibility()
            QTimer.singleShot(0, self._apply_caption)
        else:
            self.lyric_panel.hide()
            self.lyric_strip.sync_visibility()
            self._reset_caption()

    def request_lyrics(self, track, audio_path=""):
        cached = self._lyric_cache.get(track.name)
        if cached:
            self.apply_lyrics(track, cached)
            return
        self.lyric_panel.set_track(track, track.cover_path)
        self.lyric_panel.update()
        self.lyric_strip.clear()

        def work():
            try:
                import lyrics as lyric_mod
                info = lyric_mod.load_for(track.name, track.duration)
            except Exception:
                info = {}
            self._lyric_cache[track.name] = info
            self.bridge.event.emit("lyric", (track, info))

        threading.Thread(target=work, daemon=True).start()

    def apply_lyrics(self, track, info):
        lines = []
        raw = info.get("lrc") or ""
        if raw:
            try:
                import lyrics as lyric_mod
                lines = lyric_mod.parse_lrc(raw)
            except Exception:
                lines = []
        cover = info.get("cover") or track.cover_path
        # 播放时当场拿到的封面也写回行上：列表不用等后台补图就有
        if info.get("cover") and not track.cover_path:
            track.cover_path = info["cover"]
            try:
                self.model.ping(track)
            except Exception:
                pass
        self.lyric_panel.set_track(track, cover)
        if info.get("qrc"):
            self.lyric_panel.set_qrc_lines(info.get("qrc"), info.get("trans"))
        else:
            self.lyric_panel.set_lyrics(lines, info.get("trans"))
        self.lyric_strip.set_lyrics(lines, info.get("trans"))
        if cover:
            pix = cover_pixmap(cover, 46, self.devicePixelRatioF())
            if pix is not None:
                self.now_cover.setPixmap(pix)

    # ================= 更新检查 =================
    def start_update_check(self, manual=False):
        self._manual_update = manual
        self.update_checker.check()

    def _settings_check_done(self, text=""):
        """设置页点过「检查更新」的话，把结果回给它（按钮复原 + 一行说明）。"""
        hook = getattr(self, "_settings_check_hook", None)
        self._settings_check_hook = None
        if hook is not None:
            try:
                hook(text)
            except Exception as exc:  # 回调出问题不能影响更新判断
                logging.warning("设置页更新回调失败: %s", exc)

    def on_update_found(self, version, url, notes):
        if parse_version(version) <= parse_version(VERSION):
            self._settings_check_done("已经是最新的 v%s" % VERSION)
            return
        self._settings_check_done("发现新版本 v%s，按弹窗提示就能更新" % version)
        self._update_version = version
        self._update_url = url or DOWNLOAD_URL
        self._update_notes = notes or ""

        dlg = QDialog(self)
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground, True)
        dlg.setWindowTitle("发现新版本")
        dlg.setObjectName("updateDlg")
        dlg.setMinimumWidth(470)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(dlg, "发现新版本"))
        lay = QVBoxLayout()
        lay.setContentsMargins(22, 12, 22, 18)
        lay.setSpacing(10)
        outer.addLayout(lay, 1)

        title = QLabel("发现新版本 v%s" % version)
        font = title.font()
        font.setPointSizeF(12.5)
        font.setWeight(QFont.DemiBold)
        title.setFont(font)
        lay.addWidget(title)

        sub = QLabel("当前 %s · 更新后配色、字号、转换选项都会保留" % VERSION)
        sub.setObjectName("metaText")
        lay.addWidget(sub)

        accent = PALETTE["dark" if self.is_dark else "light"]["accent"]
        body_html = md_to_html(notes)
        if body_html:
            body = QTextBrowser()
            body.setObjectName("updateNotes")
            body.setOpenExternalLinks(True)
            body.setFrameShape(QFrame.NoFrame)
            body.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            body.setFixedWidth(440)
            body.document().setDefaultFont(self.font())
            body.document().setDefaultStyleSheet(
                "p { margin: 4px 0; } h2, h3, h4 { margin: 8px 0 4px 0; font-weight: 600; }"
                "h2 { font-size: 11.6pt; } h3 { font-size: 10.8pt; } h4 { font-size: 10.2pt; }"
                "ul { margin: 2px 0 4px 18px; } li { margin: 1px 0; }"
                "code { background: rgba(128,128,128,0.16); }"
                "a { color: %s; }" % accent)
            body.setHtml(body_html)
            body.document().adjustSize()
            doc_h = int(body.document().size().height()) + 8
            body.setFixedHeight(max(80, min(300, doc_h)))
            lay.addWidget(body)

        hint = QLabel(
            '点「立即更新」后下载转在后台，不耽误继续听歌和转换；装好了会提示你重启。'
            '优先蓝奏云，不行再走 GitHub，也可以点「蓝奏云下载」手动安装。'
        )
        hint.setObjectName("metaText")
        hint.setTextFormat(Qt.RichText)
        hint.setOpenExternalLinks(True)
        hint.setWordWrap(True)
        hint.setMinimumWidth(420)
        lay.addWidget(hint)

        self._update_bar = QProgressBar()
        self._update_bar.setObjectName("updateBar")
        self._update_bar.setRange(0, 100)
        self._update_bar.setValue(0)
        self._update_bar.setTextVisible(False)
        self._update_bar.setFixedHeight(6)
        self._update_bar.setVisible(False)
        lay.addWidget(self._update_bar)

        self._update_status = QLabel("")
        self._update_status.setObjectName("metaText")
        self._update_status.setVisible(False)
        lay.addWidget(self._update_status)

        row = QHBoxLayout()
        row.addStretch(1)
        later = QPushButton("以后再说")
        later.setObjectName("secondaryBtn")
        later.clicked.connect(dlg.reject)
        row.addWidget(later)
        lanzou = QPushButton("蓝奏云下载")
        lanzou.setObjectName("secondaryBtn")
        lanzou.clicked.connect(self._open_lanzou)
        row.addWidget(lanzou)
        go = QPushButton("立即更新")
        go.setObjectName("primaryBtn")
        go.clicked.connect(self.start_self_update)
        row.addWidget(go)
        lay.addLayout(row)

        self._update_dlg = dlg
        self._update_later = later
        self._update_go = go
        if not can_self_update():
            # 源码跑的时候没法自己覆盖自己，把按钮退化成打开下载页
            go.setText("去下载")
            go.clicked.disconnect()
            go.clicked.connect(self._open_update_page)
        self.polish_dialog(dlg)
        dlg.exec()

    @staticmethod
    def _update_summary(notes, limit=6):
        """更新说明只留前几行正文，markdown 符号去掉。"""
        lines = []
        for line in (notes or "").splitlines():
            text = line.strip().lstrip("#").strip()
            text = text.lstrip("-*·").strip()
            if text:
                lines.append(text)
            if len(lines) >= limit:
                break
        return "\n".join(lines)

    def _open_update_page(self):
        webbrowser.open(self._update_url or DOWNLOAD_URL)
        if getattr(self, "_update_dlg", None) is not None:
            self._update_dlg.accept()

    def _open_lanzou(self):
        """备用下载：打开蓝奏云最新版目录（分享有密码时才复制提取码）。"""
        if not LANZOU_URL:
            return
        webbrowser.open(LANZOU_URL)
        if LANZOU_PWD:
            try:
                QApplication.clipboard().setText(LANZOU_PWD)
            except Exception:
                pass
            self.notify("已打开蓝奏云，提取码 %s 已复制" % LANZOU_PWD)
        else:
            self.notify("已打开蓝奏云下载页")

    def start_self_update(self):
        """点「立即更新」：更新包转到后台下载，窗口照常可用。

        下载进度显示在顶栏右侧的小胶囊上；下好后如果没在转换/搬运，
        弹窗提示重启，有任务就等收尾时再提示。
        """
        if not can_self_update():
            self._open_update_page()
            return
        if self._update_downloading:
            self.notify("更新包正在后台下载，可以继续用", 2400)
            return
        version = self._update_version
        zip_path = os.path.join(self.cache_path("update"), "TuneFree-%s.zip" % version)
        os.makedirs(os.path.dirname(zip_path), exist_ok=True)
        dlg = getattr(self, "_update_dlg", None)
        if dlg is not None:
            dlg.accept()                 # 关掉弹窗，别挡着人继续用
        self._update_downloading = True
        self._set_update_pill("更新下载中 0%")
        worker = UpdateDownloader(version, zip_path, self)
        worker.stage.connect(self._on_update_stage)
        worker.progress.connect(self._on_update_progress)
        worker.finished.connect(self._on_update_ready)
        self._update_worker = worker
        worker.start()
        self.notify("更新包已在后台下载，可以继续用", 2800)

    def _set_update_pill(self, text, ready=False):
        btn = getattr(self, "update_pill", None)
        if btn is None:
            return
        btn.setText(text)
        btn.setProperty("ready", "true" if ready else "false")
        try:
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        except Exception:
            pass
        btn.setVisible(bool(text))

    def on_update_pill_clicked(self):
        if self._update_downloading:
            self.notify("更新包正在后台下载，可以继续用", 2400)
            return
        if self._update_ready_source:
            if self._has_running_task():
                self.notify("等这次任务结束再重启更新", 2600)
            else:
                self._prompt_restart_update()
            return
        self.start_self_update()        # 失败态：点一下重试

    def _on_update_stage(self, text):
        if self._update_downloading and text:
            self._set_update_pill(text.replace("正在", "").replace("…", "").strip()[:18])

    def _on_update_progress(self, done, total):
        if not self._update_downloading:
            return
        if total > 0:
            self._set_update_pill("更新下载中 %d%%" % int(done * 100 / total))
        else:
            self._set_update_pill("更新下载中 %.1f MB" % (done / 1048576.0))

    def _update_ready_path(self):
        return os.path.join(self.cache_path("update"), "ready.json")

    def _write_update_ready(self, version, source):
        try:
            path = self._update_ready_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"version": version, "source": source, "time": time.time()},
                          fh, ensure_ascii=False)
        except Exception:
            logging.warning("写更新就绪标记失败", exc_info=True)

    def _read_update_ready(self):
        try:
            with open(self._update_ready_path(), "r", encoding="utf-8") as fh:
                info = json.load(fh)
        except Exception:
            return None
        if not isinstance(info, dict):
            return None
        source = info.get("source") or ""
        if not source or not os.path.isdir(source):
            return None
        return info

    def _check_ready_update(self):
        """上次已经下好的更新包：启动时直接把「重启更新」摆出来。"""
        info = self._read_update_ready()
        if not info:
            return
        self._update_ready_version = info.get("version") or ""
        self._update_ready_source = info.get("source") or ""
        self._set_update_pill("重启更新 v%s" % self._update_ready_version, ready=True)

    def _on_update_ready(self, ok, payload):
        self._update_downloading = False
        if not ok:
            self._update_ready_source = ""
            self._set_update_pill("更新失败，点这里重试")
            if self._bg_update_exit:
                QApplication.quit()
            else:
                self.notify("更新包下载失败：%s" % payload, 5000)
            return
        self._update_ready_source = payload
        self._update_ready_version = self._update_version
        self._write_update_ready(self._update_version, payload)
        self._set_update_pill("重启更新 v%s" % self._update_version, ready=True)
        try:
            prune_update_cache(self.cache_path("update"))
        except Exception:
            pass
        if self._bg_update_exit:
            # 用户下载中关掉了软件、选了后台完成：下好就退，下次启动提示
            QApplication.quit()
            return
        self.notify_system("TuneFree 更新已就绪",
                           "v%s 已下载完成，右上角点「重启更新」即可" % self._update_version)
        if self.isVisible():
            QTimer.singleShot(300, self._maybe_prompt_restart)
        else:
            # 缩在托盘里：等回到前台再提醒
            self._update_prompt_pending = True

    def _has_running_task(self):
        """转换 / 解密搬运还在跑：这时候弹重启提示会打断人家。"""
        runner = self._runner_thread
        if runner is not None and runner.isRunning():
            return True
        attach = getattr(self, "_attach_thread", None)
        if attach is not None and attach.isRunning():
            return True
        return False

    def _maybe_prompt_restart(self):
        """自动提醒：手头没任务就弹，有任务先记着，收尾时再弹。"""
        if not self._update_ready_source:
            return
        if self._has_running_task():
            self._update_prompt_pending = True
            return
        self._update_prompt_pending = False
        self._prompt_restart_update()

    def _prompt_restart_update(self):
        if not self._update_ready_source:
            return
        box = QMessageBox(self)
        box.setWindowTitle("更新已就绪")
        box.setText("TuneFree %s 已经下载好了。\n现在重启更新吗？"
                    % self._update_ready_version)
        box.setIcon(QMessageBox.Question)
        now_btn = box.addButton("立即重启更新", QMessageBox.AcceptRole)
        box.addButton("稍后", QMessageBox.RejectRole)
        box.setDefaultButton(now_btn)
        box.exec()
        if box.clickedButton() is now_btn:
            self._restart_for_update()

    def _restart_for_update(self):
        if not self._update_ready_source:
            return
        try:
            script = write_update_script(self._update_ready_source, str(app_dir()))
        except Exception as e:
            self.notify("写更新脚本失败：%s" % e, 5000)
            return
        self.save_settings()
        self._run_update_script(script)

    def _run_update_script(self, script):
        """把覆盖安装交给 bat，本进程退出让位。"""
        try:
            QProcess.startDetached("cmd.exe", ["/c", script])
        except Exception:
            try:
                os.startfile(script)
            except Exception:
                logging.warning("拉起更新脚本失败", exc_info=True)
                return
        try:
            self.player.stop()
        except Exception:
            pass
        QApplication.quit()

    def on_update_failed(self, reason):
        # 手动检查失败：设置页那行给原因就够了，再弹模态框会跟设置页抢焦点
        self._settings_check_done("检查失败：%s" % reason)
        if getattr(self, "_manual_update", False):
            self.notify("检查更新失败：%s" % reason, 4000)

    # ================= 收尾 =================
    def resizeEvent(self, event):
        super().resizeEvent(event)
        apply_round_window_mask(self)
        self._fit_topbar()
        if self.lyric_panel.isVisible():
            self.lyric_panel.setGeometry(self.lyric_rect())

    def moveEvent(self, event):
        super().moveEvent(event)

    def nativeEvent(self, eventType, message):
        # 无边框窗口也要能用鼠标拖边缘缩放（WM_NCHITTEST）
        try:
            if sys.platform.startswith("win") and eventType == b"windows_generic_MSG":
                import ctypes
                import ctypes.wintypes as wt
                msg = wt.MSG.from_address(int(message))
                if msg.message == 0x0084 and not self.isMaximized():
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    rc = wt.RECT()
                    ctypes.windll.user32.GetWindowRect(int(self.winId()), ctypes.byref(rc))
                    b = 6
                    left, right = x < rc.left + b, x >= rc.right - b
                    top, bottom = y < rc.top + b, y >= rc.bottom - b
                    if left or right or top or bottom:
                        code = 0
                        if top and left: code = 13
                        elif top and right: code = 14
                        elif bottom and left: code = 16
                        elif bottom and right: code = 17
                        elif left: code = 10
                        elif right: code = 11
                        elif top: code = 12
                        else: code = 15
                        return True, code
        except Exception:
            pass
        return super().nativeEvent(eventType, message)

    def showEvent(self, event):
        super().showEvent(event)
        apply_titlebar_theme(self, self.is_dark)
        apply_round_window_mask(self)
        # 下载好时用户不在窗口前（或正忙）：回到前台补一次提醒
        if self._update_ready_source and getattr(self, "_update_prompt_pending", False):
            QTimer.singleShot(400, self._maybe_prompt_restart)
        if not self._booted:
            self._booted = True
            pending = self._pending_input
            self._pending_input = ""
            if pending:
                QTimer.singleShot(0, lambda p=pending: self._boot_scan(p))

    def _boot_scan(self, path):
        """首次显示后补跑上次的目录；用户已经手动换过目录就不再重复。"""
        if self.tracks:
            return
        if self.input_dir and os.path.abspath(self.input_dir) != os.path.abspath(path):
            return
        self.set_input_dir(path, remember=False, block=False)

    def hideEvent(self, event):
        super().hideEvent(event)

    def closeEvent(self, event):
        tray_hides = (self.ui_tray and self._tray is not None
                      and self._tray.isVisible() and not self._really_quit)
        # 更新包还在后台下载、而这次真的要退出：问一句，默认「后台下载并退出」
        if self._update_downloading and not tray_hides:
            box = QMessageBox(self)
            box.setWindowTitle("更新还在下载")
            box.setText("TuneFree 正在后台下载更新包。")
            box.setInformativeText("现在退出的话，下载会在后台继续完成，"
                                   "下次启动软件时直接提示重启更新。")
            box.setIcon(QMessageBox.Question)
            exit_btn = box.addButton("后台下载并退出", QMessageBox.AcceptRole)
            box.addButton("继续下载，不退出", QMessageBox.RejectRole)
            box.setDefaultButton(exit_btn)
            box.exec()
            if box.clickedButton() is exit_btn:
                self._bg_update_exit = True
                QApplication.setQuitOnLastWindowClosed(False)
                self.hide()
            event.ignore()
            return
        # 托盘常驻：关窗口只是收起来，扫描/转换还在后台跑
        if tray_hides:
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.notify_system("TuneFree 还在后台",
                                   "点托盘图标回到主界面；右键托盘菜单可以真正退出。")
            return
        self._teardown_features()
        try:
            self.save_settings()
        except Exception:
            pass
        try:
            self.player.stop()
        except Exception:
            pass
        # 后台线程得先停干净：转码线程在等 ffmpeg，
        # 只 wait(1500) 等不到就会把进程吊在后台。
        self._shutdown_workers()
        super().closeEvent(event)
        if self._really_quit:
            self._quit_loop()

    def _shutdown_workers(self):
        """退出前把工作线程停干净，超时就掐掉。"""
        runner = getattr(self, "_runner", None)
        if runner is not None:
            try:
                runner.cancel()
            except Exception:
                pass
        self._stop_thread(getattr(self, "_scan_worker", None), 800)
        self._stop_thread(getattr(self, "_runner_thread", None), 1500)
        self._stop_thread(getattr(self, "_attach_thread", None), 1000)

    @staticmethod
    def _stop_thread(thread, timeout):
        """等线程自己退；等不到就 terminate，不能让它拖着进程。"""
        if thread is None:
            return
        try:
            if not thread.isRunning():
                return
            if thread.wait(timeout):
                return
            thread.terminate()
            thread.wait(800)
        except RuntimeError:
            pass

    def _quit_loop(self):
        """关窗口不一定能结束事件循环（托盘图标、子窗口），这里显式收尾。"""
        app = QApplication.instance()
        if app is None:
            return
        try:
            app.quit()
        except Exception:
            pass


class RunnerBridge(QObject):
    """把工作线程里的事件转成 Qt 信号（跨线程自动排队）。"""

    event = Signal(str, object)


class ScanWorker(QThread):
    """后台扫描：不碰界面，进度和结果都靠信号回主线程。

    以前扫描卡在 show() 之前，歌一多就要干等好几秒窗口才出来；
    现在窗口先显示，列表按每 20 首一批慢慢填。
    """

    progress = Signal(int, int, object)          # 已完成, 总数, 已扫到的 track
    finished_scan = Signal(object, object, str)  # tracks, session, 错误信息

    MIN_INTERVAL = 0.25      # 进度信号按时间节流：扫描太快时别把主线程淹了

    def __init__(self, input_dir, name_format, cover_dir, parent=None, exclude_dirs=None):
        super().__init__(parent)
        self.input_dir = input_dir
        self.name_format = name_format
        self.cover_dir = cover_dir
        self.exclude_dirs = list(exclude_dirs or [])
        self.session = None
        self._partial = []
        self._last = 0
        self._last_emit = 0.0

    def run(self):
        tracks = []
        err = ""
        try:
            import session as qsession
            try:
                ses = qsession.QQMusicSession(qsession.default_hook_path())
                if not ses.attach():
                    ses = None
            except Exception:
                ses = None
            self.session = ses
            tracks = scanner.scan(
                self.input_dir, session=ses, cover_dir=self.cover_dir,
                name_format=self.name_format,
                exclude_dirs=self.exclude_dirs,
                on_item=self._item, on_progress=self._tick,
            )
        except Exception as e:
            err = str(e) or "扫描失败"
            tracks = self._partial
        self.finished_scan.emit(tracks, self.session, err)

    def _item(self, track):
        self._partial.append(track)

    def _tick(self, done, total):
        now = time.perf_counter()
        if done < total and now - self._last_emit < self.MIN_INTERVAL:
            return
        self._last_emit = now
        self.progress.emit(done, total, list(self._partial))


class AttachThread(QThread):
    """后台尝试注入 QQ 音乐（attach 可能卡住几百毫秒，不放到界面线程）。"""

    result = Signal(object, str)

    def run(self):
        session = None
        message = ""
        try:
            import session as qsession
            session = qsession.QQMusicSession(qsession.default_hook_path())
            if not session.attach():
                message = getattr(session, "last_error", "") or "注入失败"
                session = None
        except Exception as e:  # 兜底，别让线程带着异常退出
            message = str(e)
            session = None
        self.result.emit(session, message)


class RunnerThread(QThread):
    done = Signal()

    def __init__(self, runner, tracks, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.tracks = tracks

    def run(self):
        try:
            self.runner.run(self.tracks)
        except Exception as e:
            logging.exception("任务异常: %s", e)
        finally:
            self.done.emit()


def run_gui(argv=None):
    setup_logging()
    app = QApplication(argv or sys.argv)
    # Qt 自带的对话框（挑颜色、选文件）默认说英文，装一下官方中文包，
    # 选颜色的窗口标题、OK / Cancel 这些才会跟着变中文
    translator = QTranslator(app)
    for name in ("qtbase_zh_CN", "qt_zh_CN"):
        if translator.load(name, QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(translator)
            break
    app.setApplicationName("TuneFree")
    app.setApplicationDisplayName("")
    icon = app_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    window = TuneFreeWindow()
    window.show()
    if _apply_pending_update():
        QTimer.singleShot(1500, lambda: window.notify("更新已就绪，重启程序后生效", 5000))
    return app.exec()
if __name__ == "__main__":
    raise SystemExit(run_gui())
