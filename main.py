"""
main.py — EmuELEC ROM Manager giriş noktası
"""

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

# Proje kök dizinini Python path'e ekle
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LOG_DIR = os.path.expanduser("~/.emuelec-rom-manager")
LOG_FILE = os.path.join(LOG_DIR, "app.log")


def setup_logging():
    """Hataları ~/.emuelec-rom-manager/app.log dosyasına yazar (en fazla 3 x 1 MB)."""
    handlers = [logging.StreamHandler()]
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        handlers.append(RotatingFileHandler(LOG_FILE, maxBytes=1_000_000,
                                            backupCount=2, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )

    def log_uncaught(exc_type, exc, tb):
        logging.getLogger("uncaught").error("Yakalanmamış hata", exc_info=(exc_type, exc, tb))

    sys.excepthook = log_uncaught
    threading.excepthook = lambda a: log_uncaught(a.exc_type, a.exc_value, a.exc_traceback)


def main():
    setup_logging()
    from src.ui.main_window import MainWindow
    app = MainWindow()
    app.mainloop()


if __name__ == "__main__":
    main()
