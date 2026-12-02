"""생성 조건을 바꾼 새 문서로 학습한 ViT가 어떤 단서에 의존하는지 시험합니다. 재학습하지 않습니다.

   python scripts/stress_license_vit.py --sources 200
   python scripts/stress_license_vit.py --suite holdout

holdout은 어떤 학습 구성에도 넣지 않은 촬영 조건입니다. 이 조건을 학습에 추가하면 시험으로 쓸 수 없습니다.

원본 문서는 학습 데이터와 다른 난수 이름공간에서 새로 만듭니다.
"기준" 조건과의 차이를 보며, 예측은 evaluate_license_vit.py처럼 가장 높은 점수의 클래스입니다.
"""
import argparse
import io
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import torch
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter
from torch.utils.data import DataLoader, Dataset

import generate_license_dataset as dataset
from app.config.license_model import LICENSE_LABELS, WEIGHT_DIR
from app.service.doctor_license_classifier import DoctorLicenseClassifier, load_image
from app.util.image_transform_util import transform_image_license_vit
from app.util.license_image_util import prepare_license_image
from evaluate_license_analyzer import wilson
from train_license_vit import single_thread_opencv


def harsh_capture(image: Image.Image, rng: random.Random) -> Image.Image:
    """학습 때보다 큰 회전·어두움·흐림, 축소와 낮은 압축 품질."""
    image = image.rotate(rng.choice([-1, 1]) * rng.uniform(7, 15), Image.Resampling.BICUBIC, expand=True,
        fillcolor=tuple(rng.randint(0, 255) for _ in range(3)))
    image = ImageEnhance.Brightness(image).enhance(rng.uniform(0.55, 0.75))
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(1.0, 1.8)))
    scale = rng.uniform(0.45, 0.65)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.BILINEAR)
    return dataset.recompress(image, rng.randint(40, 60))


def conditions(fonts):
    """(조건 이름, 정답 라벨, 문서 생성 함수, 촬영 함수). 함수는 (원본, 정보, 얼굴, 품질, rng)를 받습니다."""
    def normal(original, data, face, quality, rng):
        return original

    def forged(only=None, paper=True):
        def make(original, data, face, quality, rng):
            return dataset.recompress(dataset.render(data, face, fonts, rng, forged=paper, only=only), quality)
        return make

    def tampered(**options):
        return lambda original, data, face, quality, rng: dataset.tamper_info(original, data, fonts, rng, **options)

    def replaced(**options):
        return lambda original, data, face, quality, rng: dataset.replace_face(original, rng, **options)

    plain = dataset.capture
    rows = [
        ("기준: 정상", "normal", normal, plain),
        ("종이색만 다른 정상", "normal", forged(only=(), paper=True), plain),
        ("기준: 문서 위조", "fake_document", forged(), plain),
    ]
    rows += [(f"문서 위조: {name}만 변경", "fake_document", forged(only=(key,), paper=False), plain)
        for key, name in [("font", "글꼴"), ("layout", "배치"), ("border", "테두리"), ("seal", "표식"), ("title", "제목")]]
    rows += [
        ("기준: 정보 변조", "tampered_info", tampered(), plain),
        ("정보 변조: 배경색 일치", "tampered_info", tampered(match_background=True), plain),
        ("정보 변조: 글자 모양 일치", "tampered_info", tampered(match_text=True), plain),
        ("정보 변조: 배경·글자 모두 일치", "tampered_info", tampered(match_background=True, match_text=True), plain),
        ("기준: 사진 교체", "replaced_face", replaced(), plain),
        ("사진 교체: 테두리 제거", "replaced_face", replaced(outline=False), plain),
        ("사진 교체: 정렬·밝기 일치", "replaced_face", replaced(aligned=True), plain),
        ("사진 교체: 흔적 모두 제거", "replaced_face", replaced(outline=False, aligned=True), plain),
        ("촬영 악화: 정상", "normal", normal, harsh_capture),
        ("촬영 악화: 문서 위조", "fake_document", forged(), harsh_capture),
        ("촬영 악화: 정보 변조", "tampered_info", tampered(), harsh_capture),
        ("촬영 악화: 사진 교체", "replaced_face", replaced(), harsh_capture),
    ]
    return rows


def make_image(make, capture, number: int, seed: int, fonts) -> Image.Image:
    """같은 번호는 모든 조건에서 같은 인물·정보·촬영 난수를 써서 조건의 차이만 비교합니다."""
    name = f"stress{seed}:{number}"
    rng = random.Random(name)
    data = dataset.person(rng)
    face = dataset.portrait(rng, (dataset.PHOTO[2] - dataset.PHOTO[0], dataset.PHOTO[3] - dataset.PHOTO[1]))
    quality = rng.randint(80, 95)
    original = dataset.recompress(dataset.render(data, face, fonts, rng), quality)
    document = make(original, data, face, quality, random.Random(f"{name}:edit"))
    return capture(document, random.Random(f"{name}:capture"))


