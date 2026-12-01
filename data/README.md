# 쇼츠·본편 매칭 구간 재현

2026-11-28 검수본은 쇼츠 101편과 고유 본편 89편을 연결한다. [SQL 파일](vpick_reference_links.sql) 하나로 팀원이 화면에서 확인한 세부 구간 673개를 읽고, 같은 규칙을 적용해 최종 167묶음을 다시 만들 수 있다. 영상과 API 키는 이 계산에 필요하지 않다.

## 빈 DB에 불러와 결과 대조하기

저장소 루트에서 아래 명령을 실행한다. Python 3과 표준 라이브러리를 사용하며, DB는 메모리에 열린다.

```sh
python -i -c "import sqlite3, pathlib; db = sqlite3.connect(':memory:'); db.executescript(pathlib.Path('data/vpick_reference_links.sql').read_text(encoding='utf-8'))"
```

이어서 Python 창에 아래 코드를 입력한다. 첫 출력은 페어 수, 고유 본편 수, 병합 전 구간 수, 재계산한 묶음 수다. 두 번째 출력은 검수본에만 있는 행과 재계산 결과에만 있는 행이다. 표본·묶음 번호와 쇼츠·본편 양쪽의 시작·끝 시각을 모두 대조한다.

```python
print(db.execute("""SELECT COUNT(*), COUNT(DISTINCT longform_id),
    (SELECT COUNT(*) FROM verified_spans),
    (SELECT COUNT(*) FROM recomputed_segments) FROM video_pairs""").fetchone())
# (101, 89, 673, 167)

cols = "sample_no, segment_no, short_start_s, short_end_s, longform_start_s, longform_end_s"
saved = f"SELECT {cols} FROM reference_segments"
rebuilt = f"SELECT {cols} FROM recomputed_segments"
print(db.execute(f"{saved} EXCEPT {rebuilt}").fetchall(), db.execute(f"{rebuilt} EXCEPT {saved}").fetchall())
# [] []
```

## 70번 표본으로 병합 판단 확인하기

각 페어에서 세부 구간을 쇼츠의 편집 순서대로 읽는다. 직전 세부 구간의 **본편 끝**과 다음 세부 구간의 **본편 시작** 사이 절대 차이가 **6초 이하**이면 같은 묶음에 넣는다. 본편 시간이 되감기는 편집에도 같은 규칙을 쓴다. 각 묶음의 쇼츠·본편 범위는 각 영상에서 가장 이른 시작부터 가장 늦은 끝까지다. 첫 조회에서 각 세부 구간(`span_no`)이 어느 묶음(`segment_no`)에 들어갔는지 확인할 수 있다.

```python
print(*db.execute("SELECT span_no, segment_no, short_start_s, short_end_s, longform_start_s, longform_end_s FROM span_membership WHERE sample_no = 70 ORDER BY span_no"), sep="\n")
print(*db.execute(f"{rebuilt} WHERE sample_no = 70 ORDER BY segment_no"), sep="\n")
```

70번에서는 세부 구간 1~5가 한 묶음이다. 5번의 본편 끝(452.32초)에서 6번의 본편 시작(462.50초)까지는 10.18초, 6번 끝(485.53초)에서 7번 시작(531.51초)까지는 45.98초다. 두 경계에서 분리되어 최종 3묶음이 된다.

| 묶음 | 구성 세부 구간 | 쇼츠 시작–끝(초) | 본편 시작–끝(초) |
|---|---|---|---|
| 1 | 1~5 | 0.20–32.68 | 412.52–452.32 |
| 2 | 6 | 31.68–55.23 | 462.50–485.53 |
| 3 | 7 | 55.23–60.98 | 531.51–537.26 |

## 양쪽 화면 다시 보기

아래 코드에서 `70`을 보고 싶은 표본 번호로 바꾼다. 각 줄은 묶음 번호, 쇼츠 링크, 본편 링크 순서다. 같은 줄의 두 링크를 열어 장면을 비교한다. 링크는 시작 시각의 정수 초에서 열린다. 정확한 소수점 시각은 위 조회 결과에 있다.

```python
print(*db.execute("SELECT segment_no, short_segment_url, longform_segment_url FROM segment_links WHERE sample_no = ? ORDER BY segment_no", (70,)), sep="\n")
```

공유하는 데이터는 영상 링크와 그 안의 유튜브 영상 ID, 내부 표본·구간 번호, 검수한 대응 시각이다. SQL로 재현하는 단계는 검수한 시각에서 출발하는 병합이다. 최초 화면 판정을 다시 검토하려면 양쪽 영상을 볼 수 있어야 한다. 화면 매칭률 91.46%를 검산하려면 같은 쇼츠 파일의 실제 재생 길이도 필요하다. 묶음에는 세부 구간 사이의 공백이 들어갈 수 있어, 매칭 시간은 병합 전 쇼츠 구간을 실제 길이 안으로 자른 뒤 겹치는 시간을 한 번만 센다.
