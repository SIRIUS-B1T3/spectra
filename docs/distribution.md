# Dağıtım, Kurulum ve Güncelleme

## Kurulum
```bash
# Unix (Linux / macOS):
curl -fsSL https://github.com/SIRIUS-B1T3/spectra/releases/latest/download/install.sh | sh

# Yerel wheel dosyasından (yanında SHA256SUMS zorunlu):
python3 install/bootstrap.py --from-file spectra-0.5.0-py3-none-any.whl
```

## DevKit (Prism) Yönetimi
```bash
spectra devkit install                 # mevcut çekirdekle uyumlu en yeni sürüm
spectra devkit install --vsix          # VS Code eklentisiyle birlikte
spectra devkit link ../spectra-devkit/src
spectra devkit status
spectra devkit update
```

## Kendini Güncelleme
```bash
spectra self check
spectra self update
```
- Kaynak kod kopyasından çalışıyorken `self update` güvenlik gereği durur (`--force` ile aşılabilir).
- Her indirme `SHA256SUMS` ile doğrulanır, farklı ana makineye yönlendirmede `Authorization` başlığı düşürülür.
