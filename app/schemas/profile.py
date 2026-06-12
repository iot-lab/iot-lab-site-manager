from typing import Literal

from pydantic import BaseModel


class Consumption(BaseModel):
    current: bool
    voltage: bool
    power: bool
    period: int
    average: int


class Radio(BaseModel):
    mode: str
    channels: list[int]
    period: int | None = None
    num_per_channel: int | None = None


class Profile(BaseModel):
    profilename: str
    power: str | None = None
    consumption: Consumption | None = None
    radio: Radio | None = None


class M3Profile(Profile):
    archi: Literal["m3"] = "m3"


class A8Profile(Profile):
    archi: Literal["a8"] = "a8"


class CustomProfile(Profile):
    archi: Literal["custom"] = "custom"
