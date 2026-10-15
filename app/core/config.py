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

    # Site identity
    site: str = "localhost"
    dns_domain: str = "iot-lab.info"

    # OAR REST API
    oar_api_url: str = "http://localhost:8008"

    # SSH settings (firewall + script runner connect to frontend over SSH)
    host_ssh: str = "localhost"
    user_ssh: str = "iotlab"
    ssh_port: int = 2222

    # NFS host for Linux distribution scripts (A8 nodes)
    host_nfs: str = "localhost"

    # Site host power command of the nodes not behind a gateway (Jetson,
    # forced command of the site manager key, iot-lab-install
    # install_poe_control). Empty: no power control, the start and stop of
    # these nodes fail.
    host_power: str = ""
    power_ssh_user: str = "root"
    power_ssh_port: int = 2222
    # Seconds to wait for a node to answer (ssh) after its power cycle at
    # the end of an experiment, within the OAR epilogue timeout (480s)
    power_boot_timeout: int = 240
    # Seconds without any packet to the node after its power cycle, before
    # waiting for it: packets received while U-Boot hands over to Linux may
    # hang the Jetson boot. The kernel alone takes about 90s to load (TFTP).
    power_boot_delay: int = 150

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

    @property
    def frontend_ssh_name(self) -> str:
        return f"{self.site}.{self.dns_domain}"

    @property
    def ssh_private_key_path(self) -> str:
        return f"/home/{self.user_ssh}/.ssh/id_rsa"


@lru_cache
def get_settings() -> Settings:
    return Settings()
