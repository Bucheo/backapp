"""학습용 가상 면허증 데이터셋 생성. backapp 루트에서 실행합니다.

   python scripts/generate_license_dataset.py --sources 500
   python scripts/generate_license_dataset.py --profile diverse --sources 1000 --output data/license_dataset_diverse

실제 면허증 양식·관인·인물은 사용하지 않으며, 모든 이미지에 "학습용 견본" 표시가 들어갑니다.
원본 문서 번호 단위로 train/val/test를 먼저 나눈 뒤 네 가지 유형을 만들어 데이터 누수를 막습니다.
네 유형 모두 같은 압축·촬영 효과를 거쳐, 압축 이력만으로 유형을 구분하지 못하게 합니다.
"""
import argparse
import io
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from app.config.license_model import LICENSE_LABELS

SIZE = (896, 640)
PHOTO = (610, 170, 820, 430)
FIELD_X, FIELD_Y, FIELD_STEP, FIELD_WIDTH = 250, 190, 62, 330
FONT_CANDIDATES = [Path("C:/Windows/Fonts") / name for name in ("malgun.ttf", "batang.ttc", "gulim.ttc")] + [
    Path("/usr/share/fonts/truetype/nanum") / name for name in ("NanumGothic.ttf", "NanumMyeongjo.ttf")]
SURNAMES, GIVEN = "김이박최정강조윤장임", "가나다라마바사아자차카타파하"
HOSPITALS = ["견본의원", "예시병원", "연습산부인과", "가상메디컬센터"]


def available_fonts() -> list[str]:
    return [str(path) for path in FONT_CANDIDATES if path.is_file()]


def font(path, size):
    return ImageFont.truetype(path, size)


def person(rng: random.Random) -> dict:
    return {"성명": rng.choice(SURNAMES) + "".join(rng.sample(GIVEN, 2)),
        "생년월일": f"{rng.randint(1960, 1998)}.{rng.randint(1, 12):02}.{rng.randint(1, 28):02}",
        "면허번호": f"SAMPLE-{rng.randrange(1_000_000):06}",
        "발급일": f"{rng.randint(2000, 2025)}.{rng.randint(1, 12):02}.{rng.randint(1, 28):02}",
        "소속": rng.choice(HOSPITALS)}


