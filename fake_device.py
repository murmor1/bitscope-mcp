"""Sahte BitScope BS05: seri port yerine geçen, bellekte çalışan bir VM cihazı.

Amaç: gerçek sürücüyü (scopething/scope.py + vm.py) donanım olmadan uçtan uca
çalıştırmak. Sunucu `BITSCOPE_SIM=1` ile bu sahte cihazı kullanır; testler de aynı
cihazı kullanır.

ÖNEMLİ SINIRLAMA: Bu cihazın protokolü gerçek kart gözlenerek değil, sürücünün
ne gönderip ne beklediği okunarak yazıldı (vm.py `set_registers`, `issue`,
`read_replies`; scope.py `capture`, `start_waveform`, `start_clock`). Yani sürücü ile
sunucu arasındaki uyumu ve sunucunun mantığını sınar; gerçek kartın böyle
davrandığını KANITLAMAZ. Ayrıca üreteç çıkışının CH A/CH B'ye kabloyla bağlı olduğu
varsayılır (gerçekte bu kabloyu kullanıcı takar).

Davranış kipleri (`AYAR.kip`, başlangıç değeri `BITSCOPE_SIM_KIP`):
  normal       her şeye yanıt verir
  sus          `D` (tetikli yakalama) komutunu yankılar, sonra tamamen susar
  bekle        `D` sonrası tetik hiç gelmez; `K` (iptal) gelince "Stop" yanıtı verir
  bozuk_yanki  `AYAR.bozuk_sonra` bayttan sonra yankıyı bozar
  olu          hiçbir şeye yanıt vermez
"""
import asyncio
import os
import struct

import numpy as np

import surucu

_R = surucu.vm.Registers
_SAAT_HZ = 40_000_000
_TIK = 1 / _SAAT_HZ
_ZA_TIK = 256 * _TIK                 # Timeout yazmacının birimi (scope.py timeout_clock_period)
# scope.py'deki varsayılan 'x1' analog parametreleri (la, lb, lc, ha, hb, hc, scale, offset)
_LA, _LB, _LC, _HA, _HB, _HC, _OLCEK, _OFSET = 1.1, -.05, 0, 1.1, -.05, -.05, 18.333, -7.517
_LOJIK_V = 3.3
_HEX = b"0123456789abcdef"


class Ayar:
    """Sahte cihazın davranış ayarları (testler değiştirir)."""

    def __init__(self):
        self.sifirla()

    def sifirla(self):
        self.kip = os.environ.get("BITSCOPE_SIM_KIP", "normal") or "normal"
        self.bozuk_sonra = 0          # bozuk_yanki kipinde doğru yankılanacak bayt sayısı
        self.revizyon = "BS000501"
        self.dogru_baud = None        # verilirse yalnızca bu hızda açılınca yanıt verir
        self.kaynak = {}              # {"A": f(t)->V, "B": f(t)->V, "L": f(t)->uint8}
        self.gurultu_v = 0.002


AYAR = Ayar()


