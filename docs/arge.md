# Sanal Theremin — Proje Bağlamı ve ArGe

> Proje sahibi: **Emir** (Bilgisayar Müh., ARES). Bu dosya projedeki her sohbet için ortak referanstır.
> İşaretler: **[KARAR]** = önerilen ve şimdilik kabul edilen yön · **[AÇIK]** = sohbette, ölçüm/deney sonrası karar verilecek.
> Dosyadaki gecikme ve süre rakamları **tahmindir**; Faz 0'da ölçülerek güncellenecek ([olcumler.md](olcumler.md)).
> 2026-10-13 kararlarıyla güncellendi (Windows 11 ana platform dahil). Kararların tam listesi: [kararlar.md](kararlar.md). Faz 0/1 ayrıntısı: [plan-faz0-faz1.md](plan-faz0-faz1.md).

---

## 1. Proje özeti

- **Ne:** Webcam görüntüsünden iki elin konumunu takip edip, gerçek bir theremin gibi **basamaksız (sürekli) perde** ve ses şiddeti üreten masaüstü uygulaması.
- **Tamamen yerel:** İnternet ve bulut yok; model ve ses üretimi bilgisayarda çalışır.
- **Sıfırdan:** Öncelik, her katmanın mantığını, donanım–yazılım ilişkisini ve darboğazlarını anlayarak kurmak.

---

## 2. Gerçek theremin nasıl çalışır? (Taklit edeceğimiz davranış)

- **İki anten:**
  - Dikey **perde anteni**: el antene yaklaştıkça perde yükselir.
  - Yatay halka **ses anteni**: el halkaya yaklaştıkça ses kısılır.
- **Fizik:** El ile anten arasındaki kapasitans, iki radyo frekansı osilatöründen birinin frekansını kaydırır. İki osilatörün farkı (heterodin) duyulabilir sesi oluşturur.
- **Sonuçları:**
  - Perde süreklidir; notalar arasında kayma (glissando) doğaldır.
  - Vibrato tamamen elin titreşiminden gelir.
  - Perde–mesafe ilişkisi doğrusal değildir: antene yaklaştıkça aralıklar sıkışır.
- **Tını:** Sinüse yakın, az sayıda harmonik içerir. Enstrümandan enstrümana değişir.
- **Aralık:** Tipik olarak birkaç oktav (~5).
- **Bizdeki karşılığı:**
  - Anten → kamera görüntüsünde tanımlı "kontrol bölgesi".
  - Kapasitans → el landmark'larından türetilen kontrol sinyali.

---

## 3. Sistem mimarisi

```
[Kamera thread] ──kare──> [El takibi: landmark modeli] ──21 nokta/el──> [Özellik çıkarımı]
                                                                              │
                                                                   ham kontrol sinyali
                                                                              ▼
                                                        [Filtre: One Euro] ──> [Eşleme: kalibrasyon + eğri]
                                                                                              │
                                                                     hedef perde / hedef ses (paylaşılan durum)
                                                                                              ▼
                     [Arayüz / overlay] <──────────────────────────────── [Ses motoru: gerçek zamanlı callback]
```

### Temel prensipler

1. **Görüntü ve ses farklı hızlarda çalışır.**
   - Görüntü tarafı ~30–60 Hz ile güncellenir.
   - Ses tarafı, ses cihazının varsayılan örnekleme hızında (muhtemelen 48 kHz) örnek bazında çalışır.
   - Ses motoru, hedef değere **örnek bazında yumuşak geçiş** yapar. Aksi halde "zipper" cızırtısı ve tık sesleri oluşur. Yöntem Bölüm 7'de (tek kutuplu filtrenin kapalı formu).
2. **Ses callback'i asla bloklanmaz.**
   - İçinde kilit beklemek, dosya I/O ve `print` yasaktır.
   - Callback yalnızca en son parametreyi okur.