def portrait(rng: random.Random, size) -> Image.Image:
    """실제 인물이 아닌 도형 인물 그림."""
    image = Image.new("RGB", size, tuple(rng.randint(150, 235) for _ in range(3)))
    draw = ImageDraw.Draw(image)
    w, h = size
    skin = (rng.randint(180, 240), rng.randint(140, 200), rng.randint(110, 170))
    shirt = tuple(rng.randint(20, 150) for _ in range(3))
    hair = tuple(rng.randint(10, 90) for _ in range(3))
    face_w, face_h = rng.randint(w * 4 // 10, w * 6 // 10), rng.randint(h * 4 // 10, h * 5 // 10)
    left, top = (w - face_w) // 2, rng.randint(h // 8, h // 5)
    draw.ellipse((w // 12, h * 68 // 100, w * 11 // 12, h * 13 // 10), fill=shirt)
    draw.ellipse((left - rng.randint(4, 22), top - rng.randint(10, 28), left + face_w + rng.randint(4, 22),
        top + face_h * rng.randint(5, 10) // 10), fill=hair)
    draw.ellipse((left, top, left + face_w, top + face_h), fill=skin)
    eye_y = top + face_h * 45 // 100
    for x in (left + face_w * 3 // 10, left + face_w * 7 // 10):
        draw.ellipse((x - 5, eye_y - 4, x + 5, eye_y + 4), fill=(30, 25, 20))
    draw.arc((left + face_w * 3 // 10, top + face_h * 6 // 10, left + face_w * 7 // 10, top + face_h * 85 // 100),
        10, 170, fill=(130, 50, 50), width=3)
    return image


def render(data: dict, face: Image.Image, fonts: list[str], rng: random.Random, forged=False, only=None) -> Image.Image:
    """forged는 양식 자체를 흉내 낸 문서입니다. 글꼴·배치·테두리·표식이 원래 견본 양식과 다릅니다.

    only에 요소 이름 집합을 주면 바꿀 요소를 직접 정합니다(강건성 시험용).
    """
    paper = (rng.randint(242, 250), rng.randint(238, 246), rng.randint(222, 234))
    if forged:
        paper = (rng.randint(232, 255), rng.randint(232, 255), rng.randint(225, 255))
    image = Image.new("RGB", SIZE, paper)
    draw = ImageDraw.Draw(image)
    # 원래 견본 양식은 한 가지 글꼴과 배치를 쓰고, 위조 양식은 일부 요소를 바꿉니다.
    changes = set(rng.sample(["font", "layout", "border", "seal", "title"], rng.randint(2, 4))) if forged else set()
    if only is not None:
        changes = set(only)
    face_font = rng.choice(fonts[1:] or fonts) if "font" in changes else fonts[0]
    shift_x, shift_y, step = (rng.randint(-60, 40), rng.randint(-35, 35), rng.randint(48, 74)) if "layout" in changes else (0, 0, FIELD_STEP)

    ink = (40, 60, 100)
    if "border" in changes:
        draw.rectangle((rng.randint(8, 40),) * 2 + (SIZE[0] - rng.randint(8, 40), SIZE[1] - rng.randint(8, 40)),
            outline=tuple(rng.randint(30, 160) for _ in range(3)), width=rng.randint(2, 14))
    else:
        draw.rectangle((20, 20, SIZE[0] - 20, SIZE[1] - 20), outline=ink, width=8)
        draw.rectangle((36, 36, SIZE[0] - 36, SIZE[1] - 36), outline=ink, width=2)
    title_x = rng.randint(80, 320) if "title" in changes else 250
    title_size = rng.randint(34, 58) if "title" in changes else 48
    draw.text((title_x, 68), "의사 면허증 (학습용 견본)", fill=(25, 25, 30), font=font(face_font, title_size))

    for index, (key, value) in enumerate(data.items()):
        y = FIELD_Y + shift_y + index * step
        draw.text((90 + shift_x, y), key, fill=(70, 70, 80), font=font(face_font, 28))
        draw.text((FIELD_X + shift_x, y), value, fill=(20, 20, 25), font=font(face_font, 30))

    px, py = (PHOTO[0] + rng.randint(-35, 15), PHOTO[1] + rng.randint(-30, 40)) if "layout" in changes else PHOTO[:2]
    image.paste(face, (px, py))

    center_x, center_y, radius = 430, 555, 46
    color = (185, 45, 45)
    if "seal" in changes:
        color = tuple(rng.randint(30, 200) for _ in range(3))
        draw.rectangle((center_x - radius, center_y - radius, center_x + radius, center_y + radius), outline=color, width=rng.randint(3, 9))
    else:
        draw.ellipse((center_x - radius, center_y - radius, center_x + radius, center_y + radius), outline=color, width=6)
    draw.text((center_x - 26, center_y - 18), "견본", fill=color, font=font(face_font, 28))
    draw.text((560, 565), "실제 효력 없음 · SAMPLE", fill=(120, 120, 120), font=font(fonts[0], 22))
    return image


def recompress(image: Image.Image, quality: int) -> Image.Image:
    output = io.BytesIO()
    image.save(output, "JPEG", quality=quality)
    with Image.open(io.BytesIO(output.getvalue())) as saved:
        return saved.convert("RGB")


def tamper_info(image: Image.Image, data: dict, fonts: list[str], rng: random.Random,
                match_background=False, match_text=False) -> Image.Image:
    """이름·번호·날짜 중 1~2개를 덮어쓰고 다시 씁니다. 배경색과 글꼴이 미세하게 다를 수 있습니다.

    match_background·match_text는 배경색, 글꼴·크기·위치의 어긋남을 없앱니다(강건성 시험용).
    """
    edited = image.copy()
    draw = ImageDraw.Draw(edited)
    replacement = person(rng)
    keys = list(data)
    for key in rng.sample(["성명", "생년월일", "면허번호", "발급일"], rng.randint(1, 2)):
        y = FIELD_Y + keys.index(key) * FIELD_STEP
        sample = image.getpixel((FIELD_X + FIELD_WIDTH, y + 20))
        patch = tuple(max(0, min(255, channel + rng.randint(-9, 9))) for channel in sample)
        draw.rectangle((FIELD_X - 6, y - 4, FIELD_X + FIELD_WIDTH - 40, y + 44),
            fill=sample if match_background else patch)
        position = (FIELD_X + rng.randint(-3, 4), y + rng.randint(-3, 3))
        text_font, text_size, ink = rng.choice(fonts), rng.randint(28, 33), (10, 10, 14)
        if match_text:
            position, text_font, text_size, ink = (FIELD_X, y), fonts[0], 30, (20, 20, 25)
        draw.text(position, replacement[key], fill=ink, font=font(text_font, text_size))
    return edited


def replace_face(image: Image.Image, rng: random.Random, outline=True, aligned=False) -> Image.Image:
    """다른 인물 그림을 사진 칸 위에 붙입니다. 크기·위치·색감이 어긋납니다.

    outline=False는 테두리를, aligned=True는 크기·위치·밝기 차이를 없앱니다(강건성 시험용).
    """
    edited = image.copy()
    width, height = PHOTO[2] - PHOTO[0], PHOTO[3] - PHOTO[1]
    size = (width + rng.randint(-8, 10), height + rng.randint(-8, 10))
    face = ImageEnhance.Brightness(portrait(rng, size)).enhance(rng.uniform(0.82, 1.18))
    x, y = PHOTO[0] + rng.randint(-7, 7), PHOTO[1] + rng.randint(-7, 7)
    if aligned:
        face, (x, y) = portrait(rng, (width, height)), PHOTO[:2]
        size = face.size
    edited.paste(face, (x, y))
    if outline:
        ImageDraw.Draw(edited).rectangle((x, y, x + size[0], y + size[1]),
            outline=tuple(rng.randint(180, 255) for _ in range(3)), width=rng.randint(1, 3))
    return edited


def capture(image: Image.Image, rng: random.Random) -> Image.Image:
    """모든 유형에 같은 분포로 적용하는 회전·밝기·흐림·압축."""
    image = image.rotate(rng.uniform(-4, 4), Image.Resampling.BICUBIC, expand=True,
        fillcolor=tuple(rng.randint(40, 200) for _ in range(3)))
    image = ImageEnhance.Brightness(image).enhance(rng.uniform(0.8, 1.15))
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.85, 1.15))
    if rng.random() < 0.35:
        image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 1.0)))
    return recompress(image, rng.randint(70, 95))


def make_source(seed: str, fonts: list[str]) -> dict[str, Image.Image]:
    """원본 문서 번호 하나에서 네 유형의 이미지를 만듭니다."""
    rng = random.Random(seed)
    data = person(rng)
    face = portrait(rng, (PHOTO[2] - PHOTO[0], PHOTO[3] - PHOTO[1]))
    first_quality = rng.randint(80, 95)
    original = recompress(render(data, face, fonts, rng), first_quality)
    documents = {"normal": original,
        "fake_document": recompress(render(data, face, fonts, rng, forged=True), first_quality),
        "tampered_info": tamper_info(original, data, fonts, rng),
        "replaced_face": replace_face(original, rng)}
    return {label: capture(documents[label], random.Random(f"{seed}:{label}")) for label in LICENSE_LABELS}


def wide_capture(image: Image.Image, rng: random.Random) -> Image.Image:
    """diverse 구성의 촬영 효과. 일부는 기본 범위, 나머지는 더 기울고 어둡고 흐리고 작은 사진입니다."""
    if rng.random() < 0.3:
        return capture(image, rng)
    image = image.rotate(rng.uniform(-16, 16), Image.Resampling.BICUBIC, expand=True,
        fillcolor=tuple(rng.randint(0, 255) for _ in range(3)))
    image = ImageEnhance.Brightness(image).enhance(rng.uniform(0.5, 1.2))
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.8, 1.2))
    if rng.random() < 0.6:
        image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 2.0)))
    scale = rng.uniform(0.4, 1.0)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.BILINEAR)
    return recompress(image, rng.randint(35, 95))


