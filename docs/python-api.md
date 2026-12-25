# Python API

```python
from spectra import App, RpcError, CallContext
app = App()
```

## Komutlar (JS → Python)
```python
@app.bind                               # JS: invoke("topla", {a: 1, b: 2})
def topla(a: int, b: int = 0) -> int: return a + b

@app.bind(name="dosya.oku")             # ad değiştirme
async def oku(yol: str, ctx: CallContext) -> str: ...   # async desteklenir; `ctx` (CallContext) enjekte edilir, JSON şemasında görünmez
```
- **Doğrulama:** `int, float, str, bool, list[T], dict[K,V], Optional/Union, Literal, Enum, dataclass, TypedDict, Path, datetime, bytes (base64), Pydantic v2` desteklenir. Hatalı girdide fonksiyon çağrılmadan JSON-RPC `-32602` döner (JS'te `SpectraError.code`).
- **Hata:** `raise RpcError("mesaj", code=1001, data={...})` aynen JS'e gider. Diğer istisnalar `-32000` (dev modunda traceback ile).
- Senkron fonksiyonlar iş parçacığı havuzunda, async olanlar Spectra'nın asyncio döngüsünde çalışır (`app.spawn(coro)` ile arka plan görevi).
- Tipler değişince `generated_api.d.ts` otomatik yeniden yazılır (`spectra typegen` ile elle).

## Olaylar
```python
app.emit("ilerleme", {"yuzde": 40})     # Python → JS (her thread'den; sayfa hazır olana kadar kuyruğa alınır)
@app.on("kaydet")                       # JS: emit("kaydet", {...})  → Python
def kaydet(payload): ...
```
Yerleşik olaylar: `ready`, `window-hidden`, `notification-click` `{id,tag,data}`, `tray` `{event,id}`, `second-instance` (argv).

## Yaşam döngüsü
```python
@app.on_bootstrap                       # pencere açılmadan ÖNCE (modüller yüklü: app.system kullanılabilir)
def boot(ctx):                          # ctx: app, config, root, mode, data_dir, state
    if not ctx.single_instance(): ctx.abort("zaten açık")   # ikinci açılış birinciye 'second-instance' yollar
@app.on_shutdown                        # her çıkış yolunda tam bir kez
def bye(): ...
app.quit()                              # gerçekten çık (close_to_tray'i atlar)
```
`app.mode` ("dev"/"prod"), `app.dev`, `app.root`, `app.data_dir` (kullanıcıya özel yazılabilir dizin), `app.config`, `app.log(...)`.

## Pencere
`app.window`: `minimize() maximize() unmaximize() toggle_maximize() fullscreen(on) close() show() hide() focus() set_title(t) set_size(w,h) is_maximized`.
`close()` — `tray.close_to_tray` açıksa pencereyi gizler.

## Kaynaklar (`res://`)
```python
app.read_resource_text("res://db/schema.sql")   # gömülü/paketli/copy fark etmez
with app.open_resource("res://bundle/intro.mp4") as f: ...   # seek edilebilir; paketli dosya belleğe alınmaz
app.resource_path("res://data/ayar.json")       # gerçek dosyaysa Path, gömülüyse None (sqlite için copy modu kullanın)
```
Otomatik sabitler: `from generated_resources import Resources; Resources.LOGO_PNG`. Modlar: [building.md](building.md#kaynak-modları).

## Bildirim ve tepsi
```python
app.notify("Başlık", "Gövde", tag="x", data={...}, urgency="normal", silent=False)   # aynı tag öncekinin yerini alır
app.tray.set_menu([{"id": "esitle", "label": "Eşitle"}, {"separator": True}, {"id": "quit", "label": "Çıkış"}])
app.tray.set_tooltip("Durum")
```
Tepsi kullanılamıyorsa (`app.tray.available == False`) `close_to_tray` kendiliğinden devre dışı kalır.

## Sistem etkileşimi — `app.system`
```python
path  = app.system.pick_file(title="Video seç", filters=[{"name": "Video", "exts": ["mp4", "mkv"]}])   # gerçek yol | None
paths = app.system.pick_files(...);  folder = app.system.pick_folder(); out = app.system.save_file(default="rapor.txt")
app.system.open_url("https://…");  app.system.open_path(p);  app.system.reveal(p)
app.system.dirs()["downloads"];    app.system.clipboard_write("metin");  app.system.info()
```
Ayrıntı ve güvenlik: [system-and-modules.md](system-and-modules.md).

## Harici paketler — `app.packages`
```python
app.packages.list(); app.packages.check("yt-dlp"); app.packages.update("yt-dlp")   # yeniden derlemeden güncelleme
```
Yalnız `packages.external` içinde bildirilen paketler. [building.md](building.md#harici-paketler-yt-dlp-gibi-büyük-kütüphaneler).
