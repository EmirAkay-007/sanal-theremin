# Ölçümler

Ölçülmüş rakamlar burada tutulur. Tahmin yazılmaz; ölçülmemiş hücre boş kalır.
Ölçüm yöntemi ve araçlar: [faz0.md](faz0.md) (adım adım rehber), [plan-faz0-faz1.md](plan-faz0-faz1.md) Bölüm 2. Kararlar: [kararlar.md](kararlar.md).

---

## Faz 0 — Windows 11

### Ölçüm koşulları

Her ölçüm oturumu için bir satır. Ölçümler prizde ve hep aynı güç modunda yapılır.

| Tarih | Prizde mi | Windows güç modu | Ses iyileştirmeleri (hoparlör / mikrofon) | Loopback yöntemi (hoparlör+mikrofon / kablo) | Not |
|---|---|---|---|---|---|
| | | | | | |

### Sistem

| Alan | Değer |
|---|---|
| Python (`py -0p`) | |
| `requirements-windows.lock` commit'i | |
| Kamera adı (`Get-PnpDevice` / ffmpeg) | |
| Ses çıkış cihazı (WASAPI) | |
| Çıkış cihazının varsayılan biçimi (bit, Hz) | |
| Ses giriş cihazı (WASAPI, loopback) | |
| Giriş cihazının varsayılan biçimi (bit, Hz) | |
| Exclusive izni (çıkış / giriş) | |
| Ekran ve yenileme hızı (Hz) | |

### Kamera: desteklenen modlar (ffmpeg `-list_options`)

| Format | Çözünürlük | fps aralığı |
|---|---|---|
| | | |

### Kamera: sonda (`tools/camera_probe.py`)

Satırları araç yazdırır; "Işık" elle doldurulur. HW dönüşümleri: MSMF için `--msmf-hw-transforms` (on = OpenCV varsayılanı); DSHOW'da yok (-). MSMF'de "gerçekleşen format" kameranın değil, OpenCV'nin çıkış formatıdır ([faz0.md](faz0.md) 3.3).

| Backend | HW dönüşümleri | İstenen format / çözünürlük / fps | Gerçekleşen format / çözünürlük / fps | BUFFERSIZE istenen → okunan | Açılma → ilk kare (ms) | Ölçülen fps | Kare aralığı ort. (ms) | Kare aralığı p95 (ms) | Işık |
|---|---|---|---|---|---|---|---|---|---|
| DSHOW | - | | | | | | | | iyi |
| DSHOW | - | | | | | | | | loş |
| MSMF | on | | | | | | | | iyi |
| MSMF | on | | | | | | | | loş |
| MSMF | off | | | | | | | | iyi |
| MSMF | off | | | | | | | | loş |

### Kamera: cam-to-screen gecikmesi (`tools/cam_latency.py` + telefon fotoğrafı)

Gecikme = canlı sayaç − kamera karesindeki sayaç. Kamera + yakalama + çizim + ekran gecikmesini birlikte içerir; kamera gecikmesi için üst sınırdır. Çizim döngüsü sütunları aracın çıkışta yazdığı "Draw loop" satırından.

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
