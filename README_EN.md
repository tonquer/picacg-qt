<div align="center">
  <img src="res/icon/logo_round.png" width="110" height="110" alt="PicACG Logo" />
  <h1>PicACG-qt</h1>
  <p>A cross-platform desktop client for PicACG built with PySide6 (Qt 6) for Windows, macOS, and Linux</p>

  <p>
    <a href="README.md">简体中文</a> | <strong>English</strong>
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
> This project is intended for technical learning and research only. Please do not use it for any other purpose. If you find it helpful, consider giving it a **Star**! Feel free to open an [Issue](https://github.com/tonquer/picacg-qt/issues) if you encounter any problems.

---

## ✨ Features

- **Full-Featured Client**: Implements most PicACG features.
- **Immersive Comic Reader**: **7 reading modes** (vertical scroll, single page, double page LTR/RTL, horizontal scroll LTR/RTL, equal-width mode) with double-page alignment, smooth scrolling, page-turn animations, zoom & auto-paging, offline reading, and local comic import (folders, ZIP archives, multi-chapter comics, and drag-and-drop).
- **AI Super-Resolution (Vulkan Accelerated)**: Powered by the [`sr-vulkan`](https://github.com/moecodelab/sr-ncnn-vulkan) engine (GPU Vulkan acceleration with CPU fallback), compatible with [multiple model series](https://github.com/moecodelab/sr-ncnn-vulkan-models). Includes real-time reader upscaling, post-download auto upscaling, single-image multi-model comparison, and a **batch super-resolution & format conversion tool** (PNG / JPG / WebP / GIF / APNG / JXL / AVIF / HEIF, etc.).
- **Downloads & NAS Backup**: Multi-threaded batch downloading, automatic retry on timeout, customizable folder naming, and automatic sync/backup to **WebDAV**, **SMB / SMBv3**, or local directories.
- **Network & Proxy Controls**: Supports HTTP, SOCKS5, and system proxies, multi-route speed testing, custom CDN IP selection (IPv4 / IPv6), DoH, and ECH.
- **Modern Desktop Experience**: Supports Dark / Light / System themes, system tray minimization, offline library search, and one-click backup/restore for settings and local state databases.

---

## 🚀 Installation & Usage

Download the latest release for your platform from [GitHub Releases](https://github.com/tonquer/picacg-qt/releases):

### Windows (x64)

1. Download `bika_*_windows_x64.7z` and extract it to a folder of your choice.
2. Run `start.exe`.
3. **Updating**: Download the latest release and overwrite the existing folder (settings and local state databases live inside `data/` and will be preserved).
4. **AI Super-Resolution Runtime**: If the upscaler fails to initialize or reports missing DLLs, update your graphics driver and install:
   - [Microsoft Visual C++ Redistributable (x64)](https://download.visualstudio.microsoft.com/download/pr/366c0fb9-fe05-4b58-949a-5bc36e50e370/015EDD4E5D36E053B23A01ADB77A2B12444D3FB6ECCEFE23E3A8CD6388616A16/VC_redist.x64.exe)
   - [Vulkan Runtime (x64)](https://sdk.lunarg.com/sdk/download/1.4.313.0/windows/VulkanRT-X64-1.4.313.0-Installer.exe)

### macOS (Universal2 — Apple Silicon & Intel)

1. Download `bika_*_macos_universal2.dmg` (native support for both Apple Silicon M-series and Intel Macs).
2. Open the `.dmg` image and drag `PicACG.app` into your **Applications** folder.
3. Launch `PicACG` from Launchpad or Applications.
   - If macOS warns about an unidentified developer or damaged app, run:
     ```bash
     xattr -cr /Applications/PicACG.app
     ```

### Linux (x64)

Choose either the **AppImage** or **deb** package depending on your distribution:

- **AppImage (Recommended)**: Download `bika_*_linux-glibc2.28.AppImage` or `bika_*_linux-glibc2.39.AppImage` according to your system's glibc version:
  ```bash
  chmod +x bika_*_linux-*.AppImage
  ./bika_*_linux-*.AppImage
  ```
- **deb (Ubuntu / Deepin / UOS)**: Download `*_ubuntu_amd64.deb` or `*_uos_amd64.deb` and install:
  ```bash
  sudo apt install ./bika_*_amd64.deb
  ```
- **AI Super-Resolution Driver**: To use Vulkan GPU acceleration, make sure your GPU supports Vulkan and install the Vulkan drivers:
  ```bash
  sudo apt install mesa-vulkan-drivers
  ```

---

## ⚙️ Guides & FAQ

| Topic | Details & Links |
| :--- | :--- |
| **Proxy & Routing** | See [Discussions #48](https://github.com/tonquer/picacg-qt/discussions/48) |
| **Super-Resolution / Waifu2x** | See [Discussions #76](https://github.com/tonquer/picacg-qt/discussions/76) |
| **Extra SR Models** | Download additional models from [sr-ncnn-vulkan-models](https://github.com/moecodelab/sr-ncnn-vulkan-models) and set the `models` directory under **Settings → Super-Resolution** |
| **Data & Config Paths** | Windows: `data/` (and `logs/`) inside the app directory. macOS / Linux: XDG standard paths (`~/.config/picacg-qt`, `~/.local/share/picacg-qt`, and `~/.local/state/picacg-qt`) |

---

## 🛠️ Running from Source & Building

### Run from Source

Requires **Python 3.10+** (**Python 3.11** recommended).

```bash
# 1. Clone the repository and install dependencies
git clone https://github.com/tonquer/picacg-qt.git
cd picacg-qt
pip install -r src/requirements.txt

# 2. Compile Qt resources (generates src/images_rc.py, required before first run)
python script/build_qrc.py

# 3. Launch the application
python src/start.py
```

> [!TIP]
> On minimal Linux environments, install the required Qt system libraries first:
> `sudo apt install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`
>
> Run unit tests with: `QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v`. See [AGENTS.md](AGENTS.md) for developer workflow details.

### Build with GitHub Actions

1. Fork this repository, open **Actions → release**, click **Run workflow**, and select the target platforms and architectures:

   ![GitHub Actions Release Workflow](https://github.com/user-attachments/assets/a5725899-6ab6-4c5c-9d13-8ceaef2e6892)

2. Download the build artifacts from the [GitHub Actions](https://github.com/tonquer/picacg-qt/actions) page once completed.

---

## 📦 Related Projects

[![JMComic-qt](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt)](https://github.com/tonquer/JMComic-qt)
[![ehentai-qt](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=ehentai-qt)](https://github.com/tonquer/ehentai-qt)

---

## 🙏 Acknowledgements

Special thanks to the following open-source projects:

### AI Super-Resolution
[![sr-vulkan](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=sr-vulkan)](https://github.com/moecodelab/sr-ncnn-vulkan)

### Qt Components, Themes & Smooth Scrolling
[![PyQt](https://github-readme-stats-fast.vercel.app/api/pin/?username=PyQt5&repo=PyQt)](https://github.com/PyQt5/PyQt)
[![PyQtClient](https://github-readme-stats-fast.vercel.app/api/pin/?username=PyQt5&repo=PyQtClient)](https://github.com/PyQt5/PyQtClient)
[![qt-material](https://github-readme-stats-fast.vercel.app/api/pin/?username=UN-GCPDS&repo=qt-material)](https://github.com/UN-GCPDS/qt-material)
[![QSS-Skin-Builder](https://github-readme-stats-fast.vercel.app/api/pin/?username=satchelwu&repo=QSS-Skin-Builder)](https://github.com/satchelwu/QSS-Skin-Builder)
[![Groove](https://github-readme-stats-fast.vercel.app/api/pin/?username=zhiyiYo&repo=Groove)](https://github.com/zhiyiYo/Groove)

---

## 📄 License

This project is licensed under the [GNU Lesser General Public License v3.0 (LGPL-3.0)](LICENSE).
