"""MCP araçları: gerçek sürücü + sahte cihaz (BITSCOPE_SIM eşdeğeri)."""
import asyncio
import json
import time

import numpy as np
import pytest

import fake_device
import server
import surucu
from conftest import cihaz, kos, sinus
from server import AracHatasi


def kanal(sonuc, ad="A"):
    return next(k for k in sonuc["kanallar"] if k["kanal"] == ad)


# ---- K1: tetik zaman aşımı yazmacı -------------------------------------------
@pytest.mark.parametrize("kanallar", [["A"], ["A", "B"], ["L"], ["A", "L"], ["A", "B", "L"]])
@pytest.mark.parametrize("sure_ms", [0.1, 1, 5, 50, 300, 419, 420, 550, 600, 1000])
def test_yakala_her_pencerede_calisir(kanallar, sure_ms):
    async def govde():
        await server.sinyal_uret(1000)
        r = await server.yakala(kanallar, sure_ms=sure_ms)
        za = cihaz().oku("Timeout")
        assert 0 < za <= 65535                                   # sürücü "timeout too long" vermedi, yazmaca sığdı
        assert r["ayarlar"]["sure_ms"] == pytest.approx(sure_ms, rel=0.2)
        assert r["tetik"] in ("tetiklendi", "tetik gelmedi (otomatik)")
        return r
    r = kos(govde())
    if sure_ms >= 600:
        assert any("tetik_konumu" in n for n in r["notlar"])     # uzun pencerede tetik konumu kaydırılır


def test_varsayilan_yakala_tetiklenir_ve_olcer():
    async def govde():
        await server.sinyal_uret(1000, "sine", 0.5, 2.5)
        return await server.yakala()
    r = kos(govde())
    a = kanal(r)
    assert r["tetik"] == "tetiklendi"
    assert a["frekans_hz"] == pytest.approx(1000, rel=2e-3)
    assert a["min_v"] == pytest.approx(0.5, abs=0.03) and a["max_v"] == pytest.approx(2.5, abs=0.03)
    assert a["ac_rms_v"] == pytest.approx(1 / np.sqrt(2), abs=0.02)
    assert a["kirpilma"] is None
    assert r["ayarlar"]["tetik_v"] == 1.75 and r["ayarlar"]["on_tetik"] is True
    assert r["ayarlar"]["tetik_ani_ms"] == pytest.approx(1.25)


@pytest.mark.parametrize("kw, parca", [
    (dict(sure_ms=0), "sure_ms"), (dict(sure_ms=1000.1), "sure_ms"), (dict(sure_ms=float("nan")), "sure_ms"),
    (dict(ornek=49), "ornek"), (dict(ornek=6001), "ornek"),
    (dict(alt_v=2, ust_v=1), "alt_v"), (dict(alt_v=-6), "alt_v"), (dict(ust_v=8.1), "ust_v"),
    (dict(tetik_konumu=1.1), "tetik_konumu"), (dict(tetik_bekleme_ms=-1), "tetik_bekleme_ms"),
    (dict(tetik_v=9), "tetik_v"), (dict(noktalar=501), "noktalar"),
    (dict(kanallar=[]), "kanallar boş"), (dict(kanallar=["A"], tetik_kanali="B"), "tetik_kanali"),
    (dict(kanallar=["A", "L"], tetik_kanali="L7"), "L7"),
    (dict(sure_ms=1000, ornek=100), "ornek"),
])
def test_yakala_sinir_disi_turkce_hata(kw, parca):
    with pytest.raises(AracHatasi, match=parca):
        kos(server.yakala(**kw))
    assert server._D.scope is None                                # doğrulama cihaza dokunmadan yapılır


def test_sinir_degerler_kabul_edilir():
    async def govde():
        for kw in (dict(ornek=50), dict(ornek=6000), dict(alt_v=-5.5, ust_v=8.0), dict(sure_ms=1000, ornek=200),
                   dict(tetik_konumu=0), dict(tetik_konumu=1), dict(tetik_bekleme_ms=0), dict(sure_ms=0.05, ornek=1000)):
            r = await server.yakala(**dict(dict(tetik_bekleme_ms=5), **kw))
            assert r["kanallar"][0]["ornek"] > 0, kw
    kos(govde())


