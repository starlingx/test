"""Unit tests for the SX to DX migration ansible playbook keyword."""

import json
import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.ansible_playbook import ansible_playbook_keywords as keywords_module
from keywords.cloud_platform.ansible_playbook.ansible_playbook_keywords import AnsiblePlaybookKeywords
from keywords.cloud_platform.ansible_playbook.object.ansible_playbook_recap_output import AnsiblePlaybookRecapOutput

NETWORK_OVERRIDES = {
    "external_oam_node_0_address": "10.10.10.13",
    "external_oam_node_1_address": "10.10.10.14",
    "external_oam_addrpool_name": "oam-ipv4",
    "management_node_0_address": "192.168.204.3",
}

SUCCESS_RECAP = [
    "TASK [wrap up] ****",
    "PLAY RECAP *********************************************************",
    "subcloud1                  : ok=120  changed=45   unreachable=0    failed=0    skipped=60   rescued=0    ignored=0",
]
FAILED_RECAP = [
    "PLAY RECAP *********************************************************",
    "subcloud1                  : ok=12   changed=1    unreachable=0    failed=1    skipped=6    rescued=0    ignored=0",
]
UNREACHABLE_RECAP = [
    "PLAY RECAP *********************************************************",
    "subcloud1                  : ok=0    changed=0    unreachable=1    failed=0    skipped=0    rescued=0    ignored=0",
]


class AnsiblePlaybookRecapOutputTest(unittest.TestCase):
    """Parsing of the PLAY RECAP section."""

    def test_successful_recap(self) -> None:
        """A recap without failed or unreachable hosts is successful."""
        recap = AnsiblePlaybookRecapOutput(SUCCESS_RECAP)
        self.assertTrue(recap.has_recap())
        self.assertEqual(recap.get_failed_count(), 0)
        self.assertEqual(recap.get_unreachable_count(), 0)
        self.assertTrue(recap.is_successful())

    def test_failed_and_unreachable_recaps_are_not_successful(self) -> None:
        """Failed or unreachable hosts make the run unsuccessful."""
        self.assertFalse(AnsiblePlaybookRecapOutput(FAILED_RECAP).is_successful())
        self.assertEqual(AnsiblePlaybookRecapOutput(FAILED_RECAP).get_failed_count(), 1)
        self.assertFalse(AnsiblePlaybookRecapOutput(UNREACHABLE_RECAP).is_successful())
        self.assertEqual(AnsiblePlaybookRecapOutput(UNREACHABLE_RECAP).get_unreachable_count(), 1)

    def test_missing_recap_is_not_successful(self) -> None:
        """No output, or output without a recap, is never reported as success."""
        self.assertFalse(AnsiblePlaybookRecapOutput(None).is_successful())
        self.assertFalse(AnsiblePlaybookRecapOutput([]).is_successful())
        self.assertFalse(AnsiblePlaybookRecapOutput(["ok: [subcloud1]"]).is_successful())

    def test_string_output_is_accepted(self) -> None:
        """The recap can be parsed from a single string."""
        self.assertTrue(AnsiblePlaybookRecapOutput("\n".join(SUCCESS_RECAP)).is_successful())


