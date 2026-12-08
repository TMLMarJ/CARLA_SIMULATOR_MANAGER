from world_configurations.capture import ConfigurationCapture
from world_configurations.paths import normalize_configuration_path
from world_configurations.loader import ConfigurationLoader
from world_configurations.restorer import ConfigurationRestorer
from world_configurations.serialization import ConfigurationSerializer
from world_configurations.validation import ConfigurationValidator
from world_configurations.cleaner import WorldCleaner

import carla


class ConfigurationManager:
    def __init__(self, world_cleaner=None):
        self.capture = ConfigurationCapture()
        self.validator = ConfigurationValidator()
        self.serializer = ConfigurationSerializer()
        self.loader = ConfigurationLoader(self.serializer, self.validator)
        self.restorer = ConfigurationRestorer(
            self.loader,
            self.serializer,
            self.validator,
            world_cleaner or WorldCleaner(),
            carla,
        )

    def save(self, world, database, internal_actor_ids, name, path,
             file_format, synchronize, cancel_check=None,
             server_version=None):
        target = normalize_configuration_path(path, file_format)
        sync_report = synchronize(
            world,
            reason="before_save",
            publish=False,
        )
        document = self.capture.capture(
            world,
            database,
            name,
            internal_actor_ids=internal_actor_ids,
            sync_report=sync_report,
            server_version=server_version,
        )
        self.validator.validate(document)
        if cancel_check is not None and cancel_check():
            raise RuntimeError("Configuration save cancelled during disconnect.")
        file_result = self.serializer.write_atomic(
            document,
            target,
            file_format,
        )
        report = document.capture_report
        return {
            "success": True,
            "name": document.metadata.name,
            "path": file_result["path"],
            "format": file_result["format"],
            "bytes": file_result["bytes"],
            "saved": report.saved,
            "partial": report.partial,
            "skipped_external": report.skipped_external,
            "skipped_unsupported": report.skipped_unsupported,
            "skipped_dependency": report.skipped_dependency,
            "skipped_runtime_only": report.skipped_runtime_only,
            "skipped_unrestorable": report.skipped_unrestorable,
            "skipped_internal": report.skipped_internal,
            "skipped_infrastructure": report.skipped_infrastructure,
            "warnings": list(report.warnings),
            "errors": list(report.errors),
        }

    def prepare_load(self, path, world, available_maps, blueprint_library,
                     server_version=None):
        return self.loader.prepare(
            path,
            world,
            available_maps,
            blueprint_library,
            server_version=server_version,
        )

    def execute_load(self, plan, confirmed, world, database,
                     blueprint_library, available_maps, server_version,
                     internal_actor_ids, before_clear, change_world,
                     apply_world_settings, restore_control, synchronize):
        return self.restorer.execute(
            plan,
            confirmed,
            world,
            database,
            blueprint_library,
            available_maps,
            server_version,
            internal_actor_ids,
            before_clear,
            change_world,
            apply_world_settings,
            restore_control,
            synchronize,
        )
