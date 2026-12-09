import re

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.openbao.openbao_keywords import OpenBaoKeywords
from keywords.cloud_platform.system.vault.objects.container_environment_object import ContainerEnvironmentObject
from keywords.cloud_platform.system.vault.objects.service_probe_object import ServiceProbeObject
from keywords.cloud_platform.system.vault.vault_keywords import VaultKeywords
from keywords.k8s.get_resource.kubectl_get_resource_keywords import KubectlGetResourceKeywords
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.pods.kubectl_exec_in_pods_keywords import KubectlExecInPodsKeywords


class VaultMigrationEndpointKeywords(BaseKeyword):
    """Keywords to check which service names a client can use after the Vault to OpenBao migration."""

    CLUSTER_DOMAIN = "svc.cluster.local"
    ACTIVE_SERVICE_SUFFIX = "-active"
    OPENBAO_SERVICE = "stx-openbao"
    INJECTOR_DEPLOYMENT = "stx-openbao-agent-injector"
    INJECTOR_ADDRESS_VARIABLE = "AGENT_INJECT_VAULT_ADDR"
    EXTERNAL_NAME_TYPE = "ExternalName"

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the endpoint keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.k8s = K8sBaseKeyword(ssh_connection)
        self.kubectl_exec = KubectlExecInPodsKeywords(ssh_connection)
        self.kubectl_resource = KubectlGetResourceKeywords(ssh_connection)
        self.openbao = OpenBaoKeywords(ssh_connection)

    def get_vault_active_service_fqdn(self) -> str:
        """Get the full name of the Vault active service, the name Vault clients used.

        Returns:
            str: The fully qualified service name.
        """
        return f"{VaultKeywords.SERVER_STATEFULSET}{self.ACTIVE_SERVICE_SUFFIX}.{VaultKeywords.NAMESPACE}.{self.CLUSTER_DOMAIN}"

    def get_openbao_active_service_fqdn(self) -> str:
        """Get the full name of the OpenBao active service, the name clients use after the migration.

        Returns:
            str: The fully qualified service name.
        """
        return f"{self.OPENBAO_SERVICE}{self.ACTIVE_SERVICE_SUFFIX}.{OpenBaoKeywords.NAMESPACE}.{self.CLUSTER_DOMAIN}"

    def get_service_names(self, namespace: str) -> list[str]:
        """Get the names of the services in a namespace.

        Args:
            namespace (str): The namespace.

        Returns:
            list[str]: The sorted service names; empty if the namespace has none or does not exist.
        """
        names = []
        output = self.ssh_connection.send(self.k8s.k8s_config.export(f"kubectl get services -n {namespace} -o name"))
        for line in output if isinstance(output, list) else str(output).splitlines():
            match = re.match(r"^service/(\S+)$", line.strip())
            if match:
                names.append(match.group(1))
        return sorted(names)

    def get_external_name_service_names(self) -> list[str]:
        """Get the services of the whole cluster that are aliases of another name.

        Returns:
            list[str]: Sorted "namespace/name" entries of the services of type ExternalName.
        """
        output = self.ssh_connection.send(self.k8s.k8s_config.export('kubectl get services -A -o jsonpath=\'{range .items[?(@.spec.type=="ExternalName")]}{.metadata.namespace}/{.metadata.name}{"\\n"}{end}\''))
        self.validate_success_return_code(self.ssh_connection)
        return sorted(line.strip() for line in (output if isinstance(output, list) else str(output).splitlines()) if "/" in line)

    def get_service_endpoint_count(self, service_name: str, namespace: str) -> int:
        """Get the number of pod addresses behind a service.

        Args:
            service_name (str): The service name.
            namespace (str): The namespace of the service.

        Returns:
            int: The number of addresses; 0 when the service has no ready pod.
        """
        addresses = self.kubectl_resource.get_resource_field("endpoints", service_name, "{.subsets[*].addresses[*].ip}", namespace=namespace)
        return len(addresses.split())

    def probe_service_from_openbao_pod(self, service_fqdn: str) -> ServiceProbeObject:
        """Resolve a service name and request its health endpoint from inside an OpenBao server pod.

        The server pod has no curl, so name resolution uses getent and the request uses wget. The request
        does not verify the certificate, because it checks whether the name leads to a server, not trust.

        Args:
            service_fqdn (str): The fully qualified service name.

        Returns:
            ServiceProbeObject: Whether the name resolved and whether the health request returned a response.
        """
        pod = self.openbao.get_active_server_pod_name()
        options = f"-n {OpenBaoKeywords.NAMESPACE} -c openbao"
        resolved = self.kubectl_exec.run_pod_exec_cmd(pod, f"sh -c 'getent hosts {service_fqdn} >/dev/null 2>&1 && echo RESOLVED || echo UNRESOLVED'", options=options)
        health = self.kubectl_exec.run_pod_exec_cmd(pod, f"sh -c 'wget -T 6 -qO- --no-check-certificate https://{service_fqdn}:8200/v1/sys/health 2>/dev/null; echo END_OF_HEALTH'", options=options)
        health_text = "".join(health).split("END_OF_HEALTH")[0].strip()
        return ServiceProbeObject("UNRESOLVED" not in "".join(resolved) and "RESOLVED" in "".join(resolved), health_text, bool(health_text))

    def get_openbao_server_certificate_names(self) -> list[str]:
        """Get the DNS names the OpenBao server certificate is valid for.

        Returns:
            list[str]: The DNS subject alternative names of the certificate in the server TLS secret.
        """
        cmd = f"kubectl get secret {OpenBaoKeywords.SERVER_TLS_SECRET} -n {OpenBaoKeywords.NAMESPACE} -o jsonpath='{{.data.tls\\.crt}}' | base64 -d | openssl x509 -noout -ext subjectAltName"
        output = "\n".join(self.ssh_connection.send(self.k8s.k8s_config.export(cmd)))
        self.validate_success_return_code(self.ssh_connection)
        return re.findall(r"DNS:([^\s,]+)", output)

    def get_openbao_injector_address(self) -> str:
        """Get the address of the secret store that the OpenBao agent injector hands to the pods it injects.

        Returns:
            str: The configured address, or an empty string if the injector is not deployed.
        """
        if not self.kubectl_resource.is_resource_present("deployment", self.INJECTOR_DEPLOYMENT, namespace=OpenBaoKeywords.NAMESPACE):
            return ""
        environment = self.kubectl_resource.get_resource_field("deployment", self.INJECTOR_DEPLOYMENT, "{.spec.template.spec.containers[*].env}", namespace=OpenBaoKeywords.NAMESPACE)
        return ContainerEnvironmentObject(environment).get_value(self.INJECTOR_ADDRESS_VARIABLE)
