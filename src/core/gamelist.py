"""
gamelist.py
EmuELEC gamelist.xml okuma ve yazma işlemleri.

Kurallar:
- Oyunlar uzantısız ada göre DEĞİL, gamelist'teki <path> değerine göre eşleşir
  (./Oyun.cue ile ./Oyun.bin farklı kayıtlardır, ./FF7/FF7.m3u alt klasör yolunu korur).
- Okunamayan (bozuk) bir gamelist.xml asla üzerine yazılmaz; GamelistError fırlatılır.
- Yazım atomiktir (geçici dosya + os.replace) ve öncesinde .bak yedeği alınır.
- Tüm yazımlar tek bir kilit altında yapılır; scrape, silme ve editör aynı anda
  çalışsa bile güncellemeler birbirini ezmez.
"""

import os
import shutil
import tempfile
import threading
import xml.etree.ElementTree as ET

GAMELIST_NAME = "gamelist.xml"

# gamelist kaydında media dosyası tutan alanlar
MEDIA_FIELDS = ("image", "thumbnail", "marquee", "video", "fanart",
                "boxart", "screenshot", "wheel", "manual", "titleshot", "map")

METADATA_FIELDS = ("name", "desc", "developer", "publisher", "genre",
                   "releasedate", "rating", "players")

# Aynı süreçteki tüm gamelist yazımları bu kilitten geçer
_LOCK = threading.RLock()


class GamelistError(Exception):
    """gamelist.xml okunamadı veya yazılamadı."""


# ─── YOL YARDIMCILARI ────────────────────────────────────────────────────────

def rom_rel_path(system_path: str, rom_path: str) -> str:
    """
    ROM'un gamelist'e yazılacak göreli yolu.
    /SD/psx/FF7/FF7.m3u → ./FF7/FF7.m3u
    """
    if os.path.isabs(rom_path):
        rel = os.path.relpath(rom_path, system_path)
    else:
        rel = rom_path
    rel = rel.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return f"./{rel}"


