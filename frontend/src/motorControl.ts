export type StepEnvelope = {minimum:number;maximum:number;max_increment:number;nominal_steps_per_um?:number|null;motor_reference?:{backlash_steps:number}|null};

/** Bound one relative command by travel, increment and the target's backlash clearance. */
export function stepMoveBounds(axis:StepEnvelope, position:number) {
  const margin=axis.motor_reference?.backlash_steps??0;
  return {minimum:Math.max(-axis.max_increment,axis.minimum+margin-position),
    maximum:Math.min(axis.max_increment,axis.maximum-margin-position)};
}

/** Convert an explicitly entered nominal distance into whole native controller steps. */
export function motorSteps(value:number, scale?:number|null) {
  if(!Number.isFinite(value)||scale!=null&&(!Number.isFinite(scale)||scale<=0))return NaN;
  return scale==null?(Number.isInteger(value)?value:NaN):Math.round(value*scale);
}
