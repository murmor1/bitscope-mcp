"""Donanım duman testi betiği (donanim_testi.py): benzetimde ayrı süreçte uçtan uca.

Gerçek kartı ve Windows'u KANITLAMAZ; betiğin adımları yürüttüğünü, kayıtları yazdığını
ve hata durumunda çökmeden bittiğini sınar.
"""
import json
import os
import subprocess
import sys

from conftest import KOK


def _kos(tmp_path, *arglar, **ortam_eki):
    ortam = {a: d for a, d in os.environ.items() if not a.startswith("BITSCOPE_")}
    ortam.update(DONANIM_TESTI_CIKTI=str(tmp_path), BITSCOPE_DATA_DIR=str(tmp_path / "veri"),
                 PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", **ortam_eki)
    surec = subprocess.run([sys.executable, str(KOK / "donanim_testi.py"), *arglar], env=ortam, cwd=tmp_path,
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
    kayit = (tmp_path / "donanim_testi_log.txt").read_text(encoding="utf-8")
    sonuc = json.loads((tmp_path / "donanim_testi_sonuc.json").read_text(encoding="utf-8"))
    return surec, kayit, sonuc


def test_benzetimde_tum_adimlar_gecer(tmp_path):
    surec, kayit, sonuc = _kos(tmp_path, BITSCOPE_SIM="1")
    assert surec.returncode == 0, surec.stdout[-3000:] + surec.stderr[-3000:]
    assert sonuc["tamamlandi"] and sonuc["genel_sonuc"] == "BAŞARILI" and sonuc["cikis_kodu"] == 0
    durumlar = {a["adim"]: a["durum"] for a in sonuc["adimlar"]}
    assert durumlar.pop("ham_seri_tanilama") == "atlandı"            # benzetimde ham seri adımı yok
    assert len(durumlar) == 12 and set(durumlar.values()) == {"ok"}
    assert list(durumlar)[0] == "durum" and list(durumlar)[-1] == "durdur"
    for parca in ("GENEL SONUÇ: BAŞARILI", "ADIM durum: BAŞLIYOR", "Issue: b'?'", "Read reply: b'BS000501'",
                  "Paketler", "Seri portlar", "ÖZET"):
        assert parca in kayit, parca
    assert "GENEL SONUÇ: BAŞARILI" in surec.stdout and "Issue: b'?'" not in surec.stdout   # DEBUG izi yalnızca dosyada
    assert (tmp_path / "donanim_testi_grafik.png").read_bytes().startswith(b"\x89PNG")
    assert (tmp_path / "veri" / "donanim_testi.csv").is_file()
    uretecli = next(a for a in sonuc["adimlar"] if a["adim"] == "yakala_A_uretecli")
    assert "GÖRÜLDÜ" in uretecli["not"]


def test_olmayan_portta_cokmeden_biter(tmp_path):
    surec, kayit, sonuc = _kos(tmp_path, str(tmp_path / "yok-boyle-port"))
    assert surec.returncode == 1
    durumlar = {a["adim"]: a["durum"] for a in sonuc["adimlar"]}
    assert durumlar["ham_seri_tanilama"] == "hata" and durumlar["durum"] == "hata" and durumlar["durdur"] == "ok"
    assert durumlar["yakala_A"] == "atlandı" and durumlar["grafik"] == "atlandı"
    assert sonuc["genel_sonuc"] == "BAŞARISIZ" and sonuc["port_kaynagi"] == "komut satırı argümanı"
    durum = next(a for a in sonuc["adimlar"] if a["adim"] == "durum")
    assert "açılamadı" in durum["hata"] and durum["traceback"]
    assert "PORT AÇILAMADI" in kayit and "GENEL SONUÇ: BAŞARISIZ" in kayit and "Traceback" in kayit
