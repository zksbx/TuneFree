<p align="center">
  <img src="docs/img/tunefree-avatar.png" width="112" alt="TuneFree 图标">
</p>

<h1 align="center">TuneFree</h1>

<p align="center"><b>QQ 音乐加密歌曲，一键转成通用音频</b></p>

<p align="center">
  <code>.mflac</code> / <code>.mgg</code> &nbsp;→&nbsp; <b>MP3</b> / <b>FLAC</b>
</p>

<p align="center">
  <a href="README.en.md">English</a> ·
  <a href="docs/tunefree.html">官网与使用帮助</a> ·
  <a href="#下载与版本">下载最新版</a> ·
  <a href="https://wwbtj.lanzoup.com/TuneFree-new">蓝奏云</a> ·
  <a href="https://github.com/Dora-z/TuneFree_Mac">macOS 版</a>
</p>

<p align="center">
  <img src="https://img.shields.io/github/v/release/zksbx/TuneFree?color=2ea043&label=release" alt="Release">
  <img src="https://img.shields.io/badge/downloads-3.6k%2B-3b82f6" alt="Downloads">
  <img src="https://img.shields.io/github/stars/zksbx/TuneFree?color=e3b341" alt="Stars">
  <img src="https://img.shields.io/github/license/zksbx/TuneFree?color=8957e5" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-6e7781" alt="Platform">
  <img src="https://img.shields.io/badge/macOS-Dora--z%20%E7%8B%AC%E7%AB%8B%E7%BB%B4%E6%8A%A4-8957e5" alt="macOS 版">
</p>

<p align="center">
  <a href="#特性">⚡ 特性</a> ·
  <a href="#截图">🖼 截图</a> ·
  <a href="#三步上手">🚀 三步上手</a> ·
  <a href="#为什么不直接用别的工具">⚖️ 对比</a> ·
  <a href="#下载与版本">⬇️ 下载</a> ·
  <a href="#文档">📚 文档</a> ·
  <a href="#交流与反馈">💬 交流与反馈</a>
</p>

---

![主界面](docs/img/readme-main.png)

![沉浸页](docs/img/readme-immersive.png)

## 特性

**功能**

| | 能力 | 说明 |
|---|---|---|
| 🔓 | **加密转通用格式** | `.mflac` → `FLAC` / `MP3`，`.mgg` → `OGG` / `MP3`；支持批量，自动递归子文件夹 |
| 🎚 | **直接出 320k** | 默认 320k MP3；可保留解密出的无损文件；勾「只解密，不转码」就只还原文件 |
| 💾 | **输出目录自由** | 默认放在歌曲文件夹的 `output`，也能固定到任意目录；换过位置后老文件照样认，不会重复转 |
| 🖼 | **嵌入封面 / 删除源文件** | 转换时把封面写进标签；可选「解密后删除加密格式文件」，只在产物可用后才删源文件 |
| ⏯ | **断点续跑** | 多线程转码，中途关掉重跑会自动跳过已经完成的文件 |

**界面与体验**

| | 能力 |
|---|---|
| 🎨 | 纸面质感双主题：浅色 / 深色，另可自存三套自定义配色；界面字号、歌词字号都能调 |
| 🎧 | 曲库播放：双击就地试听，播放条带封面和两行歌词；同名歌曲可在 MP3 / FLAC / OGG 之间直接切换 |
| 🎼 | 沉浸页：左边封面与进度、右边歌词，支持**逐行 / 逐字**；`QRC` 逐字歌词缺失时自动退回逐行 |
| 🗂 | 格式胶囊：`MFLAC` / `MGG` 未解密、`FLAC` / `OGG` 已解密、`MP3` 已完成，点一下即筛选，计数实时更新；还能按歌手过滤 |
| 🪟 | 迷你播放器：缩成小窗浮在桌面一角，带歌词与进度，位置会记住 |
| ⌨️ | 全局媒体键（播放 / 暂停、上一首、下一首），应用内还有一组快捷键 |
| 🔔 | 托盘常驻：关窗口不退出，转换在后台继续跑；完成后弹提示并发系统通知 |
| 📥 | 拖拽导入：把文件夹拖进窗口就开始扫描 |

**更省心**

| | 能力 |
|---|---|
| 🏷 | 标签优先：文件里带 `TITLE` / `ARTIST` 的，用内嵌标签命名，不被文件名里的杂质覆盖 |
| 🎵 | 文件夹里本来就有 `FLAC` / `OGG` / `MP3` 的话直接进曲库，双击就能播；程序自己的 `output` 不会被当成歌曲 |
| ⚡ | 分块解密：读 4MB、写 4MB，占用和单曲大小无关；转换途中还会探测 QQ 音乐的内存余量，快满了主动暂停提示 |
| 🔄 | 自动检查更新，同意后原地覆盖升级，配色、字号、转换选项全部保留；下载优先蓝奏云（国内直连），GitHub 备用 |
| 📖 | 断网也能查帮助：使用帮助与赞赏页会回落到程序自带的说明书 |
| 🔒 | 不联网、不上传：除了检查更新不会连接任何服务器 |

