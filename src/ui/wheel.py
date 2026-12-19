"""
wheel.py
Fare tekerleği olaylarını platformdan bağımsız hale getirir (tkinter gerektirmez, test edilebilir).
"""

import platform

IS_WINDOWS = platform.system() == "Windows"


def wheel_units(event, is_windows: bool = IS_WINDOWS) -> int:
    """
    Fare tekerleği olayını platformdan bağımsız satır sayısına çevirir.
    - Windows: delta 120'nin katlarıdır → çentik başına 3 satır
    - macOS:   delta küçük tam sayılardır (trackpad'de 1-10) → doğrudan kullanılır
    - Linux:   Button-4 (yukarı) / Button-5 (aşağı), delta yok
    Negatif değer yukarı kaydırır.
    """
    num = getattr(event, "num", None)
    if num == 4:
        return -3
    if num == 5:
        return 3
    delta = getattr(event, "delta", 0) or 0
    if not delta:
        return 0
    if is_windows:
        steps = int(-delta / 120 * 3)
        return steps if steps else (-1 if delta > 0 else 1)
    return int(-delta)
