# Faz 0 ve Faz 1 Planı

> Kaynak: [arge.md](arge.md). Kod yok; yalnızca plan, yapı ve veri akışı.
> Ana geliştirme ortamı Windows 11 (PowerShell, WASAPI, DSHOW/MSMF); Ubuntu 24.04 Faz 3'te karşılaştırma için (Ek A).
> "(Tahmin)" ile işaretli rakamlar ölçülmemiştir; Faz 0'da doğrulanacak.
> 2026-10-13: Emir'in kararları ve beş düzeltmesi işlendi. Karar kaydı: [kararlar.md](kararlar.md). Ölçümler: [olcumler.md](olcumler.md).

---

## 1. Mimarinin özeti ve itirazlar

### Özet (kendi cümlelerimle)

1. **İki hızlı boru hattı.** Görüntü tarafı (kamera → MediaPipe → özellik → One Euro → eşleme) ~30–60 Hz'de bir "hedef perde / hedef ses" üretir. Ses tarafı 48 kHz'de bu hedefe örnek bazında yumuşakça yaklaşır. İkisi arasındaki tek bağ, paylaşılan küçük bir durum nesnesidir.
2. **Ses callback'i dokunulmazdır.** Callback hiçbir şey beklemez; yalnızca en son hedefi okur, bir blok ses üretir ve çıkar.
3. **Perde müzikal uzayda düşünülür.** Kontrol sinyali `u ∈ [0,1]`, frekansa üstel eşlenir (`f = f_min · 2^(oktav·u)`). Böylece eşit el hareketi = eşit aralık. Yumuşatma da log-frekans uzayında yapılır.
4. **Gürültü iki kademede bastırılır.** One Euro, kontrol sinyalindeki titremeyi hıza göre uyarlamalı süzer; ses motorundaki glide, 30 Hz'lik basamakları sürekli bir eğriye çevirir.
5. **Her katman tek başına çalışabilir.** `AudioEngine` arayüzü sayesinde ses motoru fareyle sürülebilir, takip sessiz çalışabilir, motor değiştirilebilir.
6. **Hatalara karşı müzikal davranış.** El kısa süre kaybolursa ses tutulur, uzun sürerse yumuşakça söner.
7. **Son aşamada güvenlik limiteri.** Çıkış her koşulda sabit −6 dBFS tavanla sınırlanır (Düzeltme 5).

### Zayıf gördüğüm / itiraz ettiğim noktalar

**a) Perde çözünürlüğü, titreme hedefiyle çelişebilir (en büyük risk).**
5 oktav = 6000 cent. 640 px genişlikte kontrol bölgesi ~400 px olursa **1 piksel ≈ 15 cent** eder. Sabit eldeki landmark gürültüsü 0,5–2 px civarındaysa (tahmin, Faz 2'de ölçülecek) ham titreme 8–30 cent olur; hedef 5–10 cent. Bu farkı yalnızca filtreyle kapatmak gecikmeyi artırır. Seçenekler: daha az oktav (3 oktav ≈ 9 cent/px), daha yüksek çözünürlük, avuç merkezi gibi birçok noktanın ortalaması.
- **Karar (12):** Varsayılan 3 oktav (≈ 9 cent/px), ayarlanabilir.
- **Düzeltme 3:** Ortalamanın gürültüyü ~√n azaltacağı varsayımı iyimser; aynı elin landmark hataları birbirinden bağımsız değil. Gerçek kazanç Faz 2'de ölçülür (Bölüm 5).

**b) One Euro, elden gelen vibratoyu öldürebilir.**
Dosya "vibrato tamamen elden gelir" diyor. Vibrato 5–7 Hz'lik periyodik bir harekettir. `min_cutoff` ~1 Hz civarında seçilirse, düşük genlikli vibrato "yavaş hareket" sayılıp bastırılır (1 Hz kesimin zaman sabiti ≈ 160 ms). `beta` ile kesim yükselse de küçük genlikli vibratoda yükselmeyebilir. Faz 4'te ayar yapılırken "sabit el titremesi" ile "kasıtlı 6 Hz vibrato"yu ayrı test senaryoları olarak ölçmek gerek. Faz 1'e etkisi: ses motorunun glide'ı da bu frekansları süzmemeli. Glide/vibrato takası sayısal olarak Bölüm 3.4'te (Düzeltme 2); τ varsayılanı 15 ms (karar 11).

**c) Gecikme bütçesinde çift yumuşatma yok.**
Tablo One Euro + glide'ın efektif gecikmesini "<1 ms" sayıyor; aslında 30 Hz basamakları kapatacak bir glide kendi başına ~1 kare (≈ 33 ms) ekler, One Euro yavaş harekette daha fazlasını. Bütçeye "yumuşatma gecikmesi ≈ τ" satırı eklendi ([arge.md](arge.md) Bölüm 6; Düzeltme 2) ve Faz 1'de τ ayarlanabilir parametre.

**d) "Paylaşılan durum"un mekanizması tanımsız.**
Kilit yasak, peki nasıl? Çözüm: hedefler tek bir değişmez tuple olarak tutulur, üretici yeni tuple'ı atar, callback referansı tek seferde okur (Bölüm 3.2). CPython'da referans ataması atomiktir; alanlar birbirinden kopmaz (yarım güncellenmiş durum okunmaz). Ayrıca tuple'a zaman damgası konursa "veri bayat mı" sorusu da çözülür.

**e) El kaybı mantığı callback'te değil kontrol tarafında olmalı; geri dönüşte "kayma" sorunu var.**
El 1 saniye sonra başka bir konumda geri gelirse glide eski perdeden yeniye duyulur bir "uuuuv" kaydırması üretir. Kural: genlik ~0 iken perde hedefe **atlar** (glide'sız), sonra ses açılır.

**f) sounddevice + NumPy'de "örnek bazında" kelimesi dikkat ister.**
Örnek başına Python döngüsü 48 kHz'de yetişmez. Her şey blok boyutunda vektörel yapılmalı. Bu, gerçek bir örnek-bazlı tek kutuplu (IIR) filtrenin NumPy'de doğrudan yazılamaması demek (geri beslemeli). Çözüm Bölüm 3.4'te: hedef blok boyunca sabit olduğu için filtrenin kapalı formu (Düzeltme 1).

**g) Faz 1'de fare, kameradan çok daha "temiz" bir kaynak.**
Fare 125–1000 Hz'de ve gürültüsüz gelir; kamera 30 Hz ve gürültülü gelecek. Fareyle tıksız çalışan motor, 30 Hz basamaklarla cızırdayabilir. Faz 1'de bir **kamera simülasyon modu** (30 Hz örnekle-tut + ayarlanabilir gürültü + yapay vibrato + el kaybı/dönüş) olacak (karar 16; Bölüm 3.6); motorun gerçek koşulda da temiz olduğu Faz 3'ten önce görülür.

**h) Küçük notlar.**
- MediaPipe bağımlılıkları: mediapipe 1.1.0'ın Windows (`win_amd64`) ve Linux wheel'leri `opencv-contrib-python` istiyor (2026-10-13, wheel metadata'sından kontrol edildi). Bu yüzden `requirements.txt`'de ayrıca OpenCV yok; iki ayrı OpenCV paketi aynı venv'de `cv2` için çakışır ve kurulum betikleri bu durumda hata koduyla çıkar.
- Ekranın yarısına göre el ataması, eller orta çizgiyi geçince bozulur; "son bilinen konuma en yakın el" ile takip etmek daha sağlam olabilir (Faz 3 konusu).

---

## 2. Faz 0 — Ortam + ölçüm (adım adım, Windows 11)

Ana geliştirme Windows 11 + PowerShell + VS Code üzerinde. Ubuntu 24.04 Faz 3'te karşılaştırma için test edilecek; Linux komutları en altta **Ek A**'da.

Hedef çıktı: kameranın gerçek format/fps listesi (DSHOW ve MSMF ayrı ayrı), ölçülmüş fps ve cam-to-screen gecikmesi, ses yolunun raporlanan ve ölçülen gecikmesi, temiz bir venv. Sonuçlar repodaki `docs/olcumler.md`'ye yazılır.

### Adım 0 — Hangi Python çalışıyor?

```powershell
py -0p
where.exe python
```
- `py -0p`: python.org kurulumuyla gelen **Python Launcher**, kurulu tüm sürümleri listeler. Venv'i hangi sürümden kuracağımızı açıkça seçmek için.
- `where.exe python`: `python` komutunun nereye gittiğini gösterir. İlk satır `...\WindowsApps\python.exe` ise bu Microsoft Store'un **yönlendirme taslağıdır** (gerçek Python değil); karışıklık çıkarmaması için Ayarlar → Uygulamalar → Gelişmiş uygulama ayarları → Uygulama yürütme takma adları'ndan `python.exe`/`python3.exe` kapatılır.
- Gereken sürüm **Python 3.12** (karar 2); listede yoksa python.org'dan kurulur. MediaPipe 1.1.0'ın Windows wheel'i `py3-none-win_amd64`, yani 3.12'de kurulur.

### Adım 1 — PowerShell'in venv betiğini çalıştırmasına izin ver

```powershell
Get-ExecutionPolicy -List
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```
**Neden:** Venv'i etkinleştiren `Activate.ps1` bir PowerShell betiğidir; Windows'un varsayılan politikası (`Restricted`) yerel betikleri çalıştırmaz. `RemoteSigned` yalnızca **senin kullanıcın** için yerel betiklere izin verir, internetten inen imzasızları yine engeller. İlk komut mevcut durumu gösterir; zaten izin varsa ikincisi gerekmez.

### Adım 2 — venv (`scripts/setup_venv.ps1`)

```powershell
cd C:\dev\sanal-theremin          # repo klonu
powershell -ExecutionPolicy Bypass -File scripts\setup_venv.ps1
.\.venv\Scripts\Activate.ps1
(Get-Command python).Source
```

Betik sırasıyla şunları yapar:
1. `py -3.12 -m venv .venv`: sürümü açıkça seçip proje klasöründe izole bir ortam kurar. `.venv` adı VS Code'un otomatik bulması için (ve `.gitignore`'da). `.venv` zaten varsa yeniden kullanır.
2. `python -m pip install --upgrade pip`: Windows'ta çalışan `pip.exe` kendini üzerine yazamaz; modül olarak çağırmak bu sorunu atlar.
3. Bağımlılıklar: `requirements-windows.lock` varsa kesin sürümler ondan kurulur. Yoksa `requirements.txt`'den (mediapipe, numpy, sounddevice; alt sınırlı) kurulur ve `pip freeze` çıktısı `requirements-windows.lock`'a yazılır. **Neden:** "sürüm sabitlenir" kuralı; çalışan kombinasyon kayıt altına alınır. İlk kurulumdan sonra bu dosyayı Emir commit'ler.
4. `pip show mediapipe` çıktısındaki `Requires` satırını gösterir: OpenCV mediapipe'tan (`opencv-contrib-python`) gelir, ayrıca `opencv-python` kurulmaz (ikisi aynı `cv2` modülünü yazar ve bozuşur).
5. `scripts\check_env.py`: Python 3.12 ve venv içinde mi; `sys.path`'te venv ve temel Python kurulumu dışında yol var mı (`sys.path[0]` muaf: betiğin dizini, `-c` ile boş string); birden fazla OpenCV paketi kurulu mu. Herhangi biri bozuksa betik hata koduyla çıkar.

