import time

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.vault.objects.vault_migration_run_output import VaultMigrationRunOutput
from keywords.cloud_platform.system.vault.objects.vault_migration_side_effects_object import VaultMigrationSideEffectsObject
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pvc.kubectl_get_pvc_keywords import KubectlGetPvcKeywords


class VaultToOpenBaoMigrationKeywords(BaseKeyword):
    """Keywords for the Vault to OpenBao migration playbook and its effects on the cluster."""

    PLAYBOOK_PATH = "/usr/share/ansible/stx-ansible/playbooks/vault_to_openbao_migration.yml"
    VAULT_NAMESPACE = "vault"
    OPENBAO_NAMESPACE = "openbao"
    MIGRATOR_POD_MARKER = "migrat"

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the migration keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.file_keywords = FileKeywords(ssh_connection)
        self.kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
        self.kubectl_pvc = KubectlGetPvcKeywords(ssh_connection)
        self.kubectl_namespaces = KubectlGetNamespacesKeywords(ssh_connection)

    def is_playbook_running(self) -> bool:
        """Check whether a migration playbook run is in progress on the controller.

        Returns:
            bool: True if a vault_to_openbao_migration playbook process exists.
        """
        # The bracket keeps the pattern from matching the shell that runs this pgrep.
        output = "".join(self.ssh_connection.send("pgrep -f '[a]nsible-playbook .*vault_to_openbao_migration' > /dev/null && echo RUNNING || echo IDLE"))
        return "RUNNING" in output

    def get_app_status(self, app_name: str) -> str:
        """Get the status of an application in the application list.

        Args:
            app_name (str): The application name.

        Returns:
            str: The status, for example "applied" or "uploaded", or "absent" if the application is not in the list.
        """
        applications = SystemApplicationListKeywords(self.ssh_connection)
        if not applications.is_app_present(app_name):
            return "absent"
        return applications.get_system_application_list().get_application(app_name).get_status()

    def is_app_deployed(self, app_name: str) -> bool:
        """Check whether an application is deployed, meaning it is in the application list in a status other than uploaded.

        An uploaded application is only a record of the bundle. The platform can re-create that record by itself
        right after the application is deleted, so it must not count as a deployment.

        Args:
            app_name (str): The application name.

        Returns:
            bool: True if the application is in the list and is not merely uploaded.
        """
        return self.get_app_status(app_name) not in ("absent", SystemApplicationStatusEnum.UPLOADED.value)

    def get_side_effects(self) -> VaultMigrationSideEffectsObject:
        """Take a snapshot of what a migration run leaves in the cluster.

        Returns:
            VaultMigrationSideEffectsObject: The migrator pods, the OpenBao namespace and PVCs, and the Vault PVCs.
        """
        pods = self.kubectl_pods.get_pods_all_namespaces().get_pods()
        migrator_pod_names = sorted(pod.get_name() for pod in pods if self.MIGRATOR_POD_MARKER in pod.get_name())
        namespace_names = [namespace.get_name() for namespace in self.kubectl_namespaces.get_namespaces().get_namespaces()]
        openbao_pvc_names = sorted(pvc.get_name() for pvc in self.kubectl_pvc.get_pvc(namespace=self.OPENBAO_NAMESPACE).get_pvcs())
        vault_pvcs = sorted((pvc.get_name(), pvc.get_status(), pvc.get_volume()) for pvc in self.kubectl_pvc.get_pvc(namespace=self.VAULT_NAMESPACE).get_pvcs())
        return VaultMigrationSideEffectsObject(migrator_pod_names, self.OPENBAO_NAMESPACE in namespace_names, openbao_pvc_names, vault_pvcs)

    def run_migration_playbook(self, timeout: int = 1800) -> VaultMigrationRunOutput:
        """Run the migration playbook and return its result without judging it.

        The playbook runs detached on the controller and is polled until it finishes. If
        the SSH session drops, the framework re-sends the last command; a long-running
        playbook command would then be started a second time, so only short, repeatable
        commands are sent while waiting. The exit code is not validated here, so a test
        can check that a run fails.

        Args:
            timeout (int): Maximum seconds to allow the playbook to run.

        Returns:
            VaultMigrationRunOutput: The exit code and parsed playbook log.

        Raises:
            KeywordException: If a migration run is already in progress.
        """
        if self.is_playbook_running():
            raise KeywordException("A Vault to OpenBao migration playbook is already running; refusing to start a second one")
        run_base = f"/tmp/vault_to_openbao_migration_{int(time.time())}"
        run_log = f"{run_base}.log"
        exit_file = f"{run_base}.rc"
        try:
            get_logger().log_info(f"Running the migration playbook, log {run_log}")
            self.ssh_connection.send(f"nohup sh -c 'cd ~ && ansible-playbook {self.PLAYBOOK_PATH} > {run_log} 2>&1; echo $? > {exit_file}' > /dev/null 2>&1 &")
            self.validate_success_return_code(self.ssh_connection)
            validate_equals_with_retry(lambda: self.file_keywords.file_exists(exit_file), True, "The migration playbook must finish", timeout=timeout, polling_sleep_time=5)
            exit_code = int("".join(self.file_keywords.read_file(exit_file)).strip())
            return VaultMigrationRunOutput(exit_code, self.file_keywords.read_file(run_log))
        finally:
            self.ssh_connection.send(f"rm -f {run_log} {exit_file}")
