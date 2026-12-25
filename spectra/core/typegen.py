"""Python tip ipuçlarından TypeScript tanımı üretir (generated_api.d.ts)."""
from __future__ import annotations

import dataclasses
import enum
import inspect
import types
import typing
from typing import Any, Union, get_args, get_origin

from .router import Router, _safe_hints

_PRIM = {str: "string", int: "number", float: "number", bool: "boolean", bytes: "string /* base64 */",
         type(None): "null", Any: "unknown", object: "unknown"}


def to_ts(tp: Any, depth: int = 0) -> str:
    if depth > 6: return "unknown"
    if tp is inspect.Parameter.empty: return "unknown"
    if tp in _PRIM: return _PRIM[tp]
    if tp is None: return "null"
    origin, args = get_origin(tp), get_args(tp)
    if origin is typing.Annotated: return to_ts(args[0], depth)
    if origin in (Union, getattr(types, "UnionType", Union)): return " | ".join(dict.fromkeys(to_ts(a, depth + 1) for a in args))
    if origin is typing.Literal: return " | ".join(repr(a).replace("'", '"') if isinstance(a, str) else str(a).lower() if isinstance(a, bool) else repr(a) for a in args)
    if origin in (list, set, frozenset) or tp in (list, set, frozenset): return f"Array<{to_ts(args[0], depth + 1) if args else 'unknown'}>"
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis: return f"Array<{to_ts(args[0], depth + 1)}>"
        return "[" + ", ".join(to_ts(a, depth + 1) for a in args) + "]" if args else "unknown[]"
    if origin is dict or tp is dict:
        return f"Record<{to_ts(args[0], depth + 1) if args else 'string'}, {to_ts(args[1], depth + 1) if len(args) > 1 else 'unknown'}>"
    if isinstance(tp, type) and issubclass(tp, enum.Enum): return " | ".join(repr(m.value).replace("'", '"') for m in tp) or "never"
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        h = _safe_hints(tp)
        body = "; ".join(f"{f.name}{'?' if (f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING) else ''}: {to_ts(h.get(f.name, Any), depth + 1)}"
                         for f in dataclasses.fields(tp))
        return "{ " + body + " }"
    if isinstance(tp, type) and typing.is_typeddict(tp):
        h = _safe_hints(tp); req = getattr(tp, "__required_keys__", set(h))
        return "{ " + "; ".join(f"{k}{'' if k in req else '?'}: {to_ts(v, depth + 1)}" for k, v in h.items()) + " }"
    if isinstance(tp, type) and hasattr(tp, "model_fields"):
        h = _safe_hints(tp)
        return "{ " + "; ".join(f"{k}{'' if f.is_required() else '?'}: {to_ts(h.get(k, Any), depth + 1)}" for k, f in tp.model_fields.items()) + " }"
    return "unknown"


def generate_api_dts(router: Router, package: str = "@spectra/api") -> str:
    out = ["// ⚠ OTO-ÜRETİLEN — `spectra typegen` / `spectra dev` tarafından yazılır. Elle düzenlemeyin.",
           f'import "{package}";', "", f'declare module "{package}" {{', "  interface CommandMap {"]
    for name in sorted(router.commands):
        c = router.commands[name]
        if c.doc:
            out.append("    /** " + c.doc.strip().splitlines()[0].replace("*/", "") + " */")
        ps = "; ".join(f"{p.name}{'' if p.required else '?'}: {to_ts(p.annotation)}" for p in c.params)
        out.append(f'    "{name}": {{ params: {{ {ps} }}; result: {to_ts(c.returns)} }};'.replace("{  }", "{}"))
    out += ["  }", "}", "export {};", ""]
    return "\n".join(out)


def write_if_changed(path, text: str) -> bool:
    from pathlib import Path
    p = Path(path)
    if p.exists() and p.read_text(encoding="utf-8") == text: return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return True
