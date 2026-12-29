import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router";
// 글꼴: Pretendard GOV(OFL), 쓰는 글자만 내려받는 분할본을 직접 서빙한다(외부 CDN 없음).
import "pretendard-gov/dist/web/variable/pretendardvariable-gov-dynamic-subset.css";
import "./theme/tokens.css";
import "./theme/base.css";
import { DeviceGate } from "./components/DeviceGate";
import { AdminLayoutPage } from "./pages/AdminLayoutPage";
import { AdminRosterPage } from "./pages/AdminRosterPage";
import { AdminDevicesPage } from "./pages/AdminDevicesPage";
import { AdminSchedulePage } from "./pages/AdminSchedulePage";
import { AdminDutiesPage } from "./pages/AdminDutiesPage";
import { DownloadPage } from "./pages/DownloadPage";
import { BoardPage } from "./pages/BoardPage";
import { KioskPage } from "./pages/KioskPage";
import { TeacherPage } from "./pages/TeacherPage";
import { UpdateWatcher } from "./components/UpdateWatcher";
import { ClassroomPage } from "./pages/ClassroomPage";
import { StaffBoardsPage, StaffCallPage, StaffNoticesPage } from "./pages/StaffPages";
import { AdminSitePage } from "./pages/AdminSitePage";
import { AdminSchoolsPage } from "./pages/AdminSchoolsPage";

function Home() {
  return (
    <main className="page stack">
      <h1>교사 호출</h1>
      <p className="muted">기기 용도에 맞는 화면을 여세요. 처음이면 관리자에게 받은 등록 코드를 넣습니다.</p>
      <Link className="card" to="/kiosk">복도 화면 (학생 호출)</Link>
      <Link className="card" to="/teacher">교사 화면 (상태 전환, 호출 확인)</Link>
      <Link className="card" to="/board">교무실 공용 화면 (호출 알림)</Link>
      <Link className="card" to="/staff">교직원 (학생 호출, 공지, 전자칠판)</Link>
      <Link className="card" to="/classroom">학급 전자칠판</Link>
      <Link className="card" to="/download">선생님 PC 프로그램 내려받기</Link>
      <Link className="card" to="/admin">관리자 · 자리 배치, 명단, 시간표, 기기 등록</Link>
    </main>
  );
}

/** 관리 화면: 관리자 기기 또는 관리자 권한을 받은 선생님의 기기(서버가 /me의 can_admin으로 알려 줌). */
function AdminGate({ children }: { children: () => React.ReactNode }) {
  return (
    <DeviceGate
      kinds={["admin"]}
      allow={(me) => me.can_admin === true}
      title="관리자"
      hint="관리자 CLI에서 'pair-code admin'으로 발급한 코드를 넣으세요. 관리자 권한을 받은 선생님은 교사 화면으로 등록한 기기에서 바로 열립니다."
    >
      {children}
    </DeviceGate>
  );
}

/** 교직원 화면: 선생님 기기(웹·앱)와 관리자 기기. 학생 호출·공지는 모든 선생님이 쓴다(사용자 답 2026-12-01). */
function StaffGate({ children }: { children: () => React.ReactNode }) {
  return (
    <DeviceGate kinds={["teacher_web", "teacher_app", "admin"]} title="교직원" hint="교사 화면과 같은 선생님 등록 코드를 넣으세요.">
      {children}
    </DeviceGate>
  );
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/download" element={<DownloadPage />} />
      <Route
        path="/kiosk"
        element={
          <DeviceGate kinds={["kiosk"]} title="복도 화면" hint="관리자가 'pair-code kiosk 교무실이름'으로 발급한 코드를 넣으세요.">
            {() => <KioskPage />}
          </DeviceGate>
        }
      />
      <Route
        path="/teacher"
        element={
          <DeviceGate
            kinds={["teacher_web", "teacher_app"]}
            title="교사 화면"
            byName
            hint="선생님 성명과 학교 관리자에게 받은 학교 등록 코드를 넣고 '연결'을 누르세요. 1회용 등록 코드를 받았으면 그 코드만 넣으면 됩니다."
          >
            {(me) => <TeacherPage me={me} />}
          </DeviceGate>
        }
      />
      <Route
        path="/board"
        element={
          <DeviceGate kinds={["board", "office_monitor"]} title="교무실 공용 화면" hint="관리자가 'pair-code board 교무실이름'으로 발급한 코드를 넣으세요.">
            {() => <BoardPage />}
          </DeviceGate>
        }
      />
      <Route
        path="/classroom"
        element={
          <DeviceGate kinds={["classroom"]} title="학급 전자칠판" hint="관리자가 관리 화면 '기기 등록'에서 학급 전자칠판 코드를 발급해요.">
            {() => <ClassroomPage />}
          </DeviceGate>
        }
      />
      <Route path="/staff" element={<StaffGate>{() => <StaffCallPage />}</StaffGate>} />
      <Route path="/staff/notices" element={<StaffGate>{() => <StaffNoticesPage />}</StaffGate>} />
      <Route path="/staff/boards" element={<StaffGate>{() => <StaffBoardsPage />}</StaffGate>} />
      <Route path="/admin/site" element={<AdminGate>{() => <AdminSitePage />}</AdminGate>} />
      <Route path="/admin/schools" element={<AdminGate>{() => <AdminSchoolsPage />}</AdminGate>} />
      <Route path="/admin" element={<AdminGate>{() => <AdminLayoutPage />}</AdminGate>} />
      <Route path="/admin/roster" element={<AdminGate>{() => <AdminRosterPage />}</AdminGate>} />
      <Route path="/admin/schedule" element={<AdminGate>{() => <AdminSchedulePage />}</AdminGate>} />
      <Route path="/admin/duties" element={<AdminGate>{() => <AdminDutiesPage />}</AdminGate>} />
      <Route path="/admin/devices" element={<AdminGate>{() => <AdminDevicesPage />}</AdminGate>} />
      <Route path="*" element={<Home />} />
    </Routes>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
      <UpdateWatcher />
    </BrowserRouter>
  </StrictMode>,
);
