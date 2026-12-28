"""Sistem diline göre teknik CLI mesajları (TR / EN) ve komut önerisi — sıfır dış bağımlılık."""
from __future__ import annotations

import difflib
import locale
import os
import sys
from typing import Iterable, Optional

_MESSAGES: dict[str, dict[str, str]] = {
    "tr": {
        "err_prefix": "hata",
        "warn_prefix": "uyarı",
        "hint_prefix": "ipucu",
        "did_you_mean": "bunu mu demek istediniz? '{cmd}'",
        "cli_desc": "Spectra: Python + yerel webview masaüstü uygulama çatısı",
        "cli_invalid_arg": "geçersiz argüman: {msg}",
        "config_not_found": "{file} bulunamadı (geçerli dizin bir Spectra projesi değil)",
        "unknown_template": "bilinmeyen şablon: '{name}' (mevcut: {avail})",
        "project_name_required": "eksik argüman: proje adı gerekli (kullanım: spectra new <ad> [-t şablon])",
        "dir_not_empty": "hedef dizin boş değil: {path}",
        "project_created": "✔ oluşturuldu: {path} (şablon: {template})",
        "project_next": "  cd {name} && spectra dev",
        "needs_node_note": "  # Node.js/npm gerekli",
        "default_tag": "(varsayılan) ",
        "typegen_done": "✔ üretildi: generated_api.d.ts, generated_resources.*",
        "schema_written": "✔ yazıldı: {path}",
        "schema_hint": "  ipucu: spectra.config.json içine ekleyin: \"$schema\": \"./spectra.schema.json\"",
        "ci_written": "✔ yazıldı: {path} (ubuntu-22.04, windows-latest, macos-latest)",
        "devkit_installed": "✔ kuruldu: devkit {version} -> {path}",
        "devkit_updated": "✔ güncellendi: devkit {version}",
        "devkit_uptodate": "✔ güncel: devkit {version}",
        "devkit_removed": "✔ kaldırıldı: devkit",
        "devkit_not_installed": "kurulu değil: devkit",
        "devkit_linked": "✔ bağlandı: devkit -> {target}",
        "devkit_unlinked": "✔ bağ kaldırıldı: devkit",
        "devkit_no_link": "etkin bağ yok: devkit",
        "devkit_status_compat": "uyumlu",
        "devkit_status_incompat": "uyumsuz ({reason})",
        "devkit_status_line": "devkit (prism): {version} | durum: {compat}",
        "devkit_active_path": "  etkin yol: {path}",
        "devkit_installed_list": "  kurulu sürümler: {versions}",
        "self_update_available": "güncelleme mevcut: {current} -> {latest} (çalıştırın: spectra self update)",
        "self_uptodate": "✔ güncel: spectra {current}",
        "self_updated": "✔ güncellendi: spectra {previous} -> {version}",
        "self_source_checkout": "kaynak kopyası algılandı; 'git pull' kullanın (zorlamak için: spectra self update --force)",
        "self_no_releases": "yayınlanmış Spectra sürümü bulunamadı",
        "self_missing_sums": "{tag} yayınında SHA256SUMS eksik",
        "self_missing_whl": "{tag} yayınında .whl dosyası yok",
        "self_missing_sum_entry": "SHA256SUMS içinde '{name}' girdisi yok",
        "self_meta_missing": "wheel içinde .dist-info/METADATA bulunamadı",
        "self_meta_read_err": "wheel okunamadı: {err}",
        "self_meta_no_ver": "wheel METADATA içinde 'Version:' satırı yok",
        "self_meta_mismatch": "wheel METADATA sürümü ({meta}) yayın sürümüyle ({rel}) uyuşmuyor",
        "self_devkit_incompat": "uyarı: devkit {dk_ver}, spectra {sp_ver} ile uyumsuz ({reason}); çalıştırın: spectra devkit update",
        "cross_compile_err": "--target {target}: ana makine {host}; Nuitka/PyInstaller çapraz derleme desteklemez (ipucu: spectra ci github)",
        "preflight_failed": "derleme ön koşulları eksik:\n  • {items}\n  ipucu: atlamak için --skip-preflight",
        "doctor_build_prereqs": "derleme ön koşulları (Nuitka): {state}",
        "doctor_ok": "tamam",
        "doctor_missing": "eksik",
        "doctor_wv2_hint": "eksik (çalıştırın: spectra fetch-loader)",
        "doctor_macos_wk": "WKWebView: sistemle birlikte gelir",
    },
    "en": {
        "err_prefix": "error",
        "warn_prefix": "warning",
        "hint_prefix": "hint",
        "did_you_mean": "did you mean '{cmd}'?",
        "cli_desc": "Spectra: Python + native webview desktop framework",
        "cli_invalid_arg": "invalid argument: {msg}",
        "config_not_found": "{file} not found (not inside a Spectra project)",
        "unknown_template": "unknown template: '{name}' (available: {avail})",
        "project_name_required": "missing argument: project name required (usage: spectra new <name> [-t template])",
        "dir_not_empty": "target directory is not empty: {path}",
        "project_created": "✔ created: {path} (template: {template})",
        "project_next": "  cd {name} && spectra dev",
        "needs_node_note": "  # requires Node.js/npm",
        "default_tag": "(default) ",
        "typegen_done": "✔ generated: generated_api.d.ts, generated_resources.*",
        "schema_written": "✔ wrote: {path}",
        "schema_hint": "  hint: add to spectra.config.json: \"$schema\": \"./spectra.schema.json\"",
        "ci_written": "✔ wrote: {path} (ubuntu-22.04, windows-latest, macos-latest)",
        "devkit_installed": "✔ installed: devkit {version} -> {path}",
        "devkit_updated": "✔ updated: devkit {version}",
        "devkit_uptodate": "✔ up to date: devkit {version}",
        "devkit_removed": "✔ removed: devkit",
        "devkit_not_installed": "not installed: devkit",
        "devkit_linked": "✔ linked: devkit -> {target}",
        "devkit_unlinked": "✔ unlinked: devkit",
        "devkit_no_link": "no active link: devkit",
        "devkit_status_compat": "compatible",
        "devkit_status_incompat": "incompatible ({reason})",
        "devkit_status_line": "devkit (prism): {version} | status: {compat}",
        "devkit_active_path": "  active path: {path}",
        "devkit_installed_list": "  installed versions: {versions}",
        "self_update_available": "update available: {current} -> {latest} (run: spectra self update)",
        "self_uptodate": "✔ up to date: spectra {current}",
        "self_updated": "✔ updated: spectra {previous} -> {version}",
        "self_source_checkout": "running from source checkout; use 'git pull' (override: spectra self update --force)",
        "self_no_releases": "no published Spectra releases found",
        "self_missing_sums": "SHA256SUMS missing in release {tag}",
        "self_missing_whl": "no .whl asset in release {tag}",
        "self_missing_sum_entry": "'{name}' missing from SHA256SUMS",
        "self_meta_missing": ".dist-info/METADATA not found in wheel",
        "self_meta_read_err": "failed to read wheel: {err}",
        "self_meta_no_ver": "missing 'Version:' header in wheel METADATA",
        "self_meta_mismatch": "wheel METADATA version ({meta}) does not match release ({rel})",
        "self_devkit_incompat": "warning: devkit {dk_ver} is incompatible with spectra {sp_ver} ({reason}); run: spectra devkit update",
        "cross_compile_err": "--target {target}: host is {host}; Nuitka/PyInstaller does not support cross-compilation (hint: spectra ci github)",
        "preflight_failed": "missing build prerequisites:\n  • {items}\n  hint: pass --skip-preflight to bypass",
        "doctor_build_prereqs": "build prerequisites (Nuitka): {state}",
        "doctor_ok": "ok",
        "doctor_missing": "missing",
        "doctor_wv2_hint": "missing (run: spectra fetch-loader)",
        "doctor_macos_wk": "WKWebView: provided by macOS",
    },
}


