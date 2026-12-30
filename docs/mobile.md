# Mobil Destek (Android & iOS)

Spectra **v0.6.1+** ile mevcut Python backend + WebView frontend mimarisi, sıfır dış bağımlılıkla çalışan `MobileWebViewDriver` üzerinden mobil platformlara (öncelikli olarak **Android / Chaquopy + WebView**) taşınmıştır.

## Mimari Özeti

Masaüstünde Spectra `app://` / `res://` özel şemalarını yerel WebView sürücülerine (WebKitGTK, WebView2, WKWebView) bağlar. Mobilde ise `MobileWebViewDriver`:

1. Yalnızca `127.0.0.1` (loopback) üzerinde rastgele boş bir portta gömülü bir HTTP sunucusu başlatır.
2. Her oturum için kriptografik bir token (`secrets.token_urlsafe(24)`) üretir; `/__rpc` (POST) ve `/__events` (SSE) uç noktaları bu token olmadan reddedilir.
3. `index.html` içine `injected_bridge.js` köprüsünü otomatik enjekte eder; böylece frontend'deki `invoke()`, `listen()` ve `resUrl()` çağrıları masaüstüyle birebir aynı şekilde çalışır.
4. `FW_DATA_DIR` ortam değişkenini kullanarak uygulamanın mobil sandbox veri dizinine (`context.filesDir`) yazmasını sağlar.

## CLI Komutları

```bash
# 1. Mobil geliştirme ortamını denetle (JDK, Android SDK, Gradle)
spectra mobile doctor

# 2. Projeye Android Gradle + Kotlin + Chaquopy kabuğunu oluştur
spectra mobile init android

# 3. backend/, frontend/ ve spectra çekirdeğini Android projesine eşitle
spectra mobile sync android

# 4. Android APK derle (varsayılan: debug; release için --release)
spectra mobile build android
spectra mobile build android --release

# 5. Derle, bağlı telefona/emülatöre yükle ve başlat (Android Studio Run gibi)
spectra mobile run android

# 6. Bilgisayardaki dev sunucusuna bağlanarak UI Hot Reload ile çalıştır (adb reverse)
spectra mobile run android --dev-url http://127.0.0.1:5173
```

## Android İzinleri (`AndroidManifest.xml`)

İzinler tek doğruluk kaynağı olarak `mobile/android/app/src/main/AndroidManifest.xml` dosyasında yönetilir (`spectra mobile sync` bu dosyayı ezmez). Örneğin parmak izi / biyometrik doğrulama için:

```xml
<uses-permission android:name="android.permission.USE_BIOMETRIC" />
```

Çalışma anında Python/JS tarafında `permissions` modülüyle hem kısa adları (`camera`, `biometric`, `bluetooth`, `nfc`, `vibrate`) hem de herhangi bir ham `android.permission.*` dizesini sorgulayabilirsiniz.

## Üretilen Android Yapısı (`mobile/android/`)

`spectra mobile init android` aşağıdaki hazır iskeleti oluşturur:

- `settings.gradle.kts`, `build.gradle.kts`, `app/build.gradle.kts` (Chaquopy Python eklentisi yapılandırılmış)
- `app/src/main/java/.../MainActivity.kt` — Arka plan thread'inde Python'u başlatır, `FW_DRIVER=android` ve `FW_DATA_DIR` değerlerini verir, `MobileWebViewDriver`'ın loopback URL'sini Android `WebView` içinde açar.
- `app/src/main/res/xml/network_security_config.xml` — Yalnızca `127.0.0.1` ve `localhost` için yerel cleartext HTTP izni verir (dış ağda HTTPS zorunluluğu korunur).
- `app/src/main/python/` — `spectra mobile sync android` komutuyla uygulamanın `backend/`, `frontend/` ve `spectra/` dosyalarının kopyalandığı klasör.

## Masaüstü ve Mobil Ortak Modüller

Resmi `spectra-modules` deposundaki modüller sıfır dış bağımlılıkla hem masaüstünde hem mobilde çalışacak şekilde tasarlanmıştır:

| Modül | Amaç |
|---|---|
| `device` | Platform (`android`/`ios`/`linux`/`windows`/`macos`), `is_mobile`, dil, saat dilimi, pil durumu |
| `cache` | `FW_DATA_DIR` uyumlu TTL destekli dosya önbelleği |
| `preferences` | `FW_DATA_DIR` uyumlu hafif anahtar-değer (JSON) kullanıcı tercihleri |
| `connectivity` | Çevrimiçi/çevrimdışı kontrolü, yerel IP ve hedef erişilebilirlik gecikmesi |
| `share` | Metin paylaşımı (Android Intent / masaüstü pano) ve güvenli URL açma |
| `permissions` | Kamera, konum, mikrofon, depolama ve bildirim izin durumu sorgulama |

Örnek kurulum:

```bash
spectra add device preferences connectivity share permissions cache
```

## Sürücü Seçimi (`FW_DRIVER`)

Spectra normalde işletim sistemine göre uygun sürücüyü otomatik seçer. Masaüstünde mobil sürücüyü test etmek isterseniz:

```bash
FW_DRIVER=mobile spectra dev
```

Bu modda uygulama yerel tarayıcıdan erişilebilen loopback URL'sini (token dahil) konsola basar.
