<div align="center">
  <img src="res/icon/logo_round.png" width="110" height="110" alt="PicACG Logo" />
  <h1>PicACG-qt（哔咔漫画桌面客户端）</h1>
  <p>基于 PySide6 (Qt 6) 构建的跨平台哔咔漫画桌面客户端，支持 Windows、macOS 与 Linux</p>

  <p>
    <strong>简体中文</strong> | <a href="README_EN.md">English</a>
  </p>

  <p>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/tonquer/picacg-qt" alt="License" /></a>
    <a href="https://github.com/tonquer/picacg-qt/actions/workflows/CI.yml"><img src="https://img.shields.io/github/actions/workflow/status/tonquer/picacg-qt/CI.yml?branch=main&label=CI" alt="CI" /></a>
    <a href="https://github.com/tonquer/picacg-qt/releases"><img src="https://img.shields.io/github/v/release/tonquer/picacg-qt" alt="Release" /></a>
    <a href="https://github.com/tonquer/picacg-qt/releases"><img src="https://img.shields.io/github/downloads/tonquer/picacg-qt/total" alt="Downloads" /></a>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/GUI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white" alt="PySide6" />
  </p>
</div>

> [!NOTE]
> 本项目仅供技术学习与研究使用，请勿用于其他用途。如果觉得有帮助，欢迎点一个 **Star** 支持；使用中遇到问题或有功能建议，欢迎提交 [Issue](https://github.com/tonquer/picacg-qt/issues)。

---

## ✨ 功能特性

- **完整客户端体验**：已实现大部分功能。
- **沉浸式漫画阅读器**：内置 **7 种阅读模式**（上下滚动、左右单页、左右双页、右左双页、左右滚动、右左滚动、等宽模式），支持双页对齐、平滑滚动、切页动画、缩放与自动翻页，以及本地漫画导入（文件夹 / ZIP / 多章节 / 拖拽导入）与离线阅读。
- **AI 图像超分（Vulkan 加速）**：集成 [`sr-vulkan`](https://github.com/moecodelab/sr-ncnn-vulkan) 引擎（GPU Vulkan 加速，支持 CPU 回退），兼容[`多系列模型`](https://github.com/moecodelab/sr-ncnn-vulkan-models)；支持阅读实时超分、下载后自动超分、单图多模型对比工具，以及**批量超分与格式转换工具**（支持 PNG / JPG / WebP / GIF / APNG / JXL / AVIF / HEIF 等格式）。
- **下载与 NAS 同步**：支持多线程批量下载、超时自动重试、自定义保存目录格式；可将漫画备份同步至 **WebDAV**、**SMB / SMBv3** 或本地目录。
- **网络与代理优化**：支持 HTTP / SOCKS5 / 系统代理、多路分流与自动测速、优选 CDN IP（支持 IPv4 / IPv6）、DoH 与 ECH。
- **现代桌面体验**：支持深色 / 浅色（及跟随系统）主题，支持系统托盘最小化、离线书库检索，以及配置与状态数据库一键备份恢复。

---

## 🚀 安装与使用

前往 [Releases](https://github.com/tonquer/picacg-qt/releases) 页面下载对应平台的最新安装包：

### Windows (x64)

1. 下载 `bika_*_windows_x64.7z` 并解压到任意目录。
2. 运行目录内的 `start.exe` 即可使用。
3. **版本升级**：下载新版本直接覆盖原目录即可（配置与状态库保存在目录内的 `data/` 下，不会丢失）。
4. **AI 超分依赖**：如无法初始化超分引擎或提示缺少 DLL，请更新显卡驱动并安装：
   - [Microsoft Visual C++ 运行库 (x64)](https://download.visualstudio.microsoft.com/download/pr/366c0fb9-fe05-4b58-949a-5bc36e50e370/015EDD4E5D36E053B23A01ADB77A2B12444D3FB6ECCEFE23E3A8CD6388616A16/VC_redist.x64.exe)
   - [Vulkan Runtime (x64)](https://sdk.lunarg.com/sdk/download/1.4.313.0/windows/VulkanRT-X64-1.4.313.0-Installer.exe)

### macOS (Apple Silicon & Intel 通用包)

1. 下载 `bika_*_macos_universal2.dmg`（原生支持 M 系列芯片与 Intel 芯片）。
2. 双击挂载 `.dmg` 镜像，将 `PicACG.app` 拖入 **应用程序 (Applications)** 文件夹。
3. 从启动台或应用程序目录打开 `PicACG`。
   - 若系统提示“无法验证开发者 / 应用已损坏”，可在终端执行：
     ```bash
     xattr -cr /Applications/PicACG.app
     ```

### Linux (x64)

根据发行版选择 **AppImage** 或 **deb** 安装包：

- **AppImage（通用，推荐）**：按系统 glibc 版本下载 `bika_*_linux-glibc2.28.AppImage` 或 `bika_*_linux-glibc2.39.AppImage`：
  ```bash
  chmod +x bika_*_linux-*.AppImage
  ./bika_*_linux-*.AppImage
  ```
- **deb（Ubuntu / Deepin / UOS）**：下载对应的 `*_ubuntu_amd64.deb` 或 `*_uos_amd64.deb` 后安装：
  ```bash
  sudo apt install ./bika_*_amd64.deb
  ```
- **AI 超分依赖**：如需启用 Vulkan GPU 超分，请确保设备支持 Vulkan 并安装驱动：
  ```bash
  sudo apt install mesa-vulkan-drivers
  ```

---

## ⚙️ 常见问题与进阶配置

| 主题 | 说明与链接 |
| :--- | :--- |
| **代理与分流设置** | 详细说明请查看 [Discussions #48](https://github.com/tonquer/picacg-qt/discussions/48) |
| **超分 / Waifu2x 配置** | 使用指南请查看 [Discussions #76](https://github.com/tonquer/picacg-qt/discussions/76) |
| **扩展超分模型下载** | 更多开源模型可从 [sr-ncnn-vulkan-models](https://github.com/moecodelab/sr-ncnn-vulkan-models) 获取，并在「设置 → 超分设置」中指定 `models` 目录 |
| **数据与配置目录** | Windows 位于程序目录的 `data/`（日志位于 `logs/`）；macOS / Linux 遵循 XDG 规范，分别位于 `~/.config/picacg-qt`、`~/.local/share/picacg-qt` 与 `~/.local/state/picacg-qt` |

---

## 🛠️ 本地运行与编译

### 从源码运行

环境要求：**Python 3.10+**（推荐 **Python 3.11**）。

```bash
# 1. 克隆仓库并安装依赖
git clone https://github.com/tonquer/picacg-qt.git
cd picacg-qt
pip install -r src/requirements.txt

# 2. 生成 Qt 资源文件 src/images_rc.py（首次运行必需）
python script/build_qrc.py

# 3. 启动客户端
python src/start.py
```

> [!TIP]
> Linux 最小化环境如缺少 Qt 图形库，可先安装：
> `sudo apt install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`
>
> 运行单元测试：`QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v`。更多开发与构建管线说明见 [AGENTS.md](AGENTS.md)。

### 使用 GitHub Actions 云端打包

1. Fork 本仓库，进入 **Actions → release**，点击 **Run workflow** 并勾选需要打包的系统与架构：

   ![GitHub Actions Release Workflow](https://github.com/user-attachments/assets/a5725899-6ab6-4c5c-9d13-8ceaef2e6892)

2. 构建完成后在 [GitHub Actions](https://github.com/tonquer/picacg-qt/actions) 页面下载对应的打包产物。

---

## 📦 作者的其他项目

[![JMComic-qt](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt)](https://github.com/tonquer/JMComic-qt)
[![ehentai-qt](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=ehentai-qt)](https://github.com/tonquer/ehentai-qt)

---

## 🙏 鸣谢

感谢以下优秀的开源项目为本项目提供灵感与技术支持：

### AI 超分引擎与模型
[![sr-vulkan](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=sr-vulkan)](https://github.com/moecodelab/sr-ncnn-vulkan)
[![sr-ncnn-vulkan-models](https://github-readme-stats-fast.vercel.app/api/pin/?username=moecodelab&repo=sr-ncnn-vulkan-models)](https://github.com/moecodelab/sr-ncnn-vulkan-models)

### Qt 组件、样式与平滑滚动
[![PyQt](https://github-readme-stats-fast.vercel.app/api/pin/?username=PyQt5&repo=PyQt)](https://github.com/PyQt5/PyQt)
[![PyQtClient](https://github-readme-stats-fast.vercel.app/api/pin/?username=PyQt5&repo=PyQtClient)](https://github.com/PyQt5/PyQtClient)
[![qt-material](https://github-readme-stats-fast.vercel.app/api/pin/?username=UN-GCPDS&repo=qt-material)](https://github.com/UN-GCPDS/qt-material)
[![QSS-Skin-Builder](https://github-readme-stats-fast.vercel.app/api/pin/?username=satchelwu&repo=QSS-Skin-Builder)](https://github.com/satchelwu/QSS-Skin-Builder)
[![Groove](https://github-readme-stats-fast.vercel.app/api/pin/?username=zhiyiYo&repo=Groove)](https://github.com/zhiyiYo/Groove)

---

## 📄 开源协议

本项目基于 [GNU Lesser General Public License v3.0 (LGPL-3.0)](LICENSE) 开源。
