from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_not_equals
from framework.validation.validation_response import ValidationResponse
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.helm.helm_release_keywords import HelmReleaseKeywords
from keywords.cloud_platform.helm.objects.helm_release_object import HelmReleaseObject
from keywords.k8s.crd.kubectl_get_crd_keywords import KubectlGetCrdKeywords
from keywords.k8s.namespace.kubectl_create_namespace_keywords import KubectlCreateNamespacesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.kubectl_wait_pod_keywords import KubectlWaitPodKeywords
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject
from keywords.k8s.rollout.kubectl_rollout_status_keywords import KubectlRolloutStatusKeywords
from keywords.k8s.webhook.kubectl_get_webhook_configurations_keywords import KubectlGetWebhookConfigurationsKeywords
from keywords.k8s.webhook.object.kubectl_webhook_configuration_object import KubectlWebhookConfigurationObject

# Operator components; each has an image named machine-operator-<component> and values under <component>.image
COMPONENTS = ["controller", "daemon", "webhook"]

# Replicas of the controller Deployment in the machine-operator chart
CONTROLLER_REPLICAS = 1

# Value of the 'component' label on the controller pods, as set by the machine-operator chart
CONTROLLER_COMPONENT_LABEL = "controller-manager"

# CRDs the machine-operator chart registers
EXPECTED_CRDS = [
    "fileconfigs.starlingx.io",
    "kernelconfigs.starlingx.io",
    "machineconfigs.starlingx.io",
    "machineprofiles.starlingx.io",
    "networkconfigs.starlingx.io",
    "serviceconfigs.starlingx.io",
    "tuningconfigs.starlingx.io",
]

# Number of webhook entries in the chart's validating and mutating webhook configurations
VALIDATING_WEBHOOK_COUNT = 7
MUTATING_WEBHOOK_COUNT = 1


