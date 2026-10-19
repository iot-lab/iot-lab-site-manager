from app.schemas.experiment import (
    ExperimentSite,
    FirmwareAssociation,
    ProfileAssociation,
)
from app.schemas.profile import Consumption, M3Profile, Radio
from app.schemas.result import CommandResult, CommandsResult


def test_commands_result_to_dict():
    results = [
        CommandResult("m3-1.grenoble.iot-lab.info", 0),
        CommandResult("m3-2.grenoble.iot-lab.info", 1),
    ]
    cr = CommandsResult(results)
    d = cr.to_dict()
    assert "m3-1.grenoble.iot-lab.info" in d[0]
    assert "m3-2.grenoble.iot-lab.info" in d[1]


def test_commands_result_failed():
    nodes = {"m3-1.grenoble.iot-lab.info", "m3-2.grenoble.iot-lab.info"}
    cr = CommandsResult.failed(nodes)
    d = cr.to_dict()
    assert len(d[1]) == 2


def test_commands_result_merge_fills_missing():
    completed = [CommandResult("m3-1.grenoble.iot-lab.info", 0)]
    all_nodes = {"m3-1.grenoble.iot-lab.info", "m3-2.grenoble.iot-lab.info"}
    cr = CommandsResult.merge(completed, all_nodes)
    d = cr.to_dict()
    assert "m3-1.grenoble.iot-lab.info" in d[0]
    assert "m3-2.grenoble.iot-lab.info" in d[1]


def test_experiment_site_get_firmware_name():
    exp = ExperimentSite(
        owner="user1",
        nodes=["m3-1.grenoble.iot-lab.info", "m3-2.grenoble.iot-lab.info"],
        duration=10,
        firmwareassociations=[
            FirmwareAssociation(
                firmwarename="firmware.elf",
                nodes=["m3-1.grenoble.iot-lab.info"],
            )
        ],
    )
    assert exp.get_firmware_name("m3-1.grenoble.iot-lab.info") == "firmware.elf"
    assert exp.get_firmware_name("m3-2.grenoble.iot-lab.info") is None


def test_experiment_site_get_profile():
    profile = M3Profile(profilename="myprofile", power="dc")
    exp = ExperimentSite(
        owner="user1",
        nodes=["m3-1.grenoble.iot-lab.info"],
        duration=5,
        profileassociations=[
            ProfileAssociation(
                profilename="myprofile",
                nodes=["m3-1.grenoble.iot-lab.info"],
            )
        ],
        profiles={"myprofile": profile},
    )
    p = exp.get_profile("m3-1.grenoble.iot-lab.info")
    assert p is not None
    assert p.profilename == "myprofile"
    assert exp.get_profile("m3-2.grenoble.iot-lab.info") is None


def test_m3profile_serialisation():
    p = M3Profile(
        profilename="test",
        power="dc",
        consumption=Consumption(
            current=True, voltage=True, power=False, period=8244, average=1
        ),
        radio=Radio(mode="rssi", channels=[11, 26], period=1),
    )
    json_str = p.model_dump_json()
    restored = M3Profile.model_validate_json(json_str)
    assert restored.profilename == "test"
    assert restored.consumption.period == 8244


def test_profile_preserves_nodearch_and_unknown_fields():
    """The gateway payload must keep the nodearch discriminator and any
    subtype field, like the Java Jackson serialization."""
    import json

    from app.schemas.profile import Profile

    payload = {
        "profilename": "p1",
        "nodearch": "m3",
        "power": "battery",
        "mobility": {"type": "circuit"},
    }
    profile = Profile.model_validate(payload)
    restored = json.loads(profile.model_dump_json())
    assert restored["nodearch"] == "m3"
    assert restored["mobility"] == {"type": "circuit"}
    assert "archi" not in restored


def test_testbed_manager_profile_round_trip():
    """A profile as serialized by the testbed manager (M3Profile with the
    nodearch discriminator) is parsed and re-emitted with the same keys."""
    import json

    from app.schemas.profile import Profile

    payload = {
        "nodearch": "m3",
        "profilename": "p1",
        "power": "dc",
        "consumption": {
            "current": True,
            "voltage": True,
            "power": True,
            "period": 8244,
            "average": 4,
        },
        "radio": {
            "mode": "sniffer",
            "channels": [11],
            "period": None,
            "num_per_channel": None,
        },
    }
    restored = json.loads(Profile.model_validate(payload).model_dump_json())
    assert set(restored) == set(payload)
    assert restored["nodearch"] == "m3"


def test_profile_accepts_partial_consumption():
    """Java tolerates null consumption parameters; so do we."""
    from app.schemas.profile import Profile

    profile = Profile.model_validate(
        {"profilename": "p1", "consumption": {"current": True}}
    )
    assert profile.consumption.current is True
    assert profile.consumption.period is None


def test_commands_result_summary():
    from app.schemas.result import CommandResult, CommandsResult

    result = CommandsResult(
        [
            CommandResult("m3-1.grenoble.iot-lab.info", 0),
            CommandResult("m3-3.grenoble.iot-lab.info", 1),
            CommandResult("m3-2.grenoble.iot-lab.info", 2),
        ]
    )
    assert result.summary() == "1 ok, 2 failed: m3-2, m3-3"
    assert result.summary(limit=1) == "1 ok, 2 failed: m3-2 (+1 more)"
    assert CommandsResult([]).summary() == "0 ok, 0 failed"
