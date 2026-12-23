from typing import TypedDict


class ProductionState(TypedDict, total=False):
    run_id: str
    sources: list[dict[str, str]]
    panels: list[dict]
    screenplay: dict
    status: str
    approved: bool
    
    character_bible: dict
    characters_approved: bool
    character_error: str