def test_cok_kisa_pencere_turkce_hata_ve_baglanti_dusmez():
    async def govde():
        await server.durum()
        s = server._D.scope
        with pytest.raises(AracHatasi, match="yakalama kipi yok"):
            await server.yakala(sure_ms=0.01, ornek=6000)
        assert server._D.scope is s                               # sürücünün ön doğrulama hatası: bağlantı korunur
    kos(govde())


# ---- Ö7: tetik, kanallar, kırpılma -------------------------------------------
@pytest.mark.parametrize("yon, isaret", [("rising", 1), ("falling", -1)])
def test_tetik_yonu_ve_konumu(yon, isaret):
    async def govde():
        await server.sinyal_uret(1000, "sine", 0.0, 3.0)
        r = await server.yakala(sure_ms=4, ornek=2000, tetik_v=1.0, tetik_yonu=yon, tetik_konumu=0.5)
        iz = server._D.son["izler"]["A"]
        i = int(round(r["ayarlar"]["tetik_ani_ms"] / 1000 / iz["sample_period"]))
        y = np.array(iz["samples"])
        assert r["tetik"] == "tetiklendi" and r["ayarlar"]["tetik_ani_ms"] == pytest.approx(2.0)
        assert abs(y[i] - 1.0) < 0.08                              # tetik anında sinyal eşikte
        assert np.sign(y[i + 5] - y[i - 5]) == isaret
    kos(govde())


def test_tetik_gelmezse_otomatik():
    async def govde():
        fake_device.AYAR.kaynak["A"] = lambda t: 0.3 + 0 * t
        r = await server.yakala(tetik_bekleme_ms=20)
        assert r["tetik"] == "tetik gelmedi (otomatik)" and r["ayarlar"]["tetik_ani_ms"] is None
        assert kanal(r)["frekans_hz"] is None
    kos(govde())


def test_tetik_kanali_secilebilir():
    async def govde():
        await server.sinyal_uret(500, "square", 0.0, 3.0)
        r = await server.yakala(["A", "B"], tetik_kanali="B", tetik_v=0.75, sure_ms=10)
        assert r["tetik"] == "tetiklendi" and r["ayarlar"]["tetik_kanali"] == "B"
        r = await server.yakala(["L"], tetik_kanali="L2", sure_ms=20)
        assert r["tetik"] == "tetiklendi" and r["ayarlar"]["tetik_kanali"] == "L2" and r["ayarlar"]["tetik_v"] is None
        l2 = np.array(server._D.son["izler"]["L2"]["samples"])
        i = int(round(r["ayarlar"]["tetik_ani_ms"] / 1000 / server._D.son["izler"]["L2"]["sample_period"]))
        assert l2[i - 2] == 0 and l2[i + 2] == 1                   # L2'nin yükselen kenarı
    kos(govde())


def test_lojik_ve_karisik_kanallar_belgelendigi_gibi():
    async def govde():
        r = await server.yakala(["L"], sure_ms=10)
        assert [k["kanal"] for k in r["kanallar"]] == [f"L{i}" for i in range(8)]
        assert kanal(r, "L0")["frekans_hz"] == pytest.approx(1000, rel=0.01)
        r = await server.yakala(["A", "B", "L"], sure_ms=10, tetik_bekleme_ms=5)
        adlar = [k["kanal"] for k in r["kanallar"]]
        assert "L6" not in adlar and "L7" not in adlar and "L5" in adlar
        assert any("L6" in n and "L7" in n for n in r["notlar"])
        assert kanal(r, "A")["ornek"] == 500 and kanal(r, "L0")["ornek"] == 1000    # A+B: kanal başına yarı
        assert kanal(r, "A")["ornekleme_hizi_hz"] == pytest.approx(kanal(r, "L0")["ornekleme_hizi_hz"] / 2)
        assert any("yarıya" in n for n in r["notlar"])
        await server.sinyal_uret(1000)
        r = await server.yakala(["L"], sure_ms=10)
        assert "L4" not in [k["kanal"] for k in r["kanallar"]]      # sinyal üreteci çalışırken L4 düşer
    kos(govde())


