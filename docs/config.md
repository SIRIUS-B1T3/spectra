# spectra.config.json başvurusu

> Bu sayfa `spectra/core/schema.py`'den **otomatik üretilir**. IDE'de otomatik tamamlama için projenizde `spectra schema` çalıştırın ve
> config'in başına `"$schema": "./spectra.schema.json"` ekleyin (şablonda hazır).

## `app`

Uygulama kimliği.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `id` | string | `"com.example.app"` | Ters alan adı biçiminde kimlik. Veri dizini, tek-örnek kilidi ve bildirimlerde kullanılır. |
| `name` | string | `"App"` | Görünen ad: pencere başlığı varsayılanı ve çıktı dosya adı (boşluksuz). |
| `version` | string | `"0.1.0"` | Sürüm: arşiv adı ve manifest için. |
| `company` | string | null | `null` | Şirket/yayıncı adı. Windows ikilisinin sürüm bilgisine (CompanyName) yazılır; macOS Info.plist'e NSHumanReadableCopyright olarak yansır. |
| `copyright` | string | null | `null` | Telif metni (ör. '© 2026 Acme Inc.'). Windows sürüm bilgisi ve macOS Info.plist'e yazılır. |

## `window`

Pencere.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `title` | string | null | `null` | Pencere başlığı. Boşsa app.name. |
| `width` | integer | `1000` | Başlangıç genişliği (mantıksal piksel). |
| `height` | integer | `700` | Başlangıç yüksekliği (mantıksal piksel). |
| `min_width` | integer | `400` | En küçük genişlik. |
| `min_height` | integer | `300` | En küçük yükseklik. |
| `resizable` | boolean | `true` | Kullanıcı yeniden boyutlandırabilir. |
| `decorations` | boolean | `true` | false: çerçevesiz pencere. HTML'de `data-py-drag-region` ile sürükleme, `data-py-resize` ile boyutlandırma. |
| `transparent` | boolean | `false` | Saydam (RGBA) pencere; yuvarlak köşe için. Yalnız Linux'ta uygulanır. Uygulama kendi zeminini boyamalıdır. |
| `center` | boolean | `true` | Açılışta ekranın ortasına yerleştir. |
| `devtools` | boolean | `true` | Geliştirmede web denetçisi (sağ tık → İncele). |
| `devtools_in_prod` | boolean | `false` | Üretim paketinde de denetçiyi aç. |
| `icon` | string | null | `null` | Pencere simgesi yolu (proje köküne göre; Windows .ico, Linux .png). |
| `linux_backend` | string (`auto` · `x11` · `wayland`) | `"auto"` | GTK arka ucu. auto: çerçevesiz pencere + Wayland oturumunda XWayland (X11) seçilir. |
| `linux_gpu` | string (`auto` · `native` · `compat` · `software`) | `"auto"` | WebKitGTK render modu. native: dokunma · compat: DMABuf kapalı · software: kompozisyon da kapalı (CPU). auto: NVIDIA sürücüsü + eski WebKitGTK ise software, diğer durumlarda native. |
| `linux_transparent_clear` | boolean | `false` | Saydam pencerede her karede zemini temizle (yalnız kenar artefaktı görürseniz). |

## `webview`

WebView motoru yetenekleri ve izinleri (Linux WebKitGTK, Windows WebView2, macOS WKWebView).

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `webrtc` | boolean | `false` | WebRTC (RTCPeerConnection) desteği. Sesli/görüntülü görüşme için true yapın. |
| `media_stream` | boolean | `false` | Kamera, mikrofon ve ekran paylaşımı (getUserMedia / getDisplayMedia). |
| `mediasource` | boolean | `true` | MediaSource Extensions (MSE) video/ses akışı desteği. |
| `webaudio` | boolean | `true` | Web Audio API desteği. |
| `webgl` | boolean | `true` | WebGL grafik desteği. |
| `autoplay` | boolean | `false` | true: kullanıcı tıklaması olmadan ses/video otomatik oynatılır (WebRTC gelen arama sesi için önerilir). |
| `clipboard` | boolean | `true` | JavaScript pano erişimi (navigator.clipboard). |
| `permissions` | string (`auto` · `allow` · `deny`) | `"auto"` | WebView izin istekleri (kamera, mikrofon, ekran paylaşımı, bildirim, konum): auto (webrtc/media_stream açıksa onayla) · allow (hepsini onayla) · deny (hepsini reddet). |
| `user_agent` | string | null | `null` | Özel User-Agent dizesi (null = motor varsayılanı). |
| `webkit_settings` | object | `"—"` | Linux WebKitGTK için dinamik ayarlar: herhangi bir `webkit_settings_set_<ad>` fonksiyonunu driver kodu değiştirmeden çağırır (ör. {"enable_smooth_scrolling": true}). |

## `frontend`

