# Derleme (`spectra build`)

```bash
spectra build                   # frontend build → VFS blob → Nuitka (varsayılan) → dist-app/<Ad>/<Ad>
spectra build --archive         # + <ad>-<sürüm>-<platform>-<mimari>.tar.gz|zip
spectra build --blob-only       # derleyiciyi çalıştırma (kaynak/paket çıktısını incele)
spectra ci github               # platform matrisli GitHub Actions iş akışı üret
```
Sıra: ön koşul denetimi → `before_build(ctx)` → tip/kaynak üretimi → frontend build → kaynak paketleme → derleyici → yan dosyaları yerleştirme → `after_build(ctx)` (imzalama burada) → arşiv.
**Çapraz derleme yoktur** (Nuitka/PyInstaller bunu desteklemez): Windows paketi Windows'ta derlenir; otomasyon için `spectra ci github`. `--target` yalnız bu makinenin platformunu kabul eder.

## Derleyici seçimi
| | Nuitka (`build.compiler: "nuitka"`) | PyInstaller (`"pyinstaller"`) |
|---|---|---|
| Ne yapar | Python'u C'ye çevirip derler | Python + bytecode'u paketler |
| Derleme süresi/bellek | **yüksek** (büyük kütüphanelerde OOM riski) | düşük |
| Çalışma hızı / kod gizleme | daha iyi | standart |
| Bu proje için doğrulama | gerçek derleme + çalıştırma ✔ (Linux) | gerçek derleme + çalıştırma ✔ (Linux) |

Çok sayıda büyük bağımlılığınız varsa önce **harici paket** (aşağıda), olmazsa `pyinstaller` deneyin.

