import { NavLink } from "react-router";

/** 관리자 화면 사이 이동: 자리 배치 / 명단 / 시간표 / 업무 / 기기 등록 */
export function AdminNav() {
  return (
    <nav className="admin-nav" aria-label="관리자 메뉴">
      <NavLink to="/admin" end>자리 배치</NavLink>
      <NavLink to="/admin/roster">교무실·선생님 명단</NavLink>
      <NavLink to="/admin/schedule">시간표</NavLink>
      <NavLink to="/admin/duties">업무</NavLink>
      <NavLink to="/admin/devices">기기 등록</NavLink>
      <NavLink to="/admin/site">학교·학급</NavLink>
    </nav>
  );
}
