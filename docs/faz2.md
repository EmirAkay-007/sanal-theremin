# Faz 2 — Çalıştırma rehberi (Windows 11, PowerShell)

Faz 2'nin Windows'ta çalıştırılan adımları: el takibi tek başına, ses yok. Her adımda ne yapılır, neden, beklenen çıktı ve sorun varsa ne görürsün.
Tasarım: [plan-faz2.md](plan-faz2.md). Kararlar: [kararlar.md](kararlar.md) "Faz 2 planı kararları". Sonuçlar [olcumler.md](olcumler.md) "Faz 2"ye yazılır.

| Araç | Ne yapar |
|---|---|
| `scripts/fetch_model.py` | MediaPipe el modelini `models\hand_landmarker.task`'a indirir, SHA-256'yı kontrol eder. Bir kez. |
| `tools/hand_probe.py` | Kamera → MediaPipe (VIDEO, CPU, 2 el) → özellikler. Pencerede landmark'lar, PITCH/VOLUME ataması, fps, çıkarım süresi; kapanışta özet ve ham kayıt (`data\faz2\hands_*.npz/.json`). `--reanalyze` kayıtları kamerasız yeniden özetler. PR B: `--scenario still|vibrato|compare|loss` kılavuzlu aşamalar (ekranda komut ve geri sayım), titreme / spektrum ve el kaybı tabloları, `--exposure`, `--audio-device` (sessiz ses motoru), `--compare` (kayıtları yan yana). |

Bu rehberde **Oturum 1 (O1, PR A)**, **Oturum 2 (O2, PR B: sabit el ve vibrato, a ve b)**, **Oturum 3 (O3: çözünürlük, pozlama, Power Line; c ve d)** ve **Oturum 4 (O4: el kaybı ve etiket, sessiz ses motoru; e ve f)** var. Örnek çıktılardaki `…` yerleri senin ölçümünle dolacak; örnekler yalnız biçimi gösterir, rakam değildir.

---

## 1. Hazırlık (O1, bir kez)

### 1.1 Dal, testler, model (~5 dk)

```powershell
cd C:\Users\Dell\sanal-theremin
git fetch origin
git switch faz2/hand-tracking
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
python scripts\fetch_model.py
python scripts\check_env.py
python -m unittest discover -s tests -v
```

- Yeni Python paketi yok: mediapipe 1.1.0 Faz 0'dan beri lock'ta. Paket editable kurulu, yeni modüller (`theremin.camera`, `tracking`, `features`, `handrec`, `hand_analysis`, `gilpulse`, `model`) doğrudan görünür.
- `fetch_model.py` ~7,8 MB indirir. **Beklenen:** `downloaded: SHA-256 fbc2a300…cde1 OK (7819105 bytes)`; ikinci çalıştırmada `present: …`. Dosya git'e girmez (`.gitignore`: `models/*.task`).
- `check_env.py`: yeni satır `[check] hand landmarker model (Phase 2)` → `…\models\hand_landmarker.task SHA-256 OK`.
- Testleri iki kez çalıştırmanın nedeni: modelden önce gerçek MediaPipe testleri `skipped` görünür (`needs models/hand_landmarker.task`), modelden sonra çalışır. **Beklenen:** ikincisinde hepsi `OK`, `skipped` yalnız ses kartı / ekran gerektirenler.
- **Sorun varsa:** bağlantı koparsa betik kendisi 4 kez dener ve kalan kısmı HTTP Range ile ister (`attempt 1/4: download incomplete, … of 7819105 bytes`). Dört deneme de biterse `download incomplete: X of 7819105 bytes` der ve `models\hand_landmarker.task.part`'ı bırakır: betiği yeniden çalıştırmak kaldığı yerden sürdürür. Hash hatası artık yalnız dosya tam indiğinde çıkar; o zaman dosya kaydedilmez, hata metnini bana gönder. (O1'de ilk indirme 7 429 728 baytta kopmuş ve yanlışlıkla "hash mismatch" denmişti; `curl.exe -C -` ile alınan dosyanın hash'i doğru.)

### 1.2 Ölçüm koşulları

