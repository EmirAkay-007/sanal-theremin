# Faz 0 — Ölçüm rehberi (Windows 11, PowerShell)

Bu rehber Faz 0 ölçümlerini adım adım yaptırır. Her adımda: ne yapılır, neden, beklenen çıktı ve "sorun varsa ne görürüm".
Sonuçlar [olcumler.md](olcumler.md)'ye yazılır. Yöntemin gerekçesi: [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 2. Kararlar: [kararlar.md](kararlar.md).

Araçlar `tools/` altında, her biri tek dosya ve `--help` ile tüm seçeneklerini gösterir:

| Araç | Ölçtüğü |
|---|---|
| `tools/camera_probe.py` | İstenen/gerçekleşen format, çözünürlük, fps, BUFFERSIZE; açılma süresi; gerçek fps ve kare aralığı (ort., p95) |
| `tools/cam_latency.py` | Cam-to-screen gecikmesi: flash modu (otomatik, ana yöntem) ve ekranda ms sayacı + telefon fotoğrafı (çapraz kontrol); çizim döngüsü aralığı, pencerenin bulunduğu ekranın Hz'i |
| `tools/audio_probe.py` | WASAPI shared/exclusive × blok 128/256/512: `stream.latency`, underflow, loopback tık gidiş-dönüşü; `--test inout`: giriş ve çıkış modu ayrı, mod farkları; `--test split`: ayrı giriş ve çıkış stream'i, exclusive çıkış kazancı |

Örnek çıktılardaki `…` yerleri senin ölçümünle dolacak; buradaki örnekler yalnızca çıktının biçimini gösterir, rakam değildir.

---

## 1. Ölçüm koşulları (her oturumda)

- **Prizde ve hep aynı güç modunda** (Ayarlar → Sistem → Güç ve pil → Güç modu: "En iyi performans"). Neden: i7-13650HX'te güç tasarrufu iş parçacıklarını E-çekirdeklere iter ve saati düşürür; kamera fps'i de ses callback süresi de değişir, ölçümler karşılaştırılamaz olur.
- **İyi aydınlatma** (kamera ölçümleri). Neden: kamera loş ışıkta pozlamayı uzatır ve fps'i kendiliğinden düşürür. Bu etkiyi görmek için kamera sondası bir kez de loş ışıkta çalıştırılır; tabloda "Işık" sütunu var. Belirleyici olan **kameranın gördüğü sahnenin** parlaklığı: düşük ışık telafisi kapalıyken bile kamera koyu bir ekrana bakınca 20 fps'e indi, aynı yerde beyaz ekranla 30 fps verdi ([olcumler.md](olcumler.md) Oturum 3).
- **Bluetooth kulaklık yok.** Dahili hoparlör veya kablolu kulaklık.
- Arka planda video görüşmesi, tarayıcıda video, oyun gibi kamera veya ses kullanan uygulama kapalı.
- Oturumu [olcumler.md](olcumler.md) "Ölçüm koşulları" tablosuna bir satır olarak yaz.

**Sorun varsa:** Güç modu menüsü yoksa veya gri ise laptop pilde olabilir; prize tak. Dell'in kendi güç uygulaması (Dell Power Manager / Alienware Command Center) Windows'un modunu ezebilir; oradaki modu da not et.

### 1.1 Çıktıları kaydetme

Her aracın çıktısı hem ekranda görünsün hem dosyaya eklensin. `data/` git'e girmez. Terminali açınca bir kez:

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force data\faz0 | Out-Null
```

Sonra her çalıştırma bu kalıpla:

```powershell
python -u tools\camera_probe.py --backend dshow | Tee-Object -Append data\faz0\kamera.txt
```

- `-u`: Python çıktıyı tamponlamadan yazar; yoksa satırlar boru (`|`) üzerinden geç ve toplu gelir.
- `Tee-Object -Append`: çıktıyı ekranda gösterir ve dosyanın sonuna ekler; aynı dosyada birden çok çalıştırma birikir.
- İlk iki satır: PowerShell'in ve Python'un boru üzerinden UTF-8 konuşmasını sağlar. Yoksa ffmpeg'in Türkçe cihaz adları ve `→` gibi karakterler bozulur.

---

## 2. Python ve venv

### 2.1 Python 3.12 var mı?

```powershell
py -0p
```

**Beklenen:** Listede `-V:3.12` satırı ve yolu, ör. `-V:3.12 *  C:\Users\…\Python312\python.exe`.

**Sorun varsa:**
- `py` tanınmıyor: Python Launcher kurulu değil. Python 3.12'yi kur: `winget install Python.Python.3.12` veya python.org'dan 3.12 Windows installer ("py launcher" seçeneği işaretli).
- Listede 3.12 yok: aynı kurulumla 3.12'yi ekle (diğer sürümler kalabilir).
- `python` yazınca Microsoft Store açılıyor veya `where.exe python` ilk satırı `…\WindowsApps\python.exe`: bu Store'un yönlendirme taslağı. Ayarlar → Uygulamalar → Gelişmiş uygulama ayarları → Uygulama yürütme takma adları → `python.exe` ve `python3.exe` kapalı.

### 2.2 venv'i kur ve etkinleştir

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_venv.ps1
.\.venv\Scripts\Activate.ps1
python scripts\check_env.py
```

**Beklenen:** Son satır `All checks passed.`; istem satırının başında `(.venv)`.

**Sorun varsa:**
- `Activate.ps1 cannot be loaded because running scripts is disabled on this system`: PowerShell'in yürütme politikası betiği engelliyor. Bir kez:
  ```powershell
  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
  ```
  `RemoteSigned` yalnızca senin kullanıcın için yerel betiklere izin verir; internetten inen imzasız betikler yine engellenir.
- `check_env.py` hata veriyorsa mesajı aynen kaydet; ölçüme geçme.

### 2.3 Donanımsız testler

```powershell
python -m unittest discover -s tests -v
```

**Beklenen:** Son satırlar `Ran … tests` ve `OK`. Bu testler kamera ve ses kartı kullanmaz: argüman ayrıştırma, OpenCV 5 sabitleri, FOURCC çözme, istatistik ve sentetik sinyalle tık tespiti.

**Sorun varsa:** `FAILED` satırındaki test adını ve hatayı kaydet; araçları çalıştırmadan önce bunu çözelim.

---

## 3. Kamera

### 3.1 İzin ve çakışma

