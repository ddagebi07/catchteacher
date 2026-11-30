# 가져오기 예시 CSV

PLAN 10장 형식의 **가짜 예시**다. 실제 교사 명단, 시간표, 교시 시각은 이 폴더나 저장소 어디에도 넣지 않는다(`.gitignore`가 `data/`, `real-data/`를 제외한다).

- 인코딩: UTF-8(BOM 허용)
- `periods.csv`의 `period`는 그 요일의 **순번**이다. 쉬는 시간·점심·방과 후도 순번을 받는다. 예시에서 `period=2`가 1교시다.
- `timetable.csv`의 `period`는 `periods.csv`의 순번을 가리키고, `kind=class`인 칸만 쓸 수 있다.
  → 이 해석은 질문 B3의 답을 받아 확정한다.
- 교시 시각(09:00 시작, 50분 수업)은 실제 값이 아니다(질문 C6).
- `calendar.csv`의 `use_weekday`는 `type=use_weekday`일 때만 적는다(1=월 … 7=일).
