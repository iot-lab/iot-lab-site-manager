import os

import pytest

from app.core.config import Settings
from app.schemas.experiment import ExperimentSite
from app.services.experiment_dao import ExperimentDao


@pytest.fixture
def tmp_settings(tmp_path):
    return Settings(
        site="grenoble",
        dns_domain="iot-lab.info",
        oar_api_url="http://localhost:8008",
        host_ssh="localhost",
        user_ssh="iotlab",
        host_nfs="localhost",
        experiments_home_path=str(tmp_path / "experiments"),
        users_home_path=str(tmp_path / "users") + "/",
        firmwares_path=str(tmp_path / "firmwares"),
    )


@pytest.fixture
def dao(tmp_settings):
    return ExperimentDao(tmp_settings)


@pytest.fixture
def exp_site():
    return ExperimentSite(
        owner="testuser",
        nodes=["m3-1.grenoble.iot-lab.info"],
        duration=5,
    )


def test_save_and_get_experiment_site(dao, exp_site):
    dao.save_experiment_site(42, exp_site)
    loaded = dao.get_experiment_site(42)
    assert loaded.owner == "testuser"
    assert loaded.duration == 5
    assert "m3-1.grenoble.iot-lab.info" in loaded.nodes


def test_get_experiment_site_missing_raises(dao):
    with pytest.raises(FileNotFoundError):
        dao.get_experiment_site(9999)


def test_delete_experiment_site_files(dao, exp_site):
    dao.save_experiment_site(42, exp_site)
    dao.delete_experiment_site_files(42)
    with pytest.raises(FileNotFoundError):
        dao.get_experiment_site(42)


def test_delete_nonexistent_is_noop(dao):
    # Should not raise
    dao.delete_experiment_site_files(9999)


def test_save_script_file(dao, exp_site):
    dao.save_experiment_site(42, exp_site)
    path = dao.save_script_file(42, "run.sh", b"#!/bin/sh\necho hi")
    assert os.path.isfile(path)
    with open(path, "rb") as f:
        assert f.read() == b"#!/bin/sh\necho hi"


def test_parse_site_associations_valid():

    data = b'{"script": [{"scriptname": "run.sh", "sites": ["grenoble"]}]}'
    result = ExperimentDao.parse_site_associations(data)
    assert result is not None
    assert result.script[0].scriptname == "run.sh"


def test_parse_site_associations_invalid_returns_none():
    result = ExperimentDao.parse_site_associations(b"not json")
    assert result is None


def test_create_user_exp_dir_creates_subdirs(dao, exp_site, tmp_path):
    dao.save_experiment_site(42, exp_site)
    dao.create_user_exp_dir(42, "testuser")
    home = tmp_path / "users" / "testuser"
    # the real directory and its ~/.iot-lab link, as home_users_sync
    assert (home / ".senslab").is_dir() and not (home / ".senslab").is_symlink()
    assert os.readlink(str(home / ".iot-lab")) == ".senslab"
    for sub in ("event", "sniffer", "consumption", "radio", "log"):
        assert (home / ".senslab" / "42" / sub).is_dir()


def test_create_user_exp_dir_creates_last_symlink(dao, exp_site, tmp_path):
    dao.create_user_exp_dir(42, "testuser")
    last = tmp_path / "users" / "testuser" / ".senslab" / "last"
    assert last.is_symlink()
    assert os.readlink(str(last)) == "42"


def test_create_user_exp_dir_updates_last_symlink(dao, exp_site, tmp_path):
    dao.create_user_exp_dir(42, "testuser")
    dao.create_user_exp_dir(99, "testuser")
    last = tmp_path / "users" / "testuser" / ".senslab" / "last"
    assert os.readlink(str(last)) == "99"


def test_get_firmware_reads_file(dao, tmp_path):
    fw_path = tmp_path / "firmwares" / "test.elf"
    fw_path.parent.mkdir(parents=True, exist_ok=True)
    fw_path.write_bytes(b"\x7fELF")
    data = dao.get_firmware(str(fw_path.parent), "test.elf")
    assert data == b"\x7fELF"


def test_create_user_exp_dir_sets_group_and_mode(dao, exp_site, tmp_path, monkeypatch):
    """Directories get mode 770 and the numeric users gid (no NSS needed)."""
    chowns = []
    monkeypatch.setattr(
        os, "chown", lambda path, uid, gid: chowns.append((path, uid, gid))
    )
    dao.create_user_exp_dir(42, "testuser")
    home = tmp_path / "users" / "testuser"
    senslab = home / ".senslab"
    base = senslab / "42"
    # .senslab, the experiment directory and its five subdirectories, so
    # that run_script can write the script log as the user (Java createDir)
    for d in (senslab, base, base / "log"):
        assert d.stat().st_mode & 0o777 == 0o770
    # the experiment directories through the ~/.iot-lab link
    assert (str(senslab), -1, dao._users_gid) in chowns
    for d in ("42", "42/log"):
        assert (str(home / ".iot-lab" / d), -1, dao._users_gid) in chowns
    assert len(chowns) == 7


def test_create_user_exp_dir_survives_chown_failure(
    dao, exp_site, tmp_path, monkeypatch
):
    def _fail(path, uid, gid):
        raise PermissionError("not allowed")

    monkeypatch.setattr(os, "chown", _fail)
    dao.create_user_exp_dir(42, "testuser")
    assert (tmp_path / "users" / "testuser" / ".senslab" / "42" / "log").is_dir()


def test_create_user_exp_dir_keeps_the_cron_link(dao, exp_site, tmp_path):
    """A home set up by home_users_sync: its real directory and link kept"""
    home = tmp_path / "users" / "testuser"
    (home / ".senslab" / "41").mkdir(parents=True)
    (home / ".iot-lab").symlink_to(".senslab")
    dao.create_user_exp_dir(42, "testuser")
    assert (home / ".senslab" / "41").is_dir()
    assert (home / ".senslab" / "42" / "log").is_dir()
    assert os.readlink(str(home / ".iot-lab" / "last")) == "42"


def test_create_user_exp_dir_iot_lab_not_a_link(dao, exp_site, tmp_path, caplog):
    """~/.iot-lab a real directory: used as is, reported"""
    home = tmp_path / "users" / "testuser"
    (home / ".iot-lab").mkdir(parents=True)
    dao.create_user_exp_dir(42, "testuser")
    assert (home / ".iot-lab" / "42" / "log").is_dir()
    assert "is not a link" in caplog.text
