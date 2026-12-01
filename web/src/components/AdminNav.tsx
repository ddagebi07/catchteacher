import { useEffect, useState } from "react";
import { NavLink } from "react-router";
import { get } from "../api/client";
import type { Me } from "../api/types";

let meCache: Promise<Me> | null = null;

/** 관리자 화면 사이 이동: 자리 배치 / 명단 / 시간표 / 업무 / 기기 등록 / 학교·학급 (+ 서버 운영자: 학교 추가) */
export function AdminNav() {
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => {
    meCache ??= get<Me>("/me");
    meCache.then(setMe).catch(() => { meCache = null; });
  }, []);
  return (
    <nav className="admin-nav" aria-label="관리자 메뉴">
      {me?.school?.name && <span className="muted">{me.school.name}</span>}
      <NavLink to="/admin" end>자리 배치</NavLink>
      <NavLink to="/admin/roster">교무실·선생님 명단</NavLink>
      <NavLink to="/admin/schedule">시간표</NavLink>
      <NavLink to="/admin/duties">업무</NavLink>
      <NavLink to="/admin/devices">기기 등록</NavLink>
      <NavLink to="/admin/site">학교·학급</NavLink>
      {me?.operator && <NavLink to="/admin/schools">학교 추가(운영자)</NavLink>}
    </nav>
  );
}
