# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Literal

from pydantic import BaseModel, ConfigDict


class Consumption(BaseModel):
    """Consumption measurement configuration.

    All fields are optional like in the Java databinding (M3Profile.java):
    the service forwards profiles to the gateways without validating them.
    """

    model_config = ConfigDict(extra="allow")

    current: bool | None = None
    voltage: bool | None = None
    power: bool | None = None
    period: int | None = None
    average: int | None = None


class Radio(BaseModel):
    model_config = ConfigDict(extra="allow")

    mode: str | None = None
    channels: list[int] | None = None
    period: int | None = None
    num_per_channel: int | None = None


class Profile(BaseModel):
    """Monitoring profile forwarded verbatim to the gateways.

    The Java Profile databinding is polymorphic on the nodearch property
    (m3/a8/custom) and Jackson serializes the discriminator and any
    subtype field. Unknown fields are therefore kept (extra="allow") so the
    JSON sent to the gateways matches what the testbed manager uploaded.
    """

    model_config = ConfigDict(extra="allow")

    profilename: str
    nodearch: str | None = None
    power: str | None = None
    consumption: Consumption | None = None
    radio: Radio | None = None


class M3Profile(Profile):
    nodearch: Literal["m3"] = "m3"


class A8Profile(Profile):
    nodearch: Literal["a8"] = "a8"


class CustomProfile(Profile):
    nodearch: Literal["custom"] = "custom"
