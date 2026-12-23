from pydantic import BaseModel


class CharacterProfile(BaseModel):
    name: str
    aliases: list[str]
    hair: str
    eyes: str
    body_type: str
    clothing: str
    distinguishing_features: list[str]
    visual_description: str
    source_panels: list[int]
    uncertainties: list[str]


class CharacterBible(BaseModel):
    characters: list[CharacterProfile]