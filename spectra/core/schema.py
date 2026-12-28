"""spectra.config.json için TEK doğruluk kaynağı (JSON Schema draft-07).

Bu şemadan üretilenler: (1) varsayılan değerler, (2) IDE otomatik tamamlama/hover için `spectra.schema.json`,
(3) bilinmeyen/yanlış tipli anahtar uyarıları, (4) `docs/config.md` başvuru belgesi. Yeni bir ayar eklerken YALNIZ burayı düzenleyin.
"""
from __future__ import annotations

import copy
import difflib
import json
from dataclasses import dataclass
from typing import Any, Optional

DRAFT = "http://json-schema.org/draft-07/schema#"


def S(type_: Any, default: Any, desc: str, **kw: Any) -> dict:
    d: dict[str, Any] = {"type": type_, "description": desc, "default": default}
    d.update(kw)
    return d


def O(desc: str, props: dict, extra: Any = False, **kw: Any) -> dict:
    d: dict[str, Any] = {"type": "object", "description": desc, "properties": props, "additionalProperties": extra}
    d.update(kw)
    return d


STR_LIST = {"type": "array", "items": {"type": "string"}}

_RES_ENTRY = O("Tek kaynak dizini.", {
    "dir": S("string", "resources", "Proje köküne göre dizin."),
    "mode": S("string", "embedded", "embedded: ikiliye gömülür (RAM'den) · package: yanda tek .pak, tembel okunur (büyük medya) · "
              "copy: yanda gerçek dizin (kullanıcı düzenleyebilir).", enum=["embedded", "package", "copy"]),
    "alias": S("string", None, "`res://<alias>/…` öneki. 'res' = kök (önek yok). Boşsa: embedded→res, diğerleri→dizin adı.", pattern="^[A-Za-z0-9_-]+$"),
    "target": S("string", "app", "Yalnız copy: 'app' = çalıştırılabilirin yanı · 'user' = ilk açılışta kullanıcı veri dizinine tohumlanır "
                "(kurulum dizini salt okunur olabilir; kullanıcının düzenlemeleri ezilmez).", enum=["app", "user"]),
    "codegen": S("boolean", True, "false: bu dizin için `Resources.*` sabitleri üretilmez (binlerce medya dosyası için)."),
})

_MENU_ITEM = O("Tepsi menü öğesi.", {
    "id": S("string", None, "Olayda dönen kimlik. Yerleşik: 'show' (pencereyi göster), 'quit' (çık)."),
    "label": S("string", None, "Görünen metin."),
    "enabled": S("boolean", True, "false: soluk, tıklanamaz."),
    "separator": S("boolean", False, "true: ayırıcı çizgi (id/label gerekmez)."),
})

_PKG_ENTRY = O("Harici (derlenmeyen) Python paketi.", {
    "name": S("string", None, "PyPI adı (ör. 'yt-dlp')."),
    "spec": S("string", None, "pip belirteci (ör. 'yt-dlp>=2025.1'). Boşsa name."),
    "module": S("string", None, "Import adı (ör. 'yt_dlp'). Boşsa name'den türetilir (- → _)."),
}, extra=False)

