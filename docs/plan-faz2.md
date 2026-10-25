# Faz 2 Planı — El takibi tek başına (ses yok)

Emir'in onayıyla (2026-10-25). Kararlar [kararlar.md](kararlar.md) "Faz 2 planı kararları"nda; çalıştırma rehberi [faz2.md](faz2.md); sonuçlar [olcumler.md](olcumler.md) "Faz 2". Aşağıdaki eşikler, gerekçesi yazılı başlangıç önerileri; tekrarlar arası yayılım %20'den büyük çıkarsa ya da sonuç sınırdaysa karar rakamlarla yeniden konuşulur (Emir, S12).

Amaç: Faz 3'ten (el → ses) önce takip tarafının rakamları. Perde özelliği (A/B/C, [arge.md](arge.md) 5) ve filtre kararları bu rakamlarla verilecek.

---

## 1. PR bölmesi

| PR | Dal | İçerik |
|---|---|---|
| A | `faz2/hand-tracking` | Kamera modülü, takip modülü (VIDEO), özellikler, kare kaydı, GIL nabzı, model indirme, `tools/hand_probe.py` (serbest mod, overlay, kapanış özeti, kare kaydetme, kayıtlı karelerde çevrimdışı tekrar, `--reanalyze`), [faz2.md](faz2.md) O1 |
| B | `faz2/tracking-measurements` | Kılavuzlu senaryolar (a–f), titreme / spektrum / kayıp / etiket analizi, 720p ve pozlama seçenekleri (kaydet + geri yükle), sessiz AudioEngine, [faz2.md](faz2.md) O2–O4 |

