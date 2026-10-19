# Faz 1 — Çalıştırma rehberi (Windows 11, PowerShell)

Faz 1'in Windows'ta çalıştırılan adımları. Her adımda: ne yapılır, neden, beklenen çıktı ve "sorun varsa ne görürüm".
Mimari: [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 3 (B'nin uygulaması 3.9). Kararlar ve kabul ölçütü: [kararlar.md](kararlar.md). Sonuçlar [olcumler.md](olcumler.md)'ye yazılır.

| Araç | Ne yapar |
|---|---|
| `tools/render_offline.py` | (A) Senaryo → WAV + spektrogram, τ tablosu, ölü bölge raporu. Ses kartı kullanmaz. |
| `tools/engine_probe.py` | (B) Gerçek ses motorunu arayüzsüz çalıştırır; üç yük senaryosunda underflow, callback süresi ve callback aralığı. |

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
Output: [15] Hoparlörler (Realtek(R) Audio) (Windows WASAPI), 2 ch, 48000 Hz, block 256, latency low, level -30 dBFS
[idle] starting: no load, 30 s
[idle] no load; switchinterval 5.0 ms; stream.latency … ms
  callbacks … (expected ~5625), lost ring entries 0
  callback duration ms: p50 …  p99 …  max …
  callback interval ms: p50 …  p99 …  max …  (nominal 5.333); > 10.667 ms: …, > 20 ms: …
  underflows …
  limiter: clip blocks 0, non-finite blocks 0; callback errors 0, bad frame counts 0
  stop: release reached the floor = True
  MANDATORY 0 underflows: …
  DIAGNOSTIC duration p99 < 1 ms: …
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

Senaryolar sırayla çalışır, her biri 600 s (toplam ~31 dk). Her dakika bir ilerleme satırı yazılır (`60 s: callbacks …, underflows …`). İstersen tek tek de çalıştırabilirsin: `--scenario idle`, `--scenario cpu`, `--scenario gil`.

### 3.1 Senaryolar nasıl yükleniyor

Her senaryoda ana thread kontrol thread'i gibi davranır: saniyede 30 kez yeni bir `Params` atar (C'de fare/kamera döngüsünün yapacağı gibi). Bir istatistik thread'i callback halkasını 0,5 s'de bir boşaltır; yüzdelikler ölçüm bittikten sonra, callback dışında hesaplanır.

| Senaryo | Yük | Neyi sınar |
|---|---|---|
| `idle` | Yük yok. | Taban çizgisi; tanı ölçütü (süre p99 < 1 ms) burada. |
| `cpu` | `os.cpu_count()` kadar ayrı Python **süreci** (i7-13650HX'te 20), her biri sonsuz döngüde tam sayı çarpıyor. Stream'den 1 s önce başlar, stream kapanınca durur. | Tüm çekirdekler doluyken ses thread'inin zamanında çalışıp çalışmadığı (işletim sistemi zamanlayıcısı). Ayrı süreç oldukları için bu sürecin GIL'ine dokunmazlar. |
| `gil` | Aynı süreçte bir **thread**, saf Python döngüsü (`x += i * i`). | Callback'in GIL'i bekleme süresi. Callback başlamak için GIL'i almak zorunda; CPython GIL'i başka thread'e `sys.getswitchinterval()` (varsayılan 5 ms ≈ bir blok) dolunca devreder. Bu bekleme callback **başlamadan önce** olur, callback süresinde görünmez; **callback aralığında** görünür. |

- `cpu` senaryosunda Görev Yöneticisi → Performans → CPU'da kullanımın ~%100 olduğunu bir kez kontrol et. Değilse (güç modu, termal sınır) not et; `--cpu-workers 40` ile süre sayısını artırabilirsin.
- Senaryo sırasında tıklama, kesilme duyarsan saatini not et; underflow zamanlarıyla (`at t = … s`) karşılaştırırız.

### 3.2 Raporu okuma

Her senaryonun sonunda Bölüm 2'deki blok, en sonda bir özet tablosu:

```
Summary
  scenario underflow  dur p99  dur max  int p99  int max  mandatory
  idle             …        …        …        …        …  …
  cpu              …        …        …        …        …  …
  gil              …        …        …        …        …  …
```

- **Zorunlu ölçüt:** üç senaryoda da `underflows 0` → `MANDATORY 0 underflows: PASS`. Biri bile FAIL ise araç çıkış kodu 1 ile biter.
- **Tanı:** yalnız `idle` için `callback duration p99 < 1 ms`. Karşılaştırma için: bulut makinesinde (başka donanım, ses kartı yok) callback doğrudan 20 000 kez çağrılınca süre p50 ~21 µs, p99 ~81 µs çıktı; bu senin bilgisayarının sonucu yerine geçmez.
- **Callback aralığı:** nominal 256 / 48000 = 5,333 ms. p50 bunun çevresinde olmalı. WASAPI shared modunda PortAudio'nun tamponu ~22 ms (`stream.latency`); kabaca, bir callback'in birkaç blok gecikmesi tampon boşalmadan telafi edilebilir. Bu yüzden `max` tek başına underflow demek değil; underflow'u PortAudio'nun bayrağı söyler. `> 10.667 ms` (iki blok) ve `> 20 ms` sayıları gecikmenin ne sıklıkla olduğunu gösterir.
- `lost ring entries` 0 olmalı (istatistik thread'i halkanın gerisinde kalmadı demek).

### 3.3 GIL senaryosunda underflow çıkarsa: `sys.setswitchinterval`

`gil` senaryosunda underflow varsa GIL devir aralığını kısaltıp aynı senaryoyu tekrarla:

```powershell
python -u tools\engine_probe.py --output-device 15 --scenario gil --switch-interval-ms 1 | Tee-Object -Append data\faz1\engine.txt
python -u tools\engine_probe.py --output-device 15 --scenario gil --switch-interval-ms 0.5 | Tee-Object -Append data\faz1\engine.txt
```

- Neden: switch interval, GIL'i tutan thread'in GIL'i bırakması istenmeden önce en fazla ne kadar çalışacağını belirler. 5 ms'de callback bir blok kadar bekleyebilir; 1 ms'de beklemenin üst sınırı ~1 ms'ye iner.
- Bedeli: daha sık thread geçişi, Python kodunun genel hızında küçük bir kayıp. Ölçerek karar vereceğiz: underflow sayısı, aralık p99/max her değerde yan yana raporlanır (`switchinterval … ms` satırı).
- Underflow yoksa bu adım gerekmez; yine de aralık max'ı yüksekse (ör. > 20 ms) aynı karşılaştırmayı yapmak faydalı olur.

### 3.4 Ham veri

Her senaryo `data\faz1\engine_<senaryo>_<tarih-saat>.npz` ve `.json` yazar:

- `.npz`: `t_enter_s` (ilk callback'e göre giriş zamanı, s), `duration_s` (callback süresi, s), `underflow` (0/1). Kendi analizin için: `np.load(...)`, aralıklar `np.diff(t_enter_s)`.
- `.json`: ayarlar (cihaz, `stream.latency`, switch interval, yük), sayaçlar, yüzdelikler ve PASS/FAIL.

---

## 4. Bana gönderilecekler

- `data\faz1\engine.txt` (konsol çıktısının tamamı).
- `.json` dosyaları (küçük); `.npz`'leri istersen.
- Ölçüm koşulları: güç modu, prizde mi, hoparlör mü kulaklık mı, `cpu` senaryosunda Görev Yöneticisi'ndeki CPU yüzdesi, duyduğun tık/kesilme varsa saati.

Sonuçlar [olcumler.md](olcumler.md)'ye "Faz 1 B" başlığıyla yazılır.
