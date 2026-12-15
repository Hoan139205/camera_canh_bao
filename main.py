"""Điểm khởi chạy ứng dụng Camera An Toàn Gia Đình."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Giám sát camera an toàn gia đình (PySide6 + YOLO)"
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Đường dẫn file cấu hình JSON (mặc định: config/cameras.json)",
    )
    args = parser.parse_args(argv)

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print(
            "Thiếu PySide6.\n"
            "Cài đặt: pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    from app.config import AppConfig
    from app.ui.main_window import MainWindow
    from app.ui.theme import STYLESHEET

    app = QApplication([sys.argv[0]] + (argv if argv is not None else sys.argv[1:]))
    app.setApplicationName("Camera An Toàn Gia Đình")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)

    config = AppConfig.load(Path(args.config) if args.config else None)
    config.save()  # tạo file mặc định ở lần chạy đầu

    window = MainWindow(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
