"""BitScope Micro MCP — donanım duman testi (smoke test).

Kullanım:  python donanim_testi.py [PORT]      (Windows'ta: donanim_testi.bat'a çift tıklayın)

server.py'deki araç fonksiyonlarını MCP stdio katmanı olmadan doğrudan çağırır, her
adımı ayrı ayrı dener ve uzaktan hata ayıklamaya yetecek ayrıntıda kayıt tutar:

  donanim_testi_log.txt     insan-okur kayıt + sürücünün DEBUG protokol izi
  donanim_testi_sonuc.json  makinece okunur özet (her adımdan sonra güncellenir)
  donanim_testi_grafik.png  grafik aracının döndürdüğü PNG

Port seçimi: komut satırı argümanı > BITSCOPE_PORT > otomatik (FTDI 0403:6001).
BITSCOPE_SIM=1 ise sahte cihazla çalışır (ham seri tanılama adımı atlanır).
Çıkış kodu: tüm cihaz adımları başarılıysa 0, değilse 1.

Bu betik MCP sunucusu değildir; stdout'a yazması serbesttir.
"""
import asyncio
import collections
import datetime
import faulthandler
import json
import logging
import os
import platform
import sys
import threading
import time
import traceback
from pathlib import Path

KOK = Path(__file__).resolve().parent
CIKTI = Path(os.environ.get("DONANIM_TESTI_CIKTI", "").strip() or KOK)   # (testler için) çıktı klasörü
LOG_YOLU = CIKTI / "donanim_testi_log.txt"
JSON_YOLU = CIKTI / "donanim_testi_sonuc.json"
PNG_YOLU = CIKTI / "donanim_testi_grafik.png"

HAM_HIZLAR = (9600, 115200, 57600, 38400, 19200)
SATIR_SINIRI = 300                # tek DEBUG satırı (ikili döküm) en çok bu kadar karakter
KOMUT_SINIRI = 4000               # komut/yanıt satırları (Issue / Read reply) için üst sınır
DOSYA_SINIRI = 2_000_000          # kayıt dosyasının yaklaşık üst sınırı (bayt)
ADIM_DEBUG_SINIRI = 220_000       # tek adımın DEBUG izi için ayrılan pay (bayt)
SON_SATIR = 60                    # pay aşılınca saklanan son DEBUG satırı sayısı
TOPLAM_BUTCE_S = 360.0            # cihaz adımları için toplam süre bütçesi
BEKCI_PAYI_S = 25.0               # adım sınırının üstüne, sert çıkıştan önceki pay
ORTAM_DEGISKENLERI = ("BITSCOPE_PORT", "BITSCOPE_BAUD", "BITSCOPE_SIM", "BITSCOPE_SIM_KIP", "BITSCOPE_DATA_DIR",
                      "BITSCOPE_LOG", "DONANIM_TESTI_BAT", "PYTHONUTF8", "PYTHONIOENCODING")

T0 = time.monotonic()


# ---- Kayıt ------------------------------------------------------------------------
class Kayit:
    """Kayıt dosyası + konsol. İş parçacıklarından güvenle çağrılabilir."""

    def __init__(self, yol):
        self._kilit = threading.RLock()
        self.dosya = open(yol, "w", encoding="utf-8", newline="\n")
        self.bayt = 0
        self.adim_debug = 0
        self.kesilen = 0                       # bu adımda dosyaya yazılmayan DEBUG satırı
        self.toplam_kesilen = 0
        self.sinir_bildirildi = False
        self.son = collections.deque(maxlen=SON_SATIR)

    @staticmethod
    def _damga():
        return f"{datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3]} +{time.monotonic() - T0:8.3f}s"

    def _dosyaya(self, metin):
        try:
            self.dosya.write(metin + "\n")
            self.dosya.flush()
            self.bayt += len(metin.encode("utf-8", "replace")) + 1
        except Exception:                      # kayıt hatası testi durdurmasın
            pass

    @staticmethod
    def _konsola(metin):
        try:
            sys.stdout.write(metin + "\n")
            sys.stdout.flush()
        except Exception:
            pass

    def yaz(self, metin="", konsol=True):
        """Betiğin kendi satırı (her zaman dosyaya; istenirse konsola)."""
        with self._kilit:
            for satir in str(metin).split("\n"):
                tam = f"{self._damga()} | {satir}"
                self._dosyaya(tam)
                if konsol:
                    self._konsola(tam)

    def debug(self, metin):
        """Protokol izi: yalnızca dosyaya, boyut sınırlarına uyarak."""
        with self._kilit:
            tam = f"{self._damga()} | {metin}"
            boyut = len(tam.encode("utf-8", "replace")) + 1
            dosya_doldu = self.bayt + boyut > DOSYA_SINIRI
            if dosya_doldu or self.adim_debug + boyut > ADIM_DEBUG_SINIRI:
                if dosya_doldu and not self.sinir_bildirildi:
                    self.sinir_bildirildi = True
                    self._dosyaya(f"{self._damga()} | [kayıt] DOSYA SINIRI (~{DOSYA_SINIRI // 1000} kB) AŞILDI: bundan "
                                  f"sonra DEBUG satırları yazılmıyor (her adımın son {SON_SATIR} satırı hariç).")
                elif self.kesilen == 0 and not dosya_doldu:
                    self._dosyaya(f"{self._damga()} | [kayıt] bu adımın DEBUG payı (~{ADIM_DEBUG_SINIRI // 1000} kB) "
                                  f"doldu: aradaki satırlar atlanıyor, son {SON_SATIR} satır adım sonunda yazılacak.")
                self.kesilen += 1
                self.toplam_kesilen += 1
                self.son.append(tam)
                return
            self.adim_debug += boyut
            self._dosyaya(tam)

    def adim_basi(self):
        with self._kilit:
            self.adim_debug, self.kesilen = 0, 0
            self.son.clear()

    def adim_sonu(self):
        """Pay aşıldıysa atlanan satır sayısını ve son satırları yaz."""
        with self._kilit:
            if self.kesilen:
                self._dosyaya(f"{self._damga()} | [kayıt] bu adımda {self.kesilen} DEBUG satırı atlandı; "
                              f"atlananların son {len(self.son)} tanesi (özgün zaman damgalarıyla):")
                for satir in self.son:
                    self._dosyaya("    " + satir)
            self.adim_basi()


