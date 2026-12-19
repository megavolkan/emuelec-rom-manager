"""
drive_detector.py
Bağlı sürücüleri tarar ve EmuELEC yapısını tanır.
"""

import os
import sys
import platform
import re

import psutil

from src.core.multifile import CONTAINER_EXTENSIONS, all_companions

# EmuELEC/ArkOS/EmulationStation sistemlerini tanımak için kullanılan klasör isimleri
EMUELEC_SYSTEM_DIRS = {
    # Atari
    "atari2600", "atari5200", "atari7800", "atari800", "atarist", "atarilynx", "lynx",
    # Nintendo
    "nes", "famicom", "fds", "snes", "sfc", "snes-hacks", "snesmsu1", "sufami", "sgb",
    "n64", "n64dd", "nds", "gb", "gba", "gbc",
    "virtualboy", "pokemonmini", "pico",
    # Sega
    "genesis", "megadrive", "segacd", "sega32x", "saturn", "dreamcast",
    "mastersystem", "gamegear", "sg-1000", "naomi", "atomiswave",
    # Sony
    "psx", "psp", "pspminis",
    # NEC
    "pcengine", "pce", "pcenginecd", "turbografx", "turbografxcd", "tg16", "pcfx",
    # SNK
    "neogeo", "neogeocd", "ngp", "ngpc",
    # Arcade
    "mame", "mame2003", "fba", "cps1", "cps2", "cps3", "arcade", "alg", "daphne",
    # Commodore
    "c64", "c16", "c128", "amiga",
    # Diger
    "scummvm", "dos", "x68000", "pc98", "x1",
    "zxspectrum", "zx81", "msx", "msx2",
    "supergrafx", "vectrex", "3do", "coleco", "intellivision",
    "odyssey2", "channelf", "bbcmicro", "ti99", "supervision",
    "wonderswan", "wswan", "wonderswancolor", "wswanc",
    "scv", "vmac", "vmu", "vircon32", "uzebox", "lowresnx",
    "cavestory", "doom", "openbor", "easyrpg", "solarus",
    "ports", "j2me", "pico8", "puzzlescript", "tic80",
    "msumd", "wolf",
}

# Sistem klasörü olmayan (ROM içermeyen) klasörler
NON_SYSTEM_DIRS = {
    "backup", "bgmusic", "bios", "launchimages", "themes",
    "tools", "videos", "images", "media", "piece",
}

MIN_SYSTEM_MATCH = 2

# macOS'un otomatik oluşturduğu gizli dosyalar — ROM listesinde gösterilmez
IGNORED_FILENAMES = {".ds_store", "thumbs.db", "desktop.ini"}

# ROM olmadığı kesin olan dosya türleri (kayıtlar, save state'ler, resimler, notlar...)
NON_ROM_EXTENSIONS = {
    ".srm", ".sav", ".rtc", ".mcr", ".mcd", ".eep", ".sra", ".fla", ".dsv",
    ".auto", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".mp4", ".mkv", ".avi",
    ".txt", ".nfo", ".pdf", ".xml", ".json", ".bak", ".tmp", ".part", ".log",
    ".ldci", ".db",
}
_STATE_RE = re.compile(r"\.state\d*$|\.state\.auto$", re.IGNORECASE)


def _is_rom_file(filename):
    """
    Bir dosyanın ROM olup olmadığını kontrol eder.
    macOS Apple Double (._) dosyaları ve sistem dosyaları hariç tutulur.
    """
    if filename.startswith("._"):
        return False
    if filename.startswith("."):
        return False
    if filename.lower() in IGNORED_FILENAMES:
        return False
    lower = filename.lower()
    if os.path.splitext(lower)[1] in NON_ROM_EXTENSIONS:
        return False
    if _STATE_RE.search(lower):
        return False
    return True


def get_mounted_drives():
    """İşletim sistemine göre bağlı sürücüleri döndürür."""
    drives = []
    partitions = psutil.disk_partitions(all=False)

    for p in partitions:
        if _is_external_drive(p):
            try:
                usage = psutil.disk_usage(p.mountpoint)
                drives.append({
                    "mountpoint": p.mountpoint,
                    "device": p.device,
                    "fstype": p.fstype,
                    "total": usage.total,
                    "free": usage.free,
                    "label": _get_drive_label(p.mountpoint),
                })
            except (PermissionError, OSError):
                continue

    return drives


def _is_external_drive(partition):
    mp = partition.mountpoint
    system = platform.system()

    if system == "Darwin":
        return mp.startswith("/Volumes/") and mp != "/Volumes"
    elif system == "Windows":
        return _is_candidate_windows_drive(mp, partition.opts)
    elif system == "Linux":
        return mp.startswith(("/media/", "/mnt/", "/run/media/"))

    return False


