"""Paket bütünlüğü: üçüncü taraf sürücü değişmemiş, stdout'a yazan kod yok, README dürüst,
yayımlanan dosyalarda kişisel bilgi/sır yok."""
import hashlib
import re

from conftest import KOK

SCOPETHING_SHA256 = {       # github.com/jonathanhogg/scopething commit 7e2b262
    "LICENSE": "d3791f267b466b0df8832fb3b13db4338b1715cf125da05a5179d82ccad55e16",
    "scope.py": "dbb92769ef39ee800d18987a8fab8ad1a6455804741030396c92005d06c59782",
    "streams.py": "acf0dd62d505f945d249d99bfea33b3190dd70ba3aac49f41f5839e400f2164f",
    "utils.py": "7d32f50f7cfc306777270a0a26251c961e7ce828f0acf56e44c233d3002058e9",
    "vm.py": "29d77351b0c2d764c3a120d43288a2a87f72dd8abcc3177de254c54c85dc9a2e",
}


def test_scopething_degistirilmemis():
    dosyalar = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (KOK / "scopething").iterdir() if p.is_file()}
    assert dosyalar == SCOPETHING_SHA256


def test_sunucu_kodunda_print_yok():
    for ad in ("server.py", "surucu.py", "fake_device.py"):
        kaynak = (KOK / ad).read_text(encoding="utf-8")
        assert not re.search(r"^\s*print\(", kaynak, re.M), ad      # stdout MCP protokolüne ait