def test_kirpilma_ve_on_tetik_bildirilir():
    async def govde():
        fake_device.AYAR.kaynak["A"] = sinus(1000, -1.0, 5.0)
        r = await server.yakala(alt_v=0, ust_v=3.3)
        assert kanal(r)["kirpilma"] == "alt+ust" and any("kırpıl" in u for u in kanal(r)["uyarilar"])
        r = await server.yakala(alt_v=-2, ust_v=6)
        assert kanal(r)["kirpilma"] is None
        fake_device.AYAR.kaynak["A"] = sinus(200_000, 0.0, 3.0)
        r = await server.yakala(sure_ms=0.05, ornek=1000)          # 20 MS/s > 5 MS/s
        assert r["ayarlar"]["on_tetik"] is False and r["ayarlar"]["tetik_konumu"] == 0
        assert any("ön tetik" in n for n in r["notlar"])
        assert r["ayarlar"]["tetik_ani_ms"] == 0
        assert kanal(r)["frekans_hz"] == pytest.approx(200_000, rel=0.01)
    kos(govde())


def test_noktalar_secenegi():
    async def govde():
        await server.sinyal_uret(1000)
        r = await server.yakala(["A", "L0"], noktalar=100)
        a, l0 = kanal(r)["noktalar"], kanal(r, "L0")["noktalar"]
        assert len(a["zaman_ms"]) == len(a["deger"]) == 100
        assert max(a["deger"]) > 3.0 and min(a["deger"]) < 0.3
        assert set(l0["deger"]) <= {0, 1}
        json.dumps(r)                                               # yanıt JSON'a çevrilebilir olmalı
        assert "noktalar" not in kanal(await server.yakala())
    kos(govde())


# ---- Üreteçler (Ö1, Ö2, Ö3, Ö4) ----------------------------------------------
def test_sinyal_frekans_araligi_taramasi():
    async def govde():
        for f in list(np.geomspace(server.SINYAL_F_ALT, server.SINYAL_F_UST, 80)) + [1, 50, 1000, 20000, 24000]:
            r = await server.sinyal_uret(float(f))
            assert r["sapma_yuzde"] <= 1.0, f
            assert cihaz().awg["f"] == pytest.approx(r["gercek_frekans_hz"], rel=1e-4), f
    kos(govde())


@pytest.mark.parametrize("f", [0, -5, 0.5, 0.59, 24243, 25000, float("inf")])
def test_sinyal_frekans_sinir_disi(f):
    with pytest.raises(AracHatasi, match="frekans_hz"):
        kos(server.sinyal_uret(f))


@pytest.mark.parametrize("kw", [dict(alt_v=-0.1), dict(ust_v=3.4), dict(alt_v=2, ust_v=1), dict(alt_v=1, ust_v=1)])
def test_sinyal_gerilim_sinir_disi(kw):
    with pytest.raises(AracHatasi, match="alt_v"):
        kos(server.sinyal_uret(1000, **kw))


@pytest.mark.parametrize("sekil", ["sine", "triangle", "exponential", "square"])
def test_sinyal_sekilleri_olculur(sekil):
    async def govde():
        r = await server.sinyal_uret(2000, sekil, 0.5, 3.0)
        y = await server.yakala(sure_ms=5)
        assert kanal(y)["frekans_hz"] == pytest.approx(r["gercek_frekans_hz"], rel=5e-3)
        assert kanal(y)["min_v"] == pytest.approx(0.5, abs=0.05) and kanal(y)["max_v"] == pytest.approx(3.0, abs=0.05)
    kos(govde())


def test_saat_araligi_ve_en_yakin_frekans():
    async def govde():
        for f in (611, 1000, 12345, 99_999, 1e6, 3e6, 7.7e6, 20e6):
            r = await server.saat_uret(f)
            tik = round(40e6 / f)
            assert r["gercek_frekans_hz"] == pytest.approx(40e6 / tik, rel=1e-6), f
            assert cihaz().saat["f"] == pytest.approx(40e6 / tik)
        r = await server.saat_uret(7.7e6)                           # 40 MHz/5 = 8 MHz
        assert r["gercek_frekans_hz"] == 8e6 and r["sapma_yuzde"] == pytest.approx(3.896, abs=0.01)
        assert any("en yakın" in n for n in r["notlar"])
        r = await server.saat_uret(2000, 0.3)
        assert r["gercek_doluluk"] == pytest.approx(0.3) and "notlar" not in r
        y = await server.yakala(sure_ms=3)
        assert kanal(y)["frekans_hz"] == pytest.approx(2000, rel=5e-3)
        assert kanal(y)["doluluk"] == pytest.approx(0.3, abs=0.02)
    kos(govde())


