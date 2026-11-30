"""Three-level manual AFM practice: each move is explicitly requested by the operator."""
from collections import deque
from copy import deepcopy
import math
import threading
import time
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from .instruments import SimulatedMicroscope,InstrumentFault
from .models import ScanConfig
from .manual_store import ManualStore
from .physics import surface_at

STAGES={
    'coarse':{'label':'Coarse motor','unit':'µm','display_scale':1000,'minimum_nm':-20000,'maximum_nm':20000,'max_move_nm':2000},
    'intermediate':{'label':'Intermediate piezo','unit':'nm','display_scale':1,'minimum_nm':-5000,'maximum_nm':5000,'max_move_nm':1000},
    'fine':{'label':'Fine scanner','unit':'nm','display_scale':1,'minimum_nm':-1000,'maximum_nm':1000,'max_move_nm':500},
}


class ManualSettings(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    name:str=Field(default='Manual practice',min_length=1,max_length=100)
    surface:Literal['plane','grating','particles','terrace']='plane'
    thermal_mode:Literal['active','passive']='active'
    max_force_nn:float=Field(default=12,ge=1,le=30)


class ManualMove(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    motor:Literal['coarse','intermediate','fine']
    axis:Literal['x','y','z']
    delta_nm:float=Field(ge=-2000,le=2000)


class ManualPoint(BaseModel):
    model_config=ConfigDict(extra='forbid')
    label:str=Field(default='',max_length=100)


def plot_samples(trace, maximum=1400):
    """Reduce display load while retaining exact transition neighbors and channel extrema.
    Raw database samples and CSV exports are never decimated.
    """
    if len(trace)<=maximum:return deepcopy(list(trace))
    keep={0,len(trace)-1}
    stride=max(1,math.ceil(len(trace)/(maximum/8)))
    for i in range(0,len(trace),stride):
        indices=range(i,min(i+stride,len(trace)))
        keep.update((i,min(i+stride-1,len(trace)-1)))
        for key in ('force_nn','total_z_nm','probe_temperature_c'):
            valid=[j for j in indices if isinstance(trace[j].get(key),(float,int))]
            if valid:keep.update((min(valid,key=lambda j:trace[j][key]),max(valid,key=lambda j:trace[j][key])))
    for i in range(1,len(trace)):
        if trace[i]['contact']!=trace[i-1]['contact'] or trace[i]['phase']!=trace[i-1]['phase']:keep.update((i-1,i))
    return [deepcopy(trace[i]) for i in sorted(keep)]


class ManualController:
    def __init__(self, store:ManualStore):
        """Initialize an independent virtual instrument and dormant sampler; never import PyLabLib."""
        self.store=store
        self.lock=threading.RLock()
        self.quit=threading.Event()
        self.worker=None
        self.pending=[]
        self.running=False
        self.motion=None
        self.capture=None
        self.new_session(ManualSettings())

    def new_session(self, settings):
        """Preserve the previous session, then initialize a detached three-stage virtual sample."""
        with self.lock:
            if self.motion or self.capture:raise ValueError('Stop movement and finish or cancel the current point first.')
            if hasattr(self,'session'):
                self.flush();self.store.status(self.session,'closed')
            self.settings=settings
            cfg=ScanConfig(surface=settings.surface,thermal_mode=settings.thermal_mode,max_force_nn=settings.max_force_nn,
                           setpoint_nn=min(3,settings.max_force_nn*.5),noise_nm=.03,drift_nm_s=0)
            self.instrument=SimulatedMicroscope(cfg)
            self.axes={name:{'x':0.,'y':0.,'z':0.} for name in STAGES}
            self.axes['fine']['z']=-320.
            self.instrument.coarse_gap_nm=self.instrument.intermediate_gap_nm=0
            self.instrument.fine_z_nm=self.instrument.target_z_nm=-320
            self.session=self.store.create({**settings.model_dump(),'simulation_config':cfg.model_dump(),'calibration':self.instrument.metadata,
                'stage_specification':STAGES,'coordinate_convention':'positive Z advances the sample; total Z is the sum of all three stages'})
            self.running=False;self.fault=None;self.motion=None;self.capture=None
            self.history=deque(maxlen=4000);self.pending=[];self.points=[];self.seq=0
            self.message='Ready. Start recording, position X/Y, then record a manual point.'
            self.reading=self._read('idle')
            return self.snapshot()

    def start_worker(self):
        """Start a single background sampler; browser polling never advances the physics."""
        if self.worker and self.worker.is_alive():return
        self.quit.clear()
        self.worker=threading.Thread(target=self._run,name='manual-afm',daemon=True)
        self.worker.start()

    def _run(self):
        """Advance fixed 10 ms model steps while recording; wall scheduling is not real-time."""
        while not self.quit.wait(.01):
            with self.lock:
                if self.running:
                    try:self.tick()
                    except Exception as error:
                        self.running=False;self.motion=None;self.fault=str(error)
                        self.message='Manual recording stopped: '+str(error)
                        try:self.flush();self.store.status(self.session,'fault')
                        except Exception:pass

    def _total(self, axis):
        """Sum the three calibrated virtual displacements in nm for the chosen sample axis."""
        return sum(stage[axis] for stage in self.axes.values())

    def _read(self, phase):
        """Apply virtual stage offsets, sample force/temperature and retain each stage coordinate."""
        self.instrument.coarse_gap_nm=-self.axes['coarse']['z']
        self.instrument.intermediate_gap_nm=-self.axes['intermediate']['z']
        self.instrument.set_fine_z(self.axes['fine']['z'])
        self.instrument.scan_xy(self._total('x')/1000,self._total('y')/1000)
        reading=self.instrument.read(.01)
        reading.update(seq=self.seq,phase=phase,total_z_nm=self.axes['coarse']['z']+self.axes['intermediate']['z']+reading['z_nm'],
                       source='manual_simulation',motor=self.motion['motor'] if self.motion else '',axis=self.motion['axis'] if self.motion else '')
        for motor,axes in self.axes.items():
            for axis,value in axes.items():reading[f'{motor}_{axis}_nm']=value
        if reading['contact']:state='adhesive' if reading['force_nn']<0 else 'retracting' if phase=='retract' else 'touching'
        else:state='fully_retracted' if reading['total_z_nm']<=-240 else 'retracting' if phase=='retract' else 'approaching'
        reading['interaction_state']=state
        return reading

    def _record(self, phase):
        """Append one immutable sensor sample to display, current point and pending durable batch."""
        self.seq+=1
        self.reading=self._read(phase)
        self.history.append(self.reading);self.pending.append(self.reading)
        if self.capture is not None:self.capture['trace'].append(self.reading)
        if len(self.pending)>=100:self.flush()

    def flush(self):
        """Commit pending measurements every 100 model samples and at explicit data boundaries."""
        self.store.append(self.session,self.pending);self.pending=[]

    def recording(self, enabled):
        """Start/resume sampling or pause it without commanding any unrequested movement."""
        with self.lock:
            if enabled and self.fault:raise ValueError('Create a new session after a force/travel fault.')
            if not enabled and self.motion:raise ValueError('Stop movement before pausing recording.')
            self.running=enabled
            self.message='Recording. Every motor move is controlled by you.' if enabled else 'Recording paused. Positions held.'
            self.flush();self.store.status(self.session,'recording' if enabled else 'paused')
            return self.snapshot()

    def move(self, command:ManualMove):
        """Validate one relative operator move and queue a bounded, sampled trajectory."""
        with self.lock:
            if not self.running or self.fault:raise ValueError('Start recording before moving a motor.')
            if self.motion:raise ValueError('Wait for this move to finish, or press Stop movement.')
            if command.delta_nm==0:raise ValueError('Movement must be nonzero.')
            spec=STAGES[command.motor]
            if abs(command.delta_nm)>spec['max_move_nm']:raise ValueError('Requested step exceeds this motor limit.')
            target=self.axes[command.motor][command.axis]+command.delta_nm
            lo,hi=spec['minimum_nm'],spec['maximum_nm']
            if command.motor=='fine' and command.axis=='z':lo,hi=-900,500
            if not lo<=target<=hi:raise InstrumentFault('Requested position exceeds this virtual stage travel.')
            if command.axis!='z':
                if self.capture:raise ValueError('Finish or cancel this point before changing X/Y.')
                if self.reading['contact'] or self.reading['total_z_nm']>-240:raise InstrumentFault('Retract total Z to −240 nm or lower before moving X/Y.')
                final=(self._total(command.axis)+command.delta_nm)/1000
                if not -10<=final<=20:raise InstrumentFault('Total sample X/Y exceeds −10 to 20 µm.')
            self.motion={'motor':command.motor,'axis':command.axis,'target_nm':target,'direction':1 if command.delta_nm>0 else -1}
            self.message=f"Moving {spec['label']} {command.axis.upper()}."
            return self.snapshot()

    def tick(self):
        """Advance one requested motion step, read channels and enforce sampled force/optical guards."""
        with self.lock:
            if not self.running:return
            phase='hold'
            moving=self.motion
            if moving:
                motor,axis=moving['motor'],moving['axis']
                current=self.axes[motor][axis]
                step=20 if motor=='coarse' else 5 if motor=='intermediate' else 2
                if axis=='z':
                    sample=surface_at(self.settings.surface,self._total('x')/1000,self._total('y')/1000)
                    if self._total('z')+sample.height_nm>-50:step=.5
                    phase='approach' if moving['direction']>0 else 'retract'
                else:phase='position'
                remaining=moving['target_nm']-current
                self.axes[motor][axis]=current+math.copysign(min(abs(remaining),step),remaining)
            self._record(phase)
            if abs(self.reading['force_nn'])>self.settings.max_force_nn or self.reading['detector_sum_v']<.2:
                self.fault='Force or detector limit reached. Virtual retraction applied; start a new session.'
                self.motion=None
                # Simulation-only escape resets the virtual Z stack; this is not physical emergency stopping.
                for name in self.axes:self.axes[name]['z']=0.
                self.axes['fine']['z']=-850.
                self.instrument.retract()
                self._record('retract')
                self.running=False;self.message=self.fault;self.flush();self.store.status(self.session,'fault')
            elif moving and abs(self.axes[moving['motor']][moving['axis']]-moving['target_nm'])<1e-9:
                self.motion=None;self.message='Move complete. Record a point, adjust Z or move again.'
            if self.seq>=360000:
                self.motion=None;self.running=False;self.message='One-hour recording limit reached. Export and start a new session.';self.flush()

    def stop_motion(self):
        """Cancel only the pending manual trajectory; keep sensors recording and preserve position."""
        with self.lock:
            self.motion=None;self.message='Movement stopped. Sensors continue recording.';self.flush()
            return self.snapshot()

    def begin_point(self):
        """Start capturing a point at a detached, stationary XY location, without approaching automatically."""
        with self.lock:
            if not self.running or self.fault or self.motion or self.capture:raise ValueError('Start recording and finish the current movement/point first.')
            if self.reading['contact']:raise ValueError('Retract before starting a new manual point.')
            self._record('hold')
            self.capture={'start_seq':self.seq,'trace':[self.reading],'x_um':self.reading['x_um'],'y_um':self.reading['y_um']}
            self.message='Point recording: approach Z, hold contact, retract Z, then save.'
            return self.snapshot()

    def finish_point(self, label):
        """Save a manually acquired complete approach/contact/release cycle and its measured point result."""
        with self.lock:
            if not self.capture or self.motion or self.fault:raise ValueError('Record a valid point and finish movement before saving.')
            trace=self.capture['trace']
            positive=[r for r in trace if r['contact'] and r['force_nn']>0]
            snap=any(not a['contact'] and b['contact'] and b['phase']=='approach' for a,b in zip(trace,trace[1:]))
            pull=any(a['contact'] and not b['contact'] and b['phase']=='retract' for a,b in zip(trace,trace[1:]))
            if not positive or not snap or not pull or self.reading['contact']:
                raise ValueError('Complete approach, positive-force contact and Z retraction to detachment before saving.')
            holds=[r for r in positive if r['phase']=='hold']
            chosen=holds[-min(10,len(holds)):] if holds else [max(positive,key=lambda r:r['force_nn'])]
            result={'idx':len(self.points)+1,'label':label or f'Point {len(self.points)+1}','x_um':self.capture['x_um'],'y_um':self.capture['y_um'],
                    'height_nm':sum(r['deflection_nm']-r['total_z_nm'] for r in chosen)/len(chosen),
                    'force_nn':sum(r['force_nn'] for r in chosen)/len(chosen),'probe_temperature_c':sum(r['probe_temperature_c'] for r in chosen)/len(chosen),
                    'samples':len(trace),'peak_force_nn':max(r['force_nn'] for r in trace),'source':'manual_simulation'}
            self.flush();self.store.save_point(self.session,result,self.capture['start_seq'],self.seq)
            self.points.append(result);self.capture=None;self.message='Manual point saved. Retract to clearance before changing X/Y.'
            return self.snapshot()

    def cancel_point(self):
        """End the current point without deleting any recorded session samples."""
        with self.lock:
            self.capture=None;self.flush();self.message='Point capture ended. Raw session data remain available in CSV.'
            return self.snapshot()

    def snapshot(self):
        """Return independent manual positions, recent/current-point curves and saved point summaries."""
        with self.lock:
            trace=self.capture['trace'] if self.capture else list(self.history)
            return deepcopy({'session_id':self.session,'backend':'simulation','settings':self.settings.model_dump(),'running':self.running,
                'motion':self.motion,'fault':self.fault,'message':self.message,'motors':STAGES,'positions_nm':self.axes,'reading':self.reading,
                'trace':plot_samples(trace),'display_decimated':len(trace)>1400,'trace_samples':len(trace),'points':self.points,
                'capturing':self.capture is not None,'samples':self.seq,'sample_interval_s':.01})

    def export(self, session):
        """Flush the active manual session before returning its complete original CSV data."""
        with self.lock:
            if session==self.session:self.flush()
            return self.store.export_csv(session)

    def close(self):
        """Stop the manual sampler, preserve pending data and leave the automated app untouched."""
        self.quit.set()
        if self.worker:self.worker.join(3)
        with self.lock:
            self.motion=None;self.running=False;self.flush();self.store.status(self.session,'closed')
