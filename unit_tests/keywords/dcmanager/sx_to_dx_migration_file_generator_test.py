"""Unit tests for the generation of the AIO-SX to AIO-DX migration files from the standard AIO-DX files."""

import unittest

import yaml

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.dcmanager.objects.sx_to_dx_migration_file_generator import SxToDxMigrationFileGenerator

BOOTSTRAP_VALUES = """\
system_mode: duplex
name: "subcloud1"
external_oam_subnet: fd01:6::/64
external_oam_gateway_address: fd01:6::1
external_oam_floating_address: fd01:6::2
external_oam_node_0_address: fd01:6::3
external_oam_node_1_address: fd01:6::4
docker_registries:
  k8s.gcr.io:
    url: registry.central:9001/k8s.gcr.io
admin_password: Not-A-Real-Password
"""

INSTALL_VALUES = """\
software_version: 25.09
bootstrap_interface: enp0s3
bootstrap_address: fd01:6::3
bmc_address: 10.0.0.9
bmc_username: root
"""

DEPLOYMENT_CONFIG = """\
apiVersion: v1
kind: Namespace
metadata:
  name: deployment
---
apiVersion: v1
kind: Secret
metadata:
  name: system-endpoint
  namespace: deployment
stringData:
  username: admin
  password: Not-A-Real-Password
---
apiVersion: v1
kind: Secret
metadata:
  name: bmc-secret
  namespace: deployment
stringData:
  username: root
  password: Not-A-Real-BMC-Password
---
apiVersion: v1
kind: Secret
metadata:
  name: unrelated-secret
  namespace: deployment
stringData:
  password: Not-Referenced
---
apiVersion: starlingx.windriver.com/v1
kind: HostProfile
metadata:
  name: controller-profile
  namespace: deployment
spec:
  base: base-profile
  administrativeState: unlocked
---
apiVersion: starlingx.windriver.com/v1
kind: HostProfile
metadata:
  name: base-profile
  namespace: deployment
spec:
  personality: controller
---
apiVersion: starlingx.windriver.com/v1
kind: HostProfile
metadata:
  name: unused-profile
  namespace: deployment
spec:
  personality: worker
---
apiVersion: starlingx.windriver.com/v1
kind: DataNetwork
metadata:
  name: group0-data0
  namespace: deployment
spec:
  type: vlan
---
apiVersion: starlingx.windriver.com/v1
kind: System
metadata:
  name: system
  namespace: deployment
spec:
  description: subcloud1
  storage:
    backends:
      - name: ceph-store
        type: ceph
        replicationFactor: 2
    filesystems:
      - name: database
        size: 10
      - name: ceph-float
        size: 20
---
apiVersion: starlingx.windriver.com/v1
kind: Host
metadata:
  name: controller-0
  namespace: deployment
spec:
  profile: controller-profile
  match:
    bootMAC: 08:00:27:00:00:01
---
apiVersion: starlingx.windriver.com/v1
kind: Host
metadata:
  name: controller-1
  namespace: deployment
spec:
  profile: controller-profile
  bmAddress: 10.0.0.10
  bmCredentials:
    password:
      secret: bmc-secret
  match:
    bootMAC: 08:00:27:00:00:02
"""


def _resources(text: str) -> list:
    """Parse the YAML documents of a generated file.

    Args:
        text (str): Content of a generated deployment config.

    Returns:
        list: The documents.
    """
    return [document for document in yaml.safe_load_all(text) if document]


def _names(text: str) -> list:
    """List the kind and name of each resource of a generated file.

    Args:
        text (str): Content of a generated deployment config.

    Returns:
        list: (kind, name) tuples in file order.
    """
    return [(resource["kind"], resource["metadata"]["name"]) for resource in _resources(text)]


