# Faz 1 — Çalıştırma rehberi (Windows 11, PowerShell)

Faz 1'in Windows'ta çalıştırılan adımları. Her adımda: ne yapılır, neden, beklenen çıktı ve "sorun varsa ne görürüm".
Mimari: [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 3 (B'nin uygulaması 3.9, C'ninki 3.10). Kararlar ve kabul ölçütü: [kararlar.md](kararlar.md). Sonuçlar [olcumler.md](olcumler.md)'ye yazılır.

| Araç | Ne yapar |
|---|---|
| `tools/render_offline.py` | (A) Senaryo → WAV + spektrogram, τ tablosu, ölü bölge raporu. Ses kartı kullanmaz. |
| `tools/engine_probe.py` | (B) Gerçek ses motorunu arayüzsüz çalıştırır; üç yük senaryosunda kayıp blok, callback süresi ve callback aralığı. `--reanalyze` kayıtlı `.npz` dosyalarını (C'ninkiler dahil) ses kartı olmadan yeniden değerlendirir. |
| `tools/mouse_theremin.py` | (C) Fareyle çalınan theremin: OpenCV penceresi, kamera simülasyonu, otomatik çalma, A/B ve kör ABX, canlı kayıp blok sayacı, kapanış özeti. Bölüm 5. |

Örnek çıktılardaki `…` yerleri senin ölçümünle dolacak; örnekler yalnızca biçimi gösterir, rakam değildir.

---

## 1. Hazırlık

### 1.1 Dal ve kurulum

```powershell
cd C:\Users\Dell\sanal-theremin
git fetch origin
git switch faz1/audio-engine
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
```

- Yeni bağımlılık yok (`sounddevice` ve `numpy` Faz 0'dan beri kurulu), `setup_venv.ps1`'i yeniden çalıştırmak gerekmiyor. Paket editable kurulu olduğu için yeni modüller (`theremin.audio.engine`, `theremin.audio.stats`) doğrudan görünür.
- **Beklenen:** testlerin hepsi `OK`. `tests/test_engine.py` ses kartı kullanmaz: PortAudio stream'inin yerine callback'i kendi thread'inden çağıran sahte bir stream koyar.

### 1.2 Ölçüm koşulları

Faz 0 rehberindeki koşullar ([faz0.md](faz0.md) Bölüm 1) aynen geçerli: prizde, güç modu "En iyi performans", Bluetooth kulaklık yok, ses ya da kamera kullanan diğer uygulamalar kapalı. Bunlara ek olarak:

- **Uyku ve ekran koruyucu kapalı** (Ayarlar → Sistem → Güç ve pil → Ekran ve uyku: prizdeyken "Hiçbir zaman"). Neden: üç senaryo toplam ~31 dakika sürer; bilgisayar uykuya geçerse stream kesilir ve ölçüm bozulur.
- **Ses düzeyi düşük.** Araç G3–G6 arasında 8 saniyede bir gidip gelen bir sinüs çalar, varsayılan −30 dBFS. Neden ses çalıyor: callback'in her blokta gerçek işi (perde, genlik, limiter) yapması ve sesin hoparlöre gerçekten gitmesi için. Rahatsız ederse Windows ses düzeyini kıs; `--level-db -40` de olur (iş yükü aynı kalır).
- **Ölçüm sırasında bilgisayarı kullanma.** Yük senaryoları yükü kendisi üretir; ek olarak yaptığın her şey (tarayıcı, pencere sürükleme) sonuçları karşılaştırılamaz yapar. Pencere sürükleme gibi arayüz etkileri C'de ayrıca ölçülecek.

### 1.3 Çıktıları kaydetme

Faz 0'daki kalıp, klasör `data\faz1`:

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force data\faz1 | Out-Null
```

### 1.4 Çıkış cihazı

```powershell
python tools\engine_probe.py --list
```

**Beklenen:** yalnızca Windows WASAPI çıkış cihazları, ör.

```
Output devices (Windows WASAPI):
  [15] Hoparlörler (Realtek(R) Audio)  out=2  default rate=48000 Hz  (Windows WASAPI)
  [16] … (Steam Streaming …)
```

Faz 0'da hoparlör `[15]` idi. Numara, cihaz takılıp çıkarılınca değişebilir; her oturumda bu listeye bakıp aşağıdaki komutlarda doğru numarayı ver. Steam Streaming cihazları sanal; onları seçme.

**Sorun varsa:** `default rate` 48000 değilse Windows Ses ayarlarında (Hoparlörler → Özellikler → Gelişmiş) varsayılan biçimi 24 bit, 48000 Hz yap. Shared modda stream'in hızı Windows karıştırıcısının hızına eşit olmalı; değilse stream açılmaz.

---

## 2. Kısa deneme (30 s)

Asıl ölçümden önce zincirin çalıştığını görmek için:

```powershell
python -u tools\engine_probe.py --output-device 15 --scenario idle --duration 30 --no-save
```

**Beklenen:** sinüs 30 saniye boyunca yavaşça yükselip alçalır, başta ve sonda tık yok (başlangıçta genlik 0'dan attack ile açılır, sonda release −100 dBFS'e inmeden stream kapanmaz). Çıktı:

```
Python 3.12.10, sounddevice 0.5.6, PortAudio V19.7.0-devel, …
Output: [15] Hoparlörler (Realtek(R) Audio) (Windows WASAPI), 2 ch, 48000 Hz, block 256, latency low, level -30 dBFS, switchinterval 1 ms
[idle] starting: no load, 30 s
[idle] no load; switchinterval 1.0 ms; stream.latency … ms
  callbacks … in … s, lost ring entries 0
  blocks from … s to the end (… s): expected …, delivered …, LOST … (… ms of audio, … ppm)
  callback duration ms: p50 …  p99 …  max …
  callback interval ms: p50 …  p99 …  max …  (nominal 5.333); > 10.667 ms: …, > 20 ms: …
  underflow flags … (not reliable on WASAPI: not raised for lost blocks; reported only)
  limiter: clip blocks 0, non-finite blocks 0; callback errors 0, bad frame counts 0
  stop: release reached the floor = True
  MANDATORY lost blocks <= 10: …
  DIAGNOSTIC intervals > 20 ms: …; interval max … ms; duration max … ms
```

- `stream.latency` Faz 0'daki yalnız-çıkış değeriyle (22,0 ms) aynı olmalı; aynı ayar (WASAPI shared, `latency='low'`, blok 256).
- `callbacks` ≈ süre × 48000 / 256 = süre × 187,5.

**Sorun varsa:**
- `WARNING: the device is not a Windows WASAPI device`: yanlış numara; `--list`'e bak.
- `PortAudioError … Invalid sample rate`: Bölüm 1.4'teki 48000 Hz ayarı.
- `callback errors` > 0 veya `bad frame counts` > 0: callback içinde istisna ya da beklenmeyen blok boyu. Bunlar sessiz blok olarak çalınır; çıktının tamamını bana gönder.
- `stop: release reached the floor = False`: callback'ler durmuş (cihaz kaybolmuş olabilir). Çıktıyı gönder.

---

## 3. Asıl ölçüm: üç senaryo × 10 dakika

```powershell
python -u tools\engine_probe.py --output-device 15 --scenario all | Tee-Object -Append data\faz1\engine.txt
```

Senaryolar sırayla çalışır, her biri 600 s (toplam ~31 dk). Her dakika bir ilerleme satırı yazılır (`60 s: callbacks …, underflow flags …`). Motor, stream açıkken GIL devir aralığını 1 ms yapar (Bölüm 3.3). İstersen tek tek de çalıştırabilirsin: `--scenario idle`, `--scenario cpu`, `--scenario gil`.

### 3.1 Senaryolar nasıl yükleniyor

Her senaryoda ana thread kontrol thread'i gibi davranır: saniyede 30 kez yeni bir `Params` atar (C'de fare/kamera döngüsünün yapacağı gibi). Bir istatistik thread'i callback halkasını 0,5 s'de bir boşaltır; yüzdelikler ölçüm bittikten sonra, callback dışında hesaplanır.

| Senaryo | Yük | Neyi sınar |
|---|---|---|
| `idle` | Yük yok. | Taban çizgisi. |
| `cpu` | `os.cpu_count()` kadar ayrı Python **süreci** (i7-13650HX'te 20), her biri sonsuz döngüde tam sayı çarpıyor. Stream'den 1 s önce başlar, stream kapanınca durur. | Tüm çekirdekler doluyken ses thread'inin zamanında çalışıp çalışmadığı (işletim sistemi zamanlayıcısı). Ayrı süreç oldukları için bu sürecin GIL'ine dokunmazlar. |
| `gil` | Aynı süreçte bir **thread**, saf Python döngüsü (`x += i * i`). | Callback'in GIL'i bekleme süresi. Callback başlamak için GIL'i almak zorunda; CPython GIL'i tutan thread'den `sys.getswitchinterval()` dolunca bırakmasını ister (CPython'un varsayılanı 5 ms ≈ bir blok; motor 1 ms yapar). Bu bekleme callback **başlamadan önce** olur, callback süresinde görünmez; **callback aralığında** görünür. |

- `cpu` senaryosunda Görev Yöneticisi → Performans → CPU'da kullanımın ~%100 olduğunu bir kez kontrol et. Değilse (güç modu, termal sınır) not et; `--cpu-workers 40` ile süre sayısını artırabilirsin.
- Senaryo sırasında tıklama, kesilme duyarsan saatini not et; uzun aralıkların zamanlarıyla (`.npz`'deki `t_enter_s`) karşılaştırırız.

### 3.2 Raporu okuma

Her senaryonun sonunda Bölüm 2'deki blok, en sonda bir özet tablosu:

```
Summary
  scenario switch callbacks lost blk events >20 ms int max dur max uf flag  mandatory  end-point (before 2026-10-25)
  idle          1         …        …      …      …       …       …       …  …                 …
  cpu           1         …        …      …      …       …       …       …  …                 …
  gil           1         …        …      …      …       …       …       …  …                 …
```

Kabul ölçütü PR #4 incelemesinde değişti ([kararlar.md](kararlar.md)):

- **Zorunlu: kayıp blok ≈ 0** (`MANDATORY lost blocks <= 3`). Kayıp blok, geçen süreye göre çalınması gereken blok sayısından gerçekleşen callback sayısının farkı.
  - **2026-10-25'ten beri taban yöntemi** ([kararlar.md](kararlar.md) "LOST taban yöntemi", ayrıntı [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.11): açık = (t − t_çapa)/5,333 ms − (çapadan beri callback sırası); **LOST = son 1 s'deki en küçük açık − çapadan sonraki 1 s'deki en küçük açık** (olaylardaki taban tanımı). İki ucun da patlama düzeninde aynı yerdeki callback'i (en erken geleni) kullanılır. Bilinen sınır: son 1 s içindeki bir kayıp sayılmaz (olaylarda da aranmıyor). 3 s'den kısa çalıştırmada eski sayım kullanılır.
  - Rapor eski sayımı yanında yazar: `end-point count (before 2026-10-25): … difference X = LOST + last callback a − anchor b`. a ve b, son callback'in ve çapanın kendi 1 s pencerelerinin tabanından kaç blok yukarıda olduğu. Aşağıdaki iki madde eski sayımın tanımı:
  - beklenen = (son callback'in zamanı − çapa callback'in zamanı) / 5,333 ms + 1, gerçekleşen = çapadan sonraki callback sayısı;
  - çapa, ilk callback'ten 1 s sonraki ilk callback (`--skip-start-s`). Neden: stream açılırken PortAudio cihaz tamponunu doldurmak için callback'i birkaç kez art arda çağırabilir; bu bloklar geçen süreyle açıklanmaz ve sayılsalar kaybı eksi gösterirdi;
  - bir callback gecikip sonra art arda gelenlerle telafi edilirse kayıp yoktur (sayı değişmez); telafi edilmeyen her blok seste bir boşluktur;
  - eşik 3 blok (16 ms ses, `--max-lost-blocks`; taban yöntemine geçince değişmedi; yöntemin gerçek gürültüsü 2026-10-25'te ölçüldü, olaysız 8 çalıştırmada −0,0 … +0,4, eşik konuşulacak). Neden sıfır değil: idle/cpu ±1 blok çıktı (+0,5 / −0,9, eski sayım; taban yöntemiyle +0,4 / −0,0); callback'ler patlamalar halinde geldiği için uç noktaların zamanı eski sayımı ±2 bloğa kadar oynatıyordu. Zaman `perf_counter`'la, blok hızı ses kartının saatiyle işliyor; aradaki fark < 10 ppm ölçüldü (idle 5, cpu −8 ppm; 10 dk'da 1 bloktan az). Raporun `ppm` alanı bunu gösterir.
- **Tanı:**
  - **Kayıp olayları** (`loss events`): açığın (beklenen − gerçekleşen) kalıcı olarak ≥ 1 blok arttığı anlar, zamanı (ilk callback'e göre, s) ve büyüklüğüyle (blok). Zaman, boşluktan sonraki ilk callback'in zamanı. Sonradan art arda gelen callback'lerle 1 s içinde telafi edilen gecikmeler ve yavaş saat farkı olay sayılmaz. Olay eşiği 0,9 blok (tabanın kendi titreşimi için 0,1 pay). İlk 20 olay listelenir, toplamı yazılır; hepsi `.json`'da. Ölçümün son 1 s'si aranmaz.
    - Olaylar **"ne zaman"** sorusunun aracı; **"ne kadar"** için `LOST` esas ve zorunlu ölçüt `LOST` üzerinden.
    - **Bilinen sınır:** 0,9 bloğun altındaki kayıplar olay sayılmaz, bu yüzden olay toplamı `LOST`'tan az çıkabilir (Windows'ta gil 0,5 ms: olay toplamı 91,8, LOST 113,3). Faz 1-C ve Faz 3'te kesintinin ne zaman olduğunu (pencere taşıma, kare işleme vb.) bununla göreceğiz. Yöntem: [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.9.
  - 20 ms'den uzun aralık sayısı, aralık max, süre max.
- **Underflow bayrağı** raporda kalıyor ama **WASAPI'de güvenilmez**: GIL yükünde bloklar kaybolurken PortAudio'nun WASAPI sürücüsü `output_underflow`'u kaldırmadı (Windows ölçümü, 2026-10-19). Ölçütte kullanılmıyor.
- **Callback aralığı:** nominal 256 / 48000 = 5,333 ms. WASAPI shared modunda PortAudio'nun tamponu ~22 ms (`stream.latency`); birkaç blokluk gecikme tampon boşalmadan telafi edilebilir, bu yüzden `max` tek başına kayıp demek değil. `> 10.667 ms` (iki blok) ve `> 20 ms` sayıları gecikmenin ne sıklıkla olduğunu gösterir.
- Karşılaştırma için: bulut makinesinde (başka donanım, ses kartı yok) callback doğrudan 20 000 kez çağrılınca süre p50 ~21 µs, p99 ~81 µs çıktı; bu senin bilgisayarının sonucu yerine geçmez.
- `lost ring entries` 0 olmalı (istatistik thread'i halkanın gerisinde kalmadı demek).
- `end of run` satırı (2026-10-25, H1–H4'ü ayırmak için; [olcumler.md](olcumler.md) Faz 1-C Oturum 1–2): son 1 s'nin tabanı bir önceki 1 s'ninkinden ne kadar aşağıda (durdurma sırasında erken gelen callback'ler: H1/H2) ve o en erken callback son callback'ten kaç ms önce; `intervals < 1 ms` = art arda gelen callback'lerin payı (patlama düzeni; B ile C'yi karşılaştırmak için: H3). Çapanın tabanın üstünde olması (`anchor b`) H4'ü gösterir. Sonuç (Emir, 2026-10-25): H4 doğrulandı, H1–H3 reddedildi.
- Sentetik kontrol (ölçüm değil): `python tools\engine_probe.py --bias-check` iki yöntemi WASAPI benzeri modelde 100 tohumla yan yana çalıştırır.

### 3.3 GIL devir aralığı: `sys.setswitchinterval`

`AudioEngine.start()` süreç genelinde `sys.setswitchinterval(0.001)` yapar, `stop()` önceki değeri geri yükler (karar, PR #4 incelemesi). Neden: switch interval, GIL'i tutan thread'in GIL'i bırakması istenmeden önce en fazla ne kadar çalışacağını belirler. Windows ölçümünde `gil` senaryosunda kayıp blok: 5 ms → 3946,6, 1 ms → 5,7 (kulakla duyulmadı), 0,5 ms → 113,3. 0,5 ms'de GIL o kadar sık el değiştiriyor ki callback'in kendisi de bölünüyor (süre max 42,8 ms).

Başka bir değeri karşılaştırmak için `--switch-interval-ms` motorun değerini o çalıştırma için değiştirir, ör. eski varsayılanla:

```powershell
python -u tools\engine_probe.py --output-device 15 --scenario gil --switch-interval-ms 5 | Tee-Object -Append data\faz1\engine.txt
```

Raporun ilk satırındaki `switchinterval … ms` o çalıştırmada geçerli olan değerdir.

### 3.4 Ham veri

Her senaryo `data\faz1\engine_<senaryo>_<tarih-saat>.npz` ve `.json` yazar:

- `.npz`: `t_enter_s` (ilk callback'e göre giriş zamanı, s), `duration_s` (callback süresi, s), `underflow` (0/1). Kendi analizin için: `with np.load(...) as data:`, aralıklar `np.diff(data["t_enter_s"])`.
- `.json`: ayarlar (cihaz, `stream.latency`, switch interval, yük), sayaçlar, yüzdelikler, kayıp blok ve PASS/FAIL.

### 3.5 Yeniden analiz: `--reanalyze`

Kayıtlı ölçümleri ses kartı olmadan, güncel ölçütle yeniden değerlendirir; ölçümü tekrarlamak gerekmez:

```powershell
python tools\engine_probe.py --reanalyze data\faz1\engine_*.npz | Tee-Object -Append data\faz1\reanalyze.txt
```

- Joker karakteri araç kendisi açar (PowerShell Python'a `*`'ı olduğu gibi geçirir). Tek dosya ya da birkaç dosya da verilebilir.
- Her `.npz`'nin yanındaki `.json`'dan senaryo, switch interval, `stream.latency` ve sayaçlar okunur; `.json` yoksa senaryo dosya adından alınır.
- Sıra: idle, cpu, gil; aynı senaryoda büyük switch interval önce. Sonda aynı özet tablosu.
- `--max-lost-blocks` ve `--skip-start-s` burada da geçerli.

---

## 4. Bana gönderilecekler

- `data\faz1\engine.txt` (konsol çıktısının tamamı).
- `.json` dosyaları (küçük); `.npz`'leri istersen.
- Ölçüm koşulları: güç modu, prizde mi, hoparlör mü kulaklık mı, `cpu` senaryosunda Görev Yöneticisi'ndeki CPU yüzdesi, duyduğun tık/kesilme varsa saati.

Sonuçlar [olcumler.md](olcumler.md)'ye "Faz 1 B" başlığıyla yazılır.

---

## 5. Faz 1-C: fareyle çalınan theremin (`tools/mouse_theremin.py`)

> **İlk açılıştan önce Windows ses düzeyini ~%30'a al** (görev çubuğundaki hoparlör simgesi ya da Settings → System → Sound → Volume). Fare pencerenin en üstündeyken ses −12 dBFS'tir; tam ses düzeyinde laptop hoparlöründe rahatsız edici olabilir. Kulaklıkla da aynı.

Mimari ve ayrıntılar: [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.10. Kararlar: [kararlar.md](kararlar.md) "Faz 1-C planı kararları".

### 5.1 Hazırlık

```powershell
cd C:\Users\Dell\sanal-theremin
git fetch origin
git switch faz1/mouse-ui
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force data\faz1 | Out-Null
python tools\mouse_theremin.py --list
```

- Yeni bağımlılık yok (OpenCV mediapipe ile, `sounddevice` Faz 0'dan beri kurulu). Paket editable kurulu, yeni modüller (`theremin.control`, `theremin.desktop`, `theremin.notes`, `theremin.audio.report`) doğrudan görünür.
- **Beklenen:** testlerin hepsi `OK`. `--list` B'deki gibi WASAPI çıkış cihazlarını listeler; hoparlör numarası değiştiyse aşağıdaki komutlarda `15` yerine onu yaz.
- Ölçüm koşulları Bölüm 1.2'deki gibi (prizde, "En iyi performans", Bluetooth yok, uyku kapalı). Fark: burada bilgisayarı kullanacaksın; 10 dk ölçümde gündelik işler protokolün parçası (Bölüm 5.6).

### 5.2 Pencere

Açılışta konsol şunu yazar:

```
Output: [15] Hoparlörler (Realtek(R) Audio) (Windows WASAPI), 2 ch, 48000 Hz, block 256, latency low
Work area (…) -> window image … x …
Timer resolution: timeBeginPeriod(1) -> OK
Running: stream.latency … ms, switchinterval 1 ms. Quit with q or Esc in the window.
```

- **Odak:** pencereye odak vermek için başlık çubuğuna değil **pencerenin içine sol tıkla** (sol tık programda bir şey yapmaz). Başlık çubuğuna basılıyken Windows pencere döngüsünü durdurur; araç bunu "UI donması = el kaybı" sayar (Oturum 2'de 33 donma, en uzunu 18,4 s).
- **Pencere boyutu** ekranın çalışma alanından (görev çubuğu hariç) seçilir, en fazla 1280×640: %125 ölçeklemede (1536×816 çalışma alanı) 1280×640, %150'de (1280×672) 1240×592. Pencere başlık çubuğu ve alt kenarıyla ekrana tam sığmalı. Sığmıyorsa `--width 1100 --height 560` gibi elle ver.
- **Çalma alanı:** görüntünün tamamı. Yatay: sol G3 (196 Hz) → sağ G6 (1568 Hz), üstel (eşit mesafe = eşit aralık). Dikey: alt kenar sessiz → üst kenar −12 dBFS. En alttaki koyu bant ölü bölge (`u_v` ≤ 0,03, tam sessizlik).
- **Çizgiler:** her yarım tonda dikey çizgi; C'ler kalın, doğal notalar adıyla (alttaki bantta), diyezler ince ve etiketsiz. Yatay çizgiler −52 … −12 dBFS, 10 dB arayla.
- **İşaretler:** sarı artı = imlecin `GetCursorPos`'tan hesaplanan konumu; turuncu daire = OpenCV'nin bildirdiği fare olayı; turuncu dikey çizgi = şu an çalan perde.
- **Sol üst bilgi bloğu:** el durumu ve nedeni (`present`, `lost, held`, `lost, released`; `mouse`, `outside`, `UI stalled`, `right button`, `autoplay`), nota + cent + frekans (çalan ve hedef), seviye (dBFS), glide τ ve sayısal karşılığı (6 Hz vibratonun korunan oranı, 30 Hz basamakların kalan oranı, zipper azalması), attack/release, simülasyon ayarları, çalma kaynağı, A/B değerleri ve işaret sayısı, süre + **canlı LOST** (sınırın altında yeşil, üstünde kırmızı) + > 20 ms aralık sayısı, callback sayısı, UI fps, UI donmaları, imleç ofseti.
- **Sağ üst:** tuş listesi (`h` ile gizlenir).
- Ekran yazıları İngilizce ve yalnız ASCII (`cv2.putText` Türkçe karakter basamıyor).

**Tuşlar** (yalnız harf, rakam ve ok tuşları; Caps Lock açık da olur):

| Tuş | İş |
|---|---|
| `q` / `Esc` / pencereyi kapatma | çık: release, kapanış özeti, kayıt |
| `s` | kamera simülasyonu aç/kapa (30 Hz örnekle-tut, gürültü, kare aralıkları Faz 0 DSHOW) |
| `v` | yapay vibrato (6 Hz, ±30 cent) aç/kapa |
| `n` | gürültü: 0 / 5 / 15 cent (ses 0 / 0,4 / 0,4 dB) |
| `d` / `u` ya da ← / → | glide τ aşağı / yukarı: 5, 10, 15, 20, 30, 50 ms |
| `a` | attack τ: 5 → 10 → 20 ms |
| `r` | release τ: 20 → 40 → 80 ms (HandGate'in release τ'su da değişir; snap kuralı buna bağlı) |
| `p` | otomatik çalma: kapalı → tam senaryo (döngü) → A/B → kapalı |
| `1` / `2` | A / B = şu anki glide τ |
| `x` | kör ABX testi (A ≠ B olmalı) |
| `m` | işaret koy (zamanı kaydedilir, kapanış özetinde kayıp olaylarının yanına yazılır) |
| `h` | tuş listesini gizle/göster |
| farenin sağ tuşu basılı | el kaybı (pencereden çıkmadan) |

**ABX sırasında** yalnız `1` (X = A), `2` (X = B), `t` (bu denemeyi tekrar çal), `x` (iptal), `q`/`Esc` çalışır; diğerleri kilitli. Ekranın ortasında büyük "ABX" yazar, τ değerleri gizlenir (kör test). Cevap yalnız X çalmaya başladıktan sonra kabul edilir; doğru/yanlış test bitene kadar gösterilmez.

### 5.3 Otomatik çalma

Aynı hareketi tekrar tekrar yapamayacağın için. Otomatik çalma kamera simülasyonundan geçer; her geçiş aynı tohumla başlar, yani kare zamanları ve gürültü her geçişte birebir aynıdır: geçişler arasındaki tek fark τ. Geçişler arasında 0,5 s sessizlik var; A/B'de τ bu sessizlikte değişir. Ekranda geçiş numarası ve segment yazar.

**Tam senaryo** (`p` bir kez; A'nın `render_offline.py scenario`'su ile aynı, 16 s, döngü):

| # | s | Ne |
|---|---|---|
| 1 | 0–1,5 | el altta: sessizlik (ölü bölge) |
| 2 | 1,5–5,5 | 3 oktav yavaş glissando |
| 3 | 5,5–7,5 | ortaya atlama, sabit nota (vibrato açıksa) |
| 4–5 | 7,5–8,5 | 80 ms el kaybı (tutma içinde), aynı yerde dönüş: snap yok |
| 6–7 | 8,5–10 | 500 ms el kaybı (release), başka yerde dönüş: snap + attack |
| 8–9 | 10–11 | release'in 20. ms'sinde dönüş: glide + attack |
| 10–11 | 11–12 | release'in 150. ms'sinde dönüş: snap + attack |
| 12 | 12–13,5 | hızlı sıçramalar (2 oktav) |
| 13 | 13,5–15 | aşağı doğru sönme |
| 14 | 15–16 | ses eliyle hızlı aç/kapa |

**A/B** (`p` iki kez): 7 s'lik kısa senaryo, A, B, A, B …: 0,5 s sessizlik; 2 s sabit nota + 6 Hz ±30 cent vibrato; 2 s bir oktav glissando; 1 s ~7 yarım tonluk sıçramalar; 0,5 s el kaybı; 1 s başka yerde dönüş. Ekranda o an A mı B mi çaldığı yazar.

**ABX** (`x`): 10 deneme; her denemede A, B, sonra X (rastgele A ya da B), ~22 s. Sonra cevap: `1` = X, A'ydı; `2` = X, B'ydi. Sonuç ekranda ve kapanış özetinde: doğru sayısı ve `p` (yalnızca tahminle o kadar doğru bulma olasılığı). **Ölçüt: ≥ 9/10 doğru = ayırt ediliyor** (`p` = 11/1024 ≈ %1,1); 8/10'da `p` ≈ %5,5, ayırt edilemiyor sayılır. ABX yalnız son karar çifti için (Bölüm 5.4, T13).

### 5.4 Kulak testleri

Hepsi evet/hayır. Parantez içindekiler sayısal destek (ekranda ya da kapanış özetinde). Cevapları Bölüm 5.5'teki şablona yaz. Her oturum ayrı bir çalıştırma; her biri kendi kapanış özetini ve `engine_mouse_*.npz/.json` dosyasını yazar.

#### Oturum 1: işlevsel kontroller (T1–T8), ~15 dk

```powershell
python -u tools\mouse_theremin.py --output-device 15 | Tee-Object -Append data\faz1\mouse.txt
```

Varsayılanlar: simülasyon kapalı, glide 15, attack 10, release 40 ms.

- **T1 Pencere ve imleç.** Pencere başlık çubuğu ve alt kenarıyla ekrana sığıyor mu? Fareyi pencerede gezdirip durdur: sarı artı ve turuncu daire imlecin ucunda mı? (Ekranda `pointer offset`; kapanış özetinde `pointer check: median offset`. Ölçüt önerisi: medyan ≤ 2 px. Büyükse koordinat eşlemesi hatalı demektir; diğer testlere geçme, çıktıyı bana gönder.)
- **T2 Giriş ve çıkış.** Fareyi pencerenin ortasına sok (ilk görülme: snap + attack). Tık duydun mu? Çıkış yarısı oturumun sonunda (T8'den sonra).
- **T3 Ölü bölge.** Fareyi en alttaki koyu banda indir. Ses tamamen kesildi mi? (Ekranda `Level … (target -120.0)`.)
- **T4 Glissando, simülasyon kapalı.** Pencerenin ortasında fareyi ~5 s'de soldan sağa yavaşça götür. Perdede basamak ya da pürüz duydun mu?
- **T5 Pencereden çıkış.** Ses çalarken fareyi hızla pencere dışına çıkar. Ses kısa bir süre sonra (0,1 s tutma + release) yumuşakça söndü mü? Tık duydun mu? (Ekranda el durumu `lost, held` → `lost, released`.)
- **T6 Kısa kayıp.** Ses çalarken sağ tuşa kısa tıkla (< 0,1 s). Ses kesildi mi? (Beklenen: hayır; tutma süresi içinde hedefler tutulur.)
- **T7 Başka yerde dönüş.** Sağ tuşu basılı tut, 1 s bekle, fareyi başka bir notaya götür, bırak. Girerken kayan bir perde ("uuu") duydun mu? (Beklenen: hayır, snap.) Aynısını pencereden çıkıp başka yerden girerek de yap.
- **T8 Hızlı aç/kapa.** Fareyi alt bantla orta arasında hızlı hızlı oynat. Tık duydun mu?
- **T2, çıkış yarısı.** Fare ortada, ses çalarken `q`'ya bas (release, sonra stream kapanır). Tık duydun mu? (Kapanış özetinde `stop: release reached the floor = True`.)

#### Oturum 2: τ seçimi (T9–T15), ~30 dk (ABX ~6 dk dahil)

```powershell
python -u tools\mouse_theremin.py --output-device 15 | Tee-Object -Append data\faz1\mouse.txt
```

Sayısal karşılıklar (`render_offline.py tau-table --taus 5 10 15 20 30 50`, bulutta hesaplandı, formül ile render edilen ölçüm aynı; ekranda da yazar):

| τ (ms) | 6 Hz vibratonun korunan oranı | 30 Hz basamakların kalan oranı | zipper (≥ 20 Hz) azalması | yumuşatma gecikmesi |
|---|---|---|---|---|
| 5 | %98 | %73 | 3,9 dB | ~5 ms |
| 10 | %94 | %47 | 7,5 dB | ~10 ms |
| 15 | %87 | %33 | 10,4 dB | ~15 ms |
| 20 | %80 | %26 | 12,6 dB | ~20 ms |
| 30 | %66 | %17 | 15,9 dB | ~30 ms |
| 50 | %47 | %11 | 20,2 dB | ~50 ms |

- **T9 Simülasyon, τ 15.** `s` ile simülasyonu aç. Fareyi sabit tut: ses ya da perde titriyor mu? Yavaş glissando yap: basamak duydun mu?
- **T10 τ 5 ile 15.** Simülasyon açık; `d` ile 5 ms'ye in, glissando ve sabit nota; sonra `u` ile 15'e çık, aynısı. 5 ms'de pürüz ya da vızıltı var, 15'te yok mu?
- **T11 Vibrato.** `v` ile vibratoyu aç. τ 10 ile τ 30'da sabit nota tut. Vibratonun derinliği farklı geliyor mu? (Formül: %94 ve %66.)
- **T12 Tam senaryo.** `v` kapalı, τ 15, `p` (tam senaryo). İki-üç geçiş dinle. Tık, kesilme ya da beklenmedik perde kayması duydun mu? Duyduysan hangi segmentte (ekranda `[n: …]`; tablo Bölüm 5.3)? Sonra `p` iki kez basarak kapat (A/B'den geçer).
- **T13 τ A/B ve ABX.**
  1. Glide'ı ilk adaya getir (ör. 15), `1` (A); ikinci adaya (ör. 30), `2` (B). `p` iki kez: A/B. Birkaç çift dinle. A ile B arasında fark duydun mu? İstediğin çiftleri dene (`p` ile kapat, `1`/`2` ile değiştir, tekrar aç).
  2. Bir τ seç. Bu **ön seçim**: kesin değer Faz 4'te One Euro ile birlikte seçilecek.
  3. **ABX yalnız bu son çift için:** A = seçtiğin τ, B = listede bir alttaki (ör. 15 ve 10). `x`. Her denemede A, B, X'i dinle; X çalmaya başladıktan sonra `1` ya da `2`. Kaç doğru? (≥ 9/10 = ayırt ediliyor.)
- **T14 Attack 5/10/20.** `a` ile attack'ı değiştir. Her değerde fareyi alt banttan hızla yukarı çıkar. Tık duydun mu? Hangi değerde?
- **T15 Release 20/40/80.** `r` ile release'i değiştir. Her değerde ses çalarken pencereden çık. 20 ms'de tık var mı? 80 ms'de sönüş kuyruğu fazla uzun mu?

Sonra `q`.

#### Oturum 3: sürükleme ve 10 dk ölçüm (T16), ~20 dk

- **T16 Sürükleme.** `python -u tools\mouse_theremin.py --output-device 15 | Tee-Object -Append data\faz1\mouse.txt`, `p` (tam senaryo). Pencereyi başlık çubuğundan tutup 3 kez ~5 s sürükle. Tekleme ya da kesilme duydun mu? (Canlı LOST sayacı; kapanış özetinde olayların yanında `UI stalled … ms`.) Sonra otomatik çalmayı kapat (`p` iki kez), fareyle nota çalarken pencereyi sürükle: ses ~0,2 s içinde söndü mü? (Karar: UI eskimesi = el kaybı.) `q`.
- Ardından 10 dk ölçüm: Bölüm 5.6.

### 5.5 Cevap şablonu

Kopyala, doldur, bana gönder (`evet/hayır` birini bırak):

```
Oturum 1 — tarih: …  hoparlör/kulaklık: …  Windows ses düzeyi: %…  ekran ölçekleme: %…
T1 pencere sığıyor: evet/hayır — artı ve daire imleçte: evet/hayır — pointer check median: … , … px — not:
T2 girişte tık: evet/hayır — q'da tık: evet/hayır — stop reached: True/False — not:
T3 ölü bölgede tam sessiz: evet/hayır — not:
T4 glissandoda basamak/pürüz: evet/hayır — not:
T5 çıkışta yumuşak sönme: evet/hayır — tık: evet/hayır — not:
T6 kısa kayıpta ses kesildi: evet/hayır — not:
T7 dönüşte kayan perde: evet/hayır (sağ tuş) / evet/hayır (pencere dışı) — not:
T8 hızlı aç/kapada tık: evet/hayır — not:
Kapanış: LOST … blk, olay …, > 20 ms …, aralık max … ms, süre max … ms

Oturum 2 — tarih: …
T9 sabitte titreme: evet/hayır — glissandoda basamak: evet/hayır — not:
T10 5 ms'de pürüz: evet/hayır — 15 ms'de pürüz: evet/hayır — not:
T11 vibrato derinliği 10 ile 30'da farklı: evet/hayır — not:
T12 tam senaryoda tık/kesilme/kayma: evet/hayır — segment: … — not:
T13 A/B denenen çiftler ve fark: … ms / … ms: evet/hayır; … — ön seçim τ: … ms
T13 ABX A … ms / B … ms: …/10 doğru, p = … — not:
T14 attack'ta tık: 5 ms evet/hayır, 10 ms evet/hayır, 20 ms evet/hayır — not:
T15 release 20 ms'de tık: evet/hayır — 80 ms'de kuyruk fazla: evet/hayır — not:
Kapanış: LOST … blk, olay …, > 20 ms …, aralık max … ms, süre max … ms

Oturum 3 — tarih: …
T16 otomatik çalmada sürüklerken tekleme: evet/hayır — fareyle çalarken ~0,2 s'de söndü: evet/hayır — not:
10 dk ölçüm: LOST … blk (≤ 3: PASS/FAIL), olay …, olay toplamı … blk, > 20 ms …, aralık max … ms, süre max … ms
10 dk ölçümde tekleme duydum: evet/hayır — ne zaman (ekrandaki süre): … — not:
```

### 5.6 Gerçek yük ölçümü (10 dk)

```powershell
python -u tools\mouse_theremin.py --output-device 15 --duration 600 --sim --autoplay full | Tee-Object -Append data\faz1\mouse.txt
```

Simülasyon açık, tam senaryo döngüde başlar; 600 s'de kendiliğinden kapanır ve özet yazar. Ekrandaki `Time … / 600 s`'e göre ilerle. **Her adımın başında pencere öndeyken `m`** (işaret); kapanış özeti kayıp olaylarını en yakın işaretle eşler.

| Dakika | Ne |
|---|---|
| 0–1 | otomatik çalma (tam senaryo), dokunma (taban) |
| 1–3 | `p` iki kez (otomatik kapalı), fareyle çal; pencereden çık/gir |
| 3–4 | `p` bir kez (tam senaryo); pencereyi başlık çubuğundan ~5 s'lik 5 sürükleme |
| 4–5 | Alt+Tab ile tarayıcıya geç, 2–3 sayfa aç ve kaydır (video/ses çalma yok), geri dön |
| 5–6 | pencereyi simge durumuna küçült (Minimize), 20 s bekle, geri aç; 2 kez |
| 6–7 | Task Manager aç, Processes'te gez, kapat |
| 7–9 | `p` iki kez, fareyle çal |
| 9–10 | `p` bir kez (tam senaryo), dokunma |

- **Ölçüt: kayıp blok (LOST) ≤ 3** (Phase 1 C criterion satırı). Ayrıca kulak: tekleme duydun mu (evet/hayır, ekrandaki süreyle).
- **Aşılırsa ya da tekleme duyulursa** plan Bölüm 6'daki tetikleyici devreye girer (ses motoru ayrı sürece); karar senin, bu PR'da uygulanmıyor. Olayların yanındaki işaretler hangi gündelik işin kayba yol açtığını gösterir.

**Sorun varsa:**
- Pencere ekrana sığmıyor ya da alt kenarı görev çubuğunun altında kalıyor: `--width` / `--height` ile küçült (ör. `--width 1100 --height 560`); ekran ölçekleme yüzdesini bana yaz.
- Simge durumuna küçültünce araç kapanıp özet yazıyorsa: pencerenin kapandığı `WND_PROP_VISIBLE` ile anlaşılıyor; OpenCV bunu küçültülmüş pencerede de 0 veriyorsa bu bir hata. Ölçümü küçültme adımı olmadan (5–6. dakikada pencereyi başka bir pencerenin arkasında bırak) tamamla ve çıktıyı gönder; düzeltirim.
- Sarı artı fare imlecinin üstünde değilse (ofset > 2 px): imleç eşlemesi yanlış (T1). Pencere dışı algısı bozuk olabilir; ölçümü yine yap ama bunu not et.

### 5.7 Kapanış özetini okuma

Her çalıştırmanın sonunda (B'deki rapor bloğu, senaryo adı `mouse`):

```
[mouse] mouse UI (interactive); switchinterval 1.0 ms; stream.latency … ms
  callbacks … in … s, lost ring entries 0
  blocks from … s to the end (… s): LOST … (floor method: floor of the last 1 s - floor of the 1 s after the anchor; … ms of audio, … ppm)
  end-point count (before 2026-10-25): expected …, delivered …, difference … = LOST + last callback … - anchor … (blk above their window's floor)
  loss events …
  callback duration ms: p50 …  p99 …  max …
  callback interval ms: p50 …  p99 …  max …  (nominal 5.333); > 10.667 ms: …, > 20 ms: …
  underflow flags … (not reliable on WASAPI: not raised for lost blocks; reported only)
  end of run: floor of the last 1 s … blk below that of the 1 s before (its lowest callback … ms before the last one); intervals < 1 ms: … %
  limiter: clip blocks 0, non-finite blocks 0; callback errors 0, bad frame counts 0
  stop: release reached the floor = True
  MANDATORY lost blocks <= 3: …
  DIAGNOSTIC loss events: …; intervals > 20 ms: …; interval max … ms; duration max … ms
  loss events with markers and UI stalls:
    t =   183.40 s:   1.9 blk  (4.1 s after marker 3; UI stalled 640 ms)
  UI loop: … ticks, interval p50 … ms, max … ms; stalls > 100 ms: … at t = …
  pointer check: median offset …, … px over … mouse events (GetCursorPos vs OpenCV; ~0 = mapping right)
  markers: 1: … s, 2: … s, …
  ABX glide … vs … ms: …/10 right, p = … by guessing; >= 9/10 needed: …
  Phase 1 C criterion (lost blocks <= 3): PASS
  raw data: data\faz1\engine_mouse_<tarih-saat>.npz / .json
```

- Satırların anlamı B'dekiyle aynı (Bölüm 3.2). Zamanlar ilk callback'ten itibaren saniye; ekrandaki `Time` aracın başlangıcından sayar (fark < 1 s).
- **Küçük yükselmeler** (plan Bölüm 6): olay toplamı LOST'tan 2 bloktan fazla saparsa ek bir satır 0,3–0,9 blok arası yükselmeleri ve > 20 ms aralıkla eşleşenleri listeler. Sapma yoksa satır çıkmaz. Yalnız tanı: liste gürültü içeriyor, kararlarda kullanılmaz (Emir, 2026-10-25; [kararlar.md](kararlar.md)).
- `UI stalled`: UI döngüsünün 100 ms'den uzun durduğu an (sürükleme, simge durumu vb.). Ses thread'i bundan etkilenmemeli; olay yanında görünüyorsa ikisi aynı anda olmuş demektir.
- **Yeniden analiz:** `python tools\engine_probe.py --reanalyze data\faz1\engine_mouse_*.npz` aynı raporu (işaretler ve UI donmaları dahil) ses kartı olmadan yeniden üretir; B'nin dosyalarıyla birlikte de verilebilir (`engine_*.npz`, `mouse` en sonda).
- `.npz`'de B'nin dizileri (`t_enter_s`, `duration_s`, `underflow`) ve ek olarak `ui_t_s`, `ui_stalls`, `marker_t_s`; kontrol thread'inin yayınladıkları (`control_t_s`, `control_log2f`, `control_amp`, `control_snap_id`, `taus_t_s`, `taus_s`); blok kaydı, yani her bloğun gerçekte neyle render edildiği (`block_t_s`, `block_log2f`, `block_amp`, `block_snap_id`, `block_taus_s`). `.json`'ın `mouse` bölümünde notlar (mod ve ayar değişiklikleri), işaretler, UI donmaları, ABX sonuçları, `blocks_recorded`, `block_record_lost` (0 olmalı).

### 5.8 Replay: oturumu WAV'a çevirme

Kendi analizin için (örnekler arası adım, spektrogram) oturumda çalınanın aynısı:

```powershell
python tools\render_offline.py replay data\faz1\engine_mouse_<tarih-saat>.npz --start 180 --end 240
```

- Ses tarafı her bloğun hangi hedef ve τ'larla render edildiğini kaydediyor (blok kaydı, plan 3.10). Replay bu diziyi aynı `Renderer`'dan geçirir: callback'lerin render ettiği sinyalin aynısı. Kaybolan bloklar WAV'da yok (callback hiç çalışmadı); bloklar art arda dizilir.
- `--start` / `--end` oturum saniyesi (kapanış özetindeki zamanlarla aynı eksen). 120 s'den kısa parçada spektrogram PNG de yazılır; dikey çizgiler işaretler (`m`).
- Çıktı: tepe seviye, en büyük örnek adımı (tam seviyede 1568 Hz sinüsün adımıyla karşılaştırmalı) ve tüm oturumun snap / limiter sayılarının oturumdakiyle karşılaştırması (eşit olmalı; değilse replay oturumu doğru yeniden üretmiyor demektir).
- Bulut testinde (sahte stream, ~2,7 s) replay çalınan sinyalle birebir aynı; GIL yükü altında 40 oturumda da. Oturumda blok kaydından giriş kaybolduysa (`block_record_lost` > 0; kontrol thread'i dakikalarca durmadıkça olmaz) replay uyarı yazar: ilk boşluktan sonrası birebir değil.

### 5.9 Bulutta doğrulananlar / Windows'ta test edilecekler

- **Bulutta (ses kartı ve ekran yok):** kontrol thread'i sahte saatle (100 Hz, simüle kare zamanları, UI eskimesinde tut → release zamanlaması, τ tuşlarının renderer'a ve HandGate'e ulaşması, A/B geçişlerinin birebir aynı olması, ABX programı); fare kaynağı (pencere dışı, sağ tuş, UI eskimesi, yedek olaylar); tuşlar (Caps Lock, ok tuşları, ABX kilidi, ABX'te τ'nun gizlenmesi); ekran yazılarının ASCII olup panellere sığması; sahte pencere ve sahte ses stream'iyle 2,5 s'lik oturum → kapanış özeti → kayıt → `--reanalyze` → replay (çalınan sinyalle birebir); blok kaydının ayırmasız olması (tracemalloc). Bunlar donanım ölçümü değil.
- **Windows'ta test edildi (Emir, Oturum 1–3, 2026-10-20 ve 2026-10-25; [olcumler.md](olcumler.md) "Faz 1 C"):** pencerenin açılıp ekrana sığması, imleç eşlemesi ve ekran ölçekleme (T1), sürüklemede davranış (T16), ses ve bütün kulak testleri, UI hızı (`timeBeginPeriod`), 10 dk ölçüm. Faz 1-C kabul edildi ([kararlar.md](kararlar.md) "Faz 1-C kabulü").

### 5.10 Bana gönderilecekler

- `data\faz1\mouse.txt` (üç oturumun ve ölçümün konsol çıktısı).
- `data\faz1\engine_mouse_*.json` dosyaları (küçük); `.npz`'leri istersen.
- Doldurulmuş cevap şablonu (Bölüm 5.5) ve ekran ölçekleme yüzdesi (Settings → System → Display → Scale).

Sonuçlar [olcumler.md](olcumler.md)'ye "Faz 1 C" başlığıyla yazılır.
