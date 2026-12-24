from typing import Literal

from pydantic import BaseModel, Field


class ShotDraft(BaseModel):
    shot_type: Literal[
        "wide",
        "medium",
        "close_up",
        "extreme_close_up",
        "over_the_shoulder",
    ]

    character_ids: list[str]
    action: str
    camera_movement: str
    dialogue_indices: list[int]
    keyframe_prompt: str
    motion_prompt: str


class StoryboardDraft(BaseModel):
    shots: list[ShotDraft] = Field(min_length=1)