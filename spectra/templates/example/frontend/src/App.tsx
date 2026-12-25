import { useEffect, useState } from "react";
import { appWindow, invoke, listen, mountPlugins, SpectraError } from "@spectra/api";
import { resUrl } from "@spectra/api";
import { Resources } from "./generated_resources";
import { capabilities, notify, onNotificationClick, onWindowHidden, system } from "@spectra/api";

export default function App() {
  const [name, setName] = useState("Konya");
  const [greeting, setGreeting] = useState("");
  const [note, setNote] = useState("");
  const [notes, setNotes] = useState<{ id: number; body: string }[]>([]);
  const [tick, setTick] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [canTray, setCanTray] = useState(false);
  const [clicked, setClicked] = useState("");
  const [picked, setPicked] = useState<string | null>(null);

  const refresh = () => invoke("list_notes").then(setNotes);
  useEffect(() => {
    refresh();
    mountPlugins();                                         // <div data-py-slot="sidebar"> yuvaları
    capabilities().then((c) => setCanTray(c.tray));
    const offs = [listen<{ left: number }>("tick", (p) => setTick(p.left)),
                  onNotificationClick((p) => setClicked(`bildirim tıklandı (tag: ${p.tag})`)), onWindowHidden(() => console.log("arka plana alındı"))];
    return () => offs.forEach((f) => f());
  }, []);

  return (
    <div className="shell">
      {/* data-py-drag-region: OS-native sürükleme; çift tık = büyüt/geri al */}
      <div className="titlebar" data-py-drag-region>
        <img src={resUrl(Resources.LOGO_PNG)} alt="" />
        <span className="grow">Hello Spectra</span>
        <button onClick={() => appWindow.minimize()}>—</button>
        <button onClick={() => appWindow.toggleMaximize()}>▢</button>
        <button className="close" onClick={() => appWindow.close()}>✕</button>
      </div>
      <div className="body">
        <main>
          <div className="card">
            <input value={name} onChange={(e) => setName(e.target.value)} />
            <button className="btn" onClick={async () => setGreeting(await invoke("greet", { name, excited: true }))}>Selamla</button>
            <p>{greeting}</p>
            {/* Aşağıdaki çağrı bilerek hatalı tip gönderir → dev modunda kırmızı modal çıkar */}
            <button className="btn" onClick={() => (invoke as any)("greet", { name: 42 }).catch(() => {})}>Hatalı çağrı (dev overlay)</button>
          </div>
          <div className="card">
            <input value={note} placeholder="not…" onChange={(e) => setNote(e.target.value)} />
            <button className="btn" onClick={async () => {
              try { await invoke("add_note", { body: note }); setNote(""); setError(""); refresh(); }
              catch (e) { setError((e as SpectraError).message); }
            }}>Ekle</button>
            {error && <p className="err">{error}</p>}
            <ul>{notes.map((n) => <li key={n.id}>{n.body}</li>)}</ul>
          </div>
          <div className="card">
            {/* Yerel dosya diyaloğu: tarayıcının <input type=file>'ından farklı olarak GERÇEK dosya yolunu verir */}
            <button className="btn" onClick={async () => setPicked(await system.pickFile({ title: "Bir resim seç", filters: [{ name: "Resim", exts: ["png", "jpg", "jpeg"] }] }))}>Dosya seç</button>
            <small> {picked ?? "(seçilmedi)"}</small>
          </div>
          <div className="card">
            <button className="btn" onClick={() => notify("Merhaba!", { body: "Yerel bildirim · " + new Date().toLocaleTimeString(), tag: "demo" })}>Bildirim gönder</button>
            {/* Tepsi yoksa pencere gizlenince geri dönüş yolu olmaz → düğmeyi yalnızca destek varsa göster */}
            {canTray && <button className="btn" onClick={() => appWindow.hide()}>Arka plana al</button>}
            <small> {clicked}</small>
          </div>
          <div className="card">
            <button className="btn" onClick={() => invoke("countdown", { seconds: 3 })}>Geri sayım (async + olay)</button>
            <span> {tick !== null && `kalan: ${tick}`}</span>
          </div>
        </main>
        <aside><div className="card"><small>plugin slot: sidebar</small><div data-py-slot="sidebar" /></div></aside>
      </div>
    </div>
  );
}
