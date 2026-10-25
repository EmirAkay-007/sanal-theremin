# Karar kaydı

Projede verilmiş kararlar, tarih sırasıyla. Kararları Emir verir; bu dosyaya girmiş bir karar, Emir yeniden açmadıkça kapalıdır.
Madde numaraları `docs/plan-faz0-faz1.md` Bölüm 4'teki karar numaralarıdır (Emir'in kararlarında kullandığı numaralama).

---

## 2026-10-13 — Faz 0 ve Faz 1 planı kararları

Kaynak: Emir'in `faz0-faz1-plan.md` incelemesi.

### Önerildiği gibi onaylananlar

| # | Konu | Karar |
|---|---|---|
| 1 | Ortam aracı | `venv` + `pip` |
| 4 | Kamera gecikmesi ölçüm yöntemi | Ekranda ms sayacı + telefon fotoğrafı |
| 6 | Harici 60 fps kamera | Karar Faz 0 rakamlarından sonra. **2026-10-19: kapsam dışı** (aşağıda). |
| 7 | Ses motoru başlangıcı | `sounddevice` + NumPy |
| 8 | Blok boyutu | 256 örnek (Faz 0 ölçümünden sonra kesinleşir). **2026-10-19'da kesinleşti: 256** (aşağıda). |
| 14 | Faz 1 tınısı | Yalnızca sinüs |
| 15 | Fare arayüzü | OpenCV penceresi |
| 16 | Kamera simülasyon modu | Faz 1'de var |

### Değişenler

| # | Konu | Karar |
|---|---|---|
| 2 | Python sürümü | **3.12**, Windows'ta `py` launcher ile (`py -3.12`). Ubuntu'yla aynı sürüm, karşılaştırma temiz kalsın. |
| 3 | ROS izolasyonu | Windows'ta geçersiz (ROS yok). Yalnızca ileride Ubuntu testi için: `scripts/setup_venv.sh` venv'in `activate` betiğine `unset PYTHONPATH` ekler; `.vscode/settings.json`'da `PYTHONPATH` yalnızca `linux` anahtarında temizlenir. |
| 5 | Ana platform | **Windows 11** ana platform. Ubuntu 24.04 Faz 3'te karşılaştırma için test edilir; Ubuntu ölçümü Faz 3'ten sonra. |
| 9 | Örnekleme hızı | Ses cihazının Windows'taki varsayılan biçimi (Ses ayarları → cihaz özellikleri → Gelişmiş). WASAPI paylaşımlı modda stream hızı bununla eşleşmeli. Faz 0 ölçümünden sonra kesinleşir. **2026-10-19'da kesinleşti: 48000 Hz** (aşağıda). |
| 10 | Yumuşatma yöntemi | Madde düştü; yerine Düzeltme 1. |
| 11 | Glide süresi | τ varsayılan **15 ms**, ayarlanabilir. Kesin değer simülasyonda kulakla seçilecek. |
| 12 | Perde aralığı | **3 oktav** (≈ 9 cent/px), ayarlanabilir. |
| 13 | Ses eğrisi ve yönü | Taban **−40 dB**, el aşağı = sessiz. `u_v = 0` tam sessizlik demek. |

Açık kalan, numarasız iki konu: WASAPI shared/exclusive seçimi ve kamera backend'i (DSHOW/MSMF). İkisi de Faz 0'da ölçülüp rakamla karar verilecek. **2026-10-19'da kapandı: shared, DSHOW** (aşağıda).

### Düzeltmeler

1. **Yumuşatma.** Hedef blok boyunca sabit olduğu için tek kutuplu filtrenin kapalı formu kullanılır:
   `y[n] = hedef + (y₀ − hedef)·e^(−n/(τ·fs))`, n = 1…N.
   - Azalma dizisi `e^(−n/(τ·fs))`, N ve τ değişmedikçe önceden hesaplanıp saklanır.
   - Doğrusal rampa, scipy ve numba seçenekleri kalktı.
   - Genlik için de aynı formül; attack ve release için iki ayrı τ.
2. **Glide ile vibrato arasındaki takas.** Kesim frekansı `fc = 1/(2πτ)`:
   - τ = 10 ms: 6 Hz vibratonun %94'ü korunur, ama 30 Hz kare basamakları yalnızca yarıya iner.
   - τ = 20 ms: vibratonun %80'i korunur.
   - τ = 30 ms: vibratonun %66'sı korunur.
   - Bu yüzden simülasyon moduna yapay vibrato (6 Hz, ±30 cent, açılıp kapanabilir) ve el kaybı/dönüş senaryosu eklenir; τ bununla seçilir.
   - Gecikme bütçesine "yumuşatma gecikmesi ≈ τ" satırı eklenir.
3. **√n kazancı iyimser,** çünkü aynı elin landmark hataları birbirinden bağımsız değil. Faz 2'de iki ölçüm:
   - Avuç merkezinin titremesi ile tek bir noktanın titremesi ayrı ayrı.
   - 6 Hz vibratonun landmark'lara ulaşıp ulaşmadığı (30 fps'te döngü başına 5 kare).
4. **snap bayrak değil sayaç.** Paylaşılan tuple'da `snap_id` tutulur; callback son gördüğü değerden farklıysa snap'i bir kez uygular.
5. **Güvenlik limiteri.** Çıkışın son aşamasında sabit **−6 dBFS** tavan; her koşulda aktif.

---

## 2026-10-13 — Repo iskeleti (Thread 1) kararları

