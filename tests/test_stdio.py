"""Uçtan uca: sunucu ayrı süreçte, stdio üzerinden, benzetim modunda (BITSCOPE_SIM=1)."""
import json
import os
import queue
import subprocess
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from conftest import KOK, kos

SUNUCU = str(KOK / "server.py")
ARACLAR = {"durum", "yakala", "otomatik_ayar", "grafik", "kaydet_csv", "sinyal_uret", "saat_uret", "durdur"}


def ortam(tmp_path, **ek):
    return {**os.environ, "BITSCOPE_SIM": "1", "BITSCOPE_BAUD": "", "BITSCOPE_PORT": "",
            "BITSCOPE_DATA_DIR": str(tmp_path / "csv"), "PYTHONDONTWRITEBYTECODE": "1", **ek}


def test_mcp_istemcisiyle_uctan_uca(tmp_path):
    async def govde():
        p = StdioServerParameters(command=sys.executable, args=[SUNUCU], env=ortam(tmp_path))
        async with stdio_client(p) as (r, w):
            async with ClientSession(r, w) as c:
                await c.initialize()
                assert {t.name for t in (await c.list_tools()).tools} == ARACLAR

                async def cagir(ad, **arg):
                    s = await c.call_tool(ad, arg)
                    return s

                def veri(s):
                    assert not s.isError, s.content
                    return json.loads(s.content[0].text)

                d = veri(await cagir("durum"))
                assert d["bagli"] is True and d["benzetim"] is True
                assert veri(await cagir("sinyal_uret", frekans_hz=1000))["gercek_frekans_hz"] == 1000
                y = veri(await cagir("yakala", kanallar=["A", "B"], noktalar=50))
                assert y["tetik"] == "tetiklendi" and abs(y["kanallar"][0]["frekans_hz"] - 1000) < 5
                assert len(y["kanallar"][0]["noktalar"]["deger"]) == 50
                g = await cagir("grafik")
                assert not g.isError and g.content[0].type == "image" and g.content[0].mimeType == "image/png"
                k = veri(await cagir("kaydet_csv", dosya_adi="deneme"))
                assert os.path.isfile(k["dosya"]) and os.path.dirname(k["dosya"]) == str((tmp_path / "csv").resolve())
                s = veri(await cagir("saat_uret", frekans_hz=2000, doluluk=0.25))
                assert s["gercek_frekans_hz"] == 2000 and s["notlar"]
                o = veri(await cagir("otomatik_ayar"))
                assert abs(o["kanallar"][0]["frekans_hz"] - 2000) < 20
                assert veri(await cagir("yakala", kanallar=["L0"]))["kanallar"][0]["kanal"] == "L0"
                # hatalar: araç hatası olarak ve Türkçe döner
                h = await cagir("yakala", sure_ms=5000)
                assert h.isError and "sure_ms" in h.content[0].text and "arasında olmalı" in h.content[0].text
                h = await cagir("kaydet_csv", dosya_adi="../x")
                assert h.isError and "dosya_adi" in h.content[0].text
                h = await cagir("sinyal_uret", frekans_hz=1000, sekil="testere")
                assert h.isError
                assert veri(await cagir("durdur"))["durduruldu"] == ["saat"]
    kos(govde())


class HamSunucu:
    """Sunucuyu alt süreç olarak başlatır; stdout'un her satırını ham olarak toplar."""

    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, SUNUCU], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env)
        self.satirlar = queue.Queue()
        self.ham = []
        threading.Thread(target=self._oku, daemon=True).start()
        self.hatalar = []
        threading.Thread(target=lambda: self.hatalar.append(self.p.stderr.read()), daemon=True).start()

    def _oku(self):
        for satir in self.p.stdout:
            self.ham.append(satir)
            self.satirlar.put(satir)

    def gonder(self, **ileti):
        self.p.stdin.write((json.dumps({"jsonrpc": "2.0", **ileti}) + "\n").encode())
        self.p.stdin.flush()

    def yanit(self, kimlik, bekle=20):
        while True:
            ileti = json.loads(self.satirlar.get(timeout=bekle))
            if ileti.get("id") == kimlik:
                return ileti

    def baslat(self):
        self.gonder(id=1, method="initialize", params={"protocolVersion": "2024-11-05", "capabilities": {},
                                                       "clientInfo": {"name": "test", "version": "0"}})
        assert self.yanit(1)["result"]["serverInfo"]["name"] == "bitscope"
        self.gonder(method="notifications/initialized")

    def kapat(self):
        self.p.stdin.close()
        try:
            return self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            raise


def test_stdout_yalnizca_jsonrpc_tasir(tmp_path):
    s = HamSunucu(ortam(tmp_path, BITSCOPE_LOG="DEBUG", BITSCOPE_BAUD="bozuk-deger"))
    s.baslat()
    s.gonder(id=2, method="tools/list")
    assert {a["name"] for a in s.yanit(2)["result"]["tools"]} == ARACLAR
    for kimlik, (ad, arg) in enumerate([("durum", {}), ("sinyal_uret", {"frekans_hz": 1000}),
                                        ("yakala", {"kanallar": ["A", "L"], "sure_ms": 0.05}),     # sürücü uyarı günlükler
                                        ("yakala", {"sure_ms": 0.001, "ornek": 6000}),             # hata yolu
                                        ("grafik", {}), ("otomatik_ayar", {}), ("durdur", {})], start=3):
        s.gonder(id=kimlik, method="tools/call", params={"name": ad, "arguments": arg})
        y = s.yanit(kimlik)
        assert "result" in y, y
        if ad == "durum":
            assert "BITSCOPE_BAUD" in y["result"]["content"][0]["text"]      # bozuk değer çökertmedi, bildirildi
    s.kapat()
    assert s.ham, "sunucu hiçbir şey yazmadı"
    for satir in s.ham:                                              # protokol dışı tek bayt bile olmamalı
        ileti = json.loads(satir)
        assert ileti["jsonrpc"] == "2.0" and satir.endswith(b"\n")
    assert b"scopething" in s.hatalar[0] or b"bitscope" in s.hatalar[0]   # günlükler stderr'de


def test_istek_iptali_stdio_uzerinden(tmp_path):
    """İstemci isteği iptal edince (Claude Desktop'ta durdurma) kilit bırakılır, sonraki çağrı çalışır."""
    s = HamSunucu(ortam(tmp_path, BITSCOPE_SIM_KIP="sus"))
    s.baslat()
    s.gonder(id=2, method="tools/call", params={"name": "durum", "arguments": {}})
    assert '"bagli": true' in s.yanit(2)["result"]["content"][0]["text"]
    s.gonder(id=3, method="tools/call", params={"name": "yakala", "arguments": {}})    # cihaz D'den sonra susar
    try:
        s.satirlar.get(timeout=1.0)
        raise AssertionError("susan cihazda yanıt beklenmiyordu")
    except queue.Empty:
        pass
    s.gonder(method="notifications/cancelled", params={"requestId": 3, "reason": "kullanıcı durdurdu"})
    s.gonder(id=4, method="tools/call", params={"name": "durum", "arguments": {}})
    y = s.yanit(4, bekle=5)                                           # zaman aşımını (8 sn+) beklemeden döner
    assert '"bagli": true' in y["result"]["content"][0]["text"]
    assert s.kapat() == 0
