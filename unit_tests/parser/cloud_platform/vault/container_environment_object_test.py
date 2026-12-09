"""Unit tests for ContainerEnvironmentObject."""

from keywords.cloud_platform.system.vault.objects.container_environment_object import ContainerEnvironmentObject

INJECTOR_ENV = '[{"name":"AGENT_INJECT_LISTEN","value":":8080"},{"name":"AGENT_INJECT_LOG_LEVEL","value":"info"},' '{"name":"AGENT_INJECT_VAULT_ADDR","value":"https://stx-openbao.openbao.svc:8200"},' '{"name":"AGENT_INJECT_VAULT_AUTH_PATH","value":"auth/kubernetes"},{"name":"POD_NAME","valueFrom":{"fieldRef":{"fieldPath":"metadata.name"}}}]'


def test_a_variable_is_read_by_name():
    """The address variable is found among the others, and a variable that has no value reads as empty."""
    environment = ContainerEnvironmentObject(INJECTOR_ENV)
    assert environment.get_value("AGENT_INJECT_VAULT_ADDR") == "https://stx-openbao.openbao.svc:8200"
    assert environment.get_value("POD_NAME") == ""


def test_several_containers_each_add_their_variables():
    """Output with one list per container is read as a whole; the first container that sets a variable wins."""
    environment = ContainerEnvironmentObject(INJECTOR_ENV + ' [{"name":"SECOND","value":"yes"},{"name":"AGENT_INJECT_LISTEN","value":"ignored"}]')
    assert environment.get_value("SECOND") == "yes"
    assert environment.get_value("AGENT_INJECT_LISTEN") == ":8080"


def test_missing_variable_and_empty_output_read_as_empty():
    """A variable nobody sets, empty output and a list of lines all read as empty or are handled."""
    assert ContainerEnvironmentObject(INJECTOR_ENV).get_value("NOPE") == ""
    assert ContainerEnvironmentObject("").get_value("AGENT_INJECT_VAULT_ADDR") == ""
    assert ContainerEnvironmentObject([INJECTOR_ENV[:40], INJECTOR_ENV[40:]]).get_value("AGENT_INJECT_LISTEN") == ":8080"
