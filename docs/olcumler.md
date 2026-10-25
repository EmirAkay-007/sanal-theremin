# Ölçümler

Ölçülmüş rakamlar burada tutulur. Tahmin yazılmaz; ölçülmemiş hücre boş kalır.
Ölçüm yöntemi ve araçlar: [faz0.md](faz0.md) (adım adım rehber), [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 2. Kararlar: [kararlar.md](kararlar.md).

---

## Faz 0 — Windows 11

### Ölçüm koşulları

Her ölçüm oturumu için bir satır. Ölçümler prizde ve hep aynı güç modunda yapılır.

| Tarih | Prizde mi | Windows güç modu | Ses iyileştirmeleri (hoparlör / mikrofon) | Loopback yöntemi (hoparlör+mikrofon / kablo) | Not |
|---|---|---|---|---|---|
| 2026-10-14 ~23:00 | evet | En iyi performans | - | - | Kamera oturumu 1 (`camera_probe.py`, çalıştırma 1–11); ışık ve telafi ayarı her satırda. Ham çıktı: `data\faz0\kamera.txt` (Emir'in makinesinde, git'e girmez). |
| 2026-10-14 (oturum 1'den sonra) | evet | En iyi performans | - | - | Kamera oturumu 2 (`camera_probe.py` kopya kare sayacıyla, çalıştırma 12–16); telafi kapalı, oda + masa lambası. Ham çıktı: `data\faz0\kamera2.txt`. |
| 2026-10-19 | evet | En iyi performans | kapalı (hoparlör + mikrofon; mikrofonda Voice Clarity dahil) | hoparlör + mikrofon | Oturum 3: kamera yeniden kontrolü, sahne parlaklığı testi, `cam_latency.py` (flash + counter), ses (`audio_probe.py`, 6 kombinasyon). Telafi 5 gün sonra hâlâ kapalıydı. Harici monitör 180 Hz, "Genişlet" modu; laptop kamerası monitöre bakıyor, mesafe 45–50 cm; ayna ve `--mirror` yok. Ses seviyesi ~50; şarj sırasında fan sesi vardı. Ham çıktı: `data\faz0\gecikme.txt`, `data\faz0\ses.txt`. |
| 2026-10-19 (oturum 3 devamı) | | | | hoparlör + mikrofon | `audio_probe.py --test inout`, cihazlar [15] / [18]. Aynı oturumun devamı; koşullar ayrıca not edilmedi. Ham çıktı: `data\faz0\ses2.txt`. |
| 2026-10-19 (oturum 3, ayrı stream) | | | | hoparlör + mikrofon | `audio_probe.py --test split`, cihazlar [15] / [18]. Aynı oturumun devamı; koşullar ayrıca not edilmedi. Ham çıktı: `data\faz0\ses3.txt`. |

### Sistem

| Alan | Değer |
|---|---|
| Python (`py -0p`) | 3.12.10 (.venv) |
| `requirements-windows.lock` commit'i | |
| Kamera adı (`Get-PnpDevice` / ffmpeg) | Integrated Webcam (USB vid_0c45 pid_6d1a). IR kamera yok. |
| Ses çıkış cihazı (WASAPI) | [15] Hoparlörler (2- Realtek(R) Audio) |
| Çıkış cihazının varsayılan biçimi (bit, Hz) | 24 bit, 48000 Hz |
| Ses giriş cihazı (WASAPI, loopback) | [18] Mikrofon Dizisi (2- Dijital Mikrofonlar için Intel® Smart Sound Teknolojisi) |
| Giriş cihazının varsayılan biçimi (bit, Hz) | 2 kanal, 16 bit, 48000 Hz |
| Exclusive izni (çıkış / giriş) | açık / açık |
| Diğer WASAPI cihazları | Steam Streaming sanal cihazları [14], [16], [17] (mikrofonu 44100 Hz). Ölçümde kullanılmadı; cihazlar `--output-device 15 --input-device 18` ile seçildi. Numaralar oturum 3'teki `--list` çıktısından. |
| Ekran ve yenileme hızı (Hz) | Laptop paneli 165 Hz (birincil ekran). Harici monitör 180 Hz ("Genişlet"); oturum 3 gecikme ölçümleri bu monitörde. |

### Kamera: desteklenen modlar (ffmpeg `-list_options`)

DirectShow pin "Yakala", 2026-10-14. Hiçbir modda 30 fps'in üstü yok; YUYV 1280×720 yalnızca 10 fps.

| Format | Çözünürlük | fps aralığı |
|---|---|---|
| MJPG | 1280×720 | 30 |
| MJPG | 960×540 | 30 |
| MJPG | 848×480 | 30 |
| MJPG | 640×480 | 30 |
| MJPG | 640×360 | 30 |
| YUYV (yuyv422) | 640×480 | 30 |
| YUYV (yuyv422) | 1280×720 | 10 |
| YUYV (yuyv422) | 640×360 | 30 |
| YUYV (yuyv422) | 424×240 | 30 |
| YUYV (yuyv422) | 320×240 | 30 |
| YUYV (yuyv422) | 320×180 | 30 |
| YUYV (yuyv422) | 160×120 | 30 |

### Kamera: sonda (`tools/camera_probe.py`)

Satırları araç yazdırır; "Işık" ve "Not" elle doldurulur. HW dönüşümleri: MSMF için `--msmf-hw-transforms` (on = OpenCV varsayılanı); DSHOW'da yok (-). MSMF'de "gerçekleşen format" kameranın değil, OpenCV'nin çıkış formatıdır ([faz0.md](faz0.md) 3.3): `0x00000016` = 22 = `D3DFMT_X8R8G8B8`, yani `MFVideoFormat_RGB32`. "Benzersiz fps" ve "Kopya kare" (bir önceki kareyle bayt bayt aynı kareler) oturum 1'den sonra eklendi; oturum 1 satırlarında boş.

Telafi = kamera sürücüsündeki "Low Light Compensation" (DSHOW ayar penceresi, Camera Control sekmesi).

| # | Backend | HW dönüşümleri | İstenen format / çözünürlük / fps | Gerçekleşen format / çözünürlük / fps | BUFFERSIZE istenen → okunan | Açılma → ilk kare (ms) | Ölçülen fps | Kare aralığı ort. (ms) | p50 (ms) | p95 (ms) | Maks (ms) | Benzersiz fps | Kopya kare | Işık | Not |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | DSHOW | - | MJPG 640x480 30 | MJPG 640x480 30 | 1 → -1 | 3198 | 15.58 | 64.17 | 64.06 | 80.80 | 92.64 | | | gece oda ışığı | telafi açık |
| 2 | MSMF | on | MJPG 640x480 30 | 0x00000016 640x480 30 | 1 → 1 | 2886 | 30.05 | 33.28 | 6.86 | 77.13 | 110.51 | | | gece oda ışığı | telafi açık |
| 3 | MSMF | off | MJPG 640x480 30 | 0x00000016 640x480 30 | 1 → 1 | 1212 | 29.87 | 33.48 | 29.15 | 79.00 | 107.34 | | | gece oda ışığı | telafi açık |
| 4 | DSHOW | - | YUY2 640x480 30 | YUY2 640x480 30 | 1 → -1 | 2195 | 17.03 | 58.72 | 60.54 | 79.58 | 101.31 | | | gece oda ışığı | telafi açık |
| 5 | DSHOW | - | MJPG 1280x720 30 | MJPG 1280x720 30 | 1 → -1 | 3091 | 15.24 | 65.63 | 64.71 | 83.99 | 107.20 | | | gece oda ışığı | telafi açık |
| 6 | MSMF | on | MJPG 1280x720 30 | 0x00000016 1280x720 30 | 1 → 1 | 2737 | 30.04 | 33.29 | 7.38 | 73.53 | 96.76 | | | gece oda ışığı | telafi açık |
| 7 | DSHOW | - | MJPG 640x480 30 | MJPG 640x480 30 | 1 → -1 | 2946 | 19.97 | 50.08 | 48.52 | 64.48 | 79.55 | | | oda + masa lambası | telafi açık |
| 9 | DSHOW | - | MJPG 640x480 30 | MJPG 640x480 30 | 1 → -1 | 2607 | 29.89 | 33.45 | 32.26 | 47.96 | 53.96 | | | oda + masa lambası | telafi kapalı |
| 10 | MSMF | off | MJPG 640x480 30 | 0x00000016 640x480 30 | 1 → 1 | 904 | 29.99 | 33.35 | 32.08 | 51.47 | 84.32 | | | oda + masa lambası | telafi kapalı |
| 11 | DSHOW | - | MJPG 640x480 30 | MJPG 640x480 30 | 1 → -1 | 2665 | 29.90 | 33.45 | 32.27 | 48.62 | 66.81 | | | yalnız oda ışığı (loş) | telafi kapalı |
| | **Oturum 2** | | | | | | | | | | | | | | |
| 12 | DSHOW | - | MJPG 640x480 30 | MJPG 640x480 30 | 1 → -1 | 2713 | 29.90 | 33.44 | 32.16 | 48.22 | 54.45 | 29.90 | 0 | oda + masa lambası | telafi kapalı |
| 13 | MSMF | on | MJPG 640x480 30 | 0x00000016 640x480 30 | 1 → 1 | 2650 | 29.99 | 33.34 | 32.23 | 51.21 | 81.05 | 28.79 | 12 | oda + masa lambası | telafi kapalı |
| 14 | MSMF | off | MJPG 640x480 30 | 0x00000016 640x480 30 | 1 → 1 | 947 | 29.99 | 33.34 | 32.07 | 50.80 | 86.23 | 28.79 | 12 | oda + masa lambası | telafi kapalı |
| 15 | DSHOW | - | MJPG 1280x720 30 | MJPG 1280x720 30 | 1 → -1 | 3093 | 29.89 | 33.45 | 32.30 | 51.67 | 60.58 | 29.89 | 0 | oda + masa lambası | telafi kapalı |
| 16 | MSMF | on | MJPG 1280x720 30 | 0x00000016 1280x720 30 | 1 → 1 | 2745 | 29.99 | 33.34 | 32.11 | 49.71 | 81.43 | 28.89 | 11 | oda + masa lambası | telafi kapalı |

Oturum 2'de kopya kare sayacı 300 karenin içindeki sayıdır. Benzersiz aralık p50 / p95 (ms): 12: 32.16 / 48.22; 13: 32.32 / 51.24; 14: 32.21 / 50.85; 15: 32.30 / 51.67; 16: 32.20 / 50.34.

Çalıştırma 8 (DSHOW, `--show-settings --warmup 30`) geçersiz: telafi ayarı ölçüm sırasında değiştirildi ve kamera yeniden başladı. Tabloya alınmadı.

### Kamera — bulgular (2026-10-14, Emir; oturum 2 rakamlarıyla güncellendi)

- Telafi açıkken kamera pozlamayı uzatıp fps'i düşürüyor: oda ışığında 15,6 fps (p50 64 ms), lambayla 20 fps (p50 49 ms). Format ve çözünürlükten bağımsız (YUY2 ve 720p de ~15-17 fps), yani sebep bant genişliği değil, pozlama.
- Telafi kapalıyken (DSHOW, Camera Control sekmesi, Low Light Compensation) iki backend de gerçek 30 fps:
  - DSHOW: 29,9 fps, kopya kare 0; 640×480'de p50 32 / p95 48 / max 54 ms (oturum 2: 32,2 / 48,2 / 54,5), 1280×720'de p50 32,3 / p95 51,7 / max 60,6 ms. Loş ışıkta da 29,9 fps.
  - MSMF (HW on ve off, 640×480 ve 1280×720): ortalama 29,99 fps, ama 300 karenin 11–12'si bir öncekinin kopyası; benzersiz fps 28,8–28,9. Benzersiz aralık p50 32,2–32,3 / p95 50,3–51,2 ms; max 81–86 ms (DSHOW'da 54–61 ms).
- MSMF HW on, telafi açıkken (çalıştırma 2 ve 6) kareleri ikişer teslim etti: ortalama 30 fps ama p50 7 ms. fps sayısı tek başına yanıltıcı; aralık dağılımı şart. Telafi kapalıyken (oturum 2) HW on'da da bu desen yok (p50 32 ms).
- BUFFERSIZE iki backend'de de uygulanmıyor (DSHOW get -1, MSMF 1; set False). Kaynak koddan beklenen.
- MSMF HW transforms off açılışı ~2,7–2,9 s'den ~0,9–1,2 s'ye indiriyor. DSHOW açılışı 2,2–3,2 s; sürenin çoğu `set()` çağrılarında (1,5–2,4 s), constructor 0,6–1,0 s.
- MSMF 1280×720'de oturum 1'de muhtemelen MJPG seçti (çıkarım: aralık deseni ~15 fps'i gösteriyor, YUYV 720p sınırı 10 fps). Oturum 2 kesinleştiriyor: benzersiz fps 28,89, YUYV 720p'nin 10 fps sınırının çok üstünde, yani MJPG.
- Not: telafi kapalıyken MSMF yalnız HW off ile ölçüldü (oturum 1, çalıştırma 10); oturum 2'de HW on ve off ikisi de var.

Backend seçimi henüz yok; cam-to-screen gecikmesi (`cam_latency.py`) ölçüldükten sonra.

#### Oturum 3: yeniden kontrol ve sahne parlaklığı (2026-10-19)

`camera_probe.py --backend dshow`, telafi kapalı, kamera harici monitöre bakıyor. Rakamlar Emir'in özetinden; tam satırlar paylaşılmadığı için diğer sütunlar yok.

| Çalıştırma | Kameranın gördüğü sahne | Ölçülen fps | p50 (ms) | Kopya kare | Not |
|---|---|---|---|---|---|
| Yeniden kontrol | | 29.90 | | 0 | telafi 5 gün sonra hâlâ kapalı |
| Koyu sahne (2 kez) | monitörde koyu duvar kâğıdı | 19.96 | 48 | | iki çalıştırma aynı sonucu verdi |
| Aydınlık sahne | aynı yerleşim, monitörde tam ekran beyaz Not Defteri | 29.95 | 32 | | |

### Kamera — sahne parlaklığı bulgusu (Oturum 3, 2026-10-19, Emir)

- Kamera koyu duvar kâğıtlı monitöre bakarken (telafi kapalı) DSHOW iki kez 19,96 fps verdi (p50 48 ms). Aynı yerleşimde monitörde tam ekran beyaz Not Defteri açıkken 29,95 fps (p50 32 ms).
- Yani fps'i odanın ışığı değil, kameranın gördüğü sahnenin parlaklığı belirliyor. Telafi kapalı olsa da koyu sahnede kamera pozlamayı uzatıyor. Değerler basamaklı (30 / 20 / 15 fps); ~~hipotez: 50 Hz titreme önleme, pozlamayı 10 ms katlarında seçiyor.~~ **Hipotez düzeltildi (2026-10-25, Emir, O1):** sürücüde Power Line Frequency **60 Hz** (şebeke 50 Hz). 30 / 20 / 15 fps (33,3 / 50 / 66,7 ms) 60 Hz titreme önlemenin 8,33 ms katlarına uyuyor; 50 Hz'de basamaklar 30 / 25 / 20 olurdu. Hâlâ hipotez (H9): O3'te 60 ve 50 Hz karşılaştırılacak ([plan-faz2.md](plan-faz2.md) d).
- Faz 2/3 açık konusu (karar değil): uygulama pozlamayı kendisi sabitlesin mi? [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6.

### Kamera: cam-to-screen gecikmesi — flash modu (`tools/cam_latency.py --mode flash`)

Ana ölçüm. Gecikme = ROI parlaklığı 0,5'i geçen ilk karenin varışı − ekrandaki değişim zamanı; kamera + yakalama + çizim + ekran gecikmesini birlikte içerir, kamera gecikmesi için üst sınırdır. Satırları araç yazdırır (her çalıştırma için yükselen ve düşen kenar; araç artık `rising` / `falling` yazar). ROI dikey: ROI'nin kare yüksekliğindeki üst–alt konumu (%); rolling shutter yüzünden karşılaştırmalar aynı konumla geçerli. Seviye kayması: ölçüm sonundaki yeniden kalibrasyonda siyah / beyaz seviyelerinin başlangıca göre kayması (kontrastın %'si). Yöntem: [faz0.md](faz0.md) 3.4.1. "#" sütunu `gecikme.txt`'deki çalıştırma sırası.

Oturum 3 (2026-10-19): kamera harici 180 Hz monitöre bakıyor, ayna yok. O sürümde araç birincil ekranın (laptop paneli) 165 Hz değerini yazıyordu; ölçüm penceresi 180 Hz monitördeydi, tabloda 180 yazıldı. Aracın "Display frame time: 6.06 ms" satırı da 165 Hz'e göre; 180 Hz'te kare süresi 5,56 ms. Çizim döngüsü p95'i (2,10–2,12 ms) ikisinin de altında.

| # | Backend | HW dönüşümleri | Çözünürlük / fps | Ekran Hz | Kenar | n (geçerli / değişim) | Ortalama (ms) | p50 (ms) | Min (ms) | Maks (ms) | Std (ms) | ROI dikey (%) | Seviye kayması siyah / beyaz (%) | timeBeginPeriod | Not |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | DSHOW | - | 640x480 30 | 180 | yükselen | 20/20 | 76.9 | 77.8 | 46.9 | 100.5 | 14.5 | 30-65 | -1.4 / -0.4 | OK | **GEÇERSİZ:** kamera 20,34 fps (koyu sahne) |
| 1 | DSHOW | - | 640x480 30 | 180 | düşen | 20/20 | 107.4 | 106.1 | 79.6 | 140.2 | 15.6 | 30-65 | -1.4 / -0.4 | OK | **GEÇERSİZ** |
| 2 | DSHOW | - | 640x480 30 | 180 | yükselen | 20/20 | 70.4 | 70.7 | 44.4 | 85.5 | 10.6 | 32-68 | -1.0 / -7.8 | OK | kamera 29,93 fps; monitörde beyaz arka plan |
| 2 | DSHOW | - | 640x480 30 | 180 | düşen | 20/20 | 68.3 | 67.5 | 54.8 | 87.1 | 9.7 | 32-68 | -1.0 / -7.8 | OK | |
| 3 | MSMF | off | 640x480 30 | 180 | yükselen | 20/20 | 72.7 | 69.0 | 48.3 | 111.8 | 14.9 | 32-68 | -0.9 / -6.7 | OK | kamera 30,03 fps; kare aralığı p95 63,4, maks 81,5 ms |
| 3 | MSMF | off | 640x480 30 | 180 | düşen | 20/20 | 73.7 | 74.0 | 54.8 | 111.7 | 12.7 | 32-68 | -0.9 / -6.7 | OK | |
| 4 | DSHOW | - | 1280x720 30 | 180 | yükselen | 20/20 | 74.3 | 74.2 | 55.5 | 87.9 | 9.7 | 31-72 | -1.4 / -10.9 | OK | kamera 29,44 fps; beyaz kayması %10'u geçti (araç uyarısı) |
| 4 | DSHOW | - | 1280x720 30 | 180 | düşen | 20/20 | 68.8 | 63.2 | 53.3 | 90.9 | 11.8 | 31-72 | -1.4 / -10.9 | OK | |

### Kamera: cam-to-screen gecikmesi — counter modu (`tools/cam_latency.py` + telefon fotoğrafı)

Flash modu için çapraz kontrol (3–5 fotoğraf). Gecikme = canlı sayaç − kamera karesindeki sayaç. Çizim döngüsü sütunları aracın çıkışta yazdığı "Draw loop" satırından.

| # | Backend | Çözünürlük / fps | Ekran Hz | Örnek sayısı | Ortalama (ms) | Min (ms) | Maks (ms) | Çizim döngüsü ort. (ms) | Çizim döngüsü p95 (ms) | Not |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 | DSHOW | 640x480 30 | 180 | 10 (5 fotoğraf × 2 tur) | 67.0 | 56 | 88 | 3.42 | 3.97 | Kamera 26,90 fps (ortalama aralık 37,2 ms); çizim döngüsünde bir kez 1308 ms takılma (maks 1308,19 ms). faz0.md 3.4'teki "~30 fps değilse geçersiz" kuralına göre sınırda. |
| | MSMF | | | | | | | | | |

Çalıştırma 5'in değerleri (Emir, telefon fotoğrafı). Her fotoğrafta iç içe ikinci bir sayaç da göründüğü için iki tur çıktı. Son hane bulanık; iki değerin ortası alındı (±3–4 ms).
- 1. tur (canlı − kameradaki): 72, 88, 62, 60, 78 ms (ortalama 72,0)
- 2. tur (kameradaki − iç içe): 66, 64, 56, 62, 62 ms (ortalama 62,0)

### Kamera — gecikme bulguları (Oturum 3, 2026-10-19, Emir)

1. Çalıştırma 1 (DSHOW 640×480 flash) geçersiz: kamera 20,34 fps'te çalıştı (koyu sahne). Yükselen 76,9 / düşen 107,4 ms; bu asimetri 30 fps'te kayboldu.
2. Çalıştırma 2 (DSHOW 640×480, beyaz arka plan): kamera 29,93 fps; yükselen 70,4 (p50 70,7, maks 85,5) / düşen 68,3 (p50 67,5, maks 87,1), ortalama 69,4 ms; kayma −1,0 / −7,8.
3. Çalıştırma 3 (MSMF HW off 640×480): 30,03 fps; yükselen 72,7 (maks 111,8) / düşen 73,7 (maks 111,7), ortalama 73,2 ms; kamera aralığı p95 63, maks 81 ms.
4. Çalıştırma 4 (DSHOW 1280×720): 29,44 fps; yükselen 74,3 / düşen 68,8; beyaz kayması −10,9 (uyarı). Kayma iki kenarı ters yönde kaydırdığı için ortalama (71,6 ms) kullanılabilir.
5. Çalıştırma 5 (counter, telefon fotoğrafı): 10 ölçümün ortalaması ≈ 67 ms. Flash yöntemiyle (69,4 ms) uyuşuyor; flash modu doğrulandı. Ana sonuç flash modunun 69,4 ms'si; counter ölçümü onu destekleyen ama sınırda bir veri olarak kalır (kamera 26,90 fps, bir kez 1308 ms takılma). Olası sebepler:
   - 1308 ms takılma: pencerenin monitöre sürüklendiği an (Windows taşıma sırasında pencerenin çizim döngüsünü durdurur). Fotoğraflar sonra çekildi.
   - 26,9 fps: counter modunda soldaki büyük alan hep siyah; sahneyi karartıp kamerayı zaman zaman 20 fps'e düşürmüş olabilir (sahne parlaklığı bulgusu).

Özet: kamera + ekran ≈ 69 ms (DSHOW 640×480, 180 Hz monitör). DSHOW ile MSMF ortalamada yakın (69 / 73 ms), ama MSMF'nin en kötü durumu ~25 ms daha uzun (112 / 87 ms); bu kopya kare bulgusuyla uyumlu. 720p'nin gecikme maliyeti ~2 ms, belirsizlik içinde. Backend kararı Faz 0 özetinde verilecek; eğilim DSHOW. (2026-10-19: DSHOW seçildi, [kararlar.md](kararlar.md).)

### Ses: WASAPI (`tools/audio_probe.py`)

Satırları araç yazdırır. `stream.latency` yalnız çıkış stream'inin bildirdiği gecikme. Loopback: çapraz korelasyonla bulunan gidiş-dönüş (çıkış + giriş) gecikmesi, güvenilir tıkların ortalaması (min–maks); çıkış gecikmesi için üst sınır. Güvenilirlik: güvenilir tık sayısı / toplam ve en düşük tepe/gürültü oranı (18 dB altı güvenilmez sayılır). Loopback yöntemi "Ölçüm koşulları" tablosunda.

Oturum 3 (2026-10-19): çıkış [15] Realtek hoparlör, giriş [18] Intel SST mikrofon dizisi, ses seviyesi ~50, fan sesi var. "Not" sütunundaki "duplex" değerleri loopback stream'inin bildirdiği giriş / çıkış gecikmesi (`ses.txt`'deki `[loopback]` satırı). Loopback'te underflow ve overflow her satırda 0.

| Mod | Örnekleme hızı | Blok | `stream.latency` (ms) | Underflow / süre | Loopback gidiş-dönüş (ms) | Güvenilirlik | Not |
|---|---|---|---|---|---|---|---|
| shared | 48000 | 128 | 22.00 | 0 / 10 s | 52.29 (52.29-52.29) | 10/10, min 38.6 dB | duplex 22,00 / 24,67 ms |
| shared | 48000 | 256 | 22.00 | 0 / 10 s | 58.18 (58.17-58.19) | 10/10, min 38.4 dB | duplex 22,00 / 27,33 ms |
| shared | 48000 | 512 | 22.00 | 0 / 10 s | 61.29 (61.29-61.29) | 10/10, min 38.4 dB | duplex 22,00 / 32,67 ms |
| exclusive | 48000 | 128 | 5.67 | 0 / 10 s | 130.00 (129.00-130.98) | 10/10, min 38.4 dB | duplex 21,33 / 24,00 ms; 6. tıktan itibaren +1,96 ms sıçrama |
| exclusive | 48000 | 256 | 8.33 | 0 / 10 s | 134.04 (132.67-134.62) | 10/10, min 38.3 dB | duplex 21,33 / 26,67 ms; 4. tıktan itibaren +1,95 ms sıçrama |
| exclusive | 48000 | 512 | 13.67 | 0 / 10 s | 140.18 (138.42-140.38) | 10/10, min 38.2 dB | duplex 21,33 / 32,00 ms; 2. tıktan itibaren +1,96 ms sıçrama |

### Ses — bulgular (Oturum 3, 2026-10-19, Emir)

- Shared: bildirilen giriş+çıkış (46,7 / 49,3 / 54,7 ms) ile ölçülen gidiş-dönüş (52,3 / 58,2 / 61,3 ms) arasında 5,6 / 8,9 / 6,6 ms fark var (hava + dönüştürücüler). Tutarlı. Yalnız-çıkış testinde `stream.latency` her blokta 22,0 ms.
- Exclusive: yalnız-çıkış `stream.latency` 5,7 / 8,3 / 13,7 ms, ama duplex gidiş-dönüş 130 / 134 / 140 ms (shared'dan 76–79 ms yavaş). Ayrıca tıklar test ortasında ~2 ms sıçradı (iki ayrı cihazın saat hizalaması). ~~Hipotez: ek gecikme giriş tarafından geliyor (Intel SST exclusive yolu ya da PortAudio'nun iki exclusive cihazı eşzamanlamak için eklediği tampon).~~ **Yanlışlandı** (`--test inout`, aşağıda): giriş exclusive yalnız +0,9 / +1,8 ms ekliyor; ek gecikme duplex stream'in exclusive çıkış yolundan geliyor.
- Underflow hiçbir kombinasyonda yok (callback yalnız sessizlik üretiyordu).
- Uygulama mikrofon kullanmıyor; bize yalnızca **çıkış** gecikmesi lazım. Gidiş-dönüş, mikrofonun gecikmesini de içerdiği için exclusive çıkışın avantajını gizliyor olabilir. Bu yüzden giriş ve çıkış modu ayrı ölçüldü (aşağıda, `--test inout`).
- Şarj sırasında fan sesi vardı. Etkisi yok: tüm tıklarda peak/noise 38–39 dB, std 0–1 ms.
- Örnekleme hızı 48000 Hz olarak kesinleşti (karar 9, [kararlar.md](kararlar.md)).

Ham veride (Claude, 2026-10-19; yorum değil): exclusive duplex stream'i giriş için 21,33 ms (1024 kare), çıkış için 21,33 ms + blok bildiriyor; aynı blokların yalnız-çıkış exclusive stream'i 5,67 / 8,33 / 13,67 ms. Shared duplex'te çıkış = giriş + blok = yalnız-çıkış (22,00) + blok. Yani exclusive'de duplex stream'in çıkış tamponu yalnız-çıkış stream'ininkiyle aynı değil (fark bir bloktan çok büyük); `--test inout` iki değeri ve farklarını yan yana yazar. `--test inout`'ta (çıkış exclusive, giriş shared) duplex çıkışı 34,67 / 37,33 ms bildirdi, yalnız-çıkış 5,67 / 8,33 ms: fark iki blokta da +29,00 ms. Bu kombinasyonun gidiş-dönüşü (137,23 / 140,01 ms), yukarıdaki iki taraf exclusive duplex'ten (130,00 / 134,04 ms) 6–7 ms uzun.

### Ses: giriş ve çıkış modu ayrı (`tools/audio_probe.py --test inout`)

Satırları araç yazdırır. Gidiş-dönüş: güvenilir tıkların ortalaması (min–maks). "Duplex bildirilen": loopback stream'inin `stream.latency` değeri (giriş / çıkış). "Yalnız-çıkış": aynı çıkış modu ve blokta ayrı açılan çıkış stream'inin `stream.latency` değeri; duplex'in bildirdiği çıkış bundan bir bloktan fazla farklıysa duplex stream yalnız-çıkış yolunu kullanmıyor demektir ([faz0.md](faz0.md) 4.5).

| Çıkış modu | Giriş modu | Örnekleme hızı | Blok | Gidiş-dönüş (ms) | Duplex bildirilen giriş / çıkış (ms) | Yalnız-çıkış `stream.latency` (ms) | Güvenilirlik | Not |
|---|---|---|---|---|---|---|---|---|
| shared | shared | 48000 | 128 | 55.64 (55.62-55.65) | 22.00 / 24.67 | 22.00 | 10/10, min 36.8 dB | |
| exclusive | shared | 48000 | 128 | 137.23 (136.17-138.12) | 22.00 / 34.67 | 5.67 | 10/10, min 37.2 dB | NOTE çıktı (duplex çıkış − yalnız-çıkış = +29,00 ms). Duplex yolu, uygulama yolunu temsil etmez. 2. ve 9. tıkta ~+1 ms sıçrama. |
| shared | exclusive | 48000 | 128 | 56.55 (55.15-57.15) | 21.33 / 24.67 | 22.00 | 10/10, min 37.6 dB | 4. tıktan itibaren +2,00 ms sıçrama |
| shared | shared | 48000 | 256 | 56.98 (56.98-56.98) | 22.00 / 27.33 | 22.00 | 10/10, min 37.2 dB | |
| exclusive | shared | 48000 | 256 | 140.01 (138.83-140.79) | 22.00 / 37.33 | 8.33 | 10/10, min 37.4 dB | NOTE çıktı (+29,00 ms). Duplex yolu, uygulama yolunu temsil etmez. 5. tıktan itibaren +1,96 ms sıçrama. |
| shared | exclusive | 48000 | 256 | 58.82 (58.81-58.83) | 21.33 / 27.33 | 22.00 | 10/10, min 37.1 dB | |

Farklar (ms; ± iki çalıştırmanın std'lerinin karesel toplamı). Exclusive çıkış kazancı = RT(çıkış sh, giriş sh) − RT(çıkış ex, giriş sh): pozitifse exclusive çıkış daha hızlı. Exclusive giriş farkı = RT(çıkış sh, giriş ex) − RT(çıkış sh, giriş sh): pozitifse exclusive giriş daha yavaş.

| Blok | Exclusive çıkış kazancı (ms) | Exclusive giriş farkı (ms) | Not |
|---|---|---|---|
| 128 | -81.59 +- 0.53 | +0.90 +- 0.92 | Kazanç duplex yolunun; uygulama yolunu temsil etmez. |
| 256 | -83.03 +- 0.96 | +1.84 +- 0.01 | Kazanç duplex yolunun; uygulama yolunu temsil etmez. |

### Ses — giriş/çıkış ayrı bulguları (2026-10-19, Emir)

- Giriş exclusive yalnız +0,9 / +1,8 ms ekliyor (blok 128 / 256). "130 ms giriş tarafından geliyor" hipotezi yanlıştı.
- Çıkış exclusive (duplex içinde) +81,6 / +83,0 ms ekliyor ve NOTE çıktı: duplex çıkış 34,67 ms, yalnız-çıkış 5,67 ms (blok 128). Duplex, uygulamanın kullanacağı tek başına exclusive çıkış yolunu ölçmüyor. (çıkış ex, giriş sh) satırları "duplex yolu, uygulama yolunu temsil etmez" notuyla kaydedildi.
- Tekrarlanabilirlik: aynı (sh, sh) ayarı Oturum 3'ün ilk ses ölçümünde 52,29 / 58,18 ms, şimdi 55,64 / 56,98 ms (blok 128 / 256). Ölçüm içi std ~0, ölçümler arası ~±3 ms.
- Sonraki ölçüm: ayrı giriş ve çıkış stream'i (aşağıda, `--test split`).

### Ses: Oturum 3 — ayrı stream (`tools/audio_probe.py --test split`)

Giriş [18] üzerinde shared InputStream (her çalıştırmada aynı), çıkış [15] üzerinde ayrı OutputStream (shared veya exclusive). Gidiş-dönüş, callback girişlerindeki `time.perf_counter()` ve kare indeksleriyle ölçülür; PortAudio'nun tahminleri hesaba girmez, yalnız yan yana yazılır. Mutlak değer yöntemin kendi ofsetini içerir; asıl sonuç fark. Yöntem: [faz0.md](faz0.md) 4.6.

Çalıştırmalar (sıra sh, ex, sh, ex, sh, ex). "stream.latency / PortAudio": stream'in bildirdiği gecikme / time_info'daki DAC (çıkış) veya ADC (giriş) zamanından PortAudio'nun tahmini; ikisi de hesaba girmez.

2026-10-19, `data\faz0\ses3.txt`. "Not" sütunu aracın çıktısından: çıkışın girişe göre saat farkı (ppm) ve callback girişlerinin zaman doğrusundan sapması (jitter, std / maks, ms).

| Blok | # | Çıkış modu | Gidiş-dönüş ort. (min–maks) (ms) | Std (ms) | Güvenilirlik | Underflow / overflow | Çıkış stream.latency / PortAudio (ms) | Giriş stream.latency / PortAudio (ms) | Not |
|---|---|---|---|---|---|---|---|---|---|
| 128 | 1 | shared | 68.31 (68.16-68.49) | 0.10 | 10/10, min 39.2 dB | 0 / 0 | 22.00 / 14.67 | 22.00 / -12.67 | saat +2 ppm; jitter çıkış 2,95 / 11,55, giriş 2,96 / 10,54 |
| 128 | 2 | exclusive | 132.96 (132.86-133.06) | 0.06 | 10/10, min 38.9 dB | 0 / 0 | 5.67 / 8.33 | 22.00 / -12.67 | saat +474 ppm; jitter çıkış 1,72 / 6,94, giriş 5,82 / 29,56 |
| 128 | 3 | shared | 68.03 (67.96-68.08) | 0.04 | 10/10, min 38.9 dB | 0 / 0 | 22.00 / 14.67 | 22.00 / -12.67 | saat −7 ppm; jitter çıkış 2,93 / 10,74, giriş 2,94 / 8,19 |
| 128 | 4 | exclusive | 132.78 (132.73-132.87) | 0.04 | 10/10, min 39.0 dB | 0 / 0 | 5.67 / 8.33 | 22.00 / -12.67 | saat +497 ppm; jitter çıkış 1,72 / 6,40, giriş 5,86 / 29,39 |
| 128 | 5 | shared | 68.25 (68.11-68.41) | 0.09 | 10/10, min 38.7 dB | 0 / 0 | 22.00 / 14.67 | 22.00 / -12.67 | saat −21 ppm; jitter çıkış 2,93 / 8,67, giriş 2,98 / 10,08 |
| 128 | 6 | exclusive | 132.31 (132.15-132.47) | 0.10 | 10/10, min 38.8 dB | 0 / 0 | 5.67 / 8.33 | 22.00 / -12.67 | saat +640 ppm; jitter çıkış 1,71 / 6,25, giriş 7,01 / 36,00 |
| 256 | 1 | shared | 66.48 (66.26-66.65) | 0.11 | 10/10, min 38.9 dB | 0 / 0 | 22.00 / 12.00 | 22.00 / -10.00 | saat −3 ppm; jitter çıkış 3,23 / 9,33, giriş 2,95 / 7,65 |
| 256 | 2 | exclusive | 137.38 (137.31-137.46) | 0.04 | 10/10, min 38.9 dB | 0 / 0 | 8.33 / 12.33 | 22.00 / -10.00 | saat +639 ppm; jitter çıkış 2,48 / 7,66, giriş 7,22 / 37,12 |
| 256 | 3 | shared | 66.06 (65.97-66.16) | 0.06 | 10/10, min 38.9 dB | 0 / 0 | 22.00 / 12.00 | 22.00 / -10.00 | saat −18 ppm; jitter çıkış 3,27 / 7,87, giriş 2,95 / 6,58 |
| 256 | 4 | exclusive | 136.47 (136.33-136.67) | 0.12 | 10/10, min 38.6 dB | 0 / 0 | 8.33 / 12.33 | 22.00 / -10.00 | saat +505 ppm; jitter çıkış 2,48 / 8,05, giriş 6,10 / 31,80 |
| 256 | 5 | shared | 65.20 (65.01-65.32) | 0.10 | 10/10, min 38.9 dB | 0 / 0 | 22.00 / 12.00 | 22.00 / -10.00 | saat +4 ppm; jitter çıkış 3,32 / 9,19, giriş 2,97 / 9,06 |
| 256 | 6 | exclusive | 136.32 (136.21-136.45) | 0.06 | 10/10, min 38.6 dB | 0 / 0 | 8.33 / 12.33 | 22.00 / -10.00 | saat +544 ppm; jitter çıkış 2,48 / 6,69, giriş 6,25 / 38,88 |

Blok başına. Mod: çalıştırma ortalamalarının ortalaması ± çalıştırmalar arası std (n). Kazanç ± standart hata: √(s_sh²/n_sh + s_ex²/n_ex). Yöntem ofseti = ayrı stream RT(çıkış sh) − aynı oturumdaki duplex (sh, sh) RT.

| Blok | RT çıkış shared (ms) | RT çıkış exclusive (ms) | Exclusive çıkış kazancı RT(sh) − RT(ex) (ms) | Duplex (sh, sh) RT (ms) | Yöntem ofseti (ms) | Not |
|---|---|---|---|---|---|---|
| 128 | 68.20 +- 0.15 (n 3) | 132.69 +- 0.33 (n 3) | -64.49 +- 0.21 | 61.44 | +6.76 | Duplex kontrolünün kendi std'si 3,00 ms |
| 256 | 65.91 +- 0.65 (n 3) | 136.72 +- 0.57 (n 3) | -70.81 +- 0.50 | 62.92 | +3.00 | Duplex kontrolünün kendi std'si 4,00 ms |

### Ses — ayrı stream bulguları (Oturum 3, 2026-10-19, Emir)

Sonuç: exclusive çıkış bu donanımda daha **yavaş**.

- Gidiş-dönüş (giriş hep shared): blok 128 → shared 68,20 ± 0,15 / exclusive 132,69 ± 0,33 ms; blok 256 → shared 65,91 ± 0,65 / exclusive 136,72 ± 0,57 ms.
- Exclusive "kazancı" −64,5 ± 0,2 / −70,8 ± 0,5 ms. Çalıştırmalar arası sapma ≤1 ms (std 0,15–0,65 ms; çalıştırma ortalamalarının aralığı en çok 1,28 ms, blok 256 shared); sonuç sağlam. Duplex'teki +82 ms ile aynı yönde.
- PortAudio'nun exclusive için bildirdiği 5,67 / 8,33 ms gerçek callback→hoparlör yolunu yansıtmıyor. Exclusive çıkış saati mikrofona göre ~500 ppm farklı (474–640 ppm; shared'da ~0, −21…+4 ppm); sürücü bu modda ses motorunu atlayıp kendi, daha uzun tamponlu yolunu kullanıyor gibi.
- Shared'da blok 128 ile 256 farkı (~2 ms) ölçümler arası ±3 ms değişkenliğin içinde. Yöntem ofseti (split − duplex) +6,8 / +3,0 ms.

Ham veride (Claude, 2026-10-19; yorum değil):
- Çıkış exclusive iken giriş callback'lerinin jitter'ı büyüyor: std 5,8–7,2 ms, maks 29–39 ms. Çıkış shared iken std 2,9–3,0 ms, maks 6,6–10,5 ms.
- Duplex kontrol ölçümlerinin çalıştırma içi std'si 3,00 / 4,00 ms; önceki duplex (sh, sh) ölçümlerinde 0,00–0,01 ms idi. Yöntem ofseti bu belirsizliği taşıyor. Araç duplex kontrolünde tık tık değerleri yazmadığı için sebebi ham çıktıdan görülmüyor.
- PortAudio'nun giriş tahmini (current − ADC zamanı) negatif: −12,67 / −10,00 ms. time_info'daki ADC zamanı bu sürücüde anlamlı bir gecikme vermiyor; hesaba girmediği için sonucu etkilemiyor.

### LatencyMon (çıtırtı görülürse)

| Tarih | Süre | Sonuç (yeşil/kırmızı) | En yüksek DPC/ISR sürücüsü ve süresi |
|---|---|---|---|
| | | | |

### Faz 0 özeti

Emir, 2026-10-19. Kararlar: [kararlar.md](kararlar.md) "2026-10-19 — Faz 0 oturum 3 ve kapanış kararları".

- **Ne ölçüldü:** kameranın modları, fps'i ve kare aralıkları (DSHOW / MSMF, MSMF HW dönüşümleri açık / kapalı, 640×480 / 1280×720, düşük ışık telafisi, oda ışığı ve sahne parlaklığı; oturum 1–3); cam-to-screen gecikmesi (flash modu, counter + telefon fotoğrafıyla çapraz kontrol; oturum 3); WASAPI ses yolu (shared / exclusive, blok 128 / 256 / 512: `stream.latency`, underflow, duplex loopback; giriş ve çıkış modu ayrı; ayrı giriş ve çıkış stream'i; oturum 3). LatencyMon gerekmedi: hiçbir ölçümde underflow yok.
- **Sonuç — gecikme bütçesi:**
  - Kamera ~60 ms (ölçülen kamera + ekran 69 ms, 180 Hz monitörde ekran ~5–10 ms)
  - MediaPipe ~10 ms (tahmin; Faz 2)
  - Filtre + glide ~15 ms (tasarım)
  - Ses çıkışı shared ~25–30 ms (bildirilen 22 ms + birkaç ms; shared'da bildirilen ile ölçülen tutarlı)
  - Toplam ~110 ms. En büyük kalem kamera.
- **Kesinleşen değerler:** blok boyutu = 256 (karar 8), örnekleme hızı = 48000 Hz (karar 9), WASAPI modu = shared, kamera backend'i = DSHOW, çözünürlük = 640×480 ile başlanır (720p Faz 2'de karşılaştırılır).
- **Sıradaki adım:** Faz 1 — ses motoru.

---

## Faz 1 — Ses motoru

Faz 1 tamamlandı (Emir, 2026-10-25; [kararlar.md](kararlar.md) "Faz 1-C kabulü"). Seçilen τ: glide 15 / attack 10 / release 40 ms (ön seçim, Faz 1-C Oturum 2; kesin değer Faz 4'te). Kabul ölçümü: Faz 1-C Oturum 3.

### Faz 1 B — ses motoru, arayüzsüz (`tools/engine_probe.py`, Emir, 2026-10-19)

Koşullar: aracın ayarları (WASAPI shared, 48000 Hz, blok 256, `latency='low'`); cihaz, seviye ve yük ayrıntısı `engine.txt`'de. Her çalıştırma 10 dk; nominal callback sayısı 600 s × 187,5 = 112 500. Kayıt: `data\faz1\engine.txt`, `reanalyze.txt` ve `engine_*.npz/.json`. Rehber: [faz1.md](faz1.md).

Kayıp blok aracın kendi sayımı, iki yöntemle. **Eski** (uç nokta; `--reanalyze`, `data\faz1\reanalyze.txt`, 2026-10-19): ilk callback'ten 1 s sonrasından son callback'e geçen süreye göre beklenen − gerçekleşen callback. **Taban** (2026-10-25'ten beri esas; `data\faz1\reanalyze2.txt`): son 1 s'nin tabanı − çapadan sonraki 1 s'nin tabanı ([plan-faz0-faz1.md](plan-faz0-faz1.md) 3.11). Ölçüt: kayıp blok ≤ 3 ([kararlar.md](kararlar.md) "PR #4 incelemesi"). Olay: açığın kalıcı olarak ≥ 0,9 blok arttığı an (tanı; "ne zaman" sorusu için). "Ne kadar" için kayıp blok esas.

| Senaryo | switchinterval | Callback (nominal 112 500) | Kayıp blok (eski) | Kayıp blok (taban) | Olay | Olay toplamı (blok) | > 20 ms aralık | Aralık max | Süre max | Underflow bayrağı | Kulak | Ölçüt (≤ 3 blok) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| idle | 5 ms | 112 563 | 0,5 | 0,4 | 0 | 0 | 0 | 17,8 ms | 1,2 ms | 0 | temiz | PASS |
| cpu | 5 ms | 112 564 | −0,9 | −0,0 | 0 | 0 | 0 | 18,5 ms | 1,4 ms | 0 | temiz | PASS |
| gil | 5 ms | 108 622 | 3946,6 (~21 s ses) | 3933,3 (~21 s ses) | 440 | 3906,0 | 437 | 42,6 ms | 21,5 ms | 0 | belirgin tekleme | **FAIL** |
| gil | 1 ms | 112 559 | 5,7 (~31 ms ses) | 7,1 (~38 ms ses) | 2 | 3,4 | 2 | 27,7 ms | 5,3 ms | 0 | tekleme yok | **FAIL** (bilinen risk olarak kabul) |
| gil | 0,5 ms | 112 451 | 113,3 | 115,0 | 34 | 91,8 | 67 | 50,9 ms | 42,8 ms | 0 | hafif tekleme | **FAIL** |

- **İki sütun:** eski sayım (uç nokta, 2026-10-19) ve taban yöntemi (Emir'in 2026-10-25 `--reanalyze`'ı). Eski değerler silinmedi. Ölçüt sonuçları ve B'nin kabulü değişmedi (Emir, 2026-10-25). Yeniden analizin tamamı ve H1–H4 sonucu: Faz 1 C altında "Taban yöntemiyle yeniden analiz".
- **Saat farkı ihmal edilebilir:** idle 5 ppm, cpu −8 ppm (10 dk'da 1 bloktan az). ±1 blok ölçüm gürültüsü: callback'ler patlamalar halinde geldiği için uç noktaların zamanı oynuyor (Emir; eski sayım için. Taban yöntemiyle olaysız çalıştırmalar −0,0 … +0,4).
- **gil 1 ms:** 5,7 blok (taban yöntemiyle 7,1) gürültünün üstünde, yani gerçek kayıp. İki olay: t = 8,02 s'de 1,9 blok, t = 68,50 s'de 1,5 blok; 2 olay = 2 adet > 20 ms aralık. Kulakla fark edilmedi.
- **Olaylar:** idle/cpu'da yanlış alarm yok; olay eşiği 0,9 blok onaylandı (Emir).
- **Olay toplamı kayıp bloktan az:** 5 ms'de %1 (−40,6 blok), 1 ms'de −2,3 blok, 0,5 ms'de −21,5 blok (%19). Hipotez (Emir): 0,9 bloğun altında küçük kayıplar var. 0,5 ms'de 67 uzun aralığın 34'ü olay oldu; kalan 33 aralığa 21,5 blok düşüyor, aralık başına ~0,65 blok. 1 ms'deki fark uç nokta gürültüsüyle (±1–2 blok) de açıklanabilir.
  - Taban yöntemiyle farklar (hesap): 5 ms'de −27,3 blok (%0,7), 1 ms'de −3,7, 0,5 ms'de −23,2 (%20). Kayıpsız çalıştırmalarda taban yöntemi −0,0 … +0,4 verdiği için 1 ms'deki 3,7 blokluk fark gürültüyle açıklanmıyor; kaynağı açık. Küçük yükselme listesi de açıklamadı (yeniden analiz bölümü).
- **10 ms periyot hipotezi desteklenmedi.** Hipotez: kayıplar WASAPI'nin 480 örneklik (10 ms = 1,875 blok) periyotlarıyla gelir. Olay boyutları (1,0 / 1,3 / 1,5 / 1,7 / 2,5 …) 1,875'in katlarına oturmuyor.
- **Underflow bayrağı** beş çalıştırmada da 0 ve araç ilk sürümde beşine de "PASS" dedi. PortAudio'nun WASAPI sürücüsü bu kayıplarda `output_underflow` bayrağını kaldırmıyor: WASAPI'de güvenilmez. Kayıp blok sayısı kulakla birebir uyuştu.
- **switchinterval:** 0,5 ms, 1 ms'den kötü; GIL çok sık el değiştiriyor ve callback'in kendisi de bölünüyor (süre max 42,8 ms).
- **Sonuç (B'nin kabulü):** idle ve cpu zorunlu ölçütü geçti; gil 1 ms bilinen risk olarak kabul edildi (gil hiç beklemeyen saf Python döngüsü, büyük ihtimalle gerçek uygulamadan ağır bir üst sınır; varsayım, ölçülecek). `AudioEngine.start()` switchinterval'i 1 ms yapıyor. Faz 1-C / Faz 3'te kayıp blok > 3 ya da duyulur tekleme olursa ses motoru ayrı sürece taşınacak ([plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6).

### Faz 1 C — fareyle çalınan theremin (`tools/mouse_theremin.py`)

Rehber: [faz1.md](faz1.md) Bölüm 5. Üç oturum (2026-10-20 ve 2026-10-25); Faz 1-C Oturum 3'ten sonra kabul edildi. Oturum 1–2 tablolarında iki kayıp blok sütunu var: eski sayım (uç nokta) ve taban yöntemi (2026-10-25, "Taban yöntemiyle yeniden analiz"). Oturum 3'ten itibaren rapor taban yöntemiyle.

#### Faz 1-C Oturum 1 — işlevsel kontroller (T1–T8, Emir, 2026-10-20)

Koşullar: laptop hoparlörü, Windows ses düzeyi %30, ekran ölçekleme %125. Çalışma alanı 1536×864 → pencere 1280×640 otomatik seçildi, ekrana sığdı. Aracın varsayılanları: simülasyon kapalı, glide 15, attack 10, release 40 ms. Dört çalıştırma, toplam ~7,4 dk.

| Süre | Dosya | Kayıp blok (eski) | Kayıp blok (taban) | Olay | > 20 ms aralık | Aralık max | Süre max | UI aralık max | UI donması (> 100 ms) | İmleç ofseti medyanı (fare olayı) | Ölçüt (≤ 3 blok) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 155,7 s | 013644 | −1,6 | 0,1 | 0 | 0 | 16,7 ms | 2,2 ms | 28 ms | 0 | +0,0, +0,0 px (7256) | PASS |
| 227,9 s | 014233 (*) | −1,3 | 0,1 | 0 | 0 | 17,0 ms | 1,7 ms | 33 ms | 0 | +0,0, +0,0 px (4910) | PASS |
| 15,3 s | 014704 | −1,7 | 0,1 | 0 | 0 | 15,4 ms | 0,3 ms | 25 ms | 0 | +0,0, +0,0 px (318) | PASS |
| 44,8 s | 014755 | −0,4 | −0,0 | 0 | 0 | 15,8 ms | 2,4 ms | 27 ms | 0 | +0,0, +0,0 px (1007) | PASS |

UI aralığı p50 ~16,6 ms (~60 fps). `stop: release reached the floor = True` dört çalıştırmada da.

(*) Dosya eşlemesi (Claude'un çıkarımı, Emir'in 015925 notuyla doğrulandı, 2026-10-25). Yeniden analizde Oturum 1'in beş dosyası var (`engine_mouse_…-013644`, `014233`, `014704`, `014755`, `015925`), tabloda dört çalıştırma. Eski değerler 155,7 s, 15,3 s ve 44,8 s'yi tek anlamlı eşliyor; −1,3 iki dosyada var (014233, 015925). Dosya adı çalıştırmanın başlangıç saati (`mouse_theremin.py`); 015925 01:59:25'te başlamış, Oturum 1 sonuç mesajı da 01:59'da (TSİ) gönderilmiş, yani 227,9 s'lik çalıştırma 014233. 015925 tabloda olmayan beşinci çalıştırma: eski −1,3, taban −0,0, olay 0.
- **015925 (Emir, 2026-10-25):** 20 Ekim 01:59'da, Oturum 1 sonuçları gönderildikten sonra açılmış ek çalıştırma; ne yapıldığı hatırlanmıyor, kulak testi sonucu yok. Yalnız sayısal sonuç kayıtlı: taban LOST −0,0, olay 0.

Kulak testleri (evet/hayır; sekizi de beklenen sonucu verdi):

| Test | Soru | Cevap |
|---|---|---|
| T1 | Pencere ekrana sığıyor mu? Artı ve daire imlecin ucunda mı? | evet; evet. İmleç ofseti medyanı ölçütü (≤ 2 px) 13 491 fare olayında 0,0 px ile doğrulandı. |
| T2 | Girişte tık? `q` ile çıkışta tık? | hayır; hayır |
| T3 | Ölü bölgede tam sessizlik? | evet |
| T4 | Glissandoda (simülasyon kapalı) basamak ya da pürüz? | hayır |
| T5 | Pencereden çıkışta yumuşak sönme? Tık? | evet; hayır |
| T6 | Kısa kayıpta (sağ tuş < 0,1 s) ses kesildi mi? | hayır |
| T7 | Başka yerde dönüşte kayan perde? | hayır (sağ tuş); hayır (pencere dışı) |
| T8 | Hızlı aç/kapada tık? | hayır |

- **Gözlem (Emir): kayıp blok dört çalıştırmada da negatif** (−0,4 … −1,7; ort. −1,25). B'de idle +0,5, cpu −0,9 idi. ±2'lik gürültü bandının içinde ama tek yönlü; gerçek bir kaymaysa ≤ 3 eşiğini fiilen ~4'e çıkarır. Oturum 3'ün 10 dk ölçümünde olay sütunuyla birlikte değerlendirilecek. Karar yok. → Sonuç (2026-10-25): kayma uç noktalardan geliyordu (H4, Oturum 2); taban yöntemiyle 0,1 / 0,1 / 0,1 / −0,0 ("Taban yöntemiyle yeniden analiz").
- **Hesap (ölçüm değil):** simetrik bir gürültüde dördünün de negatif çıkma olasılığı 1/16. Saat farkı açıklaması bu sayılarla uyuşmuyor: kayıp blok süreyle ölçeklenmiyor (15,3 s'de −1,7, 227,9 s'de −1,3); 15,3 s'de −1,7 blok ~600 ppm demek, B'de ölçülen saat farkı 5 ve −8 ppm. Kayma varsa uç noktalardan geliyor: kayıp blok = son callback'in nominal ızgaraya göre gecikmesi − çapa callback'inin (ilk callback + 1 s) gecikmesi + gerçek kayıp, blok cinsinden.
- **Hipotezler (Claude; 2026-10-25'te üçü de reddedildi, Emir):**
  - *H1, durdurmada kalan bloklar art arda (reddedildi):* `engine.stop()` release'ten sonra `stream.stop()` çağırıyor; PortAudio durdururken kalan tamponu birkaç callback'le hızla doldurursa son callback'ler erken gelir ve sayım negatife kayar. Büyüklük (1–2 blok) buna uyar. B de aynı yolla duruyor; idle +0,5 bununla çelişiyor ama tek örnek.
  - *H2, uçlarda farklı yük (reddedildi):* çapa callback'i UI ve kontrol thread'leri çalışırken gelir, son callback'ler ise onlar durduktan sonra (release sırasında GIL'i isteyen başka thread yok). B'de yük (cpu) durdurmadan sonra kalkıyor, yani B'de bu asimetri yok. Zayıf yanı büyüklük: switchinterval 1 ms iken GIL beklemesinin ortalama ~6,7 ms (1,25 blok) olması beklenmez.
  - *H3, `timeBeginPeriod(1)` (reddedildi):* yalnız fare aracı sistem zamanlayıcısını 1 ms'ye alıyor, `engine_probe` almıyor. PortAudio'nun WASAPI thread'inin uyanma düzenini, yani callback'lerin patlama düzenini değiştirebilir.
  - *Ayırt etme, kayıtlı `.npz` ile (yeni ölçüm gerekmez):* `t_enter_s`'ten açık dizisi a[k] = (t[k] − t[çapa])/5,333 ms − (k − çapa). a'nın 0'dan kayıp blok değerine nerede indiğine bakılır. Çapadan hemen sonra inip sabit kalıyorsa çapa geç gelmiş (başlangıç etkisi). Son UI tikinde (`ui_t_s`'nin sonu, release başlangıcı) iniyorsa H2. Yalnız son birkaç callback'te, release bittikten sonra iniyorsa H1. Doğrusal eğimse saat farkı. H3 için C ve B idle `.npz`'lerinde aralık dağılımı karşılaştırılır.

#### Faz 1-C Oturum 2 — τ seçimi (T9–T15, Emir, 2026-10-20)

Koşullar: hoparlör, Windows ses düzeyi %20. Ana çalıştırma `engine_mouse_20261020-151228` (1494 s); kısa ön çalıştırma `engine_mouse_20261020-150622`: olay 0, kayıp blok eski −1,6, taban −0,0 ("Taban yöntemiyle yeniden analiz").

Kulak testleri (evet/hayır, Emir'in sözleriyle):

| Test | Soru | Cevap |
|---|---|---|
| T9 | Sabit notada titreme? Glissandoda basamak? | evet (biraz); hayır |
| T10 | 5 ms'de pürüz/vızıltı? 15 ms'de? | evet (çok az); hayır (neredeyse yok). 15 ile 50 arasında anlaşılmayacak kadar az fark. |
| T11 | Vibrato derinliği 10 ile 30'da farklı mı? | evet (çok az); algı: dalgalanma sayısı farklı gibi (8'e 10) |
| T12 | Tam senaryoda tık, kesilme, kayma? | hayır (5 tur) |
| T13 | A/B glide 15 / 10 ms: fark? | evet (çok az): "2. çalan (B = 10) daha pürüzsüz gibi". τ karşılaştırmasında: 5'te belirgin, 10'da çok az, 15'te yok, üstünde fark yok. |
| T13 | Kör ABX glide 15 vs 10 ms | **9/10, p = 0,0107 → ayırt ediliyor** (ölçüt ≥ 9/10) |
| T14 | Attack 5 / 10 / 20 ms'de tık? | hayır / hayır / hayır |
| T15 | Release 20'de tık? 80'de kuyruk fazla? | hayır; hayır ("hepsi tam dozunda") |

- **Ön seçim:** glide 15, attack 10, release 40 ms (varsayılanlar); karşılaştırmaya ve ABX'e dayanıyor, A/B cevabı da kayıtta ([kararlar.md](kararlar.md) "Faz 1-C Oturum 2 kararları"). Kesin değer Faz 4'te One Euro ile.

Kapanış özeti (`engine_mouse_20261020-151228`; taban sütunu 2026-10-25 yeniden analizinden):

| Süre | Kayıp blok (eski) | Kayıp blok (taban) | Olay | > 20 ms aralık | Aralık max | Süre max | UI donması (> 100 ms) | Ölçüt (≤ 3 blok) |
|---|---|---|---|---|---|---|---|---|
| 1494 s | 0,9 | 2,7 | 1: t = 1312,83 s, 2,2 blok (UI 764 ms donmuş) | 2 | 37,6 ms | 3,1 ms | 33, en uzunu 18,4 s | PASS (taban 2,7: sınıra yakın) |

- **UI donmaları:** 33 (Oturum 1'de 0). Muhtemel neden (Emir): odak için başlık çubuğuna tıklama ve pencereler arası geçiş. Başlık çubuğuna basılıyken Windows pencere döngüsünü durdurur, araç bunu "UI donması = el kaybı" sayar; [faz1.md](faz1.md) 5.2'ye "odak için pencerenin içine sol tıkla" notu eklendi.
- **Bulgu (Emir): eski LOST gerçek kaybı ~1,3 blok eksik sayıyor.** Olay toplamı 2,2 blok, LOST 0,9: fark −1,3. Oturum 1'deki kayıpsız ortalama −1,25'ti. Kayma gerçek görünüyor ve kayıpları gizliyor (eşik 3 fiilen ~4,3).
- **Hipotez H4 (Emir; 2026-10-25'te doğrulandı, aşağıda):** çapa "1 s'den sonraki ilk callback"; rastgele bir an çoğunlukla patlamalar arasındaki boşluğa düşer, sonraki ilk callback patlamanın ilki, yani kendi yerine göre geç. Son callback patlamanın sonuncusu, yani erken. Geç başlangıç + erken bitiş → beklenen blok az → LOST negatif; her uçta en fazla ~1 blok. (H1–H3: Oturum 1.)
- **Analiz değişikliği (2026-10-25):** LOST taban yöntemine geçti: son 1 s'nin tabanı − çapadan sonraki 1 s'nin tabanı ([kararlar.md](kararlar.md) "LOST taban yöntemi", [plan-faz0-faz1.md](plan-faz0-faz1.md) 3.11). Sentetik WASAPI modelinde (ölçüm değil, `engine_probe.py --bias-check`) kayıpsız 100 tohumda yeni yöntemin ortalaması +0,000 (sd 0,009), eskisinin −0,706 (sd 0,282). Rapor eski sayımı ve parçalarını (çapanın ve son callback'in tabandan yüksekliği) yanında yazar; `end of run` satırı H1–H4'ü ayırmak için. Eşik 3 değişmedi.
- **Yeni sayılar:** taban sütununda; bütün dosyalar aşağıda.

#### Taban yöntemiyle yeniden analiz (B + C, Emir, 2026-10-25)

Kaynak: `data\faz1\reanalyze2.txt` (`tools\engine_probe.py --reanalyze`, taban yöntemi; testler Windows'ta OK). B'nin 5 dosyası, Oturum 1'in 5 ve Oturum 2'nin 2 dosyası. Çapa b = çapa callback'inin ilk 1 s penceresinin tabanından yüksekliği, son a = son callback'in son 1 s penceresinin tabanından yüksekliği (blok); eski = taban + a − b.

| Çalıştırma | Kayıp blok (taban) | Kayıp blok (eski) | Çapa b | Son a | Olay (toplam, blok) |
|---|---|---|---|---|---|
| idle (B) | 0,4 | 0,5 | 1,70 | 1,84 | 0 |
| cpu (B) | −0,0 | −0,9 | 1,87 | 0,94 | 0 |
| gil 5 ms (B) | 3933,3 | 3946,6 | 1,99 | 15,20 | 440 (3906,0) |
| gil 1 ms (B) | 7,1 | 5,7 | 1,43 | 0,06 | 2 (3,4) |
| gil 0,5 ms (B) | 115,0 | 113,3 | 2,39 | 0,70 | 34 (91,8) |
| fare 013644 (O1, 155,7 s) | 0,1 | −1,6 | 2,36 | 0,62 | 0 |
| fare 014233 (O1, 227,9 s, *) | 0,1 | −1,3 | 2,37 | 1,05 | 0 |
| fare 014704 (O1, 15,3 s) | 0,1 | −1,7 | 2,26 | 0,49 | 0 |
| fare 014755 (O1, 44,8 s) | −0,0 | −0,4 | 1,62 | 1,24 | 0 |
| fare 015925 (O1, tabloda yok, *) | −0,0 | −1,3 | 1,86 | 0,52 | 0 |
| fare 150622 (O2, ön çalıştırma) | −0,0 | −1,6 | 2,45 | 0,87 | 0 |
| fare 151228 (O2, 1494 s) | 2,7 | 0,9 | 2,42 | 0,61 | 1 (2,2; UI 764 ms donmuş) |

(*) Oturum 1 tablosunun altındaki eşleme notu.

Değerlendirme (Emir):
- **Kayma giderildi:** olaysız 8 çalıştırmada taban yöntemiyle −0,0 … +0,4 blok (eski −1,7 … +0,5). **Taban yöntemi gerçek veride doğrulandı** ([kararlar.md](kararlar.md)).
- **H4 doğrulandı:** çapa her çalıştırmada tabanının 1,4–2,5 blok üstünde (ort. ~2,1); son callback 0,06–1,84 (ort. ~0,8; gil 5 ms'nin 15,20'si bu aralığın dışında). a − b ≈ −1,3 = eski sayımın ortalama kayması.
- **H1 ve H2 reddedildi:** `end of run` satırında kayıpsız çalıştırmalarda son 1 s'nin tabanı bir öncekinden −0,05 … +0,22 blok aşağıda; durdurmada erken callback yok.
- **H3 reddedildi:** `intervals < 1 ms` payı B idle/cpu'da ve fare aracında aynı (%46,5–46,8); `timeBeginPeriod(1)` patlama düzenini değiştirmiyor.
- **Sentetik model gerçeği eksik temsil ediyor:** `callback_model`'de çapa tabanının ~1,2 blok üstündeydi ([plan-faz0-faz1.md](plan-faz0-faz1.md) 3.11), gerçek kartta ~2,1; gerçek çapa daha geç. Modelin patlama düzeni gerçeği eksik temsil ediyor; `--bias-check` yöntemin mekaniğini sınar, gerçek gürültü bu tablodan.
  - Hesap (Claude, modelden, ölçüm değil; aynı 100 tohum): modelde `intervals < 1 ms` payı %46,7, yani gerçekle aynı; çapa b 1,16 (titreme 0–0,5 ms) / 1,37 (0–3 ms), son a 0,46 / 0,64. Model art arda gelen callback payını tutturuyor, çapanın geç kalmasını tutturmuyor; eksik olan patlama payı değil, patlamaların zamanlaması (çıkarım, ölçülmedi).
- **B kararları değişmiyor:** idle/cpu PASS; gil 5 / 1 / 0,5 ms FAIL (gil 1 ms artık 7,1 blok).
- **Oturum 2'nin uzun çalıştırması (1494 s):** 2,7 blok, PASS ama sınıra yakın; tek olay UI donmasıyla aynı anda. Oturum 3'ün 10 dk ölçümü bunu doğrudan sınayacak. → Oturum 3: 10 dk'da LOST −0,1, olay 0; 55 UI donması kayıp üretmedi (aşağıda).
- **Küçük yükselme listesi (0,3–0,9 blok):** gil 1 ms'de 25 adet, toplam 9,0 blok; ama LOST − olay toplamı yalnız 3,7 ve hiçbiri > 20 ms aralığın yanında değil. Liste gürültü içeriyor; kararlarda kullanılmaz, yalnız tanı olarak kalır.
- **Eşik:** 3 değişmedi. "Yeni yöntemin gürültüsü ölçülünce konuşulacak" denmişti ([kararlar.md](kararlar.md) "Faz 1-C Oturum 2 kararları"); gürültü artık ölçüldü, konu açık. → Oturum 3'ten sonra Emir: 3 kalıyor, Faz 3'te yeniden (aşağıda).

#### Faz 1-C Oturum 3 — sürükleme ve 10 dk gerçek yük (T16, Emir, 2026-10-25)

Koşullar: hoparlör, Windows ses düzeyi %30. Kayıp blok taban yöntemiyle.

| Çalıştırma | Dosya | Süre | Kayıp blok (taban) | Olay | > 20 ms aralık | Aralık max | Süre max | UI donması (> 100 ms) | İmleç ofseti medyanı (fare olayı) | Ölçüt (≤ 3 blok) |
|---|---|---|---|---|---|---|---|---|---|---|
| T16 sürükleme | `engine_mouse_20261025-171811` | 263 s | 0,0 | 0 | 0 | 17,0 ms | 2,3 ms | 21, en uzunu 30,4 s | – | PASS |
| 10 dk gerçek yük (faz1.md 5.6 protokolü) | `engine_mouse_20261025-172839` | 600,5 s | −0,1 | 0 | 0 | 16,0 ms | 2,1 ms | 34, en uzunu 9,4 s | +0,0, +0,0 px (9095) | PASS |

Kulak testleri ve protokol (evet/hayır, Emir'in sözleriyle):

| Test | Soru | Cevap |
|---|---|---|
| T16 | Otomatik çalmada sürüklerken tekleme? | hayır |
| T16 | Fareyle çalarken sürüklemede ses söndü mü? | evet (süreyi kulakla kestiremedim) |
| 10 dk | Tekleme duydun mu? | hayır |
| 10 dk | Dört gündelik iş yapıldı mı (sürükleme, tarayıcı, küçültme, Task Manager)? | evet |

- **UI donmaları sesi etkilemedi:** T16'da 21 (en uzunu 30,4 s), 10 dk'da 34 (en uzunu 9,4 s); ikisinde de kayıp yok.
- **Küçültme programı kapatmadı:** [faz1.md](faz1.md) 5.6'daki `WND_PROP_VISIBLE` riski gerçekleşmedi.
- **İşaretler (10 dk):** 95,3 / 126,7 / 237,2 / 281,6 / 328,2 / 349,0 / 542,3 s; planlanan 60 / 180 / 240 / 300 / 360 / 420 / 540 s ile örtüşmüyor. Kayıp olmadığı için olay–işaret eşlemesi gerekmedi.

Değerlendirme (Emir):
- **Faz 1-C ölçütü geçti;** ayrı ses süreci tetikleyicisi devreye girmedi. Tek süreç + switchinterval 1 ms kalıyor; tetikleyici Faz 3'te (MediaPipe yükü) yeniden sınanacak.
- **Oturum 2'deki tek kayıp (1312,8 s, 2,2 blok)** bir UI donmasıyla aynı andaydı; ama Oturum 3'te 55 donma (biri 30 s) hiç kayıp üretmedi. Donma tek başına neden değil; o anki başka etken bilinmiyor (açık not, [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 6).
- **Eşik 3 blok kalıyor (Emir'in kararı):** taban yönteminin gürültüsü kayıpsız 10 çalıştırmada −0,1 … +0,4; 3, tek ve duyulmayan bir kesintiye pay bırakıyor. Faz 3'te gerçek yükle yeniden konuşulacak ([kararlar.md](kararlar.md) "Faz 1-C kabulü").

## Faz 2 — El takibi

Plan: [plan-faz2.md](plan-faz2.md); rehber: [faz2.md](faz2.md). Geçerlilik: çalıştırma boyunca benzersiz fps ≥ 28 ve kamera uyarısı 0 s ([kararlar.md](kararlar.md) "Faz 2 planı kararları", S9).

### Ölçüm koşulları (oturum başına bir satır)

| Oturum | Tarih | Lamba tipi | Power Line Frequency | Kapak üst kenarı (cm) | Kamera–el (cm) | Referans el büyüklüğü (px) | Parlaklık ort. | Not |
|---|---|---|---|---|---|---|---|---|
| O1 | 2026-10-25 | LED | 60 Hz (şebeke 50 Hz) | ~27 (masadan) | 55–60 (yüz–kamera 45–50) | yok (yazıcı yok) | 91,2 | koyu üst; ölçekleme %125; sürücü: Backlight Comp 3, Exposure −6 (Auto), Gain 1, White Balance 4600 (Auto). Şablonda boş: prizde, güç modu, perde, tavan ışığı, yerleşim işaretlendi |
| O2 | 2026-10-25 ~22:00 | LED | 60 Hz | – | 55–60 | yok (sabitleyecek bir şey yok); anlık sağ el 77 px | – | ölçekleme %125; Low Light Compensation kapalı; yerleşim işaretlere göre; iki el çalma konumunda unique ≥ 28 fps, CAMERA SLOW yok; testler OK; `o2-ref` kaydı Emir'in kendi eliyle, referans değil; pencereye tıklanmadı (UI donması 0). Şablonda boş: prizde, güç modu, perde, tavan ışığı, üst rengi, P ile tekrarlanan aşamalar, masaya / laptopa dokunma, vibrato biçimi ve genişliği |

### O1 — kurulum, serbest çalıştırma, GIL nabzı (`tools/hand_probe.py`, PR A)

Emir, 2026-10-25. Kayıt `hands_o1-free_20261025-191735` (120 s, `--gil-pulse ab`, araç faz2-a-1).

- **Kamera (geçerli, S9):** benzersiz 29,91 fps, aralık p50 32,04 / p95 48,43 ms, uyarı 0 s. Parlaklık ort. 91,2.
- **Low Light Compensation açık bulundu** (Faz 0'da kapatılmıştı). Emir kapattı; ikinci açılışta kapalı kaldı. Sürücü ayarı kendiliğinden geri dönebiliyor: kamera modülünün başlangıç fps uyarısının gerekçesini doğruluyor.
- **Çıkarım:** p50 14,43 / p95 16,63 / max 31,49 ms. El sayısına göre: 1 el 16,01, 2 el 14,24, 0 el 9,03 ms (n 7). Atlanan kare 0, zaman damgası düzeltmesi 0.
- **Tespit:** 0 el %0,2, 1 el %29,3, 2 el %70,5.
- **GIL nabzı:** çıkarım içinde gecikme p50 0,62 / max 8,04 ms, dışında p50 0,61 / max 4,19 ms → **H8'in nabız kısmı desteklendi** (f kısmı O4'te). Nabız açık / kapalı çıkarım 14,54 / 14,34 ms: nabzın maliyeti ~0,2 ms.
- **Aşama süreleri — eski araçta yanlış adlandırılmış:** "decode" p50 31,76 / p95 48,13 ms kare aralığına eşit; DSHOW'da `grab()` beklemiyor, `retrieve()` bir sonraki kareyi bekliyor (OpenCV 5 `cap_dshow.cpp`, [plan-faz2.md](plan-faz2.md) Bölüm 2). Bu yüzden "grab → result" p50 47,07 ve "grab → shown" p50 55,42 ms bu bekleyişi de içeriyor. Düzeltilmiş (aynı kaydın `--reanalyze` çıktısı, araç faz2-a-2): **kare → sonuç p50 15,01 / p95 17,30 ms, kare → gösterim p50 23,39 ms.**
- **Etiket:** aynalanmış karede ters. Sağ el (sağ yarı, PITCH) "Left" 0,87, sol el "Right" 0,98; etiket ≠ rol 6109 elin 6089'unda. Belgelerdeki "aynalanmış giriş" varsayımı mediapipe 1.1.0'da geçerli değil ([kararlar.md](kararlar.md) S2 notu). Etiket çevrildikten sonra (`--reanalyze`): **etiket ≠ rol 20 / 6109 el (%0,3).**
- **Canlı kontrol `o1-check` (60 s, araç faz2-a-2, etiket düzeltmesinden sonra):** etiket doğru (sağ el PITCH "Right", sol el VOLUME "Left"); kare → sonuç p50 16,35 ms; etiket ≠ rol 10 / 2409 el. Kare → gösterim yalnız 1582 / 1795 karede var; Emir'in tahmini: pencereye tıklama / tutma anları (Windows pencere taşınırken UI thread'i durur). B'de UI donması kayda eklendi.
- **Göz kontrolü:** pencere sığıyor; iskeletler ellerin üstünde; sağ el PITCH, sol el VOLUME.
- **Anlık el büyüklüğü** (referans konum değil): sağ 77,9 px, sol 83,7 px.
- **Sabit referans:** yazıcı yok, henüz yok. Emir O2'den önce eldiven deneyecek; olmazsa referanssız devam.
- **Model indirme:** ilk indirme 7 429 728 / 7 819 105 baytta koptu (IncompleteRead) ve araç bunu "hash mismatch" diye bildirdi (düzeltildi, [kararlar.md](kararlar.md) D3). Dosya `curl.exe -C -` ile alındı, hash doğru.
- **MediaPipe uyarısı** `landmark_projection_calculator.cc:81 Using NORM_RECT without IMAGE_DIMENSIONS …`: kaynaktan incelendi, zararsız (ROI pikselde kare; [plan-faz2.md](plan-faz2.md) Bölüm 2).

### O2 — sabit el ve vibrato (`--scenario still --stages a1,a2,aB`, `--scenario vibrato`, PR B)

Emir, 2026-10-25. Sabit referans yok (a0 yok). İki çalıştırma da **geçerli (S9)**: benzersiz 29,91 fps, uyarı 0 s, UI donması 0. Cent: 400 / 320 px bölge (9 / 11,25 cent/px). σ_hf = 1 s kayan ortalama çıkarıldıktan sonraki σ; "raw" = doğrusal eğilim çıkarılmış ham σ; yayılım = (en çok − en az) / ortalama, 3 tekrar.

| Ölçü | a1 (dirsek masada) | a2 (çalma duruşu) |
|---|---|---|
| avuç x σ_hf (px) | 0,23 (yayılım %12) | 0,27 (0,20 … 0,33, yayılım %45) |
| avuç x σ_hf (cent, 400 / 320 px) | 2,1 / 2,6 | 2,5 / 3,1 |
| avuç x raw σ (px) | 0,66 | 1,17 (~10 cent; < 1 Hz kayma) |
| tek nokta / avuç (a1 / a2): 9 | 1,00 | 0,99 |
| 0 (bilek) | 2,05 | 1,83 |
| 8 (işaret parmağı ucu) | 1,29 | 1,30 |

- **El büyüklüğü (a2):** σ_hf 0,53 px = %0,66 = 15,8 cent (aB aralığı p5 45,1 / p95 166,0 px).
- **8–12 Hz rms, avuç x:** 0,08–0,09 px.
- **Vibrato (3 tur):** tepe 5,75 / 6,00 / 5,75 Hz; genlik A 47,2 / 43,0 / 29,2 cent; steady kısmına göre +34,3 / +31,6 / +29,5 dB; 9 / avuç 1,09–1,13.
- **Süreler:** çıkarım (2 el) p50 15,87 ms (still), 14,27 ms (vibrato); kare → sonuç p50 16,47 / 14,88 ms.
- **GIL nabzı (açık, ses yok):** gecikme p50 0,61 ms çıkarım içinde ve dışında; max çıkarım içinde 19,29 ms, dışında 9,17 ms (still); vibrato'da 11,83 / 8,26 ms. Ses tamponu ~22 ms (Faz 0, shared 'low'): O4'teki f raporu ses callback gecikmesini aynı ayrımla (çıkarım içi / dışı) ve bu nabız rakamlarıyla yan yana gösterir.
- **Hipotezler** (Emir'in değerlendirmesi, [kararlar.md](kararlar.md) "O2 sonuçları"): H1 sayısal olarak evet, yorumu sınırlı; H2 ölçülemedi; H3 evet; H4 evet; H5 evet.
- **Yavaş kayma** (raw ≈ 10 cent) elin doğal hareketi; Faz 4 filtresinin hedefi > 1 Hz titreme, bu kayma değil.

Sonraki ölçümler (O3–O4, PR B): 720p, pozlama, Power Line 60 / 50 Hz, el kaybı ve etiket, sessiz ses motoruyla LOST.

## Ubuntu 24.04 karşılaştırması

(Faz 3'ten sonra, aynı tablolarla.)
