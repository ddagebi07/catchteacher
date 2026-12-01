package kr.catchteacher.classroom

import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.webkit.JavascriptInterface

/**
 * 웹(/classroom) ↔ 앱. 웹의 window.CatchBoard. 같은 서버 주소의 페이지에만 붙인다(OverlayService가 확인).
 * 이름과 함수는 web/src/pages/ClassroomPage.tsx의 Bridge와 같다.
 */
class BoardBridge(private val service: OverlayService) {
    private val main = Handler(Looper.getMainLooper())

    @JavascriptInterface
    fun setMode(mode: String) {
        if (mode != "full" && mode != "ticker") return
        main.post { service.applyMode(mode) }
    }

    @JavascriptInterface
    fun overlayGranted(): Boolean = Settings.canDrawOverlays(service)

    @JavascriptInterface
    fun appVersion(): String = BuildConfig.VERSION_NAME
}
