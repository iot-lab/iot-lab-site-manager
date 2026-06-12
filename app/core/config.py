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

    # Network interface for iptables OUTPUT rules
    network_interface: str = "eth0"

    # Filesystem paths
    experiments_home_path: str = "/iotlab/experiments"
    tmp_path: str = "tmp"
    users_home_path: str = "/home/"
    firmwares_path: str = "/iotlab/firmwares"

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
