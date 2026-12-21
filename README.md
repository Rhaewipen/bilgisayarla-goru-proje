# Akıllı Telefon Fotoğrafından Satranç Pozisyonu Tanıma

Telefonla çekilmiş bir satranç tahtası fotoğrafından pozisyonu bulup **FEN** koduna çeviren bir bilgisayarla görü sistemi. Sonuç oynanabilir bir tahtada gösteriliyor, Stockfish ile analiz ediliyor ve konumun geçtiği ustalar maçları listeleniyor.

**Giresun Üniversitesi · Bilgisayar Mühendisliği** · BİLM-437 Bilgisayarla Görü ve Görüntü Tanıma, final projesi (2026/2027 Güz)
Emre Bektaş · 230706026

<p align="center">
  <img src="docs/gorseller/mobil_1.jpg" width="230">
  <img src="docs/gorseller/mobil_2.jpg" width="230">
  <img src="docs/gorseller/mobil_3.jpg" width="230">
</p>

## Nasıl çalışıyor?

Görev **nesne tespiti** olarak ele alındı: her taş bir sınırlayıcı kutu ve 12 sınıftan biri (6 tür × 2 renk) olarak bulunuyor. Tahtanın dört köşesini ayrı bir model buluyor. Bulunan kutular klasik geometriyle karelere yerleştiriliyor.

1. **Fotoğraf:** telefon kamerası ya da galeri, herhangi bir açı.
2. **Taş tespiti:** YOLO26s, 12 sınıf, 1024 px giriş.
3. **Köşe tespiti:** YOLO26n, 1 sınıf, 640 px giriş.
4. **Geometri:** dört köşeden homografi, X-köşelerle ızgara oturtma, taş tabanına göre kareye atama, renk paritesi ve taş yerleşimiyle yön seçimi, satranç kurallarıyla düzeltme.
5. **FEN:** oynanabilir tahta, Stockfish analizi, maç arama.

<p align="center"><img src="docs/gorseller/ornek_tahminler.jpg" width="760"></p>

## Sonuçlar

ChessReD2K test bölümü (306 fotoğraf, oyun bazlı bölme):

| Yöntem | Tam doğru FEN | Kare doğruluğu |
|---|---|---|
| Uçtan uca sınıflandırma (ChessReD makalesi) | %15.26 | — |
| YOLO26n + geometri (temel model) | %81.0 | %99.50 |
| YOLO26s + geometri | %92.5 | %99.74 |
| YOLO26s, NMS'li başlık + geometri | %96.1 | %99.81 |
| **Son model** (dış veriler + uyum + kendi takımımız) | **%97.7** | — |

- Başka bir taş takımında (samryan18) köşe modelini genelleştirmek tam doğru FEN oranını **%0.7'den %89.3'e** çıkardı.
- Kendi turnuva takımımızda, kendi fotoğraflarımızla yapılan ince ayar tahta başına hatalı kareyi **6.5'ten 1.88'e** indirdi (8 test fotoğrafı).
- Sunucuda fotoğraf başına süre (ortanca): **560 ms**.

<p align="center">
  <img src="docs/gorseller/karisiklik_matrisi.png" width="380">
  <img src="docs/gorseller/genelleme_map.png" width="440">
</p>

Ayrıntılı sonuçlar, hata analizi ve açıklanabilirlik incelemesi proje raporundadır.

## Mimari

Model kullanıcının bilgisayarındaki bir sunucuda çalışıyor. Mobil ve masaüstü uygulamaları aynı Wi-Fi ağı üzerinden bu sunucuya bağlanıyor. Ön işlemenin tamamı sunucuda yapılıyor, bu yüzden eğitimdekiyle birebir aynı.

<p align="center"><img src="docs/gorseller/mimari.png" width="760"></p>

## Klasörler

```
sunucu/     FastAPI sunucusu: model (ONNX Runtime), geometri hattı, Stockfish, PGN maç dizini
masaustu/   Windows uygulaması (Python + tkinter)
mobil/      Android + iOS uygulaması (Expo / React Native)
egitim/     Google Colab eğitim defterleri
docs/       README görselleri
```

Eğitim defterleri, raporda anlatılan dört aşamayı izliyor:

| Defter | Aşama |
|---|---|
| `egitim/satranc_fen_colab.ipynb` | 1 · İlk eğitim (ChessReD2K), test değerlendirmesi, ONNX/TFLite dışa aktarma |
| `egitim/ek_yon_ve_nms.ipynb` | Yön ayarı ve NMS'li başlıkla dışa aktarma |
| `egitim/genelleme_colab.ipynb` | 2 · Roboflow/Kaggle taş setleriyle genelleştirme |
| `egitim/uyum_kose_colab.ipynb` | 3 · Köşe uyumu: köşe setleri, sentetik tahtalar, samryan18 sözde etiketleri |
| `egitim/kendi_takim_colab.ipynb` | 4 · Kendi takımımızın fotoğraflarıyla ince ayar |
| `egitim/dizilimler.html` | Kendi fotoğraflarımız için kurulan 10 rastgele dizilim |

## Hızlı başlangıç

1. Python 3.10+ kur. `sunucu` ve `masaustu` klasörlerinde `pip install -r requirements.txt` çalıştır.
2. Eğitilmiş model dosyalarını (`model_meta.json`, `pieces_kendi_nms.onnx`, `corners_uyum.onnx`) `sunucu/model/` klasörüne koy. Model dosyaları boyutları nedeniyle depoda yok.
3. `sunucu/sunucu_baslat.bat` ile sunucuyu başlat, ardından `masaustu/uygulama_baslat.bat` ile masaüstü uygulamasını aç.
4. Mobil uygulama için `mobil/mobil_baslat.bat` (Expo Go ile) ya da APK kullan. İlk açılışta bilgisayarın IP adresini yaz.

Stockfish kurulumu, PGN maç veritabanı, APK derleme ve sunucu uç noktaları dahil ayrıntılı anlatım: [KURULUM.md](KURULUM.md)

## Veri setleri

- **ChessReD2K:** A. Masouris and J. C. van Gemert, "End-to-End Chess Recognition," VISAPP 2024. Veri: [data.4tu.nl](https://data.4tu.nl/datasets/99b5c721-280b-450b-b058-b2900b69a90f) (CC BY-NC-SA 4.0)
- **samryan18 Chess Board Dataset:** [github.com/samryan18/chess-dataset](https://github.com/samryan18/chess-dataset) (MIT)
- **Roboflow Universe** taş ve köşe setleri, sentetik tahtalar ve kendi turnuva takımımızın fotoğrafları

## Lisans notları

- Model ChessReD (CC BY-NC-SA 4.0) ile eğitildiği için yalnızca **ticari olmayan** amaçlarla kullanılabilir.
- Taş görselleri: cburnett seti, Colin M.L. Burnett, GPLv2+.
- python-chess ve Stockfish: GPLv3. Stockfish ayrıca indirilir.
- chess.js: BSD-2. Expo / React Native: MIT.
