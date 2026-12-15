from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than, validate_not_equals
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.sm.sm_keywords import SMKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.ca_certificate.system_ca_certificate_keywords import SystemCaCertificatesKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.ldap.ldap_keywords import LdapKeywords
from keywords.openssl.openssl_keywords import OpenSSLKeywords
from keywords.openstack.openstack.token.openstack_token_keywords import OpenstackTokenKeywords
from keywords.openstack.openstack.user.openstack_user_keywords import OpenstackUserListKeywords

CERT_ALARM_SERVICE_NAME = "cert-alarm"


@mark.p3
def test_sm_keystone_authentication_and_password_change(request: FixtureRequest):
    """Verify keystone issues tokens, and a user's password change takes effect.

    Preconditions:
        - None

    Setup:
        - Create a keystone test user with the admin role on the admin project

    Test Steps:
        1. Verify an admin token is issued and 'system host-list' lists the hosts
        2. Verify the test user gets a token with its first password
        3. Change the password and verify the first password is refused and the second one gives a token
        4. Delete the user and verify it is gone

    Teardown:
        - Delete the test user if it is still there

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    user_keywords = OpenstackUserListKeywords(ssh_connection)
    token_keywords = OpenstackTokenKeywords(ssh_connection)
    username = "sm-keystone-test-user"
    first_password = "SmKeystone#Test1"
    second_password = "SmKeystone#Test2"

    def delete_test_user() -> None:
        get_logger().log_teardown_step("Delete the test user if it is still there")
        if user_keywords.is_user_present(username):
            user_keywords.delete_user(username)

    request.addfinalizer(delete_test_user)

    get_logger().log_test_case_step("Verify an admin token is issued and the hosts are listed")
    validate_not_equals(token_keywords.get_auth_token(), "", "An admin token is issued")
    validate_greater_than(len(SystemHostListKeywords(ssh_connection).get_system_host_list().get_hosts()), 0, "system host-list lists the hosts")

    get_logger().log_setup_step("Create the test user with the admin role")
    user_keywords.create_user(username, first_password)
    user_keywords.add_role(username, "admin", "admin")

    get_logger().log_test_case_step("Verify the user gets a token with its first password")
    validate_equals(token_keywords.can_issue_token(username, first_password), True, "Token with the first password")

    get_logger().log_test_case_step("Change the password and verify only the new one works")
    user_keywords.set_password(username, second_password)
    validate_equals(token_keywords.can_issue_token(username, first_password), False, "The first password is refused after the change")
    validate_equals(token_keywords.can_issue_token(username, second_password), True, "Token with the second password")

    get_logger().log_test_case_step("Delete the user and verify it is gone")
    user_keywords.delete_user(username)
    validate_equals(user_keywords.is_user_present(username), False, "The user is deleted")


@mark.p3
def test_sm_ldap_user_lifecycle(request: FixtureRequest):
    """Verify an LDAP user can be created, log in, change its password and be deleted.

    Preconditions:
        - None

    Setup:
        - None

    Test Steps:
        1. Create an LDAP user with a first password and verify the system resolves it
        2. Verify the user can log in over SSH with the first password
        3. Change the password as the user (bound with the first password) and verify LDAP refuses the first password
           and the user logs in with the second one
        4. Delete the user and verify the system no longer resolves it

    Teardown:
        - Delete the LDAP user if it is still there and remove its home directory

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    ldap_keywords = LdapKeywords(ssh_connection, ConfigurationManager.get_lab_config().get_admin_credentials().get_password())
    username = "smldaptestuser"
    first_password = "SmLdap#Test1x"
    second_password = "SmLdap#Test2y"

    def delete_ldap_user() -> None:
        get_logger().log_teardown_step("Delete the LDAP user if it is still there and remove its home directory")
        if ldap_keywords.is_user_resolvable(username):
            ldap_keywords.delete_user(username)
        ldap_keywords.remove_home_directory(username)

    request.addfinalizer(delete_ldap_user)

    get_logger().log_test_case_step("Create the LDAP user and verify the system resolves it")
    ldap_keywords.create_user(username, first_password)
    validate_equals(ldap_keywords.is_user_resolvable(username), True, f"{username} is resolved")

    get_logger().log_test_case_step("Verify the user logs in over SSH with the first password")
    validate_equals(ldap_keywords.can_log_in_over_ssh(username, first_password), True, "SSH login with the first password")

    get_logger().log_test_case_step("Change the password as the user and verify only the new one works")
    validate_equals(ldap_keywords.change_own_password(username, first_password, second_password), True, "The user changes its password")
    validate_equals(ldap_keywords.is_password_valid(username, first_password), False, "LDAP refuses the first password after the change")
    validate_equals(ldap_keywords.can_log_in_over_ssh(username, second_password), True, "SSH login with the second password")

    get_logger().log_test_case_step("Delete the user and verify it is no longer resolved")
    ldap_keywords.delete_user(username)
    validate_equals(ldap_keywords.is_user_resolvable(username), False, f"{username} is no longer resolved")


