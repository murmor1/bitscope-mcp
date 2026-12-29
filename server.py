"""BitScope Micro (BS05) için MCP sunucusu (stdio).

Donanım sürücüsü: scopething (Jonathan Hogg, BSD-2, bkz. scopething/LICENSE) —
değiştirilmeden kullanılır; gereken uyarlamalar bu dosyada yapılır.

Ortam değişkenleri:
  BITSCOPE_PORT      örn. COM5 (boşsa FTDI portu 0403:6001 otomatik aranır)
  BITSCOPE_BAUD      seri hız. Verilmezse sürücünün özgün davranışı korunur (hız
                     ayarlanmaz = pyserial varsayılanı 9600); yanıt gelmezse 115200,
                     57600, 38400, 19200 sırayla denenir. (Denenen tek BS05 kartı bu
                     hızların hepsinde yanıt verdi; ayar çoğunlukla gerekmez.)
  BITSCOPE_SIM       "1" ise donanım yerine sahte cihaz (fake_device.py) kullanılır
  BITSCOPE_DATA_DIR  kaydet_csv'nin yazacağı dizin (varsayılan: <sunucu>/yakalamalar)
  BITSCOPE_LOG       günlük düzeyi (varsayılan WARNING); günlük yalnızca stderr'e yazılır

DİKKAT: stdout MCP protokolüne aittir; bu dosyada hiçbir yerde print kullanılmaz.
"""
import asyncio
import csv
import io
import logging
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Literal

import numpy as np
import serial
from mcp.server.fastmcp import FastMCP, Image

import surucu

scopelib = surucu.scope
vm = surucu.vm

logging.basicConfig(stream=sys.stderr, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                    level=getattr(logging, os.environ.get("BITSCOPE_LOG", "").upper(), logging.WARNING))
Log = logging.getLogger("bitscope")

Kanal = Literal["A", "B", "L", "L0", "L1", "L2", "L3", "L4", "L5", "L6", "L7"]
AnalogKanal = Literal["A", "B"]
TetikKanali = Literal["A", "B", "L0", "L1", "L2", "L3", "L4", "L5", "L6", "L7"]
TetikYonu = Literal["rising", "falling", "above", "below"]
Sekil = Literal["sine", "triangle", "exponential", "square"]

# ---- Sürücüden (scope.py / vm.py, BS000501) türetilen sınırlar ----------------
SAAT_HZ = 40_000_000
ZA_BIRIM_S = 256 / SAAT_HZ                                   # Timeout yazmacı birimi: 6,4 µs
ZA_AZAMI_S = vm.Registers.Timeout.maximum_value * ZA_BIRIM_S  # 65535 × 6,4 µs ≈ 0,419 s
ZA_BUTCE_S = 0.40                                            # güvenlik payıyla kullanılan kısım
GUVENLI_ALT_V, GUVENLI_UST_V = -5.5, 8.0                     # scope.py analog_params safe_low/high
URETEC_UST_V = 3.3                                           # awg_maximum_voltage
_SAAT_YAZMAC_AZAMI = vm.Registers.Clock.maximum_value        # 65535
# start_waveform: clock ∈ [max(33, ceil(40M/f/1024)), min(65535, floor(40M/f/50))]
SINYAL_F_ALT = math.ceil(SAAT_HZ / 1024 / _SAAT_YAZMAC_AZAMI * 100) / 100    # 0,6 Hz
SINYAL_F_UST = math.floor(SAAT_HZ / 50 / 33)                                  # 24242 Hz
SINYAL_AZAMI_SAPMA = 1e-2
# start_clock: ticks = round(40M/f) ∈ [2, 65535]
SAAT_F_ALT = math.ceil(SAAT_HZ / _SAAT_YAZMAC_AZAMI)                           # 611 Hz
SAAT_F_UST = SAAT_HZ / 2                                                       # 20 MHz
SURE_ALT_MS, SURE_UST_MS = 0.001, 1000.0
ORNEK_ALT, ORNEK_UST = 50, 6000
YEDEK_HIZLAR = (None, 115200, 57600, 38400, 19200)           # None = hız ayarlama (sürücünün özgün davranışı)
FTDI_VID, FTDI_PID = 0x0403, 0x6001
PIN_SINYAL, PIN_SAAT = "L4", "L5"                             # scope.py'den çıkarım
# Donanımda doğrulama durumu: L4 tek bir BS05 kartında ölçülerek doğrulandı; L5 ölçülmedi.
PIN_SINYAL_NOTU = "tek bir BS05 kartında doğrulandı"
PIN_SAAT_NOTU = "sürücü kodundan çıkarım; donanımda doğrulanmadı"


class AracHatasi(Exception):
    """Kullanıcıya/modele Türkçe gösterilecek hata."""


class _ZamanAsimi(Exception):
    pass


class _Ayar:
    """Ortam değişkenlerinden okunan ayarlar (testler doğrudan değiştirebilir)."""

    def __init__(self):
        self.oku()

    def oku(self):
        self.sim = os.environ.get("BITSCOPE_SIM", "").strip() == "1"
        self.port = os.environ.get("BITSCOPE_PORT", "").strip() or None
        self.baud, self.baud_uyarisi = self._baud(os.environ.get("BITSCOPE_BAUD", ""))
        dizin = os.environ.get("BITSCOPE_DATA_DIR", "").strip()
        self.veri_dizini = Path(dizin).expanduser() if dizin else Path(__file__).resolve().parent / "yakalamalar"
        self.pay_s = 8.0            # her cihaz işine eklenen zaman aşımı payı
        self.baglanti_s = 3.0       # bağlantı denemesi başına bekleme
        self.thread_zorla = None    # yalnızca testler için (Windows yolunu Linux'ta denemek)

    @staticmethod
    def _baud(metin):
        metin = (metin or "").strip()
        if not metin:
            return None, None
        try:
            deger = int(metin)
            if deger <= 0:
                raise ValueError
            return deger, None
        except ValueError:
            return None, f"BITSCOPE_BAUD={metin!r} geçerli bir sayı değil; yok sayıldı."


AYAR = _Ayar()
if AYAR.baud_uyarisi:
    Log.warning(AYAR.baud_uyarisi)


class _Durum:
    """Sunucunun çalışma durumu."""

    def __init__(self):
        self.scope = None
        self.baud = None            # bağlantının kurulduğu hız (None = ayarlanmadı)
        self.deneme_baud = None
        self.uretec = None          # çalışan üreteç: {"tur": "sinyal"|"saat", ...}
        self.son = None             # son yakalama: {"izler": ..., "bilgi": ...}
        self.kilit = None
        self.kilit_dongu = None


_D = _Durum()


def _sifirla():
    """Bağlantıyı ve durumu sıfırla (testler ve durdur için)."""
    _birak()
    _D.uretec = None
    _D.son = None
    _D.kilit = None
    _D.kilit_dongu = None


# ---- Seri akış uyarlamaları (sürücü dosyalarına dokunmadan) -------------------
class _Akis(surucu.streams.SerialStream):
    """SerialStream + isteğe bağlı hız + Windows'ta okuma zaman aşımı + temiz kapatma."""

    def __init__(self, device, **kw):
        if _D.deneme_baud is not None:
            kw.setdefault("baudrate", _D.deneme_baud)      # verilmezse sürücünün özgün davranışı
        if AYAR.thread_zorla is not None:
            kw.setdefault("use_threads", AYAR.thread_zorla)
        if kw.get("use_threads", sys.platform == "win32"):
            # Windows'ta okuma bir iş parçacığında bloklanır; zaman aşımı olmazsa port
            # kapatılsa bile iş parçacığı (ve süreç çıkışı) asılı kalabilir.
            kw.setdefault("timeout", 0.5)
            kw.setdefault("write_timeout", 5.0)
        super().__init__(device, **kw)

    def close(self):
        baglanti = self._connection
        if baglanti is not None and not self._use_threads:
            for sil in (self._loop.remove_reader, self._loop.remove_writer):
                try:
                    sil(baglanti)
                except Exception:      # döngü kapalı ya da kayıt yok
                    pass
        super().close()


def _akis_sinifi():
    if not AYAR.sim:
        return _Akis
    import fake_device

    class _SahteAkis(fake_device.SahteAkis):
        def __init__(self, device, **kw):
            if _D.deneme_baud is not None:
                kw.setdefault("baudrate", _D.deneme_baud)
            super().__init__(device, **kw)

    return _SahteAkis


