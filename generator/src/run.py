"""생성기 전체 실행: 장면 채점 → 구간화 → (v4만) 리랭킹 → 쇼츠 k개 저장.

생성기 폴더에서 실행한다 (outputs/, logs/, .env는 생성기 폴더 안, 입력은 프로젝트 폴더의 data/scenes).

python src/run.py --version v1 --count-only                    # 채점 입력 토큰 추정 (API 사용)
python src/run.py --version v1                                 # data/scenes 전체 × 반복 3회, Batch API
python src/run.py --version v1 --videos VIDEO_ID --repeats 1 --direct   # 1건 바로 호출 (점검용)

- 이미 저장된 결과(outputs/{버전}/...)는 건너뛴다. 중간에 끊겨도 같은 명령을 다시 실행하면 이어서 한다
- Batch를 보낸 뒤 끊기면 outputs/{버전}/pending_{단계}.json에 batch_id가 남아 있어서, 다시 실행하면
  새로 보내지 않고 그 Batch 결과를 기다린다 (중복 과금 방지)
- 거절·오류 건은 저장하지 않고 logs/calls.jsonl에만 남긴다. 다시 실행하면 그 건만 다시 보낸다
- 구간화는 src/segment.py의 make_shorts(scenes, scores, n, target_ms)를 쓴다 (아래 run_segment 참고)

결과: outputs/{버전}/shorts/{유튜브 ID}_r{반복}.json → export.py로 Judge 전달 파일을 만든다.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import anthropic

import rerank
import score
from api import ROOT, error_log, estimate_cost, load_config, output_path, save_json, version_cfg, write_log
from load import all_videos, load_scenes, scene_table

KST = timezone(timedelta(hours=9))
POLL_SEC = 60


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")


def custom_id(version: str, youtube_id: str, repeat: int) -> str:
    # Batch custom_id는 영문·숫자·_·-만, 64자 이내
    return f"{version}_r{repeat}_{youtube_id}"


# ---------- Claude 호출 (바로 / Batch) ----------

def run_direct(client: anthropic.Anthropic, jobs: list[dict], on_result) -> None:
    import anthropic

    for i, job in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] {job['youtube_id']} r{job['repeat']} 호출 중 ...", flush=True)
        t0 = time.time()
        try:
            message = client.messages.create(**job["params"])
        except anthropic.APIStatusError as e:
            write_log(error_log(job["stage"], job["youtube_id"], job["version"], job["repeat"], "direct",
                                f"{e.status_code} {e.message}"))
            print(f"  오류 {e.status_code}: {e.message}")
            continue
        log = on_result(job, message, "direct", time.time() - t0)
        print(f"  {log['stop_reason']}, 입력 {log['input_tokens']:,} / 출력 {log['output_tokens']:,}, "
              f"${log['cost_usd']:.4f}, {log['elapsed_sec']}초")


def run_batch(client: anthropic.Anthropic, version: str, stage: str, jobs: list[dict], on_result) -> None:
    """Batch를 보내고 끝날 때까지 기다린 뒤 결과를 처리한다. 보낸 batch_id는 pending 파일에 남긴다."""
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    pending_path = ROOT / "outputs" / version / f"pending_{stage}.json"
    if pending_path.exists():
        pending = json.loads(pending_path.read_text(encoding="utf-8"))
        print(f"보내 둔 Batch {pending['batch_id']} ({pending['created']})를 이어서 기다립니다")
    else:
        if not jobs:
            return
        batch = client.messages.batches.create(requests=[
            Request(custom_id=j["custom_id"], params=MessageCreateParamsNonStreaming(**j["params"]))
            for j in jobs
        ])
        pending = {
            "batch_id": batch.id,
            "created": now_kst(),
            # 결과 처리에 필요한 정보만 (params는 다시 만들 수 있어서 빼 둔다)
            "jobs": {j["custom_id"]: {k: v for k, v in j.items() if k != "params"} for j in jobs},
        }
        save_json(pending_path, pending)
        with open(ROOT / "logs" / "batches.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"batch_id": batch.id, "version": version, "stage": stage,
                                "requests": len(jobs), "created": pending["created"]}, ensure_ascii=False) + "\n")
        print(f"Batch {batch.id} 보냄 ({len(jobs)}건, {pending['created']})")

    t0 = time.time()
    while True:
        b = client.messages.batches.retrieve(pending["batch_id"])
        if b.processing_status == "ended":
            break
        c = b.request_counts
        print(f"  {now_kst()} 처리 중 {c.processing}, 완료 {c.succeeded}, 오류 {c.errored} "
              f"(대기 {int(time.time() - t0) // 60}분)", flush=True)
        time.sleep(POLL_SEC)
    print(f"Batch 끝남 {now_kst()}")

    total = 0.0
    for r in client.messages.batches.results(pending["batch_id"]):
        job = pending["jobs"].get(r.custom_id)
        if job is None:
            continue
        if r.result.type == "succeeded":
            # Batch는 건별 처리 시간을 알 수 없어서 elapsed는 비워 둔다 (전체 대기 시간은 batches.jsonl)
            log = on_result(job, r.result.message, "batch", None)
            total += log["cost_usd"]
        else:
            detail = r.result.type
            if r.result.type == "errored":
                detail += f" {r.result.error.error.type}: {r.result.error.error.message}"
            write_log(error_log(stage, job["youtube_id"], version, job["repeat"], "batch", detail))
            print(f"  {r.custom_id}: {detail}")
    with open(ROOT / "logs" / "batches.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"batch_id": pending["batch_id"], "version": version, "stage": stage,
                            "ended": now_kst(), "cost_usd": round(total, 6)}, ensure_ascii=False) + "\n")
    pending_path.unlink()
    print(f"Batch 비용 약 ${total:.4f}")


def call(client, args, version: str, stage: str, jobs: list[dict], on_result) -> None:
    if args.direct:
        run_direct(client, jobs, on_result)
    else:
        run_batch(client, version, stage, jobs, on_result)


# ---------- 단계별 ----------

def score_jobs(version: str, videos: list[str], repeats: int, cfg: dict) -> list[dict]:
    jobs = []
    for yid in videos:
        params = score.build_params(yid, version, cfg)
        for r in range(1, repeats + 1):
            if not output_path(version, "scores", yid, r).exists():
                jobs.append({"stage": score.STAGE, "custom_id": custom_id(version, yid, r),
                             "youtube_id": yid, "version": version, "repeat": r, "params": params})
    return jobs


def on_score(job, message, mode, elapsed):
    return score.handle(job["youtube_id"], job["version"], job["repeat"], mode, message, elapsed)


def run_segment(version: str, videos: list[str], repeats: int, cfg: dict) -> None:
    """점수 → 후보 쇼츠. 리랭킹 버전은 k보다 많은 후보(config candidates)를 만든다.

    segment.make_shorts(scenes, scores, n, target_ms) 약속:
      scenes: load.scene_table() 결과, scores: {sid: 점수}, n: 만들 개수, target_ms: 목표 길이
      반환: 점수 높은 순 [{"segments": [[start_ms, end_ms], ...], "sids": ["S03", ...], "score": float}, ...]
    """
    import segment

    vc = version_cfg(cfg, version)
    n = cfg["candidates"] if vc.get("rerank_prompt") else cfg["k"]
    for yid in videos:
        scenes = scene_table(load_scenes(yid))
        for r in range(1, repeats + 1):
            src = output_path(version, "scores", yid, r)
            dst = output_path(version, "candidates", yid, r)
            if not src.exists() or dst.exists():
                continue
            scores = {s["sid"]: s["score"] for s in json.loads(src.read_text(encoding="utf-8"))["scores"]}
            cands = segment.make_shorts(scenes, scores, n, cfg["target_sec"] * 1000)
            save_json(dst, cands)


def rerank_jobs(version: str, videos: list[str], repeats: int, cfg: dict) -> list[dict]:
    jobs = []
    for yid in videos:
        for r in range(1, repeats + 1):
            src = output_path(version, "candidates", yid, r)
            if not src.exists() or output_path(version, "rerank", yid, r).exists():
                continue
            cands = json.loads(src.read_text(encoding="utf-8"))
            jobs.append({"stage": rerank.STAGE, "custom_id": custom_id(version, yid, r),
                         "youtube_id": yid, "version": version, "repeat": r, "n_candidates": len(cands),
                         "params": rerank.build_params(yid, version, cfg, cands)})
    return jobs


def on_rerank(job, message, mode, elapsed):
    return rerank.handle(job["youtube_id"], job["version"], job["repeat"], mode, message, elapsed,
                         job["n_candidates"])


def select_shorts(cands: list[dict], vpick_id: dict, k: int, order: list[int] | None = None) -> list[dict]:
    """점수 순서 또는 재정렬 순서로 상위 k개를 골라 원본 장면 ID를 붙인다."""
    ranked = range(len(cands)) if order is None else order
    shorts = []
    for rank, idx in enumerate(ranked[:k], 1):
        c = cands[idx]
        shorts.append({
            "rank": rank,
            "segments": c["segments"],
            "sids": c["sids"],
            "scene_ids": [vpick_id[s] for s in c["sids"]],
            "score": c["score"],
            **({"candidate_rank": idx + 1} if order is not None else {}),
        })
    return shorts


def finalize(version: str, videos: list[str], repeats: int, cfg: dict) -> list[str]:
    """후보(+리랭킹 순서)에서 상위 k개를 골라 shorts 파일로 저장. 못 만든 건 목록으로 돌려준다."""
    use_rerank = bool(version_cfg(cfg, version).get("rerank_prompt"))
    missing = []
    for yid in videos:
        vpick_id = {s["sid"]: s["scene_id"] for s in scene_table(load_scenes(yid))}
        for r in range(1, repeats + 1):
            dst = output_path(version, "shorts", yid, r)
            if dst.exists():
                continue
            cand_path = output_path(version, "candidates", yid, r)
            rr_path = output_path(version, "rerank", yid, r)
            if not cand_path.exists() or (use_rerank and not rr_path.exists()):
                missing.append(f"{yid} r{r}")
                continue
            cands = json.loads(cand_path.read_text(encoding="utf-8"))
            order = json.loads(rr_path.read_text(encoding="utf-8"))["order"] if use_rerank else None
            shorts = select_shorts(cands, vpick_id, cfg["k"], order)
            save_json(dst, {"longform_id": yid, "version": version, "repeat": r, "shorts": shorts})
    return missing


# ---------- 비용 미리 보기 ----------

def count_all(client, version: str, videos: list[str], repeats: int, cfg: dict) -> None:
    total = 0
    for yid in videos:
        params = score.build_params(yid, version, cfg)
        print(f"{yid}: ", end="")
        total += score.count_only(client, params) * repeats
    cost = estimate_cost(cfg["model"], {"input_tokens": total}, batch=True)
    print(f"채점 단계 합계 (영상 {len(videos)}편 × {repeats}회): 입력 {total:,} 토큰, Batch 입력만 약 ${cost:.2f}")
    print("(캐시가 맞으면 2·3회차 입력은 더 싸고, 출력 토큰·v4 리랭킹 비용은 별도)")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--version", required=True)
    p.add_argument("--videos", nargs="+", help="유튜브 ID. 옵션을 생략하면 기본 대상 전체")
    p.add_argument("--repeats", type=int, help="반복 횟수. 비우면 config.json repeats")
    p.add_argument("--direct", action="store_true", help="Batch 대신 한 건씩 바로 호출 (점검용)")
    p.add_argument("--count-only", action="store_true")
    args = p.parse_args()

    cfg = load_config()
    version_cfg(cfg, args.version)
    if args.repeats is not None and args.repeats < 1:
        p.error("--repeats는 1 이상이어야 합니다.")
    videos = args.videos or all_videos()
    repeats = args.repeats or cfg["repeats"]
    if not videos or len(videos) != len(set(videos)):
        p.error("영상 목록이 비어 있거나 같은 ID가 여러 번 들어 있습니다.")

    import anthropic
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    client = anthropic.Anthropic()
    (ROOT / "logs").mkdir(exist_ok=True)

    if args.count_only:
        count_all(client, args.version, videos, repeats, cfg)
        return

    print(f"{args.version}: 영상 {len(videos)}편 × {repeats}회, {cfg['model']} effort {cfg['effort']} ({now_kst()})")
    call(client, args, args.version, score.STAGE, score_jobs(args.version, videos, repeats, cfg), on_score)
    run_segment(args.version, videos, repeats, cfg)
    if version_cfg(cfg, args.version).get("rerank_prompt"):
        call(client, args, args.version, rerank.STAGE, rerank_jobs(args.version, videos, repeats, cfg), on_rerank)
    missing = finalize(args.version, videos, repeats, cfg)
    done = len(videos) * repeats - len(missing)
    print(f"쇼츠 저장 {done}/{len(videos) * repeats}건 → outputs/{args.version}/shorts/")
    if missing:
        print("못 만든 건 (거절·오류, logs/calls.jsonl 확인 후 다시 실행): " + ", ".join(missing))


if __name__ == "__main__":
    main()
