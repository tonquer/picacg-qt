# -*- coding: utf-8 -*-
import copy
import os
import sys
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QBuffer, QByteArray, QEventLoop, QIODevice, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from config.setting import Setting, SettingValue
from tools.str import Str


def ensure_qapp(reload_str: bool = False) -> QApplication:
    app = QApplication.instance() or QApplication([])
    if reload_str:
        Str.Reload()
    return app


def wait_ms(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def snapshot_settings(reset_to_default: bool = False) -> list:
    snap = []
    for name in dir(Setting):
        item = getattr(Setting, name)
        if isinstance(item, SettingValue):
            snap.append((item, copy.deepcopy(item.__dict__)))
            if reset_to_default:
                item.InitValue(copy.deepcopy(item.defaultV), name)
    return snap


def restore_settings(snap: list):
    for item, state in snap:
        item.__dict__.clear()
        item.__dict__.update(state)


class SettingsGuardMixin:
    """Protect global Setting values and prevent writes to disk during tests."""

    reset_settings_to_default = False

    def setUp(self):
        super().setUp()
        self._setting_snap = snapshot_settings(reset_to_default=self.reset_settings_to_default)
        self.addCleanup(restore_settings, self._setting_snap)
        save_patch = patch.object(Setting, "SaveSettingV", return_value=None)
        save_patch.start()
        self.addCleanup(save_patch.stop)


def make_png_bytes(size=(20, 12), color=(220, 80, 40)) -> bytes:
    w, h = size
    fmt = QImage.Format_RGBA8888 if len(color) == 4 else QImage.Format_RGB888
    img = QImage(w, h, fmt)
    img.fill(QColor(*color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())


def make_striped_png(width: int = 20, height: int = 35) -> bytes:
    img = QImage(width, height, QImage.Format_RGB32)
    p = QPainter(img)
    p.fillRect(0, 0, width, 10, QColor(255, 0, 0))
    p.fillRect(0, 10, width, 10, QColor(0, 255, 0))
    p.fillRect(0, 20, width, height - 20, QColor(0, 0, 255))
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())
