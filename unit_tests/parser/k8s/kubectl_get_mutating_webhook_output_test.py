"""Unit tests for KubectlGetMutatingWebhookOutput."""

import json

from keywords.k8s.webhook.object.kubectl_get_mutating_webhook_output import KubectlGetMutatingWebhookOutput

CLUSTER_OUTPUT = json.dumps(
    {
        "apiVersion": "v1",
        "items": [
            {"metadata": {"name": "stx-openbao-agent-injector-cfg"}, "webhooks": [{"name": "vault.hashicorp.com", "clientConfig": {"service": {"name": "stx-openbao-agent-injector-svc", "namespace": "openbao", "path": "/mutate"}}}]},
            {"metadata": {"name": "sva-vault-agent-injector-cfg"}, "webhooks": [{"name": "vault.hashicorp.com", "clientConfig": {"service": {"name": "sva-vault-agent-injector-svc", "namespace": "vault"}}}]},
            {"metadata": {"name": "cert-manager-webhook"}, "webhooks": [{"name": "webhook.cert-manager.io", "clientConfig": {"service": {"name": "cert-manager-webhook", "namespace": "cert-manager"}}}]},
            {"metadata": {"name": "external-hook"}, "webhooks": [{"name": "external.example.io", "clientConfig": {"url": "https://hooks.example.io/mutate"}}]},
        ],
        "kind": "List",
    }
)


def test_each_webhook_reports_the_service_it_calls():
    """A webhook that calls a service reports its namespace and name; one that calls a URL reports none."""
    webhooks = KubectlGetMutatingWebhookOutput(CLUSTER_OUTPUT).get_webhooks()
    assert len(webhooks) == 4
    assert (webhooks[0].get_configuration_name(), webhooks[0].get_service_namespace(), webhooks[0].get_service_name()) == ("stx-openbao-agent-injector-cfg", "openbao", "stx-openbao-agent-injector-svc")
    assert (webhooks[3].get_service_namespace(), webhooks[3].get_service_name()) == ("", "")


def test_configurations_are_selected_by_the_namespace_of_their_service():
    """Only the configurations whose service is in a requested namespace are returned, sorted and unique."""
    output = KubectlGetMutatingWebhookOutput(CLUSTER_OUTPUT)
    assert output.get_configuration_names_targeting(["vault", "openbao"]) == ["stx-openbao-agent-injector-cfg", "sva-vault-agent-injector-cfg"]
    assert output.get_configuration_names_targeting(["vault"]) == ["sva-vault-agent-injector-cfg"]
    assert output.get_configuration_names_targeting(["nothing"]) == []


def test_warning_lines_before_the_json_are_ignored_and_empty_output_has_no_webhooks():
    """A warning before the JSON does not break parsing, and no output gives no webhooks."""
    assert len(KubectlGetMutatingWebhookOutput(["Warning: something deprecated\n", CLUSTER_OUTPUT]).get_webhooks()) == 4
    assert KubectlGetMutatingWebhookOutput([]).get_webhooks() == []
    assert KubectlGetMutatingWebhookOutput(json.dumps({"items": []})).get_webhooks() == []
