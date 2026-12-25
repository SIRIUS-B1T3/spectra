"""JSON-RPC 2.0 dispatcher + JIT sözleşme doğrulaması (Contract Validation).

`bind` anında fonksiyon imzası bir kez derlenir (inspect + typing): her parametre için
bir doğrulayıcı closure üretilir. Çağrı anında yalnızca bu closure'lar çalışır; hatalı
girdide fonksiyon HİÇ çağrılmadan -32602 (Invalid params) döner.
"""
from __future__ import annotations

import asyncio
import time
import base64
import collections.abc as cabc
import dataclasses
import datetime as _dt
import enum
import inspect
import json
import pathlib
import traceback
import types
import typing
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional, Union, get_args, get_origin

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR, APP_ERROR = (
    -32700, -32600, -32601, -32602, -32603, -32000)


from . import probe

class RpcError(Exception):
    """Handler içinden fırlatılırsa JS tarafına aynen (code/message/data) iletilir."""
    def __init__(self, message: str, code: int = APP_ERROR, data: Any = None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


class ValidationError(Exception):
    def __init__(self, path: str, expected: str, got: Any):
        self.path, self.expected, self.got = path, expected, got
        super().__init__(f"{path}: expected {expected}, got {_jsname(got)}")


@dataclasses.dataclass
class CallContext:
    """Handler'a `ctx: CallContext` parametresi ile enjekte edilir (JSON şemasında görünmez)."""
    app: Any
    method: str
    request_id: Any = None


def _jsname(v: Any) -> str:
    if v is None: return "null"
    if isinstance(v, bool): return "boolean"
    if isinstance(v, (int, float)): return "number"
    if isinstance(v, str): return "string"
    if isinstance(v, list): return "array"
    if isinstance(v, dict): return "object"
    return type(v).__name__


Validator = Callable[[Any, str], Any]
_VCACHE: dict[Any, Validator] = {}


def build_validator(tp: Any) -> Validator:
    try:
        if tp in _VCACHE: return _VCACHE[tp]
    except TypeError:
        return _build(tp)
    lazy: list[Optional[Validator]] = [None]
    _VCACHE[tp] = lambda v, p: lazy[0](v, p)      # özyinelemeli tipler için ön tanım
    lazy[0] = _build(tp)
    _VCACHE[tp] = lazy[0]
    return lazy[0]


def _name(tp: Any) -> str:
    if tp is type(None): return "null"
    return getattr(tp, "__name__", None) or str(tp)


def _safe_hints(obj: Any) -> dict[str, Any]:
    try:
        return typing.get_type_hints(obj)
    except Exception:
        return dict(getattr(obj, "__annotations__", {}))


def _build(tp: Any) -> Validator:  # noqa: C901 - tip tablosu bilinçli olarak düz
    if tp is Any or tp is inspect.Parameter.empty or tp is object:
        return lambda v, p: v
    if tp is None or tp is type(None):
        def v_none(v, p):
            if v is not None: raise ValidationError(p, "null", v)
            return v
        return v_none
    origin, args = get_origin(tp), get_args(tp)
    if origin is typing.Annotated:
        return build_validator(args[0])
    if origin in (Union, getattr(types, "UnionType", Union)):
        subs = [build_validator(a) for a in args]
        names = " | ".join(_name(a) for a in args)
        def v_union(v, p):
            for s in subs:
                try: return s(v, p)
                except ValidationError: pass
            raise ValidationError(p, names, v)
        return v_union
    if origin is typing.Literal:
        def v_lit(v, p):
            if not any(v == a and type(v) is type(a) for a in args):
                raise ValidationError(p, " | ".join(map(repr, args)), v)
            return v
        return v_lit
    if origin in (list, set, frozenset, cabc.Sequence) or tp in (list, set, frozenset):
        item = build_validator(args[0]) if args else (lambda v, p: v)
        conv = origin if origin in (set, frozenset) else (tp if tp in (set, frozenset) else list)
        def v_list(v, p):
            if not isinstance(v, list): raise ValidationError(p, "array", v)
            out = [item(x, f"{p}[{i}]") for i, x in enumerate(v)]
            return out if conv is list else conv(out)
        return v_list
    if origin is tuple or tp is tuple:
        if args and not (len(args) == 2 and args[1] is Ellipsis):
            subs = [build_validator(a) for a in args]
            def v_tuple(v, p):
                if not isinstance(v, list) or len(v) != len(subs):
                    raise ValidationError(p, f"array[{len(subs)}]", v)
                return tuple(s(x, f"{p}[{i}]") for i, (s, x) in enumerate(zip(subs, v)))
            return v_tuple
        item = build_validator(args[0]) if args else (lambda v, p: v)
        def v_tuple_n(v, p):
            if not isinstance(v, list): raise ValidationError(p, "array", v)
            return tuple(item(x, f"{p}[{i}]") for i, x in enumerate(v))
        return v_tuple_n
    if origin in (dict, cabc.Mapping) or tp is dict:
        kt = args[0] if args else str
        val = build_validator(args[1]) if len(args) > 1 else (lambda v, p: v)
        def v_dict(v, p):
            if not isinstance(v, dict): raise ValidationError(p, "object", v)
            out = {}
            for k, x in v.items():
                if kt is int:
                    try: k = int(k)
                    except ValueError: raise ValidationError(f"{p}.{k}", "integer key", k)
                out[k] = val(x, f"{p}.{k}")
            return out
        return v_dict
    if tp is bool:
        def v_bool(v, p):
            if not isinstance(v, bool): raise ValidationError(p, "boolean", v)
            return v
        return v_bool
    if tp is int:
        def v_int(v, p):
            if isinstance(v, bool): raise ValidationError(p, "integer", v)
            if isinstance(v, int): return v
            if isinstance(v, float) and v.is_integer(): return int(v)
            raise ValidationError(p, "integer", v)
        return v_int
    if tp is float:
        def v_float(v, p):
            if isinstance(v, bool) or not isinstance(v, (int, float)): raise ValidationError(p, "number", v)
            return float(v)
        return v_float
    if tp is str:
        def v_str(v, p):
            if not isinstance(v, str): raise ValidationError(p, "string", v)
            return v
        return v_str
    if tp is bytes:
        def v_bytes(v, p):
            try: return base64.b64decode(v, validate=True)
            except Exception: raise ValidationError(p, "base64 string", v)
        return v_bytes
    if tp is pathlib.Path:
        def v_path(v, p):
            if not isinstance(v, str): raise ValidationError(p, "string(path)", v)
            return pathlib.Path(v)
        return v_path
    if tp in (_dt.datetime, _dt.date):
        def v_dt(v, p):
            try: return tp.fromisoformat(v)
            except Exception: raise ValidationError(p, "ISO-8601 string", v)
        return v_dt
    if isinstance(tp, type) and issubclass(tp, enum.Enum):
        def v_enum(v, p):
            try: return tp(v)
            except ValueError: raise ValidationError(p, " | ".join(repr(m.value) for m in tp), v)
        return v_enum
    if isinstance(tp, type) and hasattr(tp, "model_validate"):          # Pydantic v2
        def v_pyd(v, p):
            try: return tp.model_validate(v)
            except Exception as e: raise ValidationError(p, tp.__name__, f"{e}")
        return v_pyd
    if dataclasses.is_dataclass(tp) and isinstance(tp, type):
        fields = {f.name: f for f in dataclasses.fields(tp) if f.init}
        subs: dict[str, Validator] = {}
        def v_dc(v, p):
            if not subs:
                hints = _safe_hints(tp)
                for n in fields: subs[n] = build_validator(hints.get(n, Any))
            if not isinstance(v, dict): raise ValidationError(p, tp.__name__, v)
            for k in v:
                if k not in fields: raise ValidationError(f"{p}.{k}", "known field", v[k])
            kw = {}
            for n, f in fields.items():
                if n in v: kw[n] = subs[n](v[n], f"{p}.{n}")
                elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
                    raise ValidationError(f"{p}.{n}", "required field", None)
            return tp(**kw)
        return v_dc
    if isinstance(tp, type) and typing.is_typeddict(tp):
        hints = _safe_hints(tp)
        subs2 = {n: build_validator(h) for n, h in hints.items()}
        req = getattr(tp, "__required_keys__", frozenset(hints))
        def v_td(v, p):
            if not isinstance(v, dict): raise ValidationError(p, tp.__name__, v)
            for k in req:
                if k not in v: raise ValidationError(f"{p}.{k}", "required field", None)
            return {k: subs2[k](x, f"{p}.{k}") if k in subs2 else x for k, x in v.items()}
        return v_td
    if isinstance(tp, type):
        def v_inst(v, p):
            if not isinstance(v, tp): raise ValidationError(p, tp.__name__, v)
            return v
        return v_inst
    return lambda v, p: v


@dataclasses.dataclass
class Param:
    name: str
    annotation: Any
    required: bool
    default: Any
    validate: Validator


class Command:
    def __init__(self, name: str, fn: Callable, doc: str | None = None):
        self.name, self.fn = name, fn
        self.is_async = inspect.iscoroutinefunction(fn)
        self.doc = doc if doc is not None else inspect.getdoc(fn)
        sig = inspect.signature(fn)
        hints = _safe_hints(fn)
        self.params: list[Param] = []
        self.inject: list[str] = []
        self.var_kw = False
        for pname, p in sig.parameters.items():
            ann = hints.get(pname, p.annotation)
            if ann is CallContext or (ann is inspect.Parameter.empty and pname == "ctx"):
                self.inject.append(pname)
                continue
            if p.kind is p.VAR_KEYWORD: self.var_kw = True; continue
            if p.kind is p.VAR_POSITIONAL: continue
            has_default = p.default is not inspect.Parameter.empty
            self.params.append(Param(pname, ann, not has_default, p.default if has_default else None,
                                     build_validator(ann)))
        self.returns = hints.get("return", Any)

    def bind_args(self, raw: Any, ctx: CallContext) -> dict[str, Any]:
        if raw is None: raw = {}
        if isinstance(raw, list):
            if len(raw) > len(self.params):
                raise ValidationError("params", f"at most {len(self.params)} positional args", raw)
            raw = {p.name: v for p, v in zip(self.params, raw)}
        if not isinstance(raw, dict):
            raise ValidationError("params", "object | array", raw)
        known = {p.name for p in self.params}
        extra = [k for k in raw if k not in known]
        if extra and not self.var_kw:
            raise ValidationError(f"params.{extra[0]}", "known parameter (" + ", ".join(sorted(known)) + ")", raw[extra[0]])
        kwargs: dict[str, Any] = {}
        for p in self.params:
            if p.name in raw: kwargs[p.name] = p.validate(raw[p.name], f"params.{p.name}")
            elif p.required: raise ValidationError(f"params.{p.name}", "required parameter", None)
        for k in extra: kwargs[k] = raw[k]
        for n in self.inject: kwargs[n] = ctx
        return kwargs


def _json_default(o: Any) -> Any:
    if dataclasses.is_dataclass(o) and not isinstance(o, type): return dataclasses.asdict(o)
    if isinstance(o, enum.Enum): return o.value
    if isinstance(o, pathlib.PurePath): return str(o)
    if isinstance(o, (bytes, bytearray)): return base64.b64encode(bytes(o)).decode()
    if isinstance(o, (set, frozenset, tuple)): return list(o)
    if isinstance(o, (_dt.datetime, _dt.date)): return o.isoformat()
    if hasattr(o, "model_dump"): return o.model_dump(mode="json")
    raise TypeError(f"{type(o).__name__} is not JSON serializable")


def dumps(obj: Any) -> str:
    return json.dumps(obj, default=_json_default, ensure_ascii=True, separators=(",", ":"))


class Router:
    def __init__(self, app: Any = None, dev: bool = False, max_workers: int = 16):
        self.app, self.dev = app, dev
        self.commands: dict[str, Command] = {}
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="fw-rpc")
        self.on_error: Optional[Callable[[str, BaseException, str], None]] = None

    def add(self, name: str, fn: Callable, doc: str | None = None) -> Command:
        if name in self.commands:
            raise ValueError(f"RPC command '{name}' is already registered")
        cmd = self.commands[name] = Command(name, fn, doc)
        return cmd

    def bind(self, fn: Callable | None = None, *, name: str | None = None):
        def deco(f):
            self.add(name or f.__name__, f)
            return f
        return deco(fn) if fn else deco

    async def handle(self, raw: str | bytes | dict | list) -> Optional[str]:
        """Ham mesaj → yanıt JSON'u (bildirimlerde None)."""
        try:
            msg = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        except ValueError as e:
            return dumps(self._err(None, PARSE_ERROR, f"Parse error: {e}"))
        if isinstance(msg, list):
            if not msg: return dumps(self._err(None, INVALID_REQUEST, "Empty batch"))
            res = [r for r in await asyncio.gather(*(self._one(m) for m in msg)) if r is not None]
            return dumps(res) if res else None
        res = await self._one(msg)
        return dumps(res) if res is not None else None

    async def _one(self, msg: Any) -> Optional[dict]:
        rid = msg.get("id") if isinstance(msg, dict) else None
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return self._err(rid, INVALID_REQUEST, "Invalid JSON-RPC 2.0 request")
        notify = "id" not in msg
        method = msg["method"]
        cmd = self.commands.get(method)
        if cmd is None:
            exc = LookupError(f"Method not found: {method}")
            self._report(method, exc, "")
            return None if notify else self._err(rid, METHOD_NOT_FOUND, f"Method not found: {method}",
                                                  {"available": sorted(self.commands)[:50]} if self.dev else None)
        ctx = CallContext(self.app, method, rid)
        try:
            kwargs = cmd.bind_args(msg.get("params"), ctx)          # <- JIT sözleşme kontrolü
        except ValidationError as e:
            self._report(method, e, "")
            return None if notify else self._err(rid, INVALID_PARAMS, f"Invalid params: {e}",
                                                  {"path": e.path, "expected": e.expected})
        tracing = probe.wants("ipc")
        if tracing: t_sub = time.perf_counter(); t_run = [t_sub]; ok = False
        try:
            if cmd.is_async: result = await cmd.fn(**kwargs)
            elif tracing:
                def _timed():
                    t_run[0] = time.perf_counter()                    # kuyrukta bekleme burada biter
                    return cmd.fn(**kwargs)
                result = await asyncio.get_running_loop().run_in_executor(self._pool, _timed)
            else: result = await asyncio.get_running_loop().run_in_executor(self._pool, lambda: cmd.fn(**kwargs))
            if tracing: ok = True
            if notify: return None
            dumps(result)                                             # serileştirilebilirlik testi
            return {"jsonrpc": "2.0", "id": rid, "result": result}
        except RpcError as e:
            return None if notify else self._err(rid, e.code, e.message, e.data)
        except Exception as e:
            tb = traceback.format_exc(); self._report(method, e, tb)
            return None if notify else self._err(rid, APP_ERROR, f"{type(e).__name__}: {e}", tb if self.dev else None)
        finally:
            if tracing:
                t_end = time.perf_counter(); code = getattr(cmd.fn, "__code__", None)
                probe.emit("ipc", "call", method=method, is_async=bool(cmd.is_async), ok=ok,
                           queue_ms=(t_run[0] - t_sub) * 1000.0 if not cmd.is_async else 0.0, run_ms=(t_end - t_run[0]) * 1000.0,
                           src={"file": code.co_filename, "line": code.co_firstlineno} if code else None)

    def _report(self, method: str, exc: BaseException, tb: str) -> None:
        if probe.wants("error"):
            frames = traceback.extract_tb(exc.__traceback__) if exc.__traceback__ else []
            last = frames[-1] if frames else None
            probe.emit("error", "exception", method=method, type=type(exc).__name__, message=str(exc)[:300],
                       src={"file": last.filename, "line": last.lineno} if last else None)
        if self.on_error:
            try: self.on_error(method, exc, tb)
            except Exception: pass

    @staticmethod
    def _err(rid: Any, code: int, message: str, data: Any = None) -> dict:
        e: dict[str, Any] = {"code": code, "message": message}
        if data is not None: e["data"] = data
        return {"jsonrpc": "2.0", "id": rid, "error": e}
