"""SemVer 2.0.0 sürüm çözümleme, sıralama ve aralık (Range) eşleştirme — sıfır bağımlılık."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Union


class SemVerError(ValueError):
    """Geçersiz SemVer 2.0 sürümü veya sürüm aralığı."""


_NUM_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_IDENT_RE = re.compile(r"^[0-9A-Za-z-]+$")
_VER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def _parse_prerelease(raw: str) -> tuple[Union[int, str], ...]:
    parts: list[Union[int, str]] = []
    for ident in raw.split("."):
        if not ident or not _IDENT_RE.match(ident):
            raise SemVerError(f"geçersiz ön-sürüm tanımlayıcısı: {raw!r}")
        if ident.isdigit():
            if len(ident) > 1 and ident[0] == "0":
                raise SemVerError(f"sayısal ön-sürümde baştaki sıfır yasak: {raw!r}")
            parts.append(int(ident))
        else:
            parts.append(ident)
    return tuple(parts)


def _cmp_prerelease(a: tuple[Union[int, str], ...], b: tuple[Union[int, str], ...]) -> int:
    if a == b:
        return 0
    if not a:
        return 1   # normal sürüm > ön-sürüm
    if not b:
        return -1  # ön-sürüm < normal sürüm
    for x, y in zip(a, b):
        if x == y:
            continue
        xi, yi = isinstance(x, int), isinstance(y, int)
        if xi and yi:
            return -1 if x < y else 1
        if xi != yi:
            return -1 if xi else 1  # sayısal < alfasayısal
        return -1 if str(x) < str(y) else 1
    return -1 if len(a) < len(b) else 1


@dataclass(frozen=True)
class Version:
    """SemVer 2.0.0 sürümü. Derleme metadatası (+build) sıralamada yok sayılır."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[Union[int, str], ...] = ()
    build: str = ""

    def __post_init__(self) -> None:
        for name, val in (("major", self.major), ("minor", self.minor), ("patch", self.patch)):
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                raise SemVerError(f"geçersiz {name}: {val!r}")

    @classmethod
    def parse(cls, text: str, *, allow_v: bool = False) -> "Version":
        if not isinstance(text, str):
            raise SemVerError(f"sürüm metin olmalı: {text!r}")
        s = text.strip()
        if allow_v and s.startswith(("v", "V")):
            s = s[1:]
        m = _VER_RE.match(s)
        if not m:
            raise SemVerError(f"geçersiz SemVer 2.0 sürümü: {text!r}")
        major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
        pre = _parse_prerelease(m.group(4)) if m.group(4) is not None else ()
        build = m.group(5) or ""
        return cls(major, minor, patch, pre, build)

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    @property
    def core(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def _cmp(self, other: "Version") -> int:
        if self.core != other.core:
            return -1 if self.core < other.core else 1
        return _cmp_prerelease(self.prerelease, other.prerelease)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self.core == other.core and self.prerelease == other.prerelease

    def __hash__(self) -> int:
        return hash((self.major, self.minor, self.patch, self.prerelease))

    def __lt__(self, other: "Version") -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp(other) < 0

    def __le__(self, other: "Version") -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp(other) <= 0

    def __gt__(self, other: "Version") -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp(other) > 0

    def __ge__(self, other: "Version") -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp(other) >= 0

    def __str__(self) -> str:
        out = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            out += "-" + ".".join(str(p) for p in self.prerelease)
        if self.build:
            out += "+" + self.build
        return out


_LOWEST_PRE: tuple[Union[int, str], ...] = (0,)


def _pre_floor(major: int, minor: int, patch: int) -> Version:
    """<(M, m, p)-0 sınırı: (M, m, p)'nin ön-sürümlerini de dışarıda bırakır."""
    return Version(major, minor, patch, _LOWEST_PRE)


@dataclass(frozen=True)
class _Comparator:
    op: str            # "<", "<=", ">", ">=", "=", "!="
    version: Version
    explicit_pre: bool = False

    def matches(self, v: Version) -> bool:
        if self.op == "=":
            return v == self.version
        if self.op == "!=":
            return v != self.version
        if self.op == "<":
            return v < self.version
        if self.op == "<=":
            return v <= self.version
        if self.op == ">":
            return v > self.version
        if self.op == ">=":
            return v >= self.version
        raise SemVerError(f"bilinmeyen karşılaştırıcı: {self.op!r}")


_PARTIAL_RE = re.compile(
    r"^(?P<major>0|[1-9][0-9]*|\*|x|X)"
    r"(?:\.(?P<minor>0|[1-9][0-9]*|\*|x|X)"
    r"(?:\.(?P<patch>0|[1-9][0-9]*|\*|x|X)"
    r"(?:-(?P<pre>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?)?)?$"
)

_TOKEN_RE = re.compile(r"^(<=|>=|==|!=|<|>|=|\^|~)?(.+)$")
_OP_SPACE_RE = re.compile(r"(<=|>=|==|!=|<|>|=|\^|~)\s+")


def _is_wild(part: str | None) -> bool:
    return part is None or part in ("*", "x", "X")


def _parse_partial(raw: str) -> tuple[int | None, int | None, int | None, tuple[Union[int, str], ...]]:
    m = _PARTIAL_RE.match(raw)
    if not m:
        raise SemVerError(f"geçersiz sürüm ifadesi: {raw!r}")
    maj_s, min_s, pat_s, pre_s = m.group("major"), m.group("minor"), m.group("patch"), m.group("pre")
    maj = None if _is_wild(maj_s) else int(maj_s)
    mn = None if _is_wild(min_s) else int(min_s)
    pat = None if _is_wild(pat_s) else int(pat_s)
    if maj is None and (mn is not None or pat is not None):
        raise SemVerError(f"geçersiz joker sürüm: {raw!r}")
    if mn is None and pat is not None:
        raise SemVerError(f"geçersiz joker sürüm: {raw!r}")
    if pre_s is not None and (maj is None or mn is None or pat is None):
        raise SemVerError(f"joker sürümde ön-sürüm kullanılamaz: {raw!r}")
    pre = _parse_prerelease(pre_s) if pre_s is not None else ()
    return maj, mn, pat, pre


def _expand_token(token: str) -> list[_Comparator]:
    m = _TOKEN_RE.match(token)
    if not m:
        raise SemVerError(f"geçersiz aralık parçası: {token!r}")
    op = m.group(1) or "="
    if op == "==":
        op = "="
    raw_ver = m.group(2)
    maj, mn, pat, pre = _parse_partial(raw_ver)
    has_pre = bool(pre)

    if op == "^":
        if maj is None:
            return [_Comparator(">=", Version(0, 0, 0))]
        lo = Version(maj, mn or 0, pat or 0, pre)
        if maj > 0:
            hi = _pre_floor(maj + 1, 0, 0)
        elif mn is None:
            hi = _pre_floor(1, 0, 0)
        elif mn > 0:
            hi = _pre_floor(0, mn + 1, 0)
        elif pat is None:
            hi = _pre_floor(0, 1, 0)
        else:
            hi = _pre_floor(0, 0, pat + 1)
        return [_Comparator(">=", lo, explicit_pre=has_pre), _Comparator("<", hi)]

    if op == "~":
        if maj is None:
            return [_Comparator(">=", Version(0, 0, 0))]
        lo = Version(maj, mn or 0, pat or 0, pre)
        if mn is None:
            hi = _pre_floor(maj + 1, 0, 0)
        else:
            hi = _pre_floor(maj, mn + 1, 0)
        return [_Comparator(">=", lo, explicit_pre=has_pre), _Comparator("<", hi)]

    if op == "=":
        if maj is None:
            return [_Comparator(">=", Version(0, 0, 0))]
        if mn is None:
            return [_Comparator(">=", Version(maj, 0, 0)), _Comparator("<", _pre_floor(maj + 1, 0, 0))]
        if pat is None:
            return [_Comparator(">=", Version(maj, mn, 0)), _Comparator("<", _pre_floor(maj, mn + 1, 0))]
        return [_Comparator("=", Version(maj, mn, pat, pre), explicit_pre=has_pre)]

    if op == "!=":
        if maj is None or mn is None or pat is None:
            raise SemVerError(f"'!=' tam sürüm ister: {token!r}")
        return [_Comparator("!=", Version(maj, mn, pat, pre), explicit_pre=has_pre)]

    if op == ">=":
        if maj is None:
            return [_Comparator(">=", Version(0, 0, 0))]
        return [_Comparator(">=", Version(maj, mn or 0, pat or 0, pre), explicit_pre=has_pre)]

    if op == ">":
        if maj is None:
            return [_Comparator("<", Version(0, 0, 0))]  # hiçbir şeyle eşleşmez
        if mn is None:
            return [_Comparator(">=", Version(maj + 1, 0, 0))]
        if pat is None:
            return [_Comparator(">=", Version(maj, mn + 1, 0))]
        return [_Comparator(">", Version(maj, mn, pat, pre), explicit_pre=has_pre)]

    if op == "<":
        if maj is None:
            return [_Comparator("<", Version(0, 0, 0))]
        if mn is None:
            return [_Comparator("<", _pre_floor(maj, 0, 0))]
        if pat is None:
            return [_Comparator("<", _pre_floor(maj, mn, 0))]
        v = Version(maj, mn, pat, pre) if has_pre else _pre_floor(maj, mn, pat)
        return [_Comparator("<", v, explicit_pre=has_pre)]

    if op == "<=":
        if maj is None:
            return [_Comparator(">=", Version(0, 0, 0))]
        if mn is None:
            return [_Comparator("<", _pre_floor(maj + 1, 0, 0))]
        if pat is None:
            return [_Comparator("<", _pre_floor(maj, mn + 1, 0))]
        return [_Comparator("<=", Version(maj, mn, pat, pre), explicit_pre=has_pre)]

    raise SemVerError(f"bilinmeyen operatör: {token!r}")


class Range:
    """SemVer sürüm aralığı. `||` = VEYA, boşluk/virgül = VE."""

    def __init__(self, spec: str) -> None:
        if not isinstance(spec, str) or not spec.strip():
            raise SemVerError(f"boş veya geçersiz sürüm aralığı: {spec!r}")
        self.spec = spec.strip()
        clauses: list[tuple[_Comparator, ...]] = []
        for raw_clause in self.spec.split("||"):
            clause_str = raw_clause.strip()
            if not clause_str:
                raise SemVerError(f"boş '||' dalı: {spec!r}")
            normalized = _OP_SPACE_RE.sub(r"\1", clause_str.replace(",", " "))
            tokens = [t for t in normalized.split() if t]
            if not tokens:
                raise SemVerError(f"geçersiz aralık dalı: {spec!r}")
            comps: list[_Comparator] = []
            for tok in tokens:
                comps.extend(_expand_token(tok))
            clauses.append(tuple(comps))
        self._clauses = tuple(clauses)

    @classmethod
    def parse(cls, spec: str) -> "Range":
        return cls(spec)

    def satisfies(self, version: Union[str, Version], *, pre: bool = False) -> bool:
        v = version if isinstance(version, Version) else Version.parse(version)
        for comps in self._clauses:
            if not all(c.matches(v) for c in comps):
                continue
            if v.is_prerelease and not pre:
                # Ön-sürüm yalnız aynı (major, minor, patch) üzerinde açık ön-sürüm belirtilmişse eşleşir
                if not any(c.explicit_pre and c.version.core == v.core for c in comps):
                    continue
            return True
        return False

    def __contains__(self, version: Union[str, Version]) -> bool:
        return self.satisfies(version)

    def __str__(self) -> str:
        return self.spec

    def __repr__(self) -> str:
        return f"Range({self.spec!r})"


def parse_version(version: Union[str, Version], *, allow_v: bool = False) -> Version:
    return version if isinstance(version, Version) else Version.parse(version, allow_v=allow_v)


def parse_range(spec: Union[str, Range]) -> Range:
    return spec if isinstance(spec, Range) else Range(spec)


def satisfies(version: Union[str, Version], spec: Union[str, Range], *, pre: bool = False) -> bool:
    return parse_range(spec).satisfies(parse_version(version), pre=pre)


def sort_versions(versions: Iterable[Union[str, Version]], *, reverse: bool = False) -> list[Version]:
    return sorted((parse_version(v) for v in versions), reverse=reverse)


def max_satisfying(
    versions: Iterable[Union[str, Version]],
    spec: Union[str, Range],
    *,
    pre: bool = False,
) -> Version | None:
    rng = parse_range(spec)
    matched = [v for v in (parse_version(x) for x in versions) if rng.satisfies(v, pre=pre)]
    return max(matched) if matched else None


__all__ = [
    "SemVerError",
    "Version",
    "Range",
    "parse_version",
    "parse_range",
    "satisfies",
    "max_satisfying",
    "sort_versions",
]