| Konu | Karar |
|---|---|
| Dokümanların dili | `docs/` Türkçe. README, CLAUDE.md, kod yorumları ve commit mesajları İngilizce. |
| mediapipe | Şimdiden `requirements.txt`'de (Faz 2'ye bırakılmadı). Gerekçe: Faz 0'da `opencv-python` kurulup Faz 2'de mediapipe `opencv-contrib-python` getirince iki OpenCV paketi çakışırdı. |
| OpenCV paketi | mediapipe belirler. `pip show mediapipe` Requires satırında `opencv-contrib-python` varsa `requirements.txt`'ye ayrıca OpenCV yazılmaz; yoksa `opencv-python` eklenir. İki OpenCV paketi asla birlikte kurulmaz; kurulum betikleri ikisi birden kuruluysa hata koduyla çıkar. 2026-10-13 kontrolü: mediapipe 1.1.0 (Windows ve Linux wheel'i) `opencv-contrib-python` istiyor, bu yüzden `requirements.txt`'de OpenCV yok. |
| Sürüm sabitleme | `requirements.txt`'de yalnızca doğrudan bağımlılıklar, alt sınırla. Kesin sürümler platform başına ayrı lock dosyasında: `requirements-windows.lock` (şimdi), `requirements-linux.lock` (Faz 3). Betikler lock varsa ondan kurar; yoksa `requirements.txt`'den kurup lock'u üretir. Windows lock'unu Emir ilk kurulumdan sonra commit'ler; bulutta üretilen Linux lock'u commit'lenmez. |
| sys.path kontrolü | `.venv` veya temel Python kurulumu dışında bir yol varsa hata koduyla çıkış. `sys.path[0]` muaf (betiğin dizini, `-c` ile çalışınca boş string). |
| `setup_venv.ps1` | Yalnızca ASCII karakter (Windows PowerShell 5.1, BOM'suz UTF-8'i sistem kod sayfasıyla okur). |
| `.vscode/` | Yalnızca `settings.json` repoya girer. Yorumlayıcı yolu sabit yazılmaz. Linux anahtarında `"PYTHONPATH": null` (null değişkeni siler, boş string tanımlı bırakır). |
| Lisans | Şimdilik yok; repo private. Public'e geçerken eklenecek. |
| libportaudio2 | Bulutta yoksa `sounddevice` import hatası kurulum hatası sayılmaz. |

---

## 2026-10-13 — Faz 0 ölçüm araçları (Thread 2) kararları

Kaynak: Emir'in Thread 2 önerisine onayı ve cevapları. Çalıştırma rehberi: [faz0.md](faz0.md).

| Konu | Karar |
|---|---|
| OpenCV sürümü | Araçlar OpenCV 5'e (lock'ta `opencv-contrib-python` 5.0.0.93) göre yazılır; `CAP_*` sabitleri ve `VideoCapture` davranışı OpenCV 5 kaynağından doğrulanır. |
| MSMF donanım dönüşümleri | `camera_probe.py` ve `cam_latency.py`'de `--msmf-hw-transforms on/off` bayrağı. `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS`, `cv2` import edilmeden önce `os.environ` ile ayarlanır. Açık ve kapalı durumda hem açılma süresi hem fps ölçülür. |
| Kamera ısınması | İlk saniyelerin kareleri (otomatik pozlama oturana kadar) istatistiğe katılmaz. |
| Işık | Kamera ölçümleri iyi aydınlatmada yapılır; düşük ışık etkisi için loş ışıkta da tekrarlanır. |
| `cam_latency.py` | Kamera kareleri ayrı thread'de okunur, sayaç çizim döngüsü hızında çizilir. Ölçüm süresince `winmm.timeBeginPeriod(1)`, çıkışta `timeEndPeriod(1)`. Araç çizim döngüsünün gerçek aralığını (ortalama, p95) yazar. Sonuç kamera + yakalama + çizim + ekran gecikmesidir; kamera gecikmesi için üst sınır. `olcumler.md` kamera gecikmesi tablosunda ekran yenileme hızı (Hz) sütunu var. |
| Exclusive mod | Cihazda exclusive izni kapalıysa `audio_probe.py` hatayı yazar ve devam eder, çökmez. |
| Loopback yöntemi | Ana yöntem: dahili hoparlör + dahili mikrofon. Kablo (TRRS ayırıcı) yedek yöntem; tık tespiti tutarsız çıkarsa ona geçilir. Amaç karşılaştırma (shared/exclusive, blok 128/256/512); gidiş-dönüş üst sınırı bunun için yeterli. |
| Ses iyileştirmeleri | Ölçümden önce hoparlörde ve mikrofonda kapatılır. |
| Tık tespiti | Çapraz korelasyonla. Her tık için güvenilirlik değeri: korelasyon tepesinin gürültüye oranı (dB). |
| `cam_latency.py` flash modu (2026-10-14) | `--mode counter` / `flash`, varsayılan counter (çapraz kontrol için aynen kalır). Flash: büyük alan siyah ↔ beyaz, rastgele 400–700 ms aralık; değişim zamanı = `imshow` + `waitKey` sonrası `perf_counter`. Kalibrasyonla ROI otomatik bulunur, kontrast yetersizse araç durur. ROI parlaklığı siyah/beyaz seviyelerine göre 0–1'e normalize edilir, 0,5'i geçen ilk karenin varışı ölçülür; yükselen ve düşen kenarlar ayrı. Ek olarak: ROI'nin dikey konumu (rolling shutter) ve sonda yeniden kalibrasyonla seviye kayması raporlanır; ölçüm sırasında canlı önizleme kapalıdır. Ana yöntem flash, counter 3–5 fotoğraflık çapraz kontrol. |
| Faz 3 kamera uyarı eşiği (öneri) | Benzersiz fps < 25 veya benzersiz aralık p50 > 40 ms ise uyar; Faz 3'te kesinleşir ([plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6). Backend kararı `cam_latency` ölçümünden sonra; şimdilik eğilim DSHOW. |
| `audio_probe.py --test inout` (2026-10-19) | Loopback'te çıkış ve giriş modu ayrı (`--out-mode` / `--in-mode`); duplex stream'de `extra_settings=(giriş, çıkış)`. Varsayılan kombinasyonlar (çıkış / giriş): shared / shared, exclusive / shared, shared / exclusive; bloklar 128 ve 256 (512 isteğe bağlı); kombinasyon başına 10 tık. Sonda blok başına exclusive çıkış kazancı = RT(sh, sh) − RT(ex, sh) ve exclusive giriş farkı = RT(sh, ex) − RT(sh, sh). PortAudio karışık modlu stream'i reddederse başka yönteme geçilmez, hata metni Emir'e iletilir. |
| `cam_latency.py` kurulumu (2026-10-19) | Ana kurulum harici monitör ("Genişlet", pencere monitörde, arka planda tam ekran beyaz pencere); ayna alternatif. `Camera frames` hızı ~30 fps değilse ölçüm geçersiz. |

