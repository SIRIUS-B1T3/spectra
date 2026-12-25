import { invoke, listen, emit } from "./rpc";

export interface PluginInfo { id: string; name: string; version: string; slots: string[]; ui_url: string | null }
export interface PluginContext {
  id: string;
  invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>;   // otomatik `plugin:<id>:` öneki
  listen: <T = unknown>(event: string, cb: (p: T) => void) => () => void;
  emit: (event: string, payload?: unknown) => void;
}
export interface PluginModule { mount(el: HTMLElement, ctx: PluginContext): void | (() => void) | Promise<void | (() => void)> }

/** `<div data-py-slot="sidebar">` yuvalarına eklenti UI'larını dinamik ESM import ile yükler. */
export async function mountPlugins(root: ParentNode = document): Promise<Record<string, Error>> {
  const failures: Record<string, Error> = {};
  const list = (await invoke("spectra.plugins" as any)) as unknown as PluginInfo[];
  for (const p of list) {
    if (!p.ui_url) continue;
    try {
      const mod = (await import(/* @vite-ignore */ p.ui_url)) as PluginModule;
      const ctx: PluginContext = {
        id: p.id,
        invoke: (c, a) => invoke(`plugin:${p.id}:${c}` as any, a as any) as Promise<unknown>,
        listen: (e, cb) => listen(`plugin:${p.id}:${e}`, cb), emit: (e, pl) => emit(`plugin:${p.id}:${e}`, pl),
      };
      for (const slot of p.slots) for (const el of Array.from(root.querySelectorAll<HTMLElement>(`[data-py-slot="${slot}"]`))) {
        const host = document.createElement("div"); host.dataset.pyPlugin = p.id; el.appendChild(host); await mod.mount(host, ctx);
      }
    } catch (e) { failures[p.id] = e as Error; console.error(`[spectra] plugin '${p.id}' yüklenemedi`, e); }
  }
  return failures;
}