def _norm(path_text: str) -> str:
    """Karşılaştırma için normalleştirilmiş göreli yol (FAT/exFAT büyük/küçük harf duyarsız)."""
    p = (path_text or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lower()


def _gamelist_path(system_path: str) -> str:
    return os.path.join(system_path, GAMELIST_NAME)


# ─── DÜŞÜK SEVİYE OKUMA/YAZMA ────────────────────────────────────────────────

def _load_tree(system_path: str):
    """
    gamelist.xml'i yükler. Dosya yoksa boş bir ağaç döndürür.
    Dosya var ama okunamıyorsa GamelistError fırlatır (üzerine yazılmasın diye).
    """
    path = _gamelist_path(system_path)
    if not os.path.isfile(path):
        return ET.ElementTree(ET.Element("gameList"))
    try:
        return ET.parse(path)
    except (ET.ParseError, OSError) as e:
        raise GamelistError(
            f"{path} okunamadı, dosya bozuk olabilir. "
            f"Veri kaybını önlemek için değişiklik yapılmadı. ({e})"
        )


def _save_tree(tree, system_path: str):
    """Önce .bak yedeği alır, sonra geçici dosyaya yazıp atomik olarak değiştirir."""
    path = _gamelist_path(system_path)
    tmp_path = None
    try:
        if os.path.isfile(path):
            shutil.copyfile(path, path + ".bak")

        ET.indent(tree, space="  ")
        fd, tmp_path = tempfile.mkstemp(prefix=".gamelist-", suffix=".tmp",
                                        dir=system_path)
        with os.fdopen(fd, "wb") as f:
            tree.write(f, encoding="utf-8", xml_declaration=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    except OSError as e:
        raise GamelistError(f"{path} yazılamadı: {e}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _find_game(root, system_path: str, rom_path: str):
    """
    ROM'a ait <game> elemanını bulur.
    Önce tam göreli yol eşleşmesi; yoksa (eski sürümün yazdığı ./dosya kayıtları için)
    aynı uzantılı dosya adına sahip TEK bir kayıt varsa onu kabul eder.
    """
    target = _norm(rom_rel_path(system_path, rom_path))
    target_base = target.rsplit("/", 1)[-1]

    base_matches = []
    for game in root.findall("game"):
        p = _norm(_text(game, "path"))
        if not p:
            continue
        if p == target:
            return game
        if p.rsplit("/", 1)[-1] == target_base:
            base_matches.append(game)

    if len(base_matches) == 1:
        return base_matches[0]
    return None


# ─── OKUMA ───────────────────────────────────────────────────────────────────

class GamelistIndex:
    """Bir sistemin gamelist kayıtları; ROM yoluna göre hızlı arama sağlar."""

    def __init__(self, system_path: str, games: dict):
        self.system_path = system_path
        self._by_path = games                  # norm_path -> dict
        self._by_base = {}                     # dosya adı -> [dict, ...]
        for key, entry in games.items():
            self._by_base.setdefault(key.rsplit("/", 1)[-1], []).append(entry)

    def __len__(self):
        return len(self._by_path)

    def get(self, rom_path: str):
        key = _norm(rom_rel_path(self.system_path, rom_path))
        entry = self._by_path.get(key)
        if entry is not None:
            return entry
        matches = self._by_base.get(key.rsplit("/", 1)[-1], [])
        return matches[0] if len(matches) == 1 else None

    def has(self, rom_path: str) -> bool:
        return self.get(rom_path) is not None


def read_gamelist(system_path: str) -> GamelistIndex:
    """
    gamelist.xml dosyasını okur.
    Raises: GamelistError (dosya var ama bozuk)
    """
    tree = _load_tree(system_path)
    games = {}
    for game in tree.getroot().findall("game"):
        path_text = _text(game, "path")
        if not path_text:
            continue
        entry = {"path": path_text}
        for field in METADATA_FIELDS + MEDIA_FIELDS:
            entry[field] = _text(game, field)
        games[_norm(path_text)] = entry
    return GamelistIndex(system_path, games)


def get_game_metadata(system_path: str, rom_path: str) -> dict | None:
    """Tek bir ROM'un metadata'sını döndürür. Bulunamazsa None."""
    return read_gamelist(system_path).get(rom_path)


# ─── YAZMA ───────────────────────────────────────────────────────────────────

def write_game_entry(system_path: str, rom_path: str, metadata: dict,
                     image_path: str = None, clear_empty: bool = False):
    """
    gamelist.xml'e bir oyun kaydı yazar veya günceller.

    Args:
        system_path: Sistem klasörü (gamelist.xml buradadır)
        rom_path: ROM'un tam yolu (alt klasör destekli) ya da sistem klasörüne göre göreli yolu
        metadata: {name, desc, developer, publisher, genre, releasedate, rating, players}
        image_path: Kapak resminin göreli yolu (./images/...), opsiyonel
        clear_empty: True ise boş bırakılan alanlar kayıttan silinir (metadata editörü için)
    Raises: GamelistError
    """
    with _LOCK:
        tree = _load_tree(system_path)
        root = tree.getroot()

        game = _find_game(root, system_path, rom_path)
        if game is None:
            game = ET.SubElement(root, "game")

        _set_text(game, "path", rom_rel_path(system_path, rom_path))

        for field in METADATA_FIELDS:
            val = (metadata.get(field) or "").strip()
            if val:
                _set_text(game, field, val)
            elif clear_empty:
                _remove_child(game, field)

        if image_path:
            _set_text(game, "image", image_path)

        _save_tree(tree, system_path)


def remove_game_entries(system_path: str, rom_paths: list) -> list:
    """
    Verilen ROM'ların kayıtlarını tek seferde siler.

    Returns:
        Silinen kayıtların referans verdiği ve başka hiçbir kaydın kullanmadığı
        media dosyalarının tam yolları (silinmeleri güvenli olanlar).
    Raises: GamelistError
    """
    if not os.path.isfile(_gamelist_path(system_path)):
        return []

    with _LOCK:
        tree = _load_tree(system_path)
        root = tree.getroot()

        removed = []
        for rom_path in rom_paths:
            game = _find_game(root, system_path, rom_path)
            if game is not None:
                removed.append(game)
                root.remove(game)

        if not removed:
            return []

        still_used = set()
        for game in root.findall("game"):
            for field in MEDIA_FIELDS:
                v = _text(game, field)
                if v:
                    still_used.add(_norm(v))

        media = []
        for game in removed:
            for field in MEDIA_FIELDS:
                v = _text(game, field)
                if v and _norm(v) not in still_used:
                    full = resolve_media_path(system_path, v)
                    if full and full not in media:
                        media.append(full)

        _save_tree(tree, system_path)
        return media


def resolve_media_path(system_path: str, rel: str) -> str | None:
    """
    gamelist'teki göreli media yolunu tam yola çevirir.
    Sistem klasörünün dışına çıkan yollar (../, mutlak yollar) için None döner.
    """
    rel = rel.strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ":" in rel.split("/")[0]:
        return None
    base = os.path.normpath(system_path)
    full = os.path.normpath(os.path.join(base, rel))
    if full == base or os.path.commonpath([full, base]) != base:
        return None
    return full


# ─── XML YARDIMCILARI ────────────────────────────────────────────────────────

def _text(element, tag: str) -> str:
    el = element.find(tag)
    return (el.text or "").strip() if el is not None else ""


def _set_text(parent, tag: str, value: str):
    el = parent.find(tag)
    if el is None:
        el = ET.SubElement(parent, tag)
    el.text = value


def _remove_child(parent, tag: str):
    for el in parent.findall(tag):
        parent.remove(el)
