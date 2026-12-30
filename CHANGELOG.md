# Spectra Sürüm Notları (Changelog)

Her resmi sürümün tam notlarına ve ikili dosyalarına [GitHub Releases](https://github.com/SIRIUS-B1T3/spectra/releases) sayfasından ulaşabilirsiniz.

## v0.6.8
- Android ve mobil deneysel altyapısı (`MobileWebViewDriver`, `spectra mobile` komutları, `docs/mobile.md` ve köprüdeki mobil HTTP/SSE kodları) tamamen kaldırıldı; Spectra yalnızca masaüstü (Linux, Windows, macOS) odağına döndürüldü.

## v0.6.7
- **Birleşik `spectra update` komutu:** Tek komutla Spectra çekirdeğini, kurulu DevKit'i (Prism + opsiyonel `--vsix`) ve proje içindeyseniz güncel olmayan modülleri toplu kontrol eder/günceller (`--check`, `--only core|devkit`).
- **Hiyerarşik CLI menüsü ve `spectra gen <types|schema|docs|ci>`:** Üretici komutlar `gen` altında toplandı, ana `--help` menüsü 4 temiz gruba (`Proje`, `Modüller`, `Araçlar`, `Güncelleme`) sadeleştirildi; eski `self`, `typegen`, `schema`, `docs`, `ci` komutları geriye dönük uyumlu alias olarak korundu.

## v0.6.6
- **Android Tek Komutla Çalıştırma (`spectra mobile run android`):** APK'yı derler, bağlı telefona/emülatöre `adb install -r` ile kurar ve `am start` ile otomatik başlatır (`--serial` ve `--release` destekli).
- **Android UI Hot Reload (`--dev-url`):** `adb reverse` tüneli kurarak telefondaki uygulamanın bilgisayardaki Vite/dev sunucusuna canlı bağlanmasını sağlar (release derlemede otomatik temizlenir).
- **Güncelleme Sonrası Sürüm Notu & Bağlantı:** `spectra self update` ve `spectra self check` artık yeni sürümün not özetini ve tam GitHub Release bağlantısını doğrudan terminalde gösterir.

## v0.6.5
- Nuitka ve PyInstaller `onefile`/`standalone` derlemelerinde `backend/` içi kardeş modül importlarının (`import config` vb.) `ModuleNotFoundError` vermesi düzeltildi (`PYTHONPATH` + çalışma anı `sys.path`).

## v0.6.4
- `spectra.config.json` içine yeni `webview` bölümü eklendi: `webrtc`, `media_stream`, `mediasource`, `webaudio`, `webgl`, `autoplay`, `clipboard`, `permissions` (`auto|allow|deny`), `user_agent` ve Linux WebKitGTK için dinamik `webkit_settings` kaçış kapağı.
- Windows WebView2: `add_PermissionRequested` desteği eklendi, eksik `WS_POPUP` sabiti düzeltildi.
- macOS WKWebView: eksik `NSSize` yapısı düzeltildi ve `user_agent` desteği eklendi.

## v0.6.3
- Linux WebKitGTK sürücüsünde WebRTC, medya akışı ve `permission-request` desteği eklendi; ikincil pencere ayar hatası giderildi.

## v0.6.2
- Frontend JS hatalarını (`window.onerror`, `unhandledrejection`) yakalayıp Prism'e `P0302 UI_EXCEPTION` olarak iletme.
- `spectra modules list` çıktısında yerleşik `system` modülü görünür hale getirildi.
- Mobil dokümantasyon (`docs/mobile.md`) eklendi.

## v0.6.1
- `MobileWebViewDriver` ve `spectra mobile init|sync|build|doctor` Android Gradle + Kotlin + Chaquopy altyapısı eklendi.

## v0.6.0
- 0 MB ek yükle yerel `system.alert` / `system.confirm` diyalogları ve paylaşılan WebView ortamlı çoklu pencere (`app.open_window`) eklendi.
