"""nfv-vim log lines about one instance, with the recovery decisions nfv-vim made."""

import re
from typing import List, Union

from keywords.cloud_platform.nfv.objects.nfv_vim_log_entry_object import NfvVimLogEntryObject

# timestamp, host, thread ('VIM_Thread[ 1234]'), level, source ('file.py.123'), message
_LINE_PATTERN = re.compile(r"^(\S+)\s+(\S+)\s+\S+\[\s*\d+\]\s+(\S+)\s+(\S+\.py\.\d+)\s+(.*)$")


class NfvVimInstanceLogOutput:
    """nfv-vim log lines that name one instance.

    nfv-vim logs a recovery it starts itself as
    'Attempt recovery of instance <name> by <method>, ...', and a recovery it
    declines as 'Recovery of instance <name> by <method> is skipped ...'.
    An action requested through the compute API by another service (for
    example a stop or start sent by an instance HA service) is logged as
    'Instance action allowed for <name>, action_type=<type>'.
    When a host fails, nfv-vim logs 'Evacuate instance <name>.' for each
    instance it moves, then 'Evacuate of instance <name> from host <host> succeeded.'.
    """

    def __init__(self, raw_output: Union[str, List[str]], instance_name: str) -> None:
        """Parse the log lines.

        Args:
            raw_output (Union[str, List[str]]): Log lines that contain the instance name.
            instance_name (str): Instance name the lines were selected by.
        """
        lines = raw_output.splitlines() if isinstance(raw_output, str) else "".join(raw_output).splitlines()
        self.instance_name = instance_name
        self.entries: List[NfvVimLogEntryObject] = []
        for line in lines:
            match = _LINE_PATTERN.match(line.strip())
            if not match:
                continue
            entry = NfvVimLogEntryObject()
            entry.set_timestamp(match.group(1))
            entry.set_host_name(match.group(2))
            entry.set_level(match.group(3))
            entry.set_source(match.group(4))
            entry.set_message(match.group(5))
            self.entries.append(entry)

    def get_entries(self) -> List[NfvVimLogEntryObject]:
        """Get every parsed line, in log order.

        Returns:
            List[NfvVimLogEntryObject]: Parsed lines.
        """
        return self.entries

    def get_recovery_attempts(self) -> List[NfvVimLogEntryObject]:
        """Get the recoveries nfv-vim started itself for the instance.

        Returns:
            List[NfvVimLogEntryObject]: 'Attempt recovery of instance <name> by <method>' lines.
        """
        prefix = f"Attempt recovery of instance {self.instance_name} by "
        return [entry for entry in self.entries if entry.get_message().startswith(prefix)]

    def get_recovery_skips(self) -> List[NfvVimLogEntryObject]:
        """Get the recoveries nfv-vim declined for the instance.

        Returns:
            List[NfvVimLogEntryObject]: 'Recovery of instance <name> by <method> is skipped' lines.
        """
        prefix = f"Recovery of instance {self.instance_name} by "
        return [entry for entry in self.entries if entry.get_message().startswith(prefix) and " is skipped " in entry.get_message()]

    def get_recovery_methods(self) -> List[str]:
        """Get the method of each recovery nfv-vim started, in log order.

        Returns:
            List[str]: Methods, e.g. ['reboot'].
        """
        prefix = f"Attempt recovery of instance {self.instance_name} by "
        return [entry.get_message()[len(prefix) :].split(",", 1)[0] for entry in self.get_recovery_attempts()]

    def get_allowed_action_types(self) -> List[str]:
        """Get the compute API actions nfv-vim allowed for the instance, in log order.

        Returns:
            List[str]: Action types, e.g. ['stop', 'start'].
        """
        prefix = f"Instance action allowed for {self.instance_name}, action_type="
        return [entry.get_message()[len(prefix) :].strip() for entry in self.entries if entry.get_message().startswith(prefix)]

    def get_evacuation_starts(self) -> List[NfvVimLogEntryObject]:
        """Get the evacuations nfv-vim started for the instance, after its host failed.

        Returns:
            List[NfvVimLogEntryObject]: 'Evacuate instance <name>.' lines.
        """
        message = f"Evacuate instance {self.instance_name}."
        return [entry for entry in self.entries if entry.get_message() == message]

    def get_evacuation_successes(self) -> List[NfvVimLogEntryObject]:
        """Get the evacuations of the instance that nfv-vim reported as succeeded.

        Returns:
            List[NfvVimLogEntryObject]: 'Evacuate of instance <name> from host <host> succeeded.' lines.
        """
        prefix = f"Evacuate of instance {self.instance_name} from host "
        return [entry for entry in self.entries if entry.get_message().startswith(prefix) and entry.get_message().endswith(" succeeded.")]

    def is_evacuated(self) -> bool:
        """Check whether nfv-vim reported a successful evacuation of the instance.

        Returns:
            bool: True if at least one evacuation succeeded.
        """
        return len(self.get_evacuation_successes()) > 0

    def is_recovery_attempted(self) -> bool:
        """Check whether nfv-vim started a recovery of the instance.

        Returns:
            bool: True if at least one 'Attempt recovery' line is present.
        """
        return len(self.get_recovery_attempts()) > 0

    def __str__(self) -> str:
        """Return a summary.

        Returns:
            str: Instance name, recovery methods and allowed actions.
        """
        return f"NfvVimInstanceLogOutput(instance={self.instance_name}, lines={len(self.entries)}, recovery_methods={self.get_recovery_methods()}, allowed_actions={self.get_allowed_action_types()}, evacuated={self.is_evacuated()})"
