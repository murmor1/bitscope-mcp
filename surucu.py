"""scopething sürücüsünü (scopething/ dizini, değiştirilmemiş) güvenli biçimde yükler.

scopething dosyaları birbirini çok genel adlarla içe aktarır (`import streams`,
`import vm`, `from utils import DotDict`). Dizini sys.path'e eklemek, aynı adlı başka
bir modülü (ör. kurulu bir `utils` paketi) gölgeleyebilir ya da onun tarafından
gölgelenebilir. Bu yüzden dosyalar burada tam yoldan, `scopething_*` adlarıyla
yüklenir; genel adlar yalnızca yükleme süresince sys.modules'e konur ve hemen
eski hâline döndürülür. scopething dosyalarının kendisine dokunulmaz.
"""
import importlib.util
import sys
from pathlib import Path

_KOK = Path(__file__).resolve().parent / "scopething"
_ADLAR = ("utils", "streams", "vm", "scope")   # bağımlılık sırası


def _yukle():
    onceki = {ad: sys.modules.get(ad) for ad in _ADLAR}
    moduller = {}
    try:
        for ad in _ADLAR:
            yol = _KOK / f"{ad}.py"
            spec = importlib.util.spec_from_file_location(f"scopething_{ad}", yol)
            if spec is None or spec.loader is None:
                raise ImportError(f"scopething dosyası bulunamadı: {yol}")
            modul = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = modul
            sys.modules[ad] = modul          # geçici takma ad (scope.py `import vm` yapabilsin)
            spec.loader.exec_module(modul)
            moduller[ad] = modul
    finally:
        for ad, eski in onceki.items():
            if eski is None:
                sys.modules.pop(ad, None)
            else:
                sys.modules[ad] = eski
    return moduller


_m = _yukle()
utils = _m["utils"]
streams = _m["streams"]
vm = _m["vm"]
scope = _m["scope"]
