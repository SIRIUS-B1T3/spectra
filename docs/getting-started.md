# Başlarken

## Gereksinimler
| | Linux | Windows | macOS |
|---|---|---|---|
| Çalışma zamanı | `libgtk-3` + `libwebkit2gtk-4.1` (veya 4.0) | WebView2 Runtime + `spectra fetch-loader` (WebView2Loader.dll) | yok (WKWebView sistemde) |
| Geliştirme | Python ≥ 3.10, Node.js | aynı | aynı |
| Derleme (Nuitka) | `patchelf`, `gcc`/`clang`, (önerilen) `ccache` | MSVC ya da Nuitka'nın indirdiği MinGW | Xcode Command Line Tools |

`spectra doctor` eksikleri kurulum komutlarıyla listeler. Çekirdeğin üçüncü parti Python bağımlılığı yoktur.

## Kurulum ve ilk proje
```bash
pip install -e .                 # spectra + `spectra` komutu
spectra new benim-uygulamam    # şablondan proje (+ IDE şeması)
cd benim-uygulamam
spectra dev                    # .venv + npm install + Vite + backend (kod değişince yeniden başlar)
```
`spectra dev` ilk çalışmada `.venv` oluşturur, `pyproject.toml` bağımlılıklarını kurar, ön yüzü Vite ile açar ve pencereyi başlatır.

## Proje yapısı
```
spectra.config.json   ayarlar (başvuru: docs/config.md)   · spectra.schema.json  IDE şeması (otomatik)
build.py                derleme kancaları                   · pyproject.toml          backend bağımlılıkları
backend/main.py         Python kodunuz (@app.bind)          · backend/generated_resources.py   [otomatik]
frontend/               Vite projesi (src/App.tsx)          · frontend/src/generated_api.d.ts  [otomatik tipler]
resources/              res:// ile erişilen dosyalar        · plugins/  UI+Python eklentileri
```

## İlk komutunuz
```python
# backend/main.py
from spectra import App
app = App()

@app.bind
def selamla(isim: str, coşkulu: bool = False) -> str:
    """Tip ipuçları doğrulanır: JS'ten yanlış tip gelirse fonksiyon HİÇ çağrılmaz."""
    return f"Merhaba {isim}" + ("!" if coşkulu else ".")

if __name__ == "__main__":
    raise SystemExit(app.run())
```
```ts
// frontend/src/App.tsx
import { invoke } from "@spectra/api";
const s = await invoke("selamla", { isim: "Ada" });   // tipler generated_api.d.ts'den gelir
```

## IDE'de otomatik tamamlama (config)
Şablondaki config `"$schema": "./spectra.schema.json"` içerir; VS Code, JetBrains, Kate/KDE (JSON dil sunucusu) alan açıklamalarını ve değer listelerini gösterir.
Mevcut bir projede: `spectra schema`. Tüm anahtarlar: [config.md](config.md). Yazım hatası yaparsanız `spectra dev/build` **uyarı basar** ("bilinmeyen anahtar … şunu mu demek istediniz?").

## Şablonlar
`spectra new <ad>` varsayılan olarak **hello** şablonunu üretir (tek komut çağıran en küçük uygulama; saf HTML/JS, Node gerekmez).
`spectra new --list` ile hepsi görülür; `-t` ile seçilir:

| Şablon | İçerik |
|---|---|
| `hello` (varsayılan) | Backend'e `hello` soran tek ekran; saf HTML/CSS/JS |
| `vanilla` | Boş, temiz saf HTML/CSS/JS iskeleti (8 dosya) |
| `react` / `vue` | Boş Vite + React (JSX) / Vue 3 iskeleti; Node gerekir |
| `example` | Tam özellikli örnek (tray, eklenti, SQLite, bildirim, `res://`, derleme kancası) — incelemek için |

Saf HTML şablonlarında `frontend.types_out` ve `resources_ts_out` `null`dır (TS dosyası üretilmez). Şablonlar pakete dahildir (`spectra/templates/`); ortak dosyalar `_base/` katmanından gelir.