---

## 2026-10-19 — Faz 0 oturum 3 ve kapanış kararları

Kaynak: Emir'in 2026-10-19 mesajları. Ölçümler ve Faz 0 özeti: [olcumler.md](olcumler.md) Oturum 3 ve "Faz 0 özeti".

| # | Konu | Karar |
|---|---|---|
| 9 | Örnekleme hızı | **48000 Hz** kesinleşti: çıkış (Realtek hoparlör, 24 bit 48000 Hz) ve giriş (Intel SST mikrofon dizisi, 16 bit 48000 Hz) cihazlarının Windows varsayılan biçimi. |
| - | `audio_probe.py --test split` (ayrı stream yöntemi) | Emir'in şartlarıyla onaylandı: (1) zaman, callback girişlerindeki `time.perf_counter()` ve blok içi örnek indekslerinden; PortAudio'nun gecikme tahminleri ve time_info DAC/ADC zamanları hesaba girmez, yalnız yan yana yazılır. (2) Giriş sabit: [18] üzerinde shared InputStream; çıkış [15] üzerinde ayrı OutputStream, shared veya exclusive. (3) Asıl sonuç fark: exclusive çıkış kazancı = RT(out sh) − RT(out ex). (4) Her çıkış modu 3 kez, sıra değişerek (sh, ex, sh, ex, sh, ex); çalıştırma başına ortalama, mod başına ortalama ± çalıştırmalar arası std, fark ± belirsizlik. (5) Ayrı stream (sh) sonucu duplex (sh, sh) ile yan yana; fark yöntemin ofseti. (6) Bloklar 128 ve 256; underflow raporlanır; sentetik testler bilinen gecikme ve callback jitter'ıyla. (7) Kombinasyon açılmazsa başka yönteme geçilmez, hata metni Emir'e iletilir. |
| - | Duplex (çıkış ex, giriş sh) ölçümü | Duplex yolu, uygulamanın kullanacağı tek başına exclusive çıkış yolunu temsil etmez (2026-10-19 inout: duplex çıkış 34,67 ms, yalnız-çıkış 5,67 ms). Exclusive çıkış kazancı ayrı stream yöntemiyle ölçülür. |
| - | Kamera backend'i | **DSHOW.** Kopya kare yok; en kötü durum 87 ms'ye karşı MSMF'de 112 ms. |
| - | Çözünürlük | **640×480** ile başlanır. 720p Faz 2'de MediaPipe yükü ve titremeyle karşılaştırılır (açık). |
| 6 | Harici kamera | **Kapsam dışı** (donanım alınmayacak). Dahili 30 fps kamerayla devam. |
| 8 | Blok boyutu | **256.** |
| 9 | Örnekleme hızı | **48000 Hz** (kesin). |
| - | WASAPI modu | **Shared.** Exclusive ölçümle reddedildi: 65–70 ms daha yavaş, diğer sesleri de kesiyor. |
| - | Gecikme hedefi | "30 fps'te < 80 ms" bu kamerayla tutmuyor. Kabul edilebilirlik Faz 3'te çalarak değerlendirilecek. |

