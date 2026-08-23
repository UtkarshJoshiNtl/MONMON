"""Smoke tests for VisageApp — dashboard mounting, refresh, and widget composition."""

import json

import pytest
from textual.widgets import Header, Footer

from visage.app import VisageApp
from visage.config import VisageConfig
from visage.widgets.battery import BatteryWidget
from visage.widgets.cpu import CpuWidget
from visage.widgets.docker import DockerWidget
from visage.widgets.memory import MemoryWidget
from visage.widgets.disk import DiskWidget
from visage.widgets.network import NetworkWidget
from visage.widgets.gpu import GpuWidget
from visage.widgets.processes import ProcessesWidget
from visage.widgets.psi import PsiWidget
from visage.widgets.sensors import SensorsWidget


async def _run_app(cfg: VisageConfig, actions=None):
    app = VisageApp()
    app._cfg = cfg
    async with app.run_test() as pilot:
        await pilot.pause()
        if actions:
            for action in actions:
                action(app)
                await pilot.pause()
    return app


@pytest.mark.asyncio
async def test_full_dashboard_mounts():
    """Test that all enabled widgets mount without crashing."""
    cfg = VisageConfig.defaults()
    app = VisageApp()
    app._cfg = cfg
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.query_one(Header)
        assert app.query_one(Footer)
        for widget_cls in [CpuWidget, MemoryWidget, NetworkWidget, DiskWidget, GpuWidget, ProcessesWidget]:
            assert app.query(widget_cls)


@pytest.mark.asyncio
async def test_only_cpu_enabled_mounts_without_crash():
    """Test that a minimal widget configuration mounts."""
    cfg = VisageConfig.defaults()
    cfg.enabled_widgets = ["cpu"]
    cfg.widget_order = ["cpu"]
    app = VisageApp()
    app._cfg = cfg
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.query_one(CpuWidget)
        assert not app.query(MemoryWidget)
        assert not app.query(DiskWidget)
        assert not app.query(NetworkWidget)
        assert not app.query(GpuWidget)


@pytest.mark.asyncio
async def test_gpu_disabled_mounts_without_crash():
    """Test that disabling GPU doesn't crash."""
    cfg = VisageConfig.defaults()
    cfg.enabled_widgets = ["cpu", "memory", "network", "disk"]
    cfg.widget_order = ["cpu", "memory", "network", "disk"]
    app = VisageApp()
    app._cfg = cfg
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.query_one(CpuWidget)
        assert app.query_one(MemoryWidget)
        assert app.query_one(DiskWidget)
        assert app.query_one(NetworkWidget)
        assert not app.query(GpuWidget)


@pytest.mark.asyncio
async def test_refresh_cycle_after_mount():
    """Test that the refresh cycle starts and doesn't crash."""
    cfg = VisageConfig.defaults()
    await _run_app(cfg)


@pytest.mark.asyncio
async def test_increase_speed():
    """Test that increasing refresh speed works."""
    cfg = VisageConfig.defaults()
    cfg.refresh_interval = 2.0
    
    def increase(app):
        original_interval = app._interval
        app.action_increase_speed()
        assert app._interval < original_interval
    
    await _run_app(cfg, actions=[increase])


@pytest.mark.asyncio
async def test_decrease_speed():
    """Test that decreasing refresh speed works."""
    cfg = VisageConfig.defaults()
    cfg.refresh_interval = 1.0
    
    def decrease(app):
        original_interval = app._interval
        app.action_decrease_speed()
        assert app._interval > original_interval
    
    await _run_app(cfg, actions=[decrease])


ALL_WIDGET_CLASSES = [
    CpuWidget, MemoryWidget, DiskWidget, NetworkWidget, GpuWidget,
    PsiWidget, SensorsWidget, BatteryWidget, DockerWidget, ProcessesWidget,
]


@pytest.mark.asyncio
async def test_all_widgets_mount_without_crash():
    """Every widget class must remain mountable via config — demoted, not removed."""
    cfg = VisageConfig.defaults()
    cfg.enabled_widgets = [
        "cpu", "memory", "disk", "network", "gpu",
        "psi", "sensors", "battery", "docker", "processes",
    ]
    cfg.widget_order = list(cfg.enabled_widgets)
    app = VisageApp()
    app._cfg = cfg
    async with app.run_test() as pilot:
        await pilot.pause()
        for widget_cls in ALL_WIDGET_CLASSES:
            assert app.query(widget_cls), f"{widget_cls.__name__} did not mount"


@pytest.mark.asyncio
async def test_cycle_theme_wraps_and_applies():
    """Theme cycling must advance through all themes and wrap around."""
    cfg = VisageConfig.defaults()
    cfg.theme = "default"

    def cycle_twice(app):
        n = len(app._theme_names)
        assert n > 0, "theme list must not be empty"
        start = app._theme_idx
        app.action_cycle_theme()
        assert app._theme_idx == (start + 1) % n
        app.action_cycle_theme()
        assert app._theme_idx == (start + 2) % n

    await _run_app(cfg, actions=[cycle_twice])


@pytest.mark.asyncio
async def test_configured_theme_sets_initial_index(tmp_path):
    """A configured theme name must position the cycle at that theme."""
    from visage.theme import list_themes

    names = list_themes()
    if len(names) < 2:
        pytest.skip("need multiple themes")
    cfg_file = tmp_path / "visage.json"
    cfg_file.write_text(json.dumps({"theme": names[1]}))
    app = VisageApp(config_path=str(cfg_file))
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._theme_idx == 1
