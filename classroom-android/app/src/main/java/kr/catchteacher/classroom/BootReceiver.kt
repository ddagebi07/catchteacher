package kr.catchteacher.classroom

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Settings

/** 칠판을 켜면 띠를 다시 띄운다(권한과 서버 주소가 있을 때만). */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        if (!Settings.canDrawOverlays(context) || Prefs(context).serverUrl.isBlank()) return
        context.startForegroundService(Intent(context, OverlayService::class.java))
    }
}
