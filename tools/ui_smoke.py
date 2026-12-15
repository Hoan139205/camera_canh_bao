"""Kiểm tra giao diện ở chế độ offscreen: dựng cửa sổ, nhận khung hình, chụp ảnh.

Cách dùng:
    python tools/ui_smoke.py            # kiểm tra
    python tools/ui_smoke.py --shot     # thêm ảnh snapshots/ui_preview.png
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import AppConfig  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import STYLESHEET  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser()
    parser.add_argument("--shot", action="store_true")
    parser.add_argument("--seconds", type=float, default=6.0)
    args = parser.parse_args()

    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)

    config = AppConfig.load()
    window = MainWindow(config)
    window.resize(1500, 930)
    window.show()

    loop = QEventLoop()
    QTimer.singleShot(int(args.seconds * 1000), loop.quit)
    loop.exec()

    frames = {cid: canvas._image is not None for cid, canvas in window._canvases.items()}
    levels = dict(window._levels)
    print("Khung hình đã nhận:", frames)
    print("Trạng thái luồng:", levels)
    print("Số cảnh báo trên UI:", window.alert_list.count())

    if args.shot:
        directory = config.snapshot_dir()
        path = directory / "ui_preview.png"
        window.grab().save(str(path))
        print("Ảnh giao diện:", path)

    window.close()
    missing = [cid for cid, has_frame in frames.items() if not has_frame]
    if missing:
        print("THẤT BẠI: camera chưa có khung hình:", missing)
        return 1
    print("GIAO DIỆN KHỞI ĐỘNG VÀ NHẬN KHUNG HÌNH THÀNH CÔNG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
