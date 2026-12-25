# Üç Depolu Mimari

Spectra ekosistemi **GPL-3.0** lisanslı üç resmî stabil depodan oluşur (geliştirme/entegrasyon `spectra-workspace-private` monoreposunda yapılır):

| Depo | Rol | Sözleşme |
|---|---|---|
| `SIRIUS-B1T3/spectra` | Çekirdek runtime, CLI, şablonlar, `@spectra/api` | `core/probe.py`, `core/tools.py` |
| `SIRIUS-B1T3/spectra-devkit` | Prism çalışma zamanı gözlemcisi + UI + VS Code eklentisi | `tool.json` + `probe` protokolü |
| `SIRIUS-B1T3/spectra-modules` | Resmî modül deposu (`modules/system/` vb., GitHub Pages) | `index.json` + deterministik zip |