class _GunlukIsleyici(logging.Handler):
    """logging kayıtlarını Kayit'a aktarır: DEBUG yalnızca dosyaya (kırpılarak), INFO+ konsola da."""

    def __init__(self, kayit):
        super().__init__(logging.DEBUG)
        self.kayit = kayit

    def emit(self, record):
        try:
            ileti = record.getMessage()
            if record.exc_info:
                ileti += "\n" + "".join(traceback.format_exception(*record.exc_info)).rstrip()
            sinir = KOMUT_SINIRI if ileti.startswith(("Issue", "Read reply")) else SATIR_SINIRI
            if record.levelno <= logging.DEBUG and len(ileti) > sinir:
                ileti = f"{ileti[:sinir]} …[+{len(ileti) - sinir} karakter kırpıldı; toplam {len(ileti)}]"
            ad = record.name.replace("scopething_", "")
            is_parcacigi = "" if record.threadName == "MainThread" else f" ({record.threadName})"
            satir = f"[{record.levelname[:4]} {ad}{is_parcacigi}] {ileti}"
            if record.levelno <= logging.DEBUG:
                self.kayit.debug(satir.replace("\n", "\\n"))
            else:
                self.kayit.yaz(satir, konsol=True)
        except Exception:
            pass


# ---- Sonuçlar ve bekçi --------------------------------------------------------------
class Kosu:
    """Çalıştırmanın tüm durumu (bekçi iş parçacığı da buradan özet yazar)."""

    def __init__(self):
        self.kayit = None
        self.baslangic = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        self.ortam = {}
        self.port = None
        self.port_kaynagi = None
        self.sim = os.environ.get("BITSCOPE_SIM", "").strip() == "1"
        self.sonuclar = []           # [{"adim", "durum", "sure_s", "not", "deger", "hata_turu", "hata", "traceback"}]
        self.plan = []               # sırayla tüm adım adları
        self.bagli = False
        self.yakalama_var = False
        self.bitti = False
        self._kilit = threading.RLock()
        self._bekci_adim = None
        self._bekci_son = None

    # -- sonuç kaydı ---------------------------------------------------------------
    def ekle(self, adim, durum, sure=0.0, notu="", deger=None, hata=None, tb=None, cihaz=True):
        kayit = {"adim": adim, "durum": durum, "sure_s": round(sure, 3), "not": notu, "cihaz_adimi": cihaz,
                 "deger": kisalt(deger), "hata_turu": type(hata).__name__ if isinstance(hata, BaseException) else None,
                 "hata": None if hata is None else str(hata), "traceback": tb}
        with self._kilit:
            self.sonuclar.append(kayit)
        self.json_yaz()
        return kayit

    def genel(self):
        with self._kilit:
            cihaz = [s for s in self.sonuclar if s["cihaz_adimi"]]
            eksik = [a for a in self.plan if a not in {s["adim"] for s in self.sonuclar}]
        ok = sum(s["durum"] == "ok" for s in cihaz)
        hata = sum(s["durum"] == "hata" for s in cihaz)
        atlandi = sum(s["durum"] == "atlandı" for s in cihaz) + len(eksik)
        basarili = bool(cihaz) and hata == 0 and atlandi == 0
        return basarili, ok, hata, atlandi, eksik

    def json_yaz(self, tamam=False):
        basarili, ok, hata, atlandi, eksik = self.genel()
        veri = {"baslangic": self.baslangic, "tamamlandi": tamam, "benzetim": self.sim, "port": self.port,
                "port_kaynagi": self.port_kaynagi, "sure_s": round(time.monotonic() - T0, 3),
                "genel_sonuc": ("BAŞARILI" if basarili else "BAŞARISIZ") if tamam else "SÜRÜYOR",
                "cikis_kodu": (0 if basarili else 1) if tamam else None,
                "sayilar": {"ok": ok, "hata": hata, "atlandı": atlandi}, "calismayan_adimlar": eksik,
                "kesilen_debug_satiri": self.kayit.toplam_kesilen if self.kayit else 0,
                "ortam": self.ortam, "adimlar": self.sonuclar}
        try:
            gecici = JSON_YOLU.with_suffix(".json.tmp")
            gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1, default=repr), encoding="utf-8")
            os.replace(gecici, JSON_YOLU)
        except Exception as e:
            if self.kayit:
                self.kayit.yaz(f"[uyarı] JSON yazılamadı: {type(e).__name__}: {e}", konsol=False)

    # -- özet ----------------------------------------------------------------------
    def ozet_yaz(self):
        with self._kilit:
            if self.bitti:
                return self.genel()[0]
            self.bitti = True
        k = self.kayit
        basarili, ok, hata, atlandi, eksik = self.genel()
        for ad in eksik:
            self.ekle(ad, "atlandı", notu="çalıştırılamadı (test erken sonlandı)")
        k.yaz("")
        k.yaz("=" * 100)
        k.yaz("ÖZET")
        k.yaz("=" * 100)
        k.yaz(f"{'ADIM':<24} {'SONUÇ':<8} {'SÜRE':>8}  NOT")
        k.yaz("-" * 100)
        for s in self.sonuclar:
            etiket = {"ok": "OK", "hata": "HATA", "atlandı": "ATLANDI"}.get(s["durum"], s["durum"])
            notu = s["not"] or ""
            if s["durum"] == "hata" and s["hata"]:
                notu = (notu + " — " if notu else "") + f"{s['hata_turu'] or 'hata'}: {s['hata']}"
            notu = " ".join(notu.split())
            k.yaz(f"{s['adim']:<24} {etiket:<8} {s['sure_s']:>7.2f}s  {notu[:400]}")
        k.yaz("-" * 100)
        k.yaz(f"Cihaz adımları: {ok} başarılı, {hata} hatalı, {atlandi} atlandı.   Toplam süre: "
              f"{time.monotonic() - T0:.1f} s.   Kip: {'BENZETİM (sahte cihaz)' if self.sim else 'GERÇEK DONANIM'}"
              f"   Port: {self.port or '-'}")
        if self.kayit.toplam_kesilen:
            k.yaz(f"Not: kayıt boyutu sınırı nedeniyle {self.kayit.toplam_kesilen} DEBUG satırı dosyaya yazılmadı.")
        if basarili:
            k.yaz("GENEL SONUÇ: BAŞARILI — tüm cihaz adımları geçti." + (" (BENZETİM: gerçek kart denenmedi!)" if self.sim else ""))
        else:
            k.yaz("GENEL SONUÇ: BAŞARISIZ — " + (f"{hata} adım hatalı" if hata else "hatalı adım yok")
                  + (f", {atlandi} adım atlandı" if atlandi else "") + ". Ayrıntı yukarıda; bu dosyayı "
                  "(donanim_testi_log.txt) ve donanim_testi_sonuc.json dosyasını iletin.")
        self.json_yaz(tamam=True)
        return basarili

    # -- bekçi: olay döngüsü ya da bir sistem çağrısı takılırsa bile kayıt tamamlansın ----
    def bekci_kur(self, adim, saniye):
        with self._kilit:
            self._bekci_adim, self._bekci_son = adim, time.monotonic() + saniye

    def bekci_kapat(self):
        with self._kilit:
            self._bekci_adim = self._bekci_son = None

    def bekci_baslat(self):
        threading.Thread(target=self._bekci, name="bekci", daemon=True).start()

    def _bekci(self):
        while True:
            time.sleep(0.5)
            with self._kilit:
                adim, son = self._bekci_adim, self._bekci_son
            if adim is None or time.monotonic() < son:
                continue
            k = self.kayit
            try:
                k.yaz(f"[BEKÇİ] '{adim}' adımı sert süre sınırını aştı: süreç takılmış görünüyor (olay döngüsü ya da "
                      "bir sistem çağrısı bloklanmış). Tüm iş parçacıklarının yığın izi aşağıda; test sonlandırılıyor.")
                k.adim_sonu()
                faulthandler.dump_traceback(file=k.dosya, all_threads=True)
                k.dosya.flush()
                if adim not in {s["adim"] for s in self.sonuclar}:
                    self.ekle(adim, "hata", sure=0.0, notu="TAKILDI: sert süre sınırı aşıldı (bekçi sonlandırdı)",
                              hata=TimeoutError("adım takıldı; süreç bekçi tarafından sonlandırıldı"))
                self.ozet_yaz()
            finally:
                cik(1)


