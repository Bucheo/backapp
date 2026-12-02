"""면허증 촬영본의 전처리: 문서 영역 찾기, 원근 보정, 종이 기준 조명·색 보정.

잡음 제거와 선명화는 변조 흔적까지 지우거나 만들어 낼 수 있어 적용하지 않습니다.
OpenCV는 전처리를 사용하는 모델에서만 필요하므로 함수 안에서 불러옵니다.
"""
# conda의 MKL numpy는 torch보다 먼저 행렬 계산을 하면 Windows에서 프로세스가 종료됩니다.
import torch  # noqa: F401  (numpy보다 먼저 불러와야 합니다)
import numpy as np
from PIL import Image

# 가상 견본의 가로·세로 비율. 다른 양식을 쓰면 함께 바꿉니다.
DOCUMENT_SIZE = (896, 640)
DETECT_SIDE = 640
MIN_AREA, MAX_AREA = 0.15, 0.985
MIN_ASPECT, MAX_ASPECT = 1.05, 2.0
PAPER_LEVEL = 238.0
# 클수록 같은 조건에서 더 큰 사각형(문서 안쪽 테두리보다 종이 가장자리)을 고릅니다.
AREA_WEIGHT = 2.5


def _order(points: np.ndarray) -> np.ndarray:
    """왼쪽 위, 오른쪽 위, 오른쪽 아래, 왼쪽 아래 순서. 45도 미만의 기울기를 가정합니다."""
    total, difference = points.sum(axis=1), points[:, 1] - points[:, 0]
    return np.array([points[total.argmin()], points[difference.argmin()],
        points[total.argmax()], points[difference.argmax()]], dtype=np.float32)


def _quad(contour, cv2):
    """윤곽의 볼록 껍질을 네 꼭짓점으로 근사합니다."""
    hull = cv2.convexHull(contour)
    length = cv2.arcLength(hull, True)
    for ratio in (0.01, 0.015, 0.02, 0.03, 0.04, 0.05):
        approx = cv2.approxPolyDP(hull, ratio * length, True)
        if len(approx) == 4:
            return _order(approx.reshape(4, 2).astype(np.float32))
    return None


