import asyncio
import sqlite3
from dataclasses import dataclass

from spectra import App, RpcError

try:                                   # üretim (paket) / geliştirme (script) iki çalışma biçimi
    from backend.generated_resources import Resources
except ImportError:
    from generated_resources import Resources

app = App()
db: sqlite3.Connection | None = None


@app.on_bootstrap
def bootstrap(ctx):
    """Webview render edilmeden ÖNCE: tek örnek kilidi + veritabanı ön yükleme."""
    global db
    if not ctx.single_instance():
        ctx.abort("uygulama zaten çalışıyor")
    ctx.data_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ctx.data_dir / "notes.db", check_same_thread=False)
    db.executescript(app.read_resource_text(Resources.SCHEMA_SQL))     # res:// RAM'den okunur


@app.bind
def greet(name: str, excited: bool = False) -> str:
    """Kullanıcıyı selamlar (tip doğrulaması: name string olmak zorunda)."""
    return f"Merhaba {name}" + ("!" if excited else ".")


@dataclass
class Note:
    id: int
    body: str


@app.bind
def add_note(body: str) -> Note:
    if not body.strip(): raise RpcError("Boş not eklenemez", code=1001)
    cur = db.execute("INSERT INTO notes(body) VALUES (?)", (body,)); db.commit()
    return Note(cur.lastrowid, body)


@app.bind
def list_notes() -> list[Note]:
    return [Note(*r) for r in db.execute("SELECT id, body FROM notes ORDER BY id DESC LIMIT 50")]


@app.bind
async def countdown(seconds: int = 3) -> str:
    """Asenkron handler + Python → JS olayları."""
    for i in range(seconds, 0, -1):
        app.emit("tick", {"left": i}); await asyncio.sleep(1)
    return "bitti"


@app.on("tray")
def on_tray(p):
    """Tepsi olayları: {"event": "click"|"double-click"|"menu", "id": menü öğesi}. show/quit yerleşiktir."""
    if p["event"] == "menu" and p["id"] == "ping":
        app.notify("Merhaba", "Tepsi menüsünden gönderildi", tag="ping")


@app.on("notification-click")
def on_notification_click(p):
    print("bildirim tıklandı:", p)


@app.on("ui-ready")
def ui_ready(payload):
    print("UI hazır:", payload)


if __name__ == "__main__":
    raise SystemExit(app.run())
