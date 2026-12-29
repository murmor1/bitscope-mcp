"""Gerçek pyserial + gerçek streams.SerialStream, sahte cihaza bir sözde terminal (pty) ile bağlanır.

Bellek içi sahte akışın atladığı katmanı (seri port G/Ç'si, portu kapatma, Windows'ta
kullanılan iş parçacıklı okuma yolu) sınar. Yalnızca POSIX'te çalışır; Windows'un kendi
seri sürücüsünü ve gerçek kartı KANITLAMAZ.
"""
import os
import select
import sys
import threading
import time

import pytest

import fake_device
import server
from conftest import kos
from server import AracHatasi

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="pty yalnızca POSIX'te var")


class PtyKopru:
    """Sahte cihazı bir pty'nin ana ucuna bağlayan iş parçacığı."""

    def __init__(self):
        import tty
        self.ana, self.uydu = os.openpty()
        tty.setraw(self.uydu)
        self.yol = os.ttyname(self.uydu)
        self.cihaz = fake_device.SahteBitScope(fake_device.AYAR)
        self._dur = False
        self._is = threading.Thread(target=self._dongu, daemon=True)
        self._is.start()

    def _dongu(self):
        while not self._dur:
            okunur, _, _ = select.select([self.ana], [], [], 0.05)
            if not okunur:
                continue
            try:
                cikti = self.cihaz.besle(os.read(self.ana, 4096))
            except OSError:
                continue
            while cikti and not self._dur:
                _, yazilir, _ = select.select([], [self.ana], [], 0.05)
                if yazilir:
                    cikti = cikti[os.write(self.ana, cikti[:1024]):]

    def kapat(self):
        self._dur = True
        self._is.join(2)
        os.close(self.ana)
        os.close(self.uydu)


@pytest.fixture
def kopru():
    k = PtyKopru()
    server.AYAR.sim = False
    server.AYAR.port = k.yol
    server.AYAR.pay_s = 1.5
    server.AYAR.baglanti_s = 1.5
    yield k
    server._sifirla()
    k.kapat()


@pytest.mark.parametrize("thread", [False, True], ids=["posix-yolu", "windows-thread-yolu"])
def test_gercek_seri_akisla_uctan_uca(kopru, thread):
    server.AYAR.thread_zorla = thread

    async def govde():
        d = await server.durum()
        assert d["bagli"] is True and d["url"] == f"file:{kopru.yol}" and d["benzetim"] is False
        assert type(server._D.scope._writer) is server._Akis and server._D.scope._writer._use_threads is thread
        r = await server.sinyal_uret(1000, "sine", 0.5, 2.5)
        assert r["gercek_frekans_hz"] == 1000
        y = await server.yakala(["A", "B", "L"], ornek=4000, sure_ms=10)      # ~10 kB ikili döküm
        a = next(k for k in y["kanallar"] if k["kanal"] == "A")
        assert y["tetik"] == "tetiklendi" and a["frekans_hz"] == pytest.approx(1000, rel=5e-3)
        assert a["min_v"] == pytest.approx(0.5, abs=0.05) and a["max_v"] == pytest.approx(2.5, abs=0.05)
        assert (await server.durdur())["durduruldu"] == ["sinyal"]
    kos(govde())


@pytest.mark.parametrize("thread", [False, True], ids=["posix-yolu", "windows-thread-yolu"])
def test_susan_cihazda_port_kapanir_ve_yeniden_baglanilir(kopru, thread):
    server.AYAR.thread_zorla = thread
    server.AYAR.baud = 115200            # aktarım süresi payı kısalsın (9600 varsayımıyla ~4 sn eklenir)

    async def govde():
        assert (await server.durum())["hiz"] == "115200"
        fake_device.AYAR.kip = "sus"
        t0 = time.monotonic()
        with pytest.raises(AracHatasi, match="yanıt vermedi"):
            await server.yakala(tetik_bekleme_ms=10)
        assert time.monotonic() - t0 < 5
        assert server._D.scope is None and not server._D.kilit.locked()
        fake_device.AYAR.kip = "normal"
        kopru.cihaz.sustu = False                                   # cihaz kendine geldi (aynı pty)
        y = await server.yakala(tetik_bekleme_ms=10)
        assert y["kanallar"][0]["ornek"] == 1000
    kos(govde())
    time.sleep(0.6)                                                 # okuma iş parçacığının bitmesini bekle
    assert threading.active_count() <= 6