class SahteBitScope:
    """Bayt alan, bayt döndüren saf durum makinesi (G/Ç yok)."""

    def __init__(self, ayar=AYAR, baud=None):
        self.ayar = ayar
        self.baud = baud
        self.sayac = 0                # şimdiye dek yankılanan bayt
        self.zaman = 0.0              # cihazın sanal saati (s)
        self._rng = np.random.default_rng(1)
        self._sifirla()

    # -- durum -----------------------------------------------------------
    def _sifirla(self):
        self.yazmac = bytearray(256)
        self.r0 = 0
        self.adres = 0
        self.dalga_tablosu = bytearray(1024)
        self.sekil = (0, 0.5)         # Y komutunda: (Mode, Ratio)
        self.cevrim = (1.0, 0.0)      # X komutunda: (Level, Offset)
        self.awg = None               # {"f","sekil","sim","alt","ust"}
        self.awg_etkin = False        # KitchenSinkB.WaveformGeneratorEnable, U ile kilitlenir
        self.saat = None              # {"f","doluluk"}
        self.yakalama = None
        self.sustu = False
        self.bekliyor = False

    def _olu(self):
        if self.ayar.kip == "olu":
            return True
        dogru = self.ayar.dogru_baud
        return dogru is not None and (self.baud or 9600) != dogru

    def oku(self, ad):
        r = _R[ad]
        ham = bytes(self.yazmac[r.base:r.base + r.width])
        if r.dtype[0] == "S":            # vm.Register.decode 4 bayttan kısa işaretli değerde işareti genişletmiyor
            ham += (b"\xff" if ham[-1] & 0x80 else b"\x00") * (4 - len(ham))
        return r.decode(ham)

    # -- sinyal modeli ---------------------------------------------------
    def _uretec(self, t):
        """Üreteç çıkışı (V) ya da üreteç yoksa None."""
        if self.awg and self.awg_etkin:
            g = self.awg
            faz = (t * g["f"]) % 1.0
            sim = min(max(g["sim"], 1e-3), 1 - 1e-3)
            if g["sekil"] == 0:
                y = 0.5 + 0.5 * np.sin(2 * np.pi * faz)
            elif g["sekil"] == 1:
                y = np.where(faz < sim, faz / sim, (1 - faz) / (1 - sim))
            elif g["sekil"] == 2:
                y = np.where(faz < sim, 1 - np.exp(-5 * faz / sim), np.exp(-5 * (faz - sim) / (1 - sim)))
            else:
                y = (faz < sim).astype(float)
            return g["alt"] + (g["ust"] - g["alt"]) * y
        if self.saat:
            return _LOJIK_V * (((t * self.saat["f"]) % 1.0) < self.saat["doluluk"])
        return None

    def volt(self, kanal, t, gurultu=True):
        kaynak = self.ayar.kaynak.get(kanal)
        if kaynak is not None:
            v = np.asarray(kaynak(t), dtype=float)
        else:
            u = self._uretec(t)
            if u is None:
                v = np.zeros(len(t))
            else:
                v = u if kanal == "A" else u / 2      # B: yarıya bölünmüş kopya
        if gurultu and self.ayar.gurultu_v:
            v = v + self._rng.normal(0, self.ayar.gurultu_v, len(t))
        return v

    def lojik(self, t, karsilastirici=False):
        """8 bitlik lojik sözcük dizisi."""
        kaynak = self.ayar.kaynak.get("L")
        if kaynak is not None:
            w = np.asarray(kaynak(t)).astype(np.uint8)
        else:
            w = np.zeros(len(t), dtype=np.uint8)
            for n in range(8):
                w |= ((((t * 1000.0 / (1 << n)) % 1.0) < 0.5).astype(np.uint8) << n)
            if self.awg and self.awg_etkin:
                orta = (self.awg["alt"] + self.awg["ust"]) / 2
                w = (w & ~np.uint8(0x10)) | ((self._uretec(t) > orta).astype(np.uint8) << 4)
            if self.saat:
                w = (w & ~np.uint8(0x20)) | ((self._uretec(t) > 1.65).astype(np.uint8) << 5)
        if karsilastirici:
            seviye = self.oku("TriggerLevel") * _OLCEK + _OFSET
            ksa = self.oku("KitchenSinkA")
            if ksa & 0x80:
                w = (w & np.uint8(0x7f)) | ((self.volt("A", t, False) > seviye).astype(np.uint8) << 7)
            if ksa & 0x40:
                w = (w & np.uint8(0xbf)) | ((self.volt("B", t, False) > seviye).astype(np.uint8) << 6)
        return w

    def _aralik(self):
        """ConverterLo/Hi yazmaçlarından ölçüm aralığını (V) geri hesapla (calculate_lo_hi'nin tersi)."""
        dl, dh = self.oku("ConverterLo"), self.oku("ConverterHi")
        lo, hi = np.linalg.solve([[_LA, _LB], [_HB, _HA]], [dl - _LC, dh - _HC])
        return lo * _OLCEK + _OFSET, hi * _OLCEK + _OFSET

    # -- yakalama --------------------------------------------------------
    def _tetik_ara(self, t0, dt, bekleme):
        """Tetik koşulunun sağlandığı ilk anı bul; yoksa None."""
        maske, mantik = self.oku("TriggerMask"), self.oku("TriggerLogic")
        aktif = ~maske & 0xff
        ters = bool(self.oku("SpockOption") & 0x40)
        kenar = self.oku("TriggerIntro") > 0
        if not aktif:
            return None
        adim = min(int(bekleme / dt) + 1, 3_000_000)
        onceki = None
        for bas in range(0, adim, 200_000):
            t = t0 + (bas + np.arange(min(200_000, adim - bas))) * dt
            kosul = ((self.lojik(t, True) & aktif) == (mantik & aktif)) ^ ters
            if kenar:
                once = np.concatenate(([True if onceki is None else onceki], kosul[:-1]))
                bulunan = np.nonzero(kosul & ~once)[0]
            else:
                bulunan = np.nonzero(kosul)[0]
            if len(bulunan):
                return float(t[bulunan[0]])
            onceki = bool(kosul[-1])
        return None

    def _yakala(self, iptal=False):
        dt = max(1, self.oku("ClockTicks")) * max(1, self.oku("ClockScale")) * _TIK
        giris, cikis = self.oku("TraceIntro"), self.oku("TraceOutro")
        ti, to = 2 * self.oku("TriggerIntro"), 2 * self.oku("TriggerOutro")
        toplam = giris + ti + to + cikis
        za = self.oku("Timeout")
        bekleme = za * _ZA_TIK - (ti + to + cikis + 2) * dt if za else 1.0
        t0 = self.zaman + (giris + ti) * dt
        t_tetik = None if iptal else self._tetik_ara(t0, dt, max(bekleme, 0.0))
        if t_tetik is None:
            if not za and not iptal:
                return None                       # zaman aşımı yok: tetik gelene dek bekler
            kod = 3 if iptal else 1
            t_tetik = t0 + (0.0 if iptal else max(bekleme, 0.0))
        else:
            kod = 0
        mod = self.oku("TraceMode")
        genislik = 12288 // (2 if mod in (18, 19) else 1)
        if self.oku("BufferMode") in (2, 3):
            genislik //= 2
        self.yakalama = dict(t_ilk=t_tetik - (giris + ti) * dt, dt=dt, toplam=toplam, son=toplam,
                             genislik=genislik, kanallar=[k for i, k in enumerate("AB") if self.oku("AnalogEnable") >> i & 1] or ["A"],
                             aralik=self._aralik())
        self.zaman = t_tetik + (to + cikis) * dt + 0.0137
        damga = int(self.zaman / _TIK) & 0xffffffff
        return f"{kod:02x}\r{damga:08x}\r{toplam:06x}\r".encode()

    def _dok(self):
        n, kanal, kip = self.oku("DumpCount"), self.oku("DumpChan"), self.oku("DumpMode")
        y = self.yakalama
        if y is None:
            return bytes(n * (2 if kip == 5 and kanal < 128 else 1))
        goreli = (self.oku("SampleAddress") - (y["son"] - y["toplam"])) % y["genislik"]
        if goreli > y["genislik"] // 2:
            goreli -= y["genislik"]
        if kanal >= 128:
            t = y["t_ilk"] + (goreli + np.arange(n)) * y["dt"]
            return self.lojik(t).tobytes()
        kanallar = y["kanallar"]                     # DumpChan: etkin analog kanallar arasındaki sıra
        kanal = min(kanal, len(kanallar) - 1)
        t = y["t_ilk"] + (goreli + np.arange(n) * len(kanallar) + kanal) * y["dt"]
        alt, ust = y["aralik"]
        oran = np.clip((self.volt(kanallar[kanal], t) - alt) / (ust - alt), 0.0, 1.0)
        if kip == 5:                                 # Native: 16 bit, büyük uçlu, işaretli (12 bit çözünürlük)
            deger = np.minimum(np.floor(oran * 4096), 4095).astype(np.int32) * 16 - 32768
            return deger.astype(">i2").tobytes()
        return np.minimum(np.floor(oran * 256), 255).astype(np.uint8).tobytes()

    # -- komut işleme ----------------------------------------------------
    def besle(self, veri):
        """Yazılan baytları işle; cihazın göndereceği baytları döndür."""
        cikti = bytearray()
        for b in veri:
            if self._olu() or self.sustu:
                continue
            k = bytes([b])
            if k == b"!":
                self._sifirla()
                cikti += b"!"
                continue
            self.sayac += 1
            if self.ayar.kip == "bozuk_yanki" and self.sayac > self.ayar.bozuk_sonra:
                cikti += b"#"
            else:
                cikti += k
            if k in _HEX:
                self.r0 = ((self.r0 << 4) | _HEX.index(k)) & 0xff
            elif k == b"[":
                self.r0 = 0
            elif k == b"@":
                self.adres = self.r0
            elif k == b"s":
                self.yazmac[self.adres] = self.r0
            elif k == b"n":
                self.adres = (self.adres + 1) & 0xff
            elif k == b"z":
                self.yazmac[self.adres] = self.r0
                self.adres = (self.adres + 1) & 0xff
            elif k == b"p":
                cikti += f"\r{self.yazmac[self.adres]:02x}\r".encode()
            elif k == b"?":
                cikti += f"\r{self.ayar.revizyon}\r".encode()
            elif k == b"U":
                self.awg_etkin = bool(self.oku("KitchenSinkB") & 0x40)
            elif k == b"Y":
                self.sekil = (self.oku("Mode"), self.oku("Ratio"))
            elif k == b"X":
                self.cevrim = (self.oku("Level"), self.oku("Offset"))
            elif k == b"W":
                a = self.oku("Address")
                self.dalga_tablosu[a % 1024] = self.r0
                self.yazmac[_R["Address"].base:_R["Address"].base + 2] = struct.pack("<H", (a + 1) & 0xffff)
            elif k == b"Z":
                self._ureteci_ayarla()
            elif k == b"D":
                if self.ayar.kip == "sus":
                    self.sustu = True
                elif self.ayar.kip == "bekle":
                    self.bekliyor = True
                else:
                    yanit = self._yakala()
                    if yanit is None:
                        self.bekliyor = True
                    else:
                        cikti += yanit
            elif k == b"K":
                if self.bekliyor:
                    self.bekliyor = False
                    cikti += self._yakala(iptal=True)
            elif k == b"A":
                cikti += self._dok()
            # diğer komutlar ('>', '<', 'T', 'S', 'R', 'r', 'w' ...) yalnızca yankılanır
        return bytes(cikti)

    def _ureteci_ayarla(self):
        komut = self.oku("Cmd")
        if komut == 1:                                # durdur (scope.py stop_waveform / stop_clock)
            self.awg = None
            self.saat = None
        elif komut == 2:                              # dalga üreteci (scope.py start_waveform)
            saat = max(1, self.oku("Clock"))
            duzey, ofset = self.cevrim
            orta = (ofset + 0.5) * _LOJIK_V
            genlik = duzey * _LOJIK_V
            self.awg = dict(f=_SAAT_HZ * self.oku("Ratio") / 1024 / saat, sekil=self.sekil[0], sim=self.sekil[1],
                            alt=orta - genlik / 2, ust=orta + genlik / 2)
        elif komut == 3:                              # saat üreteci (scope.py start_clock)
            tik = max(2, self.oku("Clock"))
            self.saat = dict(f=_SAAT_HZ / tik, doluluk=self.oku("Fall") / tik)


