package kr.catchteacher.classroom

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.graphics.PixelFormat
import android.net.Uri
import android.os.IBinder
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient

/**
 * '다른 앱 위에 표시' 창 하나에 WebView를 붙여 /classroom을 띄운다(docs/EBOARD_PLAN.md 7.2).
 * - ticker: 화면 위·아래 띠. 띠 밖 터치는 아래 앱으로 넘긴다(FLAG_NOT_TOUCH_MODAL, FLAG_NOT_FOCUSABLE).
 * - full: 전체 화면. 웹의 '접기'로 띠로 돌아간다.
 * 칠판을 잠그지 않는다(사용자 지시 2026-12-01).
 */
class OverlayService : Service() {
    private lateinit var wm: WindowManager
    private lateinit var prefs: Prefs
    private var web: WebView? = null
    private var params: WindowManager.LayoutParams? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        wm = getSystemService(WINDOW_SERVICE) as WindowManager
        prefs = Prefs(this)
        startForeground(NOTIF_ID, notification())
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!Settings.canDrawOverlays(this) || prefs.serverUrl.isBlank()) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (web == null) attach() else applyMode(currentMode)
        return START_STICKY
    }

    private var currentMode = "ticker"

    @SuppressLint("SetJavaScriptEnabled")
    private fun attach() {
        val server = Uri.parse(prefs.serverUrl)
        val view = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            webViewClient = object : WebViewClient() {
                // 같은 서버 안에서만 이동한다(브리지를 다른 사이트에 주지 않음).
                override fun shouldOverrideUrlLoading(v: WebView, req: WebResourceRequest): Boolean =
                    req.url.host != server.host || req.url.scheme != server.scheme
            }
            addJavascriptInterface(BoardBridge(this@OverlayService), "CatchBoard")
            alpha = prefs.tickerAlpha
            loadUrl(prefs.classroomUrl)
        }
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            dp(prefs.tickerHeightDp),
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT,
        ).apply { gravity = if (prefs.tickerGravity == "top") Gravity.TOP else Gravity.BOTTOM }
        wm.addView(view, lp)
        web = view
        params = lp
    }

    /** 웹이 정한 모드로 창 크기를 바꾼다. */
    fun applyMode(mode: String) {
        currentMode = mode
        val v = web ?: return
        val lp = params ?: return
        if (mode == "full") {
            lp.height = WindowManager.LayoutParams.MATCH_PARENT
            lp.flags = WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL // 글자 입력이 없으므로 포커스는 필요 없지만 터치는 받는다
            v.alpha = 1f
        } else {
            lp.height = dp(prefs.tickerHeightDp)
            lp.flags = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
            lp.gravity = if (prefs.tickerGravity == "top") Gravity.TOP else Gravity.BOTTOM
            v.alpha = prefs.tickerAlpha
        }
        wm.updateViewLayout(v, lp)
    }

    override fun onDestroy() {
        web?.let { wm.removeView(it); it.destroy() }
        web = null
        super.onDestroy()
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, getString(R.string.notif_channel), NotificationManager.IMPORTANCE_MIN),
        )
        return Notification.Builder(this, CHANNEL)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(getString(R.string.notif_text))
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val CHANNEL = "overlay"
        private const val NOTIF_ID = 1
    }
}