- Ayarlar → Gizlilik ve güvenlik → Kamera: "Kamera erişimi" açık ve **"Masaüstü uygulamalarının kameranıza erişmesine izin verin" açık.** Kapalıysa OpenCV hata vermeden açılmayabilir veya siyah kare döndürebilir.
- Aynı sayfanın altında "Son etkinlik" kamerayı en son hangi uygulamaların kullandığını gösterir. Kamera aynı anda yalnızca bir uygulamada açılabilir: Kamera uygulaması, Teams, Zoom, Discord, tarayıcı sekmeleri kapalı olmalı. Kamera LED'i yanıyorsa birisi kullanıyor.

### 3.2 Kameranın adı ve DirectShow'un sunduğu modlar

```powershell
Get-PnpDevice -Class Camera,Image -PresentOnly
winget install Gyan.FFmpeg          # bir kez; sonra yeni bir PowerShell aç
ffmpeg -hide_banner -f dshow -list_devices true -i dummy
ffmpeg -hide_banner -f dshow -list_options true -i video="<kamera adı>"
```

**Neden:** Windows'ta `v4l2-ctl` yok. ffmpeg, DirectShow sürücüsünün sunduğu her format × çözünürlük × fps kombinasyonunu listeler. Aradığımız: MJPG'de 640×480 ve 1280×720 için en yüksek fps.

**Beklenen:** `-list_devices` çıktısında `"<kamera adı>" (video)` satırı. `-list_options` çıktısında şuna benzer satırlar:
```
vcodec=mjpeg  min s=1280x720 fps=… max s=1280x720 fps=…
pixel_format=yuyv422  min s=640x480 fps=… max s=640x480 fps=…
```
Bunları olcumler.md "Kamera: desteklenen modlar" tablosuna yaz.

**Sorun varsa:**
- `ffmpeg` tanınmıyor: winget kurulumundan sonra PowerShell'i kapatıp yeniden aç (PATH yenilenir). Bazı makinelerde (Emir'inkinde, 2026-10-14) winget `ffmpeg.exe`'yi `WinGet\Links`'e koymuyor, PATH'i değiştiriyor; aynı terminalde hemen çalıştırmak için tam yolu bul ve `&` ile çağır:
  ```powershell
  $ffmpeg = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter ffmpeg.exe | Select-Object -First 1).FullName
  & $ffmpeg -hide_banner -f dshow -list_devices true -i dummy
  ```
- İki kamera görünüyorsa biri Windows Hello IR kamerası olabilir; adında "IR" geçeni değil, RGB olanı kullan. OpenCV'de `--device 0` yanlış kamerayı açarsa `--device 1` dene.
- `-list_options` "Could not enumerate video options" veriyorsa kamera başka bir uygulamada açık.

### 3.3 Kamera sondası (`tools/camera_probe.py`)

**Önce (zorunlu): düşük ışık telafisini kapat.** Kamera sürücüsündeki "Low Light Compensation" açıkken kamera pozlamayı uzatıp fps'i düşürür (bu makinede oda ışığında 15,6 fps; [olcumler.md](olcumler.md) "Kamera — bulgular"). Ayar sürücüde kalıcıdır, bir kez kapatmak yeter:

```powershell
python tools\camera_probe.py --backend dshow --show-settings --warmup 60
```

Açılan pencerede **Camera Control** sekmesi → **Low Light Compensation** kutusunu kapat, Tamam'a bas. **Bu çalıştırmanın sonuçlarını kullanma:** ayarı ölçüm sırasında değiştirmek kamerayı yeniden başlatır ve ölçümü bozar. `--warmup 60` yalnızca pencereyi açık tutmak için. Ölçümleri sonra ayrı çalıştırmalarla yap. Ayar sürücü güncellemesiyle veya başka bir uygulamayla (ör. Kamera uygulaması, Dell yazılımı) yeniden açılabilir; şüphelenirsen pencereyi tekrar aç ve bak.

Varsayılan istek: MJPG, 640×480, 30 fps, BUFFERSIZE=1; ilk 2 s ısınma kareleri sayılmaz, sonra 300 kare ölçülür. İyi ışıkta şu üç çalıştırmayı yap, sonra loş ışıkta tekrarla:

```powershell
python tools\camera_probe.py --backend dshow
python tools\camera_probe.py --backend msmf --msmf-hw-transforms on
python tools\camera_probe.py --backend msmf --msmf-hw-transforms off
```

Kamera daha yüksek mod destekliyorsa (3.2'deki liste) ayrıca dene, ör. `--width 1280 --height 720 --fps 60`.

**Neden üç çalıştırma:** DSHOW ve MSMF'nin hangisinin daha az gecikmeli ve kararlı olduğu ölçümle seçilecek (açık konu). MSMF'nin açılışı bazı kameralarda saniyeler sürüyor; bilinen çözüm donanım dönüşümlerini kapatmak (`OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0`). Araç bu değişkeni `cv2` import edilmeden önce ayarlar; OpenCV onu MSMF kaynağı açılırken okur. Açık/kapalı iki ayrı süreçte ölçülür.

**Beklenen çıktı (biçim):**
```
OpenCV 5.0.0, backend DSHOW, device 0

Timing (perf_counter)
  open (constructor)    :      … ms
  apply settings (set)  :      … ms
  first frame (read)    :      … ms
  open -> first frame   :      … ms

set() returned (True = backend accepted the call, not proof it applied)
  FPS        …
  ...
Requested vs read back (get)
  FOURCC         MJPG  ->  …
  size       640x480   ->  …x…   (frame array: …x…)
  FPS           30.00  ->  …
  BUFFERSIZE        1  ->  …

Measured
  fps                   : …
  frame interval mean   : … ms
  frame interval p50    : … ms
  frame interval p95    : … ms
  frame interval max    : … ms
  failed reads          : …
  identical to previous : … of 300 frames
  unique fps            : …
  unique interval p50   : … ms
  unique interval p95   : … ms

Row for docs/olcumler.md (fill in the #, light and note columns):
| | DSHOW | - | MJPG 640x480 30 | … | 1 -> … | … | … | … | … | … | … | … | … | | |
```
Son satırı olcumler.md'deki tabloya yapıştır; "#", "Işık" ve "Not" sütunlarını doldur (Not: telafi açık/kapalı).

**Çıktıyı okurken:**
- `set()` `True` döndürmesi ayarın uygulandığını kanıtlamaz; asıl bilgi `get` ile okunan değer ve `frame array` boyutudur.
- **MSMF'de FOURCC satırı kameranın formatını göstermez.** OpenCV 5 kaynağına göre (`cap_msmf.cpp`) MSMF yerel formatı yalnız çözünürlük ve fps'e göre seçer; `CAP_PROP_FOURCC` dönüştürülmüş çıkış formatıdır. Bu yüzden MSMF'de FOURCC `set()` `False` döner ve okunan değer `not a FOURCC` görünebilir. MSMF'nin MJPG mi YUY2 mi kullandığını en iyi benzersiz fps gösterir (aşağıda).
- **BUFFERSIZE:** OpenCV 5 kaynağında ne DSHOW ne MSMF `CAP_PROP_BUFFERSIZE`'ı işliyor; araç yine de ayarlayıp okunan değeri yazar. Okunan değer 1 değilse tampon ayarı uygulanmıyor demektir; tabloya okunan değeri yaz.
- **DSHOW'da ayar sırası önemli:** Genişlik/yükseklik FOURCC'siz değişirse sürücü varsayılan tipe, FPS değişirse FOURCC'siz yeniden başlar. Araç bu yüzden FPS → genişlik → yükseklik → FOURCC sırasıyla ayarlar.
- **fps tek başına yetmez, aralık dağılımına bak.** 2026-10-14'te MSMF (HW on, telafi açık) ortalama 30 fps verdi ama p50 7 ms'ydi: kareler ikişer geliyordu. Bu iki şey olabilir: kamera kareleri toplu teslim ediyor (her kare yeni) ya da backend aynı kareyi iki kez veriyor (kopya). Araç her kareyi bir öncekiyle bayt bayt karşılaştırır: `identical to previous` kopya kare sayısıdır, `unique fps` ve `unique interval` yalnızca değişen karelerden hesaplanır. Gerçek ardışık kareler sensör gürültüsü yüzünden pratikte bayt bayt aynı olmaz; tam karanlıkta veya kamera kapağı kapalıyken bu ayrım bozulabilir.
- MSMF'nin MJPG mi YUY2 mi seçtiğini en iyi `unique fps` gösterir: bu kamerada YUYV 1280×720 en fazla 10 fps (3.2'deki liste), bu yüzden 1280×720'de 10 fps'in üstündeki benzersiz fps MJPG demektir.
- Kare aralığı p95'i ortalamadan çok büyükse (ör. ortalama 33 ms, p95 60 ms+) kareler düzensiz geliyor: düşük ışık, USB bant genişliği veya CPU güç modu.

