import type { Trace } from '../types';
export type Motor='coarse'|'intermediate'|'fine';
export type Axis='x'|'y'|'z';
export interface ManualRow extends Trace {seq:number;total_z_nm:number;x_um:number;y_um:number;contact:boolean;deflection_v:number;detector_sum_v:number}
export interface ManualPoint {idx:number;label:string;x_um:number;y_um:number;height_nm:number;force_nn:number;probe_temperature_c:number;samples:number;peak_force_nn:number}
export interface ManualState {
  session_id:string;backend:'simulation';settings:{name:string;surface:string;thermal_mode:string;max_force_nn:number};running:boolean;
  motion:{motor:Motor;axis:Axis;target_nm:number;direction:number}|null;fault:string|null;message:string;
  motors:Record<Motor,{label:string;unit:string;display_scale:number;minimum_nm:number;maximum_nm:number;max_move_nm:number}>;
  positions_nm:Record<Motor,Record<Axis,number>>;reading:ManualRow;trace:ManualRow[];display_decimated:boolean;trace_samples:number;
  points:ManualPoint[];capturing:boolean;samples:number;sample_interval_s:number;
}
export interface ManualSession {id:string;created:string;settings:ManualState['settings'];status:string;samples:number;points:number}