def cik(kod):
    """Kayıtları boşaltıp hemen çık (takılı iş parçacıkları süreç çıkışını bekletmesin)."""
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(kod)


# ---- Yardımcılar ------------------------------------------------------------------
def kisalt(v, derinlik=0):
    """Dönen değeri JSON'a/kayda sığacak biçimde kısalt (uzun listeler ve metinler kırpılır)."""
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        return v if len(v) <= 1500 else v[:1500] + f"…[+{len(v) - 1500}]"
    if isinstance(v, (bytes, bytearray)):
        return f"<{len(v)} bayt: {bytes(v[:24]).hex(' ')}{'…' if len(v) > 24 else ''}>"
    if derinlik > 8:
        return repr(v)[:200]
    if isinstance(v, dict):
        return {str(a): kisalt(d, derinlik + 1) for a, d in v.items()}
    if isinstance(v, (list, tuple)):
        azami = 64 if all(isinstance(x, (int, float)) or x is None for x in v) else 24
        kisa = [kisalt(x, derinlik + 1) for x in v[:azami]]
        if len(v) > azami:
            kisa.append(f"…(+{len(v) - azami} öğe daha)")
        return kisa
    return repr(v)[:400]


def guzel(v):
    return json.dumps(kisalt(v), ensure_ascii=False, indent=1, default=repr)


def surum(paket):
    try:
        from importlib.metadata import version
        return version(paket)
    except Exception as e:
        return f"YOK ({type(e).__name__}: {e})"