def test_readme_genel_ve_durust():
    metin = (KOK / "README.md").read_text(encoding="utf-8")
    for parca in ("<klasör>", "%APPDATA%\\Claude\\claude_desktop_config.json", "gerçek kartın böyle davrandığını kanıtlamaz",
                  "doğrulanamadı", "BITSCOPE_BAUD", "FTDI", "BitScope DSO", "7e2b262", "BSD 2-Clause", "L4", "L5",
                  "Sonraki adımlar", "pytest",
                  "## Doğrulama durumu", "tek bir BitScope Micro BS05 kartında", "Windows 10 (10.0.19045)", "BS000501",
                  "kalibre edilmemiştir", "Güvenlik uyarısı", "220/230 V", "ASLA ölçmeyin", "325 V", "−5,5 V … +8 V",
                  "−7,5 V … +10,8 V", "10:1", "−75 V … +108 V", "3,3 V / 5 V", "L0–L5", "yalıtımsız",
                  "farnell.com/datasheets/1868040.pdf", "−7.5 V to +10.8 V", "Never connect mains",
                  "MCP destekleyen diğer yapay zekâ uygulamalarıyla", "### MCP destekleyen diğer uygulamalar",
                  "Biz\n[Claude Desktop](https://claude.ai/download) ile denedik", "Windows (Windows 10'da denendi)",
                  "any MCP client that supports stdio servers; tested with Claude Desktop",
                  "## BitScope'un kendi yazılımı (BitScope DSO)", "<https://support.bitscope.com/X37HPRRV/>",
                  "## English summary", "No warranty", "garanti", "docs/ornek_1khz_sinus.png", "scopething/LICENSE",
                  "docs/claude_ornek_sohbet.png", "hiçbir ayara elle dokunulmadı", "MIT lisansı",
                  '"BitScope ile 1 kHz sinüs üret, A kanalından ölç ve grafiğini görsel olarak göster"',
                  "https://github.com/murmor1/bitscope-mcp"):
        assert parca in metin, parca
    assert re.search(r"L4\*\* — doğrulandı \(tek kartta", metin) and re.search(r"L5\*\* — doğrulanmadı", metin)
    assert "**Doğrulanmadı:**" not in metin and "is not verified" not in metin   # liste sahibinin isteğiyle kaldırıldı
    assert "denenen tek sistem" not in metin and "Windows 10/11" not in metin and "Windows 11" not in metin
    durum = metin[metin.index("## Doğrulama durumu"):metin.index("## Gerekenler")]
    for parca in ("**Doğrulandı (tek kartta, bu ortamda):**", "1,67 V", "sahte bir cihaza"):
        assert parca in durum, parca
    assert "L5" not in durum and "MHz" not in durum                  # ölçülmeyen hiçbir şey bu bölümde doğrulanmış gibi geçmesin
    assert metin.count("https://support.bitscope.com/X37HPRRV/") == 3      # DSO bölümü, port uyarısı, İngilizce özet
    for yasak in ("Türkçe yazarsınız", "Türkçe konuşarak", "Türkçe cümleyle"):       # dil şart gibi sunulmasın
        assert yasak not in metin, yasak
    for parca in ("kendi dilinizde yazarsınız", "Türkçe yazmak zorunda değilsiniz", "hata iletileri Türkçedir",
                  "Biz yalnızca Türkçe\nistemlerle denedik", "only Turkish prompts were tested",
                  "Tool names, descriptions and messages are in **Turkish**"):
        assert parca in metin, parca
    assert metin.startswith("# BitScope Micro MCP — osiloskobu konuşarak kullanın\n")
    assert "henüz hiç denenmedi" not in metin                        # gerçek kartta denendi; eski ifade kalmasın
    for ad in ("ornek_1khz_sinus.png", "claude_ornek_sohbet.png", "bitscope_dso.png"):
        assert (KOK / "docs" / ad).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), ad
    jpg = (KOK / "docs" / "bitscope_micro_takim.jpg").read_bytes()
    assert jpg.startswith(b"\xff\xd8\xff") and b"Exif" not in jpg       # EXIF'siz
    dso = (KOK / "docs" / "bitscope_dso.png").read_bytes()
    assert not any(t in dso for t in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"))   # üstverisiz
    assert int.from_bytes(dso[20:24], "big") == 466                   # kimlik içeren durum çubuğu kırpılmış (özgün 483)
    # ana görsel (sohbet ekran görüntüsü) en üstte: örnek istemlerden, güvenlik uyarısından ve düz grafikten önce
    sira = [metin.index(p) for p in ("**Bu nedir?**", "(docs/claude_ornek_sohbet.png)", "(docs/bitscope_micro_takim.jpg)",
                                     "**Örnek istemler**",
                                     "Güvenlik uyarısı", "## Doğrulama durumu", "(docs/ornek_1khz_sinus.png)")]
    assert sira == sorted(sira) and sira[1] < 1800, sira
    assert re.findall(r"\]\((docs/[^)]+)\)", metin) == [
        "docs/claude_ornek_sohbet.png", "docs/bitscope_micro_takim.jpg", "docs/bitscope_dso.png", "docs/ornek_1khz_sinus.png"]


def test_lisans_ve_yer_tutucu_kalmadi():
    lisans = (KOK / "LICENSE").read_text(encoding="utf-8")
    assert lisans.startswith("MIT License\n\nCopyright (c) 2026 murmor1\n")
    assert "Permission is hereby granted, free of charge" in lisans and 'PROVIDED "AS IS"' in lisans
    assert "BSD 2-Clause" in (KOK / "scopething" / "LICENSE").read_text(encoding="utf-8") or \
        "Redistribution and use in source and binary forms" in (KOK / "scopething" / "LICENSE").read_text(encoding="utf-8")
    izinli = {"<klasör>", "<sunucu>"}                                 # belgelerdeki bilinçli değişken adları
    for goreli, metin in _yayimlanan_dosyalar():
        if goreli.suffix in (".md", "") or goreli.name == "LICENSE":
            for m in re.findall(r"<[A-ZÇĞİÖŞÜ_ ]{3,}>|<[^<>\s/]*(?:LİSANS|LISANS|TODO|AD)[^<>\s]*>|\bTODO\b|\bFIXME\b|XXX", metin):
                assert m in izinli, f"{goreli}: doldurulmamış yer tutucu {m!r}"


# ---- Kişisel bilgi / sır denetimi (depo herkese açık yayımlanır) ---------------
# Yasaklı özel dizgeler (ad, soyad, aygıt seri numarası, kart kimlikleri, ilan numarası) burada AÇIK YAZILMAZ; yalnızca
# sha256'larının ilk 6 hanesi tutulur (kısa özet, dizgenin kendisini ele vermez).
_YASAK_OZET = {"03c89c", "ec3f81", "ec5f9e", "136537", "0a68b5",
               # DSO durum çubuğundaki karta ait iki kimlik ve eski ilan numarası (ikili dosyalarda da aranır)
               "48965f", "8c4bc1", "8f3a25", "cb4799", "eb815c"}
# Not: support.bitscope.com/X37HPRRV/ ürüne (BitScope Micro) özel genel destek sayfasıdır; kişisel bilgi değildir.
_IZINLI_UZUN = set(SCOPETHING_SHA256.values())
_KALIPLAR = {
    "Windows kullanıcı yolu": r"[A-Za-z]:[\\/]+Users[\\/]",
    "ev dizini yolu": r"(?<![\w.])/(?:home|Users|root|mnt/user-data)/",
    "e-posta adresi": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b",
    "özel anahtar": r"BEGIN [A-Z ]*PRIVATE KEY",
    "erişim anahtarı": r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[abprs]-[\w-]{10,})",
    "gömülü sır ataması": r"(?i)\b(?:api[_-]?key|secret|token|password|parola|sifre|şifre)\b\s*[:=]\s*[\"'][^\"']{6,}[\"']",
}


def _yayimlanan_dosyalar():
    """Depoya girecek dosyalar: üçüncü taraf scopething/ (değiştirilmemiş, sha256 ile sabit) ve yerel artıklar hariç."""
    haric = {"scopething", ".venv", "venv", "__pycache__", ".pytest_cache", "yakalamalar", "_to_delete", ".git"}
    for yol in sorted(KOK.rglob("*")):
        goreli = yol.relative_to(KOK)
        if yol.is_file() and not (set(goreli.parts) & haric) and not goreli.name.startswith("donanim_testi_"):
            yield goreli, yol.read_bytes().decode("utf-8", errors="ignore")