def make_diverse_source(seed: str, fonts: list[str]) -> dict[str, Image.Image]:
    """종이색·촬영 상태를 모든 유형에 똑같이 넓히고, 변조 흔적의 조합을 섞습니다.

    흔적을 전부 없앤 변조본은 원본과 구분할 근거가 없어 잘못된 정답이 되므로 만들지 않습니다.
    """
    rng = random.Random(seed)
    data = person(rng)
    face = portrait(rng, (PHOTO[2] - PHOTO[0], PHOTO[3] - PHOTO[1]))
    first_quality = rng.randint(75, 95)
    # forged=True, only=()는 양식은 그대로 두고 종이색만 넓은 범위에서 고릅니다.
    original = recompress(render(data, face, fonts, rng, forged=True, only=()), first_quality)
    changed = rng.sample(["font", "layout", "border", "seal", "title"], rng.randint(1, 4))
    background, text = rng.choice([(False, False), (True, False), (False, True)])
    outline, aligned = rng.choice([(True, False), (False, False), (True, True)])
    documents = {"normal": original,
        "fake_document": recompress(render(data, face, fonts, rng, forged=True, only=changed), first_quality),
        "tampered_info": tamper_info(original, data, fonts, rng, match_background=background, match_text=text),
        "replaced_face": replace_face(original, rng, outline=outline, aligned=aligned)}
    return {label: wide_capture(documents[label], random.Random(f"{seed}:{label}")) for label in LICENSE_LABELS}