- Betik venv'in `python.exe`'sini doğrudan çağırır, yani kendisi `Activate.ps1`'e ihtiyaç duymaz. `-ExecutionPolicy Bypass` yalnızca bu tek çalıştırma için geçerlidir.
- `(Get-Command python).Source`: aktivasyonun gerçekten çalıştığının kanıtı; `...\.venv\...` göstermeli.
- `sounddevice`'ın Windows wheel'i PortAudio'yu **içinde getirir**; ayrıca sistem kütüphanesi kurmak gerekmez (Linux'ta gerekir, Ek A).
- `setup_venv.ps1` yalnızca ASCII karakter içerir: Windows PowerShell 5.1, BOM'suz UTF-8 dosyayı sistem kod sayfasıyla okur ve Türkçe karakterleri bozar.

### Adım 3 — Ölçümden önce ortamı sabitle

- **Güç:** Laptop prize takılı, Windows güç modu "En iyi performans". **Neden:** i7-13650HX'te P- ve E-çekirdekler var; güç tasarrufunda iş parçacıkları E-çekirdeklere itilir ve saat düşer. Bu hem kamera fps'ini hem ses callback süresini değiştirir; ölçümler karşılaştırılamaz olur.
- **Kamera izni:** Ayarlar → Gizlilik ve güvenlik → Kamera → "Masaüstü uygulamalarının kameraya erişmesine izin ver" açık. Kapalıysa OpenCV hata vermeden siyah kare/boş görüntü döndürebilir.
- **Bluetooth kulaklık yok:** Tek başına 100–200 ms ekler (tahmin); ölçümler kablolu kulaklık veya dahili hoparlörle.

### Adım 4 — Kamera: ne destekliyor?

```powershell
Get-PnpDevice -Class Camera,Image -PresentOnly
```
**Neden:** Sistemdeki kameraları ve tam adlarını listeler. Dell G15'te Windows Hello IR kamerası varsa ayrı görünür; ffmpeg ve OpenCV'de doğru cihazı seçmek için ad gerekiyor.

```powershell
winget install Gyan.FFmpeg      # bir kez
ffmpeg -hide_banner -f dshow -list_devices true -i dummy
ffmpeg -hide_banner -f dshow -list_options true -i video="<kamera adı>"
```
**Neden:** Windows'ta `v4l2-ctl`'in karşılığı yok; ffmpeg, **DirectShow** sürücüsünün sunduğu her `vcodec=mjpeg` / `pixel_format=yuyv422` × çözünürlük × fps kombinasyonunu listeler. Aradığımız: MJPG 640×480 veya 1280×720'de 60 fps var mı? Sıkıştırmasız format (YUY2/NV12) USB bant genişliği yüzünden yüksek çözünürlükte genelde düşük fps verir; MJPG bu yüzden önerilir.

**MSMF tarafı:** Media Foundation için hazır bir listeleme komutu yok. Bu yüzden **kamera sondası** aracı (`tools/camera_probe.py`; çalıştırma: [faz0.md](faz0.md)), OpenCV'de hem `CAP_DSHOW` hem `CAP_MSMF` ile şunları dener ve yazar:
- istenen MJPG + çözünürlük + fps ayarının **gerçekte** kabul edilip edilmediği (`get` ile geri okunur),
- kameranın açılma süresi,
- 300 karede ölçülen gerçek fps ve kare aralıklarının dağılımı,
- `CAP_PROP_BUFFERSIZE=1` ayarının etkisi.

**Neden iki backend:** DSHOW'da MJPG seçimi genelde çalışır ama eski bir API; MSMF Windows'un güncel yolu ama bazı kameralarda açılışı yavaş, formatı kendi seçebiliyor ve tampon ayarını yok sayabiliyor (bunlar bilinen şikâyetler, bizim kamerada ölçülecek). Hangisi daha az gecikme veriyorsa o seçilir.

**Karanlıkta fps düşmesi:** Otomatik pozlama loş ışıkta fps'i düşürebilir. DSHOW ile `cap.set(cv2.CAP_PROP_SETTINGS, 1)` sürücünün kendi ayar penceresini açar; pozlama/"düşük ışık telafisi" oradan kapatılabilir. Ölçüm iyi ve loş ışıkta tekrarlanır.

### Adım 5 — Kamera gecikmesi (cam-to-screen)

Yöntem (karar 4; araç `tools/cam_latency.py`; çalıştırma: [faz0.md](faz0.md)): Ekranda milisaniyelik bir sayaç göster, kamerayı ekrana çevir, kameranın yakaladığı kareyi sayacın yanında göster. Telefonla bu ekranın fotoğrafını çek: canlı sayaç − karedeki sayaç = kamera + işleme + ekran gecikmesi. 10–20 örneğin ortalaması alınır; DSHOW ve MSMF için ayrı.
**Neden:** Bütçedeki en büyük kalem (40–100 ms, tahmin) kamera; tahmin yerine rakam gerekiyor.

### Adım 6 — Ses yolu: ne çalışıyor, hangi ayarlarla?

```powershell
python -m sounddevice
```
**Neden:** PortAudio'nun gördüğü cihazları **host API'leriyle** listeler. Windows'ta dört tane görürsün: MME ve DirectSound (eski, yüksek gecikme), **WASAPI** (güncel, hedefimiz) ve WDM-KS (çekirdek akışı, en düşük ama kırılgan). Aynı fiziksel hoparlör her API'de ayrı numarayla görünür; WASAPI olanın numarası not edilir.

