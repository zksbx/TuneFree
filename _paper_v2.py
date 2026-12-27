# -*- coding: utf-8 -*-
"""纸面工作台（Paper Workbench）v2 配色与小部件自绘辅助。

只负责「颜色 / 纹理 / 样式表」这一层；布局和交互仍然由 TuneFree.py 负责。
"""

import random

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap

# 旧版（冷蓝）Aurora 色板：remap 用，只作替换表，界面不再使用
OLD_PALETTE = {
    "light": {
        "bg": "#f3f4f8", "page": "#ffffff", "panel": "#ffffff", "card": "#ffffff",
        "card2": "#f7f8fb", "line": "#ecedf1", "line2": "#dfe1e6", "row_line": "#f0f1f5",
        "fg": "#14161d", "fg2": "#3d4150", "sub": "#6b7280", "sub2": "#9aa1ae",
        "accent": "#2563eb", "accent2": "#38bdf8", "accent_soft": "#dfeaff",
        "accent_line": "#bad3ff", "hover": "#f5f6f7", "sel": "#dfeaff",
        "chip": "#f3f4f7", "ok": "#0f9d76", "ok_soft": "#dcf2ea", "fail": "#e5484d",
        "fail_soft": "#fdecee", "warn": "#b47800", "warn_soft": "#f9edd8",
        "cover_bg": "#e9edf5", "pill_fg": "#5b6270", "glass": "#fcfcfd",
        "shadow": "#dfe4ee",
    },
    "dark": {
        "bg": "#0a0a0c", "page": "#101013", "panel": "#16161a", "card": "#16161a",
        "card2": "#1c1c21", "line": "#222226", "line2": "#313136", "row_line": "#1e1e22",
        "fg": "#f4f4f7", "fg2": "#c8c8d0", "sub": "#8f8f9a", "sub2": "#6d6d78",
        "accent": "#4c8dff", "accent2": "#7dd3fc", "accent_soft": "#1a2439",
        "accent_line": "#27406d", "hover": "#1a1a1c", "sel": "#1a2439",
        "chip": "#1e1e22", "ok": "#34d399", "ok_soft": "#14302a", "fail": "#f87171",
        "fail_soft": "#2e1618", "warn": "#fbbf24", "warn_soft": "#322715",
        "cover_bg": "#1c1c21", "pill_fg": "#9a9aa2", "glass": "#17171b",
        "shadow": "#000000",
    },
}

PALETTE_LIGHT = {
    "bg": "#EEEAE0", "page": "#FCFAF5", "panel": "#FCFAF5",
    "card": "#FCFAF5", "card2": "#F5F2EA",
    "line": "#DCD8CB", "line2": "#CAC5B8", "row_line": "#EAE6DB",
    "fg": "#17191A", "fg2": "#4C5052", "sub": "#6E726D", "sub2": "#959891",
    "accent": "#B3551D", "accent2": "#8D4316", "accent_soft": "#F5E8DC",
    "accent_line": "#DDBFA8",
    "hover": "#F4F1E8", "sel": "#F5E8DC", "chip": "#F3F0E8",
    "ok": "#3F6E5B", "ok_soft": "#EBF2ED", "fail": "#B23E32", "fail_soft": "#F7E7E4",
    "warn": "#9E6A18", "warn_soft": "#F7EEDC", "cover_bg": "#E9E4D9",
    "pill_fg": "#4C5052", "glass": "#FCFAF5", "shadow": "#DCD6C8",
    "grid": "rgba(24,26,28,0.040)",
    "wash1": "rgba(243,196,134,0.18)", "wash2": "rgba(116,150,132,0.085)",
}

PALETTE_DARK = {
    "bg": "#121416", "page": "#1A1D1F", "panel": "#1A1D1F",
    "card": "#1A1D1F", "card2": "#202426",
    "line": "#2D3233", "line2": "#3B4041", "row_line": "#24292A",
    "fg": "#EFEBE1", "fg2": "#B3B2AA", "sub": "#8B8D86", "sub2": "#6D706B",
    "accent": "#E88C52", "accent2": "#FFB381", "accent_soft": "#33261F",
    "accent_line": "#5C4331",
    "hover": "#222728", "sel": "#33261F", "chip": "#23282A",
    "ok": "#8BC5A8", "ok_soft": "#1D2E26", "fail": "#E9776D", "fail_soft": "#3A2120",
    "warn": "#E4B05E", "warn_soft": "#3A2E1E", "cover_bg": "#24292A",
    "pill_fg": "#B3B2AA", "glass": "#1A1D1F", "shadow": "#000000",
    "grid": "rgba(255,255,255,0.032)",
    "wash1": "rgba(232,140,82,0.10)", "wash2": "rgba(92,128,124,0.08)",
}