## 它解决什么问题

在 QQ 音乐里下载的部分歌曲是加密格式：

| 后缀 | 实际内容 | 常见场景 |
|---|---|---|
| `.mflac` | 加密的 `FLAC`（无损） | 无损音质下载 |
| `.mgg` | 加密的 `OGG` | 部分版权歌曲 |

这些文件只有 QQ 音乐能放，拷到车机、`MP3`、其他播放器里全是「格式不支持」。

TuneFree 做的事很简单：**在 QQ 音乐进程内调用它自己的解密函数**，把文件还原成正常的 `FLAC/OGG`，再用 `FFmpeg` 转成 `MP3`。

```
.mflac / .mgg  ──解密──▶  .flac / .ogg  ──转码──▶  .mp3
```

## 三步上手

1. **打开 QQ 音乐并登录**，保持运行（不用播放歌曲）
2. 双击 `TuneFree.exe`，点标题栏左侧的文件夹按钮，选存放 `.mflac` 或 `.mgg` 的目录（也可以直接把文件夹拖进窗口）
3. 点「开始转换」，等进度跑完，去 `output\mp3` 拿 `MP3`（完成后会弹提示，开了系统通知也会收到通知）

不想让转换产物散在歌曲文件夹里，可以在 **设置 → 行为 → 输出目录** 里固定一个目录，比如 `D:\音乐\TuneFree`；换过位置以后老 `output` 里的文件也还认得，不会重复转。

转换出来的文件名和原曲一致，可以直接拷进手机或车机。

## 为什么不直接用别的工具

| 方案 | 能不能解开 `.mflac` / `.mgg` | 代价 |
|---|---|---|
| **TuneFree** | ✅ 调用 QQ 音乐自己的解密函数，解出来就是原始无损 | 需要本机运行并登录 QQ 音乐，会被杀软误报 |
| 在线转换网站 | ⚠️ 时好时坏 | 要把整首歌上传给第三方，失效就得等站长更新 |
| 通用格式转换 / 播放器 | ❌ 不认识这种加密容器 | — |

## 下载与版本

- **最新版**：GitHub Releases → https://github.com/zksbx/TuneFree/releases/latest
- **国内镜像（蓝奏云）**：https://wwbtj.lanzoup.com/TuneFree-new
- **当前版本 `3.2.4`**：更新改为后台静默下载，沉浸页可调音量；明文 flac / ogg / mp3 自动归类，列表封面不再打转；新增刷新与窗口回焦自动对账，文案和「作者的话」折叠优化
- 历史版本与更新说明：官网 https://zksbx.github.io/TuneFree/ 的「更新日志」，或本仓库的 `发布说明-v*.md`
- 下载包大小：`74.32 MB`（`TuneFree-v3.2.4-win64.zip`）

## 检查更新

程序启动后会自己比对版本，发现新版会弹更新窗口；同意后原地覆盖升级，设置全部保留。下载优先走蓝奏云（国内直连），GitHub 备用。

## 文档