def _portlar():
    from serial.tools.list_ports import comports
    return [{"port": p.device, "aciklama": p.description, "vid": p.vid, "pid": p.pid} for p in comports()]


def _port_listesi_metni():
    portlar = _portlar()
    if not portlar:
        return "Bilgisayarda hiç seri port görünmüyor."
    return "Görünen portlar: " + ", ".join(
        f"{p['port']} ({p['aciklama']}" + (f", {p['vid']:04x}:{p['pid']:04x})" if p["vid"] is not None else ")")
        for p in portlar)


def _hiz_adi(hiz):
    return "ayarlanmadı (pyserial varsayılanı 9600)" if hiz is None else str(hiz)


def _port_hatasi(port, hata):
    metin = str(hata)
    kucuk = metin.lower()
    if any(k in kucuk for k in ("access is denied", "permissionerror", "erişim engellendi", "permission denied", "busy")):
        ipucu = ("Port başka bir program tarafından kullanılıyor olabilir: BitScope DSO, seri terminal ya da bu "
                 "sunucunun başka bir kopyası açıksa kapatın. (Linux'ta kullanıcının dialout grubunda olması gerekir.)")
    elif any(k in kucuk for k in ("filenotfounderror", "no such file", "cannot find", "could not open port")):
        ipucu = ("Port bulunamadı: USB kablosunu ve Aygıt Yöneticisi'ndeki COM numarasını kontrol edin; "
                 "FTDI VCP sürücüsü kurulu mu? BITSCOPE_PORT doğru mu?")
    else:
        ipucu = "USB kablosunu, FTDI VCP sürücüsünü ve portu kontrol edin."
    return f"{port} portu açılamadı: {metin}. {ipucu} {_port_listesi_metni()}"


def _port_bul():
    if AYAR.port:
        return AYAR.port
    bulunan = [p["port"] for p in _portlar() if p["vid"] == FTDI_VID and p["pid"] == FTDI_PID]
    if not bulunan:
        raise AracHatasi(
            "BitScope bulunamadı (FTDI 0403:6001 seri portu yok). USB kablosu takılı mı? FTDI VCP sürücüsü kurulu mu? "
            "Port başka adla görünüyorsa BITSCOPE_PORT ile verin (örn. COM5). " + _port_listesi_metni())
    return bulunan[0]


# ---- Bağlantı ve iş yürütme ---------------------------------------------------
def _birak():
    """Bağlantıyı kapat (hata/zaman aşımı/iptal sonrası yarım protokol durumunda kalmasın)."""
    s, _D.scope = _D.scope, None
    if s is not None:
        try:
            s.close()
        except Exception as e:      # kapatma hatası asıl hatayı gölgelemesin
            Log.warning("Port kapatılırken hata: %s", e)


def _sessiz(gorev):
    if not gorev.cancelled():
        gorev.exception()


async def _bitir(gorev, bekle=1.0):
    """Port kapatıldıktan SONRA çağrılır: görevi iptal et, kısa süre bekle, bitmezse bırak."""
    gorev.add_done_callback(_sessiz)
    if not gorev.done():
        gorev.cancel()
        await asyncio.wait({gorev}, timeout=bekle)


def _kilit():
    dongu = asyncio.get_running_loop()
    if _D.kilit is None or _D.kilit_dongu is not dongu:
        _birak()                    # eski olay döngüsüne ait bağlantı kullanılamaz
        _D.kilit, _D.kilit_dongu = asyncio.Lock(), dongu
    return _D.kilit


async def _baglan():
    """Bağlı Scope'u döndür; gerekirse bağlan. Dönüş: (scope, yeni_baglanti_mi)."""
    if _D.scope is not None:
        return _D.scope, False
    surucu.streams.SerialStream = _akis_sinifi()
    port = "SIM" if AYAR.sim else _port_bul()
    hizlar = (AYAR.baud,) if AYAR.baud else YEDEK_HIZLAR
    denemeler = []
    for hiz in hizlar:
        _D.deneme_baud = hiz
        s = scopelib.Scope()
        gorev = asyncio.ensure_future(s.connect(f"file:{port}"))
        try:
            bitti, _ = await asyncio.wait({gorev}, timeout=AYAR.baglanti_s)
        except BaseException:
            s.close()
            await _bitir(gorev)
            raise
        if not bitti:
            s.close()               # önce portu kapat, sonra görevi iptal et
            await _bitir(gorev)
            denemeler.append(f"{_hiz_adi(hiz)}: yanıt yok")
            continue
        hata = gorev.exception()
        if hata is None:
            _D.scope, _D.baud = s, hiz
            Log.info("Bağlandı: %s, hız %s", port, _hiz_adi(hiz))
            return s, True
        s.close()
        if isinstance(hata, (serial.SerialException, OSError)):
            raise AracHatasi(_port_hatasi(port, hata)) from hata
        if "Unsupported scope" in str(hata):
            denemeler.append(f"{_hiz_adi(hiz)}: desteklenmeyen cihaz ({hata})")
        else:
            denemeler.append(f"{_hiz_adi(hiz)}: anlamsız yanıt ({type(hata).__name__})")
    raise AracHatasi(
        f"{port} portundaki cihazla anlaşılamadı ({'; '.join(denemeler)}). "
        "BitScope DSO programı açık mı (açıksa kapatın)? Kablo takılı mı? Doğru port mu? "
        "Gerekirse hızı BITSCOPE_BAUD ile verin. " + ("" if AYAR.sim else _port_listesi_metni()))


_ZARARSIZ_DEGER = ("Unrecognised", "out of range", "waveform must be")


def _zararsiz(e):
    """Sürücünün G/Ç'den ÖNCE verdiği, bağlantıyı bozmayan hatalar."""
    if isinstance(e, (AracHatasi, scopelib.UsageError, scopelib.ConfigurationError)):
        return True
    return isinstance(e, ValueError) and any(k in str(e) for k in _ZARARSIZ_DEGER)


def _cevir(e):
    """Sürücü/port hatasını Türkçe, yol gösteren iletiye çevir."""
    metin = str(e)
    if isinstance(e, AracHatasi):
        return metin
    if isinstance(e, _ZamanAsimi):
        return (f"Cihaz {metin} sn içinde yanıt vermedi; bağlantı kapatıldı, sonraki çağrıda yeniden bağlanılacak. "
                "Kabloyu, portu ve hızı (BITSCOPE_BAUD) kontrol edin; BitScope DSO programı açıksa kapatın.")
    if isinstance(e, scopelib.ConfigurationError):
        if "capture mode" in metin:
            return ("Bu pencere/örnek sayısı için uygun yakalama kipi yok. sure_ms'yi büyütün ya da ornek'i küçültün "
                    "(en hızlı örnekleme: tek analog kanal 20 MS/s, A+B birlikte toplam 10 MS/s, yalnız lojik 40 MS/s; "
                    "en çok örnek: 12288, analog+lojik birlikte 6144).")
        if "timeout too long" in metin:
            return ("Tetik bekleme süresi cihazın sayacına sığmıyor (en çok ≈0,42 s; tetik sonrası pencere dahil). "
                    "sure_ms'yi ya da tetik_bekleme_ms'yi küçültün veya tetik_konumu'nu 1'e yaklaştırın.")
        return ("İstenen frekans üretilemiyor. sinyal_uret için yaklaşık "
                f"{SINYAL_F_ALT}–{SINYAL_F_UST} Hz, saat_uret için {SAAT_F_ALT} Hz–{SAAT_F_UST / 1e6:.0f} MHz aralığını kullanın.")
    if isinstance(e, scopelib.UsageError):
        if "while clock in use" in metin:
            return "Saat üreteci çalışırken sinyal üreteci başlatılamaz; önce durdur aracını çağırın."
        if "while waveform generator in use" in metin:
            return "Sinyal üreteci çalışırken saat üreteci başlatılamaz; önce durdur aracını çağırın."
        return "Üreteç zaten durmuş."
    if isinstance(e, ValueError) and _zararsiz(e):
        if "channel" in metin:
            return 'Geçersiz kanal. Kullanılabilir: "A", "B", "L" (tüm lojik) ya da "L0".."L7".'
        if "trigger" in metin:
            return 'Geçersiz tetik ayarı. tetik_yonu: "rising", "falling", "above", "below".'
        if "out of range" in metin:
            return f"Üreteç gerilimi aralık dışında: 0 ≤ alt_v < ust_v ≤ {URETEC_UST_V} V olmalı."
        return "Geçersiz dalga şekli. sekil: sine, triangle, exponential, square."
    if isinstance(e, (serial.SerialException, OSError)):
        return (f"Seri port hatası: {metin or type(e).__name__}. USB kablosu çıkmış olabilir; bağlantı kapatıldı, "
                "sonraki çağrıda yeniden bağlanılacak.")
    if isinstance(e, RuntimeError) and "Mismatched response" in metin:
        return ("Cihazdan beklenmeyen yankı geldi (iletişim bozuldu); bağlantı kapatıldı, sonraki çağrıda yeniden "
                "bağlanılacak. Yinelenirse hızı (BITSCOPE_BAUD) ve kabloyu kontrol edin.")
    return (f"Cihazdan beklenmeyen yanıt ya da iç hata ({type(e).__name__}: {metin or 'ayrıntı yok'}); bağlantı "
            "kapatıldı, sonraki çağrıda yeniden bağlanılacak.")