3. **Her modül bağımsız test edilebilir.**
   - Ses motoru fareyle sürülebilmeli.
   - Takip modülü sessiz çalışabilmeli.
4. **El kaybolursa sesi anında kesme.**
   - Kısa bir bekleme süresinden (ör. 100–200 ms) sonra ses yumuşakça söner.
   - Bu sayede takipteki anlık kopmalar duyulmaz.

---

## 4. Model seçimi — ArGe

| Seçenek | Ne verir | Eğitim gerekir mi? | Artı | Eksi | Değerlendirme |
|---|---|---|---|---|---|
| **MediaPipe Hand Landmarker** (Tasks API) | El başına 21 adet 3B landmark, sağ/sol el etiketi, güven skoru | Hayır (hazır model) | CPU'da gerçek zamanlı; Apache 2.0; Windows + Linux için pip paketi var (v1.1.0, Ekim 2026, Python 3.9–3.14) | Kapalı kutu. Windows'ta Python paketinde GPU desteği sorunlu. **Eski `mp.solutions` API'si yeni sürümlerde yok**, internetteki çoğu tutorial çalışmaz | **[KARAR] Başlangıç modeli** |
| **YOLO26-pose** + Ultralytics *hand-keypoints* veri seti | El kutusu + 21 keypoint | Evet, fine-tune (26.768 görüntü) | GPU'da (RTX 4060) hızlı; Emir'in YOLO tecrübesi var | Veri setinin etiketleri **MediaPipe ile üretilmiş**, yani model prensipte öğretmenini geçemez. Veri seti CC BY-NC-SA 4.0 (ticari değil), Ultralytics AGPL-3.0. Sağ/sol el etiketi yok | **[AÇIK] Karşılaştırma deneyi** (hız, titreme, gecikme) |
| RTMPose / RTMW (MMPose) | Tüm vücut + el keypoint'leri | Hazır model var | Yüksek doğruluk | Ağır; kurulumu zahmetli (mmcv) | Gerek yok, not olarak dursun |
| Sıfırdan el modeli eğitmek | — | Evet, büyük veri + etiket | Öğretici | Maliyeti yüksek, kazancı yok | **Hayır** |
| Derinlik kamerası / IR sensör | Gerçek mesafe ölçümü | Hayır | Gerçek thereminе en yakın his | Ek donanım gerekir | Kapsam dışı |

### "Model eğitmek" bu projede nerede anlamlı?

El noktalarını bulmak çözülmüş bir problem. Theremin'in asıl "beyni" bu noktaları sese çeviren **eşleme, filtre ve ses motoru** katmanıdır. Eğitim şu katmanlarda gerçek değer katar:

