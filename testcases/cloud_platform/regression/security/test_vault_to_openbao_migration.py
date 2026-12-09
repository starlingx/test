"""Vault to OpenBao migration tests.

Each test deploys the Vault application itself and removes it again, so it does not
depend on any other test and leaves the lab as it found it.
"""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than, validate_list_contains, validate_not_equals, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_remove_with_namespace_keywords import SystemApplicationRemoveWithNamespaceKeywords
from keywords.cloud_platform.system.openbao.openbao_keywords import OpenBaoKeywords
from keywords.cloud_platform.system.vault.objects.vault_migration_seed_object import VaultMigrationSeedObject
from keywords.cloud_platform.system.vault.objects.vault_migration_side_effects_object import VaultMigrationSideEffectsObject
from keywords.cloud_platform.system.vault.vault_keywords import VaultKeywords
from keywords.cloud_platform.system.vault.vault_migration_data_keywords import VaultMigrationDataKeywords
from keywords.cloud_platform.system.vault.vault_migration_endpoint_keywords import VaultMigrationEndpointKeywords
from keywords.cloud_platform.system.vault.vault_migration_subcloud_keywords import VaultMigrationSubcloudKeywords
from keywords.cloud_platform.system.vault.vault_to_openbao_migration_keywords import VaultToOpenBaoMigrationKeywords
from keywords.k8s.webhook.kubectl_mutating_webhook_keywords import KubectlMutatingWebhookKeywords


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


def setup_vault_with_unmanaged_openbao_claim(ssh_connection: object, create_conflict: bool = True) -> VaultMigrationSideEffectsObject:
    """Deploy Vault with known data, then create the OpenBao data volume claim that makes the migration fail.

    The first migration phase refuses to start while the OpenBao namespace exists, so the migration is run
    from the phase that copies the Vault data. That phase binds a clone of the Vault volume over the OpenBao
    data claim, and stops when a claim of that name exists that it did not create.

    Args:
        ssh_connection (object): SSH connection to the active controller.
        create_conflict (bool): Whether to create the conflicting OpenBao data claim. When False, only Vault is deployed and seeded.

    Returns:
        VaultMigrationSideEffectsObject: The migration side effects recorded before the migration, with the Vault volume claims.
    """
    vault = VaultKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    data = VaultMigrationDataKeywords(ssh_connection)
    seed = VaultMigrationSeedObject()

    get_logger().log_test_case_step("Confirming neither Vault nor OpenBao is deployed")
    validate_equals(migration.is_app_deployed(VaultKeywords.APP_NAME), False, "The Vault application must not be deployed before the test")
    validate_equals(vault.is_namespace_present(), False, "The Vault namespace must not exist before the test")
    validate_equals(migration.is_app_deployed(OpenBaoKeywords.APP_NAME), False, "The OpenBao application must not be deployed before the test")

    get_logger().log_test_case_step("Deploying Vault, storing known data and recording the Vault volume claims")
    vault.deploy_app()
    validate_equals(vault.wait_for_unseal(timeout=600), True, "Vault servers must be ready and unsealed after deployment")
    data.seed_vault(seed)
    validate_equals(data.read_vault_data(seed).get_secrets(), seed.get_secrets(), "Vault must return the secrets that were stored")
    baseline = migration.get_side_effects()
    validate_greater_than(len(baseline.get_vault_pvcs()), 0, "Vault must have volume claims before the migration")

    if create_conflict:
        get_logger().log_test_case_step("Creating an OpenBao data volume claim that the migration did not create")
        migration.create_unmanaged_openbao_data_pvc(migration.get_vault_storage_class())
        validate_equals(migration.get_side_effects().get_openbao_pvc_names(), [VaultToOpenBaoMigrationKeywords.OPENBAO_DATA_PVC], "The conflicting claim must exist before the migration")
    return baseline