def portlari_listele(k):
    """comports() çıktısının tamamını kayda yaz; port sözlüklerinin listesini döndür."""
    try:
        from serial.tools.list_ports import comports
        portlar = list(comports())
    except Exception as e:
        k.yaz(f"[portlar] comports() çağrılamadı: {type(e).__name__}: {e}")
        k.yaz(traceback.format_exc().rstrip(), konsol=False)
        return []
    liste = []
    if not portlar:
        k.yaz("[portlar] Bilgisayarda HİÇ seri port görünmüyor (kablo takılı mı? FTDI VCP sürücüsü kurulu mu?).")
    for p in portlar:
        bilgi = {ad: getattr(p, ad, None) for ad in ("device", "name", "description", "hwid", "vid", "pid",
                                                    "serial_number", "manufacturer", "product", "location", "interface")}
        liste.append(bilgi)
        vidpid = (f"{p.vid:04x}:{p.pid:04x}" if p.vid is not None and p.pid is not None else "-")
        ftdi = "  <== FTDI 0403:6001 (BitScope olabilir)" if (p.vid, p.pid) == (0x0403, 0x6001) else ""
        k.yaz(f"[portlar] {p.device}: açıklama={p.description!r} hwid={p.hwid!r} vid:pid={vidpid} "
              f"seri_no={p.serial_number!r} üretici={p.manufacturer!r} ürün={getattr(p, 'product', None)!r} "
              f"konum={getattr(p, 'location', None)!r}{ftdi}")
    return liste


def ortam_yaz(kosu):
    k = kosu.kayit
    k.yaz("=" * 100)
    k.yaz("BitScope Micro MCP — DONANIM DUMAN TESTİ")
    k.yaz("=" * 100)
    k.yaz(f"Tarih/saat      : {kosu.baslangic}")
    k.yaz(f"Python          : {sys.version.replace(chr(10), ' ')}")
    k.yaz(f"Python yolu     : {sys.executable}")
    k.yaz(f"Platform        : {platform.platform()} | {platform.machine()} | sys.platform={sys.platform}")
    k.yaz(f"Betik klasörü   : {KOK}")
    k.yaz(f"Çalışma klasörü : {os.getcwd()}")
    k.yaz(f"Kodlamalar      : stdout={getattr(sys.stdout, 'encoding', None)} dosya_sistemi={sys.getfilesystemencoding()} "
          f"utf8_modu={sys.flags.utf8_mode}")
    k.yaz(f"Komut satırı    : {sys.argv!r}")
    surumler = {p: surum(p) for p in ("pyserial", "mcp", "numpy", "matplotlib")}
    k.yaz("Paketler        : " + ", ".join(f"{a} {s}" for a, s in surumler.items()))
    degiskenler = {ad: os.environ.get(ad) for ad in ORTAM_DEGISKENLERI}
    k.yaz("Ortam değişkenleri: " + ", ".join(f"{a}={d!r}" for a, d in degiskenler.items()))
    kurulum = CIKTI / "donanim_testi_kurulum.txt"
    if kurulum.exists():
        try:
            satirlar = kurulum.read_text(encoding="utf-8", errors="replace").splitlines()
            k.yaz(f"Kurulum kaydı   : {kurulum.name} ({len(satirlar)} satır); son satırlar:", konsol=False)
            for satir in satirlar[-6:]:
                k.yaz("    " + satir[:300], konsol=False)
        except Exception as e:
            k.yaz(f"Kurulum kaydı okunamadı: {e}", konsol=False)
    k.yaz("-" * 100)
    k.yaz("Seri portlar (serial.tools.list_ports.comports):")
    portlar = portlari_listele(k)
    kosu.ortam = {"python": sys.version, "python_yolu": sys.executable, "platform": platform.platform(),
                  "sys_platform": sys.platform, "paketler": surumler, "ortam_degiskenleri": degiskenler,
                  "portlar": portlar, "argv": sys.argv}
    return portlar


def port_sec(kosu, portlar):
    """Komut satırı argümanı > BITSCOPE_PORT > otomatik (FTDI 0403:6001)."""
    k = kosu.kayit
    arg = sys.argv[1].strip() if len(sys.argv) > 1 else ""
    ortam = os.environ.get("BITSCOPE_PORT", "").strip()
    if arg:
        kosu.port, kosu.port_kaynagi = arg, "komut satırı argümanı"
    elif ortam:
        kosu.port, kosu.port_kaynagi = ortam, "BITSCOPE_PORT"
    else:
        ftdi = [p["device"] for p in portlar if (p["vid"], p["pid"]) == (0x0403, 0x6001)]
        if ftdi:
            kosu.port, kosu.port_kaynagi = ftdi[0], "otomatik (FTDI 0403:6001)"
            if len(ftdi) > 1:
                k.yaz(f"[port] Birden çok FTDI portu var: {ftdi}; ilki kullanılacak.")
        else:
            kosu.port, kosu.port_kaynagi = None, "otomatik (FTDI 0403:6001 bulunamadı)"
    if kosu.sim:
        k.yaz("[port] BENZETİM modu (BITSCOPE_SIM=1): gerçek port kullanılmayacak, sahte cihaz çalışacak.")
    else:
        k.yaz(f"[port] Seçilen port: {kosu.port or 'YOK'}   (kaynak: {kosu.port_kaynagi})")
        if kosu.port and portlar and kosu.port.upper() not in {p["device"].upper() for p in portlar}:
            k.yaz(f"[port] UYARI: {kosu.port} yukarıdaki port listesinde görünmüyor.")
    if kosu.port:
        os.environ["BITSCOPE_PORT"] = kosu.port      # server.py içe aktarılırken okunur
    else:
        os.environ.pop("BITSCOPE_PORT", None)


# ---- Ham seri tanılama (yalnızca pyserial; sunucudan bağımsız) -------------------------
def _ham_oku(ser, sure):
    """`sure` saniye boyunca gelen her şeyi oku. Dönüş: (baytlar, ilk baytın gecikmesi | None)."""
    bas = time.monotonic()
    veri, ilk = b"", None
    while time.monotonic() - bas < sure:
        parca = ser.read(1)                     # ilk baytın gecikmesi doğru ölçülsün diye tek bayt bekle
        if parca:
            bekleyen = ser.in_waiting
            if bekleyen:
                parca += ser.read(min(bekleyen, 4096))
            if ilk is None:
                ilk = time.monotonic() - bas
            veri += parca
    return veri, ilk