@pytest.mark.parametrize("f, d", [(610, 0.5), (20.1e6, 0.5), (0, 0.5), (1000, 0), (1000, 1), (1000, 1.5)])
def test_saat_sinir_disi(f, d):
    with pytest.raises(AracHatasi, match="frekans_hz|doluluk"):
        kos(server.saat_uret(f, d))


def test_ureteckler_birbirini_otomatik_durdurur():
    async def govde():
        await server.saat_uret(2000)
        r = await server.sinyal_uret(1000)
        assert any("Saat üreteci" in n and "durduruldu" in n for n in r["notlar"])
        assert cihaz().saat is None and cihaz().awg is not None
        assert server._D.uretec["tur"] == "sinyal"
        r = await server.saat_uret(5000)
        assert any("Sinyal üreteci" in n for n in r["notlar"])
        assert cihaz().awg is None and cihaz().saat["f"] == pytest.approx(5000)
        d = await server.durum()
        assert d["uretec"]["tur"] == "saat" and "L5" in d["uretec"]["cikis_pini"]
        assert "doğrulanmadı" in d["uretec"]["cikis_pini"] and "doğrulanmadı" in r["cikis_pini"]   # L5 ölçülmedi
        server._birak()                                             # bağlantı kopukken diğer üretece geçiş
        r = await server.sinyal_uret(700)
        assert any("Saat üreteci" in n for n in r["notlar"]) and server._D.uretec["tur"] == "sinyal"
        assert cihaz().saat is None and cihaz().awg["f"] == pytest.approx(700, rel=1e-3)
    kos(govde())


def test_yeniden_baglaninca_uretec_geri_yuklenir():
    async def govde():
        await server.sinyal_uret(1500, "sine", 0.5, 2.5)
        server._birak()                                             # bağlantı koptu (cihaz sıfırlanacak)
        r = await server.yakala()
        assert any("yeniden başlatıldı" in n for n in r["notlar"])
        assert kanal(r)["frekans_hz"] == pytest.approx(1500, rel=5e-3)   # üreteç gerçekten çalışıyor
        assert cihaz().awg_etkin
        r = await server.yakala()
        assert r["notlar"] == []
        await server.saat_uret(4000)
        server._birak()
        r = await server.yakala(sure_ms=2)
        assert any("saat üreteci" in n and "yeniden başlatıldı" in n for n in r["notlar"])
        assert kanal(r)["frekans_hz"] == pytest.approx(4000, rel=5e-3)
    kos(govde())


def test_durdur():
    async def govde():
        assert (await server.durdur())["baglanti"] == "zaten kapalı"
        await server.sinyal_uret(1000)
        c = cihaz()
        r = await server.durdur()
        assert r == {"durduruldu": ["sinyal"], "baglanti": "kapatıldı"}
        assert c.awg is None and server._D.scope is None and server._D.uretec is None
        # bağlantı kopukken de (üreteç cihazda çalışıyor olabilir) durdurma komutu gönderilir
        await server.saat_uret(1000)
        server._birak()
        r = await server.durdur()
        assert r["durduruldu"] == ["saat"] and server._D.uretec is None
        r = await server.yakala(tetik_bekleme_ms=5)
        assert r["notlar"] == [] and r["uretec"] is None
    kos(govde())


def test_arac_aciklamalarinda_pin_ve_sinir_bilgisi():
    araclar = {a.name: a for a in kos(server.mcp.list_tools())}
    assert set(araclar) == {"durum", "yakala", "otomatik_ayar", "grafik", "kaydet_csv", "sinyal_uret", "saat_uret", "durdur"}
    assert "L4" in araclar["sinyal_uret"].description and "tek bir BS05 kartında" in araclar["sinyal_uret"].description
    assert "DOĞRULANMADI" not in araclar["sinyal_uret"].description      # L4 gerçek kartta ölçüldü
    assert "L5" in araclar["saat_uret"].description and "DOĞRULANMADI" in araclar["saat_uret"].description
    assert "CH A" in araclar["sinyal_uret"].description
    for parca in ("L7", "L6", "yarıya", "KIRPILIR", "5 MS/s", "tetik_kanali"):
        assert parca in araclar["yakala"].description, parca