def _paper_color(lab: np.ndarray) -> np.ndarray:
    """가운데 영역의 밝은 절반에서 고른 종이색."""
    height, width = lab.shape[:2]
    center = lab[height // 4: height * 3 // 4, width // 4: width * 3 // 4].reshape(-1, 3)
    return np.median(center[center[:, 0] >= np.percentile(center[:, 0], 50)], axis=0)


def _masks(small: np.ndarray, cv2):
    """문서 후보를 찾기 위한 이진 영상들."""
    height, width = small.shape[:2]
    lab = cv2.cvtColor(cv2.GaussianBlur(small, (5, 5), 0), cv2.COLOR_RGB2LAB).astype(np.float32)
    # 1) 가운데 영역에서 가장 흔한 밝은 색(종이)과 가까운 화소
    paper = _paper_color(lab)
    for lightness, chroma in ((25, 8), (50, 12), (90, 16)):
        near = (np.abs(lab[..., 0] - paper[0]) < lightness) & (np.hypot(lab[..., 1] - paper[1], lab[..., 2] - paper[2]) < chroma)
        yield cv2.morphologyEx(near.astype(np.uint8) * 255, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    # 2) 색 경계. 채널별 경계를 합쳐 밝기가 비슷한 배경도 찾습니다.
    for low, high in ((20, 60), (50, 150)):
        edges = np.zeros((height, width), np.uint8)
        for channel in range(3):
            edges |= cv2.Canny(cv2.GaussianBlur(small[..., channel], (5, 5), 0), low, high)
        yield cv2.dilate(edges, np.ones((3, 3), np.uint8))
    # 3) 이미지 테두리의 배경색과 다른 화소
    border = np.concatenate([lab[:6].reshape(-1, 3), lab[-6:].reshape(-1, 3), lab[:, :6].reshape(-1, 3), lab[:, -6:].reshape(-1, 3)])
    distance = np.linalg.norm(lab - np.median(border, axis=0), axis=2)
    _, different = cv2.threshold(np.clip(distance * 3, 0, 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    yield cv2.morphologyEx(different, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))


def _score(quad: np.ndarray, gradient: np.ndarray, lab: np.ndarray, paper: np.ndarray, cv2) -> float | None:
    """네 변이 실제 경계를 따르고, 변 바로 안쪽이 종이색이며, 넓을수록 높은 점수."""
    height, width = gradient.shape
    area = cv2.contourArea(quad) / (width * height)
    sides = [np.linalg.norm(quad[(i + 1) % 4] - quad[i]) for i in range(4)]
    if not MIN_AREA <= area <= MAX_AREA or min(sides) < 20 or not cv2.isContourConvex(quad):
        return None
    aspect = (sides[0] + sides[2]) / (sides[1] + sides[3])
    if not MIN_ASPECT <= aspect <= MAX_ASPECT:
        return None
    center = quad.mean(axis=0)
    support, inside = [], []
    for i in range(4):
        steps = np.linspace(0.05, 0.95, 60)[:, None]
        points = quad[i] + (quad[(i + 1) % 4] - quad[i]) * steps
        x = np.clip(points[:, 0].round().astype(int), 0, width - 1)
        y = np.clip(points[:, 1].round().astype(int), 0, height - 1)
        support.append((gradient[y, x] > 0).mean())
        inner = points + (center - points) * 0.025
        x = np.clip(inner[:, 0].round().astype(int), 0, width - 1)
        y = np.clip(inner[:, 1].round().astype(int), 0, height - 1)
        inside.append(lab[y, x])
    inside = np.concatenate(inside)
    # 안쪽 띠의 색이 고를수록 종이 가장자리일 가능성이 높습니다.
    uniform = 1 / (1 + np.median(np.abs(inside - np.median(inside, axis=0)), axis=0).sum() / 12)
    bright = np.clip((np.median(inside[:, 0]) - 60) / 150, 0, 1)
    # 변마다 안쪽 색을 종이색과 비교해, 바깥 배경까지 포함한 사각형을 낮게 평가합니다.
    sides_color = np.median(inside.reshape(4, -1, 3), axis=1)
    chroma = np.hypot(sides_color[:, 1] - paper[1], sides_color[:, 2] - paper[2])
    match = np.exp(-chroma.mean() / 10)
    weakest = min(support)
    if weakest < 0.35:
        return None
    return float((0.5 * np.mean(support) + 0.5 * weakest) * (0.3 + 0.7 * uniform) * (0.3 + 0.7 * bright)
        * (0.1 + 0.9 * match) * area ** AREA_WEIGHT)


def find_document(image: Image.Image) -> np.ndarray | None:
    """원본 좌표의 문서 네 꼭짓점. 찾지 못하면 None."""
    import cv2

    rgb = np.asarray(image.convert("RGB"))
    scale = min(1.0, DETECT_SIDE / max(rgb.shape[:2]))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)
    gradient = np.zeros(small.shape[:2], np.uint8)
    for channel in range(3):
        gradient |= cv2.Canny(cv2.GaussianBlur(small[..., channel], (3, 3), 0), 15, 45)
    gradient = cv2.dilate(gradient, np.ones((5, 5), np.uint8))
    paper = _paper_color(lab)
    best, best_score = None, 0.0
    for mask in _masks(small, cv2):
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            quad = _quad(contour, cv2)
            if quad is None:
                continue
            score = _score(quad, gradient, lab, paper, cv2)
            if score is not None and score > best_score:
                best, best_score = quad, score
    return None if best is None else best / scale


def rectify_document(image: Image.Image) -> tuple[Image.Image, bool]:
    """문서를 잘라 정면에서 본 모양으로 폅니다. 찾지 못하면 원본을 그대로 반환합니다."""
    import cv2

    quad = find_document(image)
    if quad is None:
        return image.convert("RGB"), False
    width, height = DOCUMENT_SIZE
    target = np.array([(0, 0), (width - 1, 0), (width - 1, height - 1), (0, height - 1)], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(quad.astype(np.float32), target)
    warped = cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, DOCUMENT_SIZE,
        flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(warped), True


def normalize_illumination(image: Image.Image) -> Image.Image:
    """종이 화소에 완만한 2차 곡면을 맞춰 그림자와 색 조명을 보정합니다.

    곡면은 문서 전체에 걸친 변화만 표현하므로, 덧칠한 조각 같은 좁은 색 차이는 남습니다.
    """
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    height, width = rgb.shape[:2]
    ys, xs = np.mgrid[0:height:6, 0:width:6]
    samples = rgb[ys, xs].reshape(-1, 3)
    x, y = xs.ravel() / width - 0.5, ys.ravel() / height - 0.5
    basis = np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], axis=1)
    luminance = samples.mean(axis=1)
    keep = luminance >= np.percentile(luminance, 45)
    # 글자·사진·도장처럼 곡면에서 크게 벗어난 화소를 빼고 다시 맞춥니다.
    for _ in range(3):
        coefficients = np.linalg.lstsq(basis[keep], samples[keep], rcond=None)[0]
        residual = np.abs(samples - basis @ coefficients).mean(axis=1)
        keep = residual <= max(6.0, np.percentile(residual, 55))
        if keep.sum() < 50:
            return image.convert("RGB")
    full_y, full_x = np.mgrid[0:height, 0:width].astype(np.float32)
    full_x, full_y = full_x / width - 0.5, full_y / height - 0.5
    surface = np.zeros_like(rgb)
    for term, weight in zip((1.0, full_x, full_y, full_x * full_x, full_x * full_y, full_y * full_y), coefficients):
        surface += np.asarray(term, dtype=np.float32)[..., None] * weight.astype(np.float32)
    corrected = rgb * (PAPER_LEVEL / np.clip(surface, 40, 255))
    return Image.fromarray(np.clip(corrected, 0, 255).astype(np.uint8))


def prepare_license_image(image: Image.Image, rectify: bool, normalize: bool) -> Image.Image:
    found = False
    if rectify:
        image, found = rectify_document(image)
    # 배경이 섞인 채로 보정하면 색이 왜곡되므로, 문서를 잘라낸 경우에만 조명을 보정합니다.
    if normalize and (found or not rectify):
        image = normalize_illumination(image)
    return image.convert("RGB")
