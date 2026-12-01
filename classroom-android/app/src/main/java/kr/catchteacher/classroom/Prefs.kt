package kr.catchteacher.classroom

import android.content.Context

/**
 * 칠판마다 바꾸는 설정(명세 5.0: 세부 사항은 사용자가 설정). 학교 공통 기본값은 서버(관리 화면)에 두고,
 * 여기 값이 있으면 이 칠판에서 덮어쓴다. 서버 주소도 학교마다 다르므로 앱에 적지 않고 처음 실행 때 받는다.
 */
class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("classroom", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = sp.getString("server_url", "") ?: ""
        set(v) = sp.edit().putString("server_url", v.trim().trimEnd('/')).apply()

    /** 띠 위치: top 또는 bottom */
    var tickerGravity: String
        get() = sp.getString("ticker_gravity", "bottom") ?: "bottom"
        set(v) = sp.edit().putString("ticker_gravity", v).apply()

    /** 띠 높이(dp) */
    var tickerHeightDp: Int
        get() = sp.getInt("ticker_height_dp", 64)
        set(v) = sp.edit().putInt("ticker_height_dp", v.coerceIn(40, 200)).apply()

    /** 띠 불투명도(0.3~1.0) */
    var tickerAlpha: Float
        get() = sp.getFloat("ticker_alpha", 0.95f)
        set(v) = sp.edit().putFloat("ticker_alpha", v.coerceIn(0.3f, 1f)).apply()

    val classroomUrl: String get() = "$serverUrl/classroom"
}
