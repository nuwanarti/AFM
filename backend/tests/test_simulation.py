from pathlib import Path
import csv
import io
import json
import math
import time
import zipfile

import h5py
import pytest
from pydantic import ValidationError

from afm.engine import ExperimentManager, grid_coordinates
from afm.models import ScanConfig
from afm.physics import contact_force, relax, surface_at, thermal_equilibrium
from afm.storage import RunStore


def wait_until(predicate, timeout=15):
    """Poll a test predicate using monotonic time until it succeeds or the timeout raises
    an assertion. Short sleeps allow the background scan worker to progress.
    """
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > end:
            raise AssertionError("Simulation did not reach the expected state in time")
        time.sleep(0.005)


def experiment(tmp_path, **settings):
    """Run a small deterministic noiseless experiment in a temporary store, wait for its
    worker to exit and return the manager for assertions.
    """
    manager = ExperimentManager(RunStore(tmp_path))
    manager.start(ScanConfig(nx=4, ny=4, speed=1000, noise_nm=0, drift_nm_s=0, **settings))
    manager.worker.join(20)
    assert not manager.worker.is_alive()
    return manager


def test_grid_uses_correct_axes_origins_and_endpoints():
    """Verify independent X/Y dimensions, world-coordinate origins, endpoint inclusion,
    unique pixel IDs and reverse traversal on alternate force-volume rows.
    """
    config = ScanConfig(nx=4, ny=5, width_um=2, height_um=3, origin_x_um=1, origin_y_um=4)
    grid = list(grid_coordinates(config))
    assert len({p[0] for p in grid}) == 20
    assert grid[0][3:] == (1, 4)
    assert grid[4][3:] == (3, 4.75)  # reverse the second line, not another forward increment
    assert max(p[3] for p in grid) == 3
    assert max(p[4] for p in grid) == 7


def test_contact_load_is_monotonic_and_withdrawal_detaches():
    """Verify increasing compression raises force and the adhesive withdrawal branch
    eventually releases the virtual tip.
    """
    forces = [contact_force(x, .2, 35, 2, .6, True)[0] for x in range(20)]
    assert forces == sorted(forces)
    force, _, attached = contact_force(-2, .2, 35, 2, .6, True)
    assert force < 0 and attached
    assert contact_force(-10, .2, 35, 2, .6, True) == (0, 0, False)


def test_thermal_response_has_memory_and_settles():
    """Verify exponential thermal memory approaches equilibrium with longer dwell and
    active heater power raises the probe temperature.
    """
    fast = relax(23, 35, .001, .0016)
    settled = relax(23, 35, .02, .0016)
    assert 23 < fast < settled < 35
    assert settled == pytest.approx(35, abs=.001)
    sample = surface_at("plane", 0, 0)
    assert thermal_equilibrium(sample, 100, False, 0, 35, 150) > 23


@pytest.mark.parametrize("mode", ["single_curve", "force_volume", "contact_raster"])
def test_scan_modes_complete_with_bounded_force_and_retraction(tmp_path, mode):
    """Run each acquisition strategy and check point count, unique coordinates, force
    bounds, height reconstruction and final detachment. Non-raster pixels must contain
    complete approach/hold/retract traces.
    """
    manager = experiment(tmp_path, mode=mode)
    expected = 1 if mode == "single_curve" else 16
    assert manager.state == "completed", manager.message
    assert manager.completed == expected
    assert manager.retraction_verified
    assert not manager.instrument.attached
    assert manager.peak_force < manager.config.max_force_nn
    assert max(abs(p["height_nm"] - p["truth_height_nm"]) for p in manager.points) < 1
    assert len({(p["row"], p["col"]) for p in manager.points}) == expected
    if mode != "contact_raster":
        curve = manager.store.get_curve(manager.run_id, 0)
        assert {"approach", "hold", "retract"} <= {p["phase"] for p in curve["trace"]}
        assert all(p["x_um"] == curve["trace"][0]["x_um"] for p in curve["trace"])