SCHEMA: dict[str, Any] = {
    "$schema": DRAFT,
    "title": "spectra.config.json",
    "description": "Spectra proje yapılandırması.",
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "$schema": {"type": "string", "description": "IDE şeması (otomatik tamamlama için): \"./spectra.schema.json\"."},
        "app": O("Uygulama kimliği.", {
            "id": S("string", "com.example.app", "Ters alan adı biçiminde kimlik. Veri dizini, tek-örnek kilidi ve bildirimlerde kullanılır."),
            "name": S("string", "App", "Görünen ad: pencere başlığı varsayılanı ve çıktı dosya adı (boşluksuz)."),
            "version": S("string", "0.1.0", "Sürüm: arşiv adı ve manifest için."),
            "company": S(["string", "null"], None, "Şirket/yayıncı adı. Windows ikilisinin sürüm bilgisine (CompanyName) yazılır; macOS Info.plist'e NSHumanReadableCopyright olarak yansır."),
            "copyright": S(["string", "null"], None, "Telif metni (ör. '© 2026 Acme Inc.'). Windows sürüm bilgisi ve macOS Info.plist'e yazılır."),
        }, extra=True),
        "window": O("Pencere.", {
            "title": S(["string", "null"], None, "Pencere başlığı. Boşsa app.name."),
            "width": S("integer", 1000, "Başlangıç genişliği (mantıksal piksel).", minimum=100),
            "height": S("integer", 700, "Başlangıç yüksekliği (mantıksal piksel).", minimum=100),
            "min_width": S("integer", 400, "En küçük genişlik.", minimum=0),
            "min_height": S("integer", 300, "En küçük yükseklik.", minimum=0),
            "resizable": S("boolean", True, "Kullanıcı yeniden boyutlandırabilir."),
            "decorations": S("boolean", True, "false: çerçevesiz pencere. HTML'de `data-py-drag-region` ile sürükleme, `data-py-resize` ile boyutlandırma."),
            "transparent": S("boolean", False, "Saydam (RGBA) pencere; yuvarlak köşe için. Yalnız Linux'ta uygulanır. Uygulama kendi zeminini boyamalıdır."),
            "center": S("boolean", True, "Açılışta ekranın ortasına yerleştir."),
            "devtools": S("boolean", True, "Geliştirmede web denetçisi (sağ tık → İncele)."),
            "devtools_in_prod": S("boolean", False, "Üretim paketinde de denetçiyi aç."),
            "icon": S(["string", "null"], None, "Pencere simgesi yolu (proje köküne göre; Windows .ico, Linux .png)."),
            "linux_backend": S("string", "auto", "GTK arka ucu. auto: çerçevesiz pencere + Wayland oturumunda XWayland (X11) seçilir.", enum=["auto", "x11", "wayland"]),
            "linux_gpu": S("string", "auto", "WebKitGTK render modu. native: dokunma · compat: DMABuf kapalı · software: kompozisyon da kapalı (CPU). "
                           "auto: NVIDIA sürücüsü + eski WebKitGTK ise software, diğer durumlarda native.", enum=["auto", "native", "compat", "software"]),
            "linux_transparent_clear": S("boolean", False, "Saydam pencerede her karede zemini temizle (yalnız kenar artefaktı görürseniz)."),
        }),
        "webview": O("WebView motoru yetenekleri ve izinleri (Linux WebKitGTK, Windows WebView2, macOS WKWebView).", {
            "webrtc": S("boolean", False, "WebRTC (RTCPeerConnection) desteği. Sesli/görüntülü görüşme için true yapın."),
            "media_stream": S("boolean", False, "Kamera, mikrofon ve ekran paylaşımı (getUserMedia / getDisplayMedia)."),
            "mediasource": S("boolean", True, "MediaSource Extensions (MSE) video/ses akışı desteği."),
            "webaudio": S("boolean", True, "Web Audio API desteği."),
            "webgl": S("boolean", True, "WebGL grafik desteği."),
            "autoplay": S("boolean", False, "true: kullanıcı tıklaması olmadan ses/video otomatik oynatılır (WebRTC gelen arama sesi için önerilir)."),
            "clipboard": S("boolean", True, "JavaScript pano erişimi (navigator.clipboard)."),
            "permissions": S("string", "auto", "WebView izin istekleri (kamera, mikrofon, ekran paylaşımı, bildirim, konum): "
                             "auto (webrtc/media_stream açıksa onayla) · allow (hepsini onayla) · deny (hepsini reddet).",
                             enum=["auto", "allow", "deny"]),
            "user_agent": S(["string", "null"], None, "Özel User-Agent dizesi (null = motor varsayılanı)."),
            "webkit_settings": O("Linux WebKitGTK için dinamik ayarlar: herhangi bir `webkit_settings_set_<ad>` fonksiyonunu "
                                 "driver kodu değiştirmeden çağırır (ör. {\"enable_smooth_scrolling\": true}).", {}, extra=True),
        }),
        "frontend": O("Ön yüz (Vite).", {
            "dir": S("string", "frontend", "Ön yüz dizini."),
            "dist": S("string", "dist", "Üretim çıktısı (frontend.dir'e göre)."),
            "dev_url": S(["string", "null"], None, "Hazır bir dev sunucu adresi (boşsa `spectra dev` Vite'ı kendisi başlatır)."),
            "dev_port": S(["integer", "null"], None, "Vite portu (boşsa serbest port)."),
            "install_command": {**STR_LIST, "description": "Bağımlılık kurulumu.", "default": ["npm", "install"]},
            "dev_command": {**STR_LIST, "description": "Dev sunucusu.", "default": ["npm", "run", "dev"]},
            "build_command": {**STR_LIST, "description": "Üretim derlemesi.", "default": ["npm", "run", "build"]},
            "types_out": S(["string", "null"], "frontend/src/generated_api.d.ts", "Otomatik üretilen RPC tip tanımları. null: üretme (saf HTML/JS şablonlarında dosya kirliliği olmasın)."),
            "resources_ts_out": S(["string", "null"], "frontend/src/generated_resources.ts", "Otomatik üretilen `Resources` sabitleri (TS). null: üretme."),
        }),
        "backend": O("Python arka planı.", {
            "entry": S("string", "backend/main.py", "Giriş dosyası (içinde `app = App()` ve `app.run()`)."),
            "resources_py_out": S("string", "backend/generated_resources.py", "Otomatik üretilen `Resources` sabitleri (Python)."),
        }),
        "prism": O("Prism (DevKit) varsayılanları. Yalnız `spectra dev --inspect` ile ve yalnız geliştirmede etkindir; derlemelerde dışlanır.", {
            "profile": S("string", "balanced", "Hangi kategorilerin izleneceği: minimal (hata+yaşam döngüsü) · balanced (+ipc,vfs) · performance (+döngü gecikmesi, süreç metrikleri) · deep (hepsi).",
                         enum=["minimal", "balanced", "performance", "deep"]),
        }),
        "plugins": O("UI + Python eklentileri.", {
            "dir": S("string", "plugins", "Eklenti dizini."),
            "enabled": S(["string", "array"], "auto", "'auto' = hepsi, ya da etkin eklenti kimlikleri listesi.", items={"type": "string"}),
            "disabled": {**STR_LIST, "description": "Devre dışı eklenti kimlikleri.", "default": []},
        }),
        "resources": {
            "description": "Kaynak dizinleri (`res://`). Tek dizin nesnesi ya da mod/alias'lı liste.",
            "default": {"dir": "resources"},
            "oneOf": [O("Tek gömülü dizin.", {"dir": S("string", "resources", "Dizin.")}),
                      {"type": "array", "items": _RES_ENTRY}],
        },
        "build": O("Derleme (`spectra build`).", {
            "compiler": S("string", "nuitka", "nuitka: C'ye çevirir (hızlı çalışır, derleme ağır/yavaş) · pyinstaller: paketler (derleme hızlı, düşük bellek).", enum=["nuitka", "pyinstaller"]),
            "mode": S("string", "standalone", "standalone: klasör · onefile: tek dosya (açılışta geçici dizine açar).", enum=["standalone", "onefile"]),
            "embed": S("string", "module", "Gömülü kaynakların taşınma biçimi. module: Base64 Python modülü (her yerde güvenli) · append: ham zip ikilinin sonuna "
                       "(Base64 yok; yalnız Nuitka standalone).", enum=["module", "append"]),
            "output": S("string", "dist-app", "Çıktı dizini."),
            "hooks": S("string", "build.py", "before_build(ctx)/after_build(ctx) kancalarının dosyası."),
            "extra_args": {**STR_LIST, "description": "Seçili derleyiciye ham bayraklar. Yanlış derleyiciye ait bayrak (ör. PyInstaller'da --low-memory) "
                           "çökertmek yerine uyarıyla atlanır; derleyiciye özel bayraklar için nuitka_flags / pyinstaller_flags kullanın. Değerli bayraklarda `--bayrak=değer` biçimini yazın.", "default": []},
            "nuitka_flags": {**STR_LIST, "description": "YALNIZ Nuitka'ya giden bayraklar (ör. --low-memory, --jobs=2).", "default": []},
            "pyinstaller_flags": {**STR_LIST, "description": "YALNIZ PyInstaller'a giden bayraklar (ör. --collect-all=paket).", "default": []},
            "include_modules": {**STR_LIST, "description": "Derlemeye ZORLA eklenecek modüller (dinamik import edilenler). Bayrak yerine ima modülüyle (`_fw_hidden.py`: normal import) eklenir; "
                                "böylece Nuitka/PyInstaller bunları kendi import analiziyle izler (alt modüller dahil: `xml.etree.ElementTree`).", "default": []},
            "exclude_modules": {**STR_LIST, "description": "Derlemeden dışlanacak modüller (ör. 'yt_dlp'). Nuitka: --nofollow-import-to · PyInstaller: --exclude-module.", "default": []},
            "jobs": S(["string", "integer"], "auto", "Nuitka paralel iş sayısı. auto: boş belleğe göre (iş başına ~3 GiB).", pattern="^auto$"),
            "lto": S("string", "auto", "Nuitka bağlantı zamanı optimizasyonu. auto: bellek < 16 GiB ise kapatır (LTO çok bellek yer).", enum=["auto", "yes", "no"]),
            "low_memory": S(["string", "boolean"], "auto", "Nuitka --low-memory. auto: boş bellek < 8 GiB ise açar.", pattern="^auto$"),
            "upx": S("boolean", False, "Nuitka çıktısını UPX ile sıkıştırır (yalnız compiler: nuitka, upx PATH'te olmalı). "
                     "VARSAYILAN KAPALI: bazı antivirüs yazılımları UPX ile sıkıştırılmış ikilileri yanlış pozitif olarak "
                     "işaretler ve bazı Nuitka+UPX kombinasyonlarında ikili sessizce çalışmayabilir — açmadan önce hedef "
                     "ortamda test edin. Kapalıyken de çıktı boyutu derleme sonunda bildirilir."),
            "signing": O("Kod imzalama. Yalnız o platformun bölümü, o platformda derlerken okunur; boşsa imzalama atlanır (hata vermez). "
                         "Linux'ta işletim sistemi düzeyinde ikili imzalama kavramı yoktur — gerekiyorsa (ör. GPG) `after_build(ctx)` kancasından yapın.", {
                "windows": O("signtool.exe (Windows SDK) ile imzalar; bulunamazsa uyarıyla atlanır.", {
                    "pfx": S(["string", "null"], None, "`.pfx`/`.p12` sertifika dosyasının yolu (proje köküne göre)."),
                    "pfx_password_env": S(["string", "null"], None, "Sertifika parolasının okunacağı ORTAM DEĞİŞKENİ adı (parola config'e asla yazılmaz)."),
                    "timestamp_url": S("string", "http://timestamp.digicert.com", "RFC 3161 zaman damgası sunucusu."),
                }),
                "macos": O("codesign ile imzalar; identity boşsa atlanır.", {
                    "identity": S(["string", "null"], None, "Anahtarlıktaki imzalama kimliği (ör. 'Developer ID Application: Ad (TAKIMID)')."),
                    "entitlements": S(["string", "null"], None, "`.entitlements` dosyasının yolu (proje köküne göre); boşsa verilmez."),
                }),
            }),
        }),
        "packages": O("Harici (derlenmeyen, güncellenebilir) Python paketleri.", {
            "external": {"type": "array", "description": "Derlemeye KATILMAYAN, yanda zip olarak taşınan saf-Python paketler (ör. yt-dlp). "
                         "Çalışma anında sys.path'e eklenir ve `app.packages.update()` ile yeniden derlemeden güncellenir.",
                         "default": [], "items": {"oneOf": [{"type": "string"}, _PKG_ENTRY]}},
            "user_dir": S("boolean", True, "Kullanıcı veri dizinindeki `pylibs/` (güncellemelerin indiği yer) öncelikli aranır."),
        }),
        "modules": O("Sistem modülleri (derleyiciden bağımsız, güncellenebilir).", {
            "allow_external": S("boolean", True, "Veri dizini / uygulama yanındaki `modules/<id>/` dizinlerinden daha yeni sürümleri yükle. "
                                "Kapalıysa yalnız ikilideki yerleşik sürümler çalışır."),
            "external_dirs": {**STR_LIST, "description": "Ek modül arama dizinleri.", "default": []},
            "disabled": {**STR_LIST, "description": "Yüklenmeyecek modül kimlikleri (ör. ['system']).", "default": []},
            "verify": S("string", "lock-only", "Uygulama yanındaki (app) modüllerin bütünlük doğrulaması: lock-only (varsayılan), strict (kilit yoksa reddet), off (kapalı).", enum=["lock-only", "strict", "off"]),
        }),
        "system": O("Sistem etkileşimi güvenlik ayarları.", {
            "allow_open_executables": S("boolean", False, "`system.open_path` çalıştırılabilir/betik dosyalarını (exe, bat, sh, desktop…) açabilsin."),
        }),
        "tray": O("Sistem tepsisi ve arka plana alma.", {
            "enabled": S("boolean", False, "Tepsi simgesi göster."),
            "close_to_tray": S("boolean", False, "Pencereyi kapatmak uygulamayı kapatmaz, tepsiye gizler (tepsi kullanılabilirse)."),
            "tooltip": S(["string", "null"], None, "Simge ipucu (boşsa app.name)."),
            "icon": S(["string", "null"], None, "`res://…` simge yolu (boşsa resources içinde icon/logo/tray.png)."),
            "menu": S(["array", "null"], None, "Menü öğeleri (boşsa Show/Quit).", items=_MENU_ITEM),
        }),
        "notifications": O("Yerel bildirimler.", {
            "enabled": S("boolean", True, "app.notify() ve Web Notification çalışsın."),
            "polyfill": S("boolean", True, "Standart `new Notification()` yerel bildirime yönlendirilsin."),
            "focus_on_click": S("boolean", True, "Bildirime tıklanınca pencere öne gelsin."),
        }),
        "security": O("Güvenlik.", {
            "csp": S(["string", "null"], None, "Üretim sayfaları için Content-Security-Policy (boşsa yerleşik katı varsayılan)."),
            "external_links": S("string", "system_browser", "Harici bağlantılar sistem tarayıcısında açılır (şu an tek seçenek).", enum=["system_browser"]),
            "allow_origins": {**STR_LIST, "description": "Ana çerçevede gezinmeye izin verilen ek origin'ler.", "default": []},
        }),
    },
}