**Sorun varsa:**
- `ERROR: camera did not open`: izin (3.1), başka uygulama, yanlış `--device`.
- `camera opened but returned no frame`: genelde izin kapalı veya kamera başka uygulamada.
- MSMF'de `open -> first frame` birkaç saniye: `--msmf-hw-transforms off` ile farkı ölç; tabloda iki satır olarak dursun.
- Ölçülen fps istenenin yarısı civarında: düşük ışık telafisi yeniden açılmış olabilir (bu bölümün başındaki adım). Ne değiştirdiğini "Not" olarak yaz.

### 3.4 Cam-to-screen gecikmesi (`tools/cam_latency.py`)

Aracın iki modu var. Ölçümü **flash modu** yapar (otomatik); **counter modu** (telefon fotoğrafı) 3–5 fotoğraflık çapraz kontrol içindir. İki mod da aynı büyüklüğü ölçer: kamera pozlaması + aktarım + yakalama + çizim + ekran gecikmesi. Ses yolunda ekran yok; bu yüzden sonuç kamera gecikmesinin **üst sınırıdır**. Ekran gecikmesi yenileme hızına bağlı olduğu için tabloda "Ekran Hz" sütunu var.

Ölçümden önce 3.3'teki adımla düşük ışık telafisinin kapalı olduğundan emin ol; kayıt için 1.1'deki `Tee-Object` kalıbını kullan (ör. `data\faz0\gecikme.txt`).

**Geçerlilik kuralı:** Araç sonda `Camera frames` satırında kameranın gerçek hızını yazar (`rate … fps`). Bu ~30 fps değilse ölçüm **geçersizdir**: kamera pozlamayı uzatmış, gecikme de kare aralığı da büyümüştür (oturum 3, çalıştırma 1: 20,34 fps'te düşen kenar 107 ms, 30 fps'te 68 ms). Sahneyi aydınlat (aşağıda: arka planda beyaz pencere) ve tekrarla.

#### 3.4.1 Ana ölçüm: flash modu

İki kurulum var; ana yöntem harici monitör, ayna alternatif. İkisinde de rakam okumak gerekmez: önizlemede beyaz karenin görünmesi yeterli.

**Kurulum A (ana): harici monitör.** Laptop kamerası, ölçüm penceresinin açık olduğu harici monitöre bakar (oturum 3'te 45–50 cm).

1. **Win+P → Genişlet.** Neden: "Çoğalt" modunda iki ekran aynı görüntüyü gösterir ve Windows ikisini tek yenileme hızında sürer; "Genişlet" modunda pencere yalnız monitörde ve monitörün kendi hızında çizilir.
2. Monitörü laptop kamerasının karşısına koy.
3. Monitörde arka plana **tam ekran beyaz bir pencere** aç (ör. Not Defteri, ekranı kaplayacak kadar büyütülmüş). Neden: kameranın gördüğü sahne koyu olunca kamera pozlamayı uzatıp 20 fps'e iner (3.4'teki geçerlilik kuralı).
4. Aracı başlat:
   ```powershell
   python -u tools\cam_latency.py --backend dshow --mode flash
   ```
   `--mirror` verme: kamera ekranı doğrudan görüyor.
5. Pencere birincil ekranda (laptop) açılır. **Win+Shift+→** ile monitöre taşı.
6. Önizlemede beyaz karenin göründüğünü kontrol et. Kare önizlemenin tamamını kaplamasın (aşağıdaki pozlama notu).
7. **Space'e basmadan önce pencereye bir kez tıkla.** Neden: tuşu OpenCV penceresi alır; klavye odağı arkadaki beyaz pencerede kalırsa Space oraya gider.

**Kurulum B (alternatif): ayna.** Harici monitör yoksa laptop kamerasının karşısına, ekranın ~15–25 cm önüne bir ayna koy; ayna kameraya bakacak açıda dursun, öyle ki kamera aynada ekranı görsün.

```powershell
python -u tools\cam_latency.py --backend dshow --mode flash --mirror
```

Ölçüm adımları (iki kurulumda aynı):

