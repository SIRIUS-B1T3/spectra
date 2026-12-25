/** Python ↔ JS köprüsü. Tipler `spectra typegen` ile `CommandMap` genişletilerek sertleşir. */

/** generated_api.d.ts tarafından `declare module` ile doldurulur. */
export interface CommandMap {}

export interface InvokeOptions { /** ms; aşılırsa Promise reddedilir */ timeout?: number }

type HasCommands = [keyof CommandMap] extends [never] ? false : true;
export type CommandName = HasCommands extends true ? keyof CommandMap & string : string;
type ParamsOf<K> = K extends keyof CommandMap ? CommandMap[K] extends { params: infer P } ? P : never : Record<string, unknown>;
type ResultOf<K> = K extends keyof CommandMap ? CommandMap[K] extends { result: infer R } ? R : never : unknown;
type InvokeArgs<K> = {} extends ParamsOf<K> ? [args?: ParamsOf<K>, opts?: InvokeOptions] : [args: ParamsOf<K>, opts?: InvokeOptions];

export class SpectraError extends Error {
  code: number; data?: unknown;
  constructor(message: string, code = -32000, data?: unknown) { super(message); this.name = "SpectraError"; this.code = code; this.data = data; }
}

interface Bridge {
  invoke(method: string, params?: unknown, opts?: InvokeOptions): Promise<unknown>;
  notify(method: string, params?: unknown): void;
  listen(name: string, cb: (payload: any) => void): () => void;
  emit(name: string, payload?: unknown): void;
  resolve(url: string): string;
}

export function bridge(): Bridge {
  const b = (globalThis as any).__spectra__ as Bridge | undefined;
  if (!b) throw new Error("[spectra] köprü yok: uygulama Spectra penceresi dışında çalışıyor olabilir.");
  return b;
}

/** Python'daki `@app.bind` fonksiyonunu çağırır. */
export function invoke<K extends CommandName>(cmd: K, ...rest: InvokeArgs<K>): Promise<ResultOf<K>> {
  const [args, opts] = rest as [unknown?, InvokeOptions?];
  return bridge().invoke(cmd, args ?? {}, opts) as Promise<ResultOf<K>>;
}

/** Python `app.emit(name, payload)` olaylarını dinler. Dönen fonksiyon aboneliği iptal eder. */
export function listen<T = unknown>(name: string, cb: (payload: T) => void): () => void { return bridge().listen(name, cb); }
export function once<T = unknown>(name: string, cb: (payload: T) => void): () => void {
  const off = listen<T>(name, (p) => { off(); cb(p); }); return off;
}
/** JS → Python olayı (`@app.on(name)`). */
export function emit(name: string, payload?: unknown): void { bridge().emit(name, payload); }

export const isSpectra = (): boolean => !!(globalThis as any).__spectra__;
