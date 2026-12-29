"""Ölçüm fonksiyonlarının bilinen dalgalarla birim testleri (donanım/sürücü gerektirmez)."""
import numpy as np
import pytest

import server

HIZ = 100_000.0


def t(n=2000):
    return np.arange(n) / HIZ


def olc(y, hiz=HIZ, alt=0.0, ust=3.3):
    return server._olc("A", y, hiz, alt, ust)


def test_temiz_sinus():
    y = 1.65 + 1.0 * np.sin(2 * np.pi * 1234.5 * t() + 0.7)
    m = olc(y)
    assert m["frekans_hz"] == pytest.approx(1234.5, rel=1e-4)
    assert m["periyot_s"] == pytest.approx(1 / 1234.5, rel=1e-4)
    assert m["periyot_sayisi"] >= 20
    assert m["ortalama_v"] == pytest.approx(1.65, abs=0.005)
    assert m["ac_rms_v"] == pytest.approx(1 / np.sqrt(2), abs=0.005)
    assert m["rms_v"] == pytest.approx(np.sqrt(1.65 ** 2 + 0.5), abs=0.005)
    assert m["doluluk"] == pytest.approx(0.5, abs=0.01)
    assert m["tam_periyot_uzerinden"] is True
    assert m["kirpilma"] is None
    assert "uyarilar" not in m


def test_gurultulu_sinus():
    rng = np.random.default_rng(3)
    y = 1.65 + 1.0 * np.sin(2 * np.pi * 500 * t(4000)) + rng.normal(0, 0.1, 4000)
    m = olc(y)
    assert m["frekans_hz"] == pytest.approx(500, rel=2e-3)      # gürültü sahte kenar üretmemeli
    assert m["periyot_sayisi"] == 18                          # 2 ms..38 ms arası yükselen kenarlar


def test_sivri_uclu_sinus():
    """Tek tük büyük sivri uçlar eşikleri (dolayısıyla frekansı) bozmamalı."""
    y = 1.0 + 0.5 * np.sin(2 * np.pi * 1000 * t())
    y[[100, 555, 1203]] = 3.2
    y[[310, 1777]] = 0.01
    m = olc(y)
    assert m["frekans_hz"] == pytest.approx(1000, rel=1e-3)
    assert m["max_v"] == pytest.approx(3.2)                       # min/max ham değerleri gösterir


def test_bir_bucuk_periyot_uyarir():
    n = 300                                                        # 3 ms'de 500 Hz = 1,5 periyot
    for faz in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0):
        m = olc(1.65 + np.sin(2 * np.pi * 500 * t(n) + faz))
        assert m["periyot_sayisi"] <= 1
        assert "uyarilar" in m and any("sure_ms" in u for u in m["uyarilar"])
        if m["frekans_hz"] is not None:
            assert m["frekans_hz"] == pytest.approx(500, rel=0.02)


def test_dusuk_genlik():
    rng = np.random.default_rng(5)
    olculur = olc(1.0 + 0.05 * np.sin(2 * np.pi * 1000 * t()) + rng.normal(0, 0.002, 2000))   # 100 mV t-t
    assert olculur["frekans_hz"] == pytest.approx(1000, rel=2e-3)
    cok_kucuk = olc(1.0 + 0.01 * np.sin(2 * np.pi * 1000 * t()) + rng.normal(0, 0.004, 2000))  # 20 mV < 3,3/64
    assert cok_kucuk["frekans_hz"] is None
    assert any("küçük" in u for u in cok_kucuk["uyarilar"])
    # aynı sinyal dar aralıkta ölçülebilir: eşik aralığa görelidir
    assert olc(1.0 + 0.01 * np.sin(2 * np.pi * 1000 * t()), alt=0.9, ust=1.1)["frekans_hz"] == pytest.approx(1000, rel=2e-3)


def test_kare_ve_doluluk():
    for doluluk in (0.5, 0.25, 0.8):
        y = 3.0 * (((t() * 2000) % 1.0) < doluluk) + 0.1
        m = olc(y)
        assert m["frekans_hz"] == pytest.approx(2000, rel=1e-3)
        assert m["doluluk"] == pytest.approx(doluluk, abs=0.02)
        assert m["ortalama_v"] == pytest.approx(0.1 + 3.0 * doluluk, abs=0.05)
        assert m["yukselme_suresi_s"] is None                     # kenar örnekleme aralığından hızlı


def test_yukselme_dusme_suresi():
    faz = (t() * 500) % 1.0                                       # yamuk: 0,2 ms yükselme, 0,4 ms düşme
    y = np.interp(faz, [0, 0.1, 0.5, 0.7, 1.0], [0, 3, 3, 0, 0])
    m = olc(y)
    assert m["yukselme_suresi_s"] == pytest.approx(0.8 * 0.2e-3, rel=0.05)
    assert m["dusme_suresi_s"] == pytest.approx(0.8 * 0.4e-3, rel=0.05)


def test_dc_ve_ac_rms():
    m = olc(np.full(1000, 2.0))
    assert m["frekans_hz"] is None and m["periyot_sayisi"] == 0
    assert m["rms_v"] == pytest.approx(2.0) and m["ac_rms_v"] == pytest.approx(0.0, abs=1e-6)


def test_ortusme_uyarisi():
    y = 1.65 + np.sin(2 * np.pi * 30_000 * t())                   # 100 kS/s'de 30 kHz > hız/5
    m = olc(y)
    assert any("aliasing" in u for u in m["uyarilar"])
    assert "uyarilar" not in olc(1.65 + np.sin(2 * np.pi * 5_000 * t()))


def test_kirpilma_bayragi():
    assert olc(np.clip(1.65 + 2.5 * np.sin(2 * np.pi * 1000 * t()), 0, 3.3 * 255 / 256))["kirpilma"] == "alt+ust"
    assert olc(np.clip(3.0 + 1.0 * np.sin(2 * np.pi * 1000 * t()), 0, 3.3 * 255 / 256))["kirpilma"] == "ust"
    assert olc(1.65 + 1.0 * np.sin(2 * np.pi * 1000 * t()))["kirpilma"] is None


def test_lojik_kanal():
    y = (((t() * 1000) % 1.0) < 0.3).astype(int)
    m = server._olc("L3", y, HIZ)
    assert m["frekans_hz"] == pytest.approx(1000, rel=1e-3)
    assert m["doluluk"] == pytest.approx(0.3, abs=0.015)
    assert "min_v" not in m and 0.28 < m["yuksek_orani"] < 0.32
    sabit = server._olc("L0", np.ones(100, dtype=int), HIZ)
    assert sabit["frekans_hz"] is None and sabit["yuksek_orani"] == 1.0


def test_kenar_aradegeri():
    y = np.array([0, 0, 1, 3, 4, 4, 3, 1, 0, 0], dtype=float)     # orta=2: yükselen 2,5 / düşen 6,5
    yukselen, dusen = server._kenarlar(y, 1.5, 2.5, 2.0)
    assert yukselen == [pytest.approx(2.5)] and dusen == [pytest.approx(6.5)]


def test_seyreltme():
    s = server._seyrelt(np.arange(1000) * 1e-5, np.linspace(0, 1, 1000), 100, False)
    assert len(s["zaman_ms"]) == len(s["deger"]) == 100
    assert s["zaman_ms"][0] == 0 and s["deger"][-1] == 1.0


def test_yalniz_gurultu_frekans_vermez():
    rng = np.random.default_rng(11)
    m = olc(2.0 + rng.normal(0, 0.02, 4000), alt=1.75, ust=2.25)
    assert m["frekans_hz"] is None and any("düzensiz" in u for u in m["uyarilar"])
