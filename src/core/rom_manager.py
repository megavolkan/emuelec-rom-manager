"""
rom_manager.py
ROM ekleme, silme ve dosya işlemleri.
Bir ROM = dosya + Apple Double (._) + media + gamelist.xml kaydı

EmuELEC media yapısı:
  snes/images/     (media/ ara klasörü YOK)
  snes/videos/
  snes/screenshots/
  vb.
"""

import os
import shutil
import tempfile

from src.core.gamelist import GamelistError, remove_game_entries
from src.core.multifile import all_companions


ROM_EXTENSIONS = {
    "atari2600": [".a26", ".bin", ".rom"],
    "atari7800": [".a78", ".bin"],
    "c64": [".d64", ".t64", ".prg", ".p00", ".crt"],
    "dreamcast": [".cdi", ".gdi", ".chd", ".m3u"],
    "fba": [".zip", ".7z"],
    "fds": [".fds", ".zip"],
    "gamegear": [".gg", ".bin", ".zip"],
    "gb": [".gb", ".zip"],
    "gba": [".gba", ".zip"],
    "gbc": [".gbc", ".zip"],
    "genesis": [".md", ".bin", ".gen", ".zip", ".smd"],
    "mame": [".zip", ".7z"],
    "mastersystem": [".sms", ".bin", ".zip"],
    "megadrive": [".md", ".bin", ".gen", ".zip", ".smd"],
    "n64": [".z64", ".n64", ".v64", ".zip"],
    "nds": [".nds", ".zip"],
    "neogeo": [".zip", ".7z"],
    "nes": [".nes", ".zip", ".unf"],
    "ngp": [".ngp", ".zip"],
    "ngpc": [".ngc", ".zip"],
    "pce": [".pce", ".zip"],
    "pcengine": [".pce", ".zip"],
    "psp": [".iso", ".cso", ".pbp"],
    "psx": [".cue", ".m3u", ".chd", ".pbp", ".bin", ".iso", ".img"],
    "saturn": [".cue", ".m3u", ".chd", ".bin", ".iso", ".mdf"],
    "scummvm": [".zip"],
    "sega32x": [".32x", ".bin", ".zip"],
    "segacd": [".cue", ".m3u", ".chd", ".bin", ".iso"],
    "snes": [".sfc", ".smc", ".zip", ".fig"],
    "supergrafx": [".pce", ".zip"],
    "tg16": [".pce", ".zip"],
    "vectrex": [".vec", ".bin", ".zip"],
    "virtualboy": [".vb", ".zip"],
    "wonderswan": [".ws", ".zip"],
    "wonderswancolor": [".wsc", ".zip"],
    "x68000": [".dim", ".xdf", ".hdm", ".zip"],
    "zxspectrum": [".z80", ".tap", ".tzx", ".zip"],
}

DEFAULT_EXTENSIONS = [".zip", ".7z", ".bin", ".iso"]

# EmuELEC media klasörleri — sistem klasörünün direkt altında (media/ ara klasörü yok)
# Örnek: /Volumes/SD/snes/images/, /Volumes/SD/snes/videos/
MEDIA_SUBDIRS = [
    "images", "videos", "screenshots", "thumbnails",
    "marquees", "wheels", "fanart", "boxart",
]


def get_allowed_extensions(system_name):
    return ROM_EXTENSIONS.get(system_name.lower(), DEFAULT_EXTENSIONS)


def build_file_dialog_filter(system_name):
    exts = get_allowed_extensions(system_name)
    pattern = " ".join(f"*{e}" for e in exts)
    return [
        ("ROM Dosyaları", pattern),
        ("Tüm Dosyalar", "*.*"),
    ]


def _is_valid_rom_source(path):
    filename = os.path.basename(path)
    return not (filename.startswith("._") or filename.startswith("."))


# ─── APPLE DOUBLE ─────────────────────────────────────────────────────────────

def remove_apple_double(rom_path):
    apple_double = os.path.join(
        os.path.dirname(rom_path),
        f"._{os.path.basename(rom_path)}"
    )
    if os.path.isfile(apple_double):
        try:
            os.remove(apple_double)
        except Exception:
            pass


# ─── MEDIA ───────────────────────────────────────────────────────────────────

