"""Unit tests for the SX to DX migration helper keywords."""

import unittest
from typing import Callable
from unittest.mock import MagicMock, NonCallableMagicMock, patch

from config.deployment_assets.objects.deployment_assets_config import DeploymentAssetsConfig
from framework.exceptions.keyword_exception import KeywordException
from framework.resources.resource_finder import get_stx_resource_path
from keywords.cloud_platform.dcmanager import subcloud_sx_to_dx_migration_keywords as keywords_module
from keywords.cloud_platform.dcmanager.subcloud_sx_to_dx_migration_files_keywords import SimplexDeploymentFiles
from keywords.cloud_platform.dcmanager.subcloud_sx_to_dx_migration_keywords import SubcloudSxToDxMigrationKeywords
from keywords.cloud_platform.system.host.objects.system_host_output import SystemHostOutput

HOST_LIST_HEADER = [
    "+----+--------------+-------------+----------------+-------------+--------------+\n",
    "| id | hostname     | personality | administrative | operational | availability |\n",
    "+----+--------------+-------------+----------------+-------------+--------------+\n",
]
HOST_LIST_FOOTER = ["+----+--------------+-------------+----------------+-------------+--------------+\n"]


def _host_row(host_id: int, name: str, administrative: str, operational: str, availability: str) -> str:
    """Build one row of 'system host-list'.

    Args:
        host_id (int): Host id.
        name (str): Host name.
        administrative (str): Administrative state.
        operational (str): Operational state.
        availability (str): Availability state.

    Returns:
        str: The table row.
    """
    return f"| {host_id}  | {name:<12} | controller  | {administrative:<14} | {operational:<11} | {availability:<12} |\n"


def _host_list(*rows: str) -> SystemHostOutput:
    """Build a parsed 'system host-list' output.

    Args:
        *rows (str): Table rows.

    Returns:
        SystemHostOutput: The parsed output.
    """
    return SystemHostOutput(HOST_LIST_HEADER + list(rows) + HOST_LIST_FOOTER)


def _load_assets_config() -> DeploymentAssetsConfig:
    """Load the deployment assets used by the migration unit tests.

    Returns:
        DeploymentAssetsConfig: The loaded config.
    """
    return DeploymentAssetsConfig(get_stx_resource_path("unit_tests/config/deployment_assets/sx_to_dx_migration_deployment_assets_config.json5"))


class GetMigrationSubcloudNameTest(unittest.TestCase):
    """Selection of the subcloud configured for the migration."""

    def _get_name(self, lab_subclouds: dict) -> str:
        """Run the selection against the unit test deployment assets.

        Args:
            lab_subclouds (dict): Subclouds declared in the lab config, in order, mapped to a (lab type, controller count) tuple.

        Returns:
            str: The selected subcloud name.
        """

        def get_subcloud(name: str) -> MagicMock:
            """Build the lab config of one subcloud.

            Args:
                name (str): Subcloud name.

            Returns:
                MagicMock: The subcloud lab config.
            """
            lab_type, controller_count = lab_subclouds[name]
            subcloud_config = MagicMock()
            subcloud_config.get_lab_type.return_value = lab_type
            subcloud_config.get_controllers.return_value = [MagicMock() for _ in range(controller_count)]
            return subcloud_config

        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "ConfigurationManager") as configuration_manager:
            configuration_manager.get_lab_config.return_value.get_subcloud_names.return_value = list(lab_subclouds)
            configuration_manager.get_lab_config.return_value.get_subcloud.side_effect = get_subcloud
            configuration_manager.get_deployment_assets_config.return_value = _load_assets_config()
            return SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).get_migration_subcloud_name()

    def test_returns_the_configured_duplex_subcloud(self) -> None:
        """The first Duplex subcloud with two controllers and all the migration keys is returned, skipping incomplete ones."""
        self.assertEqual(self._get_name({"subcloud2": ("Duplex", 2), "subcloud1": ("Duplex", 2), "subcloud3": ("Duplex", 2)}), "subcloud1")

    def test_simplex_subcloud_is_rejected_even_when_fully_configured(self) -> None:
        """A subcloud declared Simplex has no controller-1 hardware recorded, so it is not a candidate."""
        with self.assertRaises(KeywordException) as context:
            self._get_name({"subcloud1": ("Simplex", 1)})
        self.assertIn("subcloud1: declared as Simplex with 1 controller(s) in the lab config, it needs Duplex with 2", str(context.exception))

    def test_duplex_subcloud_with_one_controller_is_rejected(self) -> None:
        """A Duplex subcloud that lists only one controller cannot have its controllers powered off for a restore."""
        with self.assertRaises(KeywordException) as context:
            self._get_name({"subcloud1": ("Duplex", 1)})
        self.assertIn("declared as Duplex with 1 controller(s)", str(context.exception))

    def test_a_later_valid_subcloud_is_used_after_a_simplex_one(self) -> None:
        """A Simplex subcloud is skipped and the next valid Duplex subcloud is returned."""
        self.assertEqual(self._get_name({"subcloud5": ("Simplex", 1), "subcloud1": ("Duplex", 2)}), "subcloud1")

    def test_ignores_configured_subclouds_missing_from_the_lab_config(self) -> None:
        """A subcloud that is fully configured in deployment assets but not in the lab config is not used."""
        with self.assertRaises(KeywordException):
            self._get_name({"subcloud2": ("Duplex", 2), "subcloud3": ("Duplex", 2)})

    def test_error_names_the_missing_settings(self) -> None:
        """The error lists what is missing for each declared subcloud."""
        with self.assertRaises(KeywordException) as context:
            self._get_name({"subcloud2": ("Duplex", 2), "subcloud3": ("Duplex", 2), "subcloud5": ("Duplex", 2), "subcloud9": ("Duplex", 2)})
        message = str(context.exception)
        self.assertIn("subcloud2: missing sx_to_dx_migration_overrides.pxeboot_node_0_address", message)
        self.assertIn("subcloud3: missing sx_to_dx_migration_overrides.external_oam_node_0_address", message)
        self.assertIn("subcloud5: missing", message)
        self.assertIn("subcloud9: no entry in deployment_assets.json5", message)

    def test_error_when_the_lab_has_no_subclouds(self) -> None:
        """A lab without subclouds fails with a clear message."""
        with self.assertRaises(KeywordException) as context:
            self._get_name({})
        self.assertIn("the lab config declares no subclouds", str(context.exception))