B, A merge edilince başlar. Plandan küçük sapma (A'nın uygulaması sırasında): GIL nabzı ve özetin kamera / süre / tespit kısmı (`hand_analysis.py`) A'ya alındı, çünkü O1'de nabzın maliyeti ölçülüyor (düzeltme 1); model sabitleri `theremin.model`'de, `scripts/fetch_model.py` onu çağırır.

## 2. Mimari ve veri akışı

```
kamera thread'i                     takip thread'i                              UI thread'i (ana)
 grab() → t_grab                     en son kareyi al (seq yeni mi?) → t_take   imshow + waitKeyEx
 retrieve() → t_ready                 ayna + BGR→RGB → t_inf0                    overlay: landmark'lar, avuç merkezi,
 kopya mı? (önceki kareyle bayt bayt)  detect_for_video(img, ts_ms) → t_inf1     orta çizgi, PITCH/VOLUME, fps,
 benzersiz fps / p50 (kayan 2 s)       özellikler → t_feat                       çıkarım ms, uyarı
 parlaklık                             ham kayda yaz                             gösterildi → t_shown
 slot ← Frame (tek atama)              slot ← LiveResult (tek atama)
                                                                                GIL nabzı thread'i (1 ms uyku; on/off/ab)
```

- `VideoCapture` yalnız kamera thread'inde; `imshow`/`waitKeyEx`/`putText` yalnız UI thread'inde. Thread'ler arası değişmez tuple'lar, tek referans ataması; takip thread'i yeni kareyi `threading.Event` ile bekler.
- **Her zaman en son kare:** DSHOW'da `CAP_PROP_BUFFERSIZE` çalışmıyor (Faz 0). Kamera thread'i durmadan okuduğu için sürücü kuyruğu birikmez; takip thread'i slottaki son kareyi alır. Çıkarım sürerken gelen ve hiç alınmayan benzersiz kareler `skipped` diye sayılır. Kopya kareler çıkarıma gitmez, sayılır.
- **Aşama zamanları** (`perf_counter`, kare başına): `t_grab` (grab() döndü), `t_ready` (retrieve() döndü), `t_take`, `t_inf0`, `t_inf1`, `t_feat`, `t_shown`. **Kare zamanı** (karenin elimize geçtiği an) arka uca bağlı (O1 düzeltmesi, aşağıda): DSHOW'da `t_ready`, V4L2 / MSMF'de `t_grab`. Rapor: `retrieve()` (`t_ready − t_grab`), slotta bekleme, ayna + RGB, çıkarım, özellik, kare → sonuç (`t_feat − kare zamanı`), kare → gösterim (`t_shown − kare zamanı`), ayrıca el sayısına göre çıkarım süresi. Pozlama → kare zamanı arası bu araçla ölçülemez; Faz 0'ın kamera + ekran 69 ms'si geçerli.
- **DSHOW'da grab / retrieve (OpenCV 5 `cap_dshow.cpp`, O1 sonrası doğrulandı):** `grab()` yalnız cihazın bağlı olduğuna bakar ve hemen döner (`VideoCapture_DShow::grabFrame`). `retrieve()` `videoInput::getPixels`'i çağırır: Sample Grabber'ın olayını 1 s'ye kadar bekler (`WaitForSingleObject`), sonra kareyi kopyalar ve dikey çevirir. Kare RGB24 gelir: MJPG'yi DirectShow grafiği `SampleCB`'den önce çözer, yani **çözme süresi buradan görünmez**. `SampleCB` önceki kare alınmadan yeni kare gelirse onu atar. Sonuç: DSHOW'da `t_ready − t_grab` bir sonraki karenin beklenmesidir (O1: p50 31,76 ms ≈ kare aralığı), eski adı "decode" yanlıştı; eski "grab → result" bu bekleyişi de sayıyordu. V4L2'de `grab()` `select()` + `VIDIOC_DQBUF` ile bekler ve `retrieve()` dönüştürür (`cap_v4l.cpp`); MSMF'de `grab()` `ReadSample` / okuyucu callback'inin `Wait`'inde bekler (`cap_msmf.cpp`). Orada kare zamanı `t_grab`, `retrieve()` dönüştürme süresidir (Faz 3'te V4L2'de ölçülecek). Eski kayıtların kare zamanı arka uçtan çıkarılır; `--reanalyze` düzeltilmiş aşamaları verir.
- **Olası darboğazlar:** çıkarım süresi; GIL (aşağıda); MJPG çözme (DSHOW'da sürücü grafiğinde, görünmez; 720p'de daha pahalı); `imshow`/`waitKey` (`desktop.timer_resolution_1ms()` açık); kopya kare kontrolü (`np.array_equal`, kare başına ~0,3 ms, ölçülecek).

### MediaPipe'ın içi (mediapipe 1.1.0 Python paketi ve kaynak, 2026-10-25)

- Python API'si `ctypes` ile `libmediapipe`'ı çağırıyor; her çağrı tek işçili bir `ThreadPoolExecutor`'da (SerialDispatcher) çalışıyor. `ctypes.CDLL` çağrıları C kodu süresince GIL'i bırakır; sonucun Python nesnelerine çevrilmesi GIL'i tutar. Beklenti: çıkarım GIL'i tutmaz (H8). Bulut ön kontrolü (ölçüm değil): örnek görüntüde çıkarım ~23 ms sürerken 1 ms'lik nabzın gecikmesi p50 0,13 / p99 0,58 ms; `tests/test_tracking.py` bunu her çalıştırmada kontrol eder.
- `hand_landmarker_graph.cc` (master): VIDEO ve LIVE_STREAM modunda önceki karede `num_hands` kadar el izleniyorsa avuç dedektörü atlanır. `num_hands=2` ile kadrajda tek el varken dedektör her karede çalışır: **çıkarım süresi el sayısına bağlı**, rapor ayrı verir. Grafikte landmark yumuşatması yok: ölçülen titreme modelin kendisinin. IMAGE modu hiç izlemez (her karede dedektör).
- Linux'ta (bulut, Faz 3'te Ubuntu) `libmediapipe` `libEGL.so.1` istiyor: `sudo apt install libegl1`.
- **Uyarı `landmark_projection_calculator.cc:81 Using NORM_RECT without IMAGE_DIMENSIONS is only supported for the square ROI` (O1'de görüldü) zararsız.** Kaynak: hesaplayıcı IMAGE_DIMENSIONS yokken döndürmeyi normalize birimlerde uygular (`x' = (cos·x − sin·y)·w_n + x_c`, `y' = (sin·x + cos·y)·h_n + y_c`); bu, ROI piksel cinsinden kare olduğunda (`w_n·W = h_n·H`) doğru piksel döndürmesidir, değilse en-boy oranı bozulur. İki el grafiği de ROI'yi `RectTransformationCalculator` ile `square_long: true` kurar (`hand_landmarks_detector_graph.cc` ve `hand_detector_graph.cc`): ROI her zaman pikselde kare, 640×480 girişte de. Bulut deneyi (ölçüm değil): aynı el 640×480 ve 640×640 tuvalde, 0/30/60/90° döndürülmüş; landmark farkı en çok 3,46 / 3,95 / 4,71 / 2,39 px, ortalama 1,77 / 1,88 / 2,31 / 0,97 px, açıyla artmıyor (en-boy hatası onlarca px ve açıyla büyüyen fark verirdi).

## 3. Kamera modülü (`src/theremin/camera.py`)

- DSHOW, MJPG 640×480 30 fps; ayar sırası FPS → W → H → FOURCC (OpenCV 5 `cap_dshow.cpp`, Faz 0). Isınma 2 s istatistiğe girmez. Backend seçimi tek yerde (Windows DSHOW, Linux V4L2).
- **Benzersiz kare izleme:** kopya = önceki kareyle bayt bayt aynı (camera_probe ile aynı tanım). Kayan 2 s pencerede benzersiz fps ve aralık p50; **uyarı: < 25 fps veya p50 > 40 ms** (plan-faz0-faz1 Bölüm 6, Emir'in eşiği). Ekranda `CAMERA SLOW: …`, açılış/kapanış anları kayda olay olarak girer.
- **Parlaklık:** her karenin 8'de bir alt örneğinin ortalaması (0–255). Sahne parlaklığı fps'i belirlediği için (olcumler.md Oturum 3) fps düşüşleri parlaklıkla eşlenebilir; B'de pozlama karşılaştırmasında spektrumu da kullanılır (düzeltme 2).
- **Ayarlar:** açılışta ve çıkışta `AUTO_EXPOSURE`, `EXPOSURE`, `GAIN`, `BRIGHTNESS`, … okunur ve kayda yazılır; fark varsa özet söyler. Yazma ve geri yükleme (pozlama) B'de; DSHOW'da `CAP_PROP_EXPOSURE`'ın birimi B'de OpenCV 5 kaynağından doğrulanacak. Power Line Frequency OpenCV özelliği değil: sürücü penceresinden okunur. O1'de 60 Hz bulundu; O3'e kadar 60 Hz kalır, O3'te 50 Hz ile karşılaştırılır ve sonunda geri alınır (Emir, O1 sonrası; düzeltme 2'nin "değiştirilmez"i O3 için kalktı).

## 4. Takip modülü (`src/theremin/tracking.py`)

- Tasks API `HandLandmarker`, `num_hands=2`, CPU delegesi, güven eşikleri MediaPipe varsayılanı (0,5 / 0,5 / 0,5), kayda yazılır.
- **Mod: VIDEO** (S1). Gerekçe: çıkarım 33 ms'den kısa kaldıkça iki modun gecikmesi aynı; VIDEO'da kare düşürme bizde (sayılır) ve çıkarım süresi doğrudan ölçülür; LIVE_STREAM'de MediaPipe meşgulken kare atar (callback gelmez) ve her sonuç için bir thread daha GIL alır. Bulut doğrulaması (aynı 80 kare, `--replay-frames`): LIVE_STREAM ile VIDEO'nun landmark'ları birebir aynı (fark 0,00 px); IMAGE ~10 px farklı (izleme yok, her karede dedektör) ve ~1,7 kat yavaş.
- **Zaman damgası:** `ts_ms = round((kare zamanı − t0)·1000)` (O1'deki kayıtta `t_grab`; ikisi de monoton); kesin artış zorlanır (`önceki + 1`) ve sayılır; beklenen 0. Kopya kareler çıkarıma gitmez.
- **Model:** `models/hand_landmarker.task`, sürümlü URL (`float16/1`), SHA-256 `fbc2a300…cde1`, 7 819 105 bayt; `python scripts/fetch_model.py` (`.part` dosyasına indirir, boyut ve hash tutarsa yeniden adlandırır; kopan bağlantıyı 4 denemeye kadar HTTP Range ile kaldığı yerden sürdürür, eksik indirmeyi "download incomplete: X of Y bytes" diye bildirir, `.part`'ı bir sonraki çalıştırma için bırakır; O1'de ilk indirme 7 429 728 / 7 819 105 baytta kopmuş ve "hash mismatch" diye raporlanmıştı); takip modülü her yüklemede hash'i kontrol eder; `check_env.py` dosya yoksa uyarır (S13: kurulum betiğine eklenmedi).

## 5. Özellikler (`src/theremin/features.py`)

- **Ayna:** kare çıkarımdan önce yatay çevrilir (S2); overlay kullanıcının aynada gördüğü gibi, sağ el sağ yarıda. **Etiket (O1 sonucu):** mediapipe 1.1.0 aynalanmış karede sağ eli (sağ yarı, PITCH) "Left" (0,87), sol eli "Right" (0,98) diye etiketledi; etiket ≠ rol 6109 elin 6089'unda. Belgelerdeki "giriş aynalanmış varsayılır" bu sürümde geçerli değil: model eli görüntüde göründüğü gibi adlandırıyor. `tracking.MIRRORED_LABELS_SWAPPED` etiketi kullanıcının eline çevirir; kayıt bunu `tracker.labels = "user-hand"` ile belirtir, eski kayıtlar yüklenirken çevrilir. mediapipe yükseltilince O1 özetindeki "label != role" ile yeniden kontrol edilir.
- Mesafeler px'te (x·W, y·H; MediaPipe'ın normalizasyonu eksenlerde farklı).
- **Avuç merkezi:** 0, 5, 9, 13, 17 ortalaması. **Tek nokta:** 9 (ana), 0 ve 8 ek (S5). Ham kayıtta 21 nokta.
- **El büyüklüğü:** 0–9 arası px.
- **Atama:** avuç merkezi orta çizginin sağında → PITCH, solunda → VOLUME; iki el aynı yarıdaysa sağdaki PITCH ve kare "aynı yarı" (çakışma) diye işaretlenir. MediaPipe etiketi ve skoru ayrıca kaydedilir.
- **px ve cent:** u_p = (x − x0) / bölge_px; Faz 1 `PitchMap` (G3–G6) ile σ_cent = σ_px · 3600 / bölge_px. Bölgeler görüntü genişliğinin oranı olarak: **0,625 (640'ta 400 px, 9 cent/px) ve 0,5 (320 px, 11,25 cent/px)**; rapor ikisini de yazar, seçim Faz 3'te (S8). Oran tanımı 720p ile 640×480'i aynı birimde kıyaslar. Canlı nota göstergesi bölgeyi sağa dayalı varsayar (yalnız gösterim).
- **El büyüklüğü cent'e (B'de):** "uzan/yaklaş" adımıyla s_min/s_max (%5/%95), `σ_cent = σ_px · 3600 / (s_max − s_min)`; yanında göreli σ (%).
- **Ses eli (ikincil):** sol el y'si px ve dB (Faz 1 `VolumeMap`; bölge yüksekliğin 0,625'i, alta dayalı).