# EmuELEC/Batocera scraper'larının kullandığı ek adları: Oyun-image.png, Oyun-video.mp4 ...
MEDIA_SUFFIXES = {
    "image", "thumb", "thumbnail", "marquee", "video", "fanart", "boxart",
    "box", "boxback", "screenshot", "wheel", "titleshot", "map", "manual",
    "bezel", "cartridge", "mix",
}


def _matches_media_stem(entry_name, stem):
    """images/Oyun.jpg ya da images/Oyun-image.png gibi dosyalar stem'e aittir."""
    name = os.path.splitext(entry_name)[0].lower()
    if name == stem:
        return True
    if name.startswith(stem + "-"):
        return name[len(stem) + 1:] in MEDIA_SUFFIXES
    return False


def _stem_still_used(rom_path):
    """ROM'un klasöründe aynı uzantısız ada sahip başka bir dosya (Oyun.cue / Oyun.bin) var mı?"""
    folder = os.path.dirname(rom_path)
    stem = os.path.splitext(os.path.basename(rom_path))[0].lower()
    try:
        for entry in os.listdir(folder):
            if not _is_valid_rom_source(entry):
                continue
            if os.path.splitext(entry)[0].lower() == stem:
                return True
    except OSError:
        return True  # emin değilsek silme
    return False


def find_media_by_stem(rom_path, system_path):
    """
    gamelist'te kaydı olmayan media dosyalarını uzantısız ada göre bulur.
    Aynı ada sahip başka bir ROM hâlâ duruyorsa hiçbir şey döndürmez,
    çünkü o media diğer oyuna da ait olabilir.
    """
    if _stem_still_used(rom_path):
        return []

    stem = os.path.splitext(os.path.basename(rom_path))[0].lower()
    found = []
    for subdir in MEDIA_SUBDIRS:
        subdir_path = os.path.join(system_path, subdir)
        if not os.path.isdir(subdir_path):
            continue
        try:
            entries = os.listdir(subdir_path)
        except OSError:
            continue
        for entry in entries:
            if _matches_media_stem(entry, stem):
                found.append(os.path.join(subdir_path, entry))
    return found


def _delete_files(paths):
    results = {"deleted": [], "failed": []}
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            os.remove(path)
            results["deleted"].append(path)
            remove_apple_double(path)
        except OSError as e:
            results["failed"].append({"file": path, "error": str(e)})
    return results


def get_media_image_path(system_path: str, rom_filename: str) -> str:
    """
    ROM için kapak resmi yolunu döndürür.
    Göreli yol: ./images/RomAdı.jpg
    """
    stem = os.path.splitext(os.path.basename(rom_filename))[0]
    return f"./images/{stem}.jpg"


def get_media_image_dest(system_path: str, rom_filename: str) -> str:
    """
    ROM için kapak resmi tam disk yolunu döndürür.
    """
    stem = os.path.splitext(os.path.basename(rom_filename))[0]
    return os.path.join(system_path, "images", f"{stem}.jpg")


# ─── EKLEME ──────────────────────────────────────────────────────────────────

def _safe_copy(src, dest):
    """
    Önce hedef klasörde gizli bir geçici dosyaya kopyalar, sonra atomik olarak
    yerine koyar. Kopyalama yarıda kalırsa (kart çıkarıldı, yer bitti) mevcut
    dosya bozulmaz, geçici dosya temizlenir.
    """
    dest_dir = os.path.dirname(dest)
    fd, tmp_path = tempfile.mkstemp(prefix=".romcopy-", suffix=".tmp", dir=dest_dir)
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out, length=1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp_path, dest)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def expand_with_companions(source_paths):
    """
    Seçilen .m3u/.cue/.gdi dosyalarının bağlı dosyalarını (bin, track...) listeye ekler.
    Yalnızca kaynakla aynı klasörde (ya da altında) olan ve gerçekten var olan
    dosyalar eklenir. Alt klasördeki dosyalar şimdilik desteklenmez, çünkü
    hedefe düz kopyalanırlar ve referans bozulur.
    """
    result = []
    seen = set()
    for p in source_paths:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            result.append(p)
        for comp in all_companions(p):
            ckey = os.path.normcase(os.path.abspath(comp))
            if ckey in seen or not os.path.isfile(comp):
                continue
            if os.path.dirname(os.path.abspath(comp)) != os.path.dirname(os.path.abspath(p)):
                continue
            seen.add(ckey)
            result.append(comp)
    return result


