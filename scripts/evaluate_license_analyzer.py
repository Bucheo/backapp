"""면허증 분석기의 탐지율·오탐률을 조건별로 측정합니다.

실제 의료진의 면허증은 사용하지 않습니다. 가상 정보로 만든 견본이나 공개 모형 문서를 사용합니다.

1) 정답이 나뉜 폴더 평가
   DATA/clean/<조건>/...      변조하지 않은 이미지
   DATA/tampered/<조건>/...   변조한 이미지
   python scripts/evaluate_license_analyzer.py DATA --output REPORT

2) 변조하지 않은 이미지로 변조본을 자동 생성해 평가
   DATA/<조건>/...
   python scripts/evaluate_license_analyzer.py DATA --synthesize --output REPORT

자동 생성한 변조본에는 편집 프로그램 기록이 없으므로 메타데이터 검사의 탐지율은 평가하지 않습니다.
"""
import argparse
import csv
import io
import json
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image, ImageDraw, ImageFilter, ImageStat

from app.service.doctor_license_analyzer import ANALYZER_VERSION, analyze_license

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
STAGES = ("metadata", "ela")
TAMPER_KINDS = ("splice", "copy_move", "erase", "retype")
SAVE_QUALITIES = (95, 90, 75)
MESSENGER_SIDE = 1600
CANDIDATES = 40


def find_images(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in EXTENSIONS)


def condition_of(path: Path, root: Path) -> str:
    parts = path.relative_to(root).parts
    return parts[0] if len(parts) > 1 else "default"