## 6. Ölçüm aracı (`tools/hand_probe.py`)

- **A:** serbest mod (`--duration`, `--gil-pulse on|off|ab`, `--label`), overlay, kapanış özeti, ham kayıt (`data\faz2\hands_<label>_<tarih>.npz/.json`), `--save-frames` (kısa kayıtlar, ayrı yazıcı thread'i, JPEG 95; zamanlaması ölçüm sayılmaz; kareler yüzü ve odayı içerir, buluta yükleme isteğe bağlı, varsayılan **yükleme yok**, düzeltme 6), `--replay-frames DIR --running-mode video,live_stream,image`, `--reanalyze`.
- **B:** `--scenario still|vibrato|compare|loss` (ekranda İngilizce komutlar ve geri sayım; aşama başları kayda işlenir, her aşamanın ilk 1 s'i analize girmez; S başlatır, P bekletir ve çalışan aşamayı iptal edip tekrarlatır; aşama sınırları UI'nin fark ettiği an değil planlanan an, UI donsa da kaymaz; tüm a / b aşamalarında iki el kadrajda, sol el sol yarıda: iki el izlenirken dedektör atlanır, Faz 3'teki gibi), UI döngü zamanları (`ui_t`: 100 ms'den uzun donmalar ve o sırada gösterilmeyen kareler; o1-check'te `frame->shown` 1795 karenin 1582'sinde vardı), `--resolution 1280x720` ölçümü, `--exposure auto|N` (DSHOW, log2 s) ve `--restore-exposure auto|manual`, `--audio-device N`, `--compare` (kayıtlar yan yana, c / d kuralları; kamera açılmaz). e3 / e4'te ekranda komutlar (`CROSS`, `OUT` / `IN`) planlanan anlarda; her komut `cue` olayı olarak kayda girer.
- **Kapanış özeti:** kamera (fps, benzersiz fps, p50/p95/max, kopya, uyarı süresi, parlaklık), aşama süreleri, atlanan kare, damga düzeltmesi, tespit oranları, aynı yarı kareleri, etiket ≠ rol sayısı, GIL nabzı (çıkarım içi / dışı gecikme; ab'de nabızlı / nabızsız çıkarım süresi). B'de: titreme tabloları, spektrum, kayıp ve etiket olayları, LOST.

## 7. GIL nabzı (`src/theremin/gilpulse.py`)

1 ms uyuyup uyanma gecikmesini kaydeden thread. Çıkarım GIL'i tutsaydı çıkarıma denk gelen uyanmalar çıkarım süresi kadar gecikirdi; özet çıkarım içi / dışı gecikmeyi ayrı verir. **Nabız ses callback'iyle GIL için yarışır (düzeltme 1):** f ölçümünde (sessiz AudioEngine) kapalı, orada GIL göstergesi callback aralıkları ve LOST; diğer çalıştırmalarda açık. Kendi maliyeti O1'de bir kez ölçülür: `--gil-pulse ab` nabzı 10 s'de bir açıp kapatır, aynı çalıştırmada nabızlı / nabızsız çıkarım süresi karşılaştırılır.

## 8. Ölçümler

**Geçerlilik (S9):** çalıştırma boyunca **benzersiz fps ≥ 28** ve kamera uyarısı 0 s; değilse "GEÇERSİZ". Gerekçe: normal 28,8–29,9, bozuk 15–20 fps (Faz 0).

**Ortam (düzeltme 3 ve 4):** kamera laptopun kendi kamerası ve Emir'e bakıyor; görüntünün çoğu yüz, gövde ve arka duvar, beyaz arka plan uygulanamaz. Yöntem: önden ışık (masa lambası laptopun arkasından/yanından Emir'e, mümkünse duvara ya da tavana yansıtılarak yaygın), açık renk üst, arka duvarın aydınlatılması (tavan ışığı açık), arkada pencere yok ve perde kapalı (gün ışığı değişmesin, ters ışık olmasın). Her oturumun başında 30 s serbest çalıştırmayla eller çalma konumundayken benzersiz fps ≥ 28 kontrol edilir; değilse ışık artırılır. Laptopun masadaki yeri, kapak açısı, lamba ve sandalye bantla işaretlenir; kamera–el mesafesi ve referans konumdaki el büyüklüğü (px) her oturumda yazılır. Lamba tipi (LED / floresan / akkor / gün ışığı) ve Power Line Frequency değeri cevap şablonunda.

**Titreme tanımı (S6):** aşama içinde 1 s merkezli kayan ortalama çıkarıldıktan sonra kalanın σ'sı (σ_hf, ~1 Hz üstü); yanında doğrusal eğilimi çıkarılmış ham σ ve spektrum. Spektrum: benzersiz kare zamanlarından 30 Hz düzgün ızgaraya doğrusal ara değerleme, Hann pencereli Welch (4 s, 0,25 Hz), yalnız NumPy.

### a. Sabit el (640×480, otomatik pozlama)

| Aşama | Ne | Süre |
|---|---|---|
| a0 | Sabit referans el (basılı fotoğraf; yoksa doldurulmuş eldiven / maket, sabit desteğe bağlı; düzeltme 5). Model + sensör tabanı | 3 × 30 s |
| a1 | Gerçek el, dirsek masada, el serbest, avuç kameraya | 3 × 30 s |
| a2 | Gerçek el, çalma duruşu (dirsek havada) | 3 × 30 s |
| aB | Uzan/yaklaş (B'nin bölgesi) | 10 s |

Çıktı: avuç merkezi ve tek noktalar (9, 0, 8) için σ_hf px ve cent (400 / 320 px); **oran σ_tek / σ_avuç** (√5 = 2,24 ile kıyas); el büyüklüğü σ (px, %, cent); tekrarlar arası yayılım; el titremesi ≈ √(σ_el² − σ_ref²); 8–12 Hz bandı.
Hipotezler: **H1** oran < 2,24 (Düzeltme 3). **H2** a0'da avuç merkezi σ_hf 0,5–2 px (arge 5'in tahmini). **H3** el büyüklüğü (B), cent cinsinden x'ten (A) gürültülü. **H4** a2'de avuç merkezi < 10 cent (400 px bölge, filtresiz).

### b. Kasıtlı vibrato (640×480)

3 × (10 s vibrato + 10 s sabit), çalma duruşu; hedef frekans yok, ölçülen kaydedilir. Çıktı: 3–9 Hz'de tepe frekansı, genliği (cent; A = √(2·P_bant)), aynı turun sabit kısmına göre dB; avuç merkezi ve tek nokta ayrı (oran ~1 beklenir); el büyüklüğünde görünürlük. **H5** 4–7 Hz'de tepe, sabit kısımdan ≥ 10 dB yüksek (eşik a verisiyle yeniden konuşulur).

### c. 640×480 ile 1280×720

Aynı ortamda a1 (3 × 30 s), a2 (3 × 30 s), aB (10 s), b (1 tur) iki çözünürlükte; referans varsa a0 (1 × 30 s) da (O2 sonrası, [kararlar.md](kararlar.md) O2-2: ilk planda a0 + a2). Çıktı: çıkarım, `retrieve()`, kare → sonuç, benzersiz fps, σ_hf (genişliğe oranla ve cent), el büyüklüğü (görüş açısı 4:3 / 16:9). ~~Kural (başlangıç önerisi): 720p yalnız a2 titremesi ≥ %20 azalır, fps ≥ 28 kalır ve toplam süre ≤ +5 ms ise.~~

**O2 sonrası (2026-10-25, Emir'in istekleri 1 ve 2; onaylandı, [kararlar.md](kararlar.md) O2-2, O2-3):**

- **Kıyas a1'e dayanır.** O2'de tekrarlar arası yayılım (en çok − en az) / ortalama a1'de %12, a2'de %45. Üç örnekte beklenen aralık ≈ 1,69 σ, yani tekrar başına σ a1'de ortalamanın ~%7'si, a2'de ~%27'si. İki ayarın n tekrarlık ortalamalarının oranındaki belirsizlik ≈ σ·√(2/n): a2 3 tekrarla ~%22, 5 tekrarla ~%17 (aranan %20'lik fark 0,9 / 1,2 standart hata: ayırt edici değil; a2'yi 5 tekrara çıkarmak yetmez); a1 3 tekrarla ~%6 (%20 = 3,4 standart hata). Fiziksel olarak da: a1'de dirsek masada, kol salınımı küçük; ölçülen σ kamera + modelin gürültüsüne daha yakın, çözünürlük ve pozlamanın değiştirdiği şey de bu; a2'nin fazlası elin titremesi, kamera ayarı onu değiştirmez. Bu tahminler tek oturumun 3 tekrarından: a1'in yayılımı O3'te her çalıştırmada yeniden ölçülür; > %20 çıkarsa kural karar vermez (`-`), S12 gereği rakamlarla konuşulur. a2 çalma duruşu olarak raporlanır, kurala girmez.
- **Kural c (Emir'in onayladığı metin, O2-3).** Referans yok ve toplam σ_hf zaten 2,1–2,5 cent (hedef 5–10 cent): %20'lik ek kazanç (~0,4 cent) duyulmaz, bunun için gecikme kötü bir takas. Önce **şartlar:** benzersiz fps ≥ 28, kare → sonuç p50 farkı **≤ +2 ms** (640'ta çalıştırmalar arası p50 14,9–16,5 ms, ~1,6 ms oynadı; sınır bunun hemen üstü), tespit (a1, a2, aB aşamalarının en düşüğü) ≥ %99. Şartlar tutmazsa → 640. Tutarsa 720p yalnız a1 titremesi ≤ 0,8× ise ya da aB'de (erişim aralığı: el uzakta küçük, O2'de p5 45 px) uzak el tespiti belirgin yüksekse (eşik yok, rakamla konuşulur); aksi halde → 640.

**Uygulama (B):** her ayar ayrı çalıştırma (`--scenario compare`), `--compare` kayıtları yan yana koyar; titreme 0,625 bölgesinin centi (genişliğe ölçekli, 640 ile 1280 doğrudan karşılaştırılır), süre kare → sonuç p50 farkı.

### d. Otomatik ile kısa sabit pozlama

auto, −6 (~15,6 ms), −7 (~7,8 ms) (S11). **Birim (B, OpenCV 5 `cap_dshow.cpp`):** DSHOW `CAP_PROP_EXPOSURE`'ı IAMCameraControl `CameraControl_Exposure`'a yazar, birimi log2 saniye (−6 = 2⁻⁶ s = 15,6 ms). `CAP_PROP_AUTO_EXPOSURE` = 1 Auto bayrağını (sürücünün varsayılan değeriyle), 0 Manual bayrağını (mevcut değerle) koyar; ardından `CAP_PROP_EXPOSURE` değeri yazar. DSHOW `CAP_PROP_AUTO_EXPOSURE`'ı **okumuyor** (getProperty'de karşılığı yok), yani başlangıçta Auto mu olduğu okunamaz: araç çıkışta varsayılan olarak Auto'ya döner (O1'de sürücü Auto gösterdi), `--restore-exposure manual` başlangıçta okunan değere Manual bayrağıyla döner; oturum sonunda sürücü penceresiyle kontrol. V4L2'nin değerleri farklı: Faz 3. Her biri: a1 (3 × 30 s), a2 (3 × 30 s) (O2 sonrası; ilk planda a0 30 s + a2 2 × 30 s); ayrıca koyu sahne (lamba kapalı ya da kamera koyu bir yüzeye yakın) 30 s serbest el. Çıktı: benzersiz fps (açık / koyu), tespit oranı, σ_hf, çıkarım. **Şebeke titremesi (düzeltme 2):** Türkiye 50 Hz, lambalar 100 Hz titrer; 15,6 ve 7,8 ms 10 ms'nin katı değil, kareden kareye parlaklık dalgalanabilir ve landmark gürültüsüne eklenir. 30 fps'te 100 Hz, 10 Hz'e katlanır (100 − 3·30). Rapor: kare parlaklığı dizisinin spektrumu (özellikle ~10 Hz), σ'sı ve otomatik pozlamaya göre farkı; landmark spektrumunda aynı tepe var mı.

**Power Line Frequency 60 / 50 Hz (O1 sonrası ek, Emir):** sürücüde ayar 60 Hz, şebeke 50 Hz. Faz 0'ın fps basamakları (30 / 20 / 15) 60 Hz titreme önlemenin pozlama katlarına (8,33 ms; kare aralığı 33,3 / 50 / 66,7 ms) uyuyor, 50 Hz'inkine (10 ms; 30 / 25 / 20) uymuyor (hipotez H9, olcumler.md Oturum 3). O3'te otomatik pozlamayla iki ayar karşılaştırılır: her biri için aydınlık sahne 30 s ve koyu sahne 30 s serbest el (benzersiz fps, aralık p50 ve dağılımı: hangi basamaklar), a2 1 × 30 s (σ_hf), kare parlaklığı spektrumu (~10 Hz tepe) ve σ'sı. Sıra: önce 60 Hz (mevcut), sonra 50 Hz; oturum sonunda 60 Hz'e geri alınır ve sürücü penceresinde kontrol edilir (ayar sürücü penceresinden elle; OpenCV özelliği değil). **H9** 60 Hz'de koyu sahne basamakları 20 / 15 fps, 50 Hz'de 25 / 20 fps. **H10** lamba 100 Hz titriyorsa 60 Hz ayarında parlaklık spektrumunda ~10 Hz tepesi 50 Hz ayarındakinden yüksek (LED sürücüsü titremiyorsa iki ayarda da tepe yok; o zaman H10 sınanamaz diye yazılır). Pozlama kararı (S11, S12) iki ayardan hangisiyle verileceği bu sonuçla konuşulur. **H6** sabit pozlamada koyu sahnede benzersiz fps ≥ 28. Kural (başlangıç önerisi): tespit ≥ %99 ve ~~a2~~ **a1** titremesi otomatiğin ≤ 1,2 katı ise sabit pozlama (O2 sonrası: a1, yukarıdaki gerekçe; a1 yayılımı > %20 ise karar vermez). Her ayar değişikliği çıkışta geri yüklenir; oturum sonunda `camera_probe` ve sürücü penceresiyle kontrol.

### e. El kaybı ve sağ/sol etiketi

e1 normal çalma 60 s; e2 eller yan yana orta çizgide 30 s; e3 çapraz (komutla 5 kez) 40 s; e4 kadrajdan çıkıp girme (5 kez) 40 s; e5 hızlı süpürme 30 s. Çıktı: el başına tespit oranı; kayıplar (sayı, süre; ≤ 100 ms ve > 100 ms ayrı: Faz 1 HandGate 100 ms tutar), dakikada; etiketin ekran yarısıyla çeliştiği kare ve olay sayısı; ekran yarısı atamasının el değiştirdiği olaylar; e4'te dönüşte ilk tespite kadar süre. **Uygulama (B):** e3'te `CROSS` 7 s'de bir (5 kez), e4'te `OUT` / `IN` 3,8 s'de bir (5 çıkış-giriş, son `IN` 38 s'de); e4 dönüş süresi `IN` komutundan ilk PITCH karesine (kullanıcının tepkisi dahil). Rol değişimi ve etiket dönmesi aynı elin kareden kareye avuç merkeziyle eşlenmesinden (en çok 0,2 × genişlik; iki elde iki eşleme denenir). **H7** e1 ve e2'de etiket en az bir kez ters döner, ekran yarısı ataması e1'de 0 kez.

### f. Sessiz AudioEngine aynı süreçte (S3)

`--audio-device 15`, Params genliği 0, switchinterval 1 ms (Faz 1), 10 dk serbest hareket + aralarda tarayıcı. **O2 sonrası (Emir'in isteği 3):** O2'de nabız çıkarım içinde max 19,29 ms (ses tamponu ~22 ms). Rapor ses callback'inin gecikmesini (aralık − blok süresi) nabızla aynı ayrımla verir (aralık bir çıkarımla çakışıyorsa "içinde"; p50 / p95 / max ve > 5 / 10 / 15 / 20 ms sayıları), her > 20 ms aralığı ve kayıp olayını çakıştığı en uzun çıkarım ve UI turuyla listeler; `--pulse-reference` ile nabızlı bir çalıştırmanın (O2) rakamları aynı bölümde yan yana. **GIL nabzı kapalı** (`--audio-device` verilince varsayılan). **Uygulama (B):** Faz 1'in `AudioEngine` + `StatsCollector`'ı hand_probe sürecinde, başlangıç Params genliği 0; rapor ve `.npz/.json` Faz 1'inki (`data\faz2\engine_hands-<label>_*`, `engine_probe --reanalyze` okur). Ölçüt Faz 1'inki: LOST ≤ 3, olay, > 20 ms aralık. Aşılırsa ayrı ses süreci tetikleyicisi (plan-faz0-faz1 Bölüm 6) Faz 3'ten önce bilinir. **H8** MediaPipe çıkarım boyunca GIL'i bırakır (nabız: çıkarım içi gecikme çıkarım dışıyla aynı mertebe; f: LOST ≤ 3).

### Oturumlar

| Oturum | PR | İçerik | Süre |
|---|---|---|---|
| O1 | A | Kurulum, model, testler, ortamın hazırlanması ve işaretlenmesi, Power Line Frequency, serbest çalıştırma (ab nabız), sabit referans adaylarının tespiti, isteğe bağlı kare kaydı | ~40 dk |
| O2 | B | a, b | ~45 dk |
| O3 | B | c, d, Power Line 60 / 50 Hz karşılaştırması, geri yükleme kontrolü | ~60 dk |
| O4 | B | e, f | ~35 dk |

## 9. Bulutta / Windows'ta

- **Bulutta (ölçüm değil):** özellikler, kayıt, analiz, zaman damgası, kamera thread'i sahte capture ile, model indirme + hash, gerçek HandLandmarker (boş ve örnek görüntüler: API, GIL bırakma, LIVE_STREAM callback'i), sahte kamera + sanal ekranla `hand_probe` uçtan uca, kayıtlı karelerde üç mod karşılaştırması; (B) senaryo durum makinesi ve komutlar, titreme / spektrum ve el kaybı analizi sentetik kayıtlarla, pozlama ayarı ve geri yükleme sahte capture ile, `--compare` kuralları, sessiz AudioEngine raporu ses kartı olmadan.
- **Windows'ta test edilecek:** kamera ve ayarların okunması, gerçek fps ve süreler, pencere ve ekran ölçekleme, etiketin doğruluğu, sabit referansın tespiti, (B) senaryo şeridi ve komutlar, pozlama ayarları ve geri yükleme, 720p, Power Line 50 Hz'in kalıcılığı, sessiz AudioEngine ile LOST.

## 10. Faz sonunda

olcumler.md "Faz 2 özeti": ne ölçüldü, sonuç (çıkarım, fps, titreme A/B/C, vibrato, 720p, pozlama, kayıp/etiket, GIL/LOST), hipotezlerin durumu, sıradaki adım (Faz 3).
