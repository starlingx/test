"""Unit tests for VaultMigrationRunOutput parser."""

import unittest

from keywords.cloud_platform.system.vault.objects.vault_migration_run_output import VaultMigrationRunOutput

PRECHECK_FAILURE_LOG = ["", "PLAY [Migrate HashiCorp Vault to OpenBao] **************************************", "", "TASK [vault-to-openbao-migration/common : Validate variable choices] ***********", "Tuesday 08 December 2026  21:14:53 +0000 (0:00:00.066)       0:00:00.066 ****** ", "ok: [localhost]", "", "TASK [vault-to-openbao-migration/common : Capture the environment exported by sourcing openrc] ***", "Tuesday 08 December 2026  21:14:53 +0000 (0:00:00.063)       0:00:00.129 ****** ", "changed: [localhost]", "", "TASK [vault-to-openbao-migration/common : Build reusable environment fact] *****", "Tuesday 08 December 2026  21:14:55 +0000 (0:00:01.723)       0:00:01.853 ****** ", "ok: [localhost]", "", "TASK [vault-to-openbao-migration/common : Use explicit system_mode override] ***", "Tuesday 08 December 2026  21:14:55 +0000 (0:00:00.064)       0:00:01.918 ****** ", "skipping: [localhost]", "", "TASK [vault-to-openbao-migration/common : Read system_mode from platform.conf] ***", "Tuesday 08 December 2026  21:14:55 +0000 (0:00:00.010)       0:00:01.928 ****** ", "changed: [localhost]", "", "TASK [vault-to-openbao-migration/common : Set migration_system_mode from platform.conf] ***", "Tuesday 08 December 2026  21:14:55 +0000 (0:00:00.419)       0:00:02.347 ****** ", "ok: [localhost]", "", "TASK [vault-to-openbao-migration/common : Assert system_mode resolved to a concrete value] ***", "Tuesday 08 December 2026  21:14:55 +0000 (0:00:00.061)       0:00:02.409 ****** ", "ok: [localhost]", "", "TASK [vault-to-openbao-migration/01_pre_migration_check : Check that this host is the active controller] ***", "Tuesday 08 December 2026  21:14:55 +0000 (0:00:00.060)       0:00:02.469 ****** ", "changed: [localhost]", "", "TASK [vault-to-openbao-migration/01_pre_migration_check : Assert running on the active controller] ***", "Tuesday 08 December 2026  21:14:58 +0000 (0:00:02.754)       0:00:05.224 ****** ", "ok: [localhost]", "", "TASK [vault-to-openbao-migration/01_pre_migration_check : List Vault server pods] ***", "Tuesday 08 December 2026  21:14:58 +0000 (0:00:00.060)       0:00:05.285 ****** ", "changed: [localhost]", "", "TASK [vault-to-openbao-migration/01_pre_migration_check : Assert at least one Vault pod exists] ***", "Tuesday 08 December 2026  21:14:58 +0000 (0:00:00.482)       0:00:05.767 ****** ", "[ERROR]: Task failed: Action failed: No Vault server pods in namespace 'vault'.", "Origin: /usr/share/ansible/stx-ansible/playbooks/roles/vault-to-openbao-migration/01_pre_migration_check/tasks/vault_health.yml:41:7", "", "39       failed_when: false", "40", '41     - name: "Assert at least one Vault pod exists"', "         ^ column 7", "", 'fatal: [localhost]: FAILED! => {"assertion": "(s1_vault_pods_raw.stdout | default(\'\') | trim) != \'\'", "changed": false, "evaluated_to": false, "msg": "No Vault server pods in namespace \'vault\'."}', "", "PLAY RECAP *********************************************************************", "localhost                  : ok=9    changed=4    unreachable=0    failed=1    skipped=1    rescued=0    ignored=0   ", "", "", "TASKS RECAP ********************************************************************", "Tuesday 08 December 2026  21:14:58 +0000 (0:00:00.061)       0:00:05.828 ****** ", "=============================================================================== ", "vault-to-openbao-migration/01_pre_migration_check : Check that this host is the active controller --- 2.75s", "vault-to-openbao-migration/common : Capture the environment exported by sourcing openrc --- 1.72s", "vault-to-openbao-migration/01_pre_migration_check : List Vault server pods --- 0.48s", "vault-to-openbao-migration/common : Read system_mode from platform.conf --- 0.42s", "vault-to-openbao-migration/common : Build reusable environment fact ----- 0.06s", "vault-to-openbao-migration/common : Validate variable choices ----------- 0.06s", "vault-to-openbao-migration/common : Set migration_system_mode from platform.conf --- 0.06s", "vault-to-openbao-migration/01_pre_migration_check : Assert at least one Vault pod exists --- 0.06s", "vault-to-openbao-migration/01_pre_migration_check : Assert running on the active controller --- 0.06s", "vault-to-openbao-migration/common : Assert system_mode resolved to a concrete value --- 0.06s", "vault-to-openbao-migration/common : Use explicit system_mode override --- 0.01s"]