def teardown_migration_environment():
    """Remove OpenBao and Vault with their namespaces, whatever state the migration left them in."""
    get_logger().log_teardown_step("Removing OpenBao and Vault with their namespaces")
    recovery_ssh = LabConnectionKeywords().get_active_controller_ssh()
    VaultToOpenBaoMigrationKeywords(recovery_ssh).remove_inventory_directory()
    SystemApplicationRemoveWithNamespaceKeywords(recovery_ssh).remove_app_and_namespace(OpenBaoKeywords.APP_NAME, OpenBaoKeywords.NAMESPACE)
    VaultKeywords(recovery_ssh).remove_app_and_namespace()


@mark.p1
def test_migration_rollback_auto_restores_vault_and_removes_openbao(request: FixtureRequest):
    """Test that a failed migration with automatic rollback removes OpenBao and brings Vault back with its data.

    Test Steps:
        - deploy Vault with known data, record its volume claims, and create an OpenBao data volume claim that the migration did not create
        - run the migration playbook with automatic rollback and confirm it fails in the phase that copies the Vault data
        - confirm the rollback ran and changed the system
        - confirm OpenBao and its namespace are gone, and Vault is applied, ready and unsealed with the same data
        - confirm the Vault volume claims and unseal key secrets are unchanged
        - Teardown: remove OpenBao and Vault with their namespaces

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    data = VaultMigrationDataKeywords(ssh_connection)
    seed = VaultMigrationSeedObject()
    request.addfinalizer(teardown_migration_environment)

    baseline = setup_vault_with_unmanaged_openbao_claim(ssh_connection)
    original_replicas = vault.get_server_replicas()
    unseal_secrets = vault.get_unseal_secret_names()

    get_logger().log_test_case_step("Running the migration playbook with automatic rollback")
    run = migration.run_migration_playbook(rollback_mode="auto", tags=VaultToOpenBaoMigrationKeywords.PHASES_THAT_CHANGE_THE_SYSTEM_TAGS)
    validate_not_equals(run.get_exit_code(), 0, "The migration playbook must fail while a foreign OpenBao data claim exists")
    validate_equals(run.get_failed_role(), "vault-to-openbao-migration/03_copy_vault_pv", "The failure must happen in the phase that copies the Vault data")
    validate_str_contains(run.get_failure_message(), "is not annotated", "The failure must be the refusal to bind over a claim the migration did not create")
    validate_equals(run.get_rollback_mode(), "auto", "The playbook must dispatch the automatic rollback")
    validate_equals(run.has_rollback_changed_system(), True, "The automatic rollback must change the system")

    get_logger().log_test_case_step("Confirming OpenBao is removed and Vault is restored with its data")
    validate_equals(vault.wait_for_unseal(timeout=600), True, "Vault servers must be ready and unsealed after the rollback")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "applied", "The Vault application must be applied again")
    validate_equals(vault.get_ready_server_pod_count(), original_replicas, "Vault must run as many ready servers as before the migration")
    after = migration.get_side_effects()
    validate_equals(after.is_openbao_namespace_present(), False, "The rollback must delete the OpenBao namespace")
    validate_equals(after.get_openbao_pvc_names(), [], "The rollback must remove the OpenBao volume claims")
    validate_equals(migration.is_app_deployed(OpenBaoKeywords.APP_NAME), False, "The OpenBao application must not be deployed after the rollback")
    validate_equals(data.read_vault_data(seed).get_secrets(), seed.get_secrets(), "Vault must return the secrets that were stored before the migration")

    get_logger().log_test_case_step("Confirming the Vault volume claims and unseal key secrets are unchanged")
    validate_equals(after.get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
    validate_equals(vault.get_unseal_secret_names(), unseal_secrets, "The Vault unseal key secrets must be unchanged")


@mark.p1
def test_migration_rollback_manual_halts_and_leaves_state(request: FixtureRequest):
    """Test that a failed migration with manual rollback stops without changing anything further.

    Test Steps:
        - deploy Vault with known data, record its volume claims, and create an OpenBao data volume claim that the migration did not create
        - run the migration playbook with manual rollback and confirm it fails in the phase that copies the Vault data
        - confirm the playbook dispatched the manual mode and the rollback changed nothing
        - confirm Vault is shut down, the OpenBao namespace and claim are left in place, and the Vault volume claims and unseal key secrets are unchanged
        - Teardown: remove OpenBao and Vault with their namespaces

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    request.addfinalizer(teardown_migration_environment)

    baseline = setup_vault_with_unmanaged_openbao_claim(ssh_connection)
    unseal_secrets = vault.get_unseal_secret_names()

    get_logger().log_test_case_step("Running the migration playbook with manual rollback")
    run = migration.run_migration_playbook(rollback_mode="manual", tags=VaultToOpenBaoMigrationKeywords.PHASES_THAT_CHANGE_THE_SYSTEM_TAGS)
    validate_not_equals(run.get_exit_code(), 0, "The migration playbook must fail while a foreign OpenBao data claim exists")
    validate_equals(run.get_failed_role(), "vault-to-openbao-migration/03_copy_vault_pv", "The failure must happen in the phase that copies the Vault data")
    validate_str_contains(run.get_failure_message(), "is not annotated", "The failure must be the refusal to bind over a claim the migration did not create")
    validate_equals(run.get_rollback_mode(), "manual", "The playbook must dispatch the manual rollback")
    validate_equals(run.has_rollback_changed_system(), False, "The manual rollback must only print the recovery steps")

    get_logger().log_test_case_step("Confirming the playbook left the system as the failure found it")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "uploaded", "The Vault application must stay removed")
    validate_equals(vault.get_server_pod_count(), 0, "No Vault server pod may run")
    after = migration.get_side_effects()
    validate_equals(after.is_openbao_namespace_present(), True, "The OpenBao namespace must be left in place")
    validate_equals(after.get_openbao_pvc_names(), [VaultToOpenBaoMigrationKeywords.OPENBAO_DATA_PVC], "The conflicting claim must be left in place")

    get_logger().log_test_case_step("Confirming the Vault volume claims and unseal key secrets are unchanged")
    validate_equals(after.get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
    validate_equals(vault.get_unseal_secret_names(), unseal_secrets, "The Vault unseal key secrets must be unchanged")


@mark.p1
def test_migration_rollback_off_leaves_state_for_inspection(request: FixtureRequest):
    """Test that a failed migration with rollback switched off leaves the partial state for inspection.

    Test Steps:
        - deploy Vault with known data, record its volume claims, and create an OpenBao data volume claim that the migration did not create
        - run the migration playbook with rollback off and confirm it fails in the phase that copies the Vault data
        - confirm the playbook dispatched the off mode and the rollback changed nothing
        - confirm Vault is shut down, the OpenBao namespace and claim are left in place, and the Vault volume claims and unseal key secrets are unchanged
        - Teardown: remove OpenBao and Vault with their namespaces

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    request.addfinalizer(teardown_migration_environment)

    baseline = setup_vault_with_unmanaged_openbao_claim(ssh_connection)
    unseal_secrets = vault.get_unseal_secret_names()

    get_logger().log_test_case_step("Running the migration playbook with rollback off")
    run = migration.run_migration_playbook(rollback_mode="off", tags=VaultToOpenBaoMigrationKeywords.PHASES_THAT_CHANGE_THE_SYSTEM_TAGS)
    validate_not_equals(run.get_exit_code(), 0, "The migration playbook must fail while a foreign OpenBao data claim exists")
    validate_equals(run.get_failed_role(), "vault-to-openbao-migration/03_copy_vault_pv", "The failure must happen in the phase that copies the Vault data")
    validate_str_contains(run.get_failure_message(), "is not annotated", "The failure must be the refusal to bind over a claim the migration did not create")
    validate_equals(run.get_rollback_mode(), "off", "The playbook must dispatch the off mode")
    validate_equals(run.has_rollback_changed_system(), False, "With rollback off the playbook must not change the system after the failure")

    get_logger().log_test_case_step("Confirming the partial state is left for inspection")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "uploaded", "The Vault application must stay removed")
    validate_equals(vault.get_server_pod_count(), 0, "No Vault server pod may run")
    after = migration.get_side_effects()
    validate_equals(after.is_openbao_namespace_present(), True, "The OpenBao namespace must be left in place")
    validate_equals(after.get_openbao_pvc_names(), [VaultToOpenBaoMigrationKeywords.OPENBAO_DATA_PVC], "The conflicting claim must be left in place")

    get_logger().log_test_case_step("Confirming the Vault volume claims and unseal key secrets are unchanged")
    validate_equals(after.get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
    validate_equals(vault.get_unseal_secret_names(), unseal_secrets, "The Vault unseal key secrets must be unchanged")


@mark.p2
def test_migration_can_leave_vault_suspended(request: FixtureRequest):
    """Test that a migration asked to suspend Vault leaves it applied but stopped, with its volumes in place.

    The default is to remove the Vault application. When asked to suspend it, the migration keeps the
    application applied, suspends its HelmReleases and scales every Vault workload to zero, so Vault can
    be resumed or inspected on its original volumes.

    Test Steps:
        - confirm neither Vault nor OpenBao is deployed, then deploy Vault, store known data and record its volume claims
        - run the migration playbook asking for Vault to be suspended and confirm it succeeds and runs every phase
        - confirm OpenBao is applied, ready and holds the same data as Vault did
        - confirm the Vault application is still applied, its HelmReleases are suspended, every Vault workload has no replicas and no Vault pod runs
        - confirm the Vault volume claims and unseal key secrets are unchanged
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
    request.addfinalizer(teardown_migration_environment)

    get_logger().log_test_case_step("Deploying Vault, storing known data and recording the Vault volume claims")
    vault.deploy_app()
    validate_equals(vault.wait_for_unseal(timeout=600), True, "Vault servers must be ready and unsealed after deployment")
    vault_replicas = vault.get_server_replicas()
    validate_greater_than(vault_replicas, 0, "Vault must run at least one server")
    data.seed_vault(seed)
    vault_data = data.read_vault_data(seed)
    validate_equals(vault_data.get_secrets(), seed.get_secrets(), "Vault must return the secrets that were stored")
    baseline = migration.get_side_effects()
    validate_greater_than(len(baseline.get_vault_pvcs()), 0, "Vault must have volume claims before the migration")
    unseal_secrets = vault.get_unseal_secret_names()

    get_logger().log_test_case_step("Running the migration playbook asking for Vault to be suspended")
    run = migration.run_migration_playbook(vault_final_state="suspended")
    validate_equals(run.get_failure_message(), "", "The migration playbook must not end in a failed task")
    validate_equals(run.get_exit_code(), 0, "The migration playbook must succeed")
    validate_equals(run.get_phases_not_run(), [], "Every migration phase must have run")

    get_logger().log_test_case_step("Confirming OpenBao is applied, ready and holds the same data as Vault did")
    validate_equals(migration.get_app_status(OpenBaoKeywords.APP_NAME), "applied", "The OpenBao application must be applied")
    validate_equals(openbao.wait_for_unseal(timeout=300), True, "OpenBao servers must be ready and unsealed")
    validate_equals(openbao.get_server_replica_counts(), (vault_replicas, vault_replicas), "OpenBao must run as many ready servers as Vault did")
    validate_equals(vault_data.get_differences_from(data.read_openbao_data(seed)), [], "OpenBao must hold every mount, policy, secret and role that Vault held")

    get_logger().log_test_case_step("Confirming Vault is left applied but suspended and stopped")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "applied", "The Vault application must stay applied when it is suspended, not removed")
    validate_equals(vault.get_suspended_helm_releases(), list(VaultKeywords.HELM_RELEASES), "The Vault and Vault manager HelmReleases must be suspended")
    validate_equals(sum(vault.get_workload_replicas().values()), 0, "Every Vault workload must be scaled to zero")
    validate_equals(vault.get_server_pod_count(), 0, "No Vault server pod may run")

    get_logger().log_test_case_step("Confirming the Vault volume claims and unseal key secrets are unchanged")
    validate_equals(migration.get_side_effects().get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
    validate_equals(vault.get_unseal_secret_names(), unseal_secrets, "The Vault unseal key secrets must be unchanged")


@mark.p2
def test_migration_moves_clients_to_openbao_service_names(request: FixtureRequest):
    """Test that after the migration clients must use the OpenBao service names, and the injector uses them too.

    The migration leaves no alias for the Vault service names. A client that used the Vault names must be
    reconfigured to the OpenBao names, which answer and are covered by the server certificate. The OpenBao
    agent injector, when it is enabled, must hand out the OpenBao address.

    Test Steps:
        - confirm neither Vault nor OpenBao is deployed, then deploy Vault and store known data
        - run the migration playbook with the OpenBao agent injector enabled and confirm it succeeds
        - confirm the Vault services are gone and no service in the cluster is an alias of another name
        - confirm the Vault active service name no longer resolves from an OpenBao pod
        - confirm the OpenBao active service name resolves, answers as initialized and unsealed, and is covered by the server certificate
        - confirm the OpenBao injector address names the OpenBao service and no Vault name, and only the OpenBao injector webhook exists
        - Teardown: remove OpenBao and Vault with their namespaces and any webhook they left behind

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    data = VaultMigrationDataKeywords(ssh_connection)
    endpoints = VaultMigrationEndpointKeywords(ssh_connection)
    webhooks = KubectlMutatingWebhookKeywords(ssh_connection)
    seed = VaultMigrationSeedObject()

    get_logger().log_test_case_step("Confirming neither Vault nor OpenBao is deployed")
    validate_equals(migration.is_app_deployed(VaultKeywords.APP_NAME), False, "The Vault application must not be deployed before the test")
    validate_equals(vault.is_namespace_present(), False, "The Vault namespace must not exist before the test")
    validate_equals(migration.is_app_deployed(OpenBaoKeywords.APP_NAME), False, "The OpenBao application must not be deployed before the test")
    validate_equals(webhooks.get_mutating_webhooks().get_configuration_names_targeting([VaultKeywords.NAMESPACE, OpenBaoKeywords.NAMESPACE]), [], "No webhook of an earlier Vault or OpenBao may be left behind")

    def teardown():
        get_logger().log_teardown_step("Removing OpenBao and Vault with their namespaces and webhooks")
        teardown_migration_environment()
        recovery_ssh = LabConnectionKeywords().get_active_controller_ssh()
        KubectlMutatingWebhookKeywords(recovery_ssh).delete_webhooks_targeting([VaultKeywords.NAMESPACE, OpenBaoKeywords.NAMESPACE])

    request.addfinalizer(teardown)

    get_logger().log_test_case_step("Deploying Vault and storing known data")
    vault.deploy_app()
    validate_equals(vault.wait_for_unseal(timeout=600), True, "Vault servers must be ready and unsealed after deployment")
    data.seed_vault(seed)
    vault_services = endpoints.get_service_names(VaultKeywords.NAMESPACE)
    validate_greater_than(len(vault_services), 0, "Vault must have services before the migration")

    get_logger().log_test_case_step("Running the migration playbook with the OpenBao agent injector enabled")
    run = migration.run_migration_playbook(enable_openbao_injector=True)
    validate_equals(run.get_failure_message(), "", "The migration playbook must not end in a failed task")
    validate_equals(run.get_exit_code(), 0, "The migration playbook must succeed")

    get_logger().log_test_case_step("Confirming the Vault service names are gone and nothing aliases them")
    validate_equals(endpoints.get_service_names(VaultKeywords.NAMESPACE), [], "The Vault services must be gone after the migration")
    validate_equals(endpoints.get_external_name_service_names(), [], "No service of the cluster may be an alias of another name")
    old_service = endpoints.probe_service_from_openbao_pod(endpoints.get_vault_active_service_fqdn())
    validate_equals(old_service.is_resolved(), False, "The Vault active service name must no longer resolve")
    validate_equals(old_service.has_response(), False, "A client of the Vault active service name must get no response")

    get_logger().log_test_case_step("Confirming the OpenBao service name answers and is covered by the server certificate")
    new_fqdn = endpoints.get_openbao_active_service_fqdn()
    new_service = endpoints.probe_service_from_openbao_pod(new_fqdn)
    validate_equals(new_service.is_resolved(), True, "The OpenBao active service name must resolve")
    validate_equals(new_service.is_unsealed_and_initialized(), True, "The OpenBao active service must answer as initialized and unsealed")
    validate_list_contains(new_fqdn, endpoints.get_openbao_server_certificate_names(), "The OpenBao server certificate must cover the OpenBao active service name")

    get_logger().log_test_case_step("Confirming the OpenBao injector hands out the OpenBao address")
    injector_address = endpoints.get_openbao_injector_address()
    validate_str_contains(injector_address, OpenBaoKeywords.NAMESPACE, "The injector must hand out an address in the OpenBao namespace")
    validate_equals("sva-vault" in injector_address or ".vault." in injector_address, False, "The injector address must not name a Vault service")
    validate_equals(webhooks.get_mutating_webhooks().get_configuration_names_targeting([VaultKeywords.NAMESPACE]), [], "No Vault injector webhook may remain")
    validate_equals(len(webhooks.get_mutating_webhooks().get_configuration_names_targeting([OpenBaoKeywords.NAMESPACE])), 1, "Exactly one OpenBao injector webhook must exist")


@mark.p2
def test_migration_resumes_after_a_failed_run(request: FixtureRequest):
    """Test that running the migration playbook again after a failed run completes the migration.

    A migration that fails in the phase that copies the Vault data leaves Vault stopped and the OpenBao
    namespace in place. Once the cause is removed, the same command must continue where the failed run
    stopped, skip the work that was done, and end as a migration that never failed. Running the whole playbook
    again is not the way to resume: its first phase needs a running Vault, and Vault is already stopped.

    Test Steps:
        - deploy Vault with known data, record its volume claims, and run the read-only phases of the migration
        - create an OpenBao data volume claim that the migration did not create, and run the phases that change the system with rollback off
        - confirm it fails in the phase that copies the Vault data and leaves Vault stopped
        - remove the conflicting claim and run the same command again
        - confirm it succeeds, OpenBao is applied and ready, and holds the same data as Vault did
        - confirm the Vault volume claims are unchanged and no migrator pod remains
        - Teardown: remove OpenBao and Vault with their namespaces and the files the migration gathered

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vault = VaultKeywords(ssh_connection)
    openbao = OpenBaoKeywords(ssh_connection)
    migration = VaultToOpenBaoMigrationKeywords(ssh_connection)
    data = VaultMigrationDataKeywords(ssh_connection)
    seed = VaultMigrationSeedObject()
    request.addfinalizer(teardown_migration_environment)

    baseline = setup_vault_with_unmanaged_openbao_claim(ssh_connection, create_conflict=False)
    vault_replicas = vault.get_server_replicas()
    vault_data = data.read_vault_data(seed)

    get_logger().log_test_case_step("Running the read-only phases of the migration")
    read_only_run = migration.run_migration_playbook(tags=VaultToOpenBaoMigrationKeywords.READ_ONLY_PHASES_TAGS)
    validate_equals(read_only_run.get_exit_code(), 0, "The read-only phases must succeed")
    validate_equals(read_only_run.has_started_mutating_phase(), False, "The read-only phases must not change the system")

    get_logger().log_test_case_step("Creating an OpenBao data volume claim that the migration did not create, and running the migration")
    migration.create_unmanaged_openbao_data_pvc(migration.get_vault_storage_class())
    failed_run = migration.run_migration_playbook(rollback_mode="off", tags=VaultToOpenBaoMigrationKeywords.PHASES_THAT_CHANGE_THE_SYSTEM_TAGS)
    validate_not_equals(failed_run.get_exit_code(), 0, "The migration must fail while a foreign OpenBao data claim exists")
    validate_equals(failed_run.get_failed_role(), "vault-to-openbao-migration/03_copy_vault_pv", "The failure must happen in the phase that copies the Vault data")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "uploaded", "The failed run must leave Vault stopped")

    get_logger().log_test_case_step("Removing the conflicting claim and running the same command again")
    migration.remove_unmanaged_openbao_data_pvc()
    validate_equals(migration.get_side_effects().get_openbao_pvc_names(), [], "The conflicting claim must be gone before the migration is resumed")
    resumed_run = migration.run_migration_playbook(rollback_mode="off", tags=VaultToOpenBaoMigrationKeywords.PHASES_THAT_CHANGE_THE_SYSTEM_TAGS)
    validate_equals(resumed_run.get_failure_message(), "", "The resumed migration must not end in a failed task")
    validate_equals(resumed_run.get_exit_code(), 0, "The resumed migration must succeed")
    validate_equals(resumed_run.get_rollback_mode(), "", "The resumed migration must not start a rollback")

    get_logger().log_test_case_step("Confirming the resumed migration ended as a migration that never failed")
    validate_equals(migration.get_app_status(OpenBaoKeywords.APP_NAME), "applied", "The OpenBao application must be applied")
    validate_equals(openbao.wait_for_unseal(timeout=300), True, "OpenBao servers must be ready and unsealed")
    validate_equals(openbao.get_server_replica_counts(), (vault_replicas, vault_replicas), "OpenBao must run as many ready servers as Vault did")
    validate_equals(len(data.get_openbao_raft_voters()), vault_replicas, "OpenBao must have one raft voter per server")
    validate_equals(openbao.get_current_gen_secret_name(), "openbao-unseal-gen-001", "The migration must create the first unseal key generation")
    validate_equals(vault_data.get_differences_from(data.read_openbao_data(seed)), [], "OpenBao must hold every mount, policy, secret and role that Vault held")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "uploaded", "The Vault application must be removed")
    after = migration.get_side_effects()
    validate_equals(after.get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
    validate_equals(after.get_migrator_pod_names(), [], "No migrator pod may remain after the migration")


@mark.p1
@mark.lab_has_subcloud
def test_migration_on_subcloud_keeps_it_managed_and_online(request: FixtureRequest):
    """Test that the migration works on a subcloud and its system controller keeps the subcloud managed and online.

    The migration runs on the subcloud, which pulls the application images from the registry of the system
    controller, so the images must be there. The subcloud state is read from the system controller while the
    playbook runs, and must stay managed, online, deployed and in sync.

    Test Steps:
        - if the system controller registry lacks the Vault and OpenBao images, apply both applications on the system controller and remove them, then confirm the subcloud is healthy
        - confirm neither Vault nor OpenBao is deployed on the subcloud, then deploy Vault there and store known data
        - run the migration playbook on the subcloud while reading the subcloud state from the system controller
        - confirm the playbook succeeds, OpenBao is applied and ready, and holds the same data as Vault did
        - confirm the Vault application is removed, its volume claims are unchanged and no migrator pod remains
        - confirm the subcloud was managed, online, deployed and in sync every time it was read, and the migration raised no alarm
        - Teardown: remove OpenBao and Vault with their namespaces on the subcloud

    Args:
        request (FixtureRequest): Pytest request fixture for teardown management.
    """
    subcloud_name = ConfigurationManager.get_lab_config().get_subcloud_names()[0]
    system_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    vault = VaultKeywords(subcloud_ssh)
    openbao = OpenBaoKeywords(subcloud_ssh)
    migration = VaultToOpenBaoMigrationKeywords(subcloud_ssh)
    data = VaultMigrationDataKeywords(subcloud_ssh)
    subcloud = VaultMigrationSubcloudKeywords(system_controller_ssh, subcloud_ssh, subcloud_name)
    seed = VaultMigrationSeedObject()

    get_logger().log_test_case_step("Loading the Vault and OpenBao images into the system controller registry when it lacks them, then confirming the subcloud is healthy")
    if subcloud.get_missing_registry_images():
        validate_equals(subcloud.can_preload_registry_images(), True, "Vault or OpenBao is deployed on the system controller, so its registry cannot be filled without disturbing it")
        subcloud.preload_registry_images()
    validate_equals(subcloud.get_missing_registry_images(), [], "The system controller registry must hold the Vault and OpenBao images")
    subcloud.record_subcloud_state()
    validate_equals(subcloud.get_observations().get_unhealthy_states(), [], "The subcloud must be managed, online, deployed and in sync before the migration")

    get_logger().log_test_case_step("Confirming neither Vault nor OpenBao is deployed on the subcloud")
    validate_equals(migration.is_app_deployed(VaultKeywords.APP_NAME), False, "The Vault application must not be deployed before the test")
    validate_equals(vault.is_namespace_present(), False, "The Vault namespace must not exist before the test")
    validate_equals(migration.is_app_deployed(OpenBaoKeywords.APP_NAME), False, "The OpenBao application must not be deployed before the test")
    alarms_before = subcloud.get_alarm_ids()

    def teardown():
        get_logger().log_teardown_step("Removing OpenBao and Vault with their namespaces on the subcloud")
        recovery_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        VaultToOpenBaoMigrationKeywords(recovery_ssh).remove_inventory_directory()
        SystemApplicationRemoveWithNamespaceKeywords(recovery_ssh).remove_app_and_namespace(OpenBaoKeywords.APP_NAME, OpenBaoKeywords.NAMESPACE)
        VaultKeywords(recovery_ssh).remove_app_and_namespace()

    request.addfinalizer(teardown)

    get_logger().log_test_case_step("Deploying Vault on the subcloud and storing known data")
    vault.deploy_app()
    validate_equals(vault.wait_for_unseal(timeout=900), True, "Vault servers must be ready and unsealed after deployment")
    vault_replicas = vault.get_server_replicas()
    validate_greater_than(vault_replicas, 0, "Vault must run at least one server")
    data.seed_vault(seed)
    vault_data = data.read_vault_data(seed)
    validate_equals(vault_data.get_secrets(), seed.get_secrets(), "Vault must return the secrets that were stored")
    baseline = migration.get_side_effects()
    validate_greater_than(len(baseline.get_vault_pvcs()), 0, "Vault must have volume claims before the migration")

    get_logger().log_test_case_step("Running the migration playbook on the subcloud while reading the subcloud state from the system controller")
    run = migration.run_migration_playbook(on_poll=subcloud.record_subcloud_state, poll_interval=30)
    validate_equals(run.get_failure_message(), "", "The migration playbook must not end in a failed task")
    validate_equals(run.get_exit_code(), 0, "The migration playbook must succeed")
    validate_equals(run.get_phases_not_run(), [], "Every migration phase must have run")

    get_logger().log_test_case_step("Confirming OpenBao is applied, ready and holds the same data as Vault did")
    validate_equals(migration.get_app_status(OpenBaoKeywords.APP_NAME), "applied", "The OpenBao application must be applied")
    validate_equals(openbao.wait_for_unseal(timeout=600), True, "OpenBao servers must be ready and unsealed")
    validate_equals(openbao.get_server_replica_counts(), (vault_replicas, vault_replicas), "OpenBao must run as many ready servers as Vault did")
    validate_equals(len(data.get_openbao_raft_voters()), vault_replicas, "OpenBao must have one raft voter per server")
    validate_equals(vault_data.get_differences_from(data.read_openbao_data(seed)), [], "OpenBao must hold every mount, policy, secret and role that Vault held")

    get_logger().log_test_case_step("Confirming Vault is removed and its volume claims are unchanged")
    validate_equals(migration.get_app_status(VaultKeywords.APP_NAME), "uploaded", "The migration must remove the Vault application")
    after = migration.get_side_effects()
    validate_equals(after.get_vault_pvcs(), baseline.get_vault_pvcs(), "The Vault volume claims must be unchanged")
    validate_equals(after.get_migrator_pod_names(), [], "No migrator pod may remain after the migration")

    get_logger().log_test_case_step("Confirming the subcloud stayed managed and online and the migration raised no alarm")
    subcloud.record_subcloud_state()
    validate_greater_than(subcloud.get_observations().get_count(), 2, "The subcloud state must have been read before, during and after the migration")
    validate_equals(subcloud.get_observations().get_unhealthy_states(), [], "The subcloud must have been managed, online, deployed and in sync every time it was read")
    validate_equals(subcloud.get_new_alarm_ids(alarms_before), [], "The migration must not raise an alarm on the subcloud")
