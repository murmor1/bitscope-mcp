"""Sahte cihazın, sürücünün (vm.py / scope.py) kodlamasıyla uyumu."""
import numpy as np
import pytest

import fake_device
import surucu
from conftest import kos

vm = surucu.vm


def baglan():
    surucu.streams.SerialStream = fake_device.SahteAkis
    return surucu.scope.Scope().connect("file:SIM")


def test_yukleyici_genel_adlari_sizdirmaz():
    import sys
    for ad in ("utils", "vm", "streams", "scope"):
        assert ad not in sys.modules or not getattr(sys.modules[ad], "__file__", "").startswith(str(surucu._KOK))
    assert surucu.scope.vm is surucu.vm and surucu.scope.streams is surucu.streams


def test_sifirlama_ve_revizyon():
    c = fake_device.SahteBitScope()
    assert c.besle(b"!") == b"!"
    assert c.besle(b"?") == b"?\rBS000501\r"


def test_yazmac_makinesi_surucu_kodlamasiyla():
    async def govde():
        s = await baglan()
        c = s._writer.cihaz
        degerler = dict(TraceIntro=250, TraceOutro=742, Timeout=0xbeef, ClockTicks=200, ClockScale=1,
                        TriggerLevel=0.4321, ConverterLo=0.25, ConverterHi=0.75, SampleAddress=0x012345,
                        TriggerLogic=0x80, TriggerMask=0x7f, Offset=-0.25, Ratio=3.5, KitchenSinkB=0xc0, Map5=0x12,
                        TraceDelay=0, Prelude=0)
        await s.set_registers(**degerler)
        for ad, beklenen in degerler.items():
            assert c.oku(ad) == pytest.approx(beklenen, abs=1 / 65536), ad
        assert await s.get_register("Timeout") == 0xbeef          # 'p' yanıtı
        assert await s.get_register("SampleAddress") == 0x012345
        s.close()
    kos(govde())


def test_surucu_ile_yakalama_ve_dokum_boyutlari():
    async def govde():
        s = await baglan()
        await s.start_waveform(1000, "sine", low=0.5, high=2.5)
        for kanallar, n, beklenen in ((["A"], 1000, {"A": 1000}), (["A", "B"], 1000, {"A": 500, "B": 500}),
                                      (["A", "L1"], 1000, {"A": 1000, "L1": 1000}), (["L"], 1000, {"L0": 1000}),
                                      (["A"], 5000, {"A": 5000})):
            izler = await s.capture(kanallar, period=5e-3, nsamples=n, timeout=0.2, low=0, high=3.3)
            for ad, adet in beklenen.items():
                assert len(izler[ad].samples) == adet, (kanallar, ad)
        izler = await s.capture(["A", "B"], period=5e-3, nsamples=1000, timeout=0.2, low=0, high=3.3)
        a, b = np.array(izler.A.samples), np.array(izler.B.samples)
        assert izler.A.cause == "trigger"
        assert a.min() == pytest.approx(0.5, abs=0.03) and a.max() == pytest.approx(2.5, abs=0.03)
        assert b.max() == pytest.approx(1.25, abs=0.03)             # sahte cihazda B = üreteç/2
        s.close()
    kos(govde())


def test_aralik_disi_kirpilir():
    async def govde():
        fake_device.AYAR.kaynak["A"] = lambda t: 5.0 + 0 * t
        s = await baglan()
        izler = await s.capture(["A"], period=1e-3, nsamples=500, timeout=0.01, low=0, high=3.3)
        assert max(izler.A.samples) < 3.3 and min(izler.A.samples) > 3.25
        assert izler.A.cause == "timeout"
        s.close()
    kos(govde())


def test_kipler():
    c = fake_device.SahteBitScope()
    fake_device.AYAR.kip = "olu"
    assert c.besle(b"!?") == b""
    fake_device.AYAR.kip = "sus"
    assert c.besle(b"!?") == b"!?\rBS000501\r"
    assert c.besle(b"sD") == b"sD" and c.besle(b"K?!") == b""     # D'den sonra tam sessizlik
    fake_device.AYAR.kip = "bekle"
    c = fake_device.SahteBitScope()
    assert c.besle(b"D") == b"D"
    yanit = c.besle(b"K")
    assert yanit.startswith(b"K03\r") and yanit.count(b"\r") == 3  # Stop kodu + zaman damgası + adres
    fake_device.AYAR.kip = "bozuk_yanki"
    fake_device.AYAR.bozuk_sonra = 2
    c = fake_device.SahteBitScope()
    assert c.besle(b"abcd") == b"ab##"