def test_arac_semasinda_enumlar():
    araclar = {a.name: a.inputSchema for a in kos(server.mcp.list_tools())}
    y = json.dumps(araclar["yakala"])
    assert '"enum": ["rising", "falling", "above", "below"]' in y
    assert '"enum": ["A", "B", "L", "L0", "L1", "L2", "L3", "L4", "L5", "L6", "L7"]' in y
    assert '"enum": ["A", "B", "L0", "L1", "L2", "L3", "L4", "L5", "L6", "L7"]' in y
    assert '"enum": ["sine", "triangle", "exponential", "square"]' in json.dumps(araclar["sinyal_uret"])
    assert '"enum": ["A", "B"]' in json.dumps(araclar["otomatik_ayar"])
    assert araclar["sinyal_uret"]["required"] == ["frekans_hz"]


def test_gecersiz_enum_sema_dogrulamasinda_reddedilir():
    async def govde():
        await server.durum()
        s = server._D.scope
        for ad, arg in (("sinyal_uret", {"frekans_hz": 1000, "sekil": "testere"}),
                        ("yakala", {"kanallar": ["C"]}), ("yakala", {"tetik_yonu": "yukari"})):
            with pytest.raises(Exception):
                await server.mcp.call_tool(ad, arg)
        assert server._D.scope is s and cihaz().awg is None
    kos(govde())


# ---- Hata çevirisi (Ö1, Ö5, Ö6) ----------------------------------------------
def test_surucu_hatalari_turkceye_cevrilir():
    sl = surucu.scope
    ornekler = [
        (sl.ConfigurationError("Unable to find appropriate capture mode"), "yakalama kipi yok", True),
        (sl.ConfigurationError("Required trigger timeout too long"), "sayacına sığmıyor", True),
        (sl.ConfigurationError("No solution to required frequency/min_samples/max_error"), "frekans üretilemiyor", True),
        (sl.UsageError("Cannot start waveform generator while clock in use"), "Saat üreteci çalışırken", True),
        (sl.UsageError("Cannot start clock while waveform generator in use"), "Sinyal üreteci çalışırken", True),
        (ValueError("Unrecognised channel: C"), "Geçersiz kanal", True),
        (ValueError("Unrecognised trigger_type"), "Geçersiz tetik", True),
        (ValueError("high out of range (0-3.3)"), "aralık dışında", True),
        (ValueError("invalid literal for int() with base 16: b'xx'"), "beklenmeyen yanıt", False),
        (KeyError("saw"), "beklenmeyen yanıt", False),
        (RuntimeError("Mismatched response"), "beklenmeyen yankı", False),
        (OSError("device disconnected"), "Seri port hatası", False),
        (server._ZamanAsimi("9"), "9 sn içinde yanıt vermedi", False),
        (RuntimeError(""), "ayrıntı yok", False),                   # boş iletili istisna (Ö5)
    ]
    for hata, parca, zararsiz in ornekler:
        assert parca in server._cevir(hata), hata
        assert server._zararsiz(hata) is zararsiz, hata


def test_port_hata_iletileri_yol_gosterir():
    m = server._port_hatasi("COM5", OSError("could not open port 'COM5': PermissionError(13, 'Access is denied.', None, 5)"))
    assert "COM5" in m and "BitScope DSO" in m and "başka bir program" in m
    m = server._port_hatasi("COM9", OSError("could not open port 'COM9': FileNotFoundError(2, ...)"))
    assert "FTDI VCP" in m and "BITSCOPE_PORT" in m


def test_ftdi_bulunamazsa_port_listesiyle_hata(monkeypatch):
    server.AYAR.sim = False
    monkeypatch.setattr(server, "_portlar", lambda: [{"port": "COM1", "aciklama": "İletişim Bağlantı Noktası", "vid": None, "pid": None}])
    d = kos(server.durum())
    assert d["bagli"] is False
    assert "FTDI" in d["hata"] and "COM1" in d["hata"] and "BITSCOPE_PORT" in d["hata"]


def test_port_acilamazsa_turkce_hata(monkeypatch):
    server.AYAR.sim = False
    server.AYAR.port = "/dev/yok-boyle-bir-port"
    d = kos(server.durum())
    assert d["bagli"] is False and "açılamadı" in d["hata"] and "FTDI VCP" in d["hata"]
    with pytest.raises(AracHatasi, match="açılamadı"):
        kos(server.yakala())