@pytest.mark.parametrize("fault", ["force_spike", "optical_dropout", "z_limit", "communication"])
def test_faults_stop_save_data_and_report_retraction_honestly(tmp_path, fault):
    """Inject each supported fault after four saved pixels, verify fault termination and
    data retention, distinguish unverified communication retraction, and check reset
    recovery.
    """
    manager = experiment(tmp_path, fault=fault, fault_at_percent=25)
    assert manager.state == "fault"
    assert manager.completed == 4
    assert manager.retraction_verified == (fault != "communication")
    run = manager.store.get_run(manager.run_id)
    assert run["status"] == "fault"
    assert len([p for p in run["points"] if p["valid"]]) == 4
    with pytest.raises(ValueError):
        manager.start(ScanConfig())
    manager.control("reset")
    assert manager.state == "idle"
    assert manager.instrument.injected_fault == "none"


def test_pause_retracts_and_stop_preserves_completed_points(tmp_path):
    """Pause a live scan, confirm detached stable progress, resume acquisition, then stop
    and verify saved points survive.
    """
    manager = ExperimentManager(RunStore(tmp_path))
    manager.start(ScanConfig(nx=24, ny=24, speed=100))
    wait_until(lambda: manager.completed >= 2)
    manager.control("pause")
    wait_until(lambda: manager.state == "paused")
    count = manager.completed
    assert not manager.instrument.attached
    time.sleep(.03)
    assert manager.completed == count
    manager.control("resume")
    wait_until(lambda: manager.completed > count)
    manager.control("stop")
    manager.worker.join(10)
    assert manager.state == "stopped"
    assert manager.retraction_verified
    assert manager.store.get_run(manager.run_id)["summary"]["completed"] >= count


def test_passive_mode_and_excitation_sweep(tmp_path):
    """Verify active excitation records three power levels while passive acquisition
    records zero heater power and no active thermal-jump metric.
    """
    active = experiment(tmp_path / "active", mode="single_curve", excitation_sweep=True)
    assert "excitation sweep" in {r["phase"] for r in active.trace}
    assert len({r["power_uw"] for r in active.trace}) == 3
    passive = experiment(tmp_path / "passive", mode="single_curve", thermal_mode="passive")
    assert all(r["power_uw"] == 0 for r in passive.trace)
    assert passive.points[0]["thermal_jump"] is None


def test_deterministic_seed_and_synthetic_truth_separation(tmp_path):
    """Verify repeated seeded acquisitions produce identical traces and HDF5 places
    synthetic truth separately from measured signals.
    """
    first = experiment(tmp_path / "a", mode="single_curve")
    second = experiment(tmp_path / "b", mode="single_curve")
    assert first.trace == second.trace
    data, _, _ = first.store.export(first.run_id, "hdf5")
    with h5py.File(io.BytesIO(data), "r") as h5:
        curve = h5["curves"]["0"]
        assert "truth_height_nm" not in curve["measured"]
        assert "truth_height_nm" in curve["simulation_truth"]
        assert "force_nn" in curve["measured"]
        assert json.loads(h5.attrs["metadata_json"])["calibration"]["kind"] == "synthetic"


def test_annotations_and_csv_survive_reopening(tmp_path):
    """Reopen the SQLite store after annotation and verify both the persisted label and CSV
    ZIP contents retain notes, curves and simulation metadata.
    """
    manager = experiment(tmp_path, mode="single_curve")
    manager.store.label_curve(manager.run_id, 0, "suspect", "Check adhesion branch")
    reopened = RunStore(tmp_path)
    assert reopened.get_curve(manager.run_id, 0)["label"] == "suspect"
    content, _, _ = reopened.export(manager.run_id, "csv")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read("map.csv").decode())))
        assert rows[0]["note"] == "Check adhesion branch"
        assert "curves/00000.csv" in archive.namelist()
        assert json.loads(archive.read("metadata.json"))["backend"] == "simulation"


def test_active_runs_are_marked_interrupted_on_restart(tmp_path):
    """Simulate a service restart and verify a previously active database run becomes
    interrupted instead of appearing to continue acquiring.
    """
    store = RunStore(tmp_path)
    run_id = store.create(ScanConfig().model_dump())
    store.finish(run_id, "running", {"completed": 0})
    assert RunStore(tmp_path).get_run(run_id)["status"] == "interrupted"


@pytest.mark.parametrize("settings", [{"setpoint_nn": 11, "max_force_nn": 12}, {"width_um": float('nan')}, {"mode": "hardware"}, {"thermal_mode": "passive", "excitation_sweep": True}])
def test_invalid_configuration_is_rejected(settings):
    """Verify force-margin violations, nonfinite inputs, unsupported modes and passive
    excitation sweeps fail Pydantic validation.
    """
    with pytest.raises(ValidationError):
        ScanConfig(**settings)