def _ham_metin(veri, ilk):
    if not veri:
        return "YANIT YOK (0 bayt)"
    kisa = veri[:200]
    return (f"{len(veri)} bayt, ilk bayt {ilk * 1000:.0f} ms sonra: hex=[{kisa.hex(' ')}] repr={kisa!r}"
            + (f" …(+{len(veri) - 200} bayt daha)" if len(veri) > 200 else ""))


def ham_tanilama(kosu):
    """Portu sırayla her hızda aç; '!' ve '?' gönder; gelen ham baytları kaydet. Kartta kalıcı değişiklik yapmaz."""
    k = kosu.kayit
    import serial
    bulgular = []
    yanit_veren = []
    for hiz in HAM_HIZLAR:
        bulgu = {"hiz": hiz}
        bulgular.append(bulgu)
        t = time.monotonic()
        try:
            ser = serial.Serial(kosu.port, baudrate=hiz, timeout=0.1, write_timeout=2.0)
        except Exception as e:
            bulgu["acilis_hatasi"] = f"{type(e).__name__}: {e}"
            k.yaz(f"[ham {hiz:>6}] PORT AÇILAMADI: {type(e).__name__}: {e}")
            k.yaz("[ham] Port açılamadığı için diğer hızlar denenmiyor. ('Access is denied' / 'PermissionError' ise "
                  "portu başka bir program — BitScope DSO, seri terminal, Claude Desktop'taki sunucu — tutuyor demektir.)")
            raise RuntimeError(f"{kosu.port} açılamadı: {type(e).__name__}: {e}") from e
        try:
            try:
                hatlar = f"CTS={ser.cts} DSR={ser.dsr} RI={ser.ri} CD={ser.cd} DTR={ser.dtr} RTS={ser.rts}"
            except Exception as e:
                hatlar = f"modem hatları okunamadı ({type(e).__name__}: {e})"
            k.yaz(f"[ham {hiz:>6}] port açıldı ({(time.monotonic() - t) * 1000:.0f} ms): {ser.name} "
                  f"{ser.baudrate} {ser.bytesize}{ser.parity}{ser.stopbits} xonxoff={ser.xonxoff} rtscts={ser.rtscts} "
                  f"dsrdtr={ser.dsrdtr} | {hatlar}")
            artik, ilk = _ham_oku(ser, 0.25)
            if artik:
                k.yaz(f"[ham {hiz:>6}] komut gönderilmeden ÖNCE gelen veri: {_ham_metin(artik, ilk)}")
            bulgu["onceki"] = artik.hex(" ")
            for komut, anahtar in ((b"!", "sifirlama"), (b"?", "revizyon")):
                try:
                    ser.reset_input_buffer()
                    yazilan = ser.write(komut)
                    ser.flush()
                except Exception as e:
                    bulgu[anahtar + "_hata"] = f"{type(e).__name__}: {e}"
                    k.yaz(f"[ham {hiz:>6}] {komut!r} YAZILAMADI: {type(e).__name__}: {e}")
                    k.yaz(traceback.format_exc().rstrip(), konsol=False)
                    continue
                veri, ilk = _ham_oku(ser, 1.0)
                bulgu[anahtar + "_hex"] = veri.hex(" ")
                bulgu[anahtar + "_repr"] = repr(veri[:200])
                k.yaz(f"[ham {hiz:>6}] {komut!r} gönderildi ({yazilan} bayt) → 1,0 sn içinde: {_ham_metin(veri, ilk)}")
            sifirlama = bytes.fromhex(bulgu.get("sifirlama_hex", "").replace(" ", ""))
            revizyon = bytes.fromhex(bulgu.get("revizyon_hex", "").replace(" ", ""))
            if b"BS" in revizyon:
                bulgu["yorum"] = "kart bu hızda revizyon yanıtı veriyor"
                yanit_veren.append(hiz)
                beklenen = revizyon.startswith(b"?\r") and revizyon.endswith(b"\r") and sifirlama.endswith(b"!")
                k.yaz(f"[ham {hiz:>6}] ==> KART BU HIZDA YANIT VERİYOR. Sürücünün beklediği biçim ('!' yankısı; "
                      f"'?' → b'?\\rBS000501\\r'): {'UYUYOR' if beklenen else 'UYMUYOR — yukarıdaki baytlara bakın'}")
            elif sifirlama or revizyon:
                bulgu["yorum"] = "veri geldi ama tanınmadı"
                k.yaz(f"[ham {hiz:>6}] ==> veri geldi ama 'BS…' revizyonu yok (yanlış hız ya da farklı protokol olabilir).")
            else:
                bulgu["yorum"] = "yanıt yok"
        finally:
            try:
                ser.close()
            except Exception as e:
                k.yaz(f"[ham {hiz:>6}] port kapatılırken hata: {type(e).__name__}: {e}")
        time.sleep(0.15)
    if yanit_veren:
        notu = f"kart şu hız(lar)da yanıt verdi: {', '.join(map(str, yanit_veren))}"
    elif any(b.get("sifirlama_hex") or b.get("revizyon_hex") for b in bulgular):
        notu = "veri geldi ama hiçbir hızda 'BS…' revizyon yanıtı yok"
    else:
        notu = "port açıldı ama HİÇBİR hızda yanıt gelmedi"
    k.yaz(f"[ham] Sonuç: {notu}")
    return {"yanit_veren_hizlar": yanit_veren, "hizlar": bulgular}, notu