PALETTE_NEW = {"light": PALETTE_LIGHT, "dark": PALETTE_DARK}

# 五类格式胶囊：fg / bg / border
PILL_COLORS = {
    "light": {
        "MFLAC": ("#805418", "#F4EBDC", "#E2D2BB"),
        "MGG":   ("#8F473C", "#F5E5E0", "#E5CDC6"),
        "FLAC":  ("#2C674E", "#E7F0E8", "#C6D9CC"),
        "OGG":   ("#554B9A", "#EAE8F5", "#D4CFEA"),
        "MP3":   ("#2A5A82", "#E8EFF5", "#CBDDE8"),
    },
    "dark": {
        "MFLAC": ("#D5AF78", "#2B2620", "#4A3C2C"),
        "MGG":   ("#D49A8F", "#2C2222", "#4A3330"),
        "FLAC":  ("#8FBFA4", "#1C2D26", "#2D4E40"),
        "OGG":   ("#B4A9E8", "#24213C", "#3A3460"),
        "MP3":   ("#8BB4D6", "#1D2C3A", "#2D4658"),
    },
}


def pill_style(c, key, kind="normal"):
    """返回 (fg, bg, border)；未知格式走中性色。kind: normal/ghost。"""
    k = (key or "").upper()
    dark = c.get("bg", "").lower() in ("#121416",)
    pal = PILL_COLORS["dark" if dark else "light"].get(k)
    if pal is None:
        return (c.get("sub", "#777777"), c.get("chip", "#eeeeee"), c.get("line", "#dddddd"))
    return pal


def _hex_to_rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


_REMAP_CACHE = {}
# 旧版 remap 之后残留的、不在 base 里的过渡色，直接给最近的纸面色
_EXTRA_LIGHT = {
    "#e9effd": "#F5E8DC", "#f6efe0": "#F7EEDC", "#e4f4f0": "#EBF2ED",
    "#cfe6dc": "#C6D9CC", "#e9edf5": "#E9E4D9", "#c9d2e0": "#CAC5B8",
    "#aab4c6": "#A5A69D", "#97a2b6": "#8E938B", "#7b8290": "#7E827B",
    "#c3cbd9": "#C8C4B8", "#a3adbd": "#A5A69D", "#b8b8c0": "#B3B2AA",
    "#f6efe0": "#F7EEDC", "#e9edf5": "#E9E4D9", "#eeece4": "#E9E4D9",
    "#f6efe0": "#F7EEDC", "#e6e5e0": "#EAE6DB", "#dbd8ce": "#DCD8CB",
}
_EXTRA_DARK = {
    "#b8b8c0": "#B3B2AA", "#dedee4": "#D6D2C8", "#c3c3c9": "#B8B7AF",
    "#26262c": "#202426", "#26262b": "#202426", "#34343a": "#2A2F30",
    "#3e3e45": "#353B3C", "#242429": "#23282A", "#62626a": "#62655F",
    "#1a1a1e": "#1A1D1F", "#24242a": "#272C2D", "#38383f": "#353B3C",
    "#4a4a52": "#444A4B", "#1c1c21": "#1E2223", "#2a2a30": "#2A2F30",
    "#303036": "#2E3435", "#55555c": "#545956", "#6b6b73": "#686C69",
    "#6f6f77": "#6F736E", "#17503a": "#1F3A2F", "#1e1e23": "#202426",
}