1. **Jest sınıflandırıcı** (landmark'lar → sınıf)
   - Örnek eşlemeler: yumruk = sus / notayı tut, açık el = çal, belirli bir işaret = oktav değiştir.
   - Model: küçük bir MLP veya scikit-learn sınıflandırıcısı.
   - Veri: kendi kaydettiğin landmark'lar; eğitim dakikalar sürer.
   - Alternatif: MediaPipe Gesture Recognizer + Model Maker.
2. **Mesafe regresyonu (kişiye özel kalibrasyon)**
   - El ölçeği gibi özelliklerden, ele kameraya olan gerçek uzaklığı tahmin eder.
   - Veri: metreyle ölçülmüş örnekler.
3. **YOLO26-pose fine-tune**
   - Amaç öğrenme ve MediaPipe ile ölçülebilir kıyas.

**[AÇIK]** Hangisinin yapılacağı henüz belli değil. Öneri: önce kural tabanlı çekirdek çalışsın; eğitimli bileşen, ölçülmüş bir ihtiyaca göre eklensin.

---

## 5. Elden sese: kontrol sinyalleri

### El ataması [AÇIK]

- Varsayılan düzen: sağ el = perde, sol el = ses.
- Elleri **ekranın yarısına göre** atamak, modelin sağ/sol etiketine güvenmekten daha kararlıdır. Etiket arada ters dönebilir.
- MediaPipe'ın sağ/sol etiketi aynalanmış (selfie) görüntüyü varsayar. Görüntüyü çevirmeye dikkat edilmeli.

### Perde özelliği [AÇIK]

- **A — Elin yatay konumu** (görüntüdeki x):
  - Ekran ekseni anten ekseni gibi davranır.
  - En kararlı seçenek; başlangıç için önerilir.
- **B — Elin görünür büyüklüğü** (ör. bilek ile orta parmak MCP arası mesafe):
  - Kameraya olan uzaklığın vekilidir.
  - Gerçek thereminе en yakın his, ancak daha gürültülü.
- **C — Hibrit / parmakla ince ayar:**
  - Kaba perde avuç merkezinden, ince perde işaret parmağının ucundan alınır.
  - Gerçek theremin çalıcılarının parmak tekniğine benzer.

**Referans noktası:** Tek bir landmark yerine **avuç merkezi** (bilek + 4 MCP noktasının ortalaması) kullanılır. Böylece parmak pozu değişince perde zıplamaz.

- Ortalamanın titremeyi √n kadar azaltacağı varsayımı **iyimser**: aynı elin landmark hataları birbirinden bağımsız değil (Düzeltme 3).
- Faz 2'de ölçülecek:
  - Avuç merkezinin titremesi ile tek bir noktanın titremesi, ayrı ayrı.
  - 6 Hz vibratonun landmark'lara ulaşıp ulaşmadığı (30 fps'te bir vibrato döngüsü yalnızca 5 kare).

### Eşleme

- **Perde üstel eşlenir:** `f = f_min · 2^(oktav_sayısı · u)`, burada `u ∈ [0, 1]` normalize edilmiş kontrol sinyalidir.
  - Neden: kulak frekansı oranlarla algılar. Bu eşlemede eşit el mesafesi = eşit müzikal aralık olur.
  - **[KARAR]** Aralık varsayılanı **3 oktav**, ayarlanabilir (karar 12).
    - Neden: 640 px genişlikte ~400 px'lik kontrol bölgesinde 5 oktav = 6000 cent / 400 px ≈ 15 cent/px; 3 oktav = 3600 / 400 ≈ **9 cent/px**. Sabit eldeki 0,5–2 px'lik landmark gürültüsü (tahmin) 5 oktavda titreme hedefini (5–10 cent) aşar.
  - **[AÇIK]** Alternatif: gerçek thereminin doğrusal olmayan alanını taklit eden bir eğri.
- **Nota yakalama (quantize) [AÇIK]:**
  - Gerçek theremin bunu yapmaz.
  - Varsayılan olarak kapalı; "öğrenme modu" olarak açılabilir.
- **Ses şiddeti:** Sol elin yüksekliği genliği kontrol eder. Algı logaritmik olduğu için dB eğrisi kullanılır.
  - **[KARAR]** Taban **−40 dB**; gerçek theremin gibi **el aşağı = sessiz**. `u_v = 0` tam sessizlik demek, −40 dB değil (karar 13).
- **Kalibrasyon:**
  - Başlangıçta en düşük ve en yüksek el konumları kaydedilir.
  - `u` değeri bu aralığa göre normalize edilir.

### Filtreleme

- **One Euro Filter** (Casiez, Roussel, Vogel — CHI 2012):
  - Yavaş harekette güçlü yumuşatır, böylece titreme olmaz.
  - Hızlı harekette az yumuşatır, böylece gecikme düşük kalır.
  - İki parametresi var: `min_cutoff` (titreme) ve `beta` (gecikme).
  - Ham landmark'lara değil, **türetilmiş kontrol sinyaline** uygulanır.
