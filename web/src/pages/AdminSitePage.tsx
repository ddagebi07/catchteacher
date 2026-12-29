import { useCallback, useEffect, useState } from "react";
import { ApiError, get, post, put } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import { PolicyCard } from "../components/PolicyCard";
import "./admin.css";
import "./staff.css";

// 학교·학급 관리(docs/EBOARD_PLAN.md 8장). 학교마다 다른 정보는 모두 여기서 정한다(사용자 지시 2026-12-01: 하드코딩 금지).

interface Site {
  service_name: string; school_name: string; neis_office_code: string; neis_school_code: string;
  neis_key_set: boolean; neis_enabled: boolean;
}
interface Room { id: number; grade: number; class_no: number; label: string; active: boolean; homeroom_teacher_id: number | null }
interface Place { id?: number; name: string; active: boolean }
interface FoundSchool { name: string; office_code: string; office_name: string; school_code: string; address: string }
interface LessonPlace { weekday: number; period_no: number; place: string }
type Msg = { tone: "danger" | "success"; text: string } | null;
const DAYS = ["월", "화", "수", "목", "금", "토", "일"];
const errText = (e: unknown, f: string) => (e instanceof ApiError ? e.message : f);

export function AdminSitePage() {
  const [site, setSite] = useState<Site | null>(null);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [places, setPlaces] = useState<Place[]>([]);
  const [msg, setMsg] = useState<Msg>(null);
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<FoundSchool[] | null>(null);
  const [gen, setGen] = useState({ grades: "", classes: "" });
  const [roomId, setRoomId] = useState<number | "">("");
  const [lessonPlaces, setLessonPlaces] = useState<LessonPlace[]>([]);

  const load = useCallback(async () => {
    const [s, r, p] = await Promise.all([get<Site>("/admin/site"), get<Room[]>("/admin/classrooms"), get<Place[]>("/admin/call-places")]);
    setSite(s); setRooms(r); setPlaces(p);
  }, []);
  useEffect(() => { load().catch(() => setMsg({ tone: "danger", text: "불러오지 못했습니다." })); }, [load]);
  useEffect(() => {
    if (roomId === "") { setLessonPlaces([]); return; }
    get<LessonPlace[]>(`/admin/classrooms/${roomId}/places`).then(setLessonPlaces).catch(() => undefined);
  }, [roomId]);

  const run = async (f: () => Promise<void>, ok: string) => {
    setMsg(null);
    try { await f(); setMsg({ tone: "success", text: ok }); } catch (e) { setMsg({ tone: "danger", text: errText(e, "저장하지 못했습니다.") }); }
  };
  const saveSite = (patch: Partial<Site>) => run(async () => {
    setSite(await put<Site>("/admin/site", {
      service_name: patch.service_name ?? site?.service_name, school_name: patch.school_name ?? site?.school_name,
      neis_office_code: patch.neis_office_code ?? site?.neis_office_code, neis_school_code: patch.neis_school_code ?? site?.neis_school_code,
    }));
  }, "학교 정보를 저장했어요.");
  const search = () => run(async () => setFound(await get<FoundSchool[]>(`/admin/neis/schools?name=${encodeURIComponent(query)}`)), "NEIS에서 찾았어요.");
  const generate = () => run(async () => {
    const g = Number(gen.grades), c = Number(gen.classes);
    const keep = rooms.filter((r) => r.active).map((r) => ({ grade: r.grade, class_no: r.class_no, homeroom_teacher_id: r.homeroom_teacher_id }));
    const want = new Map(keep.map((r) => [`${r.grade}-${r.class_no}`, r]));
    for (let gi = 1; gi <= g; gi++) for (let ci = 1; ci <= c; ci++)
      if (!want.has(`${gi}-${ci}`)) want.set(`${gi}-${ci}`, { grade: gi, class_no: ci, homeroom_teacher_id: null });
    setRooms(await put<Room[]>("/admin/classrooms", { classrooms: [...want.values()] }));
  }, "학급을 만들었어요.");
  const toggleRoom = (r: Room) => run(async () => {
    const list = rooms.map((x) => ({ grade: x.grade, class_no: x.class_no, homeroom_teacher_id: x.homeroom_teacher_id,
      active: x.id === r.id ? !x.active : x.active }));
    setRooms(await put<Room[]>("/admin/classrooms", { classrooms: list }));
  }, r.active ? "학급을 껐어요." : "학급을 켰어요.");
  const savePlaces = () => run(async () => {
    setPlaces(await put<Place[]>("/admin/call-places", { places: places.filter((p) => p.name.trim()).map((p) => ({ id: p.id, name: p.name, active: p.active })) }));
  }, "호출 장소를 저장했어요.");
  const saveLessonPlaces = () => run(async () => {
    setLessonPlaces(await put<LessonPlace[]>(`/admin/classrooms/${roomId}/places`, { places: lessonPlaces.filter((p) => p.place.trim()) }));
  }, "수업 장소를 저장했어요.");
  const neisNow = () => run(async () => { await post("/admin/neis/refresh"); }, "급식·학사일정을 가져왔어요.");

  if (!site) return <main className="page wide"><AdminNav /><p className="muted">{msg?.text ?? "불러오는 중…"}</p></main>;
  return (
    <main className="page wide stack">
      <AdminNav />
      {msg && <p className={`banner ${msg.tone}`} role="status">{msg.text}</p>}
      <section className="card stack">
        <h1>학교 정보</h1>
        <label className="row"><span className="muted">학교 이름</span>
          <input className="input" defaultValue={site.school_name} maxLength={50} onBlur={(e) => e.target.value !== site.school_name && saveSite({ school_name: e.target.value })} /></label>
        <label className="row"><span className="muted">서비스 이름(칠판 머리글)</span>
          <input className="input" defaultValue={site.service_name} maxLength={50} onBlur={(e) => e.target.value !== site.service_name && saveSite({ service_name: e.target.value })} /></label>
        <h2>NEIS(급식·학사일정)</h2>
        <p className="muted">
          API 키: {site.neis_key_set ? "서버에 있음" : "없음(서버 설정 TC_NEIS_API_KEY에 넣어요)"} · 교육청 {site.neis_office_code || "-"} · 학교 {site.neis_school_code || "-"}
          {site.neis_enabled && " · 사용 중"}
        </p>
        <div className="row">
          <input className="input" placeholder="학교 이름으로 찾기" value={query} onChange={(e) => setQuery(e.target.value)} />
          <button className="btn" disabled={query.trim().length < 2 || !site.neis_key_set} onClick={search}>찾기</button>
          <button className="btn" disabled={!site.neis_enabled} onClick={neisNow}>지금 가져오기</button>
        </div>
        {found && (found.length === 0 ? <p className="muted">찾지 못했어요</p> : found.map((f) => (
          <div key={`${f.office_code}-${f.school_code}`} className="staff-row">
            <strong>{f.name}</strong><span className="muted">{f.office_name} · {f.address}</span>
            <button className="btn" onClick={() => saveSite({ neis_office_code: f.office_code, neis_school_code: f.school_code, school_name: site.school_name || f.name })}>이 학교로</button>
          </div>
        )))}
      </section>

      <PolicyCard />

      <section className="card stack">
        <h2>학급</h2>
        <div className="row">
          <input className="input" inputMode="numeric" placeholder="학년 수" value={gen.grades} onChange={(e) => setGen({ ...gen, grades: e.target.value.replace(/\D/g, "") })} />
          <input className="input" inputMode="numeric" placeholder="학년마다 반 수" value={gen.classes} onChange={(e) => setGen({ ...gen, classes: e.target.value.replace(/\D/g, "") })} />
          <button className="btn primary" disabled={!gen.grades || !gen.classes} onClick={generate}>학급 만들기</button>
        </div>
        <div className="row">
          {rooms.map((r) => (
            <button key={r.id} className="btn" aria-pressed={r.active} onClick={() => toggleRoom(r)} title={r.active ? "누르면 끔" : "누르면 켬"}>{r.label}</button>
          ))}
        </div>
        <p className="muted">학급을 만든 뒤 '기기 등록'에서 학급 전자칠판 코드를 발급해요.</p>
      </section>

      <section className="card stack">
        <h2>학생 호출 장소</h2>
        <p className="muted">교무실(부르는 선생님 자리)은 늘 고를 수 있어요. 그 밖의 장소를 적어요.</p>
        {places.map((p, i) => (
          <div key={p.id ?? `new-${i}`} className="row">
            <input className="input" value={p.name} maxLength={50} onChange={(e) => setPlaces(places.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
            <button className="btn" aria-pressed={p.active} onClick={() => setPlaces(places.map((x, j) => (j === i ? { ...x, active: !x.active } : x)))}>{p.active ? "사용" : "끔"}</button>
          </div>
        ))}
        <div className="row">
          <button className="btn" onClick={() => setPlaces([...places, { name: "", active: true }])}>장소 추가</button>
          <button className="btn primary" onClick={savePlaces}>저장</button>
        </div>
      </section>

      <section className="card stack">
        <h2>수업 장소(특별실)</h2>
        <p className="muted">적지 않은 교시는 그 학급 교실이에요.</p>
        <select className="input" value={roomId} onChange={(e) => setRoomId(e.target.value ? Number(e.target.value) : "")} aria-label="학급">
          <option value="">학급 고르기</option>
          {rooms.filter((r) => r.active).map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
        </select>
        {roomId !== "" && (
          <>
            {lessonPlaces.map((p, i) => (
              <div key={i} className="row">
                <select className="input" value={p.weekday} aria-label="요일"
                  onChange={(e) => setLessonPlaces(lessonPlaces.map((x, j) => (j === i ? { ...x, weekday: Number(e.target.value) } : x)))}>
                  {DAYS.map((d, k) => <option key={d} value={k + 1}>{d}</option>)}
                </select>
                <input className="input" inputMode="numeric" aria-label="교시 순번" value={p.period_no}
                  onChange={(e) => setLessonPlaces(lessonPlaces.map((x, j) => (j === i ? { ...x, period_no: Number(e.target.value.replace(/\D/g, "")) || 1 } : x)))} />
                <input className="input" placeholder="장소" value={p.place} maxLength={50}
                  onChange={(e) => setLessonPlaces(lessonPlaces.map((x, j) => (j === i ? { ...x, place: e.target.value } : x)))} />
                <button className="btn danger" onClick={() => setLessonPlaces(lessonPlaces.filter((_, j) => j !== i))}>빼기</button>
              </div>
            ))}
            <div className="row">
              <button className="btn" onClick={() => setLessonPlaces([...lessonPlaces, { weekday: 1, period_no: 1, place: "" }])}>칸 추가</button>
              <button className="btn primary" onClick={saveLessonPlaces}>저장</button>
            </div>
          </>
        )}
      </section>
    </main>
  );
}
