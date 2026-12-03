# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Open Linux images of the users: pull on the site host, image path of the
nodes for the Linux distribution scripts, default image otherwise."""

from unittest.mock import MagicMock, patch

import pytest

from app.clients.user_image_client import UserImageClient, UserImagePull
from app.core.config import Settings
from app.drivers.m3 import M3Driver
from app.drivers.poe_linux import PoeLinuxNodeDriver
from app.managers.experiment_manager import ExperimentManager
from app.managers.firewall_manager import FirewallManager
from app.managers.linux_distribution_manager import LinuxDistributionManager
from app.managers.script_run_manager import ScriptRunManager
from app.managers.user_image_manager import UserImageManager
from app.schemas.experiment import ExperimentSite, ImageAssociation
from app.schemas.result import CommandResult, CommandsResult
from app.services.driver_registry import DriverRegistry
from app.services.experiment_dao import ExperimentDao
from app.services.experiment_service import ExperimentService

ORIN = "node-custom-8.saclay.iot-lab.info"
NANO = "node-custom-7.saclay.iot-lab.info"
M3 = "m3-1.saclay.iot-lab.info"
IMAGE = "docker.io/jdoe/orin-ros:1.0"
IMAGE_PATH = "/iotlab/user-images/jdoe/42/jetson-orin/0123456789ab"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        site="saclay",
        host_nfs="nfs",
        host_power="192.168.14.223",
        experiments_home_path=str(tmp_path / "experiments"),
        users_home_path=str(tmp_path / "users") + "/",
        user_image_flavours="jetson-orin:jetson-orin, jetson-nano:jetson-nano",
        # no chown of the user logs: the tests are not root
        users_gid=-1,
    )


def _poe(monkeypatch, addr, ip, flavour):
    monkeypatch.setattr("app.drivers.poe_linux.socket.gethostbyname", lambda h: ip)
    driver = PoeLinuxNodeDriver(addr, None)
    driver.user_image_flavour = flavour
    return driver


def _exp_site(*assocs):
    return ExperimentSite(
        owner="jdoe",
        nodes=[ORIN, NANO, M3],
        duration=20,
        imageassociations=list(assocs) or None,
    )


@pytest.fixture
def manager(settings):
    manager = UserImageManager(settings)
    manager._client = MagicMock(spec=UserImageClient)
    return manager


def _user_log(settings, exp_id=42):
    path = f"{settings.users_home_path}jdoe/.senslab/{exp_id}/log/user-image.log"
    with open(path) as log:
        return log.read()


@pytest.fixture
def user_log_dir(settings):
    import os

    os.makedirs(f"{settings.users_home_path}jdoe/.senslab/42/log")
    # ~/.iot-lab, the link of home_users_sync, written through by the manager
    os.symlink(".senslab", f"{settings.users_home_path}jdoe/.iot-lab")


# ---- schema and settings ----


def test_get_image_name():
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=[ORIN]))
    assert site.get_image_name(ORIN) == IMAGE
    assert site.get_image_name(NANO) is None
    assert _exp_site().get_image_name(ORIN) is None


def test_user_image_flavour(settings):
    assert settings.user_image_flavour("jetson-orin") == "jetson-orin"
    assert settings.user_image_flavour("m3") is None


def test_registry_sets_flavour(settings, monkeypatch):
    monkeypatch.setattr("app.drivers.poe_linux.socket.gethostbyname", lambda h: "x")
    registry = DriverRegistry(settings)
    _, driver = registry._build_driver(
        {"network_address": ORIN, "archi": "jetson-orin:ampere", "gw_type": "none"}
    )
    assert driver.user_image_flavour == "jetson-orin"
    _, driver = registry._build_driver(
        {"network_address": NANO, "archi": "rpi5:none", "gw_type": "none"}
    )
    assert driver.user_image_flavour is None


# ---- client ----


def test_client_pull():
    with patch("app.clients.user_image_client.SshClient") as ssh_cls:
        client = UserImageClient("site", "root", "/key", 2222)
        ssh = ssh_cls.return_value
        ssh.exec_ssh_output.return_value = (0, IMAGE_PATH + "\n", "jdoe: pull ...\n")
        result = client.pull("jdoe", 42, "jetson-orin", IMAGE)
        ssh.exec_ssh_output.assert_called_once_with(
            "site", f"user-image pull jdoe 42 jetson-orin {IMAGE}"
        )
        assert result == UserImagePull(0, IMAGE_PATH, "jdoe: pull ...")

        ssh.exec_ssh_output.return_value = (3, "", "image too large: 9 bytes\n")
        result = client.pull("jdoe", 42, "jetson-orin", IMAGE)
        assert result.too_large and result.path is None
        assert result.message == "image too large: 9 bytes"

        ssh.exec_ssh_output.return_value = (0, "", "")
        assert client.pull("jdoe", 42, "jetson-orin", IMAGE).path is None


def test_client_quotes_arguments():
    with patch("app.clients.user_image_client.SshClient") as ssh_cls:
        ssh_cls.return_value.exec_ssh_output.return_value = (1, "", "")
        UserImageClient("site", "root", "/key", 2222).pull(
            "jdoe", 42, "jetson-orin", "a b"
        )
        cmd = ssh_cls.return_value.exec_ssh_output.call_args.args[1]
        assert cmd.endswith("'a b'")


# ---- manager ----


def test_setup_pulls_once_per_flavour(manager, monkeypatch, settings, user_log_dir):
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    orin2 = _poe(monkeypatch, "node-custom-9.saclay.iot-lab.info", "x", "jetson-orin")
    manager._client.pull.return_value = UserImagePull(0, IMAGE_PATH, "")
    nodes = [ORIN, orin2.network_address]
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=nodes))
    paths = manager.setup(42, site, [orin, orin2])
    manager._client.pull.assert_called_once_with("jdoe", 42, "jetson-orin", IMAGE)
    assert paths == {ORIN: IMAGE_PATH, orin2.network_address: IMAGE_PATH}
    assert f"{IMAGE}: pulled in" in _user_log(settings)


@pytest.mark.parametrize(
    "pull, logged",
    [
        (UserImagePull(3, None, "too large: 9 bytes"), "too large, default image"),
        (UserImagePull(1, None, "no label"), "(exit 1), default image: no label"),
    ],
)
def test_setup_default_image(
    manager, monkeypatch, settings, user_log_dir, pull, logged
):
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    manager._client.pull.return_value = pull
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=[ORIN]))
    assert manager.setup(42, site, [orin]) == {}
    assert logged in _user_log(settings)


def test_setup_pull_error(manager, monkeypatch, settings, user_log_dir):
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    manager._client.pull.side_effect = OSError("connection refused")
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=[ORIN]))
    assert manager.setup(42, site, [orin]) == {}
    assert "pull failed (OSError('connection refused')), default image" in _user_log(
        settings
    )


def test_setup_node_without_flavour(manager, monkeypatch, settings, user_log_dir):
    rpi = _poe(monkeypatch, NANO, "10.0.118.7", None)
    monkeypatch.setattr("app.drivers.m3.socket.gethostbyname", lambda h: "x")
    m3 = M3Driver(M3)
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=[NANO, M3]))
    assert manager.setup(42, site, [rpi, m3]) == {}
    manager._client.pull.assert_not_called()
    assert f"{NANO}: can't boot {IMAGE}, default image" in _user_log(settings)


def test_setup_no_site_host(settings, monkeypatch, user_log_dir):
    settings.host_power = ""
    manager = UserImageManager(settings)
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=[ORIN]))
    assert manager.setup(42, site, [orin]) == {}
    assert "no site host" in _user_log(settings)


def test_setup_without_images(manager, monkeypatch):
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    assert manager.setup(42, _exp_site(), [orin]) == {}
    manager._client.pull.assert_not_called()


# ---- Linux distribution and DAO ----


def test_distribution_uses_image_path(settings, monkeypatch):
    with patch("app.managers.linux_distribution_manager.SshClient"):
        linux = LinuxDistributionManager(settings)
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    nano = _poe(monkeypatch, NANO, "10.0.118.7", "jetson-nano")
    dist = linux._collect([orin, nano], "start", {ORIN: IMAGE_PATH})
    script = "/iotlab/images/start_stop_experiment/start.py"
    assert dist[f"{script} {IMAGE_PATH}"] == ["10.0.118.8"]
    assert ["10.0.118.7"] in dist.values()
    assert len(dist) == 2


def test_dao_user_images(settings):
    dao = ExperimentDao(settings)
    assert dao.get_user_images(42) == {}
    dao.save_user_images(42, {ORIN: IMAGE_PATH})
    assert dao.get_user_images(42) == {ORIN: IMAGE_PATH}


# ---- experiment service ----


def _service(settings, site, monkeypatch):
    orin = _poe(monkeypatch, ORIN, "10.0.118.8", "jetson-orin")
    dao = MagicMock(spec=ExperimentDao)
    dao.get_experiment_site.return_value = site
    dao.get_user_images.return_value = {ORIN: IMAGE_PATH}
    registry = MagicMock(spec=DriverRegistry)
    registry.get_drivers_for.return_value = [orin]
    exp_manager = MagicMock(spec=ExperimentManager)
    exp_manager.start_experiment.return_value = CommandsResult([CommandResult(ORIN, 0)])
    exp_manager.stop_experiment.return_value = CommandsResult([CommandResult(ORIN, 0)])
    images = MagicMock(spec=UserImageManager)
    images.setup.return_value = {ORIN: IMAGE_PATH}
    linux = MagicMock(spec=LinuxDistributionManager)
    service = ExperimentService(
        settings=settings,
        experiment_manager=exp_manager,
        firewall_manager=MagicMock(spec=FirewallManager),
        linux_distribution_manager=linux,
        script_run_manager=MagicMock(spec=ScriptRunManager),
        driver_registry=registry,
        experiment_dao=dao,
        user_image_manager=images,
    )
    return service, dao, images, linux, orin


def test_service_start_and_stop(settings, monkeypatch):
    site = _exp_site(ImageAssociation(imagename=IMAGE, nodes=[ORIN]))
    service, dao, images, linux, orin = _service(settings, site, monkeypatch)
    service.start_experiment(42, site.model_dump_json().encode(), {})
    images.setup.assert_called_once()
    dao.save_user_images.assert_called_once_with(42, {ORIN: IMAGE_PATH})
    linux.setup.assert_called_once_with(42, "jdoe", [orin], {ORIN: IMAGE_PATH})

    with (
        patch("app.services.experiment_service.time.sleep"),
        patch("app.drivers.poe_linux.wait_node_up", return_value=True),
    ):
        service.stop_experiment(42)
    linux.teardown.assert_called_once_with(42, "jdoe", [orin], {ORIN: IMAGE_PATH})


def test_service_start_without_images(settings, monkeypatch):
    site = _exp_site()
    service, dao, images, linux, orin = _service(settings, site, monkeypatch)
    service.start_experiment(42, site.model_dump_json().encode(), {})
    images.setup.assert_not_called()
    dao.save_user_images.assert_not_called()
    linux.setup.assert_called_once_with(42, "jdoe", [orin], {})