async def _uretec_baslat(s, u):
    """Kayıtlı üreteç ayarını cihaza uygula; gerçek değerleri döndür."""
    if u["tur"] == "sinyal":
        return await s.start_waveform(u["frekans_hz"], u["sekil"], low=u["alt_v"], high=u["ust_v"],
                                      max_error=SINYAL_AZAMI_SAPMA)
    return await s.start_clock(u["frekans_hz"], ratio=u["doluluk"], max_error=1.0)


async def _digerini_durdur(s, tur):
    """`tur` üretecini başlatmadan önce diğerini durdur (ikisi aynı anda çalışmaz)."""
    u = _D.uretec
    if u and u["tur"] != tur and not (s._awg_running or s._clock_running):
        # Yeni bağlanıldı: sürücü üreteci bilmiyor ama cihazda çalışıyor olabilir. Durdurma
        # komutlarını gönderebilmek için sürücünün (özel) bayrağını elle kur.
        if u["tur"] == "sinyal":
            s._awg_running = True
        else:
            s._clock_running = True
    durdurulan = None
    if tur != "saat" and s._clock_running:
        await s.stop_clock()
        durdurulan = "saat"
    if tur != "sinyal" and s._awg_running:
        await s.stop_waveform()
        durdurulan = "sinyal"
    if durdurulan:
        _D.uretec = None
    return durdurulan


async def _is(fn, limit, uretec_geri_yukle):
    """Kilidi tutarak tek bir cihaz işini yürütür. Kendi görevinde çalışır (bkz. _calistir)."""
    async with _kilit():            # kilit her durumda (hata, zaman aşımı, iptal) serbest kalır
        notlar = []
        try:
            s, yeni = await _baglan()
        except AracHatasi:
            raise
        except Exception as e:      # beklenmeyen bağlantı hatası: _baglan portu zaten kapattı
            raise AracHatasi(_cevir(e)) from e

        async def govde():
            if yeni and _D.uretec and uretec_geri_yukle:
                # Yeniden bağlanınca sürücü üreteç durumunu unutur (reset); geri yükle.
                u = _D.uretec
                try:
                    await _uretec_baslat(s, u)
                    notlar.append(f"Bağlantı yeniden kuruldu; {_uretec_adi(u)} yeniden başlatıldı.")
                except (scopelib.UsageError, scopelib.ConfigurationError, ValueError) as e:
                    _D.uretec = None
                    notlar.append(f"Bağlantı yeniden kuruldu; {_uretec_adi(u)} yeniden başlatılamadı, üreteç DURDU "
                                  f"({_cevir(e)})")
            return await fn(s)

        gorev = asyncio.ensure_future(govde())
        try:
            bitti, _ = await asyncio.wait({gorev}, timeout=limit)
            if not bitti:
                raise _ZamanAsimi(f"{limit:.0f}")
            return gorev.result(), notlar
        except BaseException as e:
            if not _zararsiz(e):
                _birak()            # ÖNCE portu kapat: iptal edilen sürücü kodu artık cihaza yazamaz
                await _bitir(gorev)
            if not isinstance(e, Exception):
                raise               # iptal / çıkış
            raise AracHatasi(_cevir(e)) from e


async def _calistir(fn, limit=None, uretec_geri_yukle=True):
    """Cihaz işini istekten bağımsız bir görevde çalıştır.

    İstek iptal edilirse (Claude Desktop'ta kullanıcı durdurur) iptal doğrudan sürücü
    koduna ulaşmaz: iş görevi önce portu kapatır, sonra sürücü görevini sonlandırır ve
    kilidi bırakır. Dönüş: (sonuç, notlar).
    """
    limit = AYAR.pay_s if limit is None else limit
    gorev = asyncio.ensure_future(_is(fn, limit, uretec_geri_yukle))
    try:
        return await asyncio.shield(gorev)
    except asyncio.CancelledError:
        gorev.add_done_callback(_sessiz)
        gorev.cancel()
        raise


def _aktarim_s(bayt):
    """Seri aktarım süresi tahmini (hız bilinmiyorsa en yavaş olasılık 9600 varsayılır)."""
    if AYAR.sim:
        return 0.0
    return bayt * 10 / (_D.baud or AYAR.baud or 9600)


def _uretec_adi(u):
    return (f"sinyal üreteci ({u['frekans_hz']:g} Hz {u['sekil']})" if u["tur"] == "sinyal"
            else f"saat üreteci ({u['frekans_hz']:g} Hz)")


def _uretec_ozeti():
    u = _D.uretec
    if not u:
        return None
    return dict(u, cikis_pini=(f"{PIN_SINYAL} ({PIN_SINYAL_NOTU})" if u["tur"] == "sinyal"
                               else f"{PIN_SAAT} (doğrulanmadı)"))


# ---- Ölçüm fonksiyonları (saf; birim testleri tests/test_olcum.py) ------------
def _yuv(x, anlamli=6):
    if x is None or not math.isfinite(x):
        return None
    return float(f"{float(x):.{anlamli}g}")


def _kenarlar(y, alt_esik, ust_esik, orta):
    """Histerezisli kenar bulma. Dönüş: (yükselen, düşen) — `orta` seviyesinin doğrusal
    aradeğerle bulunmuş kesirli örnek indeksleri."""
    durum = np.zeros(len(y), dtype=np.int8)
    durum[y > ust_esik] = 1
    durum[y < alt_esik] = -1
    belirli = np.nonzero(durum)[0]
    yukselen, dusen = [], []
    if len(belirli) < 2:
        return yukselen, dusen
    d = durum[belirli]
    for k in np.nonzero(d[1:] != d[:-1])[0]:
        i0, i1 = int(belirli[k]), int(belirli[k + 1])
        parca = y[i0:i1 + 1]
        if d[k + 1] == 1:
            j = i0 + int(np.nonzero(parca < orta)[0][-1])
        else:
            j = i0 + int(np.nonzero(parca > orta)[0][-1])
        y0, y1 = y[j], y[j + 1]
        x = j + ((orta - y0) / (y1 - y0) if y1 != y0 else 0.5)
        (yukselen if d[k + 1] == 1 else dusen).append(float(x))
    return yukselen, dusen


def _gecis_suresi(y, kenarlar, s10, s90, yukselen, azami):
    """%10–%90 geçiş süresi (örnek cinsinden, ortanca); bulunamazsa None."""
    sureler = []
    n = len(y)
    for x in kenarlar[:50]:
        a = int(math.floor(x))
        b = a + 1
        ilk, son = (s10, s90) if yukselen else (s90, s10)
        asagi = (lambda v, s: v > s) if yukselen else (lambda v, s: v < s)
        sinir = max(0, a - azami)
        while a > sinir and asagi(y[a], ilk):
            a -= 1
        sinir = min(n - 1, b + azami)
        while b < sinir and asagi(son, y[b]):
            b += 1
        if asagi(y[a], ilk) or asagi(son, y[b]) or y[a + 1] == y[a] or y[b] == y[b - 1]:
            continue
        t0 = a + (ilk - y[a]) / (y[a + 1] - y[a])
        t1 = b - 1 + (son - y[b - 1]) / (y[b] - y[b - 1])
        if t1 > t0:
            sureler.append(t1 - t0)
    return float(np.median(sureler)) if sureler else None