1. **Kurulum:** Pencerenin solunda büyük beyaz bir kare, sağında kameranın canlı önizlemesi var. Kamerayı (veya aynayı), beyaz kare önizlemede belirgin görünene kadar ayarla. Hazır olunca **Space**. Araç bu anda pencerenin bulunduğu ekranın yenileme hızını yazar (`Window display refresh rate`).
2. **Kalibrasyon (~3 s):** Kare siyah → beyaz → siyah olur. Araç kamera karelerinin fark haritasından beyaza dönen bölgeyi (ROI) bulur ve siyah/beyaz parlaklık seviyelerini ölçer. Önizleme bu sırada kapanır: canlı önizleme de kameranın görüş alanında olduğundan bir gecikme sonra kendisi de yanıp söner ve ölçümü bozardı. Bulunan ROI sağ panelde **durağan bir görüntü üzerinde kırmızı çerçeveyle** gösterilir.
3. **Ölçüm:** Kare 40 kez (`--flashes`) siyah ↔ beyaz değişir; iki değişim arası rastgele 400–700 ms. Rastgelelik, değişimlerin 30 fps kameranın kare zamanlarına faz kilitlenmesini önler.
4. **Yeniden kalibrasyon (~2 s):** siyah → beyaz; seviyelerin ölçüm boyunca ne kadar kaydığı raporlanır.

Toplam ~30 s sürer; pencere önde ve görünür kalmalı.

**Nasıl ölçüyor:**
- **Değişim zamanı:** `imshow` + `waitKey` döndükten hemen sonraki `perf_counter`. Ekranın kendi gecikmesi ölçümün içinde kalır; counter moduyla aynı büyüklük ölçülür.
- **Algılama:** Her karede ROI'nin ortalama parlaklığı siyah = 0, beyaz = 1 olacak şekilde normalize edilir. Değişimden sonra 0,5'i doğru yönde geçen ilk karenin varış zamanı − değişim zamanı = bir ölçüm. Sonuç kare nicemlemesi yüzünden en fazla bir kare süresi (30 fps'te ~33 ms) kadar dağılır; ortalama bunu yarım kareye indirir.
- **Kenarlar ayrı:** yükselen (siyah → beyaz) ve düşen (beyaz → siyah) ayrı raporlanır; ekranın iki yöndeki tepki süresi farklı olabilir.
- Önceki değişim kamerada henüz görünmeden yenisi gelirse o değişim "not settled" diye atlanır; değişimden sonra eşik geçilmezse "no crossing".

**Pozlama notu:** Otomatik pozlama, görüş alanının büyük kısmı birden parlayınca tepki verebilir. Bu yüzden yanıp sönen alan kamera karesinin tamamını kaplamamalı; ROI'ye göre normalize etmek kalan etkiyi karşılar. ROI karenin yarısından büyükse araç uyarır. Seviye kayması (yeniden kalibrasyon) %10'u geçerse yine uyarır: 0,5 eşiği seviyelerle birlikte kaymıştır.

**Rolling shutter notu:** Webcam satırları yukarıdan aşağı, yaklaşık bir kare süresi içinde okur. ROI karenin altındaysa ölçülen gecikme, üstündekine göre bir kare süresine kadar artabilir. Araç ROI'nin dikey konumunu (kare yüksekliğinin %'si olarak üst–alt) yazar; ölçümler arasında aynayı oynatma, karşılaştırma bu konumla geçerli kalır.

**Beklenen çıktı (biçim):**
```
OpenCV 5.0.0, backend DSHOW, 640x480 @ 30.00 fps (read back)
Primary display refresh rate: … Hz
Timer resolution: timeBeginPeriod(1) -> OK
Setup: make the white square visible in the preview (external monitor or mirror), then press Space.
Window display refresh rate: … Hz (\\.\DISPLAY…)
ROI: … % of the frame, bbox x=… y=… w=… h=… px, rows …-… % of the frame height; levels black …, white … (contrast …)

Flash latency (frame arrival - change time)
  rising  (black->white): n …/20, mean … ms, p50 …, min …, max …, std …
  falling (white->black): n …/20, mean … ms, p50 …, min …, max …, std …
Level drift over the run (% of contrast): black …, white …

Draw loop (waitKey interval: resolution of the change times)
  intervals …, rate … Hz, mean … ms, p95 … ms, max … ms
Camera frames (arrival interval in the reader thread)
  intervals …, rate … fps, mean … ms, p95 … ms, max … ms, failed reads 0
...
Rows for docs/olcumler.md (fill in the note column):
| DSHOW | - | 640x480 30 | … | rising | …/20 | … | … | … | … | … | …-… | … / … | OK | |
| DSHOW | - | 640x480 30 | … | falling | …/20 | … | … | … | … | … | …-… | … / … | OK | |
```
İki satırı olcumler.md'deki "Kamera: cam-to-screen gecikmesi — flash modu" tablosuna yapıştır ("#" sütununu ekle). Satırlardaki "Ekran Hz", pencerenin bulunduğu ekranın hızıdır. Önce `Camera frames … rate` satırına bak: ~30 fps değilse satırları yapıştırma, "GEÇERSİZ" diye not et.

"waitKey interval" değişim zamanlarının çözünürlüğüdür: `timeBeginPeriod(1)` tuttuysa ortalaması ~1–2 ms olmalı; ~16 ms ise tutmamıştır, "Not" sütununa yaz.

**Sorun varsa:**
- `ERROR: no region got brighter by 20 gray levels …`: kamera beyaz kareyi görmüyor veya çok küçük görüyor. Kamerayı veya aynayı ayarla, oda ışığını biraz azalt (kontrast artar). `--min-contrast` eşiği düşürür ama önce kurulumu düzelt.
- `ERROR: bright region too small …`: kare kamerada çok küçük; monitörü veya aynayı yaklaştır.
- `Camera frames … rate` ~20 veya ~15 fps: sahne koyu; arkadaki beyaz pencereyi kontrol et (Kurulum A, adım 3).
- Çok sayıda "no crossing" veya std bir kare süresinden çok büyük: ROI yanlış bölgeye oturmuş olabilir (kırmızı çerçeveye bak) veya pozlama oynuyor (seviye kayması satırı).
- Aradığın kamera değilse `--device`, backend için `--backend msmf --msmf-hw-transforms off`, çözünürlük için `--width 1280 --height 720`.

#### 3.4.2 Çapraz kontrol: counter modu

```powershell
python -u tools\cam_latency.py --backend dshow             # harici monitör
python -u tools\cam_latency.py --backend dshow --mirror    # ayna
```

