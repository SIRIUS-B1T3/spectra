import { bridge } from "./rpc";

/** `res://icons/logo.png` → platformda çalışan URL (Windows'ta https://res.localhost/…). <img src> için. */
export function resUrl(path: string): string {
  const p = path.startsWith("res://") ? path : `res://${path.replace(/^\/+/, "")}`;
  return bridge().resolve(p);
}
export async function fetchRes(path: string, init?: RequestInit): Promise<Response> {
  const r = await fetch(resUrl(path), init);
  if (!r.ok) throw new Error(`[spectra] ${path} yüklenemedi (HTTP ${r.status})`);
  return r;
}
export const readResText = async (path: string) => (await fetchRes(path)).text();
export const readResJson = async <T = unknown>(path: string) => (await fetchRes(path)).json() as Promise<T>;
export const readResBytes = async (path: string) => new Uint8Array(await (await fetchRes(path)).arrayBuffer());
