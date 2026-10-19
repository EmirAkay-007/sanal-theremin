# Faz 1 — Çalıştırma rehberi (Windows 11, PowerShell)

Faz 1'in Windows'ta çalıştırılan adımları. Her adımda: ne yapılır, neden, beklenen çıktı ve "sorun varsa ne görürüm".
Mimari: [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 3 (B'nin uygulaması 3.9). Kararlar ve kabul ölçütü: [kararlar.md](kararlar.md). Sonuçlar [olcumler.md](olcumler.md)'ye yazılır.

| Araç | Ne yapar |
|---|---|
| `tools/render_offline.py` | (A) Senaryo → WAV + spektrogram, τ tablosu, ölü bölge raporu. Ses kartı kullanmaz. |
| `tools/engine_probe.py` | (B) Gerçek ses motorunu arayüzsüz çalıştırır; üç yük senaryosunda kayıp blok, callback süresi ve callback aralığı. `--reanalyze` kayıtlı `.npz` dosyalarını ses kartı olmadan yeniden değerlendirir. |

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
  scenario switch callbacks lost blk events >20 ms int max dur max uf flag  mandatory
  idle          1         …        …      …      …       …       …       …  …
  cpu           1         …        …      …      …       …       …       …  …
  gil           1         …        …      …      …       …       …       …  …
```

Kabul ölçütü PR #4 incelemesinde değişti ([kararlar.md](kararlar.md)):

- **Zorunlu: kayıp blok ≈ 0** (`MANDATORY lost blocks <= 3`). Kayıp blok, geçen süreye göre çalınması gereken blok sayısından gerçekleşen callback sayısının farkı:
  - beklenen = (son callback'in zamanı − çapa callback'in zamanı) / 5,333 ms + 1, gerçekleşen = çapadan sonraki callback sayısı;
  - çapa, ilk callback'ten 1 s sonraki ilk callback (`--skip-start-s`). Neden: stream açılırken PortAudio cihaz tamponunu doldurmak için callback'i birkaç kez art arda çağırabilir; bu bloklar geçen süreyle açıklanmaz ve sayılsalar kaybı eksi gösterirdi;
  - bir callback gecikip sonra art arda gelenlerle telafi edilirse kayıp yoktur (sayı değişmez); telafi edilmeyen her blok seste bir boşluktur;
  - eşik 3 blok (16 ms ses, `--max-lost-blocks`). Neden sıfır değil: idle/cpu ±1 blok çıktı (+0,5 / −0,9); callback'ler patlamalar halinde geldiği için uç noktaların zamanı sayımı ±2 bloğa kadar oynatıyor. Zaman `perf_counter`'la, blok hızı ses kartının saatiyle işliyor; aradaki fark < 10 ppm ölçüldü (idle 5, cpu −8 ppm; 10 dk'da 1 bloktan az). Raporun `ppm` alanı bunu gösterir.
- **Tanı:**
  - **Kayıp olayları** (`loss events`): açığın (beklenen − gerçekleşen) kalıcı olarak ≥ 1 blok arttığı anlar, zamanı (ilk callback'e göre, s) ve büyüklüğüyle (blok). Zaman, boşluktan sonraki ilk callback'in zamanı. Sonradan art arda gelen callback'lerle 1 s içinde telafi edilen gecikmeler ve yavaş saat farkı olay sayılmaz. Olay eşiği 0,9 blok (tabanın kendi titreşimi için 0,1 pay). İlk 20 olay listelenir, toplamı yazılır; hepsi `.json`'da. Ölçümün son 1 s'si aranmaz.
    - Olaylar **"ne zaman"** sorusunun aracı; **"ne kadar"** için `LOST` esas ve zorunlu ölçüt `LOST` üzerinden.
    - **Bilinen sınır:** 0,9 bloğun altındaki kayıplar olay sayılmaz, bu yüzden olay toplamı `LOST`'tan az çıkabilir (Windows'ta gil 0,5 ms: olay toplamı 91,8, LOST 113,3). Faz 1-C ve Faz 3'te kesintinin ne zaman olduğunu (pencere taşıma, kare işleme vb.) bununla göreceğiz. Yöntem: [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.9.
  - 20 ms'den uzun aralık sayısı, aralık max, süre max.
- **Underflow bayrağı** raporda kalıyor ama **WASAPI'de güvenilmez**: GIL yükünde bloklar kaybolurken PortAudio'nun WASAPI sürücüsü `output_underflow`'u kaldırmadı (Windows ölçümü, 2026-10-19). Ölçütte kullanılmıyor.
- **Callback aralığı:** nominal 256 / 48000 = 5,333 ms. WASAPI shared modunda PortAudio'nun tamponu ~22 ms (`stream.latency`); birkaç blokluk gecikme tampon boşalmadan telafi edilebilir, bu yüzden `max` tek başına kayıp demek değil. `> 10.667 ms` (iki blok) ve `> 20 ms` sayıları gecikmenin ne sıklıkla olduğunu gösterir.
- Karşılaştırma için: bulut makinesinde (başka donanım, ses kartı yok) callback doğrudan 20 000 kez çağrılınca süre p50 ~21 µs, p99 ~81 µs çıktı; bu senin bilgisayarının sonucu yerine geçmez.
- `lost ring entries` 0 olmalı (istatistik thread'i halkanın gerisinde kalmadı demek).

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
