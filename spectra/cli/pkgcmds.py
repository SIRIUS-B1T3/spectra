"""Modül deposu ve paket yönetimi CLI komutları (`add`, `remove`, `restore`, `modules`, `registry`)."""
from __future__ import annotations

import json
from pathlib import Path

from ..core.integrity import tree_sha256
from ..dist import feed, home as home_mod
from ..registry import (
    ManifestError,
    RegistryError,
    add,
    build_registry,
    load_lock,
    outdated,
    remove,
    restore,
    search,
    validate_module_dir,
)


def cmd_add(a, root: Path) -> None:
    try:
        res = add(root, a.spec)
        print(f"✔ {res['id']} {res['version']} eklendi ({res['range']})")
    except (RegistryError, ManifestError, feed.FeedError, home_mod.NotConfigured, ValueError) as exc:
        raise SystemExit(f"[add] {exc}")


def cmd_remove(a, root: Path) -> None:
    try:
        ok = remove(root, a.mod_id)
        print(f"✔ {a.mod_id} kaldırıldı" if ok else f"'{a.mod_id}' spectra.json içinde yok")
    except (RegistryError, ManifestError, feed.FeedError, home_mod.NotConfigured) as exc:
        raise SystemExit(f"[remove] {exc}")


def cmd_restore(a, root: Path) -> None:
    try:
        mods = restore(root, locked=bool(a.locked))
        print(f"✔ {len(mods)} modül hazır" + (f": {', '.join(sorted(mods))}" if mods else ""))
    except (RegistryError, ManifestError, feed.FeedError, home_mod.NotConfigured) as exc:
        raise SystemExit(f"[restore] {exc}")


def cmd_modules(a, root: Path) -> None:
    try:
        act = a.mod_action
        as_json = bool(getattr(a, "json", False))
        if act == "list":
            lock = load_lock(root) or {"modules": {}}
            mods = dict(lock.get("modules") or {})
            if "system" not in mods:
                try:
                    from ..modules import system as _sys_mod
                    mods["system"] = {"version": getattr(_sys_mod, "__version__", "1.1.0"), "source": "builtin"}
                except Exception:
                    pass
            if as_json:
                print(json.dumps([{"id": mid, **info} for mid, info in sorted(mods.items())], ensure_ascii=False))
                return
            if not mods:
                print("Kilitli modül yok.")
                return
            for mid, info in sorted(mods.items()):
                print(f"  {mid:<16} {info.get('version', '?'):<10} {info.get('source', '')}")
        elif act == "outdated":
            rows = outdated(root)
            if as_json:
                print(json.dumps(rows, ensure_ascii=False))
                return
            if not rows:
                print("✔ Tüm modüller güncel")
                return
            for r in rows:
                print(f"  {r['id']:<16} {r['current']} → {r['latest']}")
        elif act == "search":
            rows = search(a.query or "")
            if as_json:
                print(json.dumps(rows, ensure_ascii=False))
                return
            if not rows:
                print("Eşleşen modül bulunamadı.")
                return
            for r in rows:
                print(f"  {r['id']:<16} {r['latest'] or '-':<10} {r['description']}")
        elif act == "verify":
            lock = load_lock(root) or {"modules": {}}
            from ..core.tools import spectra_home
            cache_root = spectra_home() / "modules-cache"
            bad = 0
            for mid, info in sorted((lock.get("modules") or {}).items()):
                p = cache_root / mid / str(info.get("version") or "")
                expected = str(info.get("tree_sha256") or "").lower()
                ok = p.is_dir() and (not expected or tree_sha256(p) == expected)
                print(f"{'✔' if ok else '✘'} {mid}@{info.get('version')}")
                if not ok:
                    bad += 1
            if bad:
                raise SystemExit(1)
    except (RegistryError, ManifestError, feed.FeedError, home_mod.NotConfigured) as exc:
        raise SystemExit(f"[modules] {exc}")


def cmd_registry(a) -> None:
    try:
        act = a.reg_action
        if act == "validate":
            mj = validate_module_dir(Path(a.dir))
            print(f"✔ {mj['id']} {mj['version']} geçerli")
        elif act == "build":
            idx = build_registry(
                Path(a.modules_dir),
                Path(a.out_dir),
                base_url=a.base_url or "",
                previous=Path(a.previous) if a.previous else None,
            )
            print(f"✔ indeks yazıldı ({len(idx['modules'])} modül) → {Path(a.out_dir) / 'index.json'}")
    except (RegistryError, ManifestError, ValueError) as exc:
        raise SystemExit(f"[registry] {exc}")


def register_subparsers(sp, root_fn) -> None:
    s = sp.add_parser("add", help="projeye modül ekle (spectra.json + spectra.lock)")
    s.add_argument("spec", help="modül belirtimi (ör. system@^1.1.0)")
    s.add_argument("--path"); s.set_defaults(f=lambda a: cmd_add(a, root_fn(a.path)))

    s = sp.add_parser("remove", help="projeden modül kaldır")
    s.add_argument("mod_id"); s.add_argument("--path"); s.set_defaults(f=lambda a: cmd_remove(a, root_fn(a.path)))

    s = sp.add_parser("restore", help="spectra.json/spectra.lock modüllerini önbelleğe getir")
    s.add_argument("--locked", action="store_true", help="kilit dosyası uyumsuzsa hata ver")
    s.add_argument("--path"); s.set_defaults(f=lambda a: cmd_restore(a, root_fn(a.path)))

    s = sp.add_parser("modules", help="proje modüllerini listele/denetle/ara")
    s.add_argument("--path"); s.set_defaults(f=lambda a: cmd_modules(a, root_fn(a.path)))
    ms = s.add_subparsers(dest="mod_action", required=True)
    t = ms.add_parser("list", help="kilitli modülleri listele"); t.add_argument("--path"); t.add_argument("--json", action="store_true")
    t = ms.add_parser("outdated", help="yeni sürümü olan modülleri göster"); t.add_argument("--path"); t.add_argument("--json", action="store_true")
    t = ms.add_parser("search", help="modül deposunda ara"); t.add_argument("query", nargs="?"); t.add_argument("--path"); t.add_argument("--json", action="store_true")
    t = ms.add_parser("verify", help="önbellekteki modüllerin SHA-256 özetini doğrula"); t.add_argument("--path")

    s = sp.add_parser("registry", help="modül deposu doğrulama ve indeks üretimi")
    s.set_defaults(f=cmd_registry)
    rs = s.add_subparsers(dest="reg_action", required=True)
    t = rs.add_parser("validate", help="modül klasörünü doğrula"); t.add_argument("dir")
    t = rs.add_parser("build", help="modül klasörlerinden index.json + deterministik zip üret")
    t.add_argument("modules_dir"); t.add_argument("out_dir")
    t.add_argument("--base-url", default=""); t.add_argument("--previous")
