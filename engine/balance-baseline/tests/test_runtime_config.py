from pathlib import Path
import sys

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from src.runtime_config import load_runtime_config


def test_cpu_production_defaults():
    config_dir = ENGINE / 'config'
    cpu = load_runtime_config(config_dir, 'cpu')
    assert cpu['ocr']['experimental_screen_profiles'] is True
    assert cpu['video']['experimental_audio_windows'] is True
    assert cpu['stability']['silent_eof_min_seconds'] == 1.8
    assert cpu['time']['opening_allowed_years'] == [2026, 2027]
    assert cpu['stability']['stable_seconds'] == 3.0


def test_explicit_config_and_cuda_keep_base_behavior():
    config_dir = ENGINE / 'config'
    explicit = load_runtime_config(config_dir, 'cpu', config_dir / 'default.yaml')
    assert explicit == load_runtime_config(config_dir, 'cuda')
    assert explicit['ocr']['experimental_screen_tracking'] is False
    assert explicit['video']['experimental_audio_windows'] is False


if __name__ == '__main__':
    test_cpu_production_defaults()
    test_explicit_config_and_cuda_keep_base_behavior()
    print('Runtime config checks passed')