Pencerenin solunda büyük bir ms sayacı, sağında kameradan gelen canlı kare var (`--mirror` kareyi yatay çevirir, aynadaki sayaç düz okunur). Harici monitörde kurulum 3.4.1'deki A ile aynı (Genişlet, beyaz arka plan, Win+Shift+→). Geçerlilik kuralı burada da geçerli: çıkıştaki `Camera frames … rate` ~30 fps olmalı. **Telefonla ekranın fotoğrafını çek:** fotoğrafta iki sayı görünür.

`gecikme = canlı sayaç (sol) − kamera karesindeki sayaç (sağ)`

3–5 fotoğraf yeterli: amaç flash modunun sonucuyla aynı büyüklükte olduğunu doğrulamak. Aynayla kamera karesindeki rakamlar küçük kalır; okunamayan fotoğrafı atla, tahmin etme. `q` veya `Esc` ile çık; araç çıkışta çizim döngüsü istatistiğini yazar.

**Neden iki ayrı döngü:** Kamera kareleri ayrı bir thread'de okunur, sayaç ise çizim döngüsünün hızında güncellenir. Tek döngü olsaydı sayaç kamera hızında (30 fps'te ~33 ms adımlarla) değişirdi ve ölçüm o kadar kaba kalırdı. Çizim döngüsü p95'i ekranın bir kare süresinden (60 Hz'de 16,7 ms) küçükse sayaç her ekran yenilemesinde güncelleniyor demektir.

#### 3.4.3 Ortak notlar

**Neden `timeBeginPeriod(1)`:** Windows'un varsayılan zamanlayıcı çözünürlüğü ~15,6 ms; `cv2.waitKey(1)` bu yüzden ~16 ms bekleyebilir: counter modunda sayaç kabalaşır, flash modunda değişim zamanları kabalaşır. Araç çalıştığı sürece `winmm.timeBeginPeriod(1)` ister, çıkışta `timeEndPeriod(1)` ile geri verir. Windows 11, penceresi simge durumundaki veya görünmeyen süreçlerin bu isteğini yok sayabilir; ölçüm boyunca pencere önde ve görünür olmalı.

**Ekran Hz:** Araç açılışta birincil ekranın hızını (`Primary display refresh rate`), sonra pencerenin bulunduğu ekranın hızını (`Window display refresh rate`) yazar: flash modunda Space'e basıldığında, counter modunda çıkışta. İstatistikler ve tablo satırları ikincisini kullanır; "Genişlet" modunda birincil ekran (laptop paneli, 165 Hz) ile monitör (180 Hz) farklıdır. "unknown" derse: Ayarlar → Sistem → Ekran → (ekranı seç) → Gelişmiş ekran → "Yenileme hızı seçin".

---

## 4. Ses

### 4.1 Host API'ler ve cihazlar

```powershell
python -m sounddevice
python tools\audio_probe.py --list
```

**Neden:** PortAudio aynı fiziksel cihazı her host API'de (MME, Windows DirectSound, Windows WASAPI, Windows WDM-KS) ayrı numarayla gösterir. Hedefimiz WASAPI. `--list` yalnızca WASAPI cihazlarını, kanal sayılarını ve varsayılan örnekleme hızlarını gösterir.

**Beklenen:** `Windows WASAPI devices:` altında hoparlör (`out=2`) ve mikrofon (`in=…`) satırları ve `default rate=… Hz`.

**Uyarı: sanal ses cihazları.** Steam kuruluysa listede Steam Streaming sanal cihazları da çıkar (bu makinede [14], [16], [17]; sanal mikrofon 44100 Hz). Varsayılan cihaz yerine onlardan biri seçilirse ölçüm gerçek donanımı ölçmez; mikrofon hızı da hoparlörünkiyle uyuşmaz. Bu yüzden ses komutlarında cihazları **numarayla** ver: oturum 3'te `--output-device 15 --input-device 18` (Realtek hoparlör, Intel SST mikrofon dizisi). Numaralar cihaz eklenip çıkarıldıkça değişebilir; her oturumda önce `--list` ile kontrol et.

**Sorun varsa:** `Host API 'Windows WASAPI' not found`: sounddevice'ın kendi PortAudio'su yerine başka bir sürüm yüklenmiş olabilir; `python -m sounddevice` çıktısını kaydet.

### 4.2 Varsayılan biçim ve exclusive izni

```powershell
mmsys.cpl
```

- **Kayıttan yürütme** sekmesi → Hoparlörler → Özellikler → **Gelişmiş**:
  - **Varsayılan biçim** (ör. "24 bit, 48000 Hz"): bunu olcumler.md "Sistem" tablosuna yaz. Karar 9: örnekleme hızımız bu; araç da hızı buradan okur. WASAPI shared modda Windows'un ses motoru bu hızda çalışır; farklı hızda açılan stream ya açılmaz ya da arada yeniden örnekleme olur.
  - **"Uygulamaların bu aygıtın denetimini tek başına almasına izin ver"**: exclusive mod ölçümü için **açık**. Kapalıysa exclusive satırları `FAILED` olur; araç çökmez, hatayı yazar.
- **Kayıt** sekmesi → Mikrofon → Özellikler → Gelişmiş: aynı iki ayar. **Mikrofonun varsayılan biçimindeki örnekleme hızı hoparlörünkiyle aynı olmalı** (ör. ikisi de 48000 Hz). Loopback testi tek bir çift yönlü stream kullanır ve iki cihaz aynı hızda çalışmak zorunda; araç hızlar farklıysa uyarı yazar.

### 4.3 Ses iyileştirmelerini kapat (iki cihazda da)

