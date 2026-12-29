@echo off
rem BitScope Micro MCP - donanim duman testi (cift tiklayarak calistirin).
rem Istege bagli arguman: seri port (ornek: donanim_testi.bat COM5). Bos ise port otomatik bulunur.
rem Bu dosya bilerek yalnizca ASCII karakter icerir.
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul 2>nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"
set "LOG=donanim_testi_log.txt"
set "KURULUM=donanim_testi_kurulum.txt"
set "STDERR=donanim_testi_stderr.txt"
set "VPY=.venv\Scripts\python.exe"
set "SONUC=1"

echo ============================================================
echo  BitScope Micro MCP - donanim duman testi
echo ============================================================
echo Klasor: "%CD%"
echo.

rem Kayit dosyasi her durumda olussun (kurulum basarisiz olsa bile nedeni icinde yazsin).
> "%LOG%" echo [BAT] donanim_testi.bat basladi: %DATE% %TIME%
>> "%LOG%" echo [BAT] klasor: "%CD%"
if exist "%STDERR%" del "%STDERR%" >nul 2>nul
> "%KURULUM%" echo [BAT] kurulum kaydi: %DATE% %TIME%

rem ---- 1) Python'u bul: once py baslaticisi, sonra python ----
set "PYCMD="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PYCMD=py -3"
if defined PYCMD goto pybulundu
python -c "import sys" >nul 2>nul
if not errorlevel 1 set "PYCMD=python"
if defined PYCMD goto pybulundu
echo HATA: Python bulunamadi. Ne "py" baslaticisi ne de "python" komutu calisiyor.
echo Cozum: https://www.python.org/downloads/ adresinden Python 3.10 veya ustunu kurun
echo        ^(kurulumda "Add python.exe to PATH" kutusunu isaretleyin^), sonra bu dosyaya yeniden cift tiklayin.
>> "%LOG%" echo [BAT] HATA: Python bulunamadi ^(ne "py -3" ne "python" calisiyor^). Test calistirilamadi.
goto son

:pybulundu
echo Python komutu: %PYCMD%
%PYCMD% --version
>> "%LOG%" echo [BAT] Python komutu: %PYCMD%
%PYCMD% --version >> "%LOG%" 2>&1
%PYCMD% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 goto surumtamam
echo HATA: Python surumu cok eski. Python 3.10 veya ustu gerekli.
echo Cozum: https://www.python.org/downloads/ adresinden guncel Python kurun, sonra yeniden deneyin.
>> "%LOG%" echo [BAT] HATA: Python surumu 3.10'dan eski. Test calistirilamadi.
goto son

:surumtamam
rem ---- 2) Sanal ortam (.venv) ----
if not exist "%VPY%" goto venvkur
"%VPY%" -c "import sys" >nul 2>nul
if not errorlevel 1 goto venvtamam
echo Mevcut .venv calismiyor; yeniden olusturuluyor...
>> "%LOG%" echo [BAT] mevcut .venv calismiyor; yeniden olusturuluyor
%PYCMD% -m venv --clear ".venv" >> "%KURULUM%" 2>&1
goto venvdenetle

:venvkur
echo Sanal ortam olusturuluyor ^(.venv^)... ^(ilk calistirmada bir dakika surebilir^)
%PYCMD% -m venv ".venv" >> "%KURULUM%" 2>&1

:venvdenetle
if exist "%VPY%" goto venvtamam
echo HATA: Sanal ortam ^(.venv^) olusturulamadi. Ayrinti:
type "%KURULUM%"
>> "%LOG%" echo [BAT] HATA: sanal ortam ^(.venv^) olusturulamadi. venv ciktisi:
type "%KURULUM%" >> "%LOG%" 2>nul
goto son

:venvtamam
rem ---- 3) Paketler ----
echo Paketler kuruluyor/denetleniyor... ^(ilk calistirmada birkac dakika surebilir; internet gerekir^)
>> "%KURULUM%" echo ---- pip install -r requirements.txt : %DATE% %TIME% ----
"%VPY%" -m pip install --disable-pip-version-check -r "requirements.txt" >> "%KURULUM%" 2>&1
if not errorlevel 1 goto pipbitti
echo UYARI: Paket kurulumu basarisiz oldu. Ayrinti "%KURULUM%" dosyasinda; son satirlar:
"%VPY%" -c "import sys; print(''.join(open(sys.argv[1], encoding='utf-8', errors='replace').readlines()[-15:]))" "%KURULUM%"
"%VPY%" -c "import serial, mcp, numpy, matplotlib" >nul 2>nul
if not errorlevel 1 goto pipeskivar
echo HATA: Gerekli paketler kurulu degil; test calistirilamiyor. Internet baglantisini kontrol edin.
>> "%LOG%" echo [BAT] HATA: "pip install -r requirements.txt" basarisiz oldu ve gerekli paketler kurulu degil. Test calistirilamadi. pip ciktisi ^(donanim_testi_kurulum.txt^):
type "%KURULUM%" >> "%LOG%" 2>nul
goto son

:pipeskivar
echo Gerekli paketler onceden kurulu gorunuyor; teste devam ediliyor.
set "DONANIM_TESTI_BAT=pip kurulumu basarisiz oldu ama paketler onceden kuruluydu"
goto calistir

:pipbitti
set "DONANIM_TESTI_BAT=kurulum tamam"

:calistir
rem ---- 4) Test ----
rem Benzetim degiskenleri temizlenir: gercek kart denenecek.
set "BITSCOPE_SIM="
set "BITSCOPE_SIM_KIP="
echo.
if "%~1"=="" echo Port: otomatik ^(FTDI 0403:6001^)
if not "%~1"=="" echo Port: %~1
echo Test basliyor... ^(BitScope DSO ve Claude Desktop kapali olmali; port ayni anda tek program tarafindan acilabilir^)
echo.
"%VPY%" "donanim_testi.py" "%~1" 2> "%STDERR%"
set "SONUC=%ERRORLEVEL%"
echo.
if "%SONUC%"=="0" echo Test bitti: BASARILI ^(cikis kodu 0^)
if not "%SONUC%"=="0" echo Test bitti: BASARISIZ ^(cikis kodu %SONUC%^)
rem Python'un stderr ciktisi varsa kayit dosyasinin sonuna ekle; yoksa bos dosyayi sil.
if not exist "%STDERR%" goto stderrbitti
for %%A in ("%STDERR%") do if %%~zA GTR 0 goto stderrvar
del "%STDERR%" >nul 2>nul
goto stderrbitti

:stderrvar
>> "%LOG%" echo [BAT] Python stderr ciktisi ^(donanim_testi_stderr.txt^):
type "%STDERR%" >> "%LOG%" 2>nul
echo Python hata ciktisi ^(stderr^):
type "%STDERR%"

:stderrbitti
>> "%LOG%" echo [BAT] donanim_testi.py cikis kodu: %SONUC% ^(%DATE% %TIME%^)

:son
echo.
echo ============================================================
echo Kayit dosyalari ^(bu klasorde^):
echo   donanim_testi_log.txt      - ayrintili kayit ^(asil dosya^)
echo   donanim_testi_sonuc.json   - ozet
echo   donanim_testi_grafik.png   - yakalanan sinyalin grafigi ^(olustuysa^)
echo   donanim_testi_kurulum.txt  - paket kurulum ciktisi
echo ============================================================
echo.
pause
endlocal & exit /b %SONUC%
