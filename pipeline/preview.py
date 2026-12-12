"""Generate an offline video, evidence and question viewer. Keep the HTML private."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
from pathlib import Path
from urllib.parse import quote


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def group_for(document, video_id):
    matches = [g for g in document["groups"] if g["video_id"] == video_id]
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching video in the evaluation file")
    return matches[0]


def preview_data(source: Path, drafts: Path | None = None, report: Path | None = None):
    """Copy only display fields for this video. Do not copy raw API responses or transcripts."""
    doc = read(source)
    duration = float(doc["duration_sec"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("A positive video duration is required")
    records, seen = [], set()
    for row in doc["records"]:
        rid = row["id"]
        if rid in seen:
            raise ValueError("Duplicate record ID")
        seen.add(rid)
        if not row.get("content"):
            continue
        spans = []
        for span in row.get("source", {}).get("support_intervals") or []:
            lo, hi = float(span["start_sec"]), float(span["end_sec"])
            if not 0 <= lo <= hi <= duration + 0.000001:
                raise ValueError("Evidence outside the source timeline")
            spans.append([lo, hi])
        records.append({"id": rid, "text": row["content"], "spans": sorted(spans)})
    records.sort(key=lambda r: r["spans"][0][0] if r["spans"] else math.inf)
    questions = []
    if drafts:
        for row in read(drafts):
            if not all(r in seen for r in row["record_ids"]):
                raise ValueError("Draft refers to a record absent from this source")
            fields = ("id", "question", "options", "correct_option", "record_ids", "blind", "informed")
            questions.append({name: row[name] for name in fields})
    result = {"video": doc["video_id"], "model": doc.get("model"), "duration": duration, "records": records,
              "questions": questions, "pairs": [], "shorts": [], "status": None}
    if report:
        doc_report = read(report)
        group = group_for(doc_report, doc["video_id"])
        result["status"] = group["status"]
        if doc_report["protocol"] != "pair_union_v2":
            raise ValueError("Use a pair_union_v2 report to display the three metrics")
        fields = ("reference", "candidate", "exam_size", "intersection", "union",
                  "reference_only_sec", "shared_sec", "candidate_only_sec",
                  "time_iou", "information_iou", "hybrid")
        result["pairs"] = [{name: p[name] for name in fields} for p in group.get("pair_scores", [])]
        plan_file = report.with_name("plan.json")
        if plan_file.is_file() and result["pairs"]:
            plan = group_for(read(plan_file), doc["video_id"])
            required = {p[side] for p in result["pairs"] for side in ("reference", "candidate")}
            result["shorts"] = [
                {key: item[key] for key in ("short_id", "segments_sec", "eligible_ids")}
                for item in plan["shorts"] if item["short_id"] in required
            ]
            if {s["short_id"] for s in result["shorts"]} != required:
                raise ValueError("Short IDs differ between plan and report")
            for short in result["shorts"]:
                vid, sid = doc["video_id"], short["short_id"]
                if not all(re.fullmatch(r"[a-zA-Z0-9_-]+", name) for name in (vid, sid)):
                    raise ValueError("Invalid video or short ID")
                response = report.parent / "responses" / vid / f"{sid}.json"
                if response.is_file():
                    answer = read(response)
                    if (answer["video_id"], answer["short_id"]) != (vid, sid):
                        raise ValueError("Saved answer is for another video or short")
                    short["choices"] = {row["id"]: row["selected"] for row in answer["answers"]}
    return result


def generate(video: Path, source: Path, out: Path, drafts: Path | None = None,
             report: Path | None = None, cuts=None):
    video, out = video.resolve(strict=True), out.resolve()
    if not video.is_file() or out.suffix.lower() != ".html":
        raise ValueError("Supply a video file and a .html output path")
    if out.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Keep the preview outside the public repository")
    if out in (video, source.resolve()) or any(p and p.resolve() == out for p in (drafts, report)):
        raise ValueError("Refusing to overwrite an input")
    data = preview_data(source, drafts, report)
    if cuts:
        if report or not all(0 <= a < b <= data["duration"] for a, b in cuts):
            raise ValueError("Use --cut with valid source times and without --report")
        data["cuts"] = cuts
    data["url"] = quote(Path(os.path.relpath(video, out.parent)).as_posix(), safe="/")
    # The script element is a raw-text context even for application/json.
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")


PAGE = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; media-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>VPICK · 영상 근거 탐색</title>
<style>
:root{--ink:#172a35;--muted:#506573;--line:#d7e0e3;--green:#00765f;--ref:#3776c9;--cand:#c65519;--soft:#eaf7f1}
*{box-sizing:border-box}
body{background:#f4f7f7;color:var(--ink);font:15px/1.55 system-ui,"Malgun Gothic",sans-serif;margin:0;word-break:keep-all;overflow-wrap:anywhere}
[hidden]{display:none!important}
main{margin:auto;width:min(1410px,95%);padding:22px 0}
header,.row,.label,.bar-title{display:flex;align-items:center;gap:12px}
header,.row,.bar-title{justify-content:space-between}
header{padding-bottom:18px;flex-wrap:wrap}
.logo{font-weight:900;font-size:22px;letter-spacing:-1px;color:var(--green)}
h1,h2,h3,p{margin:0}
h1{font-size:20px;letter-spacing:-.8px;padding-left:12px;border-left:1px solid var(--line)}
h2{font-size:17px;letter-spacing:-.5px}
h3{font-size:15px}
small,.sub,footer{color:var(--muted);font-size:13px}
.id{font:600 13px/1.4 ui-monospace,Consolas,monospace;overflow-wrap:anywhere}
button,select{border:1px solid var(--line);color:var(--ink);background:white;padding:7px 10px;border-radius:7px;cursor:pointer;font:inherit;font-size:13px}
button:hover,summary:hover{color:var(--green);background:var(--soft)}
button:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #138672;outline-offset:3px}
button:disabled{opacity:.5;cursor:default}
button[aria-pressed=true]{background:var(--green);border-color:var(--green);color:white}
.layout{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(350px,1fr);gap:18px;align-items:start}
.card{background:white;border:1px solid var(--line);border-radius:15px;overflow:hidden}
.stage{position:sticky;top:14px;min-width:0}
video{width:100%;display:block;max-height:48vh;aspect-ratio:16/9;object-fit:contain;background:#0c151f}
#warning{background:#fff3d3;padding:12px 18px;color:#783d10}
.timeline,.pane,.scores{padding:18px 20px}
.timeline .row{margin-bottom:12px}
#clock{color:var(--green);font-size:15px;font-variant-numeric:tabular-nums}
#playback{margin-bottom:16px;flex-wrap:wrap;gap:8px}
#playback button{font-weight:650}
#ref[aria-pressed=true]{background:var(--ref);border-color:var(--ref)}
#cand[aria-pressed=true]{background:#ab4614;border-color:#ab4614}
#progress{font-variant-numeric:tabular-nums}
#tracks{position:relative;margin-left:46px}
.lane{position:relative;height:16px;background:#edf1f2;border-radius:4px;margin:6px 0;cursor:crosshair}
.lane>span{position:absolute;left:-46px;font-size:12px;line-height:16px;font-weight:650}
.cut{position:absolute;min-width:4px;height:100%;border:0;border-radius:3px;padding:0;background:var(--track);opacity:.8}
.cut:hover,.cut.chosen{opacity:1;z-index:1;outline:2px solid #13232b;outline-offset:1px;background:var(--track)}
#head{position:absolute;top:-4px;bottom:-3px;width:2px;background:#0f2434;pointer-events:none;z-index:2}
#head:before{content:"";position:absolute;left:-4px;top:-2px;border-top:7px solid #0f2434;border-inline:5px solid transparent}
.ruler{display:flex;justify-content:space-between;margin-left:46px;font-variant-numeric:tabular-nums;font-size:11px;color:var(--muted)}
.pane{border-bottom:1px solid var(--line)}
.pane .sub{margin:5px 0 12px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
#events{overflow-y:auto;max-height:calc(100vh - 250px);min-height:180px;scrollbar-color:#c0d0d1 transparent}
article{padding:16px 20px;border-bottom:1px solid var(--line);border-left:4px solid transparent}
article:last-child{border-bottom:0}
article.active{border-left-color:var(--green);background:var(--soft)}
article .id{color:var(--green)}
article p{margin-top:9px}
.jump{padding:4px 8px;font-weight:600;font-size:12px;font-variant-numeric:tabular-nums}
.pass{font-size:12px;color:var(--green);font-weight:700}
.fail{font-size:12px;color:#86501d;font-weight:700}
details{border:1px solid var(--line);border-radius:9px;margin-top:10px;background:white;font-size:14px}
summary{padding:10px;cursor:pointer;border-radius:9px}
details>div{padding:0 12px 12px}
ul{padding:0;margin:6px 0 10px;list-style:none}
li{padding:4px 0}
li.right{font-weight:700;color:var(--green)}
#pair{max-width:58%}
.scores{margin-top:14px}
.meters{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin-top:16px}
.bar-title{align-items:baseline;flex-wrap:wrap;gap:3px;font-size:13px;font-weight:650}
strong{font-size:21px;letter-spacing:-.5px;font-variant-numeric:tabular-nums}
.rail{height:6px;background:#edf1f2;border-radius:8px;margin:6px 0}
.fill{height:100%;border-radius:8px}
footer{padding:16px 3px}
@media(max-width:900px){.layout{grid-template-columns:1fr}.stage{position:static}#events{max-height:65vh}main{max-width:740px}}
@media(max-width:540px){.timeline,.scores,.pane,article{padding:13px}.meters{gap:9px}.meters small{font-size:11px}h1{font-size:17px}.row{flex-wrap:wrap}#pair{max-width:100%}#clock{font-size:13px}}
</style>
</head>
<body>
<main>
<header><div class="label"><span class="logo">VPICK</span><h1>영상 근거 탐색</h1></div>
<div class="label"><small>본편</small><span class="id" id="video-id"></span></div></header>
<div class="layout">
<div class="stage">
<section class="card">
<video id="movie" controls playsinline preload="metadata" aria-label="본편 영상"></video>
<div id="warning" hidden role="alert"></div>
<div class="timeline">
<div class="row" id="playback" hidden>
<div class="chips" role="group" aria-label="재생할 편집 구간 선택">
<button id="full" aria-pressed="true">본편</button>
<button id="ref" aria-pressed="false">참조</button>
<button id="cand" aria-pressed="false">후보</button>
</div>
<small id="progress"></small>
</div>
<div class="row"><h2>원본 구간</h2><span id="clock"></span></div>
<div id="tracks"></div><div class="ruler" id="ruler"></div>
</div>
</section>
<section class="card scores" id="scores" hidden>
<div class="row"><h2>비교쌍 점수</h2><select id="pair" aria-label="참조와 후보 선택"></select></div>
<div id="meters" class="meters"></div><p class="sub" id="scoreNote"></p>
</section>
</div>
<section class="card">
<div class="pane"><div class="row"><h2 id="heading"></h2><button id="follow" aria-pressed="true">재생 위치 따라가기</button></div>
<p class="sub" id="caption"></p><div class="chips" id="filters"></div></div>
<div id="events"></div>
</section>
</div>
<footer>로컬 검토용 · 공개 저장소에 이 파일을 올리지 마세요. 사람의 구간 판정, 기록 보정과 문항 검수에 따라 결과가 달라질 수 있습니다.</footer>
</main>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const data = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
const movie = $("movie"), events = $("events"), pair = $("pair"), dur = data.duration;
const records = data.records, byId = new Map(records.map((r,i)=>[r.id,i]));
const shorts = new Map(data.shorts.map(s=>[s.short_id,s]));
const questions = data.questions;
const passed = q => q.blind !== q.correct_option && q.informed === q.correct_option;
const linked = records.map(r=>questions.filter(q=>q.record_ids.includes(r.id)));
let selected = -1, follow = true, mode = "all", mask = null;
let articles = new Map(), markers = new Map();
const el = (tag, text, cls) => {
  const item = document.createElement(tag);
  if(text != null) item.textContent = text;
  if(cls) item.className = cls;
  return item;
};
const pad = n=>String(n).padStart(2,"0");
const clock = t=>{
  const cs = Math.round(t*100);
  return pad(Math.floor(cs/6000))+":"+pad(Math.floor(cs/100)%60)+"."+pad(cs%100);
};
const pct = time=>Math.min(100,Math.max(0,100*time/dur));
const spanText = ([a,b]) => clock(a)+(b>a?"–"+clock(b):"");
function button(label,fn,cls) {
  const b = el("button", label, cls);
  b.type = "button";
  b.onclick = fn;
  return b;
}
function choose(i, scroll=true) {
  if(selected === i && !scroll) return;
  articles.get(selected)?.classList.remove("active");
  markers.get(selected)?.forEach(m=>m.classList.remove("chosen"));
  selected = i;
  const article = articles.get(i);
  article?.classList.add("active");
  markers.get(i)?.forEach(m=>m.classList.add("chosen"));
  if(article && scroll){
    const offset = article.getBoundingClientRect().top - events.getBoundingClientRect().top;
    if(offset < 0 || offset+Math.min(article.offsetHeight,140)>events.clientHeight) events.scrollTop += offset;
  }
}
// Preserve editing order, including repeated or reversed source positions.
let clip=null, frame=0;
function showMode(key) {
  for(const id of ["full","ref","cand"]) $(id).setAttribute("aria-pressed",String(id===key));
}
function resetClip() {
  clip=null;
  if(frame) cancelAnimationFrame(frame);
  frame=0;
  showMode("full");
  $("progress").textContent="본편 "+clock(dur);
}
function playPart(index) {
  clip.index=index;
  clip.finished=false;
  movie.currentTime=clip.spans[index][0];
  sync();
  if(movie.paused) movie.play().catch(()=>{ /* Native controls remain available. */ });
}
function playMode(key,spans) {
  resetClip();
  if(!spans?.length) return;
  clip={spans,total:spans.reduce((sum,[a,b])=>sum+b-a,0)};
  showMode(key);
  playPart(0);
  if(!movie.paused && !frame) frame=requestAnimationFrame(tick);
}
function advance() {
  if(!clip || clip.finished || movie.seeking || (movie.paused && !movie.ended)) return;
  const end=clip.spans[clip.index][1];
  if(movie.currentTime<end && !movie.ended) return;
  if(clip.index+1<clip.spans.length) {
    playPart(clip.index+1);
  } else {
    clip.finished=true;
    movie.pause();
    if(movie.currentTime>end) movie.currentTime=end;
    sync();
  }
}
function tick() {
  frame=0;
  advance();
  if(clip && !clip.finished && !movie.paused) frame=requestAnimationFrame(tick);
}
function jump(t,i) {
  resetClip();
  if(i != null && !articles.has(i)){mode="all"; renderList();}
  if(i != null) choose(i);
  movie.currentTime = Math.max(0,Math.min(t, dur));
  sync();
}
function sync() {
  const t = movie.currentTime;
  if(clip) {
    const part=clip.finished?"재생 완료":(clip.index+1)+"/"+clip.spans.length+" 구간";
    $("progress").textContent=part+" · 편집 길이 "+clock(clip.total);
  }
  $("clock").textContent = clock(t)+" / "+clock(dur);
  $("head").style.left = pct(t)+"%";
  if(!follow) return;
  const covers = r=>r.spans.some(([a,b])=>a<=t && t<(b===a?a+.3:b));
  if(articles.has(selected) && covers(records[selected])) return;
  const i = records.findIndex((r,i)=>articles.has(i) && covers(r));
  if(i !== selected) choose(i, i>=0);
}
function lane(name, color, ranges) {
  const track = el("div",null,"lane");
  track.style.setProperty("--track",color);
  track.onclick = e=>{
    if(e.target===track) jump(dur*e.offsetX/track.clientWidth);
  };
  const title=el("span",name);title.style.color=color;track.append(title);
  for(const {span,i} of ranges) {
    const label = (i==null ? name : records[i].id)+" · "+spanText(span);
    const segment = button(null,()=>jump(span[0],i),"cut");
    segment.setAttribute("aria-label",label);segment.title=label;
    segment.style.left="min(calc(100% - 4px),"+pct(span[0])+"%)";
    segment.style.width=pct(span[1]-span[0])+"%";
    if(i!=null){
      if(!markers.has(i)) markers.set(i,[]);
      markers.get(i).push(segment);
    }
    track.append(segment);
  }
  $("tracks").append(track);
}
function showQuestion(q) {
  const details = el("details"), title = el("summary");
  title.append(el("span", q.id+" · "+(passed(q)?"통과":"제외")+"  ",passed(q)?"pass":"fail"),
               document.createTextNode(q.question));
  details.append(title);
  const body = el("div"), ul = el("ul");
  for(const [key,text] of Object.entries(q.options)){
    const correct = key===q.correct_option;
    ul.append(el("li", key+"  "+text+(correct?"  ✓ 정답":""), correct?"right":""));
  }
  body.append(ul,el("small","무자료 "+q.blind+"  /  자료 제공 "+q.informed+"  ·  U는 판단 보류"));
  const p=data.pairs[Number(pair.value)];
  if(p && passed(q) && mask?.has(q.id)){
    const choice=sid=>{
      const key=shorts.get(sid)?.choices?.[q.id];
      if(!key) return "답안 없음";
      return key==="U"?"판단 보류":key+" · "+q.options[key];
    };
    body.append(el("p","참조  "+choice(p.reference)),el("p","후보  "+choice(p.candidate)));
  }
  const links=el("div",null,"chips");
  for(const rid of q.record_ids) {
    const i=byId.get(rid), time=records[i]?.spans[0]?.[0];
    if(time!=null) links.append(button("근거 "+rid,()=>jump(time,i),"jump"));
  }
  body.append(links);details.append(body);
  return details;
}
function renderList() {
  const old=selected;
  selected=-1;
  events.replaceChildren();articles.clear();$("filters").replaceChildren();
  const filters = [["all","전체 기록"],["linked","문항 연결"],["pair","이 쌍의 채점 문항"]];
  if(questions.length) for(const [key,label] of filters) {
    if(key==="pair" && !mask) continue;
    const b=button(label,()=>{mode=key;renderList();});
    b.setAttribute("aria-pressed",String(mode===key));$("filters").append(b);
  }
  records.forEach((r,i)=>{
    const qs = linked[i].filter(q=>mode!=="pair" || (passed(q) && mask.has(q.id)));
    if(mode!=="all" && !qs.length) return;
    const article=el("article"), top=el("div",null,"row"), times=el("div",null,"chips");
    for(const span of r.spans) times.append(button(spanText(span),()=>jump(span[0],i),"jump"));
    top.append(el("span",r.id,"id"),times);
    article.append(top,el("p",r.text));
    for(const q of qs) article.append(showQuestion(q));
    articles.set(i,article);events.append(article);
  });
  if(!articles.size)events.append(el("div","선택 조건에 맞는 기록이 없습니다.","pane"));
  $("heading").textContent="추출 기록 "+articles.size+"개";
  $("caption").textContent=(questions.length?"초안 "+questions.length+"개 중 "+questions.filter(passed).length+"개 선별. ":"")+
     "시각을 누르면 해당 장면으로 이동합니다.";
  choose(articles.has(old)?old:-1,false);
}
function scoreBoard() {
  $("tracks").replaceChildren();markers.clear();
  lane("근거","var(--green)",records.flatMap((r,i)=>r.spans.map(span=>({span,i}))));
  const p=data.pairs[Number(pair.value)];
  $("scores").hidden=!data.status;
  if(p){
    const r=shorts.get(p.reference), c=shorts.get(p.candidate);
    if(r && c){
      $("playback").hidden=false;
      $("ref").onclick=()=>playMode("ref",r.segments_sec);
      $("cand").onclick=()=>playMode("cand",c.segments_sec);
      lane("참조","var(--ref)",r.segments_sec.map(span=>({span})));
      lane("후보","var(--cand)",c.segments_sec.map(span=>({span})));
      mask=new Set([...r.eligible_ids,...c.eligible_ids]);
    }
    const seconds = n=>Number(n.toFixed(3))+"초";
    const total=p.shared_sec+p.reference_only_sec+p.candidate_only_sec;
    const values = [
      ["시간 IoU",p.time_iou,"var(--ref)",seconds(p.shared_sec)+" / "+seconds(total)],
      ["정보 IoU",p.information_iou,"var(--green)",p.intersection+" / "+p.union+"문항"],
      ["하이브리드",p.hybrid,"var(--cand)","공통 시간과 추가 정보"]
    ];
    $("meters").replaceChildren();
    for(const [label,score,color,explanation] of values) {
      const meter=el("div"), top=el("div",null,"bar-title");
      top.append(el("span",label),el("strong",score.toFixed(4)));
      const rail=el("div",null,"rail"), fill=el("div",null,"fill");
      fill.style.width=(100*score)+"%";fill.style.background=color;rail.append(fill);
      meter.append(top,rail,el("small",explanation));$("meters").append(meter);
    }
    $("scoreNote").textContent="채점 범위 "+p.exam_size+"문항 · 선택한 참조와 후보 한 쌍의 결과입니다.";
  }else if(data.cuts){
    $("playback").hidden=false;
    $("ref").hidden=true;
    $("cand").textContent="편집 구간 재생";
    $("cand").onclick=()=>playMode("cand",data.cuts);
    lane("편집","var(--cand)",data.cuts.map(span=>({span})));
  }else if(data.status){
    pair.hidden=true;$("meters").hidden=true;
    $("scoreNote").textContent="이 본편의 비교쌍 점수가 아직 없습니다.";
  }
  const head=el("div");head.id="head";$("tracks").append(head);
  renderList();sync();
}
$("video-id").textContent=[data.video,data.model].filter(Boolean).join(" · ");
for(let i=0;i<=4;i++) $("ruler").append(el("span",clock(dur*i/4).slice(0,-3)));
data.pairs.forEach((p,i)=>pair.add(new Option(p.reference+"  ↔  "+p.candidate,i)));
pair.onchange=()=>{movie.pause();resetClip();scoreBoard();};
$("full").onclick=()=>{
  resetClip();
  movie.currentTime=0;
  movie.play().catch(()=>{});
};
$("follow").onclick=()=>{follow=!follow;$("follow").setAttribute("aria-pressed",String(follow));sync();};
movie.ontimeupdate=()=>{advance();sync();};
movie.onseeking=sync;
movie.onseeked=()=>{
  if(clip && !clip.finished) {
    const t=movie.currentTime;
    const [a,b]=clip.spans[clip.index];
    if(t<a-.001 || t>b+.001) {
      const index=clip.spans.findIndex(([lo,hi])=>lo<=t && t<hi);
      if(index>=0) clip.index=index;
      else resetClip();
    }
  }
  sync();
};
movie.onplay=()=>{
  if(clip?.finished) playPart(0);
  if(clip && !frame) frame=requestAnimationFrame(tick);
};
movie.onended=advance;
movie.onloadedmetadata=()=>{
  if(Math.abs(movie.duration-dur)>.25){
    $("warning").hidden=false;
    $("warning").textContent="영상 길이와 추출 기록의 길이가 다릅니다. 같은 본편에서 만든 자료인지 확인하세요.";
  }
};
movie.onerror=()=>{$("warning").hidden=false;$("warning").textContent="영상 파일 경로와 브라우저의 동영상 형식 지원 여부를 확인하세요.";};
resetClip();scoreBoard();
movie.src=data.url;
</script>
</body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--drafts", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cut", type=float, nargs=2, metavar=("START", "END"), action="append",
                        help="Preview a sequence of source ranges in seconds without scoring")
    args = parser.parse_args()
    generate(args.video, args.source, args.out, args.drafts, args.report, args.cut)


if __name__ == "__main__":
    main()
