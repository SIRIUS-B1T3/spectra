# Sorun giderme

## Config uyarıları ve IDE
- `[config] ⚠ 'build.nuitka_flgs': bilinmeyen anahtar (YOK SAYILIR) — şunu mu demek istediniz: 'build.nuitka_flags'?` → yazım hatası; anahtarlar [config.md](config.md)'de.
- IDE'de otomatik tamamlama gelmiyorsa: `spectra schema` ve config'in başına `"$schema": "./spectra.schema.json"` ekleyin. Kate/KDE: *Ayarlar → LSP İstemcisi → Kullanıcı Sunucu Ayarları* altında `json` sunucusuna `schemas` eşlemesi; VS Code'da `$schema` yeterli.

## Derleme
| Belirti | Neden / Çözüm |
|---|---|
| `standalone mode on Linux requires 'patchelf'` | Sistem aracı eksik. Artık derleme **başlamadan** bildirilir; `spectra doctor` kurulum komutunu verir. |
| Derleme **OOM** ile çöküyor | Nuitka her modülü C'ye derler. (1) Büyük saf-Python kütüphaneyi `packages.external` yapın, (2) `build.exclude_modules`, (3) `"build.compiler": "pyinstaller"`, (4) `--jobs` düşürün (otomatik ayar günlükte), (5) `ccache` kurun, (6) `"embed": "append"`. |
| İkili açılışta `ModuleNotFoundError: <modül>` | Dışlanan/derleyicinin göremediği modül. Üst düzey import ise derleme öncesi uyarılır; `try/except ImportError` ya da fonksiyon içi import yapın. Dinamik importlar için `build.include_modules`. **Harici paket** kullanıyorsanız paketin standart kütüphane ihtiyacı otomatik eklenir; üçüncü parti bağımlılıklarını `packages.external`'a ekleyin. |
| `FATAL: failed to locate module 'collections.abc'` (Nuitka, Python 3.14) | Eski sürümlerde bayrakla eklenen modüller; artık `_fw_hidden.py` ima modülü kullanılır → güncelleyin. |
| `pyinstaller: error: unrecognized arguments: --low-memory` | Nuitka bayrağı PyInstaller'a gitmişti. Artık uyarıyla atlanır; bayrağı `build.nuitka_flags`'e taşıyın ya da kancada `ctx.compiler` ile dallanın. |
| `dist-app/__fw_entry__.dist` görüyorum | Eski sürüm; artık çıktı `dist-app/<Ad>/<Ad>`. |
| Plugin'in import ettiği paket ikilide yok | Plugin kodu `exec` ile çalışır; Nuitka göremez → `build.include_modules` / `--include-package=…`. |
| Windows: `WebView2Loader.dll bulunamadı` | `spectra fetch-loader`; WebView2 Runtime kurulu olmalı. |

## Linux render ve pencere
Etkin ayarlar `spectra dev` başında tek satır olarak basılır: `linux render: backend=… gpu=… transparent=… clear=…`.
- **Sabit alanlar boş, yalnız değişen bölgeler çiziliyor** → hızlandırmalı kompozisyon sorunu: `FW_LINUX_GPU=software spectra dev`. Çözerse config'e `"linux_gpu": "software"`.
- **`Failed to create GBM buffer`** → DMABuf sorunu: `FW_LINUX_GPU=compat` (ya da `software`).
- `auto`: NVIDIA özel sürücüsü varsa WebKitGTK **≥ 2.54** → `native` (bir kullanıcı KDE'de sorunsuz doğruladı), daha eskiyse `software`; NVIDIA yoksa `native`. İstediğinizi açıkça yazın: `native · compat · software`.
- **Çerçevesiz pencerede başlık çubuğu çıkıyor** (Wayland) → `auto` XWayland (X11) seçer; yoksa `GDK_BACKEND=x11`. `xprop _MOTIF_WM_HINTS` çıktısı `0x2, 0x0, 0x0, …` olmalı.
- **Saydam pencere**: uygulama kendi zeminini boyamalı (aksi halde masaüstü görünür). Kenar artefaktı → `"linux_transparent_clear": true`. Hâlâ sorun → `"transparent": false`.
- **Tepsi yok / `close_to_tray` çalışmıyor** → `libayatana-appindicator3` ve (GNOME'da) AppIndicator uzantısı gerekir; tepsi yoksa pencere kapatma uygulamayı kapatır (kilitlenmeyi önler). `spectra doctor`.
- **Ctrl+C / SIGTERM**: pencere temiz kapanır, `on_shutdown` çalışır.

## Dosya diyalogları
- Linux: `kdialog` (KDE) ya da `zenity` kurun; ikisi de yoksa `tkinter` denenir, o da yoksa `DialogUnavailable` hatası kurulum önerir.
- `system.open_path` "güvenlik gereği açılmaz" → çalıştırılabilir uzantı; bilerek açacaksanız `system.allow_open_executables: true`.

## Ortam değişkenleri
`FW_MODE` (dev|prod) · `FW_DRIVER` (linux|win32|darwin|headless) · `FW_PROJECT_ROOT` · `FW_DEV_URL` · `FW_DEV_RES` (http|scheme) · `FW_LINUX_GPU` · `FW_LINUX_DRAW_CLEAR` · `FW_TRAY_FORCE` · `FW_APP_DIR` / `FW_EXE_PATH` (test) · `FW_VERIFY_PAK` · `FW_PYPI_URL` · `FW_WEBVIEW2_LOADER` · `GDK_BACKEND`.