| 文档 | 位置 |
|---|---|
| 使用说明（会随程序一起打包） | [`使用说明.html`](使用说明.html) |
| 官网与在线帮助（中英双语） | https://zksbx.github.io/TuneFree/ |
| 各版本更新说明 | `发布说明-vX.md` |
| 免责声明 / 许可 | 见下方[免责声明](#免责声明)与[许可](#许可) |

## 系统要求

- Windows 10 / 11 64 位
- QQ 音乐客户端（需要登录）
- **歌曲音质只支持「标准 / HQ / SQ」三档**。Hi-Res（臻品音质）、臻品母带、杜比全景声这类格式不在支持范围内，解密会失败。

## 关于「报毒」和下载量

版本 **v2.0.0** 于 **2026-06-30** 发布，到 **2026-10-31** 在蓝奏云上被下载了 **3660 次**。几千个人装过、用过的工具，真有问题是藏不住的。

<a href="docs/downloads.png"><img src="docs/downloads.png" alt="蓝奏云后台截图（2026-10-31）：TuneFree-2.0.0.exe 下载量 3660" width="640"></a>

程序确实会被杀软报警——因为它用 `Frida` 往 QQ 音乐进程里注入代码，这个动作和恶意软件一模一样。区别在于源码全部公开，你可以自己看它在做什么。

## 常见问题

<details>
<summary><b>双击提示「Windows 已保护你的电脑」，蓝色窗口不让运行</b></summary>

那是 SmartScreen 的「未知发布者」提示，不是报毒——没买代码签名证书的 exe 第一次运行都会被拦。

两个办法任选：

1. **还没解压（推荐）**：右键那个 zip → 属性 → 在「常规」页最底下勾选「解除锁定」→ 确定，然后再解压。解出来的文件不再被标记为「来自网络」，以后都不会弹。
2. **已经解压了**：蓝窗口里点「更多信息」，再点右下角「仍要运行」。同一份文件点一次就够。

压缩包根目录里还放了一份 `!首次运行请看.txt`。不过那份文件是解压之后才看得到的，所以里面只写了第 2 种办法（外加被杀软拦住时怎么加信任区），第 1 种办法得在解压前动手。

</details>

<details>
<summary><b>杀毒软件报毒怎么办？</b></summary>

程序用 Frida 往 QQ 音乐进程里注入代码——这个行为本身就跟病毒一模一样，所以杀软基本都会报。

解决办法：把 TuneFree 目录加入杀软信任区。源码完全公开，你可以自己看每一行在做什么。

</details>

<details>
<summary><b>提示「请确保 QQ 音乐客户端正在运行后重试」</b></summary>

先把 QQ 音乐打开并登录，再点开始。解密依赖 QQ 音乐进程里的密钥，它没运行就没有密钥可用。

</details>

<details>
<summary><b>解密报 <code>invalid size</code> 或「QQ 音乐版本不匹配」</b></summary>

QQ 音乐更新后改了内部函数名，当前版本注入不进去。

- 把 QQ 音乐降级到已知可用的版本，或者
- 等 TuneFree 适配新版本（关注 Release）

</details>

<details>
<summary><b>解密成功，但转 MP3 全部失败</b></summary>

多数是安全软件禁止 `ffmpeg.exe` 创建文件。程序会自动改用「管道输出 + 由程序落盘」的方式重试，通常能过。

如果还是失败，把 TuneFree 目录加入信任区再试。

</details>

<details>
<summary><b>有少数歌死活转不出来</b></summary>

先看音质。程序只支持 **标准 / HQ / SQ** 三档，如果这首歌在 QQ 音乐里下的是 **Hi-Res（臻品音质）、臻品母带、杜比全景声**，拿到的就不是普通音频流，转换必然失败——把那首歌的音质改成 SQ 或更低，重新下载一次即可。

确认是标准 / HQ / SQ 还转不出来，多半需要先在 QQ 音乐里播放一遍，让它完成解密加载，再运行 TuneFree。

</details>

<details>
<summary><b>批量转换到一百来首就报错或停住</b></summary>

QQ 音乐是 32 位程序，地址空间上限约 4GB。3.1.2 及以前每解密一首都要在它的进程里分配一整首大小的内存，SQ 这种大文件转一百来首就会把空间用光，最后报出来的却是「文件打不开」这类误导的提示。

3.1.3 起改成读 4MB、写 4MB 的分块解密，缓冲固定复用，占用跟单曲大小无关；转换途中每十首探测一次地址空间余量，快满了会主动暂停并提示。

遇到提示时：完全退出 QQ 音乐（任务栏图标也右键退出）→ 重新打开并登录 → 再点「开始转换」。已经转好的文件会自动跳过。

</details>

<details>
<summary><b>支持 Mac / Linux 吗？</b></summary>

**Windows 版**是这里发布的唯一官方版本——注入目标 QQ 音乐只有 Windows 版。

**macOS 版**由 [Dora-z](https://github.com/Dora-z/TuneFree_Mac) 独立开发维护，用的是另一套思路：不注入进程，在本机复现解密算法，新版 `musicex` 格式则读取本机 QQ 音乐的登录态向官方接口取密钥。源码、发布包、问题反馈都在他的仓库：**[github.com/Dora-z/TuneFree_Mac](https://github.com/Dora-z/TuneFree_Mac)**

Linux 目前没有人维护。

</details>

## 从源码运行

```bash
# 1. 装依赖
pip install -r requirements.txt

# 2. 把 ffmpeg.exe 放到本目录（程序会在这个目录找它）
#    Windows 版下载：https://www.gyan.dev/ffmpeg/builds/ （选 release essentials）

# 3. 启动图形界面
python app.py

# 或者用命令行（app.py 和 main.py 都行）
python app.py --cli -i "D:\下载" -o "D:\音乐" -b 320k
python main.py -i "D:\下载" -o "D:\音乐" -b 320k
```

命令行参数：

| 参数 | 说明 |
|---|---|
| `-i, --input` | 输入目录，默认当前目录 |
| `-o, --output` | 输出目录，默认 `./output`（其下自动建 `mp3` / `flac` / `ogg`） |
| `--mp3-dir` / `--flac-dir` | 分别指定 `MP3` / `FLAC` 输出位置 |
| `-b, --bitrate` | `MP3` 比特率，默认 `192k` |
| `--keep-flac` | 保留解密出的 `FLAC` |
| `--no-mp3` | 只解密不转码：`.mflac` 出 `FLAC`、`.mgg` 出 `OGG`（默认放在 `output/ogg`） |
| `--force` | 已存在的 `MP3` 也重新生成 |
| `-v, --version` | 显示版本号 |

## 项目结构

| 路径 | 作用 |
|---|---|
| `app.py` | 唯一入口：不带参数开界面，带 `--cli` 走命令行 |
| `TuneFree.py` | 图形界面主窗口与所有自绘控件（PySide6） |
| `_paper_v2.py` | 纸面主题：配色、QSS、圆角壳体与底纹绘制 |
| `_support_content.py` | 「支持作者」弹窗的文案与作者的话 |
| `miniplayer.py` | 迷你播放器小窗 |
| `player.py` / `lyrics.py` | 播放器封装（`QMediaPlayer`）、歌词匹配与缓存 |
| `hotkeys.py` | 全局媒体键（低级键盘钩子） |
| `main.py` | 命令行 / 后端：注入、解密、转码 |
| `session.py` / `hook_qq_music.js` | 进程注入封装与 Frida 解密脚本（解密核心） |
| `scanner.py` / `metainfo.py` / `coverart.py` | 扫描曲库、解析标签、找封面 |
| `coverembed.py` / `converter.py` | 封面写入与 `ffmpeg` 转码线程池 |
| `qrc_lyric.py` | `QRC` 逐字歌词解析 |
| `version.py` / `version.json` | 版本号与仓库地址；给国内用户用的更新源（经 jsDelivr） |
| `TuneFree.spec` / `pack.py` | `PyInstaller` 打包配置与一键打包脚本 |
| `docs/` | 官网（静态单页，中英双语）与 README 用的图片 |
| `发布说明-vX.md` / `发版清单.md` | 各版本说明、发版流程备忘 |

## 免责声明

本工具仅供**个人学习交流**使用，用于解密本机已合法下载的音乐文件，方便在自己拥有的设备上播放。

请勿用于传播、二次分发或商业用途。使用产生的一切法律责任由使用者自行承担。

## 许可

代码以 [MIT License](LICENSE) 开源，欢迎 fork、修改、二次开发。

需要提醒的是：MIT 授权的是**代码**，不改变上面免责声明里对**使用场景**的限制。

## 鸣谢

| 项目 / 人 | 贡献 |
|---|---|
| [Frida](https://frida.re/) | 进程注入 |
| [FFmpeg](https://ffmpeg.org/) | 音频转码 |
| [music-decryptor](https://github.com/ericjuice/music-decryptor) | 解密脚本的起点 |
| [Unlock Music](https://github.com/unlock-music/unlock-music) | 加密格式的解析经验 |
| [PyInstaller](https://pyinstaller.org/) | 打包 |
| [Dora-z/TuneFree_Mac](https://github.com/Dora-z/TuneFree_Mac) | macOS 版，独立实现，非本仓库代码 |
| **阿精** | 反馈了批量转换约百首后内存耗尽的问题，促成 3.1.3 的分块解密 |
| **GuerGuaZhang** | 提交了退出码、文件名拆分、标签优先与「只解密」的改动（PR #7/#8/#9/#10），3.1.3 采纳了其中的思路 |

## 支持与反馈

- 🐛 [提 Issue](https://github.com/zksbx/TuneFree/issues)
- 💬 QQ 群：1067975918
- ☕ [爱发电](https://ifdian.net/a/TuneFree)

<div align="center">

**觉得有用的话**

TuneFree 免费、无广告，也不会向您收费。代码要维护，版本要更新，更新渠道也要持续照看；如果觉得好用，欢迎请作者喝杯奶茶，让这份免费能走得更久。

<img src="docs/support.png" width="520" alt="左边微信赞赏码，右边支付宝收款码">

感谢您的支持，顺手[点个 Star](https://github.com/zksbx/TuneFree) 或者把工具分享给有需要的人，对我们同样是很大的帮助。

</div>

## 交流与反馈

- 使用问题、报错日志：优先 [Issue](https://github.com/zksbx/TuneFree/issues)，附上 `TuneFree_日志.txt`
- 急事、闲聊、内测：QQ 群 **1067975918**
- 邮件：**tunefree_zksbx@qq.com**

---

<div align="center">
<sub>TuneFree · 本机解密 · 不上传 · 不联网</sub>
</div>
