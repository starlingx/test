import time
from typing import Callable, Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.vault.objects.vault_migration_run_output import VaultMigrationRunOutput
from keywords.cloud_platform.system.vault.objects.vault_migration_side_effects_object import VaultMigrationSideEffectsObject
from keywords.files.file_keywords import FileKeywords
from keywords.files.yaml_keywords import YamlKeywords
from keywords.k8s.delete_resource.kubectl_delete_resource_keywords import KubectlDeleteResourceKeywords
from keywords.k8s.files.kubectl_file_apply_keywords import KubectlFileApplyKeywords
from keywords.k8s.namespace.kubectl_create_namespace_keywords import KubectlCreateNamespacesKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pvc.kubectl_get_pvc_keywords import KubectlGetPvcKeywords


class VaultToOpenBaoMigrationKeywords(BaseKeyword):
    """Keywords for the Vault to OpenBao migration playbook and its effects on the cluster."""

    PLAYBOOK_PATH = "/usr/share/ansible/stx-ansible/playbooks/vault_to_openbao_migration.yml"
    VAULT_NAMESPACE = "vault"
    OPENBAO_NAMESPACE = "openbao"
    MIGRATOR_POD_MARKER = "migrat"
    OPENBAO_DATA_PVC = "data-stx-openbao-0"
    UNMANAGED_PVC_TEMPLATE = "resources/cloud_platform/security/vault/unmanaged_openbao_data_pvc.yaml"
    PHASES_THAT_CHANGE_THE_SYSTEM_TAGS = "phase3,phase4,phase5,rollback"
    READ_ONLY_PHASES_TAGS = "phase1,phase2"
    INVENTORY_DIRECTORY = "/home/sysadmin/vault-migration-inventory"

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

    def create_unmanaged_openbao_data_pvc(self, storage_class: str) -> None:
        """Create the OpenBao namespace and a data volume claim that the migration did not create.

        The migration refuses to bind its cloned volume over a claim that is not annotated as one
        of its own clones, so this makes the first phase that changes the system fail on purpose.
        The claim is removed with the OpenBao namespace.

        Args:
            storage_class (str): Storage class of the claim.
        """
        KubectlCreateNamespacesKeywords(self.ssh_connection).create_namespace_if_absent(self.OPENBAO_NAMESPACE)
        remote_file = YamlKeywords(self.ssh_connection).generate_yaml_file_from_template(
            get_stx_resource_path(self.UNMANAGED_PVC_TEMPLATE),
            {"pvc_name": self.OPENBAO_DATA_PVC, "namespace": self.OPENBAO_NAMESPACE, "storage_class": storage_class},
            "unmanaged_openbao_data_pvc.yaml",
            "/tmp",
        )
        try:
            KubectlFileApplyKeywords(self.ssh_connection).apply_resource_from_yaml(remote_file)
        finally:
            self.file_keywords.delete_file(remote_file)

    def remove_unmanaged_openbao_data_pvc(self) -> None:
        """Delete the OpenBao data volume claim that the migration did not create, so a failed migration can be resumed.

        Safe to call when the claim does not exist.
        """
        KubectlDeleteResourceKeywords(self.ssh_connection).delete_resource("pvc", self.OPENBAO_DATA_PVC, namespace=self.OPENBAO_NAMESPACE)

    def remove_inventory_directory(self) -> None:
        """Remove the directory in which the migration keeps the files it gathers about Vault.

        The migration removes it itself when it completes; a run that fails leaves it behind.
        """
        self.file_keywords.delete_directory(self.INVENTORY_DIRECTORY)

    def get_vault_storage_class(self) -> str:
        """Get the storage class of the Vault data volume claims.

        Returns:
            str: The storage class name.

        Raises:
            KeywordException: If the Vault namespace has no volume claim with a storage class.
        """
        storage_class = self.kubectl_pvc.get_storage_class_from_pvcs(self.VAULT_NAMESPACE)
        if not storage_class:
            raise KeywordException("No Vault volume claim with a storage class was found")
        return storage_class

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

    def run_migration_playbook(self, timeout: int = 1800, rollback_mode: str = "", tags: str = "", vault_final_state: str = "", enable_openbao_injector: bool = False, on_poll: Optional[Callable[[], None]] = None, poll_interval: int = 5) -> VaultMigrationRunOutput:
        """Run the migration playbook and return its result without judging it.

        The playbook runs detached on the controller and is polled until it finishes. If
        the SSH session drops, the framework re-sends the last command; a long-running
        playbook command would then be started a second time, so only short, repeatable
        commands are sent while waiting. The exit code is not validated here, so a test
        can check that a run fails.

        Args:
            timeout (int): Maximum seconds to allow the playbook to run.
            rollback_mode (str): What the playbook does after a failure: "auto", "manual" or "off". Empty keeps the playbook default.
            tags (str): Comma separated playbook tags to run, for example "phase3,phase4,phase5,rollback". Empty runs every phase.
            vault_final_state (str): What the migration leaves of Vault: "removed" or "suspended". Empty keeps the playbook default.
            enable_openbao_injector (bool): Whether the migration also enables the OpenBao agent injector; the playbook default is off.
            on_poll (Optional[Callable[[], None]]): Called each time the keyword checks whether the playbook has finished, for example to observe the system while it runs.
            poll_interval (int): Seconds between checks that the playbook has finished.

        Returns:
            VaultMigrationRunOutput: The exit code and parsed playbook log.

        Raises:
            KeywordException: If a migration run is already in progress.
        """
        if self.is_playbook_running():
            raise KeywordException("A Vault to OpenBao migration playbook is already running; refusing to start a second one")
        options = (f" --tags {tags}" if tags else "") + (f" -e rollback_mode={rollback_mode}" if rollback_mode else "") + (f" -e vault_final_state={vault_final_state}" if vault_final_state else "") + (" -e enable_openbao_injector=true" if enable_openbao_injector else "")
        run_base = f"/tmp/vault_to_openbao_migration_{int(time.time())}"
        run_log = f"{run_base}.log"
        exit_file = f"{run_base}.rc"
        try:
            get_logger().log_info(f"Running the migration playbook, log {run_log}")
            self.ssh_connection.send(f"nohup sh -c 'cd ~ && ansible-playbook {self.PLAYBOOK_PATH}{options} > {run_log} 2>&1; echo $? > {exit_file}' > /dev/null 2>&1 &")
            self.validate_success_return_code(self.ssh_connection)

            def has_finished() -> bool:
                if on_poll is not None:
                    on_poll()
                return self.file_keywords.file_exists(exit_file)

            validate_equals_with_retry(has_finished, True, "The migration playbook must finish", timeout=timeout, polling_sleep_time=poll_interval)
            exit_code = int("".join(self.file_keywords.read_file(exit_file)).strip())
            return VaultMigrationRunOutput(exit_code, self.file_keywords.read_file(run_log))
        finally:
            self.ssh_connection.send(f"rm -f {run_log} {exit_file}")
