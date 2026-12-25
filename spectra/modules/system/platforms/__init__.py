"""Platforma özgü `system` modülü uygulamaları.

Her alt paket (`linux`, `windows`, `macos`) AYNI saf-fonksiyon sözleşmesini uygular (bkz. her paketin kendi
`__init__.py`'si). Üst düzey `clipboard.py` / `dialogs.py` / `paths.py` / `shell.py` dosyaları, hangi alt paketin
çağrılacağına çalışma anında `sys.platform` (ya da diyaloglar için test tarafından ezilebilen `_sys()`) ile karar
verir; platforma özgü KOD burada, platform seçim MANTIĞI üstte kalır. Böylece örn. yalnız Linux'a özgü bir XDG/Wayland
düzeltmesi Windows/macOS uygulamalarını hiç etkilemez ve derleyici (Nuitka) tek bir dosyada if/elif yerine net
modül sınırları görür.

Yeni bir platform eklemek için: bu paket altına aynı dört dosyayı (clipboard.py, dialogs.py, paths.py, shell.py)
içeren bir alt paket açıp üst düzey dispatcher'lara bir eşleme satırı eklemek yeterlidir.
"""
from __future__ import annotations