PROFILES = {"basic": make_source, "diverse": make_diverse_source}


def split_sources(count: int, seed: int) -> dict[str, list[int]]:
    """원본 번호를 70/15/15로 나눕니다."""
    order = list(range(count))
    random.Random(seed).shuffle(order)
    train, val = round(count * 0.7), round(count * 0.15)
    return {"train": sorted(order[:train]), "val": sorted(order[train:train + val]), "test": sorted(order[train + val:])}


def generate(output: Path, sources: int, seed: int, fonts: list[str], profile="basic") -> dict[str, int]:
    if sources < 7:
        raise SystemExit("분할마다 이미지가 필요하므로 --sources는 7 이상이어야 합니다.")
    if not fonts:
        raise SystemExit("한글 글꼴을 찾지 못했습니다. --font로 지정해 주세요.")
    # 이전 실행의 이미지가 섞이면 분할이 오염되므로 빈 폴더에만 만듭니다.
    if output.exists() and any(output.iterdir()):
        raise SystemExit(f"비어 있지 않은 폴더입니다. 다른 --output을 지정해 주세요: {output}")
    counts = {}
    for split, numbers in split_sources(sources, seed).items():
        for label in LICENSE_LABELS:
            (output / split / label).mkdir(parents=True, exist_ok=True)
        for number in numbers:
            for label, image in PROFILES[profile](f"{seed}:{number}", fonts).items():
                image.save(output / split / label / f"{number:05}.jpg", "JPEG", quality=95)
        counts[split] = len(numbers) * len(LICENSE_LABELS)
    return counts


def main():
    parser = argparse.ArgumentParser(description="학습용 가상 면허증 데이터셋 생성")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "license_dataset")
    parser.add_argument("--sources", type=int, default=500, help="원본 문서 수 (클래스당 이미지 수)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--font", action="append", help="한글 글꼴 경로. 여러 번 지정할 수 있습니다.")
    parser.add_argument("--profile", choices=PROFILES, default="basic", help="diverse는 조건을 넓힌 구성")
    args = parser.parse_args()
    counts = generate(args.output, args.sources, args.seed, args.font or available_fonts(), args.profile)
    print(f"생성 완료: {counts} → {args.output}")


if __name__ == "__main__":
    main()