class DeploySimplexSubcloudTest(unittest.TestCase):
    """Deploying the AIO-SX subcloud with generated files, including cleanup of an existing one."""

    SIMPLEX_FILES = SimplexDeploymentFiles("/tmp/.secret_b", "/tmp/.secret_d", "/tmp/.secret_i")

    def _deploy(self, already_deployed: bool, files_missing: bool = False, fail_at: str = None) -> tuple:
        """Run deploy_simplex_subcloud against mocks.

        Args:
            already_deployed (bool): Whether the subcloud already exists on the system controller.
            files_missing (bool): Whether the check of the standard files fails.
            fail_at (str): Name of the step that raises, or None.

        Returns:
            tuple: A shared call recorder for the collaborating keyword classes, and the raised exception (or None).
        """
        calls = MagicMock()

        def step(name: str) -> Callable:
            """Build a side effect that records the call and optionally fails.

            Args:
                name (str): Name to record.

            Returns:
                Callable: The side effect.
            """

            def side_effect(*args, **kwargs):
                calls(name, *args, **kwargs)
                if name == fail_at:
                    raise KeywordException(f"{name} failed")

            return side_effect

        error = None
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "DcManagerSubcloudListKeywords") as list_class, patch.object(keywords_module, "DcManagerSubcloudLifecycleKeywords") as lifecycle_class, patch.object(keywords_module, "DcManagerSubcloudAddKeywords") as add_class, patch.object(keywords_module, "DcManagerSubcloudManagerKeywords") as manager_class, patch.object(keywords_module, "SubcloudSxToDxMigrationFilesKeywords") as files_class:
            list_class.return_value.get_dcmanager_subcloud_list.return_value.is_subcloud_in_output.return_value = already_deployed
            lifecycle_class.return_value.delete_subcloud.side_effect = step("delete")
            add_class.return_value.dcmanager_subcloud_add.side_effect = step("add")
            list_class.return_value.validate_subcloud_availability_status.side_effect = step("online")
            manager_class.return_value.get_dcmanager_subcloud_manage.side_effect = step("manage")
            list_class.return_value.validate_subcloud_sync_status.side_effect = step("sync")
            files_class.return_value.create_simplex_deployment_files.side_effect = lambda name: (calls("generate", name), self.SIMPLEX_FILES)[1]
            files_class.return_value.remove_files.side_effect = step("remove_files")
            keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
            with patch.object(keywords, "validate_standard_files_exist", side_effect=step("validate") if not files_missing else (lambda name: (_ for _ in ()).throw(KeywordException("missing")))):
                try:
                    keywords.deploy_simplex_subcloud("subcloud1")
                except KeywordException as exception:
                    error = exception
        return calls, error

    @staticmethod
    def _names(calls: MagicMock) -> list:
        """Get the names of the recorded steps, in order.

        Args:
            calls (MagicMock): The call recorder.

        Returns:
            list: The step names.
        """
        return [call.args[0] for call in calls.call_args_list]

    def test_new_subcloud_is_deployed_without_delete(self) -> None:
        """The standard files are checked and the AIO-SX files generated, then a new subcloud is added, cleaned up, brought online, managed and synced."""
        calls, error = self._deploy(already_deployed=False)
        self.assertIsNone(error)
        self.assertEqual(self._names(calls), ["validate", "generate", "add", "remove_files", "online", "manage", "sync"])
        calls.assert_any_call("manage", "subcloud1", timeout=60)
        calls.assert_any_call("sync", "subcloud1", "in-sync")

    def test_existing_subcloud_is_deleted_after_the_files_are_generated(self) -> None:
        """A subcloud left over from a previous run is deleted only after the files it is redeployed with exist."""
        calls, error = self._deploy(already_deployed=True)
        self.assertIsNone(error)
        self.assertEqual(self._names(calls), ["validate", "generate", "delete", "add", "remove_files", "online", "manage", "sync"])

    def test_generated_files_are_passed_to_the_subcloud_add(self) -> None:
        """The generated AIO-SX files are used for the deployment, instead of the standard AIO-DX ones."""
        calls, _ = self._deploy(already_deployed=False)
        calls.assert_any_call("add", "subcloud1", bootstrap_file="/tmp/.secret_b", deploy_config_file="/tmp/.secret_d", install_file="/tmp/.secret_i")

    def test_generated_files_are_removed_after_the_add(self) -> None:
        """All three generated files are removed."""
        calls, _ = self._deploy(already_deployed=False)
        calls.assert_any_call("remove_files", ["/tmp/.secret_b", "/tmp/.secret_d", "/tmp/.secret_i"])

    def test_generated_files_are_removed_when_the_add_fails(self) -> None:
        """A failed add still removes the files, which hold secrets, and the later steps do not run."""
        calls, error = self._deploy(already_deployed=False, fail_at="add")
        self.assertEqual(str(error), "add failed")
        self.assertEqual(self._names(calls), ["validate", "generate", "add", "remove_files"])

    def test_generated_files_are_removed_when_the_delete_fails(self) -> None:
        """A failed delete stops before the add and removes the files."""
        calls, error = self._deploy(already_deployed=True, fail_at="delete")
        self.assertEqual(str(error), "delete failed")
        self.assertEqual(self._names(calls), ["validate", "generate", "delete", "remove_files"])

    def test_missing_standard_files_stop_the_run_before_any_change(self) -> None:
        """With a missing standard file nothing is generated, deleted or added."""
        calls, error = self._deploy(already_deployed=True, files_missing=True)
        self.assertIsNotNone(error)
        self.assertEqual(self._names(calls), [])


