# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from pydantic import BaseModel, Field

from app.schemas.profile import Profile


class FirmwareAssociation(BaseModel):
    firmwarename: str
    nodes: list[str]


class ProfileAssociation(BaseModel):
    profilename: str
    nodes: list[str]


class ImageAssociation(BaseModel):
    """Nodes booting an open Linux image of the user (OCI reference)"""

    imagename: str
    nodes: list[str]


class ScriptAssociation(BaseModel):
    scriptname: str
    sites: list[str]


class ScriptConfigAssociation(BaseModel):
    scriptconfigname: str
    sites: list[str]


class SiteAssociations(BaseModel):
    script: list[ScriptAssociation] | None = None
    scriptconfig: list[ScriptConfigAssociation] | None = None


class ExperimentSite(BaseModel):
    owner: str
    nodes: list[str]
    duration: int
    firmwareassociations: list[FirmwareAssociation] | None = None
    profileassociations: list[ProfileAssociation] | None = None
    imageassociations: list[ImageAssociation] | None = None
    profiles: dict[str, Profile] | None = None
    siteassociations: SiteAssociations | None = None
    # Experiment token, sent to the gateways streaming the measures. Never
    # serialized (not in the saved experiment description) nor shown in logs.
    token: str | None = Field(default=None, exclude=True, repr=False)

    def get_firmware_name(self, network_address: str) -> str | None:
        if not self.firmwareassociations:
            return None
        for fa in self.firmwareassociations:
            if network_address in fa.nodes:
                return fa.firmwarename
        return None

    def get_image_name(self, network_address: str) -> str | None:
        if not self.imageassociations:
            return None
        for ia in self.imageassociations:
            if network_address in ia.nodes:
                return ia.imagename
        return None

    def get_streaming_token(self, network_address: str) -> str | None:
        """Experiment token for a node whose profile streams the measures"""
        if not self.token:
            return None
        profile = self.get_profile(network_address)
        outputs = getattr(profile, "outputs", None) if profile else None
        if not isinstance(outputs, list) or "streaming" not in outputs:
            return None
        return self.token

    def get_profile(self, network_address: str) -> Profile | None:
        if not self.profileassociations or not self.profiles:
            return None
        for pa in self.profileassociations:
            if network_address in pa.nodes:
                return self.profiles.get(pa.profilename)
        return None
