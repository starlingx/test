from enum import Enum


class SMPluginType(Enum):
    """Plugin types of the PLUGIN_TYPE column of the SM database table SERVICE_ACTIONS."""

    SYSTEMD_SERVICE = "sysd-service"
    OCF_SCRIPT = "ocf-script"
    LSB_SCRIPT = "lsb-script"