# ---- K2/K3: zaman aşımı, iptal, bozuk yankı ----------------------------------
@pytest.mark.parametrize("kip", ["sus", "bekle"])
def test_susan_cihazda_zaman_asimi_ve_toparlanma(kip):
    async def govde():
        await server.sinyal_uret(1000)
        fake_device.AYAR.kip = kip
        t0 = time.monotonic()
        with pytest.raises(AracHatasi, match="yanıt vermedi"):
            await server.yakala(tetik_bekleme_ms=10)
        gecen = time.monotonic() - t0
        assert gecen < server.AYAR.pay_s + 2.5                     # makul sürede döndü
        assert server._D.scope is None and not server._D.kilit.locked()
        fake_device.AYAR.kip = "normal"
        r = await server.yakala()                                   # yeniden bağlanır, üreteci geri yükler
        assert r["tetik"] == "tetiklendi" and any("yeniden başlatıldı" in n for n in r["notlar"])
    kos(govde())


def test_susan_cihaz_kuyruktaki_cagriyi_kilitlemez():
    async def govde():
        await server.durum()
        fake_device.AYAR.kip = "sus"
        takilan = asyncio.ensure_future(server.yakala(tetik_bekleme_ms=10))
        await asyncio.sleep(0.05)
        siradaki = asyncio.ensure_future(server.sinyal_uret(1000))  # kilidi bekliyor
        with pytest.raises(AracHatasi):
            await takilan
        assert (await asyncio.wait_for(siradaki, 3))["gercek_frekans_hz"] == 1000
    kos(govde())


def test_istek_iptali_baglantiyi_dusurur_ve_kilidi_birakir():
    async def govde():
        await server.durum()
        ilk = server._D.scope
        fake_device.AYAR.kip = "sus"
        istek = asyncio.ensure_future(server.yakala(tetik_bekleme_ms=10))
        await asyncio.sleep(0.1)
        assert server._D.kilit.locked()
        istek.cancel()
        with pytest.raises(asyncio.CancelledError):
            await istek
        await asyncio.sleep(0.05)
        assert server._D.scope is None and ilk._writer is None      # port kapatıldı
        assert not server._D.kilit.locked()
        fake_device.AYAR.kip = "normal"
        r = await asyncio.wait_for(server.yakala(tetik_bekleme_ms=10), 3)
        assert r["kanallar"][0]["ornek"] == 1000
    kos(govde())


def test_iptal_surucunun_K_yoluna_ulasmaz():
    """Sürücü iptali yakalayıp 'K' gönderir; sunucu önce portu kapattığı için cihaza K gitmemeli."""
    async def govde():
        await server.durum()
        c = cihaz()
        fake_device.AYAR.kip = "bekle"
        istek = asyncio.ensure_future(server.yakala(tetik_bekleme_ms=10))
        await asyncio.sleep(0.1)
        assert c.bekliyor
        istek.cancel()
        with pytest.raises(asyncio.CancelledError):
            await istek
        await asyncio.sleep(0.1)
        assert c.bekliyor                                           # K gelseydi bekliyor=False olurdu
    kos(govde())


def test_bozuk_yanki():
    async def govde():
        fake_device.AYAR.kip = "bozuk_yanki"
        d = await server.durum()
        assert d["bagli"] is False and "anlaşılamadı" in d["hata"] and "BitScope DSO" in d["hata"]
        assert server._D.scope is None
        fake_device.AYAR.kip = "normal"
        assert (await server.durum())["bagli"] is True
        fake_device.AYAR.kip = "bozuk_yanki"                        # bağlandıktan sonra bozulursa
        with pytest.raises(AracHatasi, match="beklenmeyen yankı"):
            await server.yakala()
        assert server._D.scope is None
        fake_device.AYAR.kip = "normal"
        assert (await server.yakala(tetik_bekleme_ms=5))["kanallar"][0]["ornek"] == 1000
    kos(govde())


def test_yanlis_revizyon_ve_olu_cihaz():
    async def govde():
        fake_device.AYAR.revizyon = "BS001003"
        d = await server.durum()
        assert d["bagli"] is False and "desteklenmeyen cihaz" in d["hata"]
        fake_device.AYAR.revizyon = "BS000501"
        fake_device.AYAR.kip = "olu"
        t0 = time.monotonic()
        d = await server.durum()
        assert d["bagli"] is False and "yanıt yok" in d["hata"]
        assert time.monotonic() - t0 < len(server.YEDEK_HIZLAR) * (server.AYAR.baglanti_s + 1.2)
    kos(govde())


