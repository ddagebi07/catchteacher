import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router";
import "./theme/tokens.css";
import "./theme/base.css";
import { DeviceGate } from "./components/DeviceGate";
import { AdminLayoutPage } from "./pages/AdminLayoutPage";
import { AdminRosterPage } from "./pages/AdminRosterPage";
import { AdminDevicesPage } from "./pages/AdminDevicesPage";
import { BoardPage } from "./pages/BoardPage";
import { KioskPage } from "./pages/KioskPage";
import { TeacherPage } from "./pages/TeacherPage";

function Home() {
  return (
    <main className="page stack">
      <h1>교사 호출</h1>
      <p className="muted">기기 용도에 맞는 화면을 여세요. 처음이면 관리자에게 받은 등록 코드를 넣습니다.</p>
      <Link className="card" to="/kiosk">복도 화면 (학생 호출)</Link>
      <Link className="card" to="/teacher">교사 화면 (상태 전환, 호출 확인)</Link>
      <Link className="card" to="/board">교무실 공용 화면 (호출 알림)</Link>
      <Link className="card" to="/admin">관리자 · 자리 배치, 명단, 기기 등록</Link>
    </main>
  );
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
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
          <DeviceGate kinds={["teacher_web", "teacher_app"]} title="교사 화면" hint="관리자가 'pair-code teacher 이름'으로 발급한 코드를 넣으세요.">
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
        path="/admin"
        element={
          <DeviceGate kinds={["admin"]} title="관리자" hint="관리자 CLI에서 'pair-code admin'으로 발급한 코드를 넣으세요.">
            {() => <AdminLayoutPage />}
          </DeviceGate>
        }
      />
      <Route
        path="/admin/roster"
        element={
          <DeviceGate kinds={["admin"]} title="관리자" hint="관리자 CLI에서 'pair-code admin'으로 발급한 코드를 넣으세요.">
            {() => <AdminRosterPage />}
          </DeviceGate>
        }
      />
      <Route
        path="/admin/devices"
        element={
          <DeviceGate kinds={["admin"]} title="관리자" hint="관리자 CLI에서 'pair-code admin'으로 발급한 코드를 넣으세요.">
            {() => <AdminDevicesPage />}
          </DeviceGate>
        }
      />
      <Route path="*" element={<Home />} />
    </Routes>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