```powershell
mmsys.cpl
```
**Neden:** Klasik Ses paneli. Hoparlör → Özellikler → Gelişmiş sekmesinde:
- **Varsayılan biçim** (ör. 24 bit, 48000 Hz): WASAPI *shared* modda Windows'un ses motoru bu hızda çalışır. **Karar (9):** örnekleme hızımız bu biçimle aynı; stream hızı bununla eşleşmeli, yoksa arada yeniden örnekleme (resampling) olur.
- **"Uygulamaların bu aygıtın denetimini tek başına almasına izin ver"**: WASAPI *exclusive* mod için açık olmalı.
- **Geliştirmeler** sekmesi (Dell'de genelde Waves MaxxAudio): ses iyileştirmeleri ek işlem ve gecikme katabilir; ölçümde kapalı/açık karşılaştırılır.

**Shared vs exclusive (ölçümle karar verilecek):** Shared modda Windows tüm uygulamaların sesini karıştırır; periyot tipik olarak ~10 ms'dir (tahmin, ölçülecek). Exclusive modda uygulama cihazı doğrudan kullanır, daha küçük blok mümkündür ama o sırada başka uygulama ses çıkaramaz.

### Adım 7 — Ses gecikmesi ve kesinti testi

1. **Raporlanan gecikme:** (`tools/audio_probe.py`; çalıştırma: [faz0.md](faz0.md)) WASAPI shared ve exclusive (`sd.WasapiSettings(exclusive=True)`), blok 128/256/512 için stream açılıp `stream.latency` yazdırılır.
2. **Ölçülen gecikme (loopback):** Hoparlörden bir tık çalınır, dahili mikrofonla aynı anda kaydedilir; çalma ile kayıttaki tık arasındaki fark = çıkış + giriş gecikmesi. Bu bir **üst sınırdır** (giriş de dahil).
3. **Kesinti (underrun):** Callback'in `status.output_underflow` bayrağı sayılır. Ayrıca **LatencyMon** (Resplendence, ücretsiz) birkaç dakika çalıştırılır. **Neden:** Windows laptoplarda sürücülerin (GPU, Wi-Fi, ACPI) uzun DPC/ISR süreleri, bizim kodumuz ne kadar iyi olursa olsun ses çıtırtısı yapar. LatencyMon hangi sürücünün sorumlu olduğunu gösterir; sorunun bizde mi sistemde mi olduğunu ayırır.

### Adım 8 — Kayıt

Sonuçlar `docs/olcumler.md`'ye tablo olarak: kamera (backend, format, çözünürlük, vaat fps, ölçülen fps, ışık, cam-to-screen ms), ses (host API, mod, blok, raporlanan ms, ölçülen ms, underrun/dk, LatencyMon sonucu). Faz sonu özeti buradan yazılır.

### Ek A — Faz 3: Ubuntu 24.04 karşılaştırması için notlar

Aynı ölçümler Faz 3'te Ubuntu'da tekrarlanacak. Oradaki önemli fark ROS 2 Jazzy:

- **ROS sızıntısı kontrolü (ilk adım):** `env | grep -E 'ROS|AMENT|PYTHONPATH|COLCON'` ve `grep -n 'setup.bash' ~/.bashrc`. **Neden:** venv `site-packages`'ı izole eder ama **`PYTHONPATH`'i izole etmez**; `.bashrc` ROS'un `setup.bash`'ini yüklüyorsa `/opt/ros/jazzy/lib/python3.12/site-packages` venv'in içinden de görünür ve numpy/opencv çakışır.
- **Karar (3):** `bash scripts/setup_venv.sh` venv'in `activate` betiğine `unset PYTHONPATH` ekler (`deactivate` geri getirmez; ROS için yeni terminal açılır). `.vscode/settings.json`'da `terminal.integrated.env.linux` altında `"PYTHONPATH": null` (null değişkeni siler, boş string tanımlı bırakır). Kurulum sonunda `scripts/check_env.py`, `sys.path`'te `/opt/ros` gibi venv dışı bir yol varsa hata verir. Kesin sürümler `requirements-linux.lock`'ta (Faz 3'te üretilip commit'lenir).
- **Sistem paketleri:** `sudo apt install python3.12-venv v4l-utils libportaudio2` (Ubuntu'da `venv` ayrı pakette; `sounddevice`'ın Linux wheel'i PortAudio'yu getirmez).
- **Kamera:** `v4l2-ctl --list-devices`, `v4l2-ctl -d /dev/video0 --list-formats-ext`, `--list-ctrls-menus` (özellikle `exposure_dynamic_framerate`: açıksa karanlıkta fps'i kendiliğinden düşürür), gerçek fps için `--set-fmt-video=width=640,height=480,pixelformat=MJPG --set-parm=30 --stream-mmap --stream-count=300`.
- **Ses:** `pactl info` (PipeWire çalışıyor mu), `pw-metadata -n settings` (`clock.rate`, `clock.quantum`), `pw-top` (canlı quantum ve ERR/xrun sayısı), `PIPEWIRE_LATENCY=256/48000` ile küçük quantum isteği.

---

## 3. Faz 1 — Ses motoru mimarisi

### 3.1 Bileşenler ve thread'ler

```
 ANA THREAD (~60–1000 Hz, olay güdümlü)               SES THREAD'i (PortAudio, her N örnekte bir)
┌────────────────────────────────────────┐            ┌──────────────────────────────────────────────┐
│ MouseSource  (fare x,y → u_p, u_v)     │            │ callback(outdata, N, time, status)           │
│   │  [ops.] CameraSim: 30 Hz tut +     │            │  1. hedef = shared.params   (tek okuma)      │
│   │   gürültü + vibrato + el kaybı     │            │  2. snap_id değiştiyse log2f = hedef         │
│   ▼                                    │            │  3. log2f ve genlik, kapalı form:            │
│ Mapping  u_p → log2(f) (üstel)         │            │     y = hedef + (y0 − hedef)·azalma          │
│          u_v → genlik (dB eğrisi)      │            │  4. faz akümülatörü: cumsum(f/fs) mod 1      │
│   ▼                                    │   tuple    │  5. dalga = sin(2π·faz)  (Faz 1: sinüs)      │
│ GateLogic  (kayıp → bekle → sön,       │─referansı─▶│  6. dalga · genlik                           │
│            dönüşte perdeyi zıplat)     │  (atomik)  │  7. limiter: −6 dBFS tavan → outdata         │
│   ▼                                    │            │  8. durum: faz, son değerler, snap_id        │
│ shared.params = (log2f, amp, gate,     │            └───────────────────────┬──────────────────────┘
│                  snap_id, t)           │                                    │ ön-ayrılmış halka tampon
│                                        │◀── tanı: blok süresi, underrun ────┘ (callback yazar, ana okur)
│ UI: pencere, imleç, ölçüm göstergesi   │
└────────────────────────────────────────┘
```

Modüller (klasör yapısıyla uyumlu):

| Dosya | Görev | Neden ayrı |
|---|---|---|
| `audio/engine.py` | `AudioEngine` arayüzü: `start, stop, set_pitch, set_volume, set_gate` | Motor değişebilsin (pyo, SC) |
| `audio/dsp.py` | **Saf** DSP çekirdeği: `render(state, hedef, N) → (blok, yeni_state)` | Ses kartı olmadan test edilebilir, grafik çizilebilir |
| `audio/sd_synth.py` | sounddevice stream'i, callback, paylaşılan durum | I/O ile DSP'yi ayırır |
| `mapping.py` | u → log2(f), u → genlik | Faz 3'te el kaynağı aynı eşlemeyi kullanır |
| `tools/mouse_theremin.py` | Fare kaynağı + kamera simülasyonu + UI | Faz 1'in çalıştırılabilir çıktısı |

**2026-10-19 (Faz 1 A):** gerçekleşen yollar `src/theremin/mapping.py`, `src/theremin/audio/dsp.py`, `src/theremin/sim.py`, `src/theremin/audio/analysis.py` (çevrimdışı analiz) ve `tools/render_offline.py`. `engine.py` / `sd_synth.py` B'de, `tools/mouse_theremin.py` C'de. Ayrıntı Bölüm 3.8.

`set_pitch` Hz alır ama içeride `log2(f)` saklanır; yumuşatma log uzayında yapılır ki glide müzikal olarak eşit hızda olsun (A2→A3 ile A4→A5 aynı sürede).

### 3.2 Paylaşılan durum

- `shared.params = (log2f_hedef, amp_hedef, gate, snap_id, t)` — değişmez tuple.
  - **2026-10-19 (Faz 1 A):** uygulamada `Params(log2f, amp, snap_id)`. Gate hedef genliğe katıldı (el kaybı mantığı kontrol tarafında, `amp = 0` = kapalı); zaman damgası B'de bayat veri kontrolü gerekirse eklenir.
- Ana thread yeni tuple'ı **atar**, callback **bir kez okur**. Referans ataması/okuması CPython'da atomik; kilit yok, yarım güncelleme yok.
- `snap_id` (Düzeltme 4): "glide'sız atla" isteği bir **bayrak değil, sayaç**tır. El geri döndüğünde ana thread `snap_id`'yi bir artırır. Callback, son gördüğü `snap_id`'yi kendi durumunda tutar; yeni değer farklıysa `log2f` durumunu doğrudan hedefe eşitler ve gördüğü değeri günceller.
  - Neden bayrak değil: bayrağı kim, ne zaman sıfırlayacak? Callback sıfırlarsa paylaşılan durumu iki thread yazar (kilit gerekir); ana thread sıfırlarsa callback bayrağı hiç görmeden kaçırabilir veya iki kez uygulayabilir. Sayaçta yalnızca ana thread yazar, callback yalnızca okur; her snap tam bir kez uygulanır.
- Ters yön (tanı): callback ön-ayrılmış bir NumPy halka tamponuna blok süresi ve underrun bayrağı yazar, bir tamsayı indeks artırır; ana thread okuyup gösterir. Callback hiçbir zaman ekrana yazmaz.

### 3.3 Faz akümülatörü

- Durum: tek bir `float64` faz, birim döngü cinsinden `[0, 1)`.
- Her blok: `artış[n] = f[n] / fs` (örnek başına döngü), `faz[n] = faz0 + cumsum(artış)`, blok sonunda `faz0 = faz[-1] mod 1`.
- **Neden:** Frekansı doğrudan `sin(2π f t)`'ye koyarsak f değişince faz zıplar (tık). Akümülatör fazı entegre ettiği için frekans ne kadar hızlı değişirse değişsin dalga sürekli kalır.
- **Neden float64 ve mod 1:** Faz sınırsız büyürse float hassasiyeti zamanla düşer ve perde kayar/gürültülenir. Her blokta sarmak bunu önler.
- Faz 1'de yalnızca sinüs var (karar 14). Sonra eklenecek harmonikler aynı fazdan türetilir (`sin(2π·k·faz)`), böylece birbirine kilitli kalırlar. `k·f > ~0,45·fs` olan harmonik sıfırlanır (aliasing). `tanh` sonsuz harmonik üretir; hafif sürüşte sorun değil ama yüksek perdede aliasing kulakla kontrol edilecek.

### 3.4 Örnek bazında parametre yumuşatma (Düzeltme 1)

Sorun: Gerçek tek kutuplu filtre (`y[n] = y[n-1] + a·(x − y[n-1])`) geri beslemelidir; NumPy'de döngüsüz yazılamaz, örnek başına Python döngüsü ise bütçeye sığmaz.

Çözüm: Callback'in gördüğü hedef blok boyunca **sabit**. Sabit girişli tek kutuplu filtrenin yinelemesi kapalı forma sahiptir:

```
y[n] = hedef + (y₀ − hedef) · e^(−n/(τ·fs)),   n = 1…N
```

- **Nereden geliyor:** `a = 1 − e^(−1/(τ·fs))` seçilirse `y[n] − hedef = (1 − a)·(y[n−1] − hedef) = e^(−1/(τ·fs))·(y[n−1] − hedef)`; n adım sonra `(y₀ − hedef)·e^(−n/(τ·fs))`. Bu yaklaşım değil, örnek bazlı filtrenin birebir aynısı.
- **Maliyet:** `azalma[n] = e^(−n/(τ·fs))` dizisi N ve τ değişmedikçe **önceden hesaplanıp saklanır**. Callback'te bir blok = bir çarpma + bir toplam (`out=` ile ön-ayrılmış tampona). τ değişirse dizi callback dışında yeniden hesaplanıp referansı atanır.
- **Blok sonu durumu:** `y₀ ← y[N]`; sonraki blok buradan devam eder, yani blok sınırında süreksizlik yok.
- Doğrusal rampa, `scipy.signal.lfilter` ve `numba` seçenekleri kalktı (karar 10 düştü).

Parametreler:
- `log2f`: τ_glide, varsayılan **15 ms**, ayarlanabilir (karar 11). Log uzayında yumuşatılır ki glide müzikal olarak eşit hızda olsun.
- `amp`: aynı formül, **attack ve release için iki ayrı τ** (2026-10-19 kararı: attack 10 ms, release 40 ms; kulak testinde 5/10/20 ve 20/40/80). Hedef mevcut değerden büyükse attack τ'su, küçükse release τ'su kullanılır. Gate kapanınca hedef 0, release ile söner.
- `snap_id` değiştiğinde `log2f` durumu doğrudan hedefe eşitlenir (Bölüm 3.2).

**Glide ile vibrato arasındaki takas (Düzeltme 2).** Glide tek kutuplu alçak geçiren filtredir; kesim frekansı `fc = 1/(2πτ)`, f frekansındaki salınımın korunan oranı `1/√(1 + (f/fc)²)`:

| τ | fc | 6 Hz vibratonun korunan oranı | 30 Hz kare basamaklarının kalan oranı |
|---|---|---|---|
| 10 ms | 15,9 Hz | %94 | ~%47 (yalnızca yarıya iner) |
| 15 ms (varsayılan) | 10,6 Hz | %87 | ~%33 |
| 20 ms | 8,0 Hz | %80 | ~%26 |
| 30 ms | 5,3 Hz | %66 | ~%17 |

- Kısa τ vibratoyu korur ama 30 Hz basamakları az bastırır; uzun τ tersini yapar. Bu yüzden τ, simülasyonda yapay vibrato ve el kaybı/dönüş senaryosuyla seçilir (Bölüm 3.6).
- Gecikme bütçesine "yumuşatma gecikmesi ≈ τ" satırı eklendi ([arge.md](arge.md) Bölüm 6).

**Ses eğrisi (karar 13).** Taban −40 dB, el aşağı = sessiz; `u_v = 0` tam sessizlik (genlik hedefi 0), −40 dB değil.

**Güvenlik limiteri (Düzeltme 5).** Zincirin son aşamasında sabit **−6 dBFS** tavan (doğrusal 10^(−6/20) ≈ 0,501); her koşulda aktif, kapatılamaz.
- **2026-10-19'da kapandı:** en yüksek seviye −12 dBFS ([kararlar.md](kararlar.md)); limiter ±0,501'de sert kırpma, normal çalmada devreye girmez (Bölüm 3.8).
- **[Eski not]:** Limiterin yapısı (sert kırpma / kazanç azaltan limiter) ve en yüksek genliğin (`u_v = 1`) tavana göre nerede durduğu. Tam genlikli sinüs tavanın üstündeyse limiter her zaman devrede olur ve sinüsü kırparak harmonik ekler; tavanın bir güvenlik ağı olarak kalması için en yüksek seviyenin tavanın altında seçilmesi gerekir.

### 3.5 Callback içinde yasaklar ve nedenleri

Bütçe: 256 örnek @ 48 kHz = **5,33 ms**. Bu sürede blok hazır değilse underrun = duyulan çıtırtı.

| Yasak | Neden |
|---|---|
| Kilit beklemek (`Lock.acquire()`, `queue.get()` bloklayan) | Kilidi tutan thread ne zaman bırakacak belli değil |
| `print`, `logging` | Terminal/dosya I/O'su bloklayabilir; logging içeride kilit kullanır |
| Dosya, ağ, `time.sleep` | Süresi sınırsız |
| Örnek başına Python döngüsü | 256 iterasyon × Python yavaşlığı = bütçeyi yer |
| Büyük/değişken bellek ayırma, liste/dict oluşturma | Ayırıcı ve çöp toplayıcı (GC) duraksamaları |
| GUI/OpenCV çağrısı, `import` | Thread-güvenli değil / beklenmedik süre |
| İstisnanın dışarı kaçması | Stream durur; callback kendi hatasını yakalayıp sessizlik yazmalı |

İzin verilenler: tek referans okumak, N uzunluğunda NumPy işlemleri (mümkünse `out=` ile ön-ayrılmış tamponlara; önceden hesaplanmış azalma dizisiyle çarpmak dahil), sayaç artırmak, ön-ayrılmış tampona yazmak, `status.output_underflow`'u saymak.

**GIL notu:** Ana thread saf Python kodu çalıştırırken callback GIL'i bekler. CPython varsayılan olarak 5 ms'de bir GIL devreder (`sys.getswitchinterval()` = 0,005) — bu neredeyse tam bir blok süresi. `sys.setswitchinterval(0.001)` denenip underrun sayısına etkisi ölçülecek.
  - **2026-10-19 (PR #4, Windows):** ölçüldü. GIL yükünde kayıp blok 5 ms → 3946,6, 1 ms → 5,7 (kulakla duyulmadı), 0,5 ms → 113,3. `AudioEngine.start()` 1 ms yapar, `stop()` geri yükler ([kararlar.md](kararlar.md) "PR #4 incelemesi"). PortAudio'nun WASAPI sürücüsü bu kayıplarda `output_underflow` bayrağını kaldırmadı; kayıp, callback giriş zamanlarından sayılıyor (Bölüm 3.9).

### 3.6 Kamera simülasyon modu

Karar 16: Faz 1'de var. Fare değeri 30 Hz'de örneklenip tutulur, üzerine şunlar eklenir (Düzeltme 2):
- Ayarlanabilir gürültü (cent cinsinden).
- **Yapay vibrato:** 6 Hz, ±30 cent, açılıp kapanabilir. Glide'ın vibratonun ne kadarını koruduğu duyulur.
- **El kaybı/dönüş senaryosu:** kaynak bir süre kesilir (gate kapanır), sonra farklı bir perdede geri gelir. Bekle → sön → dönüşte `snap_id` ile glide'sız atlama → ses açılma sırası tıksız olmalı.

Bununla:
- 30 Hz basamakların glide ile temizlendiği duyulur,
- τ_glide ile titreme/vibrato/gecikme takası kulakla ve grafikle görülür; **τ burada seçilir**,
- Faz 3'e geldiğimizde ses tarafındaki her sorun önceden elenmiş olur.

### 3.7 Faz 1 test ve ölçütleri

- **Çevrimdışı (ses kartı yok):** `dsp.render` ile hızlı bir frekans süpürmesi üret; dalgada süreksizlik yok, spektrogramda zipper bandı yok (notebook'ta çizilir; 2026-10-19: notebook yerine `tools/render_offline.py` WAV + PNG üretiyor, Bölüm 3.8).
- **Canlı (2026-10-19'da iki kez değişti; geçerli ölçüt [kararlar.md](kararlar.md) "PR #4 incelemesi": 10 dk, üç senaryo, kayıp blok ≤ 3 zorunlu; kayıp olayları, 20 ms'den uzun aralık sayısı, aralık max ve süre max tanı amaçlı; underflow bayrağı WASAPI'de güvenilmez). Eski metin:** 1 dakika çalma + aynı anda CPU yükü (ör. pencereyi sürükleme, bir derleme) → underrun = 0, callback süresinin p99'u blok süresinin < %30'u, LatencyMon'da kırmızı uyarı yok (Windows; Ubuntu'da Faz 3'te `pw-top` ERR = 0).
- **Kulak testi:** hızlı glissando, ani susturma, el kaybı/dönüş senaryosu tıksız; yapay vibrato açıkken farklı τ değerleri karşılaştırılır.
- **Limiter:** çıkış hiçbir koşulda −6 dBFS'i aşmaz (çevrimdışı `dsp.render` ile en kötü durum girdileriyle kontrol).

### 3.8 Faz 1 A uygulaması (`faz1/dsp-core`, 2026-10-19)

Kararlar [kararlar.md](kararlar.md) "2026-10-19 — Faz 1 kararları"nda. Burada A'nın bu kararlara dayanarak seçtiği uygulama ayrıntıları var; karar değil, PR incelemesinde değiştirilebilir.

**Modüller ve veri akışı.**

```
el / fare / senaryo ─▶ CameraSim (ops.) ─▶ HandGate ─▶ Params(log2f, amp, snap_id) ─▶ Renderer.render() ─▶ blok
  (u_p, u_v)            30 Hz tut, gürültü,   PitchMap,     değişmez tuple                 (callback'te, B)
                        vibrato, el kaybı     VolumeMap
```

- `mapping.py`: `PitchMap` (`log2f = log2(f_min) + oktav·u_p`, varsayılan G3 = 440·2^(−14/12) = 196,0 Hz, 3 oktav); `VolumeMap` (ölü bölgenin üstünde dB'de doğrusal: `u_v` = ölü bölge+ → −52 dBFS, `u_v = 1` → −12 dBFS; tepe −6 dBFS'e eşit veya üstündeyse hata); `HandGate` (el kaybı, snap sayacı); `Params`.
- `audio/dsp.py`: `Renderer`, blok boyutu sabit, bütün tamponlar `__init__`'te ayrılır; `render()` dizi ayırmaz (testte `tracemalloc` ile doğrulanıyor). Azalma tabloları `set_taus()` ile callback dışında hesaplanıp referansla değiştirilir.
- `sim.py`: `CameraSim` (UI döngüsü için `poll(t, el)`, çevrimdışı için `frames()`), `FrameIntervalModel`, senaryo segmentleri. Kare aralıkları ve gürültü aynı tohumdan türetilen iki ayrı rastgele akıştan gelir; böylece kare zamanları elin ne yaptığından bağımsızdır ve senaryo kare zamanlarına göre kurulabilir (release'e göre dönüş segmentleri).
- `audio/analysis.py` ve `tools/render_offline.py`: çevrimdışı ölçüm, WAV ve spektrogram PNG. Çıktı `data/faz1/` (git-ignored). PNG'de dB renk lejantı var; renk ölçeği en yüksek kutunun 60 dB altına kadar (`--spec-range-db`), daha sessiz içerik siyah.

**Seçilen ayrıntılar.**
- **Ölü bölge 0,03** (2026-10-19'da onaylandı). Ses gürültüsü σ 0,4 dB, 40 dB'lik aralıkta `u_v` cinsinden σ ≈ 0,01; 0,03 = 3σ. Kare başına eşiği aşma olasılığı %0,13 (30 fps'te ~25 s'de bir); 0,02 = 2σ ile %2,3 (~1,5 s'de bir). Bu sayılar normal dağılım varsayımıyla hesap; gerçek gürültü Faz 2'de ölçülecek.
- **Snap kuralı (seviye tabanlı, 2026-10-19 kararı).** Tutma süresi (100 ms) içinde dönüşte snap yok, perde glide ile gider. Release sırasında ya da sonrasında dönüşte, o anki genlik release'in başladığı seviyenin %5'inin (−26 dB, `snap_level`) altındaysa snap + attack; üstündeyse snap yok, glide + attack ile kaldığı yerden.
  - Genlik ses thread'inden okunmaz; `HandGate` release başlangıcından tahmin eder: `g/g0 = e^(−Δt/τ_release)`, renderer'ın çalıştırdığı eğrinin aynısı. Bu yüzden `HandGate`'e verilen release τ renderer'ınkiyle aynı olmalı (ortak varsayılan `mapping.RELEASE_TAU_S`). Varsayılanlarla eşik release başladıktan 40 ms · ln 20 = 119,8 ms sonra aşılır.
  - Tahminin hatası: ses thread'i release'i bir sonraki blokta (≤ 5,33 ms sonra) başlatır, yani gerçek genlik tahminden en fazla e^(5,33/40) ≈ 1,14 kat yüksektir (eşikte %5 yerine %5,7).
  - Release kontrol hızında başlar: tutmanın dolduğu ilk karede (100–156 ms). Dönüş de bir sonraki karede görülür; "release'in 20. ms'sinde dönüş" kamerada ~32 ms'de görülür (genlik hâlâ ~%45, glide).
  - Release sessizlikten başladıysa (el ölü bölgedeyken kaybolduysa) dönüş her zaman snap'tir.
  - Senaryo segment 8–9 (release'in 20. ms'sinde dönüş, glide) ve 10–11 (150. ms'sinde dönüş, snap) bunu dinletir; `tests/test_sim.py` beş tohumda render edilen genlikle doğrular.
- **İlk görülme** de snap'tir: başlangıç perdesinden glide olmaz.
- **Limiter:** ±0,501'de sert kırpma (`np.clip`) ve sayaç. Geçersiz hedef (NaN, inf, Nyquist'e eşit veya üstü perde) veya sonlu olmayan çıkış → sessiz blok, genlik (ve bozuksa faz/perde) sıfırlanır, sayaç artar. Geçersiz hedef NumPy'ye girmeden yakalanır; NumPy uyarıları `warnings` modülünden, yani I/O'dan geçerdi.
- **Denormal önlemi:** `|y0 − h| < 1e-12` ise `y0 = h`. 40 s sessizlikte kazanç tam 0'a oturuyor, alt-normal değer görülmüyor (test).
- **Kare aralığı modeli:** %92 olasılıkla N(32, 1) ms, %8 olasılıkla U(44, 56) ms. Ortalama 33,4 ms (29,9 fps), p50 32, p95 ~48,5, maks 56 ms; Faz 0 DSHOW 640×480 sayılarına (29,9 fps, p50 32, p95 48, maks 54–61) üç istatistikle uyduruldu, sürücünün modeli değil.
- **Gürültü** kontrol uzayında eklenir: perde σ cent / (1200·oktav), ses σ dB / (dB/u). Kareler arası bağımsız (beyaz); gerçek landmark gürültüsünün ilintili olup olmadığı Faz 2'de görülecek.

**Çevrimdışı sonuçlar (bulutta hesaplandı; donanım ölçümü değil).** `python tools/render_offline.py tau-table`:

| τ (ms) | fc (Hz) | 6 Hz korunan (formül / ölçülen) | 30 Hz kalan (formül / ölçülen) | 30 Hz basamaklı vibratoda ≥ 20 Hz içeriğin azalması |
|---|---|---|---|---|
| 10 | 15,92 | %93,6 / %93,6 | %46,9 / %46,9 | 7,5 dB |
| 15 | 10,61 | %87,0 / %87,0 | %33,3 / %33,3 | 10,4 dB |
| 20 | 7,96 | %79,8 / %79,8 | %25,6 / %25,6 | 12,6 dB |
| 30 | 5,31 | %66,2 / %66,2 | %17,4 / %17,4 | 15,9 dB |

`python tools/render_offline.py dead-zone` (60 s, el `u_v = 0`'da, σ 0,4 dB, tohum 7): ölü bölge 0 → 449 açılma (karelerin yarısı sesli), 0,02 → 38, 0,03 → 2. (İlk sürümde 451 / 33 / 2 idi; kare aralığı ve gürültü ayrı rastgele akışlara bölününce sayılar biraz değişti.)

**Windows'ta yapılanlar (Emir, 2026-10-19):** `setup_venv.ps1` + testler OK (73 test, 1 atlandı), lock değişmedi. τ 10/15/30 ile WAV kulaklık ve hoparlörde dinlendi: belirgin sorun duyulmadı, τ'lar arasındaki fark kulakla ayırt edilemedi. Emir'in WAV analizi: örnek seviyesinde süreksizlik yok (en büyük adım 0,0187; 1700 Hz sinüs sınırı 0,0249); başlangıç geçişleri tonun ~50 dB altında. Callback süresi, underflow ve yük testleri B'de.

**Tam ses (u_v = 1, −12 dBFS):** senaryoda u_v en fazla 0,8'dir (hedef ≈ −20 dBFS, gürültü ve vibratoyla tepe ≈ −19 dBFS). Tam ses `tests/test_dsp.py` (`test_full_range_sweep_at_full_level_never_hits_limiter`: u_v = 1'de 3 oktav süpürme, tepe ≤ −12 dBFS, limiter 0 blok) ve `tests/test_mapping.py` (`test_levels`) ile kapsanıyor.

**Merge sonrası (Emir, 2026-10-19):** PR #3 merge edildi; snap eşiğinin release başlangıç seviyesine göre alınması onaylandı. Emir'in WAV analizi: süreksizlik yok; segment 9'da glide (300 → 1025 Hz, ses kesilmeden), segment 11'de ses ~30 dB düşmüşken snap.

### 3.9 Faz 1 B uygulaması (`faz1/audio-engine`, 2026-10-19)

Kapsam ve kabul ölçütü [kararlar.md](kararlar.md)'de (ek 3). Çalıştırma rehberi: [faz1.md](faz1.md). Aşağıdakiler B'nin seçtiği uygulama ayrıntıları; karar değil, PR incelemesinde değiştirilebilir.

**Modüller.** Plan tablosundaki `engine.py` + `sd_synth.py` ikilisi tek dosyada birleşti: `src/theremin/audio/engine.py` (`AudioEngine`). İstatistik halkası ve toplayıcı ayrı: `src/theremin/audio/stats.py`. Arayüzsüz ölçüm aracı `tools/engine_probe.py`. Plan 3.1'deki `set_pitch / set_volume / set_gate` arayüzü yerine tek `set_params(Params)` (ya da `engine.params = ...`); el kaybı mantığı A'da `HandGate`'e gittiği için ayrı gate çağrısı yok.

```
kontrol thread'i ──engine.params = Params(...)──▶ callback (PortAudio thread'i, 5,33 ms'de bir)
 (fare/kamera, araçta 30 Hz)    tek atama           params'ı bir kez oku → Renderer.render()
                                                    → mono bloğu tüm kanallara kopyala
                                                    → halka: giriş zamanı, süre, underflow
istatistik thread'i ◀──── CallbackRing ───────────┘
 (0,5 s'de bir boşaltır, yüzdelikler callback dışında)
```

- **Stream:** `sd.OutputStream(samplerate=48000, blocksize=256, dtype='float32', latency='low', channels=cihazın çıkış kanal sayısı, extra_settings=WasapiSettings(exclusive=False))`. Kanal sayısı ve WASAPI ayarı Faz 0'daki `audio_probe.py` yalnız-çıkış testiyle aynı (22,0 ms veren ayar). İşletim sistemine özel tek yer `output_extra_settings()`: WASAPI cihazında shared ayarı, diğer host API'lerde (Ubuntu, Faz 3) PortAudio varsayılanı.
- **GIL devir aralığı:** `start()` süreç genelinde `sys.setswitchinterval(0.001)` yapar, önceki değeri saklar; `stop()` (ve stream açılamazsa `start()`) geri yükler. Parametre `switch_interval_s` (`None` = dokunma). Karar ve ölçüm: [kararlar.md](kararlar.md) "PR #4 incelemesi".
- **Callback:** `perf_counter()` → `status.output_underflow` → `params` bir kez okunur → `render()` → `np.copyto(outdata, out[:, None])`. `out[:, None]` görünümü `__init__`'te bir kez oluşturulur; `copyto` onu (N, kanal) tamponuna yayınlayarak float32'ye yazar, ara dizi yok. Kararlı durumda callback başına ayrılan bellek yalnız küçük Python nesneleri (`perf_counter` float'ları, sayaç int'leri); `tracemalloc` testi 2000 callback'te tepe < 1 kB ve net büyüme < 256 B doğruluyor. İlk çağrılarda NumPy'nin iç önbellekleri (ör. `cumsum`) bir kez ~10 kB ayırıyor; ısınma sonrası tekrar etmiyor.
- **Hata yolları:** callback içinde istisna → sessiz blok + `errors` sayacı (stream durmaz). Beklenen blok boyundan farklı `frames` → sessiz blok + `bad_frames`. Limiter sayaçları (`clip_blocks`, `nonfinite_blocks`) A'nın `Renderer`'ından okunur.
- **Başlatma:** stream açılmadan `renderer.amp = 0` ve faz 0; ilk blok attack (10 ms) ile sessizlikten açılır. Perde durumu korunur; ilk `Params`'taki `snap_id` farklıysa perde snap ile hedefe gider.
- **Durdurma:** `stop()` önce `_stop_params = Params(log2f, 0, snap_id)` sonra `_stopping = True` yazar (bu sırayla, callback ikisini kilitsiz okur). Callback'ler bu hedefle release (40 ms) yapar; `stop()` en az iki blok geçmesini ve render edilen genliğin **−100 dBFS**'in (16 bitlik adımın altı) altına inmesini bekler, sonra `stream.stop()` (kuyruktaki blokları çalar) ve `close()`. −12 dBFS'ten süre 40 ms · ln(10^(88/20)) ≈ 0,41 s. Callback gelmezse 2 s sonra yine kapatır ve `False` döner.
- **Halka:** 2^15 giriş (175 s, 3 dizi ~0,56 MB). Callback önce girişi yazar, sonra `count`'u artırır; okuyucu `count`'un altındakileri okur. Okuyucu bir tur geride kalırsa üzerine yazılan girişleri kayıp sayar (`lost`), karışık veri döndürmez. Callback aralığı ardışık giriş zamanlarının farkı; kayıp varsa o noktadaki fark hesaba girmez.
- **Ölçüm aracı:** senaryolar `idle`, `cpu` (`os.cpu_count()` ayrı süreç, meşgul döngü), `gil` (aynı süreçte saf Python thread'i). Ana thread kontrol thread'i gibi 30 Hz'de `Params` atar (G3–G6 üçgen süpürme, 8 s, varsayılan −30 dBFS). Rapor: kayıp blok (zorunlu ölçüt), süre ve aralık p50/p99/max, iki bloktan (10,67 ms) ve 20 ms'den uzun aralık sayısı, underflow bayrağı (yalnız rapor), limiter ve hata sayaçları, PASS/FAIL. Ham veri `data/faz1/engine_<senaryo>_<zaman>.npz` + `.json`; `--reanalyze` bunları ses kartı olmadan yeniden değerlendirir. `--switch-interval-ms` motorun 1 ms'sini o çalıştırma için değiştirir.
- **Kayıp blok (PR #4 incelemesi):** `stats.count_blocks()`: çapa = ilk callback'ten 1 s sonraki ilk callback (açılışta PortAudio tamponu doldurmak için callback'i art arda çağırabilir); beklenen = (t_son − t_çapa) / (256/48000) + 1; kayıp = beklenen − çapadan sonraki callback sayısı (halkada kaybolan girişler gerçekleşmiş sayılır). Geciken ama art arda gelenlerle telafi edilen callback kayıp sayılmaz. Eşik 3 blok (idle/cpu ±1, uç nokta oynaması ±2'ye kadar, saat farkı < 10 ppm; rapordaki ppm).
- **Kayıp olayları (PR #4 incelemesi):** `stats.loss_events()`. Açık `deficit[k] = (t[k] − t_çapa)/T − (k − çapa)`; tabanı `floor[k] = min(deficit[k … k + 1 s])` ileriye bakar. Geç gelip 1 s içinde art arda gelenlerle telafi edilen callback tabanı oynatmaz; kaybolan blok tabanı boşluktan sonraki ilk callback'te kalıcı olarak yükseltir; saat farkı tabanı callback başına ppm·1e-6 blok kaydırır (20 ppm'de 2e-5), bir basamağa hiç yaklaşmaz. Callback'ler patlamalar ve titreşimle geldiği için taban basamaktan hemen önce küçük adımlarla da tırmanır; 0,25 s içindeki yükselmeler (> 0,1 blok) tek olay sayılır, büyüklüğü grubun sonrasındaki taban eksi 0,25 s önceki taban, zamanı en büyük tekil yükselmenin zamanı. Olay eşiği 0,9 blok: 1 blok, eksi tabanın kendi titreşimi için 0,1 (0–3 ms titreşimli testte tek kayıp blok 0,99 ölçüldü); Windows yeniden analizinde idle/cpu'da yanlış alarm yok, Emir onayladı. Zorunlu ölçüt toplam LOST; olaylar yalnız "ne zaman" için. Bilinen sınır: 0,9 bloğun altındaki kayıplar olay sayılmaz (gil 0,5 ms'de olay toplamı LOST'un %81'i). Ölçümün son 1 s'si aranmaz (ileriye bakan pencere dolmaz). Testler: WASAPI shared'ı taklit eden sentetik seride (10 ms cihaz periyodu, periyot başına art arda callback'ler, durmalar, saat farkı) 2 kayıp + 1 telafi edilen gecikme + 20 ppm → 2 olay; 40 tohumda yanlış olay yok.

**Bulutta doğrulananlar (`tests/test_engine.py`, ses kartı yok):** mono bloğun her kanala kopyalanması, underflow bayrağının sayılması ve halkaya yazılması, limiter sayaçlarının motora ulaşması, istisnada ve yanlış blok boyunda sessiz blok, callback'in bellek ayırmaması, başka thread'den 2000 `Params` değişimi sırasında hatasız çalışma, başlatmada attack (ilk örnek < 1e-3), durdurmada release'in bitmesi (süre ≥ −12 → −100 dBFS release süresi, örnekler arası en büyük adım sinüsün kendi adımı kadar), halka sarma/kayıp, aralıkların boşaltmalar arasında doğru birleşmesi, ölçüm aracının argümanları, rapor ve kayıt biçimi. PortAudio stream'i yerine callback'i kendi thread'inden çağıran sahte stream kullanıldı.

**Windows'ta test edilecek:** gerçek stream'in açılması ve `stream.latency`, üç senaryoda 10 dk underflow, callback süresi ve aralığı, başlat/durdur'da kulakla tık olmaması, `sys.setswitchinterval` etkisi.
- **2026-10-19, Emir:** beş çalıştırma × 10 dk yapıldı ([olcumler.md](olcumler.md) "Faz 1 B"). Underflow bayrağı hiç kalkmadı ama GIL yükünde (5 ms) bloklar kayboldu; ölçüt kayıp bloğa çevrildi, switch interval 1 ms oldu. `--reanalyze` sonucu olcumler.md'de; idle ve cpu geçti, gil 1 ms (5,7 blok) bilinen risk olarak kabul edildi.
- **Faz 1-C ve Faz 3 için:** uygulama kapanışta kayıp blok ve olay özetini yazar (`summarize()` aynı hesabı veriyor).

### 3.10 Faz 1 C uygulaması (`faz1/mouse-ui`, 2026-10-19)

Kararlar [kararlar.md](kararlar.md) "Faz 1-C planı kararları"nda. Çalıştırma rehberi ve kulak testleri: [faz1.md](faz1.md) Bölüm 5. Aşağıdakiler uygulama ayrıntıları; karar değil, PR incelemesinde değiştirilebilir.

**Modüller.**

| Dosya | Görev |
|---|---|
| `tools/mouse_theremin.py` | OpenCV penceresi, çizim, tuşlar, ABX, canlı sayaçlar, kapanış özeti ve kayıt |
| `src/theremin/control.py` | `ControlLoop` thread'i (el kaynağı → CameraSim → HandGate → `engine.set_params`), `MouseSource`, otomatik çalma programları, `AbxRun` |
| `src/theremin/desktop.py` | İşletim sistemine özel tek yer: `GetCursorPos`, sağ tuş (`GetAsyncKeyState`), çalışma alanı (`SPI_GETWORKAREA`), `timeBeginPeriod(1)`; Windows dışında `None` / no-op |
| `src/theremin/notes.py` | ASCII nota adları, en yakın nota + cent, yarım ton çizgileri |
| `src/theremin/audio/report.py` | `engine_probe.py`'den taşınan rapor/kayıt fonksiyonları + küçük yükselmeler (Bölüm 6) + olay bağlamı (işaret, UI donması) |
| `src/theremin/sim.py` (ek) | `tau_probe_scenario()` (7 s), `segment_at()` |

Var olan kodda yalnızca iki küçük ek: `HandGate.state` (ekranda el durumu) ve `StatsCollector.origin` (ilk callback'in `perf_counter` zamanı; işaretleri aynı zaman eksenine koymak için). DSP'ye dokunulmadı.

**Thread'ler ve veri akışı.**

```
UI thread (ana, ~60 Hz)                  kontrol thread'i                         ses thread'i (B, değişmedi)
 imshow + waitKeyEx, tuşlar, çizim        her tikte:                               callback: params'ı bir kez oku
 yayınlar (tek atama):                    el = fare ya da otomatik program        → render (+ blok kaydı) → halka
   UiState(t_tik, görüntü dikdörtgeni,    [sim] CameraSim kare zamanlarında
           yedek fare olayı)  ─────────▶  HandGate.update → engine.params ────▶   istatistik thread'i (B)
   Settings (tuşlar)          ─────────▶  τ → Renderer.set_taus + gate.release_tau_s
 okur: Status, renderer.log2f/amp,  ◀───  Status (el durumu, geçiş, segment)
   collector (canlı LOST, 1 s'de bir)     kayıt: (t, Params), (t, τ'lar), notlar,
                                          blok kaydını boşaltır  ◀──────────────  RecordingRenderer
```

- **Hızlar:** simülasyon kapalıyken kontrol 100 Hz (`--control-hz`); açıkken CameraSim'in kare zamanlarında uyanır (Faz 0 DSHOW aralık modeli, ~30 Hz), yani hedefler tam simüle karenin geldiği anda değişir. UI ~60 Hz (`waitKeyEx` + `timeBeginPeriod(1)`). Kontrol thread'i `time.sleep` ile bekler (Python 3.11+ Windows'ta yüksek çözünürlüklü zamanlayıcı).
- **GIL:** OpenCV'nin Python bağlamaları her çağrıda GIL'i bırakıyor; UI karesinin Python kısmı küçük (bulutta `info_lines` ~0,04 ms, çizim ~0,4 ms, çoğu OpenCV/NumPy içinde; donanım ölçümü değil). Statik arka plan (nota ve dB çizgileri, tuş listesi) bir kez çizilip her karede `np.copyto` ile kopyalanır.

**Pencere dışı = el kaybı.** OpenCV fare olaylarını yalnız pencere içindeyken veriyor, "çıktı" olayı yok. Kontrol thread'i imleci `GetCursorPos` ile okur ve UI'ın her karede `cv2.getWindowImageRect()` ile yayınladığı görüntü dikdörtgeniyle karşılaştırır: içindeyse `u_p = (x − x0 + 0,5)/w`, `u_v = 1 − (y − y0 + 0,5)/h`; dışındaysa el yok. Sağ tuş basılıysa (`GetAsyncKeyState`, pencere dışında bırakılsa da kaçmaz) el yok.
- **Ekran ölçekleme:** süreç DPI-aware yapılmıyor; Windows bu durumda `GetCursorPos`'a, çalışma alanına ve pencere dikdörtgenine aynı ölçekli (mantıksal) koordinatları verir. Doğrulama sayısal: her OpenCV fare olayında olayın konumu ile `GetCursorPos`'tan hesaplanan konum karşılaştırılır; son 50 olayın medyan farkı ekranda ("pointer offset"), tümünün medyanı kapanış özetinde. ~0 px = eşleme doğru (kulak testi T1).
- **Windows dışı yedek:** `GetCursorPos` yoksa OpenCV olay konumu; pencere kenarındaki 8 px'lik bant "dışarı" sayılır. En iyi çaba; hızlı çıkışta bant atlanabilir (Faz 3'te fare aracı gerekmiyor).

**UI eskimesi = el kaybı.** Son UI tikinden 100 ms (`STALE_S`) geçtiyse fare "el yok" sayılır → HandGate 100 ms tutar, sonra release (40 ms). Sürüklemede ses yaklaşık 200–210 ms sonra söner; UI dönünce el geri gelir (snap kuralı A'daki gibi). Otomatik çalma yalnız zamana bağlı, sürüklemede çalmaya devam eder. UI döngüsünün 100 ms'den uzun boşlukları "UI stall" olarak (başlangıç, süre) kaydedilir.

**Otomatik çalma.** Programlar senaryo geçişlerinden oluşur; her geçiş kendi CameraSim'ini geçiş başından aynı tohumla başlatır, yani kare zamanları ve gürültü her geçişte birebir aynı (test: A ve B geçişlerinin yayınlanan Params dizileri τ dışında aynı). Geçişler arasında 0,5 s el yok (`GAP_S`); A/B ve ABX'te glide τ bu sessiz boşlukta değişir.
- `full`: A'nın `default_scenario()` (16 s), döngüde. Vibrato ve gürültü ayarlardan; değişiklikler bir sonraki geçişte uygulanır (senaryonun release'e göre zamanlanmış dönüşleri kare zamanlarına bağlı).
- `ab`: `tau_probe_scenario()` (7 s: 0,5 s sessizlik, 2 s sabit nota + 6 Hz ±30 cent vibrato, 2 s bir oktav glissando, 1 s ~7 yarım ton sıçramalar, 0,5 s el kaybı, 1 s başka yerde dönüş) A, B, A, B … Vibrato bu senaryoda el yolunun parçası (CameraSim'in vibratosu mutlak zamanı kullanıyor, geçişler arasında faz değişirdi).
- `abx`: deneme başına A, B, X (X rastgele A ya da B), sonra sessizlik ve cevap. 10 deneme; X dizisi ve cevaplar kayda girer; sonuç `p = P(≥ k doğru | tahmin)` (binom, p = 1/2). ABX sırasında ekranda τ yazmaz, tuşlar kilitli.

**Kayıt ve kapanış.** Çıkışta (`q`, `Esc`, pencere kapatma, `--duration` dolması, konsolda Ctrl+C) kontrol thread'i durur, `engine.stop()` release yapar, release blokları da blok kaydından alınır. Özet `engine_probe` ile aynı rapor bloğu + küçük yükselmeler (yalnız |LOST − olay toplamı| > 2 blokken) + her olay için en yakın işaret ve UI donması + UI döngüsü istatistiği + işaret zamanları + imleç kontrolü + ABX sonuçları + "Phase 1 C criterion" satırı. Dosyalar `data/faz1/engine_mouse_<tarih-saat>.npz/.json`: B'nin üç dizisi aynı adlarla (`--reanalyze` okur), ek olarak `ui_t_s`, `ui_stalls`, `marker_t_s`, `control_t_s/log2f/amp/snap_id` ve `taus_t_s/taus_s` (kontrol tarafının zaman çizelgesi: ne yayınlandı, ne zaman), `block_t_s/log2f/amp/snap_id/taus_s` (blok kaydı: her blok neyle render edildi); `.json`'da `mouse` altında notlar, işaretler, UI donmaları, ABX, son ayarlar, kaydedilen ve kaybolan blok sayısı. Zamanlar ilk callback'e göre (s).

**Blok kaydı ve replay** (`render_offline.py replay`, commit sırasında en son). İlk sürüm replay'i kontrol kaydının zaman damgalarından kuruyordu: her callback zamanında o ana kadar yayınlanmış son Params. Bu yarışa açık: kontrol thread'i zaman damgası ile atama arasında GIL beklerken (ör. `GetCursorPos` gibi bir ctypes çağrısından sonra) başlayan callback eski hedefi çalar, replay yenisini. Fark tek blok ve duyulmaz, ama replay o andan sonra farklı fazla sürer. Bulut testinde GIL yükü altında 10 oturumun 6'sında böyle oldu (önce yük yokken nadiren). Çözüm: `theremin.audio.record.RecordingRenderer`, `Renderer`'ın alt sınıfı; `render()` içinde her bloğun aldığı Params'ı ve kullandığı τ'ları önceden ayrılmış bir halkaya yazar (callback kuralları: kilit ve ayırma yok, tracemalloc testi). Kontrol thread'i halkayı her tikte boşaltır (2^15 blok = 175 s pay). τ değişikliği de kesinleşti: `Renderer.set_taus` üç tabloyu sırayla değiştirir, aynı anda çalışan bir callback eski ve yeni tabloları karışık kullanabilirdi; `RecordingRenderer.set_taus` üçünü tek demet olarak verir, `render()` yeni demete blok başında geçer. B'nin `AudioEngine`'i ve A'nın `Renderer`'ı değişmedi; yalnız fare aracı bu alt sınıfı kullanır. Replay blok kaydını sırayla aynı başlangıç durumundaki `Renderer`'dan geçirir; sonuç callback'lerin render ettiği sinyal, kaybolan bloklar hariç. Sahte stream testinde çıktı birebir aynı (float32 çıkışa karşı fark < 1e-6); GIL yükü altında 40 oturumun hepsinde aynı.

**Bulutta doğrulananlar (ses kartı ve ekran yok; `tests/test_control.py`, `test_mouse_theremin.py`, `test_report.py`, `test_record.py`):** dikdörtgen → (u_p, u_v) eşlemesi ve kenarlar; fare kaynağının nedenleri (pencere dışı, sağ tuş, UI eskimesi, yedek olaylar); 100 Hz ve simüle kare zamanlarında güncelleme; UI eskimesinde tut → release zamanlaması; τ tuşlarının renderer'a ve HandGate'e ulaşması; A/B geçişlerinin birebir aynı olması; ABX programının üç geçişten sonra durması ve yeni denemede baştan başlaması; ABX puanı ve p (9/10 → 11/1024); tuş kodları (Caps Lock, Windows ve GTK ok tuşları), ABX kilidi ve τ'nun ABX'te gizlenmesi; ekran yazılarının ASCII olması ve panellere sığması; sahte pencere ve sahte stream ile 2,5 s'lik oturum → kapanış özeti → kayıt → `--reanalyze` → replay (çalınan sinyalle birebir); blok kaydının ayırmasız olması ve τ'ların blok başında geçmesi; küçük yükselmelerin listelenmesi ve > 20 ms aralıkla eşleşmesi; tau probe senaryosunun limiter'sız ve süreksizliksiz render edilmesi.

**Windows'ta test edilecek:** pencerenin açılması ve çalışma alanına sığması, `getWindowImageRect`'in ekran koordinatı vermesi ve imleç ofseti (T1), sürüklemede davranış, gerçek ses ve kulak testleri, `timeBeginPeriod` ile UI hızı, 10 dk ölçüm.

### 3.11 LOST taban yöntemi (2026-10-25, yalnız analiz)

**Neden (Emir, Faz 1-C Oturum 1–2):** eski sayım (beklenen − gerçekleşen, iki uçtaki tek callback'ten) kayıpsız Oturum 1'de dört çalıştırmada da negatif çıktı (ort. −1,25). Oturum 2'de kayıp olayları toplamı 2,2 blokken LOST 0,9 oldu (−1,3). Yani sayım gerçek kayıpları ~1,3 blok eksik gösteriyor: eşik 3 fiilen ~4,3. Emir'in hipotezi H4: çapa ("1 s'den sonraki ilk callback") rastgele bir anın ardından gelen ilk callback olduğu için çoğunlukla bir patlamanın ilki, yani kendi yerine göre geç. Son callback ise bir patlamanın sonuncusu, yani erken. Geç başlangıç ve erken bitiş beklenen blok sayısını azaltır, LOST negatife kayar.

**Yöntem (`stats.count_blocks`):** açık a[k] = (t[k] − t_çapa)/T − (k − çapa), T = 5,333 ms. Taban = 1 s'lik penceredeki (187 callback) en küçük açık; kayıp olaylarındaki taban tanımıyla aynı. **LOST = taban(son 1 s) − taban(çapadan sonraki 1 s)** − kaydı kaybolan callback sayısı. Tabanı veren callback her iki uçta da patlama düzeninin aynı yerinde, en erken gelen callback'tir; uçların patlamadaki yeri sayımdan düşer. Gecikip telafi edilen callback'ler tabanı değiştirmez; kayıp tabanı kalıcı olarak yükseltir; saat farkı her iki yöntemde aynı (ppm × blok).
- **Eski sayımla ilişki:** eski = LOST + (son callback − son pencerenin tabanı) − (çapa − ilk pencerenin tabanı). Rapor üçünü de yazar; çapanın tabanın üstünde olması H4'ün doğrudan ölçüsü.
- **Bilinen sınır:** son 1 s içindeki bir kayıp sayılmaz: o pencerenin tabanı kayıptan önceki callback'lerden gelir. Olaylarda da son 1 s aranmıyor. İki araçta da son 1 s durdurmayı (release + `stream.stop()`) içerir: H1 doğruysa (durdurmada erken gelen callback'ler) son pencerenin tabanı aşağı iner ve taban yöntemi de negatife kayar; `end of run` satırı bunu gösterir. Gerçek veride H1 reddedildi (2026-10-25: −0,05 … +0,22 blok).
- **Kısa çalıştırma:** çapadan sonra iki pencere (2 s) yoksa, yani çalıştırma 3 s'den kısaysa eski sayım kullanılır ve raporda öyle yazar.
- **Hesap maliyeti:** yalnız iki uçtaki pencereler hesaplanır (fare aracının saniyede bir güncellenen canlı LOST sayacı için de ucuz).

**Tanı satırı (`end of run`, H1–H4 için):** son 1 s'nin tabanı bir önceki 1 s'ninkinden ne kadar aşağıda ve o en erken callback son callback'ten kaç ms önce. Kayıp tabanı yalnız yükseltebilir; aşağı inmesi erken gelen callback demek: durdurmada art arda istenen bloklar (H1) ya da yükü kalkmış release (H2). Ayrıca `intervals < 1 ms` = art arda gelen callback'lerin payı, B ile C'nin patlama düzenini karşılaştırmak için (H3, `timeBeginPeriod(1)`).

**Sentetik yanlılık testi (`tools/engine_probe.py --bias-check`, ölçüm değil):** `theremin.audio.callback_model` WASAPI shared + PortAudio'yu modelliyor: her 10 ms'lik cihaz periyodunda (0–0,5 ms ya da 0–3 ms uyanma titremesi) callback 480 kare tamponlanana kadar art arda çağrılıyor (periyot başına 1 ya da 2 callback); takılmada (GIL) tampon boşalırsa eksik kareler kaybolur ve model kaç kare kaybolduğunu bilir. Durum başına 100 tohum, çalıştırma 15–240 s; hata = LOST − gerçek kayıp (blok):

| Durum | Yöntem | Ortalama | sd | min | max |
|---|---|---|---|---|---|
| kayıpsız, titreme 0–0,5 ms | taban | +0,000 | 0,009 | −0,031 | +0,036 |
| | eski (uç nokta) | −0,706 | 0,282 | −1,191 | −0,198 |
| kayıpsız, titreme 0–3 ms | taban | −0,005 | 0,048 | −0,142 | +0,119 |
| | eski (uç nokta) | −0,610 | 0,335 | −1,403 | +0,159 |
| 1–3 kayıp (12–80 ms takılma, 0–31 blok), 0–0,5 ms | taban | −0,001 | 0,010 | −0,027 | +0,033 |
| | eski (uç nokta) | −0,691 | 0,267 | −1,164 | −0,202 |
| 1–3 kayıp, 0–3 ms, saat +20 ppm | taban | +0,000 | 0,054 | −0,161 | +0,150 |
| | eski (uç nokta) | −0,635 | 0,328 | −1,555 | +0,112 |

- Modelde H4'ün mekanizması var: çapa tabanının ortalama 1,16 blok üstünde (patlamanın ilki), eski sayım ortalama −0,6…−0,7. Gerçek veride −1,25 ölçüldü; modelin patlama düzeni gerçek kartınkinin aynısı değil (varsayım). Gerçek düzen yeni `intervals < 1 ms` satırında görülecek.
- **Gerçek veride (Emir, 2026-10-25; [olcumler.md](olcumler.md) "Taban yöntemiyle yeniden analiz"):** çapa tabanının ~2,1 blok üstünde (modelde 1,16), son callback ~0,8 (modelde 0,46); model patlama düzenini eksik temsil ediyor. `intervals < 1 ms` payı gerçekte %46,5–46,8, modelde %46,7 (hesap): pay tutuyor, çapanın geç kalması tutmuyor. Model yöntemin mekaniğini sınar; yukarıdaki yanlılık sayıları gerçek kaymanın büyüklüğünü vermez.
- Testler (`tests/test_engine.py`): kayıpsız 100 tohumda taban yönteminin ortalaması |·| < 0,02 ve en büyük hatası < 0,05 (0,5 ms) / < 0,2 (3 ms); kayıplı 100 tohumda (0 ve +20 ppm) hata < 0,1 blok; eski sayımın ortalaması < −0,3 (modelde yanlılığın varlığı).
- **Gerçek gürültü (Emir, 2026-10-25, 12 dosya):** olaysız 8 çalıştırmada −0,0 … +0,4 blok (eski sayım −1,7 … +0,5); taban yöntemi gerçek veride doğrulandı ([kararlar.md](kararlar.md) "Taban yöntemiyle yeniden analiz"). Eşik 3 değişmedi (Emir); gürültü ölçüldüğü için konuşulacak.

---

## 4. Kararlar (Faz 0 + Faz 1)

2026-10-13'te Emir karar verdi. Ayrıntı ve gerekçeler: [kararlar.md](kararlar.md). Numaralar Emir'in kararlarındaki numaralardır.

### Faz 0

| # | Konu | Karar |
|---|---|---|
| 1 | Ortam aracı | `venv` + `pip` |
| 2 | Python sürümü | 3.12, Windows'ta `py -3.12`; Ubuntu'yla aynı sürüm |
| 3 | ROS izolasyonu | Windows'ta geçersiz. Ubuntu için: `setup_venv.sh` → `activate`'e `unset PYTHONPATH`; `.vscode/settings.json`'da yalnızca `linux` anahtarında `PYTHONPATH` temizlenir |
| 4 | Kamera gecikmesi ölçüm yöntemi | Ekran ms sayacı + telefon fotoğrafı |
| 5 | Ana platform | Windows 11; Ubuntu ölçümü Faz 3'ten sonra |
| 6 | Harici 60 fps kamera | Faz 0 rakamlarından sonra |

Ölçümle karar verilecek (açık): WASAPI shared / exclusive; kamera backend'i DSHOW / MSMF. **2026-10-19 Faz 0 kapanışında karar verildi:** WASAPI shared, kamera DSHOW 640×480, harici kamera kapsam dışı (6), blok 256 (8), 48000 Hz (9); ayrıntı [kararlar.md](kararlar.md).

### Faz 1

| # | Konu | Karar |
|---|---|---|
| 7 | Ses motoru başlangıcı | sounddevice + NumPy (WASAPI) |
| 8 | Blok boyutu | 256; Faz 0 ölçümleri `olcumler.md`'ye girince kesinleşir |
| 9 | Örnekleme hızı | Ses cihazının Windows varsayılan biçimi; WASAPI shared modda stream hızı bununla eşleşmeli. Faz 0 ölçümüyle kesinleşir |
| 10 | Yumuşatma yöntemi | Düştü; yerine kapalı form (Düzeltme 1, Bölüm 3.4) |
| 11 | Glide süresi | τ varsayılan 15 ms, ayarlanabilir; kesin değer simülasyonda kulakla |
| 12 | Perde aralığı | 3 oktav (≈ 9 cent/px), ayarlanabilir; 2026-10-19: G3–G6 (196–1568 Hz) |
| 13 | Ses eğrisi ve yönü | Taban −40 dB, el aşağı = sessiz; `u_v = 0` tam sessizlik |
| 14 | Faz 1 tınısı | Yalnızca sinüs |
| 15 | Fare arayüzü | OpenCV penceresi |
| 16 | Kamera simülasyon modu | Faz 1'de var (yapay vibrato ve el kaybı/dönüş dahil) |

### Düzeltmeler

1. Yumuşatma: tek kutuplu filtrenin kapalı formu; azalma dizisi önceden hesaplanır; genlikte ayrı attack/release τ (Bölüm 3.4).
2. Glide/vibrato takası; simülasyona yapay vibrato ve el kaybı/dönüş; bütçeye "yumuşatma gecikmesi ≈ τ" (Bölüm 3.4, 3.6).
3. √n kazancı iyimser; Faz 2'de ölçülecek (Bölüm 5).
4. snap bayrak değil sayaç: `snap_id` (Bölüm 3.2).
5. Güvenlik limiteri: son aşamada sabit −6 dBFS tavan, her koşulda aktif (Bölüm 3.4).

---

## 5. Faz 2'ye devredilen ölçümler (Düzeltme 3)

Avuç merkezi gibi n noktanın ortalamasının gürültüyü ~√n azaltacağı varsayımı iyimser, çünkü aynı elin landmark hataları birbirinden bağımsız değil (model eli bir bütün olarak tahmin eder; bir karede kayan tahmin noktaları birlikte kaydırır). Faz 2'de:

- **Titreme:** El sabitken avuç merkezinin titremesi ile tek bir noktanın titremesi ayrı ayrı ölçülür (px ve cent cinsinden). Oran, ortalamanın gerçek kazancını verir.
- **Vibrato landmark'lara ulaşıyor mu:** 6 Hz vibrato 30 fps'te döngü başına yalnızca 5 kare demek. Kasıtlı 6 Hz vibrato yapılırken kontrol sinyalinin spektrumunda 6 Hz tepe görülüyor mu, genliği ne kadar?

---

## 6. Açık notlar (karar değil)

- **Faz 3, kamera fps kontrolü (Emir, 2026-10-14).** Faz 0'da düşük ışık telafisi açıkken kamera ~15–20 fps'e düştü; kapatınca 30 fps ([olcumler.md](olcumler.md) "Kamera — bulgular"). Ayar sürücüde kalıcı ama sürücü güncellemesi veya başka bir uygulama onu geri açabilir. Bu yüzden uygulama açılışta **benzersiz fps'i** (bir önceki kareyle aynı olmayan kareler) ve **benzersiz kare aralığı p50'sini** ölçsün ve uyarsın.
  - **Önerilen eşik (Emir, 2026-10-14; Faz 3'te kesinleşir):** benzersiz fps < 25 **veya** benzersiz aralık p50 > 40 ms ise uyar.
  - Gerekçe: normal durum (telafi kapalı) 28,8–29,9 fps / p50 32 ms; arıza (telafi açık) 15–20 fps / p50 48–64 ms. Eşik iki bölgenin ortasında ve her iki tarafa ~4–5 fps / ~8 ms pay bırakıyor.
  - İki ölçüt birlikte: fps kopya karelerle yanıltılabiliyor, p50 tek tük gecikmelere duyarsız.
  - Uyarı mesajı kullanıcıya düşük ışık telafisini kapatmasını söylesin ve [faz0.md](faz0.md) 3.3'teki adımı göstersin. Kare sayısına bakılmaz: MSMF kare kopyalayarak ortalamayı 30 fps'te tutabiliyor (oturum 2'de 300 karenin 11–12'si kopya), düşüş ancak benzersiz karelerle yakalanır.
- **Faz 2, pozlamayı kısa sabitlemek (Emir, 2026-10-19; karar değil).** Kazancı: gecikme ve hareket bulanıklığı azalır. Koyu/gürültülü görüntünün MediaPipe'a etkisi ölçülecek. Gerekçe ve ilk not: Oturum 3'te düşük ışık telafisi kapalıyken de kamera koyu bir sahneye bakınca 19,96 fps'e (p50 48 ms) indi; aynı yerde beyaz sahneyle 29,95 fps (p50 32 ms). fps'i odanın ışığı değil, kameranın gördüğü sahnenin parlaklığı belirliyor; değerler basamaklı (30 / 20 / 15 fps). Hipotez: 50 Hz titreme önleme, pozlamayı 10 ms katlarında seçiyor ([olcumler.md](olcumler.md) Oturum 3).
  - Seçenek: uygulama otomatik pozlamayı kapatıp pozlamayı kendisi sabitler (`CAP_PROP_AUTO_EXPOSURE` / `CAP_PROP_EXPOSURE`).
  - Artısı: fps ışıktan bağımsız olur, hareket bulanıklığı azalır.
  - Eksisi: görüntü koyu ve gürültülü olur.
  - MediaPipe'ın koyu ve gürültülü görüntüye dayanıklılığı Faz 2'de ölçülecek; karar o rakamla.
  - İlişkili: yukarıdaki Faz 3 fps uyarısı, telafi kapalıyken koyu sahnede de tetiklenir (19,96 fps < 25, p50 48 ms > 40). Uyarı metninin yalnız telafiyi mi, sahne parlaklığını da mı söyleyeceği o zaman belirlenir.
- **Faz 1/4, glide τ ve One Euro parametreleri (Emir, 2026-10-19; karar değil).** Gecikme bütçesiyle birlikte seçilecek ([olcumler.md](olcumler.md) "Faz 0 özeti": toplam ~110 ms, en büyük kalem kamera). Faz 1-C'de kulak testleriyle (A/B + ABX) seçilen glide τ yalnızca **ön seçim**; kesin değer Faz 4'te One Euro ile birlikte ([kararlar.md](kararlar.md) "Faz 1-C planı kararları").
- **Faz 4, kontrol sinyalinde kısa vadeli öngörü (Emir, 2026-10-19; karar değil).** El hızından ~20–30 ms ileri tahmin; deney. Hedefi aşma riski ölçülecek.
- **Faz 1-C, LOST uçlarının patlama düzeni (H1–H4, 2026-10-20/25) — kapandı.** Eski sayım tek yönlü negatifti; taban yöntemine geçildi (3.11). Sonuç (Emir, 2026-10-25, `--reanalyze`): H4 doğrulandı (çapa tabanın ~2,1 blok, son callback ~0,8 blok üstünde; fark ≈ −1,3 = eski kayma); H1 ve H2 (`end of run` −0,05 … +0,22 blok) ve H3 (`intervals < 1 ms` payı B ve C'de aynı, %46,5–46,8) reddedildi ([olcumler.md](olcumler.md) "Taban yöntemiyle yeniden analiz").
- **Faz 1-C, olay toplamı LOST'tan saparsa küçük yükselmeler (Emir, 2026-10-19; karar değil).** Faz 1-C ölçümünde olay toplamı LOST'tan belirgin saparsa açığın tabanındaki 0,3–0,9 blok arası yükselmeler ayrıca listelensin ve > 20 ms aralıklarla eşleşip eşleşmediğine bakılsın. Arka plan: Windows yeniden analizinde olay toplamı LOST'tan az çıktı (5 ms'de %1, 1 ms'de −2,3 blok, 0,5 ms'de −21,5 blok = %19). Hipotez: 0,9 bloğun altında küçük kayıplar var; 0,5 ms'de 67 uzun aralığın 34'ü olay oldu, kalan 33 aralığa 21,5 blok (aralık başına ~0,65) düşüyor. 1 ms'deki fark uç nokta gürültüsüyle (±1–2 blok) de açıklanabilir ([olcumler.md](olcumler.md) "Faz 1 B"). **Sonuç (Emir, 2026-10-25):** liste raporda var (|LOST − olay toplamı| > 2 iken); gil 1 ms'de 25 yükselme, toplam 9,0 blok, ama LOST − olay toplamı yalnız 3,7 ve hiçbiri > 20 ms aralığın yanında değil. Liste gürültü içeriyor: **yalnız tanı, kararlarda kullanılmaz** ([kararlar.md](kararlar.md)). gil 1 ms'deki 3,7 blokluk farkın kaynağı açık.
- **Faz 3, ses motorunu ayrı bir sürece taşımak (Emir, 2026-10-19; karar değil, tetikleyicisi belli; 2026-10-25'te Faz 3'e taşındı).** Faz 3 ölçümünde **kayıp blok > 3** ya da duyulur tekleme olursa ses motoru ayrı bir sürece taşınacak (tetikleyici 2026-10-19 yeniden analizden sonra güncellendi; ilk yazımda "> 0"): parametreler paylaşımlı bellekle aktarılır, `AudioEngine` arayüzü (`start`, `stop`, `set_params`, `counters`) değişmez.
  - Faz 1-C'de devreye girmedi (Oturum 3: 10 dk gerçek yükte LOST −0,1, olay 0, tekleme yok; [kararlar.md](kararlar.md) "Faz 1-C kabulü"). Tek süreç + switchinterval 1 ms kalıyor; Faz 3'te MediaPipe yüküyle yeniden sınanacak.
- **Faz 1-C Oturum 2'deki kaybın nedeni (Emir, 2026-10-25; açık not).** Tek kayıp t = 1312,83 s'de 2,2 blok, bir UI donmasıyla (764 ms) aynı anda. Oturum 3'te 55 donma (biri 30,4 s) hiç kayıp üretmedi: donma tek başına neden değil; o anki başka etken bilinmiyor ([olcumler.md](olcumler.md) "Faz 1-C Oturum 2", "Faz 1-C Oturum 3").