ROLLBACK_LOG = [
    "TASK [vault-to-openbao-migration/01_pre_migration_check : Assert at least one Vault pod exists] ***",
    "ok: [localhost]",
    "TASK [vault-to-openbao-migration/03_copy_vault_pv : Copy the Vault data] ***",
    'fatal: [localhost]: FAILED! => {"changed": false, "msg": "copy failed"}',
    "TASK [Record the failing task + result for operators/CI] ***",
    "ok: [localhost]",
    "TASK [Announce the failure and the selected rollback_mode] ***",
    "ok: [localhost]",
    "TASK [vault-to-openbao-migration/rollback : Tear down OpenBao] ***",
    "ok: [localhost]",
]


# Condensed from playbook logs of a run that failed in the data copy phase, once per rollback mode.
MANUAL_ROLLBACK_LOG = ["TASK [vault-to-openbao-migration/03_copy_vault_pv : A destination PVC that is not a migration clone is not ours to rebind] ***", 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "PVC data-stx-openbao-0 already exists in openbao but is not annotated vault-migration/sour"}', "TASK [Record the failing task + result for operators/CI] ***********************", "ok: [localhost]", "TASK [Announce the failure and the selected rollback_mode] *********************", "ok: [localhost] => {", "TASK [vault-to-openbao-migration/rollback : rollback \u2014 announce dispatch] ******", "ok: [localhost] => {", '    "msg": "Rollback dispatched: rollback_mode=manual, vault_final_state=removed, check_mode=False."', "TASK [vault-to-openbao-migration/rollback : rollback (manual) \u2014 halt and print operator steps, make no changes] ***", "ok: [localhost] => {", '    "msg": "[ROLLBACK: manual] Halting; no changes made (source Vault data + cluster-key-* secrets intact). Re-run with -e rollback_mode=auto to tear down OpenBao and restore Vault, or see rollback/tasks/auto_teardown.ym', "TASK [vault-to-openbao-migration/rollback : rollback (auto) \u2014 run ordered teardown + Vault restore] ***", "skipping: [localhost]", "TASK [vault-to-openbao-migration/rollback : rollback (off) \u2014 leave state for inspection, no rollback] ***", "skipping: [localhost]", "TASK [Re-raise so the migration run exits non-zero] ****************************", 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "Vault-to-OpenBao migration failed in \'A destination PVC that is not a migration clone is n"}']

OFF_ROLLBACK_LOG = ["TASK [vault-to-openbao-migration/03_copy_vault_pv : A destination PVC that is not a migration clone is not ours to rebind] ***", 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "PVC data-stx-openbao-0 already exists in openbao but is not annotated vault-migration/sour"}', "TASK [Record the failing task + result for operators/CI] ***********************", "ok: [localhost]", "TASK [Announce the failure and the selected rollback_mode] *********************", "ok: [localhost] => {", "TASK [vault-to-openbao-migration/rollback : rollback \u2014 announce dispatch] ******", "ok: [localhost] => {", '    "msg": "Rollback dispatched: rollback_mode=off, vault_final_state=removed, check_mode=False."', "TASK [vault-to-openbao-migration/rollback : rollback (manual) \u2014 halt and print operator steps, make no changes] ***", "skipping: [localhost]", "TASK [vault-to-openbao-migration/rollback : rollback (auto) \u2014 run ordered teardown + Vault restore] ***", "skipping: [localhost]", "TASK [vault-to-openbao-migration/rollback : rollback (off) \u2014 leave state for inspection, no rollback] ***", "ok: [localhost] => {", '    "msg": "[ROLLBACK: off] Leaving the current state for inspection; nothing changed. Choose: -e rollback_mode=auto (teardown + restore), rollback_mode=manual (ordered steps), or resume the migration (idempotent probes ', "TASK [Re-raise so the migration run exits non-zero] ****************************", 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "Vault-to-OpenBao migration failed in \'A destination PVC that is not a migration clone is n"}']