def _is_candidate_windows_drive(mountpoint, opts, system_drive=None):
    """
    Windows'ta SD kart olabilecek sürücüleri seçer.
    - Sistem sürücüsü (genelde C:) hariç
    - CD/DVD ve ağ sürücüleri hariç (ağ sürücüsünde tarama dakikalarca asılı kalabilir)
    - Çıkarılabilir sürücüler kabul edilir; bazı USB kart okuyucular "fixed" görünür,
      onlar da kabul edilir. Gerçek seçimi zaten EmuELEC klasör yapısı kontrolü yapar.
    """
    if not mountpoint:
        return False
    if system_drive is None:
        system_drive = os.environ.get("SystemDrive", "C:")
    letter = mountpoint[:2].upper()
    if letter == system_drive.upper()[:2]:
        return False
    if letter in ("A:", "B:"):
        return False
    flags = {o.strip().lower() for o in (opts or "").split(",")}
    if "cdrom" in flags or "remote" in flags:
        return False
    return True


def _get_drive_label(mountpoint):
    system = platform.system()

    if system == "Darwin":
        return os.path.basename(mountpoint)
    elif system == "Windows":
        try:
            import ctypes
            volume_name = ctypes.create_unicode_buffer(1024)
            ctypes.windll.kernel32.GetVolumeInformationW(
                mountpoint, volume_name, ctypes.sizeof(volume_name),
                None, None, None, None, 0
            )
            return volume_name.value or os.path.basename(mountpoint)
        except Exception:
            return mountpoint
    else:
        return os.path.basename(mountpoint)


def detect_emuelec_drives(drives=None):
    if drives is None:
        drives = get_mounted_drives()

    emuelec_drives = []
    for drive in drives:
        result = check_emuelec_structure(drive["mountpoint"])
        if result["is_emuelec"]:
            drive["emuelec"] = result
            emuelec_drives.append(drive)

    return emuelec_drives


def check_emuelec_structure(mountpoint):
    try:
        entries = os.listdir(mountpoint)
    except (PermissionError, OSError):
        return {"is_emuelec": False, "systems": [], "games_path": None}

    found_systems = []
    for entry in entries:
        entry_lower = entry.lower()
        # Bilinen sistem olmayan klasörleri atla
        if entry_lower in NON_SYSTEM_DIRS:
            continue
        # Bilinen sistem listesinde varsa ekle
        if entry_lower in EMUELEC_SYSTEM_DIRS:
            full_path = os.path.join(mountpoint, entry)
            if os.path.isdir(full_path):
                # Klasörün gerçek adı saklanır (SNES gibi büyük harfli adlar
                # büyük/küçük harf duyarlı dosya sistemlerinde de bulunabilsin).
                found_systems.append(entry)

    is_emuelec = len(found_systems) >= MIN_SYSTEM_MATCH

    return {
        "is_emuelec": is_emuelec,
        "systems": sorted(found_systems, key=str.lower),
        "games_path": mountpoint if is_emuelec else None,
    }


def get_system_roms(games_path, system_name):
    """
    Belirtilen sistem klasöründeki ROM dosyalarını recursive olarak listeler.
    Alt klasörler de taranır, media ve sistem klasörleri hariç tutulur.
    macOS gizli dosyaları (._*, .DS_Store) ve gamelist.xml hariç tutulur.
    """
    system_path = os.path.join(games_path, system_name)

    if not os.path.isdir(system_path):
        return []

    # Taranmayacak klasörler (media + kayıt klasörleri)
    SKIP_DIRS = {
        "images", "videos", "screenshots", "thumbnails",
        "marquees", "wheels", "fanart", "boxart", "media",
        "manuals", "downloaded_images", "saves", "states",
    }

    candidates = []
    try:
        for root, dirs, files in os.walk(system_path):
            # Media klasörlerini walk'tan çıkar
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]

            for entry in files:
                if _is_rom_file(entry):
                    candidates.append(os.path.join(root, entry))
    except (PermissionError, OSError):
        pass

    # .m3u/.cue/.gdi dosyalarının bağlı dosyalarını bul; onlar ayrı satır olarak gösterilmez
    candidate_set = {os.path.normcase(os.path.normpath(p)) for p in candidates}
    companions_of = {}
    hidden = set()
    for path in candidates:
        if os.path.splitext(path)[1].lower() in CONTAINER_EXTENSIONS:
            comps = [c for c in all_companions(path)
                     if os.path.normcase(c) in candidate_set]
            companions_of[path] = comps
            hidden.update(os.path.normcase(c) for c in comps)

    roms = []
    for path in candidates:
        if os.path.normcase(os.path.normpath(path)) in hidden:
            continue
        companions = companions_of.get(path, [])
        size = 0
        for p in [path] + companions:
            try:
                size += os.path.getsize(p)
            except OSError:
                pass
        roms.append({
            "name": os.path.basename(path),
            "path": path,
            "size": size,
            "system": system_name,
            "companions": companions,
        })

    return sorted(roms, key=lambda r: r["name"].lower())


def format_size(size_bytes):
    """Byte cinsinden boyutu okunabilir formata çevirir."""
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"
