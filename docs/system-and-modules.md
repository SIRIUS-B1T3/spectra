# Sistem etkileşimi ve modüller

## `system` modülü
| RPC / Python | JS | Ne yapar |
|---|---|---|
| `system.pick_file / pick_files` | `system.pickFile/pickFiles` | Yerel dosya diyaloğu; **gerçek yolu** döner. `filters=[{"name","exts"}]`, `default` (başlangıç dizini/dosya). İptal: `None` / `[]` |
| `system.pick_folder / save_file` | `pickFolder / saveFile` | Klasör seç / kaydetme yolu seç |
| `system.open_url` | `openUrl` | Varsayılan tarayıcı. **Yalnız** `http`, `https`, `mailto` |
| `system.open_path / reveal` | `openPath / reveal` | Dosyayı varsayılan uygulamayla aç / dosya yöneticisinde göster |
| `system.paths` (`app.system.dirs()`) | `paths()` | `home temp desktop documents downloads music pictures videos app_data` |
| `system.clipboard_read / write` | `clipboard.read/write` | Metin panosu |
| `system.info` | `info()` | OS, mimari, masaüstü, oturum, yerel ayar |

Altyapı (ek GUI kütüphanesi yok): Windows → PowerShell/WinForms · macOS → `osascript` · Linux → `kdialog` (KDE'de öncelikli) / `zenity` / `tkinter`. Pano: Windows PowerShell · macOS `pbcopy/pbpaste` · Linux `wl-clipboard` (Wayland) veya `xclip`/`xsel` (X11); araç yoksa hata mesajı kurulum önerir.

**Güvenlik varsayılanları:** çalıştırılabilir/betik uzantıları (`.exe .bat .cmd .ps1 .sh .py .jar .desktop .app .msi .lnk …`) `open_path` ile açılmaz (`system.allow_open_executables: true` ile açılır); AppleScript/PowerShell dizeleri kaçırılır (başlık/yol enjeksiyonu yok); RPC parametreleri tip doğrulamalıdır (yanlış filtre → `-32602`, diyalog hiç açılmaz).

## Modüller: derleyiciden bağımsız, güncellenebilir
Yetenekler ikiliye **sabit gömülmez**. Her modül `module.json` + Python kaynağıdır; ikilide yerleşik bir sürüm bulunur, ama aynı kimlikli **daha yüksek sürümlü** bir dizin varsa o yüklenir — yeniden derleme/paketleme gerekmez:

| Öncelik | Konum |
|---|---|
| 1 | `<kullanıcı veri dizini>/modules/<id>/` (güncelleme kanalınız buraya yazabilir) |
| 2 | `<proje>/modules/<id>/` (yalnız dev) · 3. `modules.external_dirs` · 4. `<uygulama>/modules/<id>/` |
| son | ikilideki yerleşik sürüm |

- Sürüm eşitliğinde yukarıdaki sıra kazanır. **Dış modül yüklenirken hata verirse sıradaki aday (sonunda yerleşik) denenir** — bozuk bir güncelleme uygulamayı bozmaz; hata günlükte ve `app.modules.errors`’ta görünür.
- `module.json`: `{"id": "system", "version": "1.2.0", "entry": "__init__.py", "spectra_min": "0.1.0"}`. `entry` bir paket ise göreli import (`from . import dialogs`) çalışır.
- Yetki: dış modül, uygulamayla aynı yetkide Python çalıştırır. Kapatmak için `"modules": {"allow_external": false}`; tek modülü kapatmak için `"disabled": ["system"]`.

### Kendi modülünüzü yazma
```
<veri-dizini>/modules/medya/
  module.json      {"id": "medya", "version": "1.0.0"}
  __init__.py
```
```python
# __init__.py
def kare_say(yol: str) -> int: ...
def register(api):                 # api: app, id, version, bind(), on(), emit(), log()
    api.bind(kare_say)             # RPC adı: "medya.kare_say"  (JS: invoke("medya.kare_say", {yol}))
```
Python'dan: `app.modules.get("medya").kare_say(...)`. Yüklü modüller: `app.modules.describe()` ya da JS `modules()`.

### Güncelleme akışı (örnek)
Uygulamanız yeni modül sürümünü kendi kanalından indirip `<veri dizini>/modules/system/` altına açar → bir sonraki açılışta yüklenir. Python paketleri için aynısı hazır: [building.md → harici paketler](building.md#harici-paketler-yt-dlp-gibi-büyük-kütüphaneler).

## Eklenti mi, modül mü?
| | Modül | Eklenti |
|---|---|---|
| Amaç | sistem/yetenek (Python, UI yok) | UI parçası + Python |
| Komut adı | `<id>.<ad>` | `plugin:<id>:<ad>` |
| Konum | `modules/<id>/` | `plugins/<id>/` (ikiliye gömülür) |
| Güncelleme | dış dizinle, yeniden derlemesiz | yeniden derleme |
