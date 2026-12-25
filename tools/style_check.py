"""Do the four interviewer styles give the same score to the same answers?

    python tools/style_check.py                      # strong, average and weak answers, 5 questions each, all four styles
    python tools/style_check.py --set strong         # one set
    python tools/style_check.py --repeat 3           # three rounds, which takes out most of the scorer's own noise
    python tools/style_check.py --show               # also prints what Buddy said
    python tools/style_check.py --dry                # no model: prepared follow-ups, no scores

The same fixed answers go through the real interview code (`blueprint/live.py`) once for each style, and then to the
interview's own scorer. Buddy may ask in another order, so a style can hear a point later, but the score must stay within
0.3. Needs the model server (BUDDY_CHECK_URL, usually http://127.0.0.1:8081). Reads the question bank, writes nothing.
A round with all sets makes about 200 model calls. Ends with code 1 when two styles are more than 0.3 apart.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 0.3

# question → for each set the first answer and two answers to follow-ups.
ANSWERS: dict[str, dict[str, list[str]]] = {
    "software_developer-medium-1": {
        "strong": [
            "Both requests read the stock at almost the same time, both see one left, and then both write zero. So the problem is the gap "
            "between reading and writing. I close it by doing both in one step in the database: update the stock to stock minus one where "
            "the stock is above zero, and only confirm the order when a row was really changed.",
            "The slower customer gets no row changed, so I tell them right away that the item was just sold and offer to notify them. They "
            "are never charged, because payment comes after the reservation.",
            "I test it by starting fifty purchases at the same moment against one item, and I check that exactly one succeeds and the "
            "stock is zero, never below."],
        "average": [
            "I think both of them read the stock before the other one saved it, so both see one item. I would use a transaction or a lock.",
            "The lock makes the second request wait until the first one is finished, and then it reads zero.",
            "The other customer would get an error message. I would try it with two browsers."],
        "weak": [
            "That should not happen normally. Maybe the server was too slow, so I would take a bigger server.",
            "I would also check the stock in the browser before the button is shown.",
            "I would send them an email later, I guess."],
    },
    "software_developer-medium-2": {
        "strong": [
            "First I ask how often each product is read compared with how often it changes, because a cache only pays off with many reads and "
            "few writes. Then I ask how old a price may be, since showing yesterday's price can cost money.",
            "When a price changes, the write also deletes the entry, and entries expire after five minutes in case a delete gets lost. For "
            "the final price at checkout I read the database.",
            "If the cache dies on the busiest day, all reads hit the database at once. So I limit how many requests may load the same "
            "product, and I test that the database survives with an empty cache."],
        "average": [
            "I would ask which queries are slow and how often the products are read. If the same products are read a lot, a cache helps.",
            "Prices could be old for a short time. I would let the entries expire after a few minutes.",
            "If the cache is down, we read from the database again."],
        "weak": [
            "A cache makes everything faster, so I would just agree and use Redis.",
            "Redis keeps the data in memory, so it is always up to date.",
            "Redis does not really go down."],
    },
    "software_developer-medium-4": {
        "strong": [
            "My threads wait for the slow service until none is left, so everything hangs. First I set a time limit of about one second, "
            "because a normal answer takes 200 milliseconds.",
            "I try once or twice more with a growing pause and a bit of randomness, and only because looking up an address changes nothing. "
            "I would not blindly repeat something like a payment.",
            "When it keeps failing, I stop calling it for 30 seconds and let the user type the address by hand. The order goes on, and we "
            "check the address later."],
        "average": [
            "I would add a timeout to the call, so we don't wait 30 seconds. Maybe five seconds.",
            "If it fails, I try it again three times.",
            "If it still does not work, the user sees an error and can try later."],
        "weak": [
            "I would call the company and tell them to make their service faster.",
            "I could show a loading picture, so people know that they have to wait.",
            "Then they reload the page and it usually works."],
    },
    "ai_engineer-medium-4": {
        "strong": [
            "I first measure where the eight seconds go, for each step: search, reranking, time to the first word and writing the answer. "
            "I look at the slowest five percent of requests, not only the average.",
            "Then I stream the answer, so people see the first words after about one second, and I show what is happening while we search.",
            "To make it really faster I send three passages instead of ten, run the two searches at the same time, use a smaller model for "
            "easy questions, and measure again that the answers did not get worse."],
        "average": [
            "I would look at the logs to see which part is slow. Probably it is the model.",
            "I would use a smaller model or a shorter prompt.",
            "Streaming would also help, so that the user sees something earlier."],
        "weak": [
            "Large models are slow, so there is not much that you can do.",
            "I would buy a faster graphics card.",
            "Users will get used to it, eight seconds is not that long."],
    },
    "data_scientist-medium-1": {
        "strong": [
            "I would not stop yet. If we look every day and stop at the first good moment, we will often launch something that has no real "
            "effect, because random ups and downs look like wins.",
            "Before the test we should have agreed on the smallest effect we care about and the number of visitors for it. I go back to that "
            "plan and finish it, or we use a method that allows looking early.",
            "Three days also miss the weekend, and regular customers may just be curious about something new. So I run it for at least two "
            "whole weeks."],
        "average": [
            "Three days is too short. The result may be just luck, so I would wait for more data.",
            "I would check if the p value is below five percent.",
            "Weekends can be different from working days, so one week would be better."],
        "weak": [
            "If the new page is ahead, it is better. I would launch it.",
            "The team knows the product, so I trust them.",
            "We can always go back later if the sales go down."],
    },
}
SETS = ("strong", "average", "weak")
NOTHING_MORE = "That is all I can say about it."


def interview(style: str, answers: list[list[str]], stages: list[dict], ask, show: bool) -> list[dict]:
    """One interview with fixed answers, in the form the scorer reads."""
    from buddy.services.buddy.blueprint import live
    from buddy.timeutil import utc_now

    plan = {**mini(stages), "reserve": [], "style": {}}
    plan["setup"]["interviewerStyle"] = style
    record = [{"stageId": stage["id"], "lines": [], "said": [], "hints": 0, "explanations": 0, "code": None} for stage in stages]
    state = SimpleNamespace(stage_idx=0, followup_per_stage={}, active_question_text=stages[0]["question"], session_id="style-check")
    record[0]["lines"].append({"buddy": stages[0]["question"], "move": ""})

    def role_lines(index: int) -> list[dict]:
        return [{"role": "buddy" if "buddy" in line else "you", "text": line.get("buddy") or line["candidate"]} for line in record[index]["lines"]]

    # The turns are kept here and not in a database, and the model is asked directly.
    live.conversation = lambda _session, _stages, index, text, _heard=None: [*role_lines(index), {"role": "you", "text": text}]
    live.earlier_answers = lambda _session, _stages, index: [x["text"] for i in range(index) for x in role_lines(i) if x["role"] == "you"]
    live._think = lambda _session, system, user, _text, tokens=260: ask(live.Turn, "m4_blueprint", system, user, tokens)
    session, brain, number = SimpleNamespace(id="style-check", user_id=None, started_at=utc_now()), live.BlueprintBrain(), 0
    for _ in range(12 * len(stages)):
        index = state.stage_idx
        told = sum("candidate" in line for line in record[index]["lines"])
        text = answers[index][told] if told < len(answers[index]) else NOTHING_MORE
        reply = brain.advance({"session": session, "preloadedPlan": plan, "preloadedState": state,
                               "candidateTurn": SimpleNamespace(content_text=text)}, 60 * 60_000)
        number += 1
        record[index]["lines"].append({"answerId": number, "candidate": text, "seconds": None})
        if show:
            print(f"    they:  {text}\n    Buddy: {reply['nextQuestion']}")
        if reply["interviewComplete"]:
            break
        move = reply["branchFired"] or ""
        record[state.stage_idx]["lines"].append({"buddy": reply["nextQuestion"], "move": move})
        record[state.stage_idx]["hints"] += move == "hint"
        record[state.stage_idx]["explanations"] += move == "teach"
    return record


def mini(stages: list[dict]) -> dict:
    from buddy.services.buddy.questions.judge import mini_plan

    plan = mini_plan(stages[0])
    return {**plan, "setup": {**plan["setup"], "interviewMode": "coach"}, "stages": stages}


def scores(stages: list[dict], record: list[dict], ask) -> list[float | None]:
    from buddy.services.buddy.blueprint import scoring

    plan, out = mini(stages), []
    for group in scoring.questions(plan, record):
        system, user = scoring.judge_messages(plan, record, group["group"])
        found = ask(scoring.Judgement, scoring.CALL_TYPE, system, user, scoring.JUDGE_TOKENS)
        out.append(scoring.checked(plan, group, found, group["answers"])["score"])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=SETS, action="append", help="only this set of answers (may be given more than once)")
    parser.add_argument("--repeat", type=int, default=1, help="rounds with another seed (default 1)")
    parser.add_argument("--show", action="store_true", help="print the conversations")
    parser.add_argument("--dry", action="store_true", help="no model: only checks that every style can finish")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT / "backend"))
    from buddy.services.buddy.blueprint import rules, talk_bank
    from buddy.services.buddy.questions import judge

    records = {r["id"]: r for r in talk_bank.every_record("skills")}
    stages = [talk_bank._stage("skill", records[key], section="skills", skill=records[key]["skill"], minutes=5) for key in ANSWERS]
    stages = [{**stage, "id": f"s{n}", "group": f"g{n}"} for n, stage in enumerate(stages, 1)]

    def nobody(*_):
        raise RuntimeError("no model in a dry run")

    worst = 0.0
    for name in args.set or SETS:
        fixed = [ANSWERS[key][name] for key in ANSWERS]
        found: dict[str, list[list[float | None]]] = {style: [] for style in rules.STYLES}
        for turn in range(args.repeat):
            for style in rules.STYLES:
                if args.show or args.dry:
                    print(f"\n{name}, {style}")
                ask = nobody if args.dry else judge.asker(seed=turn)
                record = interview(style, fixed, stages, ask, args.show)
                if args.dry:
                    print(f"  {sum('candidate' in line for item in record for line in item['lines'])} answers, finished")
                else:
                    found[style].append(scores(stages, record, ask))
        if args.dry:
            continue
        print(f"\n{name:<10}" + "".join(f"{key.split('_')[0][:6]}{key[-2:]:<5}" for key in ANSWERS) + "average")
        averages = {}
        for style, rounds in found.items():
            each = [mean(known) if (known := [r[i] for r in rounds if r[i] is not None]) else None for i in range(len(stages))]
            averages[style] = mean([x for x in each if x is not None] or [0.0])
            print(f"  {style:<8}" + "".join(f"{'-' if x is None else format(x, '.2f'):<11}" for x in each) + f"{averages[style]:.2f}")
        apart = max(averages.values()) - min(averages.values())
        worst = max(worst, apart)
        print(f"  furthest apart: {apart:.2f} ({'fine' if apart <= LIMIT else f'more than {LIMIT}'})")
    return 1 if worst > LIMIT else 0


if __name__ == "__main__":
    raise SystemExit(main())