- **Ses tarafında glide:** Logaritmik frekans alanında ek bir glide (portamento) uygulanır.
  - **[KARAR]** Zaman sabiti τ varsayılan **15 ms**, ayarlanabilir; kesin değer Faz 1 simülasyonunda kulakla seçilir (karar 11).
  - **Glide ile vibrato arasındaki takas** (Düzeltme 2). Glide tek kutuplu alçak geçiren filtredir; kesim frekansı `fc = 1/(2πτ)`, f frekansındaki bir salınımın korunan oranı `1/√(1 + (f/fc)²)`:

    | τ | fc | 6 Hz vibratonun korunan oranı | 30 Hz kare basamaklarının kalan oranı |
    |---|---|---|---|
    | 10 ms | 15,9 Hz | %94 | ~%47 (yalnızca yarıya iner) |
    | 15 ms (varsayılan) | 10,6 Hz | %87 | ~%33 |
    | 20 ms | 8,0 Hz | %80 | ~%26 |
    | 30 ms | 5,3 Hz | %66 | ~%17 |

    Bu yüzden τ, simülasyonda yapay vibrato (6 Hz, ±30 cent) ve el kaybı/dönüş senaryosuyla seçilir.
  - One Euro'nun `min_cutoff`'u da aynı sorunu taşır: ~1 Hz kesim, küçük genlikli vibratoyu "yavaş hareket" sayıp bastırabilir. Faz 4'te "sabit el titremesi" ile "kasıtlı 6 Hz vibrato" ayrı senaryolar olarak ölçülür.

---

## 6. Gecikme bütçesi (ana teknik risk)

| Aşama | Tahmini süre | Not |
|---|---|---|
| Kamera (30 fps) | 40–100 ms | Kare aralığı 33 ms; üzerine sürücü tamponu ve pozlama eklenir. Ölçülecek |
| El takibi (CPU, i7-13650HX) | ~5–15 ms | Ölçülecek |
| Filtre + eşleme (hesap süresi) | <1 ms | |
| Yumuşatma gecikmesi | ≈ τ (varsayılan 15 ms) + One Euro | Ses motorundaki glide'ın efektif gecikmesi ≈ τ (Düzeltme 2). One Euro yavaş harekette ayrıca gecikme ekler; Faz 4'te ölçülecek |
| Ses tamponu | ~10–25 ms | 48 kHz'de 256 örnek ≈ 5,3 ms; WASAPI/sürücü tamponu da eklenir |
| **Toplam (30 fps kamera)** | **~75–155 ms** | Yumuşatma satırı eklenmeden önce ~60–140 ms idi |

**Hedef [AÇIK, ölçümden sonra]:**
- 30 fps kamerayla < ~80 ms.
- 60 fps kamerayla < ~50 ms.

2026-10-19 (Faz 0 kapanışı, [kararlar.md](kararlar.md)): "30 fps'te < 80 ms" bu kamerayla tutmuyor; ölçülen kamera + ekran 69 ms, bütçe toplamı ~110 ms ([olcumler.md](olcumler.md) "Faz 0 özeti"). Harici kamera kapsam dışı. Kabul edilebilirlik Faz 3'te çalarak değerlendirilecek.

**Theremin ne kadar tolere eder?** Theremin sürekli bir enstrümandır; çalan kişi kulağıyla sürekli düzeltir. Bu yüzden davul gibi vurmalı enstrümanlara göre gecikmeye daha toleranslıdır. Yine de gecikme arttıkça kayma ve vibrato hissi bozulur.

### Gecikmeyi azaltma yolları

- **Kamera:**
  - MJPG formatı ve yüksek fps modu kullan.
  - Çözünürlüğü düşür (640×480 yeterli).
  - Tampon boyutunu 1 yap.
  - Kareleri ayrı bir thread'de sürekli okuyup her zaman en son kareyi al.
  - İyi aydınlatma sağla: karanlıkta otomatik pozlama fps'i düşürür.
- **Model:**
  - VIDEO / LIVE_STREAM modunu kullan; izleme sayesinde her karede baştan tespit yapılmaz.
  - `num_hands=2` ayarla.
