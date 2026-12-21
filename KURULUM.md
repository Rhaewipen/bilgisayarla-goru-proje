# Satranç tahtası tanıma: sunucu + masaüstü + mobil uygulama

```
sunucu/     Model (ve mobil için Stockfish) burada çalışır (FastAPI). Fotoğrafı alır, FEN döndürür.
masaustu/   Windows uygulaması: fotoğrafı sunucuya gönderir, dijital tahtayı gösterir.
mobil/      Android + iOS uygulaması (Expo / React Native): aynı sunucuya bağlanır.
```
Uygulamalar modeli kendisi çalıştırmaz; her zaman sunucudaki modeli kullanır. Yeni bir model eğitildiğinde
yalnızca sunucunun `model/` klasörü değişir.

## 1. Kurulum (bir kez)
Python 3.10+ kurulu olmalı (python.org; kurulumda "Add Python to PATH" işaretli).
Komut istemini (cmd) açıp iki klasörde birer kez çalıştır:
```
cd ...\sunucu
pip install -r requirements.txt
cd ...\masaustu
pip install -r requirements.txt
```

## 2. Modeli sunucuya koy
Drive'daki `satranc_proje/mobil_model_kendi` klasörünün **içindeki** şu dosyaları `sunucu/model/` klasörüne kopyala:
`model_meta.json`, `pieces_kendi_nms.onnx`, `corners_uyum.onnx`

