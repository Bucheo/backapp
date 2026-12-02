import io
import torch
from torchvision import transforms
from PIL import Image

# 학습했을 때 이미지를 전처리했던 방식과 동일하게 transforms을 생성
def transform_image_alexnet(image_bytes: bytes) -> torch.Tensor:
    my_transforms = transforms.Compose([
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize(
            mean=[0.485, 0.456, 0.406],
            std=[0.229, 0.224, 0.225]
        )
    ])

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    tensor = my_transforms(image)
    # [3, 224, 224] -> [1, 3, 224, 224]
    return tensor.unsqueeze(0)


def transform_image_license_vit(image: Image.Image, image_size: int = 224) -> torch.Tensor:
    """면허증 ViT의 학습·추론 공통 전처리. [3, image_size, image_size]를 반환합니다.

    문서 가장자리가 잘리지 않도록 자르지 않고 정사각형으로 줄이며,
    정규화 값은 google/vit-base-patch16-224의 전처리 설정과 같습니다.
    """
    my_transforms = transforms.Compose([
        transforms.Resize((image_size, image_size), antialias=True),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.5, 0.5, 0.5], std=[0.5, 0.5, 0.5])
    ])
    return my_transforms(image.convert("RGB"))