"""
drive_detector.py
Bağlı sürücüleri tarar ve EmuELEC yapısını tanır.
"""

import os
import sys
import platform
import psutil

# EmuELEC/ArkOS/EmulationStation sistemlerini tanımak için kullanılan klasör isimleri
EMUELEC_SYSTEM_DIRS = {
    # Atari
    "atari2600", "atari5200", "atari7800", "atari800", "atarist", "atarlynx", "lynx",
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
    if filename.lower() == "gamelist.xml":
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
        drive_letter = mp[0].upper() if mp else ""
        return drive_letter not in ("A", "B", "C")
    elif system == "Linux":
        return mp.startswith(("/media/", "/mnt/", "/run/media/"))

    return False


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
                found_systems.append(entry_lower)

    is_emuelec = len(found_systems) >= MIN_SYSTEM_MATCH

    return {
        "is_emuelec": is_emuelec,
        "systems": sorted(found_systems),
        "games_path": mountpoint if is_emuelec else None,
    }


def get_system_roms(games_path, system_name):
    """
    Belirtilen sistem klasöründeki ROM dosyalarını recursive olarak listeler.
    Alt klasörler de taranr, media ve sistem klasörleri hariç tutulur.
    macOS gizli dosyaları (._*, .DS_Store) ve gamelist.xml hariç tutulur.
    """
    system_path = os.path.join(games_path, system_name)

    if not os.path.isdir(system_path):
        return []

    # Taranmayacak klasörler (media + sistem klasörleri)
    SKIP_DIRS = {
        "images", "videos", "screenshots", "thumbnails",
        "marquees", "wheels", "fanart", "boxart", "media",
    }

    roms = []
    try:
        for root, dirs, files in os.walk(system_path):
            # Media klasörlerini walk'tan çıkar
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]

            for entry in files:
                if not _is_rom_file(entry):
                    continue
                full_path = os.path.join(root, entry)
                try:
                    size = os.path.getsize(full_path)
                except OSError:
                    size = 0
                roms.append({
                    "name": entry,
                    "path": full_path,
                    "size": size,
                    "system": system_name,
                })
    except (PermissionError, OSError):
        pass

    return sorted(roms, key=lambda r: r["name"].lower())


def format_size(size_bytes):
    """Byte cinsinden boyutu okunabilir formata çevirir."""
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"
