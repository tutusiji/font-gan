"""Build an offline blind transcription packet with expected labels stored separately."""

from __future__ import annotations

import argparse
import base64
import json
import random
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.ocr import _is_chinese
from scripts.evaluate_content_router import cohort_records, read_reports
from scripts.style_eval_protocol import assert_disjoint_cohorts, digest, write_json


def collect_items(reports, seed: int, per_writer: int):
    assert_disjoint_cohorts(test=cohort_records(reports))
    rng = random.Random(seed)
    items = []
    for path, report in sorted(reports, key=lambda item: item[1]["writer"]):
        got = sorted(report["held_out"])
        rng.shuffle(got)
        for label in got[:per_writer]:
            for name, method in (("genuine", "truth"), ("learned", "personal_style"), ("analytical", "analytical_style")):
                glyph = path.parent / method / f"U+{ord(label):04X}.png"
                if name == "genuine" and not glyph.is_file():
                    raise ValueError(f"Missing genuine control glyph for {label}: {path}")
                items.append((report["writer"], label, name, glyph))
    rng.shuffle(items)
    return items


def make_packet(output: Path, items, report_hashes=None) -> str:
    review_dir = output / "reviewer"
    review_dir.mkdir(parents=True, exist_ok=False)
    questions, cards = {}, []
    for index, (writer, label, method, glyph) in enumerate(items, 1):
        question = f"Q{index:04d}"
        present = glyph.is_file()
        questions[question] = {"writer": writer, "target": label, "method": method,
                               "present": present, "image_sha256": digest(glyph) if present else None}
        if not present:
            continue  # Missing outputs are logged as known failures, with no meaningless reader task.
        image = base64.b64encode(glyph.read_bytes()).decode("ascii")
        cards.append(f'''<li><label for="{question}">{question}</label><img alt="题目字形"
src="data:image/png;base64,{image}" width="106" height="106" loading="lazy">
<input id="{question}" name="{question}" autocomplete="off" spellcheck="false" maxlength="2" required
aria-describedby="instructions"></li>''')
    if not cards:
        raise ValueError("No glyphs are available to transcribe")
    key = {"questions": questions, "report_sha256_by_writer": report_hashes or {}}
    packet_id = sha256(json.dumps(key, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
    write_json(output / "answer-key.json", {"packet_id": packet_id, **key})
    template = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>逐字盲读</title><style>
body{max-width:900px;margin:24px auto;padding:0 12px;background:#f5f5ef;color:#202a26;font:16px/1.55 system-ui,sans-serif}
h1{margin-block:0;color:#17473c}ul{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:9px;margin:14px 0;padding:0;list-style:none}
li{display:grid;gap:6px;justify-items:center;padding:10px;background:white;border:1px solid #e3e7df;border-radius:9px}
input,button{padding:6px 9px;border:1px solid #d9e3d9;border-radius:6px;font:inherit}li input{width:75px;text-align:center}
button{margin:10px 0;background:#17473c;color:white;cursor:pointer}
</style><body><h1>逐字盲读</h1><p id="instructions">每格输入你读到的一个汉字。看不清可输入「?」。请独立作答。</p>
<form id="review"><label>评阅者代号 <input id="reviewer" maxlength="80" autocomplete="off" required></label>
<ul>__CARDS__</ul><button type="submit">下载答卷</button> <output id="status" role="status"></output></form>
<script>
document.querySelector('#review').addEventListener('submit', event => {
  event.preventDefault();
  const status = document.querySelector('#status'), reviewer = document.querySelector('#reviewer').value.trim();
  const answers = Object.fromEntries(Array.from(new FormData(event.currentTarget), ([key, value]) => [key, value.trim()]));
  const hanzi = /^[\\u3400-\\u4DBF\\u4E00-\\u9FFF\\u{20000}-\\u{2A6DF}]$/u;
  if (!reviewer || Object.values(answers).some(value => value !== '?' && !hanzi.test(value))) {
    status.textContent = '请填写评阅者代号，每格填一个汉字或问号。'; return;
  }
  const json = JSON.stringify({ packet_id: '__PACKET_ID__', reviewer, answers }, null, 2);
  const url = URL.createObjectURL(new Blob([json], {type:'application/json'})), link = document.createElement('a');
  link.href = url; link.download = 'glyph-transcription.json'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1500);
  status.textContent = '答卷已生成。';
});
</script></body></html>'''
    public = template.replace("__CARDS__", "".join(cards)).replace("__PACKET_ID__", packet_id)
    (review_dir / "review.html").write_text(public, encoding="utf-8")
    return packet_id


def outcome_counts(counts: Counter):
    labels = ("correct", "wrong", "unreadable", "missing")
    output = {label: counts[label] for label in labels}
    total = sum(output.values())
    return {"trials": total, "accuracy": counts["correct"] / total if total else None, **output}


def routing_sources(routing):
    if routing is None:
        return {}
    return {name: {(writer["writer"], item["target"]): item["choice"]
                   for writer in policy["writers"] for item in writer["targets_detail"]}
            for name, policy in routing["test_policies"].items()}


def score_reviews(key, responses, routing=None):
    questions = key["questions"]
    displayed = {name for name, item in questions.items() if item["present"]}
    reviewers = set()
    totals, writers = defaultdict(Counter), defaultdict(lambda: defaultdict(Counter))
    routed = defaultdict(Counter)
    sources = routing_sources(routing)
    if routing is not None and key.get("report_sha256_by_writer"):
        hashes = {writer["writer"]: writer["report_sha256"] for writer in routing["test"]}
        if any(hashes.get(writer) != report_hash for writer, report_hash in key["report_sha256_by_writer"].items()):
            raise ValueError("Routing and reader packets reference different evaluation reports")
    pairs = {(item["writer"], item["target"]) for item in questions.values()}
    if any(not pairs.issubset(policy) for policy in sources.values()):
        raise ValueError("Routing report does not cover the same evaluation writers and targets as the reader packet")

    for response in responses:
        reviewer = response.get("reviewer", "").strip()
        answers = response.get("answers", {})
        if (response.get("packet_id") != key["packet_id"] or not reviewer or reviewer in reviewers
                or set(answers) != displayed):
            raise ValueError("Each response must use the same packet, a unique reviewer, and all displayed questions")
        reviewers.add(reviewer)
        outcomes = {}
        for question, item in questions.items():
            answer = answers.get(question)
            if item["present"] and (not isinstance(answer, str) or
                                    not (answer == "?" or (len(answer) == 1 and _is_chinese(answer)))):
                raise ValueError(f"Answer must be a single Hanzi or ?: {question}")
            status = ("missing" if not item["present"] else "unreadable" if answer == "?" else
                      "correct" if answer == item["target"] else "wrong")
            totals[item["method"]][status] += 1
            writers[item["writer"]][item["method"]][status] += 1
            outcomes[item["writer"], item["target"], item["method"]] = status
        for name, decisions in sources.items():
            for writer, label in pairs:
                method = decisions[writer, label]
                if method == "abstain":
                    routed[name]["missing"] += 1
                    continue
                if method == "analytical_without_pass":
                    method = "analytical"
                try:
                    routed[name][outcomes[writer, label, method]] += 1
                except KeyError as error:
                    raise ValueError(f"Reader packet has no {method} candidate for {writer} / {label}") from error
    return {"packet_id": key["packet_id"], "reviewers": len(reviewers), "questions": len(questions),
            "displayed_questions": len(displayed),
            "methods": {key: outcome_counts(counts) for key, counts in totals.items()},
            "writers": {writer: {method: outcome_counts(counts) for method, counts in methods.items()}
                        for writer, methods in writers.items()},
            "routing_policies": {name: outcome_counts(counts) for name, counts in routed.items()},
            "note": "Missing raster outputs count as failures for every reviewer. The private key was not part of the reader page."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("evaluation", type=Path)
    prepare.add_argument("output", type=Path)
    prepare.add_argument("--seed", type=int, default=2026)
    prepare.add_argument("--per-writer", type=int, default=4)
    prepare.add_argument("--support-count", type=int)
    score = sub.add_parser("score")
    score.add_argument("key", type=Path)
    score.add_argument("responses", type=Path, nargs="+")
    score.add_argument("--output", type=Path, required=True)
    score.add_argument("--routing", type=Path, help="Also score policies against the human reading of the selected candidate")
    args = parser.parse_args()
    if args.action == "prepare":
        if args.per_writer < 1:
            parser.error("--per-writer must be positive")
        reports = read_reports(args.evaluation, args.support_count)
        items = collect_items(reports, args.seed, args.per_writer)
        packet = make_packet(args.output, items, {report["writer"]: digest(path) for path, report in reports})
        print(f"Prepared local packet {packet}: {args.output / 'reviewer' / 'review.html'}")
    else:
        key = json.loads(args.key.read_text(encoding="utf-8-sig"))
        responses = [json.loads(path.read_text(encoding="utf-8-sig")) for path in args.responses]
        routing = json.loads(args.routing.read_text(encoding="utf-8-sig")) if args.routing else None
        write_json(args.output, score_reviews(key, responses, routing))


if __name__ == "__main__":
    main()
