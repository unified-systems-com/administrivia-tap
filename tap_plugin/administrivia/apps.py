"""Administrivia plugin — TAP administrative pages, panels, and infrastructure."""

from tap_plugins.base import TapPluginConfig


class AdministriviaConfig(TapPluginConfig):
    def ready(self) -> None:
        super().ready()

        # CARES Administrivia panels (req-tap-cares-administrivia-* in
        # tap_cares/specs/spec-tap-cares-administrivia.md).
        from tap_plugin.administrivia.panels.plugin_detail import (
            PluginDetailPanelType,
        )
        from tap_plugin.administrivia.panels.plugin_status import (
            PluginStatusPanelType,
        )
        from tap_plugin.administrivia.panels.plugin_taxonomy import (
            PluginTaxonomyPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.collector_detail import (
            CollectorDetailPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.collector_table import (
            CollectorTablePanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.run_configuration_detail import (
            RunConfigurationDetailPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.run_configuration_editor import (
            RunConfigurationEditorPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.run_configuration_list import (
            RunConfigurationListPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.run_detail import (
            RunDetailPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.schedule_detail import (
            ScheduleDetailPanelType,
        )
        from tap_plugin.administrivia.tap_cares.panels.schedule_table import (
            ScheduleTablePanelType,
        )

        from tap_web.registry import panel_type_registry

        panel_type_registry.register("plugin_status", PluginStatusPanelType)
        # The other half of the plugins page: one plugin in detail, and the type-level
        # graph it declares (req-administrivia-v0-plugin-detail-panel / -taxonomy-panel).
        panel_type_registry.register("plugin_detail", PluginDetailPanelType)
        panel_type_registry.register("plugin_taxonomy", PluginTaxonomyPanelType)
        panel_type_registry.register(
            "cares_collector_table", CollectorTablePanelType
        )
        panel_type_registry.register(
            "cares_collector_detail", CollectorDetailPanelType
        )
        panel_type_registry.register(
            "cares_run_detail", RunDetailPanelType
        )
        panel_type_registry.register(
            "cares_schedule_table", ScheduleTablePanelType
        )
        panel_type_registry.register(
            "cares_schedule_detail", ScheduleDetailPanelType
        )
        # Run configuration surfaces (req-tap-cares-runconfig-web in
        # tap_cares/specs/spec-tap-cares-run-configuration.md).
        panel_type_registry.register("cares_run_configuration_list", RunConfigurationListPanelType)
        panel_type_registry.register("cares_run_configuration_detail", RunConfigurationDetailPanelType)
        panel_type_registry.register("cares_run_configuration_editor", RunConfigurationEditorPanelType)
