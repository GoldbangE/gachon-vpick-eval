# 본편에서 크리에이터와 생성기가 고른 구간 확인

| 자료 | 조회할 수 있는 내용 |
| --- | --- |
| [크리에이터 참조 SQL](vpick_reference_links.sql) | 쇼츠 101편과 본편 89편의 대응 관계, 검수한 세부 구간 673개와 병합 결과 167개 |
| [자체 생성기 SQL](generator_segments.sql) | 본편 88편에서 v1~v4가 각 3회 고른 8,173건의 순위, 시각, 재생 링크. [70번 표본 예시](#생성기가-고른-구간) |

두 SQL 스크립트는 SQLite에서 각각 단독으로 실행하거나 같은 빈 데이터베이스에 한 번씩 불러올 수 있다. 조회에 영상 파일, 장면 분석 JSON, API 키가 필요 없다.

## 0단계 · 쇼츠와 본편의 대응 구간 확인

2026-11-28 검수본은 쇼츠 101편과 고유 본편 89편을 연결한다. [SQL 파일](vpick_reference_links.sql) 하나로 팀원이 화면에서 확인한 세부 구간 673개를 읽고, 같은 규칙을 적용해 최종 167묶음을 다시 만들 수 있다. 영상과 API 키는 이 계산에 필요하지 않다.

## 쇼츠와 본편을 매칭한 방법

1. **영상 쌍 확인.** 쇼츠 설명란 또는 제작자가 쓴 댓글에서 본편 링크를 찾았다. 댓글은 작성자 채널 ID를 확인하고, 연결된 본편과 쇼츠가 같은 채널인지 대조했다. 최종 101쌍의 링크 출처는 설명란 54건, 제작자 댓글 47건이다. 쇼츠는 세로형 또는 정사각형·180초 이하, 본편은 300초 이상인 공개 영상을 대상으로 했다.
2. **본편 안의 후보 시각 탐색.** 링크로 본편을 정한 뒤 로컬 쇼츠와 본편의 오디오·화면을 비교해 대응할 만한 시간대를 찾았다. 탐색 결과는 다음 단계에서 사람이 화면으로 대조할 후보로 사용했다. 입력·오디오 정렬·화면 비교 방법은 [매칭 방법](MATCHING_METHOD.md)에 정리했다.
3. **양쪽 화면 대조와 경계 확정.** 후보의 쇼츠와 본편을 함께 재생하며 동일한 인물 동작·자막·화면 전환을 확인했다. 화면 자르기, 반복 장면, 다른 시각에 다시 등장한 같은 소재를 구분하고, 실제 대응이 확인된 부분마다 쇼츠 시작·끝과 본편 시작·끝을 초 단위로 기록했다. 한 쇼츠에 여러 원본 장면이 있으면 쇼츠의 편집 순서대로 각각 기록했다. 최종 표본의 101쌍과 세부 구간은 사람이 검수했다.
4. **구간 정리.** 확인한 세부 구간 673개를 아래의 6초 규칙으로 167묶음으로 정리했다. 이 병합은 이미 확인한 구간의 표현을 정리하는 과정이며, 병합으로 생긴 중간 공백을 화면 일치 시간에 더하지 않았다.

예를 들어 85번 쇼츠에서는 공룡 발자국이 본편 도입부와 8분대에 모두 등장했다. 해당 쇼츠 화면의 노란색·파란색 발자국 확대와 화면 전환을 대조해 도입부 구간으로 연결했다. [판정 사례](MATCHING_METHOD.md#3-사람이-화면으로-확정하기)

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

참조 SQL에는 영상 링크와 그 안의 유튜브 영상 ID, 내부 표본·구간 번호, 검수한 대응 시각을 담았다. SQL로 재현하는 단계는 검수한 시각에서 출발하는 병합이다. 최초 화면 판정을 다시 검토하려면 양쪽 영상을 볼 수 있어야 한다. 화면 매칭률 91.46%를 검산하려면 같은 쇼츠 파일의 실제 재생 길이도 필요하다. 묶음에는 세부 구간 사이의 공백이 들어갈 수 있어, 매칭 시간은 병합 전 쇼츠 구간을 실제 길이 안으로 자른 뒤 겹치는 시간을 한 번만 센다.

평가에 사용할 때는 [데이터셋 구축 안내](../DATASET.md)에 따라 참조 연결과 병합 전 세부 구간을 CSV로 내보낸다. SQL에는 본편의 내용 기록이나 시험 문항이 들어 있지 않다.

## 생성기가 고른 구간

[자체 생성기](../generator/README.md)는 본편 88편을 버전 4개로 각 3회 처리했다. [generator_segments.sql](generator_segments.sql)의 한 행은 한 회차에서 특정 순위로 선택된 구간이다. **8,173건** 중 같은 본편의 시작과 끝이 모두 같은 구간을 한 번만 세면 **1,428개**다. v4 1회차의 682건은 전체에 포함된다. 참조 본편 89편 중 1편은 장면이 모두 임시 장면이라 생성 대상에서 빠졌다.

### 표본 70번에서 v4가 1회차에 고른 구간

시각은 본편 시작 기준 초 단위다. 순위 링크를 누르면 시작 시각의 정수 초부터 본편이 재생된다. 종료 시각에 자동으로 멈추지는 않는다.

| 순위 | 시작(초) | 끝(초) | 길이(초) | 70번 참조 묶음과 겹치는 시간 |
| ---: | ---: | ---: | ---: | --- |
| [1](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=1251s) | 1251.025 | 1304.537 | 53.512 | 없음 |
| [2](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=328s) | 328.838 | 387.321 | 58.483 | 없음 |
| [3](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=1438s) | 1438.380 | 1498.380 | 60.000 | 없음 |
| [4](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=191s) | 191.392 | 249.620 | 58.228 | 없음 |
| [5](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=1123s) | 1123.556 | 1175.080 | 51.524 | 없음 |
| [6](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=517s) | 517.384 | 577.384 | 60.000 | 3번 묶음 5.750초 |
| [7](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=388s) | 388.253 | 448.253 | 60.000 | 1번 묶음 35.733초 |
| [8](https://www.youtube.com/watch?v=sy4lWx5zc6E&t=700s) | 700.969 | 758.658 | 57.689 | 없음 |

예를 들어 7위 후보는 70번 표본의 첫 묶음(412.520~452.320초) 중 412.520~448.253초를 포함한다. 이 본편에는 표본 66·69·70번이 연결돼 있다. 위 표는 그중 70번만 비교했다.

### 다른 본편과 회차 조회

저장소 루트에서 새 Python 세션을 연다.

```sh
python -i -c "import sqlite3, pathlib; db = sqlite3.connect(':memory:'); db.executescript(pathlib.Path('data/vpick_reference_links.sql').read_text(encoding='utf-8')); db.executescript(pathlib.Path('data/generator_segments.sql').read_text(encoding='utf-8'))"
```

아래 코드를 Python 창에서 실행한다. `(70, "v4", 1)`을 원하는 표본 번호, 버전, 회차로 바꾼다. `video_pairs`와 연결할 때 표본 번호를 지정하지 않으면 본편을 공유하는 쇼츠 수만큼 후보가 반복된다.

```python
query = """
SELECT g.rank, g.longform_start_s, g.longform_end_s, g.longform_segment_url
FROM generator_segment_links AS g JOIN video_pairs AS p USING (longform_id)
WHERE p.sample_no = ? AND g.version = ? AND g.repeat = ?
ORDER BY g.rank
"""
print(*db.execute(query, (70, "v4", 1)), sep="\n")
```

원본 시각은 `generator_segments`에 밀리초 정수로 저장했다. `generator_segment_links`는 초 단위 시각과 본편 링크를 계산한다. 버전별 개수는 같은 Python 창에서 확인할 수 있다.

```python
print(db.execute("""SELECT version, COUNT(DISTINCT longform_id), COUNT(*)
FROM generator_segments GROUP BY version ORDER BY version""").fetchall())
# [('v1', 88, 2035), ('v2', 88, 2045), ('v3', 88, 2045), ('v4', 88, 2048)]
```

### 평가용 CSV 저장

`generator_candidates`는 [내보내기 코드](../generator/src/export.py)와 같은 여섯 열을 제공한다. 본편과 시작·종료 시각이 모두 같으면 버전·회차가 달라도 같은 `shortform_id`를 쓴다. 아래 코드는 같은 Python 창에서 전체 후보를 새 파일로 저장한다. 이미 같은 이름의 파일이 있으면 덮어쓰지 않는다.

```python
import csv
out = pathlib.Path("generator/outputs/generator.csv")
out.parent.mkdir(parents=True, exist_ok=True)
rows = db.execute("SELECT * FROM generator_candidates ORDER BY youtube_id, version, repeat, rank")
with out.open("x", encoding="utf-8", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow([col[0] for col in rows.description])
    writer.writerows(rows)
```

한 회차만 평가하려면 위 쿼리의 `ORDER BY` 앞에 `WHERE version = 'v4' AND repeat = 1`처럼 조건을 넣고 저장 파일 이름을 바꾼다. 생성기 SQL에는 본편 ID, 버전, 회차, 순위, 구간 시각만 저장한다. 영상·장면 원문·대사·채점 사유와 VPICK 서비스의 별도 후보 결과는 포함하지 않는다.

[3단계 평가](../pipeline/03_evaluation/README.md)에서 전체 CSV는 `--generator-csv`로 전달하고, 순위가 있는 VPICK 후보는 `--candidate-csv`로 별도 지정한다. 자체 생성기만 단독 평가할 때는 한 버전·한 회차의 CSV를 `--candidate-csv`에 전달한다.