# ----------------------------------------------------------------------------- varsayılanlar
def defaults_from(node: dict) -> Any:
    if node.get("type") == "object" and "properties" in node:
        return {k: defaults_from(v) for k, v in node["properties"].items() if k != "$schema"}
    return copy.deepcopy(node.get("default"))


# ----------------------------------------------------------------------------- doğrulama
@dataclass
class Issue:
    path: str
    kind: str                 # unknown | type | enum | range | pattern
    message: str
    hint: Optional[str] = None


_PYTYPES = {"string": (str,), "integer": (int,), "number": (int, float), "boolean": (bool,), "array": (list,), "object": (dict,), "null": (type(None),)}


def _is(value: Any, t: str) -> bool:
    if isinstance(value, bool) and t in ("integer", "number"): return False
    return isinstance(value, _PYTYPES[t])


def _tname(t: Any) -> str:
    return " | ".join(t) if isinstance(t, list) else str(t)


def validate(value: Any, schema: dict, path: str = "") -> list[Issue]:
    out: list[Issue] = []
    if "oneOf" in schema:
        errs = [validate(value, s, path) for s in schema["oneOf"]]
        if all(errs):
            out.append(Issue(path or "(kök)", "type", "geçerli biçimlerden hiçbirine uymuyor: " + "; ".join(e[0].message for e in errs if e)))
        return out
    t = schema.get("type")
    if t is not None:
        types = t if isinstance(t, list) else [t]
        if not any(_is(value, x) for x in types):
            return [Issue(path or "(kök)", "type", f"{_tname(t)} bekleniyor, {type(value).__name__} bulundu")]
    if "enum" in schema and value not in schema["enum"]:
        close = difflib.get_close_matches(str(value), [str(e) for e in schema["enum"]], n=1)
        out.append(Issue(path, "enum", f"geçersiz değer {value!r}; izin verilenler: {', '.join(map(str, schema['enum']))}", close[0] if close else None))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(Issue(path, "range", f"{value} < en az {schema['minimum']}"))
    if isinstance(value, str) and "pattern" in schema:
        import re
        if not re.search(schema["pattern"], value):
            out.append(Issue(path, "pattern", f"{value!r} biçime uymuyor ({schema['pattern']})"))
    if isinstance(value, dict) and "properties" in schema:
        props, extra = schema["properties"], schema.get("additionalProperties", False)
        for k, v in value.items():
            p = f"{path}.{k}" if path else k
            if k in props: out += validate(v, props[k], p)
            elif extra is True: continue
            elif isinstance(extra, dict): out += validate(v, extra, p)
            else:
                close = difflib.get_close_matches(k, list(props), n=1, cutoff=0.6)
                pre = f"{path}." if path else ""
                out.append(Issue(p, "unknown", "bilinmeyen anahtar (YOK SAYILIR)", f"{pre}{close[0]}" if close else None))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value): out += validate(v, schema["items"], f"{path}[{i}]")
    return out


