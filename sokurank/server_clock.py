"""Server epoch mapping from the authenticated HTTPS Date header.
No system clock writes, no relaxed coordinator validation, no new API.
"""
import math,time
from email.utils import parsedate_to_datetime

class ServerClock:
    def __init__(self):
        self.sample=None
    def observe(self,value,*,wall=None,mono=None):
        try:
            parsed=parsedate_to_datetime(value)
            if parsed.tzinfo is None:raise ValueError("missing zone")
            stamp=parsed.timestamp()
            if not math.isfinite(stamp) or stamp<0:raise ValueError("invalid date")
        except (ValueError,TypeError,OverflowError,AttributeError):return False
        self.sample=(stamp,time.time() if wall is None else wall,time.monotonic() if mono is None else mono)
        return True
    def offset(self,*,wall=None,mono=None):
        if self.sample is None:raise ValueError("server clock unavailable")
        stamp,w,m=self.sample
        now=time.time() if wall is None else wall
        elapsed=(time.monotonic() if mono is None else mono)-m
        if not 0<=elapsed<=20 or abs((now-w)-elapsed)>1:
            raise ValueError("server clock sample stale or local clock changed")
        # HTTP Date is rounded down to seconds at the server, before receipt.
        # Use its conservative lower bound, with a small safety margin.
        return stamp+elapsed-now-.25
    def to_server(self,measured_at,*,wall=None,mono=None):
        now=time.time() if wall is None else wall
        if not math.isfinite(measured_at) or not 0<=now-measured_at<=15:
            raise ValueError("local probe timestamp stale")
        return measured_at+self.offset(wall=now,mono=mono)
    def to_local(self,server_at,*,wall=None,mono=None):
        now=time.time() if wall is None else wall
        return server_at-self.offset(wall=now,mono=mono)
