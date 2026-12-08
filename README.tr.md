🌍 **Language:** [English](README.md) | [Türkçe](README.tr.md)

<p align="center"><img src="docs/logo.png" alt="NYXPULL logosu" width="112"></p>

# NYXPULL

**Her şeyi çek.** YouTube, TikTok, Instagram, X ve yt-dlp'nin desteklediği 1000'den fazla siteden video ve ses indiren, FFmpeg ile dönüştüren ücretsiz ve açık kaynak bir masaüstü uygulaması.

![NYXPULL: linki yapıştır, ne alacağını seç](docs/screenshots/pull-tr.png)

<details>
<summary>Diğer ekran görüntüleri</summary>

| Yörünge (indirmeler) | Arşiv |
|---|---|
| ![Canlı ilerlemeli indirme kuyruğu](docs/screenshots/orbit-tr.png) | ![İndirilen dosyalar](docs/screenshots/archive-tr.png) |

![Tarayıcı eklentisi paneli](docs/screenshots/extension-tr.png)

</details>

---

## Özellikler

- **Tek link kutusu** — Link yapıştır, pencereye sürükle-bırak ya da birden fazla linki aynı anda yapıştır
- **Video ya da ses** — MP4, MKV, WEBM, AVI · MP3, M4A, WAV, FLAC, OPUS
- **Her kalite** — En yüksek (dosya adında gerçek yükseklik yazar, ör. `_2160p`), 4K, 1440p, 1080p … 144p; ses 320 kbps'e kadar
- **Kırpma** — Videonun yalnızca bir bölümünü indir (başlangıç / bitiş, `dk:sn`)
- **SponsorBlock** — YouTube'da sponsor bölümlerini bırak, (bölüm olarak) işaretle ya da atla (varsayılan kapalı)
- **Bölümler ve etiketler** — Bölümleri, başlığı, sanatçıyı ve açıklamayı dosyaya yaz
- **Playlist** — İstediğin videoları listeden işaretle
- **Spotify** — Herkese açık bir Spotify şarkı, albüm ya da çalma listesi linki yapıştır, listeden şarkıları seç; her şarkı YouTube'da bulunup oradan indirilir (Spotify'ın kendi sesi DRM korumalıdır, ona dokunulmaz), ardından Spotify'daki ad, sanatçı, albüm, yıl ve kapak dosyaya yazılır. Çalma listelerinde ilk 100 şarkı
- **Video bulucu** — Hiçbir çıkarıcının tanımadığı bir sayfada NYXPULL sayfaya gömülü oynatıcıları (Dailymotion, YouTube, Vimeo) ve video/ses dosyalarını (`.mp4`, `.m3u8`, `.mp3` …) bulup seçmen için listeler
- **Tarayıcı eklentisi** — Tarayıcıdan çıkmadan bulunduğun sayfayı indir: video ya da ses, biçim ve kalite seç, sayfadaki videoları gör, indirmeleri canlı izle; bkz. [Tarayıcı eklentisi](#tarayıcı-eklentisi)
- **Kuyruk ("Yörünge")** — Aynı anda birden fazla indirme; her birini duraklat / devam et / iptal et / tekrar dene; aşamalar görünür (indiriliyor → birleştiriliyor → bitti)
- **Kuyruk kapanınca kaybolmaz** — Yarım kalan indirmeler uygulamayı yeniden açınca geri gelir
- **Arşiv** — Biten indirmeler küçük resimleriyle: aç, klasörde göster, ara
- **Dosya adı şablonu** — ör. `{title} - {channel}`, canlı önizlemeyle
- **Pano izleme** — Bir video linki kopyalayınca uygulama çekmeyi önerir (Windows, varsayılan kapalı)
- **Oturum ve çerezler** — Yaş sınırlı, gizli ya da Instagram içerikleri için tarayıcı oturumunu ya da `cookies.txt` dosyasını kullan; Chrome / Edge / Brave çerezleri kilitlediğinde ne yapacağın açıkça yazar
- **Motor güncellemesi** — Açılışta yeni yt-dlp sürümünü kontrol eder, tek tıkla günceller
- **Sesler** — Biten ve hata veren indirmeler için bir Windows sesi ya da kendi `.wav` / `.mp3` dosyanı seç; ses seviyesi ve deneme düğmesiyle
- **Kapatma düğmesi** — Sistem tepsisinde çalışmaya devam mı etsin, kapansın mı diye sorar ("her zaman sor" kutusuyla); Ayarlar'dan istediğin zaman değiştirebilirsin
- **Sistem tepsisi** — NYXPULL çalıştığı sürece tepside simgesi durur. Menüsü kaç indirmenin sürdüğünü gösterir; panodaki linki indirebilir, her şeyi duraklatıp sürdürebilir, indirme klasörünü, Arşiv'i ya da Ayarlar'ı açabilir, sesleri ve pano izlemeyi açıp kapatabilirsin
- **Tanıtım turu** — İlk açılışta kısa bir tur menüleri tek tek tanıtır; Ayarlar'dan yeniden izleyebilirsin
- **Altyazı, hız sınırı**
- **Dört dil** — English, Türkçe, Deutsch, Español; ilk açılışta sistem dili seçilir
- **Gizlilik** — Veri toplanmaz. Uygulama yalnızca verdiğin linklere, motor güncellemesini kontrol ederken PyPI'ye ve açarsan SponsorBlock'a bağlanır. Eklenti alıcısı yalnızca `127.0.0.1`'i dinler
- **Loglar** — `logs/app.log` ve `logs/error.log`; her gün döner, 14 gün saklanır

### Web sürümü

Aynı arayüz GitHub Pages'te de çalışır. Tarayıcılar başka sitelerden video çekmeye izin vermediği için web sürümü YouTube ve benzerlerinden indiremez, ama şunları yapar:

- bir sitenin desteklenip desteklenmediğini söyler (yt-dlp'nin yaklaşık 3.700 sitelik listesinden),
- doğrudan dosya linklerini indirir,
- **Atölye** — bilgisayarındaki bir dosyayı tarayıcının içinde dönüştürür (MP4, WEBM, MP3, WAV) ya da kırpar. Dosya cihazından çıkmaz.

---

## Sistem Gereksinimleri

| Gereksinim | Minimum |
|------------|---------|
| İşletim sistemi | Windows 10 ya da 11 (macOS ve Linux düzenli test edilmiyor) |
| Python (kaynaktan çalıştırırken) | 3.12+ |
| FFmpeg | Sistem PATH'inde olmalı |
| Node.js (isteğe bağlı) | YouTube indirmeleri daha hızlı ve sağlam olur |
| Microsoft Edge WebView2 | Windows 10/11'de hazır gelir |

---

## Kurulum

**Seçenek A: Windows uygulaması** — [Releases](https://github.com/Polinzfr/NYXPULL/releases) sayfasından `NYXPULL.exe`'yi indir ve FFmpeg'i kur (aşağıda). Python gerekmez.

**Seçenek B: kaynaktan**

```bash
git clone https://github.com/Polinzfr/NYXPULL.git
cd NYXPULL
pip install -r requirements.txt
```

**FFmpeg kurulumu** (birleştirme ve dönüştürme için gerekli):

```bash
# Windows
winget install Gyan.FFmpeg

# macOS (Homebrew)
brew install ffmpeg

# Linux (Debian/Ubuntu)
sudo apt update && sudo apt install ffmpeg
```

`ffmpeg -version` ile kontrol edebilirsin. Windows'ta kurulumdan sonra terminali kapatıp yeniden aç.

---

## Kullanım

```bash
python main.py            # yeni arayüz
python main.py --legacy   # klasik arayüz
```

1. **Çek** — linki yapıştır (ya da portala bırak) ve **ÇEK**'e bas
2. Video ya da ses, format ve kalite seç; istersen **Kırp**, **Sponsorlar**, **Bölümler + etiketler**, **Altyazı**
3. **İNDİR** düğmesine bas (playlist'te önce videoları işaretle); başka seçeneklerle yeniden basabilirsin
4. İndirmeleri **Yörünge**'de izle; biten dosyalar **Arşiv**'de
5. **Ayarlar**'da kayıt klasörü, dosya adı şablonu, çerezler, pano izleme ve motor güncellemesi var

---

## Tarayıcı eklentisi

`extension/` klasörü Chrome, Edge, Brave ve Firefox (121+) için bir tarayıcı eklentisidir. Henüz eklenti mağazalarında yok; kendin yükle:

- **Chrome / Edge / Brave:** `chrome://extensions` (ya da `edge://extensions`) sayfasını aç, **Geliştirici modu**'nu aç, **Paketlenmemiş öğe yükle**'ye bas ve `extension` klasörünü seç.
- **Firefox:** `about:debugging#/runtime/this-firefox` sayfasını aç, **Geçici Eklenti Yükle**'ye bas ve `extension/manifest.json`'ı seç (Firefox yeniden başlayana kadar kalır).

NYXPULL açıkken araç çubuğundaki NYXPULL simgesine tıkla (ya da **Alt+Shift+Y**'ye bas). Açılan panelde:

- **Bu sayfa**: Video ya da Ses, biçim ve kalite seç (bir sonraki sefere hatırlanır), sonra **İndir** (doğrudan kuyruğa eklenir, uygulama arka planda kalır; dosya hazır olunca bildirim gelir) ya da **Uygulamada aç** (uygulama öne gelir ve linki gösterir; örneğin çalma listesinden şarkı seçmek için).
- **Bu sayfada**: sayfada bulunan videolar ve ses dosyaları (gömülü YouTube, Vimeo ve Dailymotion oynatıcıları dahil), her birinin kendi indirme düğmesiyle.
- **İndirmeler**: uygulamanın indirme listesi, canlı ilerlemeyle; iptal et, biten dosyayı aç ya da klasöründe göster.

Bir sayfaya, linke ya da videoya sağ tıklayıp **NYXPULL** menüsünü kullan: **NYXPULL'da aç**, **Videoyu hemen indir** ya da **Sesi hemen indir** (paneldeki son biçimle). **Alt+Shift+M** bulunduğun sayfayı uygulamada açar. Kısayolları `chrome://extensions/shortcuts` sayfasından değiştirebilirsin (Firefox: Eklentiler › ⚙ › Eklenti kısayollarını yönet). Paneldeki **?** düğmesi kısa bir tanıtım gösterir; dil, panelin altından seçilebilir. Tarayıcılar eklentilerin adres çubuğu menüsüne bir şey eklemesine izin vermez, bazı oynatıcılar da (YouTube'unki gibi) sağ tıkta kendi menüsünü açar; oralarda paneli ya da kısayolları kullan.

Uygulama eklentiyle yalnızca bu bilgisayarda (`127.0.0.1:47251`) ve yalnızca eklentiyle konuşur, web sayfalarıyla asla; **Ayarlar › Tarayıcı eklentisinden gelen sayfaları al** ile kapatabilirsin.

---

## .exe derleme

```bash
pip install pyinstaller
python packaging/build_exe.py
```

Sonuç `dist/NYXPULL.exe`. FFmpeg pakete gömülmez.

yt-dlp güncellendikten sonra web sürümünün site listesini `python packaging/gen_supported_sites.py` ile yenile. `python packaging/screenshots.py` README ekran görüntülerini gerçek arayüzden örnek verilerle yeniden üretir (Playwright gerekir).

---

## Proje Yapısı

```
NYXPULL/
├── main.py              # Giriş noktası (yeni arayüz; klasik için --legacy)
├── core/                # Uygulama mantığı, arayüzden bağımsız
│   ├── downloader.py    # yt-dlp ve FFmpeg
│   ├── providers.py     # Platforma özel ayarlar, çerezler
│   ├── task_queue.py    # İndirme kuyruğu
│   ├── queue_store.py   # Yarım kalan indirmeleri saklar
│   ├── config.py        # Ayarlar
│   ├── i18n.py          # Çeviriler (web/i18n/*.json'u okur)
│   ├── page_scan.py     # yt-dlp'nin tanımadığı sayfalarda video/ses dosyası bulur
│   ├── spotify.py       # Spotify listesindeki şarkıları okur (YouTube'da aranır)
│   ├── history_manager.py, update_checker.py, sound_notifier.py, system.py
├── desktop/             # Masaüstü penceresi (pywebview), Python ⇄ JavaScript köprüsü, eklenti alıcısı
├── web/                 # Arayüz (HTML, CSS, JS), çeviriler, Atölye (lab.js, vendor/)
├── extension/           # Tarayıcı eklentisi (Chrome, Edge, Firefox)
├── legacy/              # Klasik CustomTkinter arayüzü
├── packaging/           # .exe derleme betiği, eklenti simgeleri, README ekran görüntüleri, site listesi üreticisi
├── tests/               # Birim testleri: python -m unittest discover tests
├── requirements.txt
├── README.md / README.tr.md
└── LICENSE
```

---

## Teknolojiler

| Katman | Teknoloji |
|--------|-----------|
| Arayüz | [pywebview](https://pywebview.flowrl.com/) içinde HTML, CSS, JavaScript (Windows'ta WebView2) |
| İndirme | [yt-dlp](https://github.com/yt-dlp/yt-dlp) ve `yt-dlp-ejs` |
| Dönüştürme | [FFmpeg](https://ffmpeg.org/) (sistem) |
| Sponsor bölümleri | yt-dlp üzerinden [SponsorBlock](https://sponsor.ajay.app/) (isteğe bağlı) |
| Atölye (web) | [Mediabunny](https://mediabunny.dev/) (MPL-2.0, `web/vendor/` içinde) |
| Klasik arayüz | [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) |
| Görüntü | [Pillow](https://python-pillow.org/) |
| İsteğe bağlı | [curl_cffi](https://github.com/yifeikong/curl_cffi), [pystray](https://github.com/moses-palmer/pystray), [pygame](https://www.pygame.org/), [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) |

---

## Katkıda Bulunma

1. Fork yap
2. Bir branch aç (`git checkout -b feature/yeni-ozellik`)
3. Değişikliklerini commit et
4. Pull Request aç

---

## Lisans

MIT, bkz. [LICENSE](LICENSE).

---

## Sorumluluk Reddi

Yalnızca indirme hakkın olan içerikleri indir. Platformların kullanım şartlarına ve telif hakkı sahiplerinin haklarına saygı göster.