class ValidationHelpersTest(unittest.TestCase):
    """System mode and controller state validation."""

    def test_system_mode_matches(self) -> None:
        """The expected system mode passes."""
        with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch.object(keywords_module, "SystemShowKeywords") as show_class:
            show_class.return_value.system_show.return_value.get_system_show_object.return_value.get_system_mode.return_value = "duplex"
            SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).validate_system_mode(NonCallableMagicMock(), "duplex")

    def test_system_mode_mismatch_fails(self) -> None:
        """A subcloud still in simplex mode fails the duplex check."""
        with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch.object(keywords_module, "SystemShowKeywords") as show_class:
            show_class.return_value.system_show.return_value.get_system_show_object.return_value.get_system_mode.return_value = "simplex"
            with self.assertRaises(Exception):
                SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).validate_system_mode(NonCallableMagicMock(), "duplex")

    def _not_operational(self, host_list: SystemHostOutput) -> list:
        """Get the controllers reported as not operational for a given host list.

        Args:
            host_list (SystemHostOutput): Parsed 'system host-list' output.

        Returns:
            list: The controllers that are not operational.
        """
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "SystemHostListKeywords") as host_list_class:
            host_list_class.return_value.get_system_host_list.return_value = host_list
            return SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).get_controllers_not_operational(NonCallableMagicMock())

    def test_both_controllers_operational(self) -> None:
        """Both controllers unlocked/enabled/available reports nothing."""
        host_list = _host_list(_host_row(1, "controller-0", "unlocked", "enabled", "available"), _host_row(2, "controller-1", "unlocked", "enabled", "available"))
        self.assertEqual(self._not_operational(host_list), [])

    def test_reports_controller_in_other_state(self) -> None:
        """A controller that is not yet available is reported with its state."""
        host_list = _host_list(_host_row(1, "controller-0", "unlocked", "enabled", "available"), _host_row(2, "controller-1", "locked", "disabled", "online"))
        self.assertEqual(self._not_operational(host_list), ["controller-1 (locked/disabled/online)"])

    def test_reports_absent_controller(self) -> None:
        """A migrated subcloud without controller-1 in the host list reports it as absent."""
        host_list = _host_list(_host_row(1, "controller-0", "unlocked", "enabled", "available"))
        self.assertEqual(self._not_operational(host_list), ["controller-1 (absent)"])

    def test_validate_controllers_operational_retries_until_both_are_ready(self) -> None:
        """The wait keeps polling while a controller is still coming up, then passes."""
        keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
        states = [["controller-1 (locked/disabled/offline)"], ["controller-1 (unlocked/disabled/intest)"], []]
        with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch("framework.validation.validation.sleep"), patch.object(keywords, "get_controllers_not_operational", side_effect=states) as get_states:
            keywords.validate_controllers_operational(NonCallableMagicMock(), timeout=600, polling_sleep_time=1)
        self.assertEqual(get_states.call_count, 3)


