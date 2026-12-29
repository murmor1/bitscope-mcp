"""Ortak test altyapısı. Testler gerçek sürücüyü (scopething) sahte cihazla çalıştırır."""
import asyncio
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))
for _ad in ("BITSCOPE_PORT", "BITSCOPE_BAUD", "BITSCOPE_SIM_KIP", "BITSCOPE_DATA_DIR"):
    os.environ.pop(_ad, None)
os.environ["BITSCOPE_SIM"] = "1"

import pytest  # noqa: E402

import fake_device  # noqa: E402
import server  # noqa: E402


def kos(coro):
    """Eşzamansız test gövdesini çalıştır (pytest eklentisi gerektirmez)."""
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def temiz(tmp_path):
    server._sifirla()
    server.AYAR.oku()
    server.AYAR.sim = True
    server.AYAR.pay_s = 0.6
    server.AYAR.baglanti_s = 0.3
    server.AYAR.veri_dizini = tmp_path / "veri"
    fake_device.AYAR.sifirla()
    fake_device.SahteAkis.acilanlar.clear()
    yield
    server._sifirla()
    fake_device.AYAR.sifirla()


def sinus(f, alt, ust):
    import numpy as np
    return lambda t: (alt + ust) / 2 + (ust - alt) / 2 * np.sin(2 * np.pi * f * t)


def cihaz():
    """Bağlı sahte cihazın durum makinesi."""
    return server._D.scope._writer.cihaz