AUTO_ROLLBACK_LOG = ["TASK [vault-to-openbao-migration/03_copy_vault_pv : A destination PVC that is not a migration clone is not ours to rebind] ***", 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "PVC data-stx-openbao-0 already exists in openbao but is not annotated vault-migration/sour"}', "TASK [Record the failing task + result for operators/CI] ***********************", "ok: [localhost]", "TASK [Announce the failure and the selected rollback_mode] *********************", "ok: [localhost] => {", "TASK [vault-to-openbao-migration/rollback : rollback \u2014 announce dispatch] ******", "ok: [localhost] => {", '    "msg": "Rollback dispatched: rollback_mode=auto, vault_final_state=removed, check_mode=False."', "TASK [vault-to-openbao-migration/rollback : rollback (manual) \u2014 halt and print operator steps, make no changes] ***", "skipping: [localhost]", "TASK [vault-to-openbao-migration/rollback : rollback (auto) \u2014 run ordered teardown + Vault restore] ***", "TASK [vault-to-openbao-migration/rollback : rollback/auto \u2014 announce ordered teardown] ***", "ok: [localhost] => {", '    "msg": "[ROLLBACK: auto] teardown + Vault restore (vault_final_state=removed): remove openbao \u2192 remove webhook \u2192 delete ns (and PVCs) \u2192 confirm Vault PVCs \u2192 remove vault (if still applied/suspended) \u2192 apply vault \u2192 v', "TASK [vault-to-openbao-migration/rollback : rollback/auto \u2014 delete the openbao namespace (step 2)] ***", "changed: [localhost]", "TASK [vault-to-openbao-migration/rollback : rollback (off) \u2014 leave state for inspection, no rollback] ***", "skipping: [localhost]", "TASK [Re-raise so the migration run exits non-zero] ****************************", 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "Vault-to-OpenBao migration failed in \'A destination PVC that is not a migration clone is n"}']


