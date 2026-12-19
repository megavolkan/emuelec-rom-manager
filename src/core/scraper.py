"""
scraper.py
IGDB API entegrasyonu.
ROM metadata ve kapak resmi çekme işlemleri.
"""

import difflib
import os
import re
import threading
import time

import requests

# IGDB API sabitleri
IGDB_CLIENT_ID     = ""  # Ayarlardan gelecek
IGDB_CLIENT_SECRET = ""  # Ayarlardan gelecek
TWITCH_TOKEN_URL   = "https://id.twitch.tv/oauth2/token"
IGDB_API_BASE      = "https://api.igdb.com/v4"

REQUEST_TIMEOUT    = (10, 30)   # (bağlantı, okuma) saniye
IMAGE_TIMEOUT      = (10, 60)
MIN_REQUEST_GAP    = 0.26       # IGDB limiti: saniyede 4 istek
MAX_RETRIES        = 3          # 429 / 5xx / bağlantı hatası için

GAME_FIELDS = (
    "name, summary, first_release_date, involved_companies.company.name, "
    "involved_companies.developer, involved_companies.publisher, "
    "genres.name, cover.image_id, rating, game_modes.name"
)

# EmuELEC sistem adı → IGDB platform ID
PLATFORM_IDS = {
    "atari2600":      59,
    "atari7800":      60,
    "c64":            15,
    "dreamcast":      23,
    "gamegear":       35,
    "gb":             33,
    "gba":            24,
    "gbc":            22,
    "genesis":        29,
    "mastersystem":   64,
    "megadrive":      29,
    "n64":            4,
    "nds":            20,
    "neogeo":         80,
    "nes":            18,
    "ngp":            119,
    "ngpc":           120,
    "pce":            128,
    "pcengine":       128,
    "psp":            38,
    "psx":            7,
    "saturn":         32,
    "sega32x":        30,
    "segacd":         78,
    "snes":           19,
    "tg16":           128,
    "virtualboy":     87,
    "wonderswan":     57,
    "wonderswancolor":123,
}


class ScraperError(Exception):
    pass