- **Ses:**
  - Küçük blok boyutu seç.
  - Windows'ta WASAPI kullan; shared ve exclusive mod Faz 0'da ayrı ayrı ölçülüp rakamla seçilir. Ubuntu'da (Faz 3 sonrası) PipeWire.
  - Örnekleme hızı = ses cihazının Windows'taki varsayılan biçimi (Ses ayarları → cihaz özellikleri → Gelişmiş). WASAPI shared modda stream hızı bununla eşleşmeli, yoksa Windows araya yeniden örnekleme koyar (karar 9).
- **Ölçüm yöntemi:**
  - Her aşamaya zaman damgası ekle.
  - Uçtan uca gecikme için: telefonla yüksek fps video çek; el hareketi ile sesin başlangıcı arasındaki kareleri say.

**Kamera seçimi [AÇIK]:** Dell G15'in dahili kamerası muhtemelen 720p / 30 fps; bu ölçülecek. Harici bir 60 fps USB kamera ciddi kazanç sağlar. Karar Faz 0 rakamlarından sonra (karar 6).

**Kamera backend'i [AÇIK]:** OpenCV'de `CAP_DSHOW` ve `CAP_MSMF` Faz 0'da aynı ölçütlerle karşılaştırılır; az gecikme veren seçilir.

---

## 7. Ses motoru

### Sentez

- **Faz akümülatörü:** Faz sürekliliğini korur, böylece frekans değişirken tık sesi oluşmaz.
- **Parametre geçişi [KARAR]:** Parametreler blok başına değil, **örnek başına** değişir. Yöntem, tek kutuplu filtrenin kapalı formu (Düzeltme 1):

  `y[n] = hedef + (y₀ − hedef)·e^(−n/(τ·fs))`, n = 1…N

  - Nereden geliyor: örnek bazlı tek kutuplu filtre `y[n] = y[n−1] + a·(hedef − y[n−1])`, `a = 1 − e^(−1/(τ·fs))`. Hedef blok boyunca sabitken bu yinelemenin çözümü tam olarak yukarıdaki formüldür; yani yaklaşım değil, birebir aynı sonuç.
  - Neden: geri beslemeli filtre NumPy'de döngüsüz yazılamaz, örnek başına Python döngüsü ise callback bütçesine sığmaz. Kapalı formda blok, bir çarpma ve bir toplamla hesaplanır.
  - Azalma dizisi `e^(−n/(τ·fs))`, N ve τ değişmedikçe önceden hesaplanıp saklanır.
  - Perde `log2(f)` uzayında yumuşatılır (glide müzikal olarak eşit hızda olsun). Genlik için de aynı formül, attack ve release için iki ayrı τ.
- **Tını:**
  - **[KARAR]** Faz 1'de yalnızca sinüs (en temiz test sinyali; tık hemen duyulur) (karar 14).
  - Sonra: sinüs + birkaç harmonik, hafif asimetrik waveshaping (`tanh`), opsiyonel filtre ve "parlaklık" parametresi.
- **Vibrato:** Elden gelir. Opsiyonel bir LFO vibrato varsayılan olarak kapalıdır.
- **Güvenlik limiteri [KARAR]:** Çıkışın son aşamasında sabit **−6 dBFS** tavan (doğrusal genlik 10^(−6/20) ≈ 0,50); her koşulda aktif (Düzeltme 5).

### Motor seçenekleri

**[KARAR]** Başlangıç: sounddevice + NumPy (karar 7). Diğerleri, yük altında çözülemeyen underrun çıkarsa değerlendirilecek alternatifler.