class MigrateToDuplexTest(unittest.TestCase):
    """Order and failure behaviour of migrate_to_duplex without a live system."""

    def _migrate(self, configured_backends: tuple = (), fail_at: str = None, floating_monitor_size: int = 20, fail_on_call: int = 1) -> tuple:
        """Run migrate_to_duplex against mocks that record every call in order.

        Args:
            configured_backends (tuple): Storage backends configured on the subcloud, such as "ceph" or "ceph-rook".
            fail_at (str): Name of the recorded call that raises, or None for a successful run.
            floating_monitor_size (int): The configured Rook-Ceph floating monitor size in GiB, or None when it is not configured.
            fail_on_call (int): Which call of the failing name raises, counting from 1.

        Returns:
            tuple: The ordered list of recorded call names, the raised exception (or None) and the recorded call arguments by name.
        """
        calls = []
        arguments = {}

        def record(name: str) -> Callable:
            """Build a mock side effect that records the call and optionally fails.

            Args:
                name (str): Name to record.

            Returns:
                Callable: The side effect.
            """

            def side_effect(*args, **kwargs):
                calls.append(name)
                arguments[name] = (args, kwargs)
                if name == fail_at and calls.count(name) == fail_on_call:
                    raise Exception(f"{name} failed")

            return side_effect

        assets = MagicMock()
        assets.get_sx_to_dx_migration_overrides.return_value = {"external_oam_node_0_address": "10.0.0.3"}
        assets.get_rook_ceph_floating_monitor_size.return_value = floating_monitor_size
        configuration_manager = MagicMock()
        configuration_manager.get_deployment_assets_config.return_value.get_subcloud_deployment_assets.return_value = assets
        configuration_manager.get_lab_config.return_value.get_subcloud.return_value.get_admin_credentials.return_value.get_password.return_value = "pw"

        keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
        error = None
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "ConfigurationManager", configuration_manager), patch.object(keywords_module, "LabConnectionKeywords") as connection_class, patch.object(keywords_module, "HealthKeywords") as health_class, patch.object(keywords_module, "SystemInterfaceNetworkKeywords") as network_class, patch.object(keywords_module, "SystemStorageBackendKeywords") as storage_class, patch.object(keywords_module, "AnsiblePlaybookKeywords") as ansible_class, patch.object(keywords_module, "DCManagerSubcloudDeployKeywords") as deploy_class, patch.object(keywords_module, "SubcloudSxToDxMigrationFilesKeywords") as files_class, patch.object(keywords_module, "DcManagerSubcloudListKeywords") as list_class, patch.object(keywords, "validate_system_mode", side_effect=lambda ssh, mode: record(f"mode_{mode}")()), patch.object(keywords, "validate_controllers_operational", side_effect=record("controllers_operational")), patch.object(keywords, "validate_subcloud_online_managed_in_sync", side_effect=record("online_managed_in_sync")), patch.object(keywords, "remove_stale_host_keys", side_effect=lambda name: record("remove_host_keys")()), patch.object(keywords, "add_rook_ceph_floating_monitor", side_effect=lambda ssh, size: (record("floating_monitor")(), arguments.update({"floating_monitor_size": size}))):
            connection_class.return_value.get_subcloud_ssh.side_effect = lambda name: calls.append("subcloud_ssh") or NonCallableMagicMock()
            health_class.return_value.validate_healty_cluster.side_effect = record("health")
            health_class.return_value.validate_system_health.side_effect = lambda timeout: (record("settle_health")(), arguments.update({"settle_health_timeout": timeout}))
            network_class.return_value.validate_no_network_on_loopback.side_effect = record("loopback_check")
            storage_class.return_value.get_system_storage_backend_list.return_value.is_backend_configured.side_effect = lambda backend: backend in configured_backends
            storage_class.return_value.system_storage_backend_modify.side_effect = lambda backend, replication: (record(f"replication_{backend}")(), arguments.update({f"replication_{backend}_value": replication}))
            ansible_class.return_value.ansible_playbook_migrate_sx_to_dx.side_effect = record("playbook")
            list_class.return_value.validate_subcloud_availability_status.side_effect = record("online_after_playbook")
            deploy_class.return_value.dcmanager_subcloud_deploy_config.side_effect = record("deploy_config")
            files_class.return_value.create_controller_1_deployment_config.side_effect = lambda name: (record("generate_controller_1_config")(), "/tmp/.secret_dx")[1]
            files_class.return_value.remove_files.side_effect = lambda paths: (record("remove_files")(), arguments.update({"removed": paths}))
            try:
                keywords.migrate_to_duplex("subcloud1")
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        return [call for call in calls if call != "subcloud_ssh"], error, arguments

    def test_order_without_ceph(self) -> None:
        """Without Ceph the replication step is skipped and the other steps run in the documented order."""
        calls, error, _ = self._migrate()
        self.assertIsNone(error)
        self.assertEqual(
            calls,
            [
                "generate_controller_1_config",
                "remove_files",
                "mode_simplex",
                "settle_health",
                "health",
                "loopback_check",
                "remove_host_keys",
                "playbook",
                "online_after_playbook",
                "generate_controller_1_config",
                "deploy_config",
                "remove_files",
                "mode_duplex",
                "controllers_operational",
                "online_managed_in_sync",
                "settle_health",
                "health",
            ],
        )

    def test_ceph_replication_is_set_before_the_playbook(self) -> None:
        """With Ceph configured the replication is set to 2 after the loopback check and before the playbook."""
        calls, error, arguments = self._migrate(configured_backends=("ceph",))
        self.assertIsNone(error)
        self.assertEqual(calls[5:9], ["loopback_check", "replication_ceph", "remove_host_keys", "playbook"])
        self.assertEqual(arguments["replication_ceph_value"], 2)

    def test_rook_ceph_replication_is_set_before_the_playbook(self) -> None:
        """With Rook-Ceph configured the replication of ceph-rook is set to 2 before the playbook, and plain ceph is left alone."""
        calls, error, arguments = self._migrate(configured_backends=("ceph-rook",))
        self.assertIsNone(error)
        self.assertEqual(calls[5:9], ["loopback_check", "replication_ceph-rook", "remove_host_keys", "playbook"])
        self.assertEqual(arguments["replication_ceph-rook_value"], 2)
        self.assertNotIn("replication_ceph", calls)

    def test_rook_ceph_floating_monitor_is_added_after_the_controllers_are_up(self) -> None:
        """With Rook-Ceph the floating monitor is added once both controllers are operational, before the final checks."""
        calls, error, arguments = self._migrate(configured_backends=("ceph-rook",))
        self.assertIsNone(error)
        self.assertEqual(calls[calls.index("controllers_operational") : calls.index("controllers_operational") + 3], ["controllers_operational", "floating_monitor", "online_managed_in_sync"])
        self.assertEqual(arguments["floating_monitor_size"], 20)

    def test_plain_ceph_does_not_add_a_floating_monitor(self) -> None:
        """Only Rook-Ceph needs the floating monitor, so plain Ceph and no Ceph skip it."""
        for backends in (("ceph",), ()):
            calls, error, _ = self._migrate(configured_backends=backends)
            self.assertIsNone(error)
            self.assertNotIn("floating_monitor", calls)

    def test_rook_ceph_without_a_floating_monitor_size_fails_before_anything_changes(self) -> None:
        """A missing size is reported before the playbook runs, not after the migration."""
        with patch("keywords.base_keyword.get_logger"):
            calls, error, _ = self._migrate(configured_backends=("ceph-rook",), floating_monitor_size=None)
        self.assertIn("rook_ceph_floating_monitor_size", str(error))
        self.assertNotIn("playbook", calls)
        self.assertNotIn("replication_ceph-rook", calls)

    def test_health_checks_use_the_longer_settle_timeout(self) -> None:
        """The health-query of a freshly built subcloud is awaited for 30 minutes, not the 10-minute default."""
        _, error, arguments = self._migrate()
        self.assertIsNone(error)
        self.assertEqual(arguments["settle_health_timeout"], 1800)

    def test_playbook_and_deploy_config_get_the_configured_values(self) -> None:
        """The overrides and the password come from the deployment assets and the lab config, and the generated controller-1 config is used."""
        _, _, arguments = self._migrate()
        self.assertEqual(arguments["playbook"][0], ("subcloud1", {"external_oam_node_0_address": "10.0.0.3"}, "pw", "pw"))
        self.assertEqual(arguments["deploy_config"], (("subcloud1",), {"deploy_config_file": "/tmp/.secret_dx"}))

    def test_loopback_failure_stops_before_the_playbook(self) -> None:
        """A network on loopback stops the migration before anything changes on the subcloud."""
        calls, error, _ = self._migrate(fail_at="loopback_check")
        self.assertEqual(str(error), "loopback_check failed")
        self.assertNotIn("playbook", calls)
        self.assertNotIn("deploy_config", calls)

    def test_playbook_failure_stops_before_controller_1_install(self) -> None:
        """A failed playbook does not go on to install controller-1."""
        calls, error, _ = self._migrate(fail_at="playbook")
        self.assertEqual(str(error), "playbook failed")
        self.assertNotIn("deploy_config", calls)

    def test_generated_config_is_removed_after_a_failure_and_after_success(self) -> None:
        """The generated controller-1 config holds secrets, so every file that is generated is removed, on both paths."""
        for fail_at in (None, "playbook", "deploy_config"):
            with self.subTest(fail_at=fail_at):
                calls, _, arguments = self._migrate(fail_at=fail_at)
                self.assertEqual(calls.count("generate_controller_1_config"), calls.count("remove_files"))
                self.assertEqual(arguments["removed"], ["/tmp/.secret_dx"])

    def test_the_config_is_generated_again_right_before_it_is_used(self) -> None:
        """The system controller can switch controllers during the playbook, so the file used by deploy config is made after the playbook."""
        calls, error, _ = self._migrate()
        self.assertIsNone(error)
        self.assertEqual(calls.count("generate_controller_1_config"), 2)
        last_generate = len(calls) - 1 - calls[::-1].index("generate_controller_1_config")
        self.assertGreater(last_generate, calls.index("playbook"))
        self.assertEqual(calls[last_generate : last_generate + 3], ["generate_controller_1_config", "deploy_config", "remove_files"])

    def test_an_unusable_standard_deployment_config_stops_before_anything_changes(self) -> None:
        """The first generation is a check: when it fails, the subcloud is not touched."""
        calls, error, _ = self._migrate(fail_at="generate_controller_1_config")
        self.assertEqual(str(error), "generate_controller_1_config failed")
        self.assertNotIn("mode_simplex", calls)
        self.assertNotIn("playbook", calls)

    def test_a_failed_second_generation_stops_before_deploy_config(self) -> None:
        """When the file cannot be generated after the playbook, deploy config is not run."""
        calls, error, _ = self._migrate(fail_at="generate_controller_1_config", fail_on_call=2)
        self.assertEqual(str(error), "generate_controller_1_config failed")
        self.assertNotIn("deploy_config", calls)

    def test_deploy_config_failure_stops_before_duplex_validation(self) -> None:
        """A failed controller-1 install is not followed by the duplex validations."""
        calls, error, _ = self._migrate(fail_at="deploy_config")
        self.assertEqual(str(error), "deploy_config failed")
        self.assertNotIn("mode_duplex", calls)


