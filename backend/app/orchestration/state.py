from typing import TypedDict


class ProductionState(TypedDict, total=False):
    series: str
    run_id: str
    sources: list[dict[str, str]]
    panels: list[dict]
    screenplay: dict
    status: str
    approved: bool

    character_bible: dict
    characters_approved: bool
    character_error: str

    art_approved: bool
    art_error: str | None
    asset_warning: str | None

    storyboard: dict
    storyboard_approved: bool
    storyboard_error: str

    keyframes_approved: bool
    keyframe_error: str | None