class SimplexBootstrapValuesTest(unittest.TestCase):
    """The AIO-SX bootstrap values."""

    def test_system_mode_and_oam_addresses_are_changed(self) -> None:
        """The mode is simplex, node 0 takes the floating address and node 1 is removed."""
        values = yaml.safe_load(SxToDxMigrationFileGenerator.make_simplex_bootstrap_values(BOOTSTRAP_VALUES))
        self.assertEqual(values["system_mode"], "simplex")
        self.assertEqual(values["external_oam_node_0_address"], "fd01:6::2")
        self.assertEqual(values["external_oam_floating_address"], "fd01:6::2")
        self.assertNotIn("external_oam_node_1_address", values)

    def test_everything_else_is_kept(self) -> None:
        """The registries, the name and the credentials are not touched."""
        original = yaml.safe_load(BOOTSTRAP_VALUES)
        values = yaml.safe_load(SxToDxMigrationFileGenerator.make_simplex_bootstrap_values(BOOTSTRAP_VALUES))
        for key in ("name", "external_oam_subnet", "external_oam_gateway_address", "docker_registries", "admin_password"):
            self.assertEqual(values[key], original[key])

    def test_the_standard_values_are_not_changed(self) -> None:
        """The generator returns new text and keeps the input."""
        before = BOOTSTRAP_VALUES
        SxToDxMigrationFileGenerator.make_simplex_bootstrap_values(BOOTSTRAP_VALUES)
        self.assertEqual(BOOTSTRAP_VALUES, before)

    def test_quoted_mode_and_trailing_comment_are_accepted(self) -> None:
        """A quoted duplex mode with a comment is still recognized."""
        text = BOOTSTRAP_VALUES.replace("system_mode: duplex", 'system_mode: "duplex"  # two controllers')
        self.assertEqual(yaml.safe_load(SxToDxMigrationFileGenerator.make_simplex_bootstrap_values(text))["system_mode"], "simplex")

    def test_a_simplex_file_is_rejected(self) -> None:
        """A bootstrap file that is not AIO-DX cannot be converted, and the error says what was found."""
        text = BOOTSTRAP_VALUES.replace("system_mode: duplex", "system_mode: simplex")
        with self.assertRaises(KeywordException) as context:
            SxToDxMigrationFileGenerator.make_simplex_bootstrap_values(text)
        self.assertIn("'system_mode: duplex' 0", str(context.exception))

    def test_missing_node_1_address_is_rejected(self) -> None:
        """A duplex file without a controller-1 OAM address is not an AIO-DX bootstrap file."""
        text = BOOTSTRAP_VALUES.replace("external_oam_node_1_address: fd01:6::4\n", "")
        with self.assertRaises(KeywordException) as context:
            SxToDxMigrationFileGenerator.make_simplex_bootstrap_values(text)
        self.assertIn("external_oam_node_1_address 0", str(context.exception))

    def test_floating_address_is_required(self) -> None:
        """Without the floating address there is nothing to give controller-0."""
        with self.assertRaises(KeywordException):
            SxToDxMigrationFileGenerator.get_floating_oam_address("system_mode: duplex\n")

    def test_the_floating_address_is_read(self) -> None:
        """The floating address is read without quotes or comments."""
        text = 'external_oam_floating_address: "10.1.1.2"  # floating\n'
        self.assertEqual(SxToDxMigrationFileGenerator.get_floating_oam_address(text), "10.1.1.2")


class SimplexInstallValuesTest(unittest.TestCase):
    """The AIO-SX install values."""

    def test_bootstrap_address_is_the_floating_address(self) -> None:
        """Only the bootstrap address changes."""
        values = yaml.safe_load(SxToDxMigrationFileGenerator.make_simplex_install_values(INSTALL_VALUES, "fd01:6::2"))
        original = yaml.safe_load(INSTALL_VALUES)
        self.assertEqual(values["bootstrap_address"], "fd01:6::2")
        for key in ("bootstrap_interface", "bmc_address", "bmc_username"):
            self.assertEqual(values[key], original[key])

    def test_software_version_is_removed(self) -> None:
        """The release comes from the system controller, so a version left in the file by an upgrade test cannot make dcmanager reject it."""
        text = SxToDxMigrationFileGenerator.make_simplex_install_values(INSTALL_VALUES, "fd01:6::2")
        self.assertNotIn("software_version", text)
        self.assertEqual(yaml.safe_load(text)["bmc_address"], "10.0.0.9")

    def test_file_without_a_software_version_is_accepted(self) -> None:
        """A file that has no software_version is converted as before."""
        text = INSTALL_VALUES.replace("software_version: 25.09\n", "")
        self.assertEqual(yaml.safe_load(SxToDxMigrationFileGenerator.make_simplex_install_values(text, "fd01:6::2"))["bootstrap_address"], "fd01:6::2")

    def test_file_without_a_bootstrap_address_is_rejected(self) -> None:
        """A file that cannot be converted is reported."""
        with self.assertRaises(KeywordException):
            SxToDxMigrationFileGenerator.make_simplex_install_values("bmc_address: 10.0.0.9\n", "fd01:6::2")