def format_issue(i: Issue, tag: str = "config") -> str:
    s = f"[{tag}] ⚠ spectra.config.json: '{i.path}': {i.message}"
    return s + (f" — şunu mu demek istediniz: '{i.hint}'?" if i.hint else "")


# ----------------------------------------------------------------------------- çıktılar
def schema_json() -> str:
    return json.dumps(SCHEMA, indent=2, ensure_ascii=False) + "\n"


def write_schema(root, only_if_present: bool = False) -> bool:
    """`<proje>/spectra.schema.json` yazar (içerik değiştiyse). only_if_present: dosya yoksa oluşturma (dev/build'de sessiz yenileme)."""
    from pathlib import Path
    p = Path(root) / "spectra.schema.json"
    if only_if_present and not p.exists(): return False
    text = schema_json()
    if p.exists() and p.read_text(encoding="utf-8") == text: return False
    p.write_text(text, encoding="utf-8"); return True


def _typestr(n: dict) -> str:
    if "oneOf" in n: return " | ".join(_typestr(x) for x in n["oneOf"])
    t = _tname(n.get("type", "any"))
    if t == "array" and isinstance(n.get("items"), dict):
        it = n["items"]
        t = f"{_typestr(it)}[]" if it.get("type") not in (None, "object") or "oneOf" in it else "object[]"
    if "enum" in n: t += " (" + " · ".join(f"`{e}`" for e in n["enum"]) + ")"
    return t