@mark.p3
def test_sm_cert_alarm_raises_and_clears_the_expired_certificate_alarm(request: FixtureRequest):
    """Verify cert-alarm raises alarm 500.210 for an expired trusted CA certificate and clears it once the certificate is gone.

    Preconditions:
        - None

    Setup:
        - Create a CA certificate that expires two minutes later and install it as a trusted CA

    Test Steps:
        1. Wait until the certificate has expired and restart cert-alarm
        2. Verify alarm 500.210 is raised for the certificate
        3. Uninstall the certificate and restart cert-alarm
        4. Verify alarm 500.210 is cleared

    Teardown:
        - Uninstall the certificate if it is still installed, remove the files and restart cert-alarm

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    openssl_keywords = OpenSSLKeywords(ssh_connection)
    ca_certificate_keywords = SystemCaCertificatesKeywords(ssh_connection)
    alarm_keywords = AlarmListKeywords(ssh_connection)
    sm_keywords = SMKeywords(ssh_connection)
    key_path = "/tmp/sm-expiring-ca.key"
    cert_path = "/tmp/sm-expiring-ca.crt"
    installed = {"uuid": ""}

    def remove_certificate() -> None:
        get_logger().log_teardown_step("Uninstall the certificate if it is still installed and remove the files")
        if installed["uuid"]:
            ca_certificate_keywords.ca_certificate_uninstall(installed["uuid"])
            sm_keywords.sm_restart(CERT_ALARM_SERVICE_NAME)
        FileKeywords(ssh_connection).delete_file(key_path)
        FileKeywords(ssh_connection).delete_file(cert_path)

    request.addfinalizer(remove_certificate)

    get_logger().log_setup_step("Create a CA certificate that expires two minutes later and install it")
    openssl_keywords.generate_self_signed_ca_certificate_expiring_in(key_path, cert_path, "/CN=sm-expiring-test-ca", 120)
    installed["uuid"] = ca_certificate_keywords.ca_certificate_install(cert_path).get_property_value("uuid")
    validate_not_equals(installed["uuid"], "", "The certificate is installed")
    entity_id = f"system.certificate.mode=ssl_ca.uuid={installed['uuid']}"

    get_logger().log_test_case_step("Wait until the certificate has expired and restart cert-alarm")
    validate_equals_with_retry(lambda: openssl_keywords.is_certificate_expired(cert_path), True, "The certificate has expired", timeout=300, polling_sleep_time=15)
    sm_keywords.sm_restart(CERT_ALARM_SERVICE_NAME)

    get_logger().log_test_case_step("Verify alarm 500.210 is raised for the certificate")
    validate_equals_with_retry(lambda: alarm_keywords.is_alarm_present("500.210", entity_id), True, "Alarm 500.210 is raised for the expired certificate", timeout=300, polling_sleep_time=15)

    get_logger().log_test_case_step("Uninstall the certificate and restart cert-alarm")
    ca_certificate_keywords.ca_certificate_uninstall(installed["uuid"])
    installed["uuid"] = ""
    sm_keywords.sm_restart(CERT_ALARM_SERVICE_NAME)

    get_logger().log_test_case_step("Verify alarm 500.210 is cleared")
    validate_equals_with_retry(lambda: alarm_keywords.is_alarm_present("500.210", entity_id), False, "Alarm 500.210 is cleared", timeout=300, polling_sleep_time=15)
