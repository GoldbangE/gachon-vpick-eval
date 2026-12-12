"""브이픽 scenes JSON을 Claude 프롬프트 입력 텍스트로 바꾼다.

입력: data/scenes/의 브이픽 장면 분석 JSON.
     파일 이름이 계정마다 달라서 data/scenes_index.json(유튜브 ID → 파일)으로 찾는다.
     목록은 tools/make_scenes_index.py로 만든다.
출력: 장면 목록 텍스트. 시간은 브이픽 원본 단위(ms)를 초로 바꿔 보여주고, 장면 ID는 S01, S02 ... 로 줄인다.
"""
import json
from pathlib import Path

# 생성기/src/load.py → 프로젝트 폴더/data (입력 데이터는 수집 도구와 같이 씀)
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "scenes"
INDEX_PATH = DATA_DIR.parent / "scenes_index.json"


def scenes_index() -> dict:
    """{유튜브 ID: {"file", "title", "n_scenes", "n_fallback", "skip"}}"""
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def all_videos() -> list[str]:
    """생성기 기본 대상. 장면이 전부 임시 장면(skip)인 영상은 뺀다."""
    return [yid for yid, v in scenes_index().items() if not v["skip"]]


def load_scenes(youtube_id: str) -> dict:
    entry = scenes_index().get(youtube_id)
    if entry is None:
        raise FileNotFoundError(f"{INDEX_PATH.name}에 {youtube_id}가 없습니다 (tools/make_scenes_index.py)")
    with open(DATA_DIR / entry["file"], encoding="utf-8") as f:
        return json.load(f)


def person_labels(raw: dict) -> dict[str, str]:
    """브이픽 인물 ID(이름 없음)를 영상 안에서 쓰는 짧은 라벨(인물A, 인물B ...)로 바꾼다."""
    labels = {}
    for i, p in enumerate(raw["summary"]["persons"]):
        labels[p["person_id"]] = f"인물{chr(ord('A') + i)}"
    return labels


def scene_table(raw: dict) -> list[dict]:
    """생성기 안에서 쓰는 장면 목록. 짧은 ID와 원본 scene_id, ms 시간을 함께 들고 다닌다."""
    labels = person_labels(raw)
    scenes = []
    for i, s in enumerate(raw["data"]):
        scenes.append({
            "sid": f"S{i + 1:02d}",
            "scene_id": s["scene_id"],
            "start_ms": s["start_ms"],
            "end_ms": s["end_ms"],
            "name": s["scene_name"],
            "description": s["description"],
            "persons": [labels.get(p["person_id"], "인물?") for p in s["persons"]],
            "speeches": [
                {"speaker": sp.get("speaker_id"), "start_ms": sp["start_ms"], "end_ms": sp["end_ms"],
                 "text": sp["text"].strip()}
                for sp in s["speeches"]
            ],
        })
    return scenes


def _sec(ms: int) -> str:
    return f"{ms / 1000:.1f}"


def summary_text(raw: dict) -> str:
    """영상 전체 요약. 설명이 비어 있으면 '(요약 없음)'을 사용한다."""
    return (raw["summary"].get("description") or "").strip() or "(요약 없음)"


def to_prompt_text(raw: dict, include_summary: bool = False) -> str:
    """장면 목록을 프롬프트용 텍스트로 만든다.

    include_summary: 영상 전체 요약(summary.description)을 앞에 붙일지. v2~v4에서 켠다.
    """
    lines = []
    if include_summary:
        lines.append("[영상 전체 요약]")
        lines.append(summary_text(raw))
        lines.append("")
    lines.append("[장면 목록]")
    for s in scene_table(raw):
        lines.append(f"## {s['sid']} ({_sec(s['start_ms'])}s ~ {_sec(s['end_ms'])}s) {s['name']}")
        lines.append(f"설명: {s['description']}")
        if s["persons"]:
            lines.append(f"등장 인물: {', '.join(s['persons'])}")
        if s["speeches"]:
            lines.append("대사:")
            for sp in s["speeches"]:
                lines.append(f"- 화자{sp['speaker']}: {sp['text']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        sys.exit("python src/load.py VIDEO_ID")
    yid = sys.argv[1]
    raw = load_scenes(yid)
    text = to_prompt_text(raw)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    print(f"# 장면 {len(raw['data'])}개, {len(text)}자", file=sys.stderr)