def config_markdown() -> str:
    """`docs/config.md` — şemadan üretilir; elle düzenlemeyin."""
    L = ["# spectra.config.json başvurusu", "",
         "> Bu sayfa `spectra/core/schema.py`'den **otomatik üretilir**. IDE'de otomatik tamamlama için projenizde `spectra schema` çalıştırın ve",
         "> config'in başına `\"$schema\": \"./spectra.schema.json\"` ekleyin (şablonda hazır).", ""]

    def row(name: str, n: dict) -> str:
        d = n.get("default", "—")
        ds = "—" if d is None and "default" not in n else f"`{json.dumps(d, ensure_ascii=False)}`"
        return f"| `{name}` | {_typestr(n)} | {ds} | {n.get('description', '')} |"

    for sec, node in SCHEMA["properties"].items():
        if sec == "$schema": continue
        L += [f"## `{sec}`", "", node.get("description", ""), ""]
        if "properties" in node:
            L += ["| Anahtar | Tür | Varsayılan | Açıklama |", "|---|---|---|---|"]
            L += [row(k, v) for k, v in node["properties"].items()]
            L.append("")
        else:
            L += [row(sec, node), ""]
            for alt in node.get("oneOf", []):
                it = alt.get("items") if alt.get("type") == "array" else alt
                if it and "properties" in it:
                    L += ["Liste öğesi alanları:" if alt.get("type") == "array" else "Nesne alanları:", "", "| Anahtar | Tür | Varsayılan | Açıklama |", "|---|---|---|---|"]
                    L += [row(k, v) for k, v in it["properties"].items()] + [""]
        if sec == "tray":
            L += ["Menü öğesi alanları:", "", "| Anahtar | Tür | Varsayılan | Açıklama |", "|---|---|---|---|"]
            L += [row(k, v) for k, v in _MENU_ITEM["properties"].items()] + [""]
        if sec == "packages":
            L += ["`external` öğesi nesne olursa:", "", "| Anahtar | Tür | Varsayılan | Açıklama |", "|---|---|---|---|"]
            L += [row(k, v) for k, v in _PKG_ENTRY["properties"].items()] + [""]
    return "\n".join(L) + "\n"