def detect_lang() -> str:
    """Etkin dili döndürür: 'tr' veya 'en'. SPECTRA_LANG -> OS dili -> varsayılan 'en'."""
    override = os.environ.get("SPECTRA_LANG", "").strip().lower()
    if override:
        return "tr" if override.startswith("tr") else "en"

    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if (lang_id & 0xFF) == 0x1F:  # LANG_TURKISH
                return "tr"
        except Exception:
            pass

    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(var, "").strip().lower()
        if val:
            return "tr" if val.startswith("tr") else "en"

    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("tr"):
            return "tr"
    except Exception:
        pass
    return "en"


def t(key: str, **kwargs) -> str:
    lang = detect_lang()
    table = _MESSAGES.get(lang, _MESSAGES["en"])
    tmpl = table.get(key) or _MESSAGES["en"].get(key, key)
    return tmpl.format(**kwargs) if kwargs else tmpl


def suggest(bad: str, candidates: Iterable[str], prefix: str = "") -> Optional[str]:
    matches = difflib.get_close_matches(bad, list(candidates), n=1, cutoff=0.55)
    if not matches:
        return None
    cmd = f"{prefix}{matches[0]}".strip()
    return f"{t('hint_prefix')}: {t('did_you_mean', cmd=cmd)}"


def cli_error(msg: str, hint: Optional[str] = None) -> str:
    out = f"{t('err_prefix')}: {msg}"
    if hint:
        out += f"\n  {hint}" if hint.startswith(t("hint_prefix") + ":") else f"\n  {t('hint_prefix')}: {hint}"
    return out


