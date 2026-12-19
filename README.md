# EmuELEC ROM Manager

macOS, Windows ve Linux üzerinde çalışan, EmuELEC / ArkOS tabanlı retro oyun cihazlarının (R36S, G90 vb.) TF/SD kartlarındaki ROM'ları yöneten masaüstü uygulaması.

## Özellikler

- 🔍 SD kart otomatik tespiti (EmuELEC klasör yapısı tanıma)
- 🎮 Sistem bazlı ROM listeleme (SNES, NES, GBA, PSX...)
- 💿 Çok dosyalı oyunlar (.m3u / .cue / .gdi) tek oyun olarak gösterilir, bağlı dosyalarıyla birlikte kopyalanır ve silinir
- ➕ ROM ekleme & ➖ silme (toplu işlem, çakışma yönetimi, yarıda kalırsa eski dosyayı koruyan güvenli kopyalama)
- 🔎 ROM arama ve filtreleme
- 🖼️ Metadata & kapak resmi (IGDB entegrasyonu), elle metadata düzenleme
- 🛡️ gamelist.xml güvenliği: bozuk dosyanın üzerine yazılmaz, her yazımdan önce `.bak` yedeği alınır

## Kurulum

### Gereksinimler

- Python 3.10+
- pip

### Bağımlılıklar

```bash
pip install -r requirements.txt
```

### Çalıştırma

```bash
python main.py
```

### IGDB ayarı

Scrape için [dev.twitch.tv/console](https://dev.twitch.tv/console) adresinden bir uygulama oluşturup Client ID ve Client Secret bilgilerini uygulamadaki ⚙ Ayarlar penceresine girin.

### Testler

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

### Loglar

Hatalar `~/.emuelec-rom-manager/app.log` dosyasına yazılır.

## Geliştirme Aşamaları

- [x] Aşama 1 — Temel: Sürücü tespiti, sistem & ROM listesi
- [x] Aşama 2 — Yönetim: ROM ekle/sil, toplu işlem, arama
- [x] Aşama 3 — Metadata: gamelist.xml, IGDB scrape, metadata editörü
- [ ] Aşama 4 — Cihaz Profilleri: Çoklu cihaz, ayarlar ekranı (ayarlar penceresi var, profiller yok)
- [ ] Aşama 5 — Dağıtım: PyInstaller ile .app / .exe / binary

## Lisans

MIT
