# Spectra

Python arka plan + JS/TS ön yüz, **Chromium gömmeyen** (işletim sisteminin native webview'ı), asenkron, ctypes tabanlı masaüstü framework'ü. Çekirdekte üçüncü parti Python bağımlılığı yoktur.

```bash
pip install -e .
spectra new uygulamam && cd uygulamam
spectra dev            # .venv + npm + Vite + hot-reload
spectra build          # → dist-app/<Ad>/<Ad>   (Nuitka veya PyInstaller)
```

**Belgeler: [docs/](docs/README.md)** — başlarken, **tüm config ayarları**, Python/JS API, derleme (bellek/OOM, harici paketler), sistem modülleri, sorun giderme.
Config için IDE otomatik tamamlama: `spectra schema` (şablonda hazır).

Neler var: JSON-RPC 2.0 + tip doğrulamalı komutlar (TypeScript tipleri otomatik) · çerçevesiz/saydam pencere · gömülü VFS (`app://`, `res://`; embedded/package/copy kaynak modları) · eklentiler · yerel bildirim, tepsi, arka plana alma · **yerel dosya diyalogları (gerçek yol), pano, dosya/URL açma** · **güncellenebilir modüller** (artık `spectra/modules/system/platforms/{linux,windows,macos}/` altında platforma göre ayrıştırılmış) · **derlenmeyen harici Python paketleri (yt-dlp) ve yeniden derlemesiz güncelleme** · bellek ayarlı Nuitka derlemesi · CI iş akışı üretimi.

**DevKit: [Prism](docs/prism.md)** — `spectra dev --inspect`: VFS/IPC/döngü/hata gözlemi, derleyici biçimli anomali tanıları, VS Code Problems entegrasyonu. · **Şablonlar:** `spectra new --list` (hello, vanilla, react, vue, example).

Testler: `python -m unittest discover -s tests -t .` · Platform destek durumu: [docs/README.md](docs/README.md#platform-destek-durumu-dürüst-tablo).

**VS Code eklentisi: [editor/vscode-spectra/](editor/vscode-spectra/README.md)** — `spectra`'yı editöre gömer (dotnet/MSBuild'in
Visual Studio'ya yerleşik olması gibi): durum çubuğunda Debug/Release + Başlat/Durdur/Derle, görsel ayarlar penceresi
(Uygulama, Pencere, Derleme, İmzalama, Git/CI — her biri kendi başlığıyla), otomatik güncellenen IntelliSense şeması.