| Seçenek | Artı | Eksi |
|---|---|---|
| **sounddevice (PortAudio) + NumPy callback** | Tek dil, basit, çapraz platform | Yük altında GIL kaynaklı buffer underrun (çıtırtı) riski → **başlangıç önerisi** |
| pyo | C tabanlı DSP motoru, Python'dan kontrol edilir | Python 3.12 uyumu kontrol edilmeli |
| SuperCollider veya Pure Data + OSC | Ses ayrı bir gerçek zamanlı süreçte çalışır; en sağlam ses | Ek bir dil/araç öğrenmek gerekir |
| MIDI/OSC çıkışı → DAW / synth | Profesyonel tınılar | İleride; MIDI pitch bend çözünürlüğü sınırlı |

**Mimari kural:** Tüm motorlar aynı `AudioEngine` arayüzünü uygular (`start`, `stop`, `set_pitch`, `set_volume`). Böylece motor, kodun geri kalanına dokunmadan değiştirilebilir.

---

## 8. Geliştirme ortamı

### Dil: Python [KARAR]

- MediaPipe, OpenCV, NumPy ve PyTorch ekosistemi Python'da.
- Emir'in ana dili Python; PySide6/QML tecrübesi var.
- C++'a yalnızca ölçümler Python'un yetmediğini gösterirse geçilir (en olası aday: ses motoru).

### IDE: VS Code [KARAR]

- Visual Studio Linux'ta çalışmaz ve C#/C++ odaklıdır.
- VS Code Ubuntu'da ve Windows'ta aynı şekilde çalışır.
- Önerilen eklentiler: Python, Pylance, Jupyter (veri analizi ve grafikler için), Ruff.
- Git entegrasyonu dahili.

### İşletim sistemi

- **[KARAR]** Ana geliştirme **Windows 11**'de yapılır (PowerShell, VS Code) (karar 5).
  - Kamera: OpenCV'de `CAP_DSHOW` ve `CAP_MSMF` ikisi de denenir. Ses: sounddevice + WASAPI.
- Ubuntu 24.04 (ROS 2 Jazzy kurulu) Faz 3'te karşılaştırma için test edilir; Ubuntu ölçümü Faz 3'ten sonra.
- Kod platformdan bağımsız yazılır: yollar için `pathlib`, işletim sistemine özel kod tek yerde.

### Sanal ortam

- **[KARAR]** Python **3.12** + `venv` + `pip` (karar 1, 2). Windows'ta `py -3.12` ile; Ubuntu 24.04'ün sistem Python'u da 3.12, karşılaştırma temiz kalır.
- Kurulum betikleri: `scripts/setup_venv.ps1` (Windows, ana) ve `scripts/setup_venv.sh` (Ubuntu). İkisi de sonunda `scripts/check_env.py` ile Python sürümünü, `sys.path` izolasyonunu ve tek OpenCV paketi kuralını kontrol eder.
- **Sürüm sabitleme:** `requirements.txt`'de yalnızca doğrudan bağımlılıklar, alt sınırla. Kesin sürümler platform başına lock dosyasında: `requirements-windows.lock`, `requirements-linux.lock` (Faz 3). Lock varsa ondan kurulur, yoksa üretilir.
- **ROS izolasyonu (yalnızca Ubuntu):** venv `site-packages`'ı izole eder ama `PYTHONPATH`'i izole etmez. `.bashrc` ROS'un `setup.bash`'ini yüklüyorsa ROS'un numpy/opencv'si venv'in içinden görünür. Bu yüzden:
  - ROS 2 Jazzy'nin kullandığı sistem Python'una **paket kurulmaz**.
  - `setup_venv.sh`, venv'in `activate` betiğine `unset PYTHONPATH` ekler (`deactivate` geri getirmez; ROS için yeni terminal açılır).
  - `.vscode/settings.json`'da `PYTHONPATH` yalnızca `linux` anahtarında temizlenir (karar 3).

### Donanım

- i7-13650HX, RTX 4060 Laptop, 32 GB RAM.
- El takibi için CPU yeterli. GPU yalnızca YOLO eğitimi ve kıyası için gerekli.

### Kütüphaneler

