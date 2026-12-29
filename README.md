# BitScope Micro MCP — osiloskobu konuşarak kullanın

**Bu nedir?** BitScope Micro (BS05), bilgisayara USB ile takılan küçük bir osiloskoptur:
bir devredeki gerilimin zamanla nasıl değiştiğini ölçer. Bu depo, o kartı bir yapay zekâ
uygulamasına bağlayan küçük bir programdır (bir "MCP sunucusu"). Kurduktan sonra
düğmelerle, menülerle uğraşmazsınız; ne istediğinizi kendi dilinizde yazarsınız, yapay zekâ kartı
sizin yerinize kullanır: sinyali yakalar, frekansını ve gerilimini ölçer, grafiğini çizer,
CSV'ye kaydeder, kartın dahili sinyal üretecini çalıştırır.

Hangi dilde yazdığınız yapay zekâya bağlıdır; Türkçe yazmak zorunda değilsiniz. Bu
sunucunun araç adları, açıklamaları ve hata iletileri Türkçedir. Biz yalnızca Türkçe
istemlerle denedik.

**Yalnızca Claude'a özgü değildir.** [MCP](https://modelcontextprotocol.io) açık bir
standarttır; bu sunucu, MCP destekleyen diğer yapay zekâ uygulamalarıyla da (stdio
üzerinden MCP sunucusu çalıştırabilen herhangi bir istemciyle) kullanılabilir. Biz
[Claude Desktop](https://claude.ai/download) ile denedik; başka bir MCP istemcisinde
kurulum adımları o uygulamanın belgelerine göre yapılır.

![Tek bir cümleyle gerçek BitScope Micro kartından alınan ölçüm: solda Claude sohbeti ve ölçüm tablosu, sağda 1 kHz sinüs grafiği](docs/claude_ornek_sohbet.png)

**Yukarıdaki ekran görüntüsü gerçektir:** gerçek bir BitScope Micro kartıyla, yapay
zekâya (burada Claude) yazılan **tek bir cümleyle** alındı. Yazılan cümle aynen şuydu:

> "BitScope ile 1 kHz sinüs üret, A kanalından ölç ve grafiğini görsel olarak göster"

Osiloskopta hiçbir ayara elle dokunulmadı; gerilim aralığını, zaman penceresini ve
tetiklemeyi yazılım (otomatik ayar) kendisi seçti; yapay zekâ sonucu tabloya döktü
(1000,0 Hz; 3,30 V tepeden tepeye) ve grafiği gösterdi. Tek ön hazırlık: kartın L4 çıkışını CH A girişine bağlayan kablo.

![BitScope Micro (BS05), BNC prob adaptörü, USB kablosu ve test klipsleri](docs/bitscope_micro_takim.jpg)

*BitScope Micro (BS05), BNC prob adaptörü, USB kablosu ve test klipsleri.*

**Örnek istemler** (yapay zekâya aynen ya da kendi dilinizde yazabilirsiniz):

- "BitScope ile 1 kHz sinüs üret, A kanalından ölç ve grafiğini görsel olarak göster."
  *(gerçek kartta çalıştırıldı; yukarıdaki ekran görüntüsü bu istemin sonucudur —
  L4 → CH A kablosu gerekir)*
- "CH A'daki sinyalin frekansını ve tepeden tepeye gerilimini ölç."
- "Sinyali tanımıyorum; otomatik ayar yap ve grafiğini göster."
- "Son yakalamayı olcum1.csv olarak kaydet."

## ⚠️ Güvenlik uyarısı — önce bunu okuyun

- **Analog girişler (CH A, CH B), doğrudan bağlantı: en çok −7,5 V … +10,8 V.** Örneğin
  9 V pil ya da ±5 V'luk bir ses devresi ölçülebilir. Daha yüksek gerilimler için 10:1
  prob gerekir (resmî ölçekli aralık −75 V … +108 V); satıcı belgeleri 12 V'un üstü için
  10:1 prob kullanılmasını söyler.
- **Lojik girişler (L0–L5): yalnızca 3,3 V / 5 V lojik seviyeleri** (CMOS, TTL uyumlu).
- **Şebeke gerilimini (220/230 V priz) ve yüksek gerilimi ASLA ölçmeyin.** 230 V şebekenin
  tepe değeri yaklaşık 325 V'tur; bu, 10:1 probla ölçülebilen aralığın bile çok üstündedir.
  Prize takılı cihazların içini, güç kaynaklarının şebeke tarafını, flaş/CRT/mikrodalga
  devrelerini ölçmeyin. Kartın USB tarafından yalıtımlı olduğu belirtilmemiştir; yalıtımsız
  varsayın. Ölümcül elektrik çarpması, yangın ve bilgisayarın bozulması riski vardır.
- **Bu yazılımın ölçüm aralığı:** yazılım şimdilik analog girişlerde **−5,5 V … +8 V**
  arasını ölçecek biçimde ayarlanır (sürücünün güvenli aralığı). Bu, kartın resmî
  aralığının tamamı değildir; sinyal bu aralığın dışına çıkarsa ölçüm kırpılır.
- Giriş empedansı: analog 1 MΩ / 20 pF, lojik 100 kΩ / 5 pF.
- Kartın şasesi (GND) USB üzerinden bilgisayarınızın şasesine bağlıdır. GND ucunu yalnızca
  ölçtüğünüz devrenin şasesine bağlayın; gerilim taşıyan bir noktaya bağlamak kısa devre
  yapar.
- Sinyal ve saat üreteci 0–3,3 V çıkış verir; çıkışı başka bir çıkışa ya da besleme
  hattına bağlamayın.

Yukarıdaki gerilim ve empedans değerlerinin kaynağı BitScope'un kendi belgeleridir: MP01
"Mixed Signal Probe Adapter" veri sayfası
(<https://www.farnell.com/datasheets/1868040.pdf>) ve BS05 özellik tablosu.

**Resmî ürün değildir, garanti yoktur.** Bu proje BitScope firmasına ait değildir, onunla
bağlantılı ya da onun tarafından onaylanmış değildir; bir bireyin hobi çalışmasıdır.
"Olduğu gibi", hiçbir garanti verilmeden sunulur; kullanımından doğacak zarardan
kullanıcı sorumludur. Ölçümler **kalibre edilmemiştir**; kesinlik gerektiren işlerde
kullanmayın.

## English summary

An unofficial [MCP](https://modelcontextprotocol.io) server that lets an AI assistant
operate a **BitScope Micro (BS05)** USB oscilloscope in natural language (any language
the AI understands; only Turkish prompts were tested).
Works with any MCP client that supports stdio servers; tested with Claude Desktop.
Tool names, descriptions and messages are in **Turkish**.
Tools: capture (analog A/B, logic L0–L7), autoset, frequency/voltage measurements, PNG
plot, CSV export, waveform generator and clock generator.
Built on the unmodified [scopething](https://github.com/jonathanhogg/scopething) driver
(BSD 2-Clause). Python 3.10+, pyserial, numpy, matplotlib.
The screenshot at the top is a real session: one sentence, here in Turkish ("generate a 1 kHz
sine, measure it on channel A and show the plot") produced the table and the plot.
Tested on a single BS05 board on Windows 10 only; see "Doğrulama durumu" for what was
tested. Analog inputs: −7.5 V to +10.8 V direct (−75 V to +108 V with a 10:1 probe);
logic inputs: 3.3 V / 5 V levels. Never connect mains voltage.
The board also works without AI using BitScope's own DSO software; see the BitScope Micro
support page (BitScope DSO and product documentation): <https://support.bitscope.com/X37HPRRV/>
Not affiliated with BitScope. No warranty.

## BitScope'un kendi yazılımı (BitScope DSO)

Bu kart yapay zekâ olmadan da, BitScope'un kendi ücretsiz yazılımı **BitScope DSO** ile
normal bir osiloskop olarak kullanılabilir. Yazılım ve ürün belgeleri BitScope Micro
destek sayfasındadır: <https://support.bitscope.com/X37HPRRV/>

![BitScope DSO 3.0 ekranı: solda sinyal üreteci, ortada osiloskop görünümünde sinüs dalgası](docs/bitscope_dso.png)

*BitScope'un kendi yazılımı BitScope DSO 3.0'ın ekranı: solda sinyal üreteci (4 kHz sinüs),
ortada osiloskop görünümü (CH A'da sinüs dalgası), altta zaman tabanı ve kanal ayarları.*

BitScope DSO ile bu sunucu aynı anda çalışamaz (seri portu aynı anda yalnızca bir program
açabilir); birini kullanırken diğerini kapatın.

## Doğrulama durumu

Abartmamak için açıkça: bu yazılım **tek bir BitScope Micro BS05 kartında, tek bir
Windows 10 bilgisayarda** denendi. Başka kartlarda ve sistemlerde aynı sonucu vereceği
kanıtlanmış değildir.

**Deneme ortamı:** Windows 10 (10.0.19045), Python 3.11.2, pyserial 3.5, mcp 1.30.0,
numpy 2.4.6, matplotlib 3.11.2; kartın revizyon yanıtı `BS000501`.

**Doğrulandı (tek kartta, bu ortamda):**

| Ne | Sonuç |
|---|---|
| `donanim_testi.bat` (çift tıklama) | Kurulum + 12 cihaz adımının 12'si başarılı; toplam yaklaşık 17–20 sn |
| Seri bağlantı | Kart 9600, 115200, 57600, 38400 ve 19200 hızlarının hepsinde yanıt verdi; yanıt biçimi sürücünün beklediğiyle aynı |
| Yakalama | Tek analog kanal, A+B birlikte ve lojik yakalama çalıştı (her biri yaklaşık 0,3 sn) |
| Sinyal üreteci çıkış pini | **L4** (L4 → CH A kablosuyla ölçüldü) |
| 1 kHz sinüs, 0–3,3 V | 1000,06 Hz ve 3,30 V tepeden tepeye ölçüldü |
| 2,5 kHz üçgen, 0,5–2,5 V | 2499,72 Hz ve 0,51–2,48 V ölçüldü |
| Tetikleme, `otomatik_ayar`, `grafik`, `kaydet_csv` | Çalıştı; otomatik ayar aralığı ve pencereyi doğru seçti |
| Claude Desktop | Sunucu `claude_desktop_config.json` ile eklendi; araçlar bir Claude sohbetinden gerçek kartla çağrıldı |

Aynı ölçümün `grafik` aracıyla çizilen hâli (kartın kendi ürettiği 1 kHz, 0–3,3 V sinüs;
A kanalı, 5 ms pencere; baştaki ekran görüntüsünün sağındaki grafik):

![Gerçek BitScope Micro kartından alınmış 1 kHz sinüs ölçümü](docs/ornek_1khz_sinus.png)

Not: hiçbir şey bağlı değilken giriş yaklaşık 1,67 V okur; bu olağandır, arıza değildir.

Otomatik testler (`tests/`) donanım gerektirmez; gerçek sürücü kodunu **sahte bir cihaza**
(`fake_device.py`) karşı çalıştırır. Sahte cihaz, sürücünün ne gönderip ne beklediği
okunarak yazıldı. Bu testler sunucunun mantığını doğrular;
gerçek kartın böyle davrandığını kanıtlamaz.

Bir sorun çıkarsa "Sorun giderme" bölümüne bakın.

## Gerekenler

- Windows (Windows 10'da denendi), Python 3.10 veya üstü
- BitScope Micro (BS05) ve USB kablosu
- MCP destekleyen bir yapay zekâ uygulaması (ör. Claude Desktop)

## Kurulum (Windows)

En kolay yol: <https://github.com/murmor1/bitscope-mcp> sayfasındaki yeşil **Code**
düğmesinden **Download ZIP** ile dosyaları indirip bir klasöre açın, kartı takın ve **`donanim_testi.bat` dosyasına çift tıklayın**.
Bu dosya gereken her şeyi (`.venv` ve paketler) kurar ve kartı dener (ayrıntı: "Donanım
duman testi"). Ardından "Claude Desktop ayarı" bölümüne geçin. Elle kurmak isterseniz:

Aşağıda `<klasör>`, bu dosyaların bulunduğu klasörün tam yoludur
(ör. `C:\Araclar\bitscope-mcp`).

    cd <klasör>
    py -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt

### FTDI sürücüsü ve COM portu

Kart bilgisayara bir FTDI USB-seri dönüştürücü (VID 0403, PID 6001) olarak görünür.

1. Kartı takın. Windows sürücüyü çoğunlukla kendisi kurar; kurmazsa FTDI'nin sitesinden
   **VCP (Virtual COM Port)** sürücüsünü kurun.
2. Aygıt Yöneticisi → **Bağlantı Noktaları (COM ve LPT)** altında "USB Serial Port (COMx)"
   satırını bulun; `COMx` port adınızdır.
3. Sunucu bu portu kendiliğinden bulur. Bilgisayarda birden çok FTDI aygıtı varsa portu
   `BITSCOPE_PORT` ile verin.

**BitScope DSO ([BitScope Micro destek sayfası](https://support.bitscope.com/X37HPRRV/))
ya da portu kullanan başka bir program kapalı olmalıdır**; port aynı
anda yalnızca bir program tarafından açılabilir.

### Karta bağlanmadan deneme (benzetim)

    set BITSCOPE_SIM=1
    .venv\Scripts\python -c "import asyncio,server; print(asyncio.run(server.durum()))"

`'bagli': True, 'benzetim': True` görmelisiniz. Gerçek kartla denemek için
`set BITSCOPE_SIM=` yazıp aynı komutu yineleyin.

## Claude Desktop ayarı

Claude Desktop → Ayarlar → Geliştirici → "Yapılandırmayı Düzenle" ile ya da doğrudan
`%APPDATA%\Claude\claude_desktop_config.json` dosyasını açın ve `mcpServers` içine ekleyin
(JSON'da ters eğik çizgiler çift yazılır):

    {
      "mcpServers": {
        "bitscope": {
          "command": "<klasör>\\.venv\\Scripts\\python.exe",
          "args": ["<klasör>\\server.py"],
          "env": { "BITSCOPE_PORT": "" }
        }
      }
    }

Dosyayı kaydedin, Claude Desktop'ı **tamamen kapatıp** (sistem tepsisindeki simgeden
de çıkın) yeniden açın. Araçlar listesinde "bitscope" görünmelidir.
Kartsız denemek için `env` içine `"BITSCOPE_SIM": "1"` ekleyin.

### MCP destekleyen diğer uygulamalar

Sunucu standart bir stdio MCP sunucusudur. Başka bir MCP istemcisinde, o uygulamanın
"MCP sunucusu ekle" ayarına şu üç bilgiyi girin (ayarın yeri ve biçimi için uygulamanın
kendi belgelerine bakın):

| Alan | Değer |
|---|---|
| Komut (command) | `<klasör>\.venv\Scripts\python.exe` |
| Argüman (args) | `<klasör>\server.py` |
| Ortam değişkenleri (env) | İsteğe bağlı: `BITSCOPE_PORT`, `BITSCOPE_BAUD`, `BITSCOPE_SIM`, `BITSCOPE_DATA_DIR`, `BITSCOPE_LOG` (aşağıdaki tablo) |

## Ortam değişkenleri

| Değişken | Anlamı |
|---|---|
| `BITSCOPE_PORT` | Seri port (ör. `COM5`). Boşsa FTDI 0403:6001 portu otomatik aranır. |
| `BITSCOPE_BAUD` | Seri hız. Boşsa hız ayarlanmaz (aşağıya bakın). |
| `BITSCOPE_SIM` | `1` ise kart yerine sahte cihaz kullanılır (benzetim). |
| `BITSCOPE_DATA_DIR` | `kaydet_csv` dosyalarının yazılacağı klasör. Varsayılan: `<klasör>\yakalamalar`. |
| `BITSCOPE_LOG` | Günlük düzeyi (`INFO`, `DEBUG`). Günlükler yalnızca stderr'e yazılır. |

**Seri hız hakkında:** Çoğunlukla hiçbir şey ayarlamanız gerekmez. Denenen BS05 kartı
9600, 115200, 57600, 38400 ve 19200 hızlarının hepsinde yanıt verdi; yani o kartta seri
hız önemsizdi ve varsayılanla (hız ayarlanmadan) bağlanıldı. Başka kartlar için bu
doğrulanamadı; bu yüzden yedek mekanizma duruyor: `BITSCOPE_BAUD` boşsa önce varsayılan,
yanıt gelmezse sırayla 115200, 57600, 38400, 19200 denenir. Bağlanılan hız `durum`
çıktısında `hiz` alanında görünür.

## Araçlar

| Araç | Ne yapar | Sınırlar |
|---|---|---|
| `durum` | Bağlanır; bağlantıyı, hızı, çalışan üreteci ve görünen portları bildirir. | — |
| `yakala` | Dalga formu yakalar, ölçümleri döndürür. | Pencere 0,001–1000 ms; 50–6000 örnek; analog ölçüm aralığı −5,5..8 V (yazılımın sınırı; kartın resmî giriş aralığı için baştaki güvenlik uyarısına bakın) |
| `otomatik_ayar` | Gerilim aralığını ve pencereyi kendisi bulup yakalar (autoset). | Yaklaşık 3 Hz – 2 MHz periyodik sinyaller |
| `grafik` | Son yakalamanın PNG grafiği. | Önce yakalama gerekir |
| `kaydet_csv` | Son yakalamayı CSV'ye yazar. | Yalnızca veri klasörüne, yalnızca dosya adıyla |
| `sinyal_uret` | Sinüs/üçgen/üstel/kare sinyal üretir. | ≈0,6 Hz – 24 kHz; 0–3,3 V |
| `saat_uret` | 0–3,3 V kare dalga (saat) üretir. | 611 Hz – 20 MHz (40 MHz/N adımları) |
| `durdur` | Üreteçleri durdurur, portu kapatır. | — |

`yakala` hakkında bilinmesi gerekenler:

- Kanallar: `A`, `B` (analog), `L` (L0–L7 lojik hatların hepsi) ya da `L0`..`L7`.
- `A` yakalanırken `L7`, `B` yakalanırken `L6` yakalanamaz; sinyal üreteci çalışırken
  `L4`, saat üreteci çalışırken `L5` yakalanamaz.
- `A` ve `B` birlikte yakalanınca örnekler paylaşılır: kanal başına örnek sayısı ve
  örnekleme hızı yarıya iner.
- Sürücü, cihaz kipine göre örnek sayısını değiştirebilir; gerçek değerler yanıtta yazar.
- En hızlı örnekleme: tek analog kanal 20 MS/s, A+B toplam 10 MS/s, yalnız lojik 40 MS/s.
  5 MS/s üstünde tetik öncesi (ön tetik) kayıt yoktur.
- Ölçüm aralığının (`alt_v`..`ust_v`) dışındaki sinyal kırpılır; yanıttaki `kirpilma`
  alanı bunu bildirir. Varsayılan aralık −0,5..4 V'tur.
- Tetik: kaynak `tetik_kanali` (varsayılan listedeki ilk kanal), eşik `tetik_v`
  (varsayılan aralığın ortası), yön `tetik_yonu`. Tetik gelmezse cihaz
  `tetik_bekleme_ms` sonra kendiliğinden yakalar. Cihazın sayacı tetik bekleme + tetik
  sonrası pencere için toplam ≈0,42 saniyeye izin verir; uzun pencerelerde sunucu tetik
  konumunu ve bekleme süresini buna göre ayarlar ve yanıtta bildirir. **Süresiz tek atış
  bekleme yoktur.**
- Frekans ölçümü pencerede en az iki tam periyot ister; örtüşme (aliasing) şüphesinde
  ve düzensiz kenarlarda uyarı verir. Pencerenin %1'inden kısa darbeler görülmeyebilir.
- `noktalar=100` verilirse yanıta seyreltilmiş dalga örnekleri de eklenir (grafiksiz
  dalga şekli için).

Üreteçler birbirini dışlar: biri çalışırken diğeri başlatılırsa çalışan otomatik
durdurulur (yanıtta bildirilir). Bağlantı koparsa sunucu yeniden bağlandığında üreteci
yeniden başlatır ve bunu `notlar` alanında bildirir.

## Pin bağlantıları

- **Sinyal üreteci çıkışı: L4** — doğrulandı (tek kartta; L4 → CH A kablosuyla ölçüldü).
- **Saat üreteci çıkışı: L5** — doğrulanmadı (sürücü kodundan çıkarım; ölçülmedi).
- Üretilen sinyali ölçmek için ilgili hattı bir kabloyla **CH A** ya da **CH B**
  girişine bağlayın.

Hatların kart üzerindeki fiziksel yeri için BitScope Micro'nun kendi bağlantı şemasına
bakın. Girişlere baştaki güvenlik uyarısında yazan sınırların dışında gerilim uygulamayın.

## Daha fazla örnek istem

Baştaki 1 kHz sinüs örneği (ekran görüntüsü) gerçek kartta çalıştırıldı; aşağıdakiler aynı araçları
kullanır ama her biri ayrı ayrı gerçek kartta denenmedi.

- "BitScope'a bağlan ve durumunu söyle."
- "CH A'daki sinyalin frekansını ve tepeden tepeye gerilimini ölç."
- "Sinyali tanımıyorum; otomatik ayar yap ve grafiğini göster."
- "1 kHz, 0–3 V sinüs üret, CH A'dan ölç ve grafiğini çiz." (L4 → CH A kablosu gerekir)
- "2 kHz, %25 doluluklu saat üret ve doluluk oranını ölç." (L5 → CH A kablosu gerekir;
  L5 pini doğrulanmadı)
- "CH A ve CH B'yi birlikte 10 ms yakala, düşen kenarda 1,5 V'ta tetikle."
- "L0–L3 lojik hatlarını 2 ms yakala ve hangilerinin değiştiğini söyle."
- "Son yakalamayı olcum1.csv olarak kaydet (Türkçe Excel için)."
- "Üreteci durdur ve bağlantıyı kapat."

## Donanım duman testi

Kartı ilk kez taktığınızda, Claude Desktop'a eklemeden önce her şeyin çalıştığını tek
adımda denemek için: **`donanim_testi.bat` dosyasına çift tıklayın.** Komut satırı
gerekmez. Önce BitScope DSO'yu ve Claude Desktop'ı kapatın (port aynı anda tek program
tarafından açılabilir). Üreteç çıkışını (L4) CH A'ya bağlayan kablo isteğe bağlıdır;
kablo yoksa test yine geçer, yalnızca üretilen sinyal ölçümde görünmez.

Dosya sırasıyla şunları yapar: Python'u bulur, `.venv` yoksa oluşturur, paketleri kurar
(ilk seferde internet gerekir), sonra `donanim_testi.py`'yi çalıştırır ve pencereyi açık
bırakır. Port kendiliğinden bulunur; elle vermek için `donanim_testi.bat COM5` yazılabilir
ya da `BITSCOPE_PORT` kullanılır.

Test, sunucunun araçlarını sırayla dener (durum → yakalamalar → sinyal üreteci →
otomatik ayar → grafik → CSV → saat üreteci → durdur). Bir adım başarısız olsa da
sonrakiler denenir; sonunda üreteçler durdurulur ve port kapatılır. Bağlanmadan önce
portu sırayla 9600, 115200, 57600, 38400 ve 19200 hızlarında açıp karta sıfırlama (`!`)
ve revizyon (`?`) komutlarını gönderir, gelen ham baytları kaydeder; bu adım kartta
kalıcı bir şey değiştirmez. Denenen bilgisayarda (paketler kuruluyken) yaklaşık 17–20
saniye sürdü; ilk çalıştırmada paket kurulumu buna eklenir, kart yanıt vermiyorsa birkaç
dakika sürebilir.

Üretilen dosyalar (aynı klasörde, her çalıştırmada baştan yazılır):

| Dosya | İçeriği |
|---|---|
| `donanim_testi_log.txt` | Asıl kayıt: ortam ve sürüm bilgisi, görünen seri portlar, ham seri tanılama, her adımın sonucu, sürücünün gönderdiği/aldığı baytlar (protokol izi) ve sonda özet tablosu ile `GENEL SONUÇ` satırı. Sorun bildirirken bu dosyayı iletin. |
| `donanim_testi_sonuc.json` | Aynı özetin makinece okunur hâli (adım, durum, süre, dönen değer, hata). |
| `donanim_testi_grafik.png` | `grafik` aracının çizdiği son yakalama (oluştuysa). |
| `donanim_testi_kurulum.txt` | Sanal ortam ve paket kurulumunun (pip) çıktısı. |
| `donanim_testi_stderr.txt` | Yalnızca Python beklenmeyen bir hata çıktısı verdiyse oluşur (içeriği kayıt dosyasının sonuna da eklenir). |
| `yakalamalar\donanim_testi.csv` | `kaydet_csv` aracının yazdığı örnek dosya. |

Özet tablosunda `OK` adımın geçtiğini, `HATA` başarısız olduğunu, `ATLANDI` ise önceki
bir sorun yüzünden (ör. bağlantı kurulamadı) hiç denenmediğini gösterir. **Kayıt
dosyaları port adlarını, klasör yolunuzu (dolayısıyla çoğunlukla Windows kullanıcı
adınızı) ve USB aygıtlarının seri numaralarını içerebilir**; herkese açık bir yerde
paylaşmadan önce gözden geçirin. Bu dosyalar `.gitignore` ile depo dışında tutulur. Büyük ikili dökümler
kayıtta kırpılır, dosya yaklaşık 2 MB ile sınırlanır.

Kartsız denemek için (benzetim): `set BITSCOPE_SIM=1` yazıp
`.venv\Scripts\python donanim_testi.py` çalıştırın. `donanim_testi.bat` tek bir
Windows 10 bilgisayarda çift tıklamayla denendi (bkz. "Doğrulama durumu").

## Sorun giderme

- **"BitScope bulunamadı"**: Kablo takılı mı, Aygıt Yöneticisi'nde COM portu görünüyor
  mu, FTDI VCP sürücüsü kurulu mu? `durum` aracı görünen portları listeler; gerekirse
  `BITSCOPE_PORT` verin.
- **"portu açılamadı … Access is denied" / port meşgul**: BitScope DSO, bir seri terminal
  ya da bu sunucunun başka bir kopyası portu tutuyor. Kapatıp yeniden deneyin.
- **"cihazla anlaşılamadı … yanıt yok"**: Önce kartı çıkarıp takın ve portu kullanan
  başka program olmadığına bakın. `BITSCOPE_BAUD`'u boş bırakın (hızlar sırayla denenir);
  olmazsa 115200 ya da 9600 verip deneyin.
- **"Cihaz … sn içinde yanıt vermedi"**: Sunucu portu kapatır ve sonraki çağrıda yeniden
  bağlanır; kilitlenip kalmaz. Sık yineleniyorsa kabloyu/hızı kontrol edin.
- **Hiçbir şey bağlı değilken yaklaşık 1,67 V okunuyor**: Olağandır (boştaki giriş).
- **Ölçüm hep aynı / "tetik gelmedi"**: Prob bağlı mı? Üreteç kullanıyorsanız L4/L5 → CH A
  kablosu takılı mı? `otomatik_ayar` deneyin.
- **`kirpilma` uyarısı**: `alt_v`/`ust_v` aralığını genişletin ya da `otomatik_ayar` kullanın.
- **CSV Excel'de tek sütun görünüyor**: `kaydet_csv`'yi `excel_tr=true` ile çağırın.
- **Araç listesi Claude'da görünmüyor**: Yapılandırma dosyasındaki yolları ve JSON
  sözdizimini kontrol edin; Claude Desktop'ı tamamen kapatıp açın. Ayrıntı için ortama
  `"BITSCOPE_LOG": "DEBUG"` ekleyip Claude Desktop'ın MCP günlüklerine bakın.

## Testler

    .venv\Scripts\python -m pip install -r requirements-dev.txt
    .venv\Scripts\python -m pytest -q

Testler donanım gerektirmez: ölçüm fonksiyonlarının birim testleri, gerçek sürücü +
sahte cihazla araç testleri (sınır değerler, zaman aşımı, iptal, bozuk yankı, hız
denemeleri, CSV yol güvenliği, otomatik ayar) ve sunucuyu stdio üzerinden ayrı süreçte
çalıştıran uçtan uca testler. `tests/test_pty.py` gerçek pyserial'i bir sözde terminal
üzerinden dener ve yalnızca Linux/macOS'ta çalışır (Windows'ta atlanır). Testler şu ana
dek yalnızca Linux'ta çalıştırıldı (Windows'ta pytest çalıştırılmadı).

## Dosyalar

- `server.py` — MCP sunucusu (araçlar, ölçümler, bağlantı yönetimi)
- `surucu.py` — scopething sürücüsünü `sys.path`'i kirletmeden yükler
- `fake_device.py` — benzetim ve testler için sahte BitScope
- `scopething/` — üçüncü taraf sürücü (değiştirilmedi)
- `donanim_testi.bat`, `donanim_testi.py` — gerçek kartla çift tıklamalık duman testi
- `tests/` — pytest testleri
- `docs/claude_ornek_sohbet.png` — baştaki ekran görüntüsü (gerçek kartla Claude sohbeti)
- `docs/ornek_1khz_sinus.png` — aynı ölçümün grafiği (gerçek karttan)
- `docs/bitscope_micro_takim.jpg` — ürün fotoğrafı (kart, BNC adaptörü, kablo, klipsler)
- `docs/bitscope_dso.png` — BitScope DSO ekran görüntüsü
- `LICENSE` — bu deponun kendi kodunun lisansı (MIT)
- `requirements.txt`, `requirements-dev.txt`, `pytest.ini`, `.gitignore`

## Sonraki adımlar (bu sürümde yok)

- Gerçek kartta henüz denenmemiş olanların denenmesi (L5 pini, kare/üstel dalga, MHz
  saat, iptal/zaman aşımı davranışı, başka sistemler)
- Kalibrasyon (sürücüde var; scipy gerektirir, araç olarak sunulmadı)
- UART / I2C / SPI çözümleme (bu sunucuda yok; bu tür işler için BitScope'un kendi
  yazılımı BitScope DSO'ya bakın)
- Süresiz bekleyen tek atış (single-shot) tetik

## Lisans ve kaynaklar

- **Bu deponun kendi kodu** (`scopething/` dışındaki her şey): **MIT lisansı**; metni
  kökteki `LICENSE` dosyasındadır (Copyright (c) 2026 murmor1).
- **`scopething/` dizini** (ayrı lisans): Jonathan Hogg'un
  [scopething](https://github.com/jonathanhogg/scopething) projesinden (commit 7e2b262)
  **değiştirilmeden** kopyalanmıştır ve BSD 2-Clause lisanslıdır; lisans metni
  `scopething/LICENSE` dosyasındadır. Bu yazılımı başkasına verirken o dosyayı koruyun.
- `scopething/vm.py` içindeki yazmaç adları ve açıklamaları BitScope'un VM belirtim
  belgesinden alınmıştır (telif hakkı BitScope'a aittir).
- "BitScope" adı sahibinin markasıdır. Bu proje BitScope firmasıyla bağlantılı değildir.
