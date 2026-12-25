# JavaScript API (`@spectra/api`)

```ts
import { invoke, listen, emit, appWindow, system, notify, tray, packages, resUrl, mountPlugins } from "@spectra/api";
```

## Python ile iletişim
| | |
|---|---|
| `invoke("komut", {arg})` | Python `@app.bind` fonksiyonunu çağırır; Promise döner. Adlar/parametreler `generated_api.d.ts`'den tiplenir. `{timeout: ms}` seçeneği. Hata: `SpectraError` (`.code`, `.data`). |
| `listen("olay", cb)` → `unlisten` · `once` | Python `app.emit` olayları. |
| `emit("olay", payload)` | JS → Python (`@app.on("olay")`). |

> Python → JS olayları sayfa `load` olmadan önce kuyruğa alınır; `listen` kayıtlarınızı sayfa açılışında yapın.

## Pencere
`appWindow.minimize() maximize() unmaximize() toggleMaximize() close() hide() show() focus() fullscreen(on) setTitle(t) setSize(w,h) isMaximized()`
Çerçevesiz pencere (`window.decorations:false`) için HTML: `data-py-drag-region` (sürükle; çift tık = büyüt), `data-py-no-drag`, `data-py-resize="n|s|e|w|ne|nw|se|sw"` (yoksa 8 kenar tutamacı otomatik eklenir). Saydam pencerede `<html data-fw-transparent>` ve `data-fw-maximized` CSS kancaları vardır.

## Sistem (`system`) — yerel diyaloglar ve gerçek dosya yolu
```ts
const yol = await system.pickFile({ title: "Video seç", filters: [{ name: "Video", exts: ["mp4","mkv"] }] });   // string | null
const yollar = await system.pickFiles();   const klasor = await system.pickFolder();   const hedef = await system.saveFile({ default: "rapor.txt" });
await system.openUrl("https://…");  await system.openPath(yol);  await system.reveal(yol);
const { downloads } = await system.paths();   await system.clipboard.write("metin");   await system.info();
```
Tarayıcının `<input type="file">`'ı yol vermez; bu diyaloglar verir.

## Bildirim, tepsi, arka plan
`notify(title, {body, tag, data, urgency, silent})` · `onNotificationClick(cb)` · standart `new Notification()` de yerel bildirime yönlenir · `tray.setMenu([...])`, `tray.setTooltip()`, `tray.onEvent(cb)` · `appWindow.hide()` + `capabilities()` (`tray` yoksa gizleme düğmesi göstermeyin) · `quit()` · `onWindowHidden(cb)`.

## Kaynaklar
`resUrl(Resources.LOGO_PNG)` → `<img src>` için platforma uygun URL · `fetchRes / readResText / readResJson / readResBytes`. `res://` URL'leri doğrudan `<img src="res://…">` ve `fetch("res://…")` ile de kullanılabilir (Windows'ta otomatik yeniden yazılır). Vite'ın işlediği CSS içindeki `url(res://…)` yeniden yazılamaz → `resUrl()` kullanın. `fetch` ile `Range` desteklenir (büyük medya).

## Eklentiler
`mountPlugins()` → `<div data-py-slot="sidebar">` yuvalarına eklenti UI'larını dinamik ESM `import()` ile yükler. Eklenti: `plugins/<id>/plugin.json` + `main.py` (`register(api)`) + `index.js` (`export function mount(el, ctx)`).

## Harici paketler ve modüller
`packages.list() / check(name) / update(name, version?)` · `modules()` (yüklü modüller ve kaynakları).