class ValidateStandardFilesExistTest(unittest.TestCase):
    """The check that the standard files, which the migration files are generated from, exist on the system controller."""

    def _validate(self, existing_files: tuple) -> tuple:
        """Run validate_standard_files_exist against mocks.

        Args:
            existing_files (tuple): Paths that exist on the system controller.

        Returns:
            tuple: The raised exception (or None) and the paths that were looked up.
        """
        looked_up = []
        error = None

        def file_exists(path: str) -> bool:
            """Record the path and say whether it exists.

            Args:
                path (str): Path looked up on the system controller.

            Returns:
                bool: True if the path is in the existing files.
            """
            looked_up.append(path)
            return path in existing_files

        keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "ConfigurationManager") as configuration_manager, patch.object(keywords_module, "FileKeywords") as file_class:
            assets = configuration_manager.get_deployment_assets_config.return_value.get_subcloud_deployment_assets.return_value
            assets.get_bootstrap_file.return_value = "/sc/b.yaml"
            assets.get_deployment_config_file.return_value = "/sc/d.yaml"
            assets.get_install_file.return_value = "/sc/i.yaml"
            file_class.return_value.file_exists.side_effect = file_exists
            try:
                keywords.validate_standard_files_exist("subcloud1")
            except KeywordException as exception:
                error = exception
        return error, looked_up

    def test_all_files_present_passes(self) -> None:
        """Every standard file exists, so nothing is raised."""
        error, looked_up = self._validate(("/sc/b.yaml", "/sc/d.yaml", "/sc/i.yaml"))
        self.assertIsNone(error)
        self.assertEqual(sorted(looked_up), ["/sc/b.yaml", "/sc/d.yaml", "/sc/i.yaml"])

    def test_every_missing_file_is_listed_with_its_setting(self) -> None:
        """All missing files are reported together with their setting, and the existing ones are not."""
        error, _ = self._validate(("/sc/b.yaml",))
        message = str(error)
        self.assertIn("subcloud1", message)
        self.assertIn("deployment_config_file (/sc/d.yaml)", message)
        self.assertIn("install_file (/sc/i.yaml)", message)
        self.assertNotIn("bootstrap_file", message)


class ValidateOnlineManagedInSyncTest(unittest.TestCase):
    """The online, managed and in-sync validation."""

    def _validate(self, management: str) -> tuple:
        """Run the validation against mocks.

        Args:
            management (str): Management state returned by dcmanager.

        Returns:
            tuple: The DcManagerSubcloudListKeywords mock instance and the raised exception (or None).
        """
        error = None
        with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch.object(keywords_module, "DcManagerSubcloudListKeywords") as list_class:
            list_keywords = list_class.return_value
            list_keywords.get_dcmanager_subcloud_list.return_value.get_subcloud_by_name.return_value.get_management.return_value = management
            try:
                SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).validate_subcloud_online_managed_in_sync("subcloud1")
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        return list_keywords, error

    def test_managed_subcloud_passes(self) -> None:
        """An online, managed subcloud is then checked for sync."""
        list_keywords, error = self._validate("managed")
        self.assertIsNone(error)
        list_keywords.validate_subcloud_availability_status.assert_called_once_with("subcloud1")
        list_keywords.validate_subcloud_sync_status.assert_called_once_with("subcloud1", "in-sync")

    def test_unmanaged_subcloud_fails_before_the_sync_check(self) -> None:
        """An unmanaged subcloud fails and the sync status is not checked."""
        list_keywords, error = self._validate("unmanaged")
        self.assertIsNotNone(error)
        list_keywords.validate_subcloud_sync_status.assert_not_called()