- **Başlangıç [KARAR]:** `mediapipe`, `numpy`, `sounddevice` (`requirements.txt`).
  - **OpenCV'yi mediapipe belirler.** mediapipe 1.1.0 (Windows ve Linux wheel'i) `opencv-contrib-python`'a bağımlı (2026-10-13 kontrolü), bu yüzden ayrıca `opencv-python` kurulmaz: iki paket aynı `cv2` modülünü yazar ve bozuşur. Kurulum betikleri iki OpenCV paketi birden kuruluysa hata koduyla çıkar.
  - mediapipe şimdiden listede; Faz 2'ye bırakılsaydı Faz 0'da kurulan `opencv-python`, Faz 2'de gelen `opencv-contrib-python` ile çakışırdı.
- **Sonra:** `PySide6`, `scikit-learn` / `torch`, `ultralytics` (deney için).

---

## 9. Klasör yapısı

Bugün repoda olanlar:

```
sanal-theremin/
├── .gitattributes             # LF; *.ps1 için CRLF
├── .gitignore
├── .vscode/settings.json      # .vscode/ altında repoya giren tek dosya
├── README.md, CLAUDE.md
├── requirements.txt           # doğrudan bağımlılıklar, alt sınır
├── requirements-windows.lock  # kesin sürümler (ilk Windows kurulumundan sonra)
├── scripts/
│   ├── setup_venv.ps1         # Windows kurulumu (ana)
│   ├── setup_venv.sh          # Ubuntu kurulumu (Faz 3)
│   └── check_env.py           # sürüm, sys.path ve OpenCV kontrolü
└── docs/                      # arge, plan, kararlar, olcumler
```

Önerilen hedef yapı (ilgili fazlarda eklenecek):

```
sanal-theremin/
├── pyproject.toml
├── config.yaml                # kalibrasyon, eşleme ve filtre parametreleri
├── models/hand_landmarker.task
├── src/theremin/
│   ├── capture.py             # kamera thread'i, en son kare
│   ├── tracking.py            # HandLandmarker sarmalayıcı
│   ├── features.py            # landmark → kontrol sinyali
│   ├── filters.py             # One Euro
│   ├── mapping.py             # kalibrasyon, perde/ses eğrileri
│   ├── audio/
│   │   ├── engine.py          # AudioEngine arayüzü
│   │   └── sd_synth.py        # sounddevice uygulaması
│   ├── ui/overlay.py          # OpenCV overlay (ileride PySide6/QML)
│   └── app.py
├── tools/                     # gecikme ölçümü, veri kaydı, fare-theremin (tek dosya; 2026-10-19: yalnız Faz 0 ölçüm araçları src/theremin'den bağımsız, sonrakiler paketi import eder)
├── notebooks/                 # titreme/gecikme analizleri
├── data/                      # (eğitim yapılırsa) kayıtlı landmark'lar
└── tests/
```

---

## 10. Yol haritası

| Faz | Kapsam | Çıktı |
|---|---|---|
| **0 — Ortam + ölçüm** (Windows 11) | venv kurulumu; kameranın format/fps listesi (DSHOW ve MSMF); ses cihazı ve gecikme testi (WASAPI shared/exclusive) | Kamera ve ses gecikmesi rakamları; blok boyutu ve örnekleme hızının kesinleşmesi |
| **1 — Ses motoru tek başına** | Fareyle çalınan theremin (x = perde, y = ses); kamera simülasyon modu (30 Hz örnekle-tut + gürültü, yapay 6 Hz vibrato, el kaybı/dönüş) | Tıksız, cızırtısız sürekli ses; τ seçimi |
| **2 — El takibi tek başına** | Landmark overlay; FPS; çıkarım süresi; el sabitken titreme ölçümü (avuç merkezi ve tek nokta ayrı); vibratonun landmark'lara ulaşıp ulaşmadığı | Takip performans rakamları |
| **3 — Entegrasyon** | El → ses; iki el ataması; el kaybı davranışı | Çalışan ilk prototip |
| **4 — Çalınabilirlik** | One Euro ayarı; kalibrasyon ekranı; eşleme eğrileri; tını | Bir gamı çalabilmek |
| **5 — Öğrenen bileşen** [AÇIK] | Jest sınıflandırıcı / mesafe regresyonu / YOLO26 kıyası | Ölçülmüş katkı |
| **6 — Arayüz + paketleme** | PySide6/QML veya OpenCV penceresi [AÇIK]; ayar kaydı; README; demo videosu | Gösterilebilir sürüm |