_HELP_SECTIONS: dict[str, list[tuple[str, list[tuple[str, str]]]]] = {
    "tr": [
        ("Proje", [
            ("new", "Şablondan yeni proje oluştur"),
            ("dev", "Geliştirme sunucusunu başlat (hot-reload)"),
            ("build", "Üretim paketi derle (Nuitka / PyInstaller)"),
            ("mobile", "Mobil proje iskeleti ve Android derleme (init, sync, build, doctor)"),
            ("doctor", "Ortam ve bağımlılık denetimi"),
        ]),
        ("Modüller", [
            ("add", "Projeye modül ekle (spectra.json + spectra.lock)"),
            ("remove", "Projeden modül kaldır"),
            ("restore", "Kilitli modülleri önbelleğe getir"),
            ("modules", "Modül ara, listele, güncelleme denetle, doğrula"),
        ]),
        ("Geliştirici Araçları", [
            ("prism", "Çalışan oturumu canlı izle (ui, tail, status, rules)"),
            ("devkit", "DevKit (Prism + VS Code eklentisi) kur/güncelle/yönet"),
            ("typegen", "TS/Python tip tanımlarını yenile"),
            ("ci", "GitHub Actions derleme iş akışı üret"),
        ]),
        ("Sistem & Bakım", [
            ("self", "Spectra çekirdeğini denetle veya güncelle"),
            ("schema", "IDE için spectra.schema.json üret"),
            ("docs", "Yapılandırma belgesini üret"),
            ("fetch-loader", "(Windows) WebView2Loader.dll indir"),
            ("registry", "Modül deposu doğrula ve indeks üret"),
        ]),
    ],
    "en": [
        ("Project", [
            ("new", "Create a new project from a template"),
            ("dev", "Start development server (hot-reload)"),
            ("build", "Build production bundle (Nuitka / PyInstaller)"),
            ("mobile", "Mobile project scaffold and Android build (init, sync, build, doctor)"),
            ("doctor", "Check environment and prerequisites"),
        ]),
        ("Modules", [
            ("add", "Add a module to the project (spectra.json + spectra.lock)"),
            ("remove", "Remove a module from the project"),
            ("restore", "Restore locked modules into cache"),
            ("modules", "Search, list, check outdated, or verify modules"),
        ]),
        ("Developer Tools", [
            ("prism", "Inspect a running session (ui, tail, status, rules)"),
            ("devkit", "Install, update, or manage DevKit (Prism + VS Code)"),
            ("typegen", "Regenerate TS/Python type definitions"),
            ("ci", "Generate GitHub Actions build workflow"),
        ]),
        ("System & Maintenance", [
            ("self", "Check or update Spectra core"),
            ("schema", "Write spectra.schema.json for IDE completion"),
            ("docs", "Generate configuration reference docs"),
            ("fetch-loader", "(Windows) Download WebView2Loader.dll"),
            ("registry", "Validate and build a module registry index"),
        ]),
    ],
}


def format_main_help(version: str) -> str:
    lang = detect_lang()
    is_tr = lang == "tr"
    desc = t("cli_desc").removeprefix("Spectra: ")
    lines = [
        f"Spectra {version} — {desc}",
        "",
        "Kullanım:" if is_tr else "Usage:",
        "  spectra <komut> [seçenekler]" if is_tr else "  spectra <command> [options]",
    ]
    for title, items in _HELP_SECTIONS["tr" if is_tr else "en"]:
        lines.append("")
        lines.append(f"{title}:")
        for cmd, desc in items:
            lines.append(f"  {cmd:<14}{desc}")
    lines += [
        "",
        "Seçenekler:" if is_tr else "Options:",
        f"  {'-h, --help':<14}{'Yardım göster' if is_tr else 'Show help'}",
        f"  {'--version':<14}{'Sürüm bilgisini göster' if is_tr else 'Show version'}",
        "",
        "Ayrıntı için: spectra <komut> --help" if is_tr else "Run 'spectra <command> --help' for command details.",
        "",
    ]
    return "\n".join(lines)


__all__ = ["detect_lang", "t", "suggest", "cli_error", "format_main_help"]
