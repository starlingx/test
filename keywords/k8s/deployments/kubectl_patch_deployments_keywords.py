import json
import shlex
from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword


class KubectlPatchDeploymentsKeywords(K8sBaseKeyword):
    """
    Keywords for patching deployments.
    """

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: Optional[str] = None):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection object.
            kubeconfig_path (Optional[str]): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def spread_replicas_across_hosts(self, deployment_name: str, replicas: int, namespace: Optional[str] = None) -> None:
        """Set the replica count of a deployment and spread the replicas evenly across the hosts.

        The replica count and the spread constraint are set by the same patch, so the scheduler places
        every replica with the constraint already in effect. The number of replicas on two hosts then
        differs by at most one, which makes sure that each host runs at least one replica when there are
        at least two replicas. The deployment is expected to have been created with 0 replicas.

        Args:
            deployment_name (str): The deployment name. The pods are selected by the 'app' label that
                'kubectl create deployment' sets to the deployment name.
            replicas (int): The number of replicas to run.
            namespace (Optional[str]): The namespace. Defaults to the current namespace.
        """
        patch = {
            "spec": {
                "replicas": replicas,
                "template": {
                    "spec": {
                        "topologySpreadConstraints": [
                            {
                                "maxSkew": 1,
                                "topologyKey": "kubernetes.io/hostname",
                                "whenUnsatisfiable": "DoNotSchedule",
                                "labelSelector": {"matchLabels": {"app": deployment_name}},
                            }
                        ]
                    }
                },
            }
        }
        cmd = f"kubectl patch deployment {shlex.quote(deployment_name)} --type=merge -p {shlex.quote(json.dumps(patch))}"
        if namespace:
            cmd = f"{cmd} -n {shlex.quote(namespace)}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
