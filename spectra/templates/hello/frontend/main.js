// Spectra, sayfaya `window.__spectra__` köprüsünü ekler (ek paket gerekmez).
const bridge = window.__spectra__;
const msg = document.getElementById("msg");

async function greet() {
  if (!bridge) { msg.textContent = "Spectra köprüsü yok (sayfa bir Spectra penceresinde açılmamış)."; return; }
  try { msg.textContent = await bridge.invoke("hello", { name: "dünya" }); }
  catch (e) { msg.textContent = "Backend'e ulaşılamadı: " + e.message; }
}

document.getElementById("again").addEventListener("click", greet);
greet();