class MachineOperatorKeywords(BaseKeyword):
    """Keywords to install the Machine Operator with Helm from an OCI chart, and to check it is running.

    The chart and images are pulled anonymously, so the registry project must be public. Helm runs as
    the SSH user with the configured KUBECONFIG.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.app_config = ConfigurationManager.get_app_config()
        self.helm_keywords = HelmReleaseKeywords(ssh_connection)

    def require_install_config(self) -> None:
        """Check the app config has everything the install needs.

        The chart and image settings have no defaults in the public repository, so a lab's app
        config file must set them.

        Raises:
            KeywordException: If a setting is missing or the chart reference is not an oci:// reference.
        """
        settings = {
            "machine_operator_chart_ref": self.app_config.get_machine_operator_chart_ref(),
            "machine_operator_chart_version": self.app_config.get_machine_operator_chart_version(),
            "machine_operator_image_registry": self.app_config.get_machine_operator_image_registry(),
            "machine_operator_image_tag": self.app_config.get_machine_operator_image_tag(),
        }
        missing = [key for key, value in settings.items() if not value]
        if missing:
            raise KeywordException(f"Machine Operator install settings are missing: {', '.join(missing)}. Set them in the app config file (--app_config_file).")
        if not settings["machine_operator_chart_ref"].startswith("oci://"):
            raise KeywordException(f"machine_operator_chart_ref must be an oci:// reference, got '{settings['machine_operator_chart_ref']}'")

    def get_release(self) -> HelmReleaseObject | None:
        """Get the Machine Operator Helm release.

        Returns:
            HelmReleaseObject | None: The release, or None if it is not installed.
        """
        helm_list = self.helm_keywords.get_helm_list(self.app_config.get_machine_operator_namespace(), as_sudo=False)
        return helm_list.get_release(self.app_config.get_machine_operator_release_name())

    def is_installed(self) -> bool:
        """Check whether the Machine Operator Helm release is installed.

        Returns:
            bool: True if the release is present in any active state.
        """
        return self.get_release() is not None

    def build_set_values(self) -> dict:
        """Build the Helm image values from config: repository, tag and pull policy per component.

        They are passed with --set-string, so a tag such as '20250101' stays a string.

        Returns:
            dict: Helm value paths mapped to values.
        """
        registry = self.app_config.get_machine_operator_image_registry()
        tag = self.app_config.get_machine_operator_image_tag()
        values = {}
        for component in COMPONENTS:
            values[f"{component}.image.repository"] = f"{registry}/machine-operator-{component}"
            values[f"{component}.image.tag"] = tag
            values[f"{component}.image.pullPolicy"] = "Always"
        return values

    def install(self, timeout: int = 300) -> HelmReleaseObject | None:
        """Install or upgrade the Machine Operator. Does not uninstall anything.

        Checks the install settings, creates the namespace if absent and runs
        'helm upgrade --install --wait'. An existing release is logged and upgraded.

        Args:
            timeout (int): Helm --wait timeout in seconds. Defaults to 300.

        Returns:
            HelmReleaseObject | None: The release after the install.
        """
        self.require_install_config()
        release_name = self.app_config.get_machine_operator_release_name()
        namespace = self.app_config.get_machine_operator_namespace()

        existing = self.get_release()
        if existing:
            get_logger().log_warning(f"Release already present: {existing}. Running helm upgrade --install.")
        else:
            get_logger().log_info(f"Release '{release_name}' not present: fresh install")

        KubectlCreateNamespacesKeywords(self.ssh_connection).create_namespace_if_absent(namespace)
        self.helm_keywords.helm_upgrade_install(
            release_name,
            self.app_config.get_machine_operator_chart_ref(),
            namespace,
            create_namespace=True,
            version=self.app_config.get_machine_operator_chart_version(),
            set_string_values=self.build_set_values(),
            wait=True,
            timeout=timeout,
            as_sudo=False,
        )

        installed = self.get_release()
        get_logger().log_info(f"Release after install: {installed}")
        return installed

    def install_if_not_deployed(self) -> None:
        """Install the Machine Operator if its release is absent, or repair it if it is not deployed.

        A release that is deployed is left as it is. A release in another state, for example failed
        or pending-upgrade, is upgraded in place with helm upgrade --install.
        """
        release = self.get_release()
        if release is None:
            get_logger().log_info(f"Release '{self.app_config.get_machine_operator_release_name()}' not present: installing")
            self.install()
        elif release.get_status() != "deployed":
            get_logger().log_warning(f"Release is not deployed: {release}. Repairing with helm upgrade --install.")
            self.install()
        else:
            get_logger().log_info(f"Release is deployed: {release}")

    def uninstall_if_present(self) -> None:
        """Uninstall the Machine Operator Helm release if it is present.

        Only the release is removed. The namespace and the CRDs the chart installed are left in place.
        """
        if not self.is_installed():
            get_logger().log_info(f"Release '{self.app_config.get_machine_operator_release_name()}' not present: nothing to uninstall")
            return
        self.helm_keywords.helm_uninstall(self.app_config.get_machine_operator_release_name(), self.app_config.get_machine_operator_namespace(), as_sudo=False)

    def get_controller_pods(self) -> list[KubectlPodObject]:
        """Get the controller pods of the release, selected by the labels the chart sets on them.

        Returns:
            list[KubectlPodObject]: The controller pods.
        """
        label = f"app.kubernetes.io/instance={self.app_config.get_machine_operator_release_name()},component={CONTROLLER_COMPONENT_LABEL}"
        return KubectlGetPodsKeywords(self.ssh_connection).get_pods_json(namespace=self.app_config.get_machine_operator_namespace(), label=label).get_pods()

    def wait_for_controller_ready(self, timeout: int = 120) -> None:
        """Wait until the controller Deployment has rolled out and its pods are ready, then check they have no restarts.

        Args:
            timeout (int): Maximum wait in seconds, applied to the rollout and to the pod readiness wait separately.
        """
        namespace = self.app_config.get_machine_operator_namespace()
        deployment = f"{self.app_config.get_machine_operator_release_name()}-controller"
        KubectlRolloutStatusKeywords(self.ssh_connection).wait_for_deployment_rollout(namespace, deployment, timeout)

        # After a rollout, pods of the old ReplicaSet can still be listed while they terminate, so wait
        # until exactly the expected number of controller pods is listed and all of them are ready.
        pods = validate_equals_with_retry(
            self._read_controller_readiness,
            [True] * CONTROLLER_REPLICAS,
            f"{deployment} has {CONTROLLER_REPLICAS} ready pod(s)",
            timeout=timeout,
            polling_sleep_time=10,
        )
        for pod in pods:
            validate_equals(pod.get_restart_count(), 0, f"Pod {pod.get_name()} has no restarts")

    def _read_controller_readiness(self) -> ValidationResponse:
        """Read the controller pods for a retry loop.

        Returns:
            ValidationResponse: The readiness of each pod, to validate, and the pods themselves, to return.
        """
        pods = self.get_controller_pods()
        return ValidationResponse([pod.is_ready() for pod in pods], pods)

    def wait_for_agent_ready(self, timeout: int = 120) -> None:
        """Wait until the agent DaemonSet has a ready pod of its current rollout on every eligible node, then check they have no restarts.

        Eligible nodes are the ones the DaemonSet can schedule on, as worked out by
        KubectlWaitPodKeywords.wait_for_daemonset_pods_ready from its node selector and tolerations.
        The restart counts come from the same observation that found the pods ready.

        Args:
            timeout (int): Maximum wait in seconds for the agent pods to be ready.
        """
        daemonset = f"{self.app_config.get_machine_operator_release_name()}-daemon"
        ready_pods = KubectlWaitPodKeywords(self.ssh_connection).wait_for_daemonset_pods_ready(self.app_config.get_machine_operator_namespace(), daemonset, timeout=timeout)
        get_logger().log_info(f"{daemonset} has ready pods on nodes {ready_pods.get_node_names()}")
        for pod in ready_pods.get_pods():
            validate_equals(pod.get_restart_count(), 0, f"Pod {pod.get_name()} on {pod.get_node()} has no restarts")

    def get_missing_crds(self) -> list[str]:
        """Get the Machine Operator CRDs that are not registered.

        Returns:
            list[str]: Names of the expected CRDs that are missing. Empty when all are registered.
        """
        crds = KubectlGetCrdKeywords(self.ssh_connection).get_crds()
        return [crd for crd in EXPECTED_CRDS if not crds.is_crd_present(crd)]

    def validate_crds_registered(self) -> None:
        """Check that all the CRDs the chart registers are present."""
        validate_equals(self.get_missing_crds(), [], f"All {len(EXPECTED_CRDS)} Machine Operator CRDs are registered")

    def wait_for_webhooks_ready(self, timeout: int = 120) -> None:
        """Wait until the webhook server Deployment has rolled out, then check both webhook configurations and their entries.

        The configurations are created with the release, so they are read once, without a retry.

        Args:
            timeout (int): Maximum wait in seconds for the rollout.
        """
        release = self.app_config.get_machine_operator_release_name()
        KubectlRolloutStatusKeywords(self.ssh_connection).wait_for_deployment_rollout(self.app_config.get_machine_operator_namespace(), f"{release}-webhook", timeout)

        webhook_keywords = KubectlGetWebhookConfigurationsKeywords(self.ssh_connection)
        self._validate_webhook_configuration(webhook_keywords.get_validating_webhook_configurations().get_webhook_configuration(f"{release}-validating"), f"{release}-validating", VALIDATING_WEBHOOK_COUNT)
        self._validate_webhook_configuration(webhook_keywords.get_mutating_webhook_configurations().get_webhook_configuration(f"{release}-mutating"), f"{release}-mutating", MUTATING_WEBHOOK_COUNT)

    def _validate_webhook_configuration(self, configuration: KubectlWebhookConfigurationObject | None, name: str, expected_count: int) -> None:
        """Check a webhook configuration exists and has the expected number of entries.

        Args:
            configuration (KubectlWebhookConfigurationObject | None): The configuration, or None if it was not listed.
            name (str): Configuration name, for the messages.
            expected_count (int): Number of webhook entries it must have.
        """
        validate_not_equals(configuration, None, f"Webhook configuration {name} exists")
        validate_equals(configuration.get_webhook_count(), expected_count, f"Webhook configuration {name} has {expected_count} webhook entries")
