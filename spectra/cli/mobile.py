"""Mobil proje iskeleti ve paketleme yardımcıları (`spectra mobile init|sync|build|doctor`)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..core.config import Config, find_config_file
from .compiler import BuildContext, assemble_blob

_SETTINGS_GRADLE = """\
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "__APP_NAME__"
include(":app")
"""

_ROOT_BUILD_GRADLE = """\
plugins {
    id("com.android.application") version "8.7.2" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("com.chaquo.python") version "16.0.0" apply false
}
"""

_APP_BUILD_GRADLE = """\
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "__APP_ID__"
    compileSdk = 35

    defaultConfig {
        applicationId = "__APP_ID__"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "__APP_VERSION__"
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

chaquopy {
    defaultConfig {
        version = "3.12"
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.webkit:webkit:1.12.1")
}
"""

_MANIFEST_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.INTERNET" />

    <application
        android:allowBackup="true"
        android:label="__APP_NAME__"
        android:networkSecurityConfig="@xml/network_security_config"
        android:theme="@style/Theme.AppCompat.DayNight.NoActionBar">
        <activity
            android:name=".MainActivity"
            android:configChanges="orientation|screenSize|keyboardHidden"
            android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""

_NET_SEC_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <domain-config cleartextTrafficPermitted="true">
        <domain includeSubdomains="false">127.0.0.1</domain>
    </domain-config>
</network-security-config>
"""

_MAIN_ACTIVITY_KT = """\
package __APP_ID__

import android.annotation.SuppressLint
import android.os.Bundle
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {
    private lateinit var webView: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }

        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            webViewClient = WebViewClient()
            webChromeClient = WebChromeClient()
        }
        setContentView(webView)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })

        val dataDir = filesDir.absolutePath
        thread(start = true, isDaemon = true, name = "spectra-boot") {
            val py = Python.getInstance()
            val entry = py.getModule("spectra_android_entry")
            val url = entry.callAttr("start", dataDir).toString()
            runOnUiThread { webView.loadUrl(url) }
        }
    }
}
"""

_ANDROID_ENTRY_PY = """\
\"\"\"Spectra Android gömülü Python giriş noktası (Chaquopy).\"\"\"
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

_STARTED = False
_LOCK = threading.Lock()


def start(data_dir: str) -> str:
    global _STARTED
    with _LOCK:
        if not _STARTED:
            here = Path(__file__).resolve().parent
            os.environ["FW_MODE"] = "prod"
            os.environ["FW_DRIVER"] = "android"
            os.environ["FW_APP_DIR"] = str(here)
            os.environ["FW_DATA_DIR"] = data_dir
            bundle = here / "app_bundle.zip"
            if bundle.is_file():
                os.environ["FW_EXE_PATH"] = str(bundle)

            def _run():
                from backend import main as _m
                _m.app.run(driver="android")

            threading.Thread(target=_run, daemon=True, name="spectra-app").start()
            _STARTED = True

    deadline = time.time() + 15.0
    while time.time() < deadline:
        url = os.environ.get("FW_MOBILE_URL", "")
        if url:
            return url
        time.sleep(0.05)
    raise RuntimeError("Spectra Android köprüsü 15 sn içinde başlamadı")
"""


def _safe_android_id(raw: str) -> str:
    parts = [re.sub(r"[^a-z0-9_]", "", p.lower()) for p in (raw or "com.example.app").split(".")]
    parts = [p if (p and p[0].isalpha()) else f"a{p}" for p in parts if p]
    return ".".join(parts) if len(parts) >= 2 else "com.spectra.app"


def init_android(root: Path, *, overwrite: bool = False) -> Path:
    """`mobile/android/` altında Gradle + Kotlin + Chaquopy Android projesi üretir."""
    cfg = Config.load(find_config_file(root))
    app_id = _safe_android_id(str(cfg.get("app.id") or "com.spectra.app"))
    app_name = str(cfg.get("app.name") or "SpectraApp")
    app_ver = str(cfg.get("app.version") or "0.1.0")
    out = root / "mobile" / "android"
    pkg_dir = out / "app" / "src" / "main" / "java" / Path(*app_id.split("."))
    py_dir = out / "app" / "src" / "main" / "python"
    xml_dir = out / "app" / "src" / "main" / "res" / "xml"
    for d in (pkg_dir, py_dir, xml_dir):
        d.mkdir(parents=True, exist_ok=True)

    subs = lambda s: s.replace("__APP_ID__", app_id).replace("__APP_NAME__", app_name).replace("__APP_VERSION__", app_ver)
    files = {
        out / "settings.gradle.kts": subs(_SETTINGS_GRADLE),
        out / "build.gradle.kts": _ROOT_BUILD_GRADLE,
        out / "app" / "build.gradle.kts": subs(_APP_BUILD_GRADLE),
        out / "app" / "src" / "main" / "AndroidManifest.xml": subs(_MANIFEST_XML),
        xml_dir / "network_security_config.xml": _NET_SEC_XML,
        pkg_dir / "MainActivity.kt": subs(_MAIN_ACTIVITY_KT),
        py_dir / "spectra_android_entry.py": _ANDROID_ENTRY_PY,
    }
    for path, content in files.items():
        if overwrite or not path.exists():
            path.write_text(content, encoding="utf-8")
    return out


def sync_android(root: Path) -> dict[str, Any]:
    """VFS `app_bundle.zip`, `backend/` ve `spectra/` çekirdeğini `mobile/android/app/src/main/python/` içine kopyalar."""
    cfg = Config.load(find_config_file(root))
    out = init_android(root, overwrite=False)
    py_dir = out / "app" / "src" / "main" / "python"
    stage = root / "build" / "mobile-stage"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    ctx = BuildContext(root, cfg, stage)
    blob, manifest = assemble_blob(root, cfg, ctx)
    (py_dir / "app_bundle.zip").write_bytes(blob)

    ign = shutil.ignore_patterns("__pycache__", "*.pyc", ".venv", "node_modules", "tests", "templates", "js_sdk")
    be_dst = py_dir / "backend"
    shutil.rmtree(be_dst, ignore_errors=True)
    shutil.copytree(root / "backend", be_dst, ignore=ign)

    sp_src = Path(__file__).resolve().parents[1]
    sp_dst = py_dir / "spectra"
    shutil.rmtree(sp_dst, ignore_errors=True)
    shutil.copytree(sp_src, sp_dst, ignore=ign)

    shutil.rmtree(stage, ignore_errors=True)
    return {"android_dir": str(out), "bundle_bytes": len(blob), "files": len(manifest["files"])}


def mobile_doctor() -> dict[str, Any]:
    return {
        "java": shutil.which("java"),
        "gradle": shutil.which("gradle"),
        "adb": shutil.which("adb"),
        "android_home": os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"),
        "xcodebuild": shutil.which("xcodebuild"),
    }


def build_android(root: Path, *, release: bool = False) -> int:
    info = sync_android(root)
    android_dir = Path(info["android_dir"])
    gradlew = android_dir / ("gradlew.bat" if os.name == "nt" else "gradlew")
    gradle_cmd = str(gradlew) if gradlew.is_file() else shutil.which("gradle")
    doc = mobile_doctor()
    if not doc["java"] or not doc["android_home"] or not gradle_cmd:
        missing = [k for k, v in (("java", doc["java"]), ("ANDROID_HOME", doc["android_home"]), ("gradle", gradle_cmd)) if not v]
        print(f"✔ Android proje senkronize edildi → {android_dir} ({info['bundle_bytes'] / 1024:.1f} KiB)")
        print(f"uyarı: APK derlemesi için eksik araçlar: {', '.join(missing)}")
        print(f"  ipucu: Android Studio ile {android_dir} klasörünü açın veya ANDROID_HOME + gradle kurup tekrar çalıştırın.")
        return 0
    task = "assembleRelease" if release else "assembleDebug"
    r = subprocess.run([gradle_cmd, task], cwd=str(android_dir))
    return r.returncode


__all__ = ["init_android", "sync_android", "build_android", "mobile_doctor"]