**Nelerin gerçekten gömüldüğü:** derlenen ikili, framework'ün KENDİ `cli/` araç zincirini ve **Prism**'i (DevKit) (Nuitka/PyInstaller çağırma mantığı, CI şablonu üretici…) hiç içermez ve yalnız HEDEF platformun sürücüsünü taşır — Windows derlemesinde macOS/Linux sürücüsü, Linux derlemesinde Windows/macOS sürücüsü derlemeye hiç girmez (hangi sürücünün gerekli olduğu `drivers/base.py`'deki TEK kaynaktan türetilir). Köprü betiği (`injected_bridge.js`) dağıtım dizininde açık/düzenlenebilir bir dosya olarak DURMAZ; gömülü VFS blob'una konur. Ayrıca **Windows ve macOS derlemelerinde `tkinter` (tcl/tk DLL'leri dahil) otomatik dışlanır**: framework yalnız Linux diyalog yedeğinde kullanır, bu platformlarda ulaşılamaz. Uygulamanızın kendi kodu `tkinter` import ediyorsa körlemesine dışlanmaz — derleme bir ipucu basar; yalnız bir Linux yedeğiyse `"build": {"exclude_modules": ["tkinter"]}` ekleyin (fonksiyon içi import güvenle ImportError verir). Linux'ta dokunulmaz (kdialog/zenity yoksa gerçek yedek).

## Bayraklar, dışlama, ekleme
```jsonc
"build": {
  "exclude_modules": ["yt_dlp"],            // derlemeden dışla (Nuitka: --nofollow-import-to · PyInstaller: --exclude-module)
  "include_modules": ["xml.etree.ElementTree"],   // derleyiciye GÖSTER (dinamik import edilenler) — ima modülüyle, bayrak değil
  "nuitka_flags":      ["--jobs=2"],        // YALNIZ Nuitka'ya
  "pyinstaller_flags": ["--collect-all=x"], // YALNIZ PyInstaller'a
  "extra_args":        [],                  // seçili derleyiciye (yanlış derleyicinin bayrağı uyarıyla ATLANIR)
  "jobs": "auto", "lto": "auto", "low_memory": "auto"   // bellek ayarı (aşağıda)
}
```
- **Derleyiciye özel bayrak** (`--low-memory` Nuitka'dır, PyInstaller tanımaz): `nuitka_flags` / `pyinstaller_flags` kullanın. Yanlış derleyiciye giden bayrak artık `unrecognized arguments` ile çökertmez; `⚠ … derleyicisine ait OLMAYAN bayraklar atlandı` uyarısıyla düşer. Değerli bayrakta `--bayrak=değer` yazın.
- **`build.py` kancası:** `ctx.compiler` (`"nuitka"`/`"pyinstaller"`) ile dallanabilirsiniz. `ctx.nuitka_flags`/`ctx.pyinstaller_flags` yalnız ilgili derleyiciye, `ctx.extra_args` (= `extra_flags`, `compiler_flags`) seçili derleyiciye gider. Ayrıca `ctx.exclude_modules`, `ctx.hidden_imports`.
```python
def before_build(ctx):
    if ctx.compiler == "nuitka": ctx.nuitka_flags.append("--low-memory")   # PyInstaller derlemesinde komuta hiç girmez
```
- Bilinmeyen/yanlış yazılan anahtar **uyarı** verir; derleme komutu günlüğe **tam** yazılır (`[build] derleme komutu: …`).
- Dışlanan bir modül backend'de **üst düzeyde** import ediliyorsa derleme öncesi dosya/satır ile uyarılır (ikili açılışta çökerdi). `try/except ImportError` ya da fonksiyon içi import kullanın.
- **Neden `--include-module` yok:** Python 3.14'te `--include-module=collections.abc` Nuitka'yı `FATAL: failed to locate module` ile durdurur; yalnız kök modülü eklemek (`--include-module=xml`) ise `xml.etree.ElementTree` gibi alt modülleri paketlemez (çalışma anında `ModuleNotFoundError`). Spectra bunun yerine bu modülleri `_fw_hidden.py` içinde normal `import` olarak yazar ve giriş betiği içe aktarır; derleyici kendi analiziyle izler (C-builtin modüller zaten gösterilmez).

## Bellek (OOM) ve derleme süresi
Nuitka her modülü C'ye çevirip derler; büyük kütüphane + az RAM = OOM. Spectra otomatik şunları ayarlar (kendi bayrağınız her zaman önceliklidir):
- `--jobs` = boş bellek / 3 GiB (en az 1) · `--lto=no` (bellek < 16 GiB) · `--low-memory` (bellek < 8 GiB). Karar günlükte görünür: `bellek ayarı: boş bellek 3.6 GiB, 1 CPU → --jobs=1 --lto=no --low-memory`.
- Derleme öncesi Nuitka'nın çevireceği **büyük paketler** (≥ 20 MiB) listelenir ve çare önerilir.
- `ccache` varsa Nuitka kendiliğinden kullanır (ikinci derleme çok hızlanır); yoksa uyarı + kurulum komutu verilir.
- Gömülü kaynakları Base64 modülü yerine ikiliye eklemek bellek/hız kazandırır: `"embed": "append"` (yalnız Nuitka/PyInstaller *standalone*, Linux/Windows; onefile ve macOS'ta otomatik `module`).
- Ölçüm (100 MiB arşiv): Base64 modül ≈ 0,7 s açılış, 360–690 MiB tepe RAM; eklenmiş zip ≈ 1–140 ms, ≈ 12 MiB.
- **Çıktı boyutu** her derleme sonunda bildirilir. `"build": {"upx": true}` ile Nuitka çıktısı UPX'le sıkıştırılabilir (yalnız Nuitka; `upx` PATH'te olmalı) — **varsayılan kapalı**: bazı antivirüsler UPX'li ikilileri yanlış pozitif işaretler ve bazı Nuitka+UPX kombinasyonları ikiliyi sessizce çalışmaz hâle getirebilir. Açmadan önce hedef ortamda (gerçek Windows Defender/AV dahil) test edin.

## Harici paketler (yt-dlp gibi büyük kütüphaneler)
Saf-Python ve sık güncellenen kütüphaneyi hiç derlemeyin; zip olarak yanda taşıyın ve **yeniden derlemeden güncelleyin**:
```jsonc
"packages": { "external": ["yt-dlp"], "user_dir": true }       // ya da {"name": "yt-dlp", "spec": "yt-dlp>=2025.1", "module": "yt_dlp"}
```
- Derleme: paket venv'e `--no-deps` kurulur, `dist-app/<Ad>/pylibs/yt_dlp.zip` + `yt_dlp.json` üretilir, derlemeden dışlanır; **paketin kullandığı standart kütüphane modülleri otomatik taranıp** ima modülüyle derleyiciye gösterilir (yoksa `ModuleNotFoundError: optparse`). Bağımlılıklarını da listeye ekleyin (`--no-deps`).
- Çalışma: giriş betiği backend'den önce paketleri `sys.path`'e ekler. Aranan yerler: `<kullanıcı veri dizini>/pylibs` ve `<uygulama>/pylibs`; **sürümü yüksek olan** kazanır.
- Güncelleme: `app.packages.update("yt-dlp")` / JS `packages.update(...)` — PyPI'den saf-Python wheel indirir, **sha256 doğrular**, yalnız `packages.external`'da bildirilen paketlere izin verir. Paket zaten import edildiyse yeni sürüm yeniden başlatmada etkinleşir (`restart_required`).
- Nuitka notu: Nuitka dışlanan bir modülün çalışma anında import edilmesini kasıtlı engeller; harici paket bildirildiğinde Spectra `--no-deployment-flag=excluded-module-usage` bayrağını kendisi ekler (gerçek derlemede doğrulandı). Yalnızca `exclude_modules` kullandığınızda bu bayrak eklenmez; modül yoksa temiz bir `ImportError` alırsınız.
- Sınırlar: derlenmiş eklenti (`.so/.pyd`) içeren paketler reddedilir (zipimport yükleyemez; derlemeye bırakın ya da `copy` kaynağı yapın). Güncellenen sürüm, ikilide olmayan yeni bir standart kütüphane modülü isterse `build.include_modules` ile önceden gösterin.

## Kaynak modları
```jsonc
"resources": [
  { "dir": "resources/core",  "mode": "embedded", "alias": "res" },                 // UI/ikon: ikiliye gömülü (RAM'den)
  { "dir": "resources/media", "mode": "package",  "alias": "bundle", "codegen": false },   // yanda tek .pak; tembel okunur, Range destekli
  { "dir": "resources/user",  "mode": "copy",     "alias": "cfg", "target": "user" }       // gerçek dosya; ilk açılışta kullanıcı dizinine tohumlanır
]
```
`res://bundle/intro.mp4` biçiminde erişilir (alias, `res://` altında bir önektir; `res` = kök). Gömülü kaynak > 32 MiB olursa derleme `package` önerir. `.pak` boyut uyuşmazlığında bağlanmaz (`FW_VERIFY_PAK=1` sha256 de bakar).

## Kancalar (`build.py`)
```python
def before_build(ctx):    # ctx.root, ctx.config, ctx.add_virtual_asset(path, data), ctx.exclude_modules, ctx.extra_args, ctx.run(...), ctx.log(...)
    ctx.add_virtual_asset("build-info.json", json.dumps({"rev": rev}))
def after_build(ctx):     # ctx.exe, ctx.app_dir, ctx.output — imzalama/yükleme; arşivden ÖNCE çalışır
    ...
```
Windows imzalamayı `embed: "append"` ile ekleme **sonrasında** (after_build) yapın.

## Ön koşullar
## Simge ve masaüstü entegrasyonu (Linux)
`window.icon` ayarlıysa Windows'ta `--windows-icon-from-ico`, macOS'ta `--macos-app-icon` derleyiciye verilir. Linux'ta ikili dosyalar (ELF) simge TAŞIMAZ: pencere simgesi çalışma anında `gtk_window_set_icon_from_file` ile uygulanır (`window.icon` yoksa `resources` içinde `icon.png`/`logo.png` deseni otomatik aranır — tepsi simgesiyle aynı kural). Ayrıca derleme, ikilinin yanına bir `.desktop` girişi bırakır (menüye/masaüstüne kurmak için kopyalayın); `build.mode: "onefile"` ise ek olarak `--linux-icon` ile AppImage tarzı başlatıcıya da gömülür.

`spectra build` başlamadan eksik sistem bağımlılıklarını **tek seferde** ve dağıtımınıza uygun komutla bildirir (`patchelf`, `gcc`, Xcode CLT; `ccache` uyarı). Proje yolu ASCII-dışı karakter (Türkçe ı/ş/ğ/ü/ö/ç/İ) içeriyorsa da burada **erken ve açık** durdurulur — Nuitka'nın C derleme zinciri (MinGW/gcc, MSVC) böyle yollarda derlemenin ortasında anlaşılması güç bir UTF-8 hatasıyla çökebilir; projeyi yalnız ASCII içeren bir yola taşıyın. Atlamak için `--skip-preflight`. Linux paketini geniş uyumluluk için **eski bir dağıtımda** (ör. ubuntu-22.04) derleyin: ikili, derleyen makinenin glibc'sine bağlanır.

## Windows: WebView2Loader.dll
`WebView2Loader.dll` çalışma anında adıyla (`ctypes.WinDLL(...)`) yüklenir — bu, derleyicinin statik bağımlılık tarayıcısının GÖREMEYECEĞİ bir yükleme biçimidir, bu yüzden kendiliğinden çıktıya girmez. `spectra build`, derleme bittikten sonra dosyayı (yerelde yoksa NuGet'ten indirip) açıkça ikilinin yanına kopyalar; indirme başarısız olursa (ağ yok) uyarır ve `spectra fetch-loader`'ı elle çalıştırmanızı söyler.
