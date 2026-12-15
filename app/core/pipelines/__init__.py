"""Ba luồng xử lý dữ liệu chính."""

from __future__ import annotations

from ...config import CameraConfig
from .base import BasePipeline, PipelineResult, context
from .child_danger import ChildDangerPipeline
from .medicine import MedicinePipeline
from .rain_clothes import RainClothesPipeline

PIPELINE_CLASSES: dict[str, type[BasePipeline]] = {
    "child_danger": ChildDangerPipeline,
    "rain_clothes": RainClothesPipeline,
    "medicine": MedicinePipeline,
}


def build_pipeline(camera: CameraConfig) -> BasePipeline:
    pipeline_class = PIPELINE_CLASSES.get(camera.pipeline, ChildDangerPipeline)
    return pipeline_class(camera)


__all__ = [
    "BasePipeline",
    "PipelineResult",
    "ChildDangerPipeline",
    "RainClothesPipeline",
    "MedicinePipeline",
    "build_pipeline",
    "context",
    "PIPELINE_CLASSES",
]