class AnsiblePlaybookMigrateSxToDxTest(unittest.TestCase):
    """Behaviour of ansible_playbook_migrate_sx_to_dx without a live system controller."""

    def _run(self, playbook_output: list, return_codes: list) -> tuple:
        """Run the keyword against mocks.

        Args:
            playbook_output (list): Lines returned by the playbook command.
            return_codes (list): Return codes returned, in order, after ansible-vault and the playbook.

        Returns:
            tuple: The ssh mock, the FileKeywords mock instance, any raised exception (or None) and the validation errors logged.
        """
        ssh = NonCallableMagicMock()
        ssh.send.return_value = playbook_output
        ssh.get_return_code.side_effect = return_codes
        error = None
        with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger") as validation_logger, patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "FileKeywords") as file_keywords_class:
            file_keywords = file_keywords_class.return_value
            file_keywords.write_secret_file.side_effect = ["/tmp/.secret_overrides", "/tmp/.secret_vault"]
            try:
                AnsiblePlaybookKeywords(ssh).ansible_playbook_migrate_sx_to_dx("subcloud1", dict(NETWORK_OVERRIDES), "ssh-pw", "vault-pw", timeout=60)
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        logged_errors = " | ".join(str(call.args[0]) for call in validation_logger.return_value.log_error.call_args_list)
        return ssh, file_keywords, error, logged_errors

    def test_success_builds_expected_commands_and_cleans_up(self) -> None:
        """The vault and playbook commands are built as documented, with no password in a command."""
        ssh, file_keywords, error, logged_errors = self._run(SUCCESS_RECAP, [0, 0])
        self.assertIsNone(error)
        self.assertEqual(logged_errors, "")

        commands = [call.args[0] for call in ssh.send.call_args_list]
        self.assertEqual(commands[0], "ansible-vault encrypt --vault-password-file /tmp/.secret_vault /tmp/.secret_overrides")
        self.assertEqual(
            commands[1],
            "ansible-playbook /usr/share/ansible/stx-ansible/playbooks/migrate_sx_to_dx.yml --vault-password-file /tmp/.secret_vault -e @/tmp/.secret_overrides -i subcloud1, -v",
        )
        self.assertEqual(ssh.send.call_args_list[1].kwargs, {"command_timeout": 60, "reconnect_timeout": 60})
        for command in commands:
            self.assertNotIn("ssh-pw", command)
            self.assertNotIn("vault-pw", command)

        overrides = json.loads(file_keywords.write_secret_file.call_args_list[0].kwargs["secret"])
        self.assertEqual(overrides, {**NETWORK_OVERRIDES, "ansible_ssh_pass": "ssh-pw", "ansible_become_pass": "ssh-pw"})
        self.assertEqual(file_keywords.write_secret_file.call_args_list[1].kwargs["secret"], "vault-pw")
        removed = [call.args[0] for call in file_keywords.remove_secret_file.call_args_list]
        self.assertEqual(sorted(removed), ["/tmp/.secret_overrides", "/tmp/.secret_vault"])

    def test_vault_encrypt_failure_stops_before_the_playbook_and_cleans_up(self) -> None:
        """A failed ansible-vault encrypt must not run the playbook, and the secret files are removed."""
        ssh, file_keywords, error, logged_errors = self._run(SUCCESS_RECAP, [1])
        self.assertIn("ansible-vault encrypt", logged_errors)
        self.assertEqual(ssh.send.call_count, 1)
        self.assertEqual(file_keywords.remove_secret_file.call_count, 2)

    def test_playbook_non_zero_return_code_fails_and_cleans_up(self) -> None:
        """A non-zero playbook exit status fails the keyword and the secret files are removed."""
        ssh, file_keywords, error, logged_errors = self._run(FAILED_RECAP, [0, 2])
        self.assertIn("migrate_sx_to_dx.yml return code", logged_errors)
        self.assertEqual(file_keywords.remove_secret_file.call_count, 2)

    def test_failed_recap_fails_even_with_zero_return_code(self) -> None:
        """A recap with failed tasks fails the keyword, even if the return code read back was 0."""
        ssh, file_keywords, error, logged_errors = self._run(FAILED_RECAP, [0, 0])
        self.assertIn("recap has no failed or unreachable hosts", logged_errors)
        self.assertEqual(file_keywords.remove_secret_file.call_count, 2)

    def test_missing_recap_fails(self) -> None:
        """A run without a PLAY RECAP, such as a timeout, is not treated as success."""
        ssh, file_keywords, error, logged_errors = self._run([], [0, 0])
        self.assertIn("recap has no failed or unreachable hosts", logged_errors)
        self.assertEqual(file_keywords.remove_secret_file.call_count, 2)


if __name__ == "__main__":
    unittest.main()
