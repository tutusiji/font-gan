"""Create a blinded handwritten-style review packet, then score independent responses."""

from __future__ import annotations

import argparse
import base64
import html
import json
import random
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.style_eval_protocol import write_json


def collect_questions(evaluation: Path, support_count: int | None, cap: int, seed: int):
    """Sample a bounded equal maximum per writer, then randomize order and sides."""
    grouped = {}
    rng = random.Random(seed)
    for path in sorted(evaluation.rglob("report.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("method") != "learned" or not report.get("learned_vs_analytical"):
            continue
        if support_count is not None and report["support_count"] != support_count:
            continue
        writer = report["writer"]
        if writer in grouped:
            raise ValueError("Multiple result reports per writer; choose a tier with --support-count")
        grouped[writer] = (path.parent, report)
    if not grouped:
        raise ValueError("No reports contain paired learned and analytical outputs")

    pool = []
    for writer, (folder, report) in sorted(grouped.items()):
        labels = sorted(report["held_out"])
        rng.shuffle(labels)
        for char in labels[:cap]:
            filename = f"U+{ord(char):04X}.png"
            paths = {part: folder / part / filename for part in ("truth", "personal_style", "analytical_style")}
            # Include absent candidates as empty panels, so the packet does not conceal failures.
            if not paths["truth"].is_file():
                raise ValueError(f"Missing held-out reference crop: {paths['truth']}")
            pool.append({"writer": writer, "char": char, "paths": paths, "tier": report["support_count"],
                         "learned_side": rng.choice(("A", "B"))})
    rng.shuffle(pool)
    return pool


def image_cell(path: Path, caption: str) -> str:
    if not path.is_file():
        return f'<figure><figcaption>{caption}</figcaption><span class="missing">无字形</span></figure>'
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<figure><figcaption>{caption}</figcaption><img alt="{caption}字形" src="data:image/png;base64,{encoded}"></figure>'


def write_packet(root: Path, questions) -> None:
    public = root / "reviewer"
    public.mkdir(parents=True, exist_ok=False)
    key, entries = {}, []
    for index, item in enumerate(questions, 1):
        question = f"Q{index:04d}"
        paths = item["paths"]
        left, right = paths["personal_style"], paths["analytical_style"]
        if item["learned_side"] == "B":
            left, right = right, left
        truth, a, b = (image_cell(path, caption) for path, caption in ((paths["truth"], "真实手写"), (left, "A"), (right, "B")))
        choices = "".join(f'<label><input type="radio" name="{question}" value="{value}"> {label}</label>'
                          for value, label in (("A", "A 更像"), ("B", "B 更像"), ("tie", "难分高下"), ("neither", "两者均不可接受")))
        entries.append(f'<fieldset><legend>{question} · {html.escape(item["char"])}</legend><div class="samples">{truth}{a}{b}</div><div class="choices">{choices}</div></fieldset>')
        key[question] = {field: item[field] for field in ("writer", "char", "tier", "learned_side")}
        key[question]["image_sha256"] = [sha256(path.read_bytes()).hexdigest() if path.is_file() else None
                                            for path in (paths["truth"], left, right)]

    packet_id = sha256(json.dumps(key, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:20]
    write_json(root / "answer-key.json", {"packet_id": packet_id, "questions": key})
    page = f'''<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>手写字形盲评</title><style>
body{{margin:24px auto;padding:0 12px;max-width:880px;background:#f5f5ef;color:#202a26;font:16px/1.55 system-ui,sans-serif}}
h1{{color:#17473c}}fieldset{{margin:14px 0;padding:12px 16px;background:white;border:1px solid #dde6db;border-radius:10px}}
legend{{padding:0 6px;font-weight:700}}.samples{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;max-width:470px}}
figure{{display:grid;justify-items:center;margin:0}}figcaption{{font-size:13px;color:#486156}}img,.missing{{width:min(100%,116px);aspect-ratio:1;object-fit:contain}}
.missing{{display:grid;place-items:center;color:#7a6053}}.choices{{display:flex;flex-wrap:wrap;gap:8px 16px;margin-top:6px}}
button{{padding:8px 15px;background:#17473c;color:white;border:0;border-radius:8px;font:inherit;cursor:pointer}}
</style><body><h1>手写字形盲评</h1><p>逐题比较 A、B 与真实手写的笔形、比例和笔画。两组都不能接受时可选该项。请独立作答。</p>
<label>评阅者代号 <input id="reviewer" maxlength="80" autocomplete="off"></label>
<form id="responses">{''.join(entries)}<button type="submit">下载答卷</button> <output id="status" role="status"></output></form>
<script>
document.getElementById('responses').addEventListener('submit', event => {{
  event.preventDefault();
  const reviewer = document.getElementById('reviewer').value.trim();
  const status = document.getElementById('status');
  const answers = Object.fromEntries(new FormData(event.currentTarget));
  if (!reviewer || Object.keys(answers).length !== {len(entries)}) {{ status.textContent = '请输入评阅者代号，并完成全部题目。'; return; }}
  const blob = new Blob([JSON.stringify({{packet_id:'{packet_id}',reviewer,answers}}, null, 2)], {{type:'application/json'}});
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  link.href = url; link.download = 'style-review.json'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1500);
  status.textContent = '答卷已生成。';
}});
</script></body></html>'''
    (public / "review.html").write_text(page, encoding="utf-8")


def score_responses(key, responses):
    packet_id = key["packet_id"]
    questions = key["questions"]
    reviewers, total, by_writer = set(), Counter(), defaultdict(Counter)
    for response in responses:
        reviewer = response.get("reviewer", "").strip()
        answers = response.get("answers", {})
        if (response.get("packet_id") != packet_id or not reviewer or reviewer in reviewers
                or set(answers) != set(questions)):
            raise ValueError("Each complete response must use this packet and a unique reviewer identifier")
        reviewers.add(reviewer)
        for question, answer in answers.items():
            if answer not in {"A", "B", "tie", "neither"}:
                raise ValueError(f"Invalid response for {question}: {answer!r}")
            item = questions[question]
            outcome = ("learned" if item["learned_side"] == answer else "analytical") if answer in {"A", "B"} else answer
            total[outcome] += 1
            by_writer[item["writer"]][outcome] += 1
    labels = ("learned", "analytical", "tie", "neither")
    writers = {writer: {label: counts[label] for label in labels} for writer, counts in sorted(by_writer.items())}
    writer_deltas = [(count["learned"] - count["analytical"]) / sum(count.values()) for count in writers.values()]
    return {
        "packet_id": packet_id, "reviewers": len(reviewers), "questions": len(questions), "votes": sum(total.values()),
        "totals": {label: total[label] for label in labels}, "per_writer": writers,
        "writer_macro_preference_delta": sum(writer_deltas) / len(writer_deltas) if writer_deltas else None,
        "note": "Ties and neither votes remain in the denominator. These are style preferences, not transcription accuracy.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("evaluation", type=Path)
    prepare.add_argument("output", type=Path)
    prepare.add_argument("--seed", type=int, default=2026)
    prepare.add_argument("--per-writer", type=int, default=8)
    prepare.add_argument("--support-count", type=int)
    score = sub.add_parser("score")
    score.add_argument("key", type=Path)
    score.add_argument("responses", type=Path, nargs="+")
    score.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        if args.per_writer < 1:
            parser.error("--per-writer must be positive")
        questions = collect_questions(args.evaluation, args.support_count, args.per_writer, args.seed)
        write_packet(args.output, questions)
        print(f"Prepared {len(questions)} questions: {args.output / 'reviewer' / 'review.html'}")
    else:
        key = json.loads(args.key.read_text(encoding="utf-8-sig"))
        responses = [json.loads(path.read_text(encoding="utf-8-sig")) for path in args.responses]
        write_json(args.output, score_responses(key, responses))


if __name__ == "__main__":
    main()
