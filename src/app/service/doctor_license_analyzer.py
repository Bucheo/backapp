"""면허증 이미지의 편집 흔적을 찾는 심사 보조 분석. 진위를 판정하지 않습니다.

normalize_license는 EXIF를 지우고 다시 압축하므로 반드시 업로드 원본 바이트를 전달합니다.
원본·메타데이터 값은 저장하거나 로그에 남기지 않으며, 결과에도 파일에서 읽은 문자열을 넣지 않습니다.
CPU를 쓰는 동기 함수이므로 비동기 코드에서는 run_in_threadpool로 호출합니다.
"""
import io
import re
import warnings
from array import array
from datetime import datetime, timedelta
from statistics import median

from PIL import ExifTags, Image, ImageChops, ImageFilter, ImageOps

from app.schema.doctor_license_analysis_schema import LicenseAnalysisDTO, LicenseAnalysisReasonDTO
from app.service.doctor_license_storage import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS

ANALYZER_VERSION = "0.1"

EDITORS = {
    "photoshop": "Adobe Photoshop",
    "lightroom": "Adobe Lightroom",
    "gimp": "GIMP",
    "affinity": "Affinity",
    "pixelmator": "Pixelmator",
    "paint.net": "Paint.NET",
    "photopea": "Photopea",
    "photoscape": "PhotoScape",
    "canva": "Canva",
    "snapseed": "Snapseed",
    "picsart": "Picsart",
    "meitu": "Meitu",
}
EDITOR_PATTERN = re.compile(r"(?<![a-z])(" + "|".join(map(re.escape, EDITORS)) + r")(?![a-z])", re.IGNORECASE)
# XMP 네임스페이스 선언(xmlns:photoshop 등)은 편집 기록이 아니므로 도구 이름 필드만 읽습니다.
XMP_TOOL_PATTERN = re.compile(r"(?:CreatorTool|softwareAgent)(?:\s*=\s*[\"']([^\"']*)[\"']|>([^<]*)<)")
AI_SOURCE_TYPES = ("trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia")
MODIFIED_TOLERANCE = timedelta(minutes=1)

# 아래 ELA 기준값은 합성 이미지로만 확인한 초기값입니다. 실제 견본으로 오탐·미탐을 측정해 조정해야 합니다.
ELA_QUALITY = 90
ELA_BLOCK = 16
ELA_MIN_TEXTURED_BLOCKS = 32
ELA_MIN_EDGE = 4.0
ELA_EDGE_OFFSET = 8.0
ELA_SCORE_MULTIPLE = 2.5
ELA_SCORE_DEVIATIONS = 6.0
ELA_MIN_ERROR = 2.0
ELA_MIN_REGION_BLOCKS = 4
ELA_MAX_REGIONS = 3


def _reason(stage, code, message, box=None):
    return LicenseAnalysisReasonDTO(stage=stage, code=code, message=message, box=box)


def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "ignore")
    return value if isinstance(value, str) else ""


