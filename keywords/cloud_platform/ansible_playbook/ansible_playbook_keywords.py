import json
import shlex
from typing import Dict, List, Optional

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.ansible_playbook.object.ansible_playbook_backup_restore_output import AnsiblePlaybookBackUpRestoreOutput
from keywords.cloud_platform.ansible_playbook.object.ansible_playbook_recap_output import AnsiblePlaybookRecapOutput
from keywords.cloud_platform.ansible_playbook.object.backup_size_estimation_object import BackupSizeEstimationObject
from keywords.cloud_platform.ansible_playbook.object.backup_size_estimation_output import BackupSizeEstimationOutput
from keywords.files.file_keywords import FileKeywords


class AnsiblePlaybookKeywords(BaseKeyword):
    """Provides keyword functions for ansible playbook commands."""

    MIGRATE_SX_TO_DX_PLAYBOOK_PATH = "/usr/share/ansible/stx-ansible/playbooks/migrate_sx_to_dx.yml"

    def __init__(self, ssh_connection: str):
        """Initializes AnsiblePlaybookKeywords with an SSH connection.

        Args:
            ssh_connection (str): SSH connection to the target system.

        """
        self.ssh_connection = ssh_connection

    def ansible_playbook_backup_with_size_estimation(self, backup_dir: str, exclude_dirs: Optional[List[str]] = None, dc_vault_permdir: str = "/opt/dc-vault") -> "BackupSizeEstimationObject":
        """Run the platform backup with ``-vv`` and return the parsed size estimation.

        The playbook is run verbosely so that each ``du`` size-estimation task and
        the free-space pre-check emit structured JSON, which is parsed to verify the
        dc-vault size calculation. The parsed data is taken from the
        playbook stdout captured over the SSH channel; if that is empty it falls back
        to the tail of the ansible log file.

        Args:
            backup_dir (str): Destination backup directory (e.g. "/opt/backups").
            exclude_dirs (Optional[List[str]]): Directories to pass to ``exclude_dirs``. Defaults to None.
            dc_vault_permdir (str): The dc-vault path the playbook measures. Defaults to "/opt/dc-vault".

        Returns:
            BackupSizeEstimationObject: Parsed size-estimation values from the run.
        """
        backup_playbook_path = "/usr/share/ansible/stx-ansible/playbooks/backup.yml"
        admin_password = ConfigurationManager.get_lab_config().get_admin_credentials().get_password()

        exclude_dirs_argument = ""
        if exclude_dirs:
            exclude_dirs_value = ",".join(exclude_dirs)
            exclude_dirs_argument = f'-e {shlex.quote(f"exclude_dirs={exclude_dirs_value}")}'

        command = f'ansible-playbook -vv {backup_playbook_path} -e "ansible_become_pass={admin_password}" -e "admin_password={admin_password}" -e "backup_dir={backup_dir}" {exclude_dirs_argument}'

        cmd_out = self.ssh_connection.send(command, command_timeout=1800, reconnect_timeout=1800)
        self.validate_success_return_code(self.ssh_connection)

        log_lines = cmd_out if cmd_out else []
        estimation = BackupSizeEstimationOutput(log_lines, dc_vault_permdir=dc_vault_permdir).get_backup_size_estimation()

        # Fall back to the ansible log file if the console capture was truncated.
        if not estimation.is_complete():
            get_logger().log_info("Console capture incomplete, reading ansible log for size estimation")
            log_file_lines = self.ssh_connection.send("cat ~/ansible.log")
            estimation = BackupSizeEstimationOutput(log_file_lines, dc_vault_permdir=dc_vault_permdir).get_backup_size_estimation()

        get_logger().log_info(f"Parsed backup size estimation: {estimation}")
        return estimation

    def ansible_playbook_backup(self, backup_dir: str, backup_registry: bool = False, platform_backup_filename_prefix: str = None, exclude_dirs: Optional[List[str]] = None, verbose: bool = False) -> bool:
        """
        Executes the `ansible-playbook` backup command and returns the parsed output.

        Args:
            backup_dir (str): backup playbook path
            backup_registry (bool): backup registry
            platform_backup_filename_prefix (str): prefix for the backup filename
            exclude_dirs (Optional[List[str]]): directories to pass to the playbook's
                ``exclude_dirs`` option (comma-joined). Defaults to None.
            verbose (bool): run the playbook with ``-vv`` so per-task module input
                (du commands) and stdout are captured in the ansible log. Defaults to False.

        Returns:
            bool: Parsed output to verify successful backup
        """
        backup_playbook_path = "/usr/share/ansible/stx-ansible/playbooks/backup.yml"
        backup_registry_argument = ""
        if backup_registry:
            backup_registry_argument = '-e "backup_registry_filesystem=true"'

        prefix_argument = ""
        if platform_backup_filename_prefix:
            prefix_argument = f'-e "platform_backup_filename_prefix={platform_backup_filename_prefix}"'

        exclude_dirs_argument = ""
        if exclude_dirs:
            exclude_dirs_value = ",".join(exclude_dirs)
            exclude_dirs_argument = f'-e {shlex.quote(f"exclude_dirs={exclude_dirs_value}")}'

        verbose_argument = "-vv" if verbose else ""

        admin_password = ConfigurationManager.get_lab_config().get_admin_credentials().get_password()

        command = f'ansible-playbook {verbose_argument} {backup_playbook_path} -e "ansible_become_pass={admin_password}" -e "admin_password={admin_password}" -e "backup_dir={backup_dir}" {backup_registry_argument} {prefix_argument} {exclude_dirs_argument}'

        cmd_out = self.ssh_connection.send(command, command_timeout=3600, reconnect_timeout=3600)
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info("get ansible playbook backup output")
        backup_output = AnsiblePlaybookBackUpRestoreOutput(cmd_out)
        return backup_output.validate_ansible_playbook_backup_restore_result()

    def ansible_playbook_restore(self, backup_dir: str, restore_mode: str = None, restore_registry: bool = False, timeout: int = 2100) -> bool:
        """
        Executes the ansible-playbook restore command

        Args:
            backup_dir (str): Directory where backup file is stored
            restore_mode (str): Restore mode (default: None)
            restore_registry (bool): Whether to restore the registry filesystem
            timeout (int): Seconds to wait for the restore playbook to finish, used for both the
                command and reconnect timeout. Defaults to 2100 (35 min), which suits the fast
                single-controller (simplex) restore. Multi-host restores reinstall nodes and bring
                up networking and Ceph, so those callers should pass a larger value (e.g. 3600).

        Returns:
            bool: True if restore succeeded
        """
        restore_playbook_path = "/usr/share/ansible/stx-ansible/playbooks/restore_platform.yml"
        admin_password = ConfigurationManager.get_lab_config().get_admin_credentials().get_password()
        restore_registry_arg = '-e "restore_registry_filesystem=true"' if restore_registry else ""
        restore_mode_arg = f'-e "restore_mode={restore_mode}" ' if restore_mode else ""

        # Get the latest backup file
        cmd = f"ls {backup_dir}/*_platform_backup_*.tgz | tail -n 1 | xargs basename"
        backup_filename = self.ssh_connection.send(cmd)[0].strip()

        command = f"ansible-playbook {restore_playbook_path} " f'-e "ansible_become_pass={admin_password}" ' f'-e "admin_password={admin_password}" ' f'-e "initial_backup_dir={backup_dir}" ' f'-e "backup_filename={backup_filename}" ' f"{restore_mode_arg}" f"{restore_registry_arg}"

        cmd_out = self.ssh_connection.send(command, command_timeout=timeout, reconnect_timeout=timeout)
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info("get ansible playbook restore output")
        restore_output = AnsiblePlaybookBackUpRestoreOutput(cmd_out)
        return restore_output.validate_ansible_playbook_backup_restore_result()

    def get_latest_platform_backup_tarball(self, backup_dir: str, filename_substring: str = "_platform_backup_") -> str:
        """Return the full path of the most recent backup tarball in a directory.

        Lists the directory one entry per line (``ls -1t``) and matches
        ``*{filename_substring}*.tgz`` in Python. Shell glob expansion is avoided
        because it does not expand reliably through the non-interactive sudo
        exec path, and a plain ``ls`` of a directory can place multiple names on
        one line, breaking substring matching. The System Controller backup
        produces both a platform (``_platform_backup_``) and a dc-vault
        (``_dc_vault_backup_``) tarball; pass ``filename_substring`` to select which.

        Args:
            backup_dir (str): Directory that holds the backup tarballs.
            filename_substring (str): Substring the tarball name must contain.
                Defaults to "_platform_backup_".

        Returns:
            str: Absolute path to the latest matching tarball, or an empty
            string if no matching tarball exists.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive(f"ls -1t {shlex.quote(backup_dir)}")
        for line in output:
            candidate = line.strip()
            if candidate.endswith(".tgz") and filename_substring in candidate:
                return f"{backup_dir}/{candidate}"
        return ""

    def delete_platform_backup_tarball(self, backup_tarball_path: str) -> None:
        """Delete a specific platform backup tarball.

        Args:
            backup_tarball_path (str): Absolute path to the tarball to delete.
        """
        if not backup_tarball_path:
            return
        self.ssh_connection.send_as_sudo_non_interactive(f"rm -f {shlex.quote(backup_tarball_path)}")

    def ansible_playbook_migrate_sx_to_dx(
        self,
        subcloud_name: str,
        network_overrides: Dict[str, str],
        subcloud_ssh_password: str,
        vault_password: str,
        timeout: int = 1800,
    ) -> None:
        """Migrate an AIO-SX subcloud to AIO-DX with the 'migrate_sx_to_dx.yml' playbook.

        Must run on the active controller of the system controller. The overrides file (network
        settings plus the subcloud ssh and sudo password) is written over SFTP, encrypted with
        ansible-vault and removed afterwards, so no password is part of a logged command line.
        The playbook locks controller-0, converts the subcloud to a single-controller AIO-DX and
        unlocks it. The second controller is installed afterwards with
        'dcmanager subcloud deploy config'.

        Args:
            subcloud_name (str): Name of the subcloud, used as the ansible inventory host.
            network_overrides (Dict[str, str]): Non-secret playbook variables, such as
                external_oam_node_0_address, external_oam_addrpool_name, management_node_1_address or
                pxeboot_addrpool_name. The existing floating addresses are kept by the playbook.
            subcloud_ssh_password (str): sysadmin password of the subcloud, used by ansible for ssh and sudo.
            vault_password (str): Password used to encrypt and decrypt the overrides file.
            timeout (int): Seconds to wait for the playbook, including the controller-0 reset. Defaults to 1800.
        """
        overrides = dict(network_overrides)
        overrides["ansible_ssh_pass"] = subcloud_ssh_password
        overrides["ansible_become_pass"] = subcloud_ssh_password
        file_keywords = FileKeywords(self.ssh_connection)
        overrides_file = None
        vault_password_file = None
        try:
            overrides_file = file_keywords.write_secret_file(secret=json.dumps(overrides))
            vault_password_file = file_keywords.write_secret_file(secret=vault_password)

            get_logger().log_info(f"Encrypting the migration overrides for '{subcloud_name}' with ansible-vault")
            self.ssh_connection.send(f"ansible-vault encrypt --vault-password-file {shlex.quote(vault_password_file)} {shlex.quote(overrides_file)}")
            validate_equals(self.ssh_connection.get_return_code(), 0, "ansible-vault encrypt of the migration overrides succeeded")

            get_logger().log_info(f"Running {self.MIGRATE_SX_TO_DX_PLAYBOOK_PATH} for '{subcloud_name}'")
            command = f"ansible-playbook {self.MIGRATE_SX_TO_DX_PLAYBOOK_PATH} --vault-password-file {shlex.quote(vault_password_file)} -e @{shlex.quote(overrides_file)} -i {shlex.quote(subcloud_name + ',')} -v"
            cmd_out = self.ssh_connection.send(command, command_timeout=timeout, reconnect_timeout=timeout)
            validate_equals(self.ssh_connection.get_return_code(), 0, f"{self.MIGRATE_SX_TO_DX_PLAYBOOK_PATH} return code")

            recap = AnsiblePlaybookRecapOutput(cmd_out)
            validate_equals(recap.is_successful(), True, f"{self.MIGRATE_SX_TO_DX_PLAYBOOK_PATH} recap has no failed or unreachable hosts")
        finally:
            for secret_file in (overrides_file, vault_password_file):
                if secret_file:
                    file_keywords.remove_secret_file(secret_file)