# ---- K4: seri hız ------------------------------------------------------------
def test_baud_verilmezse_surucunun_ozgun_davranisi():
    kos(server.durum())
    assert fake_device.SahteAkis.acilanlar == [{}]                 # baudrate geçilmedi
    assert server._D.baud is None


def test_baud_verilirse_kullanilir():
    server.AYAR.baud = 57600
    d = kos(server.durum())
    assert fake_device.SahteAkis.acilanlar == [{"baudrate": 57600}] and d["hiz"] == "57600"


def test_baud_yedek_denemesi_ve_durumda_bildirim():
    fake_device.AYAR.dogru_baud = 115200
    d = kos(server.durum())
    assert d["bagli"] is True and d["hiz"] == "115200"
    assert fake_device.SahteAkis.acilanlar == [{}, {"baudrate": 115200}]
    server._sifirla()
    server.AYAR.baud = 57600                                        # elle verilen hız yanlışsa yedek denenmez
    d = kos(server.durum())
    assert d["bagli"] is False and "57600: yanıt yok" in d["hata"] and "BITSCOPE_BAUD" in d["hata"]


@pytest.mark.parametrize("metin, deger, uyari", [("", None, False), ("  ", None, False), ("115200", 115200, False),
                                                 (" 9600 ", 9600, False), ("hizli", None, True), ("-1", None, True),
                                                 ("0", None, True), ("1e5", None, True)])
def test_baud_ortam_degiskeni_cozumu(metin, deger, uyari, monkeypatch):
    monkeypatch.setenv("BITSCOPE_BAUD", metin)
    ayar = server._Ayar()                                           # çökmez
    assert ayar.baud == deger and bool(ayar.baud_uyarisi) is uyari


def test_gercek_akis_sinifi_pyserial_argumanlari(monkeypatch):
    """_Akis: hız verilmezse baudrate geçmez; iş parçacığı kipinde okuma zaman aşımı koyar."""
    cagri = []

    class SahteSerial:
        def __init__(self, *a, **kw):
            cagri.append(kw)

        def close(self):
            pass

    monkeypatch.setattr(surucu.streams.serial, "Serial", SahteSerial)

    async def govde():
        server._D.deneme_baud = None
        server.AYAR.thread_zorla = False
        server._Akis("X").close()
        server._D.deneme_baud = 115200
        server._Akis("X").close()
        server.AYAR.thread_zorla = True
        server._Akis("X").close()
    kos(govde())
    assert cagri == [{"timeout": 0, "write_timeout": 0}, {"timeout": 0, "write_timeout": 0, "baudrate": 115200},
                     {"timeout": 0.5, "write_timeout": 5.0, "baudrate": 115200}]


# ---- grafik, CSV, otomatik ayar ----------------------------------------------
def test_grafik_png():
    async def govde():
        with pytest.raises(AracHatasi, match="önce yakala"):
            await server.grafik()
        await server.sinyal_uret(1000)
        boyutlar = []
        for kw in (dict(kanallar=["A"]), dict(kanallar=["A", "B", "L"]), dict(kanallar=["L0", "L1"], sure_ms=0.2),
                   dict(kanallar=["A"], sure_ms=1000, ornek=500)):
            await server.yakala(**kw)
            g = await server.grafik()
            assert g.data[:8] == b"\x89PNG\r\n\x1a\n" and len(g.data) > 5000
            boyutlar.append(len(g.data))
        assert len(set(boyutlar)) == len(boyutlar)
    kos(govde())
    import sys
    assert "matplotlib.pyplot" not in sys.modules                   # pyplot (genel durum) kullanılmıyor


