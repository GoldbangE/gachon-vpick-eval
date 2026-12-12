"""장면 점수 → 쇼츠 구간 (생성기 2단계, API 호출 없음).

make_shorts(scenes, scores, n, target_ms)
  scenes: load.scene_table() 결과, scores: {sid: 점수}, n: 만들 개수, target_ms: 목표 길이
  반환: 점수 높은 순 [{"segments": [[start_ms, end_ms], ...], "sids": ["S03", ...], "score": float}, ...]

규칙 (모든 버전에서 동일하게 적용한다. 이웃 장면 사이 공백이 있으면 목표 길이를 넘을 수 있다.)
1. 점수 높은 장면부터 중심 장면으로 잡는다. 이미 다른 쇼츠에 들어간 장면은 중심이 될 수 없다
2. 중심 장면이 target보다 길면 장면 안에서 대사가 가장 많이 들어가는 target 길이 구간만 자른다
3. 짧으면 앞뒤 장면 중 점수 높은 쪽을 하나씩 붙인다. 다른 쇼츠에 들어간 장면은 붙이지 않는다
4. 붙이는 장면이 다 안 들어가면 남은 길이만큼만 자른다. 자르는 위치는 대사 경계에 맞춘다
5. 쇼츠는 이어진 구간 하나라서 segments는 항상 1개. 점수는 중심 장면 점수
   (같은 점수면 구간 안 장면들의 길이 가중 평균이 높은 쪽 먼저)
"""

MIN_TRIM_MS = 3000  # 붙이는 장면을 자를 때 이보다 짧게 남으면 붙이지 않는다


def _speech_ms(scene: dict, start: int, end: int) -> int:
    return sum(max(0, min(sp["end_ms"], end) - max(sp["start_ms"], start)) for sp in scene["speeches"])


def _best_window(scene: dict, target_ms: int) -> tuple[int, int]:
    """긴 장면 안에서 대사가 가장 많이 들어가는 target 길이 구간. 시작점은 장면 시작이나 대사 시작."""
    s0, e0 = scene["start_ms"], scene["end_ms"]
    starts = [s0] + [sp["start_ms"] for sp in scene["speeches"] if s0 <= sp["start_ms"] <= e0 - target_ms]
    best = max(starts, key=lambda st: (_speech_ms(scene, st, st + target_ms), -st))
    return best, best + target_ms


def _trim_tail(scene: dict, limit_end: int) -> int:
    """뒤에 붙이는 장면을 limit_end 안에서 끝낸다. 그 안에서 끝나는 마지막 대사 끝, 없으면 limit_end."""
    ends = [sp["end_ms"] for sp in scene["speeches"] if scene["start_ms"] < sp["end_ms"] <= limit_end]
    return max(ends) if ends else limit_end


def _trim_head(scene: dict, limit_start: int) -> int:
    """앞에 붙이는 장면을 limit_start부터 시작한다. 그 뒤에서 시작하는 첫 대사 시작, 없으면 limit_start."""
    starts = [sp["start_ms"] for sp in scene["speeches"] if limit_start <= sp["start_ms"] < scene["end_ms"]]
    return min(starts) if starts else limit_start


def make_shorts(scenes: list[dict], scores: dict[str, float], n: int, target_ms: int) -> list[dict]:
    idx = {s["sid"]: i for i, s in enumerate(scenes)}
    score = [float(scores.get(s["sid"], 0)) for s in scenes]
    used = [False] * len(scenes)
    shorts = []

    for c in sorted(range(len(scenes)), key=lambda i: (-score[i], i)):
        if len(shorts) == n:
            break
        if used[c]:
            continue
        center = scenes[c]
        if center["end_ms"] - center["start_ms"] >= target_ms:
            start, end = _best_window(center, target_ms)
            lo = hi = c
        else:
            start, end = center["start_ms"], center["end_ms"]
            lo = hi = c
            while end - start < target_ms:
                room = target_ms - (end - start)
                cands = []
                if lo > 0 and not used[lo - 1]:
                    cands.append((score[lo - 1], "prev"))
                if hi < len(scenes) - 1 and not used[hi + 1]:
                    cands.append((score[hi + 1], "next"))
                if not cands:
                    break
                side = max(cands)[1]
                nb = scenes[lo - 1] if side == "prev" else scenes[hi + 1]
                nb_len = nb["end_ms"] - nb["start_ms"]
                if nb_len <= room:
                    if side == "prev":
                        lo, start = lo - 1, nb["start_ms"]
                    else:
                        hi, end = hi + 1, nb["end_ms"]
                    continue
                # 다 안 들어가면 남은 길이만큼 대사 경계에서 자르고 끝낸다
                if side == "prev":
                    new_start = _trim_head(nb, nb["end_ms"] - room)
                    if nb["end_ms"] - new_start >= MIN_TRIM_MS:
                        lo, start = lo - 1, new_start
                else:
                    new_end = _trim_tail(nb, nb["start_ms"] + room)
                    if new_end - nb["start_ms"] >= MIN_TRIM_MS:
                        hi, end = hi + 1, new_end
                break

        for i in range(lo, hi + 1):
            used[i] = True
        span = [scenes[i] for i in range(lo, hi + 1)]
        weighted = sum(score[idx[s["sid"]]] * (min(s["end_ms"], end) - max(s["start_ms"], start)) for s in span)
        shorts.append({
            "segments": [[start, end]],
            "sids": [s["sid"] for s in span],
            "score": score[c],
            "_avg": weighted / (end - start),
        })

    shorts.sort(key=lambda x: (-x["score"], -x["_avg"]))
    for s in shorts:
        del s["_avg"]
    return shorts
