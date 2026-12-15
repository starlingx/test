from keywords.linux.systemctl.object.systemctl_unit_file_state_enum import SystemCTLUnitFileState


class SystemCTLUnitFileObject:
    """Represents one row of 'systemctl list-unit-files'."""

    def __init__(self, unit_name: str, state: SystemCTLUnitFileState, preset: str):
        """Constructor.

        Args:
            unit_name (str): Unit file name (for example 'barbican-api.service').
            state (SystemCTLUnitFileState): State of the unit file.
            preset (str): Preset column; empty when the row has none.
        """
        self.unit_name = unit_name
        self.state = state
        self.preset = preset

    def get_unit_name(self) -> str:
        """Get the unit file name.

        Returns:
            str: Unit file name.
        """
        return self.unit_name

    def get_state(self) -> SystemCTLUnitFileState:
        """Get the state of the unit file.

        Returns:
            SystemCTLUnitFileState: State of the unit file.
        """
        return self.state

    def get_preset(self) -> str:
        """Get the preset column.

        Returns:
            str: Preset column; empty when the row has none.
        """
        return self.preset