def test_kisisel_bilgi_ve_sir_yok():
    bulgular = []
    for goreli, metin in _yayimlanan_dosyalar():
        for ad, kalip in _KALIPLAR.items():
            for m in re.finditer(kalip, metin):
                bulgular.append(f"{goreli}: {ad}: {m.group(0)[:40]!r}")
        if goreli.suffix not in (".png", ".jpg"):                                 # ikili dosyada rastgele bayt dizileri anlamsız
            for m in re.finditer(r"\b(?:[0-9a-fA-F]{32,}|[A-Za-z0-9+/]{40,}={0,2})(?![\w+/])", metin):
                d = m.group(0)                                         # anahtar/özet benzeri uzun dizge
                karisik = re.search(r"\d", d) and re.search(r"[a-z]", d) and re.search(r"[A-Z]", d)
                if d not in _IZINLI_UZUN and (karisik or re.fullmatch(r"[0-9a-fA-F]+", d)):
                    bulgular.append(f"{goreli}: uzun rastgele dizge: {d[:12]}…")
        for sozcuk in set(re.findall(r"[^\W_]+", metin)):
            for bicim in (sozcuk, sozcuk.lower()):
                if hashlib.sha256(bicim.encode("utf-8")).hexdigest()[:6] in _YASAK_OZET:
                    bulgular.append(f"{goreli}: yasaklı özel dizge (özeti {hashlib.sha256(bicim.encode('utf-8')).hexdigest()[:6]})")
    assert not bulgular, "\n".join(bulgular)


def test_denetim_kaliplari_gercekten_yakalar():
    """Denetimin kör olmadığını göster (örnekler uydurmadır)."""
    ornekler = {"Windows kullanıcı yolu": "C:\\Us" + "ers\\biri\\x", "ev dizini yolu": " /ho" + "me/biri/x",
                "e-posta adresi": "biri@" + "ornek.com", "özel anahtar": "-----BEGIN RSA PRIVATE " + "KEY-----",
                "erişim anahtarı": "ghp_" + "a" * 36, "gömülü sır ataması": "token" + " = 'abcdef123456'"}
    assert set(ornekler) == set(_KALIPLAR)
    for ad, ornek in ornekler.items():
        assert re.search(_KALIPLAR[ad], ornek), ad


def test_kullaniciya_ozgu_port_koda_gomulu_degil(monkeypatch):
    import server
    for ad in ("BITSCOPE_PORT", "BITSCOPE_BAUD", "BITSCOPE_DATA_DIR"):
        monkeypatch.delenv(ad, raising=False)
    server.AYAR.oku()
    assert server.AYAR.port is None and server.AYAR.baud is None          # varsayılan: otomatik arama, hız ayarı yok
    assert server.AYAR.veri_dizini == KOK / "yakalamalar"                 # depo klasörüne göreli, kişiye özgü değil
    for ad in ("server.py", "surucu.py", "fake_device.py", "donanim_testi.py", "donanim_testi.bat"):
        for satir in (KOK / ad).read_text(encoding="utf-8").splitlines():
            if re.search(r"\bCOM\d+\b", satir):                           # port adı yalnızca örnek olarak geçebilir
                assert re.search(r"örn|ornek", satir), f"{ad}: {satir.strip()}"


def test_gitignore_artiklari_kapsar():
    satirlar = set((KOK / ".gitignore").read_text(encoding="utf-8").split())
    for parca in (".venv/", "__pycache__/", "*.pyc", ".pytest_cache/", "yakalamalar/", "donanim_testi_log.txt",
                  "donanim_testi_sonuc.json", "donanim_testi_grafik.png", "donanim_testi_kurulum.txt",
                  "donanim_testi_stderr.txt", "_to_delete/", ".DS_Store", "Thumbs.db"):
        assert parca in satirlar, parca


def test_donanim_testi_bat_ascii_ve_crlf():
    ham = (KOK / "donanim_testi.bat").read_bytes()
    assert all(b in (13, 10) or 32 <= b < 127 for b in ham)          # kod sayfası sorunları olmasın
    assert ham.count(b"\n") == ham.count(b"\r\n") > 20               # cmd.exe için CRLF
    metin = ham.decode("ascii")
    etiketler = set(re.findall(r"^:(\w+)", metin, re.M))
    assert set(re.findall(r"goto (\w+)", metin)) <= etiketler
    for parca in ('cd /d "%~dp0"', "chcp 65001", 'set "PYTHONUTF8=1"', 'set "BITSCOPE_SIM="', "requirements.txt", "pause"):
        assert parca in metin, parca
