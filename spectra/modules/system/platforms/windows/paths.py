"""Windows: SHGetKnownFolderPath ile bilinen klasörler (kullanıcı taşımış/yeniden adlandırmış olsa da doğru yolu verir)."""
from __future__ import annotations

import uuid
from pathlib import Path

_WIN_GUID = {"desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
             "downloads": "374DE290-123F-4565-9164-39C4925E467B", "music": "4BD8D571-6D19-48D3-BE97-422220080E43",
             "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB", "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC"}


def _known_folder(name: str, home: Path) -> str:
    try:
        import ctypes
        g = uuid.UUID(_WIN_GUID[name]); b = g.bytes_le
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(b); ptr = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0 and ptr.value:
            val = ptr.value; ctypes.windll.ole32.CoTaskMemFree(ptr); return val
    except Exception:
        pass
    return str(home / name.capitalize() if name != "videos" else home / "Videos")


def standard_dirs(home: Path) -> dict[str, str]:
    return {n: _known_folder(n, home) for n in _WIN_GUID}