def _exif_time(value):
    try:
        return datetime.strptime(_text(value).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def analyze_metadata(image: Image.Image) -> list[LicenseAnalysisReasonDTO]:
    """메타데이터가 없는 것은 메신저 전송본·스크린샷에서 흔하므로 신호로 보지 않습니다."""
    exif = image.getexif()
    info = {str(key).lower(): value for key, value in image.info.items()}
    xmp = " ".join(_text(info.get(key)) for key in ("xmp", "xml:com.adobe.xmp"))
    tools = [_text(exif.get(ExifTags.Base.Software)), _text(exif.get(ExifTags.Base.ProcessingSoftware)),
        _text(info.get("software")), _text(info.get("comment"))]
    tools += [a or b for a, b in XMP_TOOL_PATTERN.findall(xmp)]

    reasons = []
    editors = sorted({EDITORS[match.lower()] for tool in tools for match in EDITOR_PATTERN.findall(tool)})
    if editors:
        reasons.append(_reason("metadata", "EDITING_SOFTWARE",
            f"이미지 편집 프로그램 기록이 있습니다: {', '.join(editors)}"))

    # "parameters"·"prompt"+"workflow"는 Stable Diffusion 계열 도구가 PNG에 남기는 생성 설정입니다.
    generated = ("Steps:" in _text(info.get("parameters")) or {"prompt", "workflow"} <= info.keys()
        or any(source in xmp for source in AI_SOURCE_TYPES))
    if generated:
        reasons.append(_reason("metadata", "GENERATIVE_AI", "생성형 AI로 만들거나 합성했다는 기록이 있습니다."))

    captured = _exif_time(exif.get_ifd(ExifTags.IFD.Exif).get(ExifTags.Base.DateTimeOriginal))
    modified = _exif_time(exif.get(ExifTags.Base.DateTime))
    if captured and modified and modified - captured > MODIFIED_TOLERANCE:
        reasons.append(_reason("metadata", "MODIFIED_AFTER_CAPTURE", "촬영 시각보다 뒤에 파일이 수정된 기록이 있습니다."))
    return reasons


def _block_means(channel: Image.Image) -> list[float]:
    # Pillow 버전에 따라 getdata가 폐기 예정이므로 32비트 실수 바이트를 직접 읽습니다.
    return array("f", channel.convert("F").reduce(ELA_BLOCK).tobytes()).tolist()


def _regions(blocks: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """상하좌우·대각선으로 이어진 블록을 한 영역으로 묶습니다."""
    remaining, regions = set(blocks), []
    while remaining:
        region = [remaining.pop()]
        for x, y in region:
            near = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
            found = [point for point in near if point in remaining]
            remaining.difference_update(found)
            region.extend(found)
        regions.append(region)
    return regions


def error_level_regions(image: Image.Image) -> list[tuple[int, int, int, int]] | None:
    """주변보다 재압축 오차가 큰 영역의 (x, y, 너비, 높이). 비교할 내용이 부족하면 None.

    글자 테두리는 원래 오차가 크므로 블록의 윤곽 세기로 나눈 값을 윤곽이 있는 블록끼리 비교합니다.
    """
    rgb = image.convert("RGB")
    # 블록 평균이 왜곡되지 않도록 블록 크기에 못 미치는 오른쪽·아래 끝은 제외합니다.
    width, height = (side - side % ELA_BLOCK for side in rgb.size)
    if not width or not height:
        return None
    buffer = io.BytesIO()
    rgb.save(buffer, format="JPEG", quality=ELA_QUALITY)
    # JPEG는 색 정보를 줄여 저장해 붉은 도장 같은 색 경계의 오차가 원래 큽니다. 밝기만 비교합니다.
    luminance = rgb.convert("L")
    with Image.open(buffer) as resaved:
        difference = ImageChops.difference(luminance, resaved.convert("RGB").convert("L"))
    errors = _block_means(difference.crop((0, 0, width, height)))
    # Pillow 필터는 가장자리 1픽셀에 원본 밝기를 남기므로, 윤곽으로 세지 않도록 0으로 바꿉니다.
    inner = luminance.filter(ImageFilter.FIND_EDGES).crop((1, 1, rgb.width - 1, rgb.height - 1))
    edges = _block_means(ImageOps.expand(inner, border=1, fill=0).crop((0, 0, width, height)))

    scores = {index: error / (edge + ELA_EDGE_OFFSET)
        for index, (error, edge) in enumerate(zip(errors, edges)) if edge >= ELA_MIN_EDGE}
    if len(scores) < ELA_MIN_TEXTURED_BLOCKS:
        return None
    center = median(scores.values())
    spread = median(abs(score - center) for score in scores.values())
    threshold = max(center * ELA_SCORE_MULTIPLE, center + spread * ELA_SCORE_DEVIATIONS)
    columns = width // ELA_BLOCK
    outliers = {(index % columns, index // columns) for index, score in scores.items()
        if score > threshold and errors[index] >= ELA_MIN_ERROR}

    regions = [region for region in _regions(outliers) if len(region) >= ELA_MIN_REGION_BLOCKS]
    regions.sort(key=lambda region: (-len(region), min(region)))
    boxes = []
    for region in regions[:ELA_MAX_REGIONS]:
        xs, ys = [x for x, _ in region], [y for _, y in region]
        boxes.append((min(xs) * ELA_BLOCK, min(ys) * ELA_BLOCK,
            (max(xs) - min(xs) + 1) * ELA_BLOCK, (max(ys) - min(ys) + 1) * ELA_BLOCK))
    return boxes


def _displayed_box(box, size, orientation):
    """저장 방향 기준 좌표를 normalize_license의 exif_transpose 결과 좌표로 옮깁니다."""
    x, y, w, h = box
    width, height = size
    return {
        2: (width - x - w, y, w, h),
        3: (width - x - w, height - y - h, w, h),
        4: (x, height - y - h, w, h),
        5: (y, x, h, w),
        6: (height - y - h, x, h, w),
        7: (height - y - h, width - x - w, h, w),
        8: (y, width - x - w, h, w),
    }.get(orientation, box)


def _analyze_ela(image: Image.Image):
    # ELA는 JPEG 압축 이력을 비교하는 방법이라 PNG·WEBP 원본에는 적용하지 않습니다.
    if image.format != "JPEG":
        return "SKIPPED", []
    boxes = error_level_regions(image)
    if boxes is None:
        return "SKIPPED", []
    orientation = image.getexif().get(ExifTags.Base.Orientation, 1)
    return "DONE", [_reason("ela", "ELA_REGION", "재압축 오차가 주변과 다른 영역이 있습니다.",
        _displayed_box(box, image.size, orientation)) for box in boxes]


def _analyze_metadata_stage(image: Image.Image):
    return "DONE", analyze_metadata(image)


def analyze_license(raw: bytes, include_ela=True) -> LicenseAnalysisDTO:
    """예외를 던지지 않습니다. 분석 실패가 면허증 제출을 막아서는 안 됩니다."""
    checks = [("metadata", _analyze_metadata_stage)] + ([("ela", _analyze_ela)] if include_ela else [])
    stages = {stage: "FAILED" for stage, _ in checks}
    reasons = []
    if raw and len(raw) <= MAX_IMAGE_BYTES:
        # 한 단계가 실패해도 다른 단계의 결과는 남기며, 단계마다 원본을 새로 엽니다.
        for stage, analyze in checks:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(io.BytesIO(raw)) as image:
                        if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > MAX_IMAGE_PIXELS:
                            continue
                        image.load()
                        stages[stage], found = analyze(image)
                        reasons.extend(found)
            except Exception:
                # 손상·조작된 파일의 파서 오류는 종류가 다양합니다. 내용은 남기지 않고 FAILED로 표시합니다.
                stages[stage] = "FAILED"

    if reasons:
        level = "REVIEW"
    elif "FAILED" in stages.values():
        level = "UNAVAILABLE"
    else:
        level = "NO_SIGNAL"
    return LicenseAnalysisDTO(level=level, reasons=reasons, stages=stages, analyzer_version=ANALYZER_VERSION)