class AddRookCephFloatingMonitorTest(unittest.TestCase):
    """The floating monitor step, without a live subcloud."""

    def _add(self, existing_filesystems: tuple = (), controller_1_locked: bool = False, fail_add: bool = False, refused_unlocks: int = 0, aborted_apps: tuple = ()) -> tuple:
        """Run add_rook_ceph_floating_monitor against mocks that record the calls in order.

        Args:
            existing_filesystems (tuple): Names of the controller filesystems that already exist.
            controller_1_locked (bool): Whether controller-1 is locked when the step starts, as after an interrupted run.
            fail_add (bool): Whether adding the filesystem fails.
            refused_unlocks (int): Number of unlock attempts that time out (the unlock is refused) before one is accepted.
            aborted_apps (tuple): Names of the applications that the abort step reports it aborted.

        Returns:
            tuple: The ordered call names with their arguments, and the raised exception (or None).
        """
        calls = []
        error = None

        def add_filesystem(name: str, size: int) -> None:
            """Record the add and optionally fail.

            Args:
                name (str): Filesystem name prefix.
                size (int): Size in GiB.
            """
            calls.append(("add_filesystem", name, size))
            if fail_add:
                raise Exception("add failed")

        keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "SystemControllerFSKeywords") as fs_class, patch.object(keywords_module, "SystemHostLockKeywords") as lock_class, patch.object(keywords_module, "SystemApplicationListKeywords") as list_class, patch.object(keywords_module, "SystemApplicationApplyKeywords") as apply_class, patch.object(keywords, "validate_controllers_operational", side_effect=lambda ssh: calls.append(("controllers_operational",))), patch.object(keywords, "abort_applying_apps", side_effect=lambda ssh: aborted_apps):
            filesystems = []
            for name in existing_filesystems:
                filesystem = MagicMock()
                filesystem.get_name.return_value = name
                filesystems.append(filesystem)
            fs_class.return_value.get_system_controllerfs_list.return_value.get_filesystems.return_value = filesystems
            fs_class.return_value.system_host_controllerfs_add.side_effect = add_filesystem
            lock_class.return_value.is_host_locked.side_effect = lambda host: controller_1_locked or any(call[0] == "lock" for call in calls)
            lock_class.return_value.lock_host.side_effect = lambda host: calls.append(("lock", host))
            refusals = {"left": refused_unlocks}

            def unlock(host: str, unlock_accepted_timeout: int) -> None:
                """Record the unlock attempt and refuse it while refusals are left.

                Args:
                    host (str): Host name.
                    unlock_accepted_timeout (int): Seconds the attempt waits for the unlock to be accepted.
                """
                calls.append(("unlock", host, unlock_accepted_timeout))
                if refusals["left"] > 0:
                    refusals["left"] -= 1
                    raise KeywordException("Timeout: failed to unlock host controller-1")

            lock_class.return_value.unlock_host_without_alarm_check.side_effect = unlock
            list_class.return_value.validate_all_apps_status.side_effect = lambda statuses, timeout, interval: calls.append(("wait_all_apps_stable", tuple(statuses)[:2]))
            list_class.return_value.validate_app_status_in_list.side_effect = lambda app, statuses, timeout, interval: calls.append(("wait_status", app, tuple(statuses)))
            apply_class.return_value.system_application_apply.side_effect = lambda app, timeout, polling_sleep_time: calls.append(("apply", app))
            try:
                keywords.add_rook_ceph_floating_monitor(NonCallableMagicMock(), 20)
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        return calls, error

    def test_steps_run_in_the_documented_order(self) -> None:
        """Wait for every application to settle, lock controller-1, add ceph-float, unlock, wait for both controllers and rook-ceph, then reapply it."""
        calls, error = self._add()
        self.assertIsNone(error)
        self.assertEqual(
            calls,
            [("wait_all_apps_stable", ("applied", "apply-failed")), ("lock", "controller-1"), ("add_filesystem", "ceph", 20), ("unlock", "controller-1", 300), ("controllers_operational",), ("wait_status", "rook-ceph", ("applied", "apply-failed")), ("apply", "rook-ceph")],
        )

    def test_the_lock_waits_for_every_application_to_leave_transition(self) -> None:
        """The lock is not sent before all applications are stable, because a running apply makes the host-lock fail."""
        calls, error = self._add()
        self.assertIsNone(error)
        self.assertLess(calls.index(("wait_all_apps_stable", ("applied", "apply-failed"))), calls.index(("lock", "controller-1")))

    def test_existing_floating_monitor_with_controller_1_unlocked_is_left_alone(self) -> None:
        """A subcloud that already has ceph-float and an unlocked controller-1 is not locked or changed."""
        calls, error = self._add(existing_filesystems=("backup", "ceph-float"))
        self.assertIsNone(error)
        self.assertEqual(calls, [])

    def test_interrupted_run_is_finished_from_the_unlock(self) -> None:
        """ceph-float exists but controller-1 was left locked: it is unlocked, and the rest of the step runs, with no second add."""
        calls, error = self._add(existing_filesystems=("ceph-float",), controller_1_locked=True)
        self.assertIsNone(error)
        self.assertEqual(calls, [("unlock", "controller-1", 300), ("controllers_operational",), ("wait_status", "rook-ceph", ("applied", "apply-failed")), ("apply", "rook-ceph")])

    def test_controller_1_is_unlocked_even_if_the_add_fails(self) -> None:
        """A failing filesystem add never leaves controller-1 locked, and the failure is reported."""
        calls, error = self._add(fail_add=True)
        self.assertEqual(str(error), "add failed")
        self.assertIn(("unlock", "controller-1", 300), calls)
        self.assertNotIn(("apply", "rook-ceph"), calls)

    def test_a_refused_unlock_aborts_the_applying_apps_and_is_tried_again(self) -> None:
        """A cert-manager apply that cannot end with one controller is aborted, and the unlock is tried again."""
        calls, error = self._add(refused_unlocks=1, aborted_apps=("cert-manager",))
        self.assertIsNone(error)
        self.assertEqual([call for call in calls if call[0] == "unlock"], [("unlock", "controller-1", 300), ("unlock", "controller-1", 300)])

    def test_an_aborted_app_is_applied_again_before_rook_ceph(self) -> None:
        """The aborted application is 'apply-failed', so it is applied again once both controllers are up, and rook-ceph is last."""
        calls, error = self._add(refused_unlocks=1, aborted_apps=("cert-manager",))
        self.assertIsNone(error)
        self.assertEqual([call for call in calls if call[0] == "apply"], [("apply", "cert-manager"), ("apply", "rook-ceph")])
        self.assertLess(calls.index(("controllers_operational",)), calls.index(("apply", "cert-manager")))

    def test_no_app_is_applied_again_when_the_first_unlock_is_accepted(self) -> None:
        """Without an abort, only rook-ceph is reapplied."""
        calls, _ = self._add(aborted_apps=("cert-manager",))
        self.assertEqual([call for call in calls if call[0] == "apply"], [("apply", "rook-ceph")])


