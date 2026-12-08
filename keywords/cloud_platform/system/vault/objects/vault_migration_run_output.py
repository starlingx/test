import re


class VaultMigrationRunOutput:
    """Parse the result of one run of the Vault to OpenBao migration playbook.

    The playbook output is a sequence of ``TASK [<role> : <task name>]`` headers. When a task
    fails, Ansible prints a ``fatal:`` line right after the header of that task.
    """

    ROLLBACK_ROLE_SUFFIX = "/rollback"
    MUTATING_ROLE_SUFFIXES = ("/03_copy_vault_pv", "/04_deploy_openbao", "/05_post_validation")
    ROLLBACK_ANNOUNCE_TASK = "Announce the failure and the selected rollback_mode"

    def __init__(self, exit_code: int, log_lines: list[str]):
        """Initialize the output parser.

        Args:
            exit_code (int): Exit code of the ansible-playbook command.
            log_lines (list[str]): The lines the playbook wrote to its log.
        """
        self.exit_code = exit_code
        self.log_lines = [line.rstrip() for line in log_lines]
        self.roles_run: set[str] = set()
        self.failed_role = ""
        self.failed_task_name = ""
        self.failure_message = ""
        self.rescue_ran = False
        self._parse()

    def _parse(self) -> None:
        """Walk the log once and record the roles that ran and the first failed task."""
        current_role = ""
        current_name = ""
        for line in self.log_lines:
            task_match = re.match(r"^TASK \[(.*)\] \*+\s*$", line)
            if task_match:
                role, separator, name = task_match.group(1).partition(" : ")
                if not separator:
                    role, name = "", task_match.group(1)
                current_role, current_name = role, name
                if role:
                    self.roles_run.add(role)
                if self.ROLLBACK_ANNOUNCE_TASK in name:
                    self.rescue_ran = True
            elif line.startswith("fatal:") and not self.failed_task_name:
                self.failed_role = current_role
                self.failed_task_name = current_name
                msg_match = re.search(r'"msg": "(.*)"\}\s*$', line)
                self.failure_message = msg_match.group(1) if msg_match else line

    def get_exit_code(self) -> int:
        """Get the exit code of the playbook run.

        Returns:
            int: The exit code; 0 means the playbook finished successfully.
        """
        return self.exit_code

    def get_failed_role(self) -> str:
        """Get the role that contains the first failed task.

        Returns:
            str: The role name, or an empty string if no task failed or the task is not in a role.
        """
        return self.failed_role

    def get_failed_task_name(self) -> str:
        """Get the name of the first failed task.

        Returns:
            str: The task name, or an empty string if no task failed.
        """
        return self.failed_task_name

    def get_failure_message(self) -> str:
        """Get the message of the first failed task.

        Returns:
            str: The failure message, or an empty string if no task failed.
        """
        return self.failure_message

    def get_roles_run(self) -> list[str]:
        """Get the roles that started running.

        Returns:
            list[str]: The sorted role names.
        """
        return sorted(self.roles_run)

    def has_started_mutating_phase(self) -> bool:
        """Check whether any phase that changes the system started.

        The first two phases only read the system. The copy, deploy and validation
        phases are the ones that create OpenBao resources.

        Returns:
            bool: True if the copy, deploy or post-validation role started.
        """
        return any(role.endswith(self.MUTATING_ROLE_SUFFIXES) for role in self.roles_run)

    def was_rollback_dispatched(self) -> bool:
        """Check whether the playbook started its rollback after a failure.

        Returns:
            bool: True if the failure handling announced a rollback or the rollback role ran.
        """
        rollback_role_ran = any(role.endswith(self.ROLLBACK_ROLE_SUFFIX) for role in self.roles_run)
        return self.rescue_ran or rollback_role_ran

    def get_log_lines(self) -> list[str]:
        """Get the lines of the playbook log.

        Returns:
            list[str]: The log lines.
        """
        return self.log_lines
