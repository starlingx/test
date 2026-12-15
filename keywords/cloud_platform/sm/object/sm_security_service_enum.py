from enum import Enum


class SMSecurityService(Enum):
    """SM services owned by the security team that move to the systemd plugin, as named in the SM database."""

    KEYSTONE = "keystone"
    OPEN_LDAP = "open-ldap"
    BARBICAN_API = "barbican-api"
    BARBICAN_WORKER = "barbican-worker"
    BARBICAN_KEYSTONE_LISTENER = "barbican-keystone-listener"
    CERT_MON = "cert-mon"
    CERT_ALARM = "cert-alarm"
    IPSEC_CONFIG = "ipsec-config"
    REGISTRY_TOKEN_SERVER = "registry-token-server"
    DOCKER_DISTRIBUTION = "docker-distribution"
    DOCKERDISTRIBUTION_FS = "dockerdistribution-fs"

    @staticmethod
    def get_service_names() -> list[str]:
        """Get the SM names of all the services.

        Returns:
            list[str]: SM service names.
        """
        return [service.value for service in SMSecurityService]