def add_roms(source_paths, dest_system_path, conflict_callback=None):
    results = {"success": [], "failed": [], "skipped": [], "cancelled": False}

    valid_paths = [p for p in expand_with_companions(source_paths)
                   if _is_valid_rom_source(p)]

    conflicts = [
        p for p in valid_paths
        if os.path.exists(os.path.join(dest_system_path, os.path.basename(p)))
    ]
    conflict_set = set(conflicts)
    bulk_action = None
    conflicts_seen = 0

    for src in valid_paths:
        filename = os.path.basename(src)
        dest = os.path.join(dest_system_path, filename)

        if src in conflict_set:
            conflicts_seen += 1
            if bulk_action == "overwrite_all":
                action = "overwrite"
            elif bulk_action == "skip_all":
                action = "skip"
            elif conflict_callback:
                remaining = len(conflicts) - conflicts_seen
                action = conflict_callback(filename, remaining)
                if action == "overwrite_all":
                    bulk_action = "overwrite_all"
                    action = "overwrite"
                elif action == "skip_all":
                    bulk_action = "skip_all"
                    action = "skip"
                elif action == "cancel" or action is None:
                    results["cancelled"] = True
                    break
            else:
                action = "skip"

            if action == "skip":
                results["skipped"].append(filename)
                continue
            # "overwrite": mevcut dosya SİLİNMEZ; _safe_copy atomik olarak değiştirir

        try:
            _safe_copy(src, dest)
            results["success"].append(filename)
        except Exception as e:
            results["failed"].append({"file": filename, "error": str(e)})

    return results


# ─── SİLME ───────────────────────────────────────────────────────────────────

def delete_games(roms, system_path, progress_callback=None):
    """
    Oyunları siler. Sıra önemlidir:
      1. ROM dosyası silinir. Silinemezse o oyunun metadata'sına dokunulmaz.
         .m3u/.cue/.gdi oyunlarında bağlı dosyalar (bin, track...) da silinir.
      2. Silinen tüm ROM'ların gamelist kayıtları TEK yazımla kaldırılır.
      3. Kayıtların gösterdiği media + (kaydı olmayanlar için) ada göre media silinir.
    """
    results = {"success": [], "failed": []}
    total = len(roms)
    deleted = []
    errors = {}

    # 1) ROM dosyaları
    for i, rom in enumerate(roms):
        rom_path = rom["path"]
        if progress_callback:
            progress_callback(i + 1, total, os.path.splitext(rom["name"])[0])
        try:
            os.remove(rom_path)
        except FileNotFoundError:
            pass  # zaten yok; metadata temizliğine devam
        except OSError as e:
            results["failed"].append({"file": rom["name"], "error": f"rom: {e}"})
            continue
        remove_apple_double(rom_path)
        deleted.append(rom)
        errors[rom["path"]] = []

        companions = rom.get("companions")
        if companions is None:
            companions = []  # liste dışından gelen kayıt; bağlı dosyaları tahmin etme
        comp_result = _delete_files(companions)
        if comp_result["failed"]:
            errors[rom["path"]].append(
                f"bağlı dosyalar: {len(comp_result['failed'])} silinemedi")

    if not deleted:
        return results

    # 2) gamelist.xml
    media_from_gamelist = []
    try:
        media_from_gamelist = remove_game_entries(system_path, [r["path"] for r in deleted])
    except GamelistError as e:
        for r in deleted:
            errors[r["path"]].append(f"gamelist.xml güncellenemedi: {e}")

    # 3) media
    media_targets = list(media_from_gamelist)
    for r in deleted:
        for p in find_media_by_stem(r["path"], system_path):
            if p not in media_targets:
                media_targets.append(p)
    media_result = _delete_files(media_targets)
    if media_result["failed"]:
        msg = f"media: {len(media_result['failed'])} dosya silinemedi"
        for r in deleted:
            errors[r["path"]].append(msg)

    for r in deleted:
        if errors[r["path"]]:
            results["failed"].append({"file": r["name"], "error": ", ".join(errors[r["path"]])})
        else:
            results["success"].append(r["name"])

    return results