def _olc(ad, ornekler, hiz, alt_v=None, ust_v=None):
    """Bir izin ölçümleri. Analog için alt_v/ust_v ölçüm aralığıdır (genlik eşiği ve kırpılma için)."""
    y = np.asarray(ornekler, dtype=float)
    n = len(y)
    lojik = ad.startswith("L")
    m = {"kanal": ad, "ornek": n, "ornekleme_hizi_hz": _yuv(hiz)}
    uyarilar = []
    if n < 4:
        m["uyarilar"] = ["Ölçüm için çok az örnek var."]
        return m
    if lojik:
        dusuk, yuksek, aralik = float(y.min()), float(y.max()), 1.0
        esik_alt, esik_ust = 0.25, 0.75
        yeterli = yuksek - dusuk >= 1.0
    else:
        dusuk, yuksek = (float(v) for v in np.percentile(y, [1, 99]))
        aralik = (ust_v - alt_v) if (alt_v is not None and ust_v is not None) else max(float(np.ptp(y)), 1e-9)
        genlik = yuksek - dusuk
        # 8 bitlik kipte bir adım aralık/256'dır; 4 adımdan küçük genlik gürültüden ayırt edilemez.
        yeterli = genlik >= aralik / 64
        esik_alt, esik_ust = (dusuk + yuksek) / 2 - 0.15 * genlik, (dusuk + yuksek) / 2 + 0.15 * genlik
    orta = (dusuk + yuksek) / 2
    yukselen, dusen = _kenarlar(y, esik_alt, esik_ust, orta) if yeterli else ([], [])
    kenar = yukselen if len(yukselen) >= 2 else (dusen if len(dusen) >= 2 else None)
    frekans = periyot_ornek = None
    periyot_sayisi = 0
    duzensiz = False
    if kenar and len(kenar) >= 5:
        araliklar = np.diff(kenar)
        ortanca = float(np.median(araliklar))
        # Gürültü ya da periyodik olmayan sinyal: kenar aralıkları ortancanın çevresinde toplanmaz.
        if np.mean(np.abs(araliklar - ortanca) <= 0.2 * ortanca) < 0.5:
            kenar, duzensiz = None, True
    if kenar:
        # Ortanca aralık, tek tük sivri uçların ürettiği sahte kenarlara dayanıklıdır; periyot
        # sayısı ondan bulunur, frekans ise ilk–son kenar arası tüm süre üzerinden hesaplanır.
        ortanca = float(np.median(np.diff(kenar)))
        periyot_sayisi = max(1, int(round((kenar[-1] - kenar[0]) / ortanca)))
        periyot_ornek = (kenar[-1] - kenar[0]) / periyot_sayisi
        frekans = hiz / periyot_ornek
    doluluk = None
    if len(yukselen) >= 2 and dusen:
        oranlar = []
        for r0, r1 in zip(yukselen[:-1], yukselen[1:]):
            arada = [d for d in dusen if r0 < d < r1]
            if len(arada) == 1:
                oranlar.append((arada[0] - r0) / (r1 - r0))
        doluluk = float(np.median(oranlar)) if oranlar else None
    elif len(dusen) >= 2 and yukselen:
        oranlar = []
        for d0, d1 in zip(dusen[:-1], dusen[1:]):
            arada = [r for r in yukselen if d0 < r < d1]
            if len(arada) == 1:
                oranlar.append((d1 - arada[0]) / (d1 - d0))
        doluluk = float(np.median(oranlar)) if oranlar else None
    m.update(frekans_hz=_yuv(frekans), periyot_s=_yuv(1 / frekans) if frekans else None,
             periyot_sayisi=periyot_sayisi, doluluk=None if doluluk is None else round(doluluk, 4))
    # Ortalama/RMS: mümkünse tam periyotlar üzerinden
    parca, tam = y, False
    if kenar:
        i0, i1 = int(round(kenar[0])), int(round(kenar[-1]))
        if i1 - i0 >= 2:
            parca, tam = y[i0:i1], True
    if lojik:
        m["yuksek_orani"] = round(float(parca.mean()), 4)
    else:
        ort = float(parca.mean())
        m.update(min_v=round(float(y.min()), 4), max_v=round(float(y.max()), 4),
                 tepeden_tepeye_v=round(float(np.ptp(y)), 4), ortalama_v=round(ort, 4),
                 rms_v=round(float(math.sqrt((parca ** 2).mean())), 4),
                 ac_rms_v=round(float(math.sqrt(((parca - ort) ** 2).mean())), 4),
                 tam_periyot_uzerinden=tam)
        for anahtar, kenarlar, yon in (("yukselme_suresi_s", yukselen, True), ("dusme_suresi_s", dusen, False)):
            sure = None
            if kenarlar and periyot_ornek:
                sure = _gecis_suresi(y, kenarlar, dusuk + 0.1 * genlik, dusuk + 0.9 * genlik, yon,
                                     int(periyot_ornek / 2) + 1)
                if sure is not None and sure < 2:
                    sure = None      # örnekleme aralığından hızlı kenar: ölçülemez
            m[anahtar] = _yuv(sure / hiz, 4) if sure else None
        if alt_v is not None and ust_v is not None:
            adim = aralik / 256
            kirp = [ad_ for ad_, kosul in (("alt", y.min() <= alt_v + 0.5 * adim), ("ust", y.max() >= ust_v - 1.5 * adim))
                    if kosul]
            m["kirpilma"] = "+".join(kirp) if kirp else None
            if kirp:
                uyarilar.append("Sinyal ölçüm aralığının sınırına dayanıyor (kırpılıyor olabilir): "
                                "alt_v/ust_v aralığını genişletin.")
    if frekans is None:
        if duzensiz:
            uyarilar.append("Kenar aralıkları düzensiz (gürültü ya da periyodik olmayan sinyal); frekans verilmedi.")
        elif yeterli:
            uyarilar.append("Pencerede iki tam kenar yok, frekans ölçülemedi: sure_ms'yi büyütün.")
        elif not lojik:
            uyarilar.append("Genlik ölçüm aralığına göre çok küçük (ya da sinyal yok), frekans ölçülemedi: "
                            "alt_v/ust_v aralığını daraltın.")
    else:
        if periyot_sayisi < 2:
            uyarilar.append("Pencerede 2'den az tam periyot var; frekans kabadır: sure_ms'yi büyütün.")
        if frekans > hiz / 5:
            uyarilar.append("Ölçülen frekans örnekleme hızının 1/5'inden büyük; örtüşme (aliasing) olabilir, "
                            "değer yanlış olabilir: sure_ms'yi küçültün ya da ornek'i artırın.")
    if uyarilar:
        m["uyarilar"] = uyarilar
    return m


def _seyrelt(zaman, ornekler, adet, lojik):
    n = len(ornekler)
    idx = np.unique(np.linspace(0, n - 1, min(adet, n)).round().astype(int))
    t = np.asarray(zaman, dtype=float)[idx] * 1000
    y = np.asarray(ornekler, dtype=float)[idx]
    return {"zaman_ms": [_yuv(v) for v in t], "deger": [int(v) for v in y] if lojik else [round(float(v), 3) for v in y]}


# ---- Yakalama -----------------------------------------------------------------
_TETIK_TR = {"trigger": "tetiklendi", "timeout": "tetik gelmedi (otomatik)", "cancel": "iptal edildi"}