def perspective(image: Image.Image, rng: random.Random) -> Image.Image:
    """네 모서리를 서로 다르게 당겨 비스듬히 찍은 사진처럼 만듭니다."""
    w, h = image.size

    def pull(side):
        return rng.uniform(0.04, 0.14) * side

    quad = (-pull(w), -pull(h), -pull(w), h + pull(h), w + pull(w), h + pull(h), w + pull(w), -pull(h))
    return image.transform(image.size, Image.Transform.QUAD, quad, Image.Resampling.BICUBIC,
        fillcolor=tuple(rng.randint(30, 200) for _ in range(3)))


def shadow_glare(image: Image.Image, rng: random.Random) -> Image.Image:
    """한쪽으로 짙어지는 그림자와 둥근 빛 반사."""
    gradient = Image.linear_gradient("L").rotate(rng.choice([0, 90, 180, 270])).resize(image.size)
    shaded = Image.composite(ImageEnhance.Brightness(image).enhance(rng.uniform(0.35, 0.6)), image, gradient)
    glare = Image.new("L", image.size)
    x, y = rng.randrange(image.width), rng.randrange(image.height)
    radius = rng.randint(image.width // 10, image.width // 5)
    ImageDraw.Draw(glare).ellipse((x - radius, y - radius, x + radius, y + radius), fill=rng.randint(150, 220))
    return Image.composite(Image.new("RGB", image.size, "white"), shaded,
        glare.filter(ImageFilter.GaussianBlur(radius / 2)))


def sensor_noise(image: Image.Image, rng: random.Random) -> Image.Image:
    noise = Image.frombytes("RGB", image.size, rng.randbytes(image.width * image.height * 3))
    return Image.blend(image, noise, rng.uniform(0.08, 0.18))


def color_cast(image: Image.Image, rng: random.Random) -> Image.Image:
    """노랗거나 푸르거나 초록빛이 도는 조명."""
    cast = rng.choice([(255, 220, 150), (170, 205, 255), (210, 255, 190)])
    return ImageChops.multiply(image, Image.new("RGB", image.size, cast))


HOLDOUT = [("원근 왜곡", perspective), ("그림자·빛 반사", shadow_glare), ("노이즈", sensor_noise), ("색 조명", color_cast)]


def holdout_conditions(fonts):
    """기본 문서에 학습하지 않은 촬영 요소 하나를 더한 뒤 기본 촬영 효과를 적용합니다."""
    base = {label: (name, make) for name, label, make, _ in conditions(fonts) if name.startswith("기준")}

    def with_factor(factor):
        return lambda image, rng: dataset.capture(factor(image, rng), rng)

    return [(f"{factor_name}: {base[label][0].removeprefix('기준: ')}", label, base[label][1], with_factor(factor))
        for factor_name, factor in HOLDOUT for label in LICENSE_LABELS]


def scene(document: Image.Image, rng: random.Random, light=False) -> Image.Image:
    """무늬 있는(light면 종이와 비슷하게 밝은) 책상 위에 문서를 비스듬히 놓습니다."""
    size = (document.width * 13 // 10, document.height * 13 // 10)
    low, high = (185, 215) if light else (50, 170)
    base = [rng.randint(low, high) for _ in range(3)]
    background = Image.new("RGB", size, tuple(base))
    draw = ImageDraw.Draw(background)
    x = 0
    while x < size[0]:
        width, shade = rng.randint(3, 40), rng.randint(-8 if light else -28, 8 if light else 28)
        draw.rectangle((x, 0, x + width, size[1]), fill=tuple(max(0, min(255, c + shade)) for c in base))
        x += width
    grain = Image.frombytes("L", size, rng.randbytes(size[0] * size[1])).convert("RGB")
    background = Image.blend(background, grain, 0.05)
    angle = rng.uniform(-12, 12)
    placed = document.convert("RGBA").rotate(angle, Image.Resampling.BICUBIC, expand=True)
    position = tuple((outer - inner) // 2 + rng.randint(-25, 25) for outer, inner in zip(size, placed.size))
    background.paste(placed, position, placed)
    return background


def motion_blur(image: Image.Image, rng: random.Random) -> Image.Image:
    """손떨림처럼 한 방향으로 번진 사진."""
    horizontal = rng.random() < 0.5
    kernel = [1 if (row if horizontal else column) == 2 else 0 for row in range(5) for column in range(5)]
    for _ in range(2):
        image = image.filter(ImageFilter.Kernel((5, 5), kernel, scale=5))
    return image


def resent(image: Image.Image, rng: random.Random) -> Image.Image:
    """낮은 화질로 줄여 여러 번 전달한 사진."""
    image = dataset.recompress(image, rng.randint(25, 40))
    scale = rng.uniform(0.45, 0.6)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.BICUBIC)
    return dataset.recompress(image, rng.randint(55, 70))


def final_conditions(fonts):
    """개발에 한 번도 사용하지 않는 최종 시험. 결과를 보고 모델이나 전처리를 고치면 더는 최종 시험이 아닙니다."""
    base = {label: (name, make) for name, label, make, _ in conditions(fonts) if name.startswith("기준")}

    def desk(image, rng):
        return dataset.recompress(ImageEnhance.Brightness(scene(image, rng)).enhance(rng.uniform(0.8, 1.1)), rng.randint(70, 95))

    captures = [
        ("무늬 배경", desk),
        ("밝은 배경", lambda image, rng: dataset.recompress(scene(image, rng, light=True), rng.randint(70, 95))),
        ("손떨림", lambda image, rng: motion_blur(dataset.capture(image, rng), rng)),
        ("저화질 재전송", lambda image, rng: resent(dataset.capture(image, rng), rng)),
        ("복합(배경·원근·그림자)", lambda image, rng: dataset.recompress(
            shadow_glare(perspective(scene(image, rng), rng), rng), rng.randint(65, 90))),
    ]
    return [(f"{name}: {base[label][0].removeprefix('기준: ')}", label, base[label][1], capture)
        for name, capture in captures for label in LICENSE_LABELS]


SUITES = {"artifacts": ("stress", conditions), "holdout": ("holdout", holdout_conditions),
    "final": ("final", final_conditions)}


class StressImages(Dataset):
    """시험 이미지를 작업 프로세스에서 만들고 전처리합니다. 순서는 조건별, 원본 번호별입니다."""

    def __init__(self, suite: str, sources: int, seed: int, fonts, preprocess):
        self.suite, self.sources, self.seed, self.fonts, self.preprocess = suite, sources, seed, fonts, preprocess
        self.count = len(SUITES[suite][1](fonts))
        self.rows = None  # 조건 함수는 프로세스 사이에 전달할 수 없어 각 프로세스에서 만듭니다.

    def __len__(self):
        return self.count * self.sources

    def __getitem__(self, index):
        if self.rows is None:
            self.rows = SUITES[self.suite][1](self.fonts)
        condition, number = divmod(index, self.sources)
        _, _, make, capture = self.rows[condition]
        output = io.BytesIO()
        make_image(make, capture, number, self.seed, self.fonts).save(output, "JPEG", quality=95)
        image = prepare_license_image(load_image(output.getvalue()), self.preprocess.rectify, self.preprocess.normalize)
        return transform_image_license_vit(image, self.preprocess.image_size), condition


def run(classifier, sources: int, seed: int, fonts, suite="artifacts", workers=0, batch_size=32) -> list[dict]:
    images = StressImages(suite, sources, seed, fonts, classifier.preprocess)
    loader = DataLoader(images, batch_size, num_workers=workers, pin_memory=classifier.device == "cuda",
        worker_init_fn=single_thread_opencv)
    counts = [dict.fromkeys(LICENSE_LABELS, 0) for _ in range(images.count)]
    with torch.inference_mode():
        for pixels, numbers in loader:
            predictions = classifier.model(pixel_values=pixels.to(classifier.device)).logits.argmax(dim=-1).tolist()
            for condition, prediction in zip(numbers.tolist(), predictions):
                counts[condition][LICENSE_LABELS[prediction]] += 1
    results = []
    for (name, label, _, _), predicted in zip(SUITES[suite][1](fonts), counts):
        # 정상 문서는 위조로 판단한 비율(오탐), 위조 문서는 위조로 판단한 비율(탐지)을 셉니다.
        flagged = sources - predicted["normal"]
        low, high = wilson(flagged, sources)
        results.append({"condition": name, "label": label, "images": sources, "flagged": flagged,
            "rate": flagged / sources, "ci_low": low, "ci_high": high,
            "correct": predicted[label], "predicted": predicted})
    return results


def report(results: list[dict]) -> str:
    lines = ["| 조건 | 위조로 판단 | 비율 | 95% 신뢰구간 | 유형까지 일치 |", "|---|---|---|---|---|"]
    for row in results:
        correct = "-" if row["label"] == "normal" else f"{row['correct']}/{row['images']}"
        lines.append(f"| {row['condition']} | {row['flagged']}/{row['images']} | {row['rate'] * 100:.1f}% | "
            f"{row['ci_low'] * 100:.1f}–{row['ci_high'] * 100:.1f}% | {correct} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="면허증 분류 ViT 강건성 시험")
    parser.add_argument("--weights", type=Path, default=WEIGHT_DIR)
    parser.add_argument("--sources", type=int, default=200, help="조건마다 시험할 새 원본 문서 수")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--suite", choices=SUITES, default="artifacts")
    parser.add_argument("--output", type=Path, help="결과 폴더. 생략하면 가중치 폴더")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()
    output = args.output or args.weights
    output.mkdir(parents=True, exist_ok=True)
    filename = SUITES[args.suite][0]
    results = run(DoctorLicenseClassifier.load(args.weights), args.sources, args.seed, dataset.available_fonts(),
        args.suite, args.workers, args.batch_size)
    (output / f"{filename}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    text = report(results)
    (output / f"{filename}.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
