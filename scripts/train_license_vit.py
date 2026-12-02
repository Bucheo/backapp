"""사전학습 ViT를 면허증 4개 유형 분류로 미세조정합니다. backapp 루트에서 실행합니다.

   python scripts/train_license_vit.py --epochs 10 --batch-size 16

처음 실행할 때 Hugging Face에서 사전학습 가중치(약 350MB)를 내려받습니다.
검증 Macro F1이 가장 높은 모델만 저장합니다. 최종 성능은 evaluate_license_vit.py로 test에서 확인합니다.
"""
import argparse
import dataclasses
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import torch
from torch.utils.data import DataLoader

from app.config.license_model import BASE_MODELS, LICENSE_LABELS, PREPROCESS_FILE, WEIGHT_DIR, LicensePreprocess
from app.util.license_dataset_util import LicenseDataset, classification_metrics


def load_base_model(name: str):
    from transformers import AutoModelForImageClassification

    # 1,000개 클래스 분류층은 버리고 4개 클래스로 새로 초기화합니다.
    return AutoModelForImageClassification.from_pretrained(name, num_labels=len(LICENSE_LABELS),
        id2label=dict(enumerate(LICENSE_LABELS)), label2id={label: i for i, label in enumerate(LICENSE_LABELS)},
        ignore_mismatched_sizes=True, use_safetensors=True)


def single_thread_opencv(worker_id):
    """작업 프로세스마다 OpenCV가 여러 스레드를 만들어 서로 경쟁하지 않게 합니다."""
    try:
        import cv2
    except ImportError:
        return
    cv2.setNumThreads(1)


def predict_split(model, loader, device) -> tuple[list[int], list[int], float]:
    model.eval()
    truths, predictions, loss, count = [], [], 0.0, 0
    with torch.inference_mode():
        for pixels, labels in loader:
            output = model(pixel_values=pixels.to(device), labels=labels.to(device))
            loss += output.loss.item() * len(labels)
            count += len(labels)
            truths += labels.tolist()
            predictions += output.logits.argmax(dim=-1).tolist()
    return truths, predictions, loss / count


def train(model, data: Path, output: Path, device: str, epochs=10, batch_size=16, learning_rate=2e-5,
          patience=3, workers=0, seed=0, preprocess=LicensePreprocess(), augment=False, cache_dir=None) -> list[dict]:
    torch.manual_seed(seed)
    random.seed(seed)
    train_set = LicenseDataset(data / "train", preprocess, augment, cache_dir)
    val_set = LicenseDataset(data / "val", preprocess, cache_dir=cache_dir)
    options = {"pin_memory": device == "cuda", "persistent_workers": workers > 0,
        "worker_init_fn": single_thread_opencv}
    train_loader = DataLoader(train_set, batch_size, shuffle=True, num_workers=workers,
        generator=torch.Generator().manual_seed(seed), **options)
    val_loader = DataLoader(val_set, batch_size, num_workers=min(workers, 3),
        **(options | {"persistent_workers": workers > 0}))
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs * len(train_loader))
    scaler = torch.amp.GradScaler(enabled=device == "cuda")
    history, best, stale = [], -1.0, 0
    for epoch in range(1, epochs + 1):
        model.train()
        total = 0.0
        for pixels, labels in train_loader:
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device, enabled=device == "cuda"):
                loss = model(pixel_values=pixels.to(device), labels=labels.to(device)).loss
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            total += loss.item() * len(labels)
        truths, predictions, val_loss = predict_split(model, val_loader, device)
        metrics = classification_metrics(truths, predictions)
        row = {"epoch": epoch, "train_loss": total / len(train_set), "val_loss": val_loss,
            "val_accuracy": metrics["accuracy"], "val_macro_f1": metrics["macro_f1"]}
        history.append(row)
        print(f"epoch {epoch}/{epochs} train_loss={row['train_loss']:.4f} val_loss={val_loss:.4f} "
            f"val_acc={metrics['accuracy']:.4f} val_macro_f1={metrics['macro_f1']:.4f}", flush=True)
        if metrics["macro_f1"] > best:
            best, stale = metrics["macro_f1"], 0
            model.save_pretrained(output)
            (output / PREPROCESS_FILE).write_text(json.dumps(dataclasses.asdict(preprocess)), encoding="utf-8")
        else:
            stale += 1
            if stale >= patience:
                print(f"검증 Macro F1이 {patience}번 연속 나아지지 않아 종료합니다.")
                break
    (output / "training.json").write_text(json.dumps({"base_model": BASE_MODELS[preprocess.image_size],
        "preprocess": dataclasses.asdict(preprocess), "augment": augment, "data": data.name, "seed": seed,
        "batch_size": batch_size, "learning_rate": learning_rate, "train_images": len(train_set),
        "val_images": len(val_set), "best_val_macro_f1": best, "history": history}, indent=2), encoding="utf-8")
    return history


def main():
    parser = argparse.ArgumentParser(description="면허증 분류 ViT 미세조정")
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "license_dataset")
    parser.add_argument("--output", type=Path, default=WEIGHT_DIR)
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=16, help="GPU 메모리가 부족하면 줄입니다.")
    parser.add_argument("--learning-rate", type=float, default=2e-5)
    parser.add_argument("--patience", type=int, default=3)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--image-size", type=int, choices=BASE_MODELS, default=224)
    parser.add_argument("--rectify", action="store_true", help="문서를 잘라 원근 보정")
    parser.add_argument("--normalize", action="store_true", help="종이 기준 조명·색 보정")
    parser.add_argument("--augment", action="store_true", help="학습 중 약한 위치·밝기 변형")
    parser.add_argument("--cache", type=Path, default=ROOT / "data" / "license_dataset_cache",
        help="문서 보정 결과를 저장해 재사용할 폴더")
    args = parser.parse_args()
    preprocess = LicensePreprocess(args.image_size, args.rectify, args.normalize)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"학습 장치: {torch.cuda.get_device_name(0) if device == 'cuda' else 'CPU'}")
    train(load_base_model(BASE_MODELS[args.image_size]), args.data, args.output, device, args.epochs, args.batch_size,
        args.learning_rate, args.patience, args.workers, args.seed, preprocess, args.augment, args.cache)
    print(f"저장 위치: {args.output}")


if __name__ == "__main__":
    main()