class UnlockSecondControllerTest(unittest.TestCase):
    """The unlock of controller-1, which aborts an apply that blocks it."""

    def _unlock(self, outcomes: list, locked_after_refusal: bool = True, times: tuple = (0, 1, 2, 3, 4, 5)) -> tuple:
        """Run unlock_second_controller against mocks.

        Args:
            outcomes (list): One entry per unlock attempt: None for an accepted unlock, or an exception to raise.
            locked_after_refusal (bool): Whether controller-1 is still locked after a failed attempt.
            times (tuple): Values returned by consecutive time.time() calls.

        Returns:
            tuple: The result (or None), the raised exception (or None), the number of attempts and the number of aborts.
        """
        attempts = iter(outcomes)
        counts = {"attempts": 0, "aborts": 0}

        def unlock(host: str, unlock_accepted_timeout: int) -> bool:
            """Run one unlock attempt of the scripted outcomes.

            Args:
                host (str): Host name.
                unlock_accepted_timeout (int): Seconds the attempt waits for the unlock to be accepted.

            Returns:
                bool: True when the attempt is accepted.
            """
            counts["attempts"] += 1
            outcome = next(attempts)
            if outcome is not None:
                raise outcome
            return True

        def abort(ssh: object) -> list:
            """Count an abort step.

            Args:
                ssh (object): SSH connection to the subcloud.

            Returns:
                list: The applications reported as aborted.
            """
            counts["aborts"] += 1
            return ["cert-manager"]

        keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
        result = error = None
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "SystemHostLockKeywords") as lock_class, patch.object(keywords_module, "time") as time_module, patch.object(keywords, "abort_applying_apps", side_effect=abort):
            time_module.time.side_effect = list(times)
            lock_class.return_value.unlock_host_without_alarm_check.side_effect = unlock
            lock_class.return_value.is_host_locked.return_value = locked_after_refusal
            try:
                result = keywords.unlock_second_controller(NonCallableMagicMock())
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        return result, error, counts["attempts"], counts["aborts"]

    def test_an_accepted_unlock_aborts_nothing(self) -> None:
        """The first attempt is accepted, so nothing is aborted and no application is reported."""
        result, error, attempts, aborts = self._unlock([None])
        self.assertIsNone(error)
        self.assertEqual((result, attempts, aborts), ([], 1, 0))

    def test_a_refused_unlock_aborts_then_succeeds(self) -> None:
        """A refused attempt is followed by an abort and a second attempt. The aborted application is reported once."""
        result, error, attempts, aborts = self._unlock([KeywordException("Timeout: failed to unlock host controller-1"), None])
        self.assertIsNone(error)
        self.assertEqual((result, attempts, aborts), (["cert-manager"], 2, 1))

    def test_an_aborted_app_is_not_listed_twice(self) -> None:
        """Two refusals that abort the same application report it once."""
        result, error, _, aborts = self._unlock([KeywordException("refused"), KeywordException("refused"), None])
        self.assertIsNone(error)
        self.assertEqual((result, aborts), (["cert-manager"], 2))

    def test_gives_up_after_the_total_timeout(self) -> None:
        """When the unlock is still refused after the total time, the error names the time and the last refusal."""
        result, error, attempts, _ = self._unlock([KeywordException("Timeout: failed to unlock host controller-1")], times=(0, 10, 99999))
        self.assertIsNone(result)
        self.assertIsInstance(error, KeywordException)
        self.assertIn("still refused after 1800 seconds", str(error))
        self.assertIn("Timeout: failed to unlock host controller-1", str(error))
        self.assertEqual(attempts, 1)

    def test_a_failure_after_the_unlock_was_accepted_is_not_retried(self) -> None:
        """If the host is no longer locked, the failure is not a refusal, so it is raised and nothing is aborted."""
        result, error, attempts, aborts = self._unlock([KeywordException("host did not come up")], locked_after_refusal=False)
        self.assertEqual(str(error), "host did not come up")
        self.assertEqual((attempts, aborts), (1, 0))


