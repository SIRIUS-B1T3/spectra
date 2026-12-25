# Modül Deposu (Registry)

Spectra modülleri `spectra.json` (gereksinimler) ve `spectra.lock` (kesin sürüm + arşiv/ağaç SHA-256) ile yönetilir.

```bash
spectra add system@^1.1.0
spectra restore --locked
spectra modules list | outdated | search | verify
spectra build --locked
```

## Güvenlik Modeli ve Sınırlar
- **İlk kaynak kazanır (dependency confusion koruması):** Bir modül kimliği yalnızca onu içeren ilk kaynaktan alınır.
- **Değişmezlik:** Yayınlanmış bir `(id, sürüm)` içeriği değiştirilemez (`ImmutabilityError`).
- **Çalışma anı doğrulaması (`modules.verify`):** `lock-only` (varsayılan) | `strict` | `off`. Derlemede dağıtılan modüllerin ağaç SHA-256 özeti gömülü `modules.lock.json` içine yazılır; kurcalanan modül açılışta reddedilir.
- **Sınır:** Şu an doğrulama SHA-256 tabanlıdır; kriptografik imza (minisign/sigstore) sonraki aşamadadır.
