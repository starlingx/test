"""Keywords that capture the cluster objects the removal of the reloader application must leave clean."""

from typing import List

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.applications.reloader.object.reloader_cluster_state_output import (
    CLASS_CLUSTER_ROLE_BINDINGS,
    CLASS_CLUSTER_ROLES,
    CLASS_CRDS,
    CLASS_FLUX_OBJECTS,
    CLASS_NAMESPACE_PODS,
    CLASS_NAMESPACES,
    CLASS_PULL_SECRETS,
    ReloaderClusterStateOutput,
)
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword

NAME_COLUMNS = "NAME:.metadata.name"
NAMESPACED_COLUMNS = "KIND:.kind,NS:.metadata.namespace,NAME:.metadata.name"


class ReloaderClusterStateKeywords(K8sBaseKeyword):
    """Capture the object classes that a leak of the reloader application would show up in."""

    PULL_SECRET_NAME = "default-registry-key"
    # Fully qualified so the names do not collide with other custom resources of the same kind.
    FLUX_RESOURCES = "helmrepositories.source.toolkit.fluxcd.io,helmreleases.helm.toolkit.fluxcd.io"

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        super().__init__(ssh_connection)

    def _read_lines(self, command: str) -> List[str]:
        """Run a command and return its non-empty lines.

        A failing command raises: a failed read must not pass for "no objects", because the caller
        compares captures. A list of a namespace that does not exist succeeds with no lines.

        Args:
            command (str): the command, without the kubeconfig export.

        Returns:
            List[str]: the stripped non-empty output lines.

        Raises:
            KeywordException: if the command fails.
        """
        output = self.ssh_connection.send(self.k8s_config.export(f"{command} 2>/dev/null"))
        if self.ssh_connection.get_return_code() != 0:
            raise KeywordException(f"The cluster read failed, so the capture cannot be trusted: {command}")
        return [line.strip() for line in output if line.strip()]

    def _read_objects(self, resources: str, columns: str, extra_arguments: str = "") -> List[str]:
        """Read the output lines of ``kubectl get`` for resource types.

        Args:
            resources (str): the resource types, comma separated.
            columns (str): the custom columns, either the names only or ``KIND NAMESPACE NAME``.
            extra_arguments (str): further kubectl arguments, such as all namespaces or a field selector.

        Returns:
            List[str]: the output lines.
        """
        return self._read_lines(f"kubectl get {resources} {extra_arguments} -o custom-columns={columns} --no-headers")

    def capture(self) -> ReloaderClusterStateOutput:
        """Capture every object class the removal check compares.

        Returns:
            ReloaderClusterStateOutput: the objects found, per class.
        """
        return ReloaderClusterStateOutput(
            {
                CLASS_NAMESPACES: self._read_objects("namespaces", NAME_COLUMNS),
                CLASS_PULL_SECRETS: self._read_objects("secrets", NAMESPACED_COLUMNS, f"-A --field-selector metadata.name={self.PULL_SECRET_NAME}"),
                CLASS_CLUSTER_ROLES: self._read_objects("clusterroles", NAME_COLUMNS),
                CLASS_CLUSTER_ROLE_BINDINGS: self._read_objects("clusterrolebindings", NAME_COLUMNS),
                CLASS_CRDS: self._read_objects("crds", NAME_COLUMNS),
                CLASS_FLUX_OBJECTS: self._read_objects(self.FLUX_RESOURCES, NAMESPACED_COLUMNS, "-A"),
                CLASS_NAMESPACE_PODS: self._read_objects("pods", NAME_COLUMNS, f"-n {ReloaderClusterStateOutput.NAMESPACE}"),
            }
        )