class AbortApplyingAppsTest(unittest.TestCase):
    """Aborting the applications that are being applied."""

    def _abort(self, statuses: dict) -> tuple:
        """Run abort_applying_apps against mocks.

        Args:
            statuses (dict): Application names mapped to their status.

        Returns:
            tuple: The returned names, the aborted names and the (name, statuses) pairs waited for.
        """
        applications = []
        for name, status in statuses.items():
            application = MagicMock()
            application.get_application.return_value = name
            application.get_status.return_value = status
            applications.append(application)
        aborted = []
        waited = []
        keywords = SubcloudSxToDxMigrationKeywords(NonCallableMagicMock())
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "SystemApplicationListKeywords") as list_class, patch.object(keywords_module, "SystemApplicationAbortKeywords") as abort_class:
            list_class.return_value.get_system_application_list.return_value.get_applications.return_value = applications
            list_class.return_value.validate_app_status_in_list.side_effect = lambda name, expected, timeout, interval: waited.append((name, tuple(expected)))
            abort_class.return_value.system_application_abort.side_effect = aborted.append
            result = keywords.abort_applying_apps(NonCallableMagicMock())
        return result, aborted, waited

    def test_only_applying_apps_are_aborted(self) -> None:
        """Applied, failed and uploaded applications are left alone."""
        result, aborted, _ = self._abort({"cert-manager": "applying", "rook-ceph": "applied", "oidc-auth-apps": "apply-failed", "vault": "uploaded"})
        self.assertEqual((result, aborted), (["cert-manager"], ["cert-manager"]))

    def test_waits_until_each_aborted_app_leaves_applying(self) -> None:
        """Each aborted application is waited for until it is apply-failed or applied."""
        _, _, waited = self._abort({"cert-manager": "applying", "vault": "applying"})
        self.assertEqual(waited, [("cert-manager", ("apply-failed", "applied")), ("vault", ("apply-failed", "applied"))])

    def test_nothing_applying_does_nothing(self) -> None:
        """With no application applying, nothing is aborted or waited for."""
        result, aborted, waited = self._abort({"cert-manager": "applied"})
        self.assertEqual((result, aborted, waited), ([], [], []))


class RemoveStaleHostKeysTest(unittest.TestCase):
    """The stored ssh host keys of a redeployed subcloud are cleared before the playbook."""

    def test_removes_the_keys_of_the_subcloud_on_the_system_controller(self) -> None:
        """One ssh-keygen -R for the subcloud name is sent to the system controller."""
        ssh = NonCallableMagicMock()
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"):
            SubcloudSxToDxMigrationKeywords(ssh).remove_stale_host_keys("subcloud2")
        ssh.send.assert_called_once_with("ssh-keygen -R subcloud2")

    def test_the_name_is_quoted(self) -> None:
        """A name with shell characters cannot add another command."""
        ssh = NonCallableMagicMock()
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"):
            SubcloudSxToDxMigrationKeywords(ssh).remove_stale_host_keys("sub; rm -rf /")
        self.assertEqual(ssh.send.call_args.args[0], "ssh-keygen -R 'sub; rm -rf /'")


class ReapplyRookCephTest(unittest.TestCase):
    """A rook-ceph apply that failed on its own is reapplied, not treated as final."""

    def _reapply(self, apply_results: list) -> tuple:
        """Run reapply_application for rook-ceph with applies that succeed or fail in the given order.

        Args:
            apply_results (list): For each apply attempt, None to succeed or an exception message to fail with.

        Returns:
            tuple: The number of apply attempts, the number of status waits, and the raised exception (or None).
        """
        results = list(apply_results)
        error = None
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "SystemApplicationListKeywords") as list_class, patch.object(keywords_module, "SystemApplicationApplyKeywords") as apply_class:

            def apply(app: str, timeout: int, polling_sleep_time: int) -> None:
                """Succeed or fail as the test asks.

                Args:
                    app (str): Application name.
                    timeout (int): Timeout in seconds.
                    polling_sleep_time (int): Polling interval in seconds.
                """
                message = results.pop(0)
                if message:
                    raise Exception(message)

            apply_class.return_value.system_application_apply.side_effect = apply
            try:
                SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).reapply_application(NonCallableMagicMock(), "rook-ceph")
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        return apply_class.return_value.system_application_apply.call_count, list_class.return_value.validate_app_status_in_list.call_count, error

    def test_first_apply_succeeds(self) -> None:
        """One apply is enough when it works."""
        applies, waits, error = self._reapply([None])
        self.assertIsNone(error)
        self.assertEqual((applies, waits), (1, 1))

    def test_failed_apply_is_retried_until_it_works(self) -> None:
        """An apply that fails twice and then works is retried, and an apply already running is awaited before each attempt."""
        applies, waits, error = self._reapply(["apply-failed", "apply-failed", None])
        self.assertIsNone(error)
        self.assertEqual((applies, waits), (3, 3))

    def test_gives_up_after_the_last_attempt(self) -> None:
        """After 3 failed applies the keyword fails and names the application."""
        applies, waits, error = self._reapply(["boom 1", "boom 2", "boom 3"])
        self.assertEqual(applies, 3)
        self.assertIn("rook-ceph application could not be reapplied after 3 attempts", str(error))
        self.assertIn("boom 3", str(error))


class ValidateSubcloudHealthyTest(unittest.TestCase):
    """The settle wait before the standard cluster health check."""

    def test_health_query_is_awaited_before_the_cluster_check(self) -> None:
        """The long health-query wait runs first, then the standard check, and a failing wait stops the sequence."""
        calls = []
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "HealthKeywords") as health_class:
            health_class.return_value.validate_system_health.side_effect = lambda timeout: calls.append(("settle", timeout))
            health_class.return_value.validate_healty_cluster.side_effect = lambda: calls.append(("cluster",))
            SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).validate_subcloud_healthy(NonCallableMagicMock())
        self.assertEqual(calls, [("settle", 1800), ("cluster",)])

    def test_failed_wait_skips_the_cluster_check(self) -> None:
        """A health-query that never goes OK fails the keyword before the standard check."""
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "HealthKeywords") as health_class:
            health_class.return_value.validate_system_health.side_effect = TimeoutError("not healthy")
            with self.assertRaises(TimeoutError):
                SubcloudSxToDxMigrationKeywords(NonCallableMagicMock()).validate_subcloud_healthy(NonCallableMagicMock())
        health_class.return_value.validate_healty_cluster.assert_not_called()


if __name__ == "__main__":
    unittest.main()
