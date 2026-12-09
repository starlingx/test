"""Vault to OpenBao migration tests.

Each test deploys the Vault application itself and removes it again, so it does not
depend on any other test and leaves the lab as it found it.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than, validate_list_contains, validate_not_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_remove_with_namespace_keywords import SystemApplicationRemoveWithNamespaceKeywords
from keywords.cloud_platform.system.openbao.openbao_keywords import OpenBaoKeywords
from keywords.cloud_platform.system.vault.objects.vault_migration_seed_object import VaultMigrationSeedObject
from keywords.cloud_platform.system.vault.vault_keywords import VaultKeywords
from keywords.cloud_platform.system.vault.vault_migration_data_keywords import VaultMigrationDataKeywords
from keywords.cloud_platform.system.vault.vault_to_openbao_migration_keywords import VaultToOpenBaoMigrationKeywords


@mark.p1
def test_migration_precheck_aborts_when_vault_has_no_pods(request: FixtureRequest):
    """Test that the migration playbook stops in its precheck when Vault is not running.

    The precheck phase only reads the system. With the Vault servers scaled to zero it must
    fail before anything is created, and it must not start a rollback, because nothing was
    changed.

    Test Steps:
        - confirm neither Vault nor OpenBao is deployed, then deploy Vault and wait until its servers are ready
        - record the migration side effects as a baseline
        - scale the Vault servers to zero
        - run the migration playbook and confirm it fails in the precheck, before any phase that changes the system, and without a rollback
        - confirm the migration side effects are identical to the baseline
        - Teardown: scale the Vault servers back to their original count, then remove Vault and its namespace

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)

    get_logger().log_test_case_step("Confirming neither Vault nor OpenBao is deployed")
    validate_equals(migration.is_app_deployed(VaultKeywords.APP_NAME), False, "The Vault application must not be deployed before the test")
    validate_equals(vault.is_namespace_present(), False, "The Vault namespace must not exist before the test")
    validate_equals(migration.is_app_deployed(OpenBaoKeywords.APP_NAME), False, "The OpenBao application must not be deployed before the test")

    original_replicas = 0

    def teardown():
        get_logger().log_teardown_step("Restoring the Vault servers, then removing Vault and its namespace")
        recovery_ssh = LabConnectionKeywords().get_active_controller_ssh()
        recovery_vault = VaultKeywords(recovery_ssh)
        if original_replicas > 0 and recovery_vault.is_namespace_present() and recovery_vault.get_server_replicas() == 0:
            recovery_vault.scale_servers(original_replicas)
            recovery_vault.wait_for_unseal(timeout=600)
        recovery_vault.remove_app_and_namespace()

    request.addfinalizer(teardown)

    get_logger().log_test_case_step("Deploying Vault and waiting until its servers are ready")
    vault.deploy_app()
    validate_equals(vault.wait_for_unseal(timeout=600), True, "Vault servers must be ready and unsealed after deployment")
    original_replicas = vault.get_server_replicas()
    validate_greater_than(original_replicas, 0, "Vault must run at least one server")

    get_logger().log_test_case_step("Recording the migration side effects as a baseline")
    baseline = migration.get_side_effects()
    validate_greater_than(len(baseline.get_vault_pvcs()), 0, "Vault must have volume claims before the migration")
    validate_equals(baseline.is_openbao_namespace_present(), False, "The OpenBao namespace must not exist before the migration")

    get_logger().log_test_case_step("Scaling the Vault servers to zero")
    vault.scale_servers(0)
    validate_equals_with_retry(vault.get_server_pod_count, 0, "No Vault server pod must remain", timeout=180, polling_sleep_time=5)

    get_logger().log_test_case_step("Running the migration playbook")
    run = migration.run_migration_playbook()
    validate_not_equals(run.get_exit_code(), 0, "The migration playbook must fail while Vault has no servers")
    validate_list_contains("vault-to-openbao-migration/01_pre_migration_check", run.get_roles_run(), "The precheck role must have run")
    validate_equals(run.get_failed_role(), "vault-to-openbao-migration/01_pre_migration_check", "The precheck role must be the one that fails")
    validate_equals(run.has_started_mutating_phase(), False, "No phase that changes the system may start after a precheck failure")
    validate_equals(run.was_rollback_dispatched(), False, "A precheck failure must not start a rollback")

    get_logger().log_test_case_step("Confirming the migration left no side effects")
    after = migration.get_side_effects()
    validate_equals(after.get_migrator_pod_names(), baseline.get_migrator_pod_names(), "No migrator pod may be created")
    validate_equals(after.is_openbao_namespace_present(), baseline.is_openbao_namespace_present(), "The OpenBao namespace must not be created")
    validate_equals(after.get_openbao_pvc_names(), baseline.get_openbao_pvc_names(), "No OpenBao volume claim may be created")
    validate_equals(after.get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")


@mark.p0
def test_migration_carries_vault_data_to_openbao(request: FixtureRequest):
    """Test that a full migration moves the Vault data into a working OpenBao and leaves the Vault volumes in place.

    Known secrets, a policy and a Kubernetes auth role are stored in Vault. After the migration
    OpenBao must hold the same data, run with the expected number of voters, and use the unseal
    key generation created by the migration. The Vault application is removed by default, but its
    volume claims must survive.

    Test Steps:
        - confirm neither Vault nor OpenBao is deployed, then deploy Vault and wait until its servers are ready
        - store known secrets, a policy and a Kubernetes auth role in Vault, read them back, and record the Vault volume claims
        - run the migration playbook and confirm it succeeds and runs every phase
        - confirm the OpenBao application is applied, its servers are ready, the voters match the Vault server count, and the first unseal key generation is immutable
        - confirm OpenBao holds the same mounts, policies, secrets, policy body and Kubernetes auth role as Vault did
        - confirm the Vault application is removed and the Vault volume claims are unchanged
        - Teardown: remove OpenBao and Vault with their namespaces

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    openbao = OpenBaoKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    data = VaultMigrationDataKeywords(ssh_connection)
    seed = VaultMigrationSeedObject()

    get_logger().log_test_case_step("Confirming neither Vault nor OpenBao is deployed")
    validate_equals(migration.is_app_deployed(VaultKeywords.APP_NAME), False, "The Vault application must not be deployed before the test")
    validate_equals(vault.is_namespace_present(), False, "The Vault namespace must not exist before the test")
    validate_equals(migration.is_app_deployed(OpenBaoKeywords.APP_NAME), False, "The OpenBao application must not be deployed before the test")

    def teardown():
        get_logger().log_teardown_step("Removing OpenBao and Vault with their namespaces")
        recovery_ssh = LabConnectionKeywords().get_active_controller_ssh()
        SystemApplicationRemoveWithNamespaceKeywords(recovery_ssh).remove_app_and_namespace(OpenBaoKeywords.APP_NAME, OpenBaoKeywords.NAMESPACE)
        VaultKeywords(recovery_ssh).remove_app_and_namespace()

    request.addfinalizer(teardown)

    get_logger().log_test_case_step("Deploying Vault and waiting until its servers are ready")
    vault.deploy_app()
    validate_equals(vault.wait_for_unseal(timeout=600), True, "Vault servers must be ready and unsealed after deployment")
    vault_replicas = vault.get_server_replicas()
    validate_greater_than(vault_replicas, 0, "Vault must run at least one server")

    get_logger().log_test_case_step("Storing known data in Vault and recording the Vault volume claims")
    data.seed_vault(seed)
    vault_data = data.read_vault_data(seed)
    validate_equals(vault_data.get_secrets(), seed.get_secrets(), "Vault must return the secrets that were stored")
    validate_list_contains(seed.get_policy_name(), vault_data.get_policies(), "Vault must hold the seeded policy")
    baseline = migration.get_side_effects()
    validate_greater_than(len(baseline.get_vault_pvcs()), 0, "Vault must have volume claims before the migration")

    get_logger().log_test_case_step("Running the migration playbook")
    run = migration.run_migration_playbook()
    validate_equals(run.get_failure_message(), "", "The migration playbook must not end in a failed task")
    validate_equals(run.get_exit_code(), 0, "The migration playbook must succeed")
    validate_equals(run.get_phases_not_run(), [], "Every migration phase must have run")
    validate_equals(run.was_rollback_dispatched(), False, "A successful migration must not start a rollback")

    get_logger().log_test_case_step("Confirming OpenBao is applied, ready and holds the unseal key generation created by the migration")
    validate_equals(migration.get_app_status(OpenBaoKeywords.APP_NAME), "applied", "The OpenBao application must be applied")
    validate_equals(openbao.wait_for_unseal(timeout=300), True, "OpenBao servers must be ready and unsealed")
    validate_equals(openbao.get_server_replica_counts(), (vault_replicas, vault_replicas), "OpenBao must run as many ready servers as Vault did")
    validate_equals(len(data.get_openbao_raft_voters()), vault_replicas, "OpenBao must have one raft voter per server")
    validate_equals(openbao.get_current_gen_secret_name(), "openbao-unseal-gen-001", "The migration must create the first unseal key generation")
    validate_equals(openbao.is_gen_secret_immutable("openbao-unseal-gen-001"), True, "The first unseal key generation must be immutable")
    validate_equals(migration.get_side_effects().get_migrator_pod_names(), [], "No migrator pod may remain after the migration")

    get_logger().log_test_case_step("Confirming OpenBao holds the same data as Vault did")
    openbao_data = data.read_openbao_data(seed)
    validate_equals(vault_data.get_differences_from(openbao_data), [], "OpenBao must hold every mount, policy, secret and role that Vault held")

    get_logger().log_test_case_step("Confirming the Vault application is removed and its volume claims are unchanged")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "uploaded", "The migration must remove the Vault application, which leaves it uploaded")
    validate_equals(vault.get_server_pod_count(), 0, "No Vault server pod may remain after the migration")
    validate_equals(migration.get_side_effects().get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