class SimplexDeploymentConfigTest(unittest.TestCase):
    """The AIO-SX deployment config."""

    def setUp(self) -> None:
        """Generate the AIO-SX deployment config once per test."""
        self.text = SxToDxMigrationFileGenerator.make_simplex_deployment_config(DEPLOYMENT_CONFIG)

    def test_controller_1_is_removed_and_everything_else_stays(self) -> None:
        """Only the controller-1 host is dropped, in the original order."""
        expected = [name for name in _names(DEPLOYMENT_CONFIG) if name != ("Host", "controller-1")]
        self.assertEqual(_names(self.text), expected)

    def test_replication_factor_and_floating_monitor_are_removed(self) -> None:
        """The backend has no replicationFactor and 'ceph-float' is gone, while other filesystems stay."""
        system = next(resource for resource in _resources(self.text) if resource["kind"] == "System")
        self.assertEqual(system["spec"]["storage"]["backends"], [{"name": "ceph-store", "type": "ceph"}])
        self.assertEqual(system["spec"]["storage"]["filesystems"], [{"name": "database", "size": 10}])

    def test_the_filesystems_key_is_dropped_when_only_the_floating_monitor_was_there(self) -> None:
        """An empty filesystem list is not written."""
        text = DEPLOYMENT_CONFIG.replace("      - name: database\n        size: 10\n", "")
        system = next(resource for resource in _resources(SxToDxMigrationFileGenerator.make_simplex_deployment_config(text)) if resource["kind"] == "System")
        self.assertNotIn("filesystems", system["spec"]["storage"])

    def test_a_system_without_storage_is_accepted(self) -> None:
        """A deployment config that has no storage section is converted without error."""
        text = DEPLOYMENT_CONFIG.replace("  storage:\n    backends:\n      - name: ceph-store\n        type: ceph\n        replicationFactor: 2\n    filesystems:\n      - name: database\n        size: 10\n      - name: ceph-float\n        size: 20\n", "")
        self.assertNotIn(("Host", "controller-1"), _names(SxToDxMigrationFileGenerator.make_simplex_deployment_config(text)))

    def test_a_config_without_controller_1_is_rejected(self) -> None:
        """A deployment config that is already AIO-SX cannot be the source."""
        text = SxToDxMigrationFileGenerator.make_simplex_deployment_config(DEPLOYMENT_CONFIG)
        with self.assertRaises(KeywordException) as context:
            SxToDxMigrationFileGenerator.make_simplex_deployment_config(text)
        self.assertIn("controller-1", str(context.exception))


class Controller1DeploymentConfigTest(unittest.TestCase):
    """The deployment config that only adds controller-1."""

    def test_keeps_the_namespace_the_host_and_what_it_refers_to(self) -> None:
        """The host, its secret, its profile and the profile's base are kept. Unreferenced resources, the system and controller-0 are not."""
        text = SxToDxMigrationFileGenerator.make_controller_1_deployment_config(DEPLOYMENT_CONFIG)
        self.assertEqual(
            _names(text),
            [("Namespace", "deployment"), ("Secret", "bmc-secret"), ("HostProfile", "controller-profile"), ("HostProfile", "base-profile"), ("Host", "controller-1")],
        )

    def test_the_host_is_not_changed(self) -> None:
        """The controller-1 host is written as it was."""
        original = next(resource for resource in _resources(DEPLOYMENT_CONFIG) if resource["metadata"]["name"] == "controller-1")
        generated = next(resource for resource in _resources(SxToDxMigrationFileGenerator.make_controller_1_deployment_config(DEPLOYMENT_CONFIG)) if resource["kind"] == "Host")
        self.assertEqual(generated, original)

    def test_a_config_without_controller_1_is_rejected(self) -> None:
        """A deployment config that does not describe controller-1 cannot be the source."""
        simplex = SxToDxMigrationFileGenerator.make_simplex_deployment_config(DEPLOYMENT_CONFIG)
        with self.assertRaises(KeywordException):
            SxToDxMigrationFileGenerator.make_controller_1_deployment_config(simplex)

    def test_a_document_that_is_not_a_resource_is_rejected(self) -> None:
        """A document without a kind and a name is reported instead of failing with a KeyError."""
        with self.assertRaises(KeywordException):
            SxToDxMigrationFileGenerator.make_controller_1_deployment_config("just: a mapping\n")

    def test_invalid_yaml_is_rejected(self) -> None:
        """A file that is not YAML is reported."""
        with self.assertRaises(KeywordException):
            SxToDxMigrationFileGenerator.make_controller_1_deployment_config("kind: [unclosed\n")
