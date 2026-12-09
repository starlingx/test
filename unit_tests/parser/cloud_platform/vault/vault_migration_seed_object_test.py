"""Unit tests for VaultMigrationSeedObject."""

from keywords.cloud_platform.system.vault.objects.vault_migration_seed_object import VaultMigrationSeedObject

COMMANDS = VaultMigrationSeedObject().get_seed_commands("vault", "secret", "kubernetes", "/tmp/policy.hcl")


def test_seed_commands_are_in_the_order_they_must_run():
    """The mount comes first, then the secrets, the policy, and the Kubernetes auth config and role."""
    assert COMMANDS[0] == "vault secrets enable -path=secret kv-v2"
    assert [command.split()[1] for command in COMMANDS] == ["secrets", "kv", "kv", "kv", "policy", "auth", "write", "write"]


def test_role_command_names_the_service_account_and_namespace():
    """The role binds the service account name and namespace, not the text of a method."""
    role = COMMANDS[-1]
    assert "bound_service_account_names=migtest " in role
    assert "bound_service_account_namespaces=pvtest " in role
    assert "policies=migtest-policy ttl=24h" in role


def test_commands_hold_nothing_a_shell_would_misread():
    """No command has a quote, a redirection, a method representation or an empty value."""
    joined = "\n".join(COMMANDS)
    assert not any(character in joined for character in "'<>|;&$`")
    assert "bound method" not in joined
    assert "=  " not in joined
    assert not any(command.endswith("=") for command in COMMANDS)
