"""Select the engine's shared default CPU configuration."""

import yaml


def load_runtime_config(config_dir, device, explicit_path=None):
    path = explicit_path if explicit_path is not None else config_dir / "default.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if explicit_path is None and device == "cpu":
        preset = yaml.safe_load((config_dir / "cpu-production.yaml").read_text(encoding="utf-8"))
        for section, overrides in preset.items():
            config[section].update(overrides)
    return config
