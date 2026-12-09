from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.application.object.system_application_delete_input import SystemApplicationDeleteInput
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_delete_keywords import SystemApplicationDeleteKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.k8s.namespace.kubectl_delete_namespace_keywords import KubectlDeleteNamespaceKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords


class SystemApplicationRemoveWithNamespaceKeywords(BaseKeyword):
    """Keywords to remove an application completely, including the namespace it leaves behind."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.kubectl_namespaces = KubectlGetNamespacesKeywords(ssh_connection)

    def remove_app_and_namespace(self, app_name: str, namespace: str, namespace_timeout: int = 420) -> bool:
        """Remove and delete an application, then delete its namespace and volumes.

        Removing an application leaves its namespace, volume claims and secrets
        behind, so the namespace is deleted explicitly. Safe to call when nothing
        is deployed.

        Args:
            app_name (str): The application name.
            namespace (str): The namespace the application uses.
            namespace_timeout (int): Maximum seconds to wait for the namespace to be deleted.

        Returns:
            bool: True if the namespace no longer exists.
        """
        if SystemApplicationListKeywords(self.ssh_connection).is_app_present(app_name):
            if SystemApplicationApplyKeywords(self.ssh_connection).is_applied_or_failed(app_name):
                remove_input = SystemApplicationRemoveInput()
                remove_input.set_app_name(app_name)
                remove_input.set_force_removal(True)
                SystemApplicationRemoveKeywords(self.ssh_connection).system_application_remove(remove_input)
            delete_input = SystemApplicationDeleteInput()
            delete_input.set_app_name(app_name)
            delete_input.set_force_deletion(True)
            SystemApplicationDeleteKeywords(self.ssh_connection).get_system_application_delete(delete_input)
        if namespace in [existing.get_name() for existing in self.kubectl_namespaces.get_namespaces().get_namespaces()]:
            KubectlDeleteNamespaceKeywords(self.ssh_connection).delete_namespace(namespace, wait=False)
        return self.kubectl_namespaces.wait_for_namespace_deleted(namespace, timeout=namespace_timeout, interval=6)
