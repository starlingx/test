import json
from collections.abc import Iterator
from unittest.mock import NonCallableMock, patch

import pytest

from keywords.k8s.webhook.kubectl_get_webhook_configurations_keywords import KubectlGetWebhookConfigurationsKeywords
from keywords.k8s.webhook.object.kubectl_get_webhook_configurations_output import KubectlGetWebhookConfigurationsOutput

VALIDATING_LIST = json.dumps(
    {
        "apiVersion": "v1",
        "kind": "List",
        "items": [
            {"kind": "ValidatingWebhookConfiguration", "metadata": {"name": "cert-manager-webhook"}, "webhooks": [{"name": "webhook.cert-manager.io"}]},
            {"kind": "ValidatingWebhookConfiguration", "metadata": {"name": "machine-operator-validating"}, "webhooks": [{"name": f"v{index}.starlingx.io"} for index in range(7)]},
            {"kind": "ValidatingWebhookConfiguration", "metadata": {"name": "no-entries"}, "webhooks": None},
        ],
    }
)


@pytest.fixture
def connection() -> Iterator[NonCallableMock]:
    """Provide a mocked SSH connection without keyword logger side effects.

    Yields:
        NonCallableMock: The SSH connection stand-in, reporting success.
    """
    connection = NonCallableMock()
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"):
        yield connection


def test_configurations_are_parsed_into_objects_with_getters():
    """Each configuration in the List becomes an object with its name, kind and webhook entries."""
    output = KubectlGetWebhookConfigurationsOutput(VALIDATING_LIST.splitlines())
    assert [configuration.get_name() for configuration in output.get_webhook_configurations()] == ["cert-manager-webhook", "machine-operator-validating", "no-entries"]
    machine_operator = output.get_webhook_configuration("machine-operator-validating")
    assert machine_operator.get_kind() == "ValidatingWebhookConfiguration"
    assert machine_operator.get_webhook_count() == 7
    assert machine_operator.get_webhook_names()[0] == "v0.starlingx.io"


def test_missing_configuration_and_null_webhooks():
    """An absent configuration gives None, and a configuration whose webhooks field is null has no entries."""
    output = KubectlGetWebhookConfigurationsOutput(VALIDATING_LIST)
    assert output.get_webhook_configuration("absent") is None
    assert output.get_webhook_configuration("no-entries").get_webhook_count() == 0
    assert KubectlGetWebhookConfigurationsOutput('{"kind": "List", "items": []}').get_webhook_configurations() == []


def test_missing_items_and_missing_webhooks_keys():
    """A List without items has no configurations, and a configuration without a webhooks key has no entries."""
    assert KubectlGetWebhookConfigurationsOutput('{"kind": "List"}').get_webhook_configurations() == []
    output = KubectlGetWebhookConfigurationsOutput('{"kind": "List", "items": [{"metadata": {"name": "bare"}}]}')
    assert output.get_webhook_configuration("bare").get_webhook_count() == 0


def test_output_that_is_not_json_raises():
    """Output that is not JSON fails instead of being read as 'no configurations'."""
    with pytest.raises(ValueError):
        KubectlGetWebhookConfigurationsOutput("error: the server doesn't have a resource type")


@pytest.mark.parametrize("method, resource", [("get_validating_webhook_configurations", "validatingwebhookconfigurations"), ("get_mutating_webhook_configurations", "mutatingwebhookconfigurations")])
def test_keywords_read_the_resource_as_json(connection: NonCallableMock, method: str, resource: str):
    """Each keyword lists its resource type as JSON with the configured kubeconfig and returns the parsed output."""
    connection.send.return_value = VALIDATING_LIST.splitlines()
    output = getattr(KubectlGetWebhookConfigurationsKeywords(connection, "/config"), method)()
    assert connection.send.call_args.args[0] == f"export KUBECONFIG=/config;kubectl get {resource} -o json"
    assert output.get_webhook_configuration("machine-operator-validating").get_webhook_count() == 7


def test_keywords_fail_on_a_failed_command(connection: NonCallableMock):
    """A failed kubectl command fails the keyword before any output is parsed."""
    connection.send.return_value = ["error: connection refused"]
    connection.get_return_code.return_value = 1
    with pytest.raises(AssertionError):
        KubectlGetWebhookConfigurationsKeywords(connection, "/config").get_validating_webhook_configurations()
