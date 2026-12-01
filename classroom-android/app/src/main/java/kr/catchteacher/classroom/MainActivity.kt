package kr.catchteacher.classroom

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.ViewGroup
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.SeekBar
import android.widget.TextView

/**
 * 처음 설정: 서버 주소 → 등록(웹의 등록 코드 화면) → '다른 앱 위에 표시' 권한 → 띠 시작.
 * 띠 위치·높이·투명도도 여기서 바꾼다. 화면 글은 한국어(CLAUDE.md).
 */
class MainActivity : Activity() {
    private lateinit var prefs: Prefs

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        render()
    }

    override fun onResume() {
        super.onResume()
        render()
    }

    private fun render() {
        val pad = (16 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        root.addView(TextView(this).apply { text = "서버 주소 (예: https://학교 서버 주소)"; textSize = 18f })
        val url = EditText(this).apply {
            setText(prefs.serverUrl)
            inputType = InputType.TYPE_TEXT_VARIATION_URI
        }
        root.addView(url)
        root.addView(button("저장") {
            val v = url.text.toString().trim()
            if (v.startsWith("https://")) prefs.serverUrl = v
            render()
        })
        if (prefs.serverUrl.isNotBlank()) {
            root.addView(button("칠판 등록·화면 확인") { openWeb(root) })
            if (!Settings.canDrawOverlays(this)) {
                root.addView(TextView(this).apply { text = "띠를 띄우려면 '다른 앱 위에 표시'를 허용해 주세요."; textSize = 16f })
                root.addView(button("권한 허용하러 가기") {
                    startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
                })
            } else {
                root.addView(button("띠 시작") { startForegroundService(Intent(this, OverlayService::class.java)) })
                root.addView(button("띠 멈추기") { stopService(Intent(this, OverlayService::class.java)) })
            }
            root.addView(TextView(this).apply { text = "띠 위치"; textSize = 16f })
            root.addView(RadioGroup(this).apply {
                orientation = RadioGroup.HORIZONTAL
                val top = RadioButton(context).apply { text = "위"; id = 1 }
                val bottom = RadioButton(context).apply { text = "아래"; id = 2 }
                addView(top); addView(bottom)
                check(if (prefs.tickerGravity == "top") 1 else 2)
                setOnCheckedChangeListener { _, id -> prefs.tickerGravity = if (id == 1) "top" else "bottom"; restartOverlay() }
            })
            root.addView(TextView(this).apply { text = "띠 높이"; textSize = 16f })
            root.addView(seek(40, 200, prefs.tickerHeightDp) { prefs.tickerHeightDp = it; restartOverlay() })
            root.addView(TextView(this).apply { text = "띠 불투명도"; textSize = 16f })
            root.addView(seek(30, 100, (prefs.tickerAlpha * 100).toInt()) { prefs.tickerAlpha = it / 100f; restartOverlay() })
        }
        setContentView(root)
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun openWeb(root: LinearLayout) {
        // 등록 코드는 웹의 기존 등록 화면(DeviceGate)에 넣는다. 쿠키는 오버레이의 WebView와 같은 저장소를 쓴다.
        val web = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = WebViewClient()
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
            loadUrl(prefs.classroomUrl)
        }
        root.addView(web)
    }

    private fun restartOverlay() {
        if (!Settings.canDrawOverlays(this)) return
        stopService(Intent(this, OverlayService::class.java))
        startForegroundService(Intent(this, OverlayService::class.java))
    }

    private fun button(label: String, onClick: () -> Unit) = Button(this).apply {
        text = label
        setOnClickListener { onClick() }
    }

    private fun seek(min: Int, max: Int, value: Int, onChange: (Int) -> Unit) = SeekBar(this).apply {
        this.max = max - min
        progress = value - min
        setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, fromUser: Boolean) = Unit
            override fun onStartTrackingTouch(s: SeekBar) = Unit
            override fun onStopTrackingTouch(s: SeekBar) = onChange(s.progress + min)
        })
    }
}