[faz0.md](faz0.md) Bölüm 1'deki gibi: prizde, güç modu "En iyi performans", uyku kapalı. Ek olarak:
- **Kamerayı kullanan her uygulama kapalı** (Camera uygulaması, Teams, Zoom, tarayıcıda görüntülü görüşme sekmeleri). Kamerayı aynı anda yalnız bir uygulama açabilir.
- **Düşük ışık telafisi kapalı** olmalı (Faz 0'da kapattın; sürücü güncellemesi geri açabilir). 2.4'teki pencerede bakacaksın.

### 1.3 Çıktıları kaydetme

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force data\faz2 | Out-Null
```

Her çalıştırmanın sonuna `| Tee-Object -Append data\faz2\o1.txt` eklenir (aşağıdaki komutlarda var).

---

## 2. Ortam: ışık, yerleşim, sabit referans

Bu bölüm her ölçüm oturumunda aynı kurulur; O1'de bir kez düzenleyip işaretlersin, sonraki oturumlarda işaretlere göre geri kurarsın.

### 2.1 Işık (~5 dk)

Kamera laptopun kendi kamerası ve sana bakıyor; görüntünün çoğu yüzün, gövden ve arkandaki duvar. Kamera fps'i bu sahnenin parlaklığına bağlı (Faz 0: koyu sahnede ~20 fps, aydınlıkta 30). Beyaz arka plan koyamayacağımız için sahneyi aydınlatıyoruz:

1. **Perde kapalı, arkanda pencere yok.** Gün ışığı saatle değişir; arkadan gelen ışık (ters ışık) otomatik pozlamayı karartır.
2. **Tavan ışığı açık:** arka duvarı aydınlatır.
3. **Önden yaygın ışık:** masa lambasını laptopun arkasına ya da yanına koy, sana doğru çevir. Göz kamaştırıyorsa lambayı arkandaki ya da yandaki duvara veya tavana çevir (yansıyan ışık yaygındır, gölgeyi azaltır). Ellerin çalma konumunda aydınlık olsun.
4. **Açık renk üst giy** (beyaz ya da açık renk tişört). Gövden görüntünün büyük kısmı; koyu kıyafet sahneyi karartır.
5. Lamba tipini not et: LED / floresan / akkor / gün ışığı. Neden: Türkiye'de şebeke 50 Hz, lambalar 100 Hz titrer; kısa pozlamada (O3) kare parlaklığını dalgalandırabilir. Tip, bu etkinin büyüklüğünü değiştirir.

Kontrol 3.1'de: ellerin çalma konumundayken benzersiz fps ≥ 28 olmalı.

### 2.2 Yerleşimi işaretle (~5 dk)

Kamera kapağın üstünde; kapağın açısı ve laptopun yeri değişirse kameranın gördüğü alan ve elin görüntüdeki büyüklüğü değişir, oturumlar karşılaştırılamaz.

1. **Laptopun masadaki yeri:** iki ön köşesinin masaya değdiği yere birer parça kâğıt bant (L şeklinde) yapıştır.
2. **Kapak açısı:** kapağın üst kenarının (kameranın) masadan yüksekliğini cetvelle ölç ve yaz. Kapağın arkasında masaya, kapak üst kenarının izdüşümüne denk gelen yere bir bant daha yapıştırabilirsin (kapağı o çizgiye göre açarsın).
3. **Sandalye:** sandalyenin ön ayaklarının yerine bant.
4. **Lamba:** lambanın tabanının yerine bant, başının yönünü not et.
5. Fotoğraf çek (telefonla, yandan): sonraki oturumlarda kurulumu bununla karşılaştırırsın. Fotoğrafı bana göndermen gerekmiyor.

### 2.3 Mesafe

Kamera ile el arasındaki mesafeyi, ellerin rahat çalma konumundayken metreyle ölç (kameradan avuç ortasına, cm). Çalma konumu: dirsekler havada, eller göğüs hizasında, sağ el ekranın sağ yarısında, sol el sol yarısında. Bu mesafeyi her oturumda aynı tutmaya çalış; araç ayrıca el büyüklüğünü (bilek – orta parmak kökü, px) yazar, oturumlar arasında mesafenin kontrolü odur (3.3).

### 2.4 Power Line Frequency ve düşük ışık telafisi (yalnız oku, ~3 dk)

```powershell
python tools\camera_probe.py --backend dshow --show-settings --warmup 60
```

Açılan sürücü penceresinde:
- **Video Proc Amp** sekmesinde **Power Line Frequency** (bazı sürücülerde "Anti Flicker" ya da "PowerLine Frequency") gibi bir satır varsa değerini yaz (ör. `50 Hz`, `60 Hz`, `Disabled`, `Auto`). **Değiştirme.** (O1'de 60 Hz bulundu; O3'e kadar 60 Hz kalır, O3'te 50 Hz ile karşılaştırılıp sonunda geri alınacak.)
- **Camera Control** sekmesinde **Low Light Compensation** kutusunun kapalı olduğuna bak. Açıksa kapat ve bana yaz (Faz 0'da kapatmıştın).
- **Cancel** ile kapat. Bu çalıştırmanın ölçüm sonuçlarını kullanma (Faz 0'daki gibi; pencere yalnız okumak için).

### 2.5 Sabit referans el (~10 dk; O2'de kullanılacak, O1'de yalnız tespit kontrolü)

Amaç: hiç kıpırdamayan bir el. Ölçülen titremesi yalnız kamera sensörü + modelin gürültüsü olur; gerçek elinin titremesinden bunu çıkaracağız. Elinde hangisi varsa hazırla; O1'de (3.4) MediaPipe'ın hangisini el olarak bulduğuna bakacağız.

**Seçenek 1 — basılı fotoğraf (önerilen):**
1. Sağ elinin avucunu telefonla fotoğrafla: avuç kameraya, parmaklar hafif açık, düz ve açık renk bir arka planın önünde, iyi ışıkta.
2. Gerçek boyutta bas: A4, renkli. Yazıcın yoksa fotoğrafı bir kırtasiye ya da fotokopiciye renkli A4 baskı için götürebilirsin.
3. Elin kenarından ~1 cm pay bırakarak kes, bir kartona (ör. koli kartonu) yapıştır: kâğıt dalgalanmasın.
4. Kartonu dik dursun diye bir kitap yığınına ya da kutuya bantla. Çalma konumundaki elin yerinde, kameradan 2.3'teki mesafede, ekranın sağ yarısında dursun.

**Seçenek 2 — doldurulmuş eldiven (yazıcı yoksa):**
1. Açık renkli, ince bir eldiven (ten rengine yakın kumaş eldiven ya da tek kullanımlık eldiven; siyah değil).
2. Pamuk, kâğıt peçete ya da pirinçle doldur; parmakları ayrı ayrı doldur ki parmaklar belirgin olsun. Parmakları hafif aç.
3. Bileğe bir kalem ya da çubuk sok, bantla.
4. Çubuğu bir şişeye ya da kitap yığınına sıkıca bantla; avuç kameraya baksın, çalma konumunun yerinde dursun. Dokununca sallanmamalı.

**Seçenek 3 — maket el:** varsa (ör. manken eli, eldiven kalıbı) Seçenek 2'deki gibi sabit bir desteğe bağla.

Kaçınılacak: telefon ya da tablet ekranında el fotoğrafı (ekranın parlaklığı ve titreşimi otomatik pozlamayı oynatır) ve elle tutulan herhangi bir şey.

---

## 3. Oturum 1 (O1, PR A), toplam ~40 dk

### 3.1 Kısa deneme ve ışık kontrolü (~3 dk)

```powershell
python -u tools\hand_probe.py --duration 30 --no-save
```

Açılışta konsol kamerayı ve okunan ayarları yazar, sonra ~1 s içinde pencere açılır:

```
OpenCV 5.0.0, Python 3.12.10
MediaPipe 1.1.0, HandLandmarker VIDEO, CPU, num_hands 2, model SHA-256 OK
Camera DSHOW [0]: requested MJPG 640x480 30 -> MJPG 640x480 30, open … ms
Settings read back: FPS 30.0, FOURCC MJPG, …, AUTO_EXPOSURE …, EXPOSURE …, GAIN …, …
Timer resolution: timeBeginPeriod(1) -> OK. GIL pulse: on. Warm-up 2 s, then 30 s.
```

Pencere: solda aynalanmış kamera görüntüsü (sen sağ elini kaldırınca ekranın sağında görünür), sağda sayılar. Sarı dikey çizgi ekranın ortası (atama sınırı), kesikli gri çizgi 400 px'lik kontrol bölgesinin sol ucu. Ellerin üzerinde iskelet: mavi = PITCH (sağ yarıdaki el), yeşil = VOLUME (sol yarıdaki el); sarı artı avuç merkezi, beyaz çizgi bilekten orta parmak köküne (el büyüklüğü). Elin yanında `PITCH  Right 0.97` gibi: atama, MediaPipe'ın sağ/sol etiketi ve skoru.

Yap: iki elini çalma konumuna getir (2.3), 30 s boyunca yavaşça hareket ettir.

**Kontrol:** sağ paneldeki `camera   unique … fps` satırı ellerin çalma konumundayken **≥ 28** olmalı ve kırmızı `CAMERA SLOW` uyarısı çıkmamalı. Değilse ışığı artır (2.1: lambayı yaklaştır ya da sana doğru çevir, açık renk üst) ve tekrarla. Bu kontrolü her oturumun başında yapacağız.

**Sorun varsa:**
- `ERROR: camera did not open`: başka bir uygulama kamerayı kullanıyor ya da Windows gizlilik ayarı (Settings → Privacy & security → Camera → "Let desktop apps access your camera") kapalı.
- Pencere ekrana sığmıyor: ekran ölçekleme yüzdesini yaz (Settings → System → Display → Scale). Araç pencereyi çalışma alanına göre küçültür; 640×480 + 400 px panel %125'te sığmalı.
- İlk saniyelerde iskelet gecikmeli: MediaPipe'ın ilk çağrısı modeli hazırlar; ısınma süresi (2 s) istatistiğe girmez.

### 3.2 Serbest çalıştırma, etiket kontrolü ve GIL nabzı (~5 dk)

```powershell
python -u tools\hand_probe.py --duration 120 --gil-pulse ab --label o1-free | Tee-Object -Append data\faz2\o1.txt
```

`--gil-pulse ab`: GIL nabzı (1 ms'de bir uyanan ölçüm thread'i) 10 s açık, 10 s kapalı gider. Neden: nabız da GIL için yarıştığından çıkarımı yavaşlatıyor mu, aynı çalıştırmada açık ve kapalı dilimleri karşılaştırarak bir kez ölçüyoruz (düzeltme 1).

Süre ekranda (`time … / 120 s`). Program:

| Süre | Ne yap | Bak |
|---|---|---|
| 0–30 s | İki el çalma konumunda, yavaş hareket | İki iskelet de elinin üstünde mi |
| 30–50 s | Yalnız **sağ el** kadrajda (sol el aşağıda) | Sağ elin yanında `PITCH  Right …` mı yazıyor |
| 50–70 s | Yalnız **sol el** kadrajda | Sol elin yanında `VOLUME  Left …` mı yazıyor |
| 70–120 s | İki el, normal çalar gibi hareket (sağ el sağ yarıda, sol el sol yarıda kalsın) | Etiket arada ters dönüyor mu |

Kapanışta konsol özeti yazar (nasıl okunacağı 3.6'da). Ham kayıt: `data\faz2\hands_o1-free_<tarih>.npz/.json`.

### 3.3 Referans el büyüklüğü ve mesafe (~2 dk)

3.2'nin 0–30 s diliminde ya da ayrı kısa bir çalıştırmada (`--duration 20 --no-save`), sağ elin çalma konumundayken paneldeki `PITCH` satırının altındaki `size … px` değerini oku (birkaç saniye izle, ortalama bir değer yaz). 2.3'teki cm ile birlikte şablona yaz. Sonraki oturumlarda aynı konumda bu değere yakın görmelisin; çok farklıysa (±%10'dan fazla) yerleşim ya da mesafe değişmiştir.

### 3.4 Sabit referansın tespiti (~5 dk, aday başına)

Referansı (2.5) yerine koy: kameradan 2.3'teki mesafede, ekranın sağ yarısında. Kendi ellerin kadrajın dışında (kucağında) olsun; yüzün görüntüde kalabilir.

```powershell
python -u tools\hand_probe.py --duration 30 --label o1-ref-foto | Tee-Object -Append data\faz2\o1.txt
```

Eldiven ya da maketse etiketi değiştir (`--label o1-ref-eldiven`, `--label o1-ref-maket`).

**Bak:** iskelet referansın üzerinde mi, parmaklarla örtüşüyor mu; özette `detection     : … 1 hand …%` satırı. **Ölçüt (öneri): 1 hand ≥ %95** (O2'de 3 × 30 s ölçeceğiz; tespitin sık koptuğu bir referansla titreme ölçülemez). Bulunmazsa referansı biraz döndür (avuç tam kameraya), ışığı artır, bir kez daha dene; yine olmazsa sonucu yaz, O2'den önce birlikte karar veririz.

### 3.5 Kare kaydı (isteğe bağlı, ~2 dk)

Kayıtlı kareler, aynı görüntüler üzerinde VIDEO / LIVE_STREAM / IMAGE modlarını ya da ileride analiz değişikliklerini kamerasız denemeye yarar.

```powershell
python -u tools\hand_probe.py --duration 20 --save-frames --label o1-frames | Tee-Object -Append data\faz2\o1.txt
python tools\hand_probe.py --replay-frames data\faz2\frames_<tarih> | Tee-Object -Append data\faz2\o1.txt
```

- Kareler `data\faz2\frames_<tarih>\` altında JPEG; **yüzünü ve odanı içerir. Varsayılan: buluta yükleme.** Bu klasörü bana göndermen gerekmiyor; replay çıktısını (konsol) göndermen yeter. Göndermek istersen ayrıca söylersin.
- Kare kaydeden çalıştırmanın zamanlaması ölçüm sayılmaz (diske yazan thread CPU kullanır); özet bunu yazar.
- Replay üç modu sırayla çalıştırır ve landmark'ları karşılaştırır. Bulutta (örnek görüntüler) LIVE_STREAM ile VIDEO birebir aynıydı, IMAGE ~10 px farklı ve daha yavaştı; senin karelerinde de aynısını bekliyorum.

### 3.6 Kapanış özetini okuma

```
Summary (warm-up excluded)
  camera        : DSHOW requested MJPG 640x480 30 -> MJPG 640x480 30
  frames        : … in 120.0 s, … fps, duplicates …
  unique        : … fps, interval p50 … / p95 … / max … ms
  camera warning: … s on during the run; whole run within the thresholds (unique fps >= 25, p50 <= 40 ms)
  brightness    : mean …, min …, max … (0-255)
  processed     : …, skipped (newer frame arrived) …, timestamp bumps …
  frame time    : t_ready (DSHOW); retrieve() = wait for frame + copy
  retrieve()    : p50 … / p95 … / max … ms (n …)
  wait in slot  : …
  mirror + RGB  : …
  inference     : …
  features      : …
  frame->result : …
  frame->shown  : …
  inference, 1 hand: …
  inference, 2 hands: …
  detection     : 0 hands … %, 1 hand … %, 2 hands … %
  roles         : PITCH present … %, VOLUME present … %, same-half frames …, label != role … of … hands
  GIL pulse (ab): … wake-ups
    lateness all     : …
    inside inference : … (… % of wake-ups)
    outside inference: …
    inference, pulse on : …
    inference, pulse off: …
  raw data: …\data\faz2\hands_o1-free_….npz / .json
```

| Satır | Anlamı | Beklenen / ölçüt |
|---|---|---|
| `unique` | Bir öncekinden farklı karelerin hızı ve aralığı | **≥ 28 fps** (geçerlilik), p50 ~32–33 ms |
| `camera warning` | Kayan 2 s pencerede < 25 fps ya da p50 > 40 ms olduğu toplam süre | **0,0 s** (geçerlilik) |
| `brightness` | Karelerin ortalama parlaklığı | Oturumlar arası karşılaştırma için yaz |
| `skipped` | Çıkarım sürerken gelip hiç işlenmeyen kareler | Çıkarım 33 ms'den kısaysa ~0 |
| `timestamp bumps` | MediaPipe'a giden zaman damgasının düzeltildiği kare sayısı | 0 |
| `frame time` | Karenin elimize geçtiği an hangi zaman: DSHOW'da `t_ready` (retrieve() döndü), V4L2 / MSMF'de `t_grab` | DSHOW'da `t_ready` |
| `retrieve()` | DSHOW'da bir sonraki karenin beklenmesi + kopya (O1'den önce yanlışlıkla "decode" deniyordu; MJPG'yi sürücü grafiği çözer, görünmez) | DSHOW'da ≈ kare aralığı (~32 ms); süre değil, bekleme |
| `wait in slot` | Karenin gelmesinden takip thread'inin alışına kadar | Küçük; büyükse takip thread'i geride |
| `inference` | `detect_for_video` süresi | arge'nin tahmini 5–15 ms; ölçülecek |
| `inference, 1 hand / 2 hands` | El sayısına göre | Tek elde daha uzun bekleniyor: MediaPipe 2 el izleyemezken her karede avuç dedektörünü de çalıştırıyor |
| `frame->result` | Karenin gelmesinden özelliklerin hazır olmasına (slotta bekleme + ayna + çıkarım + özellik) | Pozlama → kare süresi (Faz 0: kamera + ekran 69 ms) bunun dışında |
| `frame->shown` | … overlay'in ekrana verilmesine | Pencere çiziminin payı |
| `label != role` | El etiketinin (kullanıcının eli; MediaPipe'ın aynalanmış karedeki ters etiketi çevrilmiş, kararlar.md S2 notu) ekran yarısıyla çeliştiği el sayısı | 3.2'de eller yarı değiştirmediği için çelişki = etiketin gerçekten ters dönmesi; az |
| `GIL pulse inside / outside` | Nabzın çıkarım sırasında ve dışında uyanma gecikmesi | İçerisi dışarıyla aynı mertebede (≪ çıkarım süresi) → MediaPipe GIL'i bırakıyor (H8) |
| `inference, pulse on / off` | Nabız açık ve kapalı dilimlerde çıkarım | Fark nabzın maliyeti |

### 3.7 Cevap şablonu (O1)

Kopyala, doldur, bana gönder (`evet/hayır` birini bırak):

```
O1 — tarih/saat: …  prizde: evet/hayır  güç modu: …  ekran ölçekleme: %…
Ortam: lamba tipi: LED/floresan/akkor/gün ışığı (…)  perde kapalı: evet/hayır  tavan ışığı: açık/kapalı  üst rengi: …
Yerleşim: işaretlendi: evet/hayır  kapak üst kenarı masadan … cm  kamera–el mesafesi … cm
Power Line Frequency (sürücü penceresi): … / satır yok   Low Light Compensation: kapalı/açıktı (kapattım)
1.1 testler: OK/hata (…)  fetch_model: downloaded/present  check_env model: OK/uyarı
3.1 pencere sığdı: evet/hayır  ellerin çalma konumunda unique fps: …  CAMERA SLOW çıktı: evet/hayır  ışığı değiştirdim: evet/hayır (…)
3.2 iskeletler ellerin üstünde: evet/hayır
3.2 yalnız sağ el: atama PITCH: evet/hayır  etiket Right: evet/hayır
3.2 yalnız sol el: atama VOLUME: evet/hayır  etiket Left: evet/hayır
3.2 70–120 s'de etiket ters döndü (gözle): evet/hayır  not: …
3.3 referans el büyüklüğü (sağ el, çalma konumu): … px
3.4 referans: foto/eldiven/maket  iskelet üzerinde: evet/hayır  detection 1 hand: … %  (ikinci aday: … / … %)
3.5 kare kaydı yapıldı: evet/hayır  replay çalıştı: evet/hayır  (kareleri yükleme: hayır)
Not: …
```

Ayrıca: `data\faz2\o1.txt` (konsol çıktıları) ve `data\faz2\hands_o1-*.json` dosyaları (görüntü içermez; `.npz`'ler gerekirse isterim).

---

## 4. Oturum 2 (O2, PR B): sabit el ve vibrato, toplam ~45 dk

Ne ölçüyoruz: sağ elin (perde eli) kendiliğinden titremesi ve kasıtlı vibratosu, piksel ve cent olarak; avuç merkezi ile tek noktanın (9, 0, 8) farkı; el büyüklüğünün gürültüsü ([plan-faz2.md](plan-faz2.md) Bölüm 8 a ve b, hipotezler H1–H5). Ses yok.

**Tüm aşamalarda iki el kadrajda**, çalar gibi: sağ el (ya da a0'da referans) sağ yarıda görevi yapar, sol el sol yarıda durur. Neden: iki el izlenirken MediaPipe avuç dedektörünü atlıyor (O1: çıkarım el sayısına göre değişti); Faz 3'te çalarken de iki el olacak, a0 ile gerçek el aşamaları grafiği aynı şekilde çalıştırsın.

### 4.1 Dal, testler (~3 dk)

```powershell
cd C:\Users\Dell\sanal-theremin
git fetch origin
git switch faz2/tracking-measurements
git pull
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
```

**Beklenen:** `OK` (yeni testler: `test_scenario`, `test_jitter`). Yeni paket yok.

### 4.2 Ortamı işaretlere göre kur, ışık ve el büyüklüğü (~7 dk)

1. Laptop, kapak açısı, lamba, sandalye bant işaretlerine (2.2). Kapak üst kenarı masadan ~27 cm, kamera–el 55–60 cm (O1).
2. Işık 2.1'deki gibi, perde kapalı, tavan ışığı O1'deki gibi. **Açık renk bir üst giy** (O1'de koyuydu; 2.1).
3. Sürücü penceresi (2.4): **Low Light Compensation kapalı mı** bak (O1'de açık bulundu). **Power Line Frequency 60 Hz kalsın** (O3'te değiştireceğiz).
4. Kısa kontrol:

```powershell
python -u tools\hand_probe.py --duration 30 --no-save
```

İki el çalma konumunda: `unique` **≥ 28 fps**, `CAMERA SLOW` yok. Sağ elin `size … px` değerini yaz (O1'de anlık 77,9 px). ±%10'dan çok farklıysa mesafe ya da yerleşim değişmiştir; işaretlere göre düzelt.

### 4.3 Sabit referans (a0) hazırlığı (~5 dk)

Eldiveni (2.5, Seçenek 2) çalma konumundaki sağ elin yerine sabitle. Sol elini sol yarıda, masaya değmeden tut; sağ elini kadrajdan çek.

```powershell
python -u tools\hand_probe.py --duration 30 --label o2-ref | Tee-Object -Append data\faz2\o2.txt
```

**Ölçüt: özetteki `roles : PITCH present` ≥ %95** ve iskelet eldivenin üstünde. Tutmuyorsa eldiveni hafif döndür (avuç tam kameraya), parmakları biraz aç, bir kez daha dene. Yine tutmuyorsa **referanssız devam**: 4.4'te `--stages a1,a2,aB` (H2 ölçülemez, el titremesi tahmini çıkmaz; şablona yaz).

### 4.4 Senaryo a: sabit el (~9 dk)

```powershell
python -u tools\hand_probe.py --scenario still | Tee-Object -Append data\faz2\o2.txt
```

Referans yoksa: `python -u tools\hand_probe.py --scenario still --stages a1,a2,aB | Tee-Object -Append data\faz2\o2.txt`

Akış:
1. Pencere açılır, görüntünün üstünde bir şerit çıkar. Önce `WARM-UP` (2 s), sonra **`Press S to start`** ve `unique fps …` satırı. Satır yeşilse (≥ 28) **S**'ye bas. Kırmızıysa ışığı artır, yeşili bekle.
2. Her aşamadan önce sarı **`GET READY  a0.1  5`** geri sayımı ve altında komut. Sayım bitince şerit yeşile döner: **`a0.1  30 s`** ve kalan süre. Komutu yap, süre bitene kadar sürdür.
3. Bir şey bozulursa (hapşırık, el kadrajdan çıktı, masaya çarptın) **P**'ye bas. Aşama iptal edilir ve kırmızı **`HOLD`** görünür. Hazır olunca tekrar **P**'ye bas: aynı aşama baştan başlar, iptal edilen kayda girmez.
4. Son aşamadan sonra pencere kendisi kapanır, konsol özeti yazar. **q / Esc** erken çıkar; tamamlanan aşamalar yine analiz edilir.

| Aşama | Ne yap | Süre |
|---|---|---|
| a0.1–a0.3 | Referans sağ yarıda sabit. **Masaya dokunma**: laptop aynı masada, dokunuş kamerayı oynatır. Sol el sol yarıda, havada | 3 × 30 s (arada 5 s) |
| a1.1–a1.3 | Referansı kaldır. Sağ el: dirsek masada, avuç kameraya, kıpırdatmadan tut. Dirseğini masaya bastırma. Sol el sol yarıda | 3 × 30 s (önce 15 s, arada 10 s dinlen) |
| a2.1–a2.3 | Sağ el çalma duruşunda, dirsek havada, kıpırdatmadan tut. Sol el sol yarıda | 3 × 30 s (arada 10 s dinlen) |
| aB | Sağ eli yavaşça kameraya yaklaştır ve geri götür, iki kez (tam erişim aralığın; el büyüklüğünün cent ölçeği buradan çıkar) | 10 s |

a1.1'den önceki sayım 15 s: referansı kaldırmak için. Yetmezse sarı sayım sırasında **P**'ye bas (sayımda P hiçbir aşamayı iptal etmez), kaldır, sonra **P**.

**Pencereye tıklama ve pencereyi sürükleme** (Windows'ta UI thread'i durur; o1-check'te `frame->shown` 1795 karenin 1582'sinde vardı). Klavye için pencere zaten odakta. UI donmaları artık kayda giriyor ve özette sayılıyor.

### 4.5 Senaryo b: vibrato (~3 dk)

```powershell
python -u tools\hand_probe.py --scenario vibrato | Tee-Object -Append data\faz2\o2.txt
```

3 tur, her turda `b1.vib` 10 s ve `b1.steady` 10 s. **vib:** sağ el çalma duruşunda, theremin vibratosu gibi küçük ve hızlı sağa-sola salınım (bilekten ya da parmaklardan, ~1–2 cm). Hedef frekans yok, nasıl geliyorsa öyle; ölçülen frekans kaydedilir. **steady:** aynı yerde kıpırdatmadan tut. Sol el sol yarıda.

### 4.6 Özeti okuma

O1'deki satırlara (3.6) ek olarak:

| Satır | Anlamı |
|---|---|
| `validity (S9)` | `VALID`: çalıştırma boyunca benzersiz fps ≥ 28 ve kamera uyarısı 0 s. `INVALID` ise o çalıştırma ölçüm sayılmaz; ışığı düzeltip tekrarla |
| `UI loop` / `UI stalls` | UI döngüsünün tur aralıkları; 100 ms'den uzun donmalar, toplamı, en uzunu; gösterilmeyen kareler ve kaçının bir donma sırasında olduğu |
| `Scenario stages` tablosu | Aşama başına: kare sayısı, fps, PITCH elinin tespit oranı, en uzun boşluk; avuç merkezi x / y, 9 x ve el büyüklüğünün σ_hf'si (px), avuç x'in 8–12 Hz rms'i (px), parlaklık σ'sı. Her aşamanın ilk 1 s'i dışarıda |
| `NOTE: detection …` | Tespit < %95 ya da boşluk > 200 ms: boşluklar doğrusal ara değerlemeyle köprülendi, o aşamaya dikkat |
| `Scenario a` | Tür başına (a0, a1, a2) tekrarların ortalaması, en az … en çok, yayılım. Cent: 400 px bölge (9 cent/px) / 320 px (11,25 cent/px). `single / palm`: tek noktanın avuç merkezine oranı (√5 = 2,24). El büyüklüğü: px, %, cent (aB aralığıyla). `hand tremor`: √(σ² − σ_a0²) |
| `H1 … H4` | Hipotezin rakamı ve evet/hayır; `-` = ölçülemedi. Desteklendi mi kararı senin |
| `Scenario b` | Tur başına: avuç x'in 3–9 Hz'deki tepesi (Hz), genliği A (cent), aynı turun steady kısmına göre dB; 9 noktası ve oranı; el büyüklüğünde vibrato görünüyor mu (dB). `H5`: tepe 4–7 Hz ve ≥ +10 dB |

σ_hf: 1 s'lik kayan ortalama çıkarıldıktan sonraki σ (~1 Hz üstü titreme). `raw`: doğrusal eğilim çıkarılmış ham σ (yavaş kayma dahil).

Analiz değişirse ölçümü tekrarlamayız:

```powershell
python tools\hand_probe.py --reanalyze data\faz2\hands_still_*.npz data\faz2\hands_vibrato_*.npz
```

### 4.7 Cevap şablonu (O2)

```
O2 — tarih/saat: …  prizde: evet/hayır  güç modu: …  ekran ölçekleme: %…
Ortam: lamba: …  perde kapalı: evet/hayır  tavan ışığı: açık/kapalı  üst rengi: …  yerleşim işaretlere göre: evet/hayır
Sürücü: Low Light Compensation: kapalı/açıktı (kapattım)  Power Line Frequency: 60 Hz/…
4.1 testler: OK/hata (…)
4.2 unique fps (iki el çalma konumunda): …  CAMERA SLOW: evet/hayır  sağ el size: … px  kamera–el: … cm
4.3 referans: eldiven/yok  PITCH present: … %  iskelet üstünde: evet/hayır
4.4 senaryo a: tamamlandı: evet/hayır  P ile tekrarlanan aşamalar: … (neden: …)  validity: VALID/INVALID
4.4 masaya / laptopa dokundum: evet/hayır (hangi aşama: …)  pencereye tıkladım: evet/hayır
4.5 senaryo b: tamamlandı: evet/hayır  validity: VALID/INVALID  vibrato nasıldı: bilek/parmak, genişlik ~… cm
Not: …
```

Ayrıca: `data\faz2\o2.txt` ve `data\faz2\hands_o2-ref_*.json`, `hands_still_*.json`, `hands_vibrato_*.json` (görüntü içermez; `.npz`'leri kendi analizin için sende kalsın, gerekirse isterim).

---

## 5. Oturum 3 (O3, PR B): çözünürlük, pozlama, Power Line, toplam ~60 dk

Ne ölçüyoruz ([plan-faz2.md](plan-faz2.md) Bölüm 8 c ve d): 640×480 ile 1280×720'nin fps, süre, tespit ve titreme farkı (kural c); otomatik ile sabit kısa pozlamanın (−6 ≈ 15,6 ms, −7 ≈ 7,8 ms) fps, tespit ve titreme farkı (kural d, H6); sürücüdeki Power Line Frequency 60 / 50 Hz'in fps basamaklarına ve parlaklık titremesine etkisi (H9, H10). Ses yok.

Her çalıştırma tek bir ayarla yapılır, karşılaştırmayı `--compare` kayıtlardan çıkarır (kamera açık kalmaz, ölçüm tekrarlanmaz). `--scenario compare` = a1 3 × 30 s, a2 3 × 30 s, aB 10 s, b 1 tur (10 s vib + 10 s steady), ~5 dk; S / P tuşları, şerit ve aşamalar O2'deki gibi (4.4, 4.5). Referans yok (O2), a0 yok.

**O2'den sonra değişen (onaylandı, [kararlar.md](kararlar.md) O2-2, O2-3):** kurallar a2'ye değil **a1'e** dayanıyor (O2'de tekrarlar arası yayılım a1 %12, a2 %45; a2 raporlanır, kurala girmez). Kural c önce şartlara bakar (fps, gecikme ≤ +2 ms, tespit), sonra titreme kazancına. a1'in yayılımı her çalıştırmada yeniden ölçülür; > %20 ise kural `-` verir.

### 5.1 Hazırlık (~8 dk)

1. 4.1'deki gibi dalı güncelle, testleri çalıştır (`OK`; yeni: `test_handloss`), UTF-8 satırlarını gir.
2. Ortamı işaretlere göre kur (4.2: yerleşim, ışık, açık renk üst, Low Light Compensation kapalı, **Power Line Frequency 60 Hz**).

Bütün çıktılar `data\faz2\o3.txt`'ye: her komutun sonuna `| Tee-Object -Append data\faz2\o3.txt`.

### 5.2 Senaryo c: 640×480 ve 1280×720 (~10 dk)

```powershell
python -u tools\hand_probe.py --scenario compare --label o3-c-640 | Tee-Object -Append data\faz2\o3.txt
python -u tools\hand_probe.py --scenario compare --resolution 1280x720 --label o3-c-720 | Tee-Object -Append data\faz2\o3.txt
```

Her biri ~5 dk. Yerleşim ve ışık iki çalıştırmada aynı kalır (arada hiçbir şeye dokunma). 720p'de pencere ekrana sığacak şekilde küçültülür; özetin başında `requested MJPG 1280x720 30 -> … 1280x720 30` olmalı (Faz 0'da DSHOW 720p 29,9 fps verdi). `Press S to start` satırı kırmızı kalırsa (< 28 fps) bekleme, o fps'i yaz ve S'ye bas: kural c'nin fps şartı zaten bunu sorar.

Karşılaştırma:

```powershell
python tools\hand_probe.py --compare data\faz2\hands_o3-c-640_*.npz data\faz2\hands_o3-c-720_*.npz | Tee-Object -Append data\faz2\o3.txt
```

**Kural c (başlangıç önerisi, O2 sonrası metin):** üç satır.
- `rule c conditions`: benzersiz fps ≥ 28, kare → sonuç p50 farkı ≤ +2 ms, tespit (a1 / a2 / aB en düşüğü) ≥ %99.
- `rule c gain`: a1 titremesi (cent, 0,625 bölgesi) referansın ≤ 0,8 katı; yanında iki çalıştırmanın büyük yayılımı ve aB tespiti (erişim aralığı, uzak el).
- `rule c (resolution)`: şartlar ve kazanç → `yes` (720p); şartlardan biri tutmazsa → `no` (640); şartlar tutup titreme kazancı yoksa ama aB tespiti yüksekse ya da yayılım > %20 ise → `-` (rakamlarla konuşulur: aB "belirgin yüksek" mi, eşik yok; değilse 640).

Cent satırları genişliğe göre ölçeklendiği için 640 ile 1280 doğrudan karşılaştırılır; `a1 palm x / width` aynı şeyi binde olarak gösterir. `a2 hand size / width` iki çözünürlükte görüş açısının (4:3 / 16:9) aynı mı olduğunu gösterir: farklıysa kamera 720p'de görüntüyü kırpıyor ya da genişletiyordur, yaz. Bu karşılaştırmada `rule d` satırına bakma.

### 5.3 Senaryo d: otomatik ve sabit pozlama (~15 dk)

Otomatik pozlamanın referansı 5.2'deki `o3-c-640` (aynı oturum, aynı ayar): tekrar çalıştırmıyoruz. 5.2 ile 5.3 arasında ışık değiştiyse (bulut, tavan ışığı) önce bir otomatik çalıştırma ekle: `--scenario compare --stages a1,a2 --label o3-d-auto`.

Sabit pozlamalar, her biri ~4 dk (a1 3 × 30 s, a2 3 × 30 s):

```powershell
python -u tools\hand_probe.py --scenario compare --stages a1,a2 --exposure -6 --label o3-d-m6 | Tee-Object -Append data\faz2\o3.txt
python -u tools\hand_probe.py --scenario compare --stages a1,a2 --exposure -7 --label o3-d-m7 | Tee-Object -Append data\faz2\o3.txt
```

Açılışta `Exposure -6 (15.6 ms): set {...}; restored to auto on exit` satırı: `set_manual` ve `set_value` `True`, `exposure_read` `-6` olmalı. Değilse sürücü ayarı kabul etmedi, o çalıştırmayı ölçüm sayma ve yaz. Kapanışta `exposure restored to auto: OK`. Sabit pozlamada görüntü koyulaşır (pozlama kısaldı); `Press S to start` kırmızıysa (< 28 fps) bekleme, S'ye bas (H6 tam bunu ölçüyor).

**Koyu sahne**, her pozlama için 30 s serbest el (masa lambası kapalı, tavan ışığı O2'deki gibi; iki el çalar gibi hareket):

```powershell
python -u tools\hand_probe.py --duration 30 --label o3-d-dark-auto | Tee-Object -Append data\faz2\o3.txt
python -u tools\hand_probe.py --duration 30 --exposure -6 --label o3-d-dark-m6 | Tee-Object -Append data\faz2\o3.txt
python -u tools\hand_probe.py --duration 30 --exposure -7 --label o3-d-dark-m7 | Tee-Object -Append data\faz2\o3.txt
```

Lambayı geri aç. Karşılaştırmalar:

```powershell
python tools\hand_probe.py --compare data\faz2\hands_o3-c-640_*.npz data\faz2\hands_o3-d-m6_*.npz data\faz2\hands_o3-d-m7_*.npz | Tee-Object -Append data\faz2\o3.txt
python tools\hand_probe.py --compare data\faz2\hands_o3-d-dark-auto_*.npz data\faz2\hands_o3-d-dark-m6_*.npz data\faz2\hands_o3-d-dark-m7_*.npz | Tee-Object -Append data\faz2\o3.txt
```

**Kural d (başlangıç önerisi, O2 sonrası a1):** `rule d (exposure): … -> yes` yalnız tespit (a1 / a2 en düşüğü) ≥ %99 ve a1 titremesi otomatiğin ≤ 1,2 katı ise; a1 yayılımı > %20 ise `-` (birinci karşılaştırma; `rule c` satırlarına bakma). **H6:** ikinci karşılaştırmada sabit pozlamaların `unique fps` satırı ≥ 28 mi. Şebeke titremesi: `brightness 8-12 Hz rms` satırı ve her özetteki `brightness sd … peak 2-15 Hz …` (100 Hz lamba 30 fps'te ~10 Hz'e katlanır); sabit pozlamada otomatikten yüksekse titreme landmark'lara da biniyor olabilir: o çalıştırmanın `Scenario stages` tablosundaki `8-12 Hz palm x` sütununa bak.

**Pozlama hangi ayarda kalıyor:** DSHOW'da otomatik pozlama bayrağı okunamıyor (OpenCV bu özelliği DSHOW'da okumuyor), bu yüzden araç çıkışta **Auto**'ya döndürür (O1'de sürücü penceresi Auto gösterdi). Sürücün Auto değil de elle bir değerdeydiyse `--restore-exposure manual` başlangıçta okunan değere geri koyar. 5.5'te sürücü penceresinden kontrol ediyoruz.

### 5.4 Power Line Frequency 60 ve 50 Hz (~15 dk)

Otomatik pozlama, 640×480. 60 Hz'in a1'i `o3-c-640`'tan, koyu sahnesi `o3-d-dark-auto`'dan gelir; yalnız aydınlık sahne eklenir:

```powershell
python -u tools\hand_probe.py --duration 30 --label o3-pl60-bright | Tee-Object -Append data\faz2\o3.txt
```

Şimdi sürücü penceresini aç (2.4'teki komut), **Video Proc Amp → Power Line Frequency = 50 Hz**, **OK** (bu kez Cancel değil). Komutu bir kez daha çalıştırıp pencerede 50 Hz kaldığını gör, **Cancel** ile kapat (O1'de Low Light Compensation kendiliğinden geri dönmüştü). Sonra:

```powershell
python -u tools\hand_probe.py --duration 30 --label o3-pl50-bright | Tee-Object -Append data\faz2\o3.txt
python -u tools\hand_probe.py --duration 30 --label o3-pl50-dark | Tee-Object -Append data\faz2\o3.txt
python -u tools\hand_probe.py --scenario compare --stages a1 --reps 1 --label o3-pl50-a1 | Tee-Object -Append data\faz2\o3.txt
```

`o3-pl50-dark`: masa lambası kapalı, 5.3'teki koyu sahneyle aynı. a1 tek aşama: S, 5 s sayım, 30 s sağ el dirsek masada sabit (O2'den sonra titreme kıyası a1'de; burada tek tekrar, yalnız rakam).

**Sürücüyü 60 Hz'e geri al** (aynı pencere, OK) ve bir kez daha açıp 60 Hz'i gör. Karşılaştırmalar (bu üçünde `rule` satırlarına bakma, yalnız tablo):

```powershell
python tools\hand_probe.py --compare data\faz2\hands_o3-pl60-bright_*.npz data\faz2\hands_o3-pl50-bright_*.npz | Tee-Object -Append data\faz2\o3.txt
python tools\hand_probe.py --compare data\faz2\hands_o3-d-dark-auto_*.npz data\faz2\hands_o3-pl50-dark_*.npz | Tee-Object -Append data\faz2\o3.txt
python tools\hand_probe.py --compare data\faz2\hands_o3-c-640_*.npz data\faz2\hands_o3-pl50-a1_*.npz | Tee-Object -Append data\faz2\o3.txt
```

**H9:** koyu sahnede `intervals ~… ms share` satırları: 60 Hz'de 50 / 66,7 ms (20 / 15 fps), 50 Hz'de 40 / 50 ms (25 / 20 fps) basamakları mı ağır basıyor. **H10:** `brightness 8-12 Hz rms` 60 Hz'de 50 Hz'dekinden yüksek mi; iki ayarda da ~0 ise lamba titremiyor, H10 sınanamaz.

### 5.5 Kapanış kontrolü (~5 dk)

```powershell
python tools\camera_probe.py --backend dshow --show-settings --warmup 60
```

Sürücü penceresinde: **Camera Control → Exposure**: Auto kutusu işaretli (O1'deki gibi); **Low Light Compensation** kapalı; **Video Proc Amp → Power Line Frequency 60 Hz**. **Cancel**. Bu çalıştırmanın rakamlarını kullanma (yalnız okumak için). Bir şey O1'deki gibi değilse düzelt ve şablona yaz.

### 5.6 Karşılaştırma tablosunu okuma

| Satır | Anlamı |
|---|---|
| ilk sütun | referans (ilk verilen kayıt); kurallar ötekileri ona göre değerlendirir |
| `resolution`, `exposure` | kaydın ayarı; `driver` = `--exposure` verilmedi (sürücü neyse) |
| `unique fps`, `valid (S9)` | çalıştırmanın tamamında benzersiz fps; `True` = ≥ 28 ve kamera uyarısı 0 s |
| `inference`, `retrieve()`, `frame->result` | p50, ms |
| `a0 / a1 / a2 palm x hf px`, `cent (0.625)`, `/ width` | σ_hf (O2'deki gibi), aşama türünün tekrar ortalaması; `-` = o kayıtta o aşama yok |
| `a2 detection (min)` | a2 tekrarlarının en düşük tespit oranı |
| `a2 size sigma rel.`, `a2 hand size / width` | el büyüklüğünün göreli gürültüsü; el büyüklüğünün görüntü genişliğine oranı |
| `b vibrato A cent` | b turunun vibrato genliği |
| `brightness 8-12 Hz rms` | kare parlaklığının 8–12 Hz bandı (0–255 ölçeğinde) |
| `intervals ~… ms share` | benzersiz kare aralıklarının o basamağa en yakın olanlarının payı (33,3 = 30 fps, 40 = 25, 50 = 20, 66,7 = 15, 100 = 10) |
| `a1 spread over repeats` | a1 tekrarlarının yayılımı ((en çok − en az) / ortalama); > 0,20 ise kurallar `-` |
| `aB detection (reach)` | aB'nin (yaklaş / uzaklaş) tespit oranı: uzak ve yakın elde tespit |
| `rule c conditions`, `rule c gain`, `rule c`, `rule d` | kuralın rakamları ve evet/hayır; `-` = gereken aşama yok, yayılım > %20 ya da karar rakamlarla konuşulacak |

### 5.7 Cevap şablonu (O3)

```
O3 — tarih/saat: …  prizde: evet/hayır  ışık O2'deki gibi: evet/hayır  hava: güneşli/bulutlu/akşam
5.1 testler: OK/hata
5.2 o3-c-640: tamamlandı evet/hayır, validity …   o3-c-720: requested -> …, tamamlandı evet/hayır, validity …
5.2 a1 spread: 640 … / 720 …   rule c conditions: yes/no  gain: yes/no (a1 jitter x…)  rule c: yes/no/-
5.2 aB detection: 640 … / 720 …   görüş açısı aynı mı (size/width): …
5.3 -6: set_manual/set_value/exposure_read: …  restored OK: evet/hayır   -7: …  restored OK: evet/hayır
5.3 a1 spread: -6 … / -7 …   rule d: -6 yes/no/-  -7 yes/no/-   koyu sahne unique fps: auto … / -6 … / -7 …
5.3 görüntü sabit pozlamada nasıl: …  (ışık değişti, o3-d-auto eklendi: evet/hayır)
5.4 50 Hz OK ile kaydedildi ve ikinci açılışta kaldı: evet/hayır   60 Hz'e geri alındı: evet/hayır
5.4 koyu sahne basamakları (en büyük iki pay): 60 Hz … / 50 Hz …   8-12 Hz rms: 60 … / 50 …
5.5 Exposure Auto: evet/hayır  Low Light Compensation: kapalı/açık  Power Line: … Hz
Not: …
```

Ayrıca `data\faz2\o3.txt` ve `hands_o3-*.json` dosyaları.

---

## 6. Oturum 4 (O4, PR B): el kaybı ve etiket, sessiz ses motoru, toplam ~35 dk

Ne ölçüyoruz ([plan-faz2.md](plan-faz2.md) Bölüm 8 e ve f): ellerin ne sıklıkla ve ne kadar kaybolduğu (100 ms'ye kadar olanları Faz 1'in HandGate'i tutar, uzunları notayı bırakır), etiketin (Left / Right) ve ekran yarısı atamasının ne zaman ters döndüğü (H7); Faz 1 ses motoru aynı süreçte sessiz çalışırken blok kaybı (LOST ≤ 3, H8).

### 6.1 Hazırlık (~5 dk)

5.1'deki 1. ve 2. adımlar (eldiven gerekmez). Çıktılar `data\faz2\o4.txt`'ye.

### 6.2 Senaryo e: el kaybı ve etiket (~6 dk)

```powershell
python -u tools\hand_probe.py --scenario loss --label o4-e | Tee-Object -Append data\faz2\o4.txt
```

S / P ve şerit O2'deki gibi. e3 ve e4'te komut anında şerit 1,5 s **kırmızıya** döner ve komutu yazar (`CROSS`, `OUT`, `IN`); komut kayda planlanan anında işlenir.

| Aşama | Ne yap | Süre |
|---|---|---|
| e1 | Çalar gibi: iki el hareketli, sağ el sağ yarıda, sol el sol yarıda; perde elini tüm erişim aralığında gezdir | 60 s |
| e2 | İki el yan yana orta çizgiye yakın, avuçlar kameraya, küçük hareketler (çizgiyi geçmemeye çalış) | 30 s |
| e3 | Her `CROSS`'ta (7 s'de bir, 5 kez): sağ eli sol yarıya, sol eli sağ yarıya geçir, 2 s tut, geri dön | 40 s |
| e4 | Sağ el: `OUT`'ta kadrajdan çık (aşağı), `IN`'de çalma konumuna dön (3,8 s'de bir, 5 kez çık-gir). Sol el sol yarıda | 40 s |
| e5 | Sağ el: sağ yarıda bir kenardan öbürüne hızlı süpürmeler. Sol el sabit | 30 s |

e4'teki dönüş süresi `IN` komutundan ilk PITCH karesine kadar ölçülür: senin tepki süren de içinde (yalnız MediaPipe'ın yeniden yakalaması değil). Sağ eli `IN`'i görür görmez, her seferinde aynı hızla getir.

### 6.3 Senaryo f: sessiz ses motoru (~15 dk)

Faz 1'in AudioEngine'i aynı süreçte, genlik 0 (ses çıkmaz), switchinterval 1 ms, çıkış [15]; GIL nabzı kapalı (nabız ses callback'iyle GIL için yarışır). Önlem olarak Windows sesi %30.

```powershell
python -u tools\hand_probe.py --audio-device 15 --duration 600 --label o4-f --pulse-reference "data\faz2\hands_still_*.npz" | Tee-Object -Append data\faz2\o4.txt
```

Açılışta `Audio: silent AudioEngine on [15], amplitude 0, switchinterval 1 ms; GIL pulse off`. 10 dk boyunca iki el çalar gibi serbest hareket. **3., 5. ve 7. dakikalarda** tarayıcıyı aç (görev çubuğundan, probe penceresine tıklamadan), bir sayfayı ~30 s kaydır, tarayıcıyı küçült; zamanları şablona yaz. Süre bitince pencere kapanır; önce el özeti, sonra Faz 1'in ses raporu (`[hands-o4-f] …`) gelir, ses kaydı `data\faz2\engine_hands-o4-f_*.npz`'ye.

`--pulse-reference`: O2'nin nabızlı çalıştırması (`hands_still_*`, en yenisi); nabız rakamları ses bölümünde yan yana basılır (f'nin kendisinde nabız kapalı).

**Ölçüt (Faz 1'inki):** `MANDATORY lost blocks <= 3: PASS`. Olaylar ve > 20 ms aralıklar tanı (Faz 1'deki gibi). LOST > 3 ise ayrı ses süreci tetikleyicisi (Açık konu 4) Faz 3'ten önce bilinmiş olur: karar değil, yaz.

Analiz değişirse ölçümü tekrarlamayız:

```powershell
python tools\engine_probe.py --reanalyze data\faz2\engine_hands-o4-f_*.npz
python tools\hand_probe.py --reanalyze data\faz2\hands_o4-*.npz
```

### 6.4 Özeti okuma

| Satır | Anlamı |
|---|---|
| `Scenario e` tablosu | aşama başına: PITCH ve VOLUME tespit oranı; kayıplar `<=100/>100` (HandGate'in tuttuğu / notayı bırakan), `>100/min`, en uzun; `mismatch fr/ev` etiketin ekran yarısıyla çeliştiği kare / olay; `role sw` aynı elin (avuç merkezi kareden kareye ≤ 0,2 × genişlik) rolünün değiştiği sayı; `label flips` aynı elin etiketinin değiştiği sayı |
| `e4 IN cue -> first PITCH frame` | her dönüş, ms (tepki dahil) |
| `H7` | rakam ve evet/hayır: e1 ve e2'de etiket en az bir kez ters döner, e1'de rol değişimi 0 |
| ses raporu | Faz 1'deki gibi: LOST, olaylar, callback süresi ve aralığı ([faz1.md](faz1.md)) |
| `Audio callbacks next to inference` | ses callback'inin gecikmesi (aralık − 5,333 ms), aralık bir çıkarımla çakışıyorsa "inside", değilse "outside": p50 / p95 / max ve > 5 / 10 / 15 / 20 ms sayıları; nabızla aynı ayrım. Altında O2 nabzının rakamları (`GIL pulse of still`: içeride max 19,29 ms). Sonra her kayıp olayı ve her > 20 ms aralık: zaman, aralık, çakıştığı en uzun çıkarım ve UI turu. Ses tamponu ~22 ms: çıkarım içinde 20 ms'ye yaklaşan gecikmeler olayların yanında mı, ona bak |
| `GIL pulse (off)` | f'de nabız kapalı; H8'in nabız kısmı O1'den (ab) |

### 6.5 Cevap şablonu (O4)

```
O4 — tarih/saat: …  prizde: evet/hayır  ışık O2'deki gibi: evet/hayır
6.2 senaryo e: tamamlandı evet/hayır  P ile tekrarlanan: …  validity: VALID/INVALID
6.2 e3'te eller çaprazda 2 s durdu: evet/hayır   e4'te dışarıda el tamamen kadraj dışıydı: evet/hayır
6.3 f: açılış satırı doğru: evet/hayır  tarayıcı: … / … / … dk  pencereye tıkladım: evet/hayır
6.3 LOST: …  PASS/FAIL  olay: …  > 20 ms aralık: … (çıkarımla çakışan: …)   ses duyuldu mu: evet/hayır
6.3 callback late max: inside … / outside … ms   nabız (O2) inside max 19,29 / outside 9,17 ms
Not: …
```

Ayrıca `data\faz2\o4.txt`, `hands_o4-*.json`, `engine_hands-o4-f_*.json`.

---

## 7. Bulutta doğrulananlar / Windows'ta test edilecekler

- **Bulutta (kamera ve ekran yok; ölçüm değil):** özellik hesabı (avuç merkezi, tek nokta, el büyüklüğü, ekran yarısı ataması, px → cent; bağımsız gürültüde √5, ortak gürültüde 1 kazanç); kamera thread'i sahte capture ve sahte saatle (ayar sırası, kopya kare, ısınma, uyarı, okuma hataları); zaman damgası; kayıt ve `--reanalyze`; GIL nabzı; model indirme ve hash; gerçek MediaPipe (VIDEO, IMAGE, LIVE_STREAM) boş ve örnek görüntülerde; çıkarımın GIL'i bıraktığı (nabız gecikmesi çıkarım içinde de ~0,1–0,6 ms); sahte kamera + sanal ekranla `hand_probe` uçtan uca (pencere, overlay, özet, kare kaydı); kayıtlı karelerde üç modun karşılaştırması.
- **Bulutta (PR B, ölçüm değil):** senaryo durum makinesi (S, P, iptal ve tekrar, UI donmasında planlanan aşama sınırları); titreme analizi bilinen gürültü, sinüs ve boşluklu sentetik kayıtlarla (σ_hf, Welch genliği, oran, cent, aB aralığı, vibrato tepe / genlik / dB, H1–H5 kontrolleri); UI donması ve gösterilmeyen kareler; sahte kamera + sanal ekranla `--scenario still` ve `--scenario vibrato` uçtan uca (şerit, geri sayım, özet).
- **Bulutta (PR B c–f, ölçüm değil):** `compare` ve `loss` aşama listeleri, komutların planlanan anları (UI donsa da), iptalde bekleyen komutların düşmesi; DSHOW pozlama ayarı ve geri yüklemesi sahte capture ile (sıra: Manual bayrağı, sonra değer; Auto'ya ve elle değere dönüş); el kaybı analizi senaryolu sentetik kayıtla (kısa / uzun kayıp, etiket dönmesi, rol değişimi, e4 dönüş süresi, H7); kare aralığı basamakları ve parlaklık spektrumunda 10 Hz tepe; `--compare` kuralları ve eksik aşamada `-`; sessiz ses motorunun genliği 0 başlaması ve Faz 1 raporunu yazması (ses kartı olmadan, callback yok); sahte kamera + sanal ekranla `--scenario loss` uçtan uca. O2 sonrası: a1'e dayanan c / d kuralları (yayılım > %20'de `-`, yalnız tespit kazancında `-`); f'nin ses callback'i ile çıkarım ayrımı, kayıp olaylarının çakıştığı çıkarım ve UI turu, nabız referansı sentetik kayıtla ve sahte bir callback thread'iyle uçtan uca (ses kartı yok; ölçüm değil).
- **Windows'ta test edilecek (O3):** 1280×720'nin gerçekten 30 fps açılması ve pencerenin sığması, `--exposure -6 / -7`'nin sürücüde kabulü ve okunan değer, çıkışta Auto'ya dönüş (sürücü penceresinde), Power Line 50 Hz'in kalıcılığı, gerçek fps basamakları ve parlaklık titremesi.
- **Windows'ta test edilecek (O4):** kırmızı komutların okunurluğu ve zamanlaması, gerçek el kayıpları ve etiket dönmeleri, AudioEngine'in hand_probe ile aynı süreçte açılması ve LOST.
- **Windows'ta test edilecek (O2):** şeridin okunurluğu ve S / P tuşları, gerçek elde tespit ve boşluklar, eldivenin tespiti, gerçek titreme ve vibrato rakamları.
- **Windows'ta test edilecek (O1):** kameranın açılması ve okunan ayarlar, gerçek fps ve kopya kare, pencerenin ekrana sığması (%125), overlay'in ellerle örtüşmesi, etiketin doğruluğu (aynalanmış görüntüde sağ el `Right` mı), çıkarım ve diğer aşama süreleri, nabzın maliyeti ve GIL, sabit referansın tespiti.
