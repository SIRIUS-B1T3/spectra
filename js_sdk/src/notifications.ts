import { invoke, listen } from "./rpc";

export interface NotifyOptions {
  body?: string;
  /** Aynı tag'li bildirim öncekinin yerini alır; tıklama olayında geri gelir. */
  tag?: string;
  data?: unknown;
  urgency?: "low" | "normal" | "critical";
  silent?: boolean;
}
export interface NotificationClick { id: number; tag: string | null; data: unknown }

/** Yerel (OS) bildirimi gösterir. Dönen değer: gösterildi mi. (Web `Notification` API'si de aynı yere yönlendirilir.) */
export const notify = (title: string, opts: NotifyOptions = {}): Promise<boolean> =>
  invoke("app.notify" as any, { title, ...opts } as any) as Promise<boolean>;

export const onNotificationClick = (cb: (p: NotificationClick) => void): (() => void) => listen<NotificationClick>("notification-click", cb);

export interface TrayItem { id?: string; label?: string; enabled?: boolean; separator?: boolean }
export interface Capabilities { notifications: boolean; tray: boolean; closeToTray: boolean; platform: string }

/** Sistem tepsisi. Yerleşik öğe id'leri: "show" (pencereyi göster), "quit" (çık). */
export const tray = {
  setMenu: (items: TrayItem[]): Promise<boolean> => invoke("tray.setMenu" as any, { items } as any) as Promise<boolean>,
  setTooltip: (text: string): Promise<boolean> => invoke("tray.setTooltip" as any, { text } as any) as Promise<boolean>,
  onEvent: (cb: (p: { event: "click" | "double-click" | "menu"; id: string | null }) => void): (() => void) => listen("tray", cb as any),
};

/** Uygulamadan gerçekten çıkar (close_to_tray açıkken pencere kapatma yalnızca gizler). */
export const quit = (): Promise<void> => invoke("app.quit" as any) as Promise<void>;
/** Platform yetenekleri: tepsi gerçekten var mı? (Yoksa "arka plana al" düğmesini göstermeyin.) */
export const capabilities = (): Promise<Capabilities> => invoke("app.capabilities" as any) as Promise<Capabilities>;
/** Pencere gizlendiğinde ("window-hidden") haber verir. */
export const onWindowHidden = (cb: () => void): (() => void) => listen("window-hidden", cb);