# ---- Adım notları -------------------------------------------------------------------
def _kanal_notu(m):
    if m["kanal"].startswith("L"):
        return f"{m['kanal']}: f={m.get('frekans_hz')} Hz yüksek={m.get('yuksek_orani')}"
    return (f"{m['kanal']}: f={m.get('frekans_hz')} Hz Vtt={m.get('tepeden_tepeye_v')} V "
            f"min={m.get('min_v')} max={m.get('max_v')} ort={m.get('ortalama_v')} V")


def not_yakala(r):
    a = r.get("ayarlar", {})
    kanallar = r.get("kanallar", [])
    if len(kanallar) > 3:
        degisen = [m["kanal"] for m in kanallar if m.get("frekans_hz")]
        ayrinti = f"{len(kanallar)} kanal ({', '.join(m['kanal'] for m in kanallar)}); kenar görülen: {degisen or 'yok'}"
    else:
        ayrinti = "; ".join(_kanal_notu(m) for m in kanallar)
    return f"{r.get('tetik')}; {a.get('ornek')} örnek, {a.get('sure_ms')} ms, {a.get('ornekleme_hizi_hz')} S/s; {ayrinti}"


def not_durum(r):
    if r.get("bagli"):
        return f"bağlandı: {r.get('url')}, hız: {r.get('hiz')}"
    return "BAĞLANILAMADI"


def not_uretec(r):
    return (f"gerçek frekans {r.get('gercek_frekans_hz')} Hz (sapma %{r.get('sapma_yuzde')})"
            + (f", doluluk {r['gercek_doluluk']}" if "gercek_doluluk" in r else ""))


# ---- Adımların yürütülmesi -----------------------------------------------------------
class Atla(Exception):
    """Adım koşulları sağlanmadığı için çalıştırılmadı."""


def baglanti_durumu(server):
    try:
        d = server._D
        return (f"bağlantı={'açık' if d.scope is not None else 'kapalı'} hız={server._hiz_adi(d.baud)} "
                f"üreteç={d.uretec and d.uretec.get('tur')}")
    except Exception as e:
        return f"durum okunamadı ({type(e).__name__})"


async def adim(kosu, server, ad, fn, sinir, notcu=None, kosul=None, butce=True, cihaz=True):
    """Tek adımı kendi try/except'i ve süre sınırı içinde yürüt; sonucu kaydet."""
    k = kosu.kayit
    k.adim_basi()
    k.yaz("")
    k.yaz("-" * 100)
    try:
        if kosul:
            kosul()
        kalan = TOPLAM_BUTCE_S - (time.monotonic() - T0)
        if butce:
            if kalan <= 0:
                raise Atla(f"toplam süre bütçesi ({TOPLAM_BUTCE_S:.0f} s) doldu")
            sinir = min(sinir, max(kalan, 30.0))
    except Atla as e:
        k.yaz(f"ADIM {ad}: ATLANDI — {e}")
        kosu.ekle(ad, "atlandı", notu=str(e), cihaz=cihaz)
        return None
    k.yaz(f"ADIM {ad}: BAŞLIYOR (süre sınırı {sinir:.0f} s; {baglanti_durumu(server) if server else 'sunucu yok'})")
    kosu.bekci_kur(ad, sinir + BEKCI_PAYI_S)
    t = time.monotonic()
    try:
        sonuc = await asyncio.wait_for(fn(), sinir)
        sure = time.monotonic() - t
        notu = ""
        if notcu:
            try:
                notu = notcu(sonuc)
            except Exception as e:
                notu = f"(not üretilemedi: {type(e).__name__}: {e})"
        k.adim_sonu()
        k.yaz(f"ADIM {ad}: dönen değer:", konsol=False)
        k.yaz(guzel(sonuc), konsol=False)
        k.yaz(f"ADIM {ad}: OK ({sure:.2f} s) — {notu}")
        kosu.ekle(ad, "ok", sure, notu, deger=sonuc, cihaz=cihaz)
        return sonuc
    except BaseException as e:
        sure = time.monotonic() - t
        tb = traceback.format_exc()
        k.adim_sonu()
        if isinstance(e, (asyncio.TimeoutError, TimeoutError)) and not str(e):
            e = TimeoutError(f"adım {sinir:.0f} sn'lik test süre sınırını aştı (sunucunun kendi zaman aşımı işlemedi)")
        k.yaz(f"ADIM {ad}: HATA ({sure:.2f} s) — {type(e).__name__}: {e}")
        zincir = e.__cause__
        while zincir is not None:
            k.yaz(f"    kaynak hata: {type(zincir).__name__}: {zincir}")
            zincir = zincir.__cause__
        k.yaz(tb.rstrip(), konsol=False)
        k.yaz(f"    hata sonrası: {baglanti_durumu(server) if server else '-'}", konsol=False)
        deger = getattr(e, "deger", None)
        kosu.ekle(ad, "hata", sure, getattr(e, "notu", ""), deger=deger, hata=e, tb=tb, cihaz=cihaz)
        if not isinstance(e, Exception):
            raise                      # Ctrl+C / iptal: dışarıda ele alınır (durdur yine çağrılır)
        return None
    finally:
        kosu.bekci_kapat()


class AdimHatasi(Exception):
    """Araç istisna atmadı ama sonucu başarısızlık gösteriyor."""

    def __init__(self, ileti, deger=None, notu=""):
        super().__init__(ileti)
        self.deger, self.notu = deger, notu