Ubuntu 24.04 karşılaştırması: Faz 3'te test, ölçümler Faz 3'ten sonra (karar 5).

**Faz 1 neden görüntüden önce?** Ses tarafını görüntüden bağımsız doğrular. Tık ve cızırtı sorunları, takip gürültüsüyle karışmadan burada çözülür.

---

## 11. Başarı ölçütleri

- **Uçtan uca gecikme** (ms).
- **Perde titremesi:** El sabitken perdenin standart sapması (cent cinsinden).
  - Hedef: < ~5–10 cent [AÇIK].
- **Takip:** FPS ve el kaybı oranı.
- **Ses kesintisi:** Dakika başına buffer underrun sayısı = 0.
- **Öznel test:** Basit bir gamı ve tanıdık bir melodiyi çalabilmek.

---

## 12. Açık kararlar listesi

- [x] Ana işletim sistemi → Windows 11; Ubuntu Faz 3'te karşılaştırma (2026-10-13)
- [x] Ses motoru başlangıcı → sounddevice + NumPy (2026-10-13); pyo / SuperCollider–Pd yalnızca ölçülmüş bir ihtiyaçla
- [ ] WASAPI shared / exclusive (Faz 0 ölçümü)
- [ ] Kamera backend'i: DSHOW / MSMF (Faz 0 ölçümü)
- [ ] Blok boyutu (256 ile başlanır) ve örnekleme hızı (cihaz biçimi): Faz 0 rakamları `olcumler.md`'ye girince kesinleşir
- [ ] Glide τ (varsayılan 15 ms; Faz 1 simülasyonunda kulakla)
- [ ] Perde özelliği (A: x-konumu / B: el büyüklüğü / C: hibrit)
- [ ] Eşleme eğrisi (üstel / gerçek-theremin taklidi) ve nota yakalama
- [ ] Kamera (dahili / harici 60 fps): Faz 0 rakamlarından sonra
- [ ] Eğitimli bileşen (jest / mesafe / YOLO kıyası / hiçbiri)
- [ ] Arayüz (OpenCV / PySide6–QML). Faz 1 fare arayüzü OpenCV penceresi (2026-10-13); nihai arayüz açık
- [ ] MIDI/OSC çıkışı

---

## 13. Asistan için çalışma kuralları

- **Dil ve üslup:** Türkçe, kısa ve net.
- **Önce mimari:** Kod yazmadan önce ilgili fazın mimarisini, veri akışını ve olası darboğazları açıkla; onay al.
- **Nedenini göster:** Bir formül, eşleme veya parametre kullanırsan nereden geldiğini ve neden seçildiğini anlat.
- **[AÇIK] kararları kendi başına kapatma:**
  - Seçenekleri artı ve eksileriyle sun.
  - Mümkünse ölçerek karşılaştırma öner.
  - Kararı ben veririm.
- **Güncel API kullan:**
  - Kütüphane API'leri değişebiliyor (ör. MediaPipe'ın eski `mp.solutions` API'si kaldırıldı).
  - Sürüme özgü kodu güncel dokümantasyona göre yaz; eski tutorial kalıplarını kullanma.
- **Modüler kod:** Küçük, tek işi olan, test edilebilir modüller öner; tek büyük dosya değil.
- **Faz sonu özeti:** Her faz bittiğinde şunları yaz: ne ölçüldü, sonuç ne, sıradaki adım ne.
