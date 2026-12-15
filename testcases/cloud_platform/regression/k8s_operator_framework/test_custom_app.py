import requests
from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.rest.ssh_tunnel_rest_client import SSHTunnelRestClient
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_not_none, validate_str_contains
from framework.validation.validation_response import ValidationResponse
from keywords.cloud_platform.helm.helm_keywords import HelmKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.object.system_application_upload_input import SystemApplicationUploadInput
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.service.kubectl_get_service_keywords import KubectlGetServiceKeywords

APP_NAME = "hello-kitty"
APP_VERSION = "0.1.0"
APP_FILE_NAME = "hello-kitty-min-k8s-version.tgz"
APP_CHART_FILE_NAME = "hello-kitty-0.1.0.tgz"
APP_SERVICE_NAME = "hk-hello-kitty-hello-kit"
APP_EXPECTED_CONTENT = "<h3>Hello MONSTER Kitty World!</h3>"
HELM_REPO_DIRS = ["/var/www/pages/helm_charts/starlingx", "/opt/platform/helm_charts/starlingx"]


@mark.p0
def test_launch_app_via_sysinv(request: FixtureRequest):
    """
    Test upload, apply, remove and delete of a custom app via system commands.

    Test Steps:
        - Copy the hello-kitty app tarball to the active controller
        - system application-upload the app (removing it first if present) and check it is uploaded
        - system application-apply the app and check it is applied
        - Get the app service nodePort
        - HTTP GET <oam_floating_ip>:<nodePort> from the automation host
        - Verify the app returns the expected content

    Teardown:
        - system application-remove and application-delete the app
        - Remove the app chart from the starlingx helm repositories

    Args:
        request (FixtureRequest): pytest request fixture, used to register the teardown.
    """
    lab_config = ConfigurationManager.get_lab_config()
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    remote_path = f"/home/{lab_config.get_admin_credentials().get_user_name()}/{APP_FILE_NAME}"

    def teardown():
        get_logger().log_teardown_step(f"Remove and delete {APP_NAME} and its chart from the helm repositories")
        SystemApplicationRemoveKeywords(ssh_connection).cleanup_app_if_present(APP_NAME, force_removal=True, force_deletion=True)
        # 'system application-delete' leaves the app chart in the helm repositories
        HelmKeywords(ssh_connection).remove_file_from_helm_repos(APP_CHART_FILE_NAME, HELM_REPO_DIRS)

    request.addfinalizer(teardown)

    get_logger().log_test_case_step(f"Copy {APP_FILE_NAME} to the active controller")
    FileKeywords(ssh_connection).upload_file(get_stx_resource_path(f"resources/cloud_platform/containers/{APP_FILE_NAME}"), remote_path, overwrite=True)

    get_logger().log_test_case_step(f"Upload {APP_NAME}")
    upload_input = SystemApplicationUploadInput()
    upload_input.set_app_name(APP_NAME)
    upload_input.set_app_version(APP_VERSION)
    upload_input.set_automatic_installation(False)
    upload_input.set_tar_file_path(remote_path)
    upload_input.set_force(True)
    upload_output = SystemApplicationUploadKeywords(ssh_connection).system_application_upload(upload_input)
    validate_equals(upload_output.get_system_application_object().get_status(), SystemApplicationStatusEnum.UPLOADED.value, f"{APP_NAME} status after upload")

    get_logger().log_test_case_step(f"Apply {APP_NAME}")
    apply_output = SystemApplicationApplyKeywords(ssh_connection).system_application_apply(APP_NAME)
    validate_equals(apply_output.get_system_application_object().get_status(), SystemApplicationStatusEnum.APPLIED.value, f"{APP_NAME} status after apply")

    get_logger().log_test_case_step(f"Get nodePort of service {APP_SERVICE_NAME}")
    node_port = KubectlGetServiceKeywords(ssh_connection).get_service_node_port(APP_SERVICE_NAME)
    validate_not_none(node_port, f"nodePort of service {APP_SERVICE_NAME}")

    oam_ip = lab_config.get_floating_ip()
    if lab_config.is_ipv6():
        oam_ip = f"[{oam_ip}]"
    url = f"http://{oam_ip}:{node_port}"

    get_logger().log_test_case_step(f"HTTP GET {url} from the automation host")
    rest_client = SSHTunnelRestClient()

    def get_response() -> ValidationResponse:
        try:
            response = rest_client.get(url)
        except requests.exceptions.RequestException as exception:
            get_logger().log_info(f"GET {url} failed: {exception}")
            return ValidationResponse(-1, None)
        return ValidationResponse(response.get_status_code(), response)

    response = validate_equals_with_retry(get_response, 200, f"{APP_NAME} answers HTTP 200 on {url}", timeout=120, polling_sleep_time=10)

    get_logger().log_test_case_step(f"Verify {APP_NAME} returns the expected content")
    validate_str_contains(response.get_text(), APP_EXPECTED_CONTENT, f"{APP_NAME} response body")