async def _yakala_ic(kanallar, sure_ms, ornek, tetik_v, tetik_yonu, alt_v, ust_v, tetik_kanali, tetik_konumu,
                     tetik_bekleme_ms, noktalar):
    kanallar = ["A"] if kanallar is None else list(dict.fromkeys(kanallar))
    if not kanallar:
        raise AracHatasi('kanallar boş olamaz. Örnek: ["A"] ya da ["A", "B"] ya da ["L"].')
    for ad, deger in (("sure_ms", sure_ms), ("alt_v", alt_v), ("ust_v", ust_v), ("tetik_konumu", tetik_konumu),
                      ("tetik_bekleme_ms", tetik_bekleme_ms), ("tetik_v", 0.0 if tetik_v is None else tetik_v)):
        if not math.isfinite(deger):
            raise AracHatasi(f"{ad} sonlu bir sayı olmalı.")
    if not SURE_ALT_MS <= sure_ms <= SURE_UST_MS:
        raise AracHatasi(f"sure_ms {SURE_ALT_MS}–{SURE_UST_MS:g} ms arasında olmalı (verilen: {sure_ms}).")
    if not ORNEK_ALT <= ornek <= ORNEK_UST:
        raise AracHatasi(f"ornek {ORNEK_ALT}–{ORNEK_UST} arasında olmalı (verilen: {ornek}).")
    if not 0 <= tetik_konumu <= 1:
        raise AracHatasi("tetik_konumu 0–1 arasında olmalı (0: pencere tetikle başlar, 1: tetikle biter).")
    if tetik_bekleme_ms < 0:
        raise AracHatasi("tetik_bekleme_ms negatif olamaz.")
    if not 0 <= noktalar <= 500:
        raise AracHatasi("noktalar 0–500 arasında olmalı.")
    analog = [k for k in ("A", "B") if k in kanallar]
    if analog:
        if not GUVENLI_ALT_V <= alt_v < ust_v <= GUVENLI_UST_V:
            raise AracHatasi(f"Ölçüm aralığı {GUVENLI_ALT_V} ≤ alt_v < ust_v ≤ {GUVENLI_UST_V} V olmalı "
                             f"(verilen: {alt_v}..{ust_v}).")
        if ust_v - alt_v < 0.1:
            raise AracHatasi("ust_v − alt_v en az 0,1 V olmalı.")
        if tetik_v is not None and not alt_v <= tetik_v <= ust_v:
            raise AracHatasi(f"tetik_v ölçüm aralığının içinde olmalı ({alt_v}..{ust_v} V).")
    notlar = []
    # Tetik kaynağı
    tetik = None
    if tetik_kanali is not None:
        if tetik_kanali in ("A", "B"):
            if tetik_kanali not in kanallar:
                raise AracHatasi(f"tetik_kanali {tetik_kanali} yakalanan kanallar arasında olmalı ({kanallar}).")
            tetik = tetik_kanali
        else:
            if "L" not in kanallar and tetik_kanali not in kanallar:
                raise AracHatasi(f"tetik_kanali {tetik_kanali} yakalanan kanallar arasında olmalı ({kanallar}).")
            if (tetik_kanali == "L7" and "A" in kanallar) or (tetik_kanali == "L6" and "B" in kanallar):
                raise AracHatasi("A yakalanırken L7, B yakalanırken L6 kullanılamaz (cihaz bu hatları analog "
                                 "karşılaştırıcıya ayırır); başka bir tetik kanalı seçin.")
            tetik = {int(tetik_kanali[1:]): 1}
    # Zaman aşımı bütçesi: Timeout yazmacı (≈0,419 s) tetik bekleme + tetik sonrası pencereyi kapsar.
    sure_s = sure_ms / 1000
    ek_s = 40 * sure_s / ornek                    # sürücünün eklediği birkaç örneklik pay + yuvarlama payı
    if ek_s > ZA_BUTCE_S / 2:
        raise AracHatasi(f"Örnekleme aralığı çok uzun (sure_ms/ornek en çok 5 ms olabilir): ornek'i en az "
                         f"{math.ceil(sure_ms / 5)} yapın ya da sure_ms'yi küçültün.")
    konum = tetik_konumu
    # Önce tetik beklemeye (en çok 0,25 s) yer ayır, kalan bütçeye tetik sonrası pencereyi sığdır.
    izin_s = max(0.0, ZA_BUTCE_S - ek_s - min(tetik_bekleme_ms / 1000, 0.25))
    if (1 - konum) * sure_s > izin_s:
        konum = min(1.0, max(konum, 1 - izin_s / sure_s))
        notlar.append(f"Pencere uzun olduğu için tetik_konumu {tetik_konumu:g} yerine {konum:.2f} kullanıldı "
                      f"(tetik sonrası süre cihaz sayacına sığmalı: en çok ≈{ZA_AZAMI_S:.2f} s).")
    bekleme_s = max(0.0, min(tetik_bekleme_ms / 1000, ZA_BUTCE_S - (1 - konum) * sure_s - ek_s))
    if bekleme_s < tetik_bekleme_ms / 1000 - 1e-9:
        notlar.append(f"Tetik bekleme süresi {bekleme_s * 1000:.0f} ms ile sınırlandı (pencere uzadıkça kısalır).")
    kw = dict(channels=kanallar, trigger=tetik, trigger_level=tetik_v, trigger_type=tetik_yonu, period=sure_s,
              nsamples=ornek, timeout=bekleme_s, trigger_position=konum,
              low=alt_v if analog else None, high=ust_v if analog else None)
    limit = AYAR.pay_s + 2 * sure_s + bekleme_s + _aktarim_s(3 * ornek + 800)
    izler, baglanti_notlari = await _calistir(lambda s: s.capture(**kw), limit)
    notlar = baglanti_notlari + notlar

    ilk = next(iter(izler.values()))
    toplam_hiz = ilk["sample_rate"] * (len(analog) if ilk["channel"] in ("A", "B") else 1)
    on_tetik = konum > 0 and toplam_hiz <= 5e6
    if konum > 0 and not on_tetik:
        notlar.append("Örnekleme 5 MS/s üstünde: cihaz ön tetik (tetik öncesi) kaydı yapamaz; pencere tetik anında başlar.")
    tetik_ani = next((v["trigger_timestamp"] for v in izler.values() if "trigger_timestamp" in v), None)
    if tetik is None:
        k0 = kanallar[0]
        tetik_adi = k0 if k0 in ("A", "B") else ("L0" if k0 == "L" else k0)
    else:
        tetik_adi = tetik_kanali
    lojik_tetik = tetik_adi.startswith("L")
    beklenen = [f"L{i}" for k in kanallar if k == "L" for i in range(8)] + [k for k in kanallar if k != "L"]
    eksik = sorted({k for k in beklenen if k not in izler})
    if eksik:
        notlar.append(f"Şu kanallar yakalanamadı: {', '.join(eksik)} (A yakalanırken L7, B yakalanırken L6, sinyal "
                      f"üreteci çalışırken {PIN_SINYAL}, saat üreteci çalışırken {PIN_SAAT} kullanılamaz).")
    olcumler = []
    for ad, iz in izler.items():
        m = _olc(ad, iz["samples"], iz["sample_rate"], alt_v if ad in ("A", "B") else None,
                 ust_v if ad in ("A", "B") else None)
        if noktalar:
            m["noktalar"] = _seyrelt(iz["timestamps"], iz["samples"], noktalar, ad.startswith("L"))
        olcumler.append(m)
    gercek_ornek = len(ilk["samples"])
    if gercek_ornek != ornek:
        notlar.append(f"Cihaz kipine göre örnek sayısı {ornek} yerine kanal başına {gercek_ornek} oldu"
                      + (" (A ve B birlikte yakalanınca örnekler iki kanal arasında paylaşılır; kanal başına örnek "
                         "sayısı ve hız yarıya iner)." if len(analog) == 2 else "."))
    bilgi = {
        "tetik": _TETIK_TR.get(ilk["cause"], ilk["cause"]),
        "ayarlar": {
            "kanallar": list(izler), "sure_ms": _yuv(gercek_ornek * ilk["sample_period"] * 1000),
            "ornek": gercek_ornek, "ornekleme_hizi_hz": _yuv(ilk["sample_rate"]),
            "alt_v": alt_v if analog else None, "ust_v": ust_v if analog else None,
            "tetik_kanali": tetik_adi, "tetik_yonu": tetik_yonu,
            "tetik_v": None if lojik_tetik else (tetik_v if tetik_v is not None else round((alt_v + ust_v) / 2, 4)),
            "tetik_konumu": round(konum if on_tetik else 0.0, 3), "on_tetik": on_tetik,
            "tetik_bekleme_ms": _yuv(bekleme_s * 1000, 4),
            "tetik_ani_ms": None if tetik_ani is None else _yuv(tetik_ani * 1000),
        },
        "uretec": _uretec_ozeti(),
    }
    _D.son = {"izler": izler, "bilgi": bilgi, "zaman": time.strftime("%Y%m%d_%H%M%S")}
    return dict(bilgi, kanallar=olcumler, notlar=notlar)


