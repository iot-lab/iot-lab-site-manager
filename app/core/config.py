# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Server
    api_port: int = 8080
    api_prefix: str = "/eh"
    # Level of the application loggers (uvicorn's stay at INFO)
    log_level: str = "INFO"

    # Threads running the requests that block (the start and stop of the
    # experiments: SSH and gateway calls) at the same time; anyio's default
    # is 40: under a burst of experiments the others waited for a thread
    request_threads: int = 256

    # Site identity
    site: str = "localhost"
    dns_domain: str = "iot-lab.info"

    # OAR REST API
    oar_api_url: str = "http://localhost:8008"

    # SSH settings (firewall + script runner connect to frontend over SSH).
    # Empty: no frontend (local testbed, a single user): no firewall rules
    # and no user scripts
    host_ssh: str = "localhost"
    user_ssh: str = "iotlab"
    ssh_port: int = 2222

    # NFS host for Linux distribution scripts (A8 nodes)
    host_nfs: str = "localhost"

    # Site host power command of the nodes without gateway (gw_type none,
    # forced command of the site manager key, iot-lab-install
    # install_poe_control). Empty: no power control, the start and stop of
    # these nodes fail.
    host_power: str = ""
    power_ssh_user: str = "root"
    power_ssh_port: int = 2222
    # Seconds to wait for a node to answer (ssh) after its power cycle, at
    # the start and at the end of an experiment, within the OAR prologue
    # and epilogue timeout (480s)
    power_boot_timeout: int = 240
    # Seconds without any packet to the node after its power cycle, before
    # waiting for it: packets received while U-Boot hands over to Linux may
    # hang the Jetson boot. Its kernel alone takes about 90s to load (TFTP).
    power_boot_delay: int = 150
    # Per archi values of the two above, "<archi>:<seconds>,...", e.g.
    # "jetson-nano:150,rpi4:10": the archi without its second part
    power_boot_timeouts: str = ""
    power_boot_delays: str = ""

    # Open Linux images of the users: flavour of the root filesystem images
    # booted per archi, "<archi>:<flavour>,...", e.g.
    # "jetson-orin:jetson-orin,a8:debian-armhf" (iot-lab-install
    # configure_site_manager, from open_linux_rootfs_targets). The nodes of
    # the other archis boot their default image. The images are pulled on
    # the site host (host_power, iotlab-site-command: user-image pull).
    user_image_flavours: str = ""

    # Network interface for iptables OUTPUT rules
    network_interface: str = "eth0"

    # Filesystem paths
    experiments_home_path: str = "/iotlab/experiments"
    tmp_path: str = "tmp"
    users_home_path: str = "/home/"
    firmwares_path: str = "/iotlab/firmwares"
    # Numeric gid of the users group (senslab) given to the experiment data
    # directories created in the users' homes. Numeric so that the container
    # needs no LDAP NSS to resolve it (the Java image used libnss-ldap).
    users_gid: int = 2000

    # Script runner paths on the frontend host
    script_tools_path: str = "/opt/script_tools/"
    script_run_path: str = "/var/lib/script_tools/"

    def boot_timeout(self, archi: str) -> int:
        """Boot timeout of the nodes of an archi without gateway"""
        return _per_archi(self.power_boot_timeouts, archi, self.power_boot_timeout)

    def boot_delay(self, archi: str) -> int:
        """Boot delay of the nodes of an archi without gateway"""
        return _per_archi(self.power_boot_delays, archi, self.power_boot_delay)

    def user_image_flavour(self, archi: str) -> str | None:
        """Flavour of the user images of an archi, None if it can't boot one"""
        return _per_archi_str(self.user_image_flavours, archi)

    @property
    def frontend_ssh_name(self) -> str:
        return f"{self.site}.{self.dns_domain}"

    @property
    def ssh_private_key_path(self) -> str:
        return f"/home/{self.user_ssh}/.ssh/id_rsa"


def _per_archi(values: str, archi: str, default: int) -> int:
    """Value of an archi in "<archi>:<int>,...", default if not listed.

    >>> _per_archi("jetson-nano:150, rpi4:10", "rpi4", 150)
    10
    >>> _per_archi("jetson-nano:150", "rpi5", 20)
    20
    """
    for item in values.split(","):
        name, sep, value = item.strip().partition(":")
        if sep and name.strip().lower() == archi.lower():
            return int(value)
    return default


def _per_archi_str(values: str, archi: str) -> str | None:
    """Value of an archi in "<archi>:<value>,...", None if not listed.

    >>> _per_archi_str("jetson-orin:jetson-orin, a8:debian-armhf", "a8")
    'debian-armhf'
    >>> _per_archi_str("a8:debian-armhf", "m3") is None
    True
    """
    for item in values.split(","):
        name, sep, value = item.strip().partition(":")
        if sep and name.strip().lower() == archi.lower() and value.strip():
            return value.strip()
    return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