Açık kalanlar ve sonraki fazlara notlar: [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6.

---

## 2026-10-19 — Faz 1 kararları

Kaynak: Emir'in Faz 1 önerisine onayı ve cevapları (2026-10-19). Faz 1 mimarisi: [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 3; A'nın uygulama ayrıntıları Bölüm 3.8.

| # | Konu | Karar |
|---|---|---|
| - | Faz 1 bölmesi | **3 PR:** A `faz1/dsp-core` (eşleme, saf DSP çekirdeği, kamera simülasyonu, çevrimdışı WAV/spektrogram aracı, donanımsız testler, paket kurulumu); B `faz1/audio-engine` (sounddevice stream'i, paylaşılan durum, istatistik, arayüzsüz ölçüm aracı); C `faz1/mouse-ui` (`tools/mouse_theremin.py`, simülasyonun bağlanması, kulak testleri). |
| 12 | Perde aralığı | **G3–G6 (196–1568 Hz)**, 3 oktav, ayarlanabilir. Gerekçe: laptop hoparlörü 200 Hz altını zayıf veriyor. |
| - | En yüksek seviye | **−12 dBFS** (`u_v = 1`): −6 dBFS limiter tavanına 6 dB pay; ses tabanı −52 dBFS. Normal çalmada limiter devreye girmez, yalnızca hata durumunda. |
| - | Genlik τ | Attack **10 ms**, release **40 ms**. Kulak testinde 5/10/20 ve 20/40/80 ms denenir. |
| - | El kaybı | **100 ms tut**, sonra release; dönüşte snap + attack. Snap'in hangi dönüşte uygulanacağı aşağıda "PR #3 incelemesi"nde seviye tabanlı kuralla netleşti. |
| - | Simülasyon gürültüsü | Perde σ **5 cent** (kötümser senaryo 15 cent), ses σ **0,4 dB**; kare aralıkları Faz 0 DSHOW dağılımından (p50 32 ms, ara sıra ~50–60 ms); sabit tohum. Faz 2 ölçümüne kadar yer tutucu. |
| 15 | Fare eşlemesi | x perde (sol pes), y ses (alt kenar sessiz), pencere dışı = el kaybı. |
| - | `tools/` kuralı | Yalnızca **Faz 0 ölçüm araçları** bağımsızdır (`src/theremin`'i import etmez). Faz 1 ve sonrasının araçları paketi import eder. |
| - | Ses tabanında ölü bölge (ek 1) | `u_v`'nin en alt %2–3'ü (parametre) tam sessizlik. Gerekçe: kamera gürültüsüyle el en alttayken `u_v` 0 ile ε arasında gidip gelir; ölü bölge olmadan ses −52 dBFS ile sessizlik arasında sürekli açılıp kapanır. Simülasyonda bu senaryonun testi var. |
| - | Paket kurulumu (ek 2) | `src/theremin` için `pyproject.toml`; `pip install -e .` (bağımlılıklar `requirements.txt`'de kalır, paket `--no-deps` ile kurulur). Lock dosyaları `pip freeze --exclude-editable` ile üretilir, yoksa lock'a bilgisayara özel yol satırı girer. `setup_venv.ps1`/`.sh` buna göre güncellendi. `requirements-windows.lock`'u Emir ilk kurulumdan sonra yeniden commit'ler. |
| - | B'nin kabul ölçütü (ek 3) | **[PR #4 incelemesinde değişti, aşağıda.]** **Zorunlu:** 10 dk'da 0 underflow, üç senaryoda da (yüksüz, CPU yükü, GIL yükü). **Tanı:** yüksüzde callback süresi p99 < 1 ms; ayrıca callback'ler arası aralık (giriş zamanları farkı) p50/p99/max raporlanır. Gerekçe: GIL beklemesi callback başlamadan önce olur ve callback içindeki süre ölçümüne görünmez; riski aralık ölçümü gösterir (nominal 5,33 ms, tampon ~22 ms). Plan 3.7'deki canlı ölçütün (1 dk, p99 < bloğun %30'u) yerine geçer. |

### PR #3 (Faz 1 A) incelemesi, 2026-10-19

Kaynak: Emir'in PR #3 incelemesi. Windows'ta kurulum ve testler geçti; WAV dinlemesi ve analizi [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 3.8'de.

| # | Konu | Karar |
|---|---|---|
| 11 | Glide τ | **15 ms** kalır. Kulakla τ 10/15/30 arasında fark ayırt edilemedi; seçim rakamlara göre: 30 Hz kare basamaklarında 10,4 dB bastırma, 6 Hz vibratonun %87'si korunur. |
| - | Ölü bölge | **0,03** onaylandı. Çevrimdışı hesap: el en altta dururken dakikada 0 / 0,02 / 0,03 için ~450 / ~35 / 2 açılıp kapanma. |
| - | Snap kuralı | **Seviye tabanlı.** Tutma süresi içinde dönüş → snap yok, glide. Release sırasında ya da sonrasında dönüş → o anki genlik release'in başladığı seviyenin **%5**'inin (−26 dB) altındaysa snap + attack; üstündeyse snap yok, glide + attack ile kaldığı yerden. Eşik parametre (`snap_level`). Gerekçe: sesin duyulup duyulmadığına bakıyor ve τ değişse de doğru kalıyor; τ_release = 40 ms'de 3τ'ya denk (e^−3 ≈ %5). Simülasyonda iki senaryo ve testi var: release'in 20. ms'sinde dönüş (glide) ve 150. ms'sinde dönüş (snap). |
| - | Faz 1-C kulak testleri | Müzik kulağı gerektirmez: evet/hayır soruları ("tık duydun mu?", "ses kesildi mi?", "perde sıçradı mı?"). Mümkün olan her şey sayısal ölçütle de doğrulanır. |
| - | Spektrogram PNG | dB renk lejantı; dinamik aralık 60 dB. |

### PR #4 (Faz 1 B) incelemesi, 2026-10-19

Kaynak: Emir'in PR #4 Windows sonuçları (`data\faz1\engine.txt`, beş çalıştırma × 10 dk). Rakamlar [olcumler.md](olcumler.md) "Faz 1 B"de.

| # | Konu | Karar |
|---|---|---|
| - | B'nin kabul ölçütü (ek 3'ün yerine) | **Zorunlu: kayıp blok ≈ 0**, üç senaryoda da. Kayıp blok = ilk callback'ten son callback'e geçen süreye göre beklenen blok sayısı − gerçekleşen callback sayısı; açılış payı hesaba katılır. **Tanı:** 20 ms'den uzun aralık sayısı, aralık max, süre max. **Underflow bayrağı** raporda kalır, "WASAPI'de güvenilmez" notuyla. Gerekçe: GIL yükünde (switchinterval 5 ms) ~3940 blok (~21 s ses) kaybolup kulakla belirgin tekleme duyulurken araç beş çalıştırmada da "0 underflow, PASS" dedi; PortAudio'nun WASAPI sürücüsü bu kayıplarda `output_underflow` bayrağını kaldırmıyor. Kayıp blok sayısı kulakla birebir uyuştu. Uygulama (`tools/engine_probe.py`, [faz1.md](faz1.md) 3.2): sayım ilk callback'ten 1 s sonraki çapadan başlar (açılışta PortAudio tamponu doldurmak için callback'i art arda çağırabilir). **"≈ 0" eşiği 3 blok** (`--max-lost-blocks`, 2026-10-19 yeniden analizden sonra; ilk sürümde 10'du). Gerekçe: idle/cpu ±1 blok (+0,5 / −0,9); callback'ler patlamalar halinde geldiği için uç noktaların zamanı sayımı ±2 bloğa kadar oynatıyor; saat farkı < 10 ppm (idle 5, cpu −8 ppm; 10 dk'da 1 bloktan az). 10 bloğun tek gerekçesi saat farkıydı, veri bunu desteklemedi. |
| - | GIL devir aralığı | **`AudioEngine.start()` `sys.setswitchinterval(0.001)` yapar** (süreç genelinde); önceki değeri saklar, `stop()`'ta geri yükler. Gerekçe: en kötü GIL yükünde kayıp blok (aracın sayımı) 5 ms'de 3946,6, 1 ms'de 5,7, 0,5 ms'de 113,3. 1 ms'deki 5,7 blok (~31 ms ses) ölçüm gürültüsünün üstünde, yani gerçek kayıp (2 adet > 20 ms aralıkla uyumlu), kulakla fark edilmedi; ilk yazımdaki "1 ms'de ~0" yanlıştı. 0,5 ms daha kötü, çünkü GIL çok sık el değiştiriyor ve callback'in kendisi de bölünüyor (süre max 42,8 ms). |
| - | Kayıp olayları (tanı) | Kayıp açığının (beklenen − gerçekleşen) kalıcı olarak ≥ 1 blok arttığı anlar, zaman ve blok sayısıyla raporlanır; özet tabloda "events" sütunu. Sonradan art arda gelen callback'lerle telafi edilen gecikmeler ve yavaş saat farkı olay sayılmaz. Olay eşiği **0,9 blok** (tabanın kendi titreşimi için 0,1 pay; idle/cpu'da yanlış alarm çıkmadı, Emir onayladı). Gerekçe: Faz 1-C ve Faz 3'te kesintinin ne zaman olduğunu (pencere taşıma, kare işleme vb.) görmek. Uygulama: [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.9. |
| - | Ölçüt ile tanının ayrımı | **Zorunlu ölçüt toplam kayıp blok (LOST) olarak kalır.** Olaylar "ne zaman" sorusunun tanı aracı; "ne kadar" için LOST esas. **Bilinen sınır:** 0,9 bloğun altındaki kayıplar olay sayılmaz; olay toplamı bu yüzden LOST'tan az çıkabilir (gil 0,5 ms'de %19 eksik; [olcumler.md](olcumler.md) "Faz 1 B"). Faz 1-C'de olay toplamı LOST'tan belirgin saparsa ne yapılacağı plan Bölüm 6'da. |
| - | B'nin kabulü | **idle ve cpu zorunlu ölçütü geçti; gil 1 ms bilinen risk olarak kabul edildi** (5,7 blok > 3, FAIL; kulakla duyulmadı). Gerekçe: gil senaryosu hiç beklemeyen saf Python döngüsü; büyük ihtimalle gerçek uygulamadan ağır bir üst sınır (varsayım, ölçülecek). |
| - | Faz 1-C ve Faz 3 kapanış özeti | Faz 1-C uygulaması (`tools/mouse_theremin.py`) kapanışta kayıp blok ve olay özetini yazar; Faz 3 uygulaması da aynısını. |
| - | Ayrı ses süreci (açık konu) | [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6'ya yazıldı: Faz 1-C ya da Faz 3 ölçümünde **kayıp blok > 3** ya da duyulur tekleme olursa ses motoru ayrı bir sürece taşınır. |

---

## 2026-10-19 — Faz 1-C (fareyle çalınan theremin) planı kararları

Kaynak: Emir'in Faz 1-C plan onayı ve düzeltmeleri (2026-10-19). Uygulama: [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.10; çalıştırma rehberi ve kulak testleri: [faz1.md](faz1.md) Bölüm 5.

| # | Konu | Karar |
|---|---|---|
| - | Sürükleme / boyutlandırmada ses | **UI eskimesi = el kaybı.** UI döngüsü 100 ms tik atmazsa (Windows pencere sürüklerken modal döngüye girer) fare "el yok" sayılır: HandGate 100 ms tutar, sonra release. Otomatik çalma UI'ya bağlı değil, sürer. Gerekçe: Faz 2'de kamera dururken istenen davranış da bu (takılı kalan nota yok). |
| - | Kontrol hızı | Simülasyon kapalıyken **100 Hz**; açıkken simüle kamera kare zamanlarında (~30 Hz). |
| - | τ karşılaştırma yöntemi | Basit A/B ("fark duydun mu?") **ve** kör ABX. **ABX yalnız son karar çifti için** (ör. seçilen τ ile bir alttaki), her çift için değil. Ölçüt: 10 denemede **≥ 9 doğru** = ayırt ediliyor (şansla olasılığı 11/1024 ≈ %1,1). |
| - | Replay | Oturumun blok kaydından çevrimdışı WAV (`render_offline.py replay`); commit sırasının en sonunda. Blok kaydı: ses tarafı her bloğun hedefini ve τ'larını yazar (plan 3.10; zaman damgasıyla eşleme yarışa açıktı). |
| - | Rapor kodu | `engine_probe.py`'nin rapor/kayıt fonksiyonları `src/theremin/audio/report.py`'ye taşındı; iki araç aynı özeti ve aynı `.npz/.json` biçimini yazar. |
| - | Olay toplamı sapması eşiği (plan Bölüm 6) | \|LOST − olay toplamı\| **> 2 blok** ise 0,3–0,9 blok arası yükselmeler ayrıca listelenir (uç nokta gürültüsü ±2). |
| - | Pencere boyutu | Sabit boyut (yeniden boyutlandırma yok); varsayılan **ekranın çalışma alanına (work area) sığacak şekilde**, en fazla 1280×640; `--width/--height` kalır. Gerekçe: ekran ölçekleme %150'de mantıksal ekran 1280×720; 1280×640 + başlık çubuğu + görev çubuğu sığmayabilir. |
| 11 | Glide τ listesi | Glide 5/10/15/20/30/50, attack 5/10/20, release 20/40/80 ms. **Faz 1-C'de seçilen glide τ bir ön seçimdir; kesin değer Faz 4'te One Euro filtresiyle birlikte seçilir** ([plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6). |
| - | Tuşlar | Yalnız harf, rakam ve ok tuşları (Türkçe Q klavyede AltGr gerektiren `[` `]` yok; `ı/i` karışmasın diye `i` yok). Ok tuşları `cv2.waitKeyEx` ile. |
| - | ABX sırasında tuşlar | ABX sırasında yalnız `1` (X = A), `2` (X = B), `t` (denemeyi tekrar çal), `x` (iptal), `q`/`Esc` çalışır; diğerleri kilitli, ekranda büyük "ABX" yazar. Yanlışlıkla τ değişmez. Ayrıca ABX sırasında τ değerleri ekranda gizlenir (kör test). |
| - | Ekran yazıları | İngilizce ve yalnız ASCII (`cv2.putText` Türkçe karakter basamıyor). |
| - | Kulak testleri | Üç oturum: 1) işlevsel kontroller (T1–T8), 2) τ seçimi (T9–T15), 3) sürükleme + 10 dk ölçüm (T16). faz1.md'de oturum başına tahmini süre ve kopyalanıp doldurulacak cevap şablonu; ilk açılıştan önce "Windows ses düzeyini ~%30'a al" uyarısı. |
| - | 10 dk ölçüm protokolü | Gündelik işler arasında "tarayıcı" (belirli bir tarayıcı değil). Ölçüt: kayıp blok ≤ 3; aşılırsa ya da tekleme duyulursa plan Bölüm 6'daki ayrı ses süreci tetikleyicisi. |

## 2026-10-25 — Faz 1-C Oturum 2 kararları

Kaynak: Emir'in Oturum 2 sonuçları ve istekleri (2026-10-25). Ölçümler: [olcumler.md](olcumler.md) "Faz 1-C Oturum 2"; yöntem: [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.11.

| # | Konu | Karar |
|---|---|---|
| - | Ses parametreleri, ön seçim | **Glide 15 ms, attack 10 ms, release 40 ms** (aracın varsayılanları). Dayanak: τ karşılaştırması (5 ms'de fark belirgin, 10'da çok az, 15'te yok, üstünde fark yok) ve kör ABX glide 15 vs 10 ms: 9/10, p = 0,0107 → ayırt ediliyor. Basit A/B (15/10) "çok az fark, 2. çalan (B = 10) daha pürüzsüz gibi" sonucu da kayıtta; ön seçim karşılaştırmaya ve ABX'e dayanıyor. Attack 5/10/20'de tık yok, release 20'de tık yok, 80'de kuyruk fazla değil. **Kesin değerler Faz 4'te One Euro ile** (karar 11). |
| - | LOST taban yöntemi | **LOST = (son 1 s penceresinin tabanı) − (çapadan sonraki 1 s penceresinin tabanı)**, taban = penceredeki en küçük açık (kayıp olaylarıyla aynı tanım). Gerekçe (Emir): uç nokta sayımı kayıpsız Oturum 1'de hep negatifti (ort. −1,25), Oturum 2'de olay toplamından 1,3 blok azdı; gerçek kayıpları gizliyor. Eski sayım raporda yanında yazılır (`end-point count`). Bilinen sınır: son 1 s içindeki kayıp sayılmaz (olaylarda da aranmıyor). Sentetik modelde (ölçüm değil) yeni yöntemin yanlılığı ~0, eskisinin −0,6…−0,7 blok (plan 3.11). |
| - | Kayıp blok eşiği | **3 değişmiyor**; taban yönteminin gerçek verideki gürültüsü ölçülünce konuşulacak. |
| - | Değişikliğin kapsamı | **Yalnız analiz** (`stats.count_blocks`, rapor). Ses motoru ve kayıt biçimi aynı; kayıtlı `.npz`'ler `--reanalyze` ile yeniden hesaplanır (B'nin 5, C'nin tüm dosyaları). B'nin sonuçları değişirse [olcumler.md](olcumler.md)'de eski değerler silinmez, yenisi yanına yazılır. |

## 2026-10-25 — Taban yöntemiyle yeniden analiz

Kaynak: Emir'in `--reanalyze` sonuçları ve değerlendirmesi (2026-10-25, `data\faz1\reanalyze2.txt`; B'nin 5, C'nin 7 dosyası). Ölçümler: [olcumler.md](olcumler.md) "Taban yöntemiyle yeniden analiz".

| # | Konu | Karar |
|---|---|---|
| - | LOST taban yöntemi | **Gerçek veride doğrulandı.** Olaysız 8 çalıştırmada −0,0 … +0,4 blok (eski sayım −1,7 … +0,5). H4 doğrulandı: çapa tabanının 1,4–2,5 blok (ort. ~2,1), son callback ~0,8 blok üstünde; farkları ≈ −1,3 = eski sayımın ortalama kayması. H1, H2 (`end of run` −0,05 … +0,22 blok) ve H3 (`intervals < 1 ms` payı B ve C'de aynı, %46,5–46,8) reddedildi. Not: sentetik model (`callback_model`) patlama düzenini eksik temsil ediyor (çapa modelde ~1,2, gerçekte ~2,1 blok üstünde); `--bias-check` yöntemin mekaniği için, gerçek gürültü ölçümden. |
| - | Faz 1-B kararları | **Değişmiyor.** idle/cpu PASS; gil 5 / 1 / 0,5 ms FAIL. gil 1 ms taban yöntemiyle 7,1 blok (eski 5,7); bilinen risk olarak kabulü aynı. |
| - | Küçük yükselme listesi (0,3–0,9 blok) | **Yalnız tanı, kararlarda kullanılmaz.** Gerekçe: gil 1 ms'de 25 yükselme, toplam 9,0 blok, ama LOST − olay toplamı yalnız 3,7 ve hiçbiri > 20 ms aralığın yanında değil; liste gürültü içeriyor. |

## 2026-10-25 — Faz 1-C kabulü

Kaynak: Emir'in Oturum 3 sonuçları ve değerlendirmesi (2026-10-25). Ölçümler: [olcumler.md](olcumler.md) "Faz 1-C Oturum 3".

| # | Konu | Karar |
|---|---|---|
| - | Faz 1-C | **Kabul edildi; Faz 1 (A, B, C) tamamlandı.** 10 dk gerçek yük ölçümü (sürükleme, tarayıcı, küçültme, Task Manager): LOST −0,1, olay 0, > 20 ms aralık 0, tekleme duyulmadı. T16 sürükleme: LOST 0,0, olay 0. |
| - | Ayrı ses süreci tetikleyicisi | **Devreye girmedi.** Tek süreç + switchinterval 1 ms kalıyor. Tetikleyici (kayıp blok > 3 ya da duyulur tekleme) Faz 3'te MediaPipe yüküyle yeniden sınanacak ([plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6). |
| - | Kayıp blok eşiği | **3 blok kalıyor.** Gerekçe (Emir): taban yönteminin gürültüsü kayıpsız 10 çalıştırmada −0,1 … +0,4; 3, tek ve duyulmayan bir kesintiye pay bırakıyor. Faz 3'te gerçek yükle yeniden konuşulacak. |
| - | Ses parametreleri, ön seçim | **Glide 15 ms, attack 10 ms, release 40 ms** (Faz 1'in sonucu; dayanak "Faz 1-C Oturum 2 kararları"). Kesin değerler Faz 4'te One Euro ile. |

## 2026-10-25 — Faz 2 planı kararları

Kaynak: Emir'in Faz 2 plan onayı ve düzeltmeleri (2026-10-25). Plan: [plan-faz2.md](plan-faz2.md); rehber: [faz2.md](faz2.md).

| # | Konu | Karar |
|---|---|---|
| S1 | Takip modu | **VIDEO**, ayrı takip thread'inde; en son kare politikası bizde, atlanan kare sayılır. LIVE_STREAM ve IMAGE yalnız kayıtlı karelerde karşılaştırma için. |
| S2 | Ayna | Kare **çıkarımdan önce yatay çevrilir** (selfie görünümü). **Not (O1, 2026-10-25):** mediapipe 1.1.0 aynalanmış karede etiketi ters veriyor (sağ el "Left" 0,87, sol el "Right" 0,98; etiket ≠ rol 6109 elin 6089'unda); belgelerdeki "aynalanmış giriş" varsayımı bu sürümde geçerli değil. Etiket → el eşlemesi `tracking.MIRRORED_LABELS_SWAPPED` sabitiyle ters çevrilir; eski kayıtlar `--reanalyze`'da çevrilir. Ayna kararı değişmedi. |
| S3 | Sessiz AudioEngine (Emir'in madde 6'sı) | **Evet**, B'de f ölçümü (10 dk, aynı süreç, genlik 0). **GIL nabzı f'de kapalı** (düzeltme 1). |
| S4 | Sabit referans | Kameranın önüne sabitlenmiş **basılı el fotoğrafı**; yazıcı yoksa doldurulmuş eldiven / maket el, sabit bir desteğe bağlı (düzeltme 5). Hangisinin tespit edildiği O1'de kontrol edilir. |
| S5 | Tek nokta | **9 (orta parmak MCP)** ana; 0 ve 8 ek. |
| S6 | Titreme tanımı | **1 s kayan ortalama çıkarıldıktan sonra σ** (σ_hf); ham σ ve spektrum yanında. |
| S7 | PR bölmesi | **2 PR:** A `faz2/hand-tracking`, B `faz2/tracking-measurements`. |
| S8 | Kontrol bölgesi | **Faz 3'e bırakıldı.** Faz 2 iki bölgeyle raporlar: 400 px (genişliğin 0,625'i, 9 cent/px) ve 320 px (0,5, 11,25 cent/px). |
| S9 | Geçerlilik | Çalıştırma boyunca **benzersiz fps ≥ 28** ve kamera uyarısı yok. |
| S10 | Kare kaydı + çevrimdışı tekrar | **Evet**, A'da. |
| S11 | Pozlama değerleri | **auto, −6, −7**; şebeke titremesi kontrolüyle (düzeltme 2). |
| S12 | Karar kuralları | 720p (a2 titremesi ≥ %20 az, fps ≥ 28, ≤ +5 ms) ve sabit pozlama (tespit ≥ %99, titreme ≤ 1,2×) **başlangıç önerisi**. Tekrarlar arası yayılım %20'den büyük çıkarsa ya da sonuç sınırdaysa karar rakamlarla yeniden konuşulur. **Not (O2, 2026-10-25):** titreme kıyası c ve d'de a2 yerine a1'e dayanır (O2-2); 720p kuralı O2-3'teki metinle değişti (gecikme ≤ +2 ms). Sabit pozlama kuralı aynı, a1 ile. |
| S13 | Model indirme | Ayrı komut: `python scripts/fetch_model.py` (sürümlü URL, SHA-256). |
| 1 | GIL nabzı | Nabız ses callback'iyle GIL için yarışır: **f'de kapalı** (orada callback aralıkları ve LOST GIL göstergesi), diğer çalıştırmalarda açık. Nabzın kendi maliyeti bir kez ölçülür (nabızlı / nabızsız çıkarım süresi; `--gil-pulse ab`, O1). |
| 2 | Şebeke titremesi | Türkiye 50 Hz, lambalar 100 Hz titrer; −6 (~15,6 ms) ve −7 (~7,8 ms) 10 ms'nin katı değil. d'de **kare parlaklığı dizisinin spektrumu** ve otomatik pozlamaya göre farkı raporlanır. Lamba tipi (LED / floresan / akkor / gün ışığı) cevap şablonunda. Sürücü penceresinde Power Line Frequency ayarı varsa **değeri okunur ve kaydedilir, değiştirilmez**. |
| 3 | Arka plan | Kamera laptopun dahili kamerası ve Emir'e bakıyor; beyaz arka plan uygulanamaz. Yöntem: önden yaygın ışık, açık renk üst, arka duvarın aydınlatılması, arkada pencere yok / perde kapalı; her oturum başında 30 s kontrol. **Geçerlilik kuralı (benzersiz fps ≥ 28) aynen kalır.** |
| 4 | Sabit yerleşim | Laptop kapağının açısı, masadaki yeri ve el–kamera mesafesi oturumlar arasında aynı: rehberde bantla işaretleme adımı; cevap şablonunda mesafe ve referans el büyüklüğü satırı. |
| 5 | Yazıcı yoksa | Rehber yedek yöntemi (doldurulmuş eldiven / maket el, sabit desteğe bağlı) adım adım anlatır; O1'de hangisinin tespit edildiği kontrol edilir. |
| 6 | Kare kayıtları | `--save-frames` kayıtları yüzü ve odayı içerir: **buluta yükleme isteğe bağlı, rehberde varsayılan "yükleme"**. |

## 2026-10-25 — O1 sonrası düzeltmeler (PR A)

Kaynak: Emir'in O1 sonuçları ve düzeltme listesi (2026-10-25). Ayrıntı: [plan-faz2.md](plan-faz2.md), ölçümler: [olcumler.md](olcumler.md) "O1".

| # | Konu | Karar |
|---|---|---|
| D1 | Etiket | S2 notu: aynalanmış karede MediaPipe etiketi takas edilir (sabit, yorum, test). Kayıt `tracker.labels = "user-hand"` taşır. |
| D2 | Kare zamanı | DSHOW'da `grab()` beklemez, `retrieve()` kareyi bekler (OpenCV 5 `cap_dshow.cpp`): **kare zamanı DSHOW'da `t_ready`, V4L2 / MSMF'de `t_grab`**. "decode" aşaması `retrieve()` diye adlandırıldı (DSHOW'da kare bekleme + kopya; MJPG'yi DirectShow grafiği çözer, görünmez). "grab → result / shown" yerine **kare → sonuç / gösterim**. Isınma, benzersiz kare izleme ve MediaPipe zaman damgası kare zamanını kullanır. |
| D3 | Model indirme | Boyut Content-Length / beklenen boyutla karşılaştırılır; eksikse "download incomplete", 4 deneme, HTTP Range ile sürdürme; hash uyuşmazlığı yalnız tam dosyada. |
| D4 | NORM_RECT uyarısı | Zararsız: el grafikleri ROI'yi pikselde kare kuruyor (`square_long`); kod değişmedi. |
| D5 | Power Line Frequency | O3'e kadar **60 Hz kalır**; O3'te 50 Hz ile karşılaştırılır (aydınlık / koyu sahne fps, parlaklık spektrumu, titreme), oturum sonunda 60 Hz'e geri alınır. Faz 0'daki "50 Hz titreme önleme" hipotezi 60 Hz olarak düzeltildi (hâlâ hipotez, H9). S11'in pozlama kararı bu karşılaştırmadan sonra konuşulur. Düzeltme 2'deki "değiştirilmez" yalnız O3 için kalktı. |

## 2026-10-25 — O2 sonuçları (PR B)

Kaynak: Emir'in O2 sonuçları ve değerlendirmesi (2026-10-25). Rakamlar: [olcumler.md](olcumler.md) "O2". Referans yoktu (a0 yok).

| # | Konu | Kayıt |
|---|---|---|
| H1 | Tek nokta / avuç merkezi | **Sayısal olarak evet** (9 / avuç 1,00 < √5 = 2,24), **yorum sınırlı:** a0 olmadığı için oranın 1 çıkması "modelin hataları noktalar arasında bağımlı" mı, yoksa "ölçülen σ'nın çoğu elin katı-cisim hareketi (bütün noktalarda aynı)" mı, ayrılamıyor. Pratik sonuç: avuç ≈ 9; bilek (0) 2× gürültülü. |
| H2 | Referansın titremesi | **Ölçülemedi** (referans yok). |
| H3 | El büyüklüğü x'ten gürültülü | **Evet:** el büyüklüğü (B) x'ten (A) ~6× gürültülü (15,8 / 2,5 cent). Perde özelliği kararı Faz 3'te; bu, A için güçlü veri. |
| H4 | a2 titremesi < 10 cent, filtresiz | **Evet:** 2,5 cent. |
| H5 | Vibrato 4–7 Hz, ≥ +10 dB | **Evet:** üç turda da 5,75–6,00 Hz, ~30 dB. |
| O2-1 | Yavaş kayma | raw ≈ 10 cent (< 1 Hz) elin doğal hareketi; Faz 4 filtresinin hedefi > 1 Hz titreme, bu kayma değil. |
| O2-2 | c / d kıyasının dayanağı (Emir'in isteği 1; seçim [plan-faz2.md](plan-faz2.md) 8 c) | a2'nin tekrarlar arası yayılımı %45: S12'nin "%20 daha az titreme" kuralı a2 üzerinde ayırt edici olamaz. **Seçim: kıyas a1'e dayanır** (a1 3 tekrar; a2 3 tekrar çalma duruşu olarak raporlanır, kurala girmez). Gerekçe plan 8 c'de: a2'de tek tekrarın σ'sı ortalamanın ~%27'si (%20'lik fark 3 tekrarla 0,9, 5 tekrarla 1,2 standart hata), a1'de ~%7 (3 tekrarla 3,4 standart hata); a1'de kol salınımı küçük, ölçülen σ kamera + modelin gürültüsüne yakın. a1'in yayılımı O3'te yeniden ölçülür; > %20 çıkarsa kural karar vermez (`-`), S12 gereği rakamlarla konuşulur. **Onaylandı (Emir, 2026-10-25).** |
| O2-3 | Kural c'nin metni (Emir'in isteği 2; onaylandı bir değişiklikle, Emir, 2026-10-25) | **Gerekçe:** O2'de toplam σ_hf zaten 2,1–2,5 cent, hedef 5–10 cent; %20'lik ek kazanç (~0,4 cent) duyulmaz, bunun için +5 ms gecikme kötü bir takas. 640'ta çalıştırmalar arası kare → sonuç p50 14,9–16,5 ms oynadı (~1,6 ms; O1 15,01, o1-check 16,35, O2 16,47 / 14,88): gecikme sınırı bunun hemen üstüne, **+2 ms**'ye çekildi. **Kural (S12'nin 720p kısmının yerine):** şartlar benzersiz fps ≥ 28, kare → sonuç p50 farkı ≤ +2 ms, a1 / a2 / aB'nin en düşük tespiti ≥ %99. Şartlar tutmazsa 640. Tutarsa 720p yalnızca a1 titremesi ≤ 0,8× ya da aB'de uzak el tespiti belirgin yüksekse seçilir (aB için eşik yok, rakamla konuşulur); aksi halde 640. |
| O2-4 | f raporu (Emir'in isteği 3) | O2'de nabız çıkarım içinde max 19,29 ms (ses tamponu ~22 ms). f'de nabız kapalı kalır (düzeltme 1); rapor ses callback gecikmesini nabızla aynı ayrımla (çıkarım içi / dışı, > 5 / 10 / 15 / 20 ms sayıları) verir, her > 20 ms aralığı ve kayıp olayını çakıştığı çıkarım ve UI turu süresiyle listeler, `--pulse-reference` ile O2'nin nabız rakamlarını yanına yazar. |