def remap_paper(qss, key):
    """把 remap_legacy 之后的 Aurora 冷蓝色值统一搬到纸面色。"""
    cache_key = (id(qss), key)
    old = OLD_PALETTE[key]
    new = PALETTE_NEW[key]
    pairs = []
    for k, ov in old.items():
        nv = new.get(k)
        if nv and ov.lower() != nv.lower():
            pairs.append((ov, nv))
    # 旧 QSS 里还残留了一堆带透明度的近似色（旧 remap 的结果），
    # 用亮度最近的纸面中性色替掉，避免蓝灰混进来。
    extras = _EXTRA_LIGHT if key == "light" else _EXTRA_DARK
    seen = {p[0].lower() for p in pairs}
    for o, n in extras.items():
        if o.lower() not in seen:
            pairs.append((o, n))
            seen.add(o.lower())
    # 长串优先，避免短色值被部分替换（六位 hex 本身等长，仅作稳妥处理）
    for o, n in sorted(pairs, key=lambda x: -len(x[0])):
        qss = qss.replace(o, n).replace(o.upper(), n)
    if key == "light":
        # 只替换作为背景出现的纯白，文字白色保留
        import re
        qss = re.sub(r"(?i)(background(?:-color)?\s*:\s*)#ffffff",
                     lambda m: m.group(1) + new["page"], qss)
    return qss


_GRAIN = {}


