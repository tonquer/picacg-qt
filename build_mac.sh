#!/bin/sh
set -e
cd src
pyinstaller --clean --onedir --name PicACG \
    --hidden-import sr_vulkan --hidden-import sr_vulkan_plugin_heif --hidden-import _cffi_backend --collect-all curl_cffi --hidden-import PySide6 --hidden-import requests \
    --hidden-import urllib3 --hidden-import websocket \
    --hidden-import config \
    --hidden-import component \
    --hidden-import server \
    --hidden-import task \
    --hidden-import tools \
    --hidden-import view \
    --add-data "db:db" \
    --strip --windowed -i Icon.icns \
    start.py
