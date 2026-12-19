"""
multifile.py
Birden fazla dosyadan oluşan oyunlar (.m3u / .cue / .gdi).

  Oyun.m3u  →  Oyun (Disc 1).cue, Oyun (Disc 2).cue
  Oyun.cue  →  Oyun (Track 1).bin, Oyun (Track 2).bin
  Oyun.gdi  →  track01.bin, track02.raw, track03.bin

Listede yalnızca "ana" dosya (m3u/cue/gdi) gösterilir; bağlı dosyalar onunla
birlikte kopyalanır ve silinir.
"""

import os
import re

CONTAINER_EXTENSIONS = {".m3u", ".cue", ".gdi"}

_CUE_FILE_RE = re.compile(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', re.IGNORECASE)


def _read_lines(path):
    for enc in ("utf-8-sig", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read().splitlines()
        except UnicodeDecodeError:
            continue
        except OSError:
            return []
    return []


def referenced_files(path):
    """
    Bir m3u/cue/gdi dosyasının doğrudan referans verdiği dosyaların tam yolları.
    Yalnızca aynı klasörde (veya alt klasörlerinde) olan yollar döner; ../ ve
    mutlak yollar güvenlik için yok sayılır.
    """
    ext = os.path.splitext(path)[1].lower()
    base_dir = os.path.dirname(path)
    names = []

    for line in _read_lines(path):
        if ext == ".cue":
            m = _CUE_FILE_RE.match(line)
            if m:
                names.append(m.group(1) or m.group(2))
        elif ext == ".m3u":
            line = line.strip()
            if line and not line.startswith("#"):
                names.append(line)
        elif ext == ".gdi":
            m = re.match(r'^\s*\d+\s+\d+\s+\d+\s+\d+\s+(?:"([^"]+)"|(\S+))', line)
            if m:
                names.append(m.group(1) or m.group(2))

    result = []
    root = os.path.normpath(base_dir)
    for name in names:
        name = name.replace("\\", "/")
        if name.startswith("/") or ":" in name.split("/")[0]:
            continue
        full = os.path.normpath(os.path.join(root, name))
        if os.path.commonpath([full, root]) != root or full == root:
            continue
        if full not in result:
            result.append(full)
    return result


def all_companions(path, _seen=None):
    """m3u → cue → bin zincirini takip ederek tüm bağlı dosyaları döndürür."""
    if _seen is None:
        _seen = {os.path.normpath(path)}
    found = []
    for ref in referenced_files(path):
        if ref in _seen:
            continue
        _seen.add(ref)
        found.append(ref)
        if os.path.splitext(ref)[1].lower() in CONTAINER_EXTENSIONS and os.path.isfile(ref):
            found.extend(all_companions(ref, _seen))
    return found