class SahteAkis:
    """`streams.SerialStream` yerine geçer (aynı arayüz: write/drain/read/readexactly/close)."""

    acilanlar = []                   # testler için: açılan her bağlantının anahtar sözcükleri

    @classmethod
    def devices_matching(cls, vid=None, pid=None, serial_number=None):
        yield "SIM"

    def __init__(self, device, use_threads=None, loop=None, **kwargs):
        self._device = device
        self.kwargs = kwargs
        self.cihaz = SahteBitScope(AYAR, baud=kwargs.get("baudrate"))
        self._tampon = bytearray()
        self._olay = asyncio.Event()
        self._kapali = False
        SahteAkis.acilanlar.append(kwargs)

    def __repr__(self):
        return f"<SahteAkis:{self._device}>"

    def close(self):
        self._kapali = True

    def write(self, data):
        if self._kapali:
            raise OSError("sahte port kapalı")
        self._tampon += self.cihaz.besle(bytes(data))
        if self._tampon:
            self._olay.set()

    async def drain(self):
        await asyncio.sleep(0)

    async def read(self, nbytes=None):
        # Gerçek portta olduğu gibi: veri yoksa (port kapansa bile) iptal edilene dek bekler.
        while not self._tampon or self._kapali:
            self._olay.clear()
            await self._olay.wait()
        n = len(self._tampon) if nbytes is None else min(nbytes, len(self._tampon))
        veri = bytes(self._tampon[:n])
        del self._tampon[:n]
        return veri

    async def readexactly(self, nbytes):
        veri = b""
        while len(veri) < nbytes:
            veri += await self.read(nbytes - len(veri))
        return veri
