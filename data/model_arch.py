"""Arsitektur Model MobileNetV1 Ringan (96x96) untuk SignCare ESP32-CAM.

Mendukung 6 kelas statis resmi (PRD.md Bagian 3.1):
    0: Netral
    1: Darurat
    2: Nyeri
    3: Minum
    4: Toilet
    5: Panggil_Perawat

Menyediakan:
1. Implementasi PyTorch (`MobileNetV1Tiny`) untuk eksperimen lokal & evaluasi 4-fold LOPO.
2. Implementasi Keras + konverter TFLite INT8 (`build_keras_mobilenetv1`, `export_tflite_int8`)
   untuk deployment 100% lokal di ESP32-CAM (Colab / environment TensorFlow).

Jalankan smoke test arsitektur:
    python data/model_arch.py --smoke-test
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

SIGNCARE_CLASSES: tuple[str, ...] = (
    "Netral",
    "Darurat",
    "Nyeri",
    "Minum",
    "Toilet",
    "Panggil_Perawat",
)

# Konfigurasi standar Depthwise-Separable MobileNetV1: (out_channels, stride)
_MOBILENET_V1_CFG: tuple[tuple[int, int], ...] = (
    (64, 1),
    (128, 2),
    (128, 1),
    (256, 2),
    (256, 1),
    (512, 2),
    (512, 1),
    (512, 1),
    (512, 1),
    (512, 1),
    (512, 1),
    (1024, 2),
    (1024, 1),
)


def _scale_channels(channels: int, alpha: float, min_ch: int = 8) -> int:
    return max(min_ch, int(round(channels * alpha)))


# ---------------------------------------------------------------------------
# 1. PyTorch Backend (untuk riset, training lokal, dan 4-fold LOPO)
# ---------------------------------------------------------------------------
try:
    import torch
    import torch.nn as nn

    class DepthwiseSeparableBlock(nn.Module):
        """Blok Depthwise + Pointwise Convolution khas MobileNetV1."""

        def __init__(self, in_ch: int, out_ch: int, stride: int = 1) -> None:
            super().__init__()
            self.depthwise = nn.Sequential(
                nn.Conv2d(in_ch, in_ch, kernel_size=3, stride=stride, padding=1, groups=in_ch, bias=False),
                nn.BatchNorm2d(in_ch),
                nn.ReLU6(inplace=True),
            )
            self.pointwise = nn.Sequential(
                nn.Conv2d(in_ch, out_ch, kernel_size=1, stride=1, padding=0, bias=False),
                nn.BatchNorm2d(out_ch),
                nn.ReLU6(inplace=True),
            )

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.pointwise(self.depthwise(x))

    class MobileNetV1Tiny(nn.Module):
        """MobileNetV1 ringan (alpha 0.10 / 0.25) untuk input 96x96 pada ESP32-CAM."""

        def __init__(
            self,
            num_classes: int = len(SIGNCARE_CLASSES),
            alpha: float = 0.10,
            in_channels: int = 3,
            dropout: float = 0.2,
        ) -> None:
            super().__init__()
            self.alpha = alpha
            self.in_channels = in_channels

            first_ch = _scale_channels(32, alpha)
            layers: list[nn.Module] = [
                nn.Conv2d(in_channels, first_ch, kernel_size=3, stride=2, padding=1, bias=False),
                nn.BatchNorm2d(first_ch),
                nn.ReLU6(inplace=True),
            ]

            prev_ch = first_ch
            for base_ch, stride in _MOBILENET_V1_CFG:
                out_ch = _scale_channels(base_ch, alpha)
                layers.append(DepthwiseSeparableBlock(prev_ch, out_ch, stride=stride))
                prev_ch = out_ch

            self.features = nn.Sequential(*layers)
            self.pool = nn.AdaptiveAvgPool2d(1)
            self.classifier = nn.Sequential(
                nn.Dropout(p=dropout),
                nn.Linear(prev_ch, num_classes),
            )

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            x = self.features(x)
            x = self.pool(x).flatten(1)
            return self.classifier(x)

except ImportError:
    MobileNetV1Tiny = None  # type: ignore[assignment,misc]


# ---------------------------------------------------------------------------
# 2. TensorFlow / Keras + TFLite INT8 Export (untuk ESP32-CAM / Colab)
# ---------------------------------------------------------------------------
def build_keras_mobilenetv1(
    num_classes: int = len(SIGNCARE_CLASSES),
    alpha: float = 0.10,
    input_size: int = 96,
    in_channels: int = 3,
    dropout: float = 0.2,
) -> Any:
    """Bangun MobileNetV1 Keras yang kompatibel dengan TFLite Micro INT8."""
    import tensorflow as tf
    from tensorflow.keras import layers

    inputs = layers.Input(shape=(input_size, input_size, in_channels), name="image_input")
    first_ch = _scale_channels(32, alpha)
    x = layers.Conv2D(first_ch, 3, strides=2, padding="same", use_bias=False)(inputs)
    x = layers.BatchNormalization()(x)
    x = layers.ReLU(6.0)(x)

    for base_ch, stride in _MOBILENET_V1_CFG:
        out_ch = _scale_channels(base_ch, alpha)
        x = layers.DepthwiseConv2D(3, strides=stride, padding="same", use_bias=False)(x)
        x = layers.BatchNormalization()(x)
        x = layers.ReLU(6.0)(x)
        x = layers.Conv2D(out_ch, 1, strides=1, padding="same", use_bias=False)(x)
        x = layers.BatchNormalization()(x)
        x = layers.ReLU(6.0)(x)

    x = layers.GlobalAveragePooling2D()(x)
    x = layers.Dropout(dropout)(x)
    outputs = layers.Dense(num_classes, activation="softmax", name="gesture_probs")(x)
    return tf.keras.Model(inputs=inputs, outputs=outputs, name=f"signcare_mobilenetv1_a{alpha}")


def export_tflite_int8(
    keras_model: Any,
    representative_images: Any,
    out_tflite_path: str | Path,
    out_header_path: str | Path | None = None,
) -> Path:
    """Kuantisasi model Keras ke TFLite INT8 penuh dan opsional generate C-header ESP32."""
    import numpy as np
    import tensorflow as tf

    def _rep_dataset() -> Any:
        for img in representative_images:
            yield [np.expand_dims(img.astype(np.float32), axis=0)]

    converter = tf.lite.TFLiteConverter.from_keras_model(keras_model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = _rep_dataset
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type = tf.int8
    converter.inference_output_type = tf.int8

    tflite_bytes = converter.convert()
    out_path = Path(out_tflite_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(tflite_bytes)

    if out_header_path is not None:
        hdr_path = Path(out_header_path)
        hdr_path.parent.mkdir(parents=True, exist_ok=True)
        hex_items = ", ".join(f"0x{b:02x}" for b in tflite_bytes)
        hdr_content = (
            "#pragma once\n"
            "#include <cstdint>\n\n"
            f"const unsigned int g_signcare_model_len = {len(tflite_bytes)};\n"
            f"alignas(16) const unsigned char g_signcare_model[] = {{{hex_items}}};\n"
        )
        hdr_path.write_text(hdr_content, encoding="utf-8")

    return out_path


# ---------------------------------------------------------------------------
# 3. Smoke Test Lokal (tanpa dataset)
# ---------------------------------------------------------------------------
def run_smoke_test(alpha: float = 0.10, input_size: int = 96, in_channels: int = 3) -> None:
    if MobileNetV1Tiny is None:
        raise RuntimeError("PyTorch belum terpasang untuk smoke test.")

    model = MobileNetV1Tiny(
        num_classes=len(SIGNCARE_CLASSES),
        alpha=alpha,
        in_channels=in_channels,
    )
    model.eval()

    total_params = sum(p.numel() for p in model.parameters())
    est_int8_kb = total_params / 1024.0  # ~1 byte per parameter setelah INT8

    dummy = torch.randn(1, in_channels, input_size, input_size)
    with torch.no_grad():
        t0 = time.perf_counter()
        out = model(dummy)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

    print(f"Model         : MobileNetV1Tiny (alpha={alpha}, input={input_size}x{input_size}x{in_channels})")
    print(f"Kelas ({len(SIGNCARE_CLASSES)})     : {', '.join(SIGNCARE_CLASSES)}")
    print(f"Total Params  : {total_params:,}")
    print(f"Est. INT8     : ~{est_int8_kb:.1f} KB (bobot saja, muat di ESP32-CAM PSRAM/Flash)")
    print(f"Output Shape  : {tuple(out.shape)}")
    print(f"CPU Latency   : {elapsed_ms:.2f} ms (1 frame dummy)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SignCare MobileNetV1 Architecture Tool")
    parser.add_argument("--smoke-test", action="store_true", help="Uji arsitektur dengan input dummy 96x96")
    parser.add_argument("--alpha", type=float, default=0.10, help="Width multiplier MobileNetV1 (0.10 atau 0.25)")
    parser.add_argument("--channels", type=int, default=3, choices=[1, 3], help="3=RGB, 1=Grayscale")
    args = parser.parse_args()

    if args.smoke_test:
        run_smoke_test(alpha=args.alpha, in_channels=args.channels)
    else:
        run_smoke_test(alpha=0.10, in_channels=3)
        print("-" * 60)
        run_smoke_test(alpha=0.25, in_channels=3)
