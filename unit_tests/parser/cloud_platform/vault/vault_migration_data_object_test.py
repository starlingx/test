"""Unit tests for VaultMigrationDataObject."""

import unittest

from keywords.cloud_platform.system.vault.objects.vault_migration_data_object import VaultMigrationDataObject

SECRETS = {"migtest/alpha": {"value": "one"}, "migtest/beta": {"value": "two"}}
ROLE = {"bound_service_account_names": ["migtest"], "bound_service_account_namespaces": ["pvtest"], "policies": ["migtest-policy"]}
HOST = "https://kubernetes.default.svc:443"
POLICY = 'path "secret/data/migtest/*" { capabilities = ["read"] }'
AUTH = ["kubernetes/", "token/"]
HEALTHY = VaultMigrationDataObject(["cubbyhole/", "secret/"], ["default", "migtest-policy"], AUTH, POLICY, SECRETS, ROLE, HOST)


class TestVaultMigrationDataObject(unittest.TestCase):
    """Test cases for VaultMigrationDataObject."""

    def test_identical_data_has_no_differences(self):
        """Identical data reports no difference."""
        same = VaultMigrationDataObject(["secret/", "cubbyhole/"], ["migtest-policy", "default"], AUTH, POLICY, SECRETS, ROLE, HOST)
        assert HEALTHY.get_differences_from(same) == []

    def test_extra_items_in_the_migrated_store_are_not_differences(self):
        """A built-in policy that only the migrated store has is not reported."""
        migrated = VaultMigrationDataObject(["cubbyhole/", "secret/"], ["control-group", "default", "migtest-policy"], AUTH, POLICY, SECRETS, ROLE, HOST)
        assert HEALTHY.get_differences_from(migrated) == []

    def test_missing_and_changed_items_are_reported_without_their_values(self):
        """Each missing or different item is named, and no secret value appears in the report."""
        migrated = VaultMigrationDataObject(["cubbyhole/"], ["default"], AUTH, "", {"migtest/alpha": {"value": "changed"}}, {**ROLE, "policies": ["other"]}, "https://other:443")
        differences = HEALTHY.get_differences_from(migrated)
        assert "mount secret/ is missing" in differences
        assert "policy migtest-policy is missing" in differences
        assert "secret migtest/alpha differs" in differences
        assert "secret migtest/beta is missing" in differences
        assert "the Kubernetes auth role differs" in differences
        assert "the Kubernetes auth config differs" in differences
        assert "the seeded policy body differs" in differences
        assert not any("changed" in difference or "one" in difference for difference in differences)