## 3. Çalıştır
1. `sunucu/sunucu_baslat.bat` dosyasına çift tıkla (ya da `python sunucu.py`).
   "Model: ... -> http://0.0.0.0:8000" yazısını görünce sunucu hazır. Bu pencere açık kalsın.
   Windows güvenlik duvarı sorarsa **Özel ağlar** için izin ver (telefonun aynı Wi-Fi'dan bağlanabilmesi için).
2. `masaustu/uygulama_baslat.bat` dosyasına çift tıkla (ya da `python satranc.py`).
   Sağ üstte "Sunucu: Bağlı" (yeşil) yazmalı.

## Uygulama
- Üstte **Fotoğraf aç** ve **Kamera**; sağ üstte **Sunucu: Bağlı / Bağlı Değil** (15 saniyede bir kontrol edilir).
  Windows'ta pencere tam ekran açılır.
- **Solda oynanabilir tahta** (tüm satranç kuralları; python-chess): taşı sürükleyip bırak ya da önce taşa
  sonra hedef kareye tıkla. Gidilebilecek kareler noktayla gösterilir; terfide taş seçme menüsü açılır.
  Şah, şah mat, pat ve konum hataları tahtanın altında yazar.
- **Tahtanın altındaki butonlar**: ilk konum, önceki, **tahtayı çevir** (ortadaki yeşil; Lichess'teki gibi
  beyazlar aşağıdaysa siyahları aşağı alır, tersi de; konum değişmez), sonraki, son konum.
  Klavyede Home, ←, →, End ve çevirmek için F de çalışır.
- **Fotoğrafın sağ üstündeki "Yön yanlışsa" butonu**: model tahtanın yönünü yanlış okuduysa konumu 90° çevirir
  (fotoğrafta a1 köşesi yanlış yerdeyse kullan).
  Geri gidip farklı bir hamle oynarsan o noktadan sonraki eski hamleler silinir.
- **Analiz çubuğu (Stockfish)**: tahtanın sağında, Lichess'teki gibi; alttan beyaz, üstten siyah dolar.
  Sırası gelen tarafın en iyi hamlesi tahtada yeşil okla gösterilir.
  Hemen altındaki **aç/kapa düğmesiyle** açılıp kapanır; derinlik, değerlendirme ve en iyi devam tahtanın
  altında yazar. Kurulum: https://stockfishchess.org/download → Windows (AVX2) zip'ini indir, aç, içindeki
  klasörü `masaustu/stockfish/` içine koy. Uygulama .exe dosyasını kendisi bulur.
- **Sağda fotoğraf**; altında ortalı olarak bulma süresi, bulunan taş sayısı ve varsa kural düzeltmeleri.
- **FEN satırı** fotoğrafın altında: tahtada o an görünen konum. Sondaki kopyala butonu FEN'i panoya
  kopyalar. Kutuya bir FEN yapıştırıp Enter'a basarak konum da yükleyebilirsin.
- **Alt panelin solu (1/3) - Hamle sırası ve Rok Atma**: tahtadaki hamleler bu ayarlara göre oynanır.
  Değiştirince hamle geçmişi o konumdan yeniden başlar. Şah ya da kale başlangıç karesinde değilse ilgili
  rok kutusu soluk görünür ve seçilemez.
- **Alt panelin sağı (2/3) - Konumun geçtiği maçlar**: aşağıdaki bölüme bak.
- Sunucu başka bir bilgisayardaysa adresini `masaustu/ayarlar.json` dosyasına yaz:
  `{"sunucu": "http://192.168.1.20:8000"}` (o bilgisayarda `ipconfig` → "IPv4 Address").

## Konumun geçtiği maçlar (pgnmentor)
Tahtadaki konumun hangi ustalar maçında geçtiğini listeler (Lichess'teki "Masters" veritabanı gibi).
1. https://www.pgnmentor.com/files.html sayfasından istediğin dosyaları **tek tek** indir
   (oyuncular ve açılışlar .zip, etkinlikler .pgn; site, toplu indirmeyi ücretli sürümüne ayırıyor).
   Örnek: Carlsen.zip, Kasparov.zip, Candidates2024.pgn, WorldCup2023.pgn.
2. Dosyaları `sunucu/pgn/` klasörüne koy (zip'leri açman gerekmez).
3. `sunucu/pgn_dizinle.bat` dosyasına çift tıkla (ya da `python pgn_veritabani.py`).
   Her maçtaki her konum dizine eklenir: yaklaşık 250 maç/sn (ör. Carlsen 6.600 maç ≈ 30 sn).
   Yeni dosya ekledikçe tekrar çalıştır; yalnız yeni dosyalar işlenir.
4. Sunucuyu yeniden başlat. Tahtadaki konum değiştikçe liste kendiliğinden güncellenir; en üstte konumun
   kaç maçta geçtiği yazar (en fazla 200 maç listelenir). Maçlar, oynayan en yüksek Elo'lu oyuncuya göre
   büyükten küçüğe sıralıdır. Her maç iki satırdır: beyaz kare + beyaz oyuncu, siyah kare + siyah oyuncu;
   yanında sonuç ve tarih, en sağda etkinlik ve konumun geldiği hamle. Yalnız bu liste kayar.
   Bir maça tıklayınca maç o hamleden tahtaya yüklenir; alttaki butonlarla maçı oynatabilirsin,
   Stockfish de her hamleyi değerlendirir. Kendi hamleni oynarsan "maçtan ayrıldın" yazar.
   Eşleşmede hamle sırası da dikkate alınır (paneldeki "Hamle Beyazda/Siyahta").
Not: eşleşme birebir dizilime göredir; fotoğraftan gelen konumda tek bir kare yanlışsa maç bulunmaz.

## Mobil uygulama (Android ve iPhone)
Masaüstüyle aynı işler: kamera ya da galeriden fotoğraf, oynanabilir tahta (dokun-dokun ya da sürükle),
gezinme ve tahtayı çevir butonları, fotoğrafta "Yön yanlışsa" butonu, analiz çubuğu + en iyi hamle oku, sıra/rok ayarı, FEN kopyalama, konumun geçtiği
maçlar. Model, Stockfish ve maç veritabanı bilgisayardaki sunucuda çalışır; telefon yalnızca ekrandır.

**Sunucu tarafı (bir kez):**
1. Yeni `sunucu` klasörünü kopyala; `sunucu` klasöründe `pip install -r requirements.txt` (yalnız `chess` eklendi).
2. Stockfish: mobil analiz sunucuda yapılır. Masaüstü için `masaustu/stockfish/` içine koyduysan sunucu onu
   kendisi bulur; yoksa `sunucu/stockfish/` içine koy. Sunucu açılırken "Stockfish: ..." satırını yazar.
3. `sunucu_baslat.bat` ile başlat. Windows "erişime izin ver" sorarsa **Özel ağlar** için izin ver
   (telefon bilgisayara Wi-Fi üzerinden bağlanır).
4. Bilgisayarın adresini öğren: komut isteminde `ipconfig` → "IPv4 Address" (örn. 192.168.1.20).

**Telefonda deneme (Expo Go ile, en kolay yol):**
1. Bilgisayara Node.js LTS kur: https://nodejs.org (varsayılan ayarlarla).
2. Telefona **Expo Go** uygulamasını kur (Play Store / App Store).
3. `mobil/mobil_baslat.bat` dosyasına çift tıkla (ilk sefer `npm install` birkaç dakika sürer).
   Ekranda bir QR kod çıkar. Windows Node.js için de izin sorarsa yine Özel ağlara izin ver.
4. Android: Expo Go içinden "Scan QR code". iPhone: normal Kamera uygulamasıyla QR'ı okut.
   Telefon ve bilgisayar **aynı Wi-Fi ağında** olmalı.
5. Uygulama ilk açılışta sunucu adresini sorar: 4. adımdaki IP'yi yaz (port 8000 kendiliğinden eklenir).
   Sonra değiştirmek için sağ üstteki "Sunucu:" yazısına dokun.
- QR okuttuktan sonra bağlanamıyorsa (okul/yurt ağları bazen engeller): `npx expo start --tunnel`.
- Expo Go "SDK sürümü uyumsuz" derse Expo Go'yu mağazadan güncelle (proje Expo SDK 58).

**Kurulabilir uygulama (isteğe bağlı):**
- Android APK: ücretsiz bir Expo hesabı aç (expo.dev), `mobil` klasöründe
  `npx eas-cli@latest build -p android --profile preview` → derleme Expo'nun sunucularında yapılır,
  sonunda APK indirme bağlantısı verir. APK'yı telefona kurunca Expo Go gerekmez.
- iPhone'a App Store dışında kurmak Apple Developer üyeliği (yıllık ücretli) ister; proje sunumu için
  Expo Go ile çalıştırmak yeterli.
- Not: Uygulama sunucuya `http` ile bağlanır; bu yalnız ev/okul ağı içindir. Sunucuyu internete açmak
  gerekirse (bulut makinesi, `sunucu/Dockerfile`) adres `https://...` olmalıdır.

## Sunucunun uçları (masaüstü ve mobil uygulama bunları kullanır)
- `GET /saglik` → sunucu, model ve maç veritabanı bilgisi
- `GET /oyunlar?fen=...&sira=w|b&limit=100` → konumun geçtiği maçlar (`toplam`, `oyunlar`)
- `GET /oyun/{id}` → bir maçın başlıkları ve hamleleri
- `POST /motor` (JSON `{"fen": ..., "ms": 1000}`) → Stockfish: `metin` (+0.3 / M2), `oran` (beyazın payı 0..1),
  `en_iyi` (UCI), `devam`, `derinlik`
- `POST /analiz` (form alanı `foto`) → `ok`, `hata`, `kutular`, `yönler` (4 yön: `dizilim`, `köşeler`, `düzeltmeler`), `süre_ms`
- Tarayıcıda `http://127.0.0.1:8000/docs` adresinde denenebilir arayüz var.

## İleride
`sunucu/Dockerfile` ile aynı sunucu bir bulut makinesine taşınabilir; uygulamalarda yalnızca adres değişir.

## Lisanslar
Taş görselleri: cburnett seti, Colin M.L. Burnett, GPLv2+ (`masaustu/taslar/LISANS.txt`).
Mobil: Expo / React Native (MIT), kural motoru chess.js (Jeff Hlywa, BSD-2).
Kural motoru: python-chess (Niklas Fiekas), GPLv3. Analiz: Stockfish (ayrıca indirilir), GPLv3.
Model ChessReD (CC BY-NC-SA 4.0), samryan18 (MIT) ve Roboflow setleriyle eğitildi; ticari olmayan kullanım içindir.
