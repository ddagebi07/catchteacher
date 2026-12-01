"""트레이 아이콘, 팝업, 알림 창을 백엔드(T0: 시험 모드)와 연결한다."""

from __future__ import annotations

import logging
import os
import sys
from datetime import date, datetime

from PySide6.QtCore import QPoint, QRect, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from catchteacher_agent import APP_NAME, config, win_signals
from catchteacher_agent.geometry import Rect, popup_position
from catchteacher_agent.icon import make_icon
from catchteacher_agent.sound import ensure_chime
from catchteacher_agent.state import ViewState, icon_spec, mask_student, status_line
from catchteacher_agent.ui.alert import AlertWindow
from catchteacher_agent.ui.guide import GuideDialog
from catchteacher_agent.ui.widgets import LaterPref
from catchteacher_agent.ui.lunch import LunchAskWindow
from catchteacher_agent.ui.notice import ClassNoticeWindow, notice_key
from catchteacher_agent.ui.popup import Popup
from catchteacher_agent.ui.style import stylesheet
from catchteacher_agent.updater import UpdateManager

log = logging.getLogger("catchteacher")
IDLE_LOG_S = 30
REPEAT_SOUND_MS = 30_000  # 처음 1번 + 30초 뒤 1번(TOOLBAR_PLAN Q9 기본안)

SIGNAL_LABEL = {"lock": "잠금", "unlock": "잠금 해제", "suspend": "절전", "resume": "절전 복귀"}


def _rect(r: QRect) -> Rect:
    return Rect(r.x(), r.y(), r.width(), r.height())