def paint_round_top(widget, dark, kind="dialog"):
    """画无边框顶层弹窗的圆角底与细边（透明窗口下 QSS 的根背景不会自己画）。"""
    c = PALETTE_DARK if dark else PALETTE_LIGHT
    p = QPainter(widget)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(widget.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 13.5, 13.5)
        fill = c["page"] if kind == "dialog" else c["card"]
        line = c["line"] if kind == "dialog" else c["line2"]
        p.fillPath(path, QColor(fill))
        p.setPen(QPen(QColor(line), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    finally:
        p.end()


def grain_pixmap(dark):
    key = "dark" if dark else "light"
    if key in _GRAIN:
        return _GRAIN[key]
    rnd = random.Random(7)
    maxa = 9 if dark else 10
    col = 255 if dark else 0
    buf = bytearray(180 * 180 * 4)
    for i in range(180 * 180):
        buf[i * 4] = col
        buf[i * 4 + 1] = col
        buf[i * 4 + 2] = col
        buf[i * 4 + 3] = rnd.randint(0, maxa)
    img = QImage(bytes(buf), 180, 180, QImage.Format_RGBA8888).copy()
    pix = QPixmap.fromImage(img)
    _GRAIN[key] = pix
    return pix


def paint_shell(widget, painter):
    """ShellWidget.paintEvent 的全部绘制：底色 + 日光斑 + 40px 网格 + 纸纹 + 页面卡片。

    页面卡片的 QSS 背景改成了 transparent，这里用 win.page_card 的几何来画它。
    """
    win = widget.window()
    dark = bool(getattr(win, "is_dark", False))
    c = PALETTE_DARK if dark else PALETTE_LIGHT
    w, h = widget.width(), widget.height()
    p = painter
    p.setRenderHint(QPainter.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(widget.rect()), 14, 14)
    p.setClipPath(clip)
    p.fillRect(widget.rect(), QColor(c["bg"]))

    # 两枚很淡的「日光」径向色晕
    from PySide6.QtGui import QRadialGradient, QBrush
    wash_specs = ((0.84, -0.08, 960, 520, (243, 196, 134, 46) if not dark else (232, 140, 82, 26)),
                  (-0.06, 1.04, 780, 560, (116, 150, 132, 22) if not dark else (92, 128, 124, 20)))
    for fx, fy, sw, sh, rgba in wash_specs:
        cx, cy = w * fx, h * fy
        rad = max(sw, sh) / 2.0
        g = QRadialGradient(cx, cy, rad)
        g.setColorAt(0.0, QColor(*rgba))
        g.setColorAt(1.0, QColor(rgba[0], rgba[1], rgba[2], 0))
        g.setSpread(QRadialGradient.Spread.PadSpread)
        p.fillRect(0, 0, w, h, QBrush(g))

    # 40px 网格
    grid = QColor(0, 0, 0, 10) if not dark else QColor(255, 255, 255, 8)
    p.setPen(QPen(grid, 1))
    for x in range(0, w + 1, 40):
        p.drawLine(x, 0, x, h)
    for y in range(0, h + 1, 40):
        p.drawLine(0, y, w, y)

    # 纸纹
    pix = grain_pixmap(dark)
    p.save()
    p.setOpacity(0.55 if not dark else 0.5)
    p.drawTiledPixmap(0, 0, w, h, pix)
    p.restore()

    # 页面卡片本体（圆角 14、1px 描边、同一张纸纹）
    card = getattr(win, "page_card", None)
    if card is not None and card.isVisible():
        try:
            tl = card.mapTo(widget, QPoint(0, 0))
            rr = QRectF(tl.x() + 0.5, tl.y() + 0.5, card.width() - 1.0, card.height() - 1.0)
            path = QPainterPath()
            path.addRoundedRect(rr, 14, 14)
            p.save()
            p.setClipPath(path)
            p.fillRect(rr, QColor(c["page"]))
            p.setOpacity(0.55 if not dark else 0.5)
            p.drawTiledPixmap(0, 0, w, h, pix)
            p.restore()
            p.setPen(QPen(QColor(c["line"]), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        except Exception:
            pass

    # 外缘 1px 细描边：无边框窗口也有清晰的边界，圆角由上面的 clipPath 抗锯齿
    p.setPen(QPen(QColor(c["line"]), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, max(0.0, w - 1.0), max(0.0, h - 1.0)),
                      13.5, 13.5)


PAPER_QSS = r"""
/* ================= 纸面工作台 v2：覆盖旧版样式 ================= */
QFrame#topBar { background: transparent; border: none; }
QLabel#brandName { color: %(fg)s; font-size: %(fs_brand)spx; font-weight: 800; letter-spacing: -0.3px; }
QPushButton#folderBtn { background: %(panel)s; border: 1px solid %(line)s; border-radius: 5px;
    padding: 0 12px; color: %(fg2)s; font-size: %(fs_folder)spx; text-align: left; }
QPushButton#folderBtn:hover { border-color: %(accent_line)s; color: %(fg)s; }
QPushButton#folderBtn[drop="true"] { border: 1px solid %(accent)s; color: %(accent)s; }
QLineEdit#search { background: %(panel)s; border: 1px solid %(line)s; border-radius: 5px;
    padding: 0 11px; color: %(fg)s; font-size: %(fs_search)spx;
    selection-background-color: %(accent)s; }
QLineEdit#search:focus { border-color: %(accent)s; background: %(panel)s; }
QLabel#connPill { background: %(ok_soft)s; border: 1px solid %(line)s; border-radius: 5px;
    padding: 0 10px; color: %(ok)s; font-size: %(fs_conn)spx; }
QLabel#connPill[ok="true"] { background: %(ok_soft)s; border-color: %(line)s; color: %(ok)s; }
QLabel#connPill[ok="false"] { background: %(chip)s; border-color: %(line)s; color: %(sub)s; }
QPushButton#ghostBtn { background: transparent; border: 1px solid transparent; border-radius: 4px;
    color: %(fg2)s; font-size: %(fs_ghost)spx; padding: 0 9px; }
QPushButton#ghostBtn:hover { background: %(chip)s; color: %(fg)s; }
QPushButton#ghostBtn:checked { background: %(accent_soft)s; color: %(accent)s; }
QPushButton#pillBtn { background: %(panel)s; border: 1px solid %(line)s; border-radius: 5px;
    padding: 0 12px; color: %(fg2)s; font-size: %(fs_pill)spx; }
QPushButton#pillBtn:hover { background: %(chip)s; color: %(fg)s; border-color: %(line2)s; }
QPushButton#startBtn { background: %(fg)s; border: none; border-radius: 5px;
    color: %(page)s; font-size: %(fs_pill)spx; font-weight: 600; padding: 0 16px; }
QPushButton#startBtn:hover { background: %(accent)s; color: %(page)s; }
QPushButton#startBtn:disabled { background: %(chip)s; color: %(sub2)s; }
QPushButton#winBtn, QPushButton#winClose { background: transparent; border: none; border-radius: 4px;
    color: %(sub)s; font-size: 15px; padding: 0; }
QPushButton#winBtn:hover { background: %(chip)s; color: %(fg)s; }
QPushButton#winClose:hover { background: %(fail)s; color: %(page)s; }
QFrame#topSep { background: %(line)s; border: none; }
QFrame#pageCard { background: transparent; border: none; border-radius: 0; }
QWidget#pageHero { background: transparent; }
QLabel#heroEyebrow { color: %(sub)s; font-size: %(fs_eyebrow)spx; font-weight: 700; letter-spacing: 2px; }
QLabel#heroTitle { color: %(fg)s; font-size: %(fs_hero)spx; font-weight: 800; }
QLabel#heroMeta { color: %(sub)s; font-size: %(fs_meta)spx; }
QWidget#toolbar { background: transparent; border-bottom: 1px solid %(line)s; }
QLabel#toolCap { color: %(sub2)s; font-size: %(fs_tool)spx; }
QLabel#toolLink { color: %(fg2)s; font-size: %(fs_tool)spx; }
QLabel#toolSep { color: %(sub2)s; font-size: %(fs_tool)spx; }
QPushButton#toolSort { background: transparent; border: none; color: %(fg2)s; font-size: %(fs_tool)spx; padding: 0 2px; }
QPushButton#toolSort:hover { color: %(fg)s; }
QPushButton#toolSort[active="true"] { color: %(accent)s; }
QLabel#selCount { color: %(sub)s; font-size: %(fs_sel)spx; }
QPushButton#toolDanger { background: transparent; border: none; color: %(fail)s; font-size: %(fs_sel)spx; padding: 0 4px; }
QPushButton#toolDanger:disabled { color: %(sub2)s; }
QWidget#listWrap { background: transparent; }
QListView#trackView { background: transparent; border: none; outline: none; }
QListView#trackView::item { background: transparent; border: none; }
QListView#trackView::item:selected { background: transparent; }
QFrame#filterPop { background: %(card)s; border: 1px solid %(line2)s; border-radius: 14px; }
QLineEdit#fpSearch { background: %(chip)s; border: 1px solid transparent; border-radius: 5px;
    padding: 0 10px; color: %(fg)s; font-size: %(fs_fp)spx; selection-background-color: %(accent)s; }
QLineEdit#fpSearch:focus { border: 1px solid %(accent)s; }
QListWidget#fpList { background: transparent; border: none; outline: none; }
QWidget#fpFoot { background: transparent; }
QPushButton#fpBtn { background: %(chip)s; border: none; border-radius: 5px; color: %(fg2)s;
    font-size: %(fs_fpbtn)spx; padding: 0 16px; }
QPushButton#fpBtn:hover { background: %(hover)s; color: %(fg)s; }
QPushButton#fpBtnPrimary { background: %(accent)s; border: none; border-radius: 5px;
    color: #ffffff; font-size: %(fs_fpbtn)spx; padding: 0 16px; }
QPushButton#fpBtnPrimary:hover { background: %(accent2)s; }
QWidget#playerWrap { background: transparent; }
QFrame#playerBar { background: %(glass)s; border: 1px solid %(line)s; border-radius: 14px; }
QLabel#nowCover { background: %(chip)s; border-radius: 6px; color: %(sub2)s; font-size: %(fs_cover)spx; }
QLabel#nowTitle { color: %(fg)s; font-size: %(fs_now)spx; font-weight: 600; }
QLabel#nowArtist { color: %(sub)s; font-size: %(fs_now2)spx; }
QLabel#timeText { color: %(sub)s; font-size: %(fs_time)spx; }
QPushButton#fmtBtn { background: transparent; border: 1px solid %(line)s; border-radius: 4px;
    color: %(fg2)s; font-size: %(fs_fmt)spx; padding: 0 8px; }
QPushButton#fmtBtn:hover { border: 1px solid %(accent_line)s; color: %(accent)s; }
QPushButton#fmtBtn:pressed { background: %(chip)s; }
QSlider#seek::groove:horizontal { height: 2px; background: %(line)s; border-radius: 1px; }
QSlider#seek::sub-page:horizontal, QSlider#seek::sub-page:horizontal:hover { border-radius: 1px; background: %(accent)s; }
QSlider#seek::add-page:horizontal { background: transparent; }
QSlider#seek::handle:horizontal { width: 9px; height: 9px; margin: -4px 0; border-radius: 4px;
    background: %(page)s; border: 2px solid %(accent)s; }
QSlider#seek::handle:horizontal:hover { width: 11px; height: 11px; margin: -5px 0; border-radius: 5px; }
QSlider#volume::groove:horizontal { height: 2px; background: %(line)s; border-radius: 1px; }
QSlider#volume::sub-page:horizontal { background: %(fg2)s; border-radius: 1px; }
QSlider#volume::add-page:horizontal { background: %(line)s; border-radius: 1px; }
QSlider#volume::handle:horizontal { width: 8px; height: 8px; margin: -3px 0; border-radius: 4px;
    background: %(page)s; border: 1px solid %(line2)s; }
QFrame#setNav { background: %(card2)s; border-right: 1px solid %(line)s; border-bottom-left-radius: 14px; }
QPushButton#setNavBtn { background: transparent; border: none; border-radius: 4px; color: %(sub)s;
    font-size: %(fs_nav)spx; text-align: left; padding: 0 12px; }
QPushButton#setNavBtn:hover { background: %(hover)s; color: %(fg)s; }
QPushButton#setNavBtn:checked { background: %(accent_soft)s; color: %(accent)s; font-weight: 600; }
QPushButton#setDoneBtn { background: %(fg)s; border: 1px solid %(fg)s; border-radius: 4px; color: %(page)s;
    font-size: %(fs_nav)spx; font-weight: 600; }
QPushButton#setDoneBtn:hover { background: %(accent)s; border-color: %(accent)s; }
QStackedWidget#setStack { background: transparent; }
QFrame#setCard { background: %(card)s; border: 1px solid %(line)s; border-radius: 6px; }
QPushButton#schemeChip { background: %(chip)s; border: 1px solid transparent; border-radius: 4px;
    color: %(sub)s; font-size: %(fs_hint2)spx; }
QPushButton#schemeChip:hover { background: %(hover)s; color: %(fg)s; }
QPushButton#schemeChip:checked { background: %(accent_soft)s; border: 1px solid %(accent_line)s;
    color: %(accent)s; font-weight: 600; }
QSlider#setSlider::groove:horizontal { height: 3px; background: %(chip)s; border-radius: 1px; }
QSlider#setSlider::sub-page:horizontal { background: %(accent)s; border-radius: 1px; }
QSlider#setSlider::handle:horizontal { width: 11px; height: 11px; margin: -4px 0; border-radius: 5px;
    background: %(page)s; border: 1px solid %(accent)s; }
QPushButton#swatchBtn { border-radius: 4px; border: 1px solid %(line)s; }
QDialog#settingsDlg { background: %(page)s; border: 1px solid %(line)s; border-radius: 14px; }
QDialog#updateDlg { background: %(page)s; border: 1px solid %(line)s; border-radius: 14px; }
QDialog#doneDlg { background: %(page)s; border: 1px solid %(line)s; border-radius: 14px; }
QFrame#dlgBar { background: transparent; border: none; border-bottom: 1px solid %(line)s; }
QLabel#dlgTitle { color: %(fg)s; font-size: 14px; font-weight: 700; letter-spacing: 0.4px; }
QPushButton#dlgClose { background: transparent; border: none; border-radius: 6px; color: %(sub)s;
    font-size: 20px; font-weight: 400; padding: 0 0 2px 0; }
QPushButton#dlgClose:hover { background: %(fail)s; color: %(page)s; }
QPushButton#dlgCloseLight { background: transparent; border: none; border-radius: 5px; color: %(sub)s;
    font-size: 18px; padding: 0 0 2px 0; }
QPushButton#dlgCloseLight:hover { background: %(chip)s; color: %(fg)s; }
QPushButton#primaryBtn { background: %(fg)s; border: 1px solid %(fg)s; border-radius: 5px; color: %(page)s;
    font-size: 12.5px; font-weight: 600; padding: 0 16px; }
QPushButton#primaryBtn:hover { background: %(accent)s; border-color: %(accent)s; }
QPushButton#dangerBtn { background: %(fail)s; border: 1px solid %(fail)s; border-radius: 5px; color: %(page)s;
    font-size: 12.5px; font-weight: 600; padding: 0 16px; }
QPushButton#dangerBtn:hover { background: %(accent)s; border-color: %(accent)s; }
/* 透明顶层窗口：根背景必须让给 paintEvent 的圆角裁切，
   否则旧 QSS 的 QMainWindow / central 不透明底色会在圆角外露出方角。 */
QMainWindow, QWidget#central, QWidget#body { background: transparent; }

/* ===== 支持作者弹窗（官网赞赏 / 作者的话） ===== */
QDialog#supportDlg { background: %(page)s; border: 1px solid %(line)s; border-radius: 14px; }
QScrollArea#supportScroll { background: transparent; border: none; }
QWidget#supportBody { background: transparent; }
QFrame#supportCard { background: %(card2)s; border: 1px solid %(line)s; border-radius: 8px; }
QLabel#supportKicker { color: %(accent)s; }
QLabel#supportTitle { color: %(fg)s; font-size: 25px; font-weight: 800; }
QLabel#supportLead { color: %(fg2)s; font-size: 13px; }
QLabel#supportPic { background: transparent; }
QLabel#supportTip { color: %(sub)s; font-size: 12px; }
QLabel#supportContactLabel { color: %(accent)s; font-size: 12px; font-weight: 700; }
QLabel#supportContact { color: %(sub)s; font-size: 12px; }
QFrame#authorCard { background: %(card)s; border: 1px solid %(line)s; border-radius: 8px; }
QFrame#authorHead { background: transparent; border: none; border-radius: 8px; }
QFrame#authorHead:hover { background: %(hover)s; }
QLabel#authorArrow { color: %(accent)s; font-size: 15px; font-weight: 700; }
QLabel#authorTitle { color: %(fg)s; font-size: 15px; font-weight: 700; }
QLabel#authorSub { color: %(sub)s; font-size: 11px; }
QLabel#authorHint { color: %(accent)s; font-size: 12px; }
QTextBrowser#authorView { background: transparent; border: none; color: %(fg2)s;
    padding: 2px 22px 20px 22px; font-size: 13px; }
QScrollArea#supportScroll QScrollBar:vertical { width: 10px; background: transparent; margin: 2px; }
QScrollArea#supportScroll QScrollBar::handle:vertical { background: %(line2)s; border-radius: 4px; min-height: 30px; }
QScrollArea#supportScroll QScrollBar::add-line:vertical,
QScrollArea#supportScroll QScrollBar::sub-line:vertical { height: 0; }
QScrollArea#supportScroll QScrollBar::add-page:vertical,
QScrollArea#supportScroll QScrollBar::sub-page:vertical { background: transparent; }
"""

# -*- coding: utf-8 -*-
"""已追加到 _paper_v2：Hero 右侧的 NOW PLAYING 黑胶徽标（懒导入 UI 依赖）。"""


def make_now_playing_badge(parent):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
    from PySide6.QtWidgets import QWidget
    import math

    class NowPlayingBadge(QWidget):
        def __init__(self, win):
            super().__init__(win)
            self.win = win
            self._track = None
            self._cover = None
            self._cover_key = None
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.setFixedSize(318, 108)

        def set_track(self, track):
            self._track = track
            self._cover = None
            self._cover_key = None
            if track is not None:
                cp = getattr(track, "cover_path", "")
                if cp:
                    try:
                        import os
                        if os.path.exists(cp):
                            self._cover = QPixmap(cp)
                            self._cover_key = cp
                    except Exception:
                        self._cover = None
            self.update()

        def _colors(self):
            dark = bool(getattr(self.win, "is_dark", False))
            from _paper_v2 import PALETTE_DARK, PALETTE_LIGHT
            return dark, (PALETTE_DARK if dark else PALETTE_LIGHT)

        def paintEvent(self, _ev):
            import os
            dark, c = self._colors()
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            W, H = self.width(), self.height()
            accent = QColor(c["accent"])
            sub = QColor(c["sub"])
            fg = QColor(c["fg"])
            # --- 左：文字（右对齐到唱片左边） ---
            right = W - 104
            f = QFont(self.font())
            f.setPixelSize(9)
            f.setBold(True)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
            p.setFont(f)
            p.setPen(QColor(c["accent"]) if not dark else QColor(c["accent"]))
            p.drawText(QRectF(0, 4, right, 14), Qt.AlignRight | Qt.AlignVCenter, "NOW PLAYING")
            # 三根小柱
            bx = right + 6
            for i, (hh, al) in enumerate(((4, 0.45), (8, 0.72), (11, 1.0))):
                cc = QColor(accent)
                cc.setAlphaF(al)
                p.fillRect(QRectF(bx + i * 3.5, 10 - hh + 1, 2.4, hh), cc)
            track = self._track
            title = (track.title or track.name) if track is not None else "未在播放"
            artist = ""
            dur = ""
            if track is not None:
                artist = track.artist or ""
                from TuneFree import format_time
                dur = format_time(getattr(track, "duration", 0) or 0)
            f2 = QFont(self.font())
            f2.setPixelSize(17)
            f2.setWeight(QFont.Weight.DemiBold)
            p.setFont(f2)
            p.setPen(fg)
            fm = p.fontMetrics()
            p.drawText(QRectF(0, 22, right, 24), Qt.AlignRight | Qt.AlignVCenter,
                       fm.elidedText(title, Qt.ElideRight, right))
            f3 = QFont(self.font())
            f3.setPixelSize(11)
            p.setFont(f3)
            p.setPen(sub)
            meta = (artist + ("  ·  " + dur if dur else "")) if track is not None else "双击列表里的歌名开始播放"
            p.drawText(QRectF(0, 48, right, 18), Qt.AlignRight | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(meta, Qt.ElideRight, right))

            # --- 右：唱片 ---
            cx, cy, R = W - 54.0, H / 2.0 + 1, 50.0
            p.setPen(Qt.NoPen)
            # 阴影
            sh = QColor(0, 0, 0, 46 if not dark else 90)
            for k, a in ((5, 0.10), (3, 0.13), (1, 0.18)):
                sh.setAlphaF(a if not dark else a + 0.1)
                p.setBrush(sh)
                p.drawEllipse(QRectF(cx - R - k * 0.6, cy - R - k * 0.6 + 2.5, (R + k * 0.6) * 2, (R + k * 0.6) * 2))
            p.setPen(Qt.NoPen)
            # 唱片本体
            disc = QLinearGradient(cx - R, cy - R, cx + R, cy + R)
            if dark:
                disc.setColorAt(0.0, QColor("#2A2C2D")); disc.setColorAt(0.45, QColor("#0C0D0E")); disc.setColorAt(1.0, QColor("#303234"))
            else:
                disc.setColorAt(0.0, QColor("#333638")); disc.setColorAt(0.45, QColor("#121415")); disc.setColorAt(1.0, QColor("#2B2D2F"))
            p.setBrush(disc)
            p.drawEllipse(QRectF(cx - R, cy - R, R * 2, R * 2))
            # 纹路
            for rr in range(15, 48, 4):
                pen = QPen(QColor(255, 255, 255, 12 if not dark else 10), 0.8)
                p.setPen(pen); p.setBrush(Qt.NoBrush)
                p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))
            # 高光
            pen = QPen(QColor(255, 255, 255, 34), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(QRectF(cx - R + 10, cy - R + 10, R * 2 - 20, R * 2 - 20), 110 * 16, 55 * 16)
            # 中心标签
            r2 = 21.0
            p.setPen(Qt.NoPen)
            p.setBrush(accent if not self._cover else QColor("#111213"))
            p.drawEllipse(QRectF(cx - r2, cy - r2, r2 * 2, r2 * 2))
            if self._cover is not None and not self._cover.isNull():
                path = QPainterPath(); path.addEllipse(QRectF(cx - r2 + 1.5, cy - r2 + 1.5, (r2 - 1.5) * 2, (r2 - 1.5) * 2))
                p.save(); p.setClipPath(path)
                p.drawPixmap(QRectF(cx - r2, cy - r2, r2 * 2, r2 * 2), self._cover, QRectF(self._cover.rect()))
                p.restore()
                pen = QPen(QColor(0, 0, 0, 70), 1.0); p.setPen(pen); p.setBrush(Qt.NoBrush)
                p.drawEllipse(QRectF(cx - r2 + 1.5, cy - r2 + 1.5, (r2 - 1.5) * 2, (r2 - 1.5) * 2))
                p.setPen(Qt.NoPen); p.setBrush(QColor(250, 247, 240, 235)); p.drawEllipse(QRectF(cx - 2.6, cy - 2.6, 5.2, 5.2))
            else:
                # 音符
                f4 = QFont(self.font()); f4.setPixelSize(20); p.setFont(f4)
                p.setPen(QColor("#2B160B") if dark else QColor("#FFF8EF"))
                p.drawText(QRectF(cx - r2, cy - r2, r2 * 2, r2 * 2), Qt.AlignCenter, "♪")

    return NowPlayingBadge(parent)