PLAN = ("ham_seri_tanilama", "durum", "yakala_A", "yakala_A+B", "yakala_lojik", "sinyal_uret_1kHz", "yakala_A_uretecli",
        "otomatik_ayar", "grafik", "kaydet_csv", "saat_uret_1kHz", "yakala_lojik_saatli", "durdur")


async def adimlari_kos(kosu, server):
    k = kosu.kayit

    def bagli():
        if not kosu.bagli:
            raise Atla("bağlantı kurulamadı (bkz. 'durum' adımı)")

    def yakalama():
        if not kosu.yakalama_var:
            raise Atla("başarılı yakalama yok")

    async def a_durum():
        r = await server.durum()
        if not r.get("bagli"):
            raise AdimHatasi(r.get("hata") or "bağlanılamadı", deger=r, notu="BAĞLANILAMADI")
        kosu.bagli = True
        return r

    def yakala(**kw):
        async def fn():
            r = await server.yakala(**kw)
            kosu.yakalama_var = True
            return r
        return fn

    async def a_otomatik():
        r = await server.otomatik_ayar("A")
        kosu.yakalama_var = True
        return r

    async def a_grafik():
        resim = await server.grafik()
        veri = bytes(resim.data)
        PNG_YOLU.write_bytes(veri)
        if not veri.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AdimHatasi("dönen veri PNG imzasıyla başlamıyor", deger={"bayt": len(veri), "bas": veri[:16]})
        return {"dosya": str(PNG_YOLU), "bayt": len(veri)}

    def uretecli_not(r):
        m = r["kanallar"][0]
        f = m.get("frekans_hz")
        gorundu = f is not None and 900 <= f <= 1100
        return (("1 kHz sinyal CH A'da GÖRÜLDÜ" if gorundu else
                 "1 kHz sinyal CH A'da görülmedi (L4→CH A kablosu yoksa OLAĞAN; başarısızlık sayılmaz)")
                + f" | ölçülen: f={f} Hz, Vtt={m.get('tepeden_tepeye_v')} V, min={m.get('min_v')} V, max={m.get('max_v')} V, "
                  f"ort={m.get('ortalama_v')} V | {r.get('tetik')}")

    try:
        await adim(kosu, server, "durum", a_durum, 45, not_durum)
        if not kosu.bagli:
            k.yaz("Bağlantı kurulamadı: cihaz gerektiren adımlar atlanacak.")
        await adim(kosu, server, "yakala_A", yakala(), 45, not_yakala, bagli)
        await adim(kosu, server, "yakala_A+B", yakala(kanallar=["A", "B"]), 45, not_yakala, bagli)
        await adim(kosu, server, "yakala_lojik", yakala(kanallar=["L"]), 45, not_yakala, bagli)
        await adim(kosu, server, "sinyal_uret_1kHz", lambda: server.sinyal_uret(1000.0, "sine"), 40, not_uretec, bagli)
        await adim(kosu, server, "yakala_A_uretecli", yakala(kanallar=["A"], sure_ms=5.0, noktalar=40), 45,
                   uretecli_not, bagli)
        await adim(kosu, server, "otomatik_ayar", a_otomatik, 300,
                   lambda r: not_yakala(r) + f" | aralık {r['ayarlar'].get('alt_v')}..{r['ayarlar'].get('ust_v')} V | "
                   + "; ".join(r.get("otomatik_ayar_adimlari", [])), bagli)
        await adim(kosu, server, "grafik", a_grafik, 180, lambda r: f"{r['bayt']} bayt PNG → {PNG_YOLU.name}", yakalama)
        await adim(kosu, server, "kaydet_csv", lambda: server.kaydet_csv("donanim_testi", uzerine_yaz=True), 30,
                   lambda r: f"{r['satir']} satır, sütunlar {r['sutunlar']} → {r['dosya']}", yakalama)
        await adim(kosu, server, "saat_uret_1kHz", lambda: server.saat_uret(1000.0), 40, not_uretec, bagli)
        await adim(kosu, server, "yakala_lojik_saatli", yakala(kanallar=["L"], sure_ms=5.0), 45, not_yakala, bagli)
    finally:
        # Her durumda: üreteçleri durdur, portu kapat.
        try:
            await adim(kosu, server, "durdur", server.durdur, 40,
                       lambda r: f"durdurulan: {r.get('durduruldu')}, bağlantı: {r.get('baglanti')}"
                       + (f" | UYARI: {r['uyari']}" if r.get("uyari") else ""), butce=False)
        finally:
            try:
                server._sifirla()
            except Exception as e:
                k.yaz(f"[uyarı] son temizlikte hata: {type(e).__name__}: {e}")


