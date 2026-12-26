import { invoke } from "./rpc";

export interface FileFilter { name: string; exts: string[] }
export interface PickOptions { title?: string; filters?: FileFilter[]; /** Başlangıç dizini ya da dosya yolu */ default?: string }
export interface SystemInfo { os: string; os_version: string; arch: string; python: string; desktop: string; session: string; locale: string; hostname: string }

/** Yerel (OS) diyaloglar ve sistem etkileşimi. Dosya seçiciler GERÇEK dosya yolunu döner (tarayıcı <input type=file> vermez). */
export const system = {
  /** Tek dosya seç. İptalde null. */
  pickFile: (o: PickOptions = {}) => invoke("system.pick_file" as any, o as any) as Promise<string | null>,
  /** Birden çok dosya seç. İptalde []. */
  pickFiles: (o: PickOptions = {}) => invoke("system.pick_files" as any, o as any) as Promise<string[]>,
  pickFolder: (o: { title?: string; default?: string } = {}) => invoke("system.pick_folder" as any, o as any) as Promise<string | null>,
  /** Kaydetme yolu seç (dosya henüz var olmayabilir). */
  saveFile: (o: PickOptions = {}) => invoke("system.save_file" as any, o as any) as Promise<string | null>,
  /** Yerel OS mesaj kutusu (0 MB WebView yükü). */
  alert: (title: string, message: string, kind: "info" | "warn" | "error" = "info") =>
    invoke("system.alert" as any, { title, message, kind } as any) as Promise<boolean>,
  /** Yerel OS Evet/Hayır onay kutusu (0 MB WebView yükü). */
  confirm: (title: string, message: string, kind: "info" | "warn" | "error" = "info") =>
    invoke("system.confirm" as any, { title, message, kind } as any) as Promise<boolean>,
  /** Varsayılan tarayıcıda aç. Yalnız http(s)/mailto. */
  openUrl: (url: string) => invoke("system.open_url" as any, { url } as any) as Promise<boolean>,
  /** Dosya/klasörü varsayılan uygulamayla aç. Çalıştırılabilir/betik dosyaları engellidir (config: system.allow_open_executables). */
  openPath: (path: string) => invoke("system.open_path" as any, { path } as any) as Promise<boolean>,
  /** Dosya yöneticisinde göster. */
  reveal: (path: string) => invoke("system.reveal" as any, { path } as any) as Promise<boolean>,
  /** home, temp, desktop, documents, downloads, music, pictures, videos, app_data */
  paths: () => invoke("system.paths" as any) as Promise<Record<string, string>>,
  clipboard: {
    read: () => invoke("system.clipboard_read" as any) as Promise<string>,
    write: (text: string) => invoke("system.clipboard_write" as any, { text } as any) as Promise<boolean>,
  },
  info: () => invoke("system.info" as any) as Promise<SystemInfo>,
};

export interface PackageStatus { name: string; module: string; version: string | null; source: "bundled" | "user" | "venv" | null; loaded: boolean }
export interface PackageUpdate { name: string; module: string; version: string; previous: string | null; restart_required: boolean; path: string }

/** Derlenmeyen harici Python paketleri (config: packages.external) — yeniden derlemeden güncellenir. */
export const packages = {
  list: () => invoke("packages.list" as any) as Promise<PackageStatus[]>,
  check: (name: string) => invoke("packages.check" as any, { name } as any) as Promise<{ name: string; installed: string | null; latest: string; update_available: boolean }>,
  /** PyPI'den indirir (sha256 doğrulamalı). `restart_required` true ise yeni sürüm uygulama yeniden başlayınca etkin olur. */
  update: (name: string, version?: string) => invoke("packages.update" as any, { name, version } as any) as Promise<PackageUpdate>,
};

/** Yüklü modüller ve kaynakları (builtin | user | app …). */
export const modules = () => invoke("spectra.modules" as any) as Promise<{ id: string; version: string; source: string; path: string | null }[]>;