Ölçümden önce hem hoparlörde hem mikrofonda Windows ses iyileştirmeleri kapatılır. Neden: iyileştirmeler (eşitleyici, "ses dengeleme", Dell'de Waves MaxxAudio; mikrofonda gürültü bastırma ve yankı engelleme) sinyal yoluna işlem ve gecikme ekler; mikrofondaki yankı engelleme hoparlörden gelen tıkı **bastırabilir**.

- Ayarlar → Sistem → Ses → Hoparlörler → **Ses geliştirmeleri: Kapalı** (Windows 11'de "Ses iyileştirmeleri" veya "Gelişmiş ses" olarak da görünebilir).
- Ayarlar → Sistem → Ses → Mikrofon → **Ses geliştirmeleri: Kapalı**.
- `mmsys.cpl` → her iki cihazın Özellikler → **Geliştirmeler** sekmesi varsa "Tüm geliştirmeleri devre dışı bırak". Sekme yoksa Ayarlar'daki anahtar yeterli.
- Dell'in kendi ses uygulaması (ör. Waves MaxxAudio veya Dell Audio) kuruluysa onda da efektleri kapat.

olcumler.md "Ölçüm koşulları" tablosuna "kapalı (hoparlör + mikrofon)" yaz.

**Sorun varsa:** Bazı sürücüler "Ses geliştirmeleri" anahtarını göstermez veya "Aygıt varsayılan efektleri" diye adlandırır; hangisini kapattığını "Not" olarak yaz.

### 4.4 Ses sondası (`tools/audio_probe.py`)

**Loopback yöntemi (ana): dahili hoparlör + dahili mikrofon.** Ses seviyesini orta (~%50) ayarla, odayı sessiz tut, laptopun önünde ses kaynağı olmasın.

```powershell
python -u tools\audio_probe.py --output-device 15 --input-device 18 | Tee-Object -Append data\faz0\ses.txt
```

Cihaz numaralarını `--list` ile kontrol et (4.1'deki uyarı). Her mod (shared, exclusive) ve blok (128, 256, 512) için iki test yapılır; toplam birkaç dakika sürer:

1. **latency:** Yalnız çıkış stream'i 10 s sessizlik çalar. `stream.latency` (PortAudio'nun bildirdiği çıkış gecikmesi) ve underflow sayısı yazılır.
2. **loopback:** Çift yönlü stream 10 kısa tık çalar (5 ms'lik pencerelenmiş chirp, −12 dBFS tepe) ve aynı callback'te mikrofonu kaydeder. Her tıkın kayıttaki yeri **çapraz korelasyonla** bulunur. Çıkıştaki örnek indeksi ile kayıttaki örnek indeksinin farkı **gidiş-dönüş gecikmesidir** (çıkış + giriş). Çıkış gecikmesi tek başına bu yöntemle ayrılamaz; sonuç karşılaştırma için bir üst sınırdır.

**Güvenilirlik değeri (peak/noise):** Her tık için korelasyon tepesinin, tepe çevresi (±2 ms) dışındaki korelasyon değerlerinin RMS'ine oranı, dB olarak. Tık hiç yokken (yalnız gürültü) bu oran 0,5 s'lik arama penceresinde ~12–13 dB çıkıyor (sentetik testle ölçüldü); **18 dB'nin altındaki tıklar "unreliable" işaretlenir ve ortalamaya katılmaz.** Bu eşik sezgisel; ilk gerçek ölçümlerden sonra gözden geçirilecek.

Tek bir kombinasyonu tekrar ölçmek için: `python tools\audio_probe.py --test loopback --modes shared --blocks 256` (cihaz numaralarıyla). Tüm seçenekler: `--help`. Bu testte giriş ve çıkış aynı moddadır; ayrı modlar için 4.5.

**Beklenen çıktı (biçim):**
```
sounddevice …, PortAudio …
Output [..] Hoparlörler (…), default rate 48000 Hz
Input  [..] Mikrofon (…), default rate 48000 Hz
Sample rate 48000 Hz, suggested latency 'low'

[latency ] shared    block 128 (2.67 ms): stream.latency … ms, underflows … in … callbacks (10 s)
[loopback] shared    block 128 (2.67 ms): stream.latency in/out … / … ms, underflow …, overflow …
           click  1:    … ms   peak/noise  … dB
           ...
           reliable …/10: mean … ms, min …, max …, std …, lowest peak/noise … dB
...
Rows for docs/olcumler.md:
| shared | 48000 | 128 | … | … / 10 s | … (…-…) | …/10, min … dB | |
```
Son bölümdeki satırları olcumler.md'deki ses tablosuna yapıştır.

**Çıktıyı okurken:**
- Aynı mod ve blokta tıklar arasındaki yayılma (min–maks, std) birkaç ms'den büyükse ölçüm kararsız; bir kez daha çalıştır.
- Underflow sayısı 0 değilse o blok boyutunda çıtırtı riski var. Tekrarla; sürüyorsa LatencyMon (Bölüm 5).
- `peak/noise` değerleri hep 18 dB civarında veya altındaysa tık mikrofona zayıf ulaşıyor.

**Sorun varsa:**
- `[… ] exclusive …: FAILED: …`: 4.2'deki exclusive izni kapalı veya cihaz exclusive modda bu biçimi desteklemiyor. Hata metnini "Not" sütununa yaz.
- Loopback `FAILED` ve mesajda örnekleme hızı geçiyor: hoparlör ve mikrofonun varsayılan biçimleri farklı (4.2).
- Tıklar "unreliable": ses seviyesini artır (tık −12 dBFS'te; `--click-level` en fazla −6 dBFS), ses iyileştirmelerinin ikisinde de kapalı olduğunu kontrol et (4.3), odadaki gürültüyü azalt. Hâlâ tutarsızsa **yedek yönteme** (4.7) geç.
- Mikrofon çok kanallıysa (dizi mikrofon) ve tık tespit edilmiyorsa `--input-channel 1` dene.

### 4.5 Giriş ve çıkış modu ayrı: `--test inout`

**Neden:** Oturum 3'te exclusive loopback gidiş-dönüşü shared'dan 76–79 ms uzun çıktı, ama yalnız-çıkış exclusive stream'i 5,7–13,7 ms bildirdi. Gidiş-dönüş = çıkış + giriş; uygulama ise yalnız çıkışı kullanır. Girişi sabit tutup yalnız çıkış modunu değiştirince mikrofonun gecikmesi iki ölçümde aynı kalır ve fark doğrudan çıkış farkı olur. Tersi (çıkış sabit, giriş değişir) farkın girişten gelip gelmediğini gösterir.

```powershell
python -u tools\audio_probe.py --test inout --output-device 15 --input-device 18 | Tee-Object -Append data\faz0\ses2.txt
```

Varsayılan: bloklar 128 ve 256 (512 için `--blocks 128 256 512`), üç kombinasyon (çıkış / giriş): shared / shared, exclusive / shared, shared / exclusive; kombinasyon başına 10 tık. Her blokta önce kullanılan her çıkış modu için 2 s'lik yalnız-çıkış stream'i açılır ve `stream.latency` değeri kaydedilir (`--reference-duration`). Tek bir kombinasyon için: `--out-mode exclusive --in-mode shared` (ikisi birlikte verilir).

**Nasıl okunur:**
- Her kombinasyonun satırında `duplex reports in/out … ms` (loopback stream'inin bildirdiği giriş / çıkış gecikmesi) ve `output-only stream.latency … ms` (aynı mod ve blokta yalnız-çıkış stream'i) yan yana yazılır; altındaki satır ikisinin farkını (`duplex output - output-only`) ve bir blok süresini verir.
  - Shared'da duplex çıkışı yalnız-çıkıştan tam bir blok fazla bildirdi (oturum 3: 24,67 = 22,00 + 2,67 ms); bu kadarı beklenen sayılır.
  - Fark bir bloktan 1 ms'den fazla büyükse `NOTE: … the duplex output path is not the output-only path` satırı çıkar. Oturum 3'te exclusive duplex çıkış için 24,00 ms bildirdi, yalnız-çıkış stream'i 5,67 ms (blok 128): fark 18 ms. Böyle olursa duplex stream'de ölçülen kazanç, uygulamanın kullanacağı yalnız-çıkış stream'inin kazancı sayılmaz; o zaman başka yöntem gerekir (ayrı giriş ve çıkış stream'i).
- Sonda blok başına iki fark:
  - `exclusive output gain = RT(sh,sh) - RT(ex,sh)`: pozitifse exclusive çıkış shared'dan o kadar ms hızlı.
  - `exclusive input diff = RT(sh,ex) - RT(sh,sh)`: pozitifse exclusive giriş shared'dan o kadar ms yavaş. 76–79 ms'nin ne kadarının girişten geldiğini gösterir.
  - `+-` değeri iki çalıştırmanın std'lerinin karesel toplamıdır (`√(std₁² + std₂²)`); fark bundan küçükse anlamlı sayılmaz.
- Bir kombinasyon açılamazsa (`[inout   ] …: FAILED: …`) araç başka yönteme geçmez; hata metni olduğu gibi yazılır ve o farklar `n/a` olur. Hata metnini thread'e ilet.

**Beklenen çıktı (biçim):**
```
[out-only] … (hata olursa)
[inout   ] out shared    in shared    block 128 (2.67 ms): duplex reports in/out … / … ms; output-only stream.latency … ms; underflow 0, overflow 0
           duplex output - output-only = +… ms (one block = 2.67 ms)
           click  1:    … ms   peak/noise  … dB
           ...
[inout   ] out exclusive in shared    block 128 (2.67 ms): …
           duplex output - output-only = +… ms (one block = 2.67 ms)
           NOTE: the duplex output latency differs from the output-only one by more than one block; …
...
Mode differences (round trip, ms; +- = std of the two runs in quadrature)
  block 128: exclusive output gain = RT(sh,sh) - RT(ex,sh) = +… +- …; exclusive input diff = RT(sh,ex) - RT(sh,sh) = +… +- …

Rows for docs/olcumler.md (round trips):
| shared | shared | 48000 | 128 | … (…-…) | … / … | … | 10/10, min … dB | |
Rows for docs/olcumler.md (differences):
| 128 | +… +- … | +… +- … | |
```
İki satır grubunu olcumler.md'deki "Ses: giriş ve çıkış modu ayrı" tablolarına yapıştır.

**Oturum 3 sonucu:** (çıkış ex, giriş sh) satırlarında NOTE çıktı: duplex çıkış 34,67 ms, yalnız-çıkış 5,67 ms (blok 128). Duplex stream uygulamanın kullanacağı exclusive çıkış yolunu ölçmüyor; çıkış kazancı için 4.6'daki ayrı stream yöntemi kullanılır.

### 4.6 Ayrı giriş ve çıkış stream'i: `--test split`

**Neden:** `--test inout`'ta exclusive çıkışlı duplex stream çıkış için 34,67 ms bildirdi, tek başına exclusive çıkış stream'i 5,67 ms (blok 128). Duplex, uygulamanın kullanacağı yolu ölçmüyor. Bu test uygulamanın kullanacağı stream'i (tek başına bir OutputStream) ölçer; mikrofon ayrı bir InputStream'le dinlenir.

```powershell
python -u tools\audio_probe.py --test split --output-device 15 --input-device 18 | Tee-Object -Append data\faz0\ses3.txt
```

Varsayılan: bloklar 128 ve 256; her blokta çıkış modları sırayla shared, exclusive, shared, exclusive, shared, exclusive (`--runs 3`), çalıştırma başına 10 tık; blok sonunda bir duplex (shared / shared) kontrol ölçümü. Bir çalıştırma, stream'lerin açılış süresi hariç ~13 s sürer.

**Nasıl ölçüyor:**
- Giriş [18] üzerinde **shared** InputStream, her çalıştırmada aynı. Çıkış [15] üzerinde ayrı bir OutputStream, shared veya exclusive. Blok boyutu iki stream'de aynı.
- İki stream'in ortak örnek saati yok. İkisi de `time.perf_counter()` saatine bağlanır: her callback girişinde `perf_counter()` değeri ve o bloğun ilk karesinin indeksi saklanır. Callback'ler yalnız önceden ayrılmış dizilere yazar.
- **Bir karenin zamanı:** tıkın çevresindeki ±`--fit-window` (1 s) içindeki callback'lere en küçük kareler doğrusu `zaman = a + b · kare indeksi` uydurulur; doğrunun o karedeki değeri o karenin zamanıdır. Neden doğru: callback'ler zamanlayıcı yüzünden tek tek geç kalır (jitter); yüzlerce callback üzerinden doğru bu dalgalanmayı ortalar. Eğim `b`, cihaz saati ile `perf_counter` arasındaki küçük hız farkını (ppm) karşılar; pencere yerel olduğu için yavaş kaymaları da.
- **Gidiş-dönüş** = zaman(tıkın bulunduğu giriş karesi) − zaman(tıkın başladığı çıkış karesi). Tık girişte çapraz korelasyonla aranır; güvenilirlik eşiği yine 18 dB.
- İlk 0,5 s'nin callback'leri doğruya katılmaz: stream açılırken PortAudio tamponu hızlı bir callback patlamasıyla doldurur. İlk tık 1,5 s'de.
- PortAudio'nun gecikme tahminleri (`stream.latency`, time_info'daki DAC/ADC zamanları) **hesaba girmez**; yalnız karşılaştırma için yan yana yazılır (`printed only, not used`).

**Mutlak değer ve fark:** Ölçülen gidiş-dönüş = çıkış gecikmesi (callback'ten hoparlöre) + hava + giriş tarafı + zaman damgası kuralının ofseti (ör. giriş callback'i bloğun son karesi alındıktan sonra gelir). Giriş tarafı ve kural her çalıştırmada aynı; bu yüzden asıl sonuç fark:

`exclusive çıkış kazancı = RT(çıkış sh) − RT(çıkış ex)`

Çıkış gecikmesi callback girişinden ölçüldüğü için callback'lerin ortalama geç kalması da kazancın içindedir. Bu, uygulamanın gerçekten yaşayacağı farktır: ses, callback'in çalıştığı andan hoparlöre kadar geçen sürede gecikir.

**Tekrar ve belirsizlik:** Ölçümler arası ~±3 ms değişkenlik (olcumler.md, giriş/çıkış ayrı bulguları) yüzünden her çıkış modu 3 kez, sıra değişerek ölçülür. Rapor:
- çalıştırma başına ortalama,
- mod başına çalıştırma ortalamalarının ortalaması ± çalıştırmalar arası std,
- kazanç ± standart hata: √(s_sh²/n_sh + s_ex²/n_ex); s = çalıştırmalar arası std, n = çalıştırma sayısı.

**Yöntem kontrolü:** Her blokta ayrı stream RT(çıkış sh) ile aynı oturumdaki duplex (sh, sh) gidiş-dönüşü yan yana yazılır; aradaki fark yöntemin kendi ofsetidir. Duplex tek çalıştırma olduğu için o da ±3 ms oynayabilir. `--no-duplex-check` bu ölçümü atlar.

**Beklenen çıktı (biçim):**
```
[split   ] block 128 run 1/6 out shared    in shared: underflow 0, overflow 0
           stream.latency out … ms, in … ms; PortAudio DAC/ADC estimate out … ms, in … ms (printed only, not used)
           callback jitter around the time line: out std … max … ms, in std … max … ms; output vs input clock … ppm
           click  1:    … ms   peak/noise  … dB
           ...
[split   ] block 128 run 2/6 out exclusive in shared: …
...
[duplex  ] block 128 out shared    in shared   : round trip … ms (std …, reliable 10/10)

Separate streams, per block (ms; mode: mean of run means +- their std, n runs)
  block 128 out shared   : … +- … (n 3; runs …, …, …)
  block 128 out exclusive: … +- … (n 3; runs …, …, …)
  block 128: exclusive output gain = RT(out sh) - RT(out ex) = +… +- … (standard error)
  block 128: method check: split RT(out sh) … - duplex RT(sh,sh) … = … (offset of the method)

Rows for docs/olcumler.md (runs):
| 128 | 1 | shared | … (…-…) | … | 10/10, min … dB | 0 / 0 | … / … | … / … | |
Rows for docs/olcumler.md (per block):
| 128 | … +- … (n 3) | … +- … (n 3) | +… +- … | … | … | |
```
İki satır grubunu olcumler.md'deki "Ses: ayrı giriş ve çıkış stream'i" tablolarına yapıştır.

**Çıktıyı okurken:**
- Kazanç pozitifse exclusive çıkış shared'dan o kadar ms hızlı. Standart hatadan küçük bir kazanç anlamlı sayılmaz.
- `callback jitter`: callback girişlerinin uydurulan doğrudan sapması (std ve en büyük). Shared'da callback'ler WASAPI periyodu içinde toplu çağrıldığı için daha büyük olması beklenir.
- `output vs input clock … ppm`: iki cihazın saat farkı. Birkaç on ppm beklenir (kristal toleransı).
- Underflow veya overflow 0 değilse o çalıştırmada kare–zaman ilişkisi kaymış olabilir; "Not" sütununa yaz ve testi tekrarla.
- Bir çalıştırma açılamazsa (`[split   ] …: FAILED: …`) araç başka yönteme geçmez; hata metni olduğu gibi yazılır, o mod eksik kalır. Hata metnini thread'e ilet.

### 4.7 Yedek loopback yöntemi: kablo (TRRS ayırıcı)

Hoparlör + mikrofon ile tık tespiti tutarsız çıkarsa (çok sayıda "unreliable", büyük yayılma) bu yönteme geçilir. G15'te tek 3,5 mm kombo jak var; bu yüzden bir **TRRS ayırıcı** (tek erkek TRRS → dişi kulaklık + dişi mikrofon) ve bir **3,5 mm erkek-erkek kablo** gerekir.

1. Ayırıcıyı laptopun kombo jakına tak. Dell bir "hangi cihazı taktınız?" penceresi açarsa "Kulaklık seti (headset)" seç.
2. Kabloyla ayırıcının kulaklık çıkışını ayırıcının mikrofon girişine bağla.
3. Windows'ta çıkış artık kulaklık, giriş harici mikrofon olur: `python tools\audio_probe.py --list` ile yeni WASAPI cihaz numaralarını bul, `--output-device` ve `--input-device` ile ver.
4. **Çıkış sesini düşük tut (%10–20).** Kulaklık çıkışı mikrofon girişine göre çok güçlü; yüksek seviye girişi kırpar. Bu cihazlarda da ses iyileştirmelerini kapat (4.3).
5. Aynı ölçümleri yap; olcumler.md "Ölçüm koşulları"nda loopback yöntemini "kablo" olarak yaz.

Kabloda akustik yol olmadığı için gidiş-dönüş yalnızca elektronik + yazılım gecikmesidir; iki yöntemin sonucu birebir karşılaştırılmaz, yöntem her satırda belli olmalı.

---

## 5. Çıtırtı görülürse: LatencyMon

Ses testinde underflow sayılıyorsa veya çıtırtı duyuluyorsa **LatencyMon** (Resplendence, ücretsiz) ile sürücü kaynaklı DPC/ISR gecikmesi kontrol edilir.

1. LatencyMon'u yönetici olarak aç, "Start" (yeşil üçgen).
2. Aynı anda `python tools\audio_probe.py --test latency --modes shared --blocks 256 --duration 120` çalıştır.
3. 2–5 dakika sonra durdur. "Main" sekmesindeki sonuç (yeşil/kırmızı) ve "Drivers" sekmesinde en yüksek DPC/ISR süresine sahip sürücüyü olcumler.md "LatencyMon" tablosuna yaz.

**Neden:** Windows laptoplarda GPU, Wi-Fi veya ACPI sürücülerinin uzun DPC/ISR süreleri, bizim kodumuz ne kadar iyi olursa olsun ses kesintisi yapar. LatencyMon sorunun bizde mi sistemde mi olduğunu ayırır.

---

## 6. Kayıt ve sonraki adım

- Araçların yazdırdığı satırları [olcumler.md](olcumler.md)'deki tablolara yapıştır; boş kalan sütunları (Işık, Not) elle doldur. Ölçülmemiş hücre boş kalır.
- Hepsi bitince olcumler.md'deki "Faz 0 özeti"ni doldur. Bu rakamlarla blok boyutu, örnekleme hızı, WASAPI modu ve kamera backend'i kesinleşecek.