def main():
    CIKTI.mkdir(parents=True, exist_ok=True)
    kosu = Kosu()
    kosu.plan = list(PLAN)
    k = kosu.kayit = Kayit(LOG_YOLU)
    for akis in (sys.stdout, sys.stderr):
        try:
            akis.reconfigure(errors="replace")
        except Exception:
            pass
    try:
        faulthandler.enable(file=k.dosya, all_threads=True)      # çökme (segfault vb.) olursa yığın izi kayda
    except Exception:
        pass
    try:
        for eski in (PNG_YOLU, JSON_YOLU):
            if eski.exists():
                eski.unlink()
    except Exception as e:
        k.yaz(f"[uyarı] eski çıktı silinemedi: {e}")
    kosu.bekci_baslat()
    server = None
    try:
        kosu.bekci_kur("hazırlık", 120)
        portlar = ortam_yaz(kosu)
        port_sec(kosu, portlar)
        kosu.json_yaz()

        # Protokol izi: logging → kayıt dosyası (DEBUG). server.py'nin basicConfig'inden ÖNCE kurulmalı.
        kok = logging.getLogger()
        kok.setLevel(logging.DEBUG)
        kok.addHandler(_GunlukIsleyici(k))
        for gurultulu in ("matplotlib", "PIL", "mcp", "httpx", "httpcore", "anyio"):
            logging.getLogger(gurultulu).setLevel(logging.INFO)

        # 1) Ham seri tanılama (sunucudan bağımsız)
        k.adim_basi()
        k.yaz("")
        k.yaz("-" * 100)
        ad = "ham_seri_tanilama"
        if kosu.sim:
            k.yaz(f"ADIM {ad}: ATLANDI — benzetim modu (BITSCOPE_SIM=1)")
            kosu.ekle(ad, "atlandı", notu="benzetim modu", cihaz=False)
        elif not kosu.port:
            k.yaz(f"ADIM {ad}: ATLANDI — port seçilemedi (FTDI 0403:6001 portu yok; port listesi yukarıda)")
            kosu.ekle(ad, "atlandı", notu="port seçilemedi (FTDI 0403:6001 yok)", cihaz=False)
        else:
            k.yaz(f"ADIM {ad}: BAŞLIYOR ({kosu.port}; hızlar {HAM_HIZLAR}; her hızda '!' ve '?' gönderilir)")
            kosu.bekci_kur(ad, 90)
            t = time.monotonic()
            try:
                deger, notu = ham_tanilama(kosu)
                k.yaz(f"ADIM {ad}: OK ({time.monotonic() - t:.2f} s) — {notu}")
                kosu.ekle(ad, "ok", time.monotonic() - t, notu, deger=deger, cihaz=False)
            except Exception as e:
                tb = traceback.format_exc()
                k.yaz(f"ADIM {ad}: HATA ({time.monotonic() - t:.2f} s) — {type(e).__name__}: {e}")
                k.yaz(tb.rstrip(), konsol=False)
                kosu.ekle(ad, "hata", time.monotonic() - t, hata=e, tb=tb, cihaz=False)

        # 2) Sunucuyu içe aktar
        kosu.bekci_kur("sunucu içe aktarma", 180)
        k.yaz("")
        k.yaz("-" * 100)
        k.yaz("Sunucu (server.py) içe aktarılıyor…")
        t = time.monotonic()
        sys.path.insert(0, str(KOK))
        try:
            import server as _server
            server = _server
            k.yaz(f"Sunucu içe aktarıldı ({time.monotonic() - t:.2f} s). benzetim={server.AYAR.sim} port={server.AYAR.port!r} "
                  f"hız={server.AYAR.baud!r} (boş = {server.YEDEK_HIZLAR} sırayla) veri_dizini={server.AYAR.veri_dizini} "
                  f"zaman_aşımı_payı={server.AYAR.pay_s}s bağlantı_denemesi={server.AYAR.baglanti_s}s")
            if server.AYAR.baud_uyarisi:
                k.yaz(f"[uyarı] {server.AYAR.baud_uyarisi}")
        except BaseException as e:
            tb = traceback.format_exc()
            k.yaz(f"SUNUCU İÇE AKTARILAMADI — {type(e).__name__}: {e}")
            k.yaz(tb.rstrip())
            k.yaz("Olası neden: paketler kurulu değil (donanim_testi_kurulum.txt dosyasına bakın) ya da Python sürümü "
                  "3.10'dan eski.")
            kosu.ekle("sunucu_ice_aktarma", "hata", time.monotonic() - t, hata=e, tb=tb)
            for ad in PLAN[1:]:
                kosu.ekle(ad, "atlandı", notu="sunucu içe aktarılamadı")
            if not isinstance(e, Exception):
                raise
        kosu.bekci_kapat()

        # 3) Araç adımları (tek olay döngüsünde; bağlantı adımlar arasında açık kalır)
        if server is not None:
            dongu = asyncio.new_event_loop()
            asyncio.set_event_loop(dongu)
            k.yaz(f"Olay döngüsü: {type(dongu).__name__}", konsol=False)
            dongu.run_until_complete(adimlari_kos(kosu, server))
            # Döngü bilerek kapatılmıyor: takılı bir okuma iş parçacığı varsa kapanış onu bekleyebilir.
    except KeyboardInterrupt:
        k.yaz("")
        k.yaz("KULLANICI DURDURDU (Ctrl+C).")
        kosu.ekle("kullanici_durdurdu", "hata", notu="Ctrl+C ile durduruldu", hata=KeyboardInterrupt("Ctrl+C"))
    except BaseException as e:
        k.yaz("")
        k.yaz(f"BEKLENMEYEN HATA (test betiğinin kendisinde) — {type(e).__name__}: {e}")
        k.yaz(traceback.format_exc().rstrip())
        kosu.ekle("test_betigi", "hata", notu="test betiğinde beklenmeyen hata", hata=e, tb=traceback.format_exc())
    kosu.bekci_kur("özet", 60)
    basarili = False
    try:
        basarili = kosu.ozet_yaz()
        k.yaz("")
        k.yaz(f"Kayıt dosyaları: {LOG_YOLU.name}, {JSON_YOLU.name}" + (f", {PNG_YOLU.name}" if PNG_YOLU.exists() else "")
              + f"   (klasör: {CIKTI})")
    except BaseException as e:
        k.yaz(f"ÖZET YAZILAMADI — {type(e).__name__}: {e}")
        k.yaz(traceback.format_exc().rstrip())
    try:
        k.dosya.flush()
    except Exception:
        pass
    cik(0 if basarili else 1)


if __name__ == "__main__":
    main()
