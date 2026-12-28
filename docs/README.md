# Spectra belgeleri

| Belge | İçerik |
|---|---|
| [getting-started.md](getting-started.md) | Kurulum, ilk proje, ilk komut, IDE şeması |
| [config.md](config.md) | `spectra.config.json` — **tüm ayarlar** (şemadan otomatik üretilir) |
| [python-api.md](python-api.md) | Backend API: komutlar, olaylar, pencere, kaynaklar, bildirim/tepsi, `app.system`, `app.packages` |
| [javascript-api.md](javascript-api.md) | `@spectra/api`, HTML öznitelikleri, eklentiler |
| [building.md](building.md) | Derleme: Nuitka/PyInstaller, bayraklar, **bellek/OOM**, **harici paketler (yt-dlp)**, kaynak modları, CI |
| [system-and-modules.md](system-and-modules.md) | Dosya diyalogları (gerçek yol), pano, URL/dosya açma; **güncellenebilir modüller** |
| [mobile.md](mobile.md) | **Mobil destek (Android & iOS)**: `MobileWebViewDriver`, `spectra mobile`, Chaquopy ve mobil modüller |
| [troubleshooting.md](troubleshooting.md) | Linux render/GPU, derleme hataları, ortam değişkenleri |
| [design-notes.md](design-notes.md) | Tasarım kararları, spec'ten sapmalar, ölçümler |

## Platform destek durumu (dürüst tablo)
Geliştirme ve testler Linux'ta yapıldı. Windows/macOS kodu her özellik için **yazıldı** ama o sistemlerde **çalıştırılmadı**; ✅ = gerçek çalıştırma/test var, ⚠ = yazıldı, doğrulanmadı.

| Özellik | Linux | Windows | macOS |
|---|---|---|---|
| Pencere, IPC, VFS, çerçevesiz pencere, eklentiler | ✅ (gerçek WebKitGTK) | ⚠ Win32 + WebView2 | ⚠ deneysel (WKWebView) |
| Yerel bildirim | ✅ D-Bus (dunst ile test) | ⚠ Shell_NotifyIcon | ⚠ osascript (tıklama olayı yok) |
| Tepsi / arka plana alma | ✅ simge oluşturma; görünüm doğrulanmadı | ⚠ | ⚠ |
| Dosya diyalogları, pano, dizinler, aç/göster | ✅ komut kurma + sonuç ayrıştırma (sahte araçlarla) | ⚠ komutlar üretim olarak test edildi, çalıştırılmadı | ⚠ aynı |
| Derleme: Nuitka, PyInstaller | ✅ gerçek derleme + ikiliyi çalıştırma | ⚠ aynı kod yolu | ⚠ (`embed: append` devre dışı) |
| Harici paketler (yt-dlp), `packages.update` | ✅ gerçek PyPI + derlenmiş ikili | ⚠ | ⚠ |
| GPU/saydamlık/Wayland ayarları | ✅ yalnız Linux'a özgü | — | — |

Windows/macOS'ta sorun yaşarsanız hata çıktısı en değerli katkıdır; `spectra ci github` her platformda derlemeyi otomatikleştirir.
| [prism.md](prism.md) | **Prism (DevKit)**: `spectra dev --inspect`, anomali kuralları, protokol, tasarım kararları |
