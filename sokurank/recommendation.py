"""Advisory only; 60 fps approximation from measured end-to-end RTT."""
from dataclasses import dataclass
import math
@dataclass(frozen=True)
class Advice:
    delay:int|None
    rollback:int|None
    budget_frames:int|None
    quality:str

def recommend(probe,target=2):
    if probe is None or type(target) is not int or not 1<=target<=3:return Advice(None,None,None,"unavailable")
    values=(probe.median_ms,probe.max_ms,probe.jitter_ms,probe.loss_pct)
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in values) or not 3<=probe.received<=probe.sent or probe.loss_pct>40 or probe.max_ms<probe.median_ms:return Advice(None,None,None,"unavailable")
    # RTT/2 estimates one-way latency; allocate margin for observed variance.
    budget=max(1,math.ceil((max(probe.median_ms/2+probe.jitter_ms,probe.max_ms/2))/(1000/60)))
    # Loss/jitter are evidence of variability, not extra one-way latency.
    # Add a bounded safety margin only when the sample has observed instability.
    if probe.loss_pct>5 or probe.jitter_ms>=15:budget+=1
    if budget>23:return Advice(None,None,budget,"too_high")
    delay=max(0,min(8,budget-target))
    rollback=min(15,max(target,budget-delay+1))
    quality="caution" if probe.loss_pct>5 or probe.jitter_ms>=15 or budget>=10 else "good"
    if delay+rollback<budget:return Advice(None,None,budget,"too_high")
    return Advice(delay,rollback,budget,quality)
