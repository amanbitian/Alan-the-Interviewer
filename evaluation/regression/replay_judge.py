"""Regression check for the live answer judge, on the original 15 interviews.

  python evaluation/regression/replay_judge.py --tag <name> [--gateway http://127.0.0.1:18090]

Needs the model gateway with the live model loaded (it calls the fast lane
only, one call at a time). Replays the 196 recorded judge calls of live run 3
(run3/live_calls.json) with TODAY's prompt files and Buddy's own decision code
(answer_assessment + the off-target re-ask rule), then scores them against
the hand labels (run3/gold_labels.json) and against the previous baseline
(run3/baseline-judge-outputs.json).

Writes run3/judge-<tag>.json. Prompts and rules are tuned on these 15
interviews, so treat a gain here as a regression check, not as evidence of
quality: use the held-out set and human labels for that.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from buddy.services.buddy.brain.answer_assessment import assess, parse_dims  # noqa: E402
from buddy.services.buddy.brain.conversation_guard import off_target_reask  # noqa: E402

PROMPTS = ROOT / "backend" / "prompts" / "defaults"
END = {"m4_domain": "Output ONLY the JSON object.", "m4_evaluator_fast": "Output the JSON object only."}
DATA = HERE / "run3"


def parse(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text).strip()
    try:
        return json.loads(text)
    except ValueError:
        try:
            return json.loads(text[text.index("{"): text.rindex("}") + 1])
        except ValueError:
            return None


def system_prompt(call_type: str, recorded: str) -> str:
    body = (PROMPTS / f"{call_type}.md").read_text(encoding="utf-8").split("---", 2)[2].strip()
    end = END[call_type]
    suffix = recorded[recorded.index(end) + len(end):] if end in recorded else ""
    return body if body.endswith(suffix.strip()) else body + suffix


def decide(out: dict, item: dict) -> dict:
    """What Buddy does with this judgement: final label and whether it re-asks."""
    ev = {k: out.get(k) for k in ("nextQuestionCategory", "classification", "needsFollowup", "followupHint",
                                  "answeredQuestion")}
    dims = parse_dims(out.get("dims"))
    if dims:
        ev, _ = assess(ev, dims, domain=item["callType"] == "m4_domain", stage_id=item["stage"], depth_remaining=1,
                       question=item["question"])
    meta = ev.get("nextQuestionCategory") == "no"
    reask = meta or off_target_reask(ev.get("answeredQuestion"), ev.get("classification"), already_reasked=False)
    good = ev.get("classification") == "specific" and not reask
    return {"good": good, "reask": reask, "label": ev.get("classification")}


def score(outputs: dict, items: dict, gold: dict) -> dict:
    tp = fp = tn = fn = off_hit = off_n = false_reask = on_n = 0
    track = {"m4_domain": [0, 0], "m4_evaluator_fast": [0, 0]}
    bad_json = 0
    for cid, g in gold.items():
        out = parse((outputs.get(cid) or {}).get("text"))
        if out is None:
            bad_json += 1
            continue
        d = decide(out, items[cid])
        if g["adequate"] is not None:
            track[items[cid]["callType"]][0] += d["good"] == g["adequate"]
            track[items[cid]["callType"]][1] += 1
            if g["adequate"]:
                tp, fn = tp + d["good"], fn + (not d["good"])
            else:
                fp, tn = fp + d["good"], tn + (not d["good"])
        if g["onTarget"] is False:
            off_n += 1
            off_hit += d["reask"]
        if g["onTarget"] is True:
            on_n += 1
            false_reask += d["reask"]
    n = tp + fp + tn + fn
    return {"agreement": round((tp + tn) / n, 3) if n else None, "goodRecognised": f"{tp}/{tp + fn}",
            "weakCalledGood": f"{fp}/{fp + tn}", "offTargetReasked": f"{off_hit}/{off_n}",
            "goodAnswersReasked": f"{false_reask}/{on_n}", "badJson": bad_json,
            "byTrack": {k: (f"{a}/{b}", round(a / b, 3) if b else None) for k, (a, b) in track.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--gateway", default="http://127.0.0.1:18090")
    args = ap.parse_args()
    items = {i["id"]: i for i in json.loads((DATA / "live_calls.json").read_text(encoding="utf-8")) if i["callType"] in END}
    gold = json.loads((DATA / "gold_labels.json").read_text(encoding="utf-8"))
    out_path = DATA / f"judge-{args.tag}.json"
    done = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    with httpx.Client(base_url=args.gateway + "/v1", trust_env=False, timeout=180) as api:
        for cid, item in items.items():
            if cid in done:
                continue
            messages = [{"role": "system", "content": system_prompt(item["callType"], item["request"]["messages"][0]["content"])},
                        *item["request"]["messages"][1:]]
            body = {**item["request"], "messages": messages, "model": "dgpu:9070xt", "temperature": 0.0, "seed": 42,
                    "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}
            t = time.perf_counter()
            r = api.post("/chat/completions", json=body, headers={"X-DGPU-Task-Label": item["callType"],
                                                                 "X-DGPU-No-History": "true"})
            data = r.json()
            done[cid] = {"ms": round((time.perf_counter() - t) * 1000),
                         "text": ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "",
                         "outputTokens": (data.get("usage") or {}).get("completion_tokens")}
    out_path.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    now = score(done, items, gold)
    base = score(json.loads((DATA / "baseline-judge-outputs.json").read_text(encoding="utf-8")), items, gold)
    ms = [v["ms"] for v in done.values()]
    print(json.dumps({"now": now, "baseline": base, "medianMs": statistics.median(ms) if ms else None}, indent=1))


if __name__ == "__main__":
    main()
