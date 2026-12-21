# -*- coding: utf-8 -*-
"""TuneFree 发版打包脚本：一条命令打 exe、改名、压 zip、算 SHA256。

用法（在项目根目录）：

    python pack.py                 # 用 version.py 里的版本号打包
    python pack.py -v 3.2.0        # 指定版本号（只影响产物名，不改源码）
    python pack.py --skip-build    # 跳过 PyInstaller，只压 dist/TuneFree 现成产物
    python pack.py --keep-dist     # 保留旧的 dist/TuneFree-v*-win64 目录

产物：

    dist/TuneFree/                          PyInstaller 原始产物
    dist/TuneFree-v{ver}-win64/             重命名后的目录（zip 里就是这个结构）
    dist/TuneFree-v{ver}-win64.zip          发给用户的压缩包
    dist/TuneFree-v{ver}-win64.zip.sha256   校验文件
    dist/发版信息.txt                        版本、体积、条目数、SHA256、时间
    build/pack-{ver}.log                    PyInstaller 完整日志

打包前会自动检查：
  - version.py / TuneFree.spec / 使用说明.html / 赞赏码.png / hook_qq_music.js /
    ffmpeg.exe 都存在
  - dist/TuneFree 里没有 TuneFree.ini、output/ 这类用户数据（有就直接停下，
    避免把本机配置打进给用户的包）

打包后会自动校验：
  - zip 完整、条目数与文件数一致、根目录有 TuneFree.exe
  - 压缩包里没有 TuneFree.ini、没有 output/ 目录
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
BUILD = os.path.join(ROOT, "build")

# 必须存在的源码/资源；少一个就不打，免得打出一个缺东西的包
REQUIRED = (
    "app.py",
    "TuneFree.spec",
    "version.py",
    "使用说明.html",
    "赞赏码.png",
    "hook_qq_music.js",
    "ffmpeg.exe",
)

# 用户数据标记：出现在 dist/TuneFree 里说明这个目录被人跑过，不能直接打包
USER_DATA = ("TuneFree.ini", "output", "debug.log", "TuneFree_日志.txt")


def _read_version():
    """直接从 version.py 读 VERSION，不 import（避免拉起整个应用）。"""
    path = os.path.join(ROOT, "version.py")
    spec = importlib.util.spec_from_file_location("_tf_version", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return str(getattr(mod, "VERSION", "") or "")


def _fail(msg):
    print("\n[失败] " + msg)
    sys.exit(1)


def _check_sources():
    missing = [name for name in REQUIRED if not os.path.exists(os.path.join(ROOT, name))]
    if missing:
        _fail("缺文件：" + "、".join(missing))


def _check_user_data(folder):
    dirty = [name for name in USER_DATA if os.path.exists(os.path.join(folder, name))]
    if dirty:
        _fail(
            "dist/TuneFree 里有用户数据：" + "、".join(dirty)
            + "\n请先清理再打包（或删掉整个 dist/TuneFree 重打），不要把它打进发行包。"
        )


def _run_build(version):
    log_path = os.path.join(BUILD, "pack-%s.log" % version)
    os.makedirs(BUILD, exist_ok=True)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "TuneFree.spec"]
    print("[1/4] PyInstaller 打包中（日志：%s）…" % log_path)
    print("      " + " ".join(cmd))
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        proc = subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        tail = []
        for line in proc.stdout:
            log.write(line)
            tail.append(line.rstrip())
            if len(tail) > 12:
                tail.pop(0)
        code = proc.wait()
    if code != 0:
        print("\n".join(tail))
        _fail("PyInstaller 退出码 %d，看日志：%s" % (code, log_path))
    print("[1/4] PyInstaller 完成")


def _package(version, keep_dist):
    src = os.path.join(DIST, "TuneFree")
    exe = os.path.join(src, "TuneFree.exe")
    if not os.path.isfile(exe):
        _fail("没找到 %s，先跑一次完整打包（去掉 --skip-build）" % exe)
    _check_user_data(src)

    folder_name = "TuneFree-v%s-win64" % version
    folder = os.path.join(DIST, folder_name)
    if os.path.isdir(folder):
        if keep_dist:
            _fail("目标目录已存在：%s（去掉 --keep-dist 可以自动删）" % folder)
        shutil.rmtree(folder, ignore_errors=True)
    os.rename(src, folder)

    # 「首次运行说明」要放在解压根目录（PyInstaller 6 会把 datas 全塞进
    # _internal，用户解压后直接看见的只有 exe）。3.1.6 起一直这么做。
    for extra in ("!首次运行请看.txt",):
        src_extra = os.path.join(ROOT, extra)
        if os.path.isfile(src_extra):
            shutil.copy2(src_extra, os.path.join(folder, extra))
    print("[2/4] 产物改名 -> dist/%s" % folder_name)

    zip_path = folder + ".zip"
    if os.path.exists(zip_path):
        os.remove(zip_path)
    files = []
    for base, _dirs, names in os.walk(folder):
        for name in names:
            full = os.path.join(base, name)
            files.append((full, os.path.relpath(full, folder)))
    print("[3/4] 压缩 %d 个文件 -> %s" % (len(files), os.path.basename(zip_path)))
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, 6) as zf:
        for full, arc in files:
            zf.write(full, arc)

    # ---- 校验 ----
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        names = zf.namelist()
    if bad is not None:
        _fail("压缩包损坏：" + str(bad))
    if len(names) != len(files):
        _fail("条目数不一致：zip %d / 文件 %d" % (len(names), len(files)))
    if "TuneFree.exe" not in names:
        _fail("压缩包根目录没有 TuneFree.exe")
    if any(n.lower() == "tunefree.ini" or n.lower().startswith("output/") for n in names):
        _fail("压缩包混进了用户数据（TuneFree.ini / output/）")

    digest = hashlib.sha256()
    with open(zip_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    sha = digest.hexdigest().upper()
    size = os.path.getsize(zip_path)
    with open(zip_path + ".sha256", "w", encoding="utf-8") as fh:
        fh.write("%s  %s\n" % (sha, os.path.basename(zip_path)))

    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    info = os.path.join(DIST, "发版信息.txt")
    with open(info, "w", encoding="utf-8") as fh:
        fh.write("TuneFree v%s\n" % version)
        fh.write("打包时间：%s\n" % ts)
        fh.write("文件：%s\n" % os.path.basename(zip_path))
        fh.write("条目数：%d\n" % len(names))
        fh.write("字节数：%d\n" % size)
        fh.write("体积：%.2f MB\n" % (size / 1048576.0))
        fh.write("SHA256：%s\n" % sha)

    print("[4/4] 校验通过")
    print("")
    print("  版本      v%s" % version)
    print("  压缩包    %s" % zip_path)
    print("  体积      %.2f MB（%d 字节）" % (size / 1048576.0, size))
    print("  条目数    %d" % len(names))
    print("  SHA256    %s" % sha)
    print("  校验文件  %s.sha256" % zip_path)
    print("")
    print("下一步（发版流程）：")
    print("  1. 上传 %s 到蓝奏云 TuneFree-new" % os.path.basename(zip_path))
    print("  2. 旧版归档到蓝奏云 /s/TuneFree-history")
    print("  3. 同步 version.json（version / notes）、官网与 README 的版本号")
    print("  4. 写 发布说明-v%s.md，更新交接.md" % version)


def main():
    parser = argparse.ArgumentParser(description="TuneFree 发版打包")
    parser.add_argument("-v", "--version", default="",
                        help="版本号；不填就用 version.py 里的 VERSION")
    parser.add_argument("--skip-build", action="store_true",
                        help="跳过 PyInstaller，只压缩 dist/TuneFree 现成产物")
    parser.add_argument("--keep-dist", action="store_true",
                        help="保留已存在的 dist/TuneFree-v*-win64 目录")
    args = parser.parse_args()

    version = (args.version or _read_version()).lstrip("vV")
    if not version:
        _fail("读不到版本号：version.py 里没有 VERSION")
    print("TuneFree 发版打包  v%s" % version)
    print("项目目录：" + ROOT)
    _check_sources()
    if not args.skip_build:
        _run_build(version)
    else:
        print("[1/4] 跳过 PyInstaller")
    _package(version, args.keep_dist)


if __name__ == "__main__":
    main()