# ---- MCP araçları -------------------------------------------------------------
mcp = FastMCP("bitscope")


@mcp.tool()
async def durum() -> dict:
    """Cihaza bağlanmayı dener; bağlantı durumunu, kullanılan seri hızı, çalışan üreteci ve
    bilgisayarda görünen seri portları döndürür. Sorun gidermede ilk çağrılacak araç."""
    try:
        portlar = _portlar()
    except Exception as e:
        portlar = [{"hata": str(e)}]
    sonuc = {"benzetim": AYAR.sim, "portlar": portlar, "veri_dizini": str(AYAR.veri_dizini)}
    if AYAR.baud_uyarisi:
        sonuc["uyari"] = AYAR.baud_uyarisi
    try:
        url, notlar = await _calistir(lambda s: _url(s))
        sonuc.update(bagli=True, url=url, hiz=_hiz_adi(_D.baud), uretec=_uretec_ozeti())
        if notlar:
            sonuc["notlar"] = notlar
        if AYAR.sim:
            sonuc["not"] = ("Benzetim modu: gerçek sürücü sahte bir cihazla çalışıyor; değerler gerçek ölçüm değildir. "
                            "Sinyal görmek için önce sinyal_uret ya da saat_uret çağırın.")
    except AracHatasi as e:
        sonuc.update(bagli=False, hata=str(e))
    return sonuc


async def _url(s):
    return s.url


@mcp.tool()
async def yakala(kanallar: list[Kanal] | None = None, sure_ms: float = 5.0, ornek: int = 1000,
                 tetik_v: float | None = None, tetik_yonu: TetikYonu = "rising",
                 alt_v: float = -0.5, ust_v: float = 4.0, tetik_kanali: TetikKanali | None = None,
                 tetik_konumu: float = 0.25, tetik_bekleme_ms: float = 250.0, noktalar: int = 0) -> dict:
    """Dalga formu yakalar; kanal başına ölçümleri (frekans, periyot, doluluk, min/max, ortalama,
    RMS, AC RMS, yükselme/düşme süresi) ve kullanılan gerçek ayarları döndürür.

    kanallar: "A", "B" (analog), "L" (tüm lojik hatlar L0–L7) ya da tek tek "L0".."L7". Varsayılan ["A"].
      - A yakalanırken L7, B yakalanırken L6 yakalanamaz; sinyal üreteci çalışırken L4, saat
        üreteci çalışırken L5 yakalanamaz (yanıtta notlar'da bildirilir).
      - A ve B birlikte seçilirse örnekler iki kanala paylaştırılır: kanal başına örnek sayısı
        ve örnekleme hızı yarıya iner.
    sure_ms: toplam pencere, 0.001–1000 ms. ornek: istenen örnek sayısı, 50–6000; cihaz kipine
      göre sürücü bunu değiştirebilir (gerçek değer yanıtta). Çok kısa pencere + çok örnek
      desteklenmez (en hızlı: tek analog 20 MS/s, A+B toplam 10 MS/s, lojik 40 MS/s).
    alt_v / ust_v: analog ölçüm aralığı; −5.5..8 V içinde olmalı. Aralık dışındaki sinyal
      KIRPILIR (yanıtta kirpilma alanı). Dar aralık = daha iyi çözünürlük.
    tetik_kanali: tetik kaynağı; verilmezse listedeki ilk kanal ("L" için L0).
    tetik_v: analog tetik eşiği; verilmezse aralığın ortası ((alt_v+ust_v)/2). Lojik tetikte kullanılmaz.
    tetik_yonu: "rising" (yükselen kenar), "falling" (düşen kenar), "above"/"below" (seviye).
    tetik_konumu: tetik anının penceredeki yeri, 0–1 (varsayılan 0.25 = pencerenin %25'i tetik
      öncesi). 5 MS/s üstünde ön tetik yoktur (pencere tetikle başlar). Uzun pencerelerde
      otomatik büyütülür.
    tetik_bekleme_ms: tetik bu süre içinde gelmezse cihaz kendiliğinden yakalar (yanıtta
      tetik: "tetik gelmedi (otomatik)"). Cihaz sayacı tetik bekleme + tetik sonrası pencere
      için toplam ≈0,42 s'ye izin verir; gerekirse bu süre kısaltılır. Süresiz bekleme yoktur.
    noktalar: >0 ise her kanal için yaklaşık bu kadar noktaya seyreltilmiş dalga örnekleri
      (zaman_ms, deger) de döner (en çok 500); dalga şeklini grafiksiz görmek için ~100 verin.

    Frekans, %1–%99 yüzdeliklerden türetilen eşiklerle histerezisli kenar bulma ve aradeğerle ölçülür;
    pencerede en az 2 tam periyot yoksa ya da örtüşme şüphesi varsa uyarilar alanı dolar.
    Pencerenin %1'inden kısa darbeler görülmeyebilir. rms_v DC bileşeni içerir; ac_rms_v içermez;
    ikisi de mümkünse tam periyotlar üzerinden hesaplanır. Değerler kalibre edilmemiştir.
    """
    return await _yakala_ic(kanallar, sure_ms, ornek, tetik_v, tetik_yonu, alt_v, ust_v, tetik_kanali,
                            tetik_konumu, tetik_bekleme_ms, noktalar)


@mcp.tool()
async def otomatik_ayar(kanal: AnalogKanal = "A", ornek: int = 1000, noktalar: int = 0) -> dict:
    """Otomatik ayar (autoset): bilinmeyen bir sinyal için uygun gerilim aralığını ve pencereyi bulur.

    Önce en geniş güvenli aralıkla (−5.5..8 V) kısa bir yakalama yapıp min/max'tan alt_v/ust_v'yi,
    sonra hızlıdan yavaşa birkaç deneme yakalamasıyla frekansı bulur; yaklaşık 5 periyotluk
    pencere seçip bu ayarlarla yakalar. Ölçümleri ve kullanılan ayarları döndürür (sonuç
    yakala ile aynı biçimdedir; grafik ve kaydet_csv bu yakalamayı kullanır).
    Yaklaşık 3 Hz – 2 MHz arası periyodik sinyaller içindir; periyodik sinyal bulunamazsa
    20 ms'lik pencereyle yakalar ve notlar'da bildirir. Birkaç yakalama yaptığı için yakala'dan yavaştır.
    """
    if not ORNEK_ALT <= ornek <= ORNEK_UST:
        raise AracHatasi(f"ornek {ORNEK_ALT}–{ORNEK_UST} arasında olmalı (verilen: {ornek}).")
    adimlar = []

    async def dene(sure_ms, n, alt, ust, tetik_v=None, bekleme_ms=50.0, konum=0.25, nokta=0):
        r = await _yakala_ic([kanal], sure_ms, n, tetik_v, "rising", alt, ust, kanal, konum, bekleme_ms, nokta)
        return r, r["kanallar"][0]

    # 1) Genlik: en geniş aralık, 20 ms (yüksek çözünürlüklü kip)
    r, m = await dene(20.0, 6000, GUVENLI_ALT_V, GUVENLI_UST_V)
    adimlar.append("genlik: 20 ms, −5.5..8 V")

    def aralik_sec(m, carpan=1.0):
        tt = max(m["max_v"] - m["min_v"], 0.0)
        pay = max(0.15 * tt, 0.1) * carpan
        alt, ust = m["min_v"] - pay, m["max_v"] + pay
        if ust - alt < 0.5:
            orta = (alt + ust) / 2
            alt, ust = orta - 0.25, orta + 0.25
        alt, ust = max(GUVENLI_ALT_V, math.floor(alt * 100) / 100), min(GUVENLI_UST_V, math.ceil(ust * 100) / 100)
        return alt, ust

    alt, ust = aralik_sec(m)
    # 2) Frekans: hızlıdan yavaşa (hızlı deneme önce yapıldığı için yavaş denemelerde örtüşme olmaz)
    frekans = None
    for sure_ms in (0.5, 20.0, 400.0, 1000.0):
        r, m = await dene(sure_ms, 6000, alt, ust, bekleme_ms=min(sure_ms, 50.0))
        adimlar.append(f"frekans: {sure_ms:g} ms penceresi → {m['frekans_hz']} Hz ({m['periyot_sayisi']} periyot)")
        if m["frekans_hz"] and m["periyot_sayisi"] >= 2 and m["frekans_hz"] <= m["ornekleme_hizi_hz"] / 5:
            frekans = m["frekans_hz"]
            break
    # 3) Son yakalama: ~5 periyot
    notlar = []
    if frekans:
        sure_ms = min(max(5000.0 / frekans, 0.0025), SURE_UST_MS)
        n = max(ORNEK_ALT, min(ornek, int(sure_ms / 1000 / 50e-9)))   # tek analog kanal en çok 20 MS/s
    else:
        sure_ms, n = 20.0, ornek
        notlar.append("Periyodik sinyal bulunamadı (DC, çok yavaş/çok hızlı ya da çok küçük sinyal); 20 ms'lik "
                      "pencere kullanıldı.")
    for tur in range(3):
        tetik_v = round(min(max((m["min_v"] + m["max_v"]) / 2, alt), ust), 3) if frekans else None
        r, m = await dene(sure_ms, n, alt, ust, tetik_v=tetik_v,
                          bekleme_ms=min(250.0, max(50.0, 1500.0 / frekans if frekans else 50.0)), nokta=noktalar)
        if not m.get("kirpilma") or (alt <= GUVENLI_ALT_V and ust >= GUVENLI_UST_V):
            break
        # deneme penceresi sinyalin tepe/dip değerini kaçırmış: aralığı genişletip yinele
        alt, ust = aralik_sec(m, carpan=3.0 * (tur + 1))
        if "alt" in m["kirpilma"]:
            alt = max(GUVENLI_ALT_V, alt - (ust - alt) / 2)
        if "ust" in m["kirpilma"]:
            ust = min(GUVENLI_UST_V, ust + (ust - alt) / 2)
        adimlar.append(f"kırpılma görüldü, aralık {alt:g}..{ust:g} V yapıldı")
    r["notlar"] = notlar + r["notlar"]
    r["otomatik_ayar_adimlari"] = adimlar
    return r


@mcp.tool()
async def grafik() -> Image:
    """Son yakalamanın (yakala ya da otomatik_ayar) grafiğini PNG olarak döndürür. Analog kanallar
    volt, lojik kanallar basamaklı 0/1 olarak çizilir; tetik anı ve seviyesi kesikli çizgiyle işaretlenir.
    Önce bir yakalama yapılmış olmalıdır. (Dalga şeklini sayısal görmek için yakala'da noktalar=100 verin.)"""
    if not _D.son:
        raise AracHatasi("Henüz yakalama yok: önce yakala ya da otomatik_ayar aracını çalıştırın.")
    return Image(data=_png(_D.son), format="png")


def _png(son):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    izler, bilgi = son["izler"], son["bilgi"]
    ayar = bilgi["ayarlar"]
    t_son = max(float(iz["timestamps"][-1]) for iz in izler.values())
    carpan, birim = (1e6, "µs") if t_son < 1e-3 else ((1e3, "ms") if t_son < 1 else (1, "s"))
    n = len(izler)
    fig = Figure(figsize=(9, 1.4 + 1.5 * n))
    FigureCanvasAgg(fig)
    eksenler = fig.subplots(n, 1, sharex=True, squeeze=False)[:, 0]
    tetik_ani = ayar["tetik_ani_ms"]
    for ax, (ad, iz) in zip(eksenler, izler.items()):
        t = np.asarray(iz["timestamps"], dtype=float) * carpan
        if ad.startswith("L"):
            ax.step(t, iz["samples"], where="post", lw=1.1, color="tab:green")
            ax.set_ylim(-0.2, 1.2)
            ax.set_yticks([0, 1])
            ax.set_ylabel(ad)
        else:
            ax.plot(t, iz["samples"], lw=1.0, color="tab:blue" if ad == "A" else "tab:red")
            ax.set_ylabel(f"{ad} (V)")
            if ad == ayar["tetik_kanali"] and ayar["tetik_v"] is not None:
                ax.axhline(ayar["tetik_v"], color="tab:orange", ls=":", lw=0.9)
        if tetik_ani is not None:
            ax.axvline(tetik_ani / 1000 * carpan, color="tab:orange", ls="--", lw=0.9)
        ax.grid(alpha=0.3)
        ax.margins(x=0)
    eksenler[-1].set_xlabel(f"zaman ({birim})")
    hiz = ayar["ornekleme_hizi_hz"]
    hiz_m = f"{hiz / 1e6:g} MS/s" if hiz >= 1e6 else (f"{hiz / 1e3:g} kS/s" if hiz >= 1e3 else f"{hiz:g} S/s")
    eksenler[0].set_title(f"BitScope — {ayar['sure_ms']:g} ms, {hiz_m}, {bilgi['tetik']}"
                          + (f" ({ayar['tetik_kanali']})" if tetik_ani is not None else ""), fontsize=10)
    fig.tight_layout()
    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=110)
    return tampon.getvalue()


_AYRILMIS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _csv_yolu(dosya_adi, zaman):
    """Yalnızca veri dizininin içinde, temizlenmiş adla bir .csv yolu döndür; dışarı çıkışı reddet."""
    dizin = AYAR.veri_dizini.resolve()
    ad = (dosya_adi or "").strip() or f"yakalama_{zaman}"
    if (any(c in ad for c in "/\\:") or ".." in ad or ad.startswith((".", "~")) or Path(ad).is_absolute()
            or "\x00" in ad):
        raise AracHatasi("dosya_adi yalnızca bir dosya adı olmalı: klasör, sürücü harfi, '..' ya da mutlak yol "
                         f"içeremez. Dosyalar yalnızca şu dizine yazılır: {dizin}")
    if ad.lower().endswith(".csv"):
        ad = ad[:-4]
    ad = re.sub(r"[^\w\-. ]", "_", ad).strip(" .")[:80]
    if not ad or ad.upper().split(".")[0] in _AYRILMIS:
        raise AracHatasi("dosya_adi geçersiz (boş ya da Windows'ta ayrılmış bir ad).")
    yol = (dizin / f"{ad}.csv").resolve()
    if yol.parent != dizin:
        raise AracHatasi(f"Dosyalar yalnızca şu dizine yazılır: {dizin}")
    return yol


@mcp.tool()
async def kaydet_csv(dosya_adi: str | None = None, uzerine_yaz: bool = False, excel_tr: bool = False) -> dict:
    """Son yakalamayı CSV dosyasına yazar (zaman sütunu + her kanal için bir sütun).

    dosya_adi: yalnızca dosya adı (klasör, '..' ya da mutlak yol kabul edilmez); verilmezse
      yakalama_<tarih_saat>.csv. Dosya yalnızca sunucunun veri dizinine yazılır
      (BITSCOPE_DATA_DIR; varsayılan sunucu klasöründeki yakalamalar/). Tam yol yanıtta döner.
    uzerine_yaz: aynı adlı dosya varsa üzerine yazılsın mı (varsayılan hayır).
    excel_tr: True ise ayırıcı ';' ve ondalık ',' kullanılır (Türkçe Excel çift tıklamayla açsın diye).
    Kanalların zaman eksenleri farklıysa (A+B birlikte) her kanal kendi zaman sütunuyla yazılır.
    """
    if not _D.son:
        raise AracHatasi("Henüz yakalama yok: önce yakala ya da otomatik_ayar aracını çalıştırın.")
    yol = _csv_yolu(dosya_adi, _D.son["zaman"])
    if yol.exists() and not uzerine_yaz:
        raise AracHatasi(f"{yol.name} zaten var; başka bir ad verin ya da uzerine_yaz=true kullanın.")
    izler = _D.son["izler"]

    def sayi(v, lojik=False):
        metin = str(int(v)) if lojik else f"{float(v):.9g}"
        return metin.replace(".", ",") if excel_tr else metin

    zamanlar = [list(iz["timestamps"]) for iz in izler.values()]
    ortak = all(z == zamanlar[0] for z in zamanlar)
    if ortak:
        baslik = ["zaman_s"] + list(izler)
        sutunlar = [[sayi(v) for v in zamanlar[0]]]
    else:
        baslik, sutunlar = [], []
    for ad, iz in izler.items():
        lojik = ad.startswith("L")
        if not ortak:
            baslik += [f"zaman_{ad}_s", ad]
            sutunlar.append([sayi(v) for v in iz["timestamps"]])
        sutunlar.append([sayi(v, lojik) for v in iz["samples"]])
    satir = max(len(s) for s in sutunlar)
    try:
        yol.parent.mkdir(parents=True, exist_ok=True)
        with open(yol, "w", newline="", encoding="utf-8-sig" if excel_tr else "utf-8") as f:
            yazici = csv.writer(f, delimiter=";" if excel_tr else ",")
            yazici.writerow(baslik)
            for i in range(satir):
                yazici.writerow([s[i] if i < len(s) else "" for s in sutunlar])
    except OSError as e:
        raise AracHatasi(f"Dosya yazılamadı ({yol}): {e}") from e
    return {"dosya": str(yol), "satir": satir, "sutunlar": baslik,
            "birimler": "zaman saniye, analog kanallar volt, lojik kanallar 0/1"}