class IGDBScraper:
    """IGDB API istemcisi."""

    def __init__(self, client_id: str, client_secret: str):
        self.client_id     = client_id
        self.client_secret = client_secret
        self._access_token = None
        self._session      = requests.Session()
        self._rate_lock    = threading.Lock()
        self._last_request = 0.0

    # ─── HTTP ────────────────────────────────────────────────────────────────

    def _throttle(self):
        """İstekler arasında en az MIN_REQUEST_GAP bırakır (thread-safe)."""
        with self._rate_lock:
            wait = self._last_request + MIN_REQUEST_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()

    def _get_token(self) -> str:
        """Twitch OAuth token alır (cache'li)."""
        if self._access_token:
            return self._access_token

        r = self._session.post(TWITCH_TOKEN_URL, params={
            "client_id":     self.client_id,
            "client_secret": self.client_secret,
            "grant_type":    "client_credentials",
        }, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        self._access_token = r.json()["access_token"]
        return self._access_token

    def _headers(self) -> dict:
        return {
            "Client-ID":     self.client_id,
            "Authorization": f"Bearer {self._get_token()}",
        }

    def _query(self, endpoint: str, body: str) -> list:
        """
        IGDB'ye sorgu gönderir.
        - Hız limitine uyar, 429 ve 5xx'te artan beklemeyle tekrar dener.
        - 401'de token'ı bir kez yeniler.
        Raises: ScraperError
        """
        token_refreshed = False
        attempt = 0
        while True:
            self._throttle()
            try:
                r = self._session.post(
                    f"{IGDB_API_BASE}/{endpoint}",
                    headers=self._headers(),
                    data=body.encode("utf-8"),
                    timeout=REQUEST_TIMEOUT,
                )
            except requests.RequestException as e:
                attempt += 1
                if attempt > MAX_RETRIES:
                    raise ScraperError(f"Bağlantı hatası: {e}")
                time.sleep(2 ** attempt)
                continue

            if r.status_code == 401 and not token_refreshed:
                self._access_token = None
                token_refreshed = True
                continue

            if r.status_code == 429 or r.status_code >= 500:
                attempt += 1
                if attempt > MAX_RETRIES:
                    raise ScraperError(f"API hatası: HTTP {r.status_code} (çok fazla istek)")
                retry_after = r.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 2 ** attempt
                time.sleep(min(delay, 30))
                continue

            if not r.ok:
                raise ScraperError(f"API hatası: HTTP {r.status_code} {r.text[:200]}")

            try:
                return r.json()
            except ValueError:
                raise ScraperError("API geçersiz yanıt döndürdü")

    # ─── PUBLIC ──────────────────────────────────────────────────────────────

    def test_credentials(self) -> bool:
        """Client ID ve Secret'ı doğrular."""
        try:
            self._access_token = None  # Token cache'i temizle
            self._get_token()
            return True
        except Exception:
            return False

    def scrape_rom(self, rom_path: str, system_name: str) -> "IGDBResult":
        """
        ROM dosya adından oyun adını çıkarıp IGDB'de arar.
        Önce platform filtreli, bulunamazsa filtresiz arar; sonuçlar arasından
        adı dosya adına en çok benzeyeni seçer.
        Raises: ScraperError
        """
        platform_id = PLATFORM_IDS.get(system_name.lower())
        search_name = _clean_rom_name(os.path.basename(rom_path))

        if not search_name:
            raise ScraperError("Oyun adı çıkarılamadı")

        games = []
        if platform_id:
            games = self._query("games", _build_search_query(search_name, platform_id))
        if not games:
            games = self._query("games", _build_search_query(search_name, None))
        if not games:
            raise ScraperError("Oyun bulunamadı")

        return IGDBResult(_pick_best_match(games, search_name))

    def download_image(self, image_id: str, dest_path: str,
                       size: str = "cover_big") -> bool:
        """
        IGDB kapak resmini indirir (önce geçici dosyaya, sonra yerine koyar).
        size: thumb, cover_small, cover_big, screenshot_med, screenshot_big
        """
        url = f"https://images.igdb.com/igdb/image/upload/t_{size}/{image_id}.jpg"
        tmp_path = dest_path + ".part"
        try:
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            r = self._session.get(url, timeout=IMAGE_TIMEOUT)
            r.raise_for_status()
            with open(tmp_path, "wb") as f:
                f.write(r.content)
            os.replace(tmp_path, dest_path)
            return True
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            return False


def _escape_query_string(value: str) -> str:
    """Apicalypse sorgusundaki string için ters eğik çizgi ve tırnakları kaçırır."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _build_search_query(search_name: str, platform_id) -> str:
    query = f'search "{_escape_query_string(search_name)}"; fields {GAME_FIELDS};'
    if platform_id:
        query += f" where platforms = ({int(platform_id)});"
    query += " limit 10;"
    return query


def _normalize_title(title: str) -> str:
    t = title.lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    t = re.sub(r"^(the|a|an) ", "", t.strip())
    return t.strip()


def _pick_best_match(games: list, search_name: str) -> dict:
    """IGDB sonuçlarından adı arama adına en çok benzeyeni döndürür (eşitlikte ilk sırayı korur)."""
    target = _normalize_title(search_name)
    best, best_score = games[0], -1.0
    for g in games:
        score = difflib.SequenceMatcher(None, target, _normalize_title(g.get("name", ""))).ratio()
        if score > best_score:
            best, best_score = g, score
    return best


class IGDBResult:
    """Bir ROM için çekilen IGDB metadata."""

    def __init__(self, data: dict):
        self._data = data

    @property
    def name(self) -> str:
        return self._data.get("name", "")

    @property
    def description(self) -> str:
        return self._data.get("summary", "")

    @property
    def developer(self) -> str:
        companies = self._data.get("involved_companies", [])
        for c in companies:
            if c.get("developer"):
                return c.get("company", {}).get("name", "")
        return ""

    @property
    def publisher(self) -> str:
        companies = self._data.get("involved_companies", [])
        for c in companies:
            if c.get("publisher"):
                return c.get("company", {}).get("name", "")
        return ""

    @property
    def genre(self) -> str:
        genres = self._data.get("genres", [])
        if genres:
            return genres[0].get("name", "")
        return ""

    @property
    def release_date(self) -> str:
        ts = self._data.get("first_release_date")
        if not ts:
            return ""
        from datetime import datetime, timezone
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        return dt.strftime("%Y%m%dT000000")

    @property
    def rating(self) -> str:
        r = self._data.get("rating")
        if r is None:
            return ""
        return str(round(r / 100, 2))

    @property
    def players(self) -> str:
        return ""

    @property
    def cover_image_id(self) -> str | None:
        cover = self._data.get("cover")
        if not cover:
            return None
        return cover.get("image_id")

    def to_gamelist_dict(self) -> dict:
        return {
            "name":        self.name,
            "desc":        self.description,
            "developer":   self.developer,
            "publisher":   self.publisher,
            "genre":       self.genre,
            "releasedate": self.release_date,
            "rating":      self.rating,
            "players":     self.players,
        }


def _clean_rom_name(filename: str) -> str:
    """
    ROM dosya adından arama için temiz bir oyun adı çıkarır.
    'Super Mario World (USA) (Rev 1).sfc' → 'Super Mario World'
    """
    # Uzantıyı kaldır
    name = os.path.splitext(filename)[0]
    # Parantez içindeki bölgeleri, revizyonları vb. kaldır
    name = re.sub(r'\([^)]*\)', '', name)
    name = re.sub(r'\[[^\]]*\]', '', name)
    # Alt çizgileri boşluğa çevir (Super_Mario_World.sfc)
    name = name.replace("_", " ")
    # Çoklu boşlukları temizle
    name = re.sub(r'\s+', ' ', name).strip()
    # No-Intro biçimi: "Legend of Zelda, The - A Link to the Past" → "The Legend of Zelda - A Link to the Past"
    m = re.match(r"^(.*?), (The|A|An)(\b.*)$", name)
    if m:
        name = f"{m.group(2)} {m.group(1)}{m.group(3)}"
    return name.strip(" -")