class TrayApp:
    RESTART = 77  # app.exit 코드: 다시 등록 창으로

    def __init__(self, app: QApplication, backend) -> None:  # noqa: ANN001
        self.app = app
        self.backend = backend
        self.exit_notice = ""
        self.unregistered = False
        self.folder = config.app_dir()
        self.settings = config.load(self.folder)
        self.chime = str(ensure_chime(self.folder))
        LaterPref.minutes = max(1, min(60, self.settings.later_minutes))
        LaterPref.on_change = self._save_later_minutes
        self.last_signal = "아직 없음"
        self.calls_tab_viewed = False

        app.setStyleSheet(stylesheet())
        hints = QGuiApplication.styleHints()
        if hints is not None:
            hints.colorSchemeChanged.connect(lambda _s: app.setStyleSheet(stylesheet()))

        self.popup = Popup(backend, {"sound": self.set_sound, "autostart": self.set_autostart, "quit": self.quit, "unregister": self.unregister,
                                   "auto_update": self.set_auto_update, "update_now": self.update_now,
                                   "guide": self.show_guide})
        self.popup.tab_changed.connect(self._on_tab)
        self.alert = AlertWindow(backend.respond, self.open_popup)
        self.notice = ClassNoticeWindow()
        self._notice_seen: set[tuple] = set()
        self.lunch = LunchAskWindow(self.on_lunch_answer)

        self.tray = QSystemTrayIcon()
        self.tray.activated.connect(self._on_activated)
        menu = QMenu()
        self.menu_status = menu.addAction("")
        self.menu_status.setEnabled(False)
        menu.addSeparator()
        menu.addAction("팝업 열기", self.open_popup)
        menu.addAction("종료", self.quit)
        self.tray.setContextMenu(menu)
        self._menu = menu

        backend.changed.connect(self.render)
        backend.alert.connect(self.on_alert)
        backend.closed.connect(self.on_closed)
        backend.class_notice.connect(self.on_class_notice)
        backend.lunch_ask.connect(self.on_lunch_ask)
        backend.busy.connect(self._busy)
        if hasattr(backend, "error"):
            backend.error.connect(self.on_error)
        if hasattr(backend, "unauthorized"):
            backend.unauthorized.connect(self.on_unauthorized)

        # Windows 신호(T0: 기록만, T4에서 서버로 보낸다)
        self.signal_host = QWidget()  # 잠금 알림을 받을 숨은 창
        self.signal_filter = win_signals.SessionEventFilter(self.on_signal)
        app.installNativeEventFilter(self.signal_filter)
        if win_signals.IS_WINDOWS:
            ok = win_signals.register_session_notification(int(self.signal_host.winId()))
            log.info("잠금 알림 등록 %s", "성공" if ok else "실패")

        self.ticker = QTimer()
        self.ticker.timeout.connect(self._tick)
        self.ticker.start(1000)
        self._tick_n = 0
        self.sound_repeat = QTimer()
        self.sound_repeat.setSingleShot(True)
        self.sound_repeat.timeout.connect(self._repeat_sound)

        self.updater = None
        if not getattr(backend, "is_demo", False):
            self.updater = UpdateManager(backend.server_url, self.folder, self.settings.auto_update)
            self.updater.status.connect(self.popup.set_update_text)

        self.ensure_autostart()
        self.popup.set_settings(self.settings.sound, self._autostart_state())
        self._show_update_settings()
        self.render(backend.state)
        self.tray.show()
        self.guide = None
        if not getattr(backend, "is_demo", False) and not self.settings.guide_seen:
            QTimer.singleShot(800, lambda: self.show_guide(first_run=True))  # 처음 한 번만 자동으로
        log.info("시작")

    # ── 그리기 ───────────────────────────────
    def render(self, st: ViewState) -> None:
        st_seen = self.settings.seen_for_today(date.today())
        if st.seen_missed != st_seen:
            self.backend.set_seen(st_seen)  # 다시 changed가 온다
            return
        self.tray.setIcon(make_icon(icon_spec(st)))
        line = status_line(st)
        self.tray.setToolTip(f"{APP_NAME} · {line}")
        self.menu_status.setText(line)
        self.popup.render(st)
        if not getattr(self.backend, "is_demo", False):
            who = f"{self.backend.teacher_name} 선생님" if self.backend.teacher_name else "선생님"
            self.popup.set_identity(f"등록: {who} · {self.backend.server_url.split('://')[-1]}")
        if self.alert.isVisible() and self.alert.call and self.alert.call.id not in {c.id for c in st.pending}:
            self.alert.hide()

    def _busy(self, busy: bool) -> None:
        self.popup.set_busy(busy)
        self.alert.set_busy(busy)

    def _tick(self) -> None:
        self.popup.tick()
        self.alert.tick()
        self._tick_n += 1
        idle = None
        try:
            idle = win_signals.get_idle_seconds()
        except OSError as e:
            log.warning("유휴 시간 읽기 실패: %s", e)
        if self._tick_n % IDLE_LOG_S == 0 and idle is not None:
            log.info("유휴 %d초", idle)
        idle_text = f"{idle}초" if idle is not None else "(Windows에서만)"
        self.popup.set_signal_text(f"PC 사용 감지(기록만): 입력 없음 {idle_text} · 마지막 {self.last_signal}")
        if self.updater is not None:
            waiting = bool(self.backend.state.pending)
            if self.updater.tick(idle, waiting, self.popup.isVisible() or self.alert.isVisible()):
                self._leave(0)  # 새 버전이 떠서 이 프로그램은 끝난다
                return
        if not self.popup.isVisible() and self.calls_tab_viewed:
            self._mark_missed_seen()

    # ── 팝업 ─────────────────────────────────
    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.popup.isVisible():
                self.popup.hide()
            else:
                self.open_popup()

    def open_popup(self, tab: int | None = None) -> None:
        if tab is None and (self.backend.state.pending or self.backend.state.unseen_missed):
            tab = 1
        if tab is not None:
            self.popup.show_tab(tab)
        geo = self.tray.geometry()
        anchor = _rect(geo) if geo.isValid() and not geo.isEmpty() else Rect(QCursor.pos().x(), QCursor.pos().y(), 1, 1)
        screen = QGuiApplication.screenAt(QPoint(anchor.cx, anchor.cy)) or QGuiApplication.primaryScreen()
        x, y = popup_position(anchor, self.popup.width(), self.popup.height(), _rect(screen.availableGeometry()))
        self.popup.move(x, y)
        self.popup.show()
        self.popup.activateWindow()
        if self.popup.stack.currentIndex() == 1:
            self.calls_tab_viewed = True

    def _on_tab(self, i: int) -> None:
        if i == 1 and self.popup.isVisible():
            self.calls_tab_viewed = True

    def _mark_missed_seen(self) -> None:
        """호출 탭을 본 뒤 팝업이 닫히면 그때까지의 부재중을 확인한 것으로 친다(숫자에서 빠짐)."""
        self.calls_tab_viewed = False
        ids = {c.id for c in self.backend.state.missed}
        if ids - set(self.backend.state.seen_missed):
            self.settings.mark_seen(date.today(), ids)
            config.save(self.settings, self.folder)
            self.backend.set_seen(self.settings.seen_for_today(date.today()))

    # ── 호출 ─────────────────────────────────
    def on_alert(self, call) -> None:  # noqa: ANN001
        log.info("호출 알림 %s %s", mask_student(call.student_id), call.category)
        pending = self.backend.state.pending
        self.alert.show_call(pending[0] if pending else call, len(pending))
        self._place_alert()
        self.alert.show()
        self._play()
        self.sound_repeat.start(REPEAT_SOUND_MS)

    def _place_alert(self) -> None:
        self._place_corner(self.alert)

    def _place_corner(self, w: QWidget, above: int = 0) -> None:
        screen = QGuiApplication.primaryScreen()
        geo = self.tray.geometry()
        if geo.isValid() and not geo.isEmpty():
            screen = QGuiApplication.screenAt(geo.center()) or screen
        a = screen.availableGeometry()
        w.adjustSize()
        w.move(a.right() - w.width() - 12, a.bottom() - w.height() - 12 - above)

    # ── 수업 알림 ────────────────────────────
    def on_class_notice(self, data: dict) -> None:
        key = (date.today(), *notice_key(data))
        if key in self._notice_seen:
            return
        self._notice_seen = {k for k in self._notice_seen if k[0] == date.today()} | {key}
        self.notice.show_notice(data)
        # 호출 알림 창과 겹치지 않게 그 위에 쌓는다.
        self._place_corner(self.notice, above=self.alert.height() + 8 if self.alert.isVisible() else 0)
        self.notice.show()
        self._play()

    # ── 점심 호출 허용 확인 ────────────────────
    def on_lunch_ask(self, data: dict) -> None:
        if self.backend.state.status == "PRESENT":
            return  # 그 사이 직접 재실로 바꿨다
        self.lunch.show_ask(data, datetime.now())
        above = (self.alert.height() + 8 if self.alert.isVisible() else 0) + (self.notice.height() + 8 if self.notice.isVisible() else 0)
        self._place_corner(self.lunch, above=above)
        self.lunch.show()
        self._play()

    def on_lunch_answer(self, allow: bool) -> None:
        log.info("점심 호출 허용 %s", "예" if allow else "아니요")
        if allow:
            self.backend.set_mode("present")  # 서버가 점심이 끝날 때까지 재실로 둔다. 판정은 서버

    def on_closed(self, call_id: str) -> None:
        if self.alert.call and self.alert.call.id == call_id:
            pending = [c for c in self.backend.state.pending if c.id != call_id]
            if pending:
                self.alert.show_call(pending[0], len(pending))
                self._place_alert()
            else:
                self.alert.hide()
                self.sound_repeat.stop()

    def _play(self) -> None:
        if not self.settings.sound:
            return
        if not win_signals.play_wav(self.chime):
            QApplication.beep()

    def _repeat_sound(self) -> None:
        if self.alert.isVisible() and self.backend.state.pending:
            self._play()

    # ── 신호와 설정 ──────────────────────────
    def on_signal(self, kind: str) -> None:
        self.last_signal = f"{SIGNAL_LABEL[kind]}({datetime.now():%H:%M:%S})"
        log.info("PC 신호 %s", kind)

    def show_guide(self, first_run: bool = False) -> None:
        """사용 안내. 처음에는 저절로, 이후에는 설정 탭의 '사용 안내 보기'로."""
        if self.guide is not None and self.guide.isVisible():
            self.guide.raise_()
            return
        self.popup.hide()
        self.guide = GuideDialog(first_run)
        self.guide.finished.connect(lambda _r: self._guide_done())
        self.guide.show()
        self.guide.raise_()

    def _guide_done(self) -> None:
        if not self.settings.guide_seen:
            self.settings.guide_seen = True
            config.save(self.settings, self.folder)

    def _save_later_minutes(self, minutes: int) -> None:
        self.settings.later_minutes = minutes
        config.save(self.settings, self.folder)

    def set_sound(self, on: bool) -> None:
        self.settings.sound = on
        config.save(self.settings, self.folder)

    def _autostart_state(self) -> bool | None:
        return win_signals.autostart_enabled() if win_signals.autostart_supported() else None

    def _exe_for_autostart(self) -> str:
        # Nuitka onefile에서는 sys.argv[0]이 설치된 exe 경로다. 자동 업데이트는 같은 경로의 파일을 바꾸므로 경로가 그대로다.
        return os.path.abspath(sys.argv[0])

    def ensure_autostart(self) -> None:
        """켤 때마다 확인한다: 사용자가 끄지 않았다면(기본 켬) 시작 등록을 현재 exe 경로로 맞춘다.
        처음 설치했을 때 켜지고, exe를 옮기거나 레지스트리가 지워졌을 때도 다시 고쳐진다."""
        if not win_signals.autostart_supported() or not self.settings.autostart:
            return
        try:
            removed = win_signals.cleanup_legacy_startup()  # 옛 빌드의 시작 항목이 남아 두 번 뜨는 것을 막는다
            if removed:
                log.info("옛 시작 항목 정리: %s", ", ".join(removed))
            win_signals.set_autostart(True, self._exe_for_autostart())
        except OSError as e:
            log.warning("자동 시작 등록 실패: %s", e)

    def set_autostart(self, on: bool) -> None:
        self.settings.autostart = on
        config.save(self.settings, self.folder)
        try:
            win_signals.set_autostart(on, self._exe_for_autostart())
        except OSError as e:
            log.warning("자동 시작 변경 실패: %s", e)
        self.popup.set_settings(self.settings.sound, self._autostart_state())

    def _show_update_settings(self) -> None:
        self.popup.set_update(self.settings.auto_update, self.updater is not None, self.updater.describe() if self.updater else "")

    def set_auto_update(self, on: bool) -> None:
        self.settings.auto_update = on
        config.save(self.settings, self.folder)
        if self.updater is not None:
            self.updater.enabled = on
        self._show_update_settings()

    def update_now(self) -> None:
        """받아 둔 새 버전이 있으면 지금 설치하고, 없으면 지금 확인한다."""
        if self.updater is None:
            return
        if self.updater.pending and self.updater.install():
            self._leave(0)
            return
        self.updater.check_now()
        self.popup.set_update_text("확인하는 중…")

    def on_error(self, text: str) -> None:
        self.popup.show_error(text)
        if not self.popup.isVisible():
            self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.MessageIcon.Warning, 5000)

    def on_unauthorized(self) -> None:
        log.info("서버가 이 PC의 등록을 받지 않음(폐기됨)")
        self.exit_notice = "이 PC의 연결이 끊어졌어요. 관리자에게 받은 코드로 다시 연결해 주세요."
        self._leave(self.RESTART)

    def unregister(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        self.popup.hide()
        ok = QMessageBox.question(
            None, APP_NAME,
            "이 PC의 연결을 끊을까요? 다시 쓰려면 관리자에게 새 코드를 받아야 합니다.",
        )
        if ok != QMessageBox.StandardButton.Yes:
            return
        log.info("사용자가 등록 해제")
        self.exit_notice = ""
        self.unregistered = False
        self.unregistered = True
        self._leave(self.RESTART)

    def _leave(self, code: int) -> None:
        self.popup.hide()
        self.alert.hide()
        self.notice.hide()
        self.lunch.hide()
        if self.guide is not None:
            self.guide.close()
        self.ticker.stop()
        self.sound_repeat.stop()
        self.app.removeNativeEventFilter(self.signal_filter)
        self.tray.hide()
        self.app.exit(code)

    def quit(self) -> None:
        log.info("종료")
        self._leave(0)
