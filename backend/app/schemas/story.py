from pydantic import BaseModel, Field


class PanelAnalysis(BaseModel):
    panel_number: int
    filename: str
    analysis: str


class Dialogue(BaseModel):
    speaker: str
    line: str


class Scene(BaseModel):
    scene_number: int
    source_panels: list[int]
    location: str
    characters: list[str]
    action: str
    dialogue: list[Dialogue]
    camera_direction: str
    estimated_duration: int = Field(gt=0)


class Screenplay(BaseModel):
    title: str
    summary: str
    characters: list[str]
    scenes: list[Scene] = Field(min_length=1)