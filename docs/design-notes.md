# Tasarım notları ve spec'ten sapmalar

> Eski kapsamlı README; ayrıntılı tasarım kararları, doğrulama durumu ve ölçümler. Kullanım için diğer belgelere bakın.

Python arka plan + JS/TS ön yüz, **Chromium gömmeyen** (OS'in native webview'ı), asenkron, ctypes tabanlı, çekirdekte **sıfır üçüncü parti bağımlılık**.

```
pip install -e .            # spectra + `spectra` CLI
spectra new myapp && cd myapp
spectra dev               # venv + npm + Vite + hot-reload (Python değişince backend yeniden başlar)
spectra build             # frontend build → VFS blob → Nuitka (veya PyInstaller)
spectra doctor            # ortam denetimi · spectra typegen · spectra fetch-loader (Windows)
```

## Doğrulama durumu (dürüst tablo)

| Parça | Durum |
|---|---|
| Router (JSON-RPC 2.0, JIT doğrulama), VFS, typegen, resource codegen, plugin motoru, App, CLI (env/dev/build) | ✅ otomatik testli (`python -m unittest tests.test_core`) |
| **Linux sürücüsü** (GTK3 + WebKit2GTK 4.1/4.0) | ✅ Xvfb altında uçtan uca testli (RPC, res://, eklenti, olaylar, frameless, üretim blob'u, ekran görüntüsü) |
| **Bildirim + tepsi + arka plana alma** (Linux: D-Bus/dunst ile gerçek bildirim, tıklama sinyali, appindicator tepsisi) | ✅ Linux'ta testli · ⚠️ Windows (Shell_NotifyIcon) ve macOS (NSStatusItem/osascript) yazıldı, **çalıştırılmadı** |
| `spectra dev` (Vite + hot-reload + temiz kapanış) | ✅ test edildi |
| Windows sürücüsü (Win32 + WebView2 COM) | ⚠️ yazıldı, sözdizimi doğrulandı, **Windows'ta henüz çalıştırılmadı** |
| macOS sürücüsü (Cocoa/WKWebView, objc runtime) | ⚠️ **deneysel**, çalıştırılmadı; navigasyon politikası eksik |
| Nuitka/PyInstaller adımı | ⚠️ komutlar yazıldı; `--blob-only` aşamasına kadar test edildi |

## Spec'ten bilinçli sapmalar / eklemeler (önem sırasıyla)

1. **Güvenlik (spec'te yoktu):** her IPC mesajı oturum token'ı taşır (iframe/harici sayfa köprüyü kullanamaz); ana çerçevede izinsiz navigasyon engellenir ve sistem tarayıcısına yönlendirilir; VFS path-traversal reddi; üretimde CSP; context-menu üretimde kapalı.
2. **Windows'ta `https://app.localhost` / `https://res.localhost`:** özel şemalar WebView2'de güvenilir değil. Sanal host'lar `WebResourceRequested` ile yakalanır; `res://` yazımı bridge tarafından otomatik yeniden yazılır (`<img src>`, `fetch`, XHR, `setAttribute`).
3. **`WebView2Loader.dll` sistemde yoktur** (SDK ile gelir): `spectra fetch-loader` NuGet'ten indirir. LoadLibrary için diskte bulunması gereken tek dosya budur.
4. **Gömme biçimi:** VFS zip blob'u, derleyicinin `_fw_embedded.py` modülüne base64 olarak yazılır → binary'nin parçası olur, çalışma anında diske çıkmaz. (Çok büyük varlıklar için sidecar seçeneği yol haritasında.)
5. **`generated_resources.ts`** (spec: `.d.ts`): `Resources.LOGO_PNG` bir *değer* olduğu için `as const` nesne üretilir; tipler ondan türer. Çakışmada üst dizin öne eklenir (`ICONS_LOGO_PNG`).
6. **Hot-reload bağımlılıksız:** watchdog yerine stdlib polling izleyici.
7. **Başlatma sırası:** `on_bootstrap` → plugin yükleme → typegen → pencere. `ctx.single_instance()` (localhost soket kilidi, çökmede otomatik serbest) ve `ctx.abort()` eklendi.
8. **Dev DX ek:** JS `console.*` dev'de terminale akar (Linux), `res://` bulunamazsa "bunu mu demek istediniz?" ile kırmızı modal, `window.onerror`/unhandledrejection modalı, statik frontend için otomatik yenileme.
9. **Eklenti sınırı:** namespace izolasyonu çakışmayı ve API yüzeyini sınırlar; aynı süreçte çalıştığı için **güvenlik sandbox'ı değildir** (`permissions` bildirimseldir).
10. **Dev'de `res://`/`app://` HTTP köprüsü:** sayfa Vite'tan (`http://127.0.0.1`) geldiğinde özel şemalar WebKit'in origin kurallarına bağlı kalmasın diye VFS, rastgele token'lı yerel bir HTTP sunucusundan da servis edilir ve bridge `res://x` → `http://127.0.0.1:<port>/<token>/res/x` yeniden yazımını yapar (`<img>`, `fetch`, XHR, `setAttribute`, `.src`, `style=""`, `<style>`). `FW_DEV_RES=scheme` eski davranışı geri getirir. Sınırlar: Vite'ın işlediği `.css` dosyalarındaki `url(res://…)` ve doğrudan yazılmış `import("app://…")` yeniden yazılamaz → `resUrl()` / `spectra.plugins` içindeki `ui_url` kullanın.
11. **Linux dekorasyon sertleştirmesi:** `decorations:false` artık `realize`, `map-event` ve `show_all` sonrasında tekrar uygulanır ve `gdk_window_set_decorations` ile `_MOTIF_WM_HINTS` doğrudan yazılır. Teşhis için `spectra doctor` oturum türü, masaüstü ve WebKitGTK sürümünü basar.
12. **Linux arka ucu ve şeffaflık:** `decorations:false` + Wayland oturumu + XWayland varsa GTK3 otomatik olarak X11 arka ucunu seçer (GTK3'ün Wayland'de başlık çubuğunu kapatması KWin/GNOME'da güvenilir değil). `window.linux_backend: "wayland"` veya `GDK_BACKEND` ile geçersiz kılınır. Bedeli: XWayland'de kesirli ölçeklemede hafif bulanıklık olabilir. `window.transparent: true` RGBA pencere açar (kompozitör varsa; yoksa sessizce kapanır) ve `<html data-fw-transparent>` / `data-fw-maximized` CSS kancalarını verir → yuvarlak köşe (şablonda hazır). Şimdilik yalnızca Linux.
13. **Şablon doğrudan çalıştırılabilir:** `frontend/package.json`'daki `__FW_JS_SDK__` yer tutucusunu `spectra dev/build` kendisi doldurur ve gerekirse `npm install` yapar.
14. **`window.close()` davranışı:** `close_to_tray` açıkken gizler; `app.quit()` gerçekten çıkar. Kapanışta `on_shutdown` kancaları artık her çıkış yolunda (window.close / app.quit / OS kapatması) tam bir kez çalışır.
15. **Kaynak modları — rapordan farklar:** `alias`, ayrı bir URL şeması değil `res://` altında **önek**tir (`res://bundle/x.mp4`): üç platform sürücüsünde şema kaydı, CSP, CORS ve Windows sanal host'u değişmez. `copy` "ikilinin yanına" tek başına bırakılmaz (Program Files/AppImage salt okunur) → `target:"user"` seçeneği eklendi. `append` onefile/macOS'ta devre dışı. Medya akışında `fetch` ile `Range` doğrulandı; `<video>` kodek oynatımı bu ortamda doğrulanamadı.
16. **Linux GPU/render (`window.linux_gpu`):** `native` · `compat` (DMABuf kapalı: "Failed to create GBM buffer" için) · `software` (ek olarak hızlandırmalı kompozisyon kapalı: **yalnız değişen bölgelerin çizilip sabit alanların boş kaldığı** kısmi-çizim hatası için). `auto` (varsayılan): NVIDIA özel sürücüsü yüklüyse `software`, değilse `native`. Donanım hızlandırma isteyen NVIDIA kullanıcıları `"linux_gpu": "compat"` seçebilir (kısmi çizim görürse `software`'e dönün). Öncelik: ortam değişkenleri (`WEBKIT_DISABLE_DMABUF_RENDERER`…) > `FW_LINUX_GPU` > config. `spectra dev` etkin ayarları tek satırda basar: `linux render: backend=… gpu=… transparent=… clear=…`. Not: libwebkit yüklendikten sonra, web görünümü oluşmadan önce atanan değişken web sürecine ulaşır (ölçüldü).
17. **Saydam pencere (`window.transparent`):** RGBA görsel + saydam WebView; uygulama kendi zeminini boyamalıdır (aksi halde masaüstü görünür). Kenar/köşe artefaktı görürseniz `"linux_transparent_clear": true` (veya `FW_LINUX_DRAW_CLEAR=1`) her karede pencere zeminini şeffaf temizler — **varsayılan KAPALI**: hızlandırmalı yollarda WebKit sabit bölgeleri yeniden çizmeyebileceğinden riskli bir seçenek. Sorun giderme sırası: `FW_LINUX_GPU=software` → `"transparent": false` → `linux_transparent_clear` kapalı olsun.
18. **Temiz kapanış:** Linux'ta SIGINT/SIGTERM GLib ana döngüsünde yakalanır → pencere yok edilir, `on_shutdown` kancaları çalışır. D-Bus'a yalnız tepsi/bildirim kullanılınca (tembel) bağlanılır ve `dbus-launch` ile otomatik daemon başlatılmaz.
19. **Derleme hattı:** `spectra build` başlamadan önce sistem bağımlılıklarını (patchelf, gcc/clang, Xcode CLT; ccache için uyarı) tek seferde ve dağıtıma uygun kurulum komutuyla bildirir (`--skip-preflight`). Nuitka çıktısı `dist-app/__fw_entry__.dist/` yerine `dist-app/<Ad>/<Ad>` olur. `--archive` → `<ad>-<sürüm>-<platform>-<mimari>.tar.gz|zip` (imza/after_build'den sonra). `--target` yalnız bu makinenin platformunu kabul eder: **Nuitka/PyInstaller çapraz derleme yapmaz**; başka platform için `spectra ci github` platform matrisli (ubuntu-22.04 · windows · macos, ccache önbellekli) iş akışı üretir.
20. **GTK4/WebKitGTK 6.0** yol haritasında (API farklı); bugün GTK3 hedeflendi.

## Kaynak modları: `embedded` · `package` · `copy`

```json
"resources": [
  { "dir": "resources/core",     "mode": "embedded", "alias": "res" },                 // UI/ikon/font → RAM'den  res://logo.png
  { "dir": "resources/app_data", "mode": "copy",    "alias": "data" },                // açık dosya, düzenlenebilir  res://data/theme.json
  { "dir": "resources/media",    "mode": "package", "alias": "bundle", "codegen": false }, // tek .pak, tembel  res://bundle/intro.mp4
  { "dir": "resources/user_cfg", "mode": "copy",    "alias": "cfg", "target": "user" }  // ilk açılışta kullanıcı dizinine tohumlanır
]
```
Eski tek-dizin biçimi (`"resources": {"dir": "resources"}`) aynen çalışır. Geliştirmede üç mod da canlı dizin olarak servis edilir (davranış aynı).

| Mod | Üretimde nerede | RAM | Not |
|---|---|---|---|
| `embedded` | ikilinin içinde | açılışta yüklenir | küçük/çekirdek UI için; >32 MiB ise derleme uyarır |
| `package` | yanda `<alias>.pak` (STORED zip) | **yalnız istenen bayt aralığı** diskten okunur | video/ses/model; `Range` yanıtları 8 MiB ile sınırlı; boyut uyuşmazlığında (`FW_VERIFY_PAK=1` ile sha256) bağlanmaz |
| `copy` | yanda gerçek dizin | — | `target:"user"` → kullanıcı dizinine yalnız eksik dosyalar kopyalanır, düzenlemeler asla ezilmez |

API: `app.read_resource(path)`, `app.open_resource(path)` (seek edilebilir akış; büyük dosyalar için), `app.resource_path(path)` (gerçek dosyaysa yol; ör. sqlite için `copy` kullanın).

**Gömme biçimi (`build.embed`):** `"module"` (varsayılan; Base64 modül, her yerde güvenli) · `"append"` (ham zip ikilinin SONUNA eklenir; Base64 yok, merkezi dizin dışında içerik belleğe girmez). 100 MiB'lık arşivde ölçüm: Base64 modül ~0,7 s (ilk derlemede ~10 s) ve ~360–690 MiB tepe RSS; eklenmiş zip ~1–140 ms (soğuk disk) ve ~12 MiB. `append` yalnız **standalone/onedir** (Linux, Windows) için; **onefile ve macOS'ta otomatik `module`'e düşer** (payload/imza bozulur). Windows imzalaması `after_build` kancasında, ekleme **sonrasında** yapılmalı.

## Bildirim, tepsi, arka plana alma

```python
app.notify("Başlık", "Gövde", tag="x", data={...}, urgency="normal", silent=False)   # her thread'den; aynı tag öncekinin yerini alır
@app.on("notification-click")      # {id, tag, data}; pencere otomatik öne gelir (notifications.focus_on_click)
@app.on("tray")                    # {event: "click"|"double-click"|"menu", id}; "show" ve "quit" id'leri yerleşik
app.tray.set_menu([{"id": "sync", "label": "Şimdi eşitle"}, {"separator": True}, {"id": "quit", "label": "Çıkış"}])
app.window.hide(); app.window.show(); app.quit()   # window.close() → close_to_tray açıksa gizler; gerçek çıkış için app.quit()
```
```json
"tray": { "enabled": true, "close_to_tray": true, "tooltip": "…", "icon": "res://icons/logo.png", "menu": [ … ] },
"notifications": { "enabled": true, "polyfill": true, "focus_on_click": true }
```
JS: `notify(title, {body, tag})`, `onNotificationClick`, `tray.setMenu/setTooltip/onEvent`, `appWindow.hide()/show()`, `quit()`, `capabilities()`. Standart **`new Notification()`** de yerel bildirime yönlendirilir (`polyfill`).

Güvenli varsayılan: tepsi **gerçekten kullanılabilir değilse** (GNOME'da uzantı yok, appindicator kütüphanesi yok…) `close_to_tray` kendiliğinden devre dışı kalır; pencere kapatma uygulamayı kapatır, kullanıcı kilitli kalmaz. UI'da "arka plana al" düğmesini `capabilities().tray` ile koşullandırın.

Platform notları: **Linux** — bildirim `org.freedesktop.Notifications`, tepsi `libayatana-appindicator3` (KDE hazır; GNOME'da AppIndicator uzantısı). AppIndicator ikonu diskten okur: tepsi ikonu çalışma anında `<veri-dizini>/tray/` altına tek küçük dosya olarak yazılır (OS gereği, VFS kuralının tek istisnası). **Windows** — balon/toast `Shell_NotifyIcon` ile (tepsi kapalıyken ilk bildirimde simge eklenir); ikon bellekten oluşturulur. **macOS** — bildirim `osascript` (tıklama olayı yok), tepsi `NSStatusItem`.

## Ön yüz

```ts
import { invoke, listen, emit, appWindow, resUrl, mountPlugins } from "@spectra/api";
await invoke("greet", { name: "Ada" });          // generated_api.d.ts ile tam tipli
```
HTML: `data-py-drag-region` (sürükle, çift tık = büyüt), `data-py-resize="se"` (veya otomatik 8 kenar), `data-py-no-drag`, `<div data-py-slot="sidebar">`.

## Backend

```python
app = App()
@app.bind
def greet(name: str, excited: bool = False) -> str: ...      # yanlış tip → fonksiyon çağrılmadan -32602
@app.on_bootstrap
def boot(ctx):                                                 # webview'dan önce
    if not ctx.single_instance(): ctx.abort()
app.emit("tick", {...}); app.window.maximize(); app.read_resource_text(Resources.SCHEMA_SQL)
```
Build kancaları: `build.py` → `before_build(ctx)` / `after_build(ctx)`, `ctx.add_virtual_asset("x.json", data)`.

## Bilinen sınırlar / sıradaki işler
Windows/macOS gerçek makinede doğrulama (tepsi + bildirim dahil) · bildirim eylem düğmeleri / yanıt alanı · başlangıçta gizli başlatma (`--hidden`) · macOS Dock simgesini gizleme · macOS navigasyon politikası · eklentilerin çok dosyalı Python modülleri (bugün tek `main.py`) · büyük varlıklar için akış/sidecar · `Python→JS` olaylarında "sticky" (geç abone) desteği · imzalama/installer (after_build kancasına bağlanabilir).