def test_kaydet_csv():
    async def govde():
        with pytest.raises(AracHatasi, match="önce yakala"):
            await server.kaydet_csv()
        await server.sinyal_uret(1000)
        await server.yakala(["A", "L0"], ornek=200)
        r = await server.kaydet_csv("olcum 1")
        yol = server.AYAR.veri_dizini / "olcum 1.csv"
        assert r["dosya"] == str(yol.resolve()) and r["satir"] == 200 and r["sutunlar"] == ["zaman_s", "A", "L0"]
        satirlar = yol.read_text(encoding="utf-8").splitlines()
        assert satirlar[0] == "zaman_s,A,L0" and len(satirlar) == 201
        t, a, l0 = satirlar[5].split(",")
        assert float(t) == pytest.approx(4 * 5e-3 / 200) and -0.6 < float(a) < 4.1 and l0 in ("0", "1")
        with pytest.raises(AracHatasi, match="zaten var"):
            await server.kaydet_csv("olcum 1.csv")
        await server.kaydet_csv("olcum 1.csv", uzerine_yaz=True)
        r = await server.kaydet_csv()                               # varsayılan ad
        assert r["dosya"].endswith(".csv") and "yakalama_" in r["dosya"]
        await server.yakala(["A", "B"], ornek=200)                   # farklı zaman eksenleri
        r = await server.kaydet_csv("ab", excel_tr=True)
        assert r["sutunlar"] == ["zaman_A_s", "A", "zaman_B_s", "B"] and r["satir"] == 100
        ikinci = (server.AYAR.veri_dizini / "ab.csv").read_text(encoding="utf-8-sig").splitlines()[2]
        assert ikinci.count(";") == 3 and "," in ikinci and "." not in ikinci
    kos(govde())


@pytest.mark.parametrize("ad", ["../kacis", "..", "a/b", "a\\b", "/etc/passwd", "C:\\Windows\\x", "C:x", "~/x", ".gizli",
                                "x/../../y", "CON", "nul.csv", "\x00"])
def test_kaydet_csv_dizin_disina_cikamaz(ad, tmp_path):
    async def govde():
        await server.yakala(tetik_bekleme_ms=5)
        with pytest.raises(AracHatasi, match="dosya_adi|dizine"):
            await server.kaydet_csv(ad)
    kos(govde())
    assert not server.AYAR.veri_dizini.exists() or list(server.AYAR.veri_dizini.iterdir()) == []
    assert [p.name for p in tmp_path.iterdir()] in ([], ["veri"])


def test_kaydet_csv_adi_temizler():
    async def govde():
        await server.yakala(tetik_bekleme_ms=5)
        r = await server.kaydet_csv("ölçüm*?<1>|")
        assert r["dosya"].endswith("ölçüm___1__.csv")
    kos(govde())


@pytest.mark.parametrize("f, alt, ust", [(5, 0.0, 3.3), (50, -3.0, 4.0), (1000, 0.0, 3.3), (1234.5, 1.0, 1.2),
                                         (100_000, 1.0, 2.0), (1_000_000, 0.0, 5.0), (60, -5.0, 7.5)])
def test_otomatik_ayar(f, alt, ust):
    async def govde():
        fake_device.AYAR.kaynak["A"] = sinus(f, alt, ust)
        return await server.otomatik_ayar()
    r = kos(govde())
    a, ayar = kanal(r), r["ayarlar"]
    assert a["frekans_hz"] == pytest.approx(f, rel=0.01), r["otomatik_ayar_adimlari"]
    assert a["kirpilma"] is None
    assert ayar["alt_v"] <= alt and ayar["ust_v"] >= ust             # aralık sinyali kapsıyor
    assert ayar["ust_v"] - ayar["alt_v"] <= max(2.2 * (ust - alt), 0.6)   # ama gereksiz geniş değil
    assert 3 <= a["periyot_sayisi"] <= 5 or f == 5                   # 3–5 periyotluk pencere
    assert a["min_v"] == pytest.approx(alt, abs=0.03 * (ust - alt) + 0.02)
    assert a["max_v"] == pytest.approx(ust, abs=0.03 * (ust - alt) + 0.02)
    assert r["tetik"] == "tetiklendi"
    assert server._D.son is not None


def test_otomatik_ayar_dc_ve_b_kanali():
    async def govde():
        fake_device.AYAR.kaynak["B"] = lambda t: 2.0 + 0 * t
        r = await server.otomatik_ayar("B", noktalar=20)
        b = kanal(r, "B")
        assert b["frekans_hz"] is None and b["ortalama_v"] == pytest.approx(2.0, abs=0.02)
        assert any("Periyodik sinyal bulunamadı" in n for n in r["notlar"])
        assert r["ayarlar"]["alt_v"] < 2.0 < r["ayarlar"]["ust_v"] and len(b["noktalar"]["deger"]) == 20
        with pytest.raises(AracHatasi, match="ornek"):
            await server.otomatik_ayar(ornek=10)
    kos(govde())


def test_durum_benzetimde():
    d = kos(server.durum())
    assert d["bagli"] is True and d["benzetim"] is True and d["url"] == "file:SIM" and d["uretec"] is None
    assert "gerçek ölçüm değildir" in d["not"]
