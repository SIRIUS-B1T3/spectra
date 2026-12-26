import { invoke, bridge } from "./rpc";

/** Pencere kontrolleri. Çerçevesiz pencerede HTML'e `data-py-drag-region` / `data-py-resize="se"` ekleyin. */
export const appWindow = {
  minimize: () => invoke("window.minimize" as any),
  maximize: () => invoke("window.maximize" as any),
  unmaximize: () => invoke("window.unmaximize" as any),
  toggleMaximize: () => invoke("window.toggleMaximize" as any),
  close: () => invoke("window.close" as any),
  fullscreen: (on = true) => invoke("window.fullscreen" as any, { on } as any),
  setTitle: (title: string) => invoke("window.setTitle" as any, { title } as any),
  setSize: (width: number, height: number) => invoke("window.setSize" as any, { width, height } as any),
  /** Pencereyi gizler (tepsi varsa arka planda çalışmaya devam eder). Tepsi yoksa geri dönüş yolu olmayabilir → `capabilities().tray` kontrol edin. */
  hide: () => invoke("window.hide" as any),
  show: () => invoke("window.show" as any),
  focus: () => invoke("window.focus" as any),
  isMaximized: () => invoke("window.isMaximized" as any) as Promise<boolean>,
  /** Aynı süreçte paylaşılan WebView ortamıyla ikincil pencere açar. */
  open: (o: { id: string; url?: string; title?: string; width?: number; height?: number; resizable?: boolean; decorations?: boolean; devtools?: boolean }) =>
    invoke("window.open" as any, o as any) as Promise<boolean>,
  closeId: (id: string) => invoke("window.closeId" as any, { id } as any) as Promise<boolean>,
  focusId: (id: string) => invoke("window.focusId" as any, { id } as any) as Promise<boolean>,
  list: () => invoke("window.list" as any) as Promise<string[]>,
};

/** Elle sürükleme: `onmousedown={nativeDrag}` (otomatik için data-py-drag-region yeterli). */
export function nativeDrag(e?: { screenX: number; screenY: number }): void {
  bridge().notify("window.startDrag", { screenX: e?.screenX ?? 0, screenY: e?.screenY ?? 0 });
}
export function nativeResize(edge: "n" | "s" | "e" | "w" | "ne" | "nw" | "se" | "sw"): void { bridge().notify("window.startResize", { edge }); }
