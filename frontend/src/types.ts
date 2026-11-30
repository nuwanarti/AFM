/** Scan settings use explicit units; legacy method IDs remain readable in saved runs. */
export interface Config {
  name: string; backend: 'simulation' | 'hardware';
  mode: 'force_volume' | 'contact_raster' | 'single_curve' | 'constant_force' | 'constant_height' | 'force_distance';
  surface: 'grating' | 'particles' | 'terrace' | 'plane';
  lateral_force: boolean; bidirectional: boolean; curve_start_nm: number; curve_end_nm: number;
  hamaker_zj: number; lateral_sensitivity_nn_v: number; lateral_crosstalk: number;
  width_um: number; height_um: number; origin_x_um: number; origin_y_um: number;
  nx: number; ny: number; setpoint_nn: number; max_force_nn: number; clearance_nm: number;
  approach_step_nm: number; dwell_ms: number; spring_constant_n_m: number;
  tip_radius_nm: number; modulus_gpa: number; adhesion_nn: number; noise_nm: number;
  drift_nm_s: number; thermal_mode: 'active' | 'passive'; probe_power_uw: number;
  thermal_tau_ms: number; excitation_sweep: boolean; speed: number; seed: number;
  fault: string; fault_at_percent: number;
}
export type Datum = Record<string, number | string | boolean | null>;
export interface Point extends Datum { idx: number; row: number; col: number; x_um: number; y_um: number; valid: boolean; }
export interface Trace extends Datum { phase: string; time_s: number; z_nm: number; force_nn: number; probe_temperature_c: number | null; }
export interface Event { time: string; level: string; message: string; }
export interface Live {
  backend: string; state: string; message: string; run_id: string | null; config: Config;
  points: Point[]; trace: Trace[]; trace_index: number; events: Event[];
  completed: number; total: number; peak_force_nn: number; reading: Datum;
  position: Datum; retraction_verified: boolean; simulation_time_s: number;
  interaction_history?: Trace[]; interaction_examples?: Record<string,Trace>;
}
export interface SavedRun { id: string; created_at: string; config: Config; status: string; summary: Record<string, unknown>; points?: Point[]; events?: Event[]; recorded_points?: number; }
export interface Curve { idx: number; trace: Trace[]; result: Point; label: string; note: string; }
export const DEFAULT_CONFIG: Config = {
  name: 'Calibration grating', backend: 'simulation', mode: 'force_volume', surface: 'grating', width_um: 2, height_um: 2,
  origin_x_um: 0, origin_y_um: 0, nx: 24, ny: 24, setpoint_nn: 3, max_force_nn: 12,
  clearance_nm: 120, approach_step_nm: 2, dwell_ms: 20, spring_constant_n_m: .2,
  tip_radius_nm: 35, modulus_gpa: 2, adhesion_nn: .6, noise_nm: .15, drift_nm_s: .002,
  thermal_mode: 'active', probe_power_uw: 150, thermal_tau_ms: 1.6, excitation_sweep: false,
  speed: 100, seed: 42, fault: 'none', fault_at_percent: 35,
  lateral_force: false, bidirectional: false, curve_start_nm: -120, curve_end_nm: 15,
  hamaker_zj: 50, lateral_sensitivity_nn_v: 10, lateral_crosstalk: .1,
};
export const SURFACES: Record<string, string> = { grating: 'Calibration grating', particles: 'Nanoparticle array', terrace: 'Thin film terraces', plane: 'Tilted plane' };
export const MODES: Record<string, string> = { force_volume: 'Force volume', contact_raster: 'Constant force (legacy raster)', single_curve: 'Force-controlled curve', constant_force: 'Constant force', constant_height: 'Constant height', force_distance: 'Force–distance curve' };
export const ACTIVE = new Set(['approaching', 'running', 'pausing', 'paused', 'stopping']);
/** Identify contact raster modes so LFM and retrace settings are offered only where valid. */
export const isRaster = (mode: Config['mode']) => ['contact_raster','constant_force','constant_height'].includes(mode);
/** Count durable curve records, including separately retained retrace pixels. */
export const pointCount = (config: Config) => ['single_curve','force_distance'].includes(config.mode) ? 1 : config.nx*config.ny*(config.bidirectional ? 2 : 1);