class TestVaultMigrationRunOutput(unittest.TestCase):
    """Test cases for VaultMigrationRunOutput parser."""

    def test_precheck_failure_is_attributed_to_the_precheck_role(self):
        """A failure in the precheck role is reported with its role, task and message."""
        output = VaultMigrationRunOutput(2, PRECHECK_FAILURE_LOG)
        assert output.get_exit_code() == 2
        assert output.get_failed_role() == "vault-to-openbao-migration/01_pre_migration_check"
        assert output.get_failed_task_name() == "Assert at least one Vault pod exists"
        assert output.get_failure_message() == "No Vault server pods in namespace 'vault'."

    def test_precheck_failure_ran_only_the_read_only_roles(self):
        """Only the common and precheck roles ran, and no rollback was started."""
        output = VaultMigrationRunOutput(2, PRECHECK_FAILURE_LOG)
        assert output.get_roles_run() == ["vault-to-openbao-migration/01_pre_migration_check", "vault-to-openbao-migration/common"]
        assert output.has_started_mutating_phase() is False
        assert output.was_rollback_dispatched() is False

    def test_failure_after_a_mutating_phase_is_reported_with_its_rollback(self):
        """A failure in the copy phase is a mutating failure and the rollback is detected."""
        output = VaultMigrationRunOutput(2, ROLLBACK_LOG)
        assert output.get_failed_role() == "vault-to-openbao-migration/03_copy_vault_pv"
        assert output.has_started_mutating_phase() is True
        assert output.was_rollback_dispatched() is True

    def test_rescued_probe_on_a_successful_run_is_not_a_failure(self):
        """A task that fails and is rescued prints a fatal line, but a run that exits 0 has no failure."""
        log = [
            "TASK [vault-to-openbao-migration/04_deploy_openbao : Manager: assert the pause is cleared] ***",
            'fatal: [localhost]: FAILED! => {"assertion": "mgr_cm.rc == 0", "changed": false, "msg": "The manager ConfigMap has EARLY_PAUSE=[]; the migration needs it empty."}',
            "TASK [vault-to-openbao-migration/04_deploy_openbao : Manager not settled] ***",
            "ok: [localhost]",
            "TASK [vault-to-openbao-migration/05_post_validation : Guard] ***",
            "ok: [localhost]",
        ]
        output = VaultMigrationRunOutput(0, log)
        assert output.get_failed_task_name() == ""
        assert output.get_failed_role() == ""
        assert output.get_failure_message() == ""
        assert output.has_started_mutating_phase() is True
        assert output.was_rollback_dispatched() is False

    def test_failed_run_reports_the_last_fatal_task(self):
        """When the run fails after a rescued probe, the failure is the last fatal task."""
        log = [
            "TASK [vault-to-openbao-migration/04_deploy_openbao : Manager: assert the pause is cleared] ***",
            'fatal: [localhost]: FAILED! => {"changed": false, "msg": "probe"}',
            "TASK [vault-to-openbao-migration/05_post_validation : Compare] ***",
            'fatal: [localhost]: FAILED! => {"changed": false, "msg": "mismatch"}',
        ]
        output = VaultMigrationRunOutput(2, log)
        assert output.get_failed_role() == "vault-to-openbao-migration/05_post_validation"
        assert output.get_failure_message() == "mismatch"

    def test_phases_not_run(self):
        """The phases that did not start are listed in phase order."""
        output = VaultMigrationRunOutput(2, PRECHECK_FAILURE_LOG)
        assert output.get_phases_not_run() == ["02_gather_vault_data", "03_copy_vault_pv", "04_deploy_openbao", "05_post_validation"]

    def test_successful_run_has_no_failure(self):
        """A run without a fatal line has no failed task."""
        output = VaultMigrationRunOutput(0, ["TASK [vault-to-openbao-migration/common : Validate variable choices] ***", "ok: [localhost]"])
        assert output.get_exit_code() == 0
        assert output.get_failed_task_name() == ""
        assert output.get_failure_message() == ""

    def test_empty_log(self):
        """An empty log gives an empty result."""
        output = VaultMigrationRunOutput(1, [])
        assert output.get_roles_run() == []
        assert output.get_failed_role() == ""

    def test_manual_rollback_prints_notice_and_changes_nothing(self):
        """The manual mode is recognised and its tasks report no change."""
        output = VaultMigrationRunOutput(2, MANUAL_ROLLBACK_LOG)
        assert output.get_failed_role() == "vault-to-openbao-migration/03_copy_vault_pv"
        assert output.get_failure_message().startswith("PVC data-stx-openbao-0 already exists")
        assert output.get_rollback_mode() == "manual"
        assert output.has_rollback_changed_system() is False
        assert output.was_rollback_dispatched() is True

    def test_off_rollback_prints_notice_and_changes_nothing(self):
        """The off mode is recognised and its tasks report no change."""
        output = VaultMigrationRunOutput(2, OFF_ROLLBACK_LOG)
        assert output.get_failed_role() == "vault-to-openbao-migration/03_copy_vault_pv"
        assert output.get_rollback_mode() == "off"
        assert output.has_rollback_changed_system() is False

    def test_auto_rollback_reports_changes_and_the_cause_not_the_reraise(self):
        """The automatic mode changes the system, and the failure is the copy phase task, not the final re-raise task."""
        output = VaultMigrationRunOutput(2, AUTO_ROLLBACK_LOG)
        assert output.get_rollback_mode() == "auto"
        assert output.has_rollback_changed_system() is True
        assert output.get_failed_task_name() == "A destination PVC that is not a migration clone is not ours to rebind"
        assert output.get_failed_role() == "vault-to-openbao-migration/03_copy_vault_pv"

    def test_run_without_a_rollback_has_no_mode(self):
        """A run that did not fail has no rollback mode and no rollback changes."""
        output = VaultMigrationRunOutput(0, ["TASK [vault-to-openbao-migration/common : Validate variable choices] ***", "ok: [localhost]"])
        assert output.get_rollback_mode() == ""
        assert output.has_rollback_changed_system() is False
