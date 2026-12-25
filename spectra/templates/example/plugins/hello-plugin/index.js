// Dinamik ESM: app://localhost/plugins/hello-plugin/index.js (bellekten yüklenir)
export async function mount(el, ctx) {
  const s = await ctx.invoke("status");
  el.innerHTML = `<b>🔌 ${ctx.id}</b><br><small>Python ${s.python} · ${s.os}</small>`;
}
