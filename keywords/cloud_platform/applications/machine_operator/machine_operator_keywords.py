from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from framework.validation.validation_response import ValidationResponse
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.helm.helm_release_keywords import HelmReleaseKeywords
from keywords.cloud_platform.helm.objects.helm_release_object import HelmReleaseObject
from keywords.k8s.namespace.kubectl_create_namespace_keywords import KubectlCreateNamespacesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject
from keywords.k8s.rollout.kubectl_rollout_status_keywords import KubectlRolloutStatusKeywords

# Operator components; each has an image named machine-operator-<component> and values under <component>.image
COMPONENTS = ["controller", "daemon", "webhook"]

# Replicas of the controller Deployment in the machine-operator chart
CONTROLLER_REPLICAS = 1

# Value of the 'component' label on the controller pods, as set by the machine-operator chart
CONTROLLER_COMPONENT_LABEL = "controller-manager"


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
            timeout (int): Maximum wait in seconds for the rollout and for the pods to be ready.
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