def wilson(hits: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """비율의 95% 신뢰구간."""
    if not total:
        return 0.0, 1.0
    rate = hits / total
    base = 1 + z * z / total
    center = (rate + z * z / (2 * total)) / base
    margin = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / base
    return max(0.0, center - margin), min(1.0, center + margin)


def overlaps(box, target) -> bool:
    x, y, w, h = box
    tx, ty, tw, th = target
    return x < tx + tw and tx < x + w and y < ty + th and ty < y + h


def _encode(image: Image.Image, quality: int) -> bytes:
    output = io.BytesIO()
    image.save(output, "JPEG", quality=quality)
    return output.getvalue()


def _textured_box(image: Image.Image, size, rng: random.Random):
    """실제 변조는 글자 영역을 노리므로, 무작위 후보 중 윤곽이 많은 위치를 고릅니다."""
    w, h = size
    edges = image.convert("L").filter(ImageFilter.FIND_EDGES)
    boxes = [(rng.randrange(8, image.width - w - 8), rng.randrange(8, image.height - h - 8), w, h)
        for _ in range(CANDIDATES)]
    return max(boxes, key=lambda b: ImageStat.Stat(edges.crop((b[0], b[1], b[0] + w, b[1] + h))).mean[0])


def tamper(image: Image.Image, donor: Image.Image, kind: str, rng: random.Random):
    """면허번호 한 줄 크기(너비 18%, 높이 5%)의 영역을 바꾸고 (이미지, 영역)을 반환합니다."""
    edited = image.copy()
    size = (max(64, image.width * 18 // 100), max(32, image.height * 5 // 100))
    box = _textured_box(image, size, rng)
    x, y, w, h = box
    if kind == "splice":
        source = _textured_box(donor, size, rng)
        patch = donor.crop((source[0], source[1], source[0] + w, source[1] + h))
    elif kind == "copy_move":
        source = _textured_box(image, size, rng)
        for _ in range(20):
            if not overlaps(source, box):
                break
            source = _textured_box(image, size, rng)
        patch = image.crop((source[0], source[1], source[0] + w, source[1] + h))
    else:
        background = tuple(int(v) for v in ImageStat.Stat(image.crop((x, y, x + w, y + h))).median)
        patch = Image.new("RGB", size, background)
        if kind == "retype":
            digits = "".join(rng.choice("0123456789") for _ in range(8))
            ink = (20, 20, 20) if sum(background) > 380 else (235, 235, 235)
            ImageDraw.Draw(patch).text((4, h // 8), digits, fill=ink, font_size=h * 3 // 4)
    edited.paste(patch, (x, y))
    return edited, box


def synthesize(path: Path, donor_path: Path, seed: str):
    """(정답, 변형 이름, 원본 바이트, 변조 영역) 목록. 변조 영역 좌표는 저장 방향 기준입니다."""
    raw = path.read_bytes()
    yield "clean", "original", raw, None
    # EXIF 방향은 적용하지 않습니다. 생성한 파일에는 EXIF가 없어 좌표와 분석 결과의 방향이 일치합니다.
    with Image.open(io.BytesIO(raw)) as source:
        image = source.convert("RGB")
    for quality in SAVE_QUALITIES:
        yield "clean", f"resave_q{quality}", _encode(image, quality), None
    small = image.copy()
    small.thumbnail((MESSENGER_SIDE, MESSENGER_SIDE))
    yield "clean", "messenger_q80", _encode(small, 80), None
    with Image.open(donor_path) as source:
        donor = source.convert("RGB")
    for kind in TAMPER_KINDS:
        rng = random.Random(f"{seed}:{kind}")
        edited, box = tamper(image, donor, kind, rng)
        for quality in SAVE_QUALITIES:
            yield "tampered", f"{kind}_q{quality}", _encode(edited, quality), box


def evaluate_one(raw: bytes, label: str, condition: str, name: str, box=None) -> dict:
    result = analyze_license(raw)
    row = {"file": name, "label": label, "condition": condition, "level": result.level,
        "codes": " ".join(sorted({reason.code for reason in result.reasons}))}
    for stage in STAGES:
        row[f"{stage}_status"] = result.stages[stage]
        row[f"{stage}_flagged"] = any(reason.stage == stage for reason in result.reasons)
    # 영역을 아는 변조본은 표시한 위치가 실제 변조 위치와 겹치는지도 셉니다.
    row["localized"] = (None if box is None else
        any(reason.box and overlaps(reason.box, box) for reason in result.reasons))
    return row


def evaluate_source(job, root: Path, synthesize_edits: bool, seed: int) -> list[dict]:
    path, donor = job
    name = path.relative_to(root).as_posix()
    try:
        if not synthesize_edits:
            label, condition = path.relative_to(root).parts[0], condition_of(path, root / path.relative_to(root).parts[0])
            return [evaluate_one(path.read_bytes(), label, condition, name)]
        group = condition_of(path, root)
        return [evaluate_one(raw, label, f"{group}/{variant}", name, box)
            for label, variant, raw, box in synthesize(path, donor, f"{seed}:{name}")]
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        # 읽지 못한 파일은 결과에서 빼되 개수는 보고합니다.
        return [{"file": name, "error": type(error).__name__}]


def summarize(rows: list[dict]) -> list[dict]:
    """조건별 집계. 분석하지 못한(UNAVAILABLE) 이미지는 비율의 분모에서 제외합니다."""
    groups = {}
    for row in rows:
        groups.setdefault((row["label"], row["condition"]), []).append(row)
    summary = []
    for (label, condition), items in sorted(groups.items()):
        usable = [row for row in items if row["level"] != "UNAVAILABLE"]
        flagged = sum(row["level"] == "REVIEW" for row in usable)
        low, high = wilson(flagged, len(usable))
        located = [row["localized"] for row in usable if row["localized"] is not None]
        summary.append({"label": label, "condition": condition, "images": len(items),
            "unavailable": len(items) - len(usable), "flagged": flagged, "analyzed": len(usable),
            "rate": flagged / len(usable) if usable else None, "ci_low": low, "ci_high": high,
            "metadata_flagged": sum(row["metadata_flagged"] for row in usable),
            "ela_flagged": sum(row["ela_flagged"] for row in usable),
            "ela_skipped": sum(row["ela_status"] == "SKIPPED" for row in usable),
            "localized": sum(located) if located else None})
    return summary


def _percent(value) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def report(summary: list[dict]) -> str:
    lines = [f"분석기 버전 {ANALYZER_VERSION}", ""]
    for label, title, rate_name in [("clean", "변조하지 않은 이미지", "오탐률"), ("tampered", "변조한 이미지", "탐지율")]:
        items = [row for row in summary if row["label"] == label]
        if not items:
            continue
        flagged, analyzed = (sum(row[key] for row in items) for key in ("flagged", "analyzed"))
        lines += [f"## {title}", "",
            f"합계 {rate_name}: {flagged}/{analyzed} ({_percent(flagged / analyzed if analyzed else None)})", "",
            f"| 조건 | 신호/분석 | {rate_name} | 95% 신뢰구간 | 메타데이터 | ELA | ELA 미적용 | 위치 일치 | 분석 불가 |",
            "|---|---|---|---|---|---|---|---|---|"]
        for row in items:
            interval = f"{_percent(row['ci_low'])}–{_percent(row['ci_high'])}" if row["analyzed"] else "-"
            located = "-" if row["localized"] is None else row["localized"]
            lines.append(f"| {row['condition']} | {row['flagged']}/{row['analyzed']} | {_percent(row['rate'])} | "
                f"{interval} | {row['metadata_flagged']} | {row['ela_flagged']} | {row['ela_skipped']} | "
                f"{located} | {row['unavailable']} |")
        lines.append("")
    return "\n".join(lines)


def run(root: Path, output: Path, synthesize_edits=False, limit=None, seed=0, workers=1) -> list[dict]:
    root = root.resolve()
    if synthesize_edits:
        images = find_images(root)
    else:
        images = [path for label in ("clean", "tampered") for path in find_images(root / label)]
    if limit and limit < len(images):
        # 한 조건에 치우치지 않도록 정렬 순서가 아니라 고정된 무작위 표본을 씁니다.
        images = sorted(random.Random(seed).sample(images, limit))
    if not images:
        raise SystemExit("평가할 이미지가 없습니다. 폴더 구조를 확인해 주세요.")
    # 조각을 붙여 넣는 변조에는 다른 이미지를 사용합니다.
    jobs = [(path, images[(index + len(images) // 2) % len(images)]) for index, path in enumerate(images)]
    work = partial(evaluate_source, root=root, synthesize_edits=synthesize_edits, seed=seed)
    if workers > 1:
        with ProcessPoolExecutor(workers) as pool:
            results = list(pool.map(work, jobs))
    else:
        results = [work(job) for job in jobs]
    rows = [row for group in results for row in group]
    errors = [row for row in rows if "error" in row]
    rows = [row for row in rows if "error" not in row]
    summary = summarize(rows)
    output.mkdir(parents=True, exist_ok=True)
    text = report(summary) + f"\n원본 {len(images)}장, 읽기 실패 {len(errors)}장\n"
    (output / "report.md").write_text(text, encoding="utf-8")
    (output / "summary.json").write_text(json.dumps({"analyzer_version": ANALYZER_VERSION, "seed": seed,
        "synthesized": synthesize_edits, "sources": len(images), "errors": errors, "conditions": summary},
        ensure_ascii=False, indent=2), encoding="utf-8")
    if rows:
        with open(output / "results.csv", "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return summary


def main():
    parser = argparse.ArgumentParser(description="면허증 분석기 탐지율·오탐률 평가")
    parser.add_argument("data", type=Path, help="이미지 폴더")
    parser.add_argument("--output", type=Path, required=True, help="보고서를 저장할 폴더")
    parser.add_argument("--synthesize", action="store_true", help="원본으로 변조본을 생성해 평가")
    parser.add_argument("--limit", type=int, help="무작위로 고를 원본 이미지 수")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    run(args.data, args.output, args.synthesize, args.limit, args.seed, args.workers)
    print(f"보고서: {args.output / 'report.md'}")


if __name__ == "__main__":
    main()