Ön yüz (Vite).

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `dir` | string | `"frontend"` | Ön yüz dizini. |
| `dist` | string | `"dist"` | Üretim çıktısı (frontend.dir'e göre). |
| `dev_url` | string | null | `null` | Hazır bir dev sunucu adresi (boşsa `spectra dev` Vite'ı kendisi başlatır). |
| `dev_port` | integer | null | `null` | Vite portu (boşsa serbest port). |
| `install_command` | string[] | `["npm", "install"]` | Bağımlılık kurulumu. |
| `dev_command` | string[] | `["npm", "run", "dev"]` | Dev sunucusu. |
| `build_command` | string[] | `["npm", "run", "build"]` | Üretim derlemesi. |
| `types_out` | string | null | `"frontend/src/generated_api.d.ts"` | Otomatik üretilen RPC tip tanımları. null: üretme (saf HTML/JS şablonlarında dosya kirliliği olmasın). |
| `resources_ts_out` | string | null | `"frontend/src/generated_resources.ts"` | Otomatik üretilen `Resources` sabitleri (TS). null: üretme. |

## `backend`

Python arka planı.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `entry` | string | `"backend/main.py"` | Giriş dosyası (içinde `app = App()` ve `app.run()`). |
| `resources_py_out` | string | `"backend/generated_resources.py"` | Otomatik üretilen `Resources` sabitleri (Python). |

## `prism`

Prism (DevKit) varsayılanları. Yalnız `spectra dev --inspect` ile ve yalnız geliştirmede etkindir; derlemelerde dışlanır.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `profile` | string (`minimal` · `balanced` · `performance` · `deep`) | `"balanced"` | Hangi kategorilerin izleneceği: minimal (hata+yaşam döngüsü) · balanced (+ipc,vfs) · performance (+döngü gecikmesi, süreç metrikleri) · deep (hepsi). |

## `plugins`

UI + Python eklentileri.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `dir` | string | `"plugins"` | Eklenti dizini. |
| `enabled` | string | array | `"auto"` | 'auto' = hepsi, ya da etkin eklenti kimlikleri listesi. |
| `disabled` | string[] | `[]` | Devre dışı eklenti kimlikleri. |

## `resources`

Kaynak dizinleri (`res://`). Tek dizin nesnesi ya da mod/alias'lı liste.

| `resources` | object | object[] | `{"dir": "resources"}` | Kaynak dizinleri (`res://`). Tek dizin nesnesi ya da mod/alias'lı liste. |

Nesne alanları:

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `dir` | string | `"resources"` | Dizin. |

Liste öğesi alanları:

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `dir` | string | `"resources"` | Proje köküne göre dizin. |
| `mode` | string (`embedded` · `package` · `copy`) | `"embedded"` | embedded: ikiliye gömülür (RAM'den) · package: yanda tek .pak, tembel okunur (büyük medya) · copy: yanda gerçek dizin (kullanıcı düzenleyebilir). |
| `alias` | string | `null` | `res://<alias>/…` öneki. 'res' = kök (önek yok). Boşsa: embedded→res, diğerleri→dizin adı. |
| `target` | string (`app` · `user`) | `"app"` | Yalnız copy: 'app' = çalıştırılabilirin yanı · 'user' = ilk açılışta kullanıcı veri dizinine tohumlanır (kurulum dizini salt okunur olabilir; kullanıcının düzenlemeleri ezilmez). |
| `codegen` | boolean | `true` | false: bu dizin için `Resources.*` sabitleri üretilmez (binlerce medya dosyası için). |

## `build`

Derleme (`spectra build`).

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `compiler` | string (`nuitka` · `pyinstaller`) | `"nuitka"` | nuitka: C'ye çevirir (hızlı çalışır, derleme ağır/yavaş) · pyinstaller: paketler (derleme hızlı, düşük bellek). |
| `mode` | string (`standalone` · `onefile`) | `"standalone"` | standalone: klasör · onefile: tek dosya (açılışta geçici dizine açar). |
| `embed` | string (`module` · `append`) | `"module"` | Gömülü kaynakların taşınma biçimi. module: Base64 Python modülü (her yerde güvenli) · append: ham zip ikilinin sonuna (Base64 yok; yalnız Nuitka standalone). |
| `output` | string | `"dist-app"` | Çıktı dizini. |
| `hooks` | string | `"build.py"` | before_build(ctx)/after_build(ctx) kancalarının dosyası. |
| `extra_args` | string[] | `[]` | Seçili derleyiciye ham bayraklar. Yanlış derleyiciye ait bayrak (ör. PyInstaller'da --low-memory) çökertmek yerine uyarıyla atlanır; derleyiciye özel bayraklar için nuitka_flags / pyinstaller_flags kullanın. Değerli bayraklarda `--bayrak=değer` biçimini yazın. |
| `nuitka_flags` | string[] | `[]` | YALNIZ Nuitka'ya giden bayraklar (ör. --low-memory, --jobs=2). |
| `pyinstaller_flags` | string[] | `[]` | YALNIZ PyInstaller'a giden bayraklar (ör. --collect-all=paket). |
| `include_modules` | string[] | `[]` | Derlemeye ZORLA eklenecek modüller (dinamik import edilenler). Bayrak yerine ima modülüyle (`_fw_hidden.py`: normal import) eklenir; böylece Nuitka/PyInstaller bunları kendi import analiziyle izler (alt modüller dahil: `xml.etree.ElementTree`). |
| `exclude_modules` | string[] | `[]` | Derlemeden dışlanacak modüller (ör. 'yt_dlp'). Nuitka: --nofollow-import-to · PyInstaller: --exclude-module. |
| `jobs` | string | integer | `"auto"` | Nuitka paralel iş sayısı. auto: boş belleğe göre (iş başına ~3 GiB). |
| `lto` | string (`auto` · `yes` · `no`) | `"auto"` | Nuitka bağlantı zamanı optimizasyonu. auto: bellek < 16 GiB ise kapatır (LTO çok bellek yer). |
| `low_memory` | string | boolean | `"auto"` | Nuitka --low-memory. auto: boş bellek < 8 GiB ise açar. |
| `upx` | boolean | `false` | Nuitka çıktısını UPX ile sıkıştırır (yalnız compiler: nuitka, upx PATH'te olmalı). VARSAYILAN KAPALI: bazı antivirüs yazılımları UPX ile sıkıştırılmış ikilileri yanlış pozitif olarak işaretler ve bazı Nuitka+UPX kombinasyonlarında ikili sessizce çalışmayabilir — açmadan önce hedef ortamda test edin. Kapalıyken de çıktı boyutu derleme sonunda bildirilir. |
| `signing` | object | `"—"` | Kod imzalama. Yalnız o platformun bölümü, o platformda derlerken okunur; boşsa imzalama atlanır (hata vermez). Linux'ta işletim sistemi düzeyinde ikili imzalama kavramı yoktur — gerekiyorsa (ör. GPG) `after_build(ctx)` kancasından yapın. |

## `packages`

Harici (derlenmeyen, güncellenebilir) Python paketleri.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `external` | string | object[] | `[]` | Derlemeye KATILMAYAN, yanda zip olarak taşınan saf-Python paketler (ör. yt-dlp). Çalışma anında sys.path'e eklenir ve `app.packages.update()` ile yeniden derlemeden güncellenir. |
| `user_dir` | boolean | `true` | Kullanıcı veri dizinindeki `pylibs/` (güncellemelerin indiği yer) öncelikli aranır. |

`external` öğesi nesne olursa:

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `name` | string | `null` | PyPI adı (ör. 'yt-dlp'). |
| `spec` | string | `null` | pip belirteci (ör. 'yt-dlp>=2025.1'). Boşsa name. |
| `module` | string | `null` | Import adı (ör. 'yt_dlp'). Boşsa name'den türetilir (- → _). |

## `modules`

Sistem modülleri (derleyiciden bağımsız, güncellenebilir).

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `allow_external` | boolean | `true` | Veri dizini / uygulama yanındaki `modules/<id>/` dizinlerinden daha yeni sürümleri yükle. Kapalıysa yalnız ikilideki yerleşik sürümler çalışır. |
| `external_dirs` | string[] | `[]` | Ek modül arama dizinleri. |
| `disabled` | string[] | `[]` | Yüklenmeyecek modül kimlikleri (ör. ['system']). |
| `verify` | string (`lock-only` · `strict` · `off`) | `"lock-only"` | Uygulama yanındaki (app) modüllerin bütünlük doğrulaması: lock-only (varsayılan), strict (kilit yoksa reddet), off (kapalı). |

## `system`

Sistem etkileşimi güvenlik ayarları.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `allow_open_executables` | boolean | `false` | `system.open_path` çalıştırılabilir/betik dosyalarını (exe, bat, sh, desktop…) açabilsin. |

## `tray`

Sistem tepsisi ve arka plana alma.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `enabled` | boolean | `false` | Tepsi simgesi göster. |
| `close_to_tray` | boolean | `false` | Pencereyi kapatmak uygulamayı kapatmaz, tepsiye gizler (tepsi kullanılabilirse). |
| `tooltip` | string | null | `null` | Simge ipucu (boşsa app.name). |
| `icon` | string | null | `null` | `res://…` simge yolu (boşsa resources içinde icon/logo/tray.png). |
| `menu` | array | null | `null` | Menü öğeleri (boşsa Show/Quit). |

Menü öğesi alanları:

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `id` | string | `null` | Olayda dönen kimlik. Yerleşik: 'show' (pencereyi göster), 'quit' (çık). |
| `label` | string | `null` | Görünen metin. |
| `enabled` | boolean | `true` | false: soluk, tıklanamaz. |
| `separator` | boolean | `false` | true: ayırıcı çizgi (id/label gerekmez). |

## `notifications`

Yerel bildirimler.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `enabled` | boolean | `true` | app.notify() ve Web Notification çalışsın. |
| `polyfill` | boolean | `true` | Standart `new Notification()` yerel bildirime yönlendirilsin. |
| `focus_on_click` | boolean | `true` | Bildirime tıklanınca pencere öne gelsin. |

## `security`

Güvenlik.

| Anahtar | Tür | Varsayılan | Açıklama |
|---|---|---|---|
| `csp` | string | null | `null` | Üretim sayfaları için Content-Security-Policy (boşsa yerleşik katı varsayılan). |
| `external_links` | string (`system_browser`) | `"system_browser"` | Harici bağlantılar sistem tarayıcısında açılır (şu an tek seçenek). |
| `allow_origins` | string[] | `[]` | Ana çerçevede gezinmeye izin verilen ek origin'ler. |