@mcp.tool()
async def sinyal_uret(frekans_hz: float, sekil: Sekil = "sine", alt_v: float = 0.0, ust_v: float = 3.3) -> dict:
    """Dahili dalga üretecinden (AWG) sürekli sinyal verir.

    frekans_hz: yaklaşık 0.6 Hz – 24 kHz (24242 Hz). Cihaz her frekansı tam üretemez; en yakın
      üretilebilir frekans kullanılır ve gercek_frekans_hz olarak döner (sapma en çok %1).
    sekil: sine (sinüs), triangle (üçgen), exponential (üstel), square (kare).
    alt_v / ust_v: çıkış seviyeleri, 0 ≤ alt_v < ust_v ≤ 3.3 V.
    ÇIKIŞ PİNİ: L4 (tek bir BS05 kartında ölçülerek doğrulandı). Sinyali ölçmek için bu pini
    bir kabloyla CH A ya da CH B girişine bağlayın. Üreteç çalışırken L4 yakalanamaz.
    Saat üreteci (saat_uret) çalışıyorsa önce otomatik durdurulur; ikisi aynı anda çalışmaz.
    durdur çağrılana dek çalışır.
    """
    if not (math.isfinite(frekans_hz) and SINYAL_F_ALT <= frekans_hz <= SINYAL_F_UST):
        raise AracHatasi(f"frekans_hz {SINYAL_F_ALT}–{SINYAL_F_UST} Hz arasında olmalı (verilen: {frekans_hz}). "
                         f"Daha yüksek kare dalga için saat_uret kullanın ({SAAT_F_ALT} Hz ve üstü).")
    if not (math.isfinite(alt_v) and math.isfinite(ust_v) and 0 <= alt_v < ust_v <= URETEC_UST_V):
        raise AracHatasi(f"0 ≤ alt_v < ust_v ≤ {URETEC_UST_V} V olmalı (verilen: {alt_v}..{ust_v}).")
    u = {"tur": "sinyal", "frekans_hz": frekans_hz, "sekil": sekil, "alt_v": alt_v, "ust_v": ust_v}

    async def fn(s):
        durdurulan = await _digerini_durdur(s, "sinyal")
        gercek = await _uretec_baslat(s, u)
        _D.uretec = u
        return gercek, durdurulan

    (gercek, durdurulan), notlar = await _calistir(fn, AYAR.pay_s + _aktarim_s(600), uretec_geri_yukle=False)
    sonuc = {"gercek_frekans_hz": _yuv(gercek, 8), "sapma_yuzde": round(abs(gercek - frekans_hz) / frekans_hz * 100, 4),
             "sekil": sekil, "alt_v": alt_v, "ust_v": ust_v,
             "cikis_pini": f"{PIN_SINYAL} ({PIN_SINYAL_NOTU}) — ölçmek için CH A/CH B'ye "
                           "kabloyla bağlayın"}
    if durdurulan:
        notlar.append("Saat üreteci çalışıyordu; otomatik durduruldu (ikisi aynı anda çalışmaz).")
    if notlar:
        sonuc["notlar"] = notlar
    return sonuc


@mcp.tool()
async def saat_uret(frekans_hz: float, doluluk: float = 0.5) -> dict:
    """0–3.3 V kare dalga (saat) üretir.

    frekans_hz: 611 Hz – 20 MHz. Üretilebilen frekanslar 40 MHz / N'dir (N = 2..65535 tam sayı);
      en yakın olan kullanılır ve gercek_frekans_hz olarak döner. Yüksek frekanslarda adımlar
      kabadır (ör. 20, 13.3, 10, 8 MHz) — sapma_yuzde alanına bakın. MHz düzeyi donanımda doğrulanmadı.
    doluluk: yüksek kalma oranı, 0–1 arası (uçlar hariç); gerçek değer gercek_doluluk olarak döner.
    ÇIKIŞ PİNİ: sürücü koduna göre büyük olasılıkla L5 pini (donanımda DOĞRULANMADI). Ölçmek için
    bu pini kabloyla CH A/CH B'ye bağlayın. Saat çalışırken L5 yakalanamaz.
    Sinyal üreteci (sinyal_uret) çalışıyorsa önce otomatik durdurulur; ikisi aynı anda çalışmaz.
    durdur çağrılana dek çalışır.
    """
    if not (math.isfinite(frekans_hz) and SAAT_F_ALT <= frekans_hz <= SAAT_F_UST):
        raise AracHatasi(f"frekans_hz {SAAT_F_ALT} Hz – {SAAT_F_UST / 1e6:g} MHz arasında olmalı (verilen: {frekans_hz}). "
                         f"Daha düşük frekans için sinyal_uret (sekil=\"square\") kullanın.")
    if not (math.isfinite(doluluk) and 0 < doluluk < 1):
        raise AracHatasi("doluluk 0 ile 1 arasında olmalı (uçlar hariç), örn. 0.5.")
    u = {"tur": "saat", "frekans_hz": frekans_hz, "doluluk": doluluk}

    async def fn(s):
        durdurulan = await _digerini_durdur(s, "saat")
        gercek = await _uretec_baslat(s, u)
        _D.uretec = u
        return gercek, durdurulan

    ((gercek_f, gercek_d), durdurulan), notlar = await _calistir(fn, AYAR.pay_s + _aktarim_s(300),
                                                                 uretec_geri_yukle=False)
    sapma = abs(gercek_f - frekans_hz) / frekans_hz * 100
    sonuc = {"gercek_frekans_hz": _yuv(gercek_f, 8), "sapma_yuzde": round(sapma, 4), "gercek_doluluk": round(gercek_d, 5),
             "cikis_pini": f"{PIN_SAAT} ({PIN_SAAT_NOTU}) — ölçmek için CH A/CH B'ye "
                           "kabloyla bağlayın"}
    if durdurulan:
        notlar.append("Sinyal üreteci çalışıyordu; otomatik durduruldu (ikisi aynı anda çalışmaz).")
    if sapma > 0.01:
        notlar.append(f"İstenen frekans tam üretilemiyor; en yakın değer {gercek_f:.6g} Hz kullanıldı.")
    if notlar:
        sonuc["notlar"] = notlar
    return sonuc


@mcp.tool()
async def durdur() -> dict:
    """Çalışan sinyal/saat üretecini durdurur ve seri bağlantıyı kapatır (port serbest kalır;
    örneğin BitScope DSO programını açabilmek için). Sonraki araç çağrısı yeniden bağlanır."""
    if _D.scope is None and _D.uretec is None:
        return {"durduruldu": [], "baglanti": "zaten kapalı"}

    async def fn(s):
        return [d for d in (await _digerini_durdur(s, "saat"), await _digerini_durdur(s, "sinyal")) if d]

    sonuc = {}
    try:
        sonuc["durduruldu"], _ = await _calistir(fn, AYAR.pay_s + _aktarim_s(200), uretec_geri_yukle=False)
    except AracHatasi as e:
        sonuc.update(durduruldu=[], uyari=f"Üreteç durdurma komutu gönderilemedi: {e}")
    finally:
        _D.uretec = None
        _birak()
    sonuc["baglanti"] = "kapatıldı"
    return sonuc


if __name__ == "__main__":
    mcp.run()
