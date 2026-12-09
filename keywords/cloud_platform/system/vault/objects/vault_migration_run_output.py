import re


class VaultMigrationRunOutput:
    """Parse the result of one run of the Vault to OpenBao migration playbook.

    The playbook output is a sequence of ``TASK [<role> : <task name>]`` headers. When a task
    fails, Ansible prints a ``fatal:`` line right after the header of that task. A task that
    fails and is rescued also prints a ``fatal:`` line, for example the probes that check
    whether a step is already done, so a ``fatal:`` line is only a failure of the run when the
    exit code is not zero. The failing task is then the last fatal one before the playbook's
    failure handling starts; the handling ends by failing a task of its own to make the run
    exit with an error, and that last task is not the cause.
    """

    ROLE_PREFIX = "vault-to-openbao-migration"
    PHASE_ROLES = ("01_pre_migration_check", "02_gather_vault_data", "03_copy_vault_pv", "04_deploy_openbao", "05_post_validation")
    ROLLBACK_ROLE_SUFFIX = "/rollback"
    MUTATING_ROLE_SUFFIXES = ("/03_copy_vault_pv", "/04_deploy_openbao", "/05_post_validation")
    FAILURE_HANDLING_START_TASK = "Record the failing task + result for operators/CI"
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
        self.rollback_mode = ""
        self.rollback_changed_system = False
        self.fatal_tasks: list[tuple[str, str, str]] = []
        self._parse()

    def _parse(self) -> None:
        """Walk the log once and record the roles that ran, the failed task and what the rollback did."""
        current_role = ""
        current_name = ""
        failure_handling_started = False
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
                if self.FAILURE_HANDLING_START_TASK in name:
                    failure_handling_started = True
            elif line.startswith("fatal:") and not failure_handling_started:
                msg_match = re.search(r'"msg": "(.*)"\}\s*$', line)
                self.fatal_tasks.append((current_role, current_name, msg_match.group(1) if msg_match else line))
            elif line.startswith("changed:") and current_role.endswith(self.ROLLBACK_ROLE_SUFFIX):
                self.rollback_changed_system = True
            else:
                mode_match = re.search(r"Rollback dispatched: rollback_mode=(\w+)", line)
                if mode_match:
                    self.rollback_mode = mode_match.group(1)
        if self.exit_code != 0 and self.fatal_tasks:
            self.failed_role, self.failed_task_name, self.failure_message = self.fatal_tasks[-1]

    def get_exit_code(self) -> int:
        """Get the exit code of the playbook run.

        Returns:
            int: The exit code; 0 means the playbook finished successfully.
        """
        return self.exit_code

    def get_failed_role(self) -> str:
        """Get the role that contains the task that ended the run.

        Returns:
            str: The role name, or an empty string if the run succeeded or the task is not in a role.
        """
        return self.failed_role

    def get_failed_task_name(self) -> str:
        """Get the name of the task that ended the run.

        Returns:
            str: The task name, or an empty string if the run succeeded.
        """
        return self.failed_task_name

    def get_failure_message(self) -> str:
        """Get the message of the task that ended the run.

        Returns:
            str: The failure message, or an empty string if the run succeeded.
        """
        return self.failure_message

    def get_roles_run(self) -> list[str]:
        """Get the roles that started running.

        Returns:
            list[str]: The sorted role names.
        """
        return sorted(self.roles_run)

    def get_phases_not_run(self) -> list[str]:
        """Get the migration phases that did not start.

        Returns:
            list[str]: The names of the phase roles that are missing from the run, in phase order; empty when every phase ran.
        """
        return [phase for phase in self.PHASE_ROLES if f"{self.ROLE_PREFIX}/{phase}" not in self.roles_run]

    def get_rollback_mode(self) -> str:
        """Get the rollback mode the playbook dispatched after a failure.

        Returns:
            str: The mode, "auto", "manual" or "off"; an empty string if no rollback was dispatched.
        """
        return self.rollback_mode

    def has_rollback_changed_system(self) -> bool:
        """Check whether the rollback made changes to the system.

        Returns:
            bool: True if any task of the rollback role reported a change; False for the modes that only print a notice.
        """
        return self.rollback_changed_system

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
