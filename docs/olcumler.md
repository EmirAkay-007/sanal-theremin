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

### Sistem

| Alan | Değer |
|---|---|
| Python (`py -0p`) | 3.12.10 (.venv) |
| `requirements-windows.lock` commit'i | |
| Kamera adı (`Get-PnpDevice` / ffmpeg) | Integrated Webcam (USB vid_0c45 pid_6d1a). IR kamera yok. |
| Ses çıkış cihazı (WASAPI) | |
| Çıkış cihazının varsayılan biçimi (bit, Hz) | |
| Ses giriş cihazı (WASAPI, loopback) | |
| Giriş cihazının varsayılan biçimi (bit, Hz) | |
| Exclusive izni (çıkış / giriş) | |
| Ekran ve yenileme hızı (Hz) | |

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

### Kamera: cam-to-screen gecikmesi — flash modu (`tools/cam_latency.py --mode flash`)

Ana ölçüm. Gecikme = ROI parlaklığı 0,5'i geçen ilk karenin varışı − ekrandaki değişim zamanı; kamera + yakalama + çizim + ekran gecikmesini birlikte içerir, kamera gecikmesi için üst sınırdır. Satırları araç yazdırır (her çalıştırma için yükselen ve düşen kenar). ROI dikey: ROI'nin kare yüksekliğindeki üst–alt konumu (%); rolling shutter yüzünden karşılaştırmalar aynı konumla geçerli. Seviye kayması: ölçüm sonundaki yeniden kalibrasyonda siyah / beyaz seviyelerinin başlangıca göre kayması (kontrastın %'si). Yöntem: [faz0.md](faz0.md) 3.4.1.

| Backend | HW dönüşümleri | Çözünürlük / fps | Ekran Hz | Kenar | n (geçerli / değişim) | Ortalama (ms) | p50 (ms) | Min (ms) | Maks (ms) | Std (ms) | ROI dikey (%) | Seviye kayması siyah / beyaz (%) | timeBeginPeriod | Not |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | | | | | | |

### Kamera: cam-to-screen gecikmesi — counter modu (`tools/cam_latency.py` + telefon fotoğrafı)

Flash modu için çapraz kontrol (3–5 fotoğraf). Gecikme = canlı sayaç − kamera karesindeki sayaç. Çizim döngüsü sütunları aracın çıkışta yazdığı "Draw loop" satırından.

| Backend | Çözünürlük / fps | Ekran Hz | Örnek sayısı | Ortalama (ms) | Min (ms) | Maks (ms) | Çizim döngüsü ort. (ms) | Çizim döngüsü p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| DSHOW | | | | | | | | |
| MSMF | | | | | | | | |

### Ses: WASAPI (`tools/audio_probe.py`)

Satırları araç yazdırır. `stream.latency` yalnız çıkış stream'inin bildirdiği gecikme. Loopback: çapraz korelasyonla bulunan gidiş-dönüş (çıkış + giriş) gecikmesi, güvenilir tıkların ortalaması (min–maks); çıkış gecikmesi için üst sınır. Güvenilirlik: güvenilir tık sayısı / toplam ve en düşük tepe/gürültü oranı (18 dB altı güvenilmez sayılır). Loopback yöntemi "Ölçüm koşulları" tablosunda.

| Mod | Örnekleme hızı | Blok | `stream.latency` (ms) | Underflow / süre | Loopback gidiş-dönüş (ms) | Güvenilirlik | Not |
|---|---|---|---|---|---|---|---|
| shared | | 128 | | | | | |
| shared | | 256 | | | | | |
| shared | | 512 | | | | | |
| exclusive | | 128 | | | | | |
| exclusive | | 256 | | | | | |
| exclusive | | 512 | | | | | |

### LatencyMon (çıtırtı görülürse)

| Tarih | Süre | Sonuç (yeşil/kırmızı) | En yüksek DPC/ISR sürücüsü ve süresi |
|---|---|---|---|
| | | | |

### Faz 0 özeti

- **Ne ölçüldü:**
- **Sonuç:**
- **Kesinleşen değerler:** blok boyutu = , örnekleme hızı = , WASAPI modu = , kamera backend'i =
- **Sıradaki adım:**

---

## Faz 1 — Ses motoru

(Faz 1'de doldurulacak: underrun sayısı, callback süresi p99 / blok süresi, seçilen τ.)

## Faz 2 — El takibi

(Faz 2'de doldurulacak: fps, çıkarım süresi, avuç merkezi ve tek nokta titremesi ayrı ayrı, 6 Hz vibratonun landmark'lara ulaşıp ulaşmadığı.)

## Ubuntu 24.04 karşılaştırması

(Faz 3'ten sonra, aynı tablolarla